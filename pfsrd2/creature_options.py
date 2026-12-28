"""Printed creature options as changes (PFSRD2-Parser-4xjv).

A creature can print its own options, usually in a sidebar: the Manticore's
Scorpion Tails, the Spiral Centurion's glitches. The record offers them in a
top-level `options` array beside `sections`. Each option holds `changes` in a
monster template's shape, with targets relative to `stat_block`
(521-architect docs/architecture/monster-lab.md section 1).

What each page offers is written by hand in TABLE, because print rarely says
which list an ability goes into. The parse fails on a page whose sections
hold parsed abilities when the table doesn't decide it, and on a table page
whose sections hold abilities no option comes from. Text-only sidebars are
not caught.
"""

import copy
import re

from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.enrichment.llm_extractor import extract_area_regex
from pfsrd2.enrichment.pool_coverage import _effects
from pfsrd2.enrichment.regex_extractor import extract_damage, extract_save_dc
from pfsrd2.uma_usage import _GRAMMARS as UMA_GRAMMARS
from pfsrd2.uma_usage import parse_usage
from universal.universal import walk_sections

OA = "$.offense.offensive_actions"
AUTO = "$.defense.automatic_abilities"
REACT = "$.defense.reactive_abilities"
IA = "$.interaction_abilities"
RES = "$.defense.hitpoints[*].resistances"
WEAK = "$.defense.hitpoints[*].weaknesses"
TRAITS = "$.creature_type.traits"
SPEEDS = "$.offense.speed.movement"
SIZE = "$.creature_type.size"
AC = "$.defense.ac.value"
GEAR = "$.gear"
IMM = "$.defense.hitpoints[*].immunities"
HP_AUTO = "$.defense.hitpoints[*].automatic_abilities"

# An ability added to a list carries its category, as the families' do.
_CATEGORY = {v: k for k, v in CATEGORY_TARGETS.items() if v in (OA, AUTO, REACT, IA)}

SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _elite(aonid):
    return {
        "type": "link",
        "name": "Elite",
        "alt": "Elite",
        "game-obj": "MonsterTemplates",
        "aonid": aonid,
    }


ELITE_LEGACY = _elite(1)
ELITE_REMASTERED = _elite(22)
WEAK_LEGACY = {**ELITE_LEGACY, "name": "Weak", "alt": "Weak", "aonid": 2}
WEAK_REMASTERED = {**ELITE_LEGACY, "name": "Weak", "alt": "Weak", "aonid": 23}


# Effect specs: tuples the builder turns into effects.
def add(name, target):
    """Add the ability `name`, printed in the option's sections, to `target`."""
    return ("add", name, target)


def strike(weapon):
    """Add the Strike with this weapon, printed in the option's sections."""
    return ("strike", weapon, OA)


def spells(name, adapt=None):
    """Add the spell list `name`, printed in the option's sections, as an offensive action.

    `adapt` turns print's copy into this creature's (953/954 share one block).
    """
    return ("spells", name, OA, adapt)


def remove(name, target):
    return ("remove", name, target)


def replace(target, value):
    return ("replace", target, value)


def reword(name, target, old, new):
    """Swap one printed phrase in an ability's text: an option's wording, not print's."""
    return ("reword", name, target, old, new)


def revised(name, target, old, new, **fields):
    """The base ability `name`, its text's `old` made `new` and `fields` set, in its place.

    For a change that also adds a field the ability lacks (2639's structured save): it
    replaces the whole element, which all three engine builds do in place (pnrr).
    """
    return ("revised", name, target, old, new, fields)


def add_item(target, item):
    return ("add_item", target, item)


def adjust(target, delta):
    """Add `delta` to a number, as the templates' adjustment does."""
    return ("adjustment", target, delta)


def speed(movement_type, feet):
    """Add a Speed, in the record's own form ("fly 50 feet")."""
    item = {
        "type": "stat_block_section",
        "subtype": "speed",
        "movement_type": movement_type,
        "name": f"{movement_type} {feet} feet",
        "value": feet,
    }
    return ("add_item", SPEEDS, item)


def size_up(steps=1):
    """Grow the creature by `steps` sizes, as the templates' size_increment does."""
    return ("size_increment", SIZE, steps)


def trait(name, target=TRAITS):
    """Add the trait `name`, as the trait DB gives it in the creature's edition."""
    return ("trait", name, target)


def _db_trait(name, edition):
    """The full trait object, resolved the way trait_db_pass resolves the record's own."""
    from pfsrd2.sql.traits import trait_db_pass

    holder = {"edition": edition, "traits": [{"type": "trait", "subtype": "trait", "name": name}]}
    trait_db_pass(holder)
    resolved = holder["traits"][0]
    assert resolved.get("edition") == edition, f"trait {name!r}: no {edition} row"
    return resolved


def select(id_, min_, max_, choices, description=None):
    """A pick among choices. `description` says what is chosen, for a select
    whose choice names don't (PM 2026-12-27, pnrr)."""
    return ("select", id_, min_, max_, choices, description)


def choice(name, *effects, id_=None, templates=None):
    """A select's choice. Its id is published and permanent (the Lab saves it).

    The id defaults to slug(name). If a printed name is corrected later, pass
    the old id as id_ so the published id stays the same. `templates` are the
    ones print applies with this pick only (monster-lab.md section 1, "A
    choice can have templates too"; 2705's crimson worm is Elite).
    """
    return (slug(name) if id_ is None else id_, name, list(effects), templates or [])


def change(text, *effects, category="abilities"):
    return {"text": text, "effects": list(effects), "category": category}


def _glitches():
    dulled = [
        {
            "type": "stat_block_section",
            "subtype": "attack_damage",
            "formula": "2d10+5",
            "damage_type": "bludgeoning",
        }
    ]
    return [
        change(
            "A spiral centurion might have one of the following glitches.",
            select(
                "glitch",
                1,
                1,
                [
                    choice(
                        "Dulled Blades",
                        replace(f"{OA}[?(@.attack.weapon=='blade')].attack.damage", dulled),
                    ),
                    choice("Misaligned Gears", remove("Rev Up", OA), add("Misaligned Gears", AUTO)),
                    choice("Stuck in a Rut", add("Stuck in a Rut", AUTO)),
                ],
            ),
        )
    ]


def _greater_jacks():
    return [
        choice("Change Shape", add("Change Shape", OA)),
        # "This ability replaces Frightful Presence."
        choice("Resonant Terror", remove("Frightful Presence", AUTO), add("Resonant Terror", OA)),
        # A free action with a trigger is reactive (ability_placement).
        choice("Vanishing Leap", add("Vanishing Leap", REACT)),
    ]


_ADAMANTINE = {
    "type": "stat_block_section",
    "subtype": "resistance",
    "name": "physical",
    "value": 10,
    "modifiers": [
        {"type": "stat_block_section", "subtype": "modifier", "name": "except adamantine"}
    ],
}


def _metamorphoses():
    metals = ["Abysium", "Djezet", "Inubrix", "Noqual", "Orichalcum", "Siccatite"]
    return [choice("Adamantine", add_item(RES, _ADAMANTINE), add("Adamantine", AUTO))] + [
        choice(m, add(m, AUTO)) for m in metals
    ]


def _hunter_swaps():
    return [
        choice(name, remove("Sudden Charge", OA), add(name, target))
        for name, target in [
            ("Mighty Swing", OA),
            ("Far Swing", OA),
            ("Brutish Maneuvers", AUTO),
            ("Big Game Hunter", AUTO),
        ]
    ]


def _option(id_, name, *changes, templates=None, sidebars=None):
    option = {"id": id_, "name": name, "changes": list(changes)}
    if templates:
        option["templates"] = templates
    if sidebars:
        option["sidebars"] = sidebars
    return option


