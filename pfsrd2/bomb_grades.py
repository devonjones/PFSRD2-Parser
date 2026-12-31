"""Structured attack bonus and damage on alchemical bomb grades (PFSRD2-Parser-1qo4).

A bomb prints each grade's numbers only in prose: "You gain a +1 item bonus to attack
rolls. The bomb deals 2d8 fire damage, 2 persistent fire damage, and 2 fire splash
damage." This reads that prose into `attack_bonus` and `damage` on each variant. What
print doesn't say is never filled in: damage printed with no type gets no damage_type.
A grade that prints an amount this can't read fails the parse.
"""

import copy
import re

from pfsrd2.enrichment.regex_extractor import DAMAGE_TYPES

_BONUS = re.compile(
    r"^You gain a \+(?P<v>\d+) (?:item )?bonus to attack rolls(?:\.$|, (?:and )?)|"
    r"^The item bonus is \+(?P<w>\d+)\.$"
)
_DEALS = re.compile(r"^(?:The (?:bomb|ampoule) deals|It deals|The target takes) (?=\d)")
DAMAGE_ENTRY = re.compile(
    r"(?P<amount>\d+d\d+|\d+) (?:points of )?"
    r"(?P<words>(?:(?:persistent|nonlethal|additional|[a-z]+) )*?)"
    r"(?P<splash>splash )?damage"
    r"(?: to (?P<against>nindorus|applicable targets))?"
    r"(?: that (?P<note>ignores up to \d+ hardness from metal))?"
)
_JOIN = re.compile(r"^(?:, and |, as well as |, | and | plus )")
# What may follow the damage list in the same sentence: no amount of damage in any of them.
_TAIL = re.compile(
    r"^(?:, and (?:the DC is \d+|the target takes a \u2013\d+-foot penalty"
    r"|the target is (?:enfeebled \d+ until the start of your next turn|stupefied \d+)"
    r"|fascinates the target while the persistent damage lasts))?\.$"
)
# Sentences that mention damage without dealing any. A closed list: anything else that
# says "damage" must read as damage, or the parse fails.
_NOT_DEALT = [
    re.compile(
        r"^The target gains weakness \d+ to [a-z, ]+ damage, and the ?Medicine DC is \d+\.$"
    ),
    re.compile(
        r"^Undead with a particular vulnerability to sunlight \(such as vampires or wraiths\) take"
        r" the maximum amount of positive damage from bottled sunlight \(\d+ instead of \d+d\d+\)\.$"
    ),
    re.compile(
        r"^Medium or smaller creatures who take splash damage are pushed \d+ feet away from the"
        r" target, and then, if the target is Large or smaller, it is pushed \d+ feet away from"
        r" you\.$"
    ),
    re.compile(
        r"^A creature that takes splash damage from the bomb (?:and fails a DC \d+ Fortitude save"
        r" is (?:dazzled for 1 round as glowing silver particles cling to its face|blinded for 1"
        r" round and then dazzled for 1 round thereafter)|is dazzled for 1 round unless it fails"
        r" a DC \d+ Fortitude save, in which case it's permanently blinded)\.$"
    ),
    re.compile(
        r"^On a critical hit, a living creature taking persistent fire damage from a tallow bomb is"
        r" sickened \d+ from the stench of burning fat and can't reduce its sickened value below \d+"
        r" while the persistent fire damage lasts\.$"
    ),
    re.compile(
        r"^Creatures other than the target within these two lines take splash damage \(typically"
        r" \d+ squares take splash damage for a Medium creature\)\.$"
    ),
    re.compile(
        r"^In addition, a target made of metal, wearing metal armor, or using metal weapons takes"
        r" persistent force damage and is clumsy \d+ and enfeebled \d+ while taking the persistent"
        r" damage\.$"
    ),
    re.compile(
        r"^As normal, positive damage harms only undead and other creatures with negative healing\.$"
    ),
    re.compile(
        r"^As long as the bleed damage persists, the target also takes a \u2013\d+-foot penalty to"
        r" its speed\.$"
    ),
    re.compile(
        r"^A (?:thunderstone|blasting stone) deals the listed sonic damage and sonic splash damage,"
        r" and each creature within \d+ feet of the space in which the stone exploded must succeed"
        r" at a Fortitude saving throw with the listed DC or be deafened until the end of its next"
        r" turn\.$"
    ),
    re.compile(
        r"^The target can end any penalties, conditions, and persistent damage caused by the bomb by"
        r" Escaping or spending a total of \d+ Interact actions to pry themselves free of the ooze\.$"
    ),
    re.compile(
        r"^On a hit, the target also gains weakness to acid, fire, and slashing damage for \d+"
        r" rounds\.$"
    ),
    re.compile(r"^The persistent damage can last up to \d+ minute\.$"),
    re.compile(
        r"^Instead of using steelscour as a bomb, you can pour it on an adjacent unattended metal"
        r" object with an Interact action, automatically dealing the listed persistent acid damage"
        r" for \d+ rounds with not flat check to end the condition\.$"
    ),
]
# A fixed amount in the item's main text applies to every grade. "deals 1 acid damage, the
# listed ..." puts it first; an extra effect on a hit ("On a hit, the target takes 1
# persistent bleed damage") goes last.
_MAIN_FIRST = re.compile(r"\bdeals (?=\d+ [a-z ]*damage, the listed )")
_MAIN_FIRST_TAIL = re.compile(r"^(?:,(?: and)? the listed [a-z ]+ damage)+\.$")
_MAIN_LAST = re.compile(r"^On a hit, the target takes (?=\d)")
_MAIN_LAST_TAIL = re.compile(r"^(?: from the crystals embedded in its flesh)?\.$")
# A number anywhere and "damage" in any case or form: the sentence deals damage unless a
# read form reads it whole or a _NOT_DEALT sentence says not.
_NUMBER = re.compile(r"\d+(?:d\d+)?")
_DAMAGE = re.compile(r"damag", re.I)
# Said of one entry, kept on it word for word (PM 2026-12-29).
_ENTRY_NOTES = {
    "For any ability that depends on the number of weapon dice bottled sunlight has, count only"
    " the positive damage dice.",
}


