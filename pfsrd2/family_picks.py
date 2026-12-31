"""The printed lists of abilities that a family's members may be given.

"Most skeletons have one of these abilities" is a pick for the reader, and each
option does what print says: it adds the ability, and it changes the statistics
the ability's text changes. Nothing is picked by default.

Saved picks are stored by position. A new option goes at the end of its list,
and a new pick after its family's others.
"""

import copy

from pfsrd2.ability_dcs import level_dc_text, save_fills
from pfsrd2.ability_placement import CATEGORY_TARGETS, ability_target
from pfsrd2.enrichment.change_extractor import name_filter, trait_add_effects, trait_item
from pfsrd2.enrichment.level_scaling import MAX_LEVEL, level_conditional, scale_added
from pfsrd2.family_additions import ADDED_NOT_OFFERED, ADDED_PICKS
from pfsrd2.family_casters import CASTER_NOT_OFFERED, CASTER_PICKS
from pfsrd2.family_effects import (
    LEVEL,
    OFFENSE,
    SPEEDS,
    Pick,
    add_ability,
    add_item,
    add_spells,
    adjust,
    bare_ability,
    by_level,
    damage,
    fill,
    loses,
    protection,
    replace,
    select_change,
    speed,
    strike_damage,
    universal_ability,
)
from pfsrd2.family_mutant import MUTANT_NOT_OFFERED, MUTANT_PICKS
from pfsrd2.family_queens import QUEEN_NOT_OFFERED, QUEEN_PICKS
from pfsrd2.family_replacements import REPLACEMENT_PICKS
from pfsrd2.family_spells import SPELL_NOT_OFFERED, SPELL_PICKS
from pfsrd2.family_undead import UNDEAD_EFFECTS, UNDEAD_NOT_OFFERED, UNDEAD_PICKS
from universal.creatures import universal_handle_range
from universal.universal import build_object, walk_sections

_LANGUAGES = "$.statistics.languages"
_SIZES = ("Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan")

# The unarmed Strikes of the skeletons, whose stat blocks do not give them the
# unarmed trait. test_family_picks fails for a skeleton's Strike missing here.
UNARMED = ("claw", "fangs", "foot", "hoof", "horns", "jaws", "mandible", "tail", "talon")

# Sections whose abilities are printed as "**Backfire:** The clockwork ..."
NAMES_WITH_COLONS = {"Malfunction!", "Variant Bore Worms"}


_MOST_SKELETONS = "you might want to increase its level and adjust its statistics"
_STATISTICS = (
    "An option that changes statistics changes them here, and adds the ability's printed text."
)
_SKELETON_NOTES = (
    "Most skeletons have one of these abilities; if you give a skeleton more, you might want to "
    f"increase its level and adjust its statistics. {_STATISTICS} "
    "Bloody gives no fast healing number below level 1, because print sets it to the skeleton's "
    "level. Print gives no distance for the Aquatic Ambush of Aquatic Bones. The extra damage of "
    "Blaze and Skeleton of Roses goes on Strikes, so a skeleton without Strikes does not get it."
)
_SKELETON = (
    "Bloody",
    "Collapse",
    "Explosive Death",
    "Screaming Skull",
    "Blaze",
    "Bone Missile",
    "Bone Powder",
    "Skeleton of Roses",
    "Aquatic Bones",
    "Bone Storm",
    "Crumbling Bones",
    "Frozen",
    "Grave Eruption",
    "Lacquered",
    "Nimble",
    "Rotten",
)
_MOST_ZOMBIES = "Most zombies have one of these abilities"
_ZOMBIE_NOTES = (
    "Most zombies have one of these abilities; if you give a zombie more, you might want to "
    f"increase its level and adjust its statistics. {_STATISTICS}"
)
# Unkillable raises the level that the others read, so it comes first
_ZOMBIE = (
    "Unkillable",
    "Disgusting Pustules",
    "Feast",
    "Plague-Ridden",
    "Rotting Aura",
    "Ankle Biter",
    "Persistent Limbs",
    "Unholy Speed",
)
_PUTRID_STENCH = (
    ("Putrid Stench (moderate DC)", "Putrid Stench", "moderate"),
    ("Putrid Stench (high DC)", "Putrid Stench", "high"),
)
_VARIETY = "Beheaded can manifest with a variety of abilities, such as those presented below."
_BEHEADED = ("Giant", "Bleeding", "Entangling", "Fiendish")
_BEHEADED_NOTES = (
    f"{_STATISTICS} A Giant beheaded also has one or more of the other abilities: choose them "
    "too. Print gives no DC for Bleeding or Fiendish."
)
_MALFUNCTION = "You might want to introduce one of the malfunctions listed"
_MALFUNCTIONS = Pick(
    _MALFUNCTION,
    ("Backfire", "Damaged Propulsion", "Loose Screws"),
    "For a clockwork that is in disrepair or gets damaged heavily in battle.",
    most=1,
)


