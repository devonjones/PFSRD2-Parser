import os
import re

from bs4 import BeautifulSoup, Comment

from pfsrd2.ancestry_lore import credited_sources, read_introduction, read_lore, start_ancestry
from pfsrd2.license import license_consolidation_pass, license_pass, licensed_books
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.traits import trait_db_pass
from universal.action_block import extract_called_actions, take_called_ability
from universal.markdown import forbid_labels
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_legacy_marker,
    extract_link,
    extract_sources_from_bs,
    extract_span_traits,
    extract_title_link,
    game_id_pass,
    handle_alternate_link,
    href_filter,
    image_clearance_pass,
    is_action,
    parse_universal,
)
from universal.utils import (
    bold_cells_to_headers,
    content_filter,
    extract_named_items,
    get_text,
    has_name,
    next_content_sibling,
    pfs_icon_filter,
    pfs_pass,
    remove_empty_fields,
    strip_block_tags,
    trim_breaks,
)

VERSATILE = "Versatile Heritage"
HEADINGS = ["h1", "h2", "h3"]


def parse_heritage(filename, options):
    return parse_and_write(filename, options, _heritage_struct)


def _heritage_struct(filename, options):
    """Every pass up to a validated heritage; parse_and_write decides whether to write it."""
    ancestries, printed, pfs_found = [], [], []
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        pre_filters=[
            _nav_ancestry_filter(ancestries),
            content_filter,
            _comment_filter,
            _feats_filter,
            _printed_text_filter(printed),
            _action_box_filter,
            pfs_icon_filter(pfs_found),
        ],
    )
    alternate_link = handle_alternate_link(details)
    (page,) = details
    heritage = {
        "type": "stat_block_section",
        "subtype": "heritage",
        "text": page["name"] + page["text"],
    }
    struct = {"type": "heritage", "heritage": heritage, "sections": []}
    pfs_pass(struct, heritage, pfs_found, stop_at_br=True)
    _read_heritage(struct)
    struct["edition"] = edition_pass(struct.pop("sections"))
    ((ancestry, lists_heritages),) = ancestries
    if "ancestry_page" in heritage:
        alternate_link = _read_ancestry_page(struct, filename, printed[0], ancestry, alternate_link)
    struct["alternate_link"] = alternate_link
    if not heritage.get("versatile"):
        assert lists_heritages, f"{struct['name']}: {ancestry} is not an ancestry with heritages"
        heritage["ancestry"] = ancestry
    aon_pass(struct, filename.split("/")[-1])
    game_id_pass(struct)
    books = licensed_books(struct["sources"], credited_sources(heritage))
    trait_db_pass(struct)
    image_clearance_pass(struct, "heritage")
    license_pass(struct, books)
    license_consolidation_pass(struct)
    strip_block_tags(struct)
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=forbid_labels)
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "heritage.schema.json")
    return struct


# Pre-filters: reading and repairs done before parse_universal takes the page apart


def _nav_ancestry_filter(found):
    """Append the ancestry the navigation names, and whether it links its list of heritages.

    A versatile heritage has its own page there, and no list."""

    def read_nav(soup):
        nav = soup.find(id="main").find("hr").find_all_previous("a", href=re.compile("^Ancestries"))
        anchors = [a for a in nav if re.fullmatch(r"Ancestries\.aspx\?ID=\d+", a["href"])]
        assert len(anchors) == 1, f"Expected one ancestry in the navigation: {anchors}"
        link = _link(anchors[0])
        assert link["name"].endswith(" Details"), f"Not a link to an ancestry: {link}"
        link["name"] = link["alt"] = link["name"].removesuffix(" Details")
        listed = f"Heritages.aspx?Ancestry={link['aonid']}"
        found.append((link, bool(anchors[0].find_next_sibling("a", href=listed))))

    return read_nav


def _comment_filter(soup):
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()


