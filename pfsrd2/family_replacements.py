"""The bore worm's variants and the martial artist's alternate moves, as picks.

Each option does what print says. What it replaces is taken away in the same
option, because print pairs the two.
"""

from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.enrichment.change_extractor import name_filter, trait_add_effects
from pfsrd2.family_effects import (
    BEFORE_ELITE,
    OFFENSE,
    Pick,
    add_ability,
    add_item,
    damage,
    removes,
    replace,
    universal_ability,
)
from pfsrd2.family_forms import sentence_with
from universal.universal import walk_sections

_AUTOMATIC = CATEGORY_TARGETS["automatic"]
_REACTIVE = CATEGORY_TARGETS["reactive"]
_IMMUNE_TO_ACID = f"$.defense.hitpoints[*].immunities{name_filter('acid')}.name"
_WEAK_TO_WATER = f"$.defense.hitpoints[*].weaknesses{name_filter('water')}.name"

# Bestiary 3 p. 36-37: the texts that name acid damage. No operation changes one word of a text
_ACID_TEXTS = {
    f"{OFFENSE}{name_filter('Swarming Bites')}.ability.text": (
        "Each enemy in the swarm's space takes 3d6 {} damage (DC 22 basic Reflex save). Creatures "
        "that fail this save become sickened 1 from the swarm's painful bites."
    ),
    f"{OFFENSE}{name_filter('Corrosive Wake')}.ability.text": (
        "The empress bore worm Strides, leaving behind dribbles of acid in every square that it "
        "passes through. A creature that enters or begins its turn in such a square takes 3d6 {} "
        "damage (DC 22 basic Fortitude save). The acid becomes inert after 1 minute."
    ),
    f"{_AUTOMATIC}{name_filter('Viviparous Birth')}.text": (
        "When killed, an empress bore worm violently expels the young it carries. These young "
        "erupt as a bore worm swarm in the empress bore worm's space. In addition, every creature "
        "within 20 feet takes 5d10 {} damage (DC 25 basic Reflex save) from the splatter of "
        "caustic viscera."
    ),
}
_SUBSTITUTES = {
    "Ice Worms": "immune to cold rather than to acid, and they substitute cold for acid in all of "
    "their attacks and abilities",
    "Lava Worms": "immune to fire rather than to acid, and they substitute fire for acid in all of "
    "their attacks and abilities",
    "Necral Worms": "have the undead trait and negative healing. They substitute negative damage "
    "for acid damage in all of their attacks and abilities, and they gain a weakness to positive "
    "damage in place of their weakness to water",
}
_COUNTERACTS = "When a creature fails a save against Swarming Bites or Painful Bite"

# NPC Core p. 73: the mixed martial artist's Stance Shift, and each stance's line and damage
_STANCE_SHIFT = f"{OFFENSE}{name_filter('Stance Shift')}.ability"
_ENTERS_A_STANCE = (
    "The mixed martial artist enters a stance of their choice, gaining the listed circumstance "
    "bonus and Strike but losing the ability to make other Strikes. "
)
_STANCES = {
    "Elbow Knockout Stance": (
        "+2 to Athletics checks to Shove or Trip; **Melee** [#] cross elbow +16 (nonlethal, trip, "
        "unarmed) **Damage** 2d6+8 bludgeoning",
        "2d6+8",
    ),
    "Secure Grapple Stance": (
        "+2 to Athletics checks to Grapple; **Melee** [#] grappling limb + 16 (grapple, "
        "nonlethal, unarmed) **Damage** 2d4+8 bludgeoning",
        "2d4+8",
    ),
    "Thrashing Barrage Stance": (
        "+2 to damage against off-guard opponents; **Melee** [#] thrashing fist + 16 (forceful, "
        "nonlethal, unarmed) **Damage** 2d8+8 bludgeoning",
        "2d8+8",
    ),
}
_USUAL_FIRST = ("Secure Grapple Stance", "Elbow Knockout Stance", "Thrashing Barrage Stance")
_FEINT = "Constant Feint Stance"
_REPLACES_A_STANCE = (
    "This stance option replaces a different Stance Shift option (usually Secure Grapple Stance). "
)
_TABLE = "use the following table to tweak an NPC's stats"


def _page_ability(struct, name):
    found = [
        a
        for s in walk_sections(struct["sections"])
        for a in s.get("abilities", ())
        if a["name"] == name
    ]
    assert len(found) == 1, f"{struct['name']}: {len(found)} abilities named {name!r}, not one"
    return found[0]


def _assert_printed(struct, words):
    """Fail if the page no longer says what an option here takes for granted."""
    page = " ".join(" ".join(s.get("text", "") for s in walk_sections(struct["sections"])).split())
    assert words in page, f"{struct['name']}: no longer says {words!r}"


def _deals(damage_type):
    """ "They substitute cold for acid in all of their attacks and abilities"."""
    acid = f"damage{name_filter('acid', 'damage_type')}.damage_type"
    return [
        replace(f"{OFFENSE}[*].attack.{acid}", damage_type),
        replace(f"{OFFENSE}[*].ability.{acid}", damage_type),
        replace(f"{_AUTOMATIC}[*].{acid}", damage_type),
        *(replace(target, text.format(damage_type)) for target, text in _ACID_TEXTS.items()),
    ]


