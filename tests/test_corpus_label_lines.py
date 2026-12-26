"""A stat-block line that opens on a label belongs to the ability above it (l8r5, wk2s)."""

import collections

import pytest

from pfsrd2 import creatures, hazard
from pfsrd2.corpus_markdown import _printed_to_aon, join_wrapped, statblock_html
from pfsrd2.creatures import label_name_pass, process_offensive_action
from universal.ability import is_ability_label, stat_heading_pass

_CREATURE = "TEST BEAST CREATURE 1"
_POX = "**Bog Pox** (disease) **Saving Throw** DC 17 Fortitude; **Stage 1** sickened 1 (1 round);"


def _joined(*lines, head=_CREATURE):
    return join_wrapped([head, *lines])[1:]


@pytest.mark.parametrize(
    "above, line",
    [
        (_POX, "**Stage 2** sickened 2 (1 round)"),
        (_POX, "**Stage 10** dead"),
        ("**Glare** [one-action]", "**Prerequisites** The beast is awake;"),
        ("**Bog Pox** (disease)", "**Saving Throw** DC 17 Fortitude;"),
        ("**Bog Pox** **Saving Throw** DC 17;", "**Maximum Duration** 6 rounds;"),
        ("**Bog Pox** **Saving Throw** DC 17;", "**Maximum duration** 6 rounds;"),
        ("**Bog Pox** **Saving Throw** DC 17;", "**Onset** 1 day;"),
        ("**Glare** [one-action] Attempt a save.", "**Critical Success** Unaffected."),
        ("**Glare** [one-action]", "**Requirements** The beast is awake;"),
        ("**Glare** [reaction]", "**Trigger** The beast wakes;"),
        ("**Glare** [one-action]", "**Frequency** once per day;"),
        ("**Glare** [one-action] **Requirements** It is awake;", "**Effect** It glares."),
        ("- *Recharge Spell* [one-action] **Cost** 1 Mythic Point;", "**Effect** It recharges."),
        ("- **Gas** (arcane) A cloud flows out.", "**Failure** The target is enfeebled 1."),
        ("| in | its | jaws. |", "**Effect** It flings."),
        ("**Strangle** [one-action]", "**Effect** It squeezes."),
    ],
)
def test_a_label_line_joins_the_ability_above(above, line):
    assert _joined(above, line) == [f"{above} {line}"]


def test_a_label_wrapped_before_its_value_joins():
    assert _joined("**Glare** Save.", "**Success**", "Fine.") == [
        "**Glare** Save. **Success** Fine."
    ]


def test_a_special_entry_stays_its_own():
    assert len(_joined("**Speed** 35 feet", "**Special** mount")) == 2


def test_label_lines_in_a_row_all_join_the_one_ability():
    lines = _joined(
        "**Glare** Save.", "**Success** Fine.", "**Failure** Bad.", "**Bite** It bites."
    )
    assert lines == ["**Glare** Save. **Success** Fine. **Failure** Bad.", "**Bite** It bites."]


@pytest.mark.parametrize(
    "name", ["Effective Bite", "Success Story", "Stage Fright", "Immunity to Magic"]
)
def test_an_ability_whose_name_only_starts_like_a_label_stays_its_own(name):
    assert len(_joined("**Glare** Save.", f"**{name}** It bites.")) == 2


