"""Parameters a page supplies to a universal monster ability (PFSRD2-Parser-e3hr).

A usage prints only what the UMA page asks for ("Huge, 3d8+10 bludgeoning,
Rupture 27"). Each grammar splits that short form into fields; whatever it
does not consume is kept in unparsed_prefix / unparsed_suffix. The pass asserts
the fields render back to the exact printed text, so a mis-split fails the
parse instead of publishing wrong numbers.
"""

import re

from universal.creatures import universal_handle_save_dc
from universal.universal import test_key_is_value
from universal.universal import walk as walk_nodes

_SIZE = r"(?P<size>(?i:tiny|small|medium|large|huge|gargantuan))(?P<or_smaller> or smaller)?"
# A damage slot runs to the next field, sentence or parenthetical.
_DAMAGE = r"(?P<damage>[^,;(.]*[^,;(.\s])"
_PREFIX = r"(?P<prefix>[^\d]*?)"
_SUFFIX = r"(?P<suffix>.*)"
# A usage limited to one body part prints it first ("tail only, "), after the DC
# ("(grabbed by claws only)"), or as a closing clause (the chimera's worm jaws).
_PART = r"[a-z]+(?: [a-z]+)?"
_RESTRICT_FIRST = rf"(?P<restrict_first>(?P<part_first>{_PART}) only, )?"
_RESTRICT_LAST = (
    rf"(?P<restrict_last>; the target must be grabbed by [^;.]*?'s (?P<part_last>{_PART}))?"
)
# Any other parenthetical right after a save DC qualifies the save; a page
# citation there is not a qualifier.
_DC = (
    r"DC (?P<dc>\d+)(?:(?P<restrict_dc> \(grabbed by (?P<part_dc>"
    + _PART
    + r") only\))|(?P<dc_mods> \((?!page )[^)]*\)))?"
)

_GRAMMARS = {
    "constrict": rf"^{_RESTRICT_FIRST}{_PREFIX}(?=\d){_DAMAGE}(?:(?P<dc_sep>[,;]) {_DC})?{_SUFFIX}$",
    "swallow whole": (
        rf"^{_RESTRICT_FIRST}{_PREFIX}{_SIZE}, {_DAMAGE}(?:, Rupture (?P<rupture>\d+))?"
        rf"{_RESTRICT_LAST}{_SUFFIX}$"
    ),
    # Troops print the damage where other creatures name the Strike.
    "trample": (
        rf"^{_PREFIX}{_SIZE}, (?:(?P<strike>[a-z][a-z ]*?)(?: \((?P<strike_note>[^)]*)\))?|(?=\d){_DAMAGE})"
        rf", {_DC}{_SUFFIX}$"
    ),
}
_GRAMMARS["greater constrict"] = _GRAMMARS["constrict"]

# Change Shape's parameter is the shapes. Werecreatures and vampires print them
# as "<size> <form> with <changes>, or ..."; most creatures write prose instead.
_FORM = (
    r"(?:(?P<size>(?:Tiny|Small|Medium|Large|Huge|Gargantuan)) )?"
    r"(?P<form>[A-Za-z][a-z]*(?: [a-z]+){0,2}) with (?P<details>(?:(?!, or\b|, DC \d)[^.();])*[^.();\s,])"
)
# Borrowed creatures named in more than one word ("As summer hora queen.",
# PZO12015). Prose can open the same way ("As described above."), so a name
# off this list must be one word; add a new one here when a book prints it.
_MULTIWORD_AS_CREATURES = ["summer hora queen"]
_AS_CREATURE = "|".join([*map(re.escape, _MULTIWORD_AS_CREATURES), "[a-z]+"])
_ANY_FORM = re.sub(r"\(\?P<\w+>", "(?:", _FORM)
_GRAMMARS["change shape"] = (
    rf"^(?=DC |[Aa]s |{_ANY_FORM})(?:DC (?P<dc>\d+)|(?:[Aa]s (?P<as_creature>{_AS_CREATURE})(?:; |(?=\.$)))?"
    rf"(?P<forms>{_ANY_FORM}(?:, or {_ANY_FORM})*)?)"
    r"(?P<suffix>(?: \([^)]*\))?(?:\.(?: .*)?)?)$"
)
# Prose never starts like a short form, so a text that does must fit the grammar.
_SHORT_FORM_START = {
    "change shape": re.compile(
        r"^\W*(?:(?:\S+ ){1,4}with |[Aa]s [a-z]+\W|DC \d)|^[^.]*\+\d+ for \d+d\d"
    )
}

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
        _parse_if_usage(ability, troop)


def family_uma_usage_pass(struct):
    """Family pages print usages too, in sections and subtype changes (z4oe)."""
    walk_nodes(
        struct,
        test_key_is_value("subtype", "ability"),
        lambda ability, _parent: _parse_if_usage(ability, troop=False),
    )


def _parse_if_usage(ability, troop):
    uma = ability.get("universal_monster_ability")
    if uma and uma["name"].lower() in _GRAMMARS:
        # A usage after a Requirements label prints its short form as the
        # Effect (Clockwork Fabricator's Constrict, j7n7).
        field = "effect" if "text" not in ability and "effect" in ability else "text"
        parse_usage(ability, uma["name"].lower(), troop, field)


