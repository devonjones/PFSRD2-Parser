"""Tests for the regex extraction tier."""

import pytest

from pfsrd2.enrichment.regex_extractor import (
    _apply_trailing_modifier,
    damage_text,
    dc_formula,
    detect_keywords,
    extract_all,
    extract_area,
    extract_damage,
    extract_frequency,
    extract_range,
    extract_save_dc,
    is_flat_check_dc,
    non_save_dcs,
    save_formula,
)


class TestExtractSaveDC:
    def test_dc_basic_reflex(self):
        text = "12d6 acid damage in an 80-foot line (DC 30 basic Reflex save)"
        results = extract_save_dc(text)
        assert len(results) == 1
        assert results[0]["dc"] == 30
        assert results[0]["save_type"] == "Ref"
        assert results[0]["basic"] is True

    def test_dc_basic_reflex_no_save_word(self):
        text = "deals 8d6 cold damage (DC 25 basic Reflex)"
        results = extract_save_dc(text)
        assert results[0]["dc"] == 25
        assert results[0]["basic"] is True

    def test_dc_fortitude(self):
        text = "must succeed at a DC 28 Fortitude save or be knocked prone"
        results = extract_save_dc(text)
        assert results[0]["dc"] == 28
        assert results[0]["save_type"] == "Fort"
        assert "basic" not in results[0]

    def test_dc_will(self):
        text = "must attempt a DC 38 Will save"
        results = extract_save_dc(text)
        assert results[0]["dc"] == 38
        assert results[0]["save_type"] == "Will"

    def test_fortitude_dc(self):
        text = "Fortitude DC 22"
        results = extract_save_dc(text)
        assert results[0]["dc"] == 22
        assert results[0]["save_type"] == "Fort"

    def test_bare_dc(self):
        text = "2d8+8 bludgeoning, DC 29"
        results = extract_save_dc(text)
        assert results[0]["dc"] == 29
        assert "save_type" not in results[0]

    def test_dc_with_parenthetical_modifier(self):
        text = "2d8+8 bludgeoning, DC 25 (grabbed by claws only)"
        results = extract_save_dc(text)
        assert results[0]["dc"] == 25
        assert "modifiers" in results[0]
        assert results[0]["modifiers"][0]["name"] == "grabbed by claws only"

    def test_dc_save_no_trailing_paren(self):
        text = "DC 30 basic Reflex save and is knocked prone"
        results = extract_save_dc(text)
        assert results[0]["dc"] == 30
        assert "modifiers" not in results[0]

    def test_flat_check(self):
        text = "must attempt a DC 5 flat check"
        results = extract_save_dc(text)
        assert results[0]["dc"] == 5
        assert results[0]["save_type"] == "Flat Check"

    def test_no_dc(self):
        text = "The creature grabs its target."
        assert extract_save_dc(text) == []

    def test_none_input(self):
        assert extract_save_dc(None) == []

    def test_stat_block_structure(self):
        results = extract_save_dc("DC 30 basic Reflex save")
        assert results[0]["type"] == "stat_block_section"
        assert results[0]["subtype"] == "save_dc"
        assert "text" in results[0]

    def test_multiple_dcs(self):
        text = "deals 20d6 acid damage (DC 44 basic Reflex save). The fumes require a DC 42 Fortitude save."
        results = extract_save_dc(text)
        assert len(results) == 2
        dcs = {(r["dc"], r.get("save_type")) for r in results}
        assert (44, "Ref") in dcs
        assert (42, "Fort") in dcs

    def test_same_dc_not_duplicated(self):
        text = "DC 30 Reflex save. On a failure, another DC 30 Reflex save."
        results = extract_save_dc(text)
        assert len(results) == 1  # same DC+type = deduplicated

    def test_escape_dc_is_not_a_save(self):
        text = "Escape DC 36. The dragon can't use Breath Weapon again."
        assert extract_save_dc(text) == []


