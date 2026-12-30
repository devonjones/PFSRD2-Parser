"""Picks that swap a creature's spells: a runelord's sin, a serpentfolk's magic, another deity.

Spell lists are read from the page.
"""

import copy
import re

from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.enrichment.change_extractor import name_filter, trait_add_effects, trait_item
from pfsrd2.family_effects import (
    BEFORE_ELITE,
    OFFENSE,
    Pick,
    add_ability,
    add_item,
    add_spells,
    assert_printed,
    bare_ability,
    page_ability,
    removes,
    replace,
)
from universal.creatures import universal_handle_save_dc
from universal.universal import build_object, walk_sections

_TRAITS = "$.creature_type.traits"
_SKILLS = "$.statistics.skills"
_AURA = f"{CATEGORY_TARGETS['automatic']}{name_filter('Field of Undeath')}"
_REACTIVE = CATEGORY_TARGETS["reactive"]
_LISTED_SPELL = re.compile(r"\*([^*]+)\*(?: \((?:×(\d+)|([^)]+))\))?(?:, |$)")
RANKS = {1: "1st", 2: "2nd", 3: "3rd"} | {rank: f"{rank}th" for rank in range(4, 11)}


def _blocks(name):
    return f"{OFFENSE}{name_filter(name)}.spells.spell_list"


_PREPARED = _blocks("Divine Prepared Spells")
_INNATE = _blocks("Occult Innate Spells")


def page_link(name, kind, aonid):
    return {"type": "link", "name": name, "alt": name, "game-obj": kind, "aonid": aonid}


def spell_item(name, links, times=None, note=None):
    (link,) = {l["aonid"]: l for l in links if l["name"] == name}.values()
    spell = {"links": [copy.deepcopy(link)]}
    if times:
        spell |= {"count": int(times), "count_text": f"×{times}"}
    elif note:
        assert note == "self only", f"{name}: unknown note {note!r}"
        spell["count_text"] = note
    else:
        spell["count"] = 1
    return build_object("stat_block_section", "spell", name, spell)


def _listed(struct, name):
    """The spells of a line such as "**3rd** *bind undead*, *harm* (×3)"."""
    line = page_ability(struct, name)
    text = line["text"].removesuffix(". Aapoph serpentfolk lack innate spells.")
    found = list(_LISTED_SPELL.finditer(text))
    listed = "".join(m[0] for m in found)
    assert found and listed == text, f"{struct['name']}: {name} is no list: {text!r}"
    return [spell_item(m[1], line["links"], m[2], m[3]) for m in found]


def rank_list(level, spells, cantrips=False):
    text = f"({RANKS[level]})" if cantrips else RANKS[level]
    rank = {"type": "stat_block_section", "subtype": "spell_list", "level": level}
    rank |= {"level_text": text, "spells": spells}
    return {**rank, "cantrips": True} if cantrips else rank


# Pathfinder #219 p. 90-91
_SINS = ("Envy", "Gluttony", "Greed", "Lust", "Pride", "Sloth", "Wrath")


def _sin(struct, sin):
    (printed,) = [
        s["spells"]
        for s in walk_sections(struct["sections"])
        if s.get("name") == "Risen Runelord Spells" and "spells" in s
    ]
    names = [b["name"] for b in printed]
    assert sorted(names) == [f"{s} Spells" for s in _SINS], f"{struct['name']}: {names}"
    block = printed[names.index(f"{sin} Spells")]
    # The stat block's "DC 30, attack +22; see Risen Runelord Spells below."
    keys = {
        "spell_tradition": "Arcane",
        "spell_type": "Prepared Spells",
        "saving_throw": universal_handle_save_dc("DC 30"),
        "spell_attack": 22,
        "spell_list": copy.deepcopy(block["spell_list"]),
    }
    spells = build_object("stat_block_section", "spells", "Arcane Prepared Spells", keys)
    effects = [removes(OFFENSE, "Arcane Prepared Spell List"), add_spells(spells)]
    return {"name": sin, "effects": effects}


