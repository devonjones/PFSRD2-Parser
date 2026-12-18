import os
import re
import sys

from bs4 import BeautifulSoup, NavigableString, Tag

from pfsrd2.action import extract_action_type
from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import set_edition_from_db_pass
from pfsrd2.sql.traits import trait_db_pass
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import supersede_pass, write_unless_superseded
from universal.universal import (
    DEGREE_FIELDS,
    aon_pass,
    build_object,
    edition_pass,
    entity_pass,
    extract_link,
    extract_result_blocks,
    extract_sources_from_bs,
    game_id_pass,
    get_links,
    handle_alternate_link,
    parse_universal,
    remove_empty_sections_pass,
    restructure_pass,
    source_pass,
)
from universal.utils import (
    content_filter,
    extract_pfs_availability,
    extract_pfs_note,
    get_text,
    normalize_pfs_to_object,
    remove_empty_fields,
    sidebar_filter,
    strip_block_tags,
)


def parse_spell(filename, options):
    basename = os.path.basename(filename)
    if not options.stdout:
        sys.stderr.write(f"{basename}\n")
    struct = _spell_struct(filename, options)
    newer = supersede_pass(struct, filename, lambda path: _spell_struct(path, options))
    write_unless_superseded(struct, options, basename, newer, struct["game-obj"])
    return struct


def _spell_struct(filename, options):
    """Every pass up to a validated spell; parse_spell decides whether to write it."""
    basename = os.path.basename(filename)
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        pre_filters=[_content_filter, sidebar_filter],
    )
    details = entity_pass(details)
    details = [d for d in details if not (isinstance(d, str) and not d.strip())]
    alternate_links = handle_alternate_link(details, allow_multiple=True)
    struct = restructure_spell_pass(details)
    if alternate_links:
        struct["alternate_link"] = alternate_links
    # Extract PFS before spell_struct_pass so the PFS Note HTML is removed
    # before bold-label extraction sees it
    spell = find_spell(struct)
    if "text" in spell:
        bs = BeautifulSoup(spell["text"], "html.parser")
        struct["pfs"] = extract_pfs_availability(bs)
        extract_pfs_note(bs, struct)
        spell["text"] = str(bs)
    else:
        struct["pfs"] = "Standard"
    normalize_pfs_to_object(struct)

    spell_struct_pass(struct)

    # PFS Note HTML was removed before spell_struct_pass — assert it wasn't re-extracted
    spell = find_spell(struct)
    assert "pfs_note" not in spell, (
        "pfs_note unexpectedly extracted by spell_struct_pass after PFS Note HTML removal"
    )

    # Promote sources to top level early (needed by game_id_pass)
    struct["sources"] = spell["sources"]
    source_pass(struct, find_spell)
    spell_structurize_pass(struct)
    spell_link_pass(struct)
    spell_range_area_pass(struct)
    aon_pass(struct, basename)
    restructure_pass(struct, "spell", find_spell)
    struct["edition"] = edition_pass(struct["sections"])
    struct["sections"] = [s for s in struct["sections"] if s.get("name") != "Legacy Content"]
    remove_empty_sections_pass(struct)
    game_id_pass(struct)
    spell_cleanup_pass(struct)
    set_edition_from_db_pass(struct)
    trait_db_pass(struct)
    license_pass(struct)
    license_consolidation_pass(struct)
    strip_block_tags(struct, extra_tags=["u", "h2", "h3"])
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=_spell_valid_tags)
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "spell.schema.json")
    return struct


def _content_filter(soup):
    """Spell-specific content filter: base filter plus empty <a> and h1 span cleanup."""
    content_filter(soup)
    main = soup.find(id="main")
    if not main:
        return
    for a in main.find_all("a"):
        if not a.string and not a.contents:
            a.decompose()
    # Move action spans and rank badge spans out of h1.title into the body.
    # Some spells have "Name [action] Spell 5" all inside the h1; parse_universal
    # chokes on multiple subtitle spans. Move them after the h1 so the title
    # is just the name and they end up in the text for later extraction.
    h1 = main.find("h1", class_="title")
    if h1:
        anchor = h1
        for node in _title_action_run(h1):
            anchor.insert_after(node)
            anchor = node
        for span in list(h1.find_all("span", style=lambda s: s and "margin-left:auto" in s)):
            anchor.insert_after(span)
            anchor = span
        _strip_cast_range_from_title(h1)


