import re
from functools import partial
from itertools import takewhile

from bs4 import BeautifulSoup

from pfsrd2.license import license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import errata_from_book_pass, set_edition_from_db_pass
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    edition_pass,
    extract_legacy_marker,
    extract_link_list,
    extract_sources_from_bs,
    find_section,
    game_id_pass,
    handle_alternate_link,
    parse_universal,
    restructure_pass,
    single_section_pass,
)
from universal.utils import (
    content_filter,
    get_text,
    pfs_pass,
    remove_empty_fields,
)

# AoN's lists of who speaks the language repeat what those records say, so they are checked
# and dropped (PFSRD2-Parser-umbi)
SPEAKERS = {"Ancestries": ("Ancestries",), "Creatures": ("Monsters", "NPCs")}

find_language = partial(find_section, subtype="language")


def parse_language(filename, options):
    return parse_and_write(filename, options, _language_struct)


def _language_struct(filename, options):
    """Every pass up to a validated language; parse_and_write decides whether to write it."""
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        pre_filters=[content_filter],
    )
    alternate_link = handle_alternate_link(details)
    struct = single_section_pass(details, "language")
    struct["alternate_link"] = alternate_link
    # No language has a PFS icon; the link around one would stay in the name and fail
    pfs_pass(struct, find_language(struct), [None])
    language_struct_pass(struct)
    aon_pass(struct, filename.split("/")[-1])
    restructure_pass(struct, "language", find_language)
    struct["edition"] = edition_pass(struct.pop("sections"))
    game_id_pass(struct)
    set_edition_from_db_pass(struct)
    license_pass(struct)
    universal_markdown_pass(struct, struct["name"], "")
    remove_empty_fields(struct)
    errata_from_book_pass(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "language.schema.json")
    return struct


def language_struct_pass(struct):
    """Read the sources and regions out of the language's text, and fail on anything unknown."""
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
    text = str(bs).strip()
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