class TestNonSaveDCs:
    """Skill, Escape, Balance, First Aid and counteract DCs are not saves.

    Every text here is verbatim ability text from the enrichment DB.
    """

    @pytest.mark.parametrize(
        "text, dc",
        [
            # sea serpent Capsize
            (
                "It must succeed at an Athletics check with a DC of 35 or the "
                "pilot\u2019s Sailing Lore DC, whichever is higher.",
                35,
            ),
            # slurk Belly Grease
            ("The DC to Balance across the slime is 18.", 18),
            # gokeki Barbed Filament
            ("The filament has AC 17, and its Escape DC is 19.", 19),
            # the keeper Bloodbird
            (
                "The DC to stop the bleeding using Administer First Aid is 41, and "
                "healing the creature to full HP doesn't automatically end the bleeding.",
                41,
            ),
            # dragon turtle Capsize: the regex path's bare "DC 35"
            ("The turtle must succeed at a DC 35 Athletics check (reduced by 5 for each size", 35),
            ("immobilized and stuck to the nearest surface until it Escapes (DC 17).", 17),
            (
                "Removing the tooth safely requires a successful DC 26 check to Administer First Aid.",
                26,
            ),
            ("The vault's <i>Pick Lock</i> DC is 29 and Force Open DC is 33.", 29),
            (
                "must succeed at a DC 21 counteract check or the magic fails to heal the creature",
                21,
            ),
            ("She attempts a DC 24 Fortune-Telling Lore or Occultism check.", 24),
        ],
    )
    def test_dropped(self, text, dc):
        assert dc in non_save_dcs(text)
        assert all(s["dc"] != dc for s in extract_save_dc(text))

    def test_save_and_escape_with_different_dcs(self):
        # Stone Clutch: the save stays, the Escape DC goes.
        text = (
            "The target must succeed at a DC 30 Reflex save or become grabbed by "
            "the surface (Escape DC 36)."
        )
        assert [(s["dc"], s.get("save_type")) for s in extract_save_dc(text)] == [(30, "Ref")]

    def test_number_printed_as_save_too_is_kept(self):
        # Engulf stat line: DC 22 is the save, Escape DC 22 is the same number.
        text = "DC 22, 3d8 piercing, Escape DC 22, Rupture 8"
        assert non_save_dcs(text) == set()
        assert [s["dc"] for s in extract_save_dc(text)] == [22]

    @pytest.mark.parametrize(
        "text",
        [
            "must succeed at a Fortitude DC 26 or the creature Swims in place",
            "must succeed at a Will DC 30 or Escapes the dream",
        ],
    )
    def test_save_name_before_the_dc_keeps_it(self, text):
        assert non_save_dcs(text) == set()
        assert extract_save_dc(text)

    @pytest.mark.parametrize(
        "text",
        [
            "must succeed at a DC 25 Reflex save or Climb away",
            "Anyone who tries to Climb out must attempt a basic Reflex save, DC 25",
            "A creature that Climbs must attempt a Reflex save with a DC of 25.",
            "must succeed at a Fortitude save DC 30 or Seek cover",
            "must attempt a Will saving throw DC 19 or Escape",
            "must attempt a DC 20 saving throw to Escape",
            "must attempt a DC 25 save to Escape",
            "must attempt a DC 25 flat check to Escape",
            "must succeed at a Reflex DC 25 or the creature Swims in place",
            "must succeed at a Fortitude DC 25 or the creature Swims in place",
            "must succeed at a Will DC 25 or the creature Swims in place",
            "must succeed at a DC 25 Fortitude or Escape",
            "must succeed at a DC 25 Will or Escape",
        ],
    )
    def test_save_word_beside_a_skill_keeps_the_dc(self, text):
        assert non_save_dcs(text) == set()

    def test_save_word_after_the_dc_blocks(self):
        text = "attempts to Climb, but must succeed at a DC 25 Reflex save or fall"
        assert non_save_dcs(text) == set()


