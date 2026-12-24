import re
import sys

from bs4 import BeautifulSoup

from pfsrd2.ancestry_lore import (
    credited_sources,
    read_introduction,
    read_lore,
    start_ancestry,
)
from pfsrd2.license import license_consolidation_pass, license_pass, licensed_books
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.traits import trait_db_pass
from universal.ability import parse_ability_from_html
from universal.action_block import called_ability, extract_called_actions
from universal.markdown import forbid_labels
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    build_object,
    edition_pass,
    extract_field_links,
    extract_link_list,
    extract_members,
    game_id_pass,
    get_links,
    handle_alternate_link,
    image_clearance_pass,
    parse_universal,
)
from universal.utils import (
    bold_cells_to_headers,
    content_filter,
    get_text,
    nodes_after,
    pfs_icon_filter,
    pfs_pass,
    plain_text,
    remove_empty_fields,
    strip_block_tags,
    trim_breaks,
)

ATTRIBUTES = {"Strength", "Dexterity", "Constitution", "Intelligence", "Wisdom", "Charisma"}
SIZE = "Tiny|Small|Medium|Large"
SENSES = {"Darkvision", "Low-Light Vision"}
SIZES = re.compile(rf"(?P<note>[^:]+: )?(?P<sizes>(?:{SIZE})(?:(?:, or |, | or )(?:{SIZE}))*)")
HIT_POINTS_FOR_SIZE = rf"(\d+) HP if you're ((?:{SIZE})(?: or (?:{SIZE}))?)"
HIT_POINTS_BY_SIZE = re.compile(
    r"Your ancestry Hit Points depend on the size you choose \(see below\): "
    rf"{HIT_POINTS_FOR_SIZE}(?:, (?:or )?{HIT_POINTS_FOR_SIZE})+\."
)
SPEED = re.compile(r"(?:(?P<type>[A-Z][a-z]+) )?(?P<feet>\d+) feet")
MORE_LANGUAGES = re.compile(
    r"Additional languages equal to (?P<base>1 \+ )?your Intelligence modifier "
    r"\(if (?:it['’]s |it is )?positive\)\. "
    r"Choose from (?P<choices>.+?),* (?:and|or) any other languages to which you have access "
    r"\(such as (?:the )?languages prevalent (?:in|to) your [^()]+\)\.?(?: At the GM['’]s discretion, .+\.)?"
)
UNLINKED_LANGUAGES = {"Tang"}  # AoN has no page for it
UNLISTED_LANGUAGES = {"the list of common languages", "any Common language"}
# Pages of lore and no statistics: versatile heritages, Half-Elf and Half-Orc. They belong
# with the Heritages records (PFSRD2-Parser-8hva).
LORE_PAGES = {
    7,
    8,
    *range(22, 27),
    28,
    29,
    *range(32, 38),
    51,
    57,
    58,
    *range(67, 71),
    85,
    86,
    87,
    94,
}


def parse_ancestry(filename, options):
    if any(filename.endswith(f".ID_{page}.html") for page in LORE_PAGES):
        with open(filename) as page:
            assert "Mechanics</h1>" not in page.read(), f"{filename} has statistics now"
        sys.stderr.write(f"{filename}: skipped, a heritage's lore\n")
        return None
    return parse_and_write(filename, options, _ancestry_struct)


def _ancestry_struct(filename, options):
    """Every pass up to a validated ancestry; parse_and_write decides whether to write it."""
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=3,
        cssclass="main",
        pre_filters=[pfs_icon_filter(pfs_found), content_filter],
    )
    alternate_link = handle_alternate_link(details)
    assert len(details) == 2, f"Expected the lore and the mechanics, got {len(details)} sections"
    lore, mechanics = details
    struct = {"type": "ancestry", "ancestry": start_ancestry(lore)}
    ancestry = struct["ancestry"]
    if alternate_link:
        struct["alternate_link"] = alternate_link
    # AoN marks its legacy pages. Automaton (48) is a reissued page of a book whose
    # source record is legacy, so the page decides, as it does for that book's feats.
    struct["edition"] = edition_pass(lore["sections"])
    pfs_pass(struct, ancestry, pfs_found)
    read_introduction(struct)
    read_lore(ancestry, lore["sections"])
    _read_mechanics(ancestry, mechanics)
    aon_pass(struct, filename.split("/")[-1])
    game_id_pass(struct)
    books = licensed_books(struct["sources"], credited_sources(ancestry))
    trait_db_pass(struct)
    image_clearance_pass(struct, "ancestry")
    license_pass(struct, books)
    license_consolidation_pass(struct)
    strip_block_tags(struct)
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=forbid_labels)
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "ancestry.schema.json")
    return struct


def _read_mechanics(ancestry, mechanics):
    assert mechanics["name"] == f"{ancestry['name']} Mechanics", mechanics["name"]
    assert not mechanics.get("text"), f"Text above the mechanics: {mechanics['text']}"
    ancestry["senses"], ancestry["abilities"] = [], []
    readers = dict(_STATISTICS)
    for section in _join_tables(mechanics["sections"]):
        assert not section["sections"], f"A heading inside {section['name']}"
        reader = readers.pop(section["name"], None)
        assert reader or section["name"] not in _STATISTICS, f"Two {section['name']} headings"
        if reader:
            reader(ancestry, section["text"])
        else:
            assert not re.search(
                r"(?i)\b(boost|flaw)", section["name"]
            ), f"Unknown: {section['name']}"
            _read_ability(ancestry, section)
    if "hit_points_by_size" in ancestry:
        sizes = [size for row in ancestry["hit_points_by_size"] for size in row["sizes"]]
        assert sizes == ancestry["sizes"], f"Hit points for {sizes}, not {ancestry['sizes']}"


