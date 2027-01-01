"""What a lich, a graveknight or a ghost may be given, as picks, the floodslain's fire
resistance, and the mark that tells a family's own immunities from the creature's.

The app applies the picks in the order they are clicked, so every pick here must
give the same creature before or after the others: it reads what the others have
left on the creature. One case falls short, see _loses_runes.
"""

from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.enrichment.change_extractor import name_filter, trait_item
from pfsrd2.family_effects import (
    HP,
    LEVEL,
    OFFENSE,
    SPEEDS,
    Pick,
    add_item,
    build_select,
    by_level,
    damage,
    family_effects,
    fill,
    line_effects,
    loses,
    one_own_ability,
    own_abilities,
    protection,
    removes,
    replace,
    strike_damage,
)

_BLAST = f"{OFFENSE}{name_filter('Devastating Blast')}.ability"
_BLAST_TYPE = f"{_BLAST}.damage[*].damage_type"
_HAND = f"{OFFENSE}{name_filter('Hand of the Lich')}.ability.damage[*].damage_type"
_STRIKES = f"{OFFENSE}{name_filter('attack', 'offensive_action_type')}.attack"
# A condition on a [*] target cannot hold a filter and a [*] both
_EACH_HP = "$.defense.hitpoints[?(@.hp>0)]"
_IMMUNITIES = f"{_EACH_HP}.immunities"
# Set when Immunities is replaced. No immunity tells: the creature may have the same ones itself
_NOT_IMMUNE = "immunities_replaced"
_GRAVEKNIGHTS = {"legacy": 291, "remastered": 423}
# The immunities that a Broken Prophet, unlike a failed prophet, does not have
FAILED_PROPHET = ("healing", "vitality", "void")
# Family -> (name, the immunities to mark), None for all of them
_MARKED = {291: ("Graveknight", None), 563: ("Failed Prophet", FAILED_PROPHET)}
_RUNES = {"Acid": "corrosive", "Cold": "frost", "Electricity": "shock", "Fire": "flaming"}

_SWAP = "An ability that changes statistics changes them here, and adds its printed text."
_LICH_SWAP = (
    "One of these takes the place of an ability that every lich has: choose that one in the next "
    f"pick. {_SWAP}"
)
_REPLACED = (
    "The ability that the new one takes the place of. It is removed; one of the same name that "
    "the creature had itself stays."
)
_ALTERNATES = (
    "Betrayed Revivification",
    "Create Grave Squire",
    "Dark Deliverance",
    "Channel Magic",
    "Clutching Armor",
    "Eager for Battle",
    "Empty Save for Dust",
)
_LIMIT = (
    "Eager for Battle, Empty Save for Dust and Portentous Glare, from Book of the Dead, can't "
    "replace Darkvision, Negative Healing or Immunities."
)
_BETRAYED = (
    "With Betrayed Revivification, an energy type gives no immunity and Devastating Blast deals "
    "mental damage, but the weapons keep their energy rune. The Blast's save is then Will, "
    "although its text still says Reflex."
)
_SUBSTITUTED = (
    "Sacrilegious Aura",
    "Devastating Blast",
    "Phantom Mount",
    "Ruinous Weapons",
    "Weapon Master",
)
_ENERGY = (
    "The energy type of the graveknight's ruinous weapons, for its immunity, its Strikes and "
    "Devastating Blast. Until one is chosen, print's one energy immunity is missing and the "
    "Blast's damage has no type. Every Strike, unarmed ones too, deals 1d6 more damage of this "
    "type. The +1 striking rune and, from level 14, the greater runes are not added: they are in "
    "the text of Ruinous Weapons. If Ruinous Weapons is replaced, the Strikes get nothing: "
    "replace it before you choose the energy, or a Strike that had that energy's trait itself loses it. "
)
_GHOST_COUNT = (
    "Select one or two of the following abilities, or potentially three if the ghost is 9th level "
    "or higher"
)
_GHOST_BESTIARY = (
    ("Corrupting Gaze", True),
    ("Draining Touch", False),
    ("Frightful Moan", True),
    ("Inhabit Object", True),
    ("Malevolent Possession", False),
    ("Telekinetic Assault", True),
)
_GHOST_165 = (
    ("Beatific Appearance", True),
    ("Cold Spot", True),
    ("Corporeal Manifestation", False),
    ("Fade", False),
    ("Fetch", True),
    ("Ghost Storm", False),
    ("Haunted House", False),
    ("Lynchpin", False),
    ("Memento Mori", True),
    ("Phantasmagoria", False),
    ("Pyre's Memory", True),
    ("Revenant", False),
)


