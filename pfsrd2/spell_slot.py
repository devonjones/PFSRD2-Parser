"""Structured spell slot metadata for equipment items.

Scrolls, wands and staves hold spells, and the rules for what may go in them
live in prose. This module decorates the holders with the structured
equivalent:

  stat_block.spell_slots  — what the item can hold, and (for staves) what it
                            already holds, as rank -> spells
  variant.spell_slots     — a staff grade's own additions, which are
                            cumulative on top of the lower grades
  variant.spell_rank      — the rank a scroll/wand variant is priced for

The inversion versus runes and materials is deliberate. A rune decorates an
item that exists independently; a scroll or wand is a TEMPLATE until a spell
fills it, and its level, Price, rarity and traits all derive from the spell it
ends up holding (GM Core 262, 282). So the interesting constraint here is on
the SPELL, not on the host item.

Charge economy is NOT stored per item, except cantrips_free: a staff gains
charges equal to the preparer's highest spell rank, and casting costs charges
equal to the spell's rank (GM Core 278). Those are universal constants,
identical for every staff, so they are documented here rather than copied onto
each item.
"""

import re

from bs4 import BeautifulSoup

from universal.universal import test_key_is_value, walk

STAVES_CATEGORY = "Staves"
WANDS_CATEGORY = "Wands"
SCROLLS_SUBCATEGORY = "Scrolls"

# GM Core 262: scrolls go up to 10th rank.
SCROLL_MAX_RANK = 10

# GM Core 282: "Cantrips, focus spells, and rituals can't be placed in wands",
# and the published table stops at 9th rank.
WAND_MAX_RANK = 9
WAND_EXCLUDED_SPELL_TYPES = ("cantrip", "focus", "ritual")

# Artifacts that hold spells as a staff does: Horn of Rust, Fiendbreaker
_CAST_LIKE_STAVES = {2698, 3751}

# Whispering Staff works as a major staff of the unblinking eye, and lists nothing
_WITHOUT_A_LIST = {2146}

# Horn of Rust's text gives it more spells once Xar-Azmak is resurrected. They
# are not in the horn as it stands, so that list stays in the text.
_CONDITIONAL_LISTS = {2698: "Xar-Azmak Resurrected"}

# The start of a list item in a staff's list: "Cantrip light", "1st fear"
_RANK = re.compile(r"(?:(cantrip)s?|(\d+)(?:st|nd|rd|th))\s+", re.I)

# A rank, or a mistyped one: "1s fear", "3 rd haste"
_RANK_LIKE = re.compile(r"cantrip|\d+\s*(?:s|st|nd|rd|th)\b", re.I)

# The rank a scroll/wand variant is priced for, from its name:
#   "Magic Wand (3rd-rank Spell)"   "3rd-rank Scroll"   "(2nd-Level Spell)"
_VARIANT_RANK = re.compile(r"(\d+)(?:st|nd|rd|th)[- ](?:rank|level)\b", re.I)

# Craft requirements naming one specific spell the wand always holds:
#   "Supply a casting of *force barrage* of the appropriate rank."
_FIXED_SPELL = re.compile(r"supply\s+(?:a|one)\s+casting\s+of\s+\*([^*]+)\*", re.I)

# Craft requirements leaving the spell open:
#   "Supply a casting of the spell at the listed rank."
_OPEN_SLOT = re.compile(r"casting\s+of\s+the\s+spell\b", re.I)

_EMPHASIS = re.compile(r"[*_]+")

# A trailing qualifier on a listed spell: "summon dragon (6th)",
# "illusory creature (dragons only)". It restricts or heightens the entry and
# is not part of the spell's name, so it is split off rather than dropped.
_QUALIFIER = re.compile(r"\s*\(([^()]*)\)\s*$")

# Letters, spaces, apostrophes and hyphens: all that a spell name on a staff has
_SPELL_NAME = re.compile(r"(?:[^\W\d]|[ '\u2019\u02bc-])+")


def _clean(name):
    return _EMPHASIS.sub("", name).strip().strip(",").strip()


def _split_spells(text):
    """Split a rank's spell list on commas that aren't inside parentheses.

    "summon plant or fungus (fungus only, not a tree), wall of thorns" is two
    spells, not three — a naive split turns the qualifier's comma into a
    phantom spell named "not a tree)".
    """
    parts, depth, current = [], 0, []
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return [p for p in parts if p.strip()]