# Bestiary 2 p. 236 prints no rank: these are the spells' own, from the Core Rulebook
_LEGACY_RANKS = {
    "dream message": 3,
    "enthrall": 3,
    "glibness": 4,
    "invisibility": 2,
    "mindlink": 1,
    "mind probe": 5,
    "mind reading": 3,
    "mislead": 6,
    "phantom pain": 1,
    "zealous conviction": 6,
}
_LEGACY_SPELLS = (
    "illusions, enchantments, or divinations like *dream message*, *enthrall*, *glibness*, "
    "*invisibility*, *mindlink*, *mind probe*, *mind reading*, *mislead*, *phantom pain*, or "
    "*zealous conviction*."
)
# Monster Core p. 302
_INNATE_SPELLS = (
    ("mislead", 6),
    ("zealous conviction", 6),
    ("mind probe", 5),
    ("honeyed words", 4),
    ("dream message", 3),
    ("enthrall", 3),
    ("mind reading", 3),
    ("invisibility", 2),
    ("mindlink", 1),
    ("phantom pain", 1),
)
_OWN_INNATE = "Remove its own innate spells"


def _loses_innate(struct, name):
    assert_printed(struct, "Some serpentfolk might have entirely different innate spells.")
    return {"name": name, "effects": [replace(_INNATE, [])]}


def _innate(struct, offered):
    """One spell, once per day. A rank that the creature lacks is made first."""
    label, name, level = offered
    if struct["aonid"] == 151:
        assert_printed(struct, _LEGACY_SPELLS)
        (section,) = [
            s for s in walk_sections(struct["sections"]) if s.get("name") == "Serpentfolk Magic"
        ]
        spell = spell_item(name, section["links"])
    else:
        listed = _listed(struct, RANKS[level])
        names = [s["name"] for s in listed]
        of_rank = [n for n, rank in _INNATE_SPELLS if rank == level]
        assert names == of_rank, f"{struct['name']}: {RANKS[level]} is {names}, not {of_rank}"
        spell = listed[names.index(name)]
    rank = f"{_INNATE}[?(@.level=={level})]"
    effects = [
        add_item(_INNATE, rank_list(level, []), conditional=f"{rank} == null"),
        add_item(f"{rank}.spells", spell),
    ]
    return {"name": label, "effects": effects}


def _serpentfolk(spells, ranks_from):
    text = "Some serpentfolk might have entirely different innate spells."
    has_innate = f"{OFFENSE}{name_filter('Occult Innate Spells')} != null"
    return (
        Pick(
            text,
            (_OWN_INNATE,),
            "For a serpentfolk with entirely different innate spells: choose this, then its new "
            "ones in the next pick.",
            conditional=has_innate,
            option=_loses_innate,
        ),
        Pick(
            text,
            tuple((f"{name} ({RANKS[level]})", name, level) for name, level in spells),
            f"Innate spells to add. {ranks_from} Choose ranks that fit the creature: some are far "
            "above a zyss serpentfolk's level. Print gives no frequency, so each is once per day. "
            "If the creature keeps its own innate spells, these are added to them.",
            conditional=has_innate,
            option=_innate,
        ),
    )


def _weapon(old, new, trait_changes, damage_changes):
    """The Strike with `old` becomes one with `new`. The name goes last: the others look for it."""
    strike = f"{OFFENSE}{name_filter(old, 'attack.weapon')}.attack"
    lost, gained = trait_changes
    return [
        *(removes(f"{strike}.traits", name) for name in lost),
        *(add_item(f"{strike}.traits", trait) for trait in gained),
        *(
            replace(f"{strike}.damage{name_filter(formula, 'formula')}.{key}", value)
            for formula, key, value in damage_changes
        ),
        replace(f"{strike}.weapon", new),
    ]


def _scythe_traits():
    return [{**trait_item("Deadly"), "value": "d10"}, trait_item("Trip")]


def _gear(old, new, *links):
    """`links`: (name of the old item's link, the link in its place)."""
    item = f"$.gear{name_filter(old)}"
    return [
        *(replace(f"{item}.links{name_filter(name)}", link) for name, link in links),
        replace(f"{item}.name", new),
    ]


def _symbol(old, deity):
    return _gear(f"religious symbol of {old}", f"religious symbol of {deity['name']}", (old, deity))


def _skill(name, value, aonid):
    keys = {"link": page_link(name, "Skills", aonid), "value": value}
    return add_item(_SKILLS, build_object("stat_block_section", "skill", name, keys))