def parse_usage(ability, uma_name, troop=False, field="text"):
    text = ability.get(field, "")
    if not text:
        return
    m = re.match(_GRAMMARS[uma_name], text)
    # A troop rewrites the UMA for its formation in full prose (Xulgath
    # Dinosaur Cavalry's Trample); there is no short form to parse. A text
    # that opens with a size is a short form, however it ends.
    if troop and not m and text.endswith(".") and not re.match(_SIZE, text):
        return
    start = _SHORT_FORM_START.get(uma_name)
    if start and not m and not start.match(text):
        return
    assert m, f"{ability['name']}: short form does not fit the {uma_name} grammar: {text!r}"
    # The grammar owns these; enrichment's guesses from the text would render twice.
    ability.pop("damage", None)
    ability.pop("saving_throw", None)
    _set_fields(ability, m.groupdict())
    rendered = render_usage(ability)
    assert rendered == text, f"{ability['name']}: renders {rendered!r}, printed {text!r}"


def _set_restriction(ability, p):
    for where in ("first", "dc", "last"):
        if p.get(f"restrict_{where}"):
            assert "restricted_to" not in ability, ability
            ability["restricted_to"] = {
                "body_part": p[f"part_{where}"],
                "printed": p[f"restrict_{where}"],
            }


def _set_fields(ability, p):
    _set_restriction(ability, p)
    if p.get("prefix"):
        ability["unparsed_prefix"] = p["prefix"]
    _set_change_shape_fields(ability, p)
    if p.get("size"):
        size = {"size": p["size"].capitalize(), "or_smaller": bool(p["or_smaller"])}
        if p["size"] != size["size"]:
            size["printed"] = p["size"]
        ability["target_size"] = size
    if p.get("damage"):
        ability["damage"] = _parse_damage(p["damage"], ability["name"])
    if p.get("strike"):
        _set_trample_strike(ability, p["strike"], p["strike_note"])
    if p.get("rupture"):
        ability["rupture"] = int(p["rupture"])
    if p.get("dc_sep") == ";":
        ability["dc_separator"] = ";"
    if p.get("dc"):
        dc = f"DC {p['dc']}{p.get('dc_mods') or ''}"
        ability["saving_throw"] = [universal_handle_save_dc(dc)]
    if p["suffix"]:
        ability["unparsed_suffix"] = p["suffix"]


def _set_trample_strike(ability, name, note):
    strike = {"name": name}
    if note:
        strike["note"] = note
        # A note that leads with dice prints the Strike's damage (Aurochs Herd).
        lead = note.split(";")[0]
        if re.match(r"\d+d\d", lead):
            ability["damage"] = _parse_damage(lead, ability["name"])
    ability["trample_strike"] = strike


def _set_change_shape_fields(ability, p):
    if p.get("as_creature"):
        ability["as_creature"] = p["as_creature"]
    if p.get("forms"):
        ability["forms"] = [_parse_form(f) for f in p["forms"].split(", or ")]


def _parse_form(text):
    m = re.fullmatch(_FORM, text)
    form = {"form": m["form"], "details": m["details"]}
    if m["size"]:
        form["size"] = m["size"]
    return form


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
    restriction = ability.get("restricted_to", {}).get("printed", "")
    first = restriction if restriction.endswith(" only, ") else ""
    after_dc = restriction if restriction.startswith(" (") else ""
    last = restriction if restriction.startswith("; ") else ""
    assert not after_dc or "saving_throw" in ability, ability
    assert restriction == first + after_dc + last, f"unplaceable restriction: {restriction!r}"
    out = [first, ability.get("unparsed_prefix", "")]
    if "as_creature" in ability:
        sep = "as {}; " if "forms" in ability else "As {}"
        out.append(sep.format(ability["as_creature"]))
    if "forms" in ability:
        out.append(", or ".join(_render_form(f) for f in ability["forms"]))
    size = ability.get("target_size")
    if size:
        out.append(size.get("printed", size["size"]))
        out.append(" or smaller, " if size["or_smaller"] else ", ")
    if "trample_strike" in ability and "damage" in ability:
        # Only a Strike note's own dice may sit beside the Strike (Aurochs
        # Herd); the note renders them, so any other damage would be lost.
        note = ability["trample_strike"].get("note", "")
        assert render_damage(ability["damage"]) == note.split(";")[0], ability
    if "trample_strike" in ability:
        strike = ability["trample_strike"]
        out.append(strike["name"])
        if "note" in strike:
            out.append(f" ({strike['note']})")
    elif "damage" in ability:
        out.append(render_damage(ability["damage"]))
    if "rupture" in ability:
        out.append(f", Rupture {ability['rupture']}")
    if "saving_throw" in ability:
        sep = f"{ability.get('dc_separator', ',')} " if "".join(out) else ""
        out.append(f"{sep}{ability['saving_throw'][0]['text']}{after_dc}")
    out.append(last)
    out.append(ability.get("unparsed_suffix", ""))
    return "".join(out)


def _render_form(form):
    size = f"{form['size']} " if "size" in form else ""
    return f"{size}{form['form']} with {form['details']}"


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
