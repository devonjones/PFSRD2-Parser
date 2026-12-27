"""A family that loses "any traits that represented its life" loses all of them."""

import pytest

from pfsrd2 import life_traits as lt
from pfsrd2.creatures import trait_pass
from pfsrd2.monster_family import _TRAIT_LISTS, _life_traits_pass

VAMPIRE = (
    "It also loses any traits that represented its life as a living creature, such as human "
    "and humanoid."
)


def _add(name, target=_TRAIT_LISTS[0]):
    return {"target": target, "operation": "add_item", "name": name}


def _family(*changes):
    mf = {"name": "Test", "changes": [{"text": t, "effects": e} for t, e in changes]}
    _life_traits_pass(mf)
    return mf


def _removed(change, target=_TRAIT_LISTS[0]):
    removals = [
        e for e in change["effects"] if e["operation"] == "remove_item" and e["target"] == target
    ]
    assert all(("name" in e) != ("names" in e) for e in removals)
    names = [n for e in removals for n in e.get("names", [e.get("name")])]
    assert len(names) == len(set(names))
    return set(names)


@pytest.mark.parametrize(
    "text",
    [
        VAMPIRE,
        "They lose any abilities that come from being a living creature and any traits that "
        "represent their life, such as human and humanoid.",
        "They lose any traits that represent their former life, such as human and humanoid.",
        "It also loses any traits that represented its life prior to the transformation.",
        "Remove any traits that represent its life, such as animal or humanoid.",
        "If the base creature has any abilities or traits that come from it being a living, "
        "corporeal creature, it loses them.",
        "You can turn an existing living creature into a phantom by trading their usual traits for "
        "the ethereal, incorporeal, and spirit traits.",
    ],
)
def test_each_printed_wording_removes_every_life_trait_from_both_lists(text):
    (change,) = _family((text, []))["changes"]
    for target in _TRAIT_LISTS:
        assert _removed(change, target) == lt.life_traits()
    assert change["change_category"] == "traits"


def test_human_and_humanoid_are_single_removals_for_engines_without_names():
    (change,) = _family((VAMPIRE, []))["changes"]
    effects = change["effects"]
    types, badges = _TRAIT_LISTS
    assert [(e["target"], e["name"]) for e in effects if "name" in e] == [
        (types, "Human"),
        (badges, "Human"),
        (types, "Humanoid"),
        (badges, "Humanoid"),
    ]
    lists = [e["names"] for e in effects if "names" in e]
    assert lists == [sorted(lt.life_traits() - {"Human", "Humanoid"})] * 2


def test_a_family_that_gives_humanoid_keeps_it():
    mf = _family(("They become humanoid.", [_add("Humanoid")]), (VAMPIRE, []))
    assert _removed(mf["changes"][1]) == lt.life_traits() - {"Humanoid"}


def test_types_ancestries_and_kinds_go_and_states_stay():
    (change,) = _family((VAMPIRE, []))["changes"]
    gone = _removed(change)
    assert {"Human", "Elf", "Humanoid", "Dragon", "Construct", "Troll", "Demon"} <= gone
    states = {"Undead", "Amphibious", "Fire", "Unholy", "Dream", "Werecreature", "Spirit"}
    assert not gone & states


def test_a_trait_the_family_gives_stays_whichever_change_gives_it():
    option = {"name": "Plant", "effects": [_add("Plant")]}
    pick = {
        "target": _TRAIT_LISTS[0],
        "operation": "select",
        "selection": {"type": "select", "options": [option]},
    }
    badge = {"target": _TRAIT_LISTS[1], "operation": "add_item", "item": {"name": "Construct"}}
    mf = _family(("It gains traits.", [_add("Aberration")]), (VAMPIRE, []), ("", [pick, badge]))
    kept = {"Aberration", "Plant", "Construct"}
    assert _removed(mf["changes"][1]) == lt.life_traits() - kept


@pytest.mark.parametrize(
    "gives, given, loses",
    [
        (
            "It gains the aberration and swarm traits and usually remains evil.",
            ["Aberration", "Swarm"],
            "A worm that walks loses any abilities that came from its previous physical form and "
            "any traits that represent its life, such as human and humanoid.",
        ),
        (
            "They gain the construct trait.",
            ["Construct"],
            "It also loses any traits that represented its life prior to the transformation, such "
            "as human or humanoid.",
        ),
        (
            "A swarm strider gains the aberration and swarm traits.",
            ["Aberration", "Swarm"],
            "They lose any traits that represent their former life, such as human and humanoid, "
            "though they usually remain the same size, keep the same items, and use the same "
            "weapons as they did before their rebirth.",
        ),
    ],
)
def test_each_family_that_gives_a_life_trait_keeps_it(gives, given, loses):
    mf = _family((gives, [_add(n, t) for n in given for t in _TRAIT_LISTS]), (loses, []))
    for target in _TRAIT_LISTS:
        assert _removed(mf["changes"][1], target) == lt.life_traits() - set(given)


