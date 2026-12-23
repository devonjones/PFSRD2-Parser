import copy
import json
import os
import re
import sys

from bs4 import BeautifulSoup, Tag

from pfsrd2.ability_enrichment import template_ability_enrichment_pass
from pfsrd2.change_enrichment import change_enrichment_pass
from pfsrd2.change_extraction import (
    collect_ability_nodes,
    parse_adjustments_table,
    parse_change,
)
from pfsrd2.enrichment.change_extractor import GRANTS_ABILITIES, choice_bounds, name_filter
from pfsrd2.enrichment.level_scaling import level_scaling_effects_pass
from pfsrd2.equivalents import equivalent_link_pass
from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.prose_changes import _prose_changes_for_line
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.enrichment import enrichment_read_only
from pfsrd2.sql.sources import set_edition_from_db_pass
from pfsrd2.uma_usage import family_uma_usage_pass
from universal.ability import ADDON_LABELS_WITH_RESULTS, parse_abilities_from_nodes
from universal.files import char_replace, makedirs
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.monster_ability import monster_ability_db_pass
from universal.spells import is_spell_name, parse_spell_block
from universal.universal import (
    aon_pass,
    entity_pass,
    extract_sources_from_bs,
    game_id_pass,
    handle_alternate_link,
    image_clearance_pass,
    link_pass,
    parse_universal,
    remove_empty_sections_pass,
    restructure_pass,
    source_pass,
)
from universal.utils import (
    clean_html_fields,
    get_text,
    normalize_dashes,
    parse_defense_line,
    plain_text,
    remove_empty_fields,
    strip_block_tags,
)


def parse_monster_family(filename, options):
    # A dryrun never writes the enrichment store
    with enrichment_read_only(options.dryrun):
        return _parse_monster_family(filename, options)


def _parse_monster_family(filename, options):
    basename = os.path.basename(filename)
    if not options.stdout:
        sys.stderr.write(f"{basename}\n")
    details = parse_universal(
        filename,
        max_title=4,
        cssclass="main",
        pre_filters=[_content_filter],
    )
    details = [d for d in details if not (isinstance(d, str) and not d.strip())]
    details = entity_pass(details)
    details = [d for d in details if not (isinstance(d, str) and not d.strip())]
    alternate_link = handle_alternate_link(details)
    image = _extract_image(details)
    struct = restructure_monster_family_pass(details)
    if alternate_link:
        struct["alternate_link"] = alternate_link
    if image:
        struct["image"] = image
    monster_family_struct_pass(struct)
    _strip_empty_text(struct)
    source_pass(struct, find_monster_family)
    _extract_creation_changes(struct)
    _extract_section_abilities(struct)
    _lift_stat_line_grants(struct)
    link_pass(struct)
    aon_pass(struct, basename)
    restructure_pass(struct, "monster_family", find_monster_family)
    _consolidate_creation_changes(struct)
    _extract_level_table_pass(struct)
    change_enrichment_pass(struct, "monster_family")
    _attach_grant_changes(struct)
    _level_changes_last(struct)
    remove_empty_sections_pass(struct)
    game_id_pass(struct)
    equivalent_link_pass(struct)
    monster_family_cleanup_pass(struct)
    set_edition_from_db_pass(struct)
    monster_ability_db_pass(struct)
    license_pass(struct)
    license_consolidation_pass(struct)
    strip_block_tags(struct)
    _markdown_pass(struct)
    template_ability_enrichment_pass(struct)
    family_uma_usage_pass(struct)
    level_scaling_effects_pass(struct["monster_family"])
    remove_empty_fields(struct)
    _strip_image_links(struct)
    image_clearance_pass(struct, "monster_family")
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "monster_family.schema.json")
    if not options.dryrun:
        output = options.output
        for source in struct["sources"]:
            name = char_replace(source["name"])
            jsondir = makedirs(output, "monster_families", name)
            write_monster_family(jsondir, struct, name)
    elif options.stdout:
        print(json.dumps(struct, indent=2, sort_keys=True))


