"""Bomb grades read their printed attack bonus and damage (PFSRD2-Parser-1qo4)."""

import pytest

from pfsrd2.bomb_grades import bomb_grade_pass, read_grade, read_main


def _d(formula, **kw):
    entry = {"type": "stat_block_section", "subtype": "attack_damage", "formula": formula}
    if "d" in formula:
        count, size = formula.split("d")
        entry.update(dice_count=int(count), die_size=int(size))
    entry.update(kw)
    return entry


def test_alchemists_fire():
    assert read_grade(
        "You gain a +1 item bonus to attack rolls. The bomb deals 2d8 fire damage,"
        " 2 persistent fire damage, and 2 fire splash damage."
    ) == (
        1,
        [
            _d("2d8", damage_type="fire"),
            _d("2", damage_type="fire", persistent=True),
            _d("2", damage_type="fire", splash=True),
        ],
    )


@pytest.mark.parametrize(
    "text",
    [
        "The item bonus is +2. The bomb deals 3d4 piercing damage and 5 piercing splash damage.",
        # Necrotic Bomb prints no "item"; it is one (PM ruling on 1qo4)
        "You gain a +2 bonus to attack rolls. The bomb deals 3d4 piercing damage and 5 piercing"
        " splash damage.",
        "You gain a +2 item bonus to attack rolls, and the bomb deals 3d4 piercing damage plus"
        " 5 piercing splash damage.",
    ],
)
def test_the_bonus_in_each_printed_form(text):
    bonus, damage = read_grade(text)
    assert bonus == 2 and [d["formula"] for d in damage] == ["3d4", "5"]


@pytest.mark.parametrize(
    "text", ["The item bonus is +10.", "You gain a +10 item bonus to attack rolls."]
)
def test_a_two_digit_bonus(text):
    assert read_grade(text)[0] == 10


def test_damage_with_no_type_gets_none():
    # Star grenade, alignment ampoule: print gives no type, so none is filled in
    assert read_grade("The bomb deals 1d8 fire damage and 1 splash damage.")[1] == [
        _d("1d8", damage_type="fire"),
        _d("1", splash=True),
    ]
    assert read_grade("The ampoule deals 1 damage and 1 splash damage.")[1] == [
        _d("1"),
        _d("1", splash=True),
    ]


def test_nonlethal_keeps_its_type():
    assert read_grade(
        "The bomb deals 1d4 nonlethal bludgeoning damage and 2 nonlethal bludgeoning splash damage."
    )[1] == [
        _d("1d4", damage_type="bludgeoning", nonlethal=True),
        _d("2", damage_type="bludgeoning", nonlethal=True, splash=True),
    ]


@pytest.mark.parametrize(
    "printed, against",
    [
        ("1d6 persistent mental damage to nindorus", "nindorus"),
        ("2d4 persistent force damage to applicable targets", "applicable targets"),
    ],
)
def test_damage_to_some_targets_names_them(printed, against):
    damage = read_grade(
        f"The bomb deals 2d4 mental damage, {printed}, and 2 mental splash damage."
    )[1]
    assert damage[1]["against"] == against and damage[1]["persistent"]


def test_steelscour_keeps_its_hardness_rule():
    assert read_grade(
        "It deals 2d8 persistent acid damage that ignores up to 5 hardness from metal."
    )[1] == [
        _d("2d8", damage_type="acid", persistent=True, notes="ignores up to 5 hardness from metal")
    ]


def test_bottled_sunlights_dice_rule_goes_on_the_fire_entry():
    damage = read_grade(
        "The bomb deals 1d4 positive damage and 1 positive splash damage, as well as 1d4"
        " additional fire damage. As normal, positive damage harms only undead and other creatures"
        " with negative healing. Undead with a particular vulnerability to sunlight (such as"
        " vampires or wraiths) take the maximum amount of positive damage from bottled sunlight"
        " (4 instead of 1d4). For any ability that depends on the number of weapon dice bottled"
        " sunlight has, count only the positive damage dice."
    )[1]
    assert [d.get("notes") for d in damage] == [
        None,
        None,
        "For any ability that depends on the number of weapon dice bottled sunlight has, count"
        " only the positive damage dice.",
    ]
    assert "additional" not in str(damage)