class TestExtractArea:
    def test_line(self):
        text = "acid damage in an 80-foot line"
        results = extract_area(text)
        assert len(results) == 1
        assert results[0]["shape"] == "line"
        assert results[0]["size"] == 80
        assert results[0]["unit"] == "feet"

    def test_cone(self):
        text = "in a 60-foot cone (DC 41 basic Reflex save)"
        results = extract_area(text)
        assert results[0]["shape"] == "cone"
        assert results[0]["size"] == 60

    def test_burst(self):
        text = "explodes into a 20-foot burst of freezing mist"
        results = extract_area(text)
        assert results[0]["shape"] == "burst"
        assert results[0]["size"] == 20

    def test_emanation(self):
        text = "creatures in a 30-foot emanation"
        results = extract_area(text)
        assert results[0]["shape"] == "emanation"
        assert results[0]["size"] == 30

    def test_wall(self):
        text = "creates a 60-foot wall of fire"
        results = extract_area(text)
        assert results[0]["shape"] == "wall"
        assert results[0]["size"] == 60

    def test_radius(self):
        text = "in a 10-foot radius"
        results = extract_area(text)
        assert results[0]["shape"] == "burst"  # radius maps to burst in PF2e
        assert results[0]["size"] == 10

    def test_no_area(self):
        text = "The creature grabs its target."
        assert extract_area(text) == []

    def test_none_input(self):
        assert extract_area(None) == []

    def test_stat_block_structure(self):
        results = extract_area("a 30-foot cone")
        assert results[0]["type"] == "stat_block_section"
        assert results[0]["subtype"] == "area"
        assert results[0]["text"] == "30-foot cone"

    def test_multiple_areas(self):
        text = "in either a 30-foot cone or a 90-foot line"
        results = extract_area(text)
        assert len(results) == 2
        shapes = {r["shape"] for r in results}
        assert shapes == {"cone", "line"}

    def test_same_area_not_duplicated(self):
        text = "in a 30-foot cone. Another 30-foot cone."
        results = extract_area(text)
        assert len(results) == 1


class TestExtractRange:
    def test_within_feet(self):
        text = "a target within 90 feet"
        result = extract_range(text)
        assert result["range"] == 90
        assert result["unit"] == "feet"

    def test_within_miles(self):
        text = "any creature within 1 mile"
        result = extract_range(text)
        assert result["range"] == 1
        assert result["unit"] == "miles"

    def test_range_of(self):
        text = "a range of 120 feet"
        result = extract_range(text)
        assert result["range"] == 120
        assert result["unit"] == "feet"

    def test_no_range(self):
        text = "The creature grabs its target."
        assert extract_range(text) is None

    @pytest.mark.parametrize(
        "text",
        [
            "in a location that isn't within 5 feet of a foe",
            "in a location that isn’t within 5 feet of a foe",
            "allies who aren't within 10 feet",
            "moves slowly and is not within 10 feet of an enemy",
            "but can't be within 30 feet of the sniper",
            "It can't voluntarily come within 10 feet of a mirror",
            "the targets cannot approach within 100 feet of each other",
            "as long as you do not move within 10 feet of an enemy",
            "as long as you do not pass within 10 feet of an enemy",
            "or be unable to approach within 5 feet of it",
            "It is unable to end its turn within 30 feet",
        ],
    )
    def test_negated_distance_is_no_range(self, text):
        assert extract_range(text) is None

    @pytest.mark.parametrize(
        "text",
        [
            "It ends in a space that isn't within 5 feet of a foe and Strikes one within 30 feet.",
            "It Strikes a foe within 30 feet and ends in a space that isn't within 5 feet of one.",
        ],
    )
    def test_negated_and_real_distance(self, text):
        assert extract_range(text)["text"] == "within 30 feet"

    def test_involuntary_approach_keeps_the_range(self):
        text = "It can't voluntarily come within 10 feet. If it involuntarily comes within 20 feet"
        assert extract_range(text)["range"] == 20

    @pytest.mark.parametrize(
        "text",
        [
            "a creature that can't breathe water within 30 feet",
            "creatures that don't worship it within 30 feet",
            "Whether or not the Strike hits, all creatures within 30 feet",
            "a ritual that needs no casters, to change the weather within 30 feet",
            "If no animal is within 30 feet, the spirit is destroyed",
            "If there is no flat surface within 30 feet, it is destroyed",
            "as long as the foe remains within 30 feet. Blades not within 50 feet vanish",
        ],
    )
    def test_negation_of_something_else_keeps_the_range(self, text):
        assert extract_range(text)["range"] == 30

    def test_stat_block_structure(self):
        result = extract_range("within 60 feet")
        assert result["type"] == "stat_block_section"
        assert result["subtype"] == "range"


