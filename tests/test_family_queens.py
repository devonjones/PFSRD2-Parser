"""The levels that make a nymph a nymph queen (PFSRD2-Parser-plug)."""

import re

import pytest

from pfsrd2.family_picks import family_picks_pass

_ACTIONS = "$.offense.offensive_actions[*]"
_LEVEL = "$.creature_type.level"
_DAMAGE = f"{_ACTIONS}.attack.damage"
_ORDINARY = range(1, 10)  # the levels of the ordinary nymphs in print
_RISES = range(6, 11)

# Row by row: AC, save, Perception, skill, highest and lowest Hit Points, Strike attack, average
# Strike damage, spell DC. Hit Points are the low ones, the rest the moderate ones.
# Gamemastery Guide p. 60-66, GM Core p. 115-121
_TABLE = {
    1: (15, 7, 7, 6, 16, 14, 7, 5, 14),
    2: (17, 8, 8, 7, 25, 21, 9, 8, 15),
    3: (18, 9, 9, 9, 37, 31, 10, 10, 17),
    4: (20, 11, 11, 10, 48, 42, 12, 12, 18),
    5: (21, 12, 12, 12, 59, 53, 13, 13, 19),
    6: (23, 14, 14, 13, 75, 67, 15, 15, 21),
    7: (24, 15, 15, 15, 90, 82, 16, 17, 22),
    8: (26, 16, 16, 16, 105, 97, 18, 18, 23),
    9: (27, 18, 18, 18, 120, 112, 19, 20, 25),
    10: (29, 19, 19, 19, 135, 127, 21, 22, 26),
    11: (30, 21, 21, 21, 150, 142, 22, 23, 27),
    12: (32, 22, 22, 22, 165, 157, 24, 25, 29),
    13: (33, 23, 23, 24, 180, 172, 25, 27, 30),
    14: (35, 25, 25, 25, 195, 187, 27, 28, 31),
    15: (36, 26, 26, 27, 210, 202, 28, 30, 33),
    16: (38, 28, 28, 28, 225, 217, 30, 31, 34),
    17: (39, 29, 29, 30, 240, 232, 31, 32, 35),
    18: (41, 30, 30, 31, 255, 247, 33, 33, 37),
    19: (42, 32, 32, 33, 270, 262, 34, 35, 38),
}


def _numbers(level):
    ac, save, perception, skill, high, low, attack, damage, dc = _TABLE[level]
    return {
        "$.defense.ac.value": ac,
        "$.defense.hitpoints[*].hp": (high + low) // 2,
        "$.defense.saves.fort.value": save,
        "$.defense.saves.ref.value": save,
        "$.defense.saves.will.value": save,
        "$.senses.perception.value": perception,
        "$.statistics.skills[*].value": skill,
        f"{_ACTIONS}.attack.bonus.bonuses": attack,
        f"{_ACTIONS}.spells.spell_attack": dc,
        f"{_ACTIONS}.spells.saving_throw.dc": dc,
        f"{_ACTIONS}.ability.saving_throw[*].dc": dc,
        "$.defense.automatic_abilities[*].saving_throw[*].dc": dc,
        "$.defense.reactive_abilities[*].saving_throw[*].dc": dc,
        "$.interaction_abilities[*].saving_throw[*].dc": dc,
        _DAMAGE: damage,
        _LEVEL: level,
    }


def _select(aonid):
    """The pick on the family's page: Bestiary p. 246 or Monster Core p. 244."""
    beauty = {77: "Nymph’s Beauty", 449: "Nymph's Beauty"}[aonid]
    names = ("Tied to the Land", beauty, "Change Shape", "Focus Beauty", "Inspiration")
    text = (
        "A nymph queen is 6 to 10 levels higher than an ordinary nymph of the same type, with "
        "enhanced numerical statistics and improved Strikes to match. A nymph queen's ward is a "
        "significant region."
    )
    section = {"name": "Nymph Queen Abilities", "text": text}
    section["abilities"] = [{"name": n, "text": "It does."} for n in names]
    struct = {
        "name": "Nymph",
        "aonid": aonid,
        "edition": {77: "legacy", 449: "remastered"}[aonid],
        "sections": [section],
        "monster_family": {"name": "Nymph"},
    }
    family_picks_pass(struct)
    (change,) = struct["monster_family"]["changes"]
    (select,) = change["effects"]
    return select


def _effects(rise):
    (option,) = [o for o in _select(449)["selection"]["options"] if o["name"] == f"+{rise} levels"]
    return option["effects"]


def _applies(effect, level):
    parts = effect["conditional"].split(" && ")
    bounds = [re.fullmatch(r"\$\.creature_type\.level (>=|<=) (-?\d+)", p).groups() for p in parts]
    return all(level >= int(n) if sign == ">=" else level <= int(n) for sign, n in bounds)


@pytest.mark.parametrize("aonid", [77, 449])
def test_a_queen_is_one_of_five_levels_and_none_by_default(aonid):
    select = _select(aonid)
    selection = select["selection"]
    assert [o["name"] for o in selection["options"]] == [f"+{n} levels" for n in _RISES]
    assert (selection["min"], selection["max"]) == (0, 1)
    assert [level for level in range(-1, 26) if _applies(select, level)] == list(_ORDINARY)


@pytest.mark.parametrize("rise", _RISES)
@pytest.mark.parametrize("level", _ORDINARY)
def test_each_number_rises_once_and_as_the_table_does(level, rise):
    now, then = _numbers(level), _numbers(level + rise)
    rises = [
        (e["target"], int(e["item"]["formula"]) if e["target"] == _DAMAGE else e["value"])
        for e in _effects(rise)
        if _applies(e, level)
    ]
    assert sorted(rises) == sorted((target, then[target] - now[target]) for target in now)


@pytest.mark.parametrize("rise", _RISES)
def test_the_level_rises_last_because_the_others_read_it(rise):
    *others, last = _effects(rise)
    assert last["target"] == _LEVEL
    assert _LEVEL not in {e["target"] for e in others}


@pytest.mark.parametrize("rise", _RISES)
@pytest.mark.parametrize("level", [-1, 0, 10, 25])
def test_nothing_changes_at_a_level_that_no_ordinary_nymph_has(level, rise):
    assert not [e for e in _effects(rise) if _applies(e, level)]


def test_the_damage_is_a_bonus_on_each_strike():
    (first, *_) = [e for e in _effects(6) if e["target"] == _DAMAGE]
    assert first["operation"] == "add_item"
    assert first["item"] == {
        "type": "stat_block_section",
        "subtype": "attack_damage",
        "formula": "+12",
        "notes": "Nymph Queen",
    }
    assert {e["operation"] for e in _effects(6) if e["target"] != _DAMAGE} == {"adjustment"}