def _unbold_lore_sidebars(main):
    """Turn <b> into <strong> inside "Additional Lore" sidebars.

    Those sidebars bold list labels (dragon groupings, tap lists, forests) that
    are lore, never abilities (PFSRD2-Parser-tgks, -t4nh). Ability extraction
    only reads <b>, so <strong> keeps the labels bold without making them
    abilities. A sidebar runs from its heading to the next heading. Every other
    <b> is left alone and still goes through ability extraction.
    """
    for img in main.find_all("img", alt="Sidebar - Additional Lore"):
        for sib in img.find_parent("h3").find_next_siblings():
            if sib.name in ("h1", "h2", "h3"):
                break
            for b in sib.find_all("b") + ([sib] if sib.name == "b" else []):
                b.name = "strong"


def _content_filter(soup):
    """Remove navigation elements and unwrap content spans.

    MonsterFamilies pages use the creature-style nav with multiple top-level
    <hr> tags and content wrapped in <span> elements.
    """
    main = soup.find(id="main")
    assert main, "No #main div found in HTML"
    # Strip nav before first top-level <hr>
    hr = main.find("hr", recursive=False)
    if hr:
        for sibling in list(hr.previous_siblings):
            sibling.extract()
        hr.extract()
    # Remove remaining top-level <hr> tags (nav dividers)
    for hr in main.find_all("hr", recursive=False):
        hr.extract()
    # Unwrap content spans containing h1
    for span in main.find_all("span", recursive=False):
        if span.find("h1"):
            span.unwrap()
            break
    # Remove empty spans
    for span in main.find_all("span", recursive=False):
        if not span.get_text(strip=True):
            span.decompose()
    # Remove empty anchors
    for a in main.find_all("a"):
        if not a.string and not a.contents:
            a.decompose()
    _unbold_lore_sidebars(main)
    # Decompose sidebar images in headings (icons).
    # Thumbnail artwork (<img class="thumbnail">) is inside an <a> wrapper;
    # decomposing the <img> leaves the <a href="Images\Monsters\X.png"> in the
    # tree, which _extract_image picks up later from the details text.
    for img in main.find_all("img"):
        img.decompose()
    # Keep action spans intact — the unified ability parser extracts them.
    # Unwrap siderbarlook divs (alternate link handled separately)
    for div in main.find_all("div", {"class": "siderbarlook"}):
        div.unwrap()
    # Split h3.title tags that contain body content (abilities, descriptions).
    # These are headings with inline content — the h3 wraps both the title AND
    # the body. Split: extract title as a clean h3, unwrap the rest so it becomes
    # sibling content. parse_universal's title_collapse_pass groups it correctly.
    for h3 in list(main.find_all("h3", {"class": "title"})):
        has_body_content = h3.find("br") or h3.find("ul") or h3.find("b")
        if not has_body_content:
            continue
        # Extract the title text — everything before the first body element
        title_parts = []
        for child in list(h3.children):
            if isinstance(child, Tag) and child.name in ("br", "b", "ul"):
                break
            title_parts.append(child.extract())
        title_text = "".join(str(p) for p in title_parts).strip()
        if title_text:
            new_h3 = BeautifulSoup(f'<h3 class="title">{title_text}</h3>', "html.parser").h3
            h3.insert_before(new_h3)
        h3.unwrap()
    # Remove the "Members" heading and its creature list.
    # <h3 class="framing">Members</h3> followed by creature links
    for h3 in main.find_all("h3", {"class": "framing"}):
        text = h3.get_text(strip=True)
        if text == "Members":
            node = h3.next_sibling
            while node:
                next_node = node.next_sibling
                if hasattr(node, "name") and node.name in ("h1", "h2", "h3"):
                    break
                node.extract()
                node = next_node
            h3.extract()


def restructure_monster_family_pass(details):
    sb = None
    rest = []
    for obj in details:
        if sb is None:
            sb = obj
        else:
            rest.append(obj)
    top = {"name": sb["name"], "type": "monster_family", "sections": [sb]}
    sb["type"] = "stat_block_section"
    sb["subtype"] = "monster_family"
    top["sections"].extend(rest)
    if len(sb["sections"]) > 0:
        top["sections"].extend(sb["sections"])
        sb["sections"] = []
    return top


