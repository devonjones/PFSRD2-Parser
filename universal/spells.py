"""Universal spell parser for creature stat blocks and monster families.

Parses spell blocks from HTML into structured spell objects with
spell_tradition, spell_type, saving_throw, spell_attack, and nested
spell_list → spell arrays.

Extracted from pfsrd2/creatures.py to be shared across parsers.
"""

import re
from collections import Counter
from pprint import pprint

from bs4 import BeautifulSoup, Tag

import pfsrd2.constants as constants
from universal.creatures import universal_handle_save_dc
from universal.universal import (
    extract_link,
    extract_modifiers,
    find_source_name_for_label,
    test_key_is_value,
    walk,
)
from universal.utils import (
    get_text,
    is_tag_named,
    parens_balanced,
    plain_text,
    split_maintain_parens,
    starts_a_blank_line,
)

# Class → tradition mapping for auto-inserting tradition from class name.
# No witch: her tradition is her patron's.
_CLASS_TRADITIONS = {
    "Wizard": "Arcane",
    "Magus": "Arcane",
    "Bard": "Occult",
    "Champion": "Divine",
    "Cleric": "Divine",
    "Druid": "Primal",
}

_VALID_TRADITIONS = {"Occult", "Arcane", "Divine", "Primal", "Unique"}

# What a spell entry's heading holds and no spell's name does: "Rituals DC 33"
_HEADING_WORDS = r"(?:Spells|Rituals|Formulas|Hexes|Cantrips)\b"
_HEADING_IN_NAME = re.compile(rf"{_HEADING_WORDS}|Focus Points?\b|\bDC\b|\battack \+")
# A spell's parens may hold "1 Focus Point" or "DC 25"
_HEADING_IN_NOTE = re.compile(_HEADING_WORDS)

_RANK = r"\d+(?:st|nd|rd|th)\b"
_LABEL_IN_NAME = re.compile(rf"{_RANK}|(?:Constant|At[ -]Will)\b|^\s*(?:[—–-]|\d+$)")
# A bold label inside a spell list: "3rd", "Cantrips (3rd)", "Constant", "(2nd)"
_RANK_LABEL = re.compile(rf"\(?{_RANK}|(?:Cantrips|Constant|At Will)\b")
# What a list prints right after its heading, bold or not. "1st:" (Lorthact's
# deity spells) and "4th-rank" (prose) are no rank labels.
_LIST_START = re.compile(
    rf"[\s,;:—–-]*(?:DC (?:\d|varies)|\(?{_RANK}(?![:-])|(?:Cantrips?|Constant|At Will)\b)"
)
# A spell on the line after its list: "*fear*,<br/>*haste*"
_SPELL_START = re.compile(r"(?:<br/?>|[\s,;])*<[aiu]\b")
_LIST_HEADING = re.compile(r"\b(?:Spells|Rituals|Formulas|Hexes|Hex Cantrips)$")
# "29" lost its "DC"; "4th mountain resilience" is a spell list
_UNREAD_NOTE = re.compile(rf"^\s*(?:\d+$|{_RANK})")
# A printed comma before a bold rank: "*vapor form*, **3rd** *aqueous orb*"
_COMMA_BEFORE_RANK = re.compile(rf",(?=\s*<b>\s*{_RANK})")

# One item of a spell's parens that ends in a number: "Player Core 2 255", "DC 25"
_NUMBERED_ITEM = re.compile(r"(?:^|[;,])([^;,]*) \d+\s*(?=[;,]|$)")


def is_spell_name(name):
    """Check if a name indicates a spell section.

    Checks for 'Spells' in parts, or ends with 'Rituals'/'Formulas'/'Hexes'/
    'Hex Cantrips'.
    Excludes known non-spell names like 'Soul Spells', 'Signature Spells'.
    """
    if name in constants.CREATURE_NOT_SPELLS:
        return False
    parts = name.split(" ")
    return bool(
        "Spells" in parts
        or name.endswith("Rituals")
        or name.endswith("Formulas")
        or name.endswith("Hexes")
        or name.endswith("Hex Cantrips")
    )