@pytest.mark.parametrize(
    "text",
    [
        "The target gains weakness 5 to acid, fire, and slashing damage, and the Medicine DC is 20.",
        "A creature that takes splash damage from the bomb and fails a DC 17 Fortitude save is"
        " dazzled for 1 round as glowing silver particles cling to its face.",
        "A creature that takes splash damage from the bomb and fails a DC 28 Fortitude save is"
        " blinded for 1 round and then dazzled for 1 round thereafter.",
        "A creature that takes splash damage from the bomb is dazzled for 1 round unless it fails"
        " a DC 37 Fortitude save, in which case it's permanently blinded.",
        "Medium or smaller creatures who take splash damage are pushed 5 feet away from the target,"
        " and then, if the target is Large or smaller, it is pushed 5 feet away from you.",
        "The target takes a \u201310-foot penalty, and the Escape DC is 17.",
    ],
)
def test_sentences_that_deal_no_damage(text):
    assert read_grade(text)[1] == []


@pytest.mark.parametrize(
    "text",
    [
        "The bomb deals 2d6 fire damage to undead.",  # a target not on the list
        "The bomb deals 2d6 fire damage, and the target catches fire.",  # an unread tail
        "The bomb deals 2d6 strange damage.",  # not a damage type
        "Creatures in the area take 2d6 fire damage.",  # an amount in an unread sentence
        "The bomb deals 2d6 persisten acid damage.",  # Steelscour's old typo
        "The bomb deals 2d6 fire acid damage.",  # two types on one amount
        "Creatures in the area take 5 fire damage.",  # no dice
        "Creatures in the area take 5 fire Damage.",  # "damage" in any case
        "Creatures in the area take 2d6.",  # no "damage"
        # a no-damage sentence with damage after it
        "A creature that takes splash damage from the bomb is dazzled for 1 round unless it fails"
        " a DC 37 Fortitude save, in which case it's permanently blinded and takes 2d6 fire damage.",
        "Medium or smaller creatures who take splash damage are pushed 5 feet away from the target,"
        " and then, if the target is Large or smaller, it is pushed 5 feet away from you and takes"
        " 2d6 fire damage.",
    ],
)
def test_a_printed_amount_that_cannot_be_read_fails(text):
    with pytest.raises(AssertionError, match="Unread bomb damage"):
        read_grade(text)


def test_the_pass_sets_fields_on_bomb_grades_only():
    grade = {"text": "You gain a +1 item bonus to attack rolls. The bomb deals 2d6 acid damage."}
    glue = {"text": "The target takes a \u201310-foot penalty, and the Escape DC is 17."}
    struct = {"stat_block": {"traits": [{"name": "Bomb"}], "variants": [grade, glue]}}
    bomb_grade_pass(struct)
    assert grade["attack_bonus"] == {
        "type": "bonus",
        "subtype": "attack",
        "bonus_type": "item",
        "bonus_value": 1,
    }
    assert grade["damage"] == [_d("2d6", damage_type="acid")]
    assert "damage" not in glue and "attack_bonus" not in glue
    potion = {"text": "The bomb deals 2d6 acid damage."}
    bomb_grade_pass({"stat_block": {"traits": [{"name": "Potion"}], "variants": [potion]}})
    assert "damage" not in potion


def _bomb(main, *grades):
    variants = [{"text": g} for g in grades]
    bomb_grade_pass(
        {"stat_block": {"traits": [{"name": "Bomb"}], "text": main, "variants": variants}}
    )
    return [v.get("damage") for v in variants]


