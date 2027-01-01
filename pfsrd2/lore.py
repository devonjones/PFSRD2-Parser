"""What the parsers of lore pages (such as ancestries and classes) and of companions share:
reading a page's introduction, lists and sections of lore, and the passes that finish a record."""

from bs4 import BeautifulSoup

from pfsrd2.license import license_consolidation_pass, license_pass, licensed_books
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import errata_from_book_pass
from pfsrd2.sql.traits import trait_db_pass
from universal.markdown import forbid_labels, markdown_pass
from universal.universal import (
    aon_pass,
    extract_bold_fields,
    extract_field_links,
    extract_images,
    extract_sources_from_bs,
    extract_span_traits,
    game_id_pass,
    get_links,
    image_clearance_pass,
    source_edition_override_pass,
    test_key_is_value,
    walk,
)
from universal.utils import (
    extract_named_items,
    get_text,
    opens_a_line,
    plain_text,
    remove_empty_fields,
    strip_block_tags,
    trim_breaks,
)

LISTS = {"You Might...": "you_might", "Others Probably...": "others_probably"}
CREED_LABELS = {"Popular Edicts": "edicts", "Popular Anathema": "anathema"}


def start_page(lore, subtype):
    """The object, holding the title and the introduction, which a Legacy Content heading splits."""
    text = lore["name"] + lore.get("text", "")
    if lore["sections"] and lore["sections"][0]["name"] == "Legacy Content":
        text += lore["sections"][0].pop("text")
    return {"type": "stat_block_section", "subtype": subtype, "text": text}


def finish_page(struct, filename, options):
    """Every pass after the page is read, up to a validated record."""
    kind = struct["type"]
    aon_pass(struct, filename.split("/")[-1])
    source_edition_override_pass(struct)
    game_id_pass(struct)
    books = licensed_books(struct["sources"], credited_sources(struct[kind]))
    trait_db_pass(struct)
    image_clearance_pass(struct, kind)
    license_pass(struct, books)
    license_consolidation_pass(struct)
    strip_block_tags(struct, extra_tags=["u"])  # AoN underlines links, print does not
    markdown_pass(struct, struct["name"], "", fxn_valid_tags=forbid_labels)
    remove_empty_fields(struct)
    errata_from_book_pass(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, f"{kind}.schema.json")


def credited_sources(page):
    """The books that passages and actions on the page name as their own source."""
    sources = []
    for kind in ("section", "stat_block_section"):
        walk(
            page,
            test_key_is_value("type", kind),
            lambda o, _: sources.extend(o.get("sources") or []),
        )
    return sources


def read_introduction(struct, page, bs, game_obj):
    """Read the images, traits, sources, summary and text that follow the page's title."""
    page["images"] = extract_images(struct["name"], bs, game_obj)
    extract_span_traits(page, bs)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    summary = bs.find(True)
    while summary.name == "br":
        summary = summary.find_next_sibling()
    before = "".join(str(node) for node in summary.previous_siblings)
    assert summary.name == "i" and not plain_text(before), f"No summary: {summary}"
    page["summary"] = summary.extract().decode_contents()
    page["text"] = trim_breaks(str(bs))
    for key in ("summary", "text"):
        extract_field_links(page, key)


def read_lore(page, sections):
    """Read the headed lists and sections of lore."""
    page["sections"] = []
    for section in sections:
        name = section["name"]
        if name == "Legacy Content":
            assert not section.get("text") and not section["sections"], "Text under Legacy Content"
        elif name in LISTS:
            assert not section["sections"], f"A heading inside {name}"
            assert LISTS[name] not in page, f"Two {name} headings"
            page[LISTS[name]] = _list_items(page, section["text"])
        else:
            page["sections"].append(_lore_section(page, section))


def _list_items(page, html):
    bs = BeautifulSoup(html, "html.parser")
    page.setdefault("links", []).extend(get_links(bs, unwrap=True))
    items = [item.extract().decode_contents().strip() for item in bs.find_all("li")]
    assert items and not get_text(bs).strip(), f"Text beside the list: {html}"
    return items


def _lore_section(page, section):
    bs = BeautifulSoup(section.get("text", ""), "html.parser")
    read = {"type": "section", "name": section["name"], "sources": extract_sources_from_bs(bs)}
    creed = {}
    extract_bold_fields(creed, bs, CREED_LABELS, decompose=True, stop_at_br=True)
    for label, key in CREED_LABELS.items():
        value = creed.get(label.lower().replace(" ", "_"))
        if value:
            assert key not in page, f"{label} is printed twice"
            page[key] = value
    entries = [_entry(name, text) for name, text in extract_named_items(bs, opens_a_line)]
    read["text"] = trim_breaks(str(bs))
    extract_field_links(read, "text")
    read["sections"] = entries + [_lore_section(page, sub) for sub in section["sections"]]
    assert read["text"] or read["sections"], f"Nothing under {section['name']}"
    return read


def _entry(name, text):
    """A named entry. A name with no colon after it is the first words of its sentence."""
    text = text.strip()
    text = text[1:].strip() if text.startswith(":") else f"{name} {text}"
    entry = {"type": "section", "name": name, "text": trim_breaks(text)}
    extract_field_links(entry, "text")
    return entry
