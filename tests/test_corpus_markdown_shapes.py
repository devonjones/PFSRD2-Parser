"""Printed shapes Feybound (PZO12015) puts on stat lines (pfsrd2-dlyf)."""

import collections

import pytest

from pfsrd2.corpus_creatures import ledger_creature_skill_names
from pfsrd2.corpus_markdown import _printed_to_aon, _section_rules, join_wrapped, statblock_html
from pfsrd2.creatures import process_grafts, process_skills
from universal.creatures import universal_handle_special_senses

_TRAITS = {"agile": 1, "magical": 2, "versatile": 3, "emotion": 4, "mental": 5}


def _html(body):
    return statblock_html(f"TEST CREATURE 1\n{body}", "Feybound", 9, 10, "remastered", _TRAITS.get)


def test_a_strike_wrapped_after_its_semicolon_joins_as_one_strike():
    lines = join_wrapped(["**Ranged** [one-action] mote +35 (agile);", "**Damage** 3d4+9 fire"])
    assert lines == ["**Ranged** [one-action] mote +35 (agile); **Damage** 3d4+9 fire"]
    assert "</a>), <b>Damage</b> 3d4+9 fire" in _html("\n".join(lines))


def test_a_page_cite_does_not_hide_a_strikes_semicolon():
    html = _html("**Melee** [one-action] claw +9 (agile; page 313); **Damage** 1d6 slashing")
    assert '(<a href="Traits.aspx?ID=1">agile</a>), <b>Damage</b> 1d6 slashing' in html


def test_a_strike_wrapped_with_no_punctuation_still_gets_a_comma():
    lines = join_wrapped(["**Melee** [one-action] fist +9 (agile)", "**Damage** 1d6 fire"])
    assert lines == ["**Melee** [one-action] fist +9 (agile), **Damage** 1d6 fire"]


@pytest.mark.parametrize(
    "strike, before, entry",
    [
        ("Melee", "torch +7 (fire)", "**Damage** 1d4 fire"),
        ("Melee", "torch +7", "**Damage** 1d4 fire"),
        ("Ranged", "sling +8 (range 50 feet)", "**Damage** 1d4 bludgeoning"),
        ("Melee", "pincer +9 (agile)", "**Effect** Grab"),
    ],
)
def test_a_strike_printed_with_no_comma_before_damage_gets_one(strike, before, entry):
    counts = collections.Counter()
    line = _printed_to_aon(f"**{strike}** [one-action] {before} {entry}", counts)
    assert line == f"**{strike}** [one-action] {before}, {entry}"
    assert counts["strike-no-comma"] == 1


def test_attribute_modifiers_printed_with_semicolons_take_commas():
    counts = collections.Counter()
    line = "**Str** +2; **Dex** +3; **Con** +3; **Int** –4; **Wis** +1; **Cha** –2"
    assert _printed_to_aon(line, counts) == line.replace("; ", ", ")
    assert counts["attribute-semicolon"] == 5


@pytest.mark.parametrize("joiner", ["or", "to"])
def test_traits_after_an_action_range_are_linked(joiner):
    html = _html(
        f"**Heart’s Desire** [two-actions] {joiner} [three-actions] (emotion, mental) It wants."
    )
    assert '(<a href="Traits.aspx?ID=4">emotion</a>, <a href="Traits.aspx?ID=5">mental</a>)' in html


def test_a_versatile_pair_printed_as_a_list_is_one_trait():
    html = _html(
        "**Melee** [one-action] fetch weapon +41 (agile, versatile B, P), **Damage** 4d8 slashing"
    )
    assert '<a href="Traits.aspx?ID=3">versatile B or P</a>)' in html


def test_a_versatile_pair_before_another_trait_is_one_trait():
    html = _html(
        "**Melee** [one-action] fetch +41 (versatile B, P, magical), **Damage** 4d8 slashing"
    )
    assert '>versatile B or P</a>, <a href="Traits.aspx?ID=2">magical</a>)' in html