def test_acid_flasks_fixed_amount_comes_first():
    # "deals 1 acid damage, the listed ...": the fixed amount is the main damage, so it leads
    assert _bomb(
        "This flask filled with corrosive acid deals 1 acid damage, the listed persistent acid"
        " damage, and the listed acid splash damage.",
        "The bomb deals 1d6 persistent acid damage and 1 acid splash damage.",
        "You gain a +1 item bonus to attack rolls. The bomb deals 2d6 persistent acid damage"
        " and 2 acid splash damage.",
    ) == [
        [
            _d("1", damage_type="acid"),
            _d("1d6", damage_type="acid", persistent=True),
            _d("1", damage_type="acid", splash=True),
        ],
        [
            _d("1", damage_type="acid"),
            _d("2d6", damage_type="acid", persistent=True),
            _d("2", damage_type="acid", splash=True),
        ],
    ]


def test_crystal_shards_bleed_on_a_hit_comes_last():
    # An extra effect on a hit goes after the grade's own damage
    assert _bomb(
        "When the bomb explodes, it deals the listed piercing damage and piercing splash damage."
        "\n\nOn a hit, the target takes 1 persistent bleed damage from the crystals embedded in"
        " its flesh. As long as the bleed damage persists, the target also takes a \u20135-foot"
        " penalty to its speed.",
        "The item bonus is +1. The bomb deals 2d4 piercing damage and 4 piercing splash damage.",
    ) == [
        [
            _d("2d4", damage_type="piercing"),
            _d("4", damage_type="piercing", splash=True),
            _d("1", damage_type="bleed", persistent=True),
        ]
    ]


@pytest.mark.parametrize(
    "text",
    [
        "A blight bomb deals the listed poison damage, persistent poison damage, and splash damage.",
        # numbers near "damage" that are not an amount of it
        "On a critical hit, a living creature taking persistent fire damage from a tallow bomb is"
        " sickened 1 from the stench of burning fat and can't reduce its sickened value below 1"
        " while the persistent fire damage lasts.",
        "In addition, a target made of metal, wearing metal armor, or using metal weapons takes"
        " persistent force damage and is clumsy 1 and enfeebled 1 while taking the persistent"
        " damage.",
        "Creatures other than the target within these two lines take splash damage (typically 8"
        " squares take splash damage for a Medium creature).",
        "As normal, positive damage harms only undead and other creatures with negative healing.",
        "As long as the bleed damage persists, the target also takes a \u20135-foot penalty to its"
        " speed.",
        "A thunderstone deals the listed sonic damage and sonic splash damage, and each creature"
        " within 10 feet of the space in which the stone exploded must succeed at a Fortitude"
        " saving throw with the listed DC or be deafened until the end of its next turn.",
        "A blasting stone deals the listed sonic damage and sonic splash damage, and each creature"
        " within 10 feet of the space in which the stone exploded must succeed at a Fortitude"
        " saving throw with the listed DC or be deafened until the end of its next turn.",
        "The target can end any penalties, conditions, and persistent damage caused by the bomb by"
        " Escaping or spending a total of 3 Interact actions to pry themselves free of the ooze.",
        "On a hit, the target also gains weakness to acid, fire, and slashing damage for 3 rounds.",
        "The persistent damage can last up to 1 minute.",
        "Instead of using steelscour as a bomb, you can pour it on an adjacent unattended metal"
        " object with an Interact action, automatically dealing the listed persistent acid damage"
        " for 5 rounds with not flat check to end the condition.",
    ],
)
def test_main_text_that_adds_nothing(text):
    assert read_main(text) == ([], [])