def _has(path, name):
    return f"{path}{name_filter(name)} != null"


# Family aonid -> its picks. Each option is an ability on the family's page.
_PICKS = {
    # Bestiary p. 298, Bestiary 3 p. 236, Book of the Dead p. 146
    92: (
        Pick(
            _MOST_SKELETONS,
            _SKELETON,
            f"{_SKELETON_NOTES} Explosive Death uses the moderate spell DC, from its reprint in "
            "Monster Core: the Bestiary gives none.",
        ),
    ),
    # Monster Core p. 312, Monster Core 2 p. 288
    472: (Pick(_MOST_SKELETONS, _SKELETON, _SKELETON_NOTES),),
    # Bestiary p. 340, Bestiary 3 p. 302, Book of the Dead p. 170
    103: (
        Pick(
            _MOST_ZOMBIES,
            (*_ZOMBIE, "Infested", "Spitting Zombie", "Tearing Grapple"),
            f"{_ZOMBIE_NOTES} The Bestiary names no DC: Disgusting Pustules uses the moderate "
            "spell DC and Plague-Ridden the high one, from their reprint in Monster Core. "
            "Spitting Zombie adds a ranged Strike with the highest attack bonus among the "
            "zombie's Strikes, so a zombie without Strikes gets only the text.",
        ),
        Pick(
            _MOST_ZOMBIES,
            _PUTRID_STENCH,
            "Putrid Stench, with one of two DCs. Bestiary 3 gives none: its reprint in Monster "
            "Core 2 says a moderate or high DC for the zombie's level.",
            most=1,
        ),
    ),
    # Monster Core p. 356, Monster Core 2 p. 358
    487: (
        Pick(_MOST_ZOMBIES, _ZOMBIE, _ZOMBIE_NOTES),
        Pick(
            _MOST_ZOMBIES,
            _PUTRID_STENCH,
            "Putrid Stench, with a moderate or high DC for the zombie's level.",
            most=1,
        ),
    ),
    # Pathfinder #177 p. 84. AoN repeats the zombie page's nine abilities; print names three
    303: (
        Pick(
            "Tar zombies typically have the feast, persistent limbs, or unkillable zombie abilities",
            ("Unkillable", "Feast", "Persistent Limbs"),
            f"Tar zombies typically have one of these zombie abilities. {_STATISTICS}",
        ),
    ),
    # Bestiary 3 p. 30, Book of the Dead p. 74
    220: (
        Pick(
            _VARIETY,
            (*_BEHEADED, "Lifesense", "Whispering", "Furious Headbutt"),
            _BEHEADED_NOTES,
        ),
    ),
    # Monster Core 2 p. 56
    574: (Pick(_VARIETY, _BEHEADED, _BEHEADED_NOTES),),
    # Pathfinder #152 p. 82
    119: (
        Pick(
            "Most visitants have one of these abilities, but more powerful visitants might have more",
            ("Noxious Breath", "Roar", "Vengeful Presence", "Wrestle", "Visitant Spells"),
            "Most visitants have one of these abilities. More powerful visitants might have more, "
            "and then you might consider increasing the visitant's level and statistics. If you "
            "give a visitant the spells, consider removing one of its other special abilities. "
            "Print gives no DC for any of these, and no spell attack.",
        ),
    ),
    # Pathfinder #182 p. 86
    318: (
        Pick(
            "Virulaks usually have one of the following additional abilities",
            (
                "Envenomed Weapons",
                "Fetid Breath",
                "Intensify Toxin",
                "Lingering Ichor",
                "Venomous Gaze",
            ),
            "Virulaks usually have one of these abilities. You can give a virulak multiple "
            "abilities, but you should increase the virulak's level if you do.",
        ),
    ),
    # Pathfinder #183 p. 73
    89: (
        Pick(
            "some variant shadows have the following alternate rules",
            ("Shadow Hop", "Shadow Touch"),
            "A darting shadow has Shadow Hop. A shadow thief has Shadow Touch, and can't use "
            "Slink in Shadows or Steal Shadow while using it. Neither changes the shadow's level.",
        ),
        # A condition cannot read a creature's name. The greater shadow is the one with spells.
        Pick(
            "Only greater shadows can become possessing shadows",
            ("Inhabit",),
            "Only a greater shadow can become a possessing shadow. It can't use Slink in Shadows "
            "or Steal Shadow while using Inhabit. This doesn't change the shadow's level.",
            conditional=f"{_has(OFFENSE, 'Slink in Shadows')} && "
            f"{_has(OFFENSE, 'Divine Innate Spells')}",
        ),
    ),
    # Bestiary 3 p. 48, Monster Core 2 p. 70
    223: (_MALFUNCTIONS,),
    575: (_MALFUNCTIONS,),
    # NPC Core p. 182
    421: (
        Pick(
            "You can add the following ability to any gnome stat block",
            ("Unflappable",),
            "For a bleachling, a gnome who survived the Bleaching.",
        ),
    ),
    # Rage of Elements p. 181. The three it names are the Cold ones; Ledalusca, no
    # member of this family, is the one other Cold and Water creature
    45: (
        Pick(
            "Add the following optional reaction to the",
            ("Vent Steam",),
            "An optional reaction for the icicle snake, blizzardborn and icewyrm of Bestiary 2.",
            conditional=f"{_has('$.creature_type.traits', 'Cold')} && "
            f"{_has('$.creature_type.traits', 'Water')} && "
            f"{OFFENSE}{name_filter('Freeze Shell')} == null",
        ),
    ),
    **UNDEAD_PICKS,
    **REPLACEMENT_PICKS,
    **SPELL_PICKS,
    **ADDED_PICKS,
    **CASTER_PICKS,
    **QUEEN_PICKS,
    **MUTANT_PICKS,
}