# aonid -> options. `name` is the sidebar's, unless `sidebars` names the
# sections the option comes from. Option, select and choice ids are published
# and permanent: the Lab saves them, so never change or reuse one
# (test_creature_options.PINNED_IDS holds them).
TABLE = {
    5064: [
        _option(
            "greater-jacks",
            "Greater Jacks",
            change(
                "Adding the following ability, along with the elite adjustment",
                add("Change Shape", OA),
            ),
            templates=[ELITE_REMASTERED],
        )
    ],
    1739: [
        _option(
            "greater-jacks",
            "Greater Jacks",
            change(
                "Adding one or two of the following abilities to Spring-Heeled Jack, along with the elite adjustment",
                select("greater-jack-abilities", 1, 2, _greater_jacks()),
            ),
            templates=[ELITE_LEGACY],
        ),
        _option(
            "greater-jack-ability",
            # Ours, not print's: print offers this one only in prose.
            "Greater Jack ability (no elite adjustment)",
            change(
                "You can also add one of these abilities to an ordinary Spring-Heeled Jack",
                select("greater-jack-ability", 1, 1, _greater_jacks()),
            ),
            sidebars=["Greater Jacks"],
        ),
    ],
    815: [_option("spiral-centurion-glitches", "Spiral Centurion Glitches", *_glitches())],
    4563: [_option("spiral-centurion-glitches", "Spiral Centurion Glitches", *_glitches())],
    3093: [
        _option(
            "scorpion-tails",
            "Scorpion Tails",
            change(
                "Remove Spike Volley and replace their ranged Strike with the following.",
                remove("Spike Volley", OA),
                remove("Ranged", OA),
                strike("stinger"),
                add("Manticore Venom", OA),
                category="strikes",
            ),
        )
    ],
    3133: [
        _option(
            "dragon-bones",
            "Dragon Bones",
            change("gain the following ability", add("Energy Blast", OA)),
        )
    ],
    533: [
        _option(
            "saponaceous-tallow-ooze",
            "Saponaceous Tallow Ooze",
            change("gain the following ability", add("Soapy Effluence", AUTO)),
        )
    ],
    3397: [
        _option(
            "tempest-cavalry",
            "Tempest Cavalry",
            change(
                "the valkyrie tempest troop gains the following ability", add("Mounted Troop", AUTO)
            ),
        )
    ],
    3516: [
        _option(
            "how-to-hunt-a-monster",
            "How To Hunt A Monster",
            change(
                "You can replace Sudden Charge with one of the following",
                select("sudden-charge-replacement", 1, 1, _hunter_swaps()),
            ),
        )
    ],
    3293: [
        _option(
            "skymetal-metamorphosis",
            "Skymetal Metamorphosis",
            # The interaction ability only points at the sidebar.
            change("Skymetal Metamorphosis (see sidebar)", remove("Skymetal Metamorphosis", IA)),
            change(
                "at least one metamorphosis",
                select("metamorphosis", 1, 7, _metamorphoses()),
                category="resistances",
            ),
        )
    ],
    3577: [
        _option(
            "alternative-puppets",
            "Alternative Puppets",
            change(
                "This alternate set of villainous puppets Strikes with a +15 attack modifier.",
                remove("Manipulate Puppets", OA),
                (
                    "puppets",
                    "Manipulate Puppets",
                    ["Fiend Puppet", "Poisoner Puppet", "Undead Puppet"],
                ),
                # Print doesn't name the new set in Puppets; the phrase is ours.
                reword(
                    "Puppets",
                    IA,
                    "a smart puppet, a strong puppet, and a swift puppet",
                    "a fiend puppet, a poisoner puppet, and an undead puppet",
                ),
            ),
        )
    ],
}

# 584's jaws, 1d10+5 piercing plus Grab, at 2d6+3 so that Elite gives print's 2d6+5.
_CHUPACABRA_JAWS = [
    {
        "type": "stat_block_section",
        "subtype": "attack_damage",
        "formula": "2d6+3",
        "damage_type": "piercing",
    },
    {
        "type": "stat_block_section",
        "subtype": "attack_damage",
        "effect": "Grab",
        "links": [
            {
                "type": "link",
                "name": "Grab",
                "alt": "Grab",
                "game-obj": "MonsterAbilities",
                "aonid": 18,
            }
        ],
    },
]


def _shipboard_legacy(who):
    """GMG p. 242 prints one Shipboard Spells block for both NPCs, with the bosun's
    numbers in parentheses. The captain takes all of it at DC 24, attack +16; the
    bosun takes the cantrips (at 1st level) and the 1st-level spells, DC 18, attack
    +10 (PM 2026-12-28). The block must read as printed, or the parse fails."""

    def adapt(block):
        save = block["saving_throw"]
        assert save["text"] == "DC 24 (DC 18 bosun)" and block["spell_attack"] == 16, block
        assert block.pop("notes") == ["spell attack (+10 bosun)", "(2nd, 1st for bosun)"], block
        levels = [(sl["level"], bool(sl.get("cantrips"))) for sl in block["spell_list"]]
        assert levels == [(2, False), (1, False), (2, True)], levels
        dc, attack, cantrip = (24, 16, (2, "(2nd)")) if who == "captain" else (18, 10, (1, "(1st)"))
        block["saving_throw"] = {
            "type": "stat_block_section",
            "subtype": "save_dc",
            "dc": dc,
            "text": f"DC {dc}",
        }
        block["spell_attack"] = attack
        if who == "bosun":
            block["spell_list"] = [
                sl for sl in block["spell_list"] if sl["level"] == 1 or sl.get("cantrips")
            ]
        for sl in block["spell_list"]:
            if sl.get("cantrips"):
                sl["level"], sl["level_text"] = cantrip
        return block

    return adapt


_SHIPBOARD = "Primal Prepared Spells"


def _innate(tradition, spell, aonid, rank, per_day):
    """One innate spell, cast `per_day` times a day, as a spells offensive action.

    The record's own form: count and "xN". Print gives no DC, and the block has none.
    """
    entry = {
        "type": "stat_block_section",
        "subtype": "spell",
        "name": spell,
        "count": per_day,
        "count_text": f"x{per_day}",
        "links": [
            {"type": "link", "name": spell, "alt": spell, "game-obj": "Spells", "aonid": aonid}
        ],
    }
    name = f"{tradition} Innate Spells"
    block = {
        "type": "stat_block_section",
        "subtype": "spells",
        "name": name,
        "spell_tradition": tradition,
        "spell_type": "Innate Spells",
        "spell_list": [
            {
                "type": "stat_block_section",
                "subtype": "spell_list",
                "level": rank,
                "level_text": {1: "1st", 2: "2nd", 3: "3rd"}[rank],
                "spells": [entry],
            }
        ],
    }
    item = {
        "type": "stat_block_section",
        "subtype": "offensive_action",
        "name": name,
        "offensive_action_type": "spells",
        "spells": block,
    }
    return add_item(OA, item)


HP = "$.defense.hitpoints[*].hp"
THRESHOLDS = "$.defense.hitpoints[*].thresholds"


def _threshold(value, segments):
    return {
        "type": "stat_block_section",
        "subtype": "threshold",
        "value": value,
        "segments": segments,
    }


# 2683's rotten regiment: Juice Shower keeps its trigger and emanation; print's
# "normal effect" (the Speed penalty, concealment, Interact to clear) gives way to
# sickened 1 on a failed DC 25 Fortitude save. The sentence is ours, from print's.
# DC 25 is print's finished number (the PM's reading, put to Devon): all three engine
# builds lower the structured DC and the text's "DC 27" together under Weak, so 27 is
# only the step before Weak, like the 146 HP.
_ROTTEN_JUICE_SHOWER = {
    "type": "stat_block_section",
    "subtype": "ability",
    "name": "Juice Shower",
    "ability_type": "automatic",
    "ability_category": "automatic",
    "text": (
        "When a harvest regiment is critically hit or critically fails a save against a damaging"
        " effect, sticky fruit juices splash out. This affects all creatures in a 5-foot emanation."
        " A splashed creature is sickened 1 if it fails a DC 27 Fortitude save."
    ),
    "area": [
        {
            "type": "stat_block_section",
            "subtype": "area",
            "shape": "emanation",
            "size": 5,
            "unit": "feet",
            "text": "5-foot emanation",
        }
    ],
    "saving_throw": [
        {
            "type": "stat_block_section",
            "subtype": "save_dc",
            "dc": 27,
            "save_type": "Fort",
            "text": "DC 27 Fortitude",
        }
    ],
}

# 3613's one-handed branch: print names Defensive Advance and says what it does,
# but prints no block for it. The sentence is ours, from print's.
_DEFENSIVE_ADVANCE = {
    "type": "stat_block_section",
    "subtype": "offensive_action",
    "name": "Defensive Advance",
    "offensive_action_type": "ability",
    "ability": {
        "type": "stat_block_section",
        "subtype": "ability",
        "name": "Defensive Advance",
        "ability_type": "offensive",
        "ability_category": "offensive",
        "action_type": {
            "type": "stat_block_section",
            "subtype": "action_type",
            "name": "Two Actions",
        },
        "text": "The champion Raises their Shield, Strides, and makes a melee Strike.",
    },
}

_STEEL_SHIELD = {
    "type": "stat_block_section",
    "subtype": "item",
    "name": "steel shield",
    "links": [
        {
            "type": "link",
            "name": "steel shield",
            "alt": "steel shield",
            "game-obj": "Shields",
            "aonid": 19,
        }
    ],
}


def _rotbomber_energies():
    """2157: the necrotic pustules deal another energy instead of negative damage.

    Print changes the damage; the Strike's negative trait goes with it (PM 2026-12-27,
    our reading), as legacy trait objects. The effect is matched by its text, not its
    place. Print's "3d10+14 bludgeoning and negative damage" parses as a formula-less
    effect; that parse is PFSRD2-Parser-scna's.
    """
    pustule = f"{OA}[?(@.attack.weapon=='necrotic pustule')].attack"
    effect = f"{pustule}.damage[?(@.effect=='negative damage')].effect"
    return [
        choice(
            name,
            replace(effect, f"{energy} damage"),
            remove("Negative", f"{pustule}.traits"),
            trait(energy, f"{pustule}.traits"),
            id_=slug(energy),
        )
        for name, energy in [
            ("Cold (Frostbomber)", "cold"),
            ("Fire", "fire"),
            ("Electricity", "electricity"),
            ("Sonic", "sonic"),
        ]
    ]


def _named(subtype, name, value=None):
    item = {"type": "stat_block_section", "subtype": subtype, "name": name}
    if value is not None:
        item["value"] = value
    return item


# 2705's gray worm. The universal ability as legacy records carry it (Bestiary 2 p. 305).
_NEGATIVE_HEALING = {
    "type": "stat_block_section",
    "subtype": "ability",
    "name": "negative healing",
    "ability_type": "automatic",
    "links": [
        {
            "type": "link",
            "name": "negative healing",
            "alt": "negative healing",
            "game-obj": "MonsterAbilities",
            "aonid": 42,
        }
    ],
}