def _is_action_span(node):
    return isinstance(node, Tag) and node.name == "span" and "action" in (node.get("class") or [])


_ACTION_CONNECTOR = re.compile(r"\s*(to|or)\s*$")


def _title_action_run(h1):
    """The h1's action spans with the "to"/"or"/"or more" text that joins them.

    "Heal [one-action] to [three-actions]" yields [span, " to ", span], in
    order, so the cast's action range survives the move out of the h1
    (PFSRD2-Parser-7p7s). A trailing "or more" is part of the range too.
    """
    spans = [s for s in h1.find_all("span") if _is_action_span(s)]
    if not spans:
        return []
    run = []
    node = spans[0]
    while node is not None:
        nxt = node.next_sibling
        if (
            _is_action_span(node)
            or isinstance(node, NavigableString)
            and (
                (_ACTION_CONNECTOR.match(str(node)) and _is_action_span(nxt))
                or re.fullmatch(r"\s*or more\s*", str(node))
            )
        ):
            run.append(node.extract())
        elif not (isinstance(node, NavigableString) and not node.strip()):
            break
        node = nxt
    leftover = [s for s in h1.find_all("span") if _is_action_span(s)]
    assert not leftover, f"action span outside the title's action run: {h1}"
    return run


def _strip_cast_range_from_title(h1):
    """Drop a variable cast time that AoN wrote into the spell's title.

    Three Secrets of Magic spells are titled "Name [two-actions] to 2 rounds".
    Their markup is malformed — an unbalanced </a> inside the h1 pushes the
    name, the action span and the trailing range out of the h1 and into #main
    as loose siblings — so the range is not reachable from inside the h1 and
    ends up concatenated onto the spell's name.

    The range is casting-time detail already carried by the Cast entry, so it
    is removed rather than relocated. Scoped to the title region: it stops at
    the first trait or heading, so action spans in the spell's body are
    untouched.
    """
    node = h1
    while True:
        node = node.next_sibling
        if node is None:
            break
        if isinstance(node, Tag):
            if node.name in ("h1", "h2", "h3", "hr") or "trait" in (node.get("class") or []):
                break
            if "action" not in (node.get("class") or []):
                continue
            following = node.next_sibling
            if _ACTION_CONNECTOR.match(str(following)) and _is_action_span(following.next_sibling):
                continue  # "[one-action] to [three-actions]" is the range itself
            if re.fullmatch(r"\s*or more\s*", str(following)):
                continue  # "[one-action] or more" is the range itself
            if isinstance(following, NavigableString) and re.match(
                r"\s*(to|or more|or)\b", str(following)
            ):
                following.extract()


def restructure_spell_pass(details):
    sb = None
    rest = []
    for obj in details:
        if sb is None:
            sb = obj
        else:
            rest.append(obj)
    top = {"name": sb["name"], "type": "spell", "sections": [sb]}
    sb["type"] = "stat_block_section"
    sb["subtype"] = "spell"

    # The rank badge (e.g. "Spell 5", "Focus 1", "Cantrip 1") appears as a
    # subsection from parse_universal. Extract it into the stat block directly.
    remaining_sections = []
    for section in sb["sections"]:
        name = section.get("name", "")
        match = _RANK_BADGE_RE.match(name)
        if match and not section.get("text") and not section.get("sections"):
            sb["spell_type"] = match.group(1).lower()
            sb["rank"] = int(match.group(2))
        else:
            remaining_sections.append(section)
    sb["sections"] = []

    top["sections"].extend(rest)
    top["sections"].extend(remaining_sections)
    return top


_RANK_BADGE_RE = re.compile(r"^(Spell|Cantrip|Focus)\s+(\d+)$")


