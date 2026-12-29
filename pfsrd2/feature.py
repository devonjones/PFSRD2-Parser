"""What the class and subclass parsers share: reading the headings, actions, named entries and
items of a feature. The equipment parser reads its sidebars with it."""

import re

from bs4 import BeautifulSoup

from pfsrd2.action import extract_action_type
from universal.action_block import extract_called_actions
from universal.universal import (
    extract_bold_fields,
    extract_field_links,
    extract_sources_from_bs,
    extract_span_traits,
    get_links,
)
from universal.utils import bold_cells_to_headers, get_text, nodes_after, opens_a_line, trim_breaks

LEVEL = re.compile(r"(?:(?P<kind>Level|Item) )?(?P<level>\d+)(?(kind)|(?:st|nd|rd|th))")
# Words that print sets in bold in the middle of a sentence or a list. Any other bold is a
# label, and one that is not read as a label fails.
TERMS = {
    "Bomber",
    "Chirurgeon",
    "Mutagenist",
    "Toxicologist",
    "Harrow",
    "Cosmic Caravan",
    "Dragon Empires Zodiac",
    "impulse attack roll",
    "critical blast",
    "elemental resistance",
    "impulse junction",
    "aura junction",
    "skill junction",
}


def split_heading(html):
    """A heading's name, and the level printed at its right with what the level is of."""
    bs = BeautifulSoup(html, "html.parser")
    right = bs.find("span")
    if not right:
        return get_text(bs).strip(), None, None
    match = LEVEL.fullmatch(get_text(right.extract()))
    assert match, f"Not a level: {html}"
    return get_text(bs).strip(), match["kind"], int(match["level"])


def read_text(section):
    """The actions, sources, named entries, subheadings, links and text of a feature or
    subheading."""
    bs = BeautifulSoup(section.get("text", ""), "html.parser")
    for box in bs.select("div.calledAction"):
        box.insert_after(bs.new_tag("br"), bs.new_tag("br"))  # the text goes on after the box
    read = {"abilities": extract_called_actions(bs)}
    for ability in read["abilities"]:
        read_entries(ability)
    sources = extract_sources_from_bs(bs)
    if sources:  # a heading from another book
        read["sources"] = sources
    stray = bs.find("b", string=re.compile(r"^\s*Source\b"))
    assert not stray, f"A source that was not read: {stray.parent}"
    read["text"] = str(bs)
    read_entries(read)
    for sub in section["sections"]:
        name, kind, level = split_heading(sub["name"])
        subsection = {"type": "section", "name": name} | read_text(sub)
        if kind == "Item":  # a version of the item under the heading before
            subsection["level"] = level
            read["sections"][-1]["sections"].append(subsection)
        else:
            assert level is None, f"A level on a heading inside a feature: {name}"
            read["sections"].append(subsection)
    return read


def read_entries(section):
    """Move the named entries of section["text"] into section["sections"]. An entry goes on
    to the next one, and what is left stays as the text."""
    bs = BeautifulSoup(section.get("text", ""), "html.parser")
    for table in bs.find_all("table"):
        bold_cells_to_headers(table)
    if bs.find("b", string="Usage"):
        _read_item(section, bs)
    for bold in bs.find_all("b", string=list(TERMS)):
        before = bold.previous_sibling
        if isinstance(before, str) and before.strip():
            bold.unwrap()
    section["sections"] = []
    for bold in bs.find_all("b"):
        if not opens_a_line(bold):
            continue
        links = get_links(bold, unwrap=True)
        entry = {"type": "section", "name": get_text(bold).strip().rstrip(":"), "links": links}
        nodes = [node.extract() for node in nodes_after(bold, stop=opens_a_line)]
        entry["text"] = trim_breaks("".join(map(str, nodes)).strip().removeprefix(":"))
        assert entry["text"], f"An entry with no text: {entry['name']}"
        extract_field_links(entry, "text")
        section["sections"].append(entry)
        bold.decompose()
    for tag in bs.find_all(["ul", "hr"]):
        if not get_text(tag).strip():
            tag.replace_with(bs.new_tag("br"), bs.new_tag("br"))
    section["text"] = str(bs)
    extract_field_links(section, "text")


def read_sidebar(div):
    """A sidebar as a section: its name in the h2, prose, then any named entries."""
    name = get_text(div.find("h2").extract()).strip()
    section = {"type": "section", "name": name, "text": div.decode_contents()}
    read_entries(section)
    return section


def _read_item(section, bs):
    """The traits and fields of an item printed in a feature."""
    extract_span_traits(section, bs)
    bs.find("hr").replace_with(bs.new_tag("br"))
    extract_bold_fields(section, bs, {"Usage", "Bulk", "Activate"}, decompose=True, stop_at_br=True)
    section["activate"], section["action_type"] = extract_action_type(section["activate"])