def _brood_variance():
    swim = f"{SPEEDS}[?(@.movement_type=='swim')]"
    return [
        choice("Crimson Worm", add_item(IMM, _named("immunity", "fire")), templates=[ELITE_LEGACY]),
        choice("Azure Worm", replace(f"{swim}.value", 40), replace(f"{swim}.name", "swim 40 feet")),
        choice(
            "Gray Worm",
            add_item(HP_AUTO, _NEGATIVE_HEALING),
            add_item(WEAK, _named("weakness", "positive", 5)),
        ),
        choice("Glacial Worm", add_item(IMM, _named("immunity", "cold"))),
    ]


# 3257's heads, as printed (Howl of the Wild p. 132): (head, Strike, [(ability, list)]).
_CHIMERA_HEADS = [
    ("Adult Dragon Head", "dragon jaws", [("Draconic Bite", OA), ("Dragon Breath", OA)]),
    ("Cave Worm Head", "worm jaws", [("Swallow Whole", OA)]),
    ("Emperor Cobra Head", "emperor cobra fangs", [("Chimeric Venom", OA)]),
    ("Phantasmal Beast Head", "phantom slam", [("Incorporeal Features", AUTO)]),
    ("Screeching Roc Head", "beak", [("Ear-splitting Screech", OA), ("Powerful Wings", AUTO)]),
    ("Witchwarg Head", "witchwarg jaws", [("Freezing Breath", OA)]),
]


_DRAGON_TYPES = ["acid", "cold", "electricity", "fire", "force", "mental", "sonic", "spirit"]
_EITHER = (
    "This breath deals either acid, cold, electricity, fire, force, mental, sonic, or spirit,"
    " depending on the kind of dragon head the greater chimera possesses."
)


def _dragon_type(energy):
    jaws = f"{OA}[?(@.attack.weapon=='dragon jaws')].attack"
    return choice(
        energy.capitalize(),
        replace(f"{jaws}.damage[?(@.damage_type=='energy')].damage_type", energy),
        reword("Dragon Breath", OA, _EITHER, f"This breath deals {energy} damage."),
        # Print's dice, untyped until the type is chosen.
        replace(f"{OA}[?(@.name=='Dragon Breath')].ability.damage", [_damage("12d6", energy)]),
        replace(f"{OA}[?(@.name=='Draconic Bite')].ability.damage", [_damage("4d6", energy)]),
    )


def _chimera_head(head, weapon, abilities):
    effects = [strike(weapon)] + [add(name, target) for name, target in abilities]
    if head == "Phantasmal Beast Head":
        resistance = _named("resistance", "all damage", 5)
        resistance["modifiers"] = [
            _named(
                "modifier",
                "except force, spirit, and damage from Strikes with the ghost touch property rune",
            )
        ]
        effects.append(add_item(RES, resistance))
    if head == "Screeching Roc Head":
        fly = f"{SPEEDS}[?(@.movement_type=='fly')]"
        effects += [replace(f"{fly}.value", 50), replace(f"{fly}.name", "fly 50 feet")]
    return choice(head, *effects)


LANGUAGES = "$.statistics.languages"


def _soulbound(cant_speak, *more):
    return _option(
        "soulbound-homunculi",
        "Soulbound Homunculi",
        change(
            "These homunculi gain the soulbound trait, can speak, and do not have a special link"
            " to a creator.",
            trait("soulbound"),
            *more,
            remove(cant_speak, f"{LANGUAGES}.modifiers"),
            remove("Master Link", IA),
            remove("master link", f"{LANGUAGES}.communication_abilities"),
        ),
    )


def _speed_to(movement_type, feet, name):
    path = f"{SPEEDS}[?(@.movement_type=={movement_type!r})]"
    return [replace(f"{path}.value", feet), replace(f"{path}.name", name)]


def _sponge_variants():
    slither = f"{OA}[?(@.name=='Swarming Slither')].ability.damage"
    printed = "dealing 2d10 acid damage"
    return [
        choice("Crypt", add_item(HP_AUTO, _NEGATIVE_HEALING)),
        choice(
            "Fey Domain",
            add_item(WEAK, _named("weakness", "cold iron", 5)),
            *_speed_to("walk", 30, "30 feet"),
            *_speed_to("climb", 30, "climb 30 feet"),
        ),
        choice(
            "Fiendish Temple",
            add_item(WEAK, _named("weakness", "good", 5)),
            replace(slither, [_damage("2d10", "acid"), _damage("1d6", "evil")]),
            reword("Swarming Slither", OA, printed, f"{printed} plus 1d6 evil damage"),
        ),
        choice(
            "Toxic Lair",
            replace(slither, [_damage("1d10", "acid"), _damage("1d10", "poison")]),
            reword(
                "Swarming Slither", OA, printed, "dealing 1d10 acid damage and 1d10 poison damage"
            ),
        ),
        choice("Underwater", speed("swim", 20)),
    ]


def _graffiti_media():
    splatter = [
        _damage("2d6+4", "bludgeoning"),
        {"type": "stat_block_section", "subtype": "attack_damage", "effect": "splatter"},
    ]
    return [
        choice("Blood", add("Absorb Blood", AUTO)),
        choice("Chalk", add("Cone of Chalk", OA)),
        choice(
            "Ink",
            add("Inky Substance", AUTO),
            replace(HP, 60),
            replace(f"{_strike_path('splatter')}.damage", splatter),
            add_item(WEAK, _named("weakness", "water", 5)),
        ),
    ]


SENSES = "$.senses.special_senses"


def _alternate(lead, name, target, replaceable, *extra):
    """One printed alternate: the ability, and a flat select of the one it replaces (PM Q1)."""
    return _option(
        slug(name),
        name,
        change(
            lead,
            add(name, target),
            *extra,
            select(
                "replaces",
                1,
                1,
                [choice(n, remove(n, t)) for n, t in replaceable],
                description="Choose the ability it replaces.",
            ),
        ),
        sidebars=[_ALTERNATES[name]],
    )


_KUWORSYS_LEAD = (
    "In battle, Kuworsys might unleash all the pent-up wrath of a creature trapped in a labyrinth"
    " for centuries. In that case, replace one or more of its abilities, especially observational"
    " abilities such as Gauge Potential, with one or more of the following abilities on a"
    " one-for-one basis."
)
_KUWORSYS_BASE = [
    ("Addictive Exhaustion", OA),
    ("Gauge Potential", OA),
    ("Infectious Spores", OA),
    ("Rear Back", OA),
    ("Yank", OA),
    ("Pinion", REACT),
    ("Infect Scent", IA),
]
_ULGREM_LEAD = (
    "The following are a number of alternate abilities that Ulgrem-Axaan might possess; GMs"
    " choosing to use one of these abilities can replace one of Ulgrem-Axaan's abilities in the"
    " stat block above."
)
_ULGREM_BASE = [
    ("Aquatic Ambush", OA),
    ("Swallow Whole", OA),
    ("Unnatural Vengeance", OA),
    ("Voltaic Blow", OA),
    ("Baleful Glare", AUTO),
    ("negative healing", HP_AUTO),
    ("Ferocity", REACT),
    ("Territorial Rage", REACT),
    ("Frozen Contemplation", IA),
]
_ALTERNATES = {
    **dict.fromkeys(
        ["Careless Block", "Rain Blows", "Rapid Bombardment", "Smash and Grab"],
        "Kuworsys Alternate Abilities",
    ),
    **dict.fromkeys(
        [
            "Crocodile Tears",
            "Befouling Odor",
            "Ichor Coating",
            "Crushing Weight",
            "Fallen Victim",
            "Ichor Trail",
        ],
        "Alternate Abilities",
    ),
}
_SLING_RELOAD = f"{OA}[?(@.attack.weapon=='sling')].attack.traits[?(@.name=='Reload')].value"

# 1734: (ability, its list, the replaced (name, list) pairs print names, extra effects).
_MELFESH = [
    ("Smolderstench", AUTO, [("Terrorspores", AUTO)], []),
    ("Death Throes", REACT, [("Reactive Growth", REACT)], []),
    ("Vent Flames", REACT, [("Reactive Growth", REACT)], []),
    ("Burrowing Grasp", OA, [("fly 30 feet", SPEEDS), ("Envelop", OA)], [speed("burrow", 15)]),
    ("Corpse Bomb", OA, [("Spore Cloud", OA)], []),
    ("False Synapses", OA, [("Sporesight", IA), ("sporesight", SENSES), ("Spore Cloud", OA)], []),
    ("Flame Lash", OA, [("Ranged", OA)], []),
    ("Mycelial Tomb", OA, [("Envelop", OA)], []),
    ("Swell", OA, [("Terrorspores", AUTO), ("Spore Cloud", OA)], []),
    ("Torrential Advance", OA, [("Envelop", OA), ("Spore Cloud", OA)], []),
]


def _melfesh(name, target, replaced, extra):
    return _option(
        slug(name),
        name,
        change(
            "GMs choosing to use one of these abilities can use it to replace one of the Melfesh"
            " Monster's abilities in the stat block above.",
            *[remove(n, t) for n, t in replaced],
            add(name, target),
            *extra,
        ),
        sidebars=["Alternate Abilities"],
    )


