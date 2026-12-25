import re
from functools import partial

from bs4 import BeautifulSoup

from pfsrd2.action import extract_action_type
from pfsrd2.lore import finish_page, read_introduction, read_lore, start_page
from universal.action_block import box_action_filter, extract_called_actions
from universal.supersede import parse_and_write
from universal.universal import (
    build_object,
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_span_traits,
    get_links,
    handle_alternate_link,
    parse_universal,
)
from universal.utils import (
    content_filter,
    get_text,
    nodes_after,
    opens_a_line,
    pfs_icon_filter,
    pfs_pass,
    split_maintain_parens,
    trim_breaks,
)

ATTRIBUTE = "STRENGTH|DEXTERITY|CONSTITUTION|INTELLIGENCE|WISDOM|CHARISMA"
KEY_ATTRIBUTE = re.compile(
    rf"Key (?:Ability|Attribute): (?P<names>(?:{ATTRIBUTE})(?: OR (?:{ATTRIBUTE}))*)"
    r"(?P<other> OR OTHER)?"
)
HIT_POINTS = re.compile(r"Hit Points: (\d+) plus your Constitution modifier")
PROFICIENCIES = {
    "Perception": "perception",
    "Saving Throws": "saving_throws",
    "Skills": "skills",
    "Attacks": "attacks",
    "Defenses": "defenses",
    "Class DC": "class_dc",
    "Spells": "spells",
}
PROFICIENCY = re.compile(r"(?P<rank>Untrained|Trained|Expert) in (?P<name>.+)")
ADDITIONAL_SKILLS = re.compile(
    r"a number of (?:additional )?skills equal to (\d+) plus your Intelligence modifier"
)
SLOT_COLUMNS = ["1st", "2nd", "3rd", *(f"{rank}th" for rank in range(4, 11))]
LEVEL = re.compile(r"(Level|Item) (\d+)")
# Print gives the feature another name in the advancement table: Player Core heads the
# witch's section "Hex Spells", and lists "hexes" at level 1.
NAMES_IN_TABLE = {("Witch", "Hex Spells"): "hexes"}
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


def parse_class(filename, options):
    return parse_and_write(filename, options, _class_struct)


def _class_struct(filename, options):
    """Every pass up to a validated class; parse_and_write decides whether to write it."""
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=3,
        cssclass="main",
        pre_filters=[
            pfs_icon_filter(pfs_found),
            partial(content_filter, hr_recursive=False),  # the navigation has an <hr> of its own
            _repeated_sidebar_filter,
            box_action_filter,
        ],
    )
    alternate_link = handle_alternate_link(details)
    opening, roleplaying, proficiencies, features = details
    page = start_page(opening, "class")
    headings = [(section["name"], section["sections"]) for section in opening["sections"]]
    # start_page took the text under Legacy Content
    assert headings in ([], [("Legacy Content", [])]), f"A heading in the opening: {headings}"
    struct = {"type": "class", "class": page, "alternate_link": alternate_link}
    struct["edition"] = edition_pass(opening["sections"])
    pfs_pass(struct, page, pfs_found, stop_at_br=True)
    _read_opening(struct)
    for section, title in (
        (roleplaying, f"Roleplaying the {struct['name']}"),
        (proficiencies, "Initial Proficiencies"),
        (features, "Class Features"),
    ):
        assert section["name"] == title, f"Expected {title}: {section['name']}"
    assert not roleplaying.get("text"), f"Text above the roleplaying: {roleplaying}"
    read_lore(page, roleplaying["sections"])
    page["roleplaying"] = page.pop("sections")
    page["proficiencies"] = _read_proficiencies(proficiencies)
    _read_tables(page, features["text"])
    page["features"] = [_read_feature(feature) for feature in features["sections"]]
    _check_levels(page)
    finish_page(struct, filename, options)
    return struct


# Pre-filters: repairs done before parse_universal takes the page apart


def _repeated_sidebar_filter(soup):
    """Drop a sidebar that AoN also prints in the text beside it, under the same heading."""
    main = soup.find(id="main")
    for sidebar in main.select("div.sidebar"):
        text = "".join(get_text(sidebar.extract()).split())
        assert text in "".join(get_text(main).split()), f"Printed only in a sidebar: {text}"