def test_a_versatile_pair_is_two_letters_not_a_word():
    # "versatile B, Piercing" is no pair: left as printed, the stray word fails
    with pytest.raises(AssertionError, match="unknown trait: 'Piercing'"):
        _html("**Melee** [one-action] fetch +41 (versatile B, Piercing), **Damage** 4d8 slashing")


def test_an_empty_skill_entry_fails_with_the_line():
    with pytest.raises(AssertionError, match="empty skill entry"):
        process_skills(("Skills", '<a game-obj="Skills" aonid="16">Stealth</a> +12, ', None, None))


@pytest.mark.parametrize(
    "printed, aon",
    [
        ("**Reactive Strike** [reaction] (page 211)", "**Reactive Strike** [reaction]"),
        ("all-around vision (page 210), low-light vision", "all-around vision, low-light vision"),
        ("(sweep; page 313), **Damage** 1d6", "(sweep), **Damage** 1d6"),
        ("starshine (as asterid, page 134) until", "starshine (as asterid) until"),
        ("*curse of verse* (page 40, DC 26)", "*curse of verse* (DC 26)"),
        ("the Evergrove (see page 189) in", "the Evergrove in"),
        # another book's page is not an in-book cite
        ("injury poisons (*GM Core*, page 248)", "injury poisons (*GM Core*, page 248)"),
        ("(*Pathfinder Bestiary* 6, page 81)", "(*Pathfinder Bestiary* 6, page 81)"),
        ("(page 61, *Pathfinder Bestiary* 43)", "(page 61, *Pathfinder Bestiary* 43)"),
        ("Rend (page 70; at will)", "Rend (at will)"),
        ("described on page 139 of *Player Core*", "described on page 139 of *Player Core*"),
    ],
)
def test_an_in_book_page_cite_is_dropped_and_counted(printed, aon):
    counts = collections.Counter()
    assert _printed_to_aon(printed, counts) == aon
    assert counts["in-book-page-cite"] == (printed != aon)


@pytest.mark.parametrize(
    "printed, place",
    [
        (
            "tremorsense (imprecise) within their entire bound home",
            "within their entire bound home",
        ),
        # Ovinnik, PZO2107 and PZO12009
        (
            "tremorsense (imprecise) within their entire bound granary or storeroom",
            "within their entire bound granary or storeroom",
        ),
        (
            "tremorsense (imprecise) within their entire bound area (home, granary, bath, and so on)",
            "within their entire bound area (home, granary, bath, and so on)",
        ),
    ],
)
def test_a_printed_bound_sense_passes_through_and_parses_as_aon_does(printed, place):
    # print's form (Kikimora, House Spirit Mob, Ovinnik) reaches the parser as is
    assert _printed_to_aon(printed, collections.Counter()) == printed
    (sense,) = universal_handle_special_senses([printed])
    assert sense["name"] == "tremorsense"
    assert [m["name"] for m in sense["modifiers"]] == ["imprecise", place]


def test_a_creature_scoped_skill_misprint_maps_for_that_creature_only():
    ledger = {
        "entries": [
            {
                "id": "x-sangoi-intimidate",
                "book": "PZO12015",
                "creature": "Sangoi",
                "field": "statistics.skills[].name",
                "printed": "Intimidate",
                "aon": "Intimidation",
            },
            # another field's entry is not a skill mapping
            {
                "id": "x-trait",
                "book": "PZO12015",
                "creature": "Other",
                "field": "traits[].name",
                "printed": "fey",
                "aon": "Fey",
            },
            # an unlinked skill (aon null) is not a mapping
            {
                "id": "x-unlinked",
                "book": "PZO12015",
                "creature": "Other",
                "field": "statistics.skills[].name",
                "printed": "Sense Motive",
                "aon": None,
            },
        ]
    }
    names = ledger_creature_skill_names(ledger, "PZO12015")
    assert names == {"Sangoi": {"Intimidate": ("x-sangoi-intimidate", "Intimidation")}}
    assert ledger_creature_skill_names(ledger, "PZO2102") == {}
    counts = collections.Counter()
    html = statblock_html(
        "SANGOI CREATURE 7\n**Skills** Intimidate +13",
        "Feybound",
        9,
        145,
        "remastered",
        _TRAITS.get,
        names["Sangoi"],
        counts,
    )
    assert '<a href="Skills.aspx?ID=' in html and ">Intimidate</a> +13" in html
    assert counts["x-sangoi-intimidate"] == 1
    with pytest.raises(AssertionError, match="unknown skill: 'Intimidate'"):
        _html("**Skills** Intimidate +13")