# 414's Will-o'-the-Deep: the universal ability, linked, with no distance: print lists
# none, and its trigger distance is "the listed number of feet" (PM 2026-12-28).
_AQUATIC_AMBUSH = {
    "type": "stat_block_section",
    "subtype": "offensive_action",
    "name": "Aquatic Ambush",
    "offensive_action_type": "ability",
    "ability": {
        "type": "stat_block_section",
        "subtype": "ability",
        "name": "Aquatic Ambush",
        "ability_type": "offensive",
        "ability_category": "offensive",
        "action_type": {
            "type": "stat_block_section",
            "subtype": "action_type",
            "name": "One Action",
        },
        "links": [
            {
                "type": "link",
                "name": "Aquatic Ambush",
                "alt": "Aquatic Ambush",
                "game-obj": "MonsterAbilities",
                "aonid": 2,
            }
        ],
    },
}

_IMPALE = " Great-horned minotaurs can impale foes if they critically succeed on a charge."
_SHAGGY = {
    "type": "stat_block_section",
    "subtype": "ability",
    "name": "Shaggy",
    "ability_type": "automatic",
    "ability_category": "automatic",
    "text": "Shaggy minotaurs are covered in thick hair form head to toe, allowing them to live in"
    " freezing environments with ease and giving them resistance to cold damage.",
}


def _variant_minotaurs():
    """301/3099 (PM 2026-12-28): print's own sentences where print gives no numbers."""
    charged = "Strike's damage is increased to 2d8+10."
    return _option(
        "variant-minotaurs",
        "Variant Minotaurs",
        change(
            "Great-horned minotaurs can impale foes if they critically succeed on a charge, but"
            " they do not have the Hunted Fear ability. Shaggy minotaurs are covered in thick hair"
            " form head to toe, allowing them to live in freezing environments with ease and giving"
            " them resistance to cold damage, but their hooves are broad and heavy, making it"
            " impossible for them to charge.",
            select(
                "variant",
                1,
                1,
                [
                    choice(
                        "Great-Horned",
                        remove("Hunted Fear", OA),
                        reword("Powerful Charge", OA, charged, charged + _IMPALE),
                    ),
                    choice("Shaggy", remove("Powerful Charge", OA), add_item(AUTO, _SHAGGY)),
                ],
                description="Choose the minotaur's variant.",
            ),
        ),
    )


def _strike_path(weapon):
    return f"{OA}[?(@.attack.weapon=={weapon!r})].attack"


def _damage(formula, damage_type):
    return {
        "type": "stat_block_section",
        "subtype": "attack_damage",
        "formula": formula,
        "damage_type": damage_type,
    }


def _sanctified(name):
    effects = [trait(name)] + [trait(name, f"{_strike_path(w)}.traits") for w in ("jaws", "claw")]
    return choice(name.capitalize(), *effects)


def _diet(name, energy):
    piercing = f"{_strike_path('jaws')}.damage[?(@.damage_type=='piercing')].damage_type"
    return choice(name, replace(piercing, energy))


