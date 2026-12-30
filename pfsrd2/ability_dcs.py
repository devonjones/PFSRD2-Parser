"""Give a granted ability the save DC that print states as a rule.

"Use the moderate spell DC for the ghoul's level" has no number. The number is
known only on the creature, so each such save gets a `fill` effect: the engine
looks the DC up by the creature's level and writes it where the save has none.

"The lich's spell DC – 4" and "the same DC as the ravener's breath ability" are
rules too: their fill copies another DC of the creature. So is the divine warden's,
whose new abilities use the creature's highest DC, or the moderate one if it has none.
"""

import copy
import re

from pfsrd2.ability_enrichment import _walk_abilities
from pfsrd2.ability_placement import ABILITIES_WITH_DCS, SPELL_DC
from pfsrd2.constants import BREATHS
from pfsrd2.enrichment.change_extractor import name_filter
from pfsrd2.enrichment.level_scaling import add_items_with_sinks
from universal.creatures import SAVE_TYPES
from universal.universal import build_object, test_key_is_value, walk, walk_sections
from universal.utils import split_sentences

_LEVEL = "$.creature_type.level"
# The printed column -> the engine's operator. "High" and "moderate" are columns
# of the spell DC table; "standard" and "hard" are DCs by level.
_OPERATORS = {
    "high": "high_spell_dc_for_level",
    "moderate": "moderate_spell_dc_for_level",
    "standard": "dc_for_level",
    "hard": "dc_for_level + 2",
    None: "dc_for_level",
}
_OF_LEVEL = r"DC (?:for|of) (?:an? creature of )?(?:the|its|their)\b(?: [\w'’]+){0,3} level\b"
# What print puts after the rule. Anything else, such as "(–2)", may change the DC
_END = r"(?=[.;)]|$| \(GM Core|,? and | (?:for|from|on|or) )"
_RULE = re.compile(
    r"(?<!very )(?<!ly )\b(?:(high|moderate|standard|hard) (?:spell )?|the (?=DC of ))"
    rf"{_OF_LEVEL}"
    rf"(?P<less> [-–] 1\b)?{_END}"
)
# One sentence for every ability of the family (both ghouls)
_FAMILY_RULE = re.compile(
    rf"The save DC for all abilities uses the (?:(high|moderate) spell )?{_OF_LEVEL}" rf"{_END}"
)
_MAY_BE_FAMILY_RULE = re.compile(r"\b(?:all|any|each|every|these)\b[^.;]*\babilit(?:y|ies)\b", re.I)
# Printed with the +1 to DCs, about the creature before it got the family
_NO_LISTED_DCS = re.compile(
    r"If the (?:base )?creature didn't have any listed DCs, use the moderate DC for a creature"
    r" of its level for any new abilities that require a DC\."
)
# Family -> whether an ability needs that sentence: the floodslain's use its save DCs
_NO_LISTED_DCS_FAMILIES = {"Divine Warden": True, "Floodslain Creature": False}
# A counteract level (nymph queen) is not the creature's
_MAY_BE_RULE = re.compile(
    r"\bDCs?\b(?![^.;]*\bcounteract level\b)[^.;]*\blevel\b|\bDCs? by Level\b|\blevel-based DC"
)
_DC_ABILITIES = (*BREATHS, "Captivating Display", "Frightful Presence")
# A DC taken from another DC of the creature. "Against the victim's Fortitude DC"
# is a check, not a save, and so is an Escape DC
_RELATIVE = re.compile(
    r"(?:\bsave against|(?<!equal to the )\bDC of|(?<!Escape )\bDC equal to|\bthe same DC as) the [\w ]+?['’]s "
    rf"(?:spell DC(?: [-–] (?P<less>\d+)\b)?|(?P<save>Fortitude|Reflex|Will) DC"
    rf"|(?P<breath>Breath Weapon|breath ability)|(?P<ability>{'|'.join(_DC_ABILITIES)})(?: DC)?)"
    r"(?=[.;)]|$| or (?!\d))"
    # "takes slashing damage equal to the dragon's Avalanche Breath (with a basic ...)"
    rf"|\bequal to the [\w ]+?['’]s (?P<damage>{'|'.join(BREATHS)}) "
    r"\(with a basic (?:Fortitude|Reflex|Will) save of the same DC\)"
)
_MAY_BE_RELATIVE = re.compile(r"\bsame DC\b|\bDCs? (?:equal|of)\b|['’]s?(?: [\w-]+){0,3} DC\b")
# A spawn's own save, to break free of the vampire that made it
_BREAKS_FREE = re.compile(
    r"can free themselves by succeeding at a Will saving throw against the vampire['’]s Will DC\."
)
# Where the engine's base_has_no_dc looks for a creature's DCs. A flat check's is not one
_LISTED_DCS = (
    SPELL_DC,
    *(f"{p}.saving_throw[?(@.save_type != 'Flat Check')].dc" for p in ABILITIES_WITH_DCS),
)
_SPELL_DC = f"{SPELL_DC} | max"
# "Fortitude or Will save" names both
_SAVE = re.compile(
    r"\b(basic )?(Fortitude|Reflex|Will)"
    r"(?=(?:,? (?:(?:or|and) )?(?:Fortitude|Reflex|Will))*,?(?: sav(?:e|ing)| DC is))"
)
_MAY_BE_SAVE = re.compile(r"\bsav(?:e|ing throw)s?\b", re.I)
_SAVE_NAME = re.compile(r"\b(?:Fortitude|Reflex|Will)\b")
# The save of the dominate spell, and of the plague zombie's zombie rot, which
# the ability's text does not repeat
_SPELL_SAVES = {"Dominate": "Will", "Dominate Animal": "Will", "Plague-Ridden": "Fort"}
# A rule DC that is no save's: a spell list printed as text, and a Perception check
_NOT_A_SAVE = {"Divine Innate Spells", "Operational Flaw"}
# Print gives only the DC, here and on the sample siabrae
_NO_SAVE_NAMED = {"Miasma"}
_OFFENSE = "$.offense.offensive_actions"


