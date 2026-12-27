"""Printed shapes NPC Core (PZO12007) puts in its stat blocks (PFSRD2-Parser-3znp)."""

import collections
import json
import re
from pathlib import Path

import pytest

from pfsrd2.corpus_creatures import _correct_misprints, ledger_misprints
from pfsrd2.corpus_markdown import (
    _ALL_SKILLS_BONUS,
    _TRAIT_ITEM,
    _abilities_after_attributes,
    _defenses_after_hp,
    _inline,
    _link_skills,
    _link_trait_list,
    _numbered_options,
    _printed_to_aon,
    _split_lore,
    statblock_html,
)
from pfsrd2.creatures import process_attr, process_skills, process_speed
from universal.attack import parse_attack_damage
from universal.spells import parse_spell_block

_TRAITS = {"agile": 1, "modular": 2, "range": 3, "reload": 4, "unarmed": 5}
_STATS = "**Str** +1, **Dex** +1, **Con** +1, **Int** +1, **Wis** +1, **Cha** +1"


def _html(body):
    return statblock_html(f"TEST CREATURE 1\n{body}", "NPC Core", 9, 10, "remastered", _TRAITS.get)


def _aon(line):
    return _printed_to_aon(line, collections.Counter())


def _skills(line):
    body = _html(line).split("<b>Skills</b> ")[1].split("<br>")[0]
    body = body.replace('href="Skills.aspx?ID=', 'game-obj="Skills" aonid="')
    return [
        (s["name"], s["value"], [m["name"] for m in s.get("modifiers", [])])
        for s in process_skills(("Skills", body, None, None))
    ]


def _spells(line):
    html = _html(line).split('<span class="hanging-indent">')[1].split("</span>")[0]
    label, _, body = html.removeprefix("<b>").partition("</b>")
    return parse_spell_block(label, body.strip())


@pytest.mark.parametrize(
    "printed, aon",
    [
        # a Strike's label and icon
        ("**Melee**[one-action] fist +7", "**Melee** [one-action] fist +7"),
        ("**Ranged**[one-action] bow +7", "**Ranged** [one-action] bow +7"),
        # a sense set after "plus"
        (
            "**Perception** +24 plus vigilance; low-light vision",
            "**Perception** +24; vigilance, low-light vision",
        ),
        # an ability after the last speed, and what is not one
        ("**Speed** 25 feet, swift sneak", "**Speed** 25 feet; swift sneak"),
        (
            "**Speed** 25 feet, burrow 25 feet, earth glide",
            "**Speed** 25 feet, burrow 25 feet; earth glide",
        ),
        ("**Speed** 30 feet, float", "**Speed** 30 feet; float"),
        ("**Speed** 40 feet, jungle stride", "**Speed** 40 feet; jungle stride"),
        ("**Speed** 25 feet, troop movement (page 231)", "**Speed** 25 feet; troop movement"),
        ("**Speed** 25 feet, fly 30 feet", "**Speed** 25 feet, fly 30 feet"),
        ("**Speed** 25 feet, float 30 feet", "**Speed** 25 feet, float 30 feet"),
        ("**Speed** 25 feet, *air walk*", "**Speed** 25 feet, *air walk*"),
        # damage that names no type
        (
            "**Melee** [one-action] fist +7, **Damage** 3d8+12 and see integrated weapon",
            "**Melee** [one-action] fist +7, **Damage** 3d8+12 varies (and see integrated weapon)",
        ),
        ("**Damage** 1d8 and see grab", "**Damage** 1d8 varies (and see grab)"),
        ("arm +20 (see below), **Damage** 1d6 fire", "arm +20, **Damage** 1d6 fire"),
        ("It burns (see below).", "It burns (see below)."),
        # semicolons after a modular list, and only there
        (
            "(modular B, P, or S; range 20 feet; reload 1)",
            "(modular B, P, or S, range 20 feet, reload 1)",
        ),
        ("(modular B, P or S; reload 1)", "(modular B, P or S, reload 1)"),
        ("(agile; range 20 feet)", "(agile; range 20 feet)"),
        # a source marker set against its spell
        ("**Rituals** DC 44; *heartbond*PC2, *geas*", "**Rituals** DC 44; *heartbond*, *geas*"),
        ("**Rituals (8th)** DC 37; *resurrect*", "**Rituals** DC 37; **8th** *resurrect*"),
        # spell entry labels and headers
        (
            "**Bloodline Spells** DC 20; **1st** *x*",
            "**Sorcerer Bloodline Spells** DC 20; **1st** *x*",
        ),
        ("**Witch Hex Spells** DC 20; **1st** *x*", "**Witch Hexes** DC 20; **1st** *x*"),
        (
            "**Champion Devotion Spells** 1 Focus Point; DC 22; **4th** *x*",
            "**Champion Devotion Spells** 1 Focus Point, DC 22; **4th** *x*",
        ),
        (
            "**Champion Devotion Spells** 2 Focus Points; DC 22; **4th** *x*",
            "**Champion Devotion Spells** 2 Focus Points, DC 22; **4th** *x*",
        ),
        (
            "**Monk Focus Spells** DC 38, (1 Focus Point); **8th** *x*",
            "**Monk Focus Spells** DC 38, 1 Focus Point; **8th** *x*",
        ),
        (
            "**Monk Focus Spells** DC 38, attack +34, (3 Focus Points); **8th** *x*",
            "**Monk Focus Spells** DC 38, attack +34, 3 Focus Points; **8th** *x*",
        ),
    ],
)
def test_a_printed_shape_takes_aons_form(printed, aon):
    assert _aon(printed) == aon