# pnrr: options that are only a template, or a template and a few numbers.
TABLE.update(
    {
        4026: [
            _option(
                "ravages-of-revenge",
                "Ravages Of Revenge",
                change(
                    "give it weakness 10 to bludgeoning damage",
                    add_item(
                        WEAK,
                        {
                            "type": "stat_block_section",
                            "subtype": "weakness",
                            "name": "bludgeoning",
                            "value": 10,
                        },
                    ),
                    category="weaknesses",
                ),
                templates=[WEAK_REMASTERED],
            )
        ],
        # Two independent variants (PM Q4). On 584, larger sets jaws to 2d6+3, so Elite
        # gives the printed 2d6+5; 2880 prints no damage.
        584: [
            _option(
                "winged-chupacabra",
                "Winged Chupacabra",
                change(
                    "A winged chupacabra has a fly Speed of 50 feet.",
                    speed("fly", 50),
                    category="speed",
                ),
                sidebars=["Winged Chupacabras"],
            ),
            _option(
                "larger-chupacabra",
                "Larger Chupacabra",
                change(
                    "Other chupacabras grow much larger, up to Medium sized",
                    size_up(),
                    category="size",
                ),
                change(
                    "deal 2d6+5 damage with their jaws Strikes",
                    replace(f"{OA}[?(@.attack.weapon=='jaws')].attack.damage", _CHUPACABRA_JAWS),
                    category="damage",
                ),
                templates=[ELITE_LEGACY],
                sidebars=["Winged Chupacabras"],
            ),
        ],
        2880: [
            _option(
                "winged-chupacabra",
                "Winged Chupacabra",
                change(
                    "A winged chupacabra has a fly Speed of 50 feet.",
                    speed("fly", 50),
                    category="speed",
                ),
                sidebars=["Winged Chupacabras"],
            ),
            _option(
                "larger-chupacabra",
                "Larger Chupacabra",
                change(
                    "Other chupacabras grow much larger, up to Medium sized",
                    size_up(),
                    category="size",
                ),
                templates=[ELITE_REMASTERED],
                sidebars=["Winged Chupacabras"],
            ),
        ],
        # Shipboard Spells, the remastered pages (NPC Core): a block per NPC, as printed.
        3604: [
            _option(
                "shipboard-spells",
                "Shipboard Spells",
                change(
                    "The ship captain can gain the following spells in place of Dual Disarm.",
                    remove("Dual Disarm", OA),
                    spells(_SHIPBOARD),
                    category="spells",
                ),
            )
        ],
        3600: [
            _option(
                "shipboard-spells",
                "Shipboard Spells",
                change(
                    "A bosun with magical training can exchange Pike and Strike for the following spells.",
                    remove("Pike and Strike", OA),
                    spells(_SHIPBOARD),
                    category="spells",
                ),
            )
        ],
        954: [
            _option(
                "shipboard-spells",
                "Shipboard Spells",
                change(
                    "The captain can gain all these spells in place of Dual Disarm.",
                    remove("Dual Disarm", OA),
                    spells(_SHIPBOARD, _shipboard_legacy("captain")),
                    category="spells",
                ),
            )
        ],
        953: [
            _option(
                "shipboard-spells",
                "Shipboard Spells",
                change(
                    "The bosun can exchange Pike and Strike to gain the cantrips and 1st-level spells.",
                    remove("Pike and Strike", OA),
                    spells(_SHIPBOARD, _shipboard_legacy("bosun")),
                    category="spells",
                ),
            )
        ],
        # Print's 126 HP and 84/42 thresholds are the finished numbers, with Weak in them
        # (PM 2026-12-28). Weak takes 20 HP at this level and has no threshold target, so
        # the option sets HP 146, only the step before Weak, and the thresholds as printed.
        # A GM who takes off only Weak sees 146 HP.
        2683: [
            _option(
                "out-of-season",
                "Out of Season",
                change(
                    "Both of these use the weak adjustments and have 126 HP with thresholds of 84 and"
                    " 42 HP. (146 HP is only the step before Weak, which takes 20.)",
                    replace(HP, 146),
                    replace(THRESHOLDS, [_threshold(84, 3), _threshold(42, 2)]),
                    category="hit_points",
                ),
                change(
                    "A green regiment loses juice shower and weakness to fire, and a rotten"
                    " regiment's juice shower makes the creature sickened 1 if it fails a DC 25"
                    " Fortitude save instead of the normal effect.",
                    select(
                        "regiment",
                        1,
                        1,
                        [
                            choice(
                                "Green Regiment",
                                remove("Juice Shower", AUTO),
                                remove("fire", WEAK),
                            ),
                            choice(
                                "Rotten Regiment",
                                remove("Juice Shower", AUTO),
                                add_item(AUTO, _ROTTEN_JUICE_SHOWER),
                            ),
                        ],
                    ),
                ),
                templates=[WEAK_REMASTERED],
            )
        ],
        # Draugr captains: "3rd-level creatures with elite adjustments that can cast ...
        # as an innate divine spell three times per day", in the creature's own section.
        # An innate spell is heightened to half the creature's level, rounded up: 2nd.
        642: [
            _option(
                "draugr-captain",
                "Draugr Captain",
                change(
                    "can cast obscuring mist as an innate divine spell three times per day",
                    _innate("Divine", "obscuring mist", 210, 2, 3),
                    category="spells",
                ),
                templates=[ELITE_LEGACY],
                sidebars=["Draugr"],
            )
        ],
        4374: [
            _option(
                "draugr-captain",
                "Draugr Captain",
                change(
                    "can cast mist as an innate divine spell 3 times per day",
                    _innate("Divine", "mist", 1606, 2, 3),
                    category="spells",
                ),
                templates=[ELITE_REMASTERED],
                sidebars=["Draugr"],
            )
        ],
        # One option, the one-handed version (PM 2026-12-27). The deity and its favored
        # weapon are the GM's pick, so that sentence stays in the option's text.
        3613: [
            _option(
                "other-grim-champions",
                "Other Grim Champions",
                change(
                    "If it's a one-handed weapon, reduce the champion's AC by 2, give them a steel"
                    " shield, and replace Axe Swipe with Defensive Advance, a 2-action activity that"
                    " lets the champion Raise their Shield, Stride, and make a melee Strike.",
                    adjust(AC, -2),
                    add_item(GEAR, _STEEL_SHIELD),
                    remove("Axe Swipe", OA),
                    add_item(OA, _DEFENSIVE_ADVANCE),
                ),
            )
        ],
        # The red dragon's fire resistance 5 is the one variant with a number (PM 2026-12-28);
        # the troll's regeneration and the fiend's intelligence stay as text.
        429: [
            _option(
                "red-dragon-blood",
                "Red Dragon Blood",
                change(
                    "fire resistance 5 for an ooze crafted from a red dragon",
                    add_item(
                        RES,
                        {
                            "type": "stat_block_section",
                            "subtype": "resistance",
                            "name": "fire",
                            "value": 5,
                        },
                    ),
                    category="resistances",
                ),
                sidebars=["Variants"],
            )
        ],
        2157: [
            _option(
                "rotbomber-variants",
                "Rotbomber Variants",
                change(
                    "the Church of Urgathoa magically treats the shadow ash discovered by the player"
                    " characters in chapter three to create frostbombers, whose necrotic pustules deal"
                    " cold damage instead of negative damage. Such rotbomber variants can easily be"
                    " made to harm foes with fire, electricity, sonic vibrations, or any other damage"
                    " type the GM deems appropriate.",
                    select(
                        "pustule-damage",
                        1,
                        1,
                        _rotbomber_energies(),
                        description="Choose the damage the necrotic pustules deal instead of negative.",
                    ),
                    category="damage",
                ),
            )
        ],
        # One select of 1 (contract: alternatives are one select); the crimson worm's
        # Elite rides on its choice (choice templates). Its own one-record Data PR.
        2705: [
            _option(
                "brood-variance",
                "Brood Variance",
                change(
                    "For crimson worms, use the elite adjustment and add immunity to fire. For azure"
                    " worms, increase their swim Speed to 40. Gray worms gain negative healing and a"
                    " weakness to positive energy 5. Glacial worms gain immunity to cold.",
                    select(
                        "brood",
                        1,
                        1,
                        _brood_variance(),
                        description="Choose the kind of cave worm.",
                    ),
                ),
                sidebars=["Brood Variance"],
            )
        ],
        # Shape D (PM 2026-12-27/28). The heads print in the page's family copy, kept by
        # stash_family_sources; the base block prints only the claw.
        3257: [
            _option(
                "greater-chimera-heads",
                "Greater Chimera Heads",
                change(
                    "A greater chimera can have any combination of three heads chosen from the"
                    " options below, each granting additional abilities inherent in the original"
                    " creature.",
                    select(
                        "heads",
                        3,
                        3,
                        [_chimera_head(*h) for h in _CHIMERA_HEADS],
                        description="Choose three different heads.",
                    ),
                ),
                # Later than the heads, so its targets exist (shape D).
                change(
                    _EITHER,
                    select(
                        "dragon-type",
                        0,
                        1,
                        [_dragon_type(e) for e in _DRAGON_TYPES],
                        description="The damage type of the dragon head's Draconic Bite and Dragon"
                        " Breath. Ignored without a dragon head.",
                    ),
                    category="damage",
                ),
                sidebars=["Greater Chimera"],
            )
        ],
        # "These gargoyles gain the holy or unholy trait, as do their unarmed Strikes" (PM: both, exactly 1).
        3001: [
            _option(
                "sanctified-roosts",
                "Sanctified Roosts",
                change(
                    "These gargoyles gain the holy or unholy trait, as do their unarmed Strikes.",
                    select(
                        "sanctification",
                        1,
                        1,
                        [_sanctified("holy"), _sanctified("unholy")],
                        description="Choose the trait the roost gives the gargoyle and its unarmed Strikes.",
                    ),
                    category="traits",
                ),
            )
        ],
        # The jaws' piercing becomes the energy; no trait is added (PM 2026-12-28).
        2795: [
            _option(
                "alternate-diets",
                "Alternate Diets",
                change(
                    "A shimmerthief that feeds on life energy deals negative damage with their jaws,"
                    " while one that feeds on thought energy deals mental damage with their jaws.",
                    select(
                        "diet",
                        1,
                        1,
                        [_diet("Life Energy", "negative"), _diet("Thought Energy", "mental")],
                        description="Choose what the shimmerthief feeds on.",
                    ),
                    category="damage",
                ),
            )
        ],
        # "They have Serpentstone Breath, but lack binding stone and Inexorable March" (PM: the
        # rider on fist and rock goes too). The immense bulwark prints no numbers: not offered.
        3213: [
            _option(
                "serpentstone-bulwark",
                "Serpentstone Bulwark",
                change(
                    "Serpentstone bulwarks are snake- or hydra-shaped variants first created by"
                    " serpentfolk artisans. They have Serpentstone Breath, but lack binding stone and"
                    " Inexorable March.",
                    add("Serpentstone Breath", OA),
                    remove("Binding Stone", OA),
                    remove("Inexorable March", OA),
                    replace(f"{_strike_path('fist')}.damage", [_damage("2d10+13", "bludgeoning")]),
                    replace(f"{_strike_path('rock')}.damage", [_damage("2d6+11", "bludgeoning")]),
                ),
                sidebars=["Bulwark Variants"],
            )
        ],
        # "You can remove the arboreal snag's Putrid Sap to give it one of these other abilities
        # instead." Blood Roots is an ability only: its regeneration holds only where corpses
        # are buried (PM 2026-12-28).
        2050: [
            _option(
                "variant-arboreal-snags",
                "Variant Arboreal Snags",
                change(
                    "You can remove the arboreal snag's Putrid Sap to give it one of these other"
                    " abilities instead.",
                    select(
                        "putrid-sap-swap",
                        1,
                        1,
                        [
                            choice(
                                "Blood Roots", remove("Putrid Sap", AUTO), add("Blood Roots", AUTO)
                            ),
                            choice(
                                "Death Blossom",
                                remove("Putrid Sap", AUTO),
                                add("Death Blossom", OA),
                            ),
                        ],
                        description="Choose the ability that replaces Putrid Sap.",
                    ),
                ),
            )
        ],
        # PM 2026-12-28: Master Link goes from both lists; 3056 also loses spirit immunity.
        264: [_soulbound("can’t speak any language")],
        3056: [_soulbound("can't speak any language", remove("spirit", IMM))],
        # "In place of ashen smoke's normal effects": the concealed sentence goes, the cloud and
        # its duration stay; DC 29 is structured, for the creature as printed (PM 2026-12-28).
        2639: [
            _option(
                "the-radiant-host",
                "The Radiant Host",
                change(
                    "In place of ashen smoke's normal effects, any creature in the area must attempt"
                    " a DC 29 Reflex save. On a failure, for 1 minute that creature is dazzled and"
                    " its invisibility is negated.",
                    revised(
                        "Ashen Smoke",
                        AUTO,
                        "All creatures within the cloud are concealed, and all creatures outside it"
                        " are concealed to those inside.",
                        "Any creature in the area must attempt a DC 29 Reflex save. On a failure, for"
                        " 1 minute that creature is dazzled and its invisibility is negated.",
                        saving_throw=[
                            {
                                "type": "stat_block_section",
                                "subtype": "save_dc",
                                "dc": 29,
                                "save_type": "Ref",
                                "text": "DC 29 Reflex",
                            }
                        ],
                    ),
                ),
                sidebars=["The Radiant Host"],
            )
        ],
        # Exactly 1 of 5; Toxic Lair's damage replaces the 2d10 acid, Fiendish Temple's adds;
        # the eaten sentence stays in the text (PM 2026-12-28).
        1368: [
            _option(
                "variant-sponges",
                "Variant Sponges",
                change(
                    "Many types of wizard sponge exist, as an individual colony takes on distinctive"
                    " properties based on what they've consumed in their environment.",
                    select(
                        "environment",
                        1,
                        1,
                        _sponge_variants(),
                        description="Choose where the colony grew.",
                    ),
                ),
            )
        ],
        # Exactly 1: "in blood, chalk, or ink ..., respectively" (PM 2026-12-28).
        1221: [
            _option(
                "variant-living-graffiti",
                "Variant Living Graffiti",
                change(
                    "The following are a few examples of the kinds of abilities living graffiti in"
                    " blood, chalk, or ink might have, respectively.",
                    select(
                        "medium",
                        1,
                        1,
                        _graffiti_media(),
                        description="Choose what the living graffiti is made of.",
                    ),
                ),
            )
        ],
        # Ten options, each with the removals print names (PM 2026-12-27, Q1). Flame Lash's
        # "firelance ranged Strike" is the only Ranged Strike.
        1734: [_melfesh(*m) for m in _MELFESH],
        # One option per alternate, each with a flat select of the ability it replaces (PM Q1).
        1733: [
            _alternate(_KUWORSYS_LEAD, "Careless Block", REACT, _KUWORSYS_BASE),
            _alternate(_KUWORSYS_LEAD, "Rain Blows", OA, _KUWORSYS_BASE),
            _alternate(
                _KUWORSYS_LEAD,
                "Rapid Bombardment",
                AUTO,
                _KUWORSYS_BASE,
                replace(_SLING_RELOAD, "0"),
            ),
            _alternate(_KUWORSYS_LEAD, "Smash and Grab", OA, _KUWORSYS_BASE),
        ],
        1743: [
            _alternate(_ULGREM_LEAD, "Crocodile Tears", IA, _ULGREM_BASE),
            _alternate(_ULGREM_LEAD, "Befouling Odor", AUTO, _ULGREM_BASE),
            _alternate(_ULGREM_LEAD, "Ichor Coating", AUTO, _ULGREM_BASE),
            _alternate(_ULGREM_LEAD, "Crushing Weight", OA, _ULGREM_BASE),
            _alternate(_ULGREM_LEAD, "Fallen Victim", OA, _ULGREM_BASE),
            _alternate(_ULGREM_LEAD, "Ichor Trail", AUTO, _ULGREM_BASE),
        ],
        301: [_variant_minotaurs()],
        3099: [_variant_minotaurs()],
        # Will-o'-Wisp Variants: one option per plain variant section, as print reads.
        414: [
            _option(
                "dune-candle",
                "Dune Candle",
                change(
                    "Dune candles replace the melee Strike, Feed on Fear, and Go Dark abilities with"
                    " the following abilities.",
                    remove("Melee", OA),
                    remove("Feed on Fear", OA),
                    remove("Go Dark", OA),
                    strike("flare"),
                    add("Heat Mirage", OA),
                    add("Light the Living Wick", OA),
                ),
            ),
            _option(
                "groetan-candle",
                "Groetan Candle",
                change(
                    "Groetan candles deal cold damage with their melee Strikes and gain the following"
                    " ability.",
                    replace(
                        f"{_strike_path('shock')}.damage[?(@.damage_type=='electricity')].damage_type",
                        "cold",
                    ),
                    # A Strike that deals cold can't keep Electricity (PM 2026-12-28, as 2157).
                    # The name "shock" and Go Dark's "arc of electricity" stay as printed.
                    remove("Electricity", f"{_strike_path('shock')}.traits"),
                    trait("cold", f"{_strike_path('shock')}.traits"),
                    add("Show the Looming Moon", OA),
                ),
            ),
            _option(
                "will-o-the-deep",
                "Will-o'-the-Deep",
                change(
                    "These creatures gain the Amphibious trait, a swim Speed of 50 feet, and the"
                    " Aquatic Ambush ability.",
                    trait("amphibious"),
                    speed("swim", 50),
                    add_item(OA, _AQUATIC_AMBUSH),
                ),
            ),
            _option(
                "spellvoid",
                "Spellvoid",
                change(
                    "Spellvoids have the following ability instead of Feed on Fear.",
                    remove("Feed on Fear", OA),
                    add("Feed on Magic", OA),
                ),
            ),
        ],
        # "always have elite adjustments": the template is the whole option (Q3).
        670: [_option("irnakurse-mockeries", "Irnakurse Mockeries", templates=[ELITE_LEGACY])],
        # "Diatrymas are 1st-level creatures akin to terror birds with the weak adjustment."
        1334: [_option("diatryma", "Diatryma", templates=[WEAK_LEGACY])],
        # Coven members are elite (PM 2026-12-28); the source is the creature's own section.
        2034: [
            _option(
                "coven-skull-fairy",
                "Coven Skull Fairy",
                templates=[ELITE_LEGACY],
                sidebars=["Skull Fairy"],
            )
        ],
        # The "such as" abilities are examples, so they stay in the text.
        2081: [
            _option(
                "mutant-shimmernewts",
                "Mutant Shimmernewts",
                change(
                    "These shimmernewts gain the mutant trait", trait("mutant"), category="traits"
                ),
                templates=[ELITE_LEGACY],
            )
        ],
    }
)

