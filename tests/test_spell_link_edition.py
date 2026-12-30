"""A remastered creature's spell-list links move to the remastered spell
(PFSRD2-Parser-dzgy)."""

import json
import sqlite3

import pytest

import pfsrd2.creatures as creatures
from pfsrd2.creatures import spell_link_edition_pass
from pfsrd2.sql import create_db, dict_factory
from pfsrd2.sql.spells import (
    counterparts,
    create_spells_table,
    load_spells,
    read_spell_files,
    spell_row,
)

HEAL_LEGACY = {
    "name": "heal",
    "aonid": 148,
    "edition": "legacy",
    "alternate_link": {"game-obj": "Spells", "aonid": 1554, "alternate_type": "remastered"},
}
HEAL = {
    "name": "heal",
    "aonid": 1554,
    "edition": "remastered",
    "alternate_link": {"game-obj": "Spells", "aonid": 148, "alternate_type": "legacy"},
}
WISH = {
    "name": "wish",
    "aonid": 377,
    "edition": "legacy",
    "alternate_link": [
        {"game-obj": "Rituals", "aonid": 125, "alternate_type": "remastered"},
        {"game-obj": "Spells", "aonid": 1592, "alternate_type": "remastered"},
    ],
}
LIGHT = {
    "name": "light",
    "aonid": 1585,
    "edition": "remastered",
    "alternate_link": [
        {"game-obj": "Spells", "aonid": 171, "alternate_type": "legacy"},
        {"game-obj": "Spells", "aonid": 58, "alternate_type": "legacy"},
    ],
}
SHIELD_LEGACY = {"name": "shield", "aonid": 280, "edition": "legacy"}
WISH_REMASTERED = {"name": "wish", "aonid": 1592, "edition": "remastered"}


@pytest.fixture
def spell_db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = dict_factory
    curs = conn.cursor()
    create_spells_table(curs)
    load_spells(curs, [HEAL_LEGACY, HEAL, WISH, WISH_REMASTERED, SHIELD_LEGACY])
    monkeypatch.setattr(creatures, "get_db_path", lambda name: name)
    monkeypatch.setattr(creatures, "get_db_connection", lambda path: conn)
    return conn


def _link(name, aonid):
    return {"type": "link", "game-obj": "Spells", "name": name, "alt": name, "aonid": aonid}


def _creature(edition, *links):
    spells = [{"type": "stat_block_section", "subtype": "spell", "links": [l]} for l in links]
    spell_list = {"subtype": "spell_list", "spells": spells}
    action = {"spells": {"spell_list": [spell_list]}}
    return {"edition": edition, "stat_block": {"offense": {"offensive_actions": [action]}}}


def _aonids(struct):
    return [l["aonid"] for l in creatures._spell_list_links(struct["stat_block"])]


def test_spell_row_takes_the_spell_alternate_not_the_ritual():
    assert spell_row(WISH) == (377, "legacy", 1592)
    assert spell_row(HEAL_LEGACY) == (148, "legacy", 1554)
    assert spell_row(SHIELD_LEGACY) == (280, "legacy", None)


def test_a_remastered_spell_may_fold_several_legacy_spells():
    assert spell_row(LIGHT) == (1585, "remastered", 171)


def test_a_legacy_spell_with_two_remastered_spells_fails():
    two = dict(SHIELD_LEGACY, alternate_link=LIGHT["alternate_link"])
    two["alternate_link"] = [dict(a, alternate_type="remastered") for a in two["alternate_link"]]
    with pytest.raises(AssertionError, match="several remastered spells"):
        spell_row(two)


def test_reprint_copies_of_one_aonid_must_agree():
    curs = sqlite3.connect(":memory:").cursor()
    create_spells_table(curs)
    assert load_spells(curs, [HEAL_LEGACY, HEAL_LEGACY, HEAL]) == 2
    assert curs.execute("SELECT COUNT(*) FROM spells").fetchone() == (2,)
    with pytest.raises(AssertionError, match="aonid 148"):
        load_spells(curs, [HEAL_LEGACY, dict(HEAL_LEGACY, alternate_link=None)])


