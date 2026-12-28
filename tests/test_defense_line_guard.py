"""A defense line printed without its bold label fails the parse (PFSRD2-Parser-ia1k)."""

import pytest
from bs4 import BeautifulSoup

from pfsrd2.creatures import (
    process_ac,
    process_defensive_ability,
    process_hp,
    process_saves,
)
from pfsrd2.hazard import _extract_component_durability, _structure_fields
from universal.utils import DEFENSE_LABELS, assert_not_defense_line, parse_defense_line


def _saves(will):
    return ("Fort", "+14,", None, None), ("Ref", "+15,", None, None), ("Will", will, None, None)


@pytest.mark.parametrize("label", DEFENSE_LABELS)
def test_saves_modifier_with_a_label_fails(label):
    # Owb: "Will +13; Immunities cold" with no <b>
    with pytest.raises(AssertionError, match="defense line"):
        process_saves(*_saves(f"+13; {label} cold"))


@pytest.mark.parametrize("label", DEFENSE_LABELS)
def test_per_save_modifier_with_a_label_fails(label):
    with pytest.raises(AssertionError, match="defense line"):
        process_saves(("Fort", f"+14 ({label} cold),", None, None), *_saves("+13")[1:])


def test_saves_modifier_without_a_label_passes():
    saves = process_saves(*_saves("+13; +1 status to all saves vs. magic"))
    assert [m["name"] for m in saves["modifiers"]] == ["+1 status to all saves vs. magic"]


@pytest.mark.parametrize("label", DEFENSE_LABELS)
def test_hp_ability_with_a_label_fails(label):
    # Leaf Leshy: "HP 15 (Weaknesses fire 2)"
    with pytest.raises(AssertionError, match="defense line"):
        process_hp(("HP", f" 15 ({label} fire 2)", None, None), "hitpoints")


@pytest.mark.parametrize("label", DEFENSE_LABELS)
def test_defensive_ability_with_a_label_fails(label):
    # Caligni Vanguard: an unbolded span "Resistances slashing 5"
    with pytest.raises(AssertionError, match="defense line"):
        process_defensive_ability((f"{label} slashing 5", "", None, None), [], {})


@pytest.mark.parametrize("label", DEFENSE_LABELS)
def test_a_bare_label_fails(label):
    with pytest.raises(AssertionError, match="defense line"):
        assert_not_defense_line(label, "defensive ability")


@pytest.mark.parametrize("name", ["Strigoi Weaknesses", "Immunity to Magic"])
def test_real_names_containing_the_word_pass(name):
    assert_not_defense_line(name, "defensive ability")


@pytest.mark.parametrize(
    "name",
    [
        "Immunities\xa0cold",
        "Immunities\ncold",
        "Immunities: cold",
        "Resistances,",
        " Weaknesses fire 2",
        "negative healing; Immunities death effects",
        "+1 status vs. magic, Immunities cold",
        "fast healing 2 (Weaknesses fire 2)",
        "per spider. Immunities cold",
        "per spiderImmunities cold",
        "per spider Immunities cold",
        "(per spider) Immunities cold",
        "per spider: Immunities cold",
        "per spider Immunities",
        "Strigoi Weaknesses fire 2",
        "Fire; Immunities",
        "Fire Immunities",
    ],
)
def test_label_shapes_fail(name):
    with pytest.raises(AssertionError, match="defense line"):
        assert_not_defense_line(name, "defensive ability")


def test_saves_label_after_a_plain_modifier_fails():
    with pytest.raises(AssertionError, match="defense line"):
        process_saves(*_saves("+13; +1 status vs. magic, Immunities cold"))


def test_saves_label_in_a_later_modifier_fails():
    with pytest.raises(AssertionError, match="defense line"):
        process_saves(*_saves("+13; +1 status vs. magic, +2 vs. fear, Immunities cold"))


def test_per_save_label_in_a_later_modifier_fails():
    with pytest.raises(AssertionError, match="defense line"):
        process_saves(
            ("Fort", "+14 (+1 vs. poison, Immunities cold),", None, None), *_saves("+13")[1:]
        )


def test_hp_label_after_a_semicolon_fails():
    with pytest.raises(AssertionError, match="defense line"):
        process_hp(
            ("HP", " 20 (negative healing; Immunities death effects)", None, None), "hitpoints"
        )


def test_hp_label_in_a_later_ability_fails():
    with pytest.raises(AssertionError, match="defense line"):
        process_hp(("HP", " 20, fast healing 2, Weaknesses fire 2", None, None), "hitpoints")


def test_ac_modifier_with_a_label_fails():
    with pytest.raises(AssertionError, match="defense line"):
        process_ac(("AC", " 22; +1 vs. fire; Resistances fire 5;", None, None))


@pytest.mark.parametrize(
    "text",
    [
        " 15; Immunities cold",
        " 15, fast healing 2; Immunities cold",
        " 15 (void healing; Weaknesses fire 2)",
    ],
)
def test_hp_reviewer_shapes_fail(text):
    with pytest.raises(AssertionError, match="defense line"):
        process_hp(("HP", text, None, None), "hitpoints")


def test_hp_label_in_a_nested_paren_fails():
    with pytest.raises(AssertionError, match="defense line"):
        process_hp(("HP", " 20, fast healing 2 (Weaknesses fire 2)", None, None), "hitpoints")


@pytest.mark.parametrize("label", DEFENSE_LABELS)
@pytest.mark.parametrize("key", ["ac", "hardness", "hp", "fort", "ref", "will"])
def test_hazard_stat_with_a_label_fails(key, label):
    # PZOPFQ0001 p12 Spear Launcher: "HP 32 (BT 16); Immunities critical hits" with no <b>
    raw = "32 (BT 16)" if key == "hp" else "10"
    with pytest.raises(AssertionError, match=f"(?i){key} of hazard 'Trap'.*defense line"):
        _structure_fields({"name": "Trap", key: f"{raw}; {label} critical hits"})


def test_hazard_note_without_a_label_passes():
    hazard = {"name": "Trap", "hp": "88 (BT 44) per spider"}
    _structure_fields(hazard)
    assert "per spider" in str(hazard)


@pytest.mark.parametrize("gap", ["<br/>", " <br/> ", "\n<br/>\n", " "])
def test_hazard_label_after_a_gap_fails(gap):
    hp = f"88 (BT 44) per spider{gap}Immunities cold"
    with pytest.raises(AssertionError, match="HP of hazard 'Trap'.*defense line"):
        _structure_fields({"name": "Trap", "hp": hp})


def test_hazard_component_with_a_label_fails():
    bs = BeautifulSoup("<b>Dart Launcher HP</b> 20 (BT 10); Immunities cold", "html.parser")
    with pytest.raises(AssertionError, match="Dart Launcher HP.*of hazard 'Trap'.*defense line"):
        _extract_component_durability({"name": "Trap"}, bs)


@pytest.mark.parametrize("label", DEFENSE_LABELS)
def test_a_label_inside_another_defense_fails(label):
    with pytest.raises(AssertionError, match="immunity entry.*defense line"):
        parse_defense_line(f"bleed; {label} fire 5", "immunity")


def test_a_label_in_an_entrys_parentheses_fails():
    with pytest.raises(AssertionError, match="resistance entry.*defense line"):
        parse_defense_line("fire 5 (Immunities cold)", "resistance")


def test_defense_entries_without_a_label_pass():
    entries = parse_defense_line("bleed, cold 5", "resistance")
    assert [e["name"] for e in entries] == ["bleed", "cold"]