def _with_dc(abilities, column):
    """(ability, whether it has a save) -> what a pick offers, with that column's DC."""
    return tuple((name, name, column if save else None) for name, save in abilities)


def _replaced_option(struct, name):
    if name == "Immunities":
        return {"name": name, "effects": _loses_immunities(struct)}
    target, _ = own_abilities(struct)[name]
    # What a family gives has a category; creature.schema.json allows none in a creature's record
    given = target.replace(HP, _EACH_HP) + name_filter(name)
    given += ".ability" if target == OFFENSE else ""
    effects = [{**removes(target, name), "conditional": f"{given}.ability_category != null"}]
    if name == "Ruinous Weapons":
        effects += _loses_runes()
    return {"name": name, "effects": effects}


def _loses_immunities(struct):
    given = _given_immunities(struct)
    names = [e["item"]["name"] for e in given]
    assert "unconscious" in names, f"{struct['name']}: gives the immunities {names}"
    flag = fill(f"{HP}.{_NOT_IMMUNE}", True)
    energies = [energy.lower() for energy in _RUNES]
    return [flag, *loses_marked(_GRAVEKNIGHTS[struct["edition"]], names + energies)]


def _given_immunities(struct):
    return [e for e in family_effects(struct) if e["target"] == f"{HP}.immunities"]


def marked_immunities_pass(struct):
    """Mark the immunities that a pick may take away again."""
    aonid = struct["aonid"]
    if aonid not in _MARKED:
        return
    name, marked = _MARKED[aonid]
    given = {e["item"]["name"]: e["item"] for e in _given_immunities(struct)}
    if marked is None:
        marked = given
    elif not given and not line_effects(struct, "**Immunities**"):
        return  # The store has no effects for the change yet
    missing = [n for n in marked if n not in given]
    assert not missing, f"{struct['name']}: does not give the immunities {missing}"
    for immunity in marked:
        item = given[immunity]
        assert "link" not in item, f"{struct['name']}: {item}"
        item["link"] = _mark(name, aonid)


def _mark(name, aonid):
    """The link that tells an immunity of the family's from one the creature had itself."""
    return {
        "type": "link",
        "name": name,
        "alt": name,
        "game-obj": "MonsterFamilies",
        "aonid": aonid,
    }


def loses_marked(aonid, names):
    """Remove the immunities that carry this family's mark, and no other of the same name."""
    return [
        {
            **loses("immunities", name),
            "conditional": f"{_IMMUNITIES}{name_filter(name)}.link.aonid == {aonid}",
        }
        for name in names
    ]


def _loses_runes():
    """The energy pick's trait and damage. The trait first: its condition reads the damage."""
    effects = []
    for energy, rune in _RUNES.items():
        chosen = {"conditional": f"{_STRIKES}.damage{name_filter(rune)} != null"}
        # ponytail: a Strike that had the trait itself loses it too (PFSRD2-Parser-tr6x)
        effects += [
            {**removes(f"{OFFENSE}[*].attack.traits", energy), **chosen},
            {**removes(f"{OFFENSE}[*].attack.damage", rune), **chosen},
        ]
    return effects


def _energy_option(struct, energy):
    kind = energy.lower()
    betrayed = f"{CATEGORY_TARGETS['automatic']}{name_filter('Betrayed Revivification')} == null"
    ruinous = {"conditional": f"{OFFENSE}{name_filter('Ruinous Weapons')} != null"}
    immunity = protection("immunity", kind)
    immunity["item"]["link"] = _mark("Graveknight", _GRAVEKNIGHTS[struct["edition"]])
    listed = f"{_EACH_HP}.{_NOT_IMMUNE} == null"
    # The name lets _loses_runes find the damage
    rune = damage("1d6", kind, name=_RUNES[energy])
    effects = [
        {**immunity, "conditional": f"{betrayed} && {listed}"},
        add_item(f"{OFFENSE}[*].attack.damage", rune, **ruinous),
        add_item(f"{OFFENSE}[*].attack.traits", trait_item(energy), **ruinous),
        # Not over the mental damage of Betrayed Revivification
        fill(_BLAST_TYPE, kind),
        add_item(f"{_BLAST}.traits", trait_item(energy), conditional=betrayed),
    ]
    return {"name": energy, "effects": effects}