@pytest.mark.parametrize(
    "above",
    [
        "**Melee** [one-action] foot +17, **Damage** 2d10 bludgeoning",
        "**Ranged** [one-action] rock +17, **Damage** 2d10 bludgeoning",
        "**Perception** +5",
        "**Languages** Common",
        "**Language** Common",
        "**Range** [one-action] rock +17, **Damage** 2d10 bludgeoning",
        "**Skills** Stealth +5",
        "**Str** +1",
        "**Items** club",
        "**AC** 15",
        "**HP** 40",
        "**Speed** 40 feet",
        "**Immunities** fire",
        "**Immunity** fire",
        "**Immune** fire",
        "**Weaknesses** cold 5",
        "**Weakness** cold 5",
        "**Resistances** cold 5",
        "**Resistance** cold 5",
        "**Resist** cold 5",
        "**Divine Innate Spells** DC 17; **1st** *fear*",
        "**Kereek’s Arcane Spontaneous Spells** DC 22; **1st** *fear*",
        "**Kereek's Arcane Spontaneous Spells** DC 22; **1st** *fear*",
        "**Rituals** DC 17; **1st** *fear*",
        "**Witch Hexes** DC 17; **1st** *fear*",
        "**Occult Spells Known** DC 17; **1st** *fear*",
        "[UNCOMMON]",
        "---",
    ],
)
def test_a_label_line_with_no_ability_above_fails(above):
    with pytest.raises(AssertionError, match="no ability above it"):
        _joined(above, "**Success** Half damage.")


def test_a_label_line_right_under_the_header_fails():
    with pytest.raises(AssertionError, match="no ability above it"):
        _joined("**Success** Half damage.")


@pytest.mark.parametrize(
    "name", ["Kereek’s Arcane Spontaneous", "Kereek's Arcane", "Divine Innate"]
)
def test_a_spell_list_wraps_onto_its_next_rank(name):
    lines = _joined(f"**{name} Spells** DC 22; **2nd** *slow*;", "**1st** *fear*")
    assert lines == [f"**{name} Spells** DC 22; **2nd** *slow*; **1st** *fear*"]


@pytest.mark.parametrize(
    "line",
    [
        "**2nd** *slow*",
        "**(7th)** *true seeing*",
        "**Cantrips** *daze*",
        "**Cantrips (1st)** *daze*",
        "**Constant** (6th) *fly*",
        "**Constant (10th)** *fly*",
    ],
)
@pytest.mark.parametrize(
    "label",
    [
        "Occult Innate Spells",
        "Rituals",
        "Champion Focus Spell",
        "Witch Hexes",
        "Occult Spells Known",
    ],
)
def test_each_form_of_a_next_rank_joins_its_spell_list(label, line):
    above = f"**{label}** DC 16; **3rd** *fear*;"
    assert _joined(above, line, "**Bite** It bites.") == [f"{above} {line}", "**Bite** It bites."]


def test_ranks_on_several_lines_all_join():
    ranks = ("**2nd** *slow*;", "**Cantrips (3rd)** *daze*;", "**Constant (3rd)** *fly*")
    assert _joined("**Occult Innate Spells** DC 16;", *ranks) == [
        "**Occult Innate Spells** DC 16; " + " ".join(ranks)
    ]


@pytest.mark.parametrize("line", ["**Constant Gaze** It stares.", "**Cantrips Aplenty** It casts."])
def test_an_ability_named_like_a_rank_stays_its_own(line):
    assert len(_joined("**Occult Innate Spells** DC 16; **1st** *fear*", line)) == 2


@pytest.mark.parametrize(
    "above, line",
    [
        ("**Bite** It bites.", "**2nd** *fear*"),  # no spell list above
        ("**Occult Innate Spells** DC 16;", "**Surge** It casts. **2nd** *fear*"),
    ],
)
def test_a_rank_joins_only_a_spell_list_and_only_from_the_line_start(above, line):
    assert _joined(above, line) == [above, line]


@pytest.mark.parametrize("label", ["Resistances", "Weaknesses"])
def test_defenses_an_ability_grants_stay_in_it(label):
    above = "**Meld** [two-actions] It loses its fly Speed and gains **Immunities** healing;"
    line = f"**{label}** physical 3; and the following Strike."
    assert _joined(above, line) == [f"{above} {line}"]


def test_defenses_a_plural_subject_gains_stay_in_the_ability():
    # Stone Spider, PZO14008
    above = "**Inhabit Vessel** [two-actions] (manipulate) While Inhabiting the Vessel, they lose their fly Speed and gain **Immunities** healing, nonlethal;"
    line = "**Resistances** physical 6 (except bludgeoning); **Speed** 25 feet, climb 25 feet; and the following Strike."
    assert _joined(above, line) == [f"{above} {line}"]