@pytest.mark.parametrize(
    "text",
    [
        "The bomb also deals 2 fire damage to anyone adjacent.",
        "On a hit, the target takes 1 persistent bleed damage and is frightened 1.",
        "On a hit, the target takes 1 persistent fire and cold damage.",
        "It deals 1 fire or cold damage, the listed persistent acid damage.",
        "It deals 1 acid damage, the listed persistent acid damage, and 5 fire damage.",
        "It deals 1 acid damage, the listed persistent acid damage, and 2d6 fire splash damage.",
        "It deals 5 fire damage to undead, and it deals 1 acid damage, the listed persistent acid"
        " damage.",
        "The bomb also deals 2 points of fire damage to anyone adjacent.",
        # a damage word the reader does not know
        "On a hit, the target takes 1 persistent strange damage.",
        "It deals 1 fire damage, the listed persistent acid damage. The target also takes 2 strange"
        " damage.",
        # an effect after the listed damage
        "It deals 1 acid damage, the listed persistent acid damage, and the target catches fire.",
        # damage words in any case or form, and "damage" before the number
        "The bomb also deals 2 Fire damage to anyone adjacent.",
        "On a hit, the target takes 1 persistent Fire damage.",
        "On a hit, the target takes 1 persistent bleed-type damage.",
        "The target also takes 2 force-based damage.",
        "Damage to anyone adjacent is 2 fire.",
        "The bomb is damaging, for 2 fire, to anyone adjacent.",
        # an effect after the damage on a hit
        "On a hit, the target takes 1 persistent bleed damage and is knocked prone.",
        "On a hit, the target takes 1 persistent bleed damage from the crystals and is knocked"
        " prone.",
        "The bomb also DAMAGES anyone adjacent for 2.",
        # an amount the read form cannot read
        "On a hit, the target takes 1d4+2 persistent bleed damage.",
    ],
)
def test_an_unknown_main_text_amount_fails(text):
    with pytest.raises(AssertionError, match="Unread bomb damage"):
        read_main(text)


@pytest.mark.parametrize(
    "main",
    [
        "It deals 1 slashing damage, the listed persistent bleed damage.",
        "On a hit, the target takes 1 persistent bleed damage.",
    ],
)
def test_fixed_damage_with_no_grade_that_reads_fails(main):
    with pytest.raises(AssertionError, match="no grades"):
        _bomb(main)
    with pytest.raises(AssertionError, match="no grades"):
        _bomb(main, "The target takes a \u201310-foot penalty, and the Escape DC is 17.")


def test_fixed_main_damage_skips_a_variant_that_is_not_a_grade():
    assert _bomb(
        "It deals 1 acid damage, the listed persistent acid damage.",
        "The bomb deals 1d6 persistent acid damage.",
        "The target takes a \u201310-foot penalty, and the Escape DC is 17.",
    ) == [[_d("1", damage_type="acid"), _d("1d6", damage_type="acid", persistent=True)], None]


def test_main_text_with_a_number_and_no_damage_adds_nothing():
    assert read_main("The bomb is 2 inches wide.") == ([], [])


def test_a_dice_amount_in_main_text():
    assert read_main("On a hit, the target takes 1d4 persistent bleed damage.") == (
        [],
        [_d("1d4", damage_type="bleed", persistent=True)],
    )


def test_a_bonus_clause_joined_by_a_comma_alone():
    assert read_grade(
        "You gain a +1 item bonus to attack rolls, the target takes a \u201315-foot penalty,"
        " and the Escape DC is 19."
    ) == (1, [])


@pytest.mark.parametrize(
    "text",
    [
        "You gain a +1 item bonus to attack rolls with this bomb.",
        "You gain a +2 Item Bonus to attack rolls.",
        "The item bonus is +1 on a hit.",
        "This grade grants a bonus to attack rolls.",  # "bonus" alone
        "Attack rolls with it are made at +1.",  # "+N" alone
    ],
)
def test_a_printed_bonus_that_cannot_be_read_fails(text):
    with pytest.raises(AssertionError, match="Unread attack bonus"):
        read_grade(text)


def test_a_sentence_broken_across_lines_reads_whole():
    assert read_main("It deals 1 acid damage,\n the listed  persistent acid damage.") == (
        [_d("1", damage_type="acid")],
        [],
    )


