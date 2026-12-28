"""Printed shapes of two Pathfinder Society quests: PZOPFQ0007 (PFSRD2-Parser-v6br)
and PZOPFQ0008 (PFSRD2-Parser-aih6)."""

import collections

import pytest

from pfsrd2.corpus_creatures import block_probe, ledger_creature_skill_names, load_ledger
from pfsrd2.corpus_markdown import _label_skills, _printed_to_aon, statblock_html
from universal.spells import parse_spell_block

_STATS = "**Str** +0, **Dex** +4, **Con** +1, **Int** +1, **Wis** +0, **Cha** +4"


def _html(body, kind="CREATURE", skill_names=None, counts=None):
    text = f"TEST {kind} 1\n{body}"
    return statblock_html(text, "Quest", 9, 10, "legacy", {"agile": 1}.get, skill_names, counts)


def _spells(line):
    html = _html(line).split('<span class="hanging-indent">')[1].split("</span>")[0]
    label, _, body = html.removeprefix("<b>").partition("</b>")
    return parse_spell_block(label, body.strip())


def test_bold_skills_with_no_label_take_it():
    counts = collections.Counter()
    html = _html(f"**Acrobatics** +9, **Aspis Consortium Lore** +7\n{_STATS}", counts=counts)
    assert counts["skills-label-added"] == 1
    assert (
        '<b>Skills</b> <a href="Skills.aspx?ID=1">Acrobatics</a> +9, '
        '<a href="Skills.aspx?ID=8">Aspis Consortium Lore</a> +7<br>'
    ) in html


@pytest.mark.parametrize("name", ["Intimidate", "Sneak Attack"])
def test_a_name_there_that_is_no_skill_fails(name):
    with pytest.raises(AssertionError, match=f"unknown skill: '{name}'"):
        _html(f"**Acrobatics** +9, **{name}** +7\n{_STATS}")


@pytest.mark.parametrize(
    "line",
    [
        "**Acrobatics** +9, **Stealth** hides well",
        "**Acrobatics** +9, Stealth +7",
        "**Acrobatics** +9; **Stealth** +7",
        "**Stealth** The spy hides.",
    ],
)
def test_a_line_that_is_no_plain_list_of_skills_fails(line):
    with pytest.raises(AssertionError, match="not a plain list of skills"):
        _html(f"{line}\n{_STATS}")


@pytest.mark.parametrize("first", ["**Skills** Arcana +5", "**Arcana** +5"])
def test_a_second_skills_line_fails(first):
    with pytest.raises(AssertionError, match="a second skills line"):
        _html(f"{first}\n**Acrobatics** +9\n{_STATS}")


@pytest.mark.parametrize(
    "lines",
    [
        ["**Sneak Attack** +9, **Stealth** +7", _STATS],  # opens on no skill
        ["**Aspis Consortium Lore** +7, **Stealth** +7", _STATS],  # on a Lore
        [_STATS, "**Stealth** +9"],  # below the attributes
        ["**Stealth** +9"],  # no attributes
    ],
)
def test_no_other_line_takes_the_skills_label(lines):
    counts = collections.Counter()
    assert _label_skills(list(lines), counts) == lines
    assert not counts


def test_a_hazard_s_stealth_takes_no_skills_label():
    html = _html("**Stealth** +9\n---\n**AC** 18", kind="HAZARD")
    assert "<b>Stealth</b> +9" in html and "Skills" not in html


@pytest.mark.parametrize(
    "printed, aon",
    [
        (
            "**AC** 19; **Fortitude** +6, **Reflex** +12, **Will** +9",
            "**AC** 19; **Fort** +6, **Ref** +12, **Will** +9",
        ),
        ("**AC** 19; Fort +6, **Reflex** +12", "**AC** 19; Fort +6, **Ref** +12"),
        ("**AC** 19; **Fortitude** +6, Ref +12", "**AC** 19; **Fort** +6, Ref +12"),
        (
            "**Melee** [one-action] +10 kukri (agile), **Damage** 1d6+5 slashing",
            "**Melee** [one-action] kukri +10 (agile), **Damage** 1d6+5 slashing",
        ),
        (
            "**Ranged** [one-action] +10 hand crossbow (agile), **Damage** 1d6 piercing",
            "**Ranged** [one-action] hand crossbow +10 (agile), **Damage** 1d6 piercing",
        ),
    ],
)
def test_printed_form_becomes_aon_s(printed, aon):
    assert _printed_to_aon(printed, collections.Counter()) == aon


@pytest.mark.parametrize(
    "line",
    [
        "**Iron Will** The guard gets **Fortitude** and **Reflex** bonuses.",
        "**AC** 19; **Fortitudes** +6, **Reflexes** +12, **Will** +9",
        "**Melee** [one-action] kukri +10 (agile), **Damage** 1d6+5 slashing",
        "**Melee** [one-action] +10 light hammer, **Damage** 1d6+5 bludgeoning",
    ],
)
def test_a_line_with_another_form_is_left_alone(line):
    assert _printed_to_aon(line, collections.Counter()) == line


@pytest.mark.parametrize("name", ["kukri +10", "kukri 10", "+5 kukri", "kukri –1"])
def test_a_second_bonus_beside_the_name_fails(name):
    with pytest.raises(AssertionError, match="not a Strike's name"):
        _html(f"**Melee** [one-action] +10 {name} (agile), **Damage** 1d6 slashing")


@pytest.mark.parametrize("creature", ["Neidre Fliavazzana", "Human Bandits"])
@pytest.mark.parametrize("subtier", ["3–4", "5–6"])
def test_the_ledger_reads_pzopfq0007_s_intimidate(creature, subtier):
    # the name block_probe gives a subtier's block, which the converter looks up
    source = "Pathfinder Society Quest #7: A Curious Claim"
    label = f"Subtier {subtier}"
    probe = block_probe(creature.upper(), 6, label, source, names={}, aliases={})
    names = ledger_creature_skill_names(load_ledger(), "PZOPFQ0007")[probe["name"]]
    html = _html(f"**Athletics** +8, **Intimidate** +3\n{_STATS}", skill_names=names)
    assert '<a href="Skills.aspx?ID=7">Intimidate</a> +3' in html


@pytest.mark.parametrize("header", ["2 Focus Points, DC 23", "1 Focus Point, DC 23, attack +15"])
def test_a_focus_list_with_no_rank_stays_unranked(header):
    section = _spells(
        f"**Bard Composition Spells** {header}; *counter performance* (*Core Rulebook* 386),"
        " *inspire courage* (at will)"
    )
    (spells,) = section["spell_list"]
    assert not {"level", "level_text", "cantrips"} & set(spells)
    assert [s["name"] for s in spells["spells"]] == ["counter performance", "inspire courage"]
    assert section["saving_throw"]["dc"] == 23


@pytest.mark.parametrize(
    "spells",
    [
        "*counter performance*; **Cantrips (2nd)** *inspire courage*",
        "*counter performance*, **2nd** *inspire courage*",
        "*counter performance*; 2nd *inspire courage*",
        "*counter performance*, 2nd *inspire courage*",
    ],
)
def test_a_focus_list_that_ranks_only_some_spells_fails(spells):
    with pytest.raises(AssertionError):
        _spells(f"**Bard Composition Spells** 2 Focus Points, DC 23; {spells}")


def test_a_slot_list_with_no_rank_still_fails():
    with pytest.raises(AssertionError, match="No <b> tag in spell list part"):
        _spells("**Occult Spontaneous Spells** DC 23; *blur*, *invisibility*")