def normalize_name(name):
    """Fold case and the apostrophe: AoN writes both "warrior\u2019s regret" and "warrior's"."""
    return (name or "").lower().replace("\u2019", "'").replace("\u02bc", "'")


def _page_links(stat_block):
    """Map folded link text -> {(game-obj, aonid)}, over the whole stat block.

    AoN links a spell where a page first names it, so a later grade's spell
    has its link in an earlier grade. A link to another site has neither
    value, and gives (None, None).
    """
    index = {}

    def add(link, _parent):
        target = (link.get("game-obj"), link.get("aonid"))
        index.setdefault(normalize_name(link["name"]), set()).add(target)

    walk(stat_block, test_key_is_value("type", "link"), add)
    return index


def _spell_aonid(name, links):
    """The spell a listed name links to, or None if the page never links it."""
    targets = links.get(normalize_name(name), set())
    spells = {aonid for game_obj, aonid in targets if game_obj == "Spells"}
    assert len(spells) <= 1, f"{name!r} links to more than one spell: {sorted(spells)}"
    assert spells or not targets, f"{name!r} in a spell list links to {targets}"
    return spells.pop() if spells else None


def _parse_spell(raw, links):
    name, note = _clean(raw), None
    qualifier = _QUALIFIER.search(name)
    if qualifier:
        note = _clean(qualifier.group(1))
        name = _clean(name[: qualifier.start()])
    assert name, f"No spell name in {raw!r}"
    # An unclosed <li> runs the next rank into this one: "fear 2nd haste"
    good = _SPELL_NAME.fullmatch(name) and "cantrip" not in name.lower()
    assert good, f"Not one spell name: {name!r}"
    spell = {"type": "stat_block_section", "subtype": "spell_slot_spell", "name": name}
    if note:
        spell["note"] = note
    aonid = _spell_aonid(name, links)
    if aonid is not None:
        spell["aonid"] = aonid
    return spell


def _list_items(html):
    return [
        re.sub(r"\s+", " ", li.get_text()).strip()
        for li in BeautifulSoup(html, "html.parser").find_all("li")
    ]


def _assert_nothing_outside_items(html):
    # A spell after the whole list can't be told from prose, which names some.
    soup = BeautifulSoup(html, "html.parser")
    for li in soup.find_all("li"):
        li.extract()
    stray = [text for text in soup.stripped_strings if _RANK_LIKE.match(text)]
    stray += [text for ul in soup.find_all(["ul", "ol"]) for text in ul.stripped_strings]
    assert not stray, f"Outside the items of a spell list: {stray}"


def parse_spell_entries(html, links):
    """Parse a staff's list, one <li> per rank, into [{rank, spells: [{name, note?, aonid?}]}].

    Returns [] when html has no list. On a staff every list is a spell list, so
    any other item in one fails. So does text between the items, or a text
    outside the list that starts with a rank.
    """
    _assert_nothing_outside_items(html)
    entries = []
    for item in _list_items(html):
        label = _RANK.match(item)
        assert label, f"Not a rank in a spell list: {item!r}"
        spells = [_parse_spell(raw, links) for raw in _split_spells(item[label.end() :])]
        assert spells, f"No spells at a rank: {item!r}"
        entries.append(
            {
                "type": "stat_block_section",
                "subtype": "spell_slot_entry",
                "rank": "cantrip" if label[1] else int(label[2]),
                "spells": spells,
            }
        )
    ranks = [entry["rank"] for entry in entries]
    assert len(ranks) == len(set(ranks)), f"A rank twice in a spell list: {ranks}"
    return entries


def variant_rank(name):
    """The spell rank a scroll/wand variant is priced for, or None."""
    match = _VARIANT_RANK.search(name or "")
    return int(match.group(1)) if match else None


def _abilities(stat_block):
    return ((stat_block.get("statistics") or {}).get("abilities")) or []


