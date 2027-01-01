"""Parse AoN's Actions pages. pfsrd2/action.py reads the action icons inside any page."""

import json
import os
import re
import sys

from bs4 import BeautifulSoup

from pfsrd2.action import extract_action_type
from pfsrd2.action_pairs import OTHER_EDITIONS
from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import errata_from_book_pass, set_edition_from_db_pass
from pfsrd2.sql.traits import trait_db_pass
from universal.ability import DEFAULT_ADDON_LABELS
from universal.action_block import (
    extract_action_text,
    extract_sample_tasks,
)
from universal.files import char_replace, makedirs
from universal.link_edition import link_edition_pass
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.universal import (
    RESULT_LABELS,
    aon_pass,
    build_object,
    extract_link,
    extract_result_blocks,
    extract_sources_from_bs,
    game_id_pass,
    link_pass,
    parse_universal,
    restructure_pass,
    source_edition_override_pass,
)
from universal.utils import (
    content_filter,
    dos_filter,
    get_text,
    is_tag_named,
    next_content_sibling,
    nodes_after,
    plain_text,
    remove_empty_fields,
    strip_block_tags,
)

# Pages that are an item's "Activate" line, with no name and no source. The item
# owns them (PFSRD2-Parser-bstt). A new page like these must fail, not be skipped.
ITEM_ACTIVATIONS = frozenset(
    [138, 501, 639, 683, 686, 705, 1140, 1362, 2175, 2229, 2336, 2441, 2667, 2683, 2718, 2724]
    + [2765, 2863, 2864, 2885, 3259, 3271, 3284, 3471]
)

# Two actions one book prints under one name, so their files need different names
FILE_NAMES = {700: "Change Shape (Beastkin)", 701: "Change Shape (Kitsune)"}

# Checks a page allows in its prose, with no Skill line: page -> ([modifiers], {skill: aonid})
CHECKS_IN_TEXT = {
    79: (["Unarmed Attack"], {"Acrobatics": 1, "Athletics": 3}),  # Escape
    2296: (["Unarmed Attack"], {"Acrobatics": 34, "Athletics": 36}),  # Escape
}


def parse_action(filename, options):
    if not options.stdout:
        sys.stderr.write(f"{os.path.basename(filename)}\n")
    if _page_id(filename) in ITEM_ACTIVATIONS:
        return
    struct = _action_struct(filename, options)
    if not options.dryrun:
        write_action(struct, options.output)
    elif options.stdout:
        print(json.dumps(struct, indent=2, sort_keys=True))


def write_action(struct, output):
    name = char_replace(FILE_NAMES.get(struct["aonid"], struct["name"]))
    for source in struct["sources"]:
        path = os.path.join(
            makedirs(output, struct["game-obj"], char_replace(source["name"])), f"{name}.json"
        )
        if os.path.exists(path):
            with open(path) as fp:
                other = json.load(fp)["aonid"]
            assert other == struct["aonid"], f"{path} already holds action {other}"
        with open(path, "w") as fp:
            json.dump(struct, fp, indent=2, sort_keys=True)


def _page_id(filename):
    return int(re.search(r"\.ID_(\d+)", os.path.basename(filename))[1])


def _action_struct(filename, options):
    basename = os.path.basename(filename)
    details = parse_universal(
        filename,
        max_title=4,
        cssclass="main",
        pre_filters=[content_filter, dos_filter, action_icon_filter],
    )
    struct = restructure_action_pass(details)
    action_struct_pass(struct)
    aon_pass(struct, basename)
    restructure_pass(struct, "action", find_action)
    # AoN marks legacy pages, and no Actions page is marked. Only a book reissued under the
    # same name (Treasure Vault) needs this; for the rest the book decides the edition.
    struct["edition"] = "remastered"
    source_edition_override_pass(struct)
    game_id_pass(struct)
    set_edition_from_db_pass(struct)
    alternate_link_pass(struct)
    checks_in_text_pass(struct)
    trait_db_pass(struct)
    license_pass(struct)
    license_consolidation_pass(struct)
    strip_block_tags(struct, extra_tags=["u"])
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=_valid_tags)
    remove_empty_fields(struct)
    errata_from_book_pass(struct)
    # Last, so links in everything embedded above follow the record's edition too.
    link_edition_pass(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "action.schema.json")
    return struct


def _valid_tags(struct, name, path, validset):
    """Action icons inside a description; markdown fails on any other span."""
    validset.add("span")


def alternate_link_pass(struct):
    """One link, or a list when the other edition splits the action, as in spells."""
    links = [
        {
            "type": "alternate_link",
            "alternate_type": "remastered" if struct["edition"] == "legacy" else "legacy",
            "game-obj": "Actions",
            "aonid": other,
        }
        for other in OTHER_EDITIONS.get(struct["aonid"], [])
    ]
    if links:
        struct["alternate_link"] = links if len(links) > 1 else links[0]