def test_an_ability_s_prose_keeps_print_s_en_dash_and_a_stat_takes_a_hyphen():
    # Orphne's Hollow Grace (PZO12015 printed 138): AoN prints "–1" in prose
    html = _html(
        "**Str** +1, **Dex** +4, **Con** +2, **Int** –4, **Wis** +3, **Cha** –1\n"
        "**Hollow Grace** (emotion) 30 feet. Living creatures take a –1 status penalty.\n"
        "- **Trick** The target takes a –2 penalty."
    )
    assert "<b>Int</b> -4" in html and "<b>Cha</b> -1" in html
    assert "take a –1 status penalty" in html
    assert "takes a –2 penalty" in html


def _hazard(body):
    return statblock_html(f"TEST HAZARD 1\n{body}", "Feybound", 9, 10, "remastered", _TRAITS.get)


def test_a_hazard_s_stealth_is_a_stat_and_takes_a_hyphen():
    # Town Hall Fire (PZO90145): AoN prints "Stealth -10"; the hazard parser needs it
    html = _hazard(
        "**Stealth** –10; initiative modifier is +5\n**Burn** The creature takes a –2 penalty."
    )
    assert "<b>Stealth</b> -10;" in html
    assert "takes a –2 penalty" in html


def test_a_parenthesis_on_a_stealth_line_is_prose_and_keeps_the_en_dash():
    # Quicksand (PZO12002, PZO2101): print and AoN both print "(or –10 ...)"
    html = _hazard(
        "**Stealth** +12 (trained) (or –10 and no minimum proficiency if the surface is disturbed)"
    )
    assert "<b>Stealth</b> +12 (trained) (or –10 and no minimum proficiency" in html


def test_a_strike_s_modifier_takes_a_hyphen():
    html = _html("**Melee** [one-action] claw –1 (agile), **Damage** 1d4 slashing")
    assert "claw -1" in html and "–1" not in html


def test_a_nested_parenthesis_on_a_stealth_line_stops_the_conversion():
    with pytest.raises(AssertionError, match="nested or open parenthesis"):
        _hazard("**Stealth** +12 (trained) (or –10 (if disturbed) and no minimum proficiency)")


@pytest.mark.parametrize("stealth", ["**Stealth** +12 (trained", "**Stealth** +12 trained) –10"])
def test_an_unclosed_or_stray_parenthesis_on_a_stealth_line_stops_the_conversion(stealth):
    with pytest.raises(AssertionError, match="nested or open parenthesis"):
        _hazard(stealth)


@pytest.mark.parametrize("glyph", ["one-action", "two-actions", "reaction", "free-action"])
def test_an_action_s_lower_case_name_is_capitalised(glyph):
    counts = collections.Counter()
    line = _printed_to_aon(f"**jaws of doom** [{glyph}] (attack); **Effect** jaws", counts)
    assert line == f"**Jaws of doom** [{glyph}] (attack); **Effect** jaws"
    assert counts["action-name-case"] == 1


@pytest.mark.parametrize(
    "line",
    [
        "**Melee** [one-action] jaws +9 (agile), **Damage** 1d6 piercing",
        "**Perception** +0; darkvision, scent",
        "**tactics** The soldiers use [one-action] to Stride.",
        "**Slam** [one-action] The zombie makes a **jaws** [one-action] Strike.",
    ],
)
def test_no_other_lower_case_name_is_capitalised(line):
    counts = collections.Counter()
    assert _printed_to_aon(line, counts) == line
    assert not counts["action-name-case"]