def test_remastered_creature_moves_legacy_links(spell_db):
    struct = _creature("remastered", _link("heal", 148), _link("wish", 377))
    spell_link_edition_pass(struct)
    assert _aonids(struct) == [1554, 1592]


def test_legacy_spell_without_counterpart_keeps_its_link(spell_db):
    struct = _creature("remastered", _link("shield", 280), _link("heal", 1554))
    spell_link_edition_pass(struct)
    assert _aonids(struct) == [280, 1554]


def test_legacy_creature_keeps_what_aon_prints(spell_db):
    struct = _creature("legacy", _link("heal", 148), _link("heal", 1554))
    spell_link_edition_pass(struct)
    assert _aonids(struct) == [148, 1554]


def test_an_unknown_spell_fails_loud(spell_db):
    struct = _creature("remastered", _link("mystery", 9999))
    with pytest.raises(AssertionError, match="Spell 9999 .* run pf2_spell_load"):
        spell_link_edition_pass(struct)


def test_links_outside_spell_lists_are_left_alone(spell_db):
    struct = _creature("remastered")
    ability = {"subtype": "ability", "links": [_link("heal", 148)]}
    struct["stat_block"]["abilities"] = [ability]
    spell_link_edition_pass(struct)
    assert ability["links"][0]["aonid"] == 148


def test_a_same_edition_alternate_is_ignored():
    odd = dict(
        HEAL, alternate_link={"game-obj": "Spells", "aonid": 9, "alternate_type": "remastered"}
    )
    assert spell_row(odd) == (1554, "remastered", None)


def test_a_reload_replaces_the_table():
    curs = sqlite3.connect(":memory:").cursor()
    create_spells_table(curs)
    load_spells(curs, [HEAL_LEGACY, HEAL])
    load_spells(curs, [SHIELD_LEGACY])
    assert curs.execute("SELECT aonid FROM spells").fetchall() == [(280,)]


def test_an_empty_load_fails_before_truncating():
    curs = sqlite3.connect(":memory:").cursor()
    create_spells_table(curs)
    load_spells(curs, [SHIELD_LEGACY])
    with pytest.raises(AssertionError, match="no spells to load"):
        load_spells(curs, [])
    assert curs.execute("SELECT COUNT(*) FROM spells").fetchone() == (1,)


def test_a_legacy_alternate_must_be_a_loaded_remastered_spell():
    curs = sqlite3.connect(":memory:").cursor()
    create_spells_table(curs)
    with pytest.raises(AssertionError, match="legacy spell 148: alternate 1554"):
        load_spells(curs, [HEAL_LEGACY])


def test_the_table_refuses_an_unknown_edition():
    curs = sqlite3.connect(":memory:").cursor()
    create_spells_table(curs)
    with pytest.raises(sqlite3.IntegrityError):
        curs.execute("INSERT INTO spells VALUES (1, 'premaster', NULL)")


def test_read_spell_files_reads_nested_books(tmp_path):
    book = tmp_path / "spells" / "player_core"
    book.mkdir(parents=True)
    (book / "heal.json").write_text(json.dumps(HEAL))
    assert list(read_spell_files(str(tmp_path))) == [HEAL]
    with pytest.raises(AssertionError, match="JSON Directory doesn't exist"):
        list(read_spell_files(str(tmp_path / "nowhere")))


def test_non_spell_links_in_a_spell_list_are_left_alone(spell_db):
    struct = _creature("remastered", _link("heal", 148))
    item = {"type": "link", "game-obj": "Equipment", "name": "wand", "alt": "wand", "aonid": 148}
    find = struct["stat_block"]["offense"]["offensive_actions"][0]["spells"]["spell_list"][0]
    find["spells"][0]["links"].append(item)
    spell_link_edition_pass(struct)
    assert item["aonid"] == 148
    assert _aonids(struct) == [1554]


