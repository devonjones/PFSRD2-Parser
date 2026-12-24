import re
from functools import partial

from bs4 import BeautifulSoup

from pfsrd2.license import license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import set_edition_from_db_pass
from universal.markdown import forbid_labels
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    extract_field_links,
    extract_link_list,
    extract_sources_from_bs,
    extract_title_link,
    find_section,
    game_id_pass,
    parse_universal,
    restructure_pass,
    single_section_pass,
)
from universal.utils import (
    content_filter,
    get_text,
    plain_text,
    remove_empty_fields,
)

# Every tag these pages use; one the parser does not expect could be dropped silently
_TAGS = {"a", "b", "br", "h3", "i", "sup", "u"}

find_deity_category = partial(find_section, subtype="deity_category")


def parse_deity_category(filename, options):
    return parse_and_write(filename, options, _deity_category_struct, "deity_categories")


def _deity_category_struct(filename, options):
    """Every pass up to a validated category; parse_and_write decides whether to write it."""
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        pre_filters=[content_filter],
    )
    struct = single_section_pass(details, "deity_category")
    deity_category_struct_pass(struct)
    aon_pass(struct, filename.split("/")[-1])
    restructure_pass(struct, "deity_category", find_deity_category)
    game_id_pass(struct)
    # These pages never mark their edition, so a book the store lacks fails here
    set_edition_from_db_pass(struct)
    license_pass(struct)
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=forbid_labels)
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "deity_category.schema.json")
    return struct


def deity_category_struct_pass(struct):
    """Read the sources, description and members out of the category's title and text."""
    category = find_deity_category(struct)
    bs = BeautifulSoup(category["name"] + category.pop("text"), "html.parser")
    struct["name"] = category["name"] = extract_title_link(bs, "DeityCategories")
    unknown = {tag.name for tag in bs.find_all(True)} - _TAGS
    assert not unknown, f"{struct['name']} has unexpected tags: {unknown}"
    assert plain_text(str(bs)).startswith("Source"), f"{struct['name']} has text above its source"
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    category["members"] = _extract_members(bs)
    category["text"] = _description(bs)
    extract_field_links(category, "text")


def _extract_members(bs):
    """The deities under the page's one heading, which ends it."""
    headings = bs.find_all("h3")
    names = [get_text(heading) for heading in headings]
    assert names == ["Members"], f"Expected one Members heading, got {names}"
    members = "".join(str(node.extract()) for node in list(headings[0].next_siblings))
    headings[0].decompose()
    return extract_link_list(members, "Deities")


def _description(bs):
    """The book's prose, without AoN's own note that the category has none."""
    text = str(bs)
    note = (
        "Note from Nethys: This category represents a group of deities. "
        "No official description was provided."
    )
    prose = plain_text(text)
    if prose == note:
        return ""
    odd = not prose or re.search("Note from Nethys|Nethys Note", prose)
    assert not odd, f"Neither a description nor AoN's note: {prose!r}"
    return text