def take_spell_blocks(bs, no_ritual=False):
    """Parse the spell lists at the top level of bs and take them out of it.

    A heading with neither a rank nor a ritual DC after it is prose about
    spells, and stays. no_ritual: the page prints "Rituals DC 44" and no ritual.
    """
    blocks = []
    for heading in bs.find_all("b", recursive=False):
        name = get_text(heading).strip()
        if not is_spell_name(name):
            continue
        line = _spell_line(heading)
        html = "".join(str(n) for n in line).strip()
        ranked = any(_is_rank_label(n) for n in line)
        if not ranked and not (name.endswith("Rituals") and re.match(r"DC \d", html)):
            continue
        block = parse_spell_block(name, html, no_ritual=no_ritual and name == "Rituals")
        _check_block_is_complete(f"{heading} {html}", block)
        rest = "".join(str(n) for n in [heading, *line][-1].next_siblings)
        goes_on = _LIST_START.match(plain_text(rest)) or _SPELL_START.match(rest)
        assert not goes_on and not html.endswith(","), f"{name}: the list goes on: {rest[:80]!r}"
        blocks.append(block)
        for node in [heading, *line]:
            node.extract()
    names = [b["name"] for b in blocks]
    assert len(names) == len(set(names)), f"two lists of one name, their owners missed: {names}"
    bare = any("spell_list" not in b for b in blocks)
    assert bare or not no_ritual, "every list has a spell: drop the page from _NO_RITUAL"
    return blocks


def split_owned_lists(bs):
    """Split a sidebar's lists by the owner printed over each: [(name, soup)].

    An owner is a bold label with nothing but breaks before its list ("Young
    Black Dragon"), or one followed by ":" and prose in the list's own paragraph
    ("Divine: Divine living runes ..."). bs keeps what comes before the first owner.
    """
    owners = [b for b in bs.find_all("b", recursive=False) if _owns_a_list(b)]
    owned = []
    for owner in reversed(owners):
        soup = BeautifulSoup("", "html.parser")
        for node in reversed(list(owner.next_siblings)):
            soup.insert(0, node.extract())
        first = soup.contents[0]
        if isinstance(first, str):
            first.replace_with(first.lstrip().removeprefix(":"))
        name = get_text(owner.extract()).strip()
        assert name and not name.endswith(":"), f"not an owner's name: {name!r}"
        owned.insert(0, (name, soup))
    return owned


def _owns_a_list(label):
    """A list follows the label: at once, or after ":" and prose in its paragraph."""
    if _is_rank_label(label) or is_spell_name(get_text(label).strip()):
        return False
    colon = False
    for node in label.next_siblings:
        if isinstance(node, str):
            colon = colon or node.lstrip().startswith(":")
            if node.strip() and not colon:
                return False
        elif node.name == "b":
            return is_spell_name(get_text(node).strip())
        elif node.name == "br":
            if colon and starts_a_blank_line(node):
                return False
        elif not colon or node.name in _LINE_ENDERS:
            return False
    return False


def _is_rank_label(node):
    return is_tag_named(node, ["b"]) and bool(_RANK_LABEL.match(get_text(node).strip()))


_LINE_ENDERS = {"hr", "p", "div", "ul", "table", "h2", "h3"}


def _spell_line(heading):
    """The nodes of a spell heading's list."""
    line = []
    for node in heading.next_siblings:
        if isinstance(node, Tag):
            if node.name == "b" and is_spell_name(get_text(node).strip()):
                break
            if node.name == "br" and not _is_rank_label(node.find_next_sibling("b")):
                break
            if node.name in _LINE_ENDERS:
                break
        line.append(node)
    return line


