"""The vampires' stronger forms, and "usually evil" or "usually unholy" as a pick.

A stronger form is one option that does all its section prints. Neither kind of
pick is chosen by default. Saved picks are stored by position, so a new one goes
after its family's others.
"""

import copy
import re
from typing import NamedTuple

from pfsrd2.ability_dcs import save_fills
from pfsrd2.ability_placement import CATEGORY_TARGETS, ability_target
from pfsrd2.enrichment.change_extractor import becomes_evil_effect, name_filter, trait_add_effects
from pfsrd2.enrichment.level_scaling import MAX_LEVEL, level_conditional, scale_added
from pfsrd2.family_effects import add_ability, select_change
from universal.universal import build_object, walk_sections
from universal.utils import plain_text

_RESISTANCES = "$.defense.hitpoints[*].resistances"
_SPEEDS = "$.offense.speed.movement"
# Every family here also raises the level by 1. The engine reads a select's
# condition after that, and print means the level before it.
_LEVELS_GAINED = 1


class _Form(NamedTuple):
    option: str
    section: str
    level: int  # the least level a creature can have before it gets the family
    printed: str  # the page's sentence with that level
    replaced: dict  # ability of the form -> how to write it out from the family's own
    resists: tuple = ()  # (resistance, its printed exception, the form's exception)
    dcs: tuple = ()  # (ability whose DC is on another page, its column of the spell DC table)


def _reworded(own, form, says, old, new):
    """The family's own ability, with `old` changed to `new`, as the form's text `says`."""
    assert form["text"].endswith(says), f"{form['name']}: {form['text']!r}"
    assert own["effect"].count(old) == 1, f"{form['name']}: {old!r} in {own['effect']!r}"
    return {**own, "effect": own["effect"].replace(old, new)}


def _drained_2(own, form):
    return _reworded(own, form, "is drained 2 instead of 1.", "drained 1", "drained 2")


def _essence_2(own, form):
    says = "is drained 2 and stupefied 2 instead of 1."
    return _reworded(own, form, says, "drained 1 and stupefied 1", "drained 2 and stupefied 2")


def _with_more(own, form, key, lead, start):
    """The family's own ability, and after it what the form's text adds to it."""
    assert form["text"].startswith(lead), f"{form['name']}: {form['text']!r}"
    links = own.get("links", []) + form.get("links", [])
    text = f"{own[key]} {start}{form['text'].removeprefix(lead)}"
    return {**own, key: text, "links": links}


def _alters_memories(own, form):
    return _with_more(own, form, "effect", "As a basic vetalarana, but the ", "The ")


def _more_innate_spells(own, form):
    # Each spell's own text says how often: one frequency can't cover both
    own = {k: v for k, v in own.items() if k != "frequency"}
    return _with_more(own, form, "text", "As nosferatu, but they ", "They ")