@pytest.mark.parametrize(
    "line",
    [
        "see **Melee**[one-action]",
        "see **Perception** +24 plus vigilance; low-light vision",
        "see **Speed** 25 feet, float",
        "**Speed** 25 feet; climb 20 feet, float",
        "**Damage** 1d8 and see grab, below",
        "(nonmodular B, P, or S; reload 1)",
        "modular B, P, or S; reload 1",
        "(modular B, P, or S; reload (1; 2) 3; 4)",
        "see **Rituals (8th)** DC 37; *resurrect*",
        "**Rituals (8th)** DC 37; **7th** *resurrect*",
        "**Damage** 2d6 acid plus 1d4 cold plus 2 persistent damage and 2 splash damage of the same type",
        "**Damage** 2d6 acid plus 2 persistent damage and 2 splash damage of the same type, doubled",
        "take PC2",
        "**Name** PC2",
        "*x* PC2x",
        "**Arcane Prepared Spells** DC 20; **Bloodline Spells** *x*",
        "**Champion Devotion Spells** 2 Focus Points; attack +14",
        "**Monk Focus Spells** DC 38, (3 Focus Points) each",
    ],
)
def test_a_line_that_only_resembles_a_printed_shape_is_left(line):
    assert _aon(line) == line


@pytest.mark.parametrize("movement", ["fly", "ice climb", "magical fly"])
def test_a_movement_that_lost_its_distance_is_not_an_ability(movement):
    assert _aon(f"**Speed** 25 feet, {movement}") == f"**Speed** 25 feet, {movement}"


@pytest.mark.parametrize("minus", ["-", "–", "\u2212"])
def test_every_minus_sign_is_read(minus):
    assert process_attr(("Cha", _inline(f"{minus}1"), None, None)) == -1


def test_an_abilitys_prose_keeps_its_minus_sign():
    assert _inline("take a \u22121 status penalty", prose=True) == "take a \u22121 status penalty"


@pytest.mark.parametrize("text", ["1–4 rounds", "a dash – here"])
def test_a_dash_that_is_no_minus_is_kept(text):
    assert _inline(text) == text


@pytest.mark.parametrize("name", ["swift sneak", "fthagn walk"])
def test_the_ft_of_another_word_is_not_feet(name):
    with pytest.raises(AssertionError, match=f"^{name}$"):
        process_speed(("Speed", f"25 feet, {name}", None, None))


def test_ft_is_feet():
    speed = process_speed(("Speed", "25 ft, climb 20 ft", None, None))
    assert [m["value"] for m in speed["movement"]] == [25, 20]


