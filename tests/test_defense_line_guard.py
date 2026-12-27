"""A defense line printed without its bold label fails the parse (PFSRD2-Parser-ia1k)."""

import pytest

from pfsrd2.creatures import (
    DEFENSE_LABELS,
    assert_not_defense_line,
    process_defensive_ability,
    process_hp,
    process_saves,
)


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