# The opening: title, summary, key attribute, Hit Points and sidebars


def _read_opening(struct):
    page = struct["class"]
    bs = BeautifulSoup(page.pop("text"), "html.parser")
    bs.find("a", href="PFS.aspx").decompose()  # the icon, which pfs_icon_filter read
    struct["name"] = page["name"] = str(bs.contents[0].extract()).strip()
    extract_bold_fields(page, bs, {"Access"}, decompose=True, stop_at_br=True)
    if "access" in page:
        page["access"] = page["access"].removeprefix(":").strip()
    sidebars = [_read_sidebar(div.extract()) for div in bs.select("div.sidebar-nofloat")]
    page["key_terms"] = next((box for box in sidebars if box["name"] == "Key Terms"), None)
    page["sidebars"] = [box for box in sidebars if box is not page["key_terms"]]
    match, text = _take_statistic(bs, KEY_ATTRIBUTE)
    page["key_attribute"] = {
        "type": "stat_block_section",
        "subtype": "key_attribute",
        "attributes": [name.capitalize() for name in match["names"].split(" OR ")],
        "or_other": bool(match["other"]) or None,
        "text": text,
    }
    match, text = _take_statistic(bs, HIT_POINTS)
    page["hit_points"] = {
        "type": "stat_block_section",
        "subtype": "class_hit_points",
        "value": int(match[1]),
        "text": text,
    }
    read_introduction(struct, page, bs, "Classes")
    assert not page["text"], f"Unknown text in the opening: {page['text']}"


def _take_statistic(bs, pattern):
    """Remove a bold statistic and the text under it. Return its match and the text."""
    ((bold, match),) = [(b, m) for b in bs.find_all("b") if (m := pattern.fullmatch(get_text(b)))]
    text = trim_breaks("".join(str(node.extract()) for node in nodes_after(bold)))
    bold.decompose()
    assert text and "<" not in text, f"Unknown text under {match[0]}: {text}"
    return match, text


def _read_sidebar(div):
    name = get_text(div.find("h2").extract()).strip()
    section = {"type": "section", "name": name, "text": div.decode_contents()}
    _read_entries(section)
    return section


# Proficiencies and tables


def _read_proficiencies(section):
    read = {
        "type": "stat_block_section",
        "subtype": "class_proficiencies",
        "text": section["text"],
    }
    for sub in section["sections"]:
        key = PROFICIENCIES[sub["name"]]
        assert key not in read and not sub["sections"], f"A heading twice or inside: {sub['name']}"
        read[key] = [
            _read_proficiency(line) for line in re.split(r"<br/?>", sub["text"]) if line.strip()
        ]
        assert read[key], f"Nothing under {sub['name']}"
    numbers = [ADDITIONAL_SKILLS.fullmatch(skill["name"]) for skill in read["skills"]]
    (read["additional_skills"],) = [int(match[1]) for match in numbers if match]
    return read


def _read_proficiency(line):
    bs = BeautifulSoup(line, "html.parser")
    links = get_links(bs, unwrap=True)
    match = PROFICIENCY.fullmatch(get_text(bs).strip())
    assert match and not PROFICIENCY.search(match["name"]), f"Unknown proficiency: {line}"
    keys = {"rank": match["rank"].lower(), "links": links}
    return build_object("stat_block_section", "proficiency", match["name"], keys)


def _read_tables(page, html):
    """The features gained at each level, and the spell slots of a spellcaster."""
    bs = BeautifulSoup(html, "html.parser")
    tables = [table.extract() for table in bs.find_all("table")]
    text = str(bs)
    levels = _read_rows(tables.pop(0), ["Your Level", "Class Features"])
    page["advancement"] = {
        "type": "stat_block_section",
        "subtype": "advancement",
        "text": text,
        "levels": [
            {"level": level, "features": split_maintain_parens(features, ",")}
            for level, (features,) in enumerate(levels, 1)
        ],
    }
    if tables:
        (table,) = tables
        page["spell_slots"] = _read_spell_slots(table)