def find_monster_family(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "monster_family":
            return section


def monster_family_struct_pass(struct):
    """Extract sources from section text fields, recursively."""

    def _extract_source(section):
        if "text" not in section:
            return None
        # Guard against empty text that would cause IndexError in source_pass
        text = section["text"].strip()
        if not text:
            return None
        bs = BeautifulSoup(text, "html.parser")
        sources = extract_sources_from_bs(bs)
        if not sources:
            return None
        section["text"] = str(bs).strip()
        return sources

    def _process_sections(sections, top_sources):
        for section in sections:
            sec_sources = _extract_source(section)
            if sec_sources:
                section["sources"] = sec_sources
                top_sources.extend(sec_sources)
            else:
                section["sources"] = []
            if section.get("sections"):
                _process_sections(section["sections"], top_sources)

    sources = []
    _process_sections(struct["sections"], sources)
    struct["sources"] = sources


def _extract_creation_changes(struct):
    """Extract structured changes from 'Creating X' sections.

    These sections contain <ul><li> lists of stat modifications, similar to
    monster templates. Extract them into changes arrays with change_category
    and effects.
    """
    all_sections = struct.get("sections", [])

    def _is_creation_section(name):
        n = name.lower()
        if "creating" in n or "building" in n:
            return True
        if "abilities" in n:
            return True
        if "spellcasters" in n:
            return True
        return "adjustments" in n

    def _process_section(section):
        name = section.get("name", "")
        if _is_creation_section(name) and "text" in section:
            _extract_changes_from_section(section, all_sections)
        for sub in section.get("sections", []):
            _process_section(sub)

    for section in all_sections:
        _process_section(section)


def _extract_changes_from_section(section, all_sections=None):
    """Extract changes from a creation section's text.

    <ul><li> lists are the primary form (each li is a change, destructively
    removed from the display text). Prose stat instructions — legacy families
    that predate the <ul> convention, or level changes buried in intro
    sentences — are additionally extracted in document order, but stay in
    the display text (sections remain the source of truth for reading).
    """

    text = section.get("text", "")
    bs = BeautifulSoup(text, "html.parser")
    changes = []
    # Walk top-level nodes in document order, splitting prose into lines on
    # <br>, so intro-prose changes land before the <ul> changes they precede.
    line_nodes = []

    def _flush_line():
        if not line_nodes:
            return
        line_html = "".join(str(n) for n in line_nodes)
        line_nodes.clear()
        changes.extend(_prose_changes_for_line(line_html))

    ul_found = False
    for node in list(bs.children):
        if isinstance(node, Tag) and node.name == "ul" and not ul_found:
            ul_found = True
            _flush_line()
            for li in node.find_all("li", recursive=False):
                if not get_text(li).strip():
                    continue
                changes.append(parse_change(li))
            node.decompose()
        elif isinstance(node, Tag) and node.name == "br":
            _flush_line()
        elif isinstance(node, Tag) and node.name == "ul":
            # A second <ul> stays in display text (main's behavior) rather
            # than being swallowed into a prose line's change text.
            _flush_line()
        else:
            line_nodes.append(node)
    _flush_line()

    section["text"] = str(bs).strip()
    if not changes:
        return
    section["changes"] = changes

    # Adjustments tables are handled by the enrichment pipeline


def _has_own_content(section):
    return section.get("abilities") or section.get("spells") or section.get("_grants")


def _has_content_anywhere(section):
    """Check if section or any subsection has abilities, spells or grants."""
    if _has_own_content(section):
        return True
    return any(_has_content_anywhere(s) for s in section.get("sections", []))


def _consolidate_creation_changes(struct):
    """Collect creation data into monster_family object.

    Pulls changes from creation sections into monster_family.changes, and
    collects ability sections (e.g., "Basic Vampire Abilities",
    "True Vampire Abilities") into monster_family.subtypes. Each subtype
    references abilities via JSONPath back to the sections tree rather
    than copying them — sections remain the source of truth for display.
    """
    mf = struct.get("monster_family")
    assert mf is not None, f"No monster_family in struct: {struct.get('name')}"
    all_changes = []
    subtypes = []

    def _collect_changes(sections):
        for section in sections:
            if "changes" in section:
                all_changes.extend(section["changes"])
                del section["changes"]
            _collect_changes(section.get("sections", []))

    _collect_changes(struct.get("sections", []))

    def _section_path_filter(name):
        """Build a JSONPath name filter for a section."""
        assert name, "Section name must not be empty for JSONPath filter"
        return name_filter(name)

    def _build_subtype(section, section_path):
        """Build a monster_family subtype that references section abilities.

        Instead of copying abilities into the subtype, the effects use
        JSONPath source references back to the sections tree. This keeps
        sections as the single source of truth for display while giving
        the template engine the structured change objects it needs.
        """
        subtype = {
            "name": section.get("name", ""),
            "type": "stat_block_section",
            "subtype": "monster_family",
        }
        if "_grants" in section:
            subtype["_grants"] = section.pop("_grants")
        # Text stays in sections (source of truth for display), not duplicated here.
        if section.get("abilities") or section.get("spells"):
            change = {
                "type": "stat_block_section",
                "subtype": "change",
                "text": section.get("name", ""),
                "change_category": "abilities",
            }
            if section.get("abilities"):
                change["effects"] = [
                    {
                        "target": "$.defense.automatic_abilities",
                        "operation": "add_items",
                        "source": f"{section_path}.abilities",
                    }
                ]
            if section.get("spells"):
                if "effects" not in change:
                    change["effects"] = []
                change["effects"].append(
                    {
                        "target": "$.offense.offensive_actions",
                        "operation": "add_items",
                        "source": f"{section_path}.spells",
                    }
                )
            if section.get("links"):
                change["links"] = section["links"]
            subtype["changes"] = [change]
        subtype["_granted"] = _grant_section_change(mf["name"], section, subtype, all_changes)
        # Recurse into subsections
        child_subtypes = []
        for sub in section.get("sections", []):
            if _has_content_anywhere(sub):
                sub_path = f"{section_path}.sections{_section_path_filter(sub.get('name', ''))}"
                child_subtypes.append(_build_subtype(sub, sub_path))
        if child_subtypes:
            subtype["subtypes"] = child_subtypes
        return subtype

    # Collect ability/spell sections into subtypes — sections stay in the tree
    for section in struct.get("sections", []):
        if _has_content_anywhere(section):
            sec_filter = _section_path_filter(section.get("name", ""))
            sec_path = f"$.sections{sec_filter}"
            if _has_own_content(section):
                subtypes.append(_build_subtype(section, sec_path))
            else:
                # Abilities are in subsections only
                for sub in section.get("sections", []):
                    if _has_content_anywhere(sub):
                        sub_path = f"{sec_path}.sections{_section_path_filter(sub.get('name', ''))}"
                        subtypes.append(_build_subtype(sub, sub_path))

    # Sections are NOT removed — they stay intact for display
    if all_changes:
        mf["changes"] = all_changes
    if subtypes:
        mf["subtypes"] = subtypes


# "Any creature under a nosferatu's thrall gains the following abilities" grants
# them to another creature, not to the one the family is applied to.
_OTHER_TARGET = re.compile(r"\bany creature\b[^.]*$", re.IGNORECASE)
_CHOICE = re.compile(r"\b(?:select|substitut\w*|one of these)\b", re.IGNORECASE)
_TIER = re.compile(r"\badditional\b[^.]*\babilities\b", re.IGNORECASE)
# "Though it's uncommon, some dragons can take humanoid forms. They gain the
# following ability:" is open to some members, not granted to all; ghost's "You
# might also need to adjust some abilities" is not
_OPTIONAL = re.compile(r"\bsome [\w-]+ can\b", re.IGNORECASE)


# Sections that grant outright without a grant sentence of their own. Each was
# read by a person: add one only with the reason.
_GRANTED_WITHOUT_A_GRANT_SENTENCE = {
    # The next section, Alternate Graveknight Abilities, says "the abilities
    # listed above are standard for a graveknight" (Monster Core)
    ("Graveknight", "Graveknight Abilities"),
    # "Each harrowkin ... has the following shared abilities" (Pathfinder #192)
    ("Harrowkin", "Harrowkin Abilities"),
}


def _grant_skip_reason(intro):
    """None if this ability section's intro grants its abilities outright."""
    grant = GRANTS_ABILITIES.search(intro)
    if grant:
        if _OTHER_TARGET.search(intro[: grant.start()]):
            return "other target"
        return "optional" if _OPTIONAL.search(intro[: grant.start()]) else None
    if choice_bounds(intro) is not None or _CHOICE.search(intro):
        return "choice list"
    if _TIER.search(intro):
        return "optional tier"
    return "no grant sentence"


def _grant_sentence(intro, name):
    """The intro's grant sentence, without the section name that heads it."""
    sentence = GRANTS_ABILITIES.search(intro)
    start = intro.rfind(". ", 0, sentence.start()) + 1
    if sentence.start() > len(name):
        # Bestiary's ghost prints its whole intro inside the section name
        start = max(start, len(name))
    end = intro.find(".", sentence.end())
    return intro[start : end + 1 if end >= 0 else None].strip()


def _grant_section_change(family, section, subtype, all_changes):
    """Add a section's abilities to a template family's changes if it grants them.

    The engine applies only the family's changes, never its subtypes, so a
    section saying "All ghosts gain the following abilities." granted nothing
    (521Studios-g8mx). Skipped "<X> Abilities" sections are logged, so a new
    wording shows up instead of silently granting nothing. A family with no
    changes of its own is not a template: its sections describe its members,
    and the engine never applies them.
    """
    if not all_changes or not ("changes" in subtype or "_grants" in subtype):
        return False
    # The intro is the prose before the first ability's bold name (not "<br>")
    lead = re.split(r"<b[\s>]", section["text"], maxsplit=1)[0]
    intro = f"{section['name']} {plain_text(lead)}"
    listed = (family, section["name"]) in _GRANTED_WITHOUT_A_GRANT_SENTENCE
    reason = None if listed else _grant_skip_reason(intro)
    if reason is not None:
        if "Abilities" in section["name"]:
            sys.stderr.write(f"{family}: not granted ({reason}): {section['name'][:60]}\n")
        return False
    if "changes" in subtype:
        (own,) = subtype["changes"]
        change = copy.deepcopy({k: v for k, v in own.items() if k != "links"})
        if not listed:
            change["text"] = _grant_sentence(intro, section["name"])
        all_changes.append(change)
    return True


def _markdown_pass(struct):
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=_valid_tags)