def checks_in_text_pass(struct):
    if struct["aonid"] not in CHECKS_IN_TEXT:
        return
    action = struct["action"]
    modifiers, skills = CHECKS_IN_TEXT[struct["aonid"]]
    linked = {link["name"] for link in action.get("links", []) if link["game-obj"] == "Skills"}
    assert skills.keys() <= linked, f"{struct['name']} no longer links {skills.keys() - linked}"
    assert "checks" not in action, f"{struct['name']} prints a Skill line now"
    action["checks"] = [
        build_object("stat_block_section", "action_modifier", name) for name in modifiers
    ] + [_skill_check(name, aonid) for name, aonid in skills.items()]


def _skill_check(name, aonid):
    check = build_object("stat_block_section", "action_skill", name)
    check["link"] = {
        "type": "link",
        "name": name,
        "alt": name,
        "game-obj": "Skills",
        "aonid": aonid,
    }
    return check


def action_icon_filter(soup):
    """Move the icons after the title, where extract_action_type reads a range such as
    "[one-action] to [two-actions]"; title_pass allows one span in a heading."""
    title = soup.find("h1", class_="title")
    assert title, "The page has no title"
    icons = title.find("span", class_="action")
    if icons:
        for node in reversed([icons, *icons.next_siblings]):
            title.insert_after(node.extract())


def restructure_action_pass(details):
    assert len(details) == 1, f"Expected one section, got {len(details)}"
    action = details[0]
    action["type"] = "stat_block_section"
    action["subtype"] = "action"
    return {"type": "action", "sections": [action]}


def find_action(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "action":
            return section


def action_struct_pass(struct):
    """Read the action's name, sources, skill and fields out of its title and text."""
    action = find_action(struct)
    name = plain_text(action["name"])
    assert name and not name.startswith("("), f"The page has no action name: {name!r}"
    struct["name"] = action["name"] = name

    text, action_type = extract_action_type(action["text"])
    if action_type:
        action["action_type"] = action_type
    bs = BeautifulSoup(text, "html.parser")
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{name} has no source"
    _extract_skill(action, bs)
    _extract_called_action(action, bs)
    _extract_heightened(action, bs)
    extract_action_text(action, bs, DEFAULT_ADDON_LABELS)

    link_pass(action)
    extract_sample_tasks(action)
    for section in action["sections"]:
        _hoist_degrees(action, section)


def _extract_skill(action, bs):
    """<b>Skill </b><u><a>Athletics (Trained)</a></u>: the skill the action is rolled with."""
    label = bs.find("b", string=lambda s: s and s.strip() == "Skill")
    if not label:
        return
    value = next_content_sibling(label)
    text, link = extract_link(value.find("a"))
    match = re.fullmatch(r"(.+) \((Trained|Untrained)\)", text)
    assert match and link["game-obj"] == "Skills", f"Unknown skill: {value}"
    assert get_text(value).strip() == text, f"{action['name']}: more than one skill: {value}"
    after = next_content_sibling(value)
    assert is_tag_named(after, ["br", "hr"]), f"{action['name']}: text after the skill"
    check = _skill_check(match[1], link["aonid"])
    check["trained"] = match[2] == "Trained"
    action["checks"] = [check]
    value.decompose()
    label.decompose()


def _extract_called_action(action, bs):
    """Defend prints a copy of Raise a Shield, which has its own page: keep a link to it."""
    for div in bs.find_all("div", class_="calledAction"):
        _, link = extract_link(div.find("h3").find("a"))
        assert link["game-obj"] == "Actions", f"Not an action: {link}"
        action.setdefault("links", []).append(link)
        div.decompose()


def _extract_heightened(action, bs):
    """<hr/><b>Level (+4)</b> The damage increases: how a kineticist's action scales.

    The first rule ends the fields. A second one starts the scaling, or a Special field,
    which extract_action_text reads.
    """
    rules = bs.find_all("hr")
    if len(rules) < 2:
        return
    assert len(rules) == 2, f"{action['name']}: a third rule"
    label = next_content_sibling(rules[1])
    if str(label) != "<b>Special</b>":
        match = re.fullmatch(r"<b>\s*Level \(\+(\d+)\)\s*</b>", str(label))
        assert match, f"{action['name']}: unparsed text after a rule: {label}"
        text = nodes_after(label)
        assert text and text[-1].next_sibling is None, f"{action['name']}: two scalings"
        heightened = {"type": "stat_block_section", "subtype": "heightened"}
        heightened["increment"] = int(match[1])
        heightened["text"] = "".join(str(node.extract()) for node in text).strip()
        action["heightened"] = [heightened]
        label.decompose()
    rules[1].decompose()


def _hoist_degrees(action, section):
    """AoN prints Treat Wounds' degrees of success after its table, so they land in the
    table's section."""
    bs = BeautifulSoup(section.get("text", ""), "html.parser")
    degrees = {}
    extract_result_blocks(degrees, bs, owner_name=action["name"])
    if degrees:
        assert not action.keys() & set(RESULT_LABELS.values()), f"{action['name']}: two results"
        action.update(degrees)
        section["text"] = str(bs).strip()
