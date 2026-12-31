"""The Mana Wastes Mutant's abilities as picks, and what every mutant gains.

Impossible Lands p. 332 and Pathfinder #179 p. 84. Print names saves but no DC. Its sample
mutants use the high spell DC for their level: Mutant Giant Toad (3) DC 20, Mutant Desert
Drake (9) DC 28.
"""

import copy

from pfsrd2.ability_dcs import save_fills
from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.enrichment.change_extractor import name_filter, trait_item
from pfsrd2.enrichment.level_scaling import scale_added
from pfsrd2.family_effects import (
    OFFENSE,
    SPEEDS,
    Pick,
    add_ability,
    add_item,
    adjust,
    assert_printed,
    by_level,
    damage,
    grab,
    larger,
    page_abilities,
    protection,
    speed,
    strike_damage,
    universal_ability,
)
from universal.casting import parse_area
from universal.creatures import universal_handle_range
from universal.universal import build_object

MUTANT = 315
_SENSES = CATEGORY_TARGETS["special_sense"]
_EVERY_MUTANT = (
    "All Mana Wastes mutants gain darkvision (replacing low-light vision if the creature had it), "
    "and the DC to Recall Knowledge about a mutant increases by 2."
)
_LEVEL_ADVICE = "by increasing its level (generally by 1 or 2)"
_ENERGIES = ("acid", "cold", "electricity", "fire", "sonic")
_SHAPES = {"line": "60-foot line", "cone": "30-foot cone"}
# Print's "jaws, claw, sting", as stat blocks name them (the Giant Toad's jaws are a bite)
_AFFLICTED = {
    "jaws": ("jaws", "jaw", "bite"),
    "claw": ("claw", "claws"),
    "sting": ("stinger", "sting"),
}
_OTHER = "another melee Strike"
_POISON = (
    "the strike inflicts an additional 1d6 poison damage + an additional 1d6 points per 4 mutant "
    "levels on a hit, with a basic Fortitude save"
)


# What the options take for granted, in every copy the page has
_RULES = {
    "Energy Blast": (
        "this ability gains that energy type as a trait",
        "foot line of energy or a 30-foot cone of energy",
        "The energy deals 1d6 damage per level with a basic Reflex save",
    ),
    "Energy Resistance": (
        "resistance to a single type of energy damage",
        "| 2 or lower | 2 |",
        "| 3–7 | 5 |",
        "| 8–14 | 10 |",
        "| 15+ | 15 |",
    ),
    "Grasping Tentacle": (
        "a tentacle Strike (an agile unarmed attack that deals bludgeoning damage), and the Grab "
        "ability with that Strike",
        "any agile attacks, the damage dealt by their tentacle should be roughly the same",
        "only non-agile attacks, their tentacle should deal three-quarters that damage",
    ),
    "Hulking Form": (
        "size by one category",
        "AC by 1",
        "HP by 1/10 their normal maximum HP",
        "reach of all their melee Strikes by 5 feet",
    ),
    "Hungry Maw": (
        "a maw Strike (an unarmed attack that does piercing damage roughly the same as the damage "
        "dealt by their most damaging melee attack), and they gain the Vengeful Bite reaction",
    ),
    "Increased Speed": ("existing Speeds increases by 20 feet", "(such as fly or swim) of 15 feet"),
    "Magic Hunger": ("within 30 feet as an imprecise sense",),
    "Sprouted Limb": ("increasing their Speed by 10 feet",),
    "Too Many Eyes": ("They gain all-around vision",),
    "Afflicting Strike": ("a jaws, claw, sting, or other melee Strike", _POISON),
    "Inoculation": (
        "+2 status bonus to saves against disease and poison",
        "you might choose to grant immunity instead",
    ),
}


def _printed(struct, name):
    """The ability. Two books print some; the first is taken."""
    found = page_abilities(struct, name)
    assert found, f"{struct['name']}: has no {name}"
    for ability in found:
        missing = [words for words in _RULES.get(name, ()) if words not in ability["text"]]
        assert not missing, f"{struct['name']}: {name} no longer says {missing}"
    return copy.deepcopy(found[0])


def _with_fills(ability, target, column=None):
    # First the save, which the copy that is added must have
    fills = save_fills(ability, target, column)
    effects = [add_ability(ability, target), *fills]
    scale_added(effects, 0)
    return effects


def _with_text(struct, name, target, column=None):
    return _with_fills(_printed(struct, name), target, column)


def _plain(category, column=None):
    target = CATEGORY_TARGETS[category]
    return lambda struct, name, _choice: _with_text(struct, name, target, column)