def _betrayed_revivification(edition):
    """ "Instead of being immune to a type of energy damage, it is immune to mental damage"."""
    blast_traits = f"{_BLAST}.traits"
    save = f"{_BLAST}.saving_throw[*].save_type"
    return [
        protection("immunity", "mental"),
        *loses_marked(_GRAVEKNIGHTS[edition], [energy.lower() for energy in _RUNES]),
        *strike_damage("[*]", "mental", lambda _level: "1d6"),
        add_item(f"{OFFENSE}[*].attack.traits", trait_item("Mental")),
        fill(_BLAST_TYPE, "mental"),
        replace(_BLAST_TYPE, "mental"),
        *(
            {
                **removes(blast_traits, energy),
                "conditional": f"{blast_traits}{name_filter(energy)} != null",
            }
            for energy in _RUNES
        ),
        add_item(blast_traits, trait_item("Mental")),
        # The Bestiary's Blast has its save in the text only
        *([replace(save, "Will")] if edition != "legacy" else []),
    ]


def _dark_deliverance(edition):
    against = "positive" if edition == "legacy" else "vitality"
    return [protection("resistance", against, level_value={"times": 1})]


def _hand_deals(damage_type):
    return lambda _edition: [replace(_HAND, damage_type)]


# What an ability changes besides adding itself: name -> effects(edition)
UNDEAD_EFFECTS = {
    "Betrayed Revivification": _betrayed_revivification,
    "Dark Deliverance": _dark_deliverance,
    "Cold Beyond Cold": _hand_deals("cold"),
    "Unholy Touch": _hand_deals("evil"),
}