def test_only_a_defense_after_a_semicolon_joins_granted_immunities():
    above = "**Meld** [two-actions] It gains **Immunities** healing"
    assert len(_joined(f"{above};", "**Bite** It bites.")) == 2
    assert len(_joined(above, "**Resistances** fire 5")) == 2
    # another label comes between, so the ability's list of defenses is over
    assert len(_joined(f"{above}; **Speed** 20 feet;", "**Resistances** fire 5")) == 2


def test_a_creatures_own_defenses_keep_their_line():
    above = "**HP** 20; **Immunities** object immunities;"
    assert len(_joined(above, "**Resistances** fire 5")) == 2


def test_an_ability_named_like_a_defense_takes_a_label():
    lines = _joined("**Runic Resistance** [one-action]", "**Effect** It glows.")
    assert lines == ["**Runic Resistance** [one-action] **Effect** It glows."]


@pytest.mark.parametrize("label", ["Melee", "Ranged", "Range"])
def test_a_strikes_own_damage_and_effect_still_join_with_a_comma(label):
    (line,) = _joined(
        f"**{label}** [one-action] trunk +9 (reach 10 feet)", "**Effect** grabbing trunk"
    )
    assert line.endswith("(reach 10 feet), **Effect** grabbing trunk")


def test_a_hazards_label_lines_stay_apart():
    lines = ["**Spring** [reaction] Save.", "**Success** Fine."]
    assert _joined(*lines, head="TEST PIT HAZARD 1") == lines


def test_a_strike_misprinted_range_is_a_strike_of_its_own():
    lines = _joined("**Melee** [one-action] claw +18", "**Range** [one-action] sand +17")
    counts = collections.Counter()
    assert [_printed_to_aon(line, counts) for line in lines][
        1
    ] == "**Ranged** [one-action] sand +17"
    assert counts["range-strike"] == 1


@pytest.mark.parametrize("line", ["**Range** 30 feet", "**Hurl** **Range** [one-action] sand"])
def test_a_range_label_that_opens_no_strike_is_left_alone(line):
    assert _printed_to_aon(line, collections.Counter()) == line


_VOID = " The creature takes double damage, is knocked prone, and takes a –10-foot circumstance penalty."


def test_watery_voids_misprinted_degree_is_the_critical_failure():
    counts = collections.Counter()
    line = f"**Critical Success** Unaffected. **Failure** Bad. **Critical Success**{_VOID}"
    assert _printed_to_aon(line, counts) == (
        f"**Critical Success** Unaffected. **Failure** Bad. **Critical Failure**{_VOID}"
    )
    assert counts["watery-void-critical-failure"] == 1


def _html(*lines, head=_CREATURE):
    block = "\n".join([head, "[UNCOMMON]", *lines])
    return statblock_html(block, "Test Book", 1, 5, "remastered", lambda name: None)


@pytest.mark.parametrize(
    "lines",
    [
        ("**Glare** Save.", "**Success** Fine.", "**Success** Bad."),
        ("**Glare** Save. **Critical Failure** Fine. **Critical Failure** Bad.",),
        # two options of one ability: the parser reads both bullets as its text
        (
            "**Breath** Two ways.",
            "- **Gas** Save.",
            "**Failure** A.",
            "- **Ice** Save.",
            "**Failure** B.",
        ),
    ],
)
def test_a_degree_printed_twice_in_one_ability_fails(lines):
    with pytest.raises(AssertionError, match="printed twice in one ability"):
        _html(*lines)


def test_a_hazards_repeated_degree_fails():
    lines = ("**Spring** [reaction] Save.", "**Success** Fine.", "**Success** Bad.")
    with pytest.raises(AssertionError, match="printed twice in one ability"):
        _html(*lines, head="TEST PIT HAZARD 1")


