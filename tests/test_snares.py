"""A snare's saving throw and damage as fields (PFSRD2-Parser-lit9)."""

import pytest

from pfsrd2.snares import NO_DAMAGE, snare_pass


def _d(formula, **kw):
    entry = {"type": "stat_block_section", "subtype": "attack_damage", "formula": formula}
    if "d" in formula:
        count, size = formula.split("d")
        entry.update(dice_count=int(count), die_size=int(size))
    entry.update(kw)
    return entry


def _snare(text, name="Test Snare", **results):
    sb = {"item_category": "Snares", "text": text}
    if results:
        sb["save_results"] = {"type": "stat_block_section", "subtype": "save_results", **results}
    struct = {"name": name, "stat_block": sb}
    snare_pass(struct)
    return sb


def test_trigger_damage_and_basic_save():
    sb = _snare(
        "Spikes impale it as it enters the square, dealing 2d8 piercing damage."
        " The creature must attempt a DC 17 basic Reflex saving throw."
    )
    assert sb["saving_throw"] == {
        "type": "stat_block_section",
        "subtype": "save_dc",
        "text": "DC 17 basic Reflex",
        "dc": 17,
        "save_type": "Ref",
        "basic": True,
    }
    assert sb["damage"] == [_d("2d8", damage_type="piercing")]


def test_persistent_trigger_damage_is_an_entry():
    sb = _snare(
        "Spines stab it, dealing 8d8 piercing damage and 2d8 persistent bleed damage."
        " The creature must attempt a DC 31 basic Reflex saving throw."
    )
    assert sb["damage"] == [
        _d("8d8", damage_type="piercing"),
        _d("2d8", damage_type="bleed", persistent=True),
    ]


def test_basic_before_dc_and_nothing_a_failure_adds():
    """Boom Snare: "a basic DC 19 Reflex save", and the failure's persistent fire stays text."""
    sb = _snare(
        "Creatures take 2d6 fire damage and 2d6 sonic damage with a basic DC 19 Reflex save."
        " On a failure, they are deafened for 1d4 rounds and take 1d4 persistent fire damage."
    )
    assert sb["saving_throw"]["basic"] is True
    assert sb["damage"] == [_d("2d6", damage_type="fire"), _d("2d6", damage_type="sonic")]


def test_a_failed_save_rider_is_not_trigger_damage():
    """Poison Barbs: 1d4 piercing only."""
    sb = _snare(
        "The snare deals 1d4 piercing damage (DC 15 basic Reflex save). On a failed save,"
        " the barbs deal 1d4 poison damage each time it Strides."
    )
    assert sb["damage"] == [_d("1d4", damage_type="piercing")]


def test_save_results_never_add_to_trigger_damage():
    """Shrapnel: the failure's 2d6 persistent stays in save_results."""
    sb = _snare(
        "The trap releases, dealing 12d6 piercing damage. Everyone must attempt a DC 31 Reflex save.",
        failure="The creature takes full damage, 2d6 persistent piercing damage.",
        critical_failure="The creature takes double damage, 4d6 persistent piercing damage.",
    )
    assert "basic" not in sb["saving_throw"]
    assert sb["damage"] == [_d("12d6", damage_type="piercing")]


def test_failure_damage_when_the_trigger_deals_none():
    """Fang Snare: the failure's amounts, a plain number included, not the critical failure's."""
    sb = _snare(
        "The first creature to enter the square must attempt a DC 20 Reflex saving throw.",
        failure="The target takes 1 piercing damage and 2d8 poison damage.",
        critical_failure="The target takes 2 piercing damage and 4d8 poison damage.",
    )
    assert sb["damage"] == [_d("1", damage_type="piercing"), _d("2d8", damage_type="poison")]


def test_failure_as_success_reads_the_success():
    """Grasping Tree: failure "As success, plus ..." deals the success's 1d4."""
    sb = _snare(
        "The first creature to enter the square must attempt a DC 19 Reflex saving throw.",
        success="The target takes 1d4 slashing damage.",
        failure="As success, plus the target is flat-footed.",
        critical_failure="The target takes 2d4 slashing damage.",
    )
    assert sb["damage"] == [_d("1d4", damage_type="slashing")]


def test_failure_as_success_plus_its_own_damage():
    """Thunder Snare: the success deals none, the failure adds 1 sonic."""
    sb = _snare(
        "The creature must attempt a DC 18 Fortitude saving throw.",
        success="The target is deafened until the end of its next turn.",
        failure="As success, and the target also takes 1 sonic damage.",
        critical_failure="As success, and the target also takes 1d4 sonic damage.",
    )
    assert sb["damage"] == [_d("1", damage_type="sonic")]