def _extract_level_table_pass(struct):
    """Copy the family's Starting Level table into monster_family.adjustments.

    Families like vampire and werecreature size HP, fast healing, resistance
    and weakness by the creature's starting level. The table stays in the
    section text for display; the structured copy is what change enrichment
    reads to emit level-conditional effects. It usually sits in the creation
    section, but strigoi keeps it in a section of its own, so search them all.
    """
    tables = []

    def _walk(sections):
        for section in sections:
            bs = BeautifulSoup(section.get("text", ""), "html.parser")
            for table in bs.find_all("table"):
                first = table.find(["td", "th"])
                if first and get_text(first).strip().lower().startswith("starting level"):
                    tables.append(parse_adjustments_table(str(table)))
            _walk(section.get("sections", []))

    _walk(struct.get("sections", []))
    if not tables:
        return
    assert len(tables) == 1, f"{struct['name']}: {len(tables)} starting-level tables"
    adjustments = tables[0]
    assert adjustments, f"{struct['name']}: starting-level table has no rows"
    # Legacy and remastered pages of one family share change records (same
    # name, same text), so '3–4' and '3-4' must agree or the shared record
    # would go stale on every parse.
    for adj in adjustments:
        for key, value in adj.items():
            if key not in ("type", "subtype"):
                adj[key] = normalize_dashes(value)
    struct["monster_family"]["adjustments"] = adjustments


