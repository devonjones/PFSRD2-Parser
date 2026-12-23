import json
import os
import sys
from contextlib import closing

from bs4 import BeautifulSoup

from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.actions import fetch_action_by_aonid
from pfsrd2.sql.sources import set_edition_from_db_pass
from pfsrd2.sql.traits import trait_db_pass
from universal.action_block import (
    extract_action_text,
    extract_action_type_from_name,
    extract_sample_tasks,
)
from universal.files import char_replace, makedirs
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.universal import (
    DEGREE_FIELDS,
    DEGREE_FIELDS_WITH_EFFECTS,
    aon_pass,
    entity_pass,
    extract_field_links,
    extract_link,
    extract_sources_from_bs,
    game_id_pass,
    handle_alternate_link,
    parse_universal,
    remove_empty_sections_pass,
    restructure_pass,
    source_pass,
)
from universal.utils import (
    clean_html_fields,
    content_filter,
    get_text,
    remove_empty_fields,
    sidebar_filter,
    strip_block_tags,
)


def parse_skill(filename, options):
    basename = os.path.basename(filename)
    if not options.stdout:
        sys.stderr.write(f"{basename}\n")
    details = parse_universal(
        filename,
        max_title=4,
        cssclass="main",
        pre_filters=[_content_filter, sidebar_filter],
    )
    details = entity_pass(details)
    details = [d for d in details if not (isinstance(d, str) and not d.strip())]
    alternate_link = handle_alternate_link(details)
    struct = restructure_skill_pass(details)
    if alternate_link:
        struct["alternate_link"] = alternate_link
    skill_struct_pass(struct)
    source_pass(struct, find_skill)
    _extract_key_ability(struct)
    _remove_related_feats(struct)
    _strip_details_tags(struct)
    action_extract_pass(struct)
    skill_link_pass(struct)
    # General_true filenames have format Skills.aspx.General_true.ID_X.html
    # Normalize to Skills.aspx.ID_X.html for aon_pass
    aon_basename = basename.replace(".General_true", "")
    aon_pass(struct, aon_basename)
    restructure_pass(struct, "skill", find_skill)
    remove_empty_sections_pass(struct)
    game_id_pass(struct)
    skill_cleanup_pass(struct)
    set_edition_from_db_pass(struct)
    action_link_pass(struct)
    trait_db_pass(struct)
    license_pass(struct)
    license_consolidation_pass(struct)
    strip_block_tags(struct)
    universal_markdown_pass(struct, struct["name"], "")
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "skill.schema.json")
    if not options.dryrun:
        output = options.output
        for source in struct["sources"]:
            name = char_replace(source["name"])
            jsondir = makedirs(output, struct["game-obj"], name)
            write_skill(jsondir, struct, name)
    elif options.stdout:
        print(json.dumps(struct, indent=2, sort_keys=True))


def _content_filter(soup):
    content_filter(soup)


def restructure_skill_pass(details):
    sb = None
    rest = []
    for obj in details:
        if sb is None:
            sb = obj
        else:
            rest.append(obj)
    top = {"name": sb["name"], "type": "skill", "sections": [sb]}
    sb["type"] = "stat_block_section"
    sb["subtype"] = "skill"
    top["sections"].extend(rest)
    if len(sb["sections"]) > 0:
        top["sections"].extend(sb["sections"])
        sb["sections"] = []
    return top