def _join_tables(sections):
    """Put a table that AoN gives a heading of its own back in the ability above it."""
    joined = []
    for section in sections:
        if re.match(r"Table \d+[-–]\d+: ", section["name"]):
            table = BeautifulSoup(section["text"], "html.parser")
            bold_cells_to_headers(table)
            joined[-1]["text"] += f"<br/><br/>{section['name']}<br/>{table}"
        else:
            joined.append(section)
    return joined


def _lines(html):
    return [line.strip() for line in re.split(r"<br/?>", html) if line.strip()]


def _read_hit_points(ancestry, html):
    text = plain_text(html)
    if text.isdigit():
        ancestry["hit_points"] = int(text)
        return
    assert HIT_POINTS_BY_SIZE.fullmatch(text), f"Unknown hit points: {text}"
    ancestry["hit_points_by_size"] = [
        {
            "type": "stat_block_section",
            "subtype": "size_hit_points",
            "sizes": re.findall(SIZE, sizes),
            "hit_points": int(hit_points),
        }
        for hit_points, sizes in re.findall(HIT_POINTS_FOR_SIZE, text)
    ]


def _read_size(ancestry, html):
    match = SIZES.fullmatch(" ".join(_lines(html)))
    assert match, f"Unknown size: {html}"
    ancestry["sizes"] = re.findall(SIZE, match["sizes"])
    ancestry["size_note"] = match["note"] and match["note"].strip(": ")


def _read_speed(ancestry, html):
    if plain_text(html) == "Determined by your heritage":
        ancestry["speed_note"] = plain_text(html)
        return
    matches = [SPEED.fullmatch(line) for line in _lines(html)]
    assert matches and all(matches), f"Unknown speed: {html}"
    kinds = [(match["type"] or "walk").lower() for match in matches]
    assert len(kinds) == len(set(kinds)), f"Two speeds of one type: {html}"
    ancestry["speed"] = {
        "type": "stat_block_section",
        "subtype": "speeds",
        "movement": [
            build_object(
                "stat_block_section",
                "speed",
                match[0].lower(),
                {"movement_type": kind, "value": int(match["feet"])},
            )
            for kind, match in zip(kinds, matches, strict=True)
        ],
    }


def _read_boosts(ancestry, html):
    lines = _lines(html)
    boosts = {"type": "stat_block_section", "subtype": "ancestry_attribute_boosts"}
    if lines in (["Two free ability boosts"], ["Two free attribute boosts"]):
        boosts["free"] = 2
    else:
        *attributes, free = lines
        assert free == "Free" and _are_attributes(attributes), f"Unknown boosts: {html}"
        boosts["attributes"], boosts["free"] = attributes, 1
    ancestry["attribute_boosts"] = boosts


def _are_attributes(names):
    return bool(names) and len(names) == len(ATTRIBUTES.intersection(names))


def _read_flaw(ancestry, html):
    ancestry["attribute_flaws"] = _lines(html)
    assert _are_attributes(ancestry["attribute_flaws"]), f"Unknown flaw: {html}"


def _read_languages(ancestry, html):
    *granted, more = _lines(html)
    match = MORE_LANGUAGES.fullmatch(more)
    assert match, f"Unknown additional languages: {more}"
    additional = {"type": "stat_block_section", "subtype": "additional_languages", "text": more}
    additional["base"] = 1 if match["base"] else 0
    if plain_text(match["choices"]) not in UNLISTED_LANGUAGES:
        listed = re.sub(r",? and (?=<a )", ", ", match["choices"])
        additional["choices"] = extract_members(listed, "language")
    extract_field_links(additional, "text")
    for choice in additional.get("choices", []):
        link = choice["link"]
        if link:
            additional["links"].remove(link)
            assert link["game-obj"] == "Languages", f"Not a language: {link}"
            assert link["name"] == choice["name"], f"Text beside a language: {choice['name']}"
        else:
            assert choice["name"] in UNLINKED_LANGUAGES, f"Unknown language: {choice['name']}"
    known = [
        build_object("stat_block_section", "language", link["name"], {"link": link})
        for link in extract_link_list(", ".join(granted), "Languages")
    ]
    ancestry["languages"] = {
        "type": "stat_block_section",
        "subtype": "ancestry_languages",
        "granted": known,
        "additional": additional,
    }


def _read_ability(ancestry, section):
    title = BeautifulSoup(section["name"], "html.parser")
    links = get_links(title, unwrap=True)
    assert len(links) < 2, f"Two links in a heading: {title}"
    name, link = get_text(title).strip(), links[0] if links else None
    bs = BeautifulSoup(section["text"], "html.parser")
    if name in SENSES:
        sense = build_object("stat_block_section", "sense", name, {"link": link, "text": str(bs)})
        extract_field_links(sense, "text")
        ancestry["senses"].append(sense)
        return
    called = _extract_afflictions(bs)  # while the box they are printed in is still there
    called = extract_called_actions(bs) + called
    ability = parse_ability_from_html(name, str(bs).strip(), "ancestry", link=link)
    ability["abilities"] = called
    ancestry["abilities"].append(ability)


def _extract_afflictions(bs):
    """An affliction an action inflicts, printed at the end of the action's box."""
    afflictions = []
    for label in bs.find_all("b", string="Saving Throw"):
        bold = label.find_previous_sibling("b")
        html = "".join(str(node.extract()) for node in nodes_after(bold, stop=lambda _: False))
        afflictions.append(called_ability(get_text(bold).strip(), trim_breaks(html)))
        bold.decompose()
    return afflictions


_STATISTICS = {
    "Hit Points": _read_hit_points,
    "Size": _read_size,
    "Speed": _read_speed,
    "Attribute Boosts": _read_boosts,
    "Attribute Flaw": _read_flaw,
    "Languages": _read_languages,
}
