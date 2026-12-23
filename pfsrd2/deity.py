import os
import re

from bs4 import BeautifulSoup

from pfsrd2.license import license_pass, licensed_books
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import set_edition_from_db_pass
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    build_object,
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_legacy_marker,
    extract_link_list,
    extract_sources_from_bs,
    extract_title_link,
    game_id_pass,
    handle_alternate_link,
    image_clearance_pass,
    mask_links,
    parse_universal,
    restructure_pass,
)
from universal.utils import (
    content_filter,
    get_text,
    pfs_icon_filter,
    pfs_pass,
    plain_text,
    remove_empty_fields,
    split_maintain_parens,
    strip_block_tags,
    trim_breaks,
)

LABELS = {
    "Category",
    "Edicts",
    "Anathema",
    "Areas of Concern",
    "Religious Symbol",
    "Sacred Animal",
    "Sacred Color(s)",
    "Follower Alignments",
    "Pantheons/Covenants",
    "Pantheon Members",
    "Covenant Members",
    "Divine Sanctification",  # Atheism and Whispering Way have no Devotee Benefits heading
}
DEVOTEE_LABELS = {
    "Special",
    "Divine Attribute",
    "Divine Font",
    "Divine Sanctification",
    "Divine Skill",
    "Favored Weapon",
    "Domains",
    "Alternate Domains",
    "Cleric Spells",
}
INTERCESSION_LABELS = {
    f"{rank} {kind}" for rank in ("Minor", "Moderate", "Major") for kind in ("Boon", "Curse")
}
ATTRIBUTES = ["Strength", "Dexterity", "Constitution", "Intelligence", "Wisdom", "Charisma"]
ALIGNMENTS = ["LG", "NG", "CG", "LN", "N", "CN", "LE", "NE", "CE"]
OR = r",\s*|\s+or\s+"


def parse_deity(filename, options):
    return parse_and_write(filename, options, _deity_struct)


def _deity_struct(filename, options):
    """Every pass up to a validated deity; parse_and_write decides whether to write it."""
    basename = os.path.basename(filename)
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=2,
        cssclass="main",
        pre_filters=[pfs_icon_filter(pfs_found), content_filter],
    )
    alternate_link = handle_alternate_link(details)
    struct = restructure_deity_pass(details)
    if alternate_link:
        struct["alternate_link"] = alternate_link
    pfs_pass(struct, find_deity(struct), pfs_found)
    deity_struct_pass(struct)
    aon_pass(struct, basename)
    restructure_pass(struct, "deity", find_deity)
    struct["edition"] = edition_pass(struct.pop("sections"))
    game_id_pass(struct)
    set_edition_from_db_pass(struct)
    image_clearance_pass(struct, "deity")
    deity_license_pass(struct)
    strip_block_tags(struct, extra_tags=["u"])
    universal_markdown_pass(struct, struct["name"], "")
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "deity.schema.json")
    return struct


def restructure_deity_pass(details):
    assert len(details) == 1, f"Expected one section, got {len(details)}"
    deity = details[0]
    deity["type"] = "stat_block_section"
    deity["subtype"] = "deity"
    return {"type": "deity", "sections": [deity]}