def _feats_filter(soup):
    """Drop the closing list of feats that require the heritage. Each feat has the link."""
    for heading in soup.find(id="main").find_all("h3", string=re.compile("^Feats Requiring ")):
        rest = list(heading.next_siblings)
        links = [a for node in rest if node.name for a in node.find_all("a")]
        feats = links and all(a["href"].startswith("Feats.aspx?ID=") for a in links)
        assert feats, f"Not a list of feats: {heading}, {rest}"
        for link in links:
            link.extract()
        beside = "".join(str(node) for node in rest).replace("<u></u>", "").strip(", ")
        assert not beside, f"Text beside the feats: {beside}"
        for node in [heading, *rest]:
            node.extract()


def _printed_text_filter(found):
    """Append the page's text from its title on, as _printed_text gives it."""
    return lambda soup: found.append(_printed_text(str(soup.find(id="main"))))


def _printed_text(html):
    """The text without its whitespace or the link to the other edition."""
    bs = BeautifulSoup(html, "html.parser")
    for sidebar in bs.select("div.siderbarlook"):
        sidebar.decompose()
    return "".join(get_text(bs).split())


def _action_box_filter(soup):
    """Put an action that is printed under a bare heading in the box AoN gives most of them."""
    for icon in soup.select("h3.title > span.action"):
        heading = icon.parent
        if heading.find_parent("div", class_="calledAction"):
            continue
        rest = list(heading.next_siblings)
        box = soup.new_tag("div", attrs={"class": "calledAction"})
        heading.insert_before(box)
        for node in [heading, *rest]:
            assert node is heading or node.name not in HEADINGS, f"Two headings: {node}"
            box.append(node.extract())


def _copy_filter(copies):
    """Cut off the copy of the heritage that ends its Ancestries page, and the kind of heritage
    beside the title. Append the kind, the copy's link to the heritage, and its text."""

    def cut_copy(soup):
        main = soup.find(id="main")
        kind = main.find("a", href=re.compile("^Heritages"))
        opening, closing = kind.previous_sibling, kind.next_sibling
        assert (opening.strip(), closing.strip()) == ("(", ")"), f"Not beside the title: {kind}"
        heading = main.find_all("h1")[-1]
        assert get_text(heading).strip() == get_text(kind), f"Not the heritage: {heading}"
        nodes = [node.extract() for node in list(heading.next_siblings)]
        copy = "".join(str(node) for node in nodes)
        title = re.search(r'<a href="Heritages\.aspx\?ID=\d+">.*?</a>', copy)
        copies.append((get_text(kind), _link(title[0]), _printed_text(copy)))
        for node in (heading, opening, kind, closing):
            node.extract()

    return cut_copy


def _link(anchor):
    bs = BeautifulSoup(str(anchor), "html.parser")
    href_filter(bs)
    return extract_link(bs.find("a"))[1]


# The heritage


def _read_heritage(struct):
    heritage = struct["heritage"]
    bs = BeautifulSoup(heritage.pop("text"), "html.parser")
    struct["name"] = heritage["name"] = extract_title_link(bs, "Heritages")
    extract_legacy_marker(bs, struct)
    boxed = extract_called_actions(bs)
    extract_span_traits(heritage, bs)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    label = bs.find("b", string="Ancestry Page")
    if label:
        _, heritage["ancestry_page"] = extract_link(
            label.find_next_sibling("u").extract().find("a")
        )
        label.decompose()
    extract_bold_fields(heritage, bs, {"Additional Edict"}, decompose=True, stop_at_br=True)
    if "additional_edict" in heritage:
        heritage["edicts"] = heritage.pop("additional_edict")
    heritage["sections"] = _extract_options(bs) + _extract_headed(bs)
    heritage["abilities"] = _extract_printed_actions(bs) + boxed
    heritage["text"] = trim_breaks(str(bs))
    extract_field_links(heritage, "text")


def _extract_printed_actions(bs):
    """Actions printed in the text: a bold name, an action icon, and all that follows."""

    def names_an_action(bold):
        icon = next_content_sibling(bold)
        return has_name(icon, "span") and is_action(icon)

    names = [bold for bold in bs.find_all("b") if names_an_action(bold)]
    return [take_called_ability(bold, stop=names_an_action) for bold in names]