def staff_list_pass(struct):
    """Give a staff its spell_slots, from the HTML: run this before markdown_pass."""
    stat_block = struct["stat_block"]
    aonid = struct.get("aonid")
    links = _page_links(stat_block)
    lists = []
    walk(
        stat_block,
        lambda value: isinstance(value, str) and "<li" in value,
        lambda html, _parent: lists.append(html),
    )
    if stat_block.get("item_category") != STAVES_CATEGORY and aonid not in _CAST_LIKE_STAVES:
        ranked = [item for html in lists for item in _list_items(html) if _RANK_LIKE.match(item)]
        assert not ranked, f"{struct['name']} is not a staff, but has a spell list: {ranked}"
        return

    # The list is in the text of each grade, in the Cast a Spell activation, or
    # in the item's own text.
    graded = 0
    variants = stat_block.get("variants", [])
    for variant in variants:
        entries = parse_spell_entries(variant.get("text", ""), links)
        if entries:
            graded += 1
            variant["spell_slots"] = {
                "type": "stat_block_section",
                "subtype": "spell_slots",
                "holder": "staff",
                # A grade's spells are ADDITIONS to the lower grades, not a
                # replacement, which is how the source presents them.
                "cumulative": True,
                "entries": entries,
            }

    assert graded in (0, len(variants)), f"{struct['name']}: a grade has no spell list"

    texts = [ability.get("effect", "") for ability in _abilities(stat_block)]
    texts.append(stat_block.get("text", ""))
    condition = _CONDITIONAL_LISTS.get(aonid)
    conditional = [html for html in texts if condition and condition in html and "<li" in html]
    assert len(conditional) == bool(condition), f"{struct['name']}: {condition!r} is not there once"
    found = [parse_spell_entries(html, links) for html in texts if html not in conditional]
    found = [entries for entries in found if entries]
    assert len(found) + bool(graded) <= 1, f"{struct['name']} has more than one spell list"
    unread = len(lists) - graded - len(found) - len(conditional)
    assert not unread, f"{struct['name']}: {unread} spell list(s) in a field that is not read"
    assert found or graded or aonid in _WITHOUT_A_LIST, f"{struct['name']} has no spell list"

    slots = {
        "type": "stat_block_section",
        "subtype": "spell_slots",
        "holder": "staff",
        # GM Core 278. Stated per staff because it is the one charge rule a
        # consumer needs at the point of use; the rest are universal.
        "cantrips_free": True,
    }
    if found:
        slots["entries"] = found[0]
    stat_block["spell_slots"] = slots


def _template_pass(struct, stat_block, holder):
    """A scroll or wand: one slot, parameterised by rank."""
    slots = {
        "type": "stat_block_section",
        "subtype": "spell_slots",
        "holder": holder,
        "capacity": 1,
        "max_rank": WAND_MAX_RANK if holder == "wand" else SCROLL_MAX_RANK,
    }
    if holder == "wand":
        slots["excluded_spell_types"] = list(WAND_EXCLUDED_SPELL_TYPES)

    craft = stat_block.get("craft_requirements") or ""
    fixed = _FIXED_SPELL.search(craft)
    if fixed:
        # The wand always holds this spell; only the rank varies.
        name = _clean(fixed.group(1))
        spell = {"type": "stat_block_section", "subtype": "spell_slot_spell", "name": name}
        aonid = _spell_aonid(name, _page_links(stat_block))
        if aonid is not None:
            spell["aonid"] = aonid
        slots["spell"] = spell
    elif craft and not _OPEN_SLOT.search(craft):
        # A specialty wand constrains which spells qualify ("casting time of
        # one or two actions, no duration, an area of burst, cone or line").
        # Kept as prose: the predicate is over spell fields this parser does
        # not model, and a partial structuring would read as authoritative.
        slots["constraint_text"] = craft

    stat_block["spell_slots"] = slots

    for variant in stat_block.get("variants", []):
        rank = variant_rank(variant.get("name"))
        assert rank, (
            f"{holder} variant {variant.get('name')!r} on {struct.get('name')!r} names no "
            "spell rank — its level and Price are meaningless without one"
        )
        assert rank <= slots["max_rank"], (
            f"{holder} variant {variant.get('name')!r} on {struct.get('name')!r} is rank "
            f"{rank}, above the {slots['max_rank']} the rules allow"
        )
        variant["spell_rank"] = rank


def spell_slot_pass(struct):
    """Decorate a scroll or wand. staff_list_pass has done the staves."""
    stat_block = struct.get("stat_block")
    if not stat_block:
        return
    category = stat_block.get("item_category")
    if category == WANDS_CATEGORY:
        _template_pass(struct, stat_block, "wand")
    elif stat_block.get("item_subcategory") == SCROLLS_SUBCATEGORY:
        _template_pass(struct, stat_block, "scroll")