# Sections that print abilities but offer nothing to pick, with the reason.
NOT_AN_OPTION = {
    1926: "Beer and Ale is lore about what the tanks may hold, not a change to the brewer",
    987: "Prove Peace is an activity for the PCs, who disperse the shard with it;"
    " Unique Siege Shards names no concrete change",
    1730: "Harvest Heartsliver and Craft Disharmonic Instrument are the PCs' path to destroying Kothogaz",
    2358: "Forgive Foe is an action for the PCs, from the House at the Edge of Time",
    2371: "Forgive Foe is an action for the PCs, from the House at the Edge of Time",
}

# Pages whose options wait for a later bead. The parse check only sees
# sections with abilities, so text-only sidebars (Brood Variance) are listed
# here to be remembered, not because the check would catch them.
DEFERRED = {
    **dict.fromkeys(
        [],
        "PFSRD2-Parser-pnrr",
    ),
    **dict.fromkeys([1258, 4504, 2614, 5042, 1616, 652, 5030, 1735], "PFSRD2-Parser-coo2"),
}


def source_names(aonid):
    """The section names the table's options come from."""
    return {name for option in TABLE.get(aonid, []) for name in _sources(option)}


# Colon labels a table source prints as prose, not as an option's ability.
# 1368's labels head the prose its choices carry out, and share their names.
PROSE_LABELS = {
    5064: {"Gentleman's Guise"},
    1368: {"Crypt", "Fey Domain", "Fiendish Temple", "Toxic Lair", "Underwater"},
}


def printed_names(aonid):
    names = set()

    def _walk(effects):
        for e in effects:
            if e[0] in ("add", "puppets"):
                names.add(e[1])
                names.update(e[2] if e[0] == "puppets" else [])
            elif e[0] == "select":
                for _id, name, inner, _templates in e[4]:
                    names.add(name)
                    _walk(inner)

    for option in TABLE.get(aonid, []):
        for c in option["changes"]:
            _walk(c["effects"])
    return names


def find_source(sections, name):
    """A sidebar with this exact name at any depth; only if none, a plain section.

    Exactly one, or the parse fails (monster-lab.md section 1).
    """
    found = {"sidebar": [], "plain": []}
    for s in walk_sections(sections):
        if s.get("name", "").strip() == name:
            found["sidebar" if s.get("subtype") == "sidebar" else "plain"].append(s)
    matches = found["sidebar"] or found["plain"]
    assert len(matches) == 1, f"option source {name!r}: {len(matches)} sections match"
    return matches[0]


def _sources(option):
    return option.get("sidebars", [option["name"]])


# A table source whose blocks print only in the page's copy of the family, which
# monster_family_db_pass drops: {aonid: (source, family heading)}. 3257's heads
# (PM 2026-12-28): the record's plain "Greater Chimera" section is the source.
FAMILY_SOURCES = {3257: ("Greater Chimera", "Greater Chimera Heads")}
FAMILY_BLOCKS = "_family_blocks"


def stash_family_sources(struct):
    """Before the family copy is dropped, keep its blocks on the option's source."""
    spec = FAMILY_SOURCES.get(struct.get("aonid"))
    if not spec:
        return
    source, heading = spec
    found = [s for s in walk_sections(struct["sections"]) if _plain(s.get("name", "")) == heading]
    assert len(found) == 1, f"family heading {heading!r}: {len(found)} sections match"
    # The page's copy splits each block at its Strike's bold: the head's own section is
    # empty, and a "Melee" or "Ranged" section after it holds the block.
    parts = found[0].get("sections", [])
    assert parts and len(parts) % 2 == 0, f"{heading!r}: {[p['name'] for p in parts]}"
    blocks = []
    for head, body in zip(parts[::2], parts[1::2], strict=True):
        assert not head.get("text", "").strip() and not head.get("sections"), head["name"]
        assert body["name"] in ("Melee", "Ranged") and not body.get("sections"), body["name"]
        text = f"<b>{body['name']}</b> {body['text']}"
        blocks.append({"name": _plain(head["name"]), "text": text, "sections": []})
    find_source(struct["sections"], source)[FAMILY_BLOCKS] = blocks


def _plain(name):
    return re.sub(r"<[^>]+>", "", name).strip()


def family_blocks(struct):
    """The blocks stash_family_sources kept, which options_pass drops."""
    return [b for s in walk_sections(struct["sections"]) for b in s.get(FAMILY_BLOCKS, [])]


def _source_tree(struct, name):
    src = find_source(struct["sections"], name)
    return [*walk_sections([src]), *walk_sections(src.get(FAMILY_BLOCKS, []))]


def option_sections(struct):
    """The sections, and their descendants, that the page's printed options come from."""
    found = {}
    for name in source_names(struct.get("aonid")):
        for s in _source_tree(struct, name):
            found[id(s)] = s
    return found


def _pool(struct, option):
    abilities, strikes, spell_lists = {}, {}, {}
    for name in _sources(option):
        for s in _source_tree(struct, name):
            for sp in s.get("spells", []):
                assert sp["name"] not in spell_lists, f"{sp['name']!r} printed twice in {name!r}"
                spell_lists[sp["name"]] = sp
            for a in s.get("abilities", []):
                assert a["name"] not in abilities, f"{a['name']!r} printed twice in {name!r}"
                abilities[a["name"]] = a
            for st in s.get("option_strikes", []):
                weapon = st["attack"]["weapon"]
                assert weapon not in strikes, f"Strike {weapon!r} printed twice in {name!r}"
                strikes[weapon] = st
    return abilities, strikes, spell_lists


def resolve(root, path):
    """The nodes a stat-block-relative path names: $.a.b, [*] and [?(@.x.y=='v')]."""
    assert path.startswith("$"), path
    nodes = [root]
    tokens = re.findall(r"\.\w+|\[\*\]|\[\?\(@\.[\w.]+=='[^']*'\)\]", path[1:])
    assert "".join(tokens) == path[1:], f"unsupported path {path}"
    for token in tokens:
        out = []
        for node in nodes:
            if token.startswith("."):
                if isinstance(node, dict) and token[1:] in node:
                    out.append(node[token[1:]])
            elif token == "[*]":
                out.extend(node if isinstance(node, list) else [])
            else:
                out.extend(_filter(node, token))
        nodes = out
    return nodes


