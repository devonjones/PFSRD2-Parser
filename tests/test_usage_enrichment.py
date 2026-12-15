"""xr73 stage 1: numbers and staleness live on each creature's usage."""

import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import subprocess

import pytest

from pfsrd2 import ability_enrichment as ae
from pfsrd2.ability_enrichment import ability_enrichment_pass, ability_slots, prune_usages
from pfsrd2.ability_identity import compute_identity_hash
from pfsrd2.enrichment import llm_extractor
from pfsrd2.enrichment.regex_extractor import ENRICHMENT_VERSION
from pfsrd2.sql.enrichment import (
    fetch_ability_by_hash,
    fetch_usage_enrichment,
    fetch_usage_queue,
    get_enrichment_db_connection,
    update_enriched_json,
    update_is_uma,
    upsert_usage_enrichment,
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
    assert len(fetch_usage_queue(db.cursor(), ENRICHMENT_VERSION)) == 1
    assert _dcs(_parse(db, "Snake", 1, _venom(19))) == [19]


def _usage_row(db):
    return db.execute("SELECT * FROM ability_usage_enrichment").fetchone()


def test_nothing_extracted_is_recorded_and_not_retried(db):
    """PFSRD2-Parser-ddkw: a usage with no numbers leaves the queue for good."""
    _parse(db, "Viper", 2, _venom())
    row = _usage_row(db)
    assert (row["enriched_json"], row["extraction_method"], row["enrichment_version"]) == (
        None,
        "nothing",
        ENRICHMENT_VERSION,
    )
    assert fetch_usage_queue(db.cursor(), ENRICHMENT_VERSION) == []
    n = len(CALLS)
    _parse(db, "Viper", 2, _venom())
    assert len(CALLS) == n  # same text: not extracted again
    assert _usage_row(db)["extraction_method"] == "nothing"


def test_a_newer_extractor_requeues_what_an_older_one_tried(db):
    _parse(db, "Viper", 2, _venom())
    assert len(fetch_usage_queue(db.cursor(), ENRICHMENT_VERSION + 1)) == 1


def test_a_reparse_keeps_the_version_that_tried_it(db):
    _parse(db, "Viper", 2, _venom())
    db.execute(
        "UPDATE ability_usage_enrichment SET enrichment_version = ?", (ENRICHMENT_VERSION - 1,)
    )
    _parse(db, "Viper", 2, _venom())
    assert _usage_row(db)["enrichment_version"] == ENRICHMENT_VERSION - 1
    assert len(fetch_usage_queue(db.cursor(), ENRICHMENT_VERSION)) == 1


def test_changed_text_is_extracted_again(db):
    _parse(db, "Viper", 2, _venom())
    n = len(CALLS)
    assert _dcs(_parse(db, "Viper", 2, _venom(text="It spits harder."))) == []
    assert len(CALLS) == n + 1


def test_without_inline_enrichment_nothing_is_marked_tried(db, monkeypatch):
    monkeypatch.setattr(ae, "_inline_enrich", False)
    _parse(db, "Viper", 2, _venom())
    assert _usage_row(db)["extraction_method"] is None
    assert len(fetch_usage_queue(db.cursor(), ENRICHMENT_VERSION)) == 1


def test_link_only_drift_keeps_the_usage_fresh(db):
    _parse(db, "Viper", 2, _venom(25, links=[{"aonid": 1, "game-obj": "Rules"}]))
    db.execute("UPDATE ability_records SET enriched_json = NULL")  # usage is the only copy
    n = len(CALLS)
    ab = _parse(db, "Viper", 2, _venom(25, links=[{"aonid": 9, "game-obj": "Rules"}]))
    assert _dcs(ab) == [25]
    assert len(CALLS) == n  # kept, not re-extracted
    assert fetch_usage_queue(db.cursor(), ENRICHMENT_VERSION) == []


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
    asp = fetch_usage_enrichment(db.cursor(), "gid-3", "0:offensive")
    assert (asp["enriched_json"], asp["extraction_method"]) == ('{"frequency": "once"}', "manual")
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


def test_a_stale_row_is_not_reused_even_with_an_equivalent_raw(db, monkeypatch):
    _parse(db, "Viper", 2, _venom(25))
    db.execute("UPDATE ability_records SET enriched_json = NULL")
    db.execute("UPDATE ability_usage_enrichment SET stale = 1")
    monkeypatch.setattr(ae, "extract_inline", lambda *a, **k: None)
    assert "saving_throw" not in _parse(db, "Viper", 2, _venom(25))
    assert fetch_usage_enrichment(db.cursor(), "gid-2", "0:offensive")["stale"] == 1


def test_rows_key_on_game_id_not_aonid(db):
    """A monster and an NPC can share an aonid; ability_usage joins on game-id."""
    for game_id, dc in (("monster-1", 19), ("npc-1", 25)):
        struct = _make_creature("X", 1, 1, [], "B", [("offensive", _venom(dc))])
        struct["game-id"] = game_id
        ability_enrichment_pass(struct, conn=db)
    rows = db.execute("SELECT creature_game_id, enriched_json FROM ability_usage_enrichment")
    got = {r["creature_game_id"]: json.loads(r["enriched_json"]) for r in rows}
    assert got == {
        "monster-1": {"saving_throw": [{"dc": 19}]},
        "npc-1": {"saving_throw": [{"dc": 25}]},
    }


def test_a_removed_ability_drops_its_usage_row_only_when_pruned(db):
    two = [("automatic", _make_ability("Grab", text="grab")), ("offensive", _venom(25))]
    ability_enrichment_pass(_make_creature("Viper", 2, 1, [], "B", two), conn=db)
    other = _make_creature("Asp", 3, 1, [], "B", two)
    ability_enrichment_pass(other, conn=db)
    viper = _make_creature("Viper", 2, 1, [], "B", [("offensive", _venom(25))])
    ability_enrichment_pass(viper, conn=db)  # errata removed Grab: Venom Spit is slot 0
    rows = "SELECT creature_game_id, slot FROM ability_usage_enrichment ORDER BY 1, 2"
    # the pass itself never deletes: a later pass may still fail
    assert len(db.execute(rows).fetchall()) == 5
    prune_usages(viper, conn=db)
    assert [tuple(r.values()) for r in db.execute(rows)] == [
        ("gid-2", "0:offensive"),
        ("gid-3", "0:automatic"),  # another creature's rows are untouched
        ("gid-3", "1:offensive"),
    ]


def test_uma_records_are_wired_from_the_main_db(db, monkeypatch):
    applied = []
    monkeypatch.setattr(ae, "get_db_path", lambda name: ":memory:")
    monkeypatch.setattr(ae, "get_db_connection", lambda path: sqlite3.connect(path))
    monkeypatch.setattr(ae, "_apply_uma_from_db", lambda ab, curs, edition: applied.append(ab))
    _parse(db, "Viper", 2, _venom(25))
    assert applied == []  # not a UMA
    rec = fetch_ability_by_hash(db.cursor(), compute_identity_hash(_venom()))
    update_is_uma(db.cursor(), rec["ability_id"], 1)
    _parse(db, "Viper", 2, _venom(25))
    assert [a["name"] for a in applied] == ["Venom Spit"]


def test_upsert_keeps_created_at_and_rejects_a_bad_stale_flag(db):
    usage = ("g", "0:offensive", 1, "Spit", "{}")
    curs = db.cursor()
    upsert_usage_enrichment(curs, usage, None, False)
    first = fetch_usage_enrichment(curs, "g", "0:offensive")
    upsert_usage_enrichment(curs, usage, ('{"dc": 1}', 2, "inline"), False)
    second = fetch_usage_enrichment(curs, "g", "0:offensive")
    assert second["created_at"] == first["created_at"]
    assert (second["enriched_json"], second["enrichment_version"]) == ('{"dc": 1}', 2)
    with pytest.raises(sqlite3.IntegrityError):
        upsert_usage_enrichment(curs, usage, None, 7)


def test_extract_inline_runs_under_no_enrich_only_when_forced(monkeypatch):
    monkeypatch.setattr(ae, "_inline_enrich", False)
    monkeypatch.setattr(ae, "llm_extractors", lambda: {})
    raw = json.dumps({"name": "Breath", "text": "12d6 acid damage"})
    assert ae.extract_inline(None, 1, raw) is None
    assert "damage" in json.loads(ae.extract_inline(None, 1, raw, force=True))


def _no_cache(monkeypatch):
    monkeypatch.setattr(llm_extractor, "cache_get", lambda *a: None)

    def put(*a):
        raise AssertionError("a failed query must not be cached")

    monkeypatch.setattr(llm_extractor, "cache_put", put)
    return llm_extractor


def test_an_unreachable_model_raises_instead_of_reading_as_no_value(monkeypatch):
    le = _no_cache(monkeypatch)
    monkeypatch.setattr(le, "OLLAMA_URL", "http://127.0.0.1:9/api/generate")  # nothing listens
    with pytest.raises(subprocess.CalledProcessError):
        le._query_ollama("prompt")


def test_a_model_error_body_raises(monkeypatch):
    le = _no_cache(monkeypatch)
    monkeypatch.setattr(
        le.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout='{"error": "model not found"}'),
    )
    with pytest.raises(RuntimeError, match="model not found"):
        le._query_ollama("prompt")