def find_spell(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "spell":
            return section


# Bold labels that appear in the spell stat block header area.
# These are extracted as structured fields.
_SPELL_STAT_LABELS = {
    "Traditions",
    "Spell List",
    "Bloodline",
    "Bloodlines",
    "Cast",
    "Range",
    "Targets",
    "Duration",
    "Area",
    "Saving Throw",
    "Defense",
    "Trigger",
    "Requirements",
    "Effect",
    "Access",
    "Catalysts",
    "Mystery",
    "Mysteries",
    "Domain",
    "Domains",
    "Patron Theme",
    "Lesson",
    "Deity",
    "Deities",
    "Amp",
    "Cost",
}


_HEIGHTENED_RE = re.compile(r"^Heightened\b")
_AMP_HEIGHTENED_RE = re.compile(r"^Amp Heightened\b")


def _split_on_hr(bs, before=True):
    """Find the next <hr> in bs and extract content from one side.

    If before=True, extracts siblings before the hr (stats section).
    If before=False, extracts siblings after the hr (heightened section).
    Returns the extracted text, or None if no <hr> found.
    The <hr> is decomposed in either case.
    """
    hr = bs.find("hr")
    if not hr:
        return None
    if before:
        parts = []
        for sibling in list(hr.previous_siblings):
            parts.insert(0, str(sibling))
            sibling.extract()
    else:
        parts = []
        for sibling in list(hr.next_siblings):
            parts.append(str(sibling))
            sibling.extract()
    hr.decompose()
    return "".join(parts).strip()


def spell_struct_pass(struct):
    """Extract structured fields from the spell stat block text."""
    spell = find_spell(struct)
    assert spell is not None, f"No spell section found in {struct.get('name', 'unknown')}"
    if "text" not in spell:
        return
    bs = BeautifulSoup(spell["text"], "html.parser")

    # Extract spell name from the beginning of text
    # Text starts with "Abyssal Plague  [action-span]" before the h3/traits
    _extract_spell_name(bs, spell, struct)

    # Extract traits
    _extract_traits(bs, spell)

    # Extract Legacy Content marker
    _extract_legacy_marker(bs, struct)

    # Extract source
    spell["sources"] = extract_sources_from_bs(bs)
    assert spell["sources"], f"No source found for spell {struct.get('name')!r}"

    # Split on <hr> — pre-hr is stats, post-hr is description + heightened
    pre_hr_text = _split_on_hr(bs, before=True)
    if pre_hr_text is not None:
        _extract_stat_fields(spell, pre_hr_text)

    # Extract heightened from after the second <hr> BEFORE result blocks,
    # so result block extraction doesn't consume heightened text.
    post_hr_text = _split_on_hr(bs, before=False)
    if post_hr_text is not None:
        _extract_heightened(spell, post_hr_text)

    # Extract result blocks from remaining body
    extract_result_blocks(spell, bs)

    # Extract deity form entries from <ul><li><b><a href="Deities...">
    _extract_deity_forms(spell, bs)

    # Clean remaining text as description
    # Remove empty <ul> tags (AoN artifacts)
    for ul in bs.find_all("ul"):
        if not ul.get_text(strip=True):
            ul.decompose()
    text = str(bs).strip()
    text = re.sub(r"^(<br/?>[\s]*)+", "", text)
    text = re.sub(r"(<br/?>[\s]*)+$", "", text)
    spell["text"] = text.strip()


# Minor words that stay lowercase mid-title (AoN page titles capitalize
# them inconsistently: "Arms Of Nature" vs "Arms of Nature", "Show The Way").
_TITLE_MINOR_WORDS = {
    "a",
    "an",
    "and",
    "at",
    "but",
    "by",
    "for",
    "from",
    "in",
    "nor",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}


def _normalize_title_case(name):
    """Lowercase minor words except in first/last position.

    Only ever LOWERCASES already-capitalized minor words — it never
    capitalizes anything, so intentional lowercase styling survives.
    """
    words = name.split(" ")
    for i, w in enumerate(words):
        if i == 0 or i == len(words) - 1:
            continue
        # A word after punctuation starts a new phrase and keeps its case
        # ("For Love, For Lightning").
        if words[i - 1].endswith((",", ":", ";", "—", "-")):
            continue
        if w.lower() in _TITLE_MINOR_WORDS and w[:1].isupper():
            words[i] = w.lower()
    return " ".join(words)


def _clean_spell_name(name):
    """Strip trailing conjunctions and extra whitespace from spell names."""
    name = re.sub(r"\s+(or more|or|to)\s*$", "", name)
    # Collapse multiple spaces
    name = re.sub(r"\s{2,}", " ", name)
    return _normalize_title_case(name.strip())


def _extract_title_action(bs, spell):
    """Take the cast's action (or range of actions) from the title's action run.

    Only the run right after the name: action spans in the body mark the
    1-, 2- and 3-action variants and stay in the text as [#]/[##]/[###]
    (PFSRD2-Parser-7p7s).
    """
    first = next((n for n in bs.children if isinstance(n, Tag)), None)
    if not _is_action_span(first):
        return
    run, node = [], first
    while node is not None:
        nxt = node.next_sibling
        if not (
            _is_action_span(node)
            or (
                isinstance(node, NavigableString)
                and _ACTION_CONNECTOR.match(str(node))
                and _is_action_span(nxt)
            )
            or (isinstance(node, NavigableString) and re.fullmatch(r"\s*or more\s*", str(node)))
        ):
            break
        run.append(str(node.extract()))
        node = nxt
    rest, action = extract_action_type("".join(run))
    assert not rest, f"unparsed text in the cast's action range: {rest!r}"
    spell["action_type"] = action


def _extract_spell_name(bs, spell, struct):
    """Extract the spell name and optional action type from the start of text.

    Two cases:
    1. PFS-link spells: h1 has PFS link, name is leading text in body
    2. Direct-name spells: h1 has the spell name, text starts with action span
    """
    _extract_title_action(bs, spell)

    # Try to extract name from leading text nodes
    name_parts = []
    for node in list(bs.children):
        if isinstance(node, NavigableString):
            text = str(node).strip()
            if text:
                name_parts.append(text)
                node.extract()
            else:
                node.extract()
        else:
            break
    name = " ".join(name_parts).strip()
    name = _clean_spell_name(name)
    if name:
        spell["name"] = name
        struct["name"] = name
    else:
        # Name already set from h1 title by parse_universal — use it as-is
        # Clean any HTML from the name
        name_bs = BeautifulSoup(spell["name"], "html.parser")
        clean_name = _clean_spell_name(get_text(name_bs).strip())
        if clean_name:
            spell["name"] = clean_name
            struct["name"] = clean_name


def _extract_traits(bs, spell):
    """Extract trait spans from the stat block."""
    traits = []
    for span in bs.find_all("span", class_=lambda c: c and "trait" in c):
        a = span.find("a")
        if a:
            name, trait_link = extract_link(a)
            traits.append(
                build_object("stat_block_section", "trait", name.strip(), {"link": trait_link})
            )
        span.decompose()
    # Also remove letter-spacing separator spans
    for span in bs.find_all("span", style=lambda s: s and "letter-spacing" in s):
        span.decompose()
    if traits:
        spell["traits"] = traits


def _extract_legacy_marker(bs, struct):
    """Extract Legacy Content h3 marker into a section for edition detection."""
    h3 = bs.find("h3", string=lambda s: s and "Legacy Content" in s)
    if h3:
        struct["sections"].append(
            {
                "type": "section",
                "name": "Legacy Content",
                "sections": [],
            }
        )
        h3.decompose()


def _extract_stat_fields(spell, text):
    """Extract bold-labeled fields from the pre-hr stat area."""
    bs = BeautifulSoup(text, "html.parser")
    for bold in bs.find_all("b"):
        label = get_text(bold).strip()
        if label == "Source":
            # Already handled
            continue
        if label not in _SPELL_STAT_LABELS:
            # Skip unknown labels (deity names etc. handled later)
            continue
        # Collect everything until next <b> or <br>
        parts = []
        node = bold.next_sibling
        while node:
            if getattr(node, "name", None) == "b":
                break
            if getattr(node, "name", None) == "br":
                node = node.next_sibling
                break
            parts.append(str(node))
            node = node.next_sibling
        value = "".join(parts).strip()
        if value.endswith(";"):
            value = value[:-1].strip()
        key = _label_to_key(label)
        spell[key] = value


def _label_to_key(label):
    """Convert a display label to a snake_case key."""
    mapping = {
        "Traditions": "traditions",
        "Spell List": "spell_list",
        "Bloodline": "bloodline",
        "Bloodlines": "bloodline",
        "Cast": "cast",
        "Range": "range",
        "Targets": "targets",
        "Duration": "duration",
        "Area": "area",
        "Saving Throw": "saving_throw",
        "Defense": "defense",
        "Trigger": "trigger",
        "Requirements": "requirement",
        "Effect": "effect",
        "Access": "access",
        "Catalysts": "catalysts",
        "Mystery": "mystery",
        "Mysteries": "mystery",
        "Domain": "domain",
        "Domains": "domain",
        "Patron Theme": "patron_theme",
        "Lesson": "lesson",
        "Deity": "deity",
        "Deities": "deity",
        "Amp": "amp",
        "Cost": "cost",
    }
    assert label in mapping, f"No key mapping for label: {label!r}"
    return mapping[label]


def _extract_deity_forms(spell, bs):
    """Extract deity-specific battle form entries from <ul><li> blocks.

    Avatar and similar spells list deity-specific forms as <li> items
    with a bold deity link: <li><b><a href="Deities.aspx?ID=...">Name</a></b> stats...</li>
    """
    forms = []
    for ul in list(bs.find_all("ul")):
        ul_forms = []
        for li in ul.find_all("li"):
            b = li.find("b", recursive=False)
            if not b:
                continue
            a = b.find("a", attrs={"game-obj": "Deities"})
            if not a:
                # Also check for pre-href_filter links
                a = b.find("a", href=lambda h: h and "Deities" in h)
            if not a:
                continue
            name, link = extract_link(a)
            name = name.strip()
            # Remove the bold deity tag from the li text
            b.decompose()
            text = str(li)
            # Strip li tags and leading/trailing whitespace
            text = re.sub(r"^<li>\s*", "", text)
            text = re.sub(r"\s*</li>$", "", text)
            text = text.strip()
            form = build_object(
                "stat_block_section", "deity_form", name, {"link": link, "text": text}
            )
            ul_forms.append(form)
        if ul_forms:
            forms.extend(ul_forms)
            ul.decompose()
    if forms:
        spell["deity_forms"] = forms


def _extract_heightened(spell, text):
    """Extract heightened entries into a structured array."""
    bs = BeautifulSoup(text, "html.parser")
    heightened = []
    for bold in bs.find_all("b"):
        label = get_text(bold).strip()
        if not (_HEIGHTENED_RE.match(label) or _AMP_HEIGHTENED_RE.match(label)):
            continue
        # Parse the level/increment from the label
        entry = _parse_heightened_label(label)
        # Collect text until next <b> that's a heightened label
        parts = []
        node = bold.next_sibling
        while node:
            if getattr(node, "name", None) == "b":
                next_label = get_text(node).strip()
                if _HEIGHTENED_RE.match(next_label) or _AMP_HEIGHTENED_RE.match(next_label):
                    break
            parts.append(str(node))
            node = node.next_sibling
        value = "".join(parts).strip()
        value = re.sub(r"^(<br/?>[\s]*)+", "", value)
        value = re.sub(r"(<br/?>[\s]*)+$", "", value)
        entry["text"] = value
        heightened.append(entry)
    if heightened:
        spell["heightened"] = heightened


def _parse_heightened_label(label):
    """Parse 'Heightened (+1)', 'Heightened (4th)', 'Amp Heightened (+2)' etc."""
    entry = {
        "type": "stat_block_section",
        "subtype": "heightened",
    }
    if label.startswith("Amp"):
        entry["amp"] = True
    # Extract the parenthetical
    match = re.search(r"\(([^)]+)\)", label)
    assert match, f"Heightened label without parenthetical: {label!r}"
    inner = match.group(1).strip()
    if inner.startswith("+"):
        entry["increment"] = int(inner[1:])
    else:
        # "4th", "9th", "10th" -> extract number
        level_match = re.match(r"(\d+)", inner)
        assert level_match, f"Can't parse heightened level: {inner!r}"
        entry["level"] = int(level_match.group(1))
    return entry


_ACCESS_FIELDS = {
    "traditions": "tradition",
    "spell_list": "spell_list",
    "bloodline": "bloodline",
    "deity": "deity",
    "domain": "domain",
    "mystery": "mystery",
    "lesson": "lesson",
    "patron_theme": "patron_theme",
}


def spell_structurize_pass(struct):
    """Convert flat string fields into structured objects.

    Runs BEFORE spell_link_pass — fields still contain HTML with <a> tags.
    Builds: spell_access, spell_cast, spell_defense.
    """
    spell = find_spell(struct)
    assert spell is not None, f"No spell found in {struct.get('name')}"
    _build_spell_access(spell)
    _build_spell_cast(spell)
    _build_spell_defense(spell)


def _build_spell_access(spell):
    """Build spell_access array from access field HTML strings."""
    access = []
    for field, access_type in _ACCESS_FIELDS.items():
        if field not in spell:
            continue
        value = spell[field]
        if value == "N/A":
            del spell[field]
            continue
        bs = BeautifulSoup(value, "html.parser")
        # Extract linked entries
        for a in list(bs.find_all("a")):
            name = get_text(a).strip()
            if not name:
                continue
            _, link = extract_link(a)
            obj = build_object(
                "stat_block_section",
                "spell_access",
                name,
                {"access_type": access_type, "link": link},
            )
            access.append(obj)
            parent = a.parent
            if parent and parent.name == "u":
                parent.decompose()
            else:
                a.decompose()
        # Check for remaining unlinked entries
        remaining = get_text(bs).strip()
        if remaining:
            for part in remaining.split(","):
                name = part.strip()
                if name:
                    obj = build_object(
                        "stat_block_section",
                        "spell_access",
                        name,
                        {"access_type": access_type},
                    )
                    access.append(obj)
        del spell[field]
    if access:
        spell["spell_access"] = access


def _classify_cast_text(cast_obj, text, components):
    """Classify remaining cast text as time, note, or plain-text components."""
    if not text:
        return
    if re.match(r"\d", text):
        # Timed cast: "1 minute", "10 minutes", etc.
        cast_obj["time"] = text
    elif text.startswith("*"):
        # Nethys notes: "*(none printed)*", etc.
        cast_obj["note"] = text
    elif not components:
        # Plain text components (no links)
        for part in text.split(","):
            name = part.strip()
            if name:
                comp = build_object(
                    "stat_block_section",
                    "spell_cast_component",
                    name,
                )
                components.append(comp)


def _build_spell_cast(spell):
    """Build spell_cast object from cast HTML string + action_type."""
    cast_html = spell.pop("cast", None)
    action_type = spell.pop("action_type", None)

    if not cast_html and not action_type:
        return

    cast_obj = {
        "type": "stat_block_section",
        "subtype": "spell_cast",
    }

    if action_type:
        cast_obj["action_type"] = action_type

    if cast_html:
        bs = BeautifulSoup(cast_html, "html.parser")
        # Strip action spans (already extracted as action_type)
        for span in bs.find_all("span", {"class": "action"}):
            span.decompose()
        for span in bs.find_all("span", style=lambda s: s and "letter-spacing" in s):
            span.decompose()

        # Extract component objects from <a> tags
        components = []
        for a in list(bs.find_all("a")):
            comp_name = get_text(a).strip()
            if comp_name:
                _, comp_link = extract_link(a)
                comp = build_object(
                    "stat_block_section",
                    "spell_cast_component",
                    comp_name,
                    {"link": comp_link},
                )
                components.append(comp)
                parent = a.parent
                if parent and parent.name == "u":
                    parent.decompose()
                else:
                    a.decompose()

        # Get remaining text (time, artifacts, etc.)
        text = get_text(bs).strip()
        text = re.sub(r"^\s*(to|or|more)\s+", "", text)
        text = re.sub(r"\s{2,}", " ", text).strip()
        # Remove empty parenthetical left from extracted components
        text = re.sub(r"\s*\([,\s]*\)\s*", "", text).strip()
        text = text.strip(", ")

        _classify_cast_text(cast_obj, text, components)

        if components:
            cast_obj["components"] = components

    spell["cast"] = cast_obj


def _build_spell_defense(spell):
    """Build spell_defense object from saving_throw/defense + result blocks."""
    save_html = None
    if "defense" in spell:
        save_html = spell.pop("defense")
    elif "saving_throw" in spell:
        save_html = spell.pop("saving_throw")

    result_keys = list(DEGREE_FIELDS)
    has_results = any(k in spell for k in result_keys)

    if not save_html and not has_results:
        return

    defense = {
        "type": "stat_block_section",
        "subtype": "spell_defense",
    }

    if save_html:
        bs = BeautifulSoup(save_html, "html.parser")
        # Extract "basic" link if present
        for a in list(bs.find_all("a")):
            name = get_text(a).strip()
            if name.lower() == "basic":
                _, basic_link = extract_link(a)
                defense.setdefault("links", []).append(basic_link)
                parent = a.parent
                if parent and parent.name == "u":
                    parent.decompose()
                else:
                    a.decompose()
        clean_text = get_text(bs).strip()
        basic = clean_text.lower().startswith("basic") or "links" in defense
        if basic:
            defense["basic"] = True
            save_name = re.sub(r"^basic\s*", "", clean_text, flags=re.IGNORECASE).strip()
        else:
            save_name = clean_text

        _SAVE_TYPES = {
            "fortitude": "Fort",
            "reflex": "Ref",
            "will": "Will",
        }
        save_lower = save_name.lower()
        if save_lower in _SAVE_TYPES:
            defense["save_type"] = _SAVE_TYPES[save_lower]
        elif save_name:
            defense["text"] = save_name

    # Move result blocks into defense (still HTML, processed by link_pass later)
    for key in result_keys:
        if key in spell:
            defense[key] = spell.pop(key)
    # extract_result_blocks models the degrees where it writes them, which is
    # the spell; the degrees then move here, so their structure has to move
    # with them or it is stranded on an object that no longer has the degrees.
    if "degree_effects" in spell:
        defense["degree_effects"] = spell.pop("degree_effects")

    spell["defense"] = defense


def spell_link_pass(struct):
    """Extract links from all text fields and unwrap <a> tags."""
    # Fields that still need link extraction. Access fields, cast, defense,
    # and result blocks are handled by spell_structurize_pass.
    _LINK_FIELDS = [
        "text",
        "requirement",
        "trigger",
        "effect",
        "catalysts",
        "access",
        "amp",
        "range",
        "targets",
        "duration",
        "area",
        "cost",
    ]

    def _handle_text_field(section, field):
        if field not in section:
            return
        bs = BeautifulSoup(section[field], "html.parser")
        links = get_links(bs, unwrap=True)
        if links:
            linklist = section.setdefault("links", [])
            linklist.extend(links)
        # Action spans stay: markdown renders them as [#]/[##]/[###], which
        # is how variant lines say which version they are (PFSRD2-Parser-7p7s).
        # Strip letter-spacing spans
        for span in bs.find_all("span", style=lambda s: s and "letter-spacing" in s):
            span.decompose()
        section[field] = str(bs).strip()

    def _process_section(section):
        _handle_text_field(section, "name")
        for field in _LINK_FIELDS:
            _handle_text_field(section, field)
        # Process defense result block fields
        defense = section.get("defense")
        if defense and isinstance(defense, dict):
            for field in DEGREE_FIELDS:
                _handle_text_field(defense, field)
        # Process heightened entries
        for h in section.get("heightened", []):
            _handle_text_field(h, "text")
        # Process deity form entries
        for df in section.get("deity_forms", []):
            _handle_text_field(df, "text")
        for s in section.get("sections", []):
            _process_section(s)

    for section in struct["sections"]:
        _process_section(section)


def spell_range_area_pass(struct):
    """Convert spell range and area from strings to structured objects."""
    spell = find_spell(struct)

    if "range" in spell and isinstance(spell["range"], str):
        spell["range"] = _parse_spell_range(spell["range"])

    if "area" in spell and isinstance(spell["area"], str):
        spell["area"] = _parse_spell_area(spell["area"])


def _parse_spell_range(text):
    """Parse a spell range string into a structured range object."""
    text = text.strip()
    result = {
        "type": "stat_block_section",
        "subtype": "range",
        "text": text,
    }

    lower = text.lower()

    # Touch
    if lower == "touch":
        result["range"] = 0
        result["unit"] = "feet"
        result["touch"] = True
        return result

    # "touch or X feet"
    if lower.startswith("touch or "):
        result["touch"] = True
        # Try to extract the numeric part
        remainder = text[len("touch or ") :]
        parsed = _parse_distance(remainder)
        if parsed:
            result["range"] = parsed[0]
            result["unit"] = parsed[1]
        return result

    # Standard numeric: "X feet", "X miles"
    parsed = _parse_distance(text)
    if parsed:
        result["range"] = parsed[0]
        result["unit"] = parsed[1]
        return result

    # Area-like values in range field: "30-foot cone", "20-foot emanation"
    area = _parse_single_area(text)
    if area:
        # These are areas misplaced in range — keep as range object but
        # store the area size as the range. The text preserves what AoN said.
        result["range"] = area["size"]
        result["unit"] = area["unit"]
        return result

    # Unparseable ("varies", "planetary", "unlimited", "see text", etc.)
    # Keep just the text
    return result


def _parse_spell_area(text):
    """Parse a spell area string into a structured area object or list."""
    text = text.strip()

    # Try as a single area first
    area = _parse_single_area(text)
    if area:
        return area

    # Compound: "10-foot-radius burst, 30-foot cone, or 60-foot line"
    # Split on ", or " and ", " and try each part
    parts = re.split(r",\s*(?:or\s+)?|\s+or\s+", text)
    areas = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        area = _parse_single_area(part)
        if area:
            areas.append(area)

    if areas:
        # For compound areas, return the first parsed area but keep full text
        result = areas[0]
        result["text"] = text
        return result

    # Unparseable — return as text-only object
    return {
        "type": "stat_block_section",
        "subtype": "area",
        "text": text,
    }


_DISTANCE_PATTERN = re.compile(r"^([\d,]+)\s*(feet|foot|ft|miles?|Feet)(?:\s|$)", re.I)

_AREA_PATTERN_SPELL = re.compile(
    r"(\d+)[- ](foot|mile)(?:[- ]radius)?\s*(line|cone|burst|emanation|wall|cylinder)",
    re.I,
)

_AREA_CYLINDER = re.compile(
    r"(\d+)[- ]foot[- ]radius,?\s*(\d+)[- ]foot[- ]tall\s*cylinder",
    re.I,
)

_SHAPE_MAP_SPELL = {
    "line": "line",
    "cone": "cone",
    "burst": "burst",
    "emanation": "emanation",
    "wall": "wall",
    "cylinder": "cylinder",
}


def _parse_distance(text):
    """Parse 'X feet' or 'X miles' from text. Returns (value, unit) or None."""
    text = text.strip()
    # Strip trailing parenthetical modifiers
    if "(" in text:
        text = text[: text.index("(")].strip()
    m = _DISTANCE_PATTERN.match(text)
    if m:
        value = int(m.group(1).replace(",", ""))
        raw_unit = m.group(2).lower()
        unit = "miles" if raw_unit.startswith("mile") else "feet"
        return (value, unit)
    return None


def _parse_single_area(text):
    """Parse a single area string like '30-foot cone'. Returns area object or None."""
    text = text.strip()

    # Cylinder: "10-foot radius, 50-foot-tall cylinder"
    m = _AREA_CYLINDER.search(text)
    if m:
        return {
            "type": "stat_block_section",
            "subtype": "area",
            "text": text,
            "shape": "cylinder",
            "size": int(m.group(1)),
            "unit": "feet",
        }

    # Standard shapes: "30-foot cone", "10-foot burst", "10-foot-radius emanation"
    m = _AREA_PATTERN_SPELL.search(text)
    if m:
        size = int(m.group(1))
        raw_unit = m.group(2).lower()
        shape = _SHAPE_MAP_SPELL[m.group(3).lower()]
        unit = "miles" if raw_unit == "mile" else "feet"
        return {
            "type": "stat_block_section",
            "subtype": "area",
            "text": text,
            "shape": shape,
            "size": size,
            "unit": unit,
        }

    return None


def spell_cleanup_pass(struct):
    """Clean up spell object after restructuring."""
    assert "spell" in struct, f"No spell object found in struct: {struct.get('name')}"
    spell = struct["spell"]

    # Promote name to top level
    struct["name"] = spell["name"]

    # Promote sources to top level (needed for file output and game_id)
    if "sources" in spell:
        struct["sources"] = spell["sources"]
        del spell["sources"]

    # Clean up empty sections
    if "sections" in spell:
        del spell["sections"]


def _spell_valid_tags(struct, name, path, validset):
    """Add spell-specific tags to the markdown valid set.

    202+ spells use <b> for inline labels in descriptions (battle forms,
    heightened sub-effects, variant entries). <i> for spell names and <span>
    for action icons are also common. Blanket allowance trades some strategic
    fragility for correctness — scoping narrowly would break too many spells.
    """
    validset.update({"b", "i", "span"})