class TestExtractDamage:
    def test_simple_damage(self):
        text = "deals 12d6 acid damage"
        result = extract_damage(text)
        assert len(result) == 1
        assert result[0]["formula"] == "12d6"
        assert result[0]["damage_type"] == "acid"

    def test_damage_with_modifier(self):
        text = "2d8+8 bludgeoning damage"
        result = extract_damage(text)
        assert len(result) == 1
        assert result[0]["formula"] == "2d8+8"
        assert result[0]["damage_type"] == "bludgeoning"

    def test_en_dash_penalty_kept(self):
        """Paizo prints a dice penalty with an en dash; the formula stopped at
        "1d10" and lost it (PFSRD2-Parser-7z0t)."""
        text = "deals 1d10\u20131 piercing damage"
        assert [(d["formula"], d["damage_type"]) for d in extract_damage(text)] == [
            ("1d10-1", "piercing")
        ]

    def test_minus_sign_and_spaced_penalty_kept(self):
        text = "deals 1d4 \u2212 1 poison damage"
        assert [d["formula"] for d in extract_damage(text)] == ["1d4-1"]

    def test_dash_between_dice_is_a_range_not_a_penalty(self):
        assert damage_text("2d6\u20133d6 fire") == "2d6\u20133d6 fire"
        assert damage_text("2d6\u201313d6 fire") == "2d6\u201313d6 fire"

    def test_multiple_damage_types(self):
        text = "10d6 fire damage and 5d12 bludgeoning damage"
        result = extract_damage(text)
        assert len(result) == 2
        types = {d["damage_type"] for d in result}
        assert types == {"fire", "bludgeoning"}

    def test_persistent_damage(self):
        text = "takes 3d6 persistent poison damage"
        result = extract_damage(text)
        assert len(result) == 1
        assert result[0]["formula"] == "3d6"
        assert result[0]["damage_type"] == "poison"
        assert result[0]["persistent"] is True

    def test_persistent_bleed(self):
        text = "2d8 persistent bleed damage"
        result = extract_damage(text)
        assert len(result) == 1
        assert result[0]["damage_type"] == "bleed"
        assert result[0]["persistent"] is True

    def test_stat_line_type_then_dc(self):
        # Failed Prophet's This Is My Reality! The structured LLM path returns
        # nothing for this form, so the regex has to (PFSRD2-Parser-4pw0).
        text = "6d6 spirit, DC 30 The failed prophet ... takes spirit damage."
        result = extract_damage(text)
        assert [(d["formula"], d["damage_type"]) for d in result] == [("6d6", "spirit")]

    @pytest.mark.parametrize(
        "text,formula,persistent",
        [
            ("Its Strikes deal 1d4 extra damage to creatures within reach", "1d4", None),
            ("deals 1d6 extra damage while adjacent to at least 2 enemies", "1d6", None),
            ("inflict an additional 1d6 persistent damage of a type determined by", "1d6", True),
        ],
    )
    def test_untyped_rider(self, text, formula, persistent):
        # Pack Attack, Solo Hunter, Aspect's Agony: the structured LLM path
        # returns nothing for these, so the regex must (PFSRD2-Parser-4pw0).
        result = extract_damage(text)
        assert [(d["formula"], d.get("damage_type"), d.get("persistent")) for d in result] == [
            (formula, None, persistent)
        ]

    # PFSRD2-Parser-mlki: a list kept only its last amount.
    @pytest.mark.parametrize(
        "text, expected",
        [
            # Dragonstorm Strike
            (
                "The target takes 1d6 acid, 1d6 cold, 1d6 electricity, 1d6 fire, and 1d6 poison damage.",
                {("1d6", t, False) for t in ("acid", "cold", "electricity", "fire", "poison")},
            ),
            # Fire Mephit's Breath Weapon
            (
                "a cone that deals 2d4 fire and 1d4 persistent fire damage to each creature",
                {("2d4", "fire", False), ("1d4", "fire", True)},
            ),
            (
                "2d6 persistent acid and 1d6 cold damage",
                {("2d6", "acid", True), ("1d6", "cold", False)},
            ),
            (
                "2d6+3 fire, plus 1d6 cold damage",
                {("2d6+3", "fire", False), ("1d6", "cold", False)},
            ),
            # Heavy Swing, Nidorous Breath
            (
                "dealing 4d12+22 slashing damage plus 1d6 persistent bleed. This counts as two attacks",
                {("4d12+22", "slashing", False), ("1d6", "bleed", True)},
            ),
            (
                "deals 12d8 acid damage and 2d6 persistent acid in a 50-foot cone",
                {("12d8", "acid", False), ("2d6", "acid", True)},
            ),
            # Percussive Impact: splash must not look like ordinary damage
            (
                "you deal 4d8 bludgeoning damage plus 1d4 sonic splash damage",
                {("4d8", "bludgeoning", False)},
            ),
            # The same after a comma, and after a comma and "and"
            (
                "deals 2d6 fire damage, 1d6 persistent bleed",
                {("2d6", "fire", False), ("1d6", "bleed", True)},
            ),
            (
                "deals 2d6 fire damage, and 1d6 persistent bleed",
                {("2d6", "fire", False), ("1d6", "bleed", True)},
            ),
            # A modifier on every amount
            (
                "deals 2d6+1 fire, 1d8+2 acid, and 1d6 - 1 cold damage",
                {("2d6+1", "fire", False), ("1d8+2", "acid", False), ("1d6-1", "cold", False)},
            ),
            # One of the three, not all of them: only the last is read, as before
            ("deals 5d6 fire, 3d6 cold, or 2d6 acid damage", {("2d6", "acid", False)}),
            # Dragonstorm Blade: "an additional" matches a second pattern
            (
                "This Strike deals an additional 1d8 acid, 1d8 cold, and 1d8 poison damage",
                {("1d8", "acid", False), ("1d8", "cold", False), ("1d8", "poison", False)},
            ),
            # A die that is not damage
            ("deals 2d6 fire damage and 1d4 rounds later explodes", {("2d6", "fire", False)}),
        ],
    )
    def test_every_amount_in_a_list(self, text, expected):
        found = [
            (d["formula"], d.get("damage_type"), d.get("persistent", False))
            for d in extract_damage(text)
        ]
        assert len(found) == len(expected)
        assert set(found) == expected

    def test_no_damage(self):
        text = "The creature is frightened 1."
        assert extract_damage(text) == []

    def test_none_input(self):
        assert extract_damage(None) == []

    def test_negative_modifier(self):
        text = "1d6-1 fire damage"
        result = extract_damage(text)
        assert len(result) == 1
        assert result[0]["formula"] == "1d6-1"

    def test_stat_block_structure(self):
        result = extract_damage("2d6 fire damage")
        assert result[0]["type"] == "stat_block_section"
        assert result[0]["subtype"] == "attack_damage"

    def test_constrict_format(self):
        text = "2d10+17 bludgeoning plus 2d6 evil, DC 43"
        # "2d6 evil" doesn't have "damage" after it, so should only get the first
        result = extract_damage(text)
        # Constrict format doesn't always say "damage" — this tests conservatism
        assert len(result) == 0  # no "damage" word present