# Family aonid -> its picks. The new ability comes before the one it replaces.
UNDEAD_PICKS = {
    # Bestiary p. 220, Book of the Dead p. 120
    68: (
        Pick(
            "you can create a more unusual lich by substituting any one of the following",
            (
                "Blasphemous Utterances",
                "Cold Beyond Cold",
                "Dark Deliverance",
                "Siphon Life",
                "Void Shroud",
                "Animate Cage",
                "Aura of Rot",
                "Familiar Soul",
                "Mask Death",
                "Metamagic Alteration",
                "Pillage Mind",
                "Steal Soul",
                "Unholy Touch",
            ),
            f"{_LICH_SWAP} Cold Beyond Cold and Unholy Touch change the damage of Hand of the Lich, "
            "so they do nothing if that is the ability replaced.",
            most=1,
            same_count="abilities",
        ),
        Pick(
            "for frightful presence, hand of the lich, Drain Soul Cage, or paralyzing touch",
            ("Frightful Presence", "Hand of the Lich", "Drain Soul Cage", "Paralyzing Touch"),
            _REPLACED,
            most=1,
            option=_replaced_option,
            same_count="abilities",
        ),
    ),
    # Monster Core p. 218
    438: (
        Pick(
            "You can create a more unusual lich by substituting any one of the following",
            ("Blasphemous Utterances", "Cold Beyond Cold", "Dark Deliverance", "Void Shroud"),
            _LICH_SWAP,
            most=1,
            same_count="abilities",
        ),
        Pick(
            "for frightful presence, siphon life, or Drain Soul Cage",
            ("Frightful Presence", "Siphon Life", "Drain Soul Cage"),
            _REPLACED,
            most=1,
            option=_replaced_option,
            same_count="abilities",
        ),
    ),
    # Bestiary p. 190, Book of the Dead p. 110, Pathfinder #172 p. 82
    291: (
        Pick(
            "You can create a more unusual graveknight by substituting one of their abilities",
            (*_ALTERNATES, "Graveknight's Shield", "Portentous Glare"),
            "Each of these takes the place of an ability that every graveknight has: choose as "
            "many in the next pick as you add here. One is usual, and Pathfinder #172 allows more. "
            f"{_LIMIT} {_SWAP} {_BETRAYED}",
            most=8,
            same_count="abilities",
        ),
        Pick(
            "even swap out more than one power",
            (*_SUBSTITUTED, "Darkvision", "Negative Healing", "Immunities"),
            "The abilities that the new ones take the place of: as many as you add, and one is "
            "usual. Each is removed; what the creature had itself stays. "
            f"{_LIMIT} Without Immunities, an energy type gives no immunity.",
            option=_replaced_option,
            same_count="abilities",
        ),
        Pick(
            "a graveknight chooses one of the following energy types",
            tuple(_RUNES),
            _ENERGY + _BETRAYED,
            most=1,
            option=_energy_option,
        ),
    ),
    # Monster Core p. 178
    423: (
        Pick(
            "you can create a more unusual graveknight by substituting one of the aforementioned",
            (*_ALTERNATES, "Graveknight’s Shield", "Portentous Glare"),
            "One of these takes the place of an ability that every graveknight has: choose that "
            f"one in the next pick. {_SWAP} {_BETRAYED}",
            most=1,
            same_count="abilities",
        ),
        Pick(
            "(except for darkvision, void healing, rejuvenation, or immunities)",
            _SUBSTITUTED,
            _REPLACED,
            most=1,
            option=_replaced_option,
            same_count="abilities",
        ),
        Pick(
            "a graveknight chooses one of the following energy types",
            tuple(_RUNES),
            _ENERGY + _BETRAYED,
            most=1,
            option=_energy_option,
        ),
    ),
    # Bestiary p. 166, Pathfinder #165 p. 69
    51: (
        Pick(
            _GHOST_COUNT,
            _with_dc(_GHOST_BESTIARY + _GHOST_165, "hard"),
            f"{_GHOST_COUNT}. Dreamwalker, in the next pick, counts towards that total. The DCs "
            "are 2 + the DC of the ghost's level.",
            most=3,
        ),
        Pick(
            "Only powerful ghosts of 6th level or higher have this ability.",
            ("Dreamwalker",),
            "From Pathfinder #165, for a ghost of 6th level or higher, after the 2 levels it gains "
            "here. It counts towards the one or two abilities, or potentially three from 9th "
            "level, that a ghost has.",
            conditional=f"{LEVEL} >= 6",
        ),
    ),
    # Monster Core p. 160
    418: (
        Pick(
            _GHOST_COUNT,
            _with_dc(_GHOST_BESTIARY, "high"),
            f"{_GHOST_COUNT}. The DCs are the high spell DC of the ghost's level.",
            most=3,
        ),
    ),
}

_EVERY_GHOST = {"Darkvision", "Site Bound", "Rejuvenation", "Fly Speed", "Ghostly Hand"}
# What the page has beside its options: what always stays, the armor's curse and two infamous knights
UNDEAD_NOT_OFFERED = {
    68: {"Darkvision", "Negative Healing", "Rejuvenation"},
    438: {"Darkvision", "Void Healing", "Rejuvenation", "Hand of the Lich"},
    291: {"Rejuvenation", "Graveknight's Curse", "Lictor Shokneir:", "The Black Prince:"},
    423: {"Darkvision", "Void Healing", "Rejuvenation", "Graveknight's Curse"},
    51: {*_EVERY_GHOST, "Negative Healing"},
    418: {*_EVERY_GHOST, "Void Healing"},
}


def limited_use_damage_pass(struct):
    """The dice of the remastered Blast: "limited use area damage for a creature of [its] level".

    GM Core p. 124: 1d6 at level -1, 1d10 at 0, then a d6 for each level and one more.
    """
    if struct["aonid"] != 423:
        return
    (change,) = (
        c
        for c in struct["monster_family"]["changes"]
        if "take limited use area damage" in c["text"]
    )
    dice = {-1: "1d6", 0: "1d10"}

    def added(formula):
        untyped = {k: v for k, v in damage(formula, None).items() if v is not None}
        return add_item(f"{_BLAST}.damage", untyped)

    change["effects"] += by_level(added, lambda level: dice.get(level, f"{level + 1}d6"))


