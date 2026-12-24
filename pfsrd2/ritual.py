import re
from itertools import takewhile

from bs4 import BeautifulSoup, NavigableString

from pfsrd2.affliction import extract_stages, structure_fields
from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import set_edition_from_db_pass
from pfsrd2.sql.traits import trait_db_pass
from universal.casting import (
    extract_heightened,
    normalize_title_case,
    parse_area,
    parse_range,
    split_on_hr,
)
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    DEGREE_FIELDS,
    RESULT_LABELS,
    aon_pass,
    build_object,
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_legacy_marker,
    extract_link_list,
    extract_result_blocks,
    extract_sources_from_bs,
    extract_span_traits,
    game_id_pass,
    handle_alternate_link,
    parse_universal,
    restructure_pass,
)
from universal.utils import (
    content_filter,
    get_text,
    nodes_after,
    pfs_icon_filter,
    pfs_pass,
    plain_text,
    remove_empty_fields,
    strip_block_tags,
    trim_breaks,
)

LABELS = {
    "Access",
    "Cast",
    "Cost",
    "Secondary Casters",
    "Primary Check",
    "Secondary Checks",
    "Area",
    "Range",
    "Target(s)",
    "Duration",
    "Requirements",
}
AFFLICTION_LABELS = {"Level", "Saving Throw", "Onset", "Maximum Duration"}
# Bold labels that start a paragraph of choices or results; in a list, any label does
PARAGRAPH_LABEL = re.compile(
    r"(First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth) Level"  # Awaken Portal
    r"|Add|Remove|Roughen|Smooth"  # Footholds and Foothills
)
PROFICIENCY = r"trained|expert|master|legendary|mythic"
CASTER_RANGE = re.compile(
    r"up to \d+|\d+ to \d+|\d+ or more|\d+ \(or more\)|\d+, up to a maximum of \d+"
    r"|at least \d+ \([^()]+\)"
)


def parse_ritual(filename, options):
    return parse_and_write(filename, options, _ritual_struct)


def _ritual_struct(filename, options):
    """Every pass up to a validated ritual; parse_and_write decides whether to write it."""
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        pre_filters=[pfs_icon_filter(pfs_found), content_filter],
    )
    alternate_link = handle_alternate_link(details, allow_multiple=True)
    struct = restructure_ritual_pass(details)
    if alternate_link:
        struct["alternate_link"] = alternate_link
    pfs_pass(struct, find_ritual(struct), pfs_found)
    ritual_struct_pass(struct)
    aon_pass(struct, filename.split("/")[-1])
    restructure_pass(struct, "ritual", find_ritual)
    struct["edition"] = edition_pass(struct.pop("sections"))
    game_id_pass(struct)
    set_edition_from_db_pass(struct)
    trait_db_pass(struct)
    license_pass(struct)
    license_consolidation_pass(struct)
    strip_block_tags(struct, extra_tags=["u"])
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=_valid_tags)
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "ritual.schema.json")
    return struct


def _valid_tags(struct, name, path, validset):
    """A bold or a rule left in a ritual's text is a label the parser missed."""
    if "/license" not in path:
        validset -= {"b", "hr"}


def restructure_ritual_pass(details):
    assert len(details) == 1, f"Expected one section, got {len(details)}"
    ritual = details[0]
    ritual["type"] = "stat_block_section"
    ritual["subtype"] = "ritual"
    return {"type": "ritual", "sections": [ritual]}