def _domain_spell(block, struct):
    (spell,) = _listed(struct, "Cleric Domain Spell")
    return replace(f"{_blocks(block)}[*].spells", [spell])


def _all_ranks(struct):
    ranks = [rank_list(level, _listed(struct, RANKS[level])) for level in (3, 2, 1)]
    return replace(_PREPARED, [*ranks, rank_list(3, _listed(struct, "Cantrips"), cantrips=True)])


# Book of the Dead p. 89
_GORUM = page_link("Gorum", "Deities", 7)
_GREATSWORD = page_link("greatsword", "Weapons", 24)
_HERETICS = {"Denounce Heretic": "acolyte", "Chastise Heretic": "hierophant"}


def _gorum(struct, name):
    for words in (
        "Included below are adjustments that can be quickly applied to the above stat blocks",
        "**Alignment** match the acolyte's deity",
        "**Chastise Heretic and Denounce Heretic** apply to anyone who doesn't follow the "
        "acolyte's deity",
        "**Aura** field of bloodshed",
        "**Domain Spells** *athletic rush*, *enduring might* (hierophant only)",
        "**Spells** replace *goblin pox* with *true strike* and *false life* with *enlarge*",
        "**Weapon** greatsword (1d12 slashing, versatile P)",
        "**Field of Bloodshed** (abjuration, aura, divine) 20 feet (hierophant 40).",
    ):
        assert_printed(struct, words)
    (section,) = [
        s for s in walk_sections(struct["sections"]) if s.get("name") == "Example Deity: Gorum (CN)"
    ]
    aura = page_ability(struct, "Field of Bloodshed")
    domain = _blocks("Divine Cleric Domain Spells")
    swaps = (
        (domain, "touch of undeath", "athletic rush"),
        (domain, "malignant sustenance", "enduring might"),
        (_PREPARED, "goblin pox", "true strike"),
        (_PREPARED, "false life", "enlarge"),
    )
    effects = [
        replace("$.creature_type.alignment", "Chaotic Neutral"),
        removes(_TRAITS, "Evil"),
        add_item(_TRAITS, trait_item("Chaotic")),
        # In place, so that each creature keeps the range that print gives it
        replace(f"{_AURA}.text", aura["text"]),
        replace(f"{_AURA}.links", copy.deepcopy(aura.get("links", []))),
        removes(f"{_AURA}.traits", "Necromancy"),
        add_item(f"{_AURA}.traits", trait_item("Abjuration")),
        replace(f"{_AURA}.name", "Field of Bloodshed"),
        *(
            replace(f"{block}[*].spells{name_filter(old)}", spell_item(new, section["links"]))
            for block, old, new in swaps
        ),
        *_weapon(
            "scythe",
            "greatsword",
            (("Deadly", "Trip"), ({**trait_item("Versatile"), "value": "P"},)),
            (("1d10+4", "formula", "1d12+4"), ("1d10+8", "formula", "1d12+8")),
        ),
    ]
    for ability, creature in _HERETICS.items():
        heretic = f"{_REACTIVE}{name_filter(ability)}"
        trigger = (
            f"A creature within 60 feet who the deathless {creature} can see and who doesn't "
            "worship Gorum casts a divine spell"
        )
        effects += [
            replace(f"{heretic}.trigger", trigger),
            replace(f"{heretic}.links{name_filter('Urgathoa')}", _GORUM),
        ]
    effects += _symbol("Urgathoa", _GORUM)
    for plus in ("", "+1 "):
        effects += _gear(f"{plus}scythe", f"{plus}greatsword", ("scythe", _GREATSWORD))
    return {"name": name, "effects": effects}


# Gamemastery Guide p. 212-213
_URGATHOA = page_link("Urgathoa", "Deities", 19)
_SCYTHE = page_link("scythe", "Weapons", 39)
_SWAPS = (
    "Customize an acolyte or priest by matching their deity's alignment and favored weapon, "
    "adding the deity's divine skill at +14 (or +7), and swapping spells."
)
_NE_URGATHOA = "To make a NE acolyte or priest of Urgathoa, you can use these spells."


def _neutral_evil(struct):
    assert_printed(struct, _SWAPS)
    assert_printed(struct, _NE_URGATHOA)
    alignment = replace("$.creature_type.alignment", "Neutral Evil")
    # Not trait_add_effects: creatures hold an alignment as a badge, not as a creature type
    return [alignment, add_item(_TRAITS, trait_item("Evil"))]