_NOSFERATU_OVERLORD = _Form(
    "Nosferatu Overlord",
    "Nosferatu Overlord Abilities",
    14,
    "be 14th level or higher to become a nosferatu overlord",
    {"Divine Innate Spells": _more_innate_spells},
)
_TRUE_VAMPIRE = _Form(
    "True Vampire",
    "True Vampire Abilities",
    5,
    "at least level 5 before becoming a true vampire",
    {"Drink Blood": _drained_2},
    ("physical", "except silver", "except magical silver"),
)
_STRIGOI_PROGENITOR = _Form(
    "Strigoi Progenitor",
    "Strigoi Progenitor Abilities",
    13,
    "A creature below level 13 is not a significant enough host to become a strigoi progenitor.",
    {"Drink Essence": _essence_2},
)
# Family aonid -> its stronger form
_FORMS = {
    # Bestiary p. 319, Monster Core p. 335
    97: _TRUE_VAMPIRE,
    480: _TRUE_VAMPIRE,
    # Bestiary 2 p. 275
    159: _Form(
        "Vrykolakas Master",
        "Vrykolakas Master Abilities",
        9,
        "Creatures of 9th level or higher can become a vrykolakas master",
        {"Drink Blood": _drained_2},
    ),
    # Bestiary 3, Monster Core 2
    273: _NOSFERATU_OVERLORD,
    630: _NOSFERATU_OVERLORD,
    # Book of the Dead
    286: _Form(
        "Jiang-Shi Minister",
        "Jiang-Shi Minister Abilities",
        13,
        "at least level 13 before becoming a minister",
        {},
        ("physical", "except darkwood", "except magical darkwood"),
    ),
    311: _Form(
        "Vetalarana Manipulator",
        "Vetalarana Manipulator Abilities",
        10,
        "at least 10th level before making it a vetalarana manipulator",
        {"Drain Thoughts": _alters_memories},
        ("physical", "except cold iron", "except magical cold iron"),
    ),
    # Shadows at Sundown
    314: _STRIGOI_PROGENITOR._replace(
        resists=(
            "all physical",
            "except silver weapons or weapons that shed at least 5 feet of bright light",
            "except magical silver weapons or magical weapons that shed at least 5 feet of bright "
            "light",
        )
    ),
    # Pathfinder #215. It prints no other resistance for the progenitor, and gives Dominate "As
    # true vampire", whose DC is Monster Core's (ruling on PFSRD2-Parser-d6lx)
    564: _STRIGOI_PROGENITOR._replace(dcs=(("Dominate", "high"),)),
}

# Family aonid -> what a member may become, as printed
_MAY_BECOME = {
    51: ("Evil", "Many become evil."),
    52: ("Evil", "it usually becomes evil."),
    97: ("Evil", "usually becomes evil."),
    286: ("Evil", "usually becomes evil."),
    291: ("Evil", "its alignment is usually adjusted to evil."),
    311: ("Evil", "usually becomes evil."),
    314: ("Evil", "almost always becomes evil."),
    418: ("Unholy", "Many become unholy."),
    419: ("Unholy", "it usually becomes unholy."),
    438: ("Unholy", "usually becomes unholy."),
    480: ("Unholy", "usually the unholy trait."),
    564: ("Unholy", "almost always becomes unholy."),
}


def family_forms_pass(struct):
    """Add the stronger form, and "usually evil" or "unholy", after the family's other changes."""
    aonid = struct["aonid"]
    if aonid in _FORMS:
        struct["monster_family"]["changes"].append(_form_change(struct, _FORMS[aonid]))
    if aonid in _MAY_BECOME:
        struct["monster_family"]["changes"].append(_may_become_change(struct, *_MAY_BECOME[aonid]))


def _form_change(struct, form):
    (section,) = (s for s in walk_sections(struct["sections"]) if s.get("name") == form.section)
    printed = plain_text(section["text"])
    sentence = _sentence_with(form.printed, [printed], struct["name"])
    own = _own_abilities(struct)
    abilities = {a["name"]: a for a in section["abilities"]}
    says_typical = {n for n, a in abilities.items() if n in own}
    assert says_typical == set(form.replaced), f"{struct['name']}: also has {says_typical}"

    effects = _resistance_effects(struct, form, printed)
    for name, ability in abilities.items():
        ability = copy.deepcopy(ability)
        target = ability_target(ability)
        if name in own:
            target, typical = own[name]
            ability = form.replaced[name](typical, ability)
            effects.append(_removes(target, name))
        fills = save_fills(ability, target, dict(form.dcs).get(name))
        effects += [add_ability(ability, target), *fills]
        if name in _ALSO:
            effects += _ALSO[name](own)
    scale_added(effects, 0)
    notes = (
        f"For a creature of level {form.level} or higher, before it gets this family. An ability "
        "that print words as a change to the typical one replaces it, written out in full."
    )
    option = {"name": form.option, "effects": effects}
    change = select_change(sentence, [option], notes, target=CATEGORY_TARGETS["automatic"])
    change["effects"][0]["conditional"] = level_conditional(form.level + _LEVELS_GAINED, MAX_LEVEL)
    return change


