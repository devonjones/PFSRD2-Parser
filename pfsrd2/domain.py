import os
import re
import sys

from bs4 import BeautifulSoup

from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import set_edition_from_db_pass
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import supersede_pass, write_unless_superseded
from universal.universal import (
    aon_pass,
    edition_pass,
    entity_pass,
    extract_bold_fields,
    extract_field_links,
    extract_legacy_marker,
    extract_link,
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
    sidebar_filter,
    strip_block_tags,
    trim_breaks,
)

APOCRYPHAL_HEADING = "Apocryphal Domain Spells"


def parse_domain(filename, options):
    basename = os.path.basename(filename)
    if not options.stdout:
        sys.stderr.write(f"{basename}\n")
    struct = _domain_struct(filename, options)
    newer = supersede_pass(struct, filename, lambda path: _domain_struct(path, options))
    write_unless_superseded(struct, options, basename, newer, struct["game-obj"])
    return struct


def _domain_struct(filename, options):
    """Every pass up to a validated domain; parse_domain decides whether to write it."""
    basename = os.path.basename(filename)
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        pre_filters=[pfs_icon_filter(pfs_found), content_filter, sidebar_filter],
    )
    details = entity_pass(details)
    details = [d for d in details if not (isinstance(d, str) and not d.strip())]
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
    # The title is in the heading, or after it when the heading holds the PFS icon
    bs = BeautifulSoup(domain["name"] + domain.pop("text"), "html.parser")
    for icon in bs.find_all("a", href="PFS.aspx"):
        icon.decompose()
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
    title = bs.find("a")
    assert title.get("game-obj") == "Domains", f"The page starts with {title}, not its title"
    name = get_text(title).strip()
    assert name.endswith(" Domain"), f"{name!r} does not end in Domain"
    title.decompose()
    return name.removesuffix(" Domain")


def _split_apocryphal(bs):
    """Move the apocryphal heading's content into its own soup. It repeats the domain's labels."""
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
        section["deities"] = _extract_links(fields.pop("deities"), "Deities")
    section["domain_spell"] = _extract_spell(fields.pop(spell_label.lower().replace(" ", "_")))
    section["advanced_domain_spell"] = _extract_spell(fields.pop("advanced_domain_spell"))
    section["text"] = trim_breaks(str(bs))
    extract_field_links(section, "text")
    return sources


def _extract_spell(value):
    """The spell's link, or None for the dash AoN prints when there is no spell."""
    if value == "—":
        return None
    links = _extract_links(value, "Spells")
    assert len(links) == 1, f"Expected one spell: {value}"
    return links[0]


def _extract_links(value, game_obj):
    """The links in a comma-separated list, which holds nothing else."""
    bs = BeautifulSoup(value, "html.parser")
    links = []
    for a in bs.find_all("a"):
        link = extract_link(a)[1]
        assert link.get("game-obj") == game_obj, f"Not a {game_obj} link: {a}"
        links.append(link)
        a.replace_with("*")
    assert re.fullmatch(r"\*(,\s*\*)*", get_text(bs).strip()), f"Text between the links: {value}"
    return links


def domain_license_pass(struct):
    """License the domain's books, then the apocryphal spells' book."""
    books = list(struct["sources"])
    names = {book["name"] for book in books}
    for source in struct["domain"].get("apocryphal", {}).get("sources", []):
        if source["name"] not in names:
            books.append(source)
    license_pass(struct, books)
    license_consolidation_pass(struct)
