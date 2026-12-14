"""Family stat-line grants become changes, not abilities (PFSRD2-Parser-s4r5).

A family's ability section prints "Immunities bleed, poison" in the same bold
format as an ability. Left as an ability, applying the family would hand the
creature a fake automatic ability named "Immunities".
"""

import pytest

from pfsrd2.monster_family import (
    _attach_grant_changes,
    _consolidate_creation_changes,
    _grant_change,
    _lift_stat_line_grants,
)


def _ability(name, text):
    return {"type": "stat_block_section", "subtype": "ability", "name": name, "text": text}


def _section(name, abilities, sections=()):
    return {"name": name, "text": "", "abilities": abilities, "sections": list(sections)}


def _family(*sections):
    return {"name": "Lich", "sections": list(sections), "monster_family": {}}


def _effects(change):
    return [(e["target"], e["operation"], e["item"]) for e in change.get("effects", [])]


def test_list_immunities_become_add_item_effects_on_hitpoints():
    change = _grant_change(_ability("Immunities", "bleed, death effects, poison"))
    assert change["change_category"] == "immunities"
    assert change["text"] == "<b>Immunities</b> bleed, death effects, poison"
    assert [(t, o, i["name"]) for t, o, i in _effects(change)] == [
        ("$.defense.hitpoints[*].immunities", "add_item", "bleed"),
        ("$.defense.hitpoints[*].immunities", "add_item", "death effects"),
        ("$.defense.hitpoints[*].immunities", "add_item", "poison"),
    ]
    assert all(i["subtype"] == "immunity" and "value" not in i for _, _, i in _effects(change))


def test_list_resistances_carry_value_and_modifier():
    change = _grant_change(
        _ability("Resistances", "cold 10, physical 10 (except magical bludgeoning)")
    )
    items = [i for _, _, i in _effects(change)]
    assert [(i["name"], i["value"], i["subtype"]) for i in items] == [
        ("cold", 10, "resistance"),
        ("physical", 10, "resistance"),
    ]
    assert items[1]["modifiers"][0]["name"] == "except magical bludgeoning"
    assert {t for t, _, _ in _effects(change)} == {"$.defense.hitpoints[*].resistances"}


@pytest.mark.parametrize(
    "label, text",
    [
        ("Resistances", "The vampire resists all physical damage except magical silver."),
        ("Resistances", "resistance 2 to physical, increasing to 5 at 5th level"),
        ("Weaknesses", "weakness 2 to area damage, increasing to 5 at 5th level"),
        ("Immunities", "bleed, poison, plus one energy type (same type as its weapon)"),
        ("Immunities", "All worms that walk have immunity to disease and poison."),
    ],
)
def test_prose_and_level_scaling_lines_stay_text_only(label, text):
    change = _grant_change(_ability(label, text))
    assert "effects" not in change
    assert change["text"] == f"<b>{label}</b> {text}"


@pytest.mark.parametrize(
    "label, category",
    [("Saving Throws", "combat_stats"), ("Senses", "senses"), ("Speed", "speed")],
)
def test_non_protection_grants_are_text_only_with_their_category(label, category):
    # No period, so only the protection check keeps it off the list parser.
    change = _grant_change(_ability(label, "burrow 20 feet, tremorsense 30 feet"))
    assert change["change_category"] == category
    assert "effects" not in change


def test_a_list_resistance_without_a_value_fails_loudly():
    with pytest.raises(AssertionError):
        _grant_change(_ability("Resistances", "cold, fire"))


def test_grants_leave_abilities_and_ride_on_their_sections_subtype():
    struct = _family(
        _section(
            "Lich Abilities",
            [_ability("Immunities", "bleed, poison"), _ability("Drain Soul", "It drains.")],
        )
    )
    _lift_stat_line_grants(struct)
    assert [a["name"] for a in struct["sections"][0]["abilities"]] == ["Drain Soul"]
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    (subtype,) = struct["monster_family"]["subtypes"]
    assert [c["change_category"] for c in subtype["changes"]] == ["abilities", "immunities"]
    assert "_grants" not in subtype


def test_a_section_of_only_grants_still_forms_a_subtype():
    struct = _family(_section("Basic Vampire", [_ability("Immunities", "poison")]))
    _lift_stat_line_grants(struct)
    assert "abilities" not in struct["sections"][0]
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    (subtype,) = struct["monster_family"]["subtypes"]
    assert subtype["name"] == "Basic Vampire"
    assert [c["change_category"] for c in subtype["changes"]] == ["immunities"]


def test_grants_in_a_subsection_reach_that_subsections_subtype():
    struct = _family(
        {
            "name": "Creating a Vampire",
            "text": "",
            "sections": [_section("True Vampire", [_ability("Weaknesses", "fire 10")])],
        }
    )
    _lift_stat_line_grants(struct)
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    (subtype,) = struct["monster_family"]["subtypes"]
    assert subtype["name"] == "True Vampire"
    (change,) = subtype["changes"]
    assert [(i["name"], i["value"]) for _, _, i in _effects(change)] == [("fire", 10)]


def test_failed_prophets_singular_weakness_label_is_a_grant_too():
    change = _grant_change(_ability("Weakness", "spirit 10; this weakness increases to 15"))
    assert change["change_category"] == "weaknesses"
    assert "effects" not in change


def test_an_empty_grant_line_fails_loudly():
    with pytest.raises(AssertionError, match="nothing after the label"):
        _grant_change(_ability("Speed", "  "))


def test_the_grant_lines_links_travel_with_the_change():
    link = {"type": "link", "name": "poison", "game-obj": "Traits", "aonid": 669}
    change = _grant_change({**_ability("Immunities", "poison"), "links": [link]})
    assert change["links"] == [link]


def test_a_capitalised_list_entry_fails_loudly():
    with pytest.raises(AssertionError, match="unexpected entry"):
        _grant_change(_ability("Immunities", "bleed, Poison"))


def test_a_grant_left_unattached_fails_loudly():
    struct = _family()
    struct["monster_family"]["changes"] = [{"_grants": []}]
    with pytest.raises(AssertionError, match="was not attached"):
        _attach_grant_changes(struct)


def test_grants_reach_a_nested_subtype():
    struct = _family(
        _section(
            "Vampire Abilities",
            [_ability("Drain", "It drains.")],
            [_section("True Vampire", [_ability("Immunities", "poison")])],
        )
    )
    _lift_stat_line_grants(struct)
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    (outer,) = struct["monster_family"]["subtypes"]
    (inner,) = outer["subtypes"]
    assert [c["change_category"] for c in inner["changes"]] == ["immunities"]


def test_a_singular_weakness_list_becomes_weakness_items():
    change = _grant_change(_ability("Weakness", "fire 10"))
    assert [(i["name"], i["value"], i["subtype"]) for _, _, i in _effects(change)] == [
        ("fire", 10, "weakness")
    ]
    assert {t for t, _, _ in _effects(change)} == {"$.defense.hitpoints[*].weaknesses"}


def test_an_immunity_with_a_value_fails_loudly():
    with pytest.raises(AssertionError):
        _grant_change(_ability("Immunities", "fire 5"))
