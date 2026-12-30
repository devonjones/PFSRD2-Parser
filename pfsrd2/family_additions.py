"""What six families print beside their typical member, as picks: the ghast, the
other walking vermin, the Broken Prophet, the larger werecreature and the
harrowkin's suit.
"""

import copy

from pfsrd2.ability_dcs import save_fills
from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.enrichment.change_extractor import name_filter
from pfsrd2.family_effects import (
    LEVEL,
    OFFENSE,
    SPEEDS,
    Pick,
    add_ability,
    add_item,
    adjust,
    assert_printed,
    bare_ability,
    own_abilities,
    removes,
    replace,
    speed,
    universal_ability,
)
from pfsrd2.family_undead import FAILED_PROPHET, loses_marked
from universal.universal import walk_sections

_AUTOMATIC = CATEGORY_TARGETS["automatic"]
_INTERACTION = CATEGORY_TARGETS["interaction"]
_WALK = f"{SPEEDS}{name_filter('walk', 'movement_type')}"
_LEVEL_DC = f"{LEVEL} | dc_for_level"


def _reworded(struct, name, field, old, new):
    """Replace a text of the family's own ability with one that says `new` for `old`."""
    target, ability = own_abilities(struct)[name]
    assert ability[field].count(old) == 1, f"{name}: not once {old!r} in {ability[field]!r}"
    holder = ".ability" if target == OFFENSE else ""
    path = f"{target}{name_filter(name)}{holder}.{field}"
    return replace(path, ability[field].replace(old, new))


_GHAST = {
    # "Claws and Jaws", but the ghoul's claws carry only paralysis, so they stay as they are
    "Claws and Jaws": "As ghoul, but apply ghast fever instead of ghoul fever.",
    "Consume Flesh": "As ghoul, but it regains 1d6 additional Hit Points.",
    "Paralysis": "As ghoul, but elves are not immune.",
}
_NOTES = f"{OFFENSE}[?(@.spells.spell_type != 'Rituals')].spells.notes"
_ADJUSTS = ("Increase its AC, attack bonuses, DCs", "Increase its damage with Strikes")
_GHOUL_NOTE = "damage +1 at will or +2 limited use (Ghoul)"
_GHAST_NOTE = "damage +2 at will or +4 limited use (Ghast)"


def _ghast(struct, name):
    (section,) = [
        s for s in walk_sections(struct["sections"]) if s.get("name") == "Ghast Abilities"
    ]
    printed = {a["name"]: a for a in section["abilities"]}
    assert set(printed) == {"Stench", "Ghast Fever", *_GHAST}, f"Ghast: {sorted(printed)}"
    for ability, says in _GHAST.items():
        assert printed[ability]["text"] == says, f"Ghast {ability}: {printed[ability]['text']!r}"
    own = own_abilities(struct)
    for ability in (printed["Ghast Fever"], own["Paralysis"][1]):
        # Its DC effect does nothing without one
        assert ability.get("saving_throw"), f"Ghast: {ability['name']} has no save"
    stench = {**copy.deepcopy(printed["Stench"]), "ability_category": "automatic"}
    dcs = save_fills(stench, _AUTOMATIC, "standard")
    fever = f"{OFFENSE}{name_filter('Ghast Fever')}.ability.saving_throw[*].dc"
    paralysis = f"{OFFENSE}{name_filter('Paralysis')}.ability.saving_throw[*].dc"
    effects = [
        *_doubled(struct),
        # The level before the DCs that read it
        adjust(LEVEL, 1),
        add_ability(stench, _AUTOMATIC),
        *dcs,
        _reworded(struct, "Jaws", "text", "ghoul fever", "ghast fever"),
        _reworded(struct, "Consume Flesh", "effect", "1d6 Hit Points plus", "2d6 Hit Points plus"),
        removes(own["Ghoul Fever"][0], "Ghoul Fever"),
        add_ability(printed["Ghast Fever"], OFFENSE),
        {"target": fever, "operation": "fill", "value_from": _LEVEL_DC},
        _reworded(
            struct,
            "Paralysis",
            "text",
            "Any living, non-elf creature hit by a ghoul's attack",
            "Any living creature hit by a ghast's attack",
        ),
        {"target": paralysis, "operation": "replace", "value_from": _LEVEL_DC},
    ]
    return {"name": name, "effects": effects}


def _line_effects(struct, line):
    changes = struct["monster_family"]["changes"]
    found = [c for c in changes if line in c["text"]]
    assert len(found) == 1, f"{struct['name']}: {len(found)} changes say {line!r}"
    return found[0].get("effects", [])


def _doubled(struct):
    """The ghoul's adjustments again. None are given while the store has no effects for them yet."""
    given = [_line_effects(struct, line) for line in _ADJUSTS]
    assert all(given) or not any(given), f"Ghoul: only some lines have effects: {given}"
    again = [copy.deepcopy(e) for effects in given for e in effects]
    if not again:
        return []
    notes = [e for e in again if e["target"] == _NOTES]
    assert [e["item"] for e in notes] == [_GHOUL_NOTE], f"Ghoul: the spells' notes are {notes}"
    again.remove(notes[0])
    return [*again, removes(_NOTES, _GHOUL_NOTE), add_item(_NOTES, _GHAST_NOTE)]


def _gains_speed(movement_type, name, **more):
    """A creature that has such a Speed keeps its own."""
    has_none = f"{SPEEDS}{name_filter(movement_type, 'movement_type')} == null"
    return speed(movement_type, name, conditional=has_none, **more)


def _vermin(struct, name):
    says, build = _VERMIN[name]
    assert_printed(struct, f"A worm that walks made of {name.lower()} {says}")
    return {"name": name, "effects": build(struct)}


