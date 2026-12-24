import re
from itertools import takewhile

from bs4 import BeautifulSoup

from pfsrd2.license import license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import set_edition_from_db_pass
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    edition_pass,
    extract_legacy_marker,
    extract_link_list,
    extract_sources_from_bs,
    game_id_pass,
    handle_alternate_link,
    parse_universal,
    restructure_pass,
)
from universal.utils import (
    content_filter,
    get_text,
    pfs_icon_filter,
    pfs_pass,
    remove_empty_fields,
    trim_breaks,
)

# AoN's lists of who speaks the language repeat what those records say, so they are checked
# and dropped (PFSRD2-Parser-umbi)
SPEAKERS = {"Ancestries": ("Ancestries",), "Creatures": ("Monsters", "NPCs")}


def parse_language(filename, options):
    return parse_and_write(filename, options, _language_struct)


def _language_struct(filename, options):
    """Every pass up to a validated language; parse_and_write decides whether to write it."""
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        pre_filters=[pfs_icon_filter(pfs_found), content_filter],
    )
    alternate_link = handle_alternate_link(details)
    struct = restructure_language_pass(details)
    struct["alternate_link"] = alternate_link
    pfs_pass(struct, find_language(struct), pfs_found)
    language_struct_pass(struct)
    aon_pass(struct, filename.split("/")[-1])
    restructure_pass(struct, "language", find_language)
    struct["edition"] = edition_pass(struct.pop("sections"))
    game_id_pass(struct)
    set_edition_from_db_pass(struct)
    license_pass(struct)
    universal_markdown_pass(struct, struct["name"], "")
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "language.schema.json")
    return struct


def restructure_language_pass(details):
    assert len(details) == 1, f"Expected one section, got {len(details)}"
    language = details[0]
    assert not language.pop("sections"), "A language page has no subsections"
    language["type"] = "stat_block_section"
    language["subtype"] = "language"
    return {"type": "language", "sections": [language]}


def find_language(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "language":
            return section


def language_struct_pass(struct):
    """Read the sources and regions out of the language's text, which holds nothing else."""
    language = find_language(struct)
    bs = BeautifulSoup(language.pop("text"), "html.parser")
    struct["name"] = language["name"] = language["name"].strip()
    extract_legacy_marker(bs, struct)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    lists = _extract_lists(bs)
    language["regions"] = lists.pop("Regions", None)
    intro = "No speakers of this language can be found in the Archives."
    if lists:
        intro = f"The below entries contain speakers of {struct['name']}."
    text = trim_breaks(str(bs))
    assert text == intro, f"{struct['name']}: unknown text: {text}"


def _extract_lists(bs):
    """The entries under each heading, which prints how many there are."""
    lists = {}
    for h2 in bs.find_all("h2"):
        heading = re.fullmatch(r"(\w+) \((\d+)\)", get_text(h2))
        assert heading and heading[1] in {*SPEAKERS, "Regions"}, f"Unknown heading: {h2}"
        name, count = heading.groups()
        nodes = list(takewhile(lambda node: node.name != "h2", h2.next_siblings))
        html = "".join(str(node.extract()) for node in nodes).strip()
        h2.decompose()
        assert name not in lists, f"Two {name} lists"
        if name in SPEAKERS:
            lists[name] = extract_link_list(html, SPEAKERS[name])
        else:
            lists[name] = html.split(", ")
        assert len(lists[name]) == int(count), f"{name} says {count}: {html}"
    return lists
