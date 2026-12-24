import re
import sys

from bs4 import BeautifulSoup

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
    extract_bold_fields,
    extract_field_links,
    extract_images,
    extract_link_list,
    extract_members,
    extract_sources_from_bs,
    extract_span_traits,
    extract_title_link,
    game_id_pass,
    get_links,
    handle_alternate_link,
    image_clearance_pass,
    parse_universal,
    test_key_is_value,
    walk,
)
from universal.utils import (
    bold_cells_to_headers,
    content_filter,
    extract_named_items,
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
LISTS = {"You Might...": "you_might", "Others Probably...": "others_probably"}
CREED_LABELS = {"Popular Edicts": "edicts", "Popular Anathema": "anathema"}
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
    struct = {"type": "ancestry", "ancestry": _start_ancestry(lore)}
    ancestry = struct["ancestry"]
    if alternate_link:
        struct["alternate_link"] = alternate_link
    # AoN marks its legacy pages. Automaton (48) is a reissued page of a book whose
    # source record is legacy, so the page decides, as it does for that book's feats.
    struct["edition"] = edition_pass(lore["sections"])
    pfs_pass(struct, ancestry, pfs_found)
    _read_introduction(struct)
    _read_lore(ancestry, lore["sections"])
    _read_mechanics(ancestry, mechanics)
    aon_pass(struct, filename.split("/")[-1])
    game_id_pass(struct)
    books = licensed_books(struct["sources"], _credited_sources(ancestry))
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


def _start_ancestry(lore):
    """The object, holding the title and the introduction, which a Legacy Content heading splits."""
    text = lore["name"] + lore["text"]
    if lore["sections"][0]["name"] == "Legacy Content":
        text += lore["sections"][0].pop("text")
    return {"type": "stat_block_section", "subtype": "ancestry", "text": text}


def _credited_sources(ancestry):
    """The books that passages and actions on the page name as their own source."""
    sources = []
    for kind in ("section", "stat_block_section"):
        walk(
            ancestry,
            test_key_is_value("type", kind),
            lambda o, _: sources.extend(o.get("sources") or []),
        )
    return sources


def _read_introduction(struct):
    ancestry = struct["ancestry"]
    bs = BeautifulSoup(ancestry.pop("text"), "html.parser")
    struct["name"] = ancestry["name"] = extract_title_link(bs, "Ancestries")
    ancestry["images"] = extract_images(ancestry["name"], bs, "Ancestries")
    extract_span_traits(ancestry, bs)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    summary = bs.find(True)
    while summary.name == "br":
        summary = summary.find_next_sibling()
    before = "".join(str(node) for node in summary.previous_siblings)
    assert summary.name == "i" and not plain_text(before), f"No summary: {summary}"
    ancestry["summary"] = summary.extract().decode_contents()
    ancestry["text"] = trim_breaks(str(bs))
    for key in ("summary", "text"):
        extract_field_links(ancestry, key)


def _read_lore(ancestry, sections):
    ancestry["sections"] = []
    for section in sections:
        name = section["name"]
        if name == "Legacy Content":
            assert not section.get("text") and not section["sections"], "Text under Legacy Content"
        elif name in LISTS:
            assert not section["sections"], f"A heading inside {name}"
            assert LISTS[name] not in ancestry, f"Two {name} headings"
            ancestry[LISTS[name]] = _list_items(ancestry, section["text"])
        else:
            ancestry["sections"].append(_lore_section(ancestry, section))


def _list_items(ancestry, html):
    bs = BeautifulSoup(html, "html.parser")
    ancestry.setdefault("links", []).extend(get_links(bs, unwrap=True))
    items = [item.extract().decode_contents().strip() for item in bs.find_all("li")]
    assert items and not get_text(bs).strip(), f"Text beside the list: {html}"
    return items


def _lore_section(ancestry, section):
    bs = BeautifulSoup(section.get("text", ""), "html.parser")
    read = {"type": "section", "name": section["name"], "sources": extract_sources_from_bs(bs)}
    creed = {}
    extract_bold_fields(creed, bs, CREED_LABELS, decompose=True, stop_at_br=True)
    for label, key in CREED_LABELS.items():
        value = creed.get(label.lower().replace(" ", "_"))
        if value:
            assert key not in ancestry, f"{label} is printed twice"
            ancestry[key] = value
    entries = [_entry(name, text) for name, text in extract_named_items(bs, _opens_a_line)]
    read["text"] = trim_breaks(str(bs))
    extract_field_links(read, "text")
    read["sections"] = entries + [_lore_section(ancestry, sub) for sub in section["sections"]]
    assert read["text"] or read["sections"], f"Nothing under {section['name']}"
    return read


def _opens_a_line(bold):
    return bold.previous_sibling is None or bold.previous_sibling.name == "br"


def _entry(name, text):
    """A named entry. A name with no colon after it is the first words of its sentence."""
    text = text.strip()
    text = text[1:].strip() if text.startswith(":") else f"{name} {text}"
    entry = {"type": "section", "name": name, "text": trim_breaks(text)}
    extract_field_links(entry, "text")
    return entry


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