def _energy_blast(struct, name, choice):
    energy, shape = choice
    ability = _printed(struct, name)
    ability["name"] = f"{name} ({energy} {shape})"  # the engine drops a second one of a name
    ability["area"] = [parse_area(_SHAPES[shape])]
    ability["traits"].append(trait_item(energy.capitalize()))
    ability.pop("damage", None)
    dice = f"{OFFENSE}{name_filter(ability['name'])}.ability.damage"
    return [
        *_with_fills(ability, OFFENSE, "high"),
        *by_level(lambda v: add_item(dice, damage(v, energy)), lambda level: f"{max(level, 1)}d6"),
    ]


def _resistance_value(level):
    for highest, value in ((2, 2), (7, 5), (14, 10)):
        if level <= highest:
            return value
    return 15


def _energy_resistance(struct, name, energy):
    _printed(struct, name)
    return list(by_level(lambda v: protection("resistance", energy, v), _resistance_value))


def _increased_speed(struct, name, kind):
    """The 15 feet do nothing for a creature that has this Speed, now faster."""
    has = f"{SPEEDS}{name_filter(kind, 'movement_type')}"
    printed = "15 feet" if kind == "walk" else f"{kind} 15 feet"
    return [
        *_with_text(struct, name, OFFENSE),
        {**adjust(f"{has}.value", 20), "conditional": f"{has} != null"},
        speed(kind, printed, 15),
    ]


def _magic_hunger(struct, name, _choice):
    sense = _printed(struct, name)
    sense["range"] = universal_handle_range("30 feet")
    sense["modifiers"] = [build_object("stat_block_section", "modifier", "imprecise")]
    return [add_ability(sense, _SENSES)]


def _sprouted_limb(struct, name, _choice):
    return [
        *_with_text(struct, name, OFFENSE),
        adjust(f"{SPEEDS}{name_filter('walk', 'movement_type')}.value", 10),
    ]


def _too_many_eyes(struct, name, _choice):
    _printed(struct, name)
    sense = universal_ability("all-around vision", "special_sense", struct["edition"])
    return [add_ability(sense, _SENSES)]


def _poison(level):
    return f"{1 + max(level, 0) // 4}d6"


def _afflicting_strike(struct, name, strike):
    """The poison goes on the Strike. A path cannot name just any Strike, so for another one
    the ability has it."""
    ability = _printed(struct, name)
    ability.pop("damage", None)
    # The text's other save is the one of a borrowed disease or poison
    rule = {"name": name, "text": _POISON}
    fills = save_fills(rule, OFFENSE, "high")
    effects = [add_ability({**ability, "saving_throw": rule["saving_throw"]}, OFFENSE), *fills]
    if strike == _OTHER:
        target = f"{OFFENSE}{name_filter(name)}.ability.damage"
        effects += by_level(lambda v: add_item(target, damage(v, "poison")), _poison)
    for weapon in _AFFLICTED.get(strike, ()):
        weapon_filter = name_filter(weapon, "attack.weapon")
        effects += strike_damage(weapon_filter, "poison", _poison, notes="basic Fortitude")
    return effects


def _inoculation(struct, name, immune):
    against = ("disease", "poison")
    if immune:
        changes = [protection("immunity", n) for n in against]
    else:
        bonus = "+2 status to all saves vs. disease and poison"
        changes = [
            add_item(
                "$.defense.saves.modifiers", build_object("stat_block_section", "modifier", bonus)
            )
        ]
    return [*_with_text(struct, name, CATEGORY_TARGETS["automatic"]), *changes]


def _copied_strike(weapon, damage_type, traits, source, **more):
    """A Strike with the attack bonus and first damage entry of the creature's `source` one."""
    item = {
        "weapon": weapon,
        "damage_type": damage_type,
        "traits": [trait_item(name) for name in traits],
        "copy": source,
        **more,
    }
    return {"target": OFFENSE, "operation": "add_strike", "item": item}


# Like print's Mutant Gnoll Hulk (p. 333), these three show in the statistics, not as an ability
def _grasping_tentacle(struct, name, _choice):
    links = [link for link in _printed(struct, name)["links"] if link["name"] == "Grab"]
    assert len(links) == 1, f"{struct['name']}: {name} has {len(links)} links to Grab, not one"
    plus = [grab(links=links)]
    traits = ("Agile", "Unarmed")
    return [_copied_strike("tentacle", "bludgeoning", traits, "agile", extra_damage=plus)]


def _hulking_form(struct, name, _choice):
    _printed(struct, name)
    # The body's: heads and limbs with Hit Points of their own come after it
    hp = "$.defense.hitpoints[0].hp"
    return [
        larger(),
        adjust("$.defense.ac.value", -1),
        {"target": hp, "operation": "adjustment", "value_from": f"{hp} | max * 0.1"},
        {
            "target": f"{OFFENSE}[*].attack",
            "operation": "increase_reach",
            "value": 5,
            "item": trait_item("Reach"),
        },
    ]


def _hungry_maw(struct, name, _choice):
    _printed(struct, name)
    bite = _printed(struct, "Vengeful Bite")
    return [
        _copied_strike("maw", "piercing", ("Unarmed",), "highest"),
        add_ability(bite, CATEGORY_TARGETS["reactive"]),
    ]