def _level_changes_last(struct):
    """Apply 'Increase the creature's level' after the table-driven changes.

    Table rows key on the *starting* level, and the engine evaluates each
    conditional against the creature as patched so far. Family pages put
    the level change first, so left in place it would shift every row by
    the level increase. Only families with a level table are reordered.
    """
    mf = struct["monster_family"]
    if not mf.get("adjustments") or not mf.get("changes"):
        return
    changes = mf["changes"]
    level = [c for c in changes if c.get("change_category") == "level"]
    mf["changes"] = [c for c in changes if c.get("change_category") != "level"] + level


def _extract_image(details):
    """Extract thumbnail image from first detail's text.

    The content filter decomposes <img> tags but leaves the <a> wrapper
    with href pointing to the image file. Extract and remove it.

    Returns an image dict or None.
    """
    if not details:
        return None
    assert isinstance(details[0], dict), f"Expected dict, got {type(details[0])}"
    name_html = details[0].get("name", "")
    family_name = get_text(BeautifulSoup(name_html, "html.parser")).strip()
    text = details[0].get("text", "")
    bs = BeautifulSoup(text, "html.parser")
    for a in bs.find_all("a"):
        href = a.get("href", "")
        if "Images" in href and "Monsters" in href and href.endswith(".png"):
            image_file = href.replace("\\", "/").split("/")[-1]
            a.decompose()
            details[0]["text"] = str(bs).strip()
            return {
                "type": "image",
                "name": family_name,
                "game-obj": "MonsterFamilies",
                "image": image_file,
            }
    return None