@pytest.mark.parametrize(
    "printed, skill",
    [
        (
            "Cult Lore (for the cultist’s own cult) +8",
            ("Cult Lore", 8, ["for the cultist’s own cult"]),
        ),
        (
            "Lore about a magical creature type (such as Demon Lore or Kaiju Lore) +16",
            ("Lore", 16, ["about a magical creature type, such as Demon Lore or Kaiju Lore"]),
        ),
        # a Lore that names no subject keeps its parenthetical, as before
        ("Lore (any one subcategory) +14", ("Lore (any one subcategory)", 14, [])),
    ],
)
def test_a_lores_qualifier_is_its_modifier(printed, skill):
    assert _skills(f"**Skills** {printed}, Stealth +6") == [skill, ("Stealth", 6, [])]


@pytest.mark.parametrize(
    "name", ["Cult Lore (a) (b)", "Lore about a (b) c (d)", "Lore about a (b) (c)"]
)
def test_a_lore_with_two_parentheticals_has_no_qualifier(name):
    assert _split_lore(name) == (name, None)


def test_each_lore_keeps_its_own_parenthetical():
    assert _skills("**Skills** Lore (any one) +14, Lore (any other) +6") == [
        ("Lore (any one)", 14, []),
        ("Lore (any other)", 6, []),
    ]


def test_only_a_bonus_that_ends_the_line_is_to_every_skill():
    bonus = "; +2 circumstance to skill checks for rituals"
    assert _ALL_SKILLS_BONUS.search(f"**Skills** Arcana +34{bonus}")
    assert not _ALL_SKILLS_BONUS.search(f"**Skills** Arcana +34{bonus}, Religion +4")


@pytest.mark.parametrize("skill", ["Stealth +6 in forests", "Stealth +6 "])
def test_a_bonus_to_every_skill_that_misses_one_fails(skill):
    line = f"**Skills** Arcana +34, {skill}; +2 circumstance to skill checks for rituals"
    with pytest.raises(AssertionError, match="reaches 1 of 2"):
        _link_skills(line, {}, {}, collections.Counter())


def test_a_bonus_to_every_skill_is_on_each():
    note = "+2 circumstance to skill checks for rituals"
    assert _skills(f"**Skills** Arcana +34, Religion +4; {note}") == [
        ("Arcana", 34, [note]),
        ("Religion", 4, [note]),
    ]


def test_a_bonus_to_every_skill_beside_a_qualified_one_fails():
    with pytest.raises(AssertionError, match="beside a qualified one"):
        _skills("**Skills** Arcana +34 (+36 in space); +2 circumstance to skill checks for rituals")


def test_a_modular_list_is_one_trait():
    html = _html(
        "**Ranged** [one-action] hand cannon +11 (modular B, P, or S; range increment 30 feet;"
        " reload 1), **Damage** 1d6+3 modular"
    )
    links = html.split("] (")[1].split("), <b>Damage")[0]
    assert links == (
        '<a href="Traits.aspx?ID=2">modular B, P, or S</a>, '
        '<a href="Traits.aspx?ID=3">range increment 30 feet</a>, '
        '<a href="Traits.aspx?ID=4">reload 1</a>'
    )


def test_a_modular_list_without_its_last_comma_is_one_trait():
    links = _link_trait_list("modular B, P or S, agile", _TRAITS.get, {}, collections.Counter())
    assert links == (
        '<a href="Traits.aspx?ID=2">modular B, P or S</a>, <a href="Traits.aspx?ID=1">agile</a>'
    )


@pytest.mark.parametrize("traits", ["nonmodular B, P, or S", "modular B, P, or Strange"])
def test_only_a_modular_list_keeps_its_commas(traits):
    assert _TRAIT_ITEM.findall(traits) == traits.split(",")


def test_a_semicolon_between_traits_fails():
    # "agile; unarmed" would be Agile with the value "unarmed"
    with pytest.raises(AssertionError, match="separated by semicolons"):
        _html("**Melee** [one-action] fist +7 (agile; unarmed), **Damage** 1d4 bludgeoning")