_EFFECTS = {
    "Caustic Pustules": _plain("automatic", "high"),
    "Chameleon Skin": _plain("interaction"),
    "Eldritch Attraction": _plain("automatic", "high"),
    "Energy Blast": _energy_blast,
    "Energy Resistance": _energy_resistance,
    "Increased Speed": _increased_speed,
    "Magic Hunger": _magic_hunger,
    "Mirror Thing": _plain("offensive"),
    "Revolting Appearance": _plain("automatic", "high"),
    "Sprouted Limb": _sprouted_limb,
    "Too Many Eyes": _too_many_eyes,
    "Afflicting Strike": _afflicting_strike,
    "Inoculation": _inoculation,
    "Grasping Tentacle": _grasping_tentacle,
    "Hulking Form": _hulking_form,
    "Hungry Maw": _hungry_maw,
}


def _option(struct, offered):
    label, name, choice = offered
    return {"name": label, "effects": _EFFECTS[name](struct, name, choice)}


def _one(name):
    return (name, name, None)


# Saved picks are stored by position: a new option goes at the end
_OFFERED = (
    _one("Caustic Pustules"),
    _one("Chameleon Skin"),
    _one("Eldritch Attraction"),
    *(
        (f"Energy Blast ({e}, {_SHAPES[s]})", "Energy Blast", (e, s))
        for e in _ENERGIES
        for s in _SHAPES
    ),
    *((f"Energy Resistance ({e})", "Energy Resistance", e) for e in _ENERGIES),
    *(
        (f"Increased Speed ({'land' if k == 'walk' else k})", "Increased Speed", k)
        for k in ("walk", "burrow", "climb", "fly", "swim")
    ),
    _one("Magic Hunger"),
    _one("Mirror Thing"),
    _one("Revolting Appearance"),
    _one("Sprouted Limb"),
    _one("Too Many Eyes"),
    *((f"Afflicting Strike ({s})", "Afflicting Strike", s) for s in (*_AFFLICTED, _OTHER)),
    ("Inoculation", "Inoculation", False),
    ("Inoculation (immunity)", "Inoculation", True),
    _one("Grasping Tentacle"),
    _one("Hulking Form"),
    _one("Hungry Maw"),
)

MUTANT_PICKS = {
    MUTANT: (
        Pick(
            "They usually have one or two of the following abilities, or potentially three if the "
            "mutant is 9th level or higher.",
            _OFFERED,
            "Mutants usually have one or two of these abilities, or potentially three at 9th "
            "level or higher. For an existing creature, also raise its level (generally by 1 or "
            "2) and adjust its statistics, or remove some of its abilities. Energy Blast, Energy "
            "Resistance, Increased Speed, Afflicting Strike and Inoculation are one ability "
            "each, with an option for each choice; a GM may choose another energy. Print gives "
            "no DCs: these are the high spell DC for the mutant's level, as its sample mutants "
            "use. Afflicting Strike deals print's 1d6 poison damage, plus 1d6 per 4 levels; "
            "print also allows a disease or poison of another monster, and says to reduce the "
            "mutant's damage in other ways. For another melee Strike, choose which one it is: "
            "its poison stands in the ability, not in the Strike's damage. Hungry Maw copies the "
            "most damaging melee Strike; Grasping Tentacle copies the most damaging agile one "
            "or, without one, deals three-quarters of the most damaging Strike's damage. Only a "
            "Strike's first damage entry counts and is copied. A creature without a melee Strike "
            "gets neither Strike, and one that has a maw or tentacle Strike keeps its own.",
            most=3,
            option=_option,
        ),
    ),
}

# Hungry Maw's reaction; and those that both books print, which _printed reads
MUTANT_NOT_OFFERED = {
    MUTANT: {
        "Vengeful Bite",
        "Energy Blast",
        "Energy Resistance",
        "Increased Speed",
    },
}


def every_mutant_pass(struct):
    """Darkvision and the harder Recall Knowledge, which print gives in a sentence before the
    mutant trait's."""
    if struct["aonid"] != MUTANT:
        return
    assert_printed(struct, _EVERY_MUTANT)
    assert_printed(struct, _LEVEL_ADVICE)  # which the pick's description repeats
    darkvision = add_ability(
        universal_ability("darkvision", "special_sense", struct["edition"]), _SENSES
    )
    darkvision["conditional"] = f"{_SENSES}{name_filter('greater darkvision')} == null"
    change = {
        "type": "stat_block_section",
        "subtype": "change",
        "text": _EVERY_MUTANT,
        "change_category": "senses",
        "effects": [
            {"target": _SENSES, "operation": "remove_item", "name": "low-light vision"},
            darkvision,
            adjust("$.creature_type.knowledge[*].dc", 2),
        ],
    }
    struct["monster_family"]["changes"].append(change)