def find_ritual(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "ritual":
            return section


def ritual_struct_pass(struct):
    """Read the ritual's fields out of its title and its text."""
    ritual = find_ritual(struct)
    bs = BeautifulSoup(ritual.pop("text"), "html.parser")
    struct["name"] = ritual["name"] = _extract_name(ritual, bs)
    ritual["rank"] = _extract_rank(ritual)
    _extract_spoilers(ritual, bs)
    extract_legacy_marker(bs, struct)
    extract_span_traits(ritual, bs)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"

    stats = split_on_hr(bs, before=True)
    assert stats, f"{struct['name']} has no rule after its stat block"
    _extract_stats(ritual, BeautifulSoup(stats, "html.parser"))
    heightened = split_on_hr(bs, before=False)
    if heightened:
        _extract_heightened(ritual, heightened)
    _extract_body(ritual, bs)


def _extract_name(ritual, bs):
    """The heading, or the text after it when the heading holds the PFS icon."""
    name = plain_text(ritual["name"])
    if not name:
        title = next(bs.children)
        assert isinstance(title, NavigableString), f"The page starts with {title}, not its title"
        name = str(title.extract())
    return normalize_title_case(name.strip())


def _extract_rank(ritual):
    """ "Ritual 5", beside the title or, when that holds the PFS icon, under it."""
    sections = ritual.pop("sections")
    for section in sections:
        extra = section.keys() - _BADGE_KEYS or section["sections"]
        assert not extra, f"{ritual['name']}: unparsed section: {section}"
    badges = [section["name"] for section in sections]
    badges += [ritual.pop("subname")] if "subname" in ritual else []
    assert len(badges) == 1, f"{ritual['name']}: no single rank: {badges}"
    match = re.fullmatch(r"Ritual (\d+)", badges[0])
    assert match, f"{ritual['name']}: unknown rank: {badges[0]}"
    return int(match[1])


_BADGE_KEYS = {"name", "type", "sections"}


def _extract_spoilers(ritual, bs):
    """The adventure that AoN's heading warns about."""
    heading = bs.find("h2", class_="title")
    if heading:
        match = re.fullmatch(r"This Ritual may contain spoilers from the (.+)", get_text(heading))
        assert match, f"Unknown heading: {heading}"
        ritual["spoilers"] = match[1]
        heading.decompose()


def _extract_stats(ritual, bs):
    fields = {}
    extract_bold_fields(fields, bs, LABELS, decompose=True, stop_at_br=True)
    left = trim_breaks(str(bs))
    assert not left, f"{ritual['name']}: unparsed stat block: {left}"
    for key, value in fields.items():
        assert value[-1] not in ";,", f"{ritual['name']}: a stray separator in {key}: {value}"
    ritual["cast"] = {"type": "stat_block_section", "subtype": "ritual_cast"}
    ritual["cast"]["time"] = fields.pop("cast")
    if "secondary_casters" in fields:
        ritual["secondary_casters"] = _secondary_casters(fields.pop("secondary_casters"))
    ritual["primary_check"] = _check(fields.pop("primary_check"))
    ritual["primary_check"]["skills"] = _primary_skills(ritual["primary_check"])
    if "secondary_checks" in fields:
        ritual["secondary_checks"] = _check(fields.pop("secondary_checks"))
    if "target(s)" in fields:
        ritual["targets"] = fields.pop("target(s)")
    ritual.update(fields)
    for key in ("targets", *fields):
        extract_field_links(ritual, key)
    if "range" in ritual:
        ritual["range"] = parse_range(ritual["range"])
        text = ritual["range"]["text"]
        assert "range" in ritual["range"] or not text[0].isdigit(), f"Unknown range: {text}"
    if "area" in ritual:
        ritual["area"] = parse_area(ritual["area"])


def _secondary_casters(text):
    """ "2", "2, must share your religion" or a range such as "up to 5"."""
    casters = {"type": "stat_block_section", "subtype": "secondary_casters", "text": text}
    match = re.fullmatch(r"(\d+)(?:, (must .+))?", text)
    if match:
        casters["count"] = int(match[1])
        casters["note"] = match[2]
    else:
        assert CASTER_RANGE.fullmatch(text), f"Unknown secondary casters: {text}"
    return casters


def _check(value):
    check = {"type": "stat_block_section", "subtype": "ritual_check", "text": value}
    extract_field_links(check, "text")
    check["text"] = re.sub(r"\s+", " ", check["text"])
    return check


def _primary_skills(check):
    """The skills the check allows, any one of which will do.

    A rank after the last skill covers the ones before it ("Arcana or Occultism (expert)"),
    and a DC before the first covers the ones after it ("DC 29 Nature or Religion").
    """
    links = {link["name"].lower(): link for link in check.get("links", [])}
    names = [
        name
        for name, link in links.items()
        if link["game-obj"] == "Skills" or name == "perception"  # Perception has a rule, no skill
    ]
    if not names:
        assert check["text"].startswith("skill corresponding to "), f"No skill: {check['text']}"
        return []
    skill = rf"(?:DC (\d+) )?\b({'|'.join(map(re.escape, names))})\b"
    unranked_note = re.search(rf"\((?!({PROFICIENCY})\b)", check["text"], re.IGNORECASE)
    assert not unranked_note, f"Unknown proficiency: {check['text']}"
    rest = re.sub(rf"\([^)]*\)|{skill}", "", check["text"], flags=re.IGNORECASE)
    assert not re.search(r"[A-Z]", rest), f"A skill with no link: {check['text']}"
    skills, unranked, dc = [], [], None
    for match in re.finditer(rf"{skill}(?: \(({PROFICIENCY})\b)?", check["text"], re.IGNORECASE):
        dc = match[1] or dc
        entry = build_object("stat_block_section", "ritual_skill", match[2])
        entry["link"] = links[match[2].lower()]
        entry["dc"] = int(dc) if dc else None
        skills.append(entry)
        unranked.append(entry)
        if match[3]:
            _set_proficiency(unranked, match[3])
            unranked = []
    if unranked:  # "Arcana, Nature or Religion, matching the ley line's tradition (legendary)"
        trailing = re.search(rf"[^)]*\(({PROFICIENCY})\b[^()]*\)$", check["text"])
        if trailing:
            _set_proficiency(unranked, trailing[1])
    return skills


def _set_proficiency(skills, proficiency):
    for skill in skills:
        skill["proficiency"] = proficiency.lower()


def _extract_heightened(ritual, text):
    assert re.match(r"<b>\s*Heightened", text), f"{ritual['name']}: text after a rule: {text}"
    extract_heightened(ritual, text)
    for entry in ritual["heightened"]:
        bs = BeautifulSoup(entry["text"], "html.parser")
        _extract_degrees(entry, bs, ritual["name"])
        entry["text"] = trim_breaks(str(bs))
        _extract_links(entry)


def _extract_degrees(section, bs, name):
    labels = [get_text(bold).strip() for bold in bs.find_all("b")]
    labels = [label for label in labels if label in RESULT_LABELS]
    extract_result_blocks(section, bs, owner_name=name)
    degrees = [section[key] for key in DEGREE_FIELDS if key in section]
    assert len(degrees) == len(labels) and all(degrees), f"{name}: bad degrees: {labels}"


def _extract_links(section):
    for key in ("text", *DEGREE_FIELDS):
        extract_field_links(section, key)


def _extract_body(ritual, bs):
    """Take the tables, afflictions, choices and degrees; what is left is the description."""
    sections = _extract_tables(bs)
    _extract_affliction(ritual, bs)
    sections += _extract_choices(bs)
    _extract_degrees(ritual, bs, ritual["name"])
    if sections:
        ritual["sections"] = sections
    unknown = bs.find(["b", "h2", "h3", "table"])
    assert not unknown, f"{ritual['name']}: unparsed: {unknown}"
    ritual["text"] = trim_breaks(str(bs))
    _extract_links(ritual)


def _section(name, text):
    section = {"type": "section", "name": name, "text": text}
    extract_field_links(section, "text")
    return section


def _extract_tables(bs):
    sections = []
    for table in bs.find_all("table"):
        heading = table.find_previous_sibling()
        assert heading.name == "h2", f"A table with no heading: {table}"
        for bold in table.find_all("b"):
            assert bold.parent.name == "td", f"Bold text in a table: {bold.parent}"
            bold.parent.name = "th"
            bold.unwrap()
        sections.append(_section(get_text(heading).strip(), str(table)))
        heading.decompose()
        table.decompose()
    return sections


def _extract_affliction(ritual, bs):
    """The curse, disease or poison a ritual inflicts, printed as one paragraph."""
    stage = bs.find("b", string="Stage 1")
    if not stage:
        return
    start = [stage, *takewhile(lambda node: node.name != "br", stage.previous_siblings)][-1]
    nodes = [start, *nodes_after(start, stop=lambda bold: False, stop_at_br=True)]
    block = BeautifulSoup("".join(str(node.extract()) for node in nodes), "html.parser")

    name, first = ritual["name"], block.find("b")
    affliction = build_object("stat_block_section", "affliction", name)
    if get_text(first) in AFFLICTION_LABELS:
        before = str(block).split(str(first))[0].strip()
        assert not before, f"{name}: text before the affliction: {before}"
    else:
        affliction["name"] = get_text(first)
        first.decompose()
        _extract_affliction_traits(affliction, block)
    extract_bold_fields(affliction, block, AFFLICTION_LABELS, decompose=True)
    extract_stages(affliction, block)
    structure_fields(affliction)
    level = affliction.pop("level", None)
    if level:
        numeric = level.isdigit()
        affliction["level" if numeric else "level_text"] = int(level) if numeric else level
    assert not block.find("b"), f"{name}: unknown affliction label: {block.find('b')}"
    affliction["text"] = str(block).strip(" ;")
    extract_field_links(affliction, "text")
    ritual["affliction"] = affliction


def _extract_affliction_traits(affliction, block):
    """ "(curse, disease)" after the affliction's name."""
    match = re.match(r"\s*\(([^()]+)\)\s*", str(block))
    assert match, f"{affliction['name']} has no traits: {block}"
    links = extract_link_list(match[1], "Traits")
    affliction["traits"] = [
        build_object("stat_block_section", "trait", link["name"].capitalize(), {"link": link})
        for link in links
    ]
    rest = BeautifulSoup(str(block)[match.end() :], "html.parser")
    block.clear()
    block.extend(list(rest.contents))


def _extract_choices(bs):
    """Named choices, each a list item or a paragraph that starts with its name."""
    sections = []
    for bold in bs.find_all("b"):
        name = get_text(bold).strip()
        item = bold.parent if bold.parent.name == "li" else None
        if not item and not PARAGRAPH_LABEL.fullmatch(name):
            continue
        nodes = nodes_after(bold, stop_at_br=not item)
        text = "".join(str(node.extract()) for node in nodes)
        assert text.strip(), f"A choice with no text: {name}"
        sections.append(_section(name, text))
        bold.decompose()
        if item:
            assert not get_text(item).strip(), f"Text beside the choice {name}: {item}"
            item.decompose()
    for ul in bs.find_all("ul"):
        if not get_text(ul).strip():
            ul.decompose()
    return sections