@pytest.mark.parametrize("above", ["[LE] [MEDIUM]", "[UNIQUE]", "---"])
def test_no_line_joins_a_trait_line_or_a_rule(above):
    lines = ["TEST CREATURE 1", above, "Male human", "cultist", "**Perception** +10"]
    assert join_wrapped(lines) == [*lines[:2], "Male human cultist", lines[4]]


def test_the_subtitle_under_the_traits_is_a_line_of_its_own():
    html = _html("[LE] [MEDIUM]\nMale human cultist\n**Perception** +10")
    assert "</a><br>Male human cultist<br><b>Perception</b>" in html


def test_text_on_the_trait_line_fails():
    with pytest.raises(AssertionError, match="text on the trait line"):
        _html("[LE] [MEDIUM] Male human cultist\n**Perception** +10")


def test_a_subtitle_gives_its_words_as_grafts():
    sb = {"creature_type": {}}
    process_grafts(sb, [("Graft", "Male human fighter 2", None, None)])
    grafts = sb["creature_type"]["grafts"]
    assert [(g["name"], g.get("value")) for g in grafts] == [
        ("Male", None),
        ("human", None),
        ("fighter", 2),
    ]


@pytest.mark.parametrize("text", ["--- Male human", "Perception +6; darkvision", "Male _ human"])
def test_a_graft_without_a_letter_fails(text):
    with pytest.raises(AssertionError, match="a graft without a letter"):
        process_grafts({"creature_type": {}}, [("Graft", text, None, None)])


@pytest.mark.parametrize(
    "abilities",
    [["**Natural Camouflage** Hides."], ["**Natural Camouflage** Hides.", "**Slither** Slides."]],
)
def test_a_rule_printed_above_an_ability_before_ac_moves_below_it(abilities):
    # nmx1b, PZOPFB0001 Ssalarn: the book's rule stands above the abilities, not AC
    counts = collections.Counter()
    lines = ["**Str** +4", "---", *abilities, "**AC** 18", "**HP** 30"]
    lines += ["---", "**Speed** 30 feet"]
    out = _section_rules(lines, counts)
    assert out == [
        "**Str** +4",
        *abilities,
        "---",
        "**AC** 18",
        "**HP** 30",
    ] + [
        "---",
        "**Speed** 30 feet",
    ]
    assert counts["section-rule-dropped"] == counts["section-rule-added"] == 1


def test_a_block_with_no_rule_above_its_abilities_gets_one_before_ac_only():
    counts = collections.Counter()
    lines = [
        "**Items** a net",
        "**Natural Camouflage** Hides.",
        "**AC** 18",
        "---",
        "**Speed** 30 feet",
    ]
    assert _section_rules(lines, counts) == lines[:2] + ["---"] + lines[2:]
    assert counts["section-rule-dropped"] == 0


@pytest.mark.parametrize(
    "printed,aon,rule",
    [
        (
            "**Damage** 1d6+3 bludgeoning, slashing, or piercing damage",
            "**Damage** 1d6+3 bludgeoning, piercing, or slashing damage",
            "damage-bps-order",
        ),
        (
            "**Damage** 1d8 piercing or bola bolt",
            "**Damage** 1d8 piercing (or bola bolt)",
            "damage-or-bola-bolt",
        ),
        (
            "**Damage** 1d8+2 piercing or bola bolt",
            "**Damage** 1d8+2 piercing (or bola bolt)",
            "damage-or-bola-bolt",
        ),
    ],
)
def test_a_damage_printed_in_another_shape_reads_as_aon_has_it(printed, aon, rule):
    counts = collections.Counter()
    line = _printed_to_aon(f"**Melee** [one-action] mayhem +9 (nonlethal), {printed}", counts)
    assert line == f"**Melee** [one-action] mayhem +9 (nonlethal), {aon}"
    assert counts[rule] == 1


