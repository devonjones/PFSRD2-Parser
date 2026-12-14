"""Parameters a creature supplies to a universal monster ability (PFSRD2-Parser-e3hr).

A usage prints only what the UMA page asks for ("Huge, 3d8+10 bludgeoning,
Rupture 27"). Each grammar splits that short form into fields; whatever it
does not consume is kept in unparsed_prefix / unparsed_suffix. The pass asserts
the fields render back to the exact printed text, so a mis-split fails the
parse instead of publishing wrong numbers.
"""

import re

from universal.creatures import universal_handle_save_dc

_SIZE = r"(?P<size>(?i:tiny|small|medium|large|huge|gargantuan))(?P<or_smaller> or smaller)?"
# A damage slot runs to the next field, sentence or parenthetical.
_DAMAGE = r"(?P<damage>[^,;(.]*[^,;(.\s])"
_PREFIX = r"(?P<prefix>[^\d]*?)"
_SUFFIX = r"(?P<suffix>.*)"

_GRAMMARS = {
    "constrict": rf"^{_PREFIX}(?=\d){_DAMAGE}(?:, DC (?P<dc>\d+))?{_SUFFIX}$",
    "swallow whole": rf"^{_PREFIX}{_SIZE}, {_DAMAGE}(?:, Rupture (?P<rupture>\d+))?{_SUFFIX}$",
    # Troops print the damage where other creatures name the Strike.
    "trample": (
        rf"^{_PREFIX}{_SIZE}, (?:(?P<strike>[a-z][a-z ]*?)(?: \((?P<strike_note>[^)]*)\))?|(?=\d){_DAMAGE})"
        rf", DC (?P<dc>\d+){_SUFFIX}$"
    ),
}
_GRAMMARS["greater constrict"] = _GRAMMARS["constrict"]

_DICE = re.compile(
    r"^(?P<formula>\d+(?:d\d+)?(?:[+-]\d+)?)(?P<persistent> persistent)?"
    r"(?: (?P<damage_type>[a-z]+(?: [a-z]+)*?))?(?P<word> damage)?$"
)
_EFFECT = re.compile(r"^[a-z][a-z0-9' -]*$")


def uma_usage_pass(struct, walk):
    """Parse the short form of every usage of a UMA that has a grammar."""
    traits = struct["stat_block"]["creature_type"].get("traits", [])
    troop = any(t["name"] == "Troop" for t in traits)
    for _category, ability in walk(struct):
        uma = ability.get("universal_monster_ability")
        if uma and uma["name"].lower() in _GRAMMARS:
            parse_usage(ability, uma["name"].lower(), troop)


def parse_usage(ability, uma_name, troop=False):
    text = ability.get("text", "")
    if not text:
        return
    m = re.match(_GRAMMARS[uma_name], text)
    # A troop rewrites the UMA for its formation in full prose (Xulgath
    # Dinosaur Cavalry's Trample); there is no short form to parse.
    if troop and not m and text.endswith("."):
        return
    assert m, f"{ability['name']}: short form does not fit the {uma_name} grammar: {text!r}"
    # The grammar owns these; enrichment's guesses from the text would render twice.
    ability.pop("damage", None)
    ability.pop("saving_throw", None)
    _set_fields(ability, m.groupdict())
    rendered = render_usage(ability)
    assert rendered == text, f"{ability['name']}: renders {rendered!r}, printed {text!r}"


def _set_fields(ability, p):
    if p["prefix"]:
        ability["unparsed_prefix"] = p["prefix"]
    if p.get("size"):
        size = {"size": p["size"].capitalize(), "or_smaller": bool(p["or_smaller"])}
        if p["size"] != size["size"]:
            size["printed"] = p["size"]
        ability["target_size"] = size
    if p.get("damage"):
        ability["damage"] = _parse_damage(p["damage"], ability["name"])
    if p.get("strike"):
        strike = {"name": p["strike"]}
        if p["strike_note"]:
            strike["note"] = p["strike_note"]
        ability["trample_strike"] = strike
    if p.get("rupture"):
        ability["rupture"] = int(p["rupture"])
    if p.get("dc"):
        ability["saving_throw"] = [universal_handle_save_dc(f"DC {p['dc']}")]
    if p["suffix"]:
        ability["unparsed_suffix"] = p["suffix"]


def _parse_damage(text, name):
    pieces = re.split(r" (plus|and) ", text)
    damage = []
    for i in range(0, len(pieces), 2):
        piece = pieces[i]
        entry = {"type": "stat_block_section", "subtype": "attack_damage"}
        if i:
            entry["joiner"] = pieces[i - 1]
        m = _DICE.match(piece)
        if m:
            entry["formula"] = m["formula"]
            if m["persistent"]:
                entry["persistent"] = True
            if m["damage_type"]:
                entry["damage_type"] = m["damage_type"]
            if m["word"]:
                entry["damage_word"] = True
        else:
            assert _EFFECT.match(piece), f"{name}: unrecognised damage piece {piece!r}"
            entry["effect"] = piece
        damage.append(entry)
    return damage


def render_usage(ability):
    """The printed short form, rebuilt from the parsed fields."""
    out = [ability.get("unparsed_prefix", "")]
    size = ability.get("target_size")
    if size:
        out.append(size.get("printed", size["size"]))
        out.append(" or smaller, " if size["or_smaller"] else ", ")
    if "trample_strike" in ability:
        strike = ability["trample_strike"]
        out.append(strike["name"])
        if "note" in strike:
            out.append(f" ({strike['note']})")
    else:
        out.append(render_damage(ability["damage"]))
    if "rupture" in ability:
        out.append(f", Rupture {ability['rupture']}")
    if "saving_throw" in ability:
        out.append(f", DC {ability['saving_throw'][0]['dc']}")
    out.append(ability.get("unparsed_suffix", ""))
    return "".join(out)


def render_damage(damage):
    out = []
    for entry in damage:
        if "joiner" in entry:
            out.append(f" {entry['joiner']} ")
        if "formula" in entry:
            out.append(entry["formula"])
            if entry.get("persistent"):
                out.append(" persistent")
            if "damage_type" in entry:
                out.append(f" {entry['damage_type']}")
            if entry.get("damage_word"):
                out.append(" damage")
        else:
            out.append(entry["effect"])
    return "".join(out)