def _check_block_is_complete(html, block):
    """Every word, number and link of a printed list is in its block."""
    bs = BeautifulSoup(html, "html.parser")
    held = [block["name"], *block.get("notes", [])]
    held.append(block.get("saving_throw", {}).get("text"))
    if "spell_attack" in block:
        held.append(f"attack {block['spell_attack']}")
    if "spell_attack_text" in block:
        held.append(f"spell attack {block['spell_attack_text']}")
    if "focus_points" in block:
        held.append(f"{block['focus_points']} Focus Points Point")
    links = 0
    for spell_list in block.get("spell_list", []):
        held.append("Constant" if spell_list.get("constant") else None)
        held.append("Cantrips" if spell_list.get("cantrips") else None)
        held.append(spell_list.get("level_text"))
        for spell in spell_list["spells"]:
            held += [spell["name"], spell.get("count_text")]
            links += len(spell.get("links", []))
    printed, kept = (
        Counter(re.findall(r"\w+", t)) for t in (get_text(bs), " ".join(filter(None, held)))
    )
    if _adds_to_another_list(block):
        kept["plus"] += 1  # "as young brine dragon, plus" is held without its "plus"
    lost = sorted(printed - kept)
    assert not lost, f"{block['name']}: {lost} not in the block: {get_text(bs)!r}"
    assert links == len(bs.find_all("a")), f"{block['name']}: a link is not in the block: {html}"


def _adds_to_another_list(block):
    """Its note reads "As young magma dragon", which the page prints before "plus"."""
    return any(re.match("as ", note, re.I) for note in block.get("notes", []))


def check_lists_left_text(sections, stays=(), above=()):
    """No spell list is left in a section's text, its own block's or a new one's.

    A reader draws text and blocks both, so a block's heading left in the text of
    its section or a parent shows twice; a heading followed by a DC or a rank, in
    bold or not, is a list no block was built from. stays: names of sections
    whose list is meant to be in both.
    """
    for section in sections:
        soup = BeautifulSoup(section.get("text", ""), "html.parser")
        bolds = {get_text(b).strip().removesuffix(" DC") for b in soup.find_all("b")}
        texts = [*above, bolds]
        if section.get("name") not in stays:
            for label in soup.find_all(["b", "strong"]):
                _check_starts_no_list(section, label)
            for block in section.get("spells", []):
                still = any(block["name"] in t for t in texts)
                assert not still, f"{section.get('name')}: {block['name']} is still in the text"
        check_lists_left_text(section.get("sections", []), stays, texts)


def _check_starts_no_list(section, heading):
    name = get_text(heading).strip().rstrip(" :")
    after = "".join(s for s in heading.find_all_next(string=True) if heading not in s.parents)
    if name.endswith(" DC"):
        name, after = name[:-3], f"DC {after.strip()}"
    unread = _LIST_HEADING.search(name) and _LIST_START.match(after)
    assert not unread, f"{section.get('name')}: a spell list with no block: {name} {after[:80]!r}"


def parse_spell_block(name, text, action_type=None, traits=None, no_ritual=False):
    """Parse a spell block from name + HTML text.

    Args:
        name: spell block name (e.g., "Primal Prepared Spells")
        text: HTML text after the name (DC, attack, spell levels)
        action_type: pre-extracted action_type object (optional)
        traits: pre-extracted traits list (optional)
        no_ritual: the entry is a ritual DC with no ritual, as printed

    Returns:
        dict with subtype="spells"
    """
    section = {
        "type": "stat_block_section",
        "subtype": "spells",
        "name": name,
    }
    if action_type:
        section["action_type"] = action_type
    if traits:
        section["traits"] = traits

    text = _read_name(section, text)
    parts = _merge_unranked(_read_header(section, text))
    assert bool(parts) != no_ritual, section
    if parts:
        ranks = _parse_spell_lists(section, parts)
        # "As young magma dragon, plus ... Cantrips (7th)" raises that dragon's
        # cantrips and prints none (PZO90148 p. 80)
        raises = _adds_to_another_list(section)
        empty = [x for x in ranks if not x["spells"] and not (raises and x.get("cantrips"))]
        assert ranks and not empty, f"{section['name']}: no spell: {text}"
        section["spell_list"] = ranks
    _check_notes(section)
    return section