def find_skill(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "skill":
            return section


SKILL_ATTRIBUTES = {
    "str",
    "dex",
    "con",
    "int",
    "wis",
    "cha",
}

KINGDOM_ATTRIBUTES = {
    "culture",
    "economy",
    "loyalty",
    "stability",
}


def _extract_key_ability(struct):
    """Extract key ability and skill_type from skill name like 'Acrobatics (Dex)'."""
    skill = find_skill(struct)
    assert skill is not None, f"No skill section found in {struct.get('name', 'unknown')}"
    name = skill["name"]
    bs = BeautifulSoup(name, "html.parser")
    text = get_text(bs).strip()
    if "(" not in text:
        skill["skill_type"] = "character_skill"
        return
    parts = text.rsplit("(", 1)
    attr = parts[1].replace(")", "").strip().lower()
    if attr in SKILL_ATTRIBUTES:
        skill["key_ability"] = attr
        skill["skill_type"] = "character_skill"
        # Rebuild name without the attribute
        # Preserve any HTML (links) but strip the "(Attr)" suffix
        skill["name"] = name[: name.rfind("(")].strip()
    else:
        assert (
            attr in KINGDOM_ATTRIBUTES
        ), f"Unknown parenthesized attribute '{attr}' in skill '{text}'"
        skill["key_kingdom_ability"] = attr
        skill["skill_type"] = "kingdom_skill"
        skill["name"] = name[: name.rfind("(")].strip()


def _remove_related_feats(struct):
    """Remove the 'Related Feats' section — it's just a link."""
    struct["sections"] = [s for s in struct["sections"] if s.get("name") != "Related Feats"]


def _strip_details_tags(struct):
    """Strip <details> tags (item bonus widgets) from all text fields."""

    def _strip(section):
        if "text" in section:
            if "<details" in section["text"]:
                bs = BeautifulSoup(section["text"], "html.parser")
                while bs.details:
                    bs.details.decompose()
                section["text"] = str(bs).strip()
        for s in section.get("sections", []):
            _strip(s)

    for section in struct["sections"]:
        _strip(section)


_RESULT_FIELDS = [
    "Critical Success",
    "Critical Failure",
    "Success",
    "Failure",
]


def action_extract_pass(struct):
    """Extract structured data from action subsections into skill object."""
    skill = find_skill(struct)
    assert skill is not None, f"No skill section found in {struct.get('name', 'unknown')}"
    actions = []
    remaining_sections = []
    for section in struct["sections"]:
        if not section.get("name", "").endswith("Actions"):
            remaining_sections.append(section)
            continue
        # Determine trained/untrained from parent section name
        parts = section["name"].split()
        trained = None
        for p in parts:
            if p.lower() in ("trained", "untrained"):
                trained = p.lower() == "trained"
                break
        last_action = None
        for action_section in section.get("sections", []):
            # Skip "Related Feats" — just a link, not an action
            if action_section.get("name", "").startswith("Related Feats"):
                continue
            extract_action_type_from_name(action_section)
            if "text" in action_section:
                _extract_action_text(action_section)
            extract_sample_tasks(action_section)
            # If it has an action_type span or a source extracted from its
            # text, it's a real action. Otherwise it's a descriptive section
            # that belongs under the preceding action (or top-level).
            if "action_type" in action_section or "source" in action_section:
                _extract_action_link(action_section)
                action_section["type"] = "stat_block_section"
                action_section["subtype"] = "skill_action"
                if trained is not None:
                    action_section["trained"] = trained
                actions.append(action_section)
                last_action = action_section
            else:
                # AoN prints Treat Wounds' degrees after its table, in the table's section
                degrees = action_section.keys() & set(DEGREE_FIELDS_WITH_EFFECTS)
                if degrees and last_action is not None:
                    assert not last_action.keys() & degrees, f"{last_action['name']}: two results"
                    for field in degrees:
                        last_action[field] = action_section[field]
                # Not a real action — clean up any action-specific fields
                # that may have been extracted from its text
                _strip_action_fields(action_section)
                action_section["type"] = "section"
                action_section.pop("subtype", None)
                if last_action is not None:
                    # Attach as a subsection of the preceding action
                    last_action.setdefault("sections", []).append(action_section)
                else:
                    # No preceding action — keep as top-level section
                    remaining_sections.append(action_section)
    struct["sections"] = remaining_sections
    if actions:
        skill["actions"] = actions


def _extract_action_link(section):
    """Keep the id of the Actions page the heading links to."""
    _, link = extract_link(BeautifulSoup(section["name"], "html.parser").find("a"))
    assert link["game-obj"] == "Actions", f"Not an action: {link}"
    section["game-obj"] = link["game-obj"]
    section["aonid"] = link["aonid"]


def action_link_pass(struct):
    """Give each action the game-id of its record in actions/, which holds the full text."""
    with closing(get_db_connection(get_db_path("pfsrd2.db"))) as conn:
        curs = conn.cursor()
        for action in struct["skill"].get("actions", []):
            row = fetch_action_by_aonid(curs, action["aonid"])
            assert row, (
                f"Action {action['aonid']} ({action['name']}) is not in pfsrd2.db: run"
                " bin/pf2_action_load -o <pfsrd2-data> (bin/pf2_run_deps.sh does)"
            )
            assert (row["name"], row["edition"]) == (
                action["name"].lower(),
                struct["edition"],
            ), f"{struct['edition']} {action['name']} links {row['edition']} {row['name']}"
            action["game-id"] = row["game_id"]


_ACTION_ONLY_FIELDS = [
    "action_type",
    "traits",
    "source",
    "trained",
    "requirement",
    "trigger",
    "frequency",
    "cost",
    "effect",
    "duration",
    *DEGREE_FIELDS_WITH_EFFECTS,
    "sample_tasks",
]


def _strip_action_fields(section):
    """Remove action-specific fields from a section being reclassified."""
    for field in _ACTION_ONLY_FIELDS:
        section.pop(field, None)


def _extract_action_text(section):
    """Move the action's source and fields out of its text."""
    bs = BeautifulSoup(section["text"], "html.parser")
    # skills use a singular "source" field
    sources = extract_sources_from_bs(bs)
    if sources:
        assert len(sources) == 1, f"Skill action cites {len(sources)} books: {sources}"
        section["source"] = sources[0]
    extract_action_text(section, bs, _SKILL_BOLD_LABELS)


_SKILL_BOLD_LABELS = {
    "Requirements",
    "Requirement",
    "Trigger",
    "Frequency",
    "Cost",
    "Duration",
}


def skill_struct_pass(struct):
    def _extract_source(section):
        if "text" not in section:
            return None
        bs = BeautifulSoup(section["text"], "html.parser")
        sources = extract_sources_from_bs(bs)
        if not sources:
            return None
        section["text"] = str(bs).strip()
        return sources

    sources = []
    for section in struct["sections"]:
        sec_sources = _extract_source(section)
        if sec_sources:
            section["sources"] = sec_sources
            sources.extend(sec_sources)
        else:
            section["sources"] = []
    struct["sources"] = sources

    def _handle_legacy_content(struct):
        sections = struct.get("sections", [])
        for i, section in enumerate(sections):
            if section.get("name") == "Legacy Content" and i > 0:
                prev_section = sections[i - 1]
                if "text" not in prev_section and "text" in section:
                    prev_section["text"] = section["text"]
                del sections[i]
                break

    _handle_legacy_content(struct)


_LINK_FIELDS = [
    "text",
    "requirement",
    "trigger",
    "frequency",
    "cost",
    "effect",
    *DEGREE_FIELDS,
]


def skill_link_pass(struct):
    def _process_section(section):
        # Keep links from names for plain sections, discard for actions
        keep_name_links = section.get("type") == "section"
        extract_field_links(section, "name", keep_name_links, drop_actions=True)
        for field in _LINK_FIELDS:
            extract_field_links(section, field, drop_actions=True)
        for s in section.get("sections", []):
            _process_section(s)

    for section in struct["sections"]:
        _process_section(section)

    # Process skill actions
    skill = find_skill(struct)
    assert skill is not None, f"No skill section found in {struct.get('name', 'unknown')}"
    for action in skill.get("actions", []):
        _process_section(action)


def _clean_skill_text(skill):
    """Drop the Nethys note and item-bonus widget from skill text; markdown_pass converts the rest."""
    if "text" not in skill:
        return
    soup = BeautifulSoup(skill["text"], "html.parser")
    # Remove Nethys notes
    first = list(soup.children)[0] if list(soup.children) else None
    if first and first.name == "i":
        text = get_text(first)
        if text.find("Note from Nethys:") > -1:
            first.clear()
        first.unwrap()
    # Strip <details> (item bonuses widget)
    while soup.details:
        soup.details.decompose()
    cleaned = str(soup).strip()
    if cleaned:
        skill["text"] = cleaned
    else:
        del skill["text"]


def _promote_skill_fields(struct, skill):
    """Move only envelope fields from skill object to top-level struct."""
    struct["name"] = skill["name"]
    struct["sources"] = skill["sources"]
    del skill["sources"]

    if "sections" in skill:
        del skill["sections"]


def skill_cleanup_pass(struct):
    assert "skill" in struct, f"No skill object found in struct: {struct.get('name')}"
    skill = struct["skill"]

    _clean_skill_text(skill)
    _promote_skill_fields(struct, skill)
    clean_html_fields(struct)

    # Verify skill object is clean
    expected_keys = {
        "type",
        "subtype",
        "name",
        "actions",
        "skill_type",
        "key_ability",
        "key_kingdom_ability",
        "text",
        "links",
    }
    remaining = set(skill.keys()) - expected_keys
    assert not remaining, f"Unexpected keys in skill: {remaining}"


def write_skill(jsondir, struct, source):
    print("{} ({}): {}".format(struct["game-obj"], source, struct["name"]))
    filename = create_skill_filename(jsondir, struct)
    fp = open(filename, "w")
    json.dump(struct, fp, indent=2, sort_keys=True)
    fp.close()


def create_skill_filename(jsondir, struct):
    title = jsondir + "/" + char_replace(struct["name"]) + ".json"
    return os.path.abspath(title)
