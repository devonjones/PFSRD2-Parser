import re
from functools import partial

from bs4 import BeautifulSoup

from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import errata_from_book_pass, set_edition_from_db_pass
from pfsrd2.sql.traits import trait_db_pass
from universal.casting import split_on_hr
from universal.markdown import forbid_labels
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_legacy_marker,
    extract_members,
    extract_sources_from_bs,
    extract_span_traits,
    extract_title_link,
    find_section,
    game_id_pass,
    handle_alternate_link,
    image_clearance_pass,
    parse_universal,
    restructure_pass,
    sidebar_fields,
    single_section_pass,
)
from universal.utils import (
    content_filter,
    get_text,
    remove_empty_fields,
    strip_block_tags,
    trim_breaks,
)

LABELS = {"Category", "Divinities", "Native Inhabitants"}

find_plane = partial(find_section, subtype="plane")


def parse_plane(filename, options):
    return parse_and_write(filename, options, _plane_struct)


def _plane_struct(filename, options):
    """Every pass up to a validated plane; parse_and_write decides whether to write it."""
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        # Twice: a second menu, of the categories, ends in its own <hr>
        pre_filters=[content_filter, content_filter],
    )
    alternate_link = handle_alternate_link(details)
    struct = single_section_pass(details, "plane")
    struct["alternate_link"] = alternate_link
    plane_struct_pass(struct)
    aon_pass(struct, filename.split("/")[-1])
    restructure_pass(struct, "plane", find_plane)
    struct["edition"] = edition_pass(struct.pop("sections"))
    game_id_pass(struct)
    set_edition_from_db_pass(struct)
    trait_db_pass(struct)
    license_pass(struct)
    license_consolidation_pass(struct)
    strip_block_tags(struct)
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=forbid_labels)
    image_clearance_pass(struct, "plane")
    remove_empty_fields(struct)
    errata_from_book_pass(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "plane.schema.json")
    return struct


def plane_struct_pass(struct):
    """Read the plane's fields out of its title and its text."""
    plane = find_plane(struct)
    bs = BeautifulSoup(plane["name"] + plane.pop("text"), "html.parser")
    struct["name"] = plane["name"] = extract_title_link(bs, "Planes")
    plane["plane_type"] = plane.pop("subname")
    extract_legacy_marker(bs, struct)
    _extract_sidebar(plane, bs)
    _extract_alignment(plane, bs)
    extract_span_traits(plane, bs)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    stats = split_on_hr(bs)
    assert stats, f"{struct['name']} has no stat block"
    _extract_fields(plane, stats)
    plane["text"] = trim_breaks(str(bs))
    extract_field_links(plane, "text")


def _extract_sidebar(plane, bs):
    """Maelstrom's page has the book's sidebar on Galisemni."""
    for div in bs.find_all("div", class_="sidebar"):
        heading = div.find("h2").extract()
        section = {
            "type": "section",
            "name": get_text(heading).strip(),
            **sidebar_fields(heading.find("img")),
            "text": div.decode_contents(),
        }
        extract_field_links(section, "text")
        plane.setdefault("sections", []).append(section)
        div.decompose()


def _extract_alignment(plane, bs):
    """A legacy plane's alignment badge, which links the alignment rules and not a trait."""
    badge = bs.find("span", class_="traitalignment")
    if badge:
        plane["alignment"] = get_text(badge)
        badge.decompose()


def _extract_fields(plane, stats):
    bs = BeautifulSoup(stats, "html.parser")
    fields = {}
    extract_bold_fields(fields, bs, LABELS, decompose=True, stop_at_br=True)
    left = trim_breaks(str(bs))
    assert not left, f"{plane['name']}: unknown text in the stat block: {left}"
    plane["category"] = fields.pop("category")
    divinities = fields.pop("divinities")
    if divinities == "unknown":
        plane["divinities_unknown"] = True
    elif divinities != "none":
        plane["divinities"] = _extract_list(divinities, "divinity")
    # "wraiths, and other undead"
    inhabitants = re.sub(r", and (?=[^,]+$)", ", ", fields.pop("native_inhabitants"))
    plane["native_inhabitants"] = _extract_list(inhabitants, "native_inhabitant")


def _extract_list(value, subtype):
    members = extract_members(value, subtype)
    for member in members:
        odd = re.search(r"^(none|unknown)\b|;|\band\b", member["name"], re.IGNORECASE)
        assert not odd, f"Not one {subtype}: {member['name']}"
    return members
