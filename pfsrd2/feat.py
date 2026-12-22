import glob
import os
import re
import sys

from bs4 import BeautifulSoup

from pfsrd2.action import ACTION_TITLE_MAP
from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.traits import trait_db_pass
from universal.ability import parse_ability_from_html
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import supersede_pass, write_unless_superseded
from universal.universal import (
    DEGREE_FIELDS,
    aon_pass,
    build_object,
    edition_from_alternate_link,
    edition_pass,
    entity_pass,
    extract_bold_fields,
    extract_link,
    extract_result_blocks,
    extract_source,
    extract_sources_from_bs,
    game_id_pass,
    get_links,
    handle_alternate_link,
    is_action,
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
    has_name,
    next_content_sibling,
    normalize_pfs_to_object,
    remove_empty_fields,
    sidebar_filter,
    starts_a_blank_line,
    strip_block_tags,
)


def parse_feat(filename, options):
    basename = os.path.basename(filename)
    if not options.stdout:
        sys.stderr.write(f"{basename}\n")
    struct = _feat_struct(filename, options)
    newer = supersede_pass(struct, filename, lambda path: _feat_struct(path, options))
    write_unless_superseded(struct, options, basename, newer, struct["game-obj"])
    return struct


def _feat_struct(filename, options):
    """Every pass up to a validated feat; parse_feat decides whether to write it."""
    basename = os.path.basename(filename)
    details = parse_universal(
        filename,
        max_title=4,
        cssclass="main",
        pre_filters=[_content_filter, sidebar_filter],
    )
    details = entity_pass(details)
    details = [d for d in details if not (isinstance(d, str) and not d.strip())]
    alternate_link = handle_alternate_link(details, allow_multiple=True)
    struct = restructure_feat_pass(details)

    # Extract PFS availability from img + PFS Note from HTML
    feat = find_feat(struct)
    if "text" in feat:
        bs = BeautifulSoup(feat["text"], "html.parser")
        struct["pfs"] = extract_pfs_availability(bs)
        extract_pfs_note(bs, struct)
        feat["text"] = str(bs)
    else:
        struct["pfs"] = "Standard"
    normalize_pfs_to_object(struct)

    if alternate_link:
        if isinstance(alternate_link, list):
            struct["alternate_link"] = alternate_link[0]
            if len(alternate_link) > 1:
                struct["alternate_links"] = alternate_link
        else:
            struct["alternate_link"] = alternate_link
    feat_extract_pass(struct)
    _detect_archetype_level(struct, filename)
    _extract_called_actions(struct)
    source_pass(struct, find_feat)
    feat_link_pass(struct)
    # Normalize ArchLevel variants: Feats.aspx.ID_4803.ArchLevel_8 -> Feats.aspx.ID_4803
    aon_basename = re.sub(r"\.ArchLevel_\d+", "", basename)
    aon_pass(struct, aon_basename)
    restructure_pass(struct, "feat", find_feat)
    struct["edition"] = edition_from_alternate_link(struct) or edition_pass(struct["sections"])
    struct["sections"] = [
        s for s in struct["sections"] if s.get("name") not in ("Legacy Content", "Traits")
    ]
    remove_empty_sections_pass(struct)
    game_id_pass(struct)
    feat_cleanup_pass(struct)
    trait_db_pass(struct)
    feat_license_pass(struct)
    strip_block_tags(struct)
    universal_markdown_pass(struct, struct["name"], "")
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "feat.schema.json")
    return struct


def _content_filter(soup):
    content_filter(soup)
    # Move action and level spans out of h1 titles
    # Some feats have both [action] and "Feat N" spans inside h1
    main = soup.find(id="main")
    if not main:
        return
    for h1 in main.find_all("h1", class_="title"):
        spans_to_move = []
        for span in h1.find_all("span"):
            if "action" in span.get("class", []) or "margin-left" in (span.get("style") or ""):
                spans_to_move.append(span)
        for span in spans_to_move:
            span.extract()
            h1.insert_after(span)