def _read_spell_slots(table):
    feet = [get_text(foot.extract()) for foot in table.find_all("tfoot")]
    assert len(feet) < 2, f"Two footnotes: {feet}"
    footnote = " ".join("".join(feet).replace("†", " †").split())
    columns = SLOT_COLUMNS[: len(table.find("tr").find_all(["td", "th"])) - 2]
    ranks = [column[:-2] for column in columns]
    rows = _read_rows(table, ["Your Level", "Cantrips", *columns])
    marks = set(re.findall("[*†]", "".join(cell for row in rows for cell in row)))
    assert marks == set(re.findall("[*†]", footnote)), f"{marks} are not in: {footnote}"
    return {
        "type": "stat_block_section",
        "subtype": "class_spell_slots",
        "rows": [
            {"level": level, "cantrips": cantrips, "slots": dict(zip(ranks, slots, strict=True))}
            for level, (cantrips, *slots) in enumerate(rows, 1)
        ],
        "footnote": footnote,
    }


def _read_rows(table, columns):
    """The cells of levels 1 to 20, without the level."""
    header, *rows = [
        [get_text(cell).strip() for cell in row.find_all(["td", "th"])]
        for row in table.find_all("tr")
    ]
    assert header == columns, f"Unknown columns: {header}"
    levels = [str(level) for level in range(1, 21)]
    assert [row[0] for row in rows] == levels, f"Not levels 1 to 20: {rows}"
    for row in rows:
        assert len(row) == len(columns) and all(row), f"A row with a cell missing: {row}"
    return [row[1:] for row in rows]


# Features


def _read_feature(section):
    name, kind, level = _split_heading(section["name"])
    assert kind != "Item", f"An item outside a feature: {name}"
    # _check_levels looks for the features with no level in the table
    keys = {"level": level or 1, "level_printed": bool(level)}
    return build_object("stat_block_section", "class_feature", name, keys) | _read_text(section)


def _split_heading(html):
    """A heading's name, and the level printed at its right with what the level is of."""
    bs = BeautifulSoup(html, "html.parser")
    right = bs.find("span")
    if not right:
        return get_text(bs).strip(), None, None
    match = LEVEL.fullmatch(get_text(right.extract()))
    assert match, f"Not a level: {html}"
    return get_text(bs).strip(), match[1], int(match[2])


def _read_text(section):
    """The actions, named entries, subheadings, links and text of a feature or subheading."""
    bs = BeautifulSoup(section["text"], "html.parser")
    for box in bs.select("div.calledAction"):
        box.insert_after(bs.new_tag("br"), bs.new_tag("br"))  # the text goes on after the box
    read = {"abilities": extract_called_actions(bs)}
    for ability in read["abilities"]:
        _read_entries(ability)
    read["text"] = str(bs)
    _read_entries(read)
    for sub in section["sections"]:
        name, kind, level = _split_heading(sub["name"])
        subsection = {"type": "section", "name": name} | _read_text(sub)
        if kind == "Item":  # a version of the item under the heading before
            subsection["level"] = level
            read["sections"][-1]["sections"].append(subsection)
        else:
            assert level is None, f"A level on a heading inside a feature: {name}"
            read["sections"].append(subsection)
    return read


def _read_entries(section):
    """Move the named entries of section["text"] into section["sections"]. An entry goes on
    to the next one, and what is left stays as the text."""
    bs = BeautifulSoup(section.get("text", ""), "html.parser")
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


def _read_item(section, bs):
    """The traits and fields of an item printed in a feature."""
    extract_span_traits(section, bs)
    bs.find("hr").replace_with(bs.new_tag("br"))
    extract_bold_fields(section, bs, {"Usage", "Bulk", "Activate"}, decompose=True, stop_at_br=True)
    section["activate"], section["action_type"] = extract_action_type(section["activate"])


def _check_levels(page):
    """The features are printed in order of level. One with no level is gained at level 1, so
    the table lists it there."""
    levels = [feature["level"] for feature in page["features"]]
    assert levels == sorted(levels), f"The features are not in order: {levels}"
    listed = ", ".join(page["advancement"]["levels"][0]["features"]).lower().replace("’", "'")
    for feature in page["features"]:
        if feature.pop("level_printed"):
            continue
        name = NAMES_IN_TABLE.get((page["name"], feature["name"]), feature["name"])
        name = name.lower().replace("’", "'").removesuffix("s")
        assert re.search(rf"\b{re.escape(name)}", listed), f"{name} is not at level 1: {listed}"
