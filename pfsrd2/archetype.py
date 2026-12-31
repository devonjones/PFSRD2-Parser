"""Parse the pages of class archetypes, which change the features of a class."""

import functools
import re

from bs4 import BeautifulSoup, SoupStrainer

from pfsrd2.feature import (
    read_feature,
    read_text,
    read_traits,
    sidebar_section_filter,
    split_siege_weapon,
)
from pfsrd2.lore import finish_page, start_page
from universal.action_block import HEADINGS
from universal.link_edition import link_edition_pass
from universal.supersede import parse_and_write
from universal.universal import (
    RESULT_LABELS,
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_sources_from_bs,
    extract_title_link,
    handle_alternate_link,
    page_link,
    parse_universal,
)
from universal.utils import (
    collapse_breaks,
    content_filter,
    get_text,
    has_name,
    nodes_after,
    opens_a_line,
    pfs_icon_filter,
    pfs_pass,
    trim_breaks,
)

# "Vindicator 1st", and "Wellspring Magic (1st)" in older books
LEVEL_IN_NAME = re.compile(r"(?P<name>.+) \(?(?P<level>\d+)(?:st|nd|rd|th)\)?")
# Headings that AoN prints inside a feat
IN_FEATS = re.compile("Legacy Content$|This Feat may contain spoilers")
FEAT_LEVEL = re.compile(r"Feat (\d+)$")
FEAT_HREF = re.compile(r"Feats\.aspx\?ID=(\d+)(?:&ArchLevel=\d+)?$")
# Archetype -> the subclass record that has some of its text too, and the outermost sections and
# adjustments that repeat it, in page order. None is the adjustment with no name.
REPRINTS = {
    "Avenger": (("Rackets", 10, "Avenger"), ["Avenger Racket"]),
    "Battle Harbinger": (
        ("Doctrines", 6, "Battle Creed"),
        [
            *(None, "Spellcasting Adjustment", "Divine Font Adjustment", "Doctrine Adjustment"),
            "Battle Creed",
        ],
    ),
    "Bloodrager": (("Instincts", 14, "Bloodrager Instinct"), ["Bloodrager Instinct"]),
    "Munitions Master": (
        ("Innovations", 4, "Light Mortar Innovation"),
        [
            *("Contained Shrapnel", "Enhanced Shrapnel", "Spring-Loaded"),
            *("Blanching Chamber", "Earthbreaker", "Narrow Blast"),
            *("Enhanced Damage", "Impossible Alloy", "Precise Blast"),
        ],
    ),
    "Spellshot": (
        ("Ways", 5, "Way of the Spellshot"),
        [
            *("Way Of The Spellshot", "Slinger's Reload"),
            *("Initial Deed", "Advanced Deed", "Greater Deed"),
        ],
    ),
    "Vindicator": (("HuntersEdge", 7, "Vindication"), ["Vindication Edge", "Vindication"]),
}


def parse_archetype(filename, options):
    return parse_and_write(filename, options, _archetype_struct, "archetypes", unique=True)


def _archetype_struct(filename, options):
    """Every pass up to a validated archetype; parse_and_write decides whether to write it."""
    dedications, pfs_found = [], []
    details = parse_universal(
        filename,
        cssclass="main",
        pre_filters=[
            _feat_list_filter(dedications),
            _rules_link_filter,
            pfs_icon_filter(pfs_found),
            content_filter,
            sidebar_section_filter,
        ],
    )
    alternate_link = handle_alternate_link(details)
    (opening,) = details
    page = start_page(opening, "archetype") | {"category": "class"}
    struct = {"type": "archetype", "archetype": page, "alternate_link": alternate_link}
    struct["edition"] = edition_pass(opening["sections"])
    pfs_pass(struct, page, pfs_found)
    _read_opening(struct)
    (page["dedication"],) = dedications
    headings = opening["sections"]
    if headings[0]["name"] == "Legacy Content":
        headings = headings[0]["sections"] + headings[1:]  # start_page took its text
    page |= read_text({"text": page["text"], "sections": []})
    first, *rest = headings
    # AoN prints some of the features one heading level below the first
    rest = first["sections"] + rest
    first = _read_first_feature(page, first | {"sections": []}, rest)
    page["sections"] += [first] + [_read_feature(heading) for heading in rest]
    _link_reprints(page)
    finish_page(struct, filename, options)
    # After finish_page: its trait pass embeds the traits, whose links must follow too
    link_edition_pass(struct)
    return struct


@functools.cache
def feat_levels(filename):
    """The level at which an archetype's page offers each feat, by the feat's id."""
    with open(filename) as fp:
        # Only the headings: the misnested tags of the PFS icon would close a span around a heading
        # and the heading with it
        soup = BeautifulSoup(fp.read(), "html.parser", parse_only=SoupStrainer("h2"))
    levels = {}
    for heading in soup.find_all("h2"):
        level = FEAT_LEVEL.search(get_text(heading).strip())
        if level:
            link = heading.find("a", href=FEAT_HREF)
            assert link, f"No link to the feat: {heading}"
            aonid, value = int(FEAT_HREF.match(link["href"])[1]), int(level[1])
            assert levels.get(aonid, value) == value, f"Feat {aonid} at two levels: {filename}"
            levels[aonid] = value
    return levels


# Pre-filters: run before parse_universal takes the page apart


