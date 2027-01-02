import copy
import itertools
import json
import os
import re
import sys
from typing import NamedTuple

from bs4 import BeautifulSoup, Tag

from pfsrd2 import ability_enrichment
from pfsrd2.ability_dcs import ability_dcs_pass
from pfsrd2.ability_enrichment import template_ability_enrichment_pass
from pfsrd2.ability_placement import CATEGORY_TARGETS, ability_target
from pfsrd2.affliction import affliction_struct
from pfsrd2.ancestry import ATTRIBUTES
from pfsrd2.change_enrichment import change_enrichment_pass
from pfsrd2.change_extraction import (
    extract_abilities_from_bs,
    name_sidebar_afflictions,
    parse_adjustments_table,
    parse_change,
)
from pfsrd2.enrichment.change_extractor import (
    GRANTS_ABILITIES,
    applies_table_hp,
    choice_bounds,
    hp_effects_from_adjustments,
    name_filter,
    tradition_trait_effects,
    trait_add_effects,
)
from pfsrd2.enrichment.level_scaling import (
    MAX_LEVEL,
    MIN_LEVEL,
    level_conditional,
    level_scaling_effects_pass,
)
from pfsrd2.equivalents import equivalent_link_pass
from pfsrd2.family_effects import (
    add_ability,
    add_item,
    add_protection,
    add_spells,
    adjust,
    build_select,
    removes,
    replace,
    same_count_pass,
    select_change,
)
from pfsrd2.family_forms import family_forms_pass
from pfsrd2.family_mutant import every_mutant_pass
from pfsrd2.family_picks import NAMES_WITH_COLONS, family_picks_pass
from pfsrd2.family_undead import (
    ghost_fly_speed_pass,
    ghostly_hand_pass,
    hard_to_burn_pass,
    limited_use_damage_pass,
    marked_immunities_pass,
)
from pfsrd2.family_variants import family_variants_pass
from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.life_traits import life_traits
from pfsrd2.nymphs import ward_removals
from pfsrd2.printed_strikes import take_strikes
from pfsrd2.prose_changes import _prose_changes_for_line
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.enrichment import enrichment_read_only
from pfsrd2.sql.sources import errata_from_book_pass, set_edition_from_db_pass
from pfsrd2.uma_usage import family_uma_usage_pass
from universal.ability import label_in_text_pass
from universal.files import char_replace, makedirs, sibling_page
from universal.link_edition import link_edition_pass
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.monster_ability import monster_ability_db_pass
from universal.spells import (
    check_lists_left_text,
    page_links,
    spell_aonid,
    split_owned_lists,
    take_spell_blocks,
)
from universal.universal import (
    aon_pass,
    build_object,
    entity_pass,
    extract_sources_from_bs,
    filter_name,
    game_id_pass,
    handle_alternate_link,
    href_filter,
    image_clearance_pass,
    link_pass,
    parse_universal,
    remove_empty_sections_pass,
    restructure_pass,
    source_pass,
    walk,
    walk_sections,
)
from universal.utils import (
    clean_html_fields,
    drop_spoiler_warnings,
    get_text,
    has_name,
    is_unfilled_template_tag,
    normalize_dashes,
    parse_defense_line,
    plain_text,
    remove_empty_fields,
    strip_block_tags,
    trim_breaks,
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
    aon_pass(struct, basename)
    _extract_section_abilities(struct)
    _drop_pick_colons(struct)
    _lift_stat_line_grants(struct)
    link_pass(struct)
    restructure_pass(struct, "monster_family", find_monster_family)
    _check_listed_sections(struct)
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
    _inline_grants_pass(struct)
    _borne_curse_pass(struct, filename)
    _section_picks_pass(struct)
    _dragon_options_pass(
        struct, _spellcaster_sidebar(struct, filename), _magma_148_sidebar(struct, filename)
    )
    _life_traits_pass(struct["monster_family"])
    _nymph_queen_pass(struct)
    _uncited_hp_column_pass(struct["monster_family"])
    _animal_senses_pass(struct["monster_family"])
    _tradition_trait_pass(struct)
    level_scaling_effects_pass(struct["monster_family"])
    ability_dcs_pass(struct, "monster_family")
    family_forms_pass(struct)
    limited_use_damage_pass(struct)
    ghostly_hand_pass(struct)
    ghost_fly_speed_pass(struct)
    hard_to_burn_pass(struct)
    marked_immunities_pass(struct)
    every_mutant_pass(struct)
    family_picks_pass(struct)
    family_variants_pass(struct)
    same_count_pass(struct)
    remove_empty_fields(struct)
    label_in_text_pass(struct, basename)
    _strip_image_links(struct)
    image_clearance_pass(struct, "monster_family")
    errata_from_book_pass(struct)
    # Last, so links in everything embedded above follow the record's edition too.
    link_edition_pass(struct)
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
    # Such a tag never closes, so it takes in the rest of the page
    broken = main.find(is_unfilled_template_tag)
    assert not broken, f"Unfilled AoN template tag <{broken.name}>: fix the HTML"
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
    # Before _unbold_lore_sidebars (turns <b> into <strong>) and img removal (needed by the heading check).
    drop_spoiler_warnings(main)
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
            _extract_changes_from_section(section)
        for sub in section.get("sections", []):
            _process_section(sub)

    for section in all_sections:
        _process_section(section)


def _owning_ability(line_nodes):
    """The ability a list after these nodes belongs to, or None.

    line_nodes is what the list's own line (since the last <br>) holds before
    it. If that starts an ability, the list is part of the ability's text.
    """
    for node in line_nodes:
        if has_name(node, "b"):
            return get_text(node).strip()
    return None


def _lists_spells(ul):
    """Whether it has only ranks and spells: "10th *wish*", but not "1st-level spells"."""
    ul = copy.copy(ul)
    for spell in ul.find_all("i"):
        spell.decompose()
    return bool(re.fullmatch(r"(\s*\d+(st|nd|rd|th)[\s,]*)+", get_text(ul)))


def _extract_changes_from_section(section):
    """Extract changes from a creation section's text.

    <ul><li> lists are the primary form (each li is a change, destructively
    removed from the display text). Prose stat instructions — legacy families
    that predate the <ul> convention, or level changes buried in intro
    sentences — are additionally extracted in document order, but stay in
    the display text (sections remain the source of truth for reading).
    A list that belongs to an ability stays in the ability's text, and a list of
    spells by rank in the section's.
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
        is_ul = has_name(node, "ul")
        owner = _owning_ability(line_nodes) if is_ul else None
        if is_ul and (owner or not ul_found):
            # A lost or added <br> would move the list from one to the other
            name = section.get("name", "")
            assert bool(owner) == ("Abilities" in name), f"{name!r}: a list belongs to {owner!r}"
        if owner:
            continue
        elif is_ul and not ul_found and not _lists_spells(node):
            ul_found = True
            _flush_line()
            items = node.find_all("li", recursive=False)
            changes.extend(parse_change(li) for li in items if get_text(li).strip())
            node.decompose()
        elif isinstance(node, Tag) and node.name == "br":
            _flush_line()
        elif is_ul:
            # A second <ul>, or one of spells, stays in display text rather than
            # being swallowed into a prose line's change text.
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
    A section in _SECTION_PICKS gets its change later, from
    _section_picks_pass, which does copy them.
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
    is_template = bool(all_changes)  # before any grant joins them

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
        _section_picks_pass handles the sections in _SECTION_PICKS.
        """
        subtype = {
            "name": section.get("name", ""),
            "type": "stat_block_section",
            "subtype": "monster_family",
        }
        if "_grants" in section:
            subtype["_grants"] = section.pop("_grants")
        # Text stays in sections (source of truth for display), not duplicated here.
        picked = (mf["name"], section["name"]) in _SECTION_PICKS
        assert not (picked and section.get("spells")), f"{section['name']}: a pick has no spells"
        if (section.get("abilities") and not picked) or section.get("spells"):
            change = {
                "type": "stat_block_section",
                "subtype": "change",
                "text": section.get("name", ""),
                "change_category": "abilities",
            }
            if section.get("abilities") and not picked:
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
        # A pick is only of the abilities: every member has the stat lines. A variant's
        # would be its own, so those must not reach every member.
        of_all = section["name"] == f"{mf['name']} Abilities"
        assert of_all or not (picked and "_grants" in subtype), f"{section['name']}: stat lines"
        subtype["_granted"] = picked or _grant_section_change(
            mf["name"], section, subtype, all_changes, is_template
        )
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

# Sections whose abilities are a pick. Each was read by a person: the fewest and
# most to take, the printed sentence that says so, and the abilities it offers.
_SECTION_PICKS = {
    ("Blackfrost Dead", "Blackfrost Dead Abilities"): (
        (1, 1),
        "Most blackfrost dead have one other ability from this list as well.",
        ("Blackfrost Breath", "Ice Climb", "Mindburning Gaze", "Shattering Death"),
    ),
    ("Swarm Strider", "Swarm Strider Abilities"): (
        (0, 8),
        "Swarm striders typically have the following abilities.",
        (
            "Darkvision",
            "Tremorsense",
            "All-around Vision",
            "Clinging Remnants",
            "Discorporate",
            "Draw Bugs",
            "Squirming Embrace",
            "Swarm Shape",
        ),
    ),
    ("Swarm Strider", "Swarms of Different Forms"): (
        (0, 1),
        "The following are several possible variants.",
        ("Bookworm", "Cicada", "Lamprey", "Leech", "Wasp"),
    ),
}

# "All blackfrost dead bear the curse of blackfrost (page 236)": the curse is on
# another page. Family aonid -> aonid of the curse in the same book; AoN links
# both families to the older book's curse.
_BLACKFROST_CURSES = {333: 51, 664: 96}
_BEARS_BLACKFROST = (
    "All blackfrost dead bear the curse of blackfrost and have some way to inflict it, "
    "usually using one of their existing Strikes."
)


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


def _check_listed_sections(struct):
    """A renamed or emptied section would silently grant nothing."""
    name = struct["monster_family"]["name"]
    listed = {section for family, section in _GRANTED_WITHOUT_A_GRANT_SENTENCE if family == name}
    sections = walk_sections(struct.get("sections", []))
    missing = listed - {s.get("name") for s in sections if s.get("abilities")}
    assert not missing, f"{name}: no abilities in a section named {sorted(missing)}"


def _grant_section_change(family, section, subtype, all_changes, is_template):
    """Add a section's abilities to a template family's changes if it grants them.

    The engine applies only the family's changes, never its subtypes, so a
    section saying "All ghosts gain the following abilities." granted nothing
    (521Studios-g8mx). Skipped "<X> Abilities" sections are logged, so a new
    wording shows up instead of silently granting nothing. A family with no
    changes of its own is not a template: its sections describe its members,
    and the engine never applies them, unless a person listed the section.
    """
    listed = (family, section["name"]) in _GRANTED_WITHOUT_A_GRANT_SENTENCE
    if not (is_template or listed) or not ("changes" in subtype or "_grants" in subtype):
        return False
    # The intro is the prose before the first ability's bold name (not "<br>")
    lead = re.split(r"<b[\s>]", section.get("text", ""), maxsplit=1)[0]
    intro = f"{section['name']} {plain_text(lead)}"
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


# Granted abilities that have no ability_category, and stay in automatic_abilities:
# spell lists printed as prose (PFSRD2-Parser-8ayg).
_GRANTED_WITHOUT_A_CATEGORY = {
    ("Divine Warden", "Divine Domain Spells"),
    ("Divine Warden", "Divine Innate Spells"),
    ("Vampire, Nosferatu", "Divine Innate Spells"),
    ("Woodblessed", "Primal Innate Spells"),
}


def _inline_grants_pass(struct):
    """Give each ability a section grants its own effect, in its own list.

    The engine puts everything a $.sections source names into the effect's one
    target, so a granted Darkvision became an automatic ability. Each effect
    carries its ability, like a pick's option (see _section_picks_pass).
    Subtypes keep the source: the engine never applies them.
    """
    mf = struct["monster_family"]
    for change in mf.get("changes", []):
        if "effects" in change:
            change["effects"] = [
                inline
                for effect in change["effects"]
                for inline in _inline_grants(mf["name"], struct["sections"], effect)
            ]


def _inline_grants(family, sections, effect):
    source = effect.get("source", "")
    if not source.startswith("$.sections"):
        return [effect]
    assert effect["operation"] == "add_items", f"{family}: {effect['operation']} from {source}"
    (section,) = [
        s
        for s in walk_sections(sections)
        if source.endswith(f"{name_filter(s.get('name', ''))}.abilities")
    ]
    names = [a["name"] for a in section["abilities"]]
    assert len(set(names)) == len(names), f"{family}: one name twice in {section['name']}: {names}"
    return [add_ability(a, _grant_target(family, a)) for a in section["abilities"]]


def _grant_target(family, ability):
    category = ability.get("ability_category")
    if category:
        return CATEGORY_TARGETS[category]
    if (family, ability["name"]) not in _GRANTED_WITHOUT_A_CATEGORY:
        problem = f"{family}: granted ability {ability['name']!r} has no category"
        # Under --no-enrich nothing may be classified yet (a rebuild's first pass)
        assert not ability_enrichment._inline_enrich, f"{problem}: classify it, then reparse"
        sys.stderr.write(f"{problem}\n")
    return CATEGORY_TARGETS["automatic"]


def _drop_pick_colons(struct):
    """Print's "Bookworm:" is the ability Bookworm. PFSRD2-Parser-h6gm has the other families."""
    picks = {name for _, name in _SECTION_PICKS} | NAMES_WITH_COLONS
    for section in walk_sections(struct.get("sections", [])):
        if section.get("name") in picks:
            for ability in section.get("abilities", []):
                ability["name"] = filter_name(ability["name"])
                if "text" in ability:
                    ability["text"] = ability["text"].removeprefix(":").lstrip()


def _borne_curse_pass(struct, filename):
    """Grant the curse that every member bears, as the curse's own page prints it."""
    mf = struct["monster_family"]
    aonid = _BLACKFROST_CURSES.get(struct["aonid"])
    assert (mf["name"] == "Blackfrost Dead") == (
        aonid is not None
    ), f"_BLACKFROST_CURSES does not expect {mf['name']} to be family {struct['aonid']}"
    if aonid is None:
        return
    (section,) = [
        s for s in walk_sections(struct["sections"]) if _BEARS_BLACKFROST in s.get("text", "")
    ]
    (subtype,) = [
        s for s in walk_sections(mf["subtypes"], "subtypes") if s["name"] == section["name"]
    ]
    page = affliction_struct(sibling_page(filename, "Curses", aonid), "curse")
    assert not page.get("sections"), f"Curses {aonid} has text outside its stat block"
    curse = page["affliction"]
    assert curse["name"] == "Blackfrost", f"Curses {aonid} is {curse['name']!r}, not 'Blackfrost'"
    change = {
        "type": "stat_block_section",
        "subtype": "change",
        "text": _BEARS_BLACKFROST,
        "change_category": "abilities",
        "effects": [add_ability(_curse_ability(curse), CATEGORY_TARGETS["offensive"])],
    }
    subtype.setdefault("changes", []).append(change)
    mf["changes"].append(copy.deepcopy(change))


def _curse_ability(curse):
    """A curse page's affliction as the ability a stat block prints."""
    # An ability has no level, and the family's own source covers the curse
    dropped = {"type", "subtype", "affliction_type", "level", "sources"}
    used = {"name", "description", "saving_throw", "stages", "traits", "links"}
    assert set(curse) == dropped | used, f"{curse['name']}: {set(curse) ^ (dropped | used)}"
    keys = {
        "ability_type": "affliction",
        "ability_category": "offensive",
        "text": curse["description"],
        "saving_throw": [curse["saving_throw"]],
        "stages": [
            build_object(
                "stat_block_section",
                "affliction_stage",
                stage["name"],
                {"text": f"{stage['effect']} ({stage['duration']})"},
            )
            for stage in curse["stages"]
        ],
        "traits": curse["traits"],
        "links": curse["links"] + [x for s in curse["stages"] for x in s.get("links", [])],
    }
    return build_object("stat_block_section", "ability", curse["name"], keys)


def _section_picks_pass(struct):
    """Give each section in _SECTION_PICKS a select over its abilities.

    The engine reads a name filter in a $.sections source as a section's name,
    so each option carries its ability inline. ability_dcs_pass
    runs later and gives a save to the copy and to the section's ability alike.
    """
    mf = struct["monster_family"]
    sections = {s["name"]: s for s in walk_sections(struct.get("sections", [])) if "name" in s}
    subtypes = {s["name"]: s for s in walk_sections(mf.get("subtypes", []), "subtypes")}
    for (family, name), (bounds, sentence, offered) in _SECTION_PICKS.items():
        assert (family == mf["name"]) == (
            name in sections
        ), f"{mf['name']}: _SECTION_PICKS expects {name!r} in {family}, and only there"
        if family != mf["name"]:
            continue
        section = sections[name]
        assert sentence in section["text"], f"{family}: {name} no longer says {sentence!r}"
        found = tuple(a["name"] for a in section["abilities"])
        assert found == offered, f"{family}: {name} offers {found}, not {offered}"
        assert 0 <= bounds[0] <= bounds[1] <= len(offered), f"{family}: {name} takes {bounds}"
        change = _pick_change(bounds, sentence, section["abilities"])
        subtypes[name].setdefault("changes", []).append(change)
        mf.setdefault("changes", []).append(copy.deepcopy(change))


def _pick_change(bounds, sentence, abilities):
    options = [
        {
            "name": ability["name"],
            "effects": [add_ability(ability, ability_target(ability))],
        }
        for ability in abilities
    ]
    return select_change(
        sentence, options, sentence, target=CATEGORY_TARGETS["automatic"], bounds=bounds
    )


_SPELLCASTER = re.compile(
    r"To make a dragon spellcaster, remove the dragon's (Draconic Frenzy) and (Draconic Momentum) "
    r"abilities, and give them the spells outlined in their sidebar\. You can swap out any number "
    r"of these with other spells, provided you keep the same number of spells for each rank\."
)
_LEGACY_SPELLCASTER = re.compile(
    r"To make an? (?:chromatic|metallic|primal|imperial) dragon spellcaster, remove the "
    r"dragon['’]s (\w+ Frenzy) and (Draconic Momentum) abilities,? and give (?:it|them) the spells "
    r"outlined in (?:its|their) sidebar\. You can swap (?:out )?any number of these (?:with other "
    r"(?:arcane|primal) spells|spells with others from the same tradition), provided you keep the "
    r"same number of spells for each level\."
)
_SPELLCASTER_ATTRIBUTES = re.compile(
    r"You might also want to increase the dragon['’]s ([\w, ]+) modifier "
    r"by (\d) or (\d) to reflect (?:its|their) mastery of magic\."
)
_AGES = ("Young {} Dragon", "Adult {} Dragon", "Ancient {} Dragon", "{} Archdragon")
_SHAPE_CHANGERS = "Though it's uncommon, some dragons can take humanoid forms."
# Page aonid -> the section with the rule for spellcasters. These print spell lists for three
# ages, with none for the archdragon.
_LEGACY_DRAGONS = {
    **dict.fromkeys(range(165, 170), "Chromatic Dragon Spellcasters"),
    **dict.fromkeys(range(170, 175), "Metallic Dragon Spellcasters"),
    **dict.fromkeys(range(175, 180), "Primal Dragon Spellcasters"),
    **dict.fromkeys(range(227, 232), "Imperial Dragon Spellcasters"),
}
# Page aonid -> the Young dragon's page. The Adult's and the Ancient's come right after it.
_SIDEBAR_PAGES = {165 + i: 127 + 3 * i for i in range(10)}
# Pathfinder #148 prints other lists for its magma dragons. They are on its Young dragon's page.
_MAGMA = 178
_MAGMA_148_PAGE = 469
_MAGMA_148 = (
    "To make a magma dragon spellcaster, remove the dragon’s Draconic Frenzy and draconic momentum "
    "abilities and give it the following spells. You can swap out any number of these with other "
    "primal spells, provided you keep the same number of spells for each level. You might also "
    "want to increase the dragon’s Wisdom or Charisma modifier by 1 or 2 to reflect its mastery "
    "of magic."
)
_BESTIARY_SHAPE_CHANGERS = (
    "Some dragons can take humanoid form, allowing them to infiltrate settlements or influence "
    "others without revealing their true nature."
)
# The section with the rule for spellcasters -> what the page says of Change Shape, if it prints it
_LEGACY_SHAPE_CHANGERS = {
    "Chromatic Dragon Spellcasters": _BESTIARY_SHAPE_CHANGERS,
    "Metallic Dragon Spellcasters": _BESTIARY_SHAPE_CHANGERS,
    "Primal Dragon Spellcasters": None,
    "Imperial Dragon Spellcasters": (
        "The vast majority of them have the following ability, with the tradition trait matching "
        "the dragon's innate spells"
    ),
}
_LEGACY_TRADITIONS = {"Arcane": 11, "Divine": 48, "Occult": 120, "Primal": 134}


def _spellcaster_sidebar(struct, filename):
    """The sidebar with a Bestiary dragon's spell lists, printed with the creatures.

    The Young and Adult dragons' pages have the start of it, and the Ancient's has it all.
    """
    young = _SIDEBAR_PAGES.get(struct["aonid"])
    if young is None:
        return []
    kind = struct["monster_family"]["name"].removeprefix("Dragon, ")
    printed = f"{kind} dragon spellcasters tend to cast the following spells."
    if kind in _SPELLCASTER_NOTES:
        printed += f" {_SPELLCASTER_NOTES[kind]}"
    pages = [sibling_page(filename, "Monsters", young + i) for i in range(3)]
    sidebars = [_read_spellcaster_sidebar(page, kind, printed) for page in pages]
    whole = sidebars[-1]
    for i, (page, sidebar) in enumerate(zip(pages, sidebars, strict=True), 1):
        start = {**whole, "sections": whole["sections"][:i]}
        assert sidebar == start, f"{page}: not the start of the sidebar on {pages[-1]}"
    return [whole]


def _magma_148_sidebar(struct, filename):
    """The sidebar with Pathfinder #148's spell lists, or None for any other dragon.

    It gives the older two lists' cantrips a rank and no names. We read that as the Young's
    cantrips at that rank (ruling on PFSRD2-Parser-b0af).
    """
    if struct["aonid"] != _MAGMA:
        return None
    page = sibling_page(filename, "Monsters", _MAGMA_148_PAGE)
    sidebar = _read_spellcaster_sidebar(page, "Magma", _MAGMA_148)
    young, *older = [
        rank
        for age in sidebar["sections"]
        for rank in age["spells"][0]["spell_list"]
        if rank.get("cantrips")
    ]
    assert len(older) == 2, f"{page}: cantrips for {1 + len(older)} ages"
    for rank in older:
        assert not rank["spells"], f"{page}: an older age now names its cantrips: {rank}"
        rank["spells"] = young["spells"]
    return sidebar


def _read_spellcaster_sidebar(filename, kind, printed):
    """The sidebar in the creature's own part. A copy of the family page follows that part."""
    with open(filename) as fp:
        page = BeautifulSoup(fp.read().replace("\n", ""), "html.parser")
    href_filter(page)
    name = f"{kind} Dragon Spellcasters"
    headings = []
    for heading in page.find_all(["h2", "h3"]):
        text = get_text(heading).strip()
        if heading.name == "h2" and text.startswith("All Monsters in"):
            break
        if text == name:
            headings.append(heading)
    assert len(headings) == 1, f"{filename}: {len(headings)} sidebars named {name}"
    bs = BeautifulSoup("", "html.parser")
    for node in list(headings[0].next_siblings):
        if node.name in ("h1", "h2", "h3"):
            break
        bs.append(node)
    ages = []
    for age, soup in split_owned_lists(bs):
        ages.append({"name": age, "spells": take_spell_blocks(soup)})
        assert not plain_text(str(soup)), f"{filename}: {age} also says {soup}"
    text = plain_text(str(bs))
    assert text == printed, f"{filename}: the sidebar says {text!r}"
    return {"name": name, "text": text, "sections": ages}


def _dragon_options_pass(struct, sidebar=(), magma_148=None):
    """Offer what a dragon page prints as options: swaps, spellcasters, Change Shape.

    Two options that give up the same ability can't both be taken, so they share a select.
    A sidebar from another page is read like the page's own, and not added to it. Another
    book's lists come after the page's, so that no saved pick moves.
    """
    aonid = struct["aonid"]
    if not (aonid in _SWAPS or aonid in _NO_SWAP_DRAGONS or aonid in _LEGACY_DRAGONS):
        return
    struct = {**struct, "sections": [*struct["sections"], *sidebar]}
    sections = {s["name"]: s for s in walk_sections(struct["sections"]) if "name" in s}
    mf = struct["monster_family"]
    rules = plain_text(sections[_LEGACY_DRAGONS.get(aonid, "Draconic Spellcasters")]["text"])
    casters = None
    lists = [s["name"] for s in walk_sections(struct["sections"]) if "spells" in s]
    if aonid in _NO_SPELL_LISTS:
        assert not lists, f"{mf['name']} now prints spell lists: {lists}"
    else:
        casters = _spellcasters(rules, struct)
        _add_magma_148_options(casters, magma_148)
    shapes = _shape_change(struct, sections)
    given_up = casters["gives_up"] if casters else ()
    changes, groups = [], {}
    for swap in _printed_swaps(struct, sections):
        if swap["any_one"]:
            changes.append(_any_one_change(swap))
        elif not swap["gives_up"]:
            _add_own_shape(shapes, swap, mf["name"])
        else:
            key = given_up if set(swap["gives_up"]) & set(given_up) else swap["gives_up"]
            groups.setdefault(key, []).append(swap)
    for key, swaps in groups.items():
        changes.append(_swap_change(swaps, casters if key == given_up else None, aonid))
    if casters and given_up not in groups:
        text = f"{casters['rule']}\n\n{casters['intro']}"
        changes.append(select_change(text, casters["options"], casters["description"]))
    if shapes:
        changes.append(shapes)
    if casters:
        changes.append(_spellcaster_attributes_change(rules))
    mf.setdefault("changes", []).extend(changes)


def _add_magma_148_options(casters, sidebar):
    if sidebar is None:
        return
    for name in casters["gives_up"]:
        assert name.lower() in sidebar["text"].lower(), f"Pathfinder #148 doesn't remove {name}"
    lists = {"aonid": _MAGMA, "sections": [sidebar]}
    for option in _spellcaster_options(lists, "Magma", casters["gives_up"], sidebar):
        option["name"] += " (Pathfinder #148)"
        casters["options"].append(option)


def _shape_change(struct, sections):
    name, shape = struct["monster_family"]["name"], sections.get("Shape-Changing Dragons")
    rule = _LEGACY_DRAGONS.get(struct["aonid"])
    printed = _LEGACY_SHAPE_CHANGERS[rule] if rule else _SHAPE_CHANGERS
    if printed is None:
        assert not shape, f"{name} now prints Change Shape"
        return None
    assert shape, f"{name} no longer prints Shape-Changing Dragons"
    assert printed in plain_text(shape["text"]), f"{name}: {shape['text'][:90]!r}"
    abilities = shape["abilities"]
    if rule == "Imperial Dragon Spellcasters":
        abilities = [_with_tradition(ability, struct) for ability in abilities]
    return _pick_change((0, 1), printed, abilities)


def _with_tradition(ability, struct):
    """The spellcaster's lists are of the tradition of the dragon's innate spells."""
    (tradition,) = {
        word
        for section in walk_sections(struct["sections"])
        for block in section.get("spells", [])
        for word in block["name"].split()
        if word in _LEGACY_TRADITIONS
    }
    name = tradition.lower()
    link = {"type": "link", "name": name, "alt": name, "game-obj": "Traits"}
    trait = build_object("stat_block_section", "trait", name)
    trait["link"] = {**link, "aonid": _LEGACY_TRADITIONS[tradition]}
    traits = sorted([*ability["traits"], trait], key=lambda t: t["name"])
    return {**ability, "traits": traits}


def _printed_swaps(struct, sections):
    """What each printed swap gives up and offers, with its paragraph from the page."""
    found = []
    for name, swaps in _SWAPS.get(struct["aonid"], {}).items():
        section = sections[name]
        if struct["aonid"] == _RUNE:  # one rule, and below it the abilities of each age
            leads = [plain_text(sections["Alternate Abilities"]["text"])] * len(swaps)
        else:
            leads = section.pop("_leads")
        gives = [ability for swap in swaps for ability in swap.gives]
        printed = [a["name"] for a in section["abilities"]]
        assert (
            printed == gives
        ), f"{struct['monster_family']['name']}, {name}: {printed}, not {gives}"
        for lead, swap in zip(leads, swaps, strict=True):
            found.append(_printed_swap(struct, sections, section, lead, swap))
    return found


def _printed_swap(struct, sections, section, lead, swap):
    family = struct["monster_family"]["name"]
    assert swap.rule in _straight(lead), f"{family}: {lead!r} no longer says {swap.rule!r}"
    pool = {a["name"]: a for a in section["abilities"]}
    abilities = [_written_out(pool[name], sections) for name in swap.gives]
    given_up = _given_up(swap.rule)
    base = [_remove_action(name) for name in given_up]
    if swap.loses_spell:
        base.append(_remove_innate_spell(*swap.loses_spell))
    extra = [_ritual_action(section, swap.gives_ritual)] if swap.gives_ritual else []
    bundles = [abilities] if swap.together else [[a] for a in abilities]
    options = [
        {
            "name": " and ".join(a["name"] for a in bundle),
            "effects": [
                *base,
                *(add_ability(a, _grant_target(family, a)) for a in bundle),
                *extra,
            ],
        }
        for bundle in bundles
    ]
    notes = []
    if swap.loses_spell:
        notes.append(f"This also removes {swap.loses_spell[1]} from its {swap.loses_spell[0]}.")
    if swap.gives_ritual:
        notes.append(f"This also gives the {swap.gives_ritual} ritual, for which print has no DC.")
    return {
        "text": lead,
        "gives_up": given_up,
        "options": options,
        "ages": swap.ages,
        "any_one": swap.any_one,
        "notes": notes,
    }


def _given_up(rule):
    at = {name: rule.lower().find(name.lower()) for name in _REPLACED}
    return tuple(sorted((name for name in at if at[name] >= 0), key=at.get))


def _straight(text):
    return text.replace("\u2019", "'")


def _written_out(ability, sections):
    """An older rune dragon's ability is printed as "As adult rune dragon, but": give it in full."""
    if not ability.get("text", "").startswith(_AS_ADULT_RUNE):
        return ability
    adult = next(
        a for a in sections["Adult Rune Dragon:"]["abilities"] if a["name"] == ability["name"]
    )
    changed = [(adult["area"], ability["area"])]
    if "saving_throw" in ability:
        changed.append((adult["saving_throw"], ability["saving_throw"]))
    text, but = adult["text"], ability["text"]
    for (old,), (new,) in changed:
        assert text.count(old["text"]) == 1, f"{ability['name']}: {old['text']!r} in {text!r}"
        text = text.replace(old["text"], new["text"])
        but = but.replace(new["text"].removeprefix("DC "), "", 1)
    assert re.fullmatch(_AS_ADULT_RUNE + r"but the area is an? (?: and the DC is )?\.", but), but
    return {**ability, "text": text, "links": adult["links"]}


def _remove_innate_spell(block, spell):
    lists = f"{CATEGORY_TARGETS['offensive']}{name_filter(block)}.spells.spell_list[*]"
    return removes(f"{lists}.spells", spell)


def _ritual_action(section, name, saving_throw=None):
    link, *others = [
        link
        for link in section["links"]
        if link.get("game-obj") == "Rituals" and link["name"] == name
    ]
    assert all(other == link for other in others), f"{name}: {link} and {others}"
    spell = {"type": "stat_block_section", "subtype": "spell", "name": name, "links": [link]}
    spell_list = {"type": "stat_block_section", "subtype": "spell_list", "spells": [spell]}
    rituals = build_object(
        "stat_block_section",
        "spells",
        "Spellcaster Rituals" if saving_throw else "Rituals",
        {"spell_type": "Rituals", "spell_list": [spell_list]},
    )
    if saving_throw:
        rituals["saving_throw"] = saving_throw
    return add_spells(rituals)


def _any_one_change(swap):
    """Any of the new abilities for any one of the old: a select for each side.

    The new one comes first: its DC can be that of the ability it replaces.
    """
    gains = [
        {**o, "effects": [e for e in o["effects"] if e["operation"] != "remove_item"]}
        for o in swap["options"]
    ]
    offered = build_select(CATEGORY_TARGETS["offensive"], gains, "Choose the ability it gains.")
    replaced = [{"name": n, "effects": [_remove_action(n)]} for n in swap["gives_up"]]
    description = (
        "Choose the ability it replaces. A spellcaster has already given up Draconic Frenzy, "
        "so for one, choose another."
    )
    change = select_change(swap["text"], replaced, description)
    change["effects"].insert(0, offered)
    for effect in change["effects"]:
        effect["selection"]["same_count"] = "abilities"
    return change


def _add_own_shape(shapes, swap, family):
    """A dragon has one Change Shape: its page's own is an alternative to the general one."""
    (option,) = swap["options"]
    assert option["name"] == "Change Shape", f"{family}: {option['name']} replaces nothing"
    selection = shapes["effects"][0]["selection"]
    kind = family.removeprefix("Dragon, ")
    option["name"] = f"{option['name']}: {kind} Dragon"
    selection["options"].append(option)
    selection["description"] += f" {kind} dragons have their own version."
    shapes["text"] += f"\n\n{swap['text']}"


def _swap_change(swaps, casters, aonid):
    """One select for swaps that exclude each other, or one for each range of ages that differs.

    A spellcaster that gives up any of the same abilities joins it, with its rule and options.
    """
    texts = list(dict.fromkeys(s["text"] for s in swaps))
    names = list(dict.fromkeys(name for s in swaps for name in s["gives_up"]))
    joined = " and ".join(names)
    if casters:
        texts.append(casters["rule"])
        if len(names) > 1:
            joined += ", or of one of them"
    notes = [n for s in swaps for n in s["notes"]] + (casters["notes"] if casters else [])
    # "Shoo!" ends the sentence itself
    description = " ".join(
        [f"In place of {joined}" + ("." if notes and joined[-1] != "!" else ""), *notes]
    )
    cuts = sorted({0, len(_AGES)}.union(*(s["ages"] for s in swaps)))
    effects = []
    for first, last in itertools.pairwise(cuts):
        here = [s for s in swaps if s["ages"][0] <= first and last <= s["ages"][1]]
        options = [o for s in here for o in s["options"]]
        for one, two in itertools.combinations(here, 2):
            if not set(one["gives_up"]) & set(two["gives_up"]):
                options += [_both(a, b) for a in one["options"] for b in two["options"]]
        if casters:
            options += casters["options"][first:last]
        if options:
            select = build_select(
                CATEGORY_TARGETS["offensive"], copy.deepcopy(options), description
            )
            condition = _age_conditional(aonid, first, last)
            effects.append(select | ({"conditional": condition} if condition else {}))
    change = select_change("\n\n".join(texts), [], "")
    change["effects"] = effects
    return change


def _both(one, two):
    return {
        "name": f"{one['name']} and {two['name']}",
        "effects": [*one["effects"], *two["effects"]],
    }


def _age_conditional(aonid, first, last):
    """The levels of ages first to last. Each end is midway to the next age, for Elite and Weak."""
    if (first, last) == (0, len(_AGES)):
        return ""
    levels = _AGE_LEVELS[aonid]
    starts = [MIN_LEVEL, *((a + b + 1) // 2 for a, b in itertools.pairwise(levels)), MAX_LEVEL + 1]
    return level_conditional(starts[first], starts[last] - 1)


_TRAIT_LISTS = ("$.creature_type.creature_types", "$.creature_type.traits")
_LOSES_LIFE_TRAITS = re.compile(
    r"\btraits that (?:represent(?:s|ed)? (?:its|their)(?: former)? life\b"
    r"|come from it being a living, corporeal creature, it loses them)"
    r"|\bliving creature into a phantom by trading their usual traits for\b"
)
_MAY_LOSE_LIFE_TRAITS = re.compile(
    r"\btraits?\b[^.]*\b(?:life|living)\b|\b(?:life|living)\b[^.]*\btraits?\b", re.IGNORECASE
)
_LOSES_LANGUAGES = "as well as all languages, including telepathy"


def _life_traits_pass(mf):
    """Remove every trait of the creature's life where the page says it loses them.

    Print says "any traits ..., such as human and humanoid". The change store
    reads only the two examples; its removals are replaced here. A trait the
    family itself gives stays, whichever change gives it, and so does the
    family's own name: becoming a phantom does not take Phantom away.
    """
    lost = life_traits() - _given_traits(mf) - {mf["name"]}
    applied = 0
    for change in mf.get("changes", []):
        text = plain_text(change["text"])
        if not _LOSES_LIFE_TRAITS.search(text):
            assert not _MAY_LOSE_LIFE_TRAITS.search(text), f"{mf['name']}: new wording {text!r}"
            continue
        old = change.get("effects", [])
        for effect in filter(_removes_trait, old):
            assert effect["name"] in life_traits(), f"{mf['name']}: also removes {effect['name']!r}"
        effects = [e for e in old if not _removes_trait(e)]
        effects += _remove_traits(lost)
        if "language" in text:
            assert _LOSES_LANGUAGES in text, f"{mf['name']}: new wording {text!r}"
            effects.append(_remove_languages())
        change["effects"] = effects
        change.setdefault("change_category", "traits")
        applied += 1
    printed = []
    walk(mf, _prints_life_trait_loss, lambda o, _parent: printed.append(o))
    assert len(printed) == applied, f"{mf['name']}: loses life traits outside its changes"


_LOSES_WARD = "are not dependent on their wards and lose the corresponding ability"
_DRUID_SPELLS = "Finally, she gains primal prepared spells as a druid of her level."


def _nymph_queen_pass(struct):
    """A nymph queen loses her ward's ability and gains a druid's spells.

    The spells are the GM's choice and print gives no DC, so the queen gets
    the printed sentence.
    """
    mf = struct["monster_family"]
    changes = mf.get("changes", [])
    wards = [c for c in changes if _LOSES_WARD in c["text"]]
    sections = walk_sections(struct.get("sections", []))
    spells = [s for s in sections if _DRUID_SPELLS in s.get("text", "")]
    expected = 1 if mf["name"] == "Nymph" else 0
    assert (
        len(wards) == len(spells) == expected
    ), f"{mf['name']}: {len(wards)} ward and {len(spells)} druid spell sentences"
    if not expected:
        return
    (ward,) = wards
    assert "effects" not in ward, f"{mf['name']}: the ward sentence already has effects"
    ward.update(change_category="abilities", effects=ward_removals())
    ability = build_object(
        "stat_block_section",
        "ability",
        "Primal Prepared Spells",
        {
            "ability_type": "ability",
            "ability_category": "offensive",
            "text": _DRUID_SPELLS.removeprefix("Finally, ").capitalize(),
        },
    )
    changes.append(
        {
            "type": "stat_block_section",
            "subtype": "change",
            "text": _DRUID_SPELLS,
            "change_category": "abilities",
            "effects": [add_ability(ability, CATEGORY_TARGETS["offensive"])],
        }
    )


_FEWER_HP = "These abilities are the reason the strigoi has fewer HP."


def _uncited_hp_column_pass(mf):
    """Apply the strigoi's HP Decrease column, which no printed step cites.

    Devon's ruling: print means the decrease to apply. In any other family an
    HP column without a step fails, so a lost step is not applied by guess.
    """
    rows = mf.get("adjustments", [])
    has_column = any(re.search(r"hp|hit_point", key) for row in rows for key in row)
    changes = mf.get("changes", [])
    uncited = has_column and not any(applies_table_hp(c["text"]) for c in changes)
    strigoi = mf["name"] == "Vampire, Strigoi"
    assert uncited == strigoi, f"{mf['name']}: HP column without a step: {uncited}"
    if not strigoi:
        return
    assert all("hp_decrease" in row for row in rows), f"{mf['name']}: no HP Decrease column"
    reasons = [c for c in changes if _FEWER_HP in c["text"]]
    assert len(reasons) == 1, f"{mf['name']}: {len(reasons)} sentences give the reason for fewer HP"
    effects = hp_effects_from_adjustments(rows, -1)
    assert len(effects) == len(rows), f"{mf['name']}: unreadable HP Decrease cell: {rows}"
    reasons[0].setdefault("effects", []).extend(effects)


_GAINS_TRADITION = (
    "Several of these abilities gain the tradition trait matching the original dragon's"
    " tradition trait."
)
_MAY_GAIN_TRADITION = re.compile(r"\bgains?\b[^.]*\btradition traits?\b", re.IGNORECASE)
# Print does not name them. On Monster Core 2's sample ravener, a primal dragon, these
# have Primal; Cowering Fear, Soul Ward and Vicious Criticals do not. Void Breath
# changes the dragon's own breath, which has its traits already.
_TRADITION_ABILITIES = ("Consume Soul", "Discorporate")


def _tradition_trait_pass(struct):
    mf = struct["monster_family"]
    texts = [plain_text(s.get("text", "")) for s in walk_sections(struct.get("sections", []))]
    unread = [t for t in texts if _MAY_GAIN_TRADITION.search(t.replace(_GAINS_TRADITION, ""))]
    assert not unread, f"{mf['name']}: new tradition trait wording {unread}"
    if not any(_GAINS_TRADITION in t for t in texts):
        return
    granted = {
        e["item"]["name"]: e["target"]
        for c in mf["changes"]
        for e in c.get("effects", [])
        if e["operation"] == "add_items" and "item" in e
    }
    mf["changes"].append(
        {
            "type": "stat_block_section",
            "subtype": "change",
            "text": _GAINS_TRADITION,
            "change_category": "abilities",
            "effects": [
                effect
                for name in _TRADITION_ABILITIES
                for effect in tradition_trait_effects(granted[name] + name_filter(name))
            ],
        }
    )


_ANIMAL_SENSES = "The werecreature gains all the senses of the animal."


def _animal_senses_pass(mf):
    """A werecreature gets the printed sentence as a sense: the page names no animal."""
    senses = [c for c in mf.get("changes", []) if _ANIMAL_SENSES in c["text"]]
    expected = 1 if mf["name"] == "Werecreature" else 0
    assert len(senses) == expected, f"{mf['name']}: {len(senses)} animal senses sentences"
    for change in senses:
        assert not change.get("effects"), f"{mf['name']}: the senses sentence already has effects"
        ability = build_object(
            "stat_block_section",
            "ability",
            "Senses",
            {
                "ability_type": "ability",
                "ability_category": "special_sense",
                "text": _ANIMAL_SENSES,
            },
        )
        change["effects"] = [add_ability(ability, CATEGORY_TARGETS["special_sense"])]


def _prints_life_trait_loss(o):
    text = o.get("text") if isinstance(o, dict) else None
    return isinstance(text, str) and bool(_LOSES_LIFE_TRAITS.search(plain_text(text)))


def _removes_trait(effect):
    return effect["operation"] == "remove_item" and effect["target"] in _TRAIT_LISTS


def _given_traits(mf):
    """Every trait the family's changes can add, picks included."""
    given = set()

    def _collect(effect, _parent):
        given.add(effect["name"] if "name" in effect else effect["item"]["name"])

    walk(
        mf.get("changes", []),
        lambda e: (
            isinstance(e, dict)
            and e.get("operation") == "add_item"
            and e.get("target") in _TRAIT_LISTS
        ),
        _collect,
    )
    return given


def _remove_traits(names):
    # Human and Humanoid look redundant beside "names", but an engine that does
    # not read "names" yet ignores it without a word, and must still remove them.
    single = ("Human", "Humanoid")
    effects = [removes(target, name) for name in single if name in names for target in _TRAIT_LISTS]
    rest = sorted(names.difference(single))
    return effects + [
        {"target": target, "operation": "remove_item", "names": rest} for target in _TRAIT_LISTS
    ]


def _remove_languages():
    """Languages, telepathy and notes such as "can't speak any language" at once."""
    languages = "$.statistics.languages"
    none = {"type": "stat_block_section", "subtype": "languages"}
    return replace(languages, none, conditional=f"{languages} != null")


def _remove_action(name):
    return removes(CATEGORY_TARGETS[_REPLACED[name]], name)


def _spellcasters(rules, struct):
    """An option for each age, the abilities any of them gives up, and the rule's texts."""
    legacy = struct["aonid"] in _LEGACY_DRAGONS
    match = (_LEGACY_SPELLCASTER if legacy else _SPELLCASTER).search(rules)
    assert match, f"new spellcaster wording: {rules!r}"
    kind = struct["monster_family"]["name"].removeprefix("Dragon, ")
    printed = match.groups()
    coils = struct["aonid"] in _COILING_DRAGONS
    given_up = tuple(_COILING.get(name, name) for name in printed) if coils else printed
    if coils:
        description = (
            f"Make it a spellcaster. This removes {given_up[0]} (the book says {printed[0]}, "
            f"which this dragon doesn't have) and {given_up[1]}."
        )
    else:
        description = f"Make it a spellcaster, in place of {' and '.join(given_up)}"
    oldest = f"{kind} Archdragon"
    if oldest in _SAYS_ADULT:
        description += (
            f". The {oldest}'s spells include the ancient dragon's (the book says "
            f'"As {_SAYS_ADULT[oldest].lower()}", which we read as a misprint for "ancient").'
        )
    notes = [_SPELLCASTER_NOTES[kind]] if kind in _SPELLCASTER_NOTES else []
    (sidebar,) = [
        s
        for s in walk_sections(struct["sections"])
        if s.get("name") == f"{kind} Dragon Spellcasters"
    ]
    return {
        "rule": match[0],
        "intro": plain_text(sidebar["text"]),
        "gives_up": given_up,
        "options": _spellcaster_options(struct, kind, given_up, sidebar),
        "description": ". ".join([description, *notes]),
        "notes": notes,
    }


def _spellcaster_options(struct, kind, given_up, sidebar):
    ages, names = [age.format(kind) for age in _AGES], {}
    if struct["aonid"] in _LEGACY_DRAGONS:
        ages.pop()
        # Bestiary 2 heads its lists Young, Adult and Ancient
        names = {age.split()[0]: age for age in ages}
    lists = [
        {"name": names.get(s["name"], s["name"]), "spells": s["spells"]}
        for s in walk_sections(struct["sections"])
        if "spells" in s
    ]
    full = _full_spell_lists(lists)
    rituals = _full_rituals(lists)
    assert list(full) == ages, f"spell lists for {list(full)}, not {ages}"
    links = page_links(struct)
    options = []
    for age, block in full.items():
        effects = [_remove_action(name) for name in given_up]
        _link_spells(block, links)
        if block["name"].endswith(" Innate Spells"):
            block["name"] = f"Spellcaster {block['name']}"
        effects += [add_spells(spells) for spells in (block, rituals[age]) if spells]
        if kind in _SIDEBAR_RITUALS:
            ritual = _SIDEBAR_RITUALS[kind]
            printed = f"spellcasters know the {ritual} ritual"
            assert printed in plain_text(sidebar["text"]), f"{kind}: no longer says {printed!r}"
            effects.append(_ritual_action(sidebar, ritual, block["saving_throw"]))
        options.append({"name": f"Spellcaster: {age}", "effects": effects})
    return options


def _full_spell_lists(sections):
    """Age -> spell block, where "As young omen dragon, plus" is that age's list too."""
    full = {}
    for section in walk_sections(sections):
        if "spells" not in section:
            continue
        (printed,) = [b for b in section["spells"] if b["name"] != "Rituals"]
        block = copy.deepcopy(printed)
        notes = block.pop("notes", [])
        assert len(notes) == bool(full), f"{section['name']}: {notes} after {list(full)}"
        for note in notes:
            younger = list(full)[-1]
            named = _SAYS_ADULT.get(section["name"], younger)
            assert (
                note.lower() == f"as {named.lower()}"
            ), f"{section['name']}: {note!r}, not {named}"
            has = full[younger]["spell_list"]
            kept = [r for r in has if r.get("cantrips") and section["name"] == _NO_CANTRIPS]
            block["spell_list"] = _merge_spells(has, block["spell_list"] + copy.deepcopy(kept))
        assert "saving_throw" in block, f"{section['name']}: spells and no DC"
        cantrips = [r for r in block["spell_list"] if r.get("cantrips")]
        if section["name"] == _TWO_CANTRIPS:
            misplaced, printed_too_high = cantrips
            assert [s["name"] for s in misplaced["spells"]] == ["detect scrying"], misplaced
            block["spell_list"].remove(misplaced)
            printed_too_high.update({k: misplaced[k] for k in ("level", "level_text")})
            cantrips = [printed_too_high]
        assert len(cantrips) == 1, f"{section['name']}: {len(cantrips)} lists of cantrips"
        full[section["name"]] = block
    return full


def _full_rituals(sections):
    """Age -> ritual block or None. Each age has the younger one's rituals too.

    An age that prints a ritual DC sets it for them all. One that prints no Rituals line
    (Ancient Forest Dragon, Forest Archdragon) uses its own spell DC: our reading, not print.
    """
    full, last, rituals = {}, None, {}
    for section in walk_sections(sections):
        blocks = section.get("spells", [])
        if last and blocks:  # a Rituals line in this section replaces it below
            last = {**last, "saving_throw": blocks[0]["saving_throw"]}
        for printed in blocks:
            if printed["name"] != "Rituals":
                continue
            # Named again at an older age, a ritual keeps its first entry: that one has the link
            lists = printed.get("spell_list", [])
            ranked = [ranks for ranks in lists if "level" in ranks]
            assert not ranked, f"{section['name']}: rituals with a rank: {ranked}"
            own = {ritual["name"]: ritual for ranks in lists for ritual in ranks["spells"]}
            rituals = {**own, **rituals}
            assert rituals, f"{section['name']}: a ritual DC and no ritual"
            assert "saving_throw" in printed, f"{section['name']}: rituals and no DC"
            spell_list = {"type": "stat_block_section", "subtype": "spell_list"}
            # Sea dragons have "Rituals" already, and the engine adds no second item of one name
            last = {
                **printed,
                "name": "Spellcaster Rituals",
                "spell_list": [{**spell_list, "spells": list(rituals.values())}],
            }
        if blocks:
            full[section["name"]] = copy.deepcopy(last)
    return full


def _link_spells(block, links):
    """Link each spell as the page does where it first names it."""
    for rank in block["spell_list"]:
        for spell in rank["spells"]:
            aonid = None if spell["links"] else spell_aonid(spell["name"], links)
            if aonid is not None:
                link = {"type": "link", "name": spell["name"], "alt": spell["name"]}
                spell["links"] = [{**link, "game-obj": "Spells", "aonid": aonid}]


def _merge_spells(younger, own):
    """Both lists' spells rank by rank. Cantrips are printed in full at every age."""
    (cantrips,) = [rank for rank in own if rank.get("cantrips")]
    ranks = {}
    for rank in copy.deepcopy([r for r in younger + own if not r.get("cantrips")]):
        have = ranks.setdefault(rank["level"], rank)
        if have is not rank:
            assert {**have, "spells": 0} == {**rank, "spells": 0}, f"can't merge {have} and {rank}"
            have["spells"] += rank["spells"]
    for level, rank in ranks.items():
        names = [spell["name"] for spell in rank["spells"]]
        assert len(set(names)) == len(names), f"rank {level} lists a spell twice: {names}"
    return [ranks[level] for level in sorted(ranks, reverse=True)] + [cantrips]


def _spellcaster_attributes_change(rules):
    match = _SPELLCASTER_ATTRIBUTES.search(rules)
    assert match, f"new spellcaster attribute wording: {rules!r}"
    printed, low, high = match.groups()
    attributes = re.split(r", or |, | or ", printed)
    assert set(attributes) <= ATTRIBUTES, f"not attributes: {attributes}"
    options = [
        {
            "name": f"{attribute} +{value}",
            "effects": [
                adjust(f"$.statistics.{attribute[:3].lower()}", int(value)),
            ],
        }
        for attribute in attributes
        for value in (low, high)
    ]
    return select_change(
        match[0], options, "For a spellcaster", target="$.statistics", category="attributes"
    )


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
        if "Images" in href and "Monsters" in href:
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


# The bosun's own DC and attack, "DC 24 (DC 18 bosun)", have no field yet: the
# list stays in the text too, until PFSRD2-Parser-dxep.1 (c) gives them one.
_LIST_STAYS = {(196, "Shipboard Spells"): "(DC 18 bosun)"}
# Draconic Codex prints "Rituals DC 44" here, with no ritual after it.
_NO_RITUAL = {(650, "Sky Archdragon")}


def _take_spells(section, bs, aonid):
    """Take the spell lists out of bs, and out of the section's text."""
    where = (aonid, section.get("name"))
    before = str(bs)
    spells = take_spell_blocks(bs, no_ritual=where in _NO_RITUAL)
    if where in _LIST_STAYS:
        assert spells and _LIST_STAYS[where] in before, f"{where}: drop it from _LIST_STAYS"
    elif spells:
        text = trim_breaks(str(bs))
        if text:
            section["text"] = text
        else:
            del section["text"]
    return spells


def _extract_section_abilities(struct):
    """Extract inline abilities and spell lists from section text fields."""
    aonid = struct.get("aonid")

    def _process(section):
        _extract_from_text(section, aonid)
        for sub in section.get("sections", []):
            _process(sub)

    sections = struct.get("sections", [])
    for section in sections:
        _process(section)
    stays = {name for page, name in _LIST_STAYS if page == aonid}
    check_lists_left_text(sections, stays)
    missing = set(stays)
    walk(
        sections,
        lambda s: isinstance(s, dict) and "spells" in s,
        lambda s, _: missing.discard(s.get("name")),
    )
    assert not missing, f"{aonid} {missing}: no such list, drop it from _LIST_STAYS"


def _extract_from_text(section, aonid):
    text = section.get("text") or ""
    if "<b>" not in text and "<b " not in text:
        return
    # A COPY: collect_ability_nodes mutates the tree via extract(). The section's
    # text keeps its abilities for display; a spell list leaves it.
    bs = BeautifulSoup(text, "html.parser")
    # Don't extract from text that's purely in tables
    if not bs.find("b") or (bs.find("table") and not bs.find("b", recursive=False)):
        return
    strikes = take_strikes(bs)
    if strikes:
        section["_strikes"] = strikes  # until family_variants_pass
    spells = _take_spells(section, bs, aonid)
    for ul in bs.find_all("ul"):
        if _lists_spells(ul):  # its bold ranks are no abilities
            ul.decompose()
    swaps = _SWAPS.get(aonid, {}).get(section.get("name"), ())
    # Rune's rule is not in the sections that hold its abilities
    if swaps and aonid != _RUNE:
        section["_leads"], abilities = _take_swaps(bs, swaps)
    else:
        abilities = extract_abilities_from_bs(bs)
    if abilities:
        name_sidebar_afflictions(abilities, section)
        section.setdefault("abilities", []).extend(abilities)
    if spells:
        section.setdefault("spells", []).extend(spells)


class _Swap(NamedTuple):
    """One printed rule that an ability or more replace some of the dragon's own."""

    rule: str
    gives: tuple[str, ...]
    ages: tuple[int, int] = (0, len(_AGES))  # which of _AGES may take it, the end not included
    together: bool = False  # gives all of them at once, not one
    any_one: bool = False  # replaces any one of the abilities it names, not all
    loses_spell: tuple[str, str] | None = None
    gives_ritual: str | None = None


# Ability a swap or a spellcaster gives up -> the list that holds it
_REPLACED = {
    "Biomineralize": "reactive",
    "Burrowing Pounce": "offensive",
    "Capture Spell": "reactive",
    "Coiling Frenzy": "offensive",
    "Divine Deflection": "reactive",
    "Draconic Frenzy": "offensive",
    "Draconic Momentum": "offensive",
    "Entangling Rune": "offensive",
    "Frightful Presence": "automatic",
    "Hell's Sting": "reactive",
    "Information Network": "interaction",
    "Lunging Bite": "offensive",
    "Portal Strike": "offensive",
    "Prophetic Wings": "offensive",
    "Reef Armor": "offensive",
    "Retract Body": "reactive",
    "Risen Commander": "automatic",
    "Rushed Transformation": "offensive",
    "Shoo!": "reactive",
    "Steal Knowledge": "offensive",
    "Stoke the Flames": "offensive",
    "Treasure Dive": "offensive",
    "Unbidden Thoughts": "reactive",
    "Withhold Death": "reactive",
}
_FRENZY_RULE = "replace Draconic Frenzy with the following."
_FLICKER = ("Arcane Innate Spells", "flicker")
_RUNE = 588
_RUNE_RULE = "Remove Entangling Rune and replace it with one of the following."
_RUNES = ("Runic Jail", "Catalyzing Rune")
_AS_ADULT_RUNE = "As adult rune dragon, "
# Page aonid -> section -> the swaps it prints, in order
_SWAPS = {
    396: {
        "Alternate Abilities": (
            _Swap(
                "substituting any one of the following abilities for Burrowing Pounce, "
                "Draconic Frenzy, or Frightful Presence.",
                (
                    "Cratering Smash",
                    "Magnetic Roar",
                    "Petrifying Blow",
                    "Repelling Blast",
                    "Scything Wings",
                ),
                any_one=True,
            ),
        )
    },
    397: {
        "Alternate Abilities": (
            _Swap(
                "replacing their Draconic Frenzy, Retract Body, or Rushed Transformation "
                "abilities with one of the following options.",
                (
                    "Apex Paranoids",
                    "Mental Feedback",
                    "Obscure Revelations",
                    "Occult Whisperers",
                ),
                any_one=True,
            ),
        )
    },
    398: {
        "Alternate Abilities": (
            _Swap("replace frightful presence with the following.", ("Diabolic Disguise",)),
            _Swap(_FRENZY_RULE, ("Infernal Rift",)),
            _Swap("replace Hell's Sting with the following.", ("Intercept Summons",)),
        )
    },
    399: {
        "Alternate Abilities": (
            _Swap("replace Divine Deflection with the following.", ("Sacrificial Shield",)),
            _Swap(
                "replace Draconic Frenzy with one of the following.",
                ("Restorative Halo", "Wreath of Holy Light"),
            ),
        )
    },
    400: {
        "Alternate Abilities": (
            _Swap(_FRENZY_RULE, ("Chimeric Nature",)),
            _Swap(
                "replace Capture Spell and Treasure Dive with the following.",
                ("Hidden Wealth", "Shield of Fortune"),
                together=True,
            ),
        )
    },
    401: {
        "Alternate Abilities": (
            _Swap(
                "replace Draconic Frenzy from a horned dragon of any age and with the following.",
                ("Invigorating Spores",),
            ),
            _Swap(
                "replace Draconic Frenzy of an adult horned dragon or older with the following.",
                ("Horn Projectile",),
                ages=(1, 4),
            ),
            _Swap(
                "replace draconic momentum of an ancient horned dragon or older with the "
                "following.",
                ("Apex Dominance",),
                ages=(2, 4),
            ),
        )
    },
    402: {
        "Alternate Abilities": (
            _Swap(
                "replace Lunging Bite with one of the following.",
                ("Afterimage", "Phantasmal Terror", "Reshape Terrain"),
            ),
        )
    },
    403: {
        "Alternate Abilities": (
            _Swap(
                "replace the dragon's Prophetic Wings with the following.",
                ("Forewarned and Forearmed",),
            ),
            _Swap(_FRENZY_RULE, ("Link Fates",)),
        )
    },
    582: {
        "Alternate Abilities": (
            _Swap(
                "substituting Draconic Frenzy, Frightful Presence, or Stoke the Flames for any "
                "one of the following abilities.",
                ("Cloud of Ashes", "Inextinguishable Aura", "Inflame Emotions"),
                any_one=True,
            ),
        )
    },
    583: {
        "Alternate Abilities": (
            _Swap(_FRENZY_RULE, ("Grasping Waves",)),
            _Swap("replace Biomineralize with the following.", ("Palytoxin",)),
            _Swap(
                "replace an ancient or archdragon's Reef Armor with the following.",
                ("Primal Tide",),
                ages=(2, 4),
            ),
        )
    },
    584: {
        "Alternate Abilities": (
            _Swap("replace Unbidden Thoughts with the following.", ("Manifest Fear",)),
            _Swap("replace Draconic Momentum with the following.", ("Cursed Memories",)),
            _Swap(_FRENZY_RULE, ("Lights Out",)),
        )
    },
    585: {
        "Alternate Abilities": (
            _Swap(
                "remove flicker from their innate spells and replace Shoo! with either of the "
                "following.",
                ("Afterimage Jumps", "Second Glance"),
                loses_spell=_FLICKER,
            ),
            _Swap(
                "remove flicker from their innate spells and replace Portal Strike with the "
                "following.",
                ("Dematerialize",),
                loses_spell=_FLICKER,
            ),
        )
    },
    586: {
        "Alternate Abilities": (
            _Swap("replace Withhold Death with the following.", ("Die Together",)),
            _Swap(_FRENZY_RULE, ("Soul Roar",)),
        )
    },
    587: {
        "Healing": (_Swap("replace Draconic Momentum with the following.", ("Shred Souls",)),),
        "Slaying": (_Swap(_FRENZY_RULE, ("Harmful Claw",)),),
        "Necromancy": (
            _Swap(
                "give the dragon the create undead ritual and replace Risen Commander with the "
                "following.",
                ("Deathless Servant",),
                gives_ritual="create undead",
            ),
        ),
    },
    _RUNE: {
        "Adult Rune Dragon:": (_Swap(_RUNE_RULE, _RUNES, ages=(1, 2)),),
        "Ancient Rune Dragon:": (_Swap(_RUNE_RULE, _RUNES, ages=(2, 3)),),
        "Rune Archdragon:": (_Swap(_RUNE_RULE, _RUNES, ages=(3, 4)),),
    },
    589: {
        "Alternate Abilities": (
            _Swap("replace Steal Knowledge with the following.", ("Draft Contract",)),
            _Swap("replace Information Network with the following ability.", ("Share Sight",)),
            _Swap("give them the following ability.", ("Change Shape",)),
        )
    },
}
# Page aonid -> the level of each of _AGES, where print limits a swap to some ages
_AGE_LEVELS = {401: (8, 12, 17, 21), 583: (8, 12, 17, 21), _RUNE: (10, 14, 19, 23)}
# Printed below Reshape Terrain, and part of it
_CONTINUES = "On its turn, the archdragon can Sustain this effect"
# A sidebar's own rule: its spellcasters also know this ritual. Print gives no DC.
_SIDEBAR_RITUALS = {"Rune": "rune trap"}
_DIVINE = "Unlike most dragons, they cast divine spells instead of arcane."
_SPELLCASTER_NOTES = {
    "Gold": _DIVINE,
    "Silver": _DIVINE,
    "Despair": (
        "The book prints two lists of cantrips for the young dragon. We read the second as its "
        "cantrips, at 4th rank; the first has only detect scrying, which the adult gains."
    ),
    "Resurrection": (
        "The young, adult and ancient lists are printed as Divine Innate Spells. The dragon has "
        'spells of that name already, so here the name starts with "Spellcaster".'
    ),
    "Rune": (
        "It also knows the rune trap ritual and can fulfill the role of the secondary caster "
        "themselves. The book gives no DC for it: using the DC of its spells is our reading."
    ),
}
# Draconic Codex's dragons, dragonets and wyrmwraiths: nothing to swap
_NO_SWAP_DRAGONS = frozenset(range(634, 663)) - {646, 651, 654}
_NO_SPELL_LISTS = frozenset({640, 662})  # dragonet, wyrmwraith
# The one age that prints no cantrips: it has the ancient's, and both cast up to 9th rank
_NO_CANTRIPS = "Barrage Archdragon"
# Print: "Cantrips (4th) detect scrying; Cantrips (6th) detect magic, ...". Detect scrying is
# no cantrip, and the adult's list adds it at 4th. We read the second list as this age's, at 4th.
_TWO_CANTRIPS = "Young Despair Dragon"
# Archdragon -> the age its list says it builds on. Read as printed, the archdragon would
# lack the ancient's highest ranks, and every other age builds on the one just before it.
# Devon's ruling: read "adult" as "ancient".
_SAYS_ADULT = {
    "Delight Archdragon": "Adult Delight Dragon",
    "Time Archdragon": "Adult Time Dragon",
    "Wish Archdragon": "Adult Wish Dragon",
}
# Forest, sea, sky, sovereign and underworld: the rule that all dragons share names
# Draconic Frenzy, and these have Coiling Frenzy in its place.
_COILING_DRAGONS = frozenset({642, 649, 650, 652, 657})
_COILING = {"Draconic Frenzy": "Coiling Frenzy"}


def _take_swaps(bs, swaps):
    """The paragraph that gives each swap's rule, and all the abilities the swaps give.

    That paragraph is not part of the ability before it. Any other paragraph
    fails, unless it opens the section.
    """
    paragraphs = _swap_paragraphs(bs)
    leads, abilities = [], []
    assert len(paragraphs) == len(swaps), f"{len(paragraphs)} rules, not {len(swaps)}: {paragraphs}"
    for (lead, nodes), swap in zip(paragraphs, swaps, strict=True):
        leads.append(plain_text(lead))
        assert swap.rule in _straight(leads[-1]), f"not the swap {swap}: {leads[-1]!r}"
        found = extract_abilities_from_bs(BeautifulSoup("".join(nodes), "html.parser"))
        names = tuple(a["name"] for a in found)
        assert names == swap.gives, f"{names} for the swap {swap}"
        abilities += found
    return leads, abilities


def _swap_paragraphs(bs):
    """[lead-in, nodes of what follows it] for each lead-in in bs."""
    swaps, prose, line = [], "", []
    for node in [*bs.contents, None]:
        ends = node is None or has_name(node, "br") or has_name(node, "ul")
        if not ends:
            line.append(node)
            continue
        html = "".join(str(n) for n in line)
        is_ability = any(has_name(n, "b") for n in line)
        is_ability = is_ability or plain_text(html).startswith(_CONTINUES)
        if is_ability and prose:
            swaps.append([prose, []])
            prose = ""
        if is_ability:
            assert swaps, f"an ability with no lead-in: {html!r}"
            swaps[-1][1].append(html)
        elif html.strip():
            assert not prose or not (swaps or "replac" in prose), f"not a swap: {prose!r}"
            prose = html
        line = []
        if node is not None and swaps and not prose:
            swaps[-1][1].append(str(node))
        else:
            assert not has_name(node, "ul"), f"a list outside an ability: {node}"
    assert swaps and not prose, f"no ability after {prose!r}"
    return swaps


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
    "Sanctification": "traits",  # divine warden
}
_PROTECTIONS = {
    "Immunities": "immunity",
    "Resistances": "resistance",
    "Weaknesses": "weakness",
    "Weakness": "weakness",
}
# The printed list form, as in a creature's stat block: no sentences, no "plus
# one energy type" choice.
_PROSE = re.compile(r"\.|\bplus\b")
# "resistance 2 to physical and poison, increasing to 5 at 5th level, 10 at 10th
# level, and 15 at 15th level": the sentence form, which is parsed too
_BANDED = re.compile(r"(resistance|weakness) (\d+) to ")
_STEPS = r"(\d+ at \d+th level(?:,? (?:and )?\d+ at \d+th level)*)\.?"
_BANDS = re.compile(_BANDED.pattern + r"([a-z' -]+?), increasing to " + _STEPS)
# "cold 10, and physical 10 (except silver); these resistances increase to 15 at
# 15th level": a printed list whose every value grows
_GROWING_LIST = re.compile(
    r"(.+?)[;.] ([Tt]his|[Tt]hese) (resistance|weakness)(?:e?s)? increases? to " + _STEPS
)
# The energy type is picked with the weapon's, in one choice (PFSRD2-Parser-d6lx)
_WEAPON_ENERGY = re.compile(
    r"(.+), plus one energy type "
    r"\((?:same type as ruinous weapons|the same chosen for ruinous weapons below)\)\."
)
_SWARM_IMMUNITIES = re.compile(
    r"All [a-z ]+ have immunity to ([a-z, ]+)\. They also have the (swarm mind) ability, which "
    r"makes them immune to mental effects that target a specific number of creatures, though they "
    r"are still subject to mental effects that affect all creatures in an area\."
)
_SAVE_BONUS = re.compile(r"\+\d+ status bonus to all saves vs\. [a-z]+")
# An exception, a choice or a second type is not part of a damage type's name
_NOT_A_NAME = re.compile(r"\b(?:except|but|or|and|plus|one|any)\b")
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

    A protection line gets add_item effects carrying the same protection objects
    a creature's stat block has, or stays as text (see _protection_effects).
    Saving Throws gets its bonus and Sanctification a pick of holy, unholy or
    neither; new wording in either fails. Any other label is text only.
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
    if subtype:
        effects = _protection_effects(text, subtype, category)
        if effects:
            change["effects"] = effects
    if label == "Saving Throws":
        change["effects"] = [_save_bonus_effect(plain_text(text))]
    if label == "Sanctification":
        change["effects"] = [_sanctification_effect(text)]
    return change


def _protection_effects(text, subtype, category):
    """The add_item effects of a protection line, or None for one kept as text.

    Read here: a printed list, one that grows at given levels, one with a choice
    of energy (without the choice) and one that names the swarm mind ability. A
    line with the telling words of one of these ("increas", say) that does not
    match it whole fails. Any other sentence is kept as text.
    """
    plain = plain_text(text)
    if _BANDED.match(plain):
        return _banded_effects(plain, subtype, category)
    if "increas" in plain:
        return _growing_list_effects(plain, subtype, category)
    if "have immunity to" in plain:
        match = _SWARM_IMMUNITIES.fullmatch(plain)
        assert match and subtype == "immunity", f"{category}: new wording {plain!r}"
        text = f"{match[1]}, {match[2]}"
    elif "energy type" in plain:
        match = _WEAPON_ENERGY.fullmatch(plain)
        assert match and subtype == "immunity", f"{category}: new wording {plain!r}"
        text = match[1]
    elif _PROSE.search(text):
        return None
    return [add_protection(e, category) for e in _protection_entries(text, subtype)]


def _protection_entries(text, subtype):
    """The protection objects of a printed list, which may end in ", and"."""
    entries = parse_defense_line(text, subtype)
    for entry in entries[1:]:
        entry["name"] = entry["name"].removeprefix("and ")
    for entry in entries:
        assert _ENTRY_NAME.match(entry["name"]), f"{subtype}: unexpected entry {entry}"
        assert not _NOT_A_NAME.search(entry["name"]), f"{subtype}: unexpected entry {entry}"
        assert ("value" in entry) == (subtype != "immunity"), f"{subtype}: {entry}"
    return entries


def _banded_effects(text, subtype, category):
    """One add_item for each protection in each span of creature levels."""
    match = _BANDS.fullmatch(text)
    assert match and match[1] == subtype, f"{category}: new wording {text!r}"
    names = match[3].split(" and ")
    assert not any(_NOT_A_NAME.search(name) for name in names), f"{category}: new wording {text!r}"
    return [
        add_protection(
            build_object("stat_block_section", subtype, name, {"value": value}), category, span
        )
        for name in names
        for span, value in _level_values(int(match[2]), match[4], text)
    ]


def _growing_list_effects(text, subtype, category):
    """As _banded_effects, for a printed list followed by what its values become."""
    match = _GROWING_LIST.fullmatch(text)
    assert match and match[3] == subtype, f"{category}: new wording {text!r}"
    entries = _protection_entries(match[1], subtype)
    assert (match[2].lower() == "this") == (len(entries) == 1), f"{category}: which grow? {text!r}"
    return [
        add_protection({**copy.deepcopy(entry), "value": value}, category, span)
        for entry in entries
        for span, value in _level_values(entry["value"], match[4], text)
    ]


def _level_values(base, steps, text):
    """(level condition, value) for each span of levels, from "10 at 9th level, ..."."""
    steps = [(int(value), int(level)) for value, level in re.findall(r"(\d+) at (\d+)", steps)]
    values = [base, *(value for value, _ in steps)]
    starts = [level for _, level in steps]
    in_order = starts == sorted(set(starts)) and starts[-1] <= MAX_LEVEL
    assert in_order, f"levels out of order in {text!r}"
    assert values == sorted(set(values)), f"values do not increase in {text!r}"
    edges = [MIN_LEVEL, *starts, MAX_LEVEL + 1]
    spans = [level_conditional(low, end - 1) for low, end in itertools.pairwise(edges)]
    return list(zip(spans, values, strict=True))


def _save_bonus_effect(text):
    assert _SAVE_BONUS.fullmatch(text), f"Saving Throws: new wording {text!r}"
    item = build_object("stat_block_section", "modifier", text)
    return add_item("$.defense.saves.modifiers", item)


def _sanctification_effect(text):
    """A pick of holy, unholy or neither: the deity decides, and may not care."""
    plain = plain_text(text)
    assert "gaining the holy or unholy traits" in plain, f"Sanctification: new wording {plain!r}"
    options = [{"name": n, "effects": trait_add_effects(n)} for n in ("Holy", "Unholy")]
    return build_select("$.creature_type.traits", options, plain)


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
            if granted and grants:
                # _level_changes_last would have them read the starting level
                assert not mf.get("adjustments") or not any(
                    "conditional" in e for g in grants for e in g.get("effects", [])
                ), f"{struct['name']}: level steps in a family with a level table"
                mf.setdefault("changes", []).extend(copy.deepcopy(grants))
            _attach(subtype.get("subtypes", []))

    _attach(struct["monster_family"].get("subtypes", []))
    leftover = json.dumps(struct)
    assert (
        "_grants" not in leftover and "_granted" not in leftover
    ), f"{struct['name']}: a grant line was not attached"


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