def _acolyte(struct, name):
    assert_printed(
        struct,
        "(An acolyte gains only the 1st-level spells, domain spell, and cantrips, and has two "
        "1st-level *heal* spells instead of three 3rd-level heal spells.)",
    )
    (harm,) = [s for s in _listed(struct, "3rd") if s["name"] == "harm"]
    first = [spell_item("harm", harm["links"], 2), *_listed(struct, "1st")]
    cantrips = rank_list(1, _listed(struct, "Cantrips"), cantrips=True)
    effects = [
        *_neutral_evil(struct),
        _skill("Intimidation", 7, 7),
        *_weapon(
            "staff",
            "scythe",
            (("Two-Hand",), _scythe_traits()),
            (("1d4+1", "damage_type", "slashing"),),
        ),
        replace(_PREPARED, [rank_list(1, first), cantrips]),
        _domain_spell("Divine Cleric Domain Spells", struct),
        *_symbol("Nethys", _URGATHOA),
        *_gear("religious text of Nethys", "religious text of Urgathoa"),
        *_gear("staff", "scythe", ("staff", _SCYTHE)),
    ]
    return {"name": name, "effects": effects}


def _priest(struct, name):
    assert_printed(
        struct,
        "If you swap *harm* spells for heal, replace Healing Hands with the Selective Energy "
        "cleric feat.",
    )
    (harm,) = [s for s in _listed(struct, "3rd") if s["name"] == "harm"]
    # The feat's rule (Core Rulebook p. 123) for the priest's Charisma modifier of +2
    selective = bare_ability(
        "Selective Energy",
        "offensive",
        text="When the priest casts a version of *harm* or *heal* that has an area, they can "
        "designate up to 2 creatures. Those creatures are not targeted by the spell.",
        links=[*harm["links"], page_link("heal", "Spells", 148)],
    )
    dagger = f"{OFFENSE}{name_filter('dagger', 'attack.weapon')}"
    # A dagger is agile and a scythe is not: +13/+9/+5 becomes +13/+8/+3
    bonus = f"{dagger}.attack.bonus"
    effects = [
        *_neutral_evil(struct),
        _skill("Intimidation", 14, 7),
        # The dagger's thrown Strike: the priest has no other Ranged one
        removes(OFFENSE, "Ranged"),
        replace(f"{bonus}.bonuses", [13, 8, 3]),
        replace(f"{bonus}.link", page_link("+8/+3", "Rules", 322)),
        *_weapon(
            "dagger",
            "scythe",
            (("Agile", "Versatile"), _scythe_traits()),
            (("1d6+5", "damage_type", "slashing"),),
        ),
        _all_ranks(struct),
        _domain_spell("Divine Cleric Domain Spells", struct),
        removes(OFFENSE, "Healing Hands"),
        add_ability(selective, OFFENSE),
        *_symbol("Pharasma", _URGATHOA),
        *_gear("+1 dagger", "+1 scythe", ("+1 dagger", {**_SCYTHE, "name": "+1 scythe"})),
    ]
    return {"name": name, "effects": effects}


# NPC Core p. 28-29
def _sarenrae(struct, name):
    for words in (
        "Change the holy trait to unholy.",
        "Add Intimidation +14 and remove Medicine +14.",
        "Change their scimitar to a scythe. You can change the 1d6+7 damage to the equivalent "
        "1d10+5 if you want to use the scythe's normal damage die.",
        "Change the spells as follows, and replace healing hands with selective energy.",
    ):
        assert_printed(struct, words)
    urgathoa = page_link("Urgathoa", "Deities", 295)
    scythe = page_link("scythe", "Weapons", 394)
    effects = [
        removes("$.creature_type.creature_types", "Holy"),
        removes(_TRAITS, "Holy"),
        *trait_add_effects("Unholy"),
        removes(_SKILLS, "Medicine"),
        _skill("Intimidation", 14, 40),
        *_weapon(
            "scimitar",
            "scythe",
            (("Forceful", "Sweep"), _scythe_traits()),
            (("1d6+8", "formula", "1d10+5"),),
        ),
        _all_ranks(struct),
        _domain_spell("Cleric Domain Spells", struct),
        removes(OFFENSE, "Healing Hands"),
        add_ability(page_ability(struct, "Selective Energy"), OFFENSE),
        *_symbol("Sarenrae", urgathoa),
        *_gear("+1 scimitar", "+1 scythe", ("scimitar", scythe)),
    ]
    return {"name": name, "effects": effects}