def test_each_ability_has_its_own_degrees():
    degrees = [
        f"**{d}** A." for d in ("Critical Success", "Success", "Failure", "Critical Failure")
    ]
    html = _html("**Glare** Save.", *degrees, "**Gaze** Save.", *degrees)
    assert html.count("Critical Failure") == 2


@pytest.mark.parametrize(
    "printed, aon, rule",
    [
        ("**Weakness** silver 5", "**Weaknesses** silver 5", "weakness-singular"),
        ("**Resistance** cold 5", "**Resistances** cold 5", "resistance-singular"),
        ("**HP** 9; **Weakness** fire 5", "**HP** 9; **Weaknesses** fire 5", "weakness-singular"),
        (
            "**HP** 9; **Resistance** fire 5",
            "**HP** 9; **Resistances** fire 5",
            "resistance-singular",
        ),
        ("**HP** 9; **Resist** fire 5", "**HP** 9; **Resistances** fire 5", "resistance-singular"),
        ("**HP** 9; **Weaknesses:** fire 5", "**HP** 9; **Weaknesses** fire 5", "weaknesses-colon"),
        ("**Immunity** disease", "**Immunities** disease", "immunity-singular"),
        ("**HP** 9; **Immunity** disease", "**HP** 9; **Immunities** disease", "immunity-singular"),
        ("**HP** 9; **Immune** visual", "**HP** 9; **Immunities** visual", "immunity-singular"),
        (
            "**Champion Focus Spell** DC 46, 3 Focus Points;",
            "**Champion Focus Spells** DC 46, 3 Focus Points;",
            "focus-spell-singular",
        ),
        (
            "**Pox** **Saving throw** DC 15; **Maximum duration** 3 rounds",
            "**Pox** **Saving Throw** DC 15; **Maximum Duration** 3 rounds",
            "affliction-label-case",
        ),
    ],
)
def test_a_label_printed_another_way_takes_the_usual_form(printed, aon, rule):
    counts = collections.Counter()
    assert _printed_to_aon(printed, counts) == aon
    assert counts[rule]


def _offensive(text):
    section = {"name": "Glare", "text": text, "sections": []}
    return process_offensive_action(section, None)["ability"]


@pytest.mark.parametrize(
    "line",
    [
        "**Curse** The target gains **Weakness** cold 5 and **Resistance** fire 5.",
        "**Curse** The target gains **Immunity** fire and **Immune** cold.",
        "**Champion Focus Spell** *lay on hands*",
        "**Curse** It casts its **Champion Focus Spell** DC 20.",
    ],
)
def test_a_label_out_of_its_place_is_left_alone(line):
    assert _printed_to_aon(line, collections.Counter()) == line


def test_joined_degrees_are_the_abilitys_fields():
    ability = _offensive(
        "Attempt a save. <b>Critical Success</b> Unaffected. <b>Success</b> Dazzled."
        " <b>Failure</b> Blinded. <b>Critical Failure</b> As failure, for longer."
    )
    assert ability["text"] == "Attempt a save."
    assert ability["critical_success"] == "Unaffected."
    assert ability["critical_failure"] == "As failure, for longer."


def test_joined_stages_are_the_afflictions():
    ability = _offensive(
        "<b>Saving Throw</b> DC 17 Fortitude; <b>Stage 1</b> sickened 1 (1 round);"
        " <b>Stage 2</b> sickened 2 (1 round)"
    )
    assert [s["name"] for s in ability["stages"]] == ["Stage 1", "Stage 2"]


@pytest.mark.parametrize(
    "name", ["Success", "Stage 2", "stage 2", "Maximum duration", "Requirements"]
)
def test_an_ability_named_after_a_label_fails(name):
    struct = {
        "stat_block": {
            "abilities": [{"type": "stat_block_section", "subtype": "ability", "name": name}]
        }
    }
    with pytest.raises(AssertionError, match="named after a label"):
        label_name_pass(struct)


