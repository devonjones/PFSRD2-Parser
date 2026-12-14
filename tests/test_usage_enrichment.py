"""xr73 stage 1: numbers and staleness live on each creature's usage."""

import json

import pytest

from pfsrd2 import ability_enrichment as ae
from pfsrd2.ability_enrichment import ability_enrichment_pass, ability_slots
from pfsrd2.ability_identity import compute_identity_hash
from pfsrd2.sql.enrichment import (
    fetch_ability_by_hash,
    fetch_usage_enrichment,
    fetch_usage_queue,
    get_enrichment_db_connection,
    update_enriched_json,
)
from pfsrd2.sql.enrichment.identity import replace_identity_tables
from tests.test_ability_enrichment import _make_ability, _make_creature

TEXT = "The creature spits venom."


CALLS = []


@pytest.fixture
def db(monkeypatch):
    calls = CALLS
    calls.clear()

    def fake_extract(curs, ability_id, raw_json, force=False):
        raw = json.loads(raw_json)
        calls.append(raw["name"])
        dc = raw.get("dc_hint")
        return json.dumps({"saving_throw": [{"dc": dc}]}) if dc else None

    monkeypatch.setattr(ae, "extract_inline", fake_extract)
    conn = get_enrichment_db_connection(db_path=":memory:")
    yield conn
    conn.close()


def _venom(dc=None, name="Venom Spit", text=TEXT, links=None):
    ab = _make_ability(name, text=text)
    if dc is not None:
        ab["dc_hint"] = dc  # hash-excluded mechanics field: same identity, different raw
    if links is not None:
        ab["links"] = links
    return ab


def _parse(db, name, aonid, ab):
    struct = _make_creature(name, aonid, 1, [], "Bestiary", [("offensive", ab)])
    ability_enrichment_pass(struct, conn=db)
    return struct["stat_block"]["offense"]["offensive_actions"][0]["ability"]


def _dcs(ab):
    return [s["dc"] for s in ab.get("saving_throw", [])]


def _game_id(db):
    return db.execute("SELECT creature_game_id FROM ability_usage_enrichment").fetchone()[
        "creature_game_id"
    ]


def test_hash_excludes_the_hint():
    assert compute_identity_hash(_venom(19)) == compute_identity_hash(_venom(25))


def test_two_creatures_keep_their_own_dc_in_either_order(db):
    """The xr73 oscillation: a shared record used to hand one creature's DC to the other."""
    for _ in range(2):
        assert _dcs(_parse(db, "Snake", 1, _venom(19))) == [19]
        assert _dcs(_parse(db, "Viper", 2, _venom(25))) == [25]
    for _ in range(2):
        assert _dcs(_parse(db, "Viper", 2, _venom(25))) == [25]
        assert _dcs(_parse(db, "Snake", 1, _venom(19))) == [19]
    rows = db.execute("SELECT stale FROM ability_usage_enrichment").fetchall()
    assert [r["stale"] for r in rows] == [0, 0]


def test_errata_stales_only_that_usage(db, monkeypatch):
    _parse(db, "Snake", 1, _venom(19))
    _parse(db, "Viper", 2, _venom(25))
    monkeypatch.setattr(ae, "extract_inline", lambda *a, **k: None)
    ab = _parse(db, "Viper", 2, _venom(27))  # errata, nothing re-extracts
    assert "saving_throw" not in ab  # the old DC 25 is not applied
    stale = {
        r["creature_game_id"]: r["stale"]
        for r in db.execute("SELECT creature_game_id, stale FROM ability_usage_enrichment")
    }
    assert sorted(stale.values()) == [0, 1]
    assert len(fetch_usage_queue(db.cursor())) == 1
    assert _dcs(_parse(db, "Snake", 1, _venom(19))) == [19]


def test_link_only_drift_keeps_the_usage_fresh(db):
    _parse(db, "Viper", 2, _venom(25, links=[{"aonid": 1, "game-obj": "Rules"}]))
    db.execute("UPDATE ability_records SET enriched_json = NULL")  # usage is the only copy
    n = len(CALLS)
    ab = _parse(db, "Viper", 2, _venom(25, links=[{"aonid": 9, "game-obj": "Rules"}]))
    assert _dcs(ab) == [25]
    assert len(CALLS) == n  # kept, not re-extracted
    assert fetch_usage_queue(db.cursor()) == []


def test_slot_shift_re_extracts_never_carries_over(db, monkeypatch):
    _parse(db, "Viper", 2, _venom(25))
    monkeypatch.setattr(ae, "extract_inline", lambda *a, **k: None)
    other = _venom(name="Tail Lash", text="The creature lashes its tail.")
    ab = _parse(db, "Viper", 2, other)  # same slot, another ability
    assert "saving_throw" not in ab
    row = fetch_usage_enrichment(db.cursor(), _game_id(db), "0:offensive")
    assert row["name"] == "Tail Lash"
    assert row["enriched_json"] is None and row["stale"] == 0


def test_seed_copies_record_only_when_raws_are_equivalent(db):
    _parse(db, "Snake", 1, _venom())  # no hint: nothing extracted
    h = compute_identity_hash(_venom())
    rec = fetch_ability_by_hash(db.cursor(), h)
    update_enriched_json(db.cursor(), rec["ability_id"], '{"frequency": "once"}', 2, "manual")
    n = len(CALLS)
    assert _parse(db, "Asp", 3, _venom()).get("frequency") == "once"  # equivalent: copied
    assert len(CALLS) == n
    ab = _parse(db, "Cobra", 4, _venom(30))  # mechanics differ: own extraction
    assert _dcs(ab) == [30] and "frequency" not in ab
    assert len(CALLS) == n + 1


def test_identity_rebuild_leaves_usage_enrichment_untouched(db):
    _parse(db, "Viper", 2, _venom(25))
    before = db.execute("SELECT * FROM ability_usage_enrichment").fetchall()
    replace_identity_tables(db, {"identities": [], "variants": [], "usages": [], "merge_log": []})
    assert db.execute("SELECT * FROM ability_usage_enrichment").fetchall() == before


def test_migration_is_idempotent(db, tmp_path):
    path = str(tmp_path / "e.db")
    conn = get_enrichment_db_connection(db_path=path)
    _parse(conn, "Viper", 2, _venom(25))
    conn.close()
    conn = get_enrichment_db_connection(db_path=path)  # migrates again
    try:
        v = conn.execute("SELECT MAX(version) AS v FROM enrichment_db_version").fetchone()["v"]
        assert int(v) == 7
        assert len(conn.execute("SELECT * FROM ability_usage_enrichment").fetchall()) == 1
    finally:
        conn.close()


def test_ability_slots_numbers_every_ability_in_walk_order():
    a, b = _venom(), _make_ability("Grab", text="grab")
    struct = _make_creature("X", 1, 1, [], "B", [("automatic", a), ("offensive", b)])
    assert [(s, ab["name"]) for s, _, ab in ability_slots(struct)] == [
        ("0:automatic", "Venom Spit"),
        ("1:offensive", "Grab"),
    ]