def _remove(name, target=_TRAIT_LISTS[0]):
    return {"target": target, "operation": "remove_item", "name": name}


def test_the_stores_two_removals_are_replaced_and_its_other_effects_kept():
    old, ability = _remove("Human"), _remove("Slow", "$.defense.automatic_abilities")
    # an ability that shares a life trait's name does not keep the trait
    dragon = _add("Dragon", "$.defense.automatic_abilities")
    (change,) = _family((VAMPIRE, [old, _add("Rare"), ability, dragon, old]))["changes"]
    assert change["effects"][:3] == [_add("Rare"), ability, dragon]
    assert _removed(change) == lt.life_traits()


def test_a_stored_removal_of_another_trait_fails():
    with pytest.raises(AssertionError, match="also removes 'Mindless'"):
        _family((VAMPIRE + " It also loses the mindless trait.", [_remove("Mindless")]))


def test_a_change_with_markup_a_category_and_no_effects():
    change = {"text": VAMPIRE.replace("traits", "<i>traits</i>"), "change_category": "combat_stats"}
    _life_traits_pass({"name": "Test", "changes": [change]})
    assert _removed(change) == lt.life_traits()
    assert change["change_category"] == "combat_stats"


def test_sporeborn_loses_its_languages_too():
    text = (
        "Remove any traits that represent its life, such as animal or humanoid, as well as all "
        "languages, including telepathy."
    )
    (change,) = _family((text, [_add("Fungus", t) for t in _TRAIT_LISTS]))["changes"]
    assert _removed(change) == lt.life_traits() - {"Fungus"}
    assert change["effects"][-1] == {
        "target": "$.statistics.languages",
        "operation": "replace",
        "value": {"type": "stat_block_section", "subtype": "languages"},
        "conditional": "$.statistics.languages != null",
    }
    (plain,) = _family((VAMPIRE, []))["changes"]
    assert not any("languages" in e["target"] for e in plain["effects"])


def test_becoming_a_phantom_does_not_remove_phantom():
    change = {"text": VAMPIRE, "effects": []}
    _life_traits_pass({"name": "Phantom", "changes": [change]})
    for target in _TRAIT_LISTS:
        assert _removed(change, target) == lt.life_traits() - {"Phantom"}


@pytest.mark.parametrize("place", ["sections", "subtypes"])
def test_the_sentence_outside_the_changes_fails(place):
    inner = {"text": VAMPIRE}
    mf = {"name": "Test", "changes": [], place: [{"name": "Ghost", "changes": [inner]}]}
    with pytest.raises(AssertionError, match="outside its changes"):
        _life_traits_pass(mf)


def test_a_family_without_changes_passes():
    _life_traits_pass({"name": "Test"})


def test_a_family_that_names_no_trait_removes_none():
    (change,) = _family(("The ravener gains the undead trait.", [_add("Undead")]))["changes"]
    assert change["effects"] == [_add("Undead")]


@pytest.mark.parametrize(
    "text",
    [
        "It loses the traits it had in life.",
        "It loses all living creature traits, such as human and humanoid.",
        "Traits that represented its life are lost.",
        "It loses any trait representing its life.",
        VAMPIRE + " It forgets all languages and telepathy.",
    ],
)
def test_new_wording_about_life_traits_fails_loudly(text):
    with pytest.raises(AssertionError, match="new wording"):
        _family((text, []))


def _creature(*traits):
    size = {"name": "Medium", "classes": ["size"]}
    rows = [size, *({"name": n, "classes": [c]} for n, c in traits)]
    return {"stat_block": {"creature_type": {"traits": rows}}}


@pytest.mark.parametrize("trait_class", ["creature_type", "trait"])
def test_a_creatures_new_trait_stops_the_parse(trait_class):
    with pytest.raises(AssertionError, match="New traits .'Snailfolk'.*life_traits.json"):
        trait_pass(_creature(("Humanoid", "creature_type"), ("Snailfolk", trait_class)))


def test_a_creatures_known_traits_pass():
    struct = _creature(("Humanoid", "creature_type"), ("Elf", "trait"), ("Fire", "trait"))
    trait_pass(struct)
    assert struct["stat_block"]["creature_type"]["creature_types"] == ["Humanoid", "Elf", "Fire"]


def test_a_trait_in_both_lists_fails(monkeypatch):
    monkeypatch.setattr(lt, "get_data", lambda _: {"life": ["Elf"], "keep": ["Elf", "Fire"]})
    with pytest.raises(AssertionError, match="both lists.*Elf"):
        lt._lists.__wrapped__()