def _extract_options(bs):
    """The list items, each with a bold name and the actions it grants. A list with no
    names stays in the text."""
    if not bs.select("li b"):
        return []
    actions = [_extract_printed_actions(item) for item in bs.find_all("li")]
    items = extract_named_items(bs, lambda _: False)
    assert len(items) == len(actions), f"A list item with no name: {bs}"
    sections = []
    for (name, text), granted in zip(items, actions, strict=True):
        section = {"type": "section", "name": name, "text": trim_breaks(text.strip().lstrip(":"))}
        extract_field_links(section, "text")
        section["abilities"] = granted
        sections.append(section)
    return sections


def _extract_headed(bs):
    """Text under a heading. The heading of a table stays with the text it illustrates."""
    for table in bs.find_all("table"):
        bold_cells_to_headers(table)
        for mark in table.find_all("sup"):
            mark.insert_before(" ")
        for cell in table.find("tr").find_all("td"):
            cell.name = "th"
    for heading in bs.find_all(HEADINGS):
        if not get_text(heading).strip():
            heading.decompose()
    sections = []
    for heading in bs.find_all(HEADINGS):
        name = get_text(heading).strip()
        if name.startswith("Table "):
            heading.insert_before(bs.new_tag("br"), bs.new_tag("br"))
            heading.unwrap()
        else:
            html = "".join(str(node.extract()) for node in list(heading.next_siblings))
            section = {"type": "section", "name": name, "text": trim_breaks(html)}
            extract_field_links(section, "text")
            sections.append(section)
            heading.decompose()
    return sections


# The heritage's own Ancestries page


def _read_ancestry_page(struct, filename, printed, ancestry, alternate_link):
    """Read the Ancestries page about this heritage into it, and return the alternate link."""
    heritage = struct["heritage"]
    link = heritage["ancestry_page"]
    details, (kind, _, copy), pfs_found = _parse_ancestry_page(filename, link["aonid"])
    assert copy == printed, f"{struct['name']}: its Ancestries page prints another text"
    page_link = handle_alternate_link(details)
    (lore,) = details
    page = {"ancestry": start_ancestry(lore)}
    page["ancestry"]["subtype"] = "ancestry_page"
    assert edition_pass(lore["sections"]) == struct["edition"], f"{struct['name']}: two editions"
    pfs_pass(page, page["ancestry"], pfs_found)
    read_introduction(page)
    read_lore(page["ancestry"], lore["sections"])
    assert page["name"] == struct["name"], f"{page['name']} is not {struct['name']}"
    heritage["ancestry_page"] = page["ancestry"] | {
        "link": link,
        "sources": page["sources"],
        "pfs": page["pfs"],
    }
    is_own_ancestry = ancestry["aonid"] == link["aonid"]
    assert (kind == VERSATILE) == is_own_ancestry, f"{struct['name']}: {kind} under {ancestry}"
    if is_own_ancestry:
        heritage["versatile"] = True
    if page_link and page_link["game-obj"] == "Ancestries":
        page_link |= _heritage_of(filename, page_link["aonid"])
    assert alternate_link in (None, page_link), f"{struct['name']}: {alternate_link}, {page_link}"
    return page_link


def _heritage_of(filename, aonid):
    """Which heritage an Ancestries page is about."""
    _, (_, heritage, _), _ = _parse_ancestry_page(filename, aonid)
    return {"game-obj": heritage["game-obj"], "aonid": heritage["aonid"]}


def _parse_ancestry_page(filename, aonid):
    copies, pfs_found = [], []
    details = parse_universal(
        os.path.join(
            os.path.dirname(filename), "..", "Ancestries", f"Ancestries.aspx.ID_{aonid}.html"
        ),
        max_title=3,
        cssclass="main",
        pre_filters=[
            content_filter,
            _comment_filter,
            _feats_filter,
            _copy_filter(copies),
            pfs_icon_filter(pfs_found),
        ],
    )
    return details, copies[0], pfs_found