# (family, ability) -> the column of the spell DC table that the ability's later reprint names
_REPRINTED_DCS = {
    (92, "Explosive Death"): "moderate",
    (103, "Disgusting Pustules"): "moderate",
    (103, "Plague-Ridden"): "high",
}
# "Feast allows the tar zombie to feast on the tar ooze that created it, even if the tar ooze
# isn't helpless, and a tar zombie's persistent limb is attached to its body by a long strand
# of tar."
_TAR = {
    "Feast": "The tar zombie can feast on the tar ooze that created it, even if the tar ooze "
    "isn't helpless.",
    "Persistent Limbs": "The persistent limb is attached to the tar zombie's body by a long "
    "strand of tar.",
}


def family_picks_pass(struct):
    """Add the family's picks after its other changes."""
    picks = _PICKS.get(struct["aonid"], ())
    if not picks:
        return
    sections = list(walk_sections(struct["sections"]))
    abilities = _abilities(struct, sections)
    changes = struct["monster_family"].setdefault("changes", [])
    # A list that became the family's changes is no longer in its section
    texts = [s.get("text", "") for s in (*sections, *changes)]
    for pick in picks:
        assert any(pick.text in t for t in texts), f"{struct['name']}: no longer says {pick.text!r}"
        options = [
            pick.option(struct, offered) if pick.option else _option(struct, abilities, offered)
            for offered in pick.offered
        ]
        change = select_change(
            pick.text,
            options,
            pick.notes,
            target=CATEGORY_TARGETS["automatic"],
            bounds=(0, pick.most or len(options)),
        )
        if pick.conditional:
            change["effects"][0]["conditional"] = pick.conditional
        if pick.same_count:
            change["effects"][0]["selection"]["same_count"] = pick.same_count
        changes.append(change)


def _abilities(struct, sections):
    """{name: ability}, or spell blocks. The page's every ability must be offered or _NOT_OFFERED."""
    beside = _NOT_OFFERED.get(struct["aonid"], set())
    found = [a for s in sections for a in s.get("abilities", []) if a["name"] not in beside]
    names = [a["name"] for a in found]
    assert len(set(names)) == len(names), f"{struct['name']}: one name twice in {names}"
    offered = {
        o[1] if isinstance(o, tuple) else o
        for pick in _PICKS[struct["aonid"]]
        for o in pick.offered
    }
    unknown = set(names) - offered
    assert not unknown, f"{struct['name']}: abilities no pick offers: {sorted(unknown)}"
    spells = {s["name"]: s["spells"] for s in sections if "spells" in s}
    return {a["name"]: a for a in found} | spells


# What the page has beside its options: every clockwork winds up, and the tar
# zombie's page repeats the zombie's
_NOT_OFFERED = {
    223: {"Wind-Up"},
    575: {"Wind-Up", "Enter Standby"},
    303: {
        "Disgusting Pustules",
        "Plague-Ridden",
        "Rotting Aura",
        "Ankle Biter",
        "Putrid Stench",
        "Unholy Speed",
    },
    **UNDEAD_NOT_OFFERED,
    **SPELL_NOT_OFFERED,
    **ADDED_NOT_OFFERED,
    **CASTER_NOT_OFFERED,
    **QUEEN_NOT_OFFERED,
    **MUTANT_NOT_OFFERED,
}


