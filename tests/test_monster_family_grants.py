"""Family stat-line grants become changes, not abilities (PFSRD2-Parser-s4r5).

A family's ability section prints "Immunities bleed, poison" in the same bold
format as an ability. Left as an ability, applying the family would hand the
creature a fake automatic ability named "Immunities".
"""

import copy
import json
import re
from contextlib import nullcontext

import pytest

from pfsrd2 import ability_enrichment, monster_family
from pfsrd2.monster_family import (
    _SECTION_PICKS,
    _attach_grant_changes,
    _borne_curse_pass,
    _check_listed_sections,
    _consolidate_creation_changes,
    _drop_pick_colons,
    _extract_changes_from_section,
    _extract_from_text,
    _grant_change,
    _grant_skip_reason,
    _inline_grants_pass,
    _lift_stat_line_grants,
    _section_picks_pass,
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
    assert not any("conditional" in e for e in change["effects"])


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
    "text",
    [
        "The vampire resists all physical damage except magical silver.",
        "cold 5, plus the damage type of its weapon",
    ],
)
def test_a_sentence_or_a_choice_stays_text_only(text):
    change = _grant_change(_ability("Resistances", text))
    assert "effects" not in change
    assert change["text"] == f"<b>Resistances</b> {text}"


def _by_level(change):
    return [
        (i["name"], i["value"], e.get("conditional"), [m["name"] for m in i.get("modifiers", [])])
        for e in change["effects"]
        for i in [e["item"]]
    ]


def test_ghosts_resistance_grows_and_keeps_its_exceptions():
    change = _grant_change(
        _ability(
            "Resistances",
            "all damage 5 (except force, <i>ghost touch</i>, spirit, or vitality; double resistance "
            "to non-magical). This resistance increases to 10 at 9th level and 15 at 16th level.",
        )
    )
    exceptions = [
        "except force, ghost touch, spirit, or vitality; double resistance to non-magical"
    ]
    level = "$.creature_type.level"
    assert _by_level(change) == [
        ("all damage", 5, f"{level} <= 8", exceptions),
        ("all damage", 10, f"{level} >= 9 && {level} <= 15", exceptions),
        ("all damage", 15, f"{level} >= 16", exceptions),
    ]
    assert {e["target"] for e in change["effects"]} == {"$.defense.hitpoints[*].resistances"}
    assert {e["item"]["subtype"] for e in change["effects"]} == {"resistance"}


def test_every_entry_of_failed_prophets_list_grows():
    change = _grant_change(
        _ability(
            "Resistances",
            "cold 10, electricity 10, and physical 10 (except magical bludgeoning); "
            "these resistances increase to 15 at 15th level",
        )
    )
    low, high = "$.creature_type.level <= 14", "$.creature_type.level >= 15"
    assert _by_level(change) == [
        ("cold", 10, low, []),
        ("cold", 15, high, []),
        ("electricity", 10, low, []),
        ("electricity", 15, high, []),
        ("physical", 10, low, ["except magical bludgeoning"]),
        ("physical", 15, high, ["except magical bludgeoning"]),
    ]


@pytest.mark.parametrize("lead", ["; these", ". These"])
def test_weaknesses_in_a_list_grow_too(lead):
    text = f"fire 5, and cold 10{lead} weaknesses increase to 15 at 15th level"
    change = _grant_change(_ability("Weaknesses", text))
    assert [row[:2] for row in _by_level(change)] == [
        ("fire", 5),
        ("fire", 15),
        ("cold", 10),
        ("cold", 15),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "cold 5, fire 10; this resistance increases to 15 at 15th level",
        "cold 5; these resistances increase to 15 at 15th level",
    ],
)
def test_a_growth_that_does_not_say_which_entries_grow_fails_loudly(text):
    with pytest.raises(AssertionError, match="which grow"):
        _grant_change(_ability("Resistances", text))


def test_a_list_may_grow_more_than_twice():
    text = (
        "<i>cold</i> 5 (except silver); this resistance increases to 10 at 5th level, 15 at 10th "
        "level, and 20 at 15th level."
    )
    change = _grant_change(_ability("Resistances", text))
    assert [row[:2] for row in _by_level(change)] == [
        ("cold", 5),
        ("cold", 10),
        ("cold", 15),
        ("cold", 20),
    ]
    # Later passes edit an item in place, so no two may share a modifier.
    assert len({id(e["item"]["modifiers"][0]) for e in change["effects"]}) == 4


