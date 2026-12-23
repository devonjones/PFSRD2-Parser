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
    _grant_skip_reason,
    _lift_stat_line_grants,
)


def _ability(name, text):
    return {"type": "stat_block_section", "subtype": "ability", "name": name, "text": text}


def _section(name, abilities, sections=()):
    return {"name": name, "text": "", "abilities": abilities, "sections": list(sections)}


def _family(*sections):
    return {"name": "Lich", "sections": list(sections), "monster_family": {"name": "Lich"}}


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


@pytest.mark.parametrize("key", ["_grants", "_granted"])
def test_a_grant_left_unattached_fails_loudly(key):
    struct = _family()
    struct["monster_family"]["changes"] = [{key: []}]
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


@pytest.mark.parametrize(
    "intro, reason",
    [
        ("Ghost Abilities All ghosts gain the following abilities.", None),
        ("Lich Abilities A lich gains the following abilities.", None),
        ("It retains its spellcasting, and gains the abilities listed below.", None),
        ("Any creature under a nosferatu's thrall gains the following abilities.", "other target"),
        ("Special Abilities Select one or two of the following abilities.", "choice list"),
        ("You can create a more unusual lich by substituting any one of these.", "choice list"),
        # choice_bounds wording that _CHOICE alone misses
        ("A ghoul gains two abilities from the list below.", "choice list"),
        ("A ghoul has one or both of the following abilities.", "choice list"),
        (
            "Powerful vampires gain additional vampire abilities, as detailed below.",
            "optional tier",
        ),
        ("Zombies may gain the following abilities.", "no grant sentence"),
        ("Ghouls can gain the following abilities.", "no grant sentence"),
        ("Ghouls might gain the following abilities.", "no grant sentence"),
        ("Powerful ghouls may also gain the following abilities.", "no grant sentence"),
        ("Ghouls can also gain the following abilities.", "no grant sentence"),
        ("Ghouls might also gain the following abilities.", "no grant sentence"),
        ("Some dragons can shift. They gain the following ability:", "optional"),
        ("Any creature can become a lich. A lich gains the following abilities.", None),
        ("All ghosts gain the following abilities. Some ghosts can fly.", None),
        ("Though rare, some dragons can shift. They gain the following ability:", "optional"),
        ("You might adjust some abilities. All ghosts gain the following abilities.", None),
        ("A graveknight gains the graveknight and undead traits.", "no grant sentence"),
    ],
)
def test_only_an_outright_grant_sentence_grants_a_section(intro, reason):
    assert _grant_skip_reason(intro) == reason


def test_a_skipped_section_not_named_abilities_is_not_logged(capsys):
    section = _section("Ghoul Fever", [_ability("Fever", "...")])
    section["text"] = "Select one of the following. <b>Fever</b>"
    struct = _template_family(section)
    _consolidate_creation_changes(struct)
    assert len(struct["monster_family"]["changes"]) == 1
    assert capsys.readouterr().err == ""


def _template_family(*sections):
    struct = _family(*sections)
    struct["sections"].insert(
        0, {"name": "Creating a Lich", "text": "", "sections": [], "changes": [{"text": "x"}]}
    )
    return struct


