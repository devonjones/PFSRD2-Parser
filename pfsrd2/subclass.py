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
    handle_alternate_link,
    parse_universal,
)
from universal.utils import content_filter, get_text, pfs_icon_filter, pfs_pass, trim_breaks

# AoN folder -> the class that makes the choice, and what the choice is called
KINDS = {
    "ArcaneThesis": ("Wizard", "Arcane Thesis"),
    "Causes": ("Champion", "Cause"),
    "Doctrines": ("Cleric", "Doctrine"),
    "DruidicOrders": ("Druid", "Druidic Order"),
    "Methodologies": ("Investigator", "Methodology"),
    "Muses": ("Bard", "Muse"),
    "Practices": ("Animist", "Animistic Practice"),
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
            box_action_filter,
        ],
    )
    alternate_link = handle_alternate_link(details)
    (opening,) = details
    page = start_page(opening, "subclass")
    struct = {"type": "subclass", "subclass": page, "alternate_link": alternate_link}
    struct["edition"] = edition_pass(opening["sections"])
    pfs_pass(struct, page, pfs_found, stop_at_br=True)
    folder = _read_opening(struct)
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
        for tag in box.select("p.subclass-feature-description, span.subclass-feature-name"):
            tag.unwrap()
        box.unwrap()


def _creed_filter(soup):
    """Give the edicts and anathema of a cause the bold label that other entries have."""
    for paragraph in soup.select("p.hanging-indent"):
        label = paragraph.find("strong")
        assert label and get_text(label) in ("Edicts", "Anathema"), f"Not a creed: {paragraph}"
        label.name = "b"
        paragraph.insert_before(soup.new_tag("br"))
        paragraph.unwrap()


# The page


def _read_opening(struct):
    """Take the title and the source from the text. Return the folder the title links to."""
    page = struct["subclass"]
    bs = BeautifulSoup(page["text"], "html.parser")
    icon = bs.find("a", href="PFS.aspx")  # which pfs_icon_filter read
    if icon:
        icon.decompose()
    title = bs.contents[0].extract()
    struct["name"] = page["name"] = get_text(title).strip()
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    # the text goes on in the paragraph after it
    extract_bold_fields(page, bs, {"Prerequisites"}, decompose=True, stop_at_br=True)
    if "prerequisite" in page:
        page["prerequisite"] = page["prerequisite"].removeprefix(":").strip()
        extract_field_links(page, "prerequisite")
    page["text"] = trim_breaks(re.sub(r"(<br/>\s*){3,}", "<br/><br/>", str(bs)))
    return title["game-obj"]


def _read_feature(heading):
    """A headed feature, with the level it is gained at when the page prints one."""
    name, kind, level = split_heading(heading["name"])
    assert kind != "Item", f"An item outside a feature: {name}"
    return {"type": "section", "name": name, "level": level} | read_text(heading)


def _read_entry(entry):
    """Move the level in a name like "First Doctrine (1st)" to a field."""
    match = LEVEL_IN_NAME.fullmatch(entry["name"])
    return entry | {"name": match["name"], "level": int(match["level"])} if match else entry
