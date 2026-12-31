"""A snare's saving throw and damage as fields (PFSRD2-Parser-lit9).

Rulings (pm-masterwork-tools and 521-Architect, 2026-12-31, on the bead):
- saving_throw is the snare's one save, a single save_dc. A second printed DC (an Escape,
  a flat check) stays text.
- damage is what the text deals when the snare triggers. If it deals none there, what a
  failed save deals ("As success, ..." includes the success's damage). Never the
  critical-failure amount, and nothing a failure adds on top of the trigger damage.
- A choice made when the snare is crafted (Striking Snare) is one entry: both types in
  damage_type, the choice in notes.
"""

import re

from pfsrd2.bomb_grades import DAMAGE_ENTRY, damage_entry
from pfsrd2.enrichment.regex_extractor import extract_save_dc

# Snares that print dice but get no damage entry. A snare with dice and no entry that is
# not here fails the parse, and so does one here that gets an entry.
NO_DAMAGE = {
    "Bomb Snare": "three times a component bomb's damage, which the snare doesn't fix",
    "Hampering Snare": "1d4 is how many rounds it lasts",
    "Rusting Snare": "it damages an item, not the creature",
    "Tar Rocket Snare": "only a critical failure deals damage",
    "Trip Snare": "only a critical failure deals damage",
}
_AFTER_TRIGGER = re.compile(r"(?:^|(?<=\.)\s+)On a (?:critical )?(?:failure|failed|success)")
_CHOICE = re.compile(
    r"\bif you choose (?P<choice>\w+)[^;.]*?, (?:the snare|it) deals (?P<amount>\d+d\d+) "
    r"(?P<type>[a-z]+) damage",
    re.I,
)
_DICE = re.compile(r"\d+d\d+")
_MINUS = ("-", "\u2013", "\u2212")


def snare_pass(struct):
    sb = struct.get("stat_block") or {}
    if sb.get("item_category") != "Snares":
        return
    name, text, results = struct["name"], sb["text"], sb.get("save_results") or {}
    save = read_save(text, name)
    if save:
        sb["saving_throw"] = save
    printed = " ".join([text, *(v for v in results.values() if isinstance(v, str))])
    if name in NO_DAMAGE:
        assert _DICE.search(printed), f"{name}: on NO_DAMAGE but prints no dice"
        return
    damage = read_damage(text, results)
    assert damage or not _DICE.search(printed), f"{name}: prints dice but no damage was read"
    if damage:
        sb["damage"] = damage


def read_save(text, name):
    """The one save_dc the snare prints, or None. Flat checks are not the snare's save."""
    saves = [s for s in extract_save_dc(text) if s.get("save_type") != "Flat Check"]
    assert len(saves) <= 1, f"{name}: {len(saves)} saves: {[s['text'] for s in saves]}"
    if not saves:
        return None
    save = saves[0]
    assert save.get("save_type"), f"{name}: a DC with no save: {save['text']!r}"
    # "a basic DC 19 Reflex save" (Boom Snare): extract_save_dc only reads "DC 19 basic Reflex"
    if re.search(rf"\bbasic DC {save['dc']}\b", text):
        save["basic"] = True
    return save


def read_damage(text, results):
    trigger = _AFTER_TRIGGER.split(text, maxsplit=1)[0]
    damage = _choice(trigger) or _read(trigger)
    if damage:
        return damage
    failure = results.get("failure") or ""
    if failure.startswith("As success"):
        return _read(results.get("success") or "") + _read(failure)
    return _read(failure)


def _read(text):
    out = []
    for m in DAMAGE_ENTRY.finditer(text):
        if text[m.start() - 1 : m.start()] in _MINUS:  # "a –1 circumstance penalty", not damage
            continue
        entry = damage_entry(m, text)
        assert not entry.pop("_additional", False), f"Unread snare damage: {text!r}"
        out.append(entry)
    return out


def _choice(text):
    """One entry for "If you choose stones, ... 9d8 bludgeoning; if you choose spikes, ..."."""
    picks = list(_CHOICE.finditer(text))
    if not picks:
        return []
    assert len(picks) > 1 and len({p["amount"] for p in picks}) == 1, f"Unread choice: {text!r}"
    entry = damage_entry(DAMAGE_ENTRY.match(f"{picks[0]['amount']} damage"), text)
    entry["damage_type"] = " or ".join(p["type"] for p in picks)
    entry["notes"] = "; ".join(f"{p['choice']}: {p['type']}" for p in picks) + (
        "; chosen when the snare is crafted"
    )
    return [entry]