def restructure_feat_pass(details):
    """Build feat structure from parse_universal output.

    parse_universal produces:
      detail[0]:
        name: PFS link (garbage)
        text: '<a game-obj="Feats">Feat Name</a> [action span]'
        sections: varied structure depending on legacy/remastered/spoiler presence
    """
    assert len(details) > 0, "No details from parse_universal"
    first = details[0]
    rest = details[1:]

    # Extract feat name and action span
    # The feat name link can be in first.text (standard) or first.name (wrapped-span)
    feat_name = ""
    action_text = ""
    for field in ("text", "name"):
        field_val = first.get(field, "") or ""
        bs = BeautifulSoup(field_val, "html.parser")
        name_link = bs.find("a", attrs={"game-obj": "Feats"})
        if name_link:
            feat_name = get_text(name_link).strip()
            action_text = str(bs)
            break
    assert (
        feat_name
    ), f"Could not extract feat name from sections: {[s.get('name') for s in first.get('sections', [])]}"

    # Scan all sections recursively to find feat level and content
    feat_level = None
    content_text = None
    is_legacy = False
    extra_sections = []

    feat_section_text = None  # Non-content text from "Feat N" section (e.g., action span)

    def _scan_sections(sections):
        """Scan sections to find feat level, content text, and legacy marker.

        Returns True if content was found within these sections (so the caller
        knows not to add the parent section to extras).
        """
        nonlocal feat_level, content_text, is_legacy, feat_section_text
        found_content = False
        for section in sections:
            name = section.get("name", "")
            match = re.match(r"Feat\s+(\d+)", name)
            if match:
                feat_level = int(match.group(1))
                if "text" in section and content_text is None:
                    # Only treat as content if it has Source tag (real content)
                    if "Source" in section["text"]:
                        content_text = section["text"]
                        found_content = True
                    else:
                        # Store non-content text (action span etc.) for later
                        feat_section_text = section["text"]
                if _scan_sections(section.get("sections", [])):
                    found_content = True
            elif name == "Legacy Content":
                is_legacy = True
                if "text" in section and content_text is None:
                    content_text = section["text"]
                    found_content = True
                if _scan_sections(section.get("sections", [])):
                    found_content = True
            else:
                # Scan subsections first (content may be nested under spoiler etc.)
                child_found = _scan_sections(section.get("sections", []))
                if child_found:
                    found_content = True
                elif content_text is None and "Source" in section.get("text", ""):
                    # This section IS the content
                    content_text = section["text"]
                    found_content = True
                else:
                    extra_sections.append(section)
        return found_content

    _scan_sections(first.get("sections", []))

    # Fallback: if no content found in sections, the content is in first's text
    # This happens when parse_universal wraps everything in a single section
    # (e.g., when the h1 span wraps all content)
    if content_text is None and "Source" in first.get("text", ""):
        content_text = first["text"]
        # Name is directly in the name field, not in text
        name_bs = BeautifulSoup(first.get("name", ""), "html.parser")
        name_link2 = name_bs.find("a", attrs={"game-obj": "Feats"})
        if name_link2:
            feat_name = get_text(name_link2).strip()
        action_text = first.get("name", "")
        # Level may be in subname
        subname = first.get("subname", "")
        level_match = re.match(r"Feat\s+(\d+)", subname)
        if level_match and feat_level is None:
            feat_level = int(level_match.group(1))

    # Build the stat block
    sb = {
        "name": feat_name,
        "type": "stat_block_section",
        "subtype": "feat",
        "sections": [],
    }
    if content_text:
        sb["text"] = content_text
    if feat_level is not None:
        sb["level"] = feat_level
    # Combine all sources of action span HTML for extraction
    # action_text comes from first.text, feat_section_text from "Feat N" section
    sb["_name_html"] = action_text + (" " + feat_section_text if feat_section_text else "")

    top = {"name": feat_name, "type": "feat", "sections": [sb]}
    if is_legacy:
        top["sections"].append({"name": "Legacy Content", "type": "section", "sections": []})
    top["sections"].extend(extra_sections)
    top["sections"].extend(rest)

    return top