@pytest.mark.parametrize("traits", ["agile,, unarmed", "agile, unarmed,", ", agile", ""])
def test_a_lost_trait_fails(traits):
    with pytest.raises(AssertionError, match="empty trait"):
        _link_trait_list(traits, _TRAITS.get, {}, collections.Counter())


def test_persistent_and_splash_of_the_same_type():
    line = _aon(
        "**Ranged** [one-action] grenade +16, **Damage** 2d6 acid, cold, or fire"
        " plus 2 persistent damage and 2 splash damage of the same type"
    )
    damage = parse_attack_damage(line.split("**Damage** ")[1])
    keys = ("formula", "damage_type", "persistent", "splash", "notes")
    assert [{k: d[k] for k in keys if k in d} for d in damage] == [
        {"formula": "2d6", "damage_type": "acid, cold, or fire"},
        {"formula": "2", "damage_type": "acid, cold, or fire", "persistent": True},
        {"formula": "2", "damage_type": "varies", "splash": True, "notes": "of the same type"},
    ]


def test_cantrips_ruled_to_have_no_rank_stay_unranked():
    section = _spells(
        "**Occult Spontaneous Spells** DC 29; **7th** *scrying*;"
        " **Cantrips (unranked)** *daze*, *figment*"
    )
    cantrips = section["spell_list"][1]
    assert cantrips["cantrips"] and "level" not in cantrips and "level_text" not in cantrips
    assert [s["name"] for s in cantrips["spells"]] == ["daze", "figment"]


def test_a_rank_in_the_rituals_label_is_the_lists():
    (rituals,) = _spells("**Rituals (8th)** DC 37; *resurrect*")["spell_list"]
    assert (rituals["level"], [s["name"] for s in rituals["spells"]]) == (8, ["resurrect"])


def test_any_other_cantrips_with_no_rank_fail():
    with pytest.raises(AssertionError, match="Cantrips level not found"):
        _spells("**Occult Spontaneous Spells** DC 29; **7th** *scrying*; **Cantrips** *daze*")


@pytest.mark.parametrize(
    "label, tradition, kind",
    [
        ("Divine Monk Ki Spells", "Divine", "Monk Ki Spells"),  # Stone Giant Monk, PZO9302
        ("Monk Ki Spells", None, "Monk Ki Spells"),
    ],
)
def test_a_monk_entry_keeps_its_tradition(label, tradition, kind):
    section = _spells(f"**{label}** 2 Focus Points, DC 24; **4th** *ki strike*")
    assert (section.get("spell_tradition"), section["spell_type"]) == (tradition, kind)


def test_an_ability_among_the_statistics_goes_after_them():
    skills, palms, items = (
        "**Skills** Society +3",
        "**Greased Palms** Money talks.",
        "**Items** sap",
    )
    moved = _abilities_after_attributes(
        [skills, palms, _STATS, items, "---"], collections.Counter()
    )
    assert moved == [skills, _STATS, items, palms, "---"]
    assert _abilities_after_attributes([skills, palms, _STATS, "---"], collections.Counter()) == [
        skills,
        _STATS,
        palms,
        "---",
    ]


@pytest.mark.parametrize("skills", [["**Skills** Society +3"], []])
def test_statistics_in_order_stay_put(skills):
    lines = [*skills, _STATS, "**Items** sap", "**Greased Palms** Money talks."]
    assert _abilities_after_attributes(list(lines), collections.Counter()) == lines


_AC = "**AC** 24; **Fort** +15, **Ref** +12, **Will** +18"


def test_defenses_after_the_saves_go_to_the_hp_line():
    tail = "; **Immunities** cold; **Weaknesses** fire 5; **Resistances** mental 10"
    assert _defenses_after_hp([_AC + tail, "**HP** 110;"], collections.Counter()) == [
        _AC,
        "**HP** 110" + tail,
    ]


@pytest.mark.parametrize(
    "line",
    [
        _AC + "; +1 status to all saves vs. magic",
        _AC + "; **Resistances** mental 5; +1 status to all saves",
        _AC + "; **HP** 30; **Resistances** mental 5",
    ],
)
def test_any_other_text_after_the_saves_is_left(line):
    lines = [line, "**HP** 110"]
    assert _defenses_after_hp(list(lines), collections.Counter()) == lines