class TestTypicalTotals:
    """'(typically 6d6 extra damage)' is a worked total, not more damage
    (PFSRD2-Parser-aiub). Real text: Focused Flames, Focused Assault."""

    def test_the_total_is_not_extracted(self):
        text = (
            "The target takes an additional 2d6 void damage for each knife beyond the first "
            "(typically 6d6 extra damage) and takes 4d6 persistent void damage."
        )
        got = [
            (d["formula"], d.get("damage_type"), d.get("persistent", False))
            for d in extract_damage(text)
        ]
        assert got == [("2d6", "void", False), ("4d6", "void", True)]

    def test_an_untyped_per_weapon_die_survives(self):
        text = (
            "the marilith deals the damage from a longsword Strike plus an additional 1d8 damage "
            "for every longsword they wield beyond the first (typically 5d8 extra damage)."
        )
        assert [d["formula"] for d in extract_damage(text)] == ["1d8"]


class TestExtractFrequency:
    def test_cant_use_again_for_rounds(self):
        text = "It can\u2019t use Breath Weapon again for 1d4 rounds."
        assert extract_frequency(text) == "1d4 rounds"

    def test_cant_use_again_for_minute(self):
        text = "a giant wolverine can't use Wolverine Rage again for 1 minute."
        assert extract_frequency(text) == "1 minute"

    def test_once_per_day(self):
        text = "The dragon can use this ability once per day."
        assert extract_frequency(text) == "once per day"

    def test_once_per_round(self):
        text = "She can do this once per round."
        assert extract_frequency(text) == "once per round"

    def test_cannot_use_again(self):
        text = "The dragon cannot use Breath Weapon again for 2 rounds."
        assert extract_frequency(text) == "2 rounds"

    def test_once_per_month(self):
        text = "a glabrezu can grant a mortal the effects once per month"
        assert extract_frequency(text) == "once per month"

    def test_no_frequency(self):
        text = "The creature grabs its target."
        assert extract_frequency(text) is None

    def test_none_input(self):
        assert extract_frequency(None) is None