def ability_dcs_pass(struct, key):
    """Add the fill effects, and the saves they fill, to a family or template and its subtypes."""
    rules = struct[key]
    found = [r for r in (_family_rule(struct), _no_listed_dcs_rule(rules)) if r]
    assert len(found) <= 1, f"{struct['name']}: {len(found)} DC rules for all abilities"
    family_rule = found[0] if found else None
    printed = _section_abilities(struct)
    # A section named here would be a grant this pass does not see. A subtype
    # may name one: the engine never applies subtypes.
    walk(rules.get("changes", []), _grants_a_section, _refuse)
    walk(
        rules,
        lambda o: isinstance(o, dict) and o.get("operation") == "add_item",
        lambda add, _parent: _assert_no_dc(add["target"], add.get("item"), family_rule),
    )
    for part in walk_sections([rules], "subtypes"):
        _fill_changes(part, family_rule, printed)


def level_dc_text(column):
    """The text of a save whose printed DC column is not in the ability's own text."""
    assert column and column in _OPERATORS, f"no such DC: {column}"
    kind = "spell DC" if column in ("high", "moderate") else "DC"
    return f"{column} {kind} for its level"


def save_fills(ability, target, column=None):
    """The fill effects for the save of an ability that an option adds at `target`.

    The DC is the one the ability's own text states as a rule. With `column`, it
    is that column of the spell DC table, whatever the text says, and the ability
    is given the save it lacks. An ability whose save has no DC in print gets none.
    """
    name = ability["name"]
    if column is None:
        sentence = _supply_save(ability, None)
    else:
        sentences = [s for t in _texts(ability) for s in split_sentences(t)]
        saves = _printed_saves(name, sentences, [])
        assert len(saves) == 1, f"{name}: which save has the DC? {sorted(saves)}"
        assert "saving_throw" not in ability, f"{name}: has a save already"
        sentence = level_dc_text(column)
        ability["saving_throw"] = [_save(*saves.pop(), sentence)]
    return _fills(target, name, sentence) if sentence else []