def _strip_empty_text(struct):
    """Remove empty text fields that would cause IndexError in source_pass."""
    for section in struct.get("sections", []):
        if "text" in section and not section["text"].strip():
            del section["text"]
        _strip_empty_text(section)


def _strip_image_links(struct):
    """Remove image-only links that lack name/alt (from decomposed <img> in <a>)."""

    def _filter_links(obj):
        if isinstance(obj, dict):
            if "links" in obj:
                obj["links"] = [l for l in obj["links"] if "name" in l or "game-obj" in l]
                if not obj["links"]:
                    del obj["links"]
            for v in obj.values():
                _filter_links(v)
        elif isinstance(obj, list):
            for item in obj:
                _filter_links(item)

    _filter_links(struct)


def _valid_tags(struct, name, path, validset):
    """Allow additional tags in monster family creation sections.

    Some creation sections have embedded headings and malformed tags
    that can't be cleanly extracted without rewriting the HTML.
    """
    # h2/h3 from embedded headings in creation sections
    # t from malformed HTML in Lich family
    validset.update({"h2", "h3", "t"})
    # Sections with extracted abilities preserve the original HTML text
    # which includes action <span> tags (e.g., [one-action]). The <b> and
    # <br> tags are already in the default validset.
    if struct.get("abilities") or struct.get("spells"):
        validset.add("span")


def _name_sidebar_afflictions(abilities, section):
    """A sidebar affliction prints only its fields; its name is the section's (fbqx)."""
    for ability in abilities:
        if ability["name"] == "Saving Throw":
            assert ability["ability_type"] == "affliction", ability
            assert section.get("name"), f"unnamed section holds a headless affliction: {ability}"
            ability["name"] = section["name"]


def _extract_section_abilities(struct):
    """Extract inline abilities from section text fields.

    Monster family "Creating X" sections contain abilities as <b>Name</b>
    followed by description text, separated by <br>. This extracts them
    into structured ability objects on the section using the unified parser.
    """

    def _process(section):
        if "text" in section:
            text = section["text"]
            # Only process if there are <b> tags (potential abilities)
            if "<b>" in text or "<b " in text:
                # Parse a COPY — collect_ability_nodes mutates the tree via
                # extract(), but we want section text to stay intact for display.
                bs = BeautifulSoup(text, "html.parser")
                # Don't extract from text that's purely in tables
                if bs.find("b") and not (bs.find("table") and not bs.find("b", recursive=False)):
                    abilities, spells = _extract_abilities_from_bs(bs)
                    if abilities:
                        _name_sidebar_afflictions(abilities, section)
                        section.setdefault("abilities", []).extend(abilities)
                    if spells:
                        section.setdefault("spells", []).extend(spells)
        for sub in section.get("sections", []):
            _process(sub)

    for section in struct.get("sections", []):
        _process(section)