def test_a_granting_section_reaches_the_family_changes_once_with_its_grants(capsys):
    granted = _section(
        "Lich Abilities", [_ability("Drain Soul Cage", "..."), _ability("Immunities", "poison")]
    )
    granted["text"] = (
        "A lich gains the undead trait. A lich gains the following abilities. <b>Drain</b>"
    )
    granted["links"] = [{"type": "link", "name": "undead"}]
    pool = _section(
        "Alternate Lich Abilities",
        [_ability("Blasphemous Utterances", "..."), _ability("Resistances", "fire 5")],
    )
    pool["text"] = "Substitute any one of the following abilities."
    struct = _template_family(granted, pool)
    _lift_stat_line_grants(struct)
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    changes = struct["monster_family"]["changes"]
    assert [c["text"] for c in changes] == [
        "x",
        "A lich gains the following abilities.",
        "<b>Immunities</b> poison",
    ]
    (add,) = changes[1]["effects"]
    assert "links" not in changes[1]
    assert add["source"] == "$.sections[?(@.name=='Lich Abilities')].abilities"
    assert "_granted" not in str(struct)
    assert capsys.readouterr().err == "Lich: not granted (choice list): Alternate Lich Abilities\n"
    subtypes = struct["monster_family"]["subtypes"]
    assert [len(st["changes"]) for st in subtypes] == [2, 2]
    assert subtypes[0]["changes"][0]["links"] == granted["links"]


def test_a_family_with_no_template_changes_grants_nothing():
    # Dragon families print "They gain the following ability: Change Shape",
    # but a family that is not a template has no changes for the engine to apply
    section = _section("Shape-Changing Dragons", [_ability("Change Shape", "...")])
    section["text"] = "All dragons gain the following ability:"
    struct = _family(section)
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    assert "changes" not in struct["monster_family"]


@pytest.mark.parametrize("family", ["Graveknight", "Harrowkin"])
def test_a_listed_section_is_granted_without_a_grant_sentence(family, capsys):
    name = f"{family} Abilities"
    section = _section(name, [_ability("Ruinous Weapons", "...")])
    section["text"] = f"A {family.lower()} gains the {family.lower()} trait. <b>Ruinous</b>"
    struct = _template_family(section)
    struct["monster_family"]["name"] = family
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    _, grant = struct["monster_family"]["changes"]
    assert grant["text"] == name
    assert grant["effects"][0]["source"] == f"$.sections[?(@.name=='{name}')].abilities"
    assert capsys.readouterr().err == ""
    # the same wording in another family stays ungranted
    struct = _template_family(section)
    _consolidate_creation_changes(struct)
    assert len(struct["monster_family"]["changes"]) == 1


@pytest.mark.parametrize(
    "name, text, sentence",
    [
        # a <br> before the grant sentence is not an ability's bold name
        (
            "Lich Abilities",
            "Liches lose things.<br/> A lich gains the following abilities.<br/><b>Darkvision</b>",
            "A lich gains the following abilities.",
        ),
        # the grant sentence starts after the nearest period before it, not the first
        (
            "Lich Abilities",
            "Liches lose things. They keep others. A lich gains the following abilities. <b>X</b>",
            "A lich gains the following abilities.",
        ),
        (
            "Basic Vampire Abilities",
            "All vampires gain the following abilities. <b>Drink</b>",
            "All vampires gain the following abilities.",
        ),
        # a grant sentence with no period runs to the first ability
        (
            "Lich Abilities",
            "A lich gains the following abilities<br/><b>Darkvision</b>",
            "A lich gains the following abilities",
        ),
        # Bestiary's ghost prints its whole intro inside the section name
        (
            "Ghost Abilities A ghost loses things. All ghosts gain the following abilities.",
            "<b>Darkvision</b>",
            "All ghosts gain the following abilities.",
        ),
    ],
)
def test_the_grant_change_carries_only_the_grant_sentence(name, text, sentence):
    section = _section(name, [_ability("Darkvision", "")])
    section["text"] = text
    struct = _template_family(section)
    _consolidate_creation_changes(struct)
    assert struct["monster_family"]["changes"][1]["text"] == sentence


def test_a_granting_section_of_stat_lines_only_reaches_the_family_changes():
    section = _section("Lich Abilities", [_ability("Immunities", "poison")])
    section["text"] = "A lich gains the following abilities. <b>Immunities</b>"
    struct = _template_family(section)
    _lift_stat_line_grants(struct)
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    assert [c["text"] for c in struct["monster_family"]["changes"]] == [
        "x",
        "<b>Immunities</b> poison",
    ]