def breath_dc_pass(struct):
    """Fail if the ravener's fill would copy a DC that is not the creature's breath's own.

    The fill reads the offensive actions, takes the first name in BREATHS that has a DC,
    and copies its highest one.
    """
    breaths = {}
    for category, ability in _walk_abilities(struct):
        if ability["name"] in BREATHS:
            assert category == "offensive", f"{struct['name']}: {ability['name']} is {category}"
            dcs = [s.get("dc") for s in ability.get("saving_throw", [])]
            breaths.setdefault(ability["name"], []).extend(dcs)
    # The first name in the list sets the DC, so it may not leave that to a second breath
    ranked = [breaths[n] for n in BREATHS if n in breaths]
    assert (
        not ranked or any(ranked[0]) or not any(map(any, ranked))
    ), f"{struct['name']}: its breath has no DC and a second breath has: {breaths}"
    for name, dcs in breaths.items():
        # The breath's own save comes first, then the one against its fumes
        highest = max((dc for dc in dcs if dc is not None), default=None)
        assert (
            not dcs or dcs[0] == highest
        ), f"{struct['name']}: {name} has DCs {dcs}, and the ravener would copy the highest"


def _own_dcs(obj, path):
    """The path of every DC in `obj` that is the creature's own: a flat check's is not."""
    if isinstance(obj, dict):
        if "dc" in obj and obj.get("save_type") != "Flat Check":
            yield f"{path}.dc"
        for key, value in obj.items():
            yield from _own_dcs(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for item in obj:
            yield from _own_dcs(item, f"{path}[*]")


def dc_place_pass(struct):
    """Fail on a DC where "increase DCs by 1" would not reach it."""
    known = {SPELL_DC, *(f"{place}.saving_throw[*].dc" for place in ABILITIES_WITH_DCS)}
    # The creature type has the DC to Recall Knowledge, and the family's text
    stat_block = {k: v for k, v in struct["stat_block"].items() if k != "creature_type"}
    unknown = sorted(set(_own_dcs(stat_block, "$")) - known)
    assert not unknown, f"{struct['name']}: a DC in a place no rule for DCs reads: {unknown}"


def _grants_a_section(o):
    return isinstance(o, dict) and str(o.get("source", "")).startswith("$.sections")


def _refuse(effect, _parent):
    raise AssertionError(f"{effect['source']}: a grant this pass cannot read")


def _section_abilities(struct):
    found = []
    walk(
        struct.get("sections", []),
        test_key_is_value("subtype", "ability"),
        lambda ability, _parent: found.append(ability),
    )
    return found


def _family_rule(struct):
    found = set()

    def _read(section, _parent):
        text = section["text"]
        found.update(m[0] for m in _FAMILY_RULE.finditer(text))
        unread = [s for s in _by_level(text, _FAMILY_RULE) if _MAY_BE_FAMILY_RULE.search(s)]
        assert (
            not unread
        ), f"{struct['name']}: a DC for all abilities this pass cannot read: {unread}"

    walk(
        struct.get("sections", []),
        lambda o: isinstance(o, dict) and isinstance(o.get("text"), str),
        _read,
    )
    assert len(found) <= 1, f"{struct['name']}: {len(found)} DC sentences for all abilities"
    return found.pop() + "." if found else None


def _no_listed_dcs_rule(rules):
    name = rules["name"]
    texts = [
        c["text"] for part in walk_sections([rules], "subtypes") for c in part.get("changes", [])
    ]
    found = [m[0] for t in texts for m in _NO_LISTED_DCS.finditer(t)]
    expected = 1 if name in _NO_LISTED_DCS_FAMILIES else 0
    assert len(found) == expected, f"{name}: {len(found)} sentences on a creature without DCs"
    unread = [s for t in texts for s in _by_level(t, _NO_LISTED_DCS)]
    assert not unread, f"{name}: a DC by level in a change this pass cannot read: {unread}"
    return found[0] if _NO_LISTED_DCS_FAMILIES.get(name) else None


def _fill_changes(rules, family_rule, printed):
    changes = rules.get("changes", [])
    last = {}
    dcs = {}
    for add, pick, ability in list(_grants(rules, family_rule)):
        # The section's copy of the ability stays equal to the granted one
        copies = [a for a in printed if a == ability]
        sentence = _supply_save(ability, family_rule)
        if not sentence:
            continue
        for a in copies:
            a["saving_throw"] = copy.deepcopy(ability["saving_throw"])
        fills = _fills(add["target"], ability["name"], sentence)
        # The target is a name, so a fill reaches every ability of that name
        values = [f["value_from"] for f in fills]
        dc = dcs.setdefault(fills[0]["target"], values)
        assert dc == values, f"{ability['name']}: two DCs for one name"
        # The engine applies a pick after every change. Any other fill must
        # follow the level change and the family's own +1 to DCs.
        if pick:
            pick(fills)
        else:
            last.setdefault(sentence, []).extend(fills)
    for sentence, effects in last.items():
        change = build_object("stat_block_section", "change", "", {"text": sentence})
        del change["name"]
        change.update(change_category="abilities", effects=effects)
        changes.append(change)


def _grants(rules, family_rule):
    """(add_items effect, what adds effects to its option if it is a pick, ability)"""
    changes = rules.get("changes", [])
    every = [a for part in (rules, *changes) for a in part.get("abilities", [])]
    for change in changes:
        own = change.get("abilities", [])
        pool = {a["name"]: a for a in own}
        assert len(pool) == len(own), f"two abilities of one name in {change['text']!r}"
        for effect in change.get("effects", []):
            for add, sink in add_items_with_sinks(effect, change["effects"]):
                pick = sink if effect["operation"] == "select" else None
                for ability in _granted(add, pool, every, family_rule):
                    yield add, pick, ability


def _granted(add, pool, every, family_rule):
    if "item" in add:
        return [add["item"]]
    if "names" in add:
        return [pool[name] for name in add["names"]]
    if not _grants_a_section(add):
        _assert_no_dc(add["source"], every, family_rule)
    return []


def _assert_no_dc(where, granted, family_rule):
    """Fail if a grant that gets no save here prints a DC as a rule, or a save the family's rule covers."""
    lost = [s for t in _texts(granted) for s in (*_by_level(t), *_relative(t))]
    if family_rule:
        walk(
            granted,
            lambda o: isinstance(o, str) and _SAVE_NAME.search(o),
            lambda text, _parent: lost.append(text),
        )
    assert not lost, f"{where}: a DC this pass cannot place: {lost}"


def _by_level(text, read=None):
    """The sentences with a DC by level, not counting one that `read` matches."""
    return [s for s in split_sentences(text) if _MAY_BE_RULE.search(_without(read, s))]


def _relative(text, read=None):
    """The sentences with a save against another DC, not counting one that `read` matches."""
    return [
        s
        for s in split_sentences(text)
        if _MAY_BE_SAVE.search(s) and _MAY_BE_RELATIVE.search(_without(read, s))
    ]


def _without(read, sentence):
    return read.sub(".", sentence, count=1) if read else sentence


def _supply_save(ability, family_rule):
    """The printed DC sentence of the ability's save, which is added if missing."""
    name = ability["name"]
    saves = [s for s in ability.get("saving_throw", []) if s.get("save_type") != "Flat Check"]
    # An ability granted twice already has its sentence in the save it was given
    sentences = [s for t in _texts(ability) for s in split_sentences(t) if s != family_rule]
    rules = list(dict.fromkeys(s for s in sentences if _RULE.search(s) or _RELATIVE.search(s)))
    unread = [s for s in sentences if _by_level(s, _RULE)]
    assert not unread, f"{name}: a DC by level this pass cannot read: {unread}"
    unread = [
        s
        for s in sentences
        if _relative(_without(_RULE, s), _RELATIVE) and not _BREAKS_FREE.search(s)
    ]
    assert not unread, f"{name}: a DC from another DC this pass cannot read: {unread}"
    if name in _NOT_A_SAVE:
        assert not saves, f"{name}: has a save now"
        return None
    assert len(rules) <= 1, f"{name}: {len(rules)} DC sentences"
    assert rules or name not in _NO_SAVE_NAMED, f"{name}: a DC this pass cannot read: {sentences}"
    more = [s for s in rules if _RELATIVE.search(s) and "DC" in _without(_RELATIVE, s)]
    assert not more, f"{name}: a second DC beside another DC: {more}"
    universal = list(_texts(ability.get("universal_monster_ability", {})))
    printed = _printed_saves(name, sentences, universal)
    if not rules and not (family_rule and (saves or printed)):
        named = [s for s in (*sentences, *universal) if _SAVE_NAME.search(s)]
        assert not (family_rule and named), f"{name}: a save this pass cannot read: {named}"
        return None
    assert not any("dc" in s for s in saves), f"{name}: print gives a rule, the save a number"
    # The fill reaches every save without a DC, so all of them must be the one print names
    printed |= {
        (s.get("save_type"), s.get("basic", False))
        for s in ability.get("saving_throw", [])
        if "dc" not in s
    }
    if name in _NO_SAVE_NAMED:
        printed.add((None, False))
    else:
        assert all(t for t, _basic in printed), f"{name}: a save that is not named"
    assert len(printed) == 1, f"{name}: which save has the DC? {sorted(printed, key=str)}"
    sentence = rules[0] if rules else family_rule
    if not saves:
        ability.setdefault("saving_throw", []).append(_save(*printed.pop(), sentence))
    return sentence


def _texts(o):
    """Every string printed in an ability: a rule under "failure" or in a stage counts too."""
    if isinstance(o, str):
        yield o
    elif isinstance(o, list):
        for x in o:
            yield from _texts(x)
    elif isinstance(o, dict):
        for key, x in o.items():
            # Links and a save's modifiers repeat text; _printed_saves reads the universal rule
            if key not in ("links", "modifiers", "universal_monster_ability"):
                yield from _texts(x)


def _printed_saves(name, sentences, universal):
    """{(save, whether it is basic)}, from the ability, else its universal rule or its spell."""
    for texts in (sentences, universal):
        printed = {(SAVE_TYPES[m[2]], bool(m[1])) for t in texts for m in _SAVE.finditer(t)}
        if printed:
            return printed
    return {(_SPELL_SAVES[name], False)} if name in _SPELL_SAVES else set()


def _save(save_type, basic, sentence):
    save = {
        "type": "stat_block_section",
        "subtype": "save_dc",
        "text": sentence,
    }
    if save_type:
        save["save_type"] = save_type
    if basic:
        save["basic"] = True
    return save


def _fills(target, name, sentence):
    # The JS engine resolves an index and the Go engine does not
    assert not re.search(r"\[-?\d+\]", target), f"{name}: numeric index in {target!r}"
    wrapped = ".ability" if target == _OFFENSE else ""
    fill = {
        "operation": "fill",
        "target": f"{target}{name_filter(name)}{wrapped}.saving_throw[*].dc",
    }
    if _NO_LISTED_DCS.search(sentence):
        (moderate,) = _values(name, sentence)
        return [
            {**fill, "value_from": moderate, "conditional": "base_has_no_dc"},
            *_highest_listed_dc(fill),
        ]
    return [{**fill, "value_from": value} for value in _values(name, sentence)]


def _highest_listed_dc(fill):
    """The effects that give a save the creature's highest DC. Print doesn't say which: our reading."""
    highest = [f"{dcs} | max" for dcs in _LISTED_DCS]
    # The fills give the DC of the first place that has one, and these raise it to a higher one.
    # The engine applies one raise_to for each target, so each gets a filter of its own, true of
    # any DC
    raises = [
        {
            "operation": "raise_to",
            "target": fill["target"].replace("[*].dc", f"[?(@.dc > {n})].dc"),
            "value_from": value,
        }
        for n, value in enumerate(highest[1:])
    ]
    return [*({**fill, "value_from": value} for value in highest), *raises]


def _values(name, sentence):
    """Where the DC comes from: one place, or for a breath every name it can have."""
    relative = _RELATIVE.search(sentence)
    if not relative:
        rule = _RULE.search(sentence) or _FAMILY_RULE.search(sentence)
        operator = _OPERATORS[rule[1]]
        if rule.groupdict().get("less"):
            assert operator == "dc_for_level", f"{name}: {sentence!r}"
            operator += " - 1"
        return [f"{_LEVEL} | {operator}"]
    if relative["save"]:
        return [f"$.defense.saves.{SAVE_TYPES[relative['save']].lower()}.value | max + 10"]
    named = relative["ability"] or relative["damage"]
    if named == "Frightful Presence":
        return [f"$.defense.automatic_abilities{name_filter(named)}.saving_throw[*].dc | max"]
    if relative["breath"] or named:
        names = BREATHS if relative["breath"] else [named]
        return [f"{_OFFENSE}{name_filter(n)}.ability.saving_throw[*].dc | max" for n in names]
    return [_SPELL_DC + (f" - {relative['less']}" if relative["less"] else "")]