class TestFalseAlarmFiltering:
    def test_damage_bonus_not_flagged(self):
        text = "gains a +4 status bonus to damage rolls for 1 minute"
        assert "damage" not in detect_keywords(text)

    def test_resistance_to_damage_not_flagged(self):
        text = "gains resistance 15 to physical and spirit damage"
        assert "damage" not in detect_keywords(text)

    def test_hardness_not_flagged(self):
        text = "This Hardness reduces any damage it takes by an amount equal to the Hardness."
        assert "damage" not in detect_keywords(text)

    def test_real_damage_still_flagged(self):
        text = "deals massive sonic damage to nearby creatures"
        assert "damage" in detect_keywords(text)

    def test_creature_fortitude_dc_not_flagged(self):
        text = "attempts an Athletics check against the creature's Fortitude DC"
        assert "dc" not in detect_keywords(text)

    def test_real_dc_still_flagged(self):
        text = "must succeed at a DC 28 check or be stunned"
        assert "dc" in detect_keywords(text)

    def test_speed_bonus_not_flagged(self):
        text = "gains a +10-foot circumstance bonus to Speed"
        assert "area" not in detect_keywords(text)

    def test_troop_movement_not_flagged(self):
        text = "condense into a 20-foot-by-20-foot area"
        assert "area" not in detect_keywords(text)

    def test_real_area_still_flagged(self):
        text = "creatures in a 40-foot radius take damage"
        assert "area" in detect_keywords(text)

    def test_extra_reactions_not_flagged(self):
        text = "gains an extra reaction per round for each head"
        assert "frequency" not in detect_keywords(text)

    def test_real_frequency_still_flagged(self):
        text = "can only do this once per day"
        assert "frequency" in detect_keywords(text)

    def test_attack_and_damage_modifiers_not_flagged(self):
        text = "This doesn't change their attack and damage modifiers with their Strikes."
        assert "damage" not in detect_keywords(text)

    def test_damaged_by_trigger_not_flagged(self):
        text = "immediately upon being damaged by a critical hit"
        assert "damage" not in detect_keywords(text)