def find_feat(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "feat":
            return section


def feat_extract_pass(struct):
    """Extract structured fields from the feat stat block text."""
    feat = find_feat(struct)
    assert feat is not None, f"No feat section found in {struct.get('name', 'unknown')}"

    # Extract action type from the name HTML
    _extract_action_type(feat)

    if "text" not in feat:
        return

    bs = BeautifulSoup(feat["text"], "html.parser")

    # 1. Extract trait spans (includes traituncommon, traitrare, traitunique, traitalignment)
    traits = []
    for span in bs.find_all("span", class_=lambda c: c and c.startswith("trait")):
        a = span.find("a")
        if a:
            name, trait_link = extract_link(a)
            trait_obj = build_object(
                "stat_block_section", "trait", name.strip(), {"link": trait_link}
            )
            # Split valued traits like "Additive 1" into name="Additive" + value="1"
            value_match = re.match(r"^(.+?)\s+(\d+)$", trait_obj["name"])
            if value_match:
                trait_obj["name"] = value_match.group(1)
                trait_obj["value"] = value_match.group(2)
            traits.append(trait_obj)
        span.decompose()
    if traits:
        feat["traits"] = traits

    # 2. Strip letter-spacing spans (trait separators)
    for span in bs.find_all("span", style=lambda s: s and "letter-spacing" in s):
        span.decompose()

    # 3. Extract source(s)
    sources = extract_sources_from_bs(bs)
    assert sources, f"No sources found for feat {feat.get('name', 'unknown')}"
    feat["sources"] = sources

    # 4. Split on <hr> — pre-hr is stats, post-hr is description
    hr = bs.find("hr")
    if hr:
        pre_hr_parts = []
        for sibling in list(hr.previous_siblings):
            pre_hr_parts.insert(0, str(sibling))
            sibling.extract()
        hr.decompose()
        pre_hr_text = "".join(pre_hr_parts).strip()
        _extract_bold_fields(feat, pre_hr_text)

    # 5. Extract calledAction divs from post-hr text before bold field extraction
    # (prevents calledAction content from being absorbed into bold fields)
    for div in list(bs.find_all("div", {"class": "calledAction"})):
        action = _parse_called_action(div)
        div.extract()
        feat.setdefault("abilities", []).append(action)

    # 6. Extract trailing h2 sections ("Leads To...", "Traits") and trait-entry
    # divs that are sometimes trapped in the feat text instead of being split
    # into separate sections by parse_universal
    _extract_trailing_sections(struct, bs)

    # 6b. Actions the feat grants inline carry their own Trigger, Effect and
    # so on, which must not land on the feat
    _extract_inline_actions(feat, bs)

    # 7. Extract result blocks from remaining text
    extract_result_blocks(feat, bs, break_on_any_bold=True)

    # 8. Extract bold fields from post-hr text (Special, Trigger, Requirement
    # can appear in the description after the <hr> divider)
    _extract_bold_fields_from_bs(feat, bs)
    _take_addendum_sources(feat, bs)

    # 9. Clean remaining text
    text = str(bs).strip()
    text = re.sub(r"^(<br/?>[\s]*)+", "", text)
    text = re.sub(r"(<br/?>[\s]*)+$", "", text)
    feat["text"] = text.strip()


def _detect_archetype_level(struct, filename):
    """Record the levels this feat's ArchLevel variant pages give it.

    Archetypes can offer one feat at different levels; archetype_level is the lowest.
    """
    levels = sorted(
        int(re.search(r"\.ArchLevel_(\d+)(\.html)?$", path)[1])
        for path in glob.glob(filename.removesuffix(".html") + ".ArchLevel_*")
    )
    if levels:
        feat = find_feat(struct)
        feat["archetype_level"] = levels[0]
        feat["archetype_levels"] = levels


def _extract_action_type(feat):
    """Extract action type from the stored name HTML."""
    name_html = feat.pop("_name_html", "")
    if not name_html:
        return
    bs = BeautifulSoup(name_html, "html.parser")
    action_span = bs.find("span", {"class": "action"})
    if action_span:
        title = action_span.get("title", "")
        assert title in ACTION_TITLE_MAP, f"Unknown action title: {title}"
        feat["action_type"] = build_object(
            "stat_block_section", "action_type", ACTION_TITLE_MAP[title]
        )


def _extract_bold_fields(section, text):
    """Extract Prerequisites, Archetype, Requirements, Trigger, etc. from text string."""
    bs = BeautifulSoup(text, "html.parser")
    _extract_bold_fields_from_bs(section, bs)
    _attach_archetype_note(section)


def _extract_archetypes(section, bs):
    """Extract Archetype/Archetypes bold field into structured array.

    Parses archetype links, detects '*' footnote markers on individual archetypes,
    and extracts the '* This archetype/version...' note text.
    """
    bold = None
    for b in list(bs.find_all("b")):
        label = get_text(b).strip()
        if label in ("Archetype", "Archetypes"):
            bold = b
            break
    if not bold:
        return

    # Collect sibling nodes until next <b> tag
    nodes_to_remove = []
    node = bold.next_sibling
    value_nodes = []
    note_nodes = []
    in_note = False
    while node:
        if getattr(node, "name", None) == "b":
            break
        # Detect "* This archetype/version..." note (not a bare "*" star marker)
        if not in_note and isinstance(node, str) and re.match(r"^\*\s+\w", node.lstrip()):
            in_note = True
        if in_note:
            note_nodes.append(node)
        else:
            value_nodes.append(node)
        nodes_to_remove.append(node)
        node = node.next_sibling

    # Parse archetype links from value nodes
    value_html = "".join(str(n) for n in value_nodes).strip()
    value_html = re.sub(r"<br/?>[\s]*$", "", value_html)
    value_bs = BeautifulSoup(value_html, "html.parser")

    archetypes = []
    for a in value_bs.find_all("a"):
        name, link_obj = extract_link(a)
        arch_obj = {"name": name.strip(), "type": "feat_archetype"}
        if link_obj:
            arch_obj["link"] = link_obj
        # Check for '*' immediately after this link's parent <u> or the <a> itself
        parent = a.parent
        target = parent if parent and parent.name == "u" else a
        next_sib = target.next_sibling
        if isinstance(next_sib, str) and next_sib.startswith("*"):
            arch_obj["star"] = True
        archetypes.append(arch_obj)

    if not archetypes:
        return

    # Extract note text if present
    if note_nodes:
        note_text = "".join(str(n) for n in note_nodes).strip()
        note_text = re.sub(r"<br/?>[\s]*$", "", note_text)
        # Strip leading "* " from note
        note_text = re.sub(r"^\*\s*", "", note_text)
        if note_text:
            for arch in archetypes:
                if arch.get("star"):
                    arch["note"] = note_text
                    del arch["star"]

    section["archetype"] = archetypes

    # Remove extracted nodes from BS
    for n in nodes_to_remove:
        n.extract()
    bold.decompose()


def _attach_archetype_note(section):
    """Find '* This archetype/version...' note in field values and move to archetypes.

    The note often ends up appended to the last pre-hr bold field value (e.g. requirement)
    because it appears after all bold fields in the HTML. Strip it from the field and
    attach it to starred archetype objects.
    """
    archetypes = section.get("archetype")
    if not archetypes or not isinstance(archetypes, list):
        return
    # Already have notes from inline detection
    starred = [a for a in archetypes if a.get("star")]
    if starred and any("note" in a for a in starred):
        return

    # Only scan bold-extracted fields, not description text or name
    _note_scan_fields = {
        "requirement",
        "prerequisite",
        "trigger",
        "frequency",
        "cost",
        "duration",
        "access",
        "special",
        "effect",
    }
    note_re = re.compile(r"\s*\*\s+(This (?:archetype|version)\b.+)")
    for key in _note_scan_fields:
        val = section.get(key)
        if not isinstance(val, str):
            continue
        m = note_re.search(val)
        if m:
            note_text = m.group(1).strip()
            # Strip trailing <br> from note
            note_text = re.sub(r"<br/?>[\s]*$", "", note_text).strip()
            # Remove note from field value
            section[key] = val[: m.start()].rstrip()
            # Strip trailing <br> from cleaned value
            section[key] = re.sub(r"<br/?>[\s]*$", "", section[key]).strip()
            # Attach note to starred archetypes, or all if none are starred
            targets = starred if starred else archetypes
            for arch in targets:
                arch["note"] = note_text
                arch.pop("star", None)
            return


_FEAT_BOLD_LABELS = {
    "Prerequisites",
    "Prerequisite",
    "Requirements",
    "Requirement",
    "Trigger",
    "Frequency",
    "Cost",
    "Duration",
    "Access",
    "Special",
    "Effect",
}


def _extract_bold_fields_from_bs(section, bs):
    """Extract bold-labeled fields from a BS object, removing them in place."""
    _extract_archetypes(section, bs)
    extract_bold_fields(section, bs, _FEAT_BOLD_LABELS, decompose=True, skip_list_items=True)


def _extract_trailing_sections(struct, bs):
    """Extract h2 sections and trait-entry divs trapped in feat text.

    Some feats (mostly legacy dedication feats) have "X Leads To..." and
    "Traits" h2 sections inside the feat text instead of as separate sections.
    This happens when parse_universal can't split them due to DOM structure.
    """
    for h2 in list(bs.find_all("h2", class_="title")):
        name = get_text(h2).strip()
        # Collect all content after the h2 until the next h2
        parts = []
        nodes_to_remove = []
        node = h2.next_sibling
        while node:
            if getattr(node, "name", None) == "h2":
                break
            parts.append(str(node))
            nodes_to_remove.append(node)
            node = node.next_sibling
        text = "".join(parts).strip()
        for n in nodes_to_remove:
            n.extract()
        h2.decompose()
        # Drop "Traits" sections — redundant with enriched trait objects
        if name == "Traits":
            continue
        if name or text:
            section = {"name": name, "type": "section", "sections": []}
            if text:
                section["text"] = text
            struct["sections"].append(section)

    # Remove any remaining trait-entry divs
    for div in list(bs.find_all("div", {"class": "trait-entry"})):
        div.extract()


# A bold before an action icon is an action the feat grants, except a strike
# line in a companion's stat block, which stays in the feat's text.
_INLINE_ACTION_SKIP = {"Melee", "Ranged"}


def _inline_action_lead(node):
    if getattr(node, "name", None) != "b" or get_text(node).strip() in _INLINE_ACTION_SKIP:
        return False
    nxt = next_content_sibling(node)
    return has_name(nxt, "span") and is_action(nxt)


def _ends_inline_action(node):
    # Special is the feat's own, even straight after an action (Feats 3873)
    if getattr(node, "name", None) in ("div", "h2", "h3", "hr") or _inline_action_lead(node):
        return True
    if has_name(node, "b") and get_text(node).strip() == "Special":
        return True
    return getattr(node, "name", None) == "br" and starts_a_blank_line(node)


def _extract_inline_actions(feat, bs):
    """Move each inline granted action, from its bold name to the next blank
    line, block, action or feat-level Special, out of the feat's text into
    its abilities."""
    for lead in [b for b in bs.find_all("b", recursive=False) if _inline_action_lead(b)]:
        nodes = []
        node = lead.next_sibling
        while node is not None and not _ends_inline_action(node):
            nodes.append(node)
            node = node.next_sibling
        name = get_text(lead).strip()
        html = "".join(str(n) for n in nodes)
        for n in [lead, *nodes]:
            n.extract()
        ability = parse_ability_from_html(
            name, html, ability_type="called", addon_labels=_FEAT_BOLD_LABELS
        )
        feat.setdefault("abilities", []).append(ability)


def _extract_called_actions(struct):
    """Extract calledAction divs from section text into structured ability objects.

    Some feats (e.g., Beastmaster Dedication, Additional Follower) have embedded
    action definitions in extra sections. These contain h3 titles, traits, sources,
    and description text that would fail markdown validation if left in raw text.
    """
    for section in struct.get("sections", []):
        _extract_called_actions_from_section(section)


def _extract_called_actions_from_section(section):
    """Process a single section, extracting any calledAction divs."""
    # Recurse into subsections first
    for sub in section.get("sections", []):
        _extract_called_actions_from_section(sub)

    if "text" not in section:
        return

    bs = BeautifulSoup(section["text"], "html.parser")
    called_divs = bs.find_all("div", {"class": "calledAction"})
    if not called_divs:
        return

    for div in called_divs:
        action = _parse_called_action(div)
        div.extract()
        section.setdefault("abilities", []).append(action)

    section["text"] = str(bs).strip()


def _parse_called_action(div):
    """Parse a calledAction div into a structured ability object.

    Extracts name/link from h3, source, and trailing h2 sections (all
    feat-specific), then delegates trait/bold-field/result/text extraction
    to the unified ability parser.
    """
    # 1. Extract name from h3 title (feat-specific — abilities use <b>)
    name = ""
    link = None
    h3 = div.find("h3")
    if h3:
        a = h3.find("a")
        if a:
            name, link = extract_link(a)
            name = name.strip()
        else:
            name = get_text(h3).strip()
        h3.decompose()

    # 2. Extract source before ability parser (stores as sources array)
    sources = extract_sources_from_bs(div)

    # 3. Extract trailing h2 sections (e.g. "Spellstrike Specifics")
    trailing_sections = []
    for h2 in list(div.find_all("h2", class_="title")):
        sec_name = get_text(h2).strip()
        parts = []
        nodes_to_remove = []
        node = h2.next_sibling
        while node:
            if getattr(node, "name", None) == "h2":
                break
            parts.append(str(node))
            nodes_to_remove.append(node)
            node = node.next_sibling
        text = "".join(parts).strip()
        for n in nodes_to_remove:
            n.extract()
        h2.decompose()
        if sec_name or text:
            section = {"name": sec_name, "type": "section", "sections": []}
            if text:
                section["text"] = text
            trailing_sections.append(section)

    # 4. Split on <hr> — pre-hr has traits + bold fields, post-hr has
    #    result blocks + description. Bold fields need the hr boundary
    #    to avoid consuming description text.
    hr = div.find("hr")
    if hr:
        pre_hr_parts = []
        for sibling in list(hr.previous_siblings):
            pre_hr_parts.insert(0, str(sibling))
            sibling.extract()
        hr.decompose()
        pre_hr_html = "".join(pre_hr_parts).strip()
        # Extract traits and bold fields from pre-hr
        pre_ability = parse_ability_from_html(
            name,
            pre_hr_html,
            ability_type="called",
            link=link,
            addon_labels=_FEAT_BOLD_LABELS,
        )
        # Also run archetype extraction on pre-hr bold fields
        _attach_archetype_note(pre_ability)
    else:
        pre_ability = {}

    # 5. Extract result blocks, links, and text from post-hr content
    post_html = "".join(str(c) for c in div.children).strip()
    ability = parse_ability_from_html(
        name,
        post_html,
        ability_type="called",
        link=link,
        addon_labels=_FEAT_BOLD_LABELS,
        break_results_on_any_bold=True,
    )

    # 6. Merge pre-hr fields into ability (pre-hr takes precedence)
    for key in (
        "traits",
        "requirement",
        "prerequisite",
        "trigger",
        "frequency",
        "cost",
        "duration",
        "effect",
        "access",
        "special",
        "archetype",
    ):
        if key in pre_ability:
            ability[key] = pre_ability[key]
    # Merge links from pre-hr (field links) with post-hr (text links)
    if "links" in pre_ability:
        ability.setdefault("links", []).extend(pre_ability["links"])

    # 7. Attach caller-extracted fields
    if sources:
        ability["sources"] = sources
    ability["sections"] = trailing_sections

    return ability


_LINK_FIELDS = [
    "text",
    "prerequisite",
    "requirement",
    "trigger",
    "frequency",
    "cost",
    "effect",
    "access",
    "special",
    *DEGREE_FIELDS,
]


def feat_link_pass(struct):
    """Extract links from text fields and unwrap anchor tags."""

    def _handle_text_field(section, field, keep=True):
        if field not in section:
            return
        bs = BeautifulSoup(section[field], "html.parser")
        links = get_links(bs, unwrap=True)
        if len(links) > 0 and keep:
            linklist = section.setdefault("links", [])
            linklist.extend(links)
        for span in bs.find_all("span", {"class": "action"}):
            span.decompose()
        for span in bs.find_all("span", style=lambda s: s and "letter-spacing" in s):
            span.decompose()
        section[field] = str(bs).strip()

    def _process_section(section):
        keep_name_links = section.get("type") == "section"
        _handle_text_field(section, "name", keep_name_links)
        for field in _LINK_FIELDS:
            _handle_text_field(section, field)
        for arch in section.get("archetype", []):
            if isinstance(arch, dict) and "note" in arch:
                _handle_text_field(arch, "note")
        for s in section.get("sections", []):
            _process_section(s)
        for ability in section.get("abilities", []):
            _process_section(ability)

    for section in struct["sections"]:
        _process_section(section)

    feat = find_feat(struct)
    assert feat is not None, f"No feat section found in {struct.get('name', 'unknown')}"
    _process_section(feat)


def feat_cleanup_pass(struct):
    """Clean up and promote fields from feat to top level."""
    assert "feat" in struct, f"No feat object found in struct: {struct.get('name')}"
    feat = struct["feat"]

    _clean_feat_text(feat)
    _promote_feat_fields(struct, feat)
    _clean_html_fields(struct)


def _clean_feat_text(feat):
    """Drop the Nethys note from feat text; markdown_pass converts the rest."""
    if "text" not in feat:
        return
    soup = BeautifulSoup(feat["text"], "html.parser")
    # Remove Nethys notes
    first = list(soup.children)[0] if list(soup.children) else None
    if first and first.name == "i":
        text = get_text(first)
        if "Note from Nethys:" in text:
            first.clear()
        first.unwrap()
    cleaned = str(soup).strip()
    if cleaned:
        feat["text"] = cleaned
    else:
        del feat["text"]


def feat_license_pass(struct):
    license_pass(struct, _licensed_books(struct))
    license_consolidation_pass(struct)


def _licensed_books(struct):
    """The feat's books, then any other book a called action was printed in
    (Undead Master's Call Companion, from the Advanced Player's Guide)
    (PFSRD2-Parser-4cac)."""
    books = list(struct["sources"])
    for ability in struct["feat"].get("abilities", []):
        for source in ability.get("sources", []):
            if source["name"] not in [book["name"] for book in books]:
                books.append(source)
    return books


def _take_addendum_sources(feat, soup):
    """A Source label still in the text cites one more book for this feat, as
    Dragon Disciple's footnote credits The Mwangi Expanse for the starred
    dragons (PFSRD2-Parser-4cac). The book joins the sources and stays in the
    text as the footnote; the bold label goes. A label with no book after it
    fails: until PFSRD2-Parser-dxep takes "b" out of the markdown validset,
    nothing else stops it reaching the text."""
    for label in soup.find_all("b", string=lambda s: s and s.strip() == "Source"):
        book = next_content_sibling(label)
        assert has_name(book, "a"), f"Source label with no book in {feat['name']}: {label.parent}"
        feat["sources"].append(extract_source(book))
        label.decompose()


def _promote_feat_fields(struct, feat):
    """Move envelope fields from feat object to top-level struct."""
    struct["name"] = feat["name"]
    if "sources" in feat:
        struct["sources"] = feat["sources"]
        del feat["sources"]
    elif "sources" not in struct:
        struct["sources"] = []

    if "sections" in feat:
        del feat["sections"]


def _clean_html_fields(struct):
    """Rename 'html' keys to 'text' in sections recursively."""
    for section in struct.get("sections", []):
        if "html" in section:
            section["text"] = section["html"]
            del section["html"]
        if "sections" in section:
            _clean_html_fields(section)