def _timeout(*a, **k):
    raise subprocess.TimeoutExpired(a, 60)


@pytest.mark.parametrize(
    "run,error",
    [
        (lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="<html>bad gateway"), ValueError),
        (_timeout, subprocess.TimeoutExpired),
    ],
)
def test_bad_json_or_a_timeout_raises(monkeypatch, run, error):
    le = _no_cache(monkeypatch)
    monkeypatch.setattr(le.subprocess, "run", run)
    with pytest.raises(error):
        le._query_ollama("prompt")


def test_a_model_outage_stops_extract_inline(monkeypatch):
    le = _no_cache(monkeypatch)
    monkeypatch.setattr(le, "OLLAMA_URL", "http://127.0.0.1:9/api/generate")
    monkeypatch.setattr(ae, "extract_all", lambda raw: (None, {"dc": (1, 0)}))
    raw = json.dumps({"name": "Spit", "text": "The target attempts a save against the spit."})
    with pytest.raises(subprocess.CalledProcessError):
        ae.extract_inline(None, 1, raw, force=True)


def test_a_model_that_adds_nothing_is_not_an_extraction(monkeypatch):
    monkeypatch.setattr(ae, "extract_all", lambda raw: (None, {"dc": (1, 0)}))
    monkeypatch.setattr(
        ae, "llm_extractors", lambda: {"dc": (lambda name, text: None, "saving_throw")}
    )
    raw = json.dumps({"name": "Spit", "text": "The target attempts a save against the spit."})
    assert ae.extract_inline(None, 1, raw, force=True) is None