# Their _STATISTIC_EFFECTS add the damage, by level or to the Strikes
_DAMAGE_APART = {"Bone Storm", "Spitting Zombie", "Betrayed Revivification"}


def _option(struct, abilities, offered):
    aonid = struct["aonid"]
    label, name, column = (
        offered
        if isinstance(offered, tuple)
        else (offered, offered, _REPRINTED_DCS.get((aonid, offered)))
    )
    assert name in abilities, f"{struct['name']}: has no {name}"
    if name == "Visitant Spells":
        return {"name": label, "effects": [add_spells(block) for block in abilities[name]]}
    if name == "Lifesense":
        return {"name": label, "effects": [_lifesense(abilities[name])]}
    ability = copy.deepcopy(abilities[name])
    if aonid == 303 and name in _TAR:
        ability["text"] = f"{ability['text']} {_TAR[name]}"
    if name in _DAMAGE_APART:
        ability.pop("damage", None)
    target = ability_target(ability)
    fills = save_fills(ability, target, column)
    effects = [add_ability(ability, target), *fills]
    if target == CATEGORY_TARGETS["communication"]:
        # A creature without languages lacks what holds the list, and the engine does not make it
        languages = {"type": "stat_block_section", "subtype": "languages"}
        effects.insert(0, fill(_LANGUAGES, languages))
    scale_added(effects, 0)
    if name in _STATISTIC_EFFECTS:
        changed = _STATISTIC_EFFECTS[name](struct["edition"])
        # The level first: every other effect reads it
        first = [e for e in changed if e["target"] == LEVEL]
        effects = first + effects + [e for e in changed if e["target"] != LEVEL]
    return {"name": label, "effects": effects}


def _action(name):
    return build_object("stat_block_section", "action_type", name)


def _bloody(edition):
    healing = universal_ability("fast healing", "automatic", edition)
    target = CATEGORY_TARGETS["hp_automatic"]
    return [
        add_item(target, healing, value_from=LEVEL, conditional=level_conditional(1, MAX_LEVEL))
    ]