def test_an_exceptions_own_and_is_kept():
    change = _grant_change(
        _ability("Resistances", "cold 5, and physical 10 (except silver, adamantine, and wood)")
    )
    cold, physical = [i for _, _, i in _effects(change)]
    assert (cold["name"], physical["name"]) == ("cold", "physical")
    assert physical["modifiers"][0]["name"] == "except silver, adamantine, and wood"


@pytest.mark.parametrize(
    "label, text",
    [
        ("Weakness", "spirit 10; this weakness increases to 10 at 15th level."),
        (
            "Weakness",
            "spirit 10; this weakness increases to 15 at 15th level and 20 at 12th level.",
        ),
        ("Weakness", "spirit 10; this weakness increases to 15 at 26th level."),
    ],
)
def test_steps_that_do_not_climb_fail_loudly(label, text):
    with pytest.raises(AssertionError, match="do not increase|out of order"):
        _grant_change(_ability(label, text))


@pytest.mark.parametrize(
    "choice", ["same type as ruinous weapons", "the same chosen for ruinous weapons below"]
)
def test_graveknight_gets_the_fixed_immunities(choice):
    text = f"death effects, poison, unconscious, plus one energy type ({choice})."
    change = _grant_change(_ability("Immunities", text))
    assert [i["name"] for _, _, i in _effects(change)] == ["death effects", "poison", "unconscious"]
    assert change["text"] == f"<b>Immunities</b> {text}"


_SWARM_MIND = (
    "They also have the swarm mind ability, which makes them immune to mental effects that target "
    "a specific number of creatures, though they are still subject to mental effects that affect "
    "all creatures in an area."
)


def test_worm_that_walks_gets_its_immunities_and_swarm_mind():
    text = (
        f"All worms that walk have immunity to disease, precision, and unconscious. {_SWARM_MIND}"
    )
    change = _grant_change(_ability("Immunities", text))
    assert _effects(change) == [
        (
            "$.defense.hitpoints[*].immunities",
            "add_item",
            {"type": "stat_block_section", "subtype": "immunity", "name": name},
        )
        for name in ("disease", "precision", "unconscious", "swarm mind")
    ]


def test_a_bonus_to_all_saves_is_added_as_the_saves_modifier():
    change = _grant_change(
        _ability("Saving Throws", "+1 status bonus to all saves vs. <i>vitality</i>")
    )
    assert _effects(change) == [
        (
            "$.defense.saves.modifiers",
            "add_item",
            {
                "type": "stat_block_section",
                "subtype": "modifier",
                "name": "+1 status bonus to all saves vs. vitality",
            },
        )
    ]
    assert change["change_category"] == "combat_stats"


@pytest.mark.parametrize(
    "label, text",
    [
        ("Weakness", "spirit 10; this weakness increases to 15"),
        ("Weakness", "spirit 10; this resistance increases to 15 at 15th level"),
        ("Resistances", "cold 10; this resistance increases by 5 at 15th level"),
        (
            "Resistances",
            "cold 10; this resistance increases to 15 at 15th level, or 20 in the dark",
        ),
        ("Immunities", "poison, plus one energy type (same type as its weapon)."),
        ("Immunities", "poison, plus one energy type (same type as ruinous weapons). cold"),
        ("Resistances", "cold 5, plus one energy type (same type as ruinous weapons)."),
        ("Immunities", "poison, plus cold, plus one energy type (same type as ruinous weapons)."),
        ("Immunities", "and poison, cold"),
        ("Resistances", "cold plus fire 5. This resistance increases to 10 at 9th level."),
        ("Resistances", "resistance 2 to cold plus fire, increasing to 5 at 5th level"),
        ("Immunities", "All worms that walk have immunity to disease and poison."),
        ("Immunities", f"All worms have immunity to disease and poison. {_SWARM_MIND}"),
        ("Immunities", f"All worms have immunity to disease. {_SWARM_MIND} They also fly."),
        ("Resistances", f"All worms have immunity to disease. {_SWARM_MIND}"),
        ("Saving Throws", "+1 status bonus to Will saves vs. vitality"),
        ("Saving Throws", "+1 status bonus to all saves vs. vitality, or +2 in the dark"),
    ],
)
def test_a_line_of_a_known_kind_with_new_wording_fails_loudly(label, text):
    with pytest.raises(AssertionError, match="new wording|unexpected entry"):
        _grant_change(_ability(label, text))


