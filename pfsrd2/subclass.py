"""Parse the pages of the choices a class offers: a cause, a doctrine, a muse and the like."""

import os
import re
from functools import partial

from bs4 import BeautifulSoup

from pfsrd2.feature import read_text, split_heading
from pfsrd2.lore import finish_page, start_page
from universal.action_block import box_action_filter
from universal.supersede import parse_and_write
from universal.universal import (
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_sources_from_bs,
    extract_span_traits,
    extract_title_link,
    handle_alternate_link,
    parse_universal,
)
from universal.utils import (
    collapse_breaks,
    content_filter,
    get_text,
    has_name,
    pfs_icon_filter,
    pfs_pass,
)

# AoN folder -> the class that makes the choice, and what the choice is called
KINDS = {
    "ArcaneSchools": ("Wizard", "Arcane School"),
    "ArcaneThesis": ("Wizard", "Arcane Thesis"),
    "Bloodlines": ("Sorcerer", "Bloodline"),
    "Causes": ("Champion", "Cause"),
    "ConsciousMinds": ("Psychic", "Conscious Mind"),
    "Doctrines": ("Cleric", "Doctrine"),
    "DruidicOrders": ("Druid", "Druidic Order"),
    "HybridStudies": ("Magus", "Hybrid Study"),
    "Instincts": ("Barbarian", "Instinct"),
    "Methodologies": ("Investigator", "Methodology"),
    "Muses": ("Bard", "Muse"),
    "Patrons": ("Witch", "Patron"),
    "Practices": ("Animist", "Animistic Practice"),
    "Rackets": ("Rogue", "Racket"),
    "ResearchFields": ("Alchemist", "Research Field"),
    "Styles": ("Swashbuckler", "Swashbuckler's Style"),
}
LEVEL_IN_NAME = re.compile(r"(?P<name>.+) \((?P<level>\d+)(?:st|nd|rd|th)\)")


def parse_subclass(filename, options):
    return parse_and_write(filename, options, _subclass_struct, "subclasses", unique=True)


def _subclass_struct(filename, options):
    """Every pass up to a validated subclass; parse_and_write decides whether to write it."""
    classes, pfs_found = [], []
    details = parse_universal(
        filename,
        max_title=3,
        cssclass="main",
        pre_filters=[
            _nav_class_filter(classes),
            pfs_icon_filter(pfs_found),
            partial(content_filter, hr_recursive=False),  # the navigation has an <hr> of its own
            _feature_filter,
            _creed_filter,
            _rarity_filter,
            box_action_filter,
        ],
    )
    alternate_link = handle_alternate_link(details)
    (opening,) = details
    page = start_page(opening, "subclass")
    struct = {"type": "subclass", "subclass": page, "alternate_link": alternate_link}
    struct["edition"] = edition_pass(opening["sections"])
    pfs_pass(struct, page, pfs_found, stop_at_br=True)
    folder = os.path.basename(filename).split(".")[0]
    _read_opening(struct, folder)
    page["class"], page["kind"] = KINDS[folder]
    assert classes == [page["class"]], f"{folder} is a choice of {page['class']}: {classes}"
    headings = opening["sections"]
    if headings and headings[0]["name"] == "Legacy Content":
        headings = headings[0]["sections"] + headings[1:]  # start_page took its text
    links = page.pop("links", [])
    page |= read_text({"text": page["text"], "sections": []})
    page["links"] = links + page.get("links", [])
    page["sections"] = [_read_entry(entry) for entry in page["sections"]]
    page["sections"] += [_read_feature(heading) for heading in headings]
    finish_page(struct, filename, options)
    return struct


# Pre-filters: run before parse_universal takes the page apart


def _nav_class_filter(classes):
    """A pre-filter that appends the class whose details the navigation links to."""

    def read_class(soup):
        for link in soup.find(id="main").select('a[href^="Classes.aspx?ID="]'):
            name = get_text(link).strip()
            if name.endswith(" Details"):
                classes.append(name.removesuffix(" Details"))

    return read_class


def _feature_filter(soup):
    """Unwrap the boxes AoN prints features in, so that their headings are read as headings."""
    for box in soup.select("div.subclass-feature"):
        for name in box.select("span.subclass-feature-name"):
            assert name.find_parent(re.compile("^h[1-6]$")), f"Not a feature's heading: {name}"
        for tag in box.select("p.subclass-feature-description, span.subclass-feature-name"):
            tag.unwrap()
        box.unwrap()


def _creed_filter(soup):
    """Give the edicts and anathema of a cause the bold label that other entries have."""
    for paragraph in soup.select("p.hanging-indent"):
        label = paragraph.find("strong")
        assert label and get_text(label) in ("Edicts", "Anathema"), f"Not a creed: {paragraph}"
        label.name = "b"
    stray = soup.find("strong", string=re.compile("Edict|Anathema"))
    assert not stray, f"A creed outside a hanging indent: {stray.parent}"


def _rarity_filter(soup):
    """Print marks the uncommon spells of a list with a superscript, which AoN puts in the
    spell's link or right after it. Spell it out after the link."""
    for mark in soup.select("#main sup"):
        if mark.select_one('a[href^="Sources.aspx?ID="]'):  # the errata of a source
            continue
        link = mark.find_parent("a") or mark.previous_sibling
        assert get_text(mark) == "U" and has_name(link, "a"), f"Not a rarity: {mark.parent}"
        assert link["href"].startswith("Spells.aspx?ID="), f"Not a spell: {link}"
        mark.extract()
        link.insert_after(" (uncommon)")


# The page


def _read_opening(struct, folder):
    """Take the title, traits, source, access and prerequisites from the text."""
    page = struct["subclass"]
    bs = BeautifulSoup(page["text"], "html.parser")
    struct["name"] = page["name"] = extract_title_link(bs, folder)
    before_source = bs.new_tag("div")  # traits after the source are an action's
    for node in list(bs.contents):
        if has_name(node, "b") and get_text(node) == "Source":
            break
        before_source.append(node.extract())
    extract_span_traits(page, before_source)
    names = {trait["name"] for trait in page.get("traits", [])}
    assert names <= {"Uncommon", "Rare", "Unique"}, f"{struct['name']} has traits: {names}"
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    extra = get_text(before_source).strip()
    assert not extra, f"{struct['name']} has text before the source: {extra}"
    # the text goes on in the paragraph after these labels
    extract_bold_fields(page, bs, {"Access", "Prerequisites"}, decompose=True, stop_at_br=True)
    for key in ("access", "prerequisite"):
        if key not in page:
            continue
        page[key] = page[key].removeprefix(":").strip()
        assert page[key], f"{struct['name']} has an empty {key}"
        extract_field_links(page, key)
    page["text"] = collapse_breaks(str(bs))


def _read_feature(heading):
    """A headed feature, with the level it is gained at when the page prints one."""
    name, kind, level = split_heading(heading["name"])
    assert kind != "Item", f"An item outside a feature: {name}"
    return {"type": "section", "name": name, "level": level} | read_text(heading)


def _read_entry(entry):
    """Move the level in a name like "First Doctrine (1st)" to a field."""
    match = LEVEL_IN_NAME.fullmatch(entry["name"])
    if match:
        return entry | {"name": match["name"], "level": int(match["level"])}
    assert not re.search(r"\(.*\d", entry["name"]), f"Not a level: {entry['name']}"
    return entry