def bomb_grade_pass(struct):
    """Set attack_bonus and damage on each grade of a Bomb-trait item."""
    sb = struct.get("stat_block") or {}
    if not any(t.get("name") == "Bomb" for t in sb.get("traits") or []):
        return
    first, last = read_main(sb.get("text") or "")
    variants = sb.get("variants") or []
    for variant in variants:
        bonus, damage = read_grade(variant["text"])
        if bonus is None and not damage:
            continue
        damage = copy.deepcopy(first) + damage + copy.deepcopy(last)
        if bonus is not None:
            variant["attack_bonus"] = {
                "type": "bonus",
                "subtype": "attack",
                "bonus_type": "item",
                "bonus_value": bonus,
            }
        if damage:
            variant["damage"] = damage
    assert not (first or last) or any(
        "damage" in v for v in variants
    ), f"Fixed bomb damage but no grades: {sb.get('name')!r}"


def read_main(text):
    """([entries first], [entries last]): the fixed amounts in an item's main text.

    "The listed ..." adds nothing. A sentence with a number and "damage" must be one of the
    two read forms or a _NOT_DEALT sentence, or the parse fails.
    """
    first, last = [], []
    for sentence in _sentences(text):
        if not (_NUMBER.search(sentence) and _DAMAGE.search(sentence)):
            continue
        m = _MAIN_FIRST.search(sentence) or _MAIN_LAST.match(sentence)
        if m:
            assert len(_NUMBER.findall(sentence)) == 1, f"Unread bomb damage: {sentence!r}"
            rest = sentence[m.end() :]
            e = DAMAGE_ENTRY.match(rest)
            assert e, f"Unread bomb damage: {sentence!r}"
            entry = damage_entry(e, sentence)
            assert not entry.pop("_additional", False), f"Unread bomb damage: {sentence!r}"
            if m.re is _MAIN_FIRST:
                assert _MAIN_FIRST_TAIL.match(rest[e.end() :]), f"Unread bomb damage: {sentence!r}"
                first.append(entry)
            else:
                assert _MAIN_LAST_TAIL.match(rest[e.end() :]), f"Unread bomb damage: {sentence!r}"
                last.append(entry)
            continue
        assert any(p.match(sentence) for p in _NOT_DEALT), f"Unread bomb damage: {sentence!r}"
    return first, last


def _sentences(text):
    return [s for s in re.split(r"(?<=\.)\s+", " ".join(text.split())) if s]


def read_grade(text):
    """(attack bonus or None, [attack_damage]) from one grade's text."""
    bonus, damage, notes = None, [], []
    for sentence in _sentences(text):
        m = _BONUS.match(sentence)
        if m:
            assert bonus is None, f"Two attack bonuses: {text!r}"
            bonus = int(m.group("v") or m.group("w"))
            sentence = sentence[m.end() :]
            if not sentence:
                continue
            sentence = sentence[0].upper() + sentence[1:]
        if sentence in _ENTRY_NOTES:
            notes.append(sentence)
            continue
        m = _DEALS.match(sentence)
        if m:
            damage.extend(_entries(sentence[m.end() :], sentence))
            continue
        if any(p.match(sentence) for p in _NOT_DEALT):
            continue
        assert not (
            re.search(r"\d+d\d+", sentence) or _DAMAGE.search(sentence)
        ), f"Unread bomb damage: {sentence!r}"
        assert not re.search(r"bonus|\+\d", sentence, re.I), f"Unread attack bonus: {sentence!r}"
    for note in notes:
        marked = [d for d in damage if d.pop("_additional", False)]
        assert len(marked) == 1, f"No one entry for the note: {note!r}"
        marked[0]["notes"] = note
    for d in damage:
        d.pop("_additional", None)
    return bonus, damage


def _entries(rest, sentence):
    out = []
    while True:
        m = DAMAGE_ENTRY.match(rest)
        assert m, f"Unread bomb damage: {sentence!r}"
        out.append(damage_entry(m, sentence))
        rest = rest[m.end() :]
        tail = _TAIL.match(rest)
        if tail:
            return out
        j = _JOIN.match(rest)
        assert j, f"Unread bomb damage: {sentence!r}"
        rest = rest[j.end() :]


def damage_entry(m, sentence):
    entry = {"type": "stat_block_section", "subtype": "attack_damage", "formula": m["amount"]}
    dice = re.fullmatch(r"(\d+)d(\d+)", m["amount"])
    if dice:
        entry["dice_count"], entry["die_size"] = int(dice[1]), int(dice[2])
    words = m["words"].split()
    for flag in ("persistent", "nonlethal"):
        if flag in words:
            words.remove(flag)
            entry[flag] = True
    if "additional" in words:
        words.remove("additional")
        entry["_additional"] = True
    assert len(words) <= 1 and all(
        w in DAMAGE_TYPES for w in words
    ), f"Unread bomb damage type {words}: {sentence!r}"
    if words:
        entry["damage_type"] = words[0]
    if m["splash"]:
        entry["splash"] = True
    if m["against"]:
        entry["against"] = m["against"]
    if m["note"]:
        entry["notes"] = m["note"]
    return entry