# A family's ability section prints what it grants as bold stat lines in the
# same format as abilities. These are changes to the creature's stat block, not
# abilities it gains (PFSRD2-Parser-s4r5).
_GRANT_CATEGORIES = {
    "Immunities": "immunities",
    "Resistances": "resistances",
    "Weaknesses": "weaknesses",
    "Weakness": "weaknesses",  # failed prophet
    "Saving Throws": "combat_stats",
    "Senses": "senses",
    "Speed": "speed",
}
_PROTECTIONS = {
    "Immunities": "immunity",
    "Resistances": "resistance",
    "Weaknesses": "weakness",
    "Weakness": "weakness",
}
# The printed list form, as in a creature's stat block: no sentences, no "plus
# one energy type" choice, no level scaling.
_PROSE = re.compile(r"\.|\bplus\b|\bincreas")
_ENTRY_NAME = re.compile(r"^[a-z][a-z' -]*$")


def _lift_stat_line_grants(struct):
    """Move stat-line grants out of section abilities, to become changes.

    Left in abilities, the section's add_items change would hand every member a
    fake automatic ability named "Immunities". They are held on the section and
    attached to its subtype after change enrichment, which must not see them.
    """

    def _process(section):
        abilities = section.get("abilities", [])
        grants = [a for a in abilities if a["name"] in _GRANT_CATEGORIES]
        if grants:
            section["_grants"] = [_grant_change(a) for a in grants]
            kept = [a for a in abilities if a["name"] not in _GRANT_CATEGORIES]
            if kept:
                section["abilities"] = kept
            else:
                del section["abilities"]
        for sub in section.get("sections", []):
            _process(sub)

    for section in struct.get("sections", []):
        _process(section)


def _grant_change(ability):
    """Build a change from one grant line.

    A list-form protection line becomes add_item effects carrying the same
    protection objects a creature's stat block has; anything else stays as the
    change's text alone.
    """
    label = ability["name"]
    text = ability["text"].strip()
    assert text, f"{label}: grant line with nothing after the label"
    category = _GRANT_CATEGORIES[label]
    change = {
        "type": "stat_block_section",
        "subtype": "change",
        "text": f"<b>{label}</b> {text}",
        "change_category": category,
    }
    if ability.get("links"):
        change["links"] = ability["links"]
    subtype = _PROTECTIONS.get(label)
    if subtype and not _PROSE.search(text):
        entries = parse_defense_line(text, subtype)
        for entry in entries:
            assert _ENTRY_NAME.match(entry["name"]), f"{label}: unexpected entry {entry}"
            assert ("value" in entry) == (subtype != "immunity"), f"{label}: {entry}"
        change["effects"] = [
            {"target": f"$.defense.hitpoints[*].{category}", "operation": "add_item", "item": e}
            for e in entries
        ]
    return change


def _attach_grant_changes(struct):
    """Append each subtype's held grant changes to its changes.

    A section the family grants outright also hands them to the family's own
    changes, the only ones the engine applies.
    """
    mf = struct["monster_family"]

    def _attach(subtypes):
        for subtype in subtypes:
            granted = subtype.pop("_granted")
            grants = subtype.pop("_grants", [])
            if grants:
                subtype.setdefault("changes", []).extend(grants)
            if granted:
                mf["changes"].extend(copy.deepcopy(grants))
            _attach(subtype.get("subtypes", []))

    _attach(struct["monster_family"].get("subtypes", []))
    leftover = json.dumps(struct)
    assert (
        "_grants" not in leftover and "_granted" not in leftover
    ), f"{struct['name']}: a grant line was not attached"


def _extract_abilities_from_bs(bs):
    """Extract abilities and spells from a BS object.

    Uses shared collect_ability_nodes to find and extract nodes, then
    splits into spell blocks and ability nodes.

    Returns: (abilities_list_or_None, spells_list_or_None)
    """
    all_nodes = collect_ability_nodes(bs)
    if not all_nodes:
        return None, None

    # Split into spell blocks and ability nodes
    spells, ability_nodes = _split_spell_nodes(all_nodes)

    abilities = (
        parse_abilities_from_nodes(ability_nodes, addon_labels=ADDON_LABELS_WITH_RESULTS)
        if ability_nodes
        else None
    )
    return abilities, spells if spells else None


