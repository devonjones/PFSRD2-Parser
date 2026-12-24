"""The lore of an Ancestries page: its introduction, lists and sections. Heritages that
have an Ancestries page of their own are read with it too."""

from bs4 import BeautifulSoup

from universal.universal import (
    extract_bold_fields,
    extract_field_links,
    extract_images,
    extract_sources_from_bs,
    extract_span_traits,
    extract_title_link,
    get_links,
    test_key_is_value,
    walk,
)
from universal.utils import extract_named_items, get_text, plain_text, trim_breaks

LISTS = {"You Might...": "you_might", "Others Probably...": "others_probably"}
CREED_LABELS = {"Popular Edicts": "edicts", "Popular Anathema": "anathema"}


def start_ancestry(lore):
    """The object, holding the title and the introduction, which a Legacy Content heading splits."""
    text = lore["name"] + lore["text"]
    if lore["sections"][0]["name"] == "Legacy Content":
        text += lore["sections"][0].pop("text")
    return {"type": "stat_block_section", "subtype": "ancestry", "text": text}


def credited_sources(ancestry):
    """The books that passages and actions on the page name as their own source."""
    sources = []
    for kind in ("section", "stat_block_section"):
        walk(
            ancestry,
            test_key_is_value("type", kind),
            lambda o, _: sources.extend(o.get("sources") or []),
        )
    return sources


def read_introduction(struct):
    """Read the name, images, traits, sources, summary and text that open the page."""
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


def read_lore(ancestry, sections):
    """Read the headed lists and sections of lore."""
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
