"""The inline family section is dropped by a mark set while its heading still
holds the MonsterFamilies link, not by name: a creature named like its family
(Troll) has its own description under the same name (PFSRD2-Parser-9p45)."""

import contextlib
import sqlite3

import pytest

import pfsrd2.creatures as creatures
from pfsrd2.creatures import (
    FAMILY_SECTION_MARK,
    _mark_family_section,
    monster_family_db_pass,
    restructure_creature_pass,
)


def _section(name, **extra):
    return {"name": name, "type": "section", "text": "t", "sections": [], **extra}


def _creature(sections, family_aonid=96):
    ct = {"family": {"name": "Troll", "link": {"aonid": family_aonid}}}
    return {"edition": "legacy", "stat_block": {"creature_type": ct}, "sections": sections}


def _family_db(monkeypatch, family):
    monkeypatch.setattr(creatures, "get_db_path", lambda name: name)
    monkeypatch.setattr(
        creatures,
        "get_db_connection",
        lambda path: contextlib.nullcontext(sqlite3.connect(":memory:")),
    )
    monkeypatch.setattr(
        creatures, "_fetch_edition_matched_family", lambda curs, struct, aonid: family
    )


@pytest.fixture
def family_db(monkeypatch):
    _family_db(monkeypatch, {"name": "Troll", "edition": "legacy", "schema_version": 1})


def test_marks_only_a_heading_that_is_one_family_link():
    family = _section('<a aonid="96" game-obj="MonsterFamilies">Troll</a>')
    own = _section('<a aonid="395" game-obj="Monsters">Troll</a>')
    plain = _section("Troll")
    mixed = _section('All Monsters in "<a aonid="96" game-obj="MonsterFamilies">Troll</a>"')
    for s in (family, own, plain, mixed):
        _mark_family_section(s)
    assert family[FAMILY_SECTION_MARK] == 96
    assert all(FAMILY_SECTION_MARK not in s for s in (own, plain, mixed))


def test_a_creature_named_like_its_family_keeps_its_own_section(family_db):
    own = _section("Troll", sections=[_section("Troll Augurs")])
    family = _section("Troll", **{FAMILY_SECTION_MARK: 96})
    struct = _creature([own, family])
    monster_family_db_pass(struct)
    assert struct["sections"] == [own]
    assert own["sections"][0]["name"] == "Troll Augurs"
    assert struct["stat_block"]["creature_type"]["family"]["name"] == "Troll"


def test_a_family_section_for_another_family_fails(family_db):
    struct = _creature([_section("Troll", **{FAMILY_SECTION_MARK: 49})])
    with pytest.raises(AssertionError, match="Family section 49 is not family 96"):
        monster_family_db_pass(struct)


def test_the_mark_is_stripped_when_there_is_no_family():
    family = _section("Failed Prophet", **{FAMILY_SECTION_MARK: 563})
    struct = {"stat_block": {"creature_type": {}}, "sections": [family]}
    monster_family_db_pass(struct)
    assert struct["sections"] == [family]
    assert FAMILY_SECTION_MARK not in family


def test_restructure_marks_the_family_heading():
    stat_block = {"name": "Troll", "subname": "Creature 5", "type": "section", "sections": []}
    own = _section('<a aonid="395" game-obj="Monsters">Troll</a>')
    family = _section('<a aonid="96" game-obj="MonsterFamilies">Troll</a>')
    restructure_creature_pass([stat_block, own, family], "creature", "legacy", None)
    assert family[FAMILY_SECTION_MARK] == 96
    assert FAMILY_SECTION_MARK not in own


def test_two_family_sections_fail():
    marked = [_section("Troll", **{FAMILY_SECTION_MARK: 96}) for _ in range(2)]
    with pytest.raises(AssertionError, match="More than one family section"):
        monster_family_db_pass(_creature(marked))


@pytest.mark.parametrize(
    "struct",
    [
        {"sections": []},
        {
            "stat_block": {"creature_type": {"family": {"name": "Troll", "link": {}}}},
            "sections": [],
        },
    ],
    ids=["no stat block", "no family aonid"],
)
def test_the_mark_is_stripped_on_early_returns(struct):
    family = _section("Troll", **{FAMILY_SECTION_MARK: 96})
    struct["sections"].append(family)
    monster_family_db_pass(struct)
    assert struct["sections"] == [family]
    assert FAMILY_SECTION_MARK not in family


def test_a_family_section_whose_family_is_not_in_the_db_fails(monkeypatch):
    _family_db(monkeypatch, None)
    family = _section("Troll", **{FAMILY_SECTION_MARK: 96})
    with pytest.raises(
        AssertionError, match="Family 96 has a section on the page but is not in pfsrd2.db"
    ):
        monster_family_db_pass(_creature([family]))