@pytest.mark.parametrize(
    "label, category",
    [("Senses", "senses"), ("Speed", "speed")],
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
    text = "spirit 10; this weakness increases to 15 at 15th level."
    change = _grant_change(_ability("Weakness", text))
    assert change["change_category"] == "weaknesses"
    assert [row[:2] for row in _by_level(change)] == [("spirit", 10), ("spirit", 15)]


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


def test_a_listed_section_is_granted_in_a_family_with_no_other_changes():
    # Harrowkin's only family change is this grant
    section = _section("Harrowkin Abilities", [_ability("Defensive Suit", "...")])
    struct = _family(section)
    struct["monster_family"]["name"] = "Harrowkin"
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    (grant,) = struct["monster_family"]["changes"]
    assert grant["text"] == "Harrowkin Abilities"


_PICKS = sorted(_SECTION_PICKS)


def _pick_family(monkeypatch, family, name, abilities=None, text=None):
    monkeypatch.setattr(monster_family, "ability_target", lambda a: f"$.{a['name']}")
    pick = _SECTION_PICKS[(family, name)]
    # a page with the family's other pick would need that section too
    monkeypatch.setattr(monster_family, "_SECTION_PICKS", {(family, name): pick})
    _, sentence, offered = pick
    abilities = abilities or [_ability(n, f"About {n}.") for n in offered]
    section = {**_section(name, abilities), "text": text or f"Intro. {sentence} <b>X</b>"}
    members = _section("Members", [_ability("Lurk", "...")])
    struct = _family({"name": "Lore", "text": "", "sections": [members, section]})
    struct["monster_family"]["name"] = family
    return struct


def _run_picks(struct):
    _drop_pick_colons(struct)
    _lift_stat_line_grants(struct)
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    _section_picks_pass(struct)
    return struct["monster_family"]


def test_a_pick_with_spells_fails_loudly(monkeypatch):
    struct = _pick_family(monkeypatch, "Swarm Strider", "Swarm Strider Abilities")
    struct["sections"][0]["sections"][1]["spells"] = [{"name": "Occult Spells"}]
    with pytest.raises(AssertionError, match="a pick has no spells"):
        _run_picks(struct)


@pytest.mark.parametrize("bounds", [(-1, 1), (2, 1), (0, 9)])
def test_a_pick_with_impossible_bounds_fails_loudly(monkeypatch, bounds):
    key = ("Swarm Strider", "Swarm Strider Abilities")
    struct = _pick_family(monkeypatch, *key)
    monkeypatch.setitem(monster_family._SECTION_PICKS, key, (bounds, *_SECTION_PICKS[key][1:]))
    with pytest.raises(AssertionError, match="takes"):
        _run_picks(struct)


def test_the_ruled_bounds_of_each_pick():
    assert {key: bounds for key, (bounds, *_) in _SECTION_PICKS.items()} == {
        ("Blackfrost Dead", "Blackfrost Dead Abilities"): (1, 1),
        ("Swarm Strider", "Swarm Strider Abilities"): (0, 8),
        ("Swarm Strider", "Swarms of Different Forms"): (0, 1),
    }


@pytest.mark.parametrize("family, name", _PICKS)
def test_a_pick_offers_the_sections_abilities(monkeypatch, family, name):
    struct = _pick_family(monkeypatch, family, name)
    mf = _run_picks(struct)
    (change,) = mf["changes"]
    bounds, sentence, offered = _SECTION_PICKS[(family, name)]
    assert change["text"] == sentence
    assert change["change_category"] == "abilities"
    assert "abilities" not in change
    (select,) = change["effects"]
    assert select["operation"] == "select"
    assert select["target"] == "$.defense.automatic_abilities"
    selection = select["selection"]
    assert selection["description"] == sentence
    assert (selection["min"], selection["max"]) == bounds
    assert "default" not in str(selection)
    assert [o["name"] for o in selection["options"]] == list(offered)
    in_section = struct["sections"][0]["sections"][-1]["abilities"]
    effects = [e for o in selection["options"] for e in o["effects"]]
    assert [e["item"] for e in effects] == in_section
    assert {e["operation"] for e in effects} == {"add_items"}
    assert [e["target"] for e in effects] == [f"$.{n}" for n in offered]


def test_a_picks_stat_lines_are_every_members(monkeypatch):
    picked = ("Swarm Strider", "Swarm Strider Abilities")
    *_, offered = _SECTION_PICKS[picked]
    abilities = [_ability("Immunities", "precision"), *(_ability(n, "...") for n in offered)]
    mf = _run_picks(_pick_family(monkeypatch, *picked, abilities=abilities))
    immunity, pick = mf["changes"]
    assert [e["item"]["name"] for e in immunity["effects"]] == ["precision"]
    assert [e["operation"] for e in pick["effects"]] == ["select"]
    assert mf["subtypes"][-1]["changes"] == mf["changes"]


def test_a_variants_stat_lines_fail_loudly(monkeypatch):
    picked = ("Swarm Strider", "Swarms of Different Forms")
    *_, offered = _SECTION_PICKS[picked]
    abilities = [_ability("Weaknesses", "fire 5"), *(_ability(n, "...") for n in offered)]
    with pytest.raises(AssertionError, match="Swarms of Different Forms: stat lines"):
        _run_picks(_pick_family(monkeypatch, *picked, abilities=abilities))


@pytest.mark.parametrize("family, name", _PICKS)
def test_a_picks_abilities_are_granted_only_through_the_pick(monkeypatch, family, name):
    mf = _run_picks(_pick_family(monkeypatch, family, name))
    members, subtype = mf["subtypes"]
    assert subtype["changes"] == mf["changes"]
    assert '"source"' not in json.dumps([subtype, mf["changes"]])
    assert '"source"' in json.dumps(members)


def test_a_protection_that_grows_gets_one_value_for_each_level_span():
    line = "weakness 2 to <a href='x'>area damage</a> and splash damage, increasing to 5 at 5th level, and 10 at 10th level."
    effects = _grant_change(_ability("Weaknesses", line))["effects"]
    assert {(e["operation"], e["target"]) for e in effects} == {
        ("add_item", "$.defense.hitpoints[*].weaknesses")
    }
    assert {e["item"]["subtype"] for e in effects} == {"weakness"}
    level = "$.creature_type.level"
    spans = [(f"{level} <= 4", 2), (f"{level} >= 5 && {level} <= 9", 5), (f"{level} >= 10", 10)]
    assert [(e["item"]["name"], e["conditional"], e["item"]["value"]) for e in effects] == [
        (name, *span) for name in ("area damage", "splash damage") for span in spans
    ]


def test_a_protection_can_grow_at_the_highest_level():
    line = "resistance 2 to poison, increasing to 5 at 25th level"
    effects = _grant_change(_ability("Resistances", line))["effects"]
    level = "$.creature_type.level"
    assert [(e["conditional"], e["item"]["value"]) for e in effects] == [
        (f"{level} <= 24", 2),
        (f"{level} >= 25", 5),
    ]


@pytest.mark.parametrize(
    "line, error",
    [
        ("resistance 2 to poison, rising to 5 at 5th level", "new wording"),
        ("resistance 2 to poison, increasing to 5 at 5th level or by 10", "new wording"),
        ("weakness 2 to poison, increasing to 5 at 5th level", "new wording"),
        ("resistance 2 to poison, increasing to 5 at 5th level, 10 at 4th level", "out of order"),
        ("resistance 2 to poison, increasing to 5 at 5th level, 10 at 5th level", "out of order"),
        ("resistance 2 to poison, increasing to 5 at 5th level, 10 at 150th level", "out of order"),
        ("resistance 2 to poison, increasing to 5 at 5th level, 1 at 10th level", "not increase"),
        ("resistance 2 to poison, increasing to 5 at 5th level, 5 at 10th level", "not increase"),
        ("resistance 12 to poison, increasing to 5 at 5th level", "not increase"),
        ("resistance 2 to physical except silver, increasing to 5 at 5th level", "new wording"),
        ("resistance 2 to physical but not silver, increasing to 5 at 5th level", "new wording"),
        ("resistance 2 to any energy, increasing to 5 at 5th level", "new wording"),
        ("resistance 2 to cold or fire, increasing to 5 at 5th level", "new wording"),
        ("resistance 2 to cold and one energy type, increasing to 5 at 5th level", "new wording"),
        ("resistance 2 to cold, fire, and acid, increasing to 5 at 5th level", "new wording"),
    ],
)
def test_a_growing_protection_it_cannot_read_fails_loudly(line, error):
    with pytest.raises(AssertionError, match=error):
        _grant_change(_ability("Resistances", line))


def test_a_pick_is_not_reported_as_a_section_that_grants_nothing(monkeypatch, capsys):
    struct = _pick_family(monkeypatch, "Blackfrost Dead", "Blackfrost Dead Abilities")
    struct["sections"].append({"name": "Creating One", "text": "", "changes": [{"text": "x"}]})
    _run_picks(struct)
    assert "Blackfrost Dead Abilities" not in capsys.readouterr().err


@pytest.mark.parametrize("family, name", _PICKS)
def test_a_pick_whose_page_changed_fails_loudly(monkeypatch, family, name):
    *_, offered = _SECTION_PICKS[(family, name)]
    fewer = [_ability(n, "...") for n in offered[:-1]]
    with pytest.raises(AssertionError, match="offers"):
        _run_picks(_pick_family(monkeypatch, family, name, abilities=fewer))
    with pytest.raises(AssertionError, match="no longer says"):
        _run_picks(_pick_family(monkeypatch, family, name, text="All have these. <b>X</b>"))
    renamed_section = _pick_family(monkeypatch, family, name)
    renamed_section["sections"][0]["sections"][-1]["name"] = "Other"
    with pytest.raises(AssertionError, match="only there"):
        _run_picks(renamed_section)
    renamed_family = _pick_family(monkeypatch, family, name)
    renamed_family["monster_family"]["name"] = "Other"
    with pytest.raises(AssertionError, match="only there"):
        _run_picks(renamed_family)


def test_only_a_picks_abilities_lose_their_colon():
    forms = _section("Swarms of Different Forms", [_ability("Bookworm:", "...")])
    other = _section("Clockwork Quirks", [_ability("Backfire:", "...")], [forms])
    _drop_pick_colons({"sections": [other]})
    assert forms["abilities"][0]["name"] == "Bookworm"
    assert other["abilities"][0]["name"] == "Backfire:"


@pytest.mark.parametrize(
    "title, name", [("Malfunction!", "Backfire"), ("Variant Bore Worms", "Ice Worms")]
)
def test_a_named_section_loses_the_colons_of_its_names_and_texts(title, name):
    section = _section(title, [_ability(f"{name}:", ": It rolls.")])
    _drop_pick_colons({"sections": [section]})
    (ability,) = section["abilities"]
    assert (ability["name"], ability["text"]) == (name, "It rolls.")


_LIST = "<ul><li><b>Keys</b> It gains a +1 status bonus to AC.</li></ul>"


@pytest.mark.parametrize(
    "before, is_the_familys",
    [
        ("Change its statistics as follows.", True),
        ("<b>Read the Cards</b> Roll 1d6. <b>Effect</b> It gains the suit's effects.", False),
        ("<b>Read the Cards</b> Roll 1d6.<br/>Change its statistics as follows.", True),
        ("Then <a>use</a> <b> Read the Cards </b> as printed.", False),
        ("<b>Vampire Weaknesses</b> All vampires have these.", False),
        ("<b>Change Shape</b> Any of these forms.<br/>", True),
        (f"<b>Change Shape</b> Forms. {_LIST} Or these.", False),
    ],
)
def test_a_list_inside_an_ability_is_not_a_family_change(before, is_the_familys):
    name = "Creating a Vampire" if is_the_familys else "Vampire Abilities"
    section = {"name": name, "text": f"Intro.<br/>{before} {_LIST}<br/>After."}
    _extract_changes_from_section(section)
    assert ("changes" in section) == is_the_familys
    assert (_LIST in section["text"]) != is_the_familys


def test_a_listed_grant_does_not_make_the_family_a_template(capsys):
    listed = _section("Harrowkin Abilities", [_ability("Lurk", "...")])
    later = _section("Elder Abilities", [_ability("Loom", "...")])
    later["text"] = "It gains the following abilities. <b>Loom</b>"
    struct = _family(listed, later)
    struct["monster_family"]["name"] = "Harrowkin"
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    (change,) = struct["monster_family"]["changes"]
    assert "Harrowkin Abilities" in change["effects"][0]["source"]
    assert "not granted" not in capsys.readouterr().err


def test_a_missing_listed_section_fails_loudly():
    section = _section("Harrowkin Powers", [_ability("Lurk", "...")])
    struct = _family(_section("Harrowkin", [], [section]))
    _check_listed_sections(struct)
    struct["monster_family"]["name"] = "Harrowkin"
    with pytest.raises(AssertionError, match="no abilities in a section named"):
        _check_listed_sections(struct)
    section["name"] = "Harrowkin Abilities"
    _check_listed_sections(struct)
    section["abilities"] = []
    with pytest.raises(AssertionError, match="no abilities in a section named"):
        _check_listed_sections(struct)


@pytest.mark.parametrize(
    "name, before, owner",
    [
        ("Creating a Vampire", "<b>Note</b> Change its statistics as follows.", "'Note'"),
        ("Creating a Vampire", f"As follows. {_LIST}<br/><b>Note</b> Or these.", "'Note'"),
        ("Vampire Abilities", "<b>Change Shape</b> Any of these forms.<br/>", "None"),
        ("Vampire Abilities", f"<b>Change Shape</b> Forms. {_LIST}<br/>Or these.", "None"),
    ],
)
def test_a_list_on_the_wrong_side_of_a_break_fails_loudly(name, before, owner):
    with pytest.raises(AssertionError, match=f"'{name}': a list belongs to {owner}"):
        _extract_changes_from_section({"name": name, "text": f"{before} {_LIST}"})


def test_a_familys_second_list_stays_display_text():
    second = "<ul><li>Increase its AC by 2.</li></ul>"
    text = f"As follows. <ul><li>Reduce HP.</li></ul><br/>Or: {second}"
    section = {"name": "Creating a Harrowkin", "text": text}
    _extract_changes_from_section(section)
    assert [c["text"] for c in section["changes"]] == ["<li>Reduce HP.</li>"]
    assert second in section["text"]


_RANKED = (
    "<ul><li><b>10th</b> <i>wish</i></li><li><b>9th</b> <i>massacre</i>, <i>weird</i></li></ul>"
)


def test_a_list_of_spells_by_rank_stays_display_text():
    section = {"name": "Creating a Ravener", "text": f"Fill in the new slots. {_RANKED}"}
    _extract_changes_from_section(section)
    assert _RANKED in section["text"]
    assert "changes" not in section


def test_the_changes_after_a_list_of_spells_are_found():
    text = f"Spells: {_RANKED}<br/>As follows. <ul><li>Reduce HP.</li></ul>"
    section = {"name": "Creating a Ravener", "text": text}
    _extract_changes_from_section(section)
    assert [c["text"] for c in section["changes"]] == ["<li>Reduce HP.</li>"]
    assert _RANKED in section["text"]


@pytest.mark.parametrize(
    "item", ["Reduce HP.", "10 more HP.", "10ths of HP.", "1st-level spells: <i>bless</i>"]
)
def test_a_list_with_an_item_of_no_rank_is_of_changes(item):
    text = f"As follows. <ul><li>9th <i>weird</i></li><li>{item}</li></ul>"
    section = {"name": "Creating a Ravener", "text": text}
    _extract_changes_from_section(section)
    assert len(section["changes"]) == 2


def test_the_ranks_of_a_list_of_spells_are_no_abilities():
    section = {"name": "Creating a Ravener", "text": _RANKED}
    _extract_from_text(section, None)
    assert "abilities" not in section
    assert section["text"] == _RANKED


@pytest.mark.parametrize(
    "ul",
    [
        "<ul><b>Soul Storm</b> It storms.</ul>",
        "<ul><b>Soul Storm</b> It storms.<li>9th <i>weird</i></li></ul>",
    ],
)
def test_an_ability_in_a_list_without_only_spells_is_extracted(ul):
    section = {"name": "Creating a Ravener", "text": ul}
    _extract_from_text(section, None)
    assert [a["name"] for a in section["abilities"]] == ["Soul Storm"]


def test_a_list_gives_one_change_per_filled_top_level_item():
    text = "As follows. <ul><li> </li><li>Reduce HP.<ul><li>By 2.</li></ul></li></ul>"
    section = {"name": "Creating a Harrowkin", "text": text}
    _extract_changes_from_section(section)
    (change,) = section["changes"]
    assert "Reduce HP." in change["text"]


def test_a_section_of_only_spells_grants_only_its_spells():
    section = {"name": "Hexes", "text": "", "sections": [], "spells": [{"name": "Hex"}]}
    struct = _family(section)
    _consolidate_creation_changes(struct)
    (subtype,) = struct["monster_family"]["subtypes"]
    (change,) = subtype["changes"]
    assert [e["target"] for e in change["effects"]] == ["$.offense.offensive_actions"]


def test_sanctification_is_a_pick_of_holy_or_unholy_not_an_ability(monkeypatch):
    monkeypatch.setattr(monster_family, "trait_add_effects", lambda name: [f"add {name}"])
    text = "Wardens are often sanctified, gaining the <a>holy</a> or <a>unholy</a> traits."
    section = _section(
        "Divine Warden Abilities",
        [_ability("Faith Bound", "..."), _ability("Sanctification", text)],
    )
    section["text"] = "It gains the abilities listed below. <b>Faith Bound</b>"
    struct = _template_family(section)
    _lift_stat_line_grants(struct)
    assert [a["name"] for a in section["abilities"]] == ["Faith Bound"]
    _consolidate_creation_changes(struct)
    _attach_grant_changes(struct)
    _, grant, change = struct["monster_family"]["changes"]
    assert grant["change_category"] == "abilities"
    assert change["change_category"] == "traits"
    (select,) = change["effects"]
    assert select["target"] == "$.creature_type.traits"
    selection = select["selection"]
    assert selection["description"] == re.sub("</?a>", "", text)
    assert (selection["min"], selection["max"]) == (0, 1)
    assert "default" not in str(selection)
    assert selection["options"] == [
        {"name": "Holy", "effects": ["add Holy"]},
        {"name": "Unholy", "effects": ["add Unholy"]},
    ]
    assert struct["monster_family"]["subtypes"][0]["changes"][-1] == change


def test_a_new_sanctification_wording_fails_loudly():
    with pytest.raises(AssertionError, match="new wording"):
        _grant_change(_ability("Sanctification", "Wardens gain the holy trait."))


def _granting(source, *sections, family="Ghost"):
    effect = {"operation": "add_items", "target": "$.defense.automatic_abilities", "source": source}
    first, last = {"operation": "add_item", "item": "a"}, {"operation": "add_item", "item": "b"}
    changes = [{"text": "No effects."}, {"effects": [first, effect, last]}]
    return {"sections": list(sections), "monster_family": {"name": family, "changes": changes}}


def _in_category(name, category):
    return {"name": name, "ability_category": category}


def test_each_granted_ability_goes_to_the_list_of_its_category():
    abilities = [
        _in_category("Darkvision", "special_sense"),
        _in_category("Draining Touch", "offensive"),
        _in_category("Rejuvenation", "hp_automatic"),
        _in_category("Scatter", "reactive"),
        _in_category("Site Bound", "interaction"),
        _in_category("Void Healing", "automatic"),
    ]
    inner = _section("Ghost's Abilities", abilities)
    other = _section("Other Abilities", [_in_category("Not Granted", "automatic")])
    source = "$.sections[?(@.name=='Ghost\\'s Abilities')].abilities"
    struct = _granting(source, _section("Ghosts", [], [other, inner]))
    before = copy.deepcopy(struct)
    _inline_grants_pass(struct)
    plain, change = struct["monster_family"]["changes"]
    assert plain == {"text": "No effects."}
    first, *granted, last = change["effects"]
    assert [first["item"], last["item"]] == ["a", "b"]
    assert [e["target"] for e in granted] == [
        "$.senses.special_senses",
        "$.offense.offensive_actions",
        "$.defense.hitpoints[*].automatic_abilities",
        "$.defense.reactive_abilities",
        "$.interaction_abilities",
        "$.defense.automatic_abilities",
    ]
    assert [e["item"] for e in granted] == abilities
    assert {e["operation"] for e in granted} == {"add_items"}
    # copies: a later change to one must not reach the section
    assert not [e for e, a in zip(granted, abilities, strict=True) if e["item"] is a]
    assert struct["sections"] == before["sections"]


@pytest.mark.parametrize(
    "family, name, enriching, fails",
    [
        ("Ghost", "Stench", True, True),
        ("Ghost", "Stench", False, False),  # a rebuild's first pass has no categories
        ("Divine Warden", "Divine Domain Spells", True, False),
        ("Divine Warden", "Divine Domain Spells", False, False),
        ("Ghost", "Divine Domain Spells", True, True),
    ],
)
def test_a_granted_ability_needs_a_category(monkeypatch, capsys, family, name, enriching, fails):
    monkeypatch.setattr(ability_enrichment, "_inline_enrich", enriching)
    source = "$.sections[?(@.name=='X')].abilities"
    struct = _granting(source, _section("X", [{"name": name}]), family=family)
    with pytest.raises(AssertionError, match="has no category") if fails else nullcontext():
        _inline_grants_pass(struct)
        effect = struct["monster_family"]["changes"][1]["effects"][1]
        assert effect["target"] == "$.defense.automatic_abilities"
    # let through, but never silently
    printed = f"{family}: granted ability {name!r} has no category\n"
    assert capsys.readouterr().err == (printed if name == "Stench" and not enriching else "")


def test_one_name_twice_in_a_granted_section_fails():
    twice = [_in_category("Claws", "offensive"), _in_category("Claws", "automatic")]
    struct = _granting("$.sections[?(@.name=='X')].abilities", _section("X", twice))
    with pytest.raises(AssertionError, match="one name twice"):
        _inline_grants_pass(struct)


@pytest.mark.parametrize("names", [[], ["X", "X"]])
def test_a_grant_must_name_one_section(names):
    sections = [_section(n, [_in_category("Claws", "offensive")]) for n in names]
    with pytest.raises(ValueError):
        _inline_grants_pass(_granting("$.sections[?(@.name=='X')].abilities", *sections))


def test_only_the_familys_section_grants_are_inlined():
    struct = _granting(
        "$.sections[?(@.name=='X')].abilities", _section("X", [_in_category("Claws", "offensive")])
    )
    mf = struct["monster_family"]
    # Military (543) grants from its own change
    own = {
        "operation": "add_items",
        "target": "$.offense.offensive_actions",
        "source": "$.changes[*].abilities",
    }
    mf["changes"].append({"effects": [own]})
    mf["subtypes"] = [{"changes": copy.deepcopy(mf["changes"])}]
    before = copy.deepcopy(mf)
    _inline_grants_pass(struct)
    assert mf["changes"][1] != before["changes"][1]
    assert mf["changes"][2] == before["changes"][2]
    # the engine never applies a subtype
    assert mf["subtypes"] == before["subtypes"]


def test_a_section_source_must_add_items():
    source = "$.sections[?(@.name=='X')].abilities"
    struct = _granting(source, _section("X", [_in_category("Claws", "offensive")]))
    struct["monster_family"]["changes"][1]["effects"][1]["operation"] = "remove"
    with pytest.raises(AssertionError, match="Ghost: remove from"):
        _inline_grants_pass(struct)


_BEARS = "All blackfrost dead bear the curse of blackfrost and have some way to inflict it, usually using one of their existing Strikes."


def _curse(**changed):
    first = {"name": "Stage 1", "effect": "4d6 cold damage", "duration": "1 minute"}
    second = {"name": "Stage 2", "effect": "drained 1", "duration": "1 day", "links": ["drained"]}
    fields = ("type", "subtype", "affliction_type", "level", "sources", "description")
    return {
        **dict.fromkeys(fields, "x"),
        "name": "Blackfrost",
        "traits": [{"name": "Cold"}],
        "saving_throw": {"dc": 27},
        "stages": [first, second],
        "links": ["link"],
        **changed,
    }


def _bearers(monkeypatch, curse, aonid=664, name="Blackfrost Dead", text=_BEARS, **page):
    pages = []
    page["affliction"] = curse
    monkeypatch.setattr(monster_family, "affliction_struct", lambda *a: pages.append(a) or page)
    section = {**_section("Blackfrost Dead Abilities", []), "text": text}
    struct = {**_family(section), "aonid": aonid}
    subtypes = [{"name": section["name"]}]
    struct["monster_family"].update(name=name, changes=[], subtypes=subtypes)
    _borne_curse_pass(struct, "web/MonsterFamilies/MonsterFamilies.aspx.ID_664.html")
    return struct["monster_family"], pages


@pytest.mark.parametrize("aonid, page", [(664, 96), (333, 51)])
def test_a_borne_curse_is_granted_from_its_own_page(monkeypatch, aonid, page):
    mf, pages = _bearers(monkeypatch, _curse(), aonid)
    assert pages == [(f"web/MonsterFamilies/../Curses/Curses.aspx.ID_{page}.html", "curse")]
    (change,) = mf["changes"]
    assert mf["subtypes"][0]["changes"] == [change]
    assert change["text"] == _BEARS
    (effect,) = change["effects"]
    assert (effect["operation"], effect["target"]) == ("add_items", "$.offense.offensive_actions")
    item = effect["item"]
    assert (item["name"], item["ability_type"]) == ("Blackfrost", "affliction")
    assert (item["ability_category"], item["traits"]) == ("offensive", [{"name": "Cold"}])
    assert item["saving_throw"] == [{"dc": 27}]
    stages = [(s["name"], s["text"]) for s in item["stages"]]
    assert stages == [
        ("Stage 1", "4d6 cold damage (1 minute)"),
        ("Stage 2", "drained 1 (1 day)"),
    ]
    assert item["links"] == ["link", "drained"]


@pytest.mark.parametrize(
    "curse, family, error",
    [
        ({"name": "Whitefrost"}, {}, "Curses 96 is 'Whitefrost'"),
        ({"onset": "1 day"}, {}, "onset"),
        ({}, {"sections": [{"name": "Cure"}]}, "text outside its stat block"),
        ({}, {"aonid": 665}, "does not expect Blackfrost Dead to be family 665"),
        ({}, {"name": "Ghost"}, "does not expect Ghost to be family 664"),
    ],
)
def test_a_borne_curse_whose_page_changed_fails_loudly(monkeypatch, curse, family, error):
    with pytest.raises(AssertionError, match=error):
        _bearers(monkeypatch, _curse(**curse), **family)


def test_a_family_that_no_longer_says_it_bears_the_curse_fails_loudly(monkeypatch):
    with pytest.raises(ValueError):
        _bearers(monkeypatch, _curse(), text="Some bear a curse.")