def find_deity(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "deity":
            return section


def deity_struct_pass(struct):
    """Read the deity's fields out of its title, its text and its headed sections."""
    deity = find_deity(struct)
    sections = deity.pop("sections")
    bs = BeautifulSoup(deity["name"] + deity.pop("text"), "html.parser")
    # Three deities of one name can share a book (Nyarlathotep), so the whole title names the page
    struct["name"] = extract_title_link(bs, "Deities")
    deity["name"], deity["epithet"] = _split_epithet(struct["name"])
    extract_legacy_marker(bs, struct)
    _extract_image(deity, bs)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    _extract_fields(deity, bs)
    for section in sections:
        assert not section["sections"], f"{struct['name']}: a heading under {section['name']}"
        _add_section(deity, section)


def _split_epithet(title):
    """ "Abadar (Master of the First Vault)": the books print the epithet under the name."""
    match = re.fullmatch(r"([^()]+) \(([^()]+)\)", title)
    if match:
        return match.groups()
    assert "(" not in title, f"Unknown title: {title!r}"
    return title, None


def _extract_image(deity, bs):
    thumbnail = bs.find("img", class_="thumbnail")
    if not thumbnail:
        return
    deity["image"] = {
        "type": "image",
        "name": deity["name"],
        "game-obj": "Deities",
        "image": thumbnail["src"].split("\\")[-1],
    }
    thumbnail.find_parent("a").decompose()


def _extract_fields(deity, bs):
    """Move the labelled fields into deity and leave the description as its text."""
    fields = {}
    extract_bold_fields(fields, bs, LABELS, decompose=True, stop_at_br=True)
    (deity["category"],) = extract_link_list(fields.pop("category"), "DeityCategories")
    if "follower_alignments" in fields:
        _extract_alignments(deity, fields.pop("follower_alignments"))
    if "pantheons/covenants" in fields:
        deity["pantheons"] = extract_link_list(fields.pop("pantheons/covenants"), "Deities")
    for key in ("pantheon_members", "covenant_members"):
        if key in fields:
            deity[key] = _extract_members(fields.pop(key))
    if "divine_sanctification" in fields:
        benefits = {"type": "stat_block_section", "subtype": "devotee_benefits"}
        benefits["divine_sanctification"] = _sanctification(fields.pop("divine_sanctification"))
        deity["devotee_benefits"] = benefits
    if "sacred_color(s)" in fields:
        deity["sacred_colors"] = fields.pop("sacred_color(s)")
    deity.update(fields)
    _extract_quahs(deity, bs)
    assert not bs.find("b"), f"Unknown label: {bs.find('b')}"
    deity["text"] = _description(bs)
    for key in ("text", "edicts", "anathema"):
        extract_field_links(deity, key)


def _description(bs):
    """The page's prose, without AoN's own note that the deity has none."""
    text = trim_breaks(str(bs))
    note = r"Nethys Note: no description has been provided (of|for) this deity\.?"
    return "" if re.fullmatch(note, plain_text(text), re.IGNORECASE) else text


def _extract_alignments(deity, value):
    """ "LE, NE, CE plus N if following the Reaper of Reputation", or "all"."""
    if value == "all":
        deity["follower_alignments"] = list(ALIGNMENTS)
        return
    match = re.fullmatch(r"([A-Z]+(?:, [A-Z]+)*)(?: (plus .+))?", value)
    assert match, f"Unknown alignments: {value}"
    deity["follower_alignments"] = match[1].split(", ")
    unknown = set(deity["follower_alignments"]) - set(ALIGNMENTS)
    assert not unknown, f"Unknown alignments: {value}"
    deity["follower_alignments_note"] = match[2]


def _extract_members(value):
    """Members are deities, creatures or plain descriptions; a link can hold a comma."""
    bs = BeautifulSoup(value, "html.parser")
    remaining = iter(mask_links(bs))
    members = []
    for part in split_maintain_parens(get_text(bs), ","):
        assert part.count("*") < 2, f"Two links in one member: {value}"
        link = next(remaining) if "*" in part else None
        name = part.replace("*", link["name"]) if link else part
        named = link and link["game-obj"] == "Deities"
        assert not named or name == link["name"], f"Text beside a deity's link: {name}"
        member = build_object("stat_block_section", "member", name)
        member["link"] = link
        members.append(member)
    return members


def _extract_quahs(deity, bs):
    """Shoanti Animism lists each clan's totems under the clan's name."""
    labels = [get_text(b).strip() for b in bs.find_all("b")]
    for label in labels:
        if not re.fullmatch(r"\S+-Quah \(\w+ Clan\)", label):
            continue
        found = {}
        extract_bold_fields(found, bs, {label}, decompose=True, stop_at_br=True)
        (text,) = found.values()
        section = {"type": "section", "name": label, "text": text, "sections": []}
        deity.setdefault("sections", []).append(section)


def _add_section(deity, section):
    name = plain_text(section["name"])
    if name == "Devotee Benefits":
        key, value = "devotee_benefits", _devotee_benefits(section["text"])
    elif name == "Divine Intercession":
        key, value = "divine_intercession", _divine_intercession(section["text"])
    else:
        assert name.startswith("Feats Requiring Worship of "), f"Unknown heading: {name}"
        key, value = "feats", extract_link_list(section["text"], "Feats")
    assert key not in deity, f"A second {key}: {name}"
    deity[key] = value


def _devotee_benefits(text):
    bs = BeautifulSoup(text, "html.parser")
    fields = {}
    extract_bold_fields(fields, bs, DEVOTEE_LABELS, decompose=True, stop_at_br=True)
    left = trim_breaks(str(bs))
    assert not left, f"Unparsed devotee benefits: {left}"
    assert fields, "No devotee benefits"
    benefits = {"type": "stat_block_section", "subtype": "devotee_benefits"}
    if "special" in fields:
        benefits["special"] = fields.pop("special")
        extract_field_links(benefits, "special")
    if "divine_attribute" in fields:
        _extract_attributes(benefits, fields.pop("divine_attribute"))
    if "divine_sanctification" in fields:
        benefits["divine_sanctification"] = _sanctification(fields.pop("divine_sanctification"))
    if "favored_weapon" in fields:
        weapons, _, note = fields.pop("favored_weapon").partition(";")
        benefits["favored_weapon"] = extract_link_list(weapons, "Weapons", OR)
        assert re.fullmatch(r"( a cleric of .+)?", note), f"Unknown weapon note: {note}"
        benefits["favored_weapon_note"] = note.strip()
    if "cleric_spells" in fields:
        benefits["cleric_spells"] = _cleric_spells(fields.pop("cleric_spells"))
    for key, game_obj in (
        ("divine_font", "Spells"),
        ("divine_skill", "Skills"),
        ("domains", "Domains"),
        ("alternate_domains", "Domains"),
    ):
        if key in fields:
            benefits[key] = extract_link_list(fields.pop(key), game_obj, OR)
    return benefits


def _extract_attributes(benefits, value):
    """ "Constitution or Wisdom", or Asmodeus's "any" with a warning."""
    match = re.fullmatch(r"any(?:, though | \()(characters .+?)\)?", value)
    if match:
        benefits["divine_attribute"] = list(ATTRIBUTES)
        benefits["divine_attribute_note"] = match[1]
        return
    benefits["divine_attribute"] = value.split(" or ")
    unknown = set(benefits["divine_attribute"]) - set(ATTRIBUTES)
    assert not unknown, f"Unknown attributes: {value}"


def _sanctification(value):
    """ "can choose holy or unholy", "must choose holy" or "none", and maybe a note."""
    match = re.fullmatch(
        r"(?:(can|must) choose (holy or unholy|holy|unholy)|none)"
        r"(?:, (can choose .+ if .+)| \[Nethys Note: (.+)\])?",
        plain_text(value),
    )
    assert match, f"Unknown sanctification: {value}"
    choice, options, condition, nethys_note = match.groups()
    sanctification = {"type": "stat_block_section", "subtype": "divine_sanctification"}
    sanctification["choice"] = choice or "none"
    sanctification["options"] = options.split(" or ") if options else []
    sanctification["note"] = condition or nethys_note
    return sanctification


def _cleric_spells(value):
    """ "1st: magic fang, 2nd: animal form (snake only)": each spell's level, link and note."""
    bs = BeautifulSoup(value, "html.parser")
    links = mask_links(bs)
    entry = r"(\d)(?:st|nd|rd|th): \*(?: \(([^()]+)\))?"
    text = get_text(bs)
    assert re.fullmatch(rf"{entry}(?:, {entry})*", text), f"Unknown cleric spells: {value}"
    spells = []
    for (level, note), link in zip(re.findall(entry, text), links, strict=True):
        assert link.get("game-obj") == "Spells", f"Not a spell: {link}"
        spell = {"type": "stat_block_section", "subtype": "cleric_spell"}
        spell.update({"level": int(level), "spell": link, "note": note})
        spells.append(spell)
    levels = [spell["level"] for spell in spells]
    assert levels == sorted(set(levels)), f"Cleric spells out of order: {value}"
    return spells


def _divine_intercession(text):
    bs = BeautifulSoup(text, "html.parser")
    section = {"type": "stat_block_section", "subtype": "divine_intercession"}
    section["sources"] = extract_sources_from_bs(bs)
    assert section["sources"], f"No source found: {bs}"
    fields = {}
    extract_bold_fields(fields, bs, INTERCESSION_LABELS, decompose=True)
    assert len(fields) == len(INTERCESSION_LABELS), f"Missing boons or curses: {list(fields)}"
    assert not bs.find("b"), f"Unknown label: {bs.find('b')}"
    section["text"] = trim_breaks(str(bs))
    for key, value in fields.items():
        assert value.startswith(":"), f"Unknown {key}: {value}"
        section[key] = trim_breaks(value[1:])
    for key in ("text", *fields):
        extract_field_links(section, key)
    return section


def deity_license_pass(struct):
    intercession = struct["deity"].get("divine_intercession")
    extra = intercession["sources"] if intercession else []
    license_pass(struct, licensed_books(struct["sources"], extra))