def hard_to_burn_pass(struct):
    """Give the floodslain the fire resistance that its Hard to Burn states (Pathfinder #207 p. 85)."""
    if struct["aonid"] != 557:
        return
    _, ability = one_own_ability(struct, "Hard to Burn")
    assert "resistance to fire damage equal to its level (minimum 1)" in ability["text"]
    (change,) = (
        c
        for c in struct["monster_family"]["changes"]
        if any(e.get("item") is ability for e in c.get("effects", []))
    )
    mark = {"times": 1, "minimum": 1}
    change["effects"].append(protection("resistance", "fire", level_value=mark))


def ghost_fly_speed_pass(struct):
    """Turn the ghost's "Fly Speed equal to its Speed" from an ability into the Speed itself.

    The creature's highest Speed of any kind becomes its one fly Speed; the others go, a slower
    fly Speed too.
    """
    if struct["aonid"] not in _GHOSTLY_HANDS:
        return
    found = [
        (change["effects"], i)
        for change in struct["monster_family"]["changes"]
        for i, e in enumerate(change.get("effects", []))
        if isinstance(e.get("item"), dict) and e["item"].get("name") == "Fly Speed"
    ]
    assert len(found) == 1, f"{struct['name']}: {len(found)} Fly Speed abilities, not one"
    ((effects, i),) = found
    assert effects[i]["item"]["text"] == "equal to its Speed", effects[i]["item"]
    item = {"type": "stat_block_section", "subtype": "speed", "movement_type": "fly"}
    fly = f"{SPEEDS}{name_filter('fly', 'movement_type')}"
    effects[i : i + 1] = [
        # Only without a fly Speed: a slower one would stay beside the new one
        {
            "target": SPEEDS,
            "operation": "replace_highest_with",
            "movement_type": "fly",
            "item": item,
            "conditional": f"{fly} == null",
        },
        {
            "target": f"{fly}.value",
            "operation": "replace",
            "value_from": f"{SPEEDS}[*].value | max",
        },
        {"target": SPEEDS, "operation": "remove_all_except", "movement_type": "fly"},
    ]


_GHOSTLY_HANDS = {51: "negative", 418: "void"}


def ghostly_hand_pass(struct):
    """Give the select that the change record leaves empty its one option, the Strike.

    In place: a pick is saved by position.
    """
    damage_type = _GHOSTLY_HANDS.get(struct["aonid"])
    if not damage_type:
        return
    (change,) = (
        c for c in struct["monster_family"]["changes"] if "most appropriate melee" in c["text"]
    )
    if not change.get("effects"):
        return  # the store has not read this change yet
    effects = change["effects"]
    (i,) = (i for i, e in enumerate(effects) if e["operation"] == "select")
    assert "options" not in effects[i]["selection"], f"{struct['name']}: the hand has options now"
    effects[i] = build_select(
        OFFENSE,
        [{"name": "Ghostly Hand", "effects": _ghostly_hand(damage_type)}],
        f"{effects[i]['selection']['description']} This adds the ghostly hand as a Strike, 4 above "
        "the creature's best melee attack modifier before it became a ghost. Its damage is that of "
        "the melee Strike with the lowest average damage, without what else that Strike does. The "
        "hand takes the place of that Strike, which stays listed. A creature without a melee "
        "Strike, or with a ghostly hand already, gets nothing.",
    )


def _ghostly_hand(damage_type):
    # A name of its own until the end, so a ghostly hand the creature had already stays as it is
    new = "unfinished ghostly hand"
    strike = f"{OFFENSE}{name_filter(new, 'attack.weapon')}.attack"
    # The family has added 2 by now
    best = f"{OFFENSE}{name_filter('melee', 'attack.attack_type')}.attack.bonus.bonuses[*] | max"
    bonus = {"type": "stat_block_section", "subtype": "attack_bonus", "bonuses": [0, -4, -8]}
    traits = [trait_item(name) for name in ("Agile", "Finesse", "Magical")]
    item = {
        "weapon": new,
        "damage_type": damage_type,
        "traits": traits,
        "skip_if_weapons": ["ghostly hand"],
    }
    return [
        {"target": OFFENSE, "operation": "add_strike", "item": item},
        replace(f"{strike}.bonus", bonus),
        # No index in a target: the Go engine in production does not resolve one
        {
            "target": f"{strike}.bonus.bonuses",
            "operation": "adjustment",
            "value_from": f"{best} + 2",
        },
        replace(f"{strike}.weapon", "ghostly hand"),
    ]