def test_finish_creature_runs_the_pass_after_restructure(monkeypatch):
    # Every call in _finish_creature is stubbed, so this runs without the site
    # or a store (CI has neither).
    calls = []
    for name in creatures._finish_creature.__code__.co_names:
        if callable(getattr(creatures, name, None)):
            monkeypatch.setattr(creatures, name, lambda *a, _n=name, **k: calls.append(_n))
    options = type("Options", (), {"skip_schema": True})()
    creatures._finish_creature({"name": "Acolyte", "stat_block": {}}, options)
    i = calls.index("restructure_pass")
    assert calls[i + 1] == "spell_link_edition_pass"


def test_a_new_store_has_the_spells_table(tmp_path):

    conn = create_db(str(tmp_path / "pfsrd2.db"))
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert "spells" in tables


def test_a_creature_without_spell_links_opens_no_store(monkeypatch):
    def no_store(path):
        raise AssertionError("opened the store")

    monkeypatch.setattr(creatures, "get_db_connection", no_store)
    spell_link_edition_pass(_creature("remastered"))


def _keyed(*spells):
    return {(s.get("game-obj", "Spells"), s["aonid"]): s for s in spells}


def test_counterparts_follow_alternate_link_both_ways():
    """PFSRD2-Parser-ow0r: the PM's both-direction rule, for gear now and w2ooe later."""
    light_legacy = [{"name": "light", "aonid": a, "edition": "legacy"} for a in (58, 171)]
    spells = _keyed(HEAL_LEGACY, HEAL, LIGHT, *light_legacy)
    assert counterparts(spells, ("Spells", 148), "remastered") == [("Spells", 1554)]
    assert counterparts(spells, ("Spells", 1554), "legacy") == [("Spells", 148)]
    assert counterparts(spells, ("Spells", 1585), "legacy") == [("Spells", 58), ("Spells", 171)]
    # a record named only by the other edition's alternate_link (a rename)
    renamed = {"name": "x", "aonid": 9, "edition": "legacy"}
    spells = _keyed(renamed, {**HEAL, "alternate_link": {**HEAL["alternate_link"], "aonid": 9}})
    assert counterparts(spells, ("Spells", 9), "remastered") == [("Spells", 1554)]
    # both directions at once: 9 links forward to 1554, and 10 links back to 9
    fwd = {**renamed, "alternate_link": {**HEAL["alternate_link"], "aonid": 1554}}
    back = {"name": "y", "aonid": 10, "edition": "remastered"}
    back["alternate_link"] = {**HEAL["alternate_link"], "aonid": 9}
    spells = _keyed(fwd, back, {**HEAL, "alternate_link": back["alternate_link"]})
    assert counterparts(spells, ("Spells", 9), "remastered") == [("Spells", 10), ("Spells", 1554)]
    # a ritual counts; its own edition is not a counterpart
    wish_ritual = {"game-obj": "Rituals", "name": "wish", "aonid": 125, "edition": "remastered"}
    assert counterparts(
        _keyed(WISH, wish_ritual, WISH_REMASTERED), ("Spells", 377), "remastered"
    ) == [
        ("Rituals", 125),
        ("Spells", 1592),
    ]
    assert counterparts(_keyed(WISH, wish_ritual, WISH_REMASTERED), ("Spells", 377), "legacy") == []


def test_counterparts_go_by_the_records_edition_not_its_label():
    """Some live alternate_type labels are wrong (Spells 2421 -> 1418, both remastered)."""
    mislabelled = {**HEAL, "alternate_link": {**HEAL["alternate_link"], "aonid": 1555}}
    other = {"name": "x", "aonid": 1555, "edition": "remastered"}
    assert counterparts(_keyed(mislabelled, other), ("Spells", 1554), "legacy") == []
    # a link to a record not in the table stops the run
    with pytest.raises(AssertionError, match="alternate_link to no record"):
        counterparts(_keyed(HEAL_LEGACY), ("Spells", 148), "remastered")
    # a record of another edition that names it is no counterpart in this one
    assert counterparts(_keyed(HEAL_LEGACY, HEAL), ("Spells", 1554), "remastered") == []