def test_other_ability_names_pass():
    names = ["Stage Fright", "Stage 2 Toxin", "Special", "Effective Bite", "Rangefinder"]
    assert not any(is_ability_label(n) for n in names)
    label_name_pass(
        {
            "abilities": [
                {"type": "stat_block_section", "subtype": "ability", "name": n} for n in names
            ]
        }
    )


@pytest.mark.parametrize(
    "name",
    [
        *("10th", "(7th)", "Cantrips", "Cantrips (1st)", "Constant", "Constant (4th)", "constant"),
        *("Cantrip", "Cantrips (1st", "Constant 5th", "9th Rank", "9th level", "Weakness:"),
        *("Weakness", "Weaknesses", "Resist", "Resistance", "Resistances"),
        *("Immune", "Immunity", "Immunities"),
    ],
)
def test_an_ability_named_after_a_stat_heading_fails(name):
    with pytest.raises(AssertionError, match="named after a stat heading"):
        stat_heading_pass(
            {"abilities": [{"type": "stat_block_section", "subtype": "ability", "name": name}]}
        )


def test_names_that_only_start_like_a_stat_heading_pass():
    names = ["Constant Gaze", "Runic Resistance", "Immunity to Magic", "10th Life", "Soul Spells"]
    stat_heading_pass(
        {
            "abilities": [
                {"type": "stat_block_section", "subtype": "ability", "name": n} for n in names
            ]
        }
    )


def test_an_ability_without_a_name_fails():
    with pytest.raises(KeyError):
        stat_heading_pass({"abilities": [{"type": "stat_block_section", "subtype": "ability"}]})


def _stub_finish(monkeypatch, *keep):
    for name in creatures._finish_creature.__code__.co_names:
        if name not in keep and callable(getattr(creatures, name, None)):
            monkeypatch.setattr(creatures, name, lambda *a, **k: None)
    return type("Options", (), {"skip_schema": True})()


def test_finish_creature_checks_the_stat_headings_outside_the_family(monkeypatch):
    options = _stub_finish(monkeypatch, "stat_heading_pass")
    ranks = [{"type": "stat_block_section", "subtype": "ability", "name": "10th"}]
    struct = {"name": "Beast", "stat_block": {"creature_type": {"family": {"abilities": ranks}}}}
    creatures._finish_creature(struct, options)
    for part in ("offense", "defense"):
        stat_block = {**struct["stat_block"], part: {"abilities": ranks}}
        with pytest.raises(AssertionError, match="named after a stat heading"):
            creatures._finish_creature({"name": "Beast", "stat_block": stat_block}, options)


def test_parse_hazard_checks_the_stat_headings(monkeypatch):
    struct = {
        "name": "Pit",
        "sections": [],
        "hazard": {
            "abilities": [{"type": "stat_block_section", "subtype": "ability", "name": "Weakness"}]
        },
    }
    stubs = {
        "parse_universal": [],
        "entity_pass": [],
        "restructure_hazard_pass": struct,
        "edition_from_alternate_link": "legacy",
    }
    for name in hazard.parse_hazard.__code__.co_names:
        if name != "stat_heading_pass" and callable(getattr(hazard, name, None)):
            monkeypatch.setattr(hazard, name, lambda *a, _n=name, **k: stubs.get(_n))
    options = type("Options", (), {"skip_schema": True, "dryrun": True, "stdout": True})()
    with pytest.raises(AssertionError, match="named after a stat heading: Weakness"):
        hazard.parse_hazard("pit.html", options)


def test_finish_creature_checks_the_names(monkeypatch):
    # every other call in _finish_creature is stubbed: no site or store needed
    options = _stub_finish(monkeypatch, "label_name_pass")
    abilities = [{"type": "stat_block_section", "subtype": "ability", "name": "Success"}]
    struct = {"name": "Beast", "stat_block": {"abilities": abilities}}
    with pytest.raises(AssertionError, match="named after a label"):
        creatures._finish_creature(struct, options)