def _read_name(section, text):
    """Set the tradition, type and bloodline; return the text after the name."""
    name = section["name"]
    # Some family HTML bolds the "DC" with the name: "<b>Spells DC</b> 29"
    if name.endswith(" DC"):
        name = name[:-3]
        section["name"] = name
        assert re.match(r"\s*\d", text), f"No number after {name} DC: {text!r}"
        text = f"DC {text.strip()}"
    # "Envy Spells—6th": the dash only sets the name off from the first rank
    text = re.sub(r"^\s*—", "", text)
    text = _COMMA_BEFORE_RANK.sub(";", text)

    # Parse tradition and spell type from name
    name_parts = name.split(" ")
    if name_parts[0] == "Additional":  # Aspect's Agony (Monsters 3748)
        name_parts.pop(0)
    _handle_traditions(name_parts)
    if name_parts[-1] not in ["Formulas", "Rituals"]:
        if name_parts[0] in _VALID_TRADITIONS:
            section["spell_tradition"] = name_parts.pop(0)
        elif len(name_parts) > 1 and name_parts[1] in _VALID_TRADITIONS:
            section["spell_tradition"] = name_parts.pop(1)
    if name_parts[-1] == "Rituals" and len(name_parts) > 1:
        name_parts.pop(0)
    section["spell_type"] = " ".join(name_parts)
    _handle_bloodline(section)
    return text


def _read_header(section, text):
    """Set DC, attack and focus points; return the parts after the header."""
    # Parse header metadata (DC, attack, focus points) from first semicolon part.
    # Some headers use ";" between DC and attack: "DC 24; attack +16; <b>4th</b>"
    # so also consume subsequent parts that look like header metadata.
    parts = split_maintain_parens(text, ";")
    header_text = parts.pop(0)
    while parts:
        next_stripped = parts[0].strip()
        if (
            next_stripped.startswith("attack")
            or next_stripped.startswith("spell attack")
            or next_stripped.endswith("Focus Points")
            or next_stripped.endswith("Focus Point")
        ):
            header_text += ", " + parts.pop(0)
        else:
            break
    tt_parts = split_maintain_parens(header_text, ",")
    remains = []
    for tt in tt_parts:
        tt = tt.strip()
        if tt and not _read_header_item(section, tt):
            remains.append(tt)

    if remains and remains != tt_parts:
        _add_header_notes(section, remains)
    elif remains:
        parts.insert(0, ", ".join(remains))
    return parts


def _read_header_item(section, tt):
    """Set the DC, attack or focus points that tt prints; False if it prints none."""
    if tt.startswith("DC"):
        section["saving_throw"] = universal_handle_save_dc(tt)
    elif tt.startswith("attack") or tt.startswith("spell attack"):
        # Strip parenthesized modifiers: "attack +16 (+10 bosun)"
        att_text, att_mods = extract_modifiers(tt)
        att_val = att_text.split(" ").pop()
        if att_val == "varies":
            section["spell_attack_text"] = "varies"
        else:
            section["spell_attack"] = int(att_val)
        if att_mods:
            section.setdefault("notes", []).append("spell attack " + tt[tt.index("(") :])
    elif tt.endswith("Focus Points"):
        section["focus_points"] = int(tt.replace(" Focus Points", "").strip())
    elif tt.endswith("Focus Point"):
        section["focus_points"] = int(tt.replace(" Focus Point", "").strip())
    else:
        return False
    return True


def _add_header_notes(section, remains):
    """Keep what a header prints besides its numbers as the block's notes."""

    def _fix_parens(r):
        if r.startswith("("):
            r = r[1:]
        if r.endswith(")") and r.find("(") == -1:
            r = r[:-1]
        return r

    remains = [_fix_parens(r) for r in remains]
    # Strip any HTML tags from notes
    clean_notes = []
    for note in remains:
        if "<" in note:
            note = plain_text(note)
        clean_notes.append(note)
    section.setdefault("notes", []).extend(clean_notes)
    addons = ["DC", "attack", "Focus"]
    for addon in addons:
        for note in clean_notes:
            assert addon not in note, f"{addon} should not be in spell notes: {note}"
            assert addon.lower() not in note, f"{addon} should not be in spell notes: {note}"