def _filter(node, token):
    keys, value = re.match(r"\[\?\(@\.([\w.]+)=='([^']*)'\)\]", token).groups()
    for item in node if isinstance(node, list) else []:
        v = item
        for k in keys.split("."):
            v = v.get(k) if isinstance(v, dict) else None
        if v == value:
            yield item


def _names(sb, target):
    return [i.get("name") for lst in resolve(sb, target) for i in lst]


_PUPPET_KEYS = {"type", "subtype", "name", "ability_type", "text", "links"}


class _Builder:
    """Turns one option's specs into effects, checking each against the creature."""

    def __init__(self, struct, option):
        # A copy: grow() adds what each change adds, so a later change can target it.
        self.sb = copy.deepcopy(struct["stat_block"])
        self.edition = struct.get("edition")
        self.abilities, self.strikes, self.spell_lists = _pool(struct, option)
        self.removed = set()
        self.claimed = set()
        self.used = set()

    def grow(self, effects):
        """Add a change's items to the copy; every choice of a select, as any may be picked."""
        for e in effects:
            if e["operation"] == "select":
                self.grow([x for o in e["selection"]["options"] for x in o["effects"]])
            elif e["operation"] in ("add_item", "add_items"):
                item = copy.deepcopy(e["item"])
                if e["operation"] == "add_items" and e["target"] == OA:
                    # The engines put an ability into offensive_actions wrapped, as records hold it.
                    item = {
                        "type": "stat_block_section",
                        "subtype": "offensive_action",
                        "name": item["name"],
                        "offensive_action_type": "ability",
                        "ability": item,
                    }
                for lst in resolve(self.sb, e["target"]):
                    lst.append(item)

    def effect(self, spec):
        kind = spec[0]
        if kind == "add":
            _, name, target = spec
            assert name in self.abilities, f"option ability {name!r} not printed"
            item = _structure(copy.deepcopy(self.abilities[name]))
            item["ability_category"] = _CATEGORY[target]
            self._assert_new(name)
            self.used.add(("ability", name))
            return {"operation": "add_items", "target": target, "item": item}
        if kind == "strike":
            _, weapon, target = spec
            assert weapon in self.strikes, f"option Strike {weapon!r} not printed"
            item = copy.deepcopy(self.strikes[weapon])
            weapons = [
                i.get("attack", {}).get("weapon")
                for lst in resolve(self.sb, target)
                for i in lst
                if (i.get("name"), target) not in self.removed
            ]
            assert weapon not in weapons, f"Strike {weapon!r} already on the creature"
            self._claim(("strike", weapon))
            self.used.add(("strike", weapon))
            return {"operation": "add_item", "target": target, "item": item}
        if kind == "spells":
            _, name, target, adapt = spec
            assert name in self.spell_lists, f"option spells {name!r} not printed"
            block = copy.deepcopy(self.spell_lists[name])
            block = adapt(block) if adapt else block
            self._assert_new(name)
            self.used.add(("spells", name))
            item = {
                "type": "stat_block_section",
                "subtype": "offensive_action",
                "name": name,
                "offensive_action_type": "spells",
                "spells": block,
            }
            return {"operation": "add_items", "target": target, "item": item}
        if kind == "remove":
            _, name, target = spec
            assert name in _names(self.sb, target), f"remove_item {name!r}: not in {target}"
            assert (name, target) not in self.removed, f"remove_item {name!r} twice"
            assert ("changed", name, target) not in self.claimed, f"remove_item {name!r}: changed"
            self.removed.add((name, target))
            return {"operation": "remove_item", "target": target, "name": name}
        if kind == "replace":
            _, target, value = spec
            assert resolve(self.sb, target), f"replace target {target} finds nothing"
            self._claim(("replace", target))
            return {"operation": "replace", "target": target, "value": copy.deepcopy(value)}
        if kind == "add_item":
            _, target, item = spec
            # The engines create a missing list; the path up to it must exist.
            parent = target.rsplit(".", 1)[0]
            assert resolve(self.sb, parent), f"add_item target {target}: {parent} finds nothing"
            name = item.get("name")
            present = name in _names(self.sb, target) and (name, target) not in self.removed
            assert not present, f"add_item {name!r} is already in {target}"
            self._claim(("item", target, name))
            return {"operation": "add_item", "target": target, "item": copy.deepcopy(item)}
        if kind == "adjustment":
            _, target, delta = spec
            assert resolve(self.sb, target), f"adjustment target {target} finds nothing"
            self._claim(("replace", target))
            return {"operation": "adjustment", "target": target, "value": delta}
        if kind == "size_increment":
            _, target, steps = spec
            assert resolve(self.sb, target), f"size_increment target {target} finds nothing"
            self._claim(("replace", target))
            return {"operation": "size_increment", "target": target, "value": steps}
        if kind == "trait":
            _, name, target = spec
            item = _db_trait(name, self.edition)
            return self.effect(("add_item", target, item))
        if kind == "reword":
            _, name, target, old, new = spec
            assert (name, target) not in self.removed, f"reword {name!r}: removed"
            self._claim(("changed", name, target))
            # The same path as an explicit replace, so the two can't both write it.
            found = [i for i in resolve(self.sb, target)[0] if i.get("name") == name]
            assert len(found) == 1, f"reword {name!r}: {len(found)} in {target}"
            # An offensive action's ability keeps its text inside (records and engines alike).
            holder, field = (
                (found[0]["ability"], ".ability.text")
                if "ability" in found[0]
                else (found[0], ".text")
            )
            path = f"{target}[?(@.name=={name!r})]{field}"
            self._claim(("replace", path))
            assert holder["text"].count(old) == 1, f"reword {name!r}: {old!r} not printed once"
            # The path the engines will follow must find this text (PM 2026-12-28): a wrong
            # field once made a reword that changed nothing in all three builds.
            hits = resolve(self.sb, path)
            assert hits == [
                holder["text"]
            ], f"reword {name!r}: {path} finds {len(hits)}, not its text"
            return {
                "operation": "replace",
                "target": path,
                "value": holder["text"].replace(old, new),
            }
        if kind == "revised":
            _, name, target, old, new, fields = spec
            assert (name, target) not in self.removed, f"revised {name!r}: removed"
            found = [i for i in resolve(self.sb, target)[0] if i.get("name") == name]
            assert len(found) == 1, f"revised {name!r}: {len(found)} in {target}"
            item = copy.deepcopy(found[0])
            assert item["text"].count(old) == 1, f"revised {name!r}: {old!r} not printed once"
            item["text"] = item["text"].replace(old, new)
            item.update(copy.deepcopy(fields))
            path = f"{target}[?(@.name=={name!r})]"
            self._claim(("changed", name, target))
            self._claim(("replace", path))
            self._claim(("replace", f"{path}.text"))
            return {"operation": "replace", "target": path, "value": item}
        if kind == "puppets":
            return self._puppets(*spec[1:])
        if kind == "select":
            return self._select(*spec[1:])
        raise AssertionError(f"unknown option effect {spec!r}")

    def _assert_new(self, name):
        for lst in _CATEGORY:
            present = name in _names(self.sb, lst) and (name, lst) not in self.removed
            assert not present, f"{name!r} is already in {lst}"
        self._claim(("ability", name))

    def _claim(self, key):
        assert key not in self.claimed, f"option changes {key[1:]} twice"
        self.claimed.add(key)

    def _select(self, id_, min_, max_, choices, description=None):
        assert 0 <= min_ <= max_ <= len(choices), f"select {id_!r}: {min_}-{max_} of {len(choices)}"
        options, claims = [], []
        removed, claimed = self.removed, self.claimed
        for cid, name, effects, templates in choices:
            assert effects or templates, f"select {id_!r}: choice {name!r} changes nothing"
            # No select inside a choice (PM 2026-12-28, pnrr): print's swaps are flat selects.
            assert all(
                e[0] != "select" for e in effects
            ), f"select {id_!r}: {name!r} nests a select"
            # A choice named for a printed ability may carry it out as a rewrite (815's Dulled Blades).
            if name in self.abilities and any(e[0] == "replace" for e in effects):
                self.used.add(("ability", name))
            self.removed, self.claimed = set(removed), set(claimed)
            built = {"id": cid, "name": name, "effects": [self.effect(e) for e in effects]}
            if templates:
                built["templates"] = copy.deepcopy(templates)
            options.append(built)
            gone = {("changed",) + k for k in self.removed - removed}
            claims.append((self.claimed - claimed) | gone)
        # An unpicked choice's removal must not free a name, so only the claims carry on.
        self.removed = removed
        both = [k for i, a in enumerate(claims) for k in a if any(k in b for b in claims[i + 1 :])]
        assert max_ < 2 or not both, f"select {id_!r}: two choices claim {both}"
        self.claimed = claimed.union(*claims)
        selection = {"type": "select", "id": id_, "min": min_, "max": max_, "options": options}
        if description:
            selection["description"] = description
        targets = [e["target"] for o in options for e in o["effects"]]
        assert targets, f"select {id_!r}: no choice has an effect to target"
        return {"operation": "select", "target": targets[0], "selection": selection}

    def _puppets(self, name, puppets):
        """3577: Manipulate Puppets with the alternate set in place of the base three.

        The base text's intro is kept, and each alternate puppet becomes a
        bullet as the base ones are, with the +15 sentence each base bullet
        carries. The base's damage list describes the base puppets, so it is
        rebuilt from the new text.
        """
        base = [i for i in self.sb["offense"]["offensive_actions"] if i.get("name") == name]
        assert len(base) == 1, f"{name!r}: {len(base)} on the creature"
        ability = base[0]["ability"]
        # Links are rebuilt from the new puppets, which only holds if the base has none.
        assert not ability.get("links"), f"{name!r}: base links would be dropped"
        intro, *old = ability["text"].split("\n* ")
        # Every line after the intro is a base puppet, and the new set replaces them one for one.
        assert len(old) == len(puppets) and not any("\n" in b for b in old), ability["text"]
        intro = intro.rstrip()
        bullets, links = [], []
        for p in puppets:
            assert p in self.abilities, f"puppet {p!r} not printed"
            printed = self.abilities[p]
            assert set(printed) <= _PUPPET_KEYS, f"puppet {p!r} fields would be dropped: {printed}"
            self.used.add(("ability", p))
            bullets.append(f"* **{p}** {printed['text']} It Strikes with a +15 attack modifier.")
            links.extend(l for l in printed.get("links", []) if l not in links)
        item = {k: copy.deepcopy(v) for k, v in ability.items() if k not in ("damage", "text")}
        item["text"] = "\n".join([intro] + bullets)
        assert _structure(item, every_die=True).get("damage") or not ability.get(
            "damage"
        ), f"{name!r}: no damage in the new puppets"
        if links:
            item["links"] = links
        item["ability_category"] = "offensive"
        self._assert_new(name)
        return {"operation": "add_items", "target": OA, "item": item}