def _cockroaches(struct):
    blindness = universal_ability("Light Blindness", "automatic", struct["edition"])
    return [adjust("$.defense.ac.value", 1), add_ability(blindness, _AUTOMATIC)]


def _leeches(_struct):
    return [
        _gains_speed("swim", "swim 25 feet", feet=25),
        replace(f"{_WALK}.name", "10 feet"),
        replace(f"{_WALK}.value", 10),
    ]


def _spiders(struct):
    last = "spell DC – 2."
    poison = f"{last} Half the damage from its Squirming Embrace is poison damage."
    return [
        _gains_speed("climb", "climb", value_from=f"{_WALK}.value | max / 2"),
        _reworded(struct, "Squirming Embrace", "text", last, poison),
    ]


_VERMIN = {
    "Cockroaches": ("gains a +1 bonus to AC and light blindness.", _cockroaches),
    "Leeches": (
        "gains a swim Speed of 25 feet, but its land Speed is 10 feet.",
        _leeches,
    ),
    "Spiders": (
        "gains a climb Speed equal to half its land Speed, and half the damage from its Squirming "
        "Embrace is poison damage.",
        _spiders,
    ),
}


def _broken_prophet(struct, name):
    assert_printed(struct, "isn’t immune to healing, vitality, or void.")
    healing = universal_ability("void healing", "automatic", struct["edition"])
    lost = loses_marked(struct["aonid"], FAILED_PROPHET)
    return {"name": name, "effects": [*lost, add_item(CATEGORY_TARGETS["hp_automatic"], healing)]}


def _larger(_struct, name):
    size = {"target": "$.creature_type.size", "operation": "size_increment", "value": 1}
    return {"name": name, "effects": [size]}


_LARGER = (
    Pick(
        "Increase its size by one category if the animal is a larger size than the base humanoid.",
        ("Larger animal",),
        "For an animal that is a larger size than the base humanoid.",
        option=_larger,
    ),
)
_SUIT = f"{_INTERACTION}{name_filter('Harrowkin Suit')}"
_SAVES = {
    "Hammers": "Fortitude",
    "Keys": "Reflex",
    "Shields": "Fortitude",
    "Books": "Reflex",
    "Stars": "Will",
    "Crowns": "Will",
}


def _suit(struct, suit):
    by_suit = (
        "a saving throw connected to its suit—that is, Fortitude (Hammers or Shields), Reflex "
        "(Keys or Books), or Will (Stars or Crowns)—if"
    )
    own = f"a {_SAVES[suit]} saving throw, if"
    named = bare_ability("Harrowkin Suit", "interaction", text=suit)
    effects = [
        # The stat blocks of the family's members say "any". What is not there is not replaced
        replace(f"{_SUIT}.text", suit),
        add_item(_INTERACTION, named, conditional=f"{_SUIT} == null"),
        _reworded(struct, "Defensive Suit", "text", by_suit, own),
    ]
    return {"name": suit, "effects": effects}


ADDED_PICKS = {
    # Bestiary p. 168
    52: (
        Pick(
            "When creating a ghast, double these numerical adjustments.",
            ("Ghast",),
            "Doubles the numerical adjustments, the level too, and gives the ghast abilities. "
            "Ghast Fever replaces Ghoul Fever, and the jaws carry it.",
            option=_ghast,
        ),
    ),
    # Bestiary 2 p. 296
    161: (
        Pick(
            "other verminous variations are possible",
            tuple(_VERMIN),
            "For a worm that walks made of other vermin. For spiders, the text of Squirming "
            "Embrace says that half its damage is poison, but the listed damage type stays "
            "piercing. A creature that has a swim or climb Speed of its own keeps that one.",
            most=1,
            option=_vermin,
        ),
    ),
    # Shining Kingdoms p. 181
    563: (
        Pick(
            "Unlike the more commonplace failed prophets, this variety has void healing",
            ("Broken Prophet",),
            "Gains void healing and loses the immunities to healing, vitality and void that this "
            "family gives. An immunity the creature had before stays. Print says of these prophets "
            '"Their mindscapes remain mostly intact", but not that they lose Broken Mindscape, so '
            "it stays.",
            option=_broken_prophet,
        ),
    ),
    # Bestiary p. 328, Monster Core p. 344
    100: _LARGER,
    484: _LARGER,
    # Pathfinder #192 p. 82
    339: (
        Pick(
            "Each harrowkin is connected one specific harrow suit",
            tuple(_SAVES),
            "The harrowkin's suit. It sets the saving throw of Defensive Suit, and doubles the "
            "value of Read the Cards when the roll matches it.",
            most=1,
            option=_suit,
        ),
    ),
}

_WERECREATURE = {
    "Animal Empathy",
    "Claws",
    "Jaws",
    "Change Shape",
    "Curse of the Werecreature",
    "Moon Frenzy",
}
# What every member has, and the ghast's abilities, which come with the one option
ADDED_NOT_OFFERED = {
    52: {
        "Darkvision",
        "Negative Healing",
        "Claws",
        "Jaws",
        "Consume Flesh",
        "Ghoul Fever",
        "Paralysis",
        "Swift Leap",
        "Stench",
        "Claws and Jaws",
        "Ghast Fever",
    },
    161: {
        "Darkvision",
        "Tremorsense",
        "All-Around Vision",
        "Discorporate",
        "Tendril",
        "Squirming Embrace",
        "Swarm Shape",
    },
    563: {
        "Wealthsense",
        "Broken Mindscape",
        "Taboos",
        "Fists",
        "Greedy Grab",
        "This Is My Reality!",
    },
    100: _WERECREATURE,
    484: _WERECREATURE,
    339: {"Defensive Suit", "Read the Cards", "Shuffle the Deck"},
}