def _worm(struct, name):
    printed = _page_ability(struct, name)
    if name == "Mage-Eater Worms":
        text = sentence_with(_COUNTERACTS, [printed["text"]], struct["name"])
        ability = {**printed, "name": "Mage-Eater", "text": text, "ability_category": "offensive"}
        return {"name": name, "effects": [add_ability(ability, OFFENSE)]}
    says = _SUBSTITUTES[name]
    assert says in printed["text"], f"{name}: no longer says {says!r}"
    if name == "Necral Worms":
        healing = universal_ability("negative healing", "automatic", struct["edition"])
        effects = [
            *trait_add_effects("Undead"),
            add_item(CATEGORY_TARGETS["hp_automatic"], healing),
            *_deals("negative"),
            replace(_WEAK_TO_WATER, "positive"),
        ]
        return {"name": name, "effects": effects}
    damage_type = {"Ice Worms": "cold", "Lava Worms": "fire"}[name]
    return {
        "name": name,
        "effects": [replace(_IMMUNE_TO_ACID, damage_type), *_deals(damage_type)],
    }


def _in_place_of(target, replaced, words):
    def option(struct, name):
        _assert_printed(struct, words)
        ability = _page_ability(struct, name)
        effects = [add_ability(ability, target), removes(target, replaced)]
        return {"name": name, "effects": effects}

    return option


def _feint_for(struct, offered):
    """Stance Shift is one text, so the new stance is written into it."""
    name, _, replaced = offered
    _assert_printed(struct, f"| Mixed Martial Artist | Any Stance Shift option | {_FEINT} |")
    feint = _page_ability(struct, _FEINT)
    assert feint["text"].startswith(_REPLACES_A_STANCE), f"{_FEINT}: {feint['text']}"
    stances = {stance: line for stance, (line, _) in _STANCES.items() if stance != replaced}
    stances[_FEINT] = feint["text"].removeprefix(_REPLACES_A_STANCE)
    lines = "".join(f"\n* **{stance}** {line}" for stance, line in stances.items())
    dealt = [
        damage(formula, "bludgeoning")
        for stance, (_, formula) in _STANCES.items()
        if stance != replaced
    ]
    effects = [
        replace(f"{_STANCE_SHIFT}.text", _ENTERS_A_STANCE + lines),
        replace(f"{_STANCE_SHIFT}.damage", dealt),
        *(add_item(f"{_STANCE_SHIFT}.links", link) for link in feint["links"]),
    ]
    return {"name": name, "effects": effects}


def _move(row, replaced, target, new, notes=""):
    """A row of the table. Each names one NPC, so each is a pick with its own condition."""
    npc = row.split(" | ")[0]
    return Pick(
        _TABLE,
        (new,),
        f"For the {npc}: {new} replaces {replaced}.{notes}",
        # The record of the tournament combatant capitalizes each word
        conditional=f"{target}{name_filter(replaced)} != null",
        option=_in_place_of(target, replaced, f"| {row} |"),
    )


# Family aonid -> its picks
REPLACEMENT_PICKS = {
    # Bestiary 3 p. 36
    221: (
        Pick(
            "These qualities allow it to adapt rapidly to different environments",
            ("Ice Worms", "Lava Worms", "Necral Worms", "Mage-Eater Worms"),
            'One variant. Ice worms "are immune to cold rather than to acid, and they substitute '
            'cold for acid in all of their attacks and abilities", and lava worms do the same with '
            "fire. Necral worms deal negative damage, have a weakness to positive damage in place "
            "of water, and keep their immunity to acid, because print does not take it away. "
            f"{BEFORE_ELITE}",
            most=1,
            option=_worm,
        ),
    ),
    # NPC Core p. 75
    540: (
        _move(
            "Martial Student | Fancy Footwork | Hi-yah!",
            "Fancy Footwork",
            OFFENSE,
            "Kiai!",
            ' The table calls it "Hi-yah!".',
        ),
        _move(
            "Tournament Combatant | Work the Crowd | Competitive Taunt",
            "Work The Crowd",
            OFFENSE,
            "Competitive Taunt",
        ),
        Pick(
            _TABLE,
            tuple((f"Replace {stance}", _FEINT, stance) for stance in _USUAL_FIRST),
            f"For the Mixed Martial Artist: {_FEINT} replaces an option of Stance Shift, usually "
            f"Secure Grapple Stance. {BEFORE_ELITE}",
            most=1,
            conditional=f"{_STANCE_SHIFT} != null",
            option=_feint_for,
        ),
        _move(
            "Black Belt | Blocking Counterattack | Defensive Side Kick",
            "Blocking Counterattack",
            _REACTIVE,
            "Defensive Side Kick",
        ),
        _move(
            "Grandmaster | One-Millimeter Punch | Blazing Gate",
            "One-Millimeter Punch",
            OFFENSE,
            "Blazing Gate",
            f" {BEFORE_ELITE}",
        ),
        Pick(
            "You can give one of these dirty fighting tactics to any martial artist NPC.",
            ("Concealed Spikes", "Contraband Substance", "Illegal Bite", "Sand In Your Eye"),
            "Tournament combatants are especially likely to use one. Most black belts and "
            "grandmasters are unlikely to.",
            most=1,
        ),
        Pick(
            "swap it for one of the following moves",
            ("Life Burn Aura", "Solar Surge", "Super Qi Blast"),
            f"For the Grandmaster: the move replaces Forbidden Palm. {BEFORE_ELITE}",
            most=1,
            conditional=f"{OFFENSE}{name_filter('Forbidden Palm')} != null",
            option=_in_place_of(
                OFFENSE,
                "Forbidden Palm",
                "If the Forbidden Palm doesn't suit your grandmaster's style, swap it for one of "
                "the following moves",
            ),
        ),
    ),
}