def _blaze(_edition):
    return [
        protection("immunity", "fire"),
        protection("weakness", "cold", 5),
        loses("resistances", "cold"),
        *strike_damage("[*]", "fire", lambda level: max(1, level // 2), persistent=True),
    ]


def _skeleton_of_roses(_edition):
    return [
        effect
        for weapon in UNARMED
        for effect in strike_damage(
            name_filter(weapon, "attack.weapon"), "piercing", lambda level: max(1, level // 3)
        )
    ]


def _aquatic_bones(edition):
    ambush = universal_ability(
        "Aquatic Ambush", "offensive", edition, action_type=_action("One Action")
    )
    return [
        speed("swim", "swim 20 feet", 20),
        *trait_add_effects("Aquatic"),
        add_ability(ambush, OFFENSE),
    ]


def _bone_storm(_edition):
    """1d6 for every 2 levels, but "a level 1 or lower skeleton ... doesn't deal damage"."""
    target = f"{OFFENSE}{name_filter('Bone Storm')}.ability.damage"
    return list(
        by_level(
            lambda formula: add_item(target, damage(formula, "slashing")),
            lambda level: f"{level // 2}d6" if level >= 2 else None,
        )
    )


def _frozen(_edition):
    return [
        protection("immunity", "cold"),
        protection("weakness", "fire", 5),
        loses("resistances", "fire"),
    ]


def _lacquered(_edition):
    against = build_object(
        "stat_block_section",
        "modifier",
        "+2 status bonus vs. effects that age or erode the target",
    )
    return [protection("resistance", "acid", 5), add_item("$.defense.saves.modifiers", against)]


def _nimble(_edition):
    """The rogue's feat, worded as creatures print it (Core Rulebook p. 183, Player Core p. 169)."""
    dodge = bare_ability(
        "Nimble Dodge",
        "reactive",
        action_type=_action("Reaction"),
        trigger="A creature targets the skeleton with an attack and the skeleton can see the "
        "attacker.",
        requirement="The skeleton is not encumbered.",
        effect="The skeleton gains a +2 circumstance bonus to AC against the triggering attack.",
    )
    return [
        adjust(f"{SPEEDS}{name_filter('walk', 'movement_type')}.value", 10),
        speed("climb", "climb 20 feet", 20),
        add_ability(dodge, CATEGORY_TARGETS["reactive"]),
    ]


def _rotten(_edition):
    return [loses("resistances", "piercing", "slashing")]


def _unkillable(_edition):
    weakness = by_level(
        lambda v: protection("weakness", "critical hits", v), lambda level: max(6, 2 * level)
    )
    resistance = {**protection("resistance", "all damage"), "value_from": LEVEL, "minimum": 3}
    # Putrid Stench is a pick of its own, so it may have been added before the level changed
    stench = f"{CATEGORY_TARGETS['automatic']}{name_filter('Putrid Stench')}.saving_throw"
    dcs = [
        {
            "target": f"{stench}{name_filter(level_dc_text(column), 'text')}.dc",
            "operation": "replace",
            "value_from": f"{LEVEL} | {column}_spell_dc_for_level",
        }
        for _, _, column in _PUTRID_STENCH
    ]
    return [adjust(LEVEL, 1), loses("weaknesses", "slashing"), resistance, *weakness, *dcs]


def _unholy_speed(_edition):
    return [adjust(f"{SPEEDS}[*].value", 10)]


def _spitting_zombie(_edition):
    """The spit as a Strike: the highest attack bonus, and dice by level."""
    strike = {
        "attack_type": "ranged",
        "weapon": "spit",
        "action_type": _action("One Action"),
        "bonus": {"type": "stat_block_section", "subtype": "attack_bonus", "bonuses": [0, -5, -10]},
        "traits": [{**trait_item("Range"), "value": "30 feet"}],
        "damage": [],
    }
    action = build_object(
        "stat_block_section",
        "offensive_action",
        "Ranged",
        {
            "offensive_action_type": "attack",
            "attack": build_object("stat_block_section", "attack", "Ranged", strike),
        },
    )
    spit = name_filter("spit", "attack.weapon")
    bonus = f"{OFFENSE}[*].attack.bonus.bonuses[0] | max"
    return [
        add_item(OFFENSE, action, conditional=f"{OFFENSE}[*].attack != null"),
        *(
            {
                "target": f"{OFFENSE}{spit}.attack.bonus.bonuses[{i}]",
                "operation": "replace",
                "value_from": bonus + less,
            }
            for i, less in enumerate(("", " - 5", " - 10"))
        ),
        *strike_damage(spit, "acid", lambda level: f"{level // 3}d12" if level >= 3 else "1d6"),
        *strike_damage(
            spit,
            "acid",
            lambda level: f"{level // 3}d4" if level >= 3 else None,
            persistent=True,
            notes="on a critical hit",
        ),
    ]


def _giant(_edition):
    size = replace("$.creature_type.size", "Medium")
    others = [s for s in _SIZES if s != "Medium"]
    traits = {"target": "$.creature_type.traits", "operation": "remove_item", "names": others}
    return [adjust(LEVEL, 2), size, traits, *trait_add_effects("Medium")]


def _entangling(_edition):
    grab = {"type": "stat_block_section", "subtype": "attack_damage", "effect": "Grab"}
    return [add_item(f"{OFFENSE}[*].attack.damage", grab)]


def _lifesense(ability):
    """The sense as a stat block prints it: "lifesense (imprecise) 60 feet"."""
    assert ability["text"] == "The beheaded has imprecise lifesense out to 60 feet.", ability[
        "text"
    ]
    keys = {
        "ability_type": "special_sense",
        "modifiers": [build_object("stat_block_section", "modifier", "imprecise")],
        "range": universal_handle_range("60 feet"),
        "universal_monster_ability": ability["universal_monster_ability"],
    }
    sense = build_object("stat_block_section", "ability", "lifesense", keys)
    return add_ability(sense, CATEGORY_TARGETS["special_sense"])


_STATISTIC_EFFECTS = {
    "Bloody": _bloody,
    "Blaze": _blaze,
    "Skeleton of Roses": _skeleton_of_roses,
    "Aquatic Bones": _aquatic_bones,
    "Bone Storm": _bone_storm,
    "Crumbling Bones": lambda _edition: [speed("fly", "fly 20 feet", 20)],
    "Frozen": _frozen,
    "Lacquered": _lacquered,
    "Nimble": _nimble,
    "Rotten": _rotten,
    "Unkillable": _unkillable,
    "Unholy Speed": _unholy_speed,
    "Spitting Zombie": _spitting_zombie,
    "Giant": _giant,
    "Entangling": _entangling,
    **UNDEAD_EFFECTS,
}