def test_a_penalty_is_not_damage():
    """Static Snare: "a –1 circumstance penalty ... damage lasts" is not an amount."""
    sb = _snare(
        "The creature must attempt a DC 18 Reflex save.",
        failure="The target takes 1 persistent electricity damage and takes a \u20131 circumstance"
        " penalty to saving throws for as long as the persistent electricity damage lasts.",
    )
    assert sb["damage"] == [_d("1", damage_type="electricity", persistent=True)]


def test_a_crafting_choice_is_one_entry():
    sb = _snare(
        "The creature must attempt a DC 26 basic Reflex saving throw. If you choose stones when"
        " you Craft the snare, it deals 9d8 bludgeoning damage; if you choose spikes, it deals"
        " 9d8 piercing damage."
    )
    assert sb["damage"] == [
        _d(
            "9d8",
            damage_type="bludgeoning or piercing",
            notes="stones: bludgeoning; spikes: piercing; chosen when the snare is crafted",
        )
    ]


def test_a_choice_of_different_dice_fails():
    with pytest.raises(AssertionError, match="Unread choice"):
        _snare(
            "If you choose stones, it deals 9d8 bludgeoning damage; if you choose spikes, it deals 8d8 piercing damage."
        )


def test_a_flat_check_is_not_the_save():
    sb = _snare(
        "The creature must attempt a DC 17 Reflex save. Removing the dust takes a DC 5 flat check."
    )
    assert sb["saving_throw"]["dc"] == 17 and sb["saving_throw"]["save_type"] == "Ref"


def test_two_saves_fail():
    with pytest.raises(AssertionError, match="2 saves"):
        _snare("It must attempt a DC 17 Reflex save, then a DC 20 Fortitude save.")


def test_no_save_no_damage():
    sb = _snare("This snare makes a loud noise when a creature enters its square.")
    assert "saving_throw" not in sb and "damage" not in sb


def test_dice_without_damage_must_be_named():
    with pytest.raises(AssertionError, match="prints dice but no damage"):
        _snare("The square becomes difficult terrain for 1d4 rounds.")


def test_a_named_snare_gets_no_damage():
    sb = _snare("The square becomes difficult terrain for 1d4 rounds.", name="Hampering Snare")
    assert "damage" not in sb


def test_a_named_snare_without_dice_fails():
    with pytest.raises(AssertionError, match="on NO_DAMAGE but prints no dice"):
        _snare("The creature must attempt a DC 20 Reflex save.", name="Trip Snare")


def test_no_damage_list_says_why():
    assert NO_DAMAGE and all(reason for reason in NO_DAMAGE.values())


def test_other_items_are_left_alone():
    sb = {"item_category": "Alchemical Bombs", "text": "It deals 2d6 fire damage (DC 17 Reflex)."}
    snare_pass({"name": "Not A Snare", "stat_block": sb})
    assert sb == {
        "item_category": "Alchemical Bombs",
        "text": "It deals 2d6 fire damage (DC 17 Reflex).",
    }


def test_a_dc_with_no_save_fails():
    with pytest.raises(AssertionError, match="a DC with no save"):
        _snare("Disarming it takes a DC 17 check.")


def test_a_single_crafting_choice_fails():
    with pytest.raises(AssertionError, match="Unread choice"):
        _snare("If you choose stones, it deals 9d8 bludgeoning damage.")


def test_additional_damage_fails():
    with pytest.raises(AssertionError, match="Unread snare damage"):
        _snare("It deals 2d6 additional fire damage.")


def test_dice_only_in_a_critical_failure_must_be_named():
    with pytest.raises(AssertionError, match="prints dice but no damage"):
        _snare(
            "The creature must attempt a DC 18 Reflex save.",
            critical_failure="The target takes 4d6 piercing damage.",
        )


def test_a_critical_failure_in_the_text_is_not_trigger_damage():
    sb = _snare(
        "The creature must attempt a DC 18 Reflex save. On a critical failure, it takes 4d6"
        " piercing damage.",
        failure="It takes 1d6 piercing damage.",
    )
    assert sb["damage"] == [_d("1d6", damage_type="piercing")]


@pytest.mark.parametrize("minus", ["-", "\u2212"])
def test_any_minus_sign_is_a_penalty(minus):
    sb = _snare(
        "The creature must attempt a DC 18 Reflex save.",
        failure=f"The target takes 1 fire damage and a {minus}1 penalty to damage rolls.",
    )
    assert sb["damage"] == [_d("1", damage_type="fire")]


def test_a_success_in_the_text_is_not_trigger_damage():
    sb = _snare(
        "The creature must attempt a DC 18 Reflex save. On a success, it takes 1d4 piercing"
        " damage.",
        failure="It takes 2d6 piercing damage.",
    )
    assert sb["damage"] == [_d("2d6", damage_type="piercing")]


def test_the_snare_deals_is_a_crafting_choice():
    with pytest.raises(AssertionError, match="Unread choice"):
        _snare("If you choose stones, the snare deals 9d8 bludgeoning damage.")
