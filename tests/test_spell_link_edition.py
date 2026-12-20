"""A remastered creature's spell-list links move to the remastered spell
(PFSRD2-Parser-dzgy)."""

import contextlib
import sqlite3

import pytest

import pfsrd2.creatures as creatures
from pfsrd2.creatures import spell_link_edition_pass
from pfsrd2.sql import dict_factory
from pfsrd2.sql.spells import create_spells_table, load_spells, spell_row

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
    "aonid": 365,
    "edition": "legacy",
    "alternate_link": [
        {"game-obj": "Rituals", "aonid": 125, "alternate_type": "remastered"},
        {"game-obj": "Spells", "aonid": 1592, "alternate_type": "remastered"},
    ],
}
LIGHT = {
    "name": "light",
    "aonid": 1600,
    "edition": "remastered",
    "alternate_link": [
        {"game-obj": "Spells", "aonid": 171, "alternate_type": "legacy"},
        {"game-obj": "Spells", "aonid": 58, "alternate_type": "legacy"},
    ],
}
SHIELD_LEGACY = {"name": "shield", "aonid": 280, "edition": "legacy"}


@pytest.fixture
def spell_db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = dict_factory
    curs = conn.cursor()
    create_spells_table(curs)
    load_spells(curs, [HEAL_LEGACY, HEAL, WISH, SHIELD_LEGACY])
    monkeypatch.setattr(creatures, "get_db_path", lambda name: name)
    monkeypatch.setattr(creatures, "get_db_connection", lambda path: contextlib.nullcontext(conn))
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
    assert spell_row(WISH) == (365, "legacy", 1592)
    assert spell_row(HEAL_LEGACY) == (148, "legacy", 1554)
    assert spell_row(SHIELD_LEGACY) == (280, "legacy", None)


def test_a_remastered_spell_may_fold_several_legacy_spells():
    assert spell_row(LIGHT) == (1600, "remastered", 171)


def test_a_legacy_spell_with_two_remastered_spells_fails():
    two = dict(SHIELD_LEGACY, alternate_link=LIGHT["alternate_link"])
    two["alternate_link"] = [dict(a, alternate_type="remastered") for a in two["alternate_link"]]
    with pytest.raises(AssertionError, match="several remastered spells"):
        spell_row(two)


def test_reprint_copies_of_one_aonid_must_agree():
    curs = sqlite3.connect(":memory:").cursor()
    create_spells_table(curs)
    assert load_spells(curs, [HEAL_LEGACY, HEAL_LEGACY, HEAL]) == 2
    with pytest.raises(AssertionError, match="aonid 148"):
        load_spells(curs, [HEAL_LEGACY, dict(HEAL_LEGACY, alternate_link=None)])


def test_remastered_creature_moves_legacy_links(spell_db):
    struct = _creature("remastered", _link("heal", 148), _link("wish", 365))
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
