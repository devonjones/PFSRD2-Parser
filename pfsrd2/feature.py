"""What the class, subclass and archetype parsers share: reading headings, actions, entries and
items of a feature. The equipment parser reads its sidebars with it."""

import re

from bs4 import BeautifulSoup

from pfsrd2.action import extract_action_type
from universal.action_block import HEADINGS, extract_called_actions
from universal.universal import (
    extract_bold_fields,
    extract_field_links,
    extract_link,
    extract_sources_from_bs,
    extract_span_traits,
    get_links,
)
from universal.utils import (
    bold_cells_to_headers,
    get_text,
    has_name,
    nodes_after,
    opens_a_line,
    trim_breaks,
)

LEVEL = re.compile(r"(?:(?P<kind>Level|Item) )?(?P<level>\d+)(?(kind)|(?:st|nd|rd|th))")
LEVEL_IN_NAME = re.compile(r"(?P<name>.+) \((?P<level>\d+)(?:st|nd|rd|th)\)")
# The stat block of a siege weapon: how its lines start after the traits, and its labels
SIEGE_WEAPON_LINES = [
    *("Source", "Ammunition", "Usage", "Crew", "AC", "Hardness", "Speed", "Nethys Note:"),
    *("Aim", "Load", "Launch"),
]
SIEGE_WEAPON_LABELS = [
    *("Source", "Ammunition", "Usage", "Space", "Crew", "Proficiency"),
    *("AC", "Fort", "Ref", "Hardness", "HP", "Immunities", "Speed"),
]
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
        in_entry = not any(parent is bs for parent in bold.parents)  # one that was read already
        if in_entry or not opens_a_line(bold):
            continue
        links = get_links(bold, unwrap=True)
        entry = {"type": "section", "name": get_text(bold).strip().rstrip(":"), "links": links}
        nodes = [node.extract() for node in nodes_after(bold, stop=opens_a_line)]
        entry["text"] = trim_breaks("".join(map(str, nodes)).strip().removeprefix(":"))
        assert entry["text"], f"An entry with no text: {entry['name']}"
        if re.search(r"<li>\s*<b>", entry["text"]):
            read_entries(entry)  # a list of entries of its own
        else:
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


def sidebar_section_filter(soup):
    """Move a sidebar to the end of the page, where its heading makes it a section."""
    for sidebar in soup.select("#main div.sidebar"):
        first = sidebar.find(string=lambda text: text.strip())
        assert first and first.find_parent(HEADINGS), f"A sidebar with no heading: {sidebar}"
        content = soup.select_one("#main h1.title").parent
        content.append(sidebar.extract())
        for div in [sidebar, *sidebar.find_all("div")]:
            div.unwrap()


def read_traits(section, bs):
    """Take the traits before the source. Those after it are an action's."""
    before_source = bs.new_tag("div")
    for node in list(bs.contents):
        if has_name(node, "b") and get_text(node) == "Source":
            break
        before_source.append(node.extract())
    else:
        raise AssertionError(f"{section['name']} has no source")
    extract_span_traits(section, before_source)
    extra = get_text(before_source).strip()
    assert not extra, f"{section['name']} has text before the source: {extra}"


def read_feature(heading):
    """A headed feature, with the level it is gained at when the page prints one."""
    name, kind, level = split_heading(heading["name"])
    assert kind != "Item", f"An item outside a feature: {name}"
    feature = {"type": "section", "name": name, "level": level}
    subheadings = heading["sections"]
    if subheadings and subheadings[0]["name"] == "Legacy Content":
        assert not heading.get("text"), f"{name} has text before Legacy Content"
        heading = subheadings[0] | {"sections": subheadings[1:]}  # an <h3> holds no headings
    bs = BeautifulSoup(heading.get("text", ""), "html.parser")
    if bs.find("b", string="Source", recursive=False):
        read_traits(feature, bs)
    return feature | read_text(heading | {"text": str(bs)})


def split_siege_weapon(heading):
    """The siege weapon an innovation or archetype prints in full, as a link to the weapon's own
    page, and the HTML after its stat block. AoN prints the innovation's modifications there: a
    list, or a paragraph that starts "Choose one " and a list. They belong to the text before the
    block."""
    _, link = extract_link(BeautifulSoup(heading["name"], "html.parser").find("a"))
    name, kind, _ = split_heading(heading["name"])
    assert (name, kind) == (link["name"], "Item"), f"Not a siege weapon: {heading['name']}"
    assert not heading["sections"], f"{name} has headings under it: {heading['sections']}"
    bs = BeautifulSoup(heading["text"], "html.parser")
    block = bs.new_tag("div")
    for node in list(bs.contents):
        if has_name(node, "ul") or str(node).strip().startswith("Choose one "):
            break
        block.append(node.extract())
    labels = [get_text(bold) for bold in block.find_all("b")]
    assert labels == SIEGE_WEAPON_LABELS, f"{link['name']} has other labels: {labels}"
    extract_span_traits({}, block)
    for tag in block.find_all(["br", "hr"]):
        tag.replace_with("\n")
    lines = [line.strip() for line in get_text(block).split("\n") if line.strip()]
    assert len(lines) == len(SIEGE_WEAPON_LINES) and all(
        map(str.startswith, lines, SIEGE_WEAPON_LINES)
    ), f"{link['name']} has other lines: {lines}"
    return {"type": "section", "name": link["name"], "links": [link]}, str(bs)


def read_entry(entry):
    """Move the level in a name like "First Doctrine (1st)" to a field."""
    match = LEVEL_IN_NAME.fullmatch(entry["name"])
    if match:
        return entry | {"name": match["name"], "level": int(match["level"])}
    assert not re.search(r"\(.*\d", entry["name"]), f"Not a level: {entry['name']}"
    return entry