class TestExtractAll:
    def test_breath_weapon(self):
        ability = {
            "name": "Breath Weapon",
            "type": "stat_block_section",
            "subtype": "ability",
            "ability_type": "offensive",
            "text": "The dragon breathes a spray of acid that deals 12d6 acid damage in an 80-foot line (DC 30 basic Reflex save). It can\u2019t use Breath Weapon again for 1d4 rounds.",
        }
        result, missed = extract_all(ability)
        assert result is not None
        assert missed == {}
        assert len(result["saving_throw"]) == 1
        assert result["saving_throw"][0]["dc"] == 30
        assert result["saving_throw"][0]["save_type"] == "Ref"
        assert result["saving_throw"][0]["basic"] is True
        assert result["area"][0]["shape"] == "line"
        assert result["area"][0]["size"] == 80
        assert len(result["damage"]) == 1
        assert result["damage"][0]["formula"] == "12d6"
        assert result["damage"][0]["damage_type"] == "acid"
        assert result["frequency"] == "1d4 rounds"
        # Original fields preserved
        assert result["name"] == "Breath Weapon"
        assert result["text"] == ability["text"]

    def test_no_extractions_no_keywords(self):
        ability = {
            "name": "Draconic Momentum",
            "type": "stat_block_section",
            "subtype": "ability",
            "ability_type": "offensive",
            "text": "The dragon recharges their Breath Weapon whenever they score a critical hit with a Strike.",
        }
        result, missed = extract_all(ability)
        assert result is None
        assert missed == {}

    def test_missed_keywords_flagged(self):
        ability = {
            "name": "Weird Ability",
            "type": "stat_block_section",
            "subtype": "ability",
            "ability_type": "offensive",
            "text": "The creature deals massive damage to everything nearby at 100 foot altitude.",
        }
        result, missed = extract_all(ability)
        # "damage" keyword detected but no XdY pattern — (1, 0)
        assert "damage" in missed
        assert missed["damage"] == (1, 0)
        # "foot" detected but neither area shape nor "within/range of" pattern
        assert "area" in missed
        assert missed["area"] == (1, 0)

    def test_skips_existing_fields(self):
        ability = {
            "name": "Test",
            "type": "stat_block_section",
            "subtype": "ability",
            "ability_type": "offensive",
            "text": "DC 30 basic Reflex save, 10d6 fire damage in a 30-foot cone",
            "saving_throw": {"existing": True},
        }
        result, missed = extract_all(ability)
        assert result is not None
        # Should NOT overwrite existing saving_throw
        assert result["saving_throw"] == {"existing": True}
        # But should add area and damage
        assert result["area"][0]["shape"] == "cone"
        assert len(result["damage"]) == 1

    def test_effect_field_searched(self):
        ability = {
            "name": "Corrupt Water",
            "type": "stat_block_section",
            "subtype": "ability",
            "ability_type": "offensive",
            "frequency": "Once per day",
            "effect": "The dragon permanently befouls 10 cubic feet of liquid within 90 feet. A creature can attempt a DC 28 Will save to protect liquids.",
        }
        result, missed = extract_all(ability)
        assert result is not None
        assert result["saving_throw"][0]["dc"] == 28
        assert result["saving_throw"][0]["save_type"] == "Will"
        # frequency already exists, should not be in missed
        assert "frequency" not in missed

    def test_json_string_input(self):
        import json

        ability = {
            "name": "Test",
            "type": "stat_block_section",
            "subtype": "ability",
            "ability_type": "offensive",
            "text": "deals 5d6 fire damage (DC 20 basic Reflex save) in a 30-foot cone",
        }
        result, missed = extract_all(json.dumps(ability))
        assert result is not None
        assert result["saving_throw"][0]["dc"] == 20


class TestApplyTrailingModifier:
    def test_adds_modifier_when_present(self):
        result = {"dc": 25}
        text = "DC 25 (grabbed by claws only) and stuff"
        # match_end points right after "DC 25"
        _apply_trailing_modifier(result, text, 5)
        assert "modifiers" in result
        assert result["modifiers"][0]["name"] == "grabbed by claws only"

    def test_no_modifier_when_absent(self):
        result = {"dc": 30}
        text = "DC 30 basic Reflex save"
        _apply_trailing_modifier(result, text, 5)
        assert "modifiers" not in result

    def test_does_not_overwrite_existing_keys(self):
        result = {"dc": 25, "save_type": "Ref"}
        text = "DC 25 (with penalty)"
        _apply_trailing_modifier(result, text, 5)
        assert result["save_type"] == "Ref"
        assert result["dc"] == 25
        assert "modifiers" in result