REVIEW_CLI = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_ability_review")


def test_review_reset_drops_the_creatures_usage_rows(db):
    loader = importlib.machinery.SourceFileLoader("pf2_ability_review", REVIEW_CLI)
    spec = importlib.util.spec_from_loader("pf2_ability_review", loader)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    _parse(db, "Viper", 2, _venom(25))

    class Args:
        creature_id = "2"  # links key on aonid

    cli.cmd_reset(db.cursor(), Args())
    assert db.execute("SELECT * FROM ability_usage_enrichment").fetchall() == []


def test_an_inexact_usage_never_fills_the_shared_record(db):
    """Snake's raw is the record's; Viper's DC must not reach the record and so Snake."""
    _parse(db, "Snake", 1, _venom())  # nothing extracted: the record stays unenriched
    ab = _parse(db, "Viper", 2, _venom(25))
    assert _dcs(ab) == [25]
    viper = fetch_usage_enrichment(db.cursor(), "gid-2", "0:offensive")
    assert (viper["enrichment_version"], viper["extraction_method"]) == (
        ae.ENRICHMENT_VERSION,
        "inline",
    )
    assert (
        fetch_ability_by_hash(db.cursor(), compute_identity_hash(_venom()))["enriched_json"] is None
    )
    assert "saving_throw" not in _parse(db, "Snake", 1, _venom())


def test_pruning_a_creature_with_no_abilities_clears_its_rows(db):
    _parse(db, "Viper", 2, _venom(25))
    _parse(db, "Asp", 3, _venom(19))
    prune_usages(_make_creature("Viper", 2, 1, [], "B", []), conn=db)
    rows = db.execute("SELECT creature_game_id FROM ability_usage_enrichment").fetchall()
    assert [r["creature_game_id"] for r in rows] == ["gid-3"]


def test_upsert_replaces_raw_and_ability_id_and_rejects_stale_without_numbers(db):
    curs = db.cursor()
    upsert_usage_enrichment(curs, ("g", "0:offensive", 1, "Spit", "old"), None, False)
    upsert_usage_enrichment(curs, ("g", "0:offensive", 2, "Spit", "new"), None, False)
    row = fetch_usage_enrichment(curs, "g", "0:offensive")
    assert (row["ability_id"], row["raw_json"]) == (2, "new")
    with pytest.raises(sqlite3.IntegrityError):
        upsert_usage_enrichment(curs, ("g", "0:offensive", 2, "Spit", "new"), None, True)


def test_an_unenriched_usage_whose_raw_changes_stays_fresh_and_empty(db):
    _parse(db, "Asp", 1, _venom())
    _parse(
        db, "Asp", 1, _venom(text="The creature spits acid.")
    )  # errata, still nothing to extract
    row = fetch_usage_enrichment(db.cursor(), "gid-1", "0:offensive")
    assert (row["enriched_json"], row["stale"]) == (None, 0)


def test_prune_usages_opens_and_commits_its_own_connection():
    conn = get_enrichment_db_connection()  # the conftest tmp_path store
    try:
        upsert_usage_enrichment(
            conn.cursor(), ("gid-2", "0:offensive", 1, "Spit", "r"), None, False
        )
        conn.commit()
    finally:
        conn.close()
    prune_usages(_make_creature("Viper", 2, 1, [], "B", []))
    conn = get_enrichment_db_connection()
    try:
        assert (
            conn.execute("SELECT COUNT(*) AS n FROM ability_usage_enrichment").fetchone()["n"] == 0
        )
    finally:
        conn.close()


def test_a_regex_result_survives_a_model_that_adds_nothing(monkeypatch):
    raw = json.dumps({"name": "Spit", "text": "The target attempts a save against the spit."})
    partial = dict(json.loads(raw), area=[{"text": "15-foot cone"}])
    monkeypatch.setattr(ae, "extract_all", lambda r: (dict(partial), {"dc": (1, 0)}))
    monkeypatch.setattr(
        ae, "llm_extractors", lambda: {"dc": (lambda name, text: None, "saving_throw")}
    )
    assert json.loads(ae.extract_inline(None, 1, raw, force=True)) == partial
