"""Bestiary 2 and 3 dragons: spellcasters and Change Shape (PFSRD2-Parser-7m5a)."""

import pytest

from pfsrd2.monster_family import _dragon_options_pass

_PRIMAL = (
    "To make a primal dragon spellcaster, remove the dragon\u2019s Draconic Frenzy and Draconic "
    "Momentum abilities and give it the spells outlined in its sidebar. You can swap out any "
    "number of these with other primal spells, provided you keep the same number of spells for "
    "each level. You might also want to increase the dragon\u2019s Wisdom or Charisma modifier by "
    "1 or 2 to reflect their mastery of magic."
)
_IMPERIAL = (
    "To make an imperial dragon spellcaster, remove the dragon's Coiling Frenzy and Draconic "
    "Momentum abilities and give them the spells outlined in their sidebar. You can swap any "
    "number of these spells with others from the same tradition, provided you keep the same number "
    "of spells for each level. You might also want to increase the dragon's Intelligence, Wisdom, "
    "or Charisma modifier by 1 or 2 to reflect their mastery of magic."
)
_SHAPE = (
    "The vast majority of them have the following ability, with the tradition trait matching the "
    "dragon's innate spells:"
)


def _age(i, name, kind, spells):
    ranks = [
        {"level": i + 1, "spells": [{"name": f"spell {i}", "links": []}]},
        {"level": i + 1, "cantrips": True, "spells": [{"name": "daze", "links": []}]},
    ]
    block = {"name": spells, "saving_throw": {"dc": 20 + i}, "spell_list": ranks}
    if i:
        block["notes"] = [f"as {('young', 'adult')[i - 1]} {kind.lower()} dragon"]
    return {"name": name, "spells": [block]}


def _page(aonid, kind, rule, text, spells, ages):
    sections = [
        {"name": f"{kind} Dragon Spellcasters", "text": f"{kind} dragons tend to cast these."},
        *[_age(i, age, kind, spells) for i, age in enumerate(ages)],
        {"name": rule, "text": text},
    ]
    return {"aonid": aonid, "sections": sections, "monster_family": {"name": f"Dragon, {kind}"}}


def _brine():
    ages = ("Young", "Adult", "Ancient")
    rule = "Primal Dragon Spellcasters"
    return _page(175, "Brine", rule, _PRIMAL, "Primal Prepared Spells", ages)


def _imperial(aonid=231, kind="Underworld", spells="Prepared Arcane Spells"):
    ages = [f"{age} {kind} Dragon" for age in ("Young", "Adult", "Ancient")]
    page = _page(aonid, kind, "Imperial Dragon Spellcasters", _IMPERIAL, spells, ages)
    traits = [{"name": name} for name in ("concentrate", "polymorph", "transmutation")]
    shape = {
        "name": "Change Shape",
        "ability_category": "offensive",
        "action_type": {"name": "One Action"},
        "traits": traits,
    }
    page["sections"].append(
        {"name": "Shape-Changing Dragons", "text": _SHAPE, "abilities": [shape]}
    )
    return page


def _selections(page):
    _dragon_options_pass(page)
    return [c["effects"][0]["selection"] for c in page["monster_family"]["changes"]]


def _names(selection):
    return [option["name"] for option in selection["options"]]


def _spells(option):
    (block,) = [e["item"]["spells"] for e in option["effects"] if "item" in e]
    return [s["name"] for ranks in block["spell_list"] for s in ranks["spells"]]


def test_a_primal_dragon_offers_three_ages_and_an_attribute():
    casters, attribute = _selections(_brine())
    ages = ("Young", "Adult", "Ancient")
    assert _names(casters) == [f"Spellcaster: {age} Brine Dragon" for age in ages]
    assert _names(attribute) == ["Wisdom +1", "Wisdom +2", "Charisma +1", "Charisma +2"]
    young, _, ancient = casters["options"]
    assert [e["name"] for e in young["effects"][:2]] == ["Draconic Frenzy", "Draconic Momentum"]
    assert _spells(young) == ["spell 0", "daze"]
    assert _spells(ancient) == ["spell 2", "spell 1", "spell 0", "daze"]
    assert {(s["min"], s["max"]) for s in (casters, attribute)} == {(0, 1)}


def test_an_imperial_dragon_gives_up_coiling_frenzy_and_offers_change_shape():
    page = _imperial()
    casters, shape, attribute = _selections(page)
    for option in casters["options"]:
        assert [e["name"] for e in option["effects"][:2]] == ["Coiling Frenzy", "Draconic Momentum"]
    assert _names(shape) == ["Change Shape"]
    assert (shape["min"], shape["max"]) == (0, 1)
    assert _names(attribute)[::2] == ["Intelligence +1", "Wisdom +1", "Charisma +1"]


@pytest.mark.parametrize(
    ("aonid", "kind", "spells", "tradition", "trait"),
    [
        (227, "Forest", "Primal Prepared Spells", "primal", 134),
        (228, "Sea", "Arcane Prepared Spells", "arcane", 11),
        (229, "Sky", "Divine Prepared Spells", "divine", 48),
        (230, "Sovereign", "Occult Prepared Spells", "occult", 120),
        (231, "Underworld", "Prepared Arcane Spells", "arcane", 11),
    ],
)
def test_change_shape_has_the_trait_of_the_dragons_tradition(aonid, kind, spells, tradition, trait):
    page = _imperial(aonid, kind, spells)
    (option,) = _selections(page)[1]["options"]
    traits = option["effects"][0]["item"]["traits"]
    assert [t["name"] for t in traits] == sorted(
        ["concentrate", "polymorph", "transmutation", tradition]
    )
    assert [t["link"]["aonid"] for t in traits if "link" in t] == [trait]
    # The page keeps the ability as printed
    assert len(page["sections"][-1]["abilities"][0]["traits"]) == 3


def test_a_primal_dragon_that_prints_change_shape_fails():
    page = _brine()
    page["sections"].append(_imperial()["sections"][-1])
    with pytest.raises(AssertionError, match="now prints Change Shape"):
        _dragon_options_pass(page)


def test_spell_lists_of_two_traditions_fail():
    page = _imperial()
    page["sections"][1]["spells"][0]["name"] = "Occult Prepared Spells"
    with pytest.raises(ValueError, match="too many values"):
        _dragon_options_pass(page)


@pytest.mark.parametrize("make", [_brine, _imperial])
def test_an_age_that_is_missing_fails(make):
    page = make()
    del page["sections"][3]
    with pytest.raises(AssertionError, match="spell lists for"):
        _dragon_options_pass(page)


@pytest.mark.parametrize("aonid", [174, 180, 226, 232])
def test_the_pages_next_to_them_offer_nothing(aonid):
    page = {**_imperial(), "aonid": aonid}
    _dragon_options_pass(page)
    assert "changes" not in page["monster_family"]
