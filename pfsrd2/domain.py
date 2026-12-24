import os

from bs4 import BeautifulSoup

from pfsrd2.license import license_pass, licensed_books
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import set_edition_from_db_pass
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_legacy_marker,
    extract_link_list,
    extract_sources_from_bs,
    extract_title_link,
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
    strip_block_tags,
    trim_breaks,
)

APOCRYPHAL_HEADING = "Apocryphal Domain Spells"


def parse_domain(filename, options):
    return parse_and_write(filename, options, _domain_struct)


def _domain_struct(filename, options):
    """Every pass up to a validated domain; parse_and_write decides whether to write it."""
    basename = os.path.basename(filename)
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        pre_filters=[pfs_icon_filter(pfs_found), content_filter],
    )
    alternate_link = handle_alternate_link(details)
    struct = restructure_domain_pass(details)
    if alternate_link:
        struct["alternate_link"] = alternate_link
    pfs_pass(struct, find_domain(struct), pfs_found)
    domain_struct_pass(struct)
    aon_pass(struct, basename)
    restructure_pass(struct, "domain", find_domain)
    struct["edition"] = edition_pass(struct.pop("sections"))
    game_id_pass(struct)
    set_edition_from_db_pass(struct)
    domain_license_pass(struct)
    strip_block_tags(struct, extra_tags=["u"])
    universal_markdown_pass(struct, struct["name"], "")
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "domain.schema.json")
    return struct


def restructure_domain_pass(details):
    assert len(details) == 1, f"Expected one section, got {len(details)}"
    domain = details[0]
    assert not domain.pop("sections"), "A domain page has no subsections"
    domain["type"] = "stat_block_section"
    domain["subtype"] = "domain"
    return {"type": "domain", "sections": [domain]}


def find_domain(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "domain":
            return section


def domain_struct_pass(struct):
    """Extract the name, sources, deities and spells from the domain's text."""
    domain = find_domain(struct)
    bs = BeautifulSoup(domain["name"] + domain.pop("text"), "html.parser")
    struct["name"] = domain["name"] = _extract_name(bs)
    extract_legacy_marker(bs, struct)
    apocryphal = _split_apocryphal(bs)
    struct["sources"] = _extract_block(domain, bs, "Domain Spell")
    if apocryphal:
        section = {"type": "stat_block_section", "subtype": "apocryphal"}
        section["sources"] = _extract_block(section, apocryphal, "Apocryphal Domain Spell")
        domain["apocryphal"] = section


def _extract_name(bs):
    """Take the title link. AoN titles it "Ambition Domain"; the books print "Ambition"."""
    name = extract_title_link(bs, "Domains")
    assert name.endswith(" Domain"), f"{name!r} does not end in Domain"
    return name.removesuffix(" Domain")


def _split_apocryphal(bs):
    """Move the apocryphal heading's content, which repeats some labels, into its own soup."""
    h3 = bs.find("h3")
    if not h3:
        return None
    assert get_text(h3).strip() == APOCRYPHAL_HEADING, f"Unknown heading: {h3}"
    apocryphal = BeautifulSoup("", "html.parser")
    for node in list(h3.next_siblings):
        apocryphal.append(node.extract())
    h3.decompose()
    return apocryphal


def _extract_block(section, bs, spell_label):
    """Move the fields into section and leave the rest as its text. Returns the sources."""
    sources = extract_sources_from_bs(bs)
    assert sources, f"No source found: {bs}"
    fields = {}
    labels = {"Deities", spell_label, "Advanced Domain Spell"}
    extract_bold_fields(fields, bs, labels, decompose=True, stop_at_br=True)
    assert not bs.find("b"), f"Unknown label: {bs.find('b')}"
    if "deities" in fields:
        section["deities"] = extract_link_list(fields.pop("deities"), "Deities")
    section["domain_spell"] = _extract_spell(fields.pop(spell_label.lower().replace(" ", "_")))
    section["advanced_domain_spell"] = _extract_spell(fields.pop("advanced_domain_spell"))
    section["text"] = trim_breaks(str(bs))
    extract_field_links(section, "text")
    return sources


def _extract_spell(value):
    """The spell's link, or None for the dash AoN prints when there is no spell."""
    if value == "—":
        return None
    links = extract_link_list(value, "Spells")
    assert len(links) == 1, f"Expected one spell: {value}"
    return links[0]


def domain_license_pass(struct):
    apocryphal = struct["domain"].get("apocryphal")
    extra = apocryphal["sources"] if apocryphal else []
    license_pass(struct, licensed_books(struct["sources"], extra))