# Abilities whose dice are not damage they deal (PM 2026-12-28), so Elite and Weak must
# not move them. Abilities whose dice are extra damage (Draconic Bite, Sneak Attack, Mighty
# Swing) keep them, as base records do.
_DICE_NOT_DEALT = {
    # 1221: "its splatter Strike deals 2d6+4 damage", the Strike's full damage, which the
    # option sets on the Strike itself.
    "Inky Substance",
    # 533/3093 glitch: "if it Strides more than once per round, it takes 1d10 damage",
    # damage the creature takes.
    "Misaligned Gears",
    # 414 spellvoid: "The spellvoid regains 2d8 Hit Points", healing, not damage.
    "Feed on Magic",
}


def _structure(item, every_die=False):
    """An option's ability gets its saves and damage as the base abilities have them.

    The regex extractor, no model call; every die in the text must land in damage,
    or the parse fails and the page is decided by hand.
    """
    uma = item["name"].lower()
    if uma in UMA_GRAMMARS and item.get("link", {}).get("game-obj") == "MonsterAbilities":
        # A universal ability's short form ("Large, 3d10+8 bludgeoning, Rupture 24"): its
        # grammar owns the fields, as for the base abilities (uma_usage_pass).
        parse_usage(item, uma)
        return item
    # A Trigger/Effect or Requirements/Effect block prints its numbers in effect, and the
    # base records read them there too.
    text = " ".join(t for t in (item.get("text"), item.get("effect")) if t)
    if "area" not in item:
        area = extract_area_regex(item["name"], text)
        if area:
            item["area"] = area
    # The engines' Elite and Weak give a limited-use ability 4 damage, not 2, by its
    # frequency. The base's comes from the model; a recharge has one wording, read here
    # in the base's own form ("1d4 rounds").
    recharge = re.search(r"can[’']t use [^.]+? again for (\d+d\d+ rounds?)", text)
    if "frequency" not in item and recharge:
        item["frequency"] = recharge.group(1)
    assert recharge or not re.search(
        r"can[’']t use .{0,60}\bagain\b", text
    ), f"{item['name']!r}: a recharge this doesn't read: {text!r}"
    if "saving_throw" not in item:
        saves = extract_save_dc(text)
        if saves:
            item["saving_throw"] = saves
    if item["name"] in _DICE_NOT_DEALT:
        # Its saves and area stand; only its dice are not its damage.
        item.pop("damage", None)
    elif "damage" not in item:
        damage = extract_damage(text)
        # Dice of time ("again for 1d4 rounds") are not damage.
        dice = sorted(
            re.findall(r"\d+d\d+(?:[+-]\d+)?(?! (?:rounds?|minutes?|hours?|days?)\b)", text)
        )
        got = sorted(d["formula"] for d in damage)
        # The extractor keeps one of each die and type, as for the base records ("1d4
        # persistent fire ... increases the persistent fire damage by 1d4"): every distinct
        # die must land. The puppets each print their own damage, so every die must.
        landed = dice == got if every_die else set(dice) == set(got)
        assert landed, f"{item.get('name')!r}: dice {dice}, damage {got}"
        if damage:
            item["damage"] = damage
    return item


def _lead_in(struct, option):
    texts = []
    for name in _sources(option):
        text = find_source(struct["sections"], name).get("text", "")
        # The lead-in ends at the first ability, a line that starts in bold.
        texts.append(re.split(r"(?m)^\s*\*\*", text, maxsplit=1)[0].strip())
    text = "\n\n".join(t for t in texts if t)
    assert text, f"option {option['id']!r} has no lead-in"
    return text


def build_options(struct, table):
    options, printed, used = [], set(), set()
    for spec in table:
        # `changes: []` only with templates, and always written (PM 2026-12-28, pnrr).
        assert spec["changes"] or spec.get("templates"), f"option {spec['id']!r} changes nothing"
        builder = _Builder(struct, spec)
        option = {
            "type": "stat_block_section",
            "subtype": "creature_option",
            "id": spec["id"],
            "name": spec["name"],
            "text": _lead_in(struct, spec),
        }
        if "sidebars" in spec:
            option["sidebars"] = list(spec["sidebars"])
        if "templates" in spec:
            option["templates"] = copy.deepcopy(spec["templates"])
        option["changes"] = []
        for c in spec["changes"]:
            effects = [builder.effect(e) for e in c["effects"]]
            builder.grow(effects)
            option["changes"].append(
                {
                    "type": "stat_block_section",
                    "subtype": "change",
                    "change_category": c["category"],
                    "text": c["text"],
                    "effects": effects,
                }
            )
        options.append(option)
        printed |= {("ability", n) for n in builder.abilities}
        printed |= {("strike", w) for w in builder.strikes}
        printed |= {("spells", n) for n in builder.spell_lists}
        used |= builder.used
    assert printed <= used, f"printed, but no option uses: {sorted(printed - used)}"
    _assert_ids(options)
    _assert_options_combine(options)
    return options


def _assert_options_combine(options):
    """A GM can take two options on one creature, in either order (521-Architect, 4xjv).

    Only the first copy of an ability with one name is added, so two options
    that add it must print the same text. Two options that change the same
    number (or apply the same template) would count it twice.
    """
    seen = {}

    # A key two options may share only with the same value; a change's value is its option.
    def _claim(key, oid, value, problem):
        first = seen.setdefault(key, (oid, value))
        assert first[1] == value, f"options {first[0]!r} and {oid!r} {problem}"

    for o in options:
        oid = o["id"]
        effects = list(_effects(o["changes"]))
        for e in effects:
            if e["operation"] == "add_items":
                name = e["item"]["name"]
                _claim(("text", name), oid, e["item"].get("text"), f"print {name!r} differently")
        changed = {e["target"] for e in effects if e["operation"] == "replace"}
        changed |= {
            (e["target"], e["item"].get("name"), e["item"].get("attack", {}).get("weapon"))
            for e in effects
            if e["operation"] == "add_item"
        }
        for target in changed:
            _claim(("change", target), oid, oid, f"both change {target}")
        templates = {(t["game-obj"], t["aonid"]): t["name"] for t in o.get("templates", [])}
        for e in effects:
            for c in e.get("selection", {}).get("options", []):
                templates.update(
                    {(t["game-obj"], t["aonid"]): t["name"] for t in c.get("templates", [])}
                )
        for (obj, aonid), name in templates.items():
            _claim(("template", obj, aonid), oid, oid, f"both apply {name}")


def _assert_ids(options):
    def _unique(ids, where):
        assert all(SLUG.match(i) for i in ids), f"{where}: bad id in {ids}"
        assert len(set(ids)) == len(ids), f"{where}: repeated id in {ids}"

    _unique([o["id"] for o in options], "options")
    for o in options:
        selections = [
            e["selection"] for c in o["changes"] for e in c["effects"] if e["operation"] == "select"
        ]
        _unique([s["id"] for s in selections], o["id"])
        for s in selections:
            _unique([c["id"] for c in s["options"]], f"{o['id']}/{s['id']}")


def options_pass(struct):
    """Add the table's options, or fail on a page that prints undecided ones."""
    aonid = struct.get("aonid")
    table = TABLE.get(aonid) if struct.get("game-obj") in ("Monsters", "NPCs") else None
    sources = option_sections(struct) if table else {}
    if table:
        struct["options"] = build_options(struct, table)
    undecided = [
        s["name"]
        for s in walk_sections(struct["sections"])
        if s.get("abilities") and id(s) not in sources
    ]
    decided = aonid in NOT_AN_OPTION or aonid in DEFERRED
    assert decided or not undecided, (
        f"{struct['name']} ({aonid}): {undecided} print abilities, but creature_options.TABLE"
        " doesn't decide them: add options, NOT_AN_OPTION or DEFERRED"
    )
    for s in walk_sections(struct["sections"]):
        s.pop("option_strikes", None)
        s.pop(FAMILY_BLOCKS, None)