@pytest.mark.parametrize(
    "struct",
    [
        {},
        {"stat_block": {"traits": None}},
        {"stat_block": {"traits": [{"name": "Bomb"}], "text": None, "variants": None}},
    ],
)
def test_the_pass_skips_missing_fields(struct):
    assert bomb_grade_pass(struct) is None


def test_a_variant_with_no_text_fails():
    with pytest.raises(KeyError):
        bomb_grade_pass({"stat_block": {"traits": [{"name": "Bomb"}], "variants": [{}]}})


@pytest.mark.parametrize(
    "text",
    [
        "The bomb deals 1d4 fire damage, and the DC is 17.",
        "The bomb deals 1d4 fire damage, and the target takes a \u201310-foot penalty.",
        "The bomb deals 1d4 fire damage, and the target is enfeebled 1 until the start of your"
        " next turn.",
        "The bomb deals 1d4 fire damage, and the target is stupefied 1.",
        "The bomb deals 1d4 fire damage, and fascinates the target while the persistent damage"
        " lasts.",
        "The target takes 1d4 fire damage.",
        "The bomb deals 1d4 points of fire damage.",
    ],
)
def test_each_read_form_after_the_damage(text):
    assert read_grade(text) == (None, [_d("1d4", damage_type="fire")])


def test_a_note_with_no_additional_entry_fails():
    with pytest.raises(AssertionError, match="No one entry for the note"):
        read_grade(
            "The bomb deals 2d6 fire damage. For any ability that depends on the number of"
            " weapon dice bottled sunlight has, count only the positive damage dice."
        )


def test_additional_in_main_text_fails():
    with pytest.raises(AssertionError, match="Unread bomb damage"):
        read_main("It deals 1 additional acid damage, the listed persistent acid damage.")


def test_each_grade_gets_its_own_copy_of_the_fixed_damage():
    variants = [
        {"text": "The bomb deals 1d6 acid damage."},
        {"text": "The bomb deals 2d6 acid damage."},
    ]
    bomb_grade_pass(
        {
            "stat_block": {
                "traits": [{"name": "Bomb"}],
                "text": "It deals 1 acid damage, the listed persistent acid damage. On a hit,"
                " the target takes 1 persistent bleed damage.",
                "variants": variants,
            }
        }
    )
    for i in (0, -1):
        assert variants[0]["damage"][i] == variants[1]["damage"][i]
        assert variants[0]["damage"][i] is not variants[1]["damage"][i]


def test_two_attack_bonuses_fail():
    with pytest.raises(AssertionError, match="Two attack bonuses"):
        read_grade("You gain a +1 item bonus to attack rolls. The item bonus is +3.")


def test_a_note_with_two_additional_entries_fails():
    with pytest.raises(AssertionError, match="No one entry for the note"):
        read_grade(
            "The bomb deals 1d4 additional fire damage and 1 additional fire splash damage. For"
            " any ability that depends on the number of weapon dice bottled sunlight has, count"
            " only the positive damage dice."
        )


def test_additional_with_no_note_leaves_no_marker():
    # Bottled Sunlight's higher grades print "additional" without the dice rule
    assert read_grade("The bomb deals 1d4 additional fire damage.") == (
        None,
        [_d("1d4", damage_type="fire")],
    )


def test_a_grade_with_a_bonus_and_no_damage_gets_the_bonus_only():
    variants = [{"text": "You gain a +1 item bonus to attack rolls."}]
    bomb_grade_pass({"stat_block": {"traits": [{"name": "Bomb"}], "variants": variants}})
    assert variants[0]["attack_bonus"]["bonus_value"] == 1
    assert "damage" not in variants[0]


def test_a_grade_with_no_bonus_gets_no_attack_bonus():
    variants = [{"text": "The bomb deals 1d6 acid damage."}]
    bomb_grade_pass({"stat_block": {"traits": [{"name": "Bomb"}], "variants": variants}})
    assert "attack_bonus" not in variants[0]
