import copy
import json
import os
import re
import sys
from contextlib import closing
from pprint import pprint

from bs4 import BeautifulSoup, NavigableString, Tag

import pfsrd2.constants as constants
from pfsrd2 import creature_options
from pfsrd2.ability_dcs import breath_dc_pass
from pfsrd2.ability_enrichment import _walk_abilities, ability_enrichment_pass, prune_usages
from pfsrd2.ability_placement import deterministic_ability_category
from pfsrd2.action import build_action_type, extract_action_type
from pfsrd2.change_extraction import extract_abilities_from_bs, name_sidebar_afflictions
from pfsrd2.corpus_markdown import add_map
from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.life_traits import assert_sorted_traits
from pfsrd2.monster_family import _extract_section_abilities
from pfsrd2.nymphs import ward_abilities_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.enrichment import (
    enrichment_read_only,
    get_enrichment_db_connection,
    upsert_creature_type,
)
from pfsrd2.sql.monster_families import (
    fetch_monster_family_by_aonid,
    fetch_monster_family_by_link,
)
from pfsrd2.sql.spells import fetch_spell_by_aonid
from pfsrd2.sql.traits import (
    EXPECTED_TRAIT_SCHEMA_VERSION,
    fetch_trait_by_name,
    strip_nested_metadata,
)
from pfsrd2.sql.traits import (
    trait_db_pass as universal_trait_db_pass,
)
from pfsrd2.trait import extract_starting_traits, trait_parse
from pfsrd2.uma_usage import uma_usage_pass
from universal.ability import (
    drop_separator,
    is_ability_label,
    parse_ability_from_html,
    stat_heading_pass,
)
from universal.attack import parse_attack_action
from universal.creatures import (
    universal_handle_perception,
    universal_handle_range,
    universal_handle_senses,
    universal_handle_special_senses,
)
from universal.markdown import markdown_pass
from universal.monster_ability import monster_ability_db_pass as universal_monster_ability_db_pass
from universal.spells import (
    check_lists_left_text,
    is_spell_name,
    parse_spell_block,
    split_owned_lists,
    take_spell_blocks,
)
from universal.supersede import supersede_pass, write_unless_superseded
from universal.universal import (
    aon_pass,
    build_object,
    build_objects,
    corpus_pass,
    degree_bolds,
    edition_from_alternate_link,
    edition_pass,
    entity_pass,
    extract_degree_effects,
    extract_link,
    extract_links,
    extract_source,
    game_id_pass,
    get_links,
    handle_alternate_link,
    image_clearance_pass,
    is_action,
    is_trait,
    link_modifiers,
    link_objects,
    link_values,
    parse_universal,
    remove_empty_sections_pass,
    repeats_a_degree,
    restructure_pass,
    sidebar_fields,
    source_edition_override_pass,
    source_pass,
    string_with_modifiers,
    string_with_modifiers_from_string_list,
    test_key_is_value,
    walk,
    walk_sections,
)
from universal.utils import (
    assert_not_defense_line,
    clear_garbage,
    clear_tags,
    collapse_breaks,
    dos_filter,
    extract_modifier,
    extract_pfs_availability,
    extract_pfs_note,
    get_text,
    handle_trait_value,
    is_one_paren_group,
    is_tag_named,
    log_element,
    next_content_sibling,
    normalize_pfs_to_object,
    parens_balanced,
    parse_defense_line,
    parse_section_modifiers,
    parse_section_value,
    plain_text,
    previous_content_sibling,
    rebuilt_split_modifiers,
    split_maintain_parens,
    split_on_tag,
    split_stat_block_line,
    trim_breaks,
)

# TODO: Greater barghest (43), deal with mutations
# TODO: Some creatures have actions that are inlined in text.  Example are the
#       chromatic dragons
# TODO: Handle save critical/failure in offensive abilities (774, Nyogoth)
# TODO: Fix rituals
# TODO: Handle hardness/hp/bt/etc for items
# TODO: Defensive Ability, parse error on 71, Catfolk Pouncer
# TODO: Traits: Need to solve cold iron as precious problem, Monster ID 1550
# TODO: Traits, need to solve or cases on traits, Monster ID 518
# TODO: Bunch of fix []
# TODO: 2206 Fiendish Genesis
# TODO: 643 <i> in Dweomer Leap
# TODO: 146 formatting in Breah Weapon
# TODO: 333
# TODO: I think we might be missing focus points not at the front of spell lists
# TODO: actions in the title bar for sections are probably getting lost
# TODO: Fix Counteflora (518) The toxin's traits are not parsed correctly


def _current_markup_filter(soup, main):
    """Reduce AoN's current page markup to the snapshot's (PFSRD2-Parser-qkqq).

    A snapshot page has no span.monster-page, so it is left untouched."""
    if not main.select_one("span.monster-page"):
        return
    for selector, text in (
        ("h3.print-stat-block", "Print Stat Block"),
        ("div.creature-spellbook-wrapper", "Load Spell Descriptions"),
    ):
        for tag in main.select(selector):
            assert tag.get_text().strip() == text, f"{selector} holds content: {tag}"
            tag.decompose()
    for tag in main.select("span.monster-page, span.hide-on-print, div.monster-family"):
        tag.unwrap()
    dos_filter(soup, main)
    # A snapshot page writes "HP 350, regeneration 40 (deactivated by fire)".
    for bold in main.find_all("b", string="Regeneration"):
        if isinstance(bold.previous_sibling, NavigableString) and bold.previous_sibling.endswith(
            ", "
        ):
            bold.replace_with("regeneration")


_SPOILER_WARNING = re.compile(
    r"Warning - this sidebar contains spoilers for the [^.]+ adventure path\."
)


def _drop_spoiler_warnings(main):
    """Drop AoN's spoiler line after a sidebar heading (PFSRD2-Parser-8n3f).

    It is AoN's, not print's, and as a bold line it split the sidebar's text
    off into an offensive action, leaving the sidebar empty.
    """
    for b in main.find_all("b"):
        if not _SPOILER_WARNING.fullmatch(get_text(b).strip()):
            continue
        heading = previous_content_sibling(b)
        assert getattr(heading, "name", None) == "h3" and heading.find(
            "img", alt=re.compile("^Sidebar")
        ), f"Spoiler warning not right after a sidebar heading: {b}"
        nxt = next_content_sibling(b)
        if getattr(nxt, "name", None) == "br":
            nxt.decompose()
        b.decompose()


def _content_filter(soup):
    """Remove navigation elements before <hr> and unwrap the content span."""
    main = soup.find(id="main")
    if not main:
        return
    hr = main.find("hr", recursive=False)
    if hr:
        for sibling in list(hr.previous_siblings):
            sibling.extract()
        hr.extract()
    # Remove remaining top-level <hr> tags (content dividers) without removing siblings
    for hr in main.find_all("hr", recursive=False):
        hr.extract()
    _current_markup_filter(soup, main)
    _drop_spoiler_warnings(main)
    for span in main.find_all("span", recursive=False):
        if span.find("h1"):
            span.unwrap()
            break
    # An action glyph nested in a link parses silently: the link's name takes
    # the glyph text and the ability loses its action (PFSRD2-Parser-nq5j).
    nested = main.select("a span.action")
    assert not nested, f"Action glyph inside a link: {nested[0].parent}"


def _name_bold_check(soup, page):
    """Fail on an ability whose name's bold holds more than the name (PFSRD2-Parser-ze8h).

    The stat block split takes the whole bold as the name, so a label and its
    text inside it ("<b>Crumble [reaction] <b>Trigger</b> The ...</b>") are lost
    from their own fields. Where the name ends is a guess: fix the HTML. A name
    bolded twice is harmless.
    """

    def _is_glyph(tag):
        return isinstance(tag, Tag) and is_action(tag)

    def _name(bold):
        texts = (s for s in bold.find_all(string=True) if not s.find_parent(_is_glyph))
        return " ".join("".join(texts).split())

    for bold in soup.find_all("b"):
        name = _name(bold)
        for inner in bold.find_all("b"):
            assert _name(inner) in ("", name), f"{page}: a bold inside a longer bold: {name!r}"
        glyph = bold.find(_is_glyph)
        after = "".join(s.get_text() for s in glyph.next_siblings).strip() if glyph else ""
        assert not after, f"{page}: text after the action glyph in a bold: {name!r}"
        text = bold.next_sibling
        while text and (_is_glyph(text) or not text.get_text().strip()):
            text = text.next_sibling
        # "Success" and "Stage 1" head their own text, which may open on any word
        assert (
            is_ability_label(name)
            or not isinstance(text, NavigableString)
            or not re.match(r"\s*Effect\s", text)
        ), f"{page}: an unbolded Effect right after a bold: {name!r}"


# An action glyph typed as text. AoN prints "[reaction]" inside its action
# span, so in an ability name it means the glyph markup broke. Glyph words
# only: bracketed names such as "[Magical Tradition]" are legitimate.
_ACTION_GLYPH_RE = re.compile(r"\[(reaction|free-action|one-action|two-actions|three-actions)")


_ABILITY_SUBTYPES = {"ability", "mythic_ability", "mythic_activation"}


def _is_ability(obj):
    return isinstance(obj, dict) and obj.get("subtype") in _ABILITY_SUBTYPES


def action_glyph_pass(struct):
    """Fail on an ability whose name swallowed an action glyph or whose text is a lone ']'."""

    def _check(ability, _parent):
        name = ability.get("name", "")
        assert not _ACTION_GLYPH_RE.search(name), f"Action glyph in ability name: {name}"
        assert ability.get("text", "").strip() != "]", f"Ability text is a lone ']': {name}"

    walk(struct, _is_ability, _check)


def label_name_pass(struct):
    """Fail on an ability named after a label ("Success", "Stage 2"): its text
    belongs to the ability printed above it (PFSRD2-Parser-l8r5)."""

    def _check(ability, _parent):
        name = ability.get("name", "")
        assert not is_ability_label(name), f"Ability named after a label: {name}"

    walk(struct, _is_ability, _check)


_ADDON_LEAK_FIELDS = ("trigger", "requirement", "frequency", "prerequisite")
_UNBOLDED_EFFECT_RE = re.compile(r";\s*Effect\s+")
_UNBOLDED_LABEL_RE = re.compile(r";\s*(?:Effect|Trigger|Requirements?|Frequency)\s+\w")


_OPENS_ON_LABEL_RE = re.compile(r"\W*(Effect|Trigger|Requirements?|Frequency|Cost|Saving Throw)\s")


def unbolded_label_pass(struct, page):
    """Fail on an ability whose text opens on a label (PFSRD2-Parser-pc08).

    AoN printed "Trigger" without its bold, so the fields stay in the text.
    Fix the HTML: only the page tells a label from a word.
    """

    def _check(ability, _parent):
        label = _OPENS_ON_LABEL_RE.match(ability.get("text", ""))
        assert (
            not label
        ), f"{page}: {ability.get('name')!r} text opens on an unbolded {label[1]}: {label.string!r}"

    walk(struct, _is_ability, _check)


def unbolded_effect_pass(struct):
    """Move an unbolded '; Effect <text>' out of an addon field into effect.

    AoN often prints 'Trigger X; Effect Y' with only the first label bolded, so
    the bold-label split leaves the effect inside the previous addon field.
    """

    def _split(ability, _parent):
        for field in _ADDON_LEAK_FIELDS:
            value = ability.get(field)
            if not isinstance(value, str):
                continue
            before, *after = _UNBOLDED_EFFECT_RE.split(value, maxsplit=1)
            if after:
                assert "effect" not in ability, f"Two effects on {ability['name']}"
                ability[field] = before.strip()
                ability["effect"] = after[0]
        for field in (*_ADDON_LEAK_FIELDS, "effect"):
            value = ability.get(field)
            assert not (
                isinstance(value, str) and _UNBOLDED_LABEL_RE.search(value)
            ), f"Unbolded addon label in {ability['name']} {field}: {value}"

    walk(struct, _is_ability, _split)