def _merge_unranked(parts):
    # Merge parts that have no <b> tag into the previous part.
    # This handles Rituals where "DC 29" and spell names are separated by ";".
    merged_parts = []
    for p in parts:
        p_stripped = p.strip()
        if not p_stripped:
            continue
        bs_check = BeautifulSoup(p_stripped, "html.parser")
        if not bs_check.b and merged_parts:
            merged_parts[-1] += "; " + p_stripped
        else:
            merged_parts.append(p_stripped)
    return merged_parts


def _parse_spell_lists(section, parts):
    # Parse each remaining part as a spell list.
    # Some parts start with "as young X, plus" referencing another subtype —
    # strip that prefix and store it as notes.
    spell_lists = []
    for p in parts:
        p_stripped, ref_note = _strip_reference_prefix(p)
        if ref_note:
            section.setdefault("notes", []).append(ref_note)
        if p_stripped.strip():
            spell_lists.append(_parse_spell_list(section, p_stripped))
            _carry_constant(spell_lists)
    return spell_lists


def _check_notes(section):
    for note in section.get("notes", []):
        assert not _UNREAD_NOTE.search(note), f"Not a note: {note!r} in {section['name']}"


def _carry_constant(spell_lists):
    """Mark the last list constant if it continues the Constant list before it.

    "Constant (5th) tongues; (2nd) water breathing": a rank in parens with no
    label of its own is constant too. Cantrips do not carry: no stat block
    prints a second rank after them.
    """
    if len(spell_lists) < 2:
        return
    previous, last = spell_lists[-2:]
    if (
        previous.get("constant")
        and not last.get("cantrips")
        and last.get("level_text", "").startswith("(")
    ):
        last["constant"] = True


def _strip_reference_prefix(part):
    """Strip 'as young/adult/ancient X, plus' prefix from a spell list part.

    Monster families reference earlier subtypes with phrases like
    'as young brine dragon, plus <b>5th</b> cone of cold'.
    Returns (stripped_part, reference_note_or_None).
    """
    # Match "as <words>, plus <rest>" or "as <words>; plus <rest>"
    m = re.match(r"^(as\s+.+?),?\s+plus\s+", part, re.IGNORECASE)
    if m:
        return part[m.end() :], m.group(1).strip()
    # Match "as <words>" with no "plus" (entire part is a reference)
    m2 = re.match(r"^as\s+.+$", part.strip(), re.IGNORECASE)
    if m2 and "<b>" not in part:
        return "", part.strip()
    return part, None


def _handle_traditions(name_parts):
    """Auto-insert tradition name when class name is present."""
    for caster, tradition in _CLASS_TRADITIONS.items():
        if caster in name_parts:
            if tradition not in name_parts:
                name_parts.insert(0, tradition)
            return


def _handle_bloodline(section):
    """Extract bloodline name from spell_type if present."""
    if "Bloodline" in section["spell_type"]:
        parts = section["spell_type"].split(" ")
        if len(parts) == 4:
            # Old format: [class, bloodline_name, "Bloodline", "Spells"]
            section["bloodline"] = parts[1]
            del parts[1]
            section["spell_type"] = " ".join(parts)


def _strip_ritual_dc(section, bs):
    """Move a ritual list's leading "DC 29;" onto the section's saving throw."""
    remaining = get_text(bs).strip()
    if not remaining.startswith("DC"):
        return bs
    section["saving_throw"] = universal_handle_save_dc(remaining.split(";")[0].strip())
    return BeautifulSoup(str(bs).partition(";")[2], "html.parser")