def _split_spell_nodes(nodes):
    """Split nodes into spell blocks and remaining ability nodes.

    Walks through nodes looking for <b> tags whose text matches
    is_spell_name(). When found, collects that <b> and all following
    nodes (spell levels like <b>3rd</b>, <b>Cantrips</b>) until a <br>
    before a non-spell <b> or end of nodes. The collected nodes become
    the HTML text for parse_spell_block.
    """
    spells = []
    ability_nodes = []
    i = 0

    while i < len(nodes):
        node = nodes[i]

        # Check if this node is a <b> with a spell name
        if isinstance(node, Tag) and node.name == "b":
            name = get_text(node).strip()
            if is_spell_name(name):
                # Collect this spell block — name <b> + all following text/levels
                spell_html_parts = []
                i += 1  # skip the name <b>
                while i < len(nodes):
                    n = nodes[i]
                    # Stop at <br> if next significant node is a non-spell <b>
                    if isinstance(n, Tag) and n.name == "br":
                        # Peek ahead for next <b>
                        next_b = _find_next_b(nodes, i + 1)
                        if next_b is None or not _is_spell_level(get_text(next_b).strip()):
                            break
                    spell_html_parts.append(str(n))
                    i += 1

                # Parse the spell block — but only if it has spell level
                # indicators (<b>1st</b>, <b>Cantrips</b>, etc.). Narrative
                # spell descriptions without levels stay as abilities.
                spell_text = "".join(spell_html_parts).strip()
                has_levels = any(
                    f"<b>{lvl}</b>" in spell_text or f"<b>\n{lvl}</b>" in spell_text
                    for lvl in [
                        "1st",
                        "2nd",
                        "3rd",
                        "4th",
                        "5th",
                        "6th",
                        "7th",
                        "8th",
                        "9th",
                        "10th",
                        "Cantrips",
                        "Constant",
                        "Rituals",
                    ]
                ) or re.search(r"<b>\s*Cantrips\s*\(", spell_text)
                if spell_text and has_levels:
                    spell = parse_spell_block(name, spell_text)
                    spells.append(spell)
                else:
                    # No spell levels — keep as ability
                    ability_nodes.append(node)
                    for part_html in spell_html_parts:
                        bs_part = BeautifulSoup(part_html, "html.parser")
                        for child in bs_part.children:
                            ability_nodes.append(child)
                continue

        ability_nodes.append(node)
        i += 1

    return spells, ability_nodes


def _find_next_b(nodes, start):
    """Find the next <b> tag in nodes starting from index start."""
    for i in range(start, len(nodes)):
        n = nodes[i]
        if isinstance(n, Tag) and n.name == "b":
            return n
        if isinstance(n, Tag) and n.name == "a" and n.find("b"):
            return n.find("b")
    return None


_SPELL_LEVEL_NAMES = {
    "1st",
    "2nd",
    "3rd",
    "4th",
    "5th",
    "6th",
    "7th",
    "8th",
    "9th",
    "10th",
    "Constant",
}


def _is_spell_level(text):
    """Check if text looks like a spell level name."""
    if text in _SPELL_LEVEL_NAMES:
        return True
    return bool(text.startswith("Cantrips") or text == "Rituals")


def monster_family_cleanup_pass(struct):
    """Promote fields from monster_family object to top level."""
    mf = struct.get("monster_family")
    assert mf is not None, f"No monster_family object found in struct: {struct.get('name')}"
    struct["name"] = mf["name"]
    struct["sources"] = mf["sources"]
    del mf["sources"]
    if "text" in mf:
        struct["text"] = mf["text"]
        del mf["text"]
    if "links" in mf:
        struct["links"] = mf["links"]
        del mf["links"]
    clean_html_fields(struct)


def write_monster_family(jsondir, struct, source):
    print("{} ({}): {}".format(struct["game-obj"], source, struct["name"]))
    filename = create_monster_family_filename(jsondir, struct)
    fp = open(filename, "w")
    json.dump(struct, fp, indent=2, sort_keys=True)
    fp.close()


def create_monster_family_filename(jsondir, struct):
    title = jsondir + "/" + char_replace(struct["name"]) + ".json"
    return os.path.abspath(title)