class TestFlatCheckDC:
    """Flat checks whose number is not directly before the words (yu17)."""

    @pytest.mark.parametrize(
        "dc, text",
        [
            # Barbazu, Cornugon
            (20, "The flat check to stop the bleeding starts at DC 20. The DC is reduced to 15."),
            (
                20,
                "The DC of the flat check to stop the bleeding starts at 20 and is reduced to 15.",
            ),
            (15, "Flat check to stop the bleeding is DC 15."),
            # Hurlilu: both numbers
            (19, "the foe's flat check to recover is DC 19 instead of DC 15."),
            (15, "the foe's flat check to recover is DC 19 instead of DC 15."),
            # Turkek: both numbers
            (16, "The flat check to stop persistent bleed damage is DC 16, rather than DC 15."),
            (15, "The flat check to stop persistent bleed damage is DC 16, rather than DC 15."),
            # Worm That Walks
            (5, "reduces the DC of this flat check by 2, to a minimum of DC 5. If any"),
            # Lorthact
            (16, "only if the caster succeeds at a DC 16 secret flat check."),
            # Shoony Tiller
            (15, "can immediately attempt an additional flat DC 15 check to end"),
            # Harrow Reader: the number is a sentence later
            (14, "the flat check DC increases by 2. This is cumulative, to a maximum of DC 14."),
            # words that only contain another check's name: Will, Lore
            (15, "The flat check for a willing creature is DC 15."),
            (15, "The flat check to explore is DC 15."),
            # another DC that starts with the same digit
            (5, "It needs a DC 5 flat check, or the DC 50 ward holds."),
            # Loreavor
            (5, "a flat check with a DC equal to 5 + the level of the spell"),
        ],
    )
    def test_flat(self, dc, text):
        assert is_flat_check_dc(dc, text)

    @pytest.mark.parametrize(
        "dc, text",
        [
            (25, "a DC 5 flat check to avoid a basic Reflex save of DC 25"),
            (25, "a DC 5 flat check, or Escape at DC 25"),
            (25, "It must succeed at a DC 5 flat check. The aura is DC 25."),
            (25, "It must succeed at a DC 5 flat check; the aura is DC 25."),
            (25, "The flat check DC increases by 2. A save has a maximum of DC 25."),
            (25, "The flat check DC increases by 2. The aura is DC 25."),
            (14, "Attempt a flat check. The damage rises to a maximum of DC 14."),
            (2, "The flat check starts at DC 20."),
            # the same number is also another check's
            (20, "The flat check starts at DC 20. Resisting the poison is DC 20."),
            (20, "The flat check starts at DC 20 and the aura is DC 20."),
            (20, "The flat check starts at DC 20. The Will save has a DC of 20."),
            (20, "The flat check starts at DC 20. The save DC is 20."),
            (20, "The creature is flat-footed to DC 20."),
            (20, "The check to stop the bleeding starts at DC 20."),
            (25, "The flat check DC increases by 2. This is cumulative, to a maximum of DC 14."),
            (14, "The aura DC increases by 2. This is cumulative, to a maximum of DC 14."),
            (
                14,
                "The flat check DC increases by 2. The aura increases by 1. This is cumulative, "
                "to a maximum of DC 14.",
            ),
            (25, "The flat check DC increases by 2. It stacks. A leap has a maximum of DC 25."),
            (25, "The flat check DC increases by 2. It ignores an aura of DC 25."),
        ],
    )
    def test_not_flat(self, dc, text):
        assert not is_flat_check_dc(dc, text)

    @pytest.mark.parametrize(
        "check", ["Fortitude", "Reflex", "Will", "a save", "saves", "a saving throw", "Stealth"]
    )
    def test_a_dc_after_another_check_is_not_flat(self, check):
        assert not is_flat_check_dc(25, f"Attempt a DC 5 flat check, then {check} at DC 25.")

    @pytest.mark.parametrize("stop", [", or", ". On", "; on"])
    def test_a_formula_ends_with_its_clause_and_is_only_for_its_own_number(self, stop):
        text = f"a flat check with a DC equal to 5 + the spell's level{stop} a DC 25 flat check"
        assert dc_formula(5, text) == "DC equal to 5 + the spell's level"
        assert dc_formula(25, text) is None
        assert dc_formula(5, "a flat check with a DC equal to 5 for each ally") is None

    def test_another_checks_formula_is_not_the_flat_checks(self):
        text = "It needs a DC 5 flat check. The Will save has a DC equal to 5 + its level."
        assert is_flat_check_dc(5, text)
        assert dc_formula(5, text) is None


class TestSaveFormula:
    TEXT = "attempt a {} save to resist the curse. The DC of this save is equal to 27 minus {}"

    @pytest.mark.parametrize(
        "save, save_type", [("Fortitude", "Fort"), ("Reflex", "Ref"), ("Will", "Will")]
    )
    @pytest.mark.parametrize("stop", ["", ".", ", or", "; on"])
    def test_type_and_formula(self, save, save_type, stop):
        text = self.TEXT.format(save, "the countdown") + stop
        formula = "DC of this save is equal to 27 minus the countdown"
        assert save_formula(27, text) == (save_type, formula)

    @pytest.mark.parametrize(
        "text",
        [
            TEXT.format("Will", "x").replace("27", "28"),
            TEXT.format("Will", "x").replace("27", "127"),
            "attempt a Will save. The DC of this save is equal to 27.",
            "attempt a Will save. The DC of this save is equal to 27 for one round",
            "attempt a Will save. It lasts a day. The DC of this save is equal to 27 minus x",
            "attempt a Will save, then a save. The DC of this save is equal to 27 minus x",
            "The DC of this save is equal to 27 minus x",
        ],
    )
    def test_not_this_numbers_formula(self, text):
        assert save_formula(27, text) is None