def _parse_spell_list(section, part):
    """Parse a single spell level (e.g., '3rd <spell>, <spell>')."""
    try:
        spell_list = {"type": "stat_block_section", "subtype": "spell_list"}
        bs = BeautifulSoup(part, "html.parser")
        if not bs.b and section["name"] == "Alchemical Formulas":
            pass
        elif not bs.b and section["name"].endswith("Rituals"):
            # A book prints a ritual list with no rank ("Divine Rituals DC 32;
            # geas"); AoN always prints one. Rank stays unset, as printed.
            bs = _strip_ritual_dc(section, bs)
        elif not bs.b:
            # No <b> tag — may be a bare level like "8th spell, spell"
            # after "as X, plus 8th ..." reference prefix stripping
            text_content = get_text(bs).strip()
            m_bare = re.match(r"^(\d+)[snrt][tdh]\s", text_content)
            if m_bare:
                spell_list["level"] = int(m_bare.group(1))
                spell_list["level_text"] = m_bare.group(0).strip()
                # Remove the level text from the remaining content
                bs_str = str(bs)
                # Find first space after the level ordinal
                idx = bs_str.find(m_bare.group(0).strip())
                assert idx >= 0, (
                    f"Bare level '{m_bare.group(0).strip()}' found in text"
                    f" but not in HTML: {bs_str[:200]}"
                )
                bs_str = bs_str[idx + len(m_bare.group(0).strip()) :]
                bs = BeautifulSoup(bs_str, "html.parser")
            else:
                raise AssertionError(
                    f"No <b> tag in spell list part for {section['name']}: {part[:200]}"
                )
        else:
            # the corpus converter's mark: a book printed these cantrips with no rank
            unranked = bs.b.has_attr("data-unranked")
            level_text = get_text(bs.b.extract()).strip()
            if level_text == "Rituals":
                # Rituals have no level — just DC and spell names.
                # DC may be in the remaining text: "DC 29; <a>plant growth</a>"
                bs = _strip_ritual_dc(section, bs)
                spell_list["level"] = 0
                spell_list["level_text"] = "Rituals"
            else:
                if level_text == "Constant":
                    spell_list["constant"] = True
                    level_text = get_text(bs.b.extract()).strip() if bs.b else ""
                elif level_text.startswith("Constant"):
                    # Combined: "Constant (1st)" in single <b> tag
                    spell_list["constant"] = True
                    level_text = level_text.replace("Constant", "").strip()
                if level_text == "Cantrips":
                    spell_list["cantrips"] = True
                    level_text = get_text(bs.b.extract()).strip() if bs.b else ""
                    if not level_text and not unranked:
                        # Level outside <b>: "<b>Cantrips</b> (4th) ..."
                        remaining = get_text(bs).strip()
                        m_cantrip = re.match(r"^\((\d+)[snrt][tdh](?:,[^)]+)?\)", remaining)
                        assert (
                            m_cantrip
                        ), f"Cantrips level not found in remaining text: {remaining[:100]}"
                        level_text = m_cantrip.group(0)
                        # Remove the level text from bs
                        bs_str = str(bs)
                        bs_str = bs_str[bs_str.index(")") + 1 :]
                        bs = BeautifulSoup(bs_str, "html.parser")
                elif level_text.startswith("Cantrips"):
                    # Combined format: "Cantrips (3rd)" as single <b> tag
                    spell_list["cantrips"] = True
                    level_text = level_text.replace("Cantrips", "").strip()
                # Extract primary level from variant formats like
                # "(2nd, 1st for bosun)" — store variants as note
                m = re.match(r"^\(?(\d+)[snrt][tdh]\)?$", level_text)
                if level_text == "At Will" or (
                    (spell_list.get("constant") or unranked) and not level_text
                ):
                    # Printed without a rank: a book's "Constant speak with
                    # plants" or "At Will charm" (AoN prints a rank for both).
                    if level_text:
                        spell_list["level_text"] = level_text
                elif not m:
                    m_variant = re.match(r"^\((\d+)[snrt][tdh](,.+)\)$", level_text)
                    assert m_variant, f"Failed to parse spells: {part}"
                    spell_list["level_text"] = level_text
                    section.setdefault("notes", []).append(level_text)
                    spell_list["level"] = int(m_variant.group(1))
                else:
                    spell_list["level"] = int(m.groups()[0])
                    spell_list["level_text"] = level_text
        spells_html = split_maintain_parens(str(bs), ",")
        spells = []
        for html in spells_html:
            if html.strip():
                spells.append(_parse_spell(html))
        spell_list["spells"] = spells
        return spell_list
    except AttributeError as e:
        print(section)
        pprint(part)
        raise e