def _holds(block, spell):
    return f"{_blocks(block)}[*].spells{name_filter(spell)} != null"


_HAS_HEALING_HANDS = f"{OFFENSE}{name_filter('Healing Hands')} != null"
_NAME_STAYS = "The creature keeps its name."

# Family aonid -> its picks
SPELL_PICKS = {
    668: (
        Pick(
            "A risen runelord's prepared spells depend upon their sinful legacy.",
            _SINS,
            "The runelord's sin: its prepared spells take the place of the spell list. Pathfinder "
            '#219 p. 90 says of lust and pride that "during Revenge of the Runelords, no risen '
            'runelords of lust or pride can exist", and that they may "become potential options" '
            f"after it. {BEFORE_ELITE}",
            most=1,
            conditional=f"{OFFENSE}{name_filter('Arcane Prepared Spell List')} != null",
            option=_sin,
        ),
    ),
    468: _serpentfolk(
        _INNATE_SPELLS,
        "Each is at the minimum rank that print gives it.",
    ),
    151: _serpentfolk(
        tuple(sorted(_LEGACY_RANKS.items(), key=lambda spell: (-spell[1], spell[0]))),
        "Print gives no ranks here: each is at the spell's own minimum rank.",
    ),
    306: (
        Pick(
            "Included below are adjustments that can be quickly applied to the above stat blocks",
            ("Gorum",),
            "Makes the deathless acolyte or hierophant of Urgathoa one of Gorum. The greatsword "
            f"keeps the scythe's attack bonus and damage modifier. {_NAME_STAYS} {BEFORE_ELITE}",
            conditional=f"{_AURA} != null",
            option=_gorum,
        ),
    ),
    183: (
        Pick(
            _SWAPS,
            ("Acolyte of Urgathoa",),
            "For the Acolyte of Nethys. The scythe takes the staff's place and keeps its damage, "
            f"1d4+1, now slashing. The crossbow stays. {_NAME_STAYS} {BEFORE_ELITE}",
            conditional=f"$.gear{name_filter('religious text of Nethys')} != null && "
            f"{_holds('Divine Cleric Domain Spells', 'cry of destruction')}",
            option=_acolyte,
        ),
        Pick(
            _SWAPS,
            ("Priest of Urgathoa",),
            "For the Priest of Pharasma. The scythe takes the dagger's place, thrown Strike "
            "included, and keeps its damage, 1d6+5, now slashing. A scythe isn't agile, so later "
            "attacks are at +8 and +3. Selective Energy spares up to 2 creatures: the Core "
            f"Rulebook's feat, with the priest's Charisma. {_NAME_STAYS} {BEFORE_ELITE}",
            conditional=f"{_HAS_HEALING_HANDS} && "
            + _holds("Divine Cleric Domain Spells", "death's call"),
            option=_priest,
        ),
    ),
    534: (
        Pick(
            "you would make the following changes to the priest of Sarenrae",
            ("Priest of Urgathoa",),
            "For the Priest of Sarenrae. The scythe deals 1d10+5, its normal damage die. Print "
            "also lets you keep the scimitar's damage: it says 1d6+7 here and 1d6+8 in the "
            f"priest's stat block. {_NAME_STAYS} {BEFORE_ELITE}",
            conditional=f"{OFFENSE}{name_filter('scimitar', 'attack.weapon')} != null && "
            + _HAS_HEALING_HANDS,
            option=_sarenrae,
        ),
    ),
}

_DEVOTEE_LINES = {"3rd", "2nd", "1st", "Cantrips", "Cleric Domain Spell"}
SPELL_NOT_OFFERED = {
    468: {RANKS[rank] for rank in range(1, 7)},
    306: {
        "Alignment",
        "Aura",
        "Chastise Heretic and Denounce Heretic",
        "Spells",
        "Domain Spells",
        "Weapon",
        "Field of Bloodshed",
    },
    183: _DEVOTEE_LINES,
    534: _DEVOTEE_LINES | {"Selective Energy"},
}