def _own_abilities(struct):
    """name -> (target, ability) of what the family always gives."""
    return {
        e["item"]["name"]: (e["target"], e["item"])
        for c in struct["monster_family"]["changes"]
        for e in c.get("effects", [])
        if e["operation"] == "add_items" and "item" in e
    }


def _removes(target, name):
    return {"target": target, "operation": "remove_item", "name": name}


def _resistance_effects(struct, form, printed):
    """The form keeps the family's resistance, with a narrower exception."""
    assert bool(form.resists) == (
        "Resistances" in printed
    ), f"{struct['name']}: {form.section} prints Resistances, or no longer does"
    if not form.resists:
        return []
    name, old, new = form.resists
    given = [
        m["name"]
        for c in struct["monster_family"]["changes"]
        for e in c.get("effects", [])
        if e["target"] == _RESISTANCES and e["item"]["name"] == name
        for m in e["item"]["modifiers"]
    ]
    # None are given while the store has no effects for the family's change yet
    assert set(given) <= {old}, f"{struct['name']}: the {name} resistance is {set(given)}"
    target = f"{_RESISTANCES}{name_filter(name)}.modifiers{name_filter(old)}.name"
    return [{"target": target, "operation": "replace", "value": new}]


def _flies(own):
    """The progenitor's fly Speed, "instead of being able to levitate at will"."""
    target, _ = own["Levitation"]
    walk = f"{_SPEEDS}{name_filter('walk', 'movement_type')}.value"
    fly = build_object(
        "stat_block_section", "speed", "fly", {"movement_type": "fly", "unit": "feet"}
    )
    return [
        _removes(target, "Levitation"),
        {"target": _SPEEDS, "operation": "add_item", "item": fly, "value_from": walk},
    ]


def _no_revulsion(own):
    """ "They no longer have the Revulsion vulnerability"."""
    target, ability = own["Jiang-shi Vulnerabilities"]
    lead, *vulnerabilities = ability["text"].split("\n* ")
    kept = [v for v in vulnerabilities if not v.startswith("**Revulsion**")]
    assert len(kept) == len(vulnerabilities) - 1, f"No Revulsion in {ability['text']!r}"
    text = "\n* ".join([lead, *kept])
    return [_removes(target, ability["name"]), add_ability({**ability, "text": text}, target)]


# What an ability of a form changes besides adding itself
_ALSO = {"Fly Speed": _flies, "Dark Enlightenment": _no_revulsion}


def _may_become_change(struct, becomes, printed):
    evil = becomes == "Evil"
    effects = [becomes_evil_effect()] if evil else trait_add_effects(becomes)
    changes = struct["monster_family"]["changes"]
    texts = [s["text"] for s in (*walk_sections(struct["sections"]), *changes) if "text" in s]
    sentence = _sentence_with(printed, map(plain_text, texts), struct["name"])
    # The extractor reads "usually the unholy trait" as always: the pick takes that over
    for change in changes:
        if "effects" in change and plain_text(change["text"]).endswith(printed):
            change["effects"] = [e for e in change["effects"] if e not in effects]
    always = [c["text"] for c in changes if any(e in effects for e in c.get("effects", []))]
    assert not always, f"{struct['name']}: also becomes {becomes} without the pick: {always}"
    notes = f'Print says "{sentence}" Pick {becomes} to follow that.'
    return select_change(
        sentence,
        [{"name": becomes, "effects": effects}],
        notes,
        target="$.creature_type.traits",
        category="traits",
    )


def _sentence_with(words, texts, name):
    # Not split_sentences: the vetalarana's sentence has a semicolon
    found = [s.strip(" -") for t in texts for s in re.split(r"(?<=\.)\s+", t) if words in s]
    assert found, f"{name}: no longer says {words!r}"
    return found[0]