def _drop_page_cites(note):
    """A spell's note without the spell's page in another book.

    "at will; Player Core 372" -> "at will". Only a registered book's title
    counts, so "DC 25" and "Heightened 5" stay.
    """

    def drop(m):
        return "" if find_source_name_for_label(m[1]) else m[0]

    kept = _NUMBERED_ITEM.sub(drop, note)
    return note if kept == note else kept.strip(";, ")


def _parse_spell(html):
    """Parse a single spell entry from HTML."""
    spell = {"type": "stat_block_section", "subtype": "spell"}
    bsh = BeautifulSoup(html, "html.parser")
    hrefs = bsh.find_all("a")
    links = []
    for a in hrefs:
        _, link = extract_link(a)
        links.append(link)
    spell["links"] = links
    text = get_text(bsh).strip()
    name, count_text, rest = text, "", ""
    if "(" in text:
        parts = [t.strip() for t in text.split("(")]
        assert len(parts) == 2, f"Failed to parse spell: {html}"
        name = parts[0]
        count_text, _, rest = parts[1].partition(")")
        assert count_text.strip(), f"Empty parens after a spell: {html}"
        count_text = _drop_page_cites(count_text)
    spell["name"] = name
    if count_text:
        spell["count_text"] = count_text
        count = None
        for split in [";", ","]:
            remainder = []
            for part in count_text.split(split):
                # AoN writes "(x2)" and "(\u00d72)"; a bare sign is a broken count
                m = re.match(r"^[x\u00d7](\d*)$", part.strip())
                if m:
                    assert count is None and m.group(1), f"Failed to parse spell: {html}"
                    count = int(m.group(1))
                else:
                    remainder.append(part)
                count_text = split.join(remainder)
        # "(\u00d76 overwhelming presence)": a spell lost its comma (qku7)
        assert not any(
            re.match(r"^[x\u00d7]\d", part.strip()) for part in re.split(r"[;,]", count_text)
        ), f"Words after a spell count: {html}"
        if count:
            spell["count"] = count
    else:
        spell["count"] = 1
    # a "|" is table markup the corpus extraction made of a spell list
    assert spell["name"].strip() and "|" not in text, f"Not a spell name: {html}"
    assert not _HEADING_IN_NAME.search(name), f"A heading ran into a spell's name: {name!r}"
    assert not _LABEL_IN_NAME.search(name), f"A list label ran into a spell's name: {name!r}"
    assert ")" not in name and parens_balanced(text), f"Stray paren: {html}"
    assert not re.search(r"\.\s+\S", name), f"Prose ran into a spell's name: {name!r}"
    note = spell.get("count_text", "")
    assert not _HEADING_IN_NOTE.search(note), f"A heading ran into a spell's note: {text!r}"
    assert not rest.strip(), f"Text after a spell's parens: {html}"
    return spell


def normalize_name(name):
    """Fold case and the apostrophe: AoN writes both "warrior\u2019s regret" and "warrior's"."""
    return (name or "").lower().replace("\u2019", "'").replace("\u02bc", "'")


def page_links(stat_block):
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


def spell_aonid(name, links):
    """The spell a listed name links to, or None if the page never links it."""
    targets = links.get(normalize_name(name), set())
    spells = {aonid for game_obj, aonid in targets if game_obj == "Spells"}
    assert len(spells) <= 1, f"{name!r} links to more than one spell: {sorted(spells)}"
    assert spells or not targets, f"{name!r} in a spell list links to {targets}"
    return spells.pop() if spells else None