def _feat_list_filter(dedications):
    """A pre-filter that cuts the feats off the end of the page and appends a link to the dedication
    feat to dedications.

    Each feat has a record that names its archetypes."""

    def cut_feats(soup):
        main = soup.find(id="main")
        feats = [h for h in main.find_all("h2") if FEAT_LEVEL.search(get_text(h).strip())]
        assert feats, "The page has no feats"
        for heading in feats:
            traits = [get_text(node) for node in nodes_after(heading) if has_name(node, "span")]
            if "Dedication" in traits:
                dedications.append(_feat_link(heading))
        titles = main.find_all("h1", string="Additional Feats")
        start = titles[0] if titles else feats[0]
        assert start.parent is main and all(feat.parent is main for feat in feats), "Feats in a box"
        others = [h for h in start.find_next_siblings(HEADINGS) if h not in feats]
        others = [
            name for h in others if (name := get_text(h).strip()) and not IN_FEATS.match(name)
        ]
        others += start.find_next_siblings(class_="sidebar")
        assert not others, f"After the feats: {others}"
        for node in [start, *start.next_siblings]:
            node.extract()

    return cut_feats


def _feat_link(heading):
    link = heading.find("a", href=re.compile(r"^Feats\.aspx\?ID=\d+$"))
    assert link, f"No link to the feat: {heading}"
    return page_link(get_text(link).strip(), "Feats", int(link["href"].split("=")[1]))


def _rules_link_filter(soup):
    """Drop AoN's own pointer to the general rules on the archetype."""
    pointer = "Click here for more rules on using this archetype."
    for link in soup.find_all("a", string=pointer):
        assert link["href"].startswith("Rules.aspx?ID="), f"Not a link to the rules: {link}"
        link.decompose()


# The page


def _read_opening(struct):
    """Take the title, rarity and source from the text."""
    page = struct["archetype"]
    bs = BeautifulSoup(page["text"], "html.parser")
    struct["name"] = page["name"] = extract_title_link(bs, "Archetypes")
    read_traits(page, bs)
    names = {trait["name"] for trait in page.get("traits", [])}
    assert names <= {"Uncommon", "Rare", "Unique"}, f"{struct['name']} has traits: {names}"
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    page["text"] = str(bs)


def _read_feature(heading):
    """A headed feature. Many have their level in the heading's own text, not in a span."""
    feature = read_feature(heading)
    match = LEVEL_IN_NAME.fullmatch(feature["name"])
    if match:
        assert feature["level"] is None, f"Two levels: {heading['name']}"
        feature |= {"name": match["name"], "level": int(match["level"])}
    return feature


def _read_first_feature(page, heading, others):
    """The feature that holds the archetype's prerequisites and its adjustments to the class.
    Take both from its text. A siege weapon among the other headings is taken from them and goes
    under the last adjustment."""
    bs = BeautifulSoup(heading["text"], "html.parser")
    labels = [bold for bold in bs.find_all("b") if _is_label(bold)]
    (prerequisites,) = [bold for bold in labels if _label(bold) == "Prerequisites"]
    adjustments = [bold for bold in labels if re.search(r"\bAdjustments?$", _label(bold))]
    assert adjustments, f"{page['name']} has no adjustments"
    value = "".join(str(n.extract()) for n in nodes_after(prerequisites, stop_at_br=True))
    page["prerequisite"] = value.strip().removeprefix(":").strip()
    assert page["prerequisite"], f"{page['name']} has empty prerequisites"
    extract_field_links(page, "prerequisite")
    # Print goes on with changes under no label of their own
    page["adjustments"] = [
        adjustment
        for bold in [prerequisites, *adjustments]
        if (adjustment := _take_adjustment(bold, bold is not prerequisites))
    ]
    rest = str(bs)
    siege_weapons = [h for h in others if 'game-obj="SiegeWeapons"' in h["name"]]
    assert len(siege_weapons) <= 1, f"{page['name']} has {len(siege_weapons)} siege weapons"
    for weapon in siege_weapons:
        others.remove(weapon)
        entry, text = split_siege_weapon(weapon)
        rest += f"<br/><br/>{text}"
        page["adjustments"][-1]["sections"] = [entry]
    return _read_feature(heading | {"text": collapse_breaks(rest)})


def _label(bold):
    return get_text(bold).strip().removesuffix(":").strip()


def _is_label(bold):
    return opens_a_line(bold) and _label(bold) not in RESULT_LABELS


def _take_adjustment(bold, named):
    """The text after a label up to the next one, with the results of a check it calls for."""
    bs = BeautifulSoup("", "html.parser")
    bs.extend([node.extract() for node in nodes_after(bold, stop=_is_label)])
    name = _label(bold) if named else None
    bold.decompose()
    adjustment = {"type": "section", "name": name}
    extract_bold_fields(adjustment, bs, RESULT_LABELS, decompose=True, stop_at_br=True)
    adjustment["text"] = trim_breaks(str(bs).strip().removeprefix(":"))
    if not adjustment["text"]:
        assert not named, f"An adjustment with no text: {name}"
        return None
    extract_field_links(adjustment, "text")
    return adjustment


def _link_reprints(page):
    """Link the sections whose text a subclass record has too, so that an app can show it once."""
    if page["name"] not in REPRINTS:
        return
    (game_obj, aonid, name), repeated = REPRINTS[page["name"]]
    link = page_link(name, game_obj, aonid)
    linked = []
    sections = page["adjustments"] + page["sections"]
    while sections:
        section = sections.pop(0)
        if section["name"] in repeated:
            section["link"] = link
            linked.append(section["name"])
        else:
            sections = section.get("sections", []) + sections
    assert linked == repeated, f"{page['name']} links {linked}, not {repeated}"