@pytest.mark.parametrize(
    "printed",
    [
        # the types in another order outside a Damage entry are prose, not a shape
        "**Effect** it deals bludgeoning, slashing, or piercing damage",
        # nor in a later entry after a Damage entry on the same line
        "**Damage** 1d6 fire, **Effect** it deals bludgeoning, slashing, or piercing damage",
        # bola bolt in the middle of a Damage entry is no ammunition note
        "**Damage** 1d8 piercing or bola bolt plus 1d6 fire",
    ],
)
def test_a_damage_shape_reads_only_where_it_is_printed(printed):
    counts = collections.Counter()
    line = f"**Melee** [one-action] mayhem +9 (nonlethal), {printed}"
    assert _printed_to_aon(line, counts) == line
    assert not counts["damage-bps-order"] and not counts["damage-or-bola-bolt"]


@pytest.mark.parametrize(
    "top", ["**Skills** Stealth +8", "**Languages** Tien", "**Perception** +8; darkvision"]
)
def test_a_rule_above_the_attributes_goes_when_ac_has_its_own(top):
    # nmx1b, PZOPFS0106 Soulbound Dolls printed 21: rules above Str and above AC
    counts = collections.Counter()
    lines = [
        top,
        "---",
        "**Str** –2",
        "**Fragments** Text.",
        "---",
        "**AC** 20",
    ]
    lines += ["**HP** 23", "**Speed** 20 feet"]
    out = _section_rules(lines, counts)
    assert out == [top, "**Str** –2", "**Fragments** Text.", "---"] + [
        "**AC** 20",
        "**HP** 23",
        "---",
        "**Speed** 20 feet",
    ]
    assert counts["section-rule-dropped"] == counts["section-rule-added"] == 1


def test_a_rule_under_the_speed_line_goes_before_an_ability_too():
    # nmx1b, PZOPFS0104 Frog Swarm printed 18: rules above HP and under Speed, no Strike
    counts = collections.Counter()
    lines = ["**Str** –2", "---", "**AC** 13", "---", "**HP** 12", "**Speed** 30 feet", "---"]
    lines += ["**Distraction** [two-actions] Text."]
    out = _section_rules(lines, counts)
    assert out == ["**Str** –2", "---", "**AC** 13", "**HP** 12", "---", "**Speed** 30 feet"] + [
        "**Distraction** [two-actions] Text."
    ]
    assert counts["section-rule-dropped"] == 2 and counts["section-rule-added"] == 1


@pytest.mark.parametrize(
    "printed",
    [
        # nmx1b: a rule above Str that no top stat stands over is no PZOPFS0106 rule
        "**Initiative** Perception +5|---|**Str** +1|---|**AC** 15|**HP** 8|---|**Speed** 35 feet",
        # a plain line between the rule and an unruled AC is no ability (Ssalarn)
        "**Str** +1|---|a plain line|**AC** 15|**HP** 8|---|**Speed** 35 feet",
    ],
)
def test_a_rule_the_book_rules_dont_cover_stays(printed):
    counts = collections.Counter()
    ruled = "|".join(_section_rules(printed.split("|"), counts))
    assert ruled.startswith(printed.split("|---|")[0] + "|---|")
    assert counts["section-rule-dropped"] == 0


@pytest.mark.parametrize(
    "line",
    [
        # a semicolon after words, not a modifier, stays
        "**Str** +1, **Dex** +2 (see below); **Con** +3, **Int** +0, **Wis** +1, **Cha** +0",
        # a Strike named inside another entry is no Strike line
        "**Effect** it makes a **Melee** jaws +9 **Damage** 1d6 piercing",
    ],
)
def test_a_separator_form_reads_only_where_it_is_printed(line):
    counts = collections.Counter()
    assert _printed_to_aon(line, counts) == line
    assert not counts["attribute-semicolon"] and not counts["strike-no-comma"]