def test_statblock_html_puts_abilities_and_defenses_in_their_place():
    html = _html(
        f"**Skills** Society +3\n**Greased Palms** Money talks.\n{_STATS}\n---\n"
        f"{_AC}; **Resistances** mental 10\n**HP** 110"
    )
    order = [html.index(f"<b>{k}</b>") for k in ("Skills", "Str", "Greased Palms", "AC", "HP")]
    assert order == sorted(order) and html.index("<b>HP</b>") < html.index("<b>Resistances</b>")


def test_defenses_after_the_saves_need_an_hp_line():
    with pytest.raises(AssertionError, match="no HP line"):
        _defenses_after_hp([_AC + "; **Resistances** mental 5", "---"], collections.Counter())


def test_numbered_options_are_the_abilitys_list():
    html = _html("**Mutation** Roll 1d4.\n**1** **Spongy Flesh** Soft.\n**2** **Eyes** Many.")
    assert "Roll 1d4. <ul><li><b>Spongy Flesh</b> Soft.</li><li><b>Eyes</b> Many.</li></ul>" in html


def test_a_gap_in_numbered_options_fails():
    with pytest.raises(AssertionError, match="option 3 after 1"):
        _numbered_options(["**1** **A** a", "**3** **C** c"], collections.Counter())
    with pytest.raises(AssertionError, match="option 2 after 0"):
        _numbered_options(["**2** **B** b"], collections.Counter())


def test_a_bold_number_with_no_bold_name_is_not_an_option():
    assert _numbered_options(["**1** round later"], collections.Counter()) == ["**1** round later"]


def test_a_second_list_of_options_starts_again_at_one():
    lines = ["**1** **A** a", "**2** **B** b", "**Bite** c", "**1** **D** d"]
    assert _numbered_options(lines, collections.Counter()) == [
        "- **A** a",
        "- **B** b",
        "**Bite** c",
        "- **D** d",
    ]


_FIX = ("rule-1", "**Skills** Athletics+15, ", "**Skills** Athletics +15, ")


def test_a_ruled_misprint_is_corrected_and_counted():
    counts = collections.Counter()
    body = "CAPTAIN CREATURE 6\n**Skills** Athletics+15, Society +10"
    assert _correct_misprints(body, [_FIX], counts) == (
        "CAPTAIN CREATURE 6\n**Skills** Athletics +15, Society +10"
    )
    assert counts == {"rule-1": 1}


def test_a_ruled_misprint_no_longer_printed_fails():
    with pytest.raises(AssertionError, match="rule-1: 0 lines"):
        _correct_misprints("**Skills** Athletics +15, Society +10", [_FIX], collections.Counter())


def test_a_ruled_misprint_printed_inside_a_line_fails():
    with pytest.raises(AssertionError, match="0 lines"):
        _correct_misprints(f"See {_FIX[1]}", [_FIX], collections.Counter())


def test_a_ruled_misprint_that_opens_two_lines_fails():
    body = "**Skills** Athletics+15, Society +10\n" * 2
    with pytest.raises(AssertionError, match="rule-1: 2 lines"):
        _correct_misprints(body, [_FIX], collections.Counter())


def test_a_ruling_that_would_match_its_own_correction_fails():
    entry = {"id": "rule-1", "book": "B", "creature": "C", "field": "statblock.line"}
    entry |= {"printed": "**Skills** Stealth +1", "read_as": "**Skills** Stealth +1,"}
    with pytest.raises(AssertionError, match="rule-1"):
        ledger_misprints({"entries": [entry]}, "B")


def test_the_ledgers_misprints_change_only_what_was_misprinted():
    path = Path(__file__).parent / ".." / "overrides" / "corpus_divergences.json"
    entries = [e for e in json.loads(path.read_text())["entries"] if e["field"] == "statblock.line"]
    assert entries
    for e in entries:
        assert e["printed"] != e["read_as"], e["id"]
        ledger_misprints({"entries": entries}, e["book"])  # its own check on each
        numbers = [sorted(re.findall(r"\d+", e[k])) for k in ("printed", "read_as")]
        assert numbers[0] == numbers[1], e["id"]
