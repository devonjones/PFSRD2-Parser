"""Parse the pages of the choices a class offers: a cause, a doctrine, a muse and the like."""

import os
import re
from functools import partial

from bs4 import BeautifulSoup

from pfsrd2.feature import (
    read_entry,
    read_feature,
    read_text,
    read_traits,
    sidebar_section_filter,
    split_siege_weapon,
)
from pfsrd2.lore import finish_page, start_page
from universal.action_block import box_action_filter
from universal.supersede import parse_and_write
from universal.universal import (
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_sources_from_bs,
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
    plain_text,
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
    "Eidolons": ("Summoner", "Eidolon"),
    "Elements": ("Kineticist", "Element"),
    "HuntersEdge": ("Ranger", "Hunter's Edge"),
    "HybridStudies": ("Magus", "Hybrid Study"),
    "Innovations": ("Inventor", "Innovation"),
    "Instincts": ("Barbarian", "Instinct"),
    "Methodologies": ("Investigator", "Methodology"),
    "Muses": ("Bard", "Muse"),
    "Mysteries": ("Oracle", "Mystery"),
    "Patrons": ("Witch", "Patron"),
    "Practices": ("Animist", "Animistic Practice"),
    "Rackets": ("Rogue", "Racket"),
    "ResearchFields": ("Alchemist", "Research Field"),
    "Styles": ("Swashbuckler", "Swashbuckler's Style"),
    "SubconsciousMinds": ("Psychic", "Subconscious Mind"),
    "Ways": ("Gunslinger", "Way"),
}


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
            _heading_icon_filter,
            pfs_icon_filter(pfs_found),
            partial(content_filter, hr_recursive=False),  # the navigation has an <hr> of its own
            _feature_filter,
            sidebar_section_filter,
            _creed_filter,
            _hanging_indent_filter,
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
    # AoN lists eidolons with the companions, not under their class
    linked = [] if folder == "Eidolons" else [page["class"]]
    assert classes == linked, f"{folder} is a choice of {page['class']}: {classes}"
    headings = opening["sections"]
    if headings and headings[0]["name"] == "Legacy Content":
        headings = headings[0]["sections"] + headings[1:]  # start_page took its text
    siege_weapon = []
    if headings and 'game-obj="SiegeWeapons"' in headings[0]["name"]:
        entry, rest = split_siege_weapon(headings.pop(0))
        siege_weapon.append(entry)
        page["text"] += rest
    headings = [heading for heading in headings if not _is_feat_list(heading, page["name"])]
    links = page.pop("links", [])
    page |= read_text({"text": page["text"], "sections": []})
    page["links"] = links + page.get("links", [])
    page["sections"] = siege_weapon + [read_entry(entry) for entry in page["sections"]]
    page["sections"] += [read_feature(heading) for heading in headings]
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


def _heading_icon_filter(soup):
    """Drop the PFS icon of an oracle's curse, which repeats the icon of the page."""
    for icon in soup.select('#main h2 img[alt^="PFS"]'):
        of_page = soup.select_one('#main h1.title img[alt^="PFS"]')
        assert of_page and of_page["alt"] == icon["alt"], f"Not the page's PFS status: {icon}"
        link = icon.find_parent("a")
        assert not get_text(link).strip(), f"Text in the link of a PFS icon: {link}"
        link.decompose()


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


def _hanging_indent_filter(soup):
    """Put each stage of a remastered oracle's curse on a line of its own."""
    for stage in soup.select("span.hanging-indent"):
        stage.insert_after(soup.new_tag("br"))
        stage.unwrap()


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
    read_traits(page, bs)
    names = {trait["name"] for trait in page.get("traits", [])}
    if folder == "Eidolons":  # its traits are those of a creature
        assert "Eidolon" in names, f"{struct['name']} has traits: {names}"
        _join_statistics(bs)
    else:
        assert names <= {"Uncommon", "Rare", "Unique"}, f"{struct['name']} has traits: {names}"
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    # the text goes on in the paragraph after these labels
    extract_bold_fields(page, bs, {"Access", "Prerequisites"}, decompose=True, stop_at_br=True)
    for key in ("access", "prerequisite"):
        if key not in page:
            continue
        page[key] = page[key].removeprefix(":").strip()
        assert page[key], f"{struct['name']} has an empty {key}"
        extract_field_links(page, key)
    page["text"] = collapse_breaks(str(bs))


def _join_statistics(bs):
    """Replace the two rules AoN draws between an eidolon's statistics. Any other rule among
    them fails."""
    rules = bs.find_all("hr", recursive=False)
    below = [get_text(rule.find_next_sibling()) for rule in rules]
    assert below == ["Size", "Eidolon Abilities"], f"Rules above {below}"
    for rule in rules:
        rule.replace_with(bs.new_tag("br"))


def _is_feat_list(heading, element):
    """Whether this is the link AoN puts on an element's page to a list of its feats."""
    if heading["name"] != "Impulse Feats":
        return False
    text = plain_text(heading["text"])
    assert text == f"Click here for a list of all {element} impulse feats.", f"Not a link: {text}"
    assert not heading["sections"], f"Headings under the link to the feats: {heading['sections']}"
    return True
