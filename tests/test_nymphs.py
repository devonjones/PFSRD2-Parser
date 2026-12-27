"""A nymph queen loses her ward's ability and gains a druid's spells (PFSRD2-Parser-i48u.10)."""

import pytest

from pfsrd2.monster_family import _DRUID_SPELLS, _LOSES_WARD, _nymph_queen_pass
from pfsrd2.nymphs import check_ward_abilities


def _struct(name="Nymph", ward=_LOSES_WARD, spells=_DRUID_SPELLS):
    change = {"text": f"Nymph queens {ward} (such as a dryad's tree dependent ability)."}
    return {
        "monster_family": {"name": name, "changes": [change]},
        "sections": [{"name": "Nymph Queens", "sections": [{"text": f"A queen. {spells} More."}]}],
    }


def test_queen_loses_each_ward_ability_by_its_own_name():
    struct = _struct()
    _nymph_queen_pass(struct)
    effects = struct["monster_family"]["changes"][0]["effects"]
    assert {e["operation"] for e in effects} == {"remove_item"}
    assert [(e["name"], e["target"]) for e in effects] == [
        ("Tree Dependent", "$.defense.automatic_abilities"),
        ("Water Dependent", "$.defense.automatic_abilities"),
        ("Sunset Dependent", "$.defense.automatic_abilities"),
        ("Cavern Dependent", "$.defense.automatic_abilities"),
        ("Solstice Dependent", "$.defense.automatic_abilities"),
        ("Starlight Dependent", "$.defense.automatic_abilities"),
        ("Ocean Dependency", "$.interaction_abilities"),
    ]


def test_queen_gains_the_printed_druid_spells_as_an_ability():
    struct = _struct()
    _nymph_queen_pass(struct)
    change = struct["monster_family"]["changes"][-1]
    (effect,) = change["effects"]
    assert change["text"] == _DRUID_SPELLS
    assert effect["target"] == "$.offense.offensive_actions"
    assert effect["item"]["name"] == "Primal Prepared Spells"
    assert effect["item"]["text"] == "She gains primal prepared spells as a druid of her level."


@pytest.mark.parametrize(
    "struct",
    [
        _struct(ward="keep their wards"),
        _struct(spells="She casts spells."),
        _struct(name="Dryad"),
    ],
)
def test_other_wording_or_another_family_fails(struct):
    with pytest.raises(AssertionError, match="druid spell sentences"):
        _nymph_queen_pass(struct)


def test_another_family_is_left_alone():
    struct = _struct(name="Ghoul", ward="eat", spells="")
    before = repr(struct)
    _nymph_queen_pass(struct)
    assert repr(struct) == before


def _creature(name, category="automatic", types=("Fey", "Nymph")):
    lists = {"automatic": [], "interaction": []}
    lists[category] = [{"name": name}, {"name": "Tied to the Land"}, {}]
    return {
        "name": "Test",
        "creature_type": {"creature_types": list(types)},
        "defense": {"automatic_abilities": lists["automatic"]},
        "offense": {},
        "interaction_abilities": lists["interaction"],
    }


@pytest.mark.parametrize(
    "creature",
    [
        _creature("Tree Dependent"),
        _creature("Ocean Dependency", "interaction"),
        _creature("Woodland Dependent", types=("Fey",)),
    ],
)
def test_known_wards_and_other_creatures_pass(creature):
    check_ward_abilities(creature)


@pytest.mark.parametrize(
    "creature",
    [
        _creature("Glacier Dependent"),
        _creature("Glacier Dependency"),
        _creature("Glacier Dependence"),
        _creature("Tree Dependent", "interaction"),
    ],
)
def test_a_nymph_with_an_unlisted_ward_fails(creature):
    with pytest.raises(AssertionError, match="WARD_ABILITIES"):
        check_ward_abilities(creature)