def parse_creature(filename, options):
    # A dryrun (so every corpus conversion) never writes the enrichment store
    with enrichment_read_only(options.dryrun):
        return _parse_creature(filename, options)


def _parse_creature(filename, options):
    basename = os.path.basename(filename)
    if not options.stdout:
        sys.stderr.write(f"{basename}\n")
    struct = _sourced_struct(filename, options.subtype)
    newer = supersede_pass(struct, filename, lambda path: _sourced_struct(path, options.subtype))
    # A superseded page is still parsed and validated, but its game-id never
    # ships, so none of its enrichment rows may stay in the store.
    with enrichment_read_only(bool(newer)):
        _finish_creature(struct, options)
    _write_unless_superseded(struct, options, basename, newer)
    return struct


def _finish_creature(struct, options):
    sidebar_pass(struct)
    elite_pass(struct)
    index_pass(struct, find_stat_block(struct))
    corpus_pass(struct, options)
    restructure_pass(struct, "stat_block", find_stat_block)
    spell_link_edition_pass(struct)
    # md5("{source}: {page}: {name}") from sources[0], as every game object.
    # A corpus block cites the AoN source name, so it shares the id of the
    # same creature on AoN (PFSRD2-Parser-odnx).
    game_id_pass(struct)
    recall_knowledge_pass(struct)
    trait_pass(struct)
    creature_type_db_pass(struct)
    ward_abilities_pass(struct)
    stub_body_pass(struct)
    creature_options.stash_family_sources(struct)
    # Drops the page's copy of the family, which the family parser has checked.
    monster_family_db_pass(struct)
    empty_sidebar_pass(struct)
    sidebar_spells_pass(struct)
    sidebar_abilities_pass(struct)
    section_pass(struct)
    universal_trait_db_pass(struct, pre_process=_creature_trait_pre_process)

    universal_monster_ability_db_pass(struct, fxn_handle_trait_template=_handle_trait_template)
    ability_enrichment_pass(struct)
    breath_dc_pass(struct)
    license_pass(
        struct,
        fallback=getattr(options, "license_sections", None),
        orc=getattr(options, "orc", None),
    )
    license_consolidation_pass(struct)
    action_glyph_pass(struct)
    label_name_pass(struct)
    # not the family's text: its unparsed spell lists are PFSRD2-Parser-dxep.1
    stat_heading_pass({k: v for k, v in struct["stat_block"].items() if k != "creature_type"})
    markdown_pass(struct, struct["name"], "", fxn_valid_tags=markdown_valid_set)
    uma_usage_pass(struct, _walk_abilities)
    remove_empty_sections_pass(struct)
    if "sections" not in struct:
        struct["sections"] = []
    image_clearance_pass(struct, "creature")
    creature_options.options_pass(struct)
    # An option's trait comes from the trait DB with its license, to merge as the record's.
    license_consolidation_pass(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.4
        validate_against_schema(struct, "creature.schema.json")


def _write_unless_superseded(struct, options, basename, newer):
    write_unless_superseded(struct, options, basename, newer, struct["game-obj"])
    if not options.dryrun and not newer:
        prune_usages(struct)


def _sourced_struct(filename, subtype):
    """The passes up to a struct with its sources: enough to date a page."""
    pfs_found = []

    # Off the whole page, so no icon is missed; taking it out keeps it out of the text
    def _take_pfs_icon(soup):
        pfs_found.append(extract_pfs_availability(soup))

    details = parse_universal(
        filename,
        subtitle_text=True,
        max_title=4,
        cssclass="main",
        pre_filters=[
            _take_pfs_icon,
            _content_filter,
            lambda soup: _name_bold_check(soup, os.path.basename(filename)),
        ],
    )
    (availability,) = pfs_found
    details = entity_pass(details)
    details = [d for d in details if not (isinstance(d, str) and not d.strip())]
    alternate_link = handle_alternate_link(details)
    edition = edition_pass(details)
    struct = restructure_creature_pass(details, subtype, edition, availability)
    if alternate_link:
        struct["alternate_link"] = alternate_link
        # Use alternate_link to correct edition if available
        alt_edition = edition_from_alternate_link(struct)
        if alt_edition:
            struct["edition"] = alt_edition
    # TODO Deal with remaining sections
    # assert len(details) == 0, details
    aon_pass(struct, os.path.basename(filename))
    creature_stat_block_pass(struct)
    unbolded_label_pass(struct, os.path.basename(filename))
    unbolded_effect_pass(struct)
    source_pass(struct, find_stat_block)
    source_edition_override_pass(struct)
    return struct


def sidebar_abilities_pass(struct):
    """Parse the ability blocks a sidebar prints into its abilities (PFSRD2-Parser-h3yf).

    The text keeps them: the apps show a sidebar's text, not its abilities.
    A sidebar with any bold, other than a colon label, that is not an ability
    block (a spell rank, a vehicle's Crew, a deity's Edicts) is a list, and
    keeps only its text. Sections the option table names go to
    _take_option_source instead.
    """

    def _take(section, _parent):
        bs = BeautifulSoup(section.get("text", ""), "html.parser")
        blocks = [a for a in extract_abilities_from_bs(bs) or [] if not _is_label(a)]
        if blocks and all(map(_is_ability_block, blocks)):
            name_sidebar_afflictions(blocks, section)
            section["abilities"] = blocks

    sources = creature_options.option_sections(struct)
    walk(struct["sections"], lambda s: _is_sidebar(s) and id(s) not in sources, _take)
    printed = creature_options.printed_names(struct.get("aonid"))
    prose = creature_options.PROSE_LABELS.get(struct.get("aonid"), set())
    bolds = {
        get_text(b).strip().rstrip(":").strip()
        for section in sources.values()
        for b in BeautifulSoup(section.get("text", ""), "html.parser").find_all("b")
    }
    missing = sorted(set(prose) - bolds)
    assert not missing, f"PROSE_LABELS {missing} are not printed in the option's sections"
    for section in sources.values():
        _take_option_source(section, printed, prose)
    # A family block's text is the page's copy, which the family record carries.
    for block in creature_options.family_blocks(struct):
        block.pop("text")


def _take_option_source(section, printed, prose=frozenset()):
    """Parse a section the option table names: its Strikes, then its abilities.

    The table decides the page, so h3yf's guards for sidebars of unknown shape
    don't apply. A colon label ("**Gentleman's Guise**:" on 5064) heads prose
    if `prose` lists it, an ability if the table names it (`printed`), and
    fails the parse otherwise: Bestiary 2 prints its glitches as
    "**Dulled Blades:**", and AoN puts that colon after the bold.
    """
    bs = BeautifulSoup(section.get("text", ""), "html.parser")
    strikes = [
        _option_strike(b) for b in bs.find_all("b") if get_text(b).strip() in ("Melee", "Ranged")
    ]
    if strikes:
        section["option_strikes"] = strikes
    blocks = []
    for block in extract_abilities_from_bs(bs) or []:
        if _is_label(block):
            block["name"] = block["name"].rstrip(":").strip()
            if block["name"] in prose:
                continue
            assert (
                block["name"] in printed
            ), f"{section['name']}: label {block['name']!r} is in neither TABLE nor PROSE_LABELS"
            if block.get("text", "").startswith(":"):
                block["text"] = block["text"][1:].strip()
        blocks.append(block)
    assert all(map(_is_ability_block, blocks)), f"{section['name']}: {blocks}"
    if blocks:
        name_sidebar_afflictions(blocks, section)
        section["abilities"] = blocks


def _option_strike(b):
    """A Strike printed in an option's section, parsed as the stat block's are.

    The sidebar prints no multiple attack penalty, so it is added as for a
    corpus Strike (Core Rulebook, Multiple Attack Penalty). The line is taken
    out of the soup, so the abilities after it parse on their own.
    """
    nodes = [b]
    node = b.next_sibling
    while node is not None and getattr(node, "name", None) != "br":
        nodes.append(node)
        node = node.next_sibling
    if node is not None:
        nodes.append(node)
    line = re.sub(r"\s+", " ", "".join(str(n) for n in nodes if getattr(n, "name", None) != "br"))
    line = re.sub(r"<b> *(Melee|Ranged|Damage|Effect) *</b>", r"<b>\1</b>", line).strip()
    # An action icon after the bold ("<b>Melee</b><span ...>[one-action]</span> flare"),
    # spaced as add_map reads a corpus Strike.
    line = re.sub(r"</b> *(<span[^>]*>[^<]*</span>) *", r"</b> \1 ", line, count=1)
    for n in nodes:
        n.extract()
    # The page's links are already game-obj links; add_map writes an href one.
    line = add_map(line).replace('<a href="Rules.aspx?ID=322">', '<a aonid="322" game-obj="Rules">')
    assert "href=" not in line, f"add_map's link was not rewritten: {line}"
    soup = BeautifulSoup(line, "html.parser")
    name = get_text(soup.b).strip()
    soup.b.extract()
    section = {"name": name, "text": str(soup).strip(), "sections": []}
    return process_offensive_action(section, None)


def _is_label(ability):
    """ "<b>Gentleman's Guise</b>: ..." labels the prose after it."""
    return ability["name"].endswith(":") or ability.get("text", "").startswith(":")


# What the extractor gives a bare bold; any other key is a field the block prints.
_BARE_BOLD_KEYS = {"type", "subtype", "name", "ability_type", "text", "link"}


def _is_ability_block(ability):
    """A printed ability's text starts a sentence, or it has no text but its fields.

    "<b>Spring horai</b> have ...", "<b>5th</b> <i>fireball</i>" and
    "<b>Space</b> 100 feet long" are not abilities.
    """
    text = ability.get("text", "")
    if text:
        return text[0].isupper()
    return bool(ability.keys() - _BARE_BOLD_KEYS)


_is_sidebar = test_key_is_value("subtype", "sidebar")


def sidebar_spells_pass(struct):
    """Take the spell lists printed in sidebars out of the text (PFSRD2-Parser-dxep.1).

    A list with an owner over it becomes a subsection named for the owner, as a
    monster family prints them; any other list is the section's own.
    """

    def _take(section):
        for sub in section["sections"]:
            _take(sub)
        bs = BeautifulSoup(section.get("text", ""), "html.parser")
        owned = split_owned_lists(bs)
        spells = take_spell_blocks(bs)
        if not owned and not spells:
            return
        section["text"] = collapse_breaks(trim_breaks(str(bs)))
        if spells:
            section["spells"] = spells
        if owned:
            stray = spells or bs.find("b")
            assert not stray, f"{section['name']}: a label with no owner: {bs}"
            section["sections"][:0] = [_owner_section(name, soup) for name, soup in owned]

    for section in struct["sections"]:
        _take(section)
    check_lists_left_text(struct["sections"])


def _owner_section(name, soup):
    spells = take_spell_blocks(soup)
    assert not soup.find("b"), f"{name}: a label that is no list: {soup}"
    return {
        "type": "section",
        "name": name,
        "text": collapse_breaks(trim_breaks(str(soup))),
        "spells": spells,
        "sections": [],
    }


def section_pass(struct):
    def _handle_front_spans(section):
        def _handle_action(section, tag):
            action = build_action_type(tag)
            assert action, tag
            section["action_type"] = action
            tag.decompose()

        def _handle_trait(section, tag):
            trait = trait_parse(tag)
            assert trait, tag
            section.setdefault("traits", []).append(trait)
            tag.decompose()

        def _tag_is_action(tag):
            assert "class" in tag.attrs, tag
            tag_class = tag["class"]
            return "action" in tag_class

        def _tag_is_trait(tag):
            assert "class" in tag.attrs, tag
            tag_class = tag["class"]
            if "trait" in tag_class:
                return True
            return "traitrare" in tag_class

        if "text" in section:
            bs = BeautifulSoup(section["text"].strip(), "html.parser")
            children = list(bs.children)
            while children and is_tag_named(children[0], ["span"]):
                tag = children.pop(0)
                if _tag_is_action(tag):
                    _handle_action(section, tag)
                elif _tag_is_trait(tag):
                    _handle_trait(section, tag)
                else:
                    raise AssertionError(tag)
            section["text"] = str(bs)

    def _handle_called_actions(section):
        def _handle_title(called_action):
            bs = BeautifulSoup(called_action["text"].strip(), "html.parser")
            title = bs.find("h3").extract()
            called_action["links"] = get_links(title, unwrap=True)
            called_action["name"] = get_text(title).strip()
            called_action["text"] = str(bs).strip()

        def _handle_requirements(called_action):
            parts = split_on_tag(called_action["text"], "hr")
            if len(parts) == 1:
                return
            assert len(parts) == 2, parts
            head, text = parts
            bs = BeautifulSoup(head.strip(), "html.parser")
            children = list(bs.children)
            while children and is_tag_named(children[0], ["br", "hr"]):
                children.pop(0).decompose()
            called_action["text"] = text.strip() + "<br>" + str(bs).strip()

        def _handle_links(called_action):
            bs = BeautifulSoup(called_action["text"].strip(), "html.parser")
            links = get_links(bs, unwrap=True)
            called_action["text"] = str(bs)
            called_action.setdefault("links", []).extend(links)

        def _handle_addons(called_action):
            bs = BeautifulSoup(called_action["text"].strip(), "html.parser")
            children = list(bs)
            addons = {}
            current = None
            parts = []
            addon_names = constants.CREATURE_ABILITY_ADDON_NAMES
            while len(children) > 0:
                child = children.pop(0)
                if child.name == "b":
                    current = get_text(child).strip()
                    if current == "Requirements":
                        current = "Requirement"
                elif current:
                    assert current in addon_names, f"{current}, {addon_names}"
                    addon_text = str(child)
                    if addon_text.strip().endswith(";"):
                        addon_text = addon_text.rstrip()[:-1]
                    addons.setdefault(current.lower().replace(" ", "_"), []).append(addon_text)
                else:
                    parts.append(str(child))
            for k, v in addons.items():
                if k == "range":
                    assert len(v) == 1, f"Malformed range: {v}"
                    called_action["range"] = universal_handle_range(v[0])
                else:
                    called_action[k] = clear_garbage(v)
            if len(parts) > 0:
                called_action["text"] = clear_garbage(parts)

        if "text" not in section:
            return
        bs = BeautifulSoup(section["text"].strip(), "html.parser")
        content = bs.findAll("div", {"class": "calledAction"})
        for c in content:
            action = c.extract()
            section["text"] = str(bs)
            called_action = {
                "type": "stat_block_section",
                "subtype": "ability",
                "ability_type": "called",
            }
            called_action["text"] = "".join([str(c) for c in action.contents])
            _handle_title(called_action)
            _handle_front_spans(called_action)
            _handle_source(called_action)
            _handle_links(called_action)
            _handle_requirements(called_action)
            _handle_addons(called_action)
            _clear_garbage(called_action)
            section.setdefault("abilities", []).append(called_action)

    def _fix_name(section):
        bs = BeautifulSoup(str(section["name"]), "html.parser")
        section["name"] = get_text(bs).strip()

    def _clear_links(section):
        text = section.setdefault("text", "")
        links = section.setdefault("links", [])
        bs = BeautifulSoup(text, "html.parser")
        while bs.a:
            _, link = extract_link(bs.a)
            links.append(link)
            bs.a.unwrap()
        section["text"] = str(bs)
        if len(links) == 0:
            del section["links"]

    def _handle_source(section):
        if "text" in section:
            bs = BeautifulSoup(section["text"].strip(), "html.parser")
            children = list(bs.children)
            while children and is_tag_named(children[0], ["br", "hr"]):
                children.pop(0).decompose()
            if children:
                children = [c for c in children if str(c).strip() != ""]
                if type(children[0]) != Tag:
                    return
                if get_text(children[0]).strip() == "Source":
                    children.pop(0).decompose()
                    a = children.pop(0)
                    source = extract_source(a)
                    a.decompose()
                    section["sources"] = [source]
            section["text"] = str(bs)

    def _clear_garbage(section):
        if "text" in section:
            if section["text"] == "":
                del section["text"]
                return
            section["text"] = clear_garbage(section["text"])

    def _scan_section(section):
        _fix_name(section)
        _handle_front_spans(section)
        _handle_called_actions(section)
        _handle_source(section)
        _clear_links(section)
        _clear_garbage(section)
        for s in section["sections"]:
            _scan_section(s)

    for section in struct["sections"]:
        _scan_section(section)


def markdown_valid_set(struct, name, path, validset):
    # I wish there was a more nuanced way to do this, but there are too many
    # Errors where an action is skipped
    spans_allowed = constants.CREATURE_SPANS_ALLOWED
    if name in spans_allowed:
        validset.add("span")
    if struct.get("type") == "section" and struct.get("abilities"):
        validset.add("span")
    # Mythic creatures with ul/li sub-abilities in Mythic Power
    ul_allowed = constants.CREATURE_UL_ALLOWED
    if name in ul_allowed:
        validset.add("ul")
        validset.add("li")
    # Building-block creatures with tables in ability descriptions
    table_allowed = constants.CREATURE_TABLE_ALLOWED
    if name in table_allowed:
        validset.add("table")
        validset.add("tr")
        validset.add("td")
    # Some creatures have non-standard links (URL parameters instead of game-obj)
    links_allowed = constants.CREATURE_LINKS_ALLOWED
    if name in links_allowed:
        validset.add("a")


_CREATURE_PREFIX_TRAITS = ["versatile", "reload", "precious", "attached", "modular"]


def _creature_handle_value(trait):
    """Creature traits split on a numeric value or one of the known prefixes."""
    handle_trait_value(trait, prefix_traits=_CREATURE_PREFIX_TRAITS)


def _creature_handle_alignment(trait, parent, curs):
    """Split alignment abbreviations (e.g. 'CG') into individual alignment traits."""
    index = parent.index(trait)
    parent.remove(trait)
    parts = trait["name"].split(" ")
    for part in parts:
        data = fetch_trait_by_name(curs, part)
        assert data, f"Trait '{part}' not found in database"
        db_trait = json.loads(data["trait"])
        trait_classes = set(trait.get("classes", []))
        db_trait_classes = set(db_trait.get("classes", []))
        db_trait["classes"] = sorted(trait_classes | db_trait_classes)
        if "aonid" in db_trait:
            del db_trait["aonid"]
        strip_nested_metadata(db_trait, EXPECTED_TRAIT_SCHEMA_VERSION)
        parent.insert(index, db_trait)
        index += 1


def _creature_trait_pre_process(trait, parent, curs):
    """Pre-process creature traits: extract values and handle alignment splitting."""
    if trait.pop("unlinked", False):  # name-only by a corpus ledger entry
        return True
    _creature_handle_value(trait)
    if "alignment" in trait.get("classes", []) and trait["name"] != "No Alignment":
        _creature_handle_alignment(trait, parent, curs)
        return True
    return False


# Fields that make an ability more than its name.
_ABILITY_BODY_FIELDS = (
    "text",
    "trigger",
    "effect",
    "requirement",
    "frequency",
    "prerequisite",
    "duration",
    "critical_success",
    "success",
    "failure",
    "critical_failure",
    "cost",
    "range",
    "damage",
    "saving_throw",
    "affliction",
    "spell",
    "area",
)
_STUB_SKIP_FIELDS = {"type", "subtype", "ability_type", "name"}


def _has_body(ability):
    return any(ability.get(field) for field in _ABILITY_BODY_FIELDS)


# Where a stat block prints an ability with its body. The HP line and the
# languages line print only a name, with the body elsewhere in the stat block.
_STUB_CATEGORIES = {"automatic", "reactive", "interaction", "offensive"}


def _is_reference(ability):
    """A name whose body lives on a linked page."""
    return bool(ability.get("link") or ability.get("links"))


def _inline_family_bodies(struct, family_name, names):
    """Abilities, listed by lowercased name, from the family block printed on this page.

    Only subsections that bold one of names are parsed: the rest of the block
    is the family's business, and the family parser validates it.
    """
    alternatives = "|".join(map(re.escape, names))
    bolded = re.compile(rf"<b>\s*(?:{alternatives})\s*</b>")
    sections = []

    def gather(section):
        if bolded.search(section.get("text", "")):
            sections.append({"text": section["text"]})
        for sub in section.get("sections", []):
            gather(sub)

    for section in struct.get("sections", []):
        if get_text(BeautifulSoup(section["name"], "html.parser")) == family_name:
            gather(section)
    _extract_section_abilities({"sections": sections})
    bodies = {}
    for section in sections:
        for ability in section.get("abilities", []):
            bodies.setdefault(ability["name"].lower(), []).append(ability)
    return bodies


def _fill_stub(stub, body):
    """Copy body fields the stub lacks; a field both carry must agree."""
    for key, value in body.items():
        if key in _STUB_SKIP_FIELDS:
            continue
        if key == "traits" and key in stub:
            # Same page, two link IDs for one trait (Create Servitor: divine 48
            # and 579); trait_db_pass resolves traits by name.
            mine, theirs = ([t["name"] for t in ts] for ts in (stub[key], value))
            assert mine == theirs, f"{stub['name']}: stub traits {mine} != {theirs}"
        elif key in stub:
            assert stub[key] == value, f"{stub['name']}: stub {key} {stub[key]!r} != {value!r}"
        else:
            stub[key] = copy.deepcopy(value)


def _defense_list(ability):
    """automatic_abilities or reactive_abilities, setting a reactive ability's type.

    The books' stat block anatomy (Bestiary 1, Monster Core) lists Reactive
    Abilities apart from Automatic Abilities: "free actions or reactions that
    are usually triggered when it's not the creature's turn". What the ability
    is decides its place, not whether its glyph sits in the title or the
    description (PFSRD2-Parser-m2bo).
    """
    # A reaction, or a free action with a trigger: the enrichment rule, shared.
    if deterministic_ability_category(ability) == "reactive":
        ability["ability_type"] = "reactive"
        return "reactive_abilities"
    return "automatic_abilities"


def stub_body_pass(struct):
    """Give stat-block ability stubs the body printed in this page's family block.

    A stat block can print just an ability's name and glyph (Shadow Escape on
    Strigoi Progenitor) when the family block on the same page holds the text.
    The DB family is never used: the body must come from this page.
    """
    sb = struct["stat_block"]
    family = sb.get("creature_type", {}).get("family")
    if not family:
        return
    stubs = [
        a
        for category, a in _walk_abilities(struct)
        if category in _STUB_CATEGORIES and not _has_body(a) and not _is_reference(a)
    ]
    if not stubs:
        return
    bodies = _inline_family_bodies(struct, family["name"], [a["name"] for a in stubs])
    for stub in stubs:
        found = bodies.get(stub["name"].lower())
        if found:
            assert len(found) == 1, f"{stub['name']}: {len(found)} bodies in the family block"
            _fill_stub(stub, found[0])
    defense = sb.get("defense", {})
    automatic = defense.get("automatic_abilities", [])
    for ability in list(automatic):
        key = _defense_list(ability)
        if key != "automatic_abilities":
            automatic.remove(ability)
            defense.setdefault(key, []).append(ability)
    if "automatic_abilities" in defense and not automatic:
        del defense["automatic_abilities"]


def _spell_list_links(obj):
    spells = []
    walk(obj, test_key_is_value("subtype", "spell"), lambda spell, _parent: spells.append(spell))
    return [l for s in spells for l in s.get("links", []) if l["game-obj"] == "Spells"]


def spell_link_edition_pass(struct):
    """Point a remastered creature's spell-list links at remastered spells.

    AoN often links a remastered stat block's spells to the legacy page (heal
    148, not 1554). The legacy spell's alternate_link names its remastered
    counterpart; a legacy spell without one keeps its link. A legacy creature
    keeps what AoN prints (PFSRD2-Parser-dzgy).
    """
    if struct["edition"] != "remastered":
        return
    links = _spell_list_links(struct["stat_block"])
    if not links:
        return
    with closing(get_db_connection(get_db_path("pfsrd2.db"))) as conn:
        curs = conn.cursor()
        for link in links:
            spell = fetch_spell_by_aonid(curs, link["aonid"])
            assert (
                spell
            ), f"Spell {link['aonid']} ({link['name']}) not in pfsrd2.db: run pf2_spell_load"
            if spell["edition"] == "legacy" and spell["alternate_aonid"]:
                link["aonid"] = spell["alternate_aonid"]


def monster_family_db_pass(struct):
    """Replace minimal family reference with full DB-loaded family object.

    The creature_type.family field already has the family name + link with
    aonid (set by creature_stat_block_pass). We use that aonid to look up
    the full family from the DB and replace the minimal reference.

    Edition matching: prefers the family edition that matches the creature's
    edition, falling back to the other edition if not available.
    """
    sections = struct.get("sections") or []
    marked = [s for s in sections if FAMILY_SECTION_MARK in s]
    assert len(marked) <= 1, f"More than one family section: {[s['name'] for s in marked]}"
    marked_aonids = [s.pop(FAMILY_SECTION_MARK) for s in marked]
    sb = struct.get("stat_block")
    if not sb:
        return
    ct = sb.get("creature_type")
    if not ct or "family" not in ct:
        return
    family_ref = ct["family"]
    link = family_ref.get("link", {})
    aonid = link.get("aonid")
    if not aonid:
        return
    db_path = get_db_path("pfsrd2.db")
    with get_db_connection(db_path) as conn:
        curs = conn.cursor()
        family = _fetch_edition_matched_family(curs, struct, aonid)
    if not family:
        assert not marked, f"Family {aonid} has a section on the page but is not in pfsrd2.db"
        return
    family.pop("schema_version", None)
    if "link" not in family:
        family["link"] = link
    ct["family"] = family
    if marked:
        assert marked_aonids[0] == aonid, f"Family section {marked_aonids[0]} is not family {aonid}"
        struct["sections"] = [s for s in sections if s is not marked[0]]


# Set by restructure_creature_pass. A creature named like its family (Troll) has
# its own description under the same name (PFSRD2-Parser-9p45).
FAMILY_SECTION_MARK = "_family_section_aonid"


def _mark_family_section(section):
    bs = BeautifulSoup(str(section.get("name", "")), "html.parser")
    links = bs.find_all("a")
    if (
        len(links) == 1
        and links[0].get("game-obj") == "MonsterFamilies"
        and get_text(bs).strip() == get_text(links[0]).strip()
    ):
        section[FAMILY_SECTION_MARK] = int(links[0]["aonid"])


def _fetch_edition_matched_family(curs, struct, aonid):
    """Fetch family from DB, preferring edition match with fallback."""
    row = fetch_monster_family_by_aonid(curs, aonid)
    if not row:
        return None
    family = json.loads(row["monster_family"])
    creature_edition = struct.get("edition")
    family_edition = family.get("edition")
    if not creature_edition or family_edition == creature_edition:
        return family
    family_id = row["monster_family_id"]
    kwargs = {}
    if family_edition == "legacy":
        kwargs["legacy_monster_family_id"] = family_id
    else:
        kwargs["remastered_monster_family_id"] = family_id
    linked_row = fetch_monster_family_by_link(curs, **kwargs)
    if linked_row:
        return json.loads(linked_row["monster_family"])
    return family


def _get_magical_tradition_trait(curs, ability):
    """Get the magical tradition trait for a creature's ability.

    Checks if the creature's ability already has a tradition trait
    (Arcane, Divine, Occult, Primal). If not, returns a generic
    [Magical Tradition] placeholder trait from the DB.
    """
    if "traits" in ability:
        for trait in ability["traits"]:
            if trait["name"] in ["Arcane", "Divine", "Occult", "Primal"]:
                return trait
    data = fetch_trait_by_name(curs, "[Magical Tradition]")
    assert data is not None, "Required trait '[Magical Tradition]' not found in database"
    return json.loads(data["trait"])


def _handle_trait_template(curs, ability, db_ability):
    """Substitute trait templates in a UMA's DB record with actual traits.

    Called by monster_ability_db_pass via fxn_handle_trait_template callback.
    Currently handles the [Magical Tradition] template used by spellcasting UMAs.
    """
    if "traits" not in db_ability:
        return
    deltrait = None
    for trait in db_ability["traits"]:
        if trait["type"] == "trait_template":
            deltrait = trait
    if not deltrait:
        return

    db_ability["traits"].remove(deltrait)
    if deltrait["name"] == "magical tradition":
        newtrait = _get_magical_tradition_trait(curs, ability)
        db_ability["traits"].append(newtrait)
        return
    assert False, f"Unknown trait template: {deltrait['name']}"


def restructure_creature_pass(details, subtype, edition, availability):
    def _fix_name(sb):
        bs = BeautifulSoup(str(sb["name"]), "html.parser")
        sb["name"] = get_text(bs).strip()

    sb = None
    rest = []
    for obj in details:
        if sb is None and "subname" in obj and obj["subname"].startswith("Creature"):
            assert not sb
            sb = obj
        else:
            rest.append(obj)
    _fix_name(sb)
    top = {"name": sb["name"], "type": subtype, "sections": [sb]}
    level = int(sb["subname"].split(" ")[1])
    sb["creature_type"] = {
        "name": "creature_type",
        "type": "stat_block_section",
        "subtype": "creature_type",
        "level": level,
    }
    sb["type"] = "stat_block"
    del sb["subname"]

    for obj in rest:
        _mark_family_section(obj)
    top["pfs"] = availability or "Not listed"

    # Extract PFS Note (only one section should have it)
    for obj in rest:
        if "text" in obj:
            bs = BeautifulSoup(obj["text"], "html.parser")
            extract_pfs_note(bs, top)
            obj["text"] = str(bs)
            if isinstance(top["pfs"], dict):
                break  # Note found and extracted, stop looking

    normalize_pfs_to_object(top)

    top["sections"].extend(rest)
    top["edition"] = edition
    return top


def find_stat_block(struct):
    for s in struct["sections"]:
        if s["type"] == "stat_block":
            return s
    for s in struct["sections"]:
        return creature_stat_block_pass(s)


def trait_pass(struct):
    sb = struct["stat_block"]
    traits = sb["creature_type"]["traits"]
    for trait in traits:
        consumed = False
        if "alignment" in trait["classes"]:
            sb["creature_type"]["alignment"] = trait["name"]
            consumed = True
        if "size" in trait["classes"]:
            sb["creature_type"]["size"] = trait["name"]
            consumed = True
        if "creature_type" in trait["classes"]:
            ctlist = sb["creature_type"].setdefault("creature_types", [])
            ctlist.append(trait["name"])
            consumed = True
        if trait["name"] in ["Common", "Uncommon", "Rare", "Unique"]:
            sb["creature_type"]["rarity"] = trait["name"]
            consumed = True
        if "trait" in trait["classes"]:
            ctlist = sb["creature_type"].setdefault("creature_types", [])
            ctlist.append(trait["name"])
            trait["classes"].remove("trait")
            trait["classes"].append("monsters")
            consumed = True
        if not consumed:
            raise AssertionError(f"Trait not consumed: {trait}")

    if "rarity" not in sb["creature_type"]:
        sb["creature_type"]["rarity"] = "Common"
    if "creature_types" not in sb["creature_type"]:
        raise AssertionError("Has no creature types")
    assert_sorted_traits(sb["creature_type"]["creature_types"])
    if "size" not in sb["creature_type"]:
        raise AssertionError("Has no size")


def creature_type_db_pass(struct):
    """Register every creature_type name this creature has into the enrichment DB.

    Makes the DB the source of truth for 'is this name a creature type?' —
    used by template/family enrichment to route trait additions correctly.
    """
    sb = struct["stat_block"]
    names = sb.get("creature_type", {}).get("creature_types", [])
    if not names:
        return
    conn = get_enrichment_db_connection()
    try:
        curs = conn.cursor()
        for name in names:
            assert isinstance(name, str) and name, f"Invalid creature_type entry: {name!r}"
            assert name == name.strip(), f"creature_type has leading/trailing whitespace: {name!r}"
            upsert_creature_type(curs, name)
        conn.commit()
    finally:
        conn.close()


def _take_action_glyph(bold):
    """Remove the action-glyph span from a <b> so its text stays out of the name."""
    span = bold.span.extract()
    rest, action = extract_action_type(str(span))
    assert action and not rest, f"Non-glyph span in bold label: {span}"
    return action


def creature_stat_block_pass(struct):
    def add_to_data(key, value, data, link, action):
        if key:
            data.append((key.strip(), "".join([str(v) for v in value]).strip(), link, action))
            key = None
            value = []
            link = None
            action = None
        return key, value, data, link, action

    def add_remnants(value, data):
        k, v, _, _ = data.pop()
        newvalue = [v]
        newvalue.extend(value)
        data.append((k, "".join([str(v) for v in newvalue]).strip(), link, None))
        return [], data

    def _handle_sections(sb, struct):
        if "sections" in sb:
            s = struct.setdefault("sections", [])
            top = None
            for x in s:
                if x["type"] == "section":
                    top = x
                    break
            if top:
                paste_sections = top.setdefault("sections", [])
            else:
                paste_sections = s
            while len(sb["sections"]) > 0:
                section = sb["sections"].pop(0)
                paste_sections.append(section)

    def _handle_title_before_speed(sb):
        if "text" not in sb:
            # TODO add this to the creature
            assert sb["sections"][0]["name"] == "Legacy Content", sb
            section = sb["sections"].pop(0)
            sb["text"] = section["text"]
        text = sb["text"]
        if "<b>Speed</b>" not in text:
            sections = []
            parts = []
            found = False
            for section in sb["sections"]:
                if not found:
                    parts.append(section)
                    if "text" in section and "<b>Speed</b>" in section["text"]:
                        found = True
                else:
                    sections.append(section)
            assert found, sb
            sb["sections"] = sections
            for section in parts:
                assert len(section["sections"]) == 0, section
                text = text + "<b>{}</b>{}".format(section["name"], section.get("text", ""))
        sb["text"] = text

    def _strip_br(data):
        newdata = []
        for k, v, l, a in data:
            bs = BeautifulSoup(v, "html.parser")
            children = list(bs.children)
            while len(children) > 0 and children[-1].name == "br":
                children.pop()
            newdata.append((k, "".join([str(c) for c in children]).strip(), l, a))
        return newdata

    sb = find_stat_block(struct)
    _handle_title_before_speed(sb)

    bs = BeautifulSoup(sb["text"], "html.parser")
    objs = list(bs.children)
    sections = []
    data = []
    key = None
    last_key = None
    value = []
    link = None
    action = None
    for obj in objs:
        if obj.name == "span" and is_trait(obj):
            trait = trait_parse(obj)
            sb["creature_type"].setdefault("traits", []).append(trait)
        elif obj.name == "br":
            if last_key == "Source":
                key = "Graft"
            last_key = key
            key, value, data, link, action = add_to_data(key, value, data, link, action)
        elif obj.name == "hr":
            last_key = key
            key, value, data, link, action = add_to_data(key, value, data, link, action)
            if len(value) > 0:
                assert link is None
                value, data = add_remnants(value, data)
            data = _strip_br(data)
            sections.append(data)
            data = []
        elif obj.name == "b":
            last_key = key
            key, value, data, link, action = add_to_data(key, value, data, link, action)
            if obj.span:
                action = _take_action_glyph(obj)
            key = get_text(obj)
            if obj.a:
                _, link = extract_link(obj.a)
        else:
            value.append(obj)
    if key:
        key, value, data, link, action = add_to_data(key, value, data, link, action)
    data = _strip_br(data)
    sections.append(data)
    assert len(sections) == 3, sections
    process_stat_block(sb, sections, struct["aonid"])
    _handle_sections(sb, struct)


def sidebar_pass(struct):
    def _handle_fixing_name(struct):
        bs = BeautifulSoup(struct["name"], "html.parser")
        struct["name"] = get_text(bs)

    for section in struct["sections"]:
        sidebar_pass(section)
    if "text" in struct:
        bs = BeautifulSoup(struct["text"], "html.parser")
        children = list(bs.children)
        if len(children) > 0:
            c = children[0]
        if c.name == "img" and c["alt"].startswith("Sidebar"):
            children.pop(0)
            struct["type"] = "section"
            struct.update(sidebar_fields(c))
            struct["text"] = "".join([str(c) for c in children])
            _handle_fixing_name(struct)


def empty_sidebar_pass(struct):
    """Fail on a sidebar with no text and no child sections (PFSRD2-Parser-8n3f).

    Print has no empty sidebar, so an empty one lost its text. It runs after
    monster_family_db_pass, which drops the page's copy of its family.
    """
    for section in walk_sections(struct.get("sections", [])):
        if section.get("subtype") == "sidebar":
            assert plain_text(section.get("text") or "") or section.get(
                "sections"
            ), f"Sidebar {section['name']!r} has no text"


def _knowledge_skill(name, link):
    return {"name": name, "type": "stat_block_section", "subtype": "knowledge_skill", "link": link}


def recall_knowledge_pass(struct):
    def parse_knowledge(sb, knowledges):
        ks = []
        for knowledge in knowledges:
            k = {"type": "stat_block_section", "subtype": "knowledge"}
            bs = BeautifulSoup(knowledge, "html.parser")
            links = get_links(bs)
            text = get_text(bs)
            text, dc = text.split(":")
            _, dc = dc.strip().split(" ")
            k["dc"] = int(dc)
            if len(links) == 1:
                # Unspecific and Specific Lore are AoN constructs
                continue
            else:
                assert ")" in text, f"Unparsable Knowledge: {knowledge}"
                text, skill = text.split("(")
                skill = skill[:-1]
                k["name"] = text.strip()
                if " - " in k["name"]:
                    _, k["name"] = k["name"].split(" - ")
                k["link"] = links.pop(0)
                for l in links:
                    assert l["game-obj"] == "Skills"
                skills = []
                for s in skill.split(","):
                    skill = s.strip()
                    link = links.pop(0)
                    assert link["name"] == skill
                    skills.append(_knowledge_skill(skill, link))
                k["skills"] = skills
            ks.append(k)
        sb["creature_type"]["knowledge"] = ks

    def walk_sections(sections):
        # The block trails the creature's description, so it lands in the last
        # description subsection when there is one (Campaign Role, a variant
        # like Gargoyle's Kapoacinth), sometimes two levels down (Sinspawn).
        for section in sections:
            if "text" in section and section["text"].find("Recall Knowledge -") > -1:
                assert (
                    "knowledge" not in sb["creature_type"]
                ), f"Recall Knowledge found twice: {section.get('name')}"
                bs = BeautifulSoup(section["text"], "html.parser")
                text_list = []
                knowledges = []
                for br in bs.find_all("br"):
                    br.insert_after("|")
                    br.unwrap()
                parts = str(bs).split("|")
                found = False
                for part in parts:
                    if part.find("Recall Knowledge - ") > -1:
                        found = True
                    if not found:
                        text_list.append(part)
                    else:
                        knowledges.append(part)
                if text_list and text_list[-1] == "":
                    text_list = text_list[:-1]
                section["text"] = "<br/>".join(text_list)
                parse_knowledge(sb, knowledges)
            walk_sections(section.get("sections", []))

    sb = struct["stat_block"]
    walk_sections(struct.get("sections", []))


def elite_pass(struct):
    remove = []
    for section in struct["sections"]:
        keep = elite_pass(section)
        if not keep:
            remove.append(section)
    for s in remove:
        struct["sections"].remove(s)
    name = get_text(BeautifulSoup(str(struct["name"]), "html.parser"))
    return not (name.startswith("Elite") and name.endswith("Level"))


def index_pass(struct, sb):
    remove = []
    for section in struct["sections"]:
        keep = index_pass(section, sb)
        if not keep:
            remove.append(section)
    for s in remove:
        struct["sections"].remove(s)
    if struct["name"].startswith("All Monsters"):
        bs = BeautifulSoup(struct["name"], "html.parser")
        assert bs.a, struct
        name, link = extract_link(bs.a)
        family = {
            "type": "stat_block_section",
            "subtype": "family",
            "name": name,
            "link": link,
        }
        sb["creature_type"]["family"] = family
        struct["type"] = "section"
        struct["subtype"] = "index"
        return False
    return True


def validate_dict_pass(top, struct, parent, field):
    try:
        if type(struct) is dict:
            for k, v in struct.items():
                validate_dict_pass(top, v, struct, k)
            if "type" not in struct:
                raise Exception(f"{struct} missing type")
            if "name" not in struct:
                raise Exception(f"{struct} missing name")
        elif type(struct) is list:
            for item in struct:
                if type(item) is dict:
                    validate_dict_pass(top, item, struct, "")
                else:
                    raise Exception(f"{struct}: lists should only have dicts")
        elif type(struct) is str:
            # if field == "name" and struct.startswith(top.get("name", "")):
            # 	pass
            if (
                type(parent) is dict
                and parent["type"] in ["section", "sidebar"]
                or type(parent) is dict
                and parent.get("subtype") in ["modifier"]
                or (
                    type(parent) is dict
                    and parent.get("subtype") == "ability"
                    and field in constants.CREATURE_ABILITY_ADDON_KEYS
                )
            ):
                pass
            elif struct.find("(") > -1:
                bs = BeautifulSoup(struct, "html.parser")
                if not bs.table:
                    raise Exception(f"{struct}: '(' should have been parsed out")
    except Exception as e:
        pprint(struct)
        raise e


def _process_irw(hp, defense):
    """Immunities, Resistances, Weaknesses in any order: AoN prints them in that
    order, the 2019 books print Weaknesses before Resistances."""
    seen = set()
    while len(defense) > 0 and defense[0][0] in ("Immunities", "Resistances", "Weaknesses"):
        assert defense[0][0] not in seen, f"{defense[0][0]} printed twice"
        seen.add(defense[0][0])
        process_defense(hp, defense.pop(0))


def process_stat_block(sb, sections, aonid):
    def _process_component(sb, defense):
        comp = process_hp(defense.pop(0), "hp")
        comp["subtype"] = "hitpoints"
        if len(defense) > 0 and defense[0][0] == "Immunities":
            process_defense(comp, defense.pop(0))
        if len(defense) > 0 and defense[0][0] == "Resistances":
            process_defense(comp, defense.pop(0))
        if len(defense) > 0 and defense[0][0] == "Weaknesses":
            process_defense(comp, defense.pop(0))
        sb["defense"]["hitpoints"].append(comp)

    def _process_background(sb, stats):
        bgs = [
            "Heritage",
            "Background",
            "Rogue's Racket",
            "Sorcerer Bloodline",
            "Cleric Doctrine",
        ]
        while stats[0][0] in bgs:
            grafts = sb["creature_type"].setdefault("grafts", [])
            background = stats.pop(0)
            assert not background[2], background
            assert not background[3], background
            backgrounds = string_with_modifiers_from_string_list(
                split_maintain_parens(background[1], ", "), "graft"
            )
            link_values(backgrounds)
            grafts.extend(backgrounds)

    # Stats
    stats = sections.pop(0)
    process_source(sb, stats)
    process_grafts(sb, stats)
    _process_background(sb, stats)
    process_recall_knowledge(sb, stats)
    sb["senses"] = process_senses(stats.pop(0))
    sb["statistics"] = process_statistics(stats)
    while len(stats) > 0:
        if stats[0][0] == "Items":
            sb["gear"] = process_items(stats.pop(0))
        else:
            sb.setdefault("interaction_abilities", []).append(
                process_interaction_ability(sb, stats.pop(0), stats)
            )

    # Defense
    defense = sections.pop(0)
    sb["defense"] = {"type": "stat_block_section", "subtype": "defense"}
    sb["defense"]["ac"] = process_ac(defense.pop(0))
    sb["defense"]["saves"] = process_saves(defense.pop(0), defense.pop(0), defense.pop(0))
    sb["defense"]["hitpoints"] = []
    hp = process_hp(defense.pop(0), "hitpoints")
    sb["defense"]["hitpoints"].append(hp)
    if len(defense) > 0 and defense[0][0] == "Hardness":
        hardness = process_hp(defense.pop(0), "hardness")
        hp["hardness"] = hardness["hardness"]
        if "automatic_abilities" in hardness:
            raise AssertionError(f"Hardness has automatic abilities: {hardness}")
    if len(defense) > 0 and defense[0][0] == "Thresholds":
        process_threshold(hp, defense.pop(0))
    _process_irw(hp, defense)
    if len(defense) > 0 and defense[0][0] == "HP":
        _process_component(sb, defense)

    while len(defense) > 0:
        process_defensive_ability(defense.pop(0), defense, sb)

    # Offense
    offense = sections.pop(0)
    sb["offense"] = {"type": "stat_block_section", "subtype": "offense"}
    sb["offense"]["speed"] = process_speed(offense.pop(0))
    del sb["text"]
    assert len(offense) == 0, offense

    # Attacks
    attacks_src = get_attacks(sb)
    attacks = []
    for src in attacks_src:
        attacks.append(process_offensive_action(src, aonid))
    if len(attacks) > 0:
        sb["offense"]["offensive_actions"] = attacks


def process_source(sb, sections):
    # 5
    # <a target="_blank" href="Images\Monsters\Alghollthu_VeiledMaster.png"><img class="thumbnail" src="Images\Monsters\Alghollthu_VeiledMaster.png"></a>
    # <b>Source</b> <a href="https://paizo.com/products/btq01y0m?Pathfinder-Bestiary" target="_blank" class="external-link"><i>Bestiary pg. 14</i></a>
    # 447
    # <a target="_blank" href="Images\Monsters\Grippli.png"><img class="thumbnail" src="Images\Monsters\Grippli.png"></a>
    # <b>Source</b> <a href="https://paizo.com/products/btq01znt?Pathfinder-Adventure-Path-146-Cult-of-Cinders" target="_blank" class="external-link"><i>Pathfinder #146: Cult of Cinders pg. 86</i></a>, <a href="https://paizo.com/products/btq022yq" target="_blank"><i>Bestiary 2 pg. 139</i></a>; <strong><u><a href="Monsters.aspx?ID=693">There is a more recent version of this monster. Click here to view.</a></u></strong>
    # 861
    # <a target="_blank" href="Images\Monsters\Witchwyrd.png"><img class="thumbnail" src="Images\Monsters\Witchwyrd.png"></a>
    # <b>Source</b> <a href="https://paizo.com/products/btq022yq" target="_blank" class="external-link"><i>Bestiary 2 pg. 294</i></a>, <a href="https://paizo.com/products/btq02065" target="_blank"><i>Pathfinder #149: Against the Scarlet Triad pg. 90</i></a>

    def handle_image(section):
        bs = BeautifulSoup(section[1], "html.parser")
        c = list(bs.children)  # if c.name != "sup"]
        if c[0].find("img"):
            set_image(c.pop(0), sb["name"])
        return c

    def set_image(obj, name):
        link = obj["href"]
        image = link.split("\\").pop().split("%5C").pop()
        sb["image"] = {
            "type": "image",
            "name": name,
            "game-obj": "Monster",
            "image": image,
        }

    section = sections.pop(0)
    if section[0] == "Legacy Content":
        # TODO add this to the creature
        c = handle_image(section)
        assert len(c) == 0, c
        section = sections.pop(0)

    assert section[0] == "Source"
    assert not section[2], section
    assert not section[3], section
    c = handle_image(section)
    sources = []
    note = None
    errata = None
    c = [child for child in c if str(child).strip() != ""]
    while len(c) > 0:
        if c[0].name == "a":
            sources.append(extract_source(c.pop(0)))
        elif c[0].name == "sup":
            assert not errata, "Should be no more than one errata."
            errata = extract_link(c.pop(0).find("a"))
        elif c[0].name == "strong":
            assert not note, "Should be no more than one note."
            note = extract_link(c.pop(0).find("a"))
        elif isinstance(c[0], str) and c[0].strip() in [",", ";"] or c[0].name == "br":
            c.pop(0)
        else:
            raise Exception(f"Source has unexpected text: {c[0]}")
    for source in sources:
        if note:
            source["note"] = note[1]
        if errata:
            source["errata"] = errata[1]
    sb["sources"] = sources


def process_grafts(sb, stats):
    if stats[0][0] == "Graft":
        section = stats.pop(0)
        assert not section[2], section
        assert not section[3], section
        tokens = split_maintain_parens(section[1].strip(), " ", parenleft="<", parenright=">")
        newtokens = []
        for token in tokens:
            if token.startswith("("):
                newtokens[-1] = f"{newtokens[-1]} {token}"
            else:
                newtokens.append(token)
        grafts = []
        for token in newtokens:
            if token.isnumeric():
                grafts[-1]["value"] = int(token)
            else:
                grafts.append(string_with_modifiers(token, "graft"))
        for graft in grafts:  # a rule or stray mark is no graft (PFSRD2-Parser-sz1l)
            assert re.search(r"[^\W\d_]", graft["name"]), f"a graft without a letter: {section}"
        link_values(grafts)
        sb["creature_type"]["grafts"] = grafts


_RARITY_DC_NOTE = re.compile(r" \(includes \+\d+ from (Uncommon|Rare|Unique)\)")


def process_recall_knowledge(sb, stats):
    """AoN's current markup puts Recall Knowledge in the stat block, one DC for
    every creature type: "DC 26 • Beast (Arcana, Nature), Fey (Nature)". It
    gives the knowledge recall_knowledge_pass reads out of a snapshot page's
    description, one entry per type (PFSRD2-Parser-qkqq)."""
    if stats[0][0] != "Recall Knowledge":
        return
    _, text, link, action = stats.pop(0)
    assert link and not action, stats
    dc, types = text.split(" • ")
    dc = _RARITY_DC_NOTE.sub("", dc)
    assert re.fullmatch(r"DC \d+", dc), f"Unparsable Recall Knowledge: {text}"
    knowledge = []
    for part in split_maintain_parens(types, ", "):
        assert " (" in part and part.endswith(")"), f"Unparsable Recall Knowledge: {text}"
        name, skill_html = part.split(" (", 1)
        bs = BeautifulSoup(skill_html[:-1], "html.parser")
        links = get_links(bs)
        names = [s.strip() for s in get_text(bs).split(",")]
        assert [l["name"] for l in links] == names, f"Unparsable Recall Knowledge: {text}"
        assert all(l["game-obj"] == "Skills" for l in links), text
        skills = [_knowledge_skill(n, l) for n, l in zip(names, links, strict=True)]
        knowledge.append(
            {
                "type": "stat_block_section",
                "subtype": "knowledge",
                "dc": int(dc.split(" ")[1]),
                "name": name.strip(),
                "link": copy.deepcopy(link),
                "skills": skills,
            }
        )
    sb["creature_type"]["knowledge"] = knowledge


def process_senses(section):
    assert section[0] == "Perception"
    assert section[2] is None
    assert section[3] is None
    senses = universal_handle_senses()

    parts = split_maintain_parens(section[1], ";")
    assert len(parts) in [1, 2, 3], f"Malformed senses line: {section[1]}"
    perc = parts.pop(0)
    if len(parts) > 0 and parts[0].startswith("("):
        perc = f"{perc} {parts.pop(0)}"
    senses["perception"] = universal_handle_perception(perc)

    if len(parts) > 0:
        sparts = split_maintain_parens(",".join(parts), ",")
        senses["special_senses"] = universal_handle_special_senses(sparts)
    return senses


def process_statistics(stats):
    statistics = {"type": "stat_block_section", "subtype": "statistics"}
    if stats[0][0] == "Languages":
        statistics["languages"] = process_languages(stats.pop(0))
    if stats[0][0] == "Skills":
        statistics["skills"] = process_skills(stats.pop(0))
    for _ in range(6):
        attr = stats.pop(0)
        statistics[attr[0].lower()] = process_attr(attr)
    return statistics


def _communication_ability(text, modifier):
    """A communication ability from one Languages part. Its range ("telepathy
    100 feet") goes to range, so the name matches the UMA's (PFSRD2-Parser-xr73)."""
    bs = BeautifulSoup(text, "html.parser")
    link = None
    if bs.a:
        _, link = extract_link(bs.a)
        bs.a.unwrap()
        text = " ".join(get_text(bs).split())
    elif bs.i:
        # print italicizes a spell it doesn't link ("*speak with animals*"); a
        # name holds no markdown (PFSRD2-Parser-wk2s)
        text = " ".join(clear_tags(text, ["i"]).split())
    name, rng = re.match(r"^(.*?)(?: (\d+ (?:feet|ft\.?|miles?)))?$", text.strip()).groups()
    ability = build_object("stat_block_section", "ability", name, {"ability_type": "communication"})
    if rng:
        ability["range"] = universal_handle_range(rng)
    if link:
        # TODO: fix []
        ability["links"] = [link]
    if modifier:
        # TODO: fix []
        ability["modifiers"] = link_modifiers(
            build_objects("stat_block_section", "modifier", [modifier.strip()])
        )
    return ability


def process_languages(section):
    # 1, Unseen Servant
    #  <b>Languages</b> - (understands its creator)
    # 2, Alghollthu Master
    #  <b>Languages</b> <a href="Languages.aspx?ID=13"><u>Aklo</a></u>, <a href="Languages.aspx?ID=24"><u>Alghollthu</a></u>, <a href="Languages.aspx?ID=14"><u>Aquan</a></u>, <a href="Languages.aspx?ID=1"><u>Common</a></u>, <a href="Languages.aspx?ID=11"><u>Undercommon</a></u>
    # 204
    #  <b>Languages</b> pidgin of <a style="text-decoration:underline" href="Languages.aspx?ID=6">Goblin</a>, <a style="text-decoration:underline" href="Languages.aspx?ID=8">Jotun</a>, and <a style="text-decoration:underline" href="Languages.aspx?ID=9">Orcish</a>
    # 211
    #  <b>Languages</b> <a href="Languages.aspx?ID=1"><u>Common</a></u>; one elemental language (Aquan, Auran, Ignan, or Terran), one planar language (Abyssal, Celestial, or Infernal); telepathy 100 feet
    # 343, Quelaunt
    #  <b>Languages</b> <a href="Languages.aspx?ID=13"><u>Aklo</a></u>; (can't speak any language); telepathy 100 feet
    # 639, Drainberry Bush
    #  <b>Languages</b> <a href="Languages.aspx?ID=13"><u>Aklo</a></u>, <a href="Languages.aspx?ID=1"><u>Common</a></u>, <a href="Languages.aspx?ID=10"><u>Sylvan</a></u>; <a style="text-decoration:underline" href="Spells.aspx?ID=340"><i>tongues</i></a>
    # 98, Succubus
    #  <b>Languages</b> <a href="Languages.aspx?ID=12"><u>Abyssal</a></u>, <a href="Languages.aspx?ID=16"><u>Celestial</a></u>, <a href="Languages.aspx?ID=1"><u>Common</a></u>, <a href="Languages.aspx?ID=2"><u>Draconic</a></u>; three additional mortal languages; telepathy 100 feet, <a style="text-decoration:underline" href="Spells.aspx?ID=340"><i>tongues</i></a>

    assert section[0] == "Languages"
    assert section[2] is None
    assert section[3] is None
    text = section[1]
    languages = {"type": "stat_block_section", "subtype": "languages", "languages": []}
    abilities = []
    if text.find(";") > -1:
        parts = text.split(";")
        text = parts.pop(0)
        assert len(parts) in [1, 2], parts
        parts = rebuilt_split_modifiers(split_stat_block_line(";".join(parts)))
        for part in parts:
            newtext, modifier = extract_modifier(part.strip())
            if newtext.strip() == "":
                languages["modifiers"] = link_modifiers(
                    build_objects(
                        "stat_block_section",
                        "modifier",
                        [m.strip() for m in modifier.split(",")],
                    )
                )
            else:
                abilities.append(_communication_ability(newtext, modifier))
    parts = rebuilt_split_modifiers(split_stat_block_line(text))
    # A creature with no spoken language leads with its telepathy, before any
    # ";": "<a>telepathy</a> 100 feet, universal language" (Brainchild).
    leading = []
    for text in parts:
        text, modifier = extract_modifier(text)
        bs = BeautifulSoup(text, "html.parser")
        if bs.find("a", attrs={"game-obj": "MonsterAbilities"}):
            leading.append(_communication_ability(text, modifier))
            continue
        c = list(bs.children)

        if len(c) > 1:
            text = []
            for child in c:
                if child.name == "a":
                    name, link = extract_link(child)
                    text.append(name)
                elif isinstance(child, str):
                    text.append(child)
            language = {
                "name": "".join(text),
                "type": "stat_block_section",
                "subtype": "language",
                "link": link,
            }
        else:
            assert len(c) == 1
            if c[0].name == "a":
                name, link = extract_link(c[0])
                language = {
                    "name": get_text(bs),
                    "type": "stat_block_section",
                    "subtype": "language",
                    "link": link,
                }
            else:
                language = {
                    "name": get_text(bs),
                    "type": "stat_block_section",
                    "subtype": "language",
                }
        if modifier:
            # TODO: fix []
            language["modifiers"] = link_modifiers(
                build_objects("stat_block_section", "modifier", [modifier])
            )
        languages["languages"].append(language)
    if leading or abilities:
        languages["communication_abilities"] = leading + abilities
    return languages


def process_skills(section):
    assert section[0] == "Skills"
    assert section[2] is None
    assert section[3] is None
    parts = split_stat_block_line(section[1])
    parts = rebuilt_split_modifiers(parts)
    skills = []
    for part in parts:
        children = list(BeautifulSoup(part, "html.parser").children)
        # an empty entry: a stray comma, or the next field run on ("...,
        # Stealth +12, **Str** +2", Orphne PZO12015, a corpus defect)
        assert children, f"empty skill entry in: {section[1]!r}"
        a = children.pop(0)
        if a.name == "a":
            name, link = extract_link(a)
            rest = "".join([str(c) for c in children])
        else:
            # A skill the book prints with no PF2 page to link ("Sense Motive
            # +24", Storm Giant, PZO2102). AoN links every skill, so only the
            # corpus converter's explicit marker is accepted: an AoN skill
            # that lost its <a> still fails.
            # An <i>, not a <span>: subtitle_pass turns a bare top-level span
            # into a heading, which drops the skill.
            assert a.name == "i" and a.has_attr("data-unlinked"), f"Unlinked skill: {part}"
            name, link = get_text(a).strip(), None
            rest = "".join([str(c) for c in children])
        value, modifier = extract_modifier(rest)
        value = int(value.replace("+", ""))
        skill = {
            "type": "stat_block_section",
            "subtype": "skill",
            "name": name,
            "value": value,
        }
        if link:
            skill["link"] = link
        if modifier:
            # TODO: fix []
            skill["modifiers"] = link_modifiers(
                build_objects("stat_block_section", "modifier", [modifier])
            )
        skills.append(skill)
    return skills


def process_attr(section):
    assert section[0] in ["Str", "Dex", "Con", "Int", "Wis", "Cha"], f"not an attribute: {section}"
    assert section[2] is None, f"attribute with a link: {section}"
    assert section[3] is None, f"attribute with a modifier: {section}"
    value = int(section[1].replace(",", "").replace("+", ""))
    return value


def unwrap_formatting(bs):
    while bs.i:
        bs.i.unwrap()
    while bs.u:
        bs.u.unwrap()
    for a in bs.find_all("a"):
        for child in a.children:
            if isinstance(child, NavigableString):
                child.replace_with(child.strip())
    return bs


def process_items(section):
    # TODO: Handle quantity
    assert section[0] == "Items"
    assert section[2] is None
    assert section[3] is None
    parts = rebuilt_split_modifiers(split_stat_block_line(section[1]))
    items = []
    for part in parts:
        assert parens_balanced(part), f"Items entry has unbalanced parentheses: {part!r}"
        text, modifier = extract_modifier(part)
        bs = unwrap_formatting(BeautifulSoup(text, "html.parser"))
        name = get_text(bs)
        item = {"type": "stat_block_section", "subtype": "item", "name": name.strip()}
        assert parens_balanced(item["name"]), f"Items entry has unbalanced parentheses: {part!r}"
        if modifier:
            item["modifiers"] = link_modifiers(
                build_objects("stat_block_section", "modifier", modifier.split(","))
            )
        links = []
        while bs.a:
            _, link = extract_link(bs.a)
            links.append(link)
            bs.a.unwrap()
        if len(links) > 0:
            item["links"] = links
        items.append(item)
    return items


def _consume_addon_sections(sections):
    """Consume addon sections from the lookahead list.

    Creature stat blocks have addon fields (Frequency, Trigger, etc.) as
    separate tuples in the sections list. This consumes them.
    """
    addon_names = constants.CREATURE_ABILITY_ADDON_NAMES
    addons = {}
    while len(sections) > 0 and sections[0][0] in addon_names:
        addon = sections.pop(0)
        assert addon[2] is None
        field_name = addon[0].lower().replace(" ", "_")
        if field_name == "requirements":
            field_name = "requirement"
        value = addon[1].strip()
        if value.endswith(";"):
            value = value[:-1]
        assert value, f"{addon[0]!r} has no value"
        assert field_name not in addons, f"{addon[0]!r} is printed twice"
        bs = BeautifulSoup(value, "html.parser")
        links = get_links(bs, unwrap=True)
        value = str(bs)
        if field_name == "range":
            value = universal_handle_range(value)
            assert value, f"Unparseable range: {addon[1]}"
        addons[field_name] = (value, links)
    return addons


def _apply_addons(ability, addons):
    """Apply pre-consumed addon fields to an ability dict."""
    for field_name, (value, links) in addons.items():
        assert field_name not in ability, f"{field_name!r} would overwrite {ability[field_name]!r}"
        ability[field_name] = value
        if links:
            ability.setdefault("links", []).extend(links)
    if addons:
        drop_separator(ability)
    # One of the five functions that write a degree; universal.py's
    # extract_degree_effects carries the list. _consume_addon_sections claims
    # the four degree labels off the section list and writes them here, AFTER
    # parse_ability_from_html has returned — so without this call every
    # creature degree stays an unmodelled string.
    extract_degree_effects(ability)


def process_interaction_ability(sb, section, sections):
    ability_name = section[0]
    description = section[1]
    link = section[2]
    title_action = section[3]

    # Consume addon sections from the lookahead list (creature-specific)
    addons = _consume_addon_sections(sections)

    # Build ability through unified parser
    # Don't pass link here — creature code handles title links separately
    ability = parse_ability_from_html(
        ability_name,
        description,
        ability_type="interaction",
        action_type=title_action,
        addon_labels=set(),  # No bold-field extraction — addons come from sections
    )

    # Apply pre-consumed addons
    _apply_addons(ability, addons)

    # Prepend title link
    if link:
        links = ability.setdefault("links", [])
        links.insert(0, link)

    return ability


def process_ac(section):
    def extract_ac_modifier(text):
        # 22 <b>AC</b> 26 (22 when broken); construct armor;
        # 303 <b>AC</b> 37 all-around vision;
        # 333 <b>AC</b> 23 (25 with shield raised);
        text, modifier = extract_modifier(text)
        if modifier:
            modifiers = [modifier]
        else:
            modifiers = []
        if text.find(";") > -1:
            parts = [p.strip() for p in text.split(";", 1)]
            text = parts.pop(0)
            modifiers.extend(parts)
        if text.find(",") > -1:
            parts = [p.strip() for p in text.split(",", 1)]
            text = parts.pop(0)
            modifiers.extend(parts)
        if text.find(" ") > -1:
            parts = text.split(" ", 1)
            base = [parts.pop(0)]
            newparts = parts.pop(0).split(")", 1)
            modifier = newparts.pop(0).strip()
            base.extend(newparts)
            modifiers.append(modifier)
            return " ".join([b.strip() for b in base]).strip(), modifiers
        else:
            return text, modifiers

    assert section[0] == "AC"
    assert section[1].endswith(";")
    assert section[2] is None
    assert section[3] is None
    text = section[1][:-1]
    modifiers = []
    value, modifiers = extract_ac_modifier(text)
    modifier = ";".join(modifiers)
    if modifier:
        modifiers = [m.strip() for m in modifier.split(";")]
    if value.find(";") > -1:
        parts = value.split(";")
        value = parts.pop(0)
        modifiers.extend([m.strip() for m in parts])
    for m in modifiers:
        assert_not_defense_line(m, "AC modifier")

    ac = {
        "type": "stat_block_section",
        "subtype": "armor_class",
        "value": int(value.strip()),
    }
    if len(modifiers) > 0:
        ac["modifiers"] = link_modifiers(build_objects("stat_block_section", "modifier", modifiers))
    return ac


def process_saves(fort, ref, will):
    saves = {"type": "stat_block_section", "subtype": "saves"}

    def process_save(section):
        assert section[0] in ["Fort", "Ref", "Will"]
        assert section[2] is None
        assert section[3] is None
        name = section[0].lower()
        value = section[1]
        if value.endswith(","):
            value = value[:-1]
        if value.find(";") > -1:
            value, bonus = value.split(";")
            if bonus.find(", +") > -1:
                bonuses = [b.strip() for b in bonus.split(", ")]
            else:
                bonuses = [bonus.strip()]
            for b in bonuses:
                assert_not_defense_line(b, "saves modifier")
            saves["modifiers"] = link_modifiers(
                build_objects("stat_block_section", "modifier", bonuses)
            )
        value, modifier = extract_modifier(value)
        save = {
            "type": "stat_block_section",
            "subtype": "save",
            "name": section[0],
            "value": int(value.strip().replace("+", "")),
        }
        if modifier:
            modifiers = [m.strip() for m in modifier.split(",")]
            for m in modifiers:
                assert_not_defense_line(m, f"{section[0]} modifier")
            save["modifiers"] = link_modifiers(
                build_objects("stat_block_section", "modifier", modifiers)
            )
        saves[name] = save

    process_save(fort)
    process_save(ref)
    process_save(will)
    return saves


def _split_hp_specials(text):
    """Split the text after the HP value into its parts; a part that is one
    (...) group is unwrapped. split_maintain_parens misgroups nested parens, so
    a text that is one whole group ("(coffin restoration (as vampire), fast
    healing 20)") is unwrapped before it is split."""
    if not text:
        return []
    # An unbalanced paren ("(void healing, rejuvenation))") is an HTML typo;
    # splitting it anyway leaves the stray ")" as an ability name (h1pg).
    assert parens_balanced(text), f"unbalanced parens in HP text: {text!r}"
    parts = [text] if is_one_paren_group(text) else split_maintain_parens(text, ",")
    specials = []
    for part in parts:
        if is_one_paren_group(part):
            specials.extend(split_maintain_parens(part[1:-1], ","))
        else:
            specials.append(part)
    assert all(specials), f"empty part in HP text: {text!r}"
    return specials


def process_hp(section, subtype):
    def _handle_squares():
        remove = []
        for special in specials:
            if special.endswith("squares"):
                remove.append(special)
                s, _ = special.split(" ")
                hp["squares"] = int(s)
            elif special.endswith("segments"):
                remove.append(special)
                s, _ = special.split(" ")
                hp["segments"] = int(s)
        for r in remove:
            specials.remove(r)

    def _handle_component():
        if len(specials) > 0:
            remove = []
            for special in specials:
                if special.startswith("[") and special.endswith("]"):
                    remove.append(special)
                    hp["name"] = special[1:-1]
            [specials.remove(r) for r in remove]

    assert section[0] in ["HP", "Hardness"]
    assert section[2] is None
    assert section[3] is None
    text = section[1].strip()
    name = section[0]
    value, text = re.search(r"^(\d*)(.*)", text).groups()
    text = text.strip()
    value = int(value)
    if text.startswith(","):
        text = text[1:]
    if text.endswith(";"):
        text = text[:-1]
    text = text.strip()
    specials = _split_hp_specials(text)
    hp = {"type": "stat_block_section", "subtype": subtype, name.lower(): value}
    _handle_squares()
    _handle_component()
    for special in specials:
        assert_not_defense_line(special, f"{name} ability")
    if len(specials) > 0:
        special_sections = build_objects(
            "stat_block_section", "ability", specials, {"ability_type": "automatic"}
        )
        for s in special_sections:
            parse_section_modifiers(s, "name")
        special_sections = link_abilities(special_sections)
        for s in special_sections:
            parse_section_value(s, "name")
            assert s["name"] != "", section
        hp["automatic_abilities"] = special_sections
    return hp


def process_threshold(hp, section):
    _, text, _, _ = section
    assert section[2] is None
    assert section[3] is None
    if text.endswith(";"):
        text = text[:-1]
    thresholds = string_with_modifiers_from_string_list(
        split_maintain_parens(text, ","), "threshold"
    )
    for t in thresholds:
        t["value"] = int(t["name"])
        del t["name"]
        assert len(t["modifiers"]) == 1, f"Broken thresholds: {text}"
        squares_text = t["modifiers"][0]["name"]
        del t["modifiers"]
        s, f = squares_text.split(" ")
        t[f] = int(s)
    if len(thresholds) > 0:
        hp["thresholds"] = thresholds


def process_defense(hp, section, ret=False):
    assert section[0] in ["Immunities", "Resistances", "Weaknesses"]
    assert section[2] is None
    assert section[3] is None
    subtype = {
        "Immunities": "immunity",
        "Resistances": "resistance",
        "Weaknesses": "weakness",
    }
    key = section[0].lower()
    entries = parse_defense_line(section[1], subtype[section[0]])
    link_objects(entries)
    hp[key] = entries


# handle_aura removed — now handled by universal/ability.py _handle_aura
# via parse_ability_from_html. Creature-specific special cases (Brainchild,
# Merlokrep) were HTML bugs that have been fixed.


def process_defensive_ability(section, sections, sb):
    assert_not_defense_line(section[0], "defensive ability")
    description = section[1]
    link = section[2]
    title_action = section[3]

    # Consume addon sections from the lookahead list (creature-specific)
    addons = _consume_addon_sections(sections)

    # Build ability through unified parser
    # Don't pass link here — creature code handles title links separately
    ability = parse_ability_from_html(
        section[0],
        description,
        ability_type="automatic",
        action_type=title_action,
        addon_labels=set(),  # No bold-field extraction — addons come from sections
    )

    # Apply pre-consumed addons
    _apply_addons(ability, addons)

    sb_key = _defense_list(ability)

    # Add title link
    if link:
        links = ability.setdefault("links", [])
        links.insert(0, link)

    sb["defense"].setdefault(sb_key, []).append(ability)


def process_speed(section):
    # 538
    #  <b>Speed</b> 25 feet; <a style="text-decoration:underline" href="Spells.aspx?ID=6"><i>air walk</i></a>

    def build_movement(text):
        movements = build_objects(
            "stat_block_section", "speed", [t.strip() for t in text.split(",")]
        )
        for movement in movements:
            break_out_movement(movement)
            name, modifier = extract_modifier(movement["name"])
            if modifier:
                movement["name"] = name
                # TODO: fix []
                movement["modifiers"] = link_modifiers(
                    build_objects("stat_block_section", "modifier", [modifier])
                )
        return movements

    def break_out_movement(movement):
        data = movement["name"]
        data = re.sub(r"(?<![a-z])ft\b", "feet", data)  # not the "ft" of "swift"
        m = re.match(r"^([a-zA-Z0-9 ]*) \((.*)\)$", data)
        if m:
            # climb 30 feet (<a aonid="299" game-obj="Spells"><i>spider climb</i></a>)
            # burrow 20 feet (snow only)
            data = m.groups()[0]
            content = m.groups()[1]
            content = content.replace("from ", "")
            bs = BeautifulSoup(content, "html.parser")
            links = get_links(bs)
            if links:
                assert len(links) == 1, movement
                movement["link"] = links[0]
            else:
                # TODO: fix []
                movement["modifiers"] = link_modifiers(
                    build_objects("stat_block_section", "modifier", [content])
                )
        movement["name"] = data
        if data == "can't move":
            # can't move
            movement["movement_type"] = data
            return
        m = re.match(r"^(\d*) feet$", data)
        if m:
            # 30 feet
            speed = int(m.groups()[0])
            movement["movement_type"] = "walk"
            movement["value"] = speed
            return
        m = re.match(r"^([a-zA-Z ]*) (\d*) feet$", data)
        if m:
            # fly 30 feet
            mtype = m.groups()[0].strip()
            speed = int(m.groups()[1])
            movement["movement_type"] = mtype
            movement["value"] = speed
            return
        bs = BeautifulSoup(data, "html.parser")
        if bs.i:
            bs.i.unwrap()
        c = list(bs.children)
        if len(c) == 1 and c[0].name == "a":
            links = get_links(bs)
            movement["name"] = get_text(bs)
            assert len(links) == 1, movement
            movement["link"] = links[0]
            return
        log_element("speed.log")(data)
        raise AssertionError(data)

    assert section[0] == "Speed", section
    assert section[2] is None, section
    assert section[3] is None, section
    text = section[1].strip()
    parts = [t.strip() for t in text.split(";")]
    text = parts.pop(0)
    modifiers = None
    extra_movements = []
    if len(parts) > 0:
        raw_mods = [p.strip() for p in parts.pop().split(",")]
        modifiers = []
        for rm in raw_mods:
            # HTML5: additional speeds after semicolons (e.g. "climb 30 feet")
            if re.match(r"^(?:burrow|climb|fly|swim|Speed) \d+ feet", rm):
                extra_movements.append(rm)
            else:
                modifiers.append(rm)
        if not modifiers:
            modifiers = None
    assert len(parts) == 0, section
    movement = build_movement(text)
    for em in extra_movements:
        movement.extend(build_movement(em))
    speed = {"type": "stat_block_section", "subtype": "speeds", "movement": movement}
    if modifiers:
        speed["modifiers"] = link_modifiers(
            build_objects("stat_block_section", "modifier", modifiers)
        )
        for m in speed["modifiers"]:
            # exception is for NPCs.aspx.ID_967.html
            if "ignores 5 feet" not in m["name"]:
                assert m["name"].find("feet") == -1, modifiers
    return speed


def split_named_options(section):
    """One ability printed as an intro and several options, each opening a line on
    its italic name and each with the same degrees of success, is an ability per
    option after the intro's (Arms of Balance's Breath of Energy Technique). An
    option takes the intro's actions and traits. A line that opens on a lowercase
    italic is a spell or condition, not an option.
    Any other ability that repeats a degree fails in extract_result_blocks."""
    if not repeats_a_degree(BeautifulSoup(section["text"], "html.parser")):
        return [section]
    intro, *options = re.split(r"<br/?>\s*(?=<i>\s*[A-Z])", section["text"])
    intro_degrees, *degrees = (
        [get_text(b).strip() for b in degree_bolds(BeautifulSoup(part, "html.parser"))]
        for part in (intro, *options)
    )
    if (
        intro_degrees
        or any(d != degrees[0] for d in degrees)
        or len(degrees[0]) != len(set(degrees[0]))
    ):
        return [section]
    assert not section["sections"], f"{section['name']}: options with sections: {section}"
    parts = [{**section, "text": intro}]
    rest, action = extract_action_type(intro.strip())
    _, traits = extract_starting_traits(rest)
    printed = {k: v for k, v in (("action_type", action), ("traits", traits)) if v}
    for option in options:
        name, text = re.fullmatch(r"<i>(.*?)</i>(.*)", option, re.DOTALL).groups()
        parts.append({**section, **copy.deepcopy(printed), "name": name.strip(), "text": text})
    return parts


def process_offensive_action(section, aonid):
    def parse_mythic_ability(parent_section):
        def _handle_addons(activation, text):
            addons = {}
            addon_names = [
                "Cost",
                "Effect",
                "Trigger",
            ]
            parts = []
            bs = BeautifulSoup(text, "html.parser")
            children = list(bs)
            current = None
            while len(children) > 0:
                child = children.pop(0)
                if child.name == "b":
                    current = get_text(child).strip()
                elif current:
                    assert current in addon_names, f"{current}, {text}"
                    addon_text = str(child)
                    if addon_text.strip().endswith(";"):
                        addon_text = addon_text.rstrip()[:-1]
                    addons.setdefault(current.lower().replace(" ", "_"), []).append(addon_text)
                else:
                    parts.append(str(child))
            if parts:
                addons["text"] = parts
            # Called once per ";" part: a later part must not replace an earlier one
            for k, v in addons.items():
                assert (
                    k not in activation
                ), f"{activation['name']}: {k} would overwrite {activation[k]!r}"
                activation[k] = clear_garbage(v)

        def _parse_mythic_activation(title, text):
            mythic_activation = {
                "type": "stat_block_section",
                "subtype": "mythic_activation",
                "name": title,
            }
            text, action = extract_action_type(text)
            if action:
                mythic_activation["action_type"] = action
            text, traits = extract_starting_traits(text)
            if len(traits) > 0:
                mythic_activation["traits"] = traits
            text, links = extract_links(text)
            parts = text.split(";")
            if len(links) > 0:
                mythic_activation["links"] = links
            for part in parts:
                _handle_addons(mythic_activation, clear_garbage(part.strip()))
            return mythic_activation

        text = parent_section["text"]
        del parent_section["text"]
        bs = BeautifulSoup(text, "html.parser")
        children = list(bs.children)
        assert len(children) == 2, children
        obj = children[0]
        assert obj.__class__ == NavigableString, bs
        point_text = str(obj)
        assert point_text.find("Mythic Points") > 0, point_text
        mythic_ability = {
            "type": "stat_block_section",
            "subtype": "mythic_ability",
            "name": parent_section["name"],
            "mythic_points": int(point_text.split(" ")[0].strip()),
            "mythic_activations": [],
        }
        l = children[1]
        assert l.name == "ul", l
        parent_section["mythic_ability"] = mythic_ability
        for li in l.find_all("li"):
            cont = list(li.contents)
            assert is_tag_named(cont[0], ["i", "b"]), li
            title = get_text(cont.pop(0))
            mythic_ability["mythic_activations"].append(
                _parse_mythic_activation(title, "".join([str(c) for c in cont]))
            )

    def parse_offensive_ability(parent_section):
        def _clean_name(parent_section):
            """Clean HTML from ability name — strip action spans, extract links."""
            name_text = parent_section["name"]
            link = None
            if "<" in name_text:
                bs = BeautifulSoup(name_text, "html.parser")
                for span in bs.find_all("span", class_="action"):
                    span.decompose()
                if bs.a:
                    name_text, link = extract_link(bs.a)
                    assert get_text(bs).strip() == name_text.strip(), (
                        f"{get_text(bs).strip()!r}: the bold holds text besides the linked name, "
                        "and only the link text is kept. Fix the <b> in the HTML"
                    )
                if bs.b:
                    bs.b.unwrap()
                name_text = get_text(bs).strip() if not link else name_text
            name_text = name_text.strip()
            parent_section["name"] = name_text
            return name_text, link

        name, name_link = _clean_name(parent_section)
        text = parent_section["text"]
        del parent_section["text"]

        # Get pre-extracted action_type and traits from parent
        action_type = parent_section.pop("action_type", None)
        traits = parent_section.pop("traits", None)

        # Build through unified parser
        ability = parse_ability_from_html(
            name,
            text,
            ability_type="offensive",
            action_type=action_type,
            traits=traits,
            allow_repeated_labels=(aonid, name) in constants.CREATURE_REPEATED_LABELS_ALLOWED,
        )

        # Prepend name link if present
        if name_link:
            links = ability.setdefault("links", [])
            links.insert(0, name_link)

        parent_section["name"] = name
        parent_section["ability"] = ability

    def _is_mythic_ability(section):
        return section["name"] == "Mythic Power"

    if len(section["sections"]) == 0:
        del section["sections"]
    section["type"] = "stat_block_section"
    section["subtype"] = "offensive_action"
    text = section["text"].strip()
    text, action = extract_action_type(text)
    if action:
        section["action_type"] = action
    text, traits = extract_starting_traits(text)
    if len(traits) > 0:
        section["traits"] = section.get("traits", []) + traits
    section["text"] = text.strip()

    if section["name"] in ["Melee", "Ranged"]:
        section["offensive_action_type"] = "attack"
        parse_attack_action(section, section["name"].lower())
    elif is_spell_name(section["name"]):
        section["offensive_action_type"] = "spells"
        section["spells"] = parse_spell_block(
            section["name"],
            section.pop("text"),
            action_type=section.pop("action_type", None),
            traits=section.pop("traits", None),
        )
    elif _is_mythic_ability(section):
        section["offensive_action_type"] = "mythic_ability"
        parse_mythic_ability(section)
    else:
        section["offensive_action_type"] = "ability"
        parse_offensive_ability(section)
    return section


# A spell list's rank ("2nd", "(2nd)", "Hex Cantrip (1st)"), which heads no entry
_RANK_HEADING = re.compile(r"\s*(?:\(?\d|(?:Hex )?Cantrip|Constant)")


def _split_spell_run(section):
    """A run of spell entries split at <br>, one section each."""
    if not is_spell_name(section["name"]):
        return [section]
    first, *rest = re.split(r" *?\<br ?\/\> *?", section["text"])
    section["text"] = first
    entries = [section]
    for part in rest:
        if part.strip() == "":
            continue
        bs = BeautifulSoup(part, "html.parser")
        name = get_text(bs.b.extract())
        assert not _RANK_HEADING.match(
            name
        ), f"A spell rank after a <br>: {name!r} in {section['name']!r}"
        entries.append({**section, "sections": [], "name": name, "text": str(bs)})
    return entries


def get_attacks(sb):
    def is_attack(section):
        if "text" not in section:
            return False
        text = section["text"]
        children = list(BeautifulSoup(text.strip(), "html.parser").children)
        test = children.pop(0)
        if test.name == "img" and test["alt"].startswith("Sidebar"):
            return False
        return not (
            section["name"].startswith("All Monsters") or section["name"].startswith("Variant")
        )

    sections = sb["sections"]
    newsections = []
    attacks = []
    for section in sections:
        if is_attack(section):
            attacks.extend(_split_spell_run(section))
        else:
            newsections.append(section)
    sb["sections"] = newsections
    return [part for attack in attacks for part in split_named_options(attack)]


def link_abilities(abilities):
    for a in abilities:
        bs = BeautifulSoup(a["name"], "html.parser")
        links = get_links(bs)
        if len(links) > 0:
            a["name"] = get_text(bs)
            a["links"] = links
    return abilities
