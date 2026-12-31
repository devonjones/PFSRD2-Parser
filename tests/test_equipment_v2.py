"""Tests for equipment.py parse_universal rebuild functions."""

import os
from types import SimpleNamespace

import jsonschema
import pytest
from bs4 import BeautifulSoup

from pfsrd2 import equipment
from pfsrd2.equipment import (
    _extract_nav_categories,
    _extract_traits,
    _remove_supplementary_sections,
    _restructure_h1_title,
    _strip_equipment_nav,
    restructure_equipment_v2_pass,
)
from pfsrd2.schema import get_schema
from universal import universal
from universal.universal import edition_from_alternate_link, edition_pass
from universal.utils import (
    extract_modifier,
    extract_pfs_availability,
    extract_pfs_note,
    normalize_pfs_to_object,
    parse_section_modifiers,
    rebuilt_split_modifiers,
    split_stat_block_line,
)


# ---------------------------------------------------------------------------
# extract_modifier (moved from creatures.py)
# ---------------------------------------------------------------------------
class TestExtractModifier:
    def test_no_parens(self):
        assert extract_modifier("simple text") == ("simple text", None)

    def test_basic_modifier(self):
        text, mod = extract_modifier("longsword (magical)")
        assert text == "longsword"
        assert mod == "magical"

    def test_modifier_with_trailing_text(self):
        text, mod = extract_modifier("damage (fire) extra")
        assert text == "damage extra"
        assert mod == "fire"

    def test_empty_parens(self):
        text, mod = extract_modifier("value ()")
        assert text == "value"
        assert mod == ""


# ---------------------------------------------------------------------------
# split_stat_block_line (moved from creatures.py)
# ---------------------------------------------------------------------------
class TestSplitStatBlockLine:
    def test_simple_comma_split(self):
        assert split_stat_block_line("a, b, c") == ["a", "b", "c"]

    def test_semicolon_split(self):
        assert split_stat_block_line("a; b") == ["a", "b"]

    def test_respects_parens(self):
        result = split_stat_block_line("swim 20 (underwater only), fly 30")
        assert result == ["swim 20 (underwater only)", "fly 30"]

    def test_strips_whitespace(self):
        assert split_stat_block_line("  a , b  ") == ["a", "b"]


# ---------------------------------------------------------------------------
# rebuilt_split_modifiers (moved from creatures.py)
# ---------------------------------------------------------------------------
class TestRebuiltSplitModifiers:
    def test_no_parens(self):
        assert rebuilt_split_modifiers(["a", "b", "c"]) == ["a", "b", "c"]

    def test_rejoins_split_parens(self):
        parts = ["swim 20 (underwater", "cold)", "fly 30"]
        assert rebuilt_split_modifiers(parts) == ["swim 20 (underwater, cold)", "fly 30"]


# ---------------------------------------------------------------------------
# parse_section_modifiers (moved from creatures.py)
# ---------------------------------------------------------------------------
class TestParseSectionModifiers:
    def test_no_modifier(self):
        section = {"name": "Perception"}
        result = parse_section_modifiers(section, "name")
        assert result["name"] == "Perception"
        assert "modifiers" not in result

    def test_with_modifier(self):
        section = {"name": "Perception (darkvision)"}
        result = parse_section_modifiers(section, "name")
        assert result["name"] == "Perception"
        assert len(result["modifiers"]) == 1
        assert result["modifiers"][0]["name"] == "darkvision"


# ---------------------------------------------------------------------------
# _strip_equipment_nav
# ---------------------------------------------------------------------------
class TestStripEquipmentNav:
    def test_strips_nav_before_direct_child_hr(self):
        html = """<div id="main">
        <span><h1>Nav</h1><hr/></span>
        <span><h2>Sub Nav</h2></span>
        <hr/>
        <h1 class="title">Content</h1>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        _strip_equipment_nav(soup)
        main = soup.find(id="main")
        assert "Nav" not in main.get_text()
        assert "Sub Nav" not in main.get_text()
        assert "Content" in main.get_text()

    def test_no_hr_asserts(self):
        html = '<div id="main"><h1 class="title">Content</h1></div>'
        soup = BeautifulSoup(html, "html.parser")
        with pytest.raises(AssertionError, match="No direct-child"):
            _strip_equipment_nav(soup)


# ---------------------------------------------------------------------------
# _extract_nav_categories
# ---------------------------------------------------------------------------
class TestExtractNavCategories:
    def test_category_and_subcategory(self):
        # Mirrors real nav shape: two sibling spans, the first containing its
        # own internal <hr> (so the nav boundary must be direct-child-only),
        # many links per header with only the current one underlined, and
        # newlines inside the <u> (exercises .strip()).
        html = """<div id="main">
        <span><h1 style="text-align:center"><a href="Equipment.aspx?Category=1">
        Adventuring Gear</a> | <a href="Equipment.aspx?Category=23">
        <u>
        Runes</u>
        </a> | <a href="Equipment.aspx?Category=46">
        Tattoos</a></h1><hr/></span>
        <span><h2 style="text-align:center"><a href="Equipment.aspx?Category=23&amp;Subcategory=78">
        Accessory Runes</a> | <a href="Equipment.aspx?Category=23&amp;Subcategory=25">
        <u>
        Fundamental Weapon Runes</u>
        </a></h2></span>
        <hr/>
        <h1 class="title">Striking</h1>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        assert _extract_nav_categories(soup) == {
            "item_category": "Runes",
            "item_subcategory": "Fundamental Weapon Runes",
        }

    def test_h2_without_underline_yields_no_subcategory(self):
        html = """<div id="main">
        <span><h1><a href="Equipment.aspx?Category=23"><u>Runes</u></a></h1>
        <h2><a href="Equipment.aspx?Category=23&amp;Subcategory=78">Accessory Runes</a> |
        <a href="Equipment.aspx?Category=23&amp;Subcategory=25">Fundamental Weapon Runes</a></h2></span>
        <hr/>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        assert _extract_nav_categories(soup) == {"item_category": "Runes"}

    def test_category_only(self):
        # h1 as a direct child of #main (no wrapping span) covers the
        # direct-child header branch of the nav scan.
        html = """<div id="main">
        <h1><a href="Vehicles.aspx"><u>Vehicles</u></a></h1>
        <hr/>
        <h1 class="title">Sleigh</h1>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        assert _extract_nav_categories(soup) == {"item_category": "Vehicles"}

    def test_no_category_asserts(self):
        html = '<div id="main"><hr/><h1 class="title">Content</h1></div>'
        soup = BeautifulSoup(html, "html.parser")
        with pytest.raises(AssertionError, match="No underlined category"):
            _extract_nav_categories(soup)

    def test_no_main_div_asserts(self):
        html = '<div><h1><a href="Equipment.aspx?Category=23"><u>Runes</u></a></h1></div>'
        soup = BeautifulSoup(html, "html.parser")
        with pytest.raises(AssertionError, match="No #main div"):
            _extract_nav_categories(soup)

    def test_underline_without_link_ignored(self):
        html = """<div id="main">
        <span><h1><u>Plain Underline</u></h1>
        <h1><a href="Equipment.aspx?Category=23"><u>Runes</u></a></h1></span>
        <hr/>
        <h1 class="title">Striking</h1>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        assert _extract_nav_categories(soup) == {"item_category": "Runes"}

    def test_plain_underline_before_link_in_same_header(self):
        # A decorative <u> earlier in the SAME header must not mask the
        # real underlined link that follows it.
        html = """<div id="main">
        <span><h1><u>Decoration</u> <a href="Equipment.aspx?Category=23"><u>Runes</u></a></h1></span>
        <hr/>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        assert _extract_nav_categories(soup) == {"item_category": "Runes"}

    def test_underlined_content_header_after_nav_ignored(self):
        html = """<div id="main">
        <span><h1><a href="Equipment.aspx?Category=23"><u>Runes</u></a></h1></span>
        <hr/>
        <h1 class="title">Striking</h1>
        <h2><a href="Rules.aspx?ID=1"><u>Content Link</u></a></h2>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        assert _extract_nav_categories(soup) == {"item_category": "Runes"}

    def test_empty_underline_asserts(self):
        html = """<div id="main">
        <span><h1><a href="Equipment.aspx?Category=23"><u></u></a></h1></span>
        <hr/>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        with pytest.raises(AssertionError, match="Empty underlined h1"):
            _extract_nav_categories(soup)

    def test_duplicate_category_asserts(self):
        html = """<div id="main">
        <span><h1><a href="Equipment.aspx?Category=23"><u>Runes</u></a></h1>
        <h1><a href="Equipment.aspx?Category=15"><u>Consumables</u></a></h1></span>
        <hr/>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        with pytest.raises(AssertionError, match="Multiple underlined h1"):
            _extract_nav_categories(soup)

    def test_duplicate_subcategory_asserts(self):
        html = """<div id="main">
        <span><h1><a href="Equipment.aspx?Category=23"><u>Runes</u></a></h1>
        <h2><a href="Equipment.aspx?Category=23&amp;Subcategory=25"><u>Fundamental Weapon Runes</u></a></h2>
        <h2><a href="Equipment.aspx?Category=23&amp;Subcategory=26"><u>Armor Property Runes</u></a></h2></span>
        <hr/>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        with pytest.raises(AssertionError, match="Multiple underlined h2"):
            _extract_nav_categories(soup)

    def test_empty_subcategory_underline_asserts(self):
        html = """<div id="main">
        <span><h1><a href="Equipment.aspx?Category=23"><u>Runes</u></a></h1>
        <h2><a href="Equipment.aspx?Category=23&amp;Subcategory=25"><u> </u></a></h2></span>
        <hr/>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        with pytest.raises(AssertionError, match="Empty underlined h2"):
            _extract_nav_categories(soup)


class TestNavCategoriesEndToEnd:
    """Full-pipeline checks that nav categories land in the stat_block."""

    def _parse(self, subdir, filename, equipment_type):
        from tests.test_equipment_activation import parse_equipment_file

        test_file = os.path.join(
            os.path.dirname(__file__),
            "..",
            "..",
            "pfsrd2-web",
            "2e.aonprd.com",
            subdir,
            filename,
        )
        if not os.path.exists(test_file):
            pytest.skip(f"Test file not found: {test_file}")
        # skip_schema=False so these also exercise the schema's
        # required-item_category enforcement on the main stat_block.
        return parse_equipment_file(test_file, equipment_type, skip_schema=False)

    def test_categories_land_in_stat_block(self):
        result = self._parse("Equipment", "Equipment.aspx.ID_2829.html", "equipment")
        assert "item_category" not in result
        assert "item_subcategory" not in result
        sb = result["stat_block"]
        assert sb["item_category"] == "Runes"
        assert sb["item_subcategory"] == "Fundamental Weapon Runes"
        # update() must not clobber existing stat_block fields
        assert sb["level"] == 4

    def test_vehicle_category_without_subcategory(self):
        result = self._parse("Vehicles", "Vehicles.aspx.ID_10.html", "vehicle")
        sb = result["stat_block"]
        assert sb["item_category"] == "Vehicles"
        assert "item_subcategory" not in sb


# ---------------------------------------------------------------------------
# _restructure_h1_title
# ---------------------------------------------------------------------------
class TestRestructureH1Title:
    def test_pfs_icon_with_sibling_name_link(self):
        html = """<div id="main">
        <h1 class="title"><a href="PFS.aspx"><img alt="PFS Standard"/></a></h1>
        <a href="Armor.aspx?ID=1">Padded Armor</a>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        h1 = main.find("h1", class_="title")
        _restructure_h1_title(main, h1)
        assert "Padded Armor" in h1.get_text()
        assert "__EQ_META:Standard:0__" in h1.get_text()

    def test_name_already_in_h1(self):
        html = """<div id="main">
        <h1 class="title"><a href="Weapons.aspx?ID=1">Dagger</a></h1>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        h1 = main.find("h1", class_="title")
        _restructure_h1_title(main, h1)
        assert "Dagger" in h1.get_text()
        assert "__EQ_META:Not listed:0__" in h1.get_text()

    def test_plain_text_name_in_h1(self):
        html = """<div id="main">
        <h1 class="title">Ring of Truth<span style="margin-left:auto">Item 10</span></h1>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        h1 = main.find("h1", class_="title")
        _restructure_h1_title(main, h1)
        assert "Ring of Truth" in h1.get_text()
        assert "__EQ_META:Not listed:10__" in h1.get_text()

    def test_level_inside_h1(self):
        html = """<div id="main">
        <h1 class="title">Ballista<span style="margin-left:auto; margin-right:0">Item 8</span></h1>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        h1 = main.find("h1", class_="title")
        _restructure_h1_title(main, h1)
        assert "__EQ_META:Not listed:8__" in h1.get_text()

    def test_vehicle_level_span(self):
        html = """<div id="main">
        <h1 class="title">Raft<span style="margin-left:auto; margin-right:0">Vehicle 12</span></h1>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        h1 = main.find("h1", class_="title")
        _restructure_h1_title(main, h1)
        assert "Raft" in h1.get_text()
        assert "__EQ_META:Not listed:12__" in h1.get_text()

    def test_negative_level(self):
        html = """<div id="main">
        <h1 class="title">Raft<span style="margin-left:auto; margin-right:0">Vehicle -1</span></h1>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        h1 = main.find("h1", class_="title")
        _restructure_h1_title(main, h1)
        assert "__EQ_META:Not listed:-1__" in h1.get_text()

    def test_pfs_limited(self):
        html = """<div id="main">
        <h1 class="title"><a href="PFS.aspx"><img alt="PFS Limited"/></a></h1>
        <a href="Equipment.aspx?ID=1">Thingy</a>
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        h1 = main.find("h1", class_="title")
        _restructure_h1_title(main, h1)
        assert "__EQ_META:Limited:0__" in h1.get_text()


# ---------------------------------------------------------------------------
# _remove_supplementary_sections
# ---------------------------------------------------------------------------
class TestRemoveSupplementarySections:
    def test_removes_traits_section(self):
        html = """<div id="main">
        <b>Price</b> 5 gp
        <h2 class="title">Traits</h2>
        <div class="trait-entry">Comfort: ...</div>
        <h2 class="title">Armor Specialization Effects</h2>
        <b>Source</b> Core Rulebook
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        _remove_supplementary_sections(main)
        assert "5 gp" in main.get_text()
        assert "Comfort" not in main.get_text()
        assert "Specialization" not in main.get_text()

    def test_keeps_variant_h2s(self):
        html = """<div id="main">
        <h2 class="title">Item 3</h2>
        <b>Price</b> 10 gp
        </div>"""
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        _remove_supplementary_sections(main)
        assert "Item 3" in main.get_text()
        assert "10 gp" in main.get_text()


# ---------------------------------------------------------------------------
# _remove_empty_links
# ---------------------------------------------------------------------------
class TestRemoveEmptyLinks:
    def test_removes_empty_anchors(self):
        from pfsrd2.equipment import _remove_empty_links

        html = '<div id="main"><a></a><a>  </a><a><img src="x"/></a><a href="x">Real</a></div>'
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find(id="main")
        _remove_empty_links(main)
        anchors = main.find_all("a")
        assert len(anchors) == 2
        texts = [a.get_text(strip=True) for a in anchors]
        assert "Real" in texts


_NOTE = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Ask first.<br>'


def _icon(status):
    return (
        f'<a href="PFS.aspx"><span><img alt="PFS {status}" src="i.png"></span></a>'
        if status
        else ""
    )


def _pfs(status, note):
    pfs = {"type": "stat_block_section", "subtype": "pfs", "availability": status or "Not listed"}
    return pfs | {"note": "Ask first."} if note else pfs


@pytest.fixture
def parse_page(tmp_path, monkeypatch):
    """Run a page's #main content through the whole equipment pipeline."""
    # The licenses, traits, weapon groups and edition entries are in ~/.pfsrd2, which CI
    # doesn't have; no pass here touches pfs
    stubbed = (
        "license_pass",
        "license_consolidation_pass",
        "universal_trait_db_pass",
        "link_edition_pass",
    )
    for name in stubbed + ("equipment_group_pass",):
        monkeypatch.setattr(equipment, name, lambda *args, **kwargs: None)

    def parse(content, equipment_type="equipment", category="Adventuring Gear"):
        page = tmp_path / "Equipment.aspx.ID_1.html"
        page.write_text(
            '<html><body><div id="main"><h1><a href="Equipment.aspx?Category=1">'
            f"<u>{category}</u></a></h1><hr>{content}</div></body></html>"
        )
        options = SimpleNamespace(equipment_type=equipment_type, skip_schema=True)
        return equipment._equipment_struct(str(page), options)

    return parse


def _heading(tag, icon, name, level):
    return f'<{tag} class="title">{icon}{name}<span>{level}</span></{tag}>{_SOURCE}'


_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Player Core pg. 1</i></a><br>'


def test_a_staff_page_gets_its_spell_list(parse_page):
    # The list is read from the HTML, so before the text becomes markdown
    body = '<ul><li><b>1st</b> <i><a href="Spells.aspx?ID=110">fear</a></i></li></ul>'
    page = _heading("h1", "", "Staff of Fear", "Item 4") + "<hr>A staff." + body
    stat_block = parse_page(page, category="Staves")["stat_block"]
    [entry] = stat_block["spell_slots"]["entries"]
    assert (entry["rank"], entry["spells"][0]["aonid"]) == (1, 110)
    assert "* **1st** *fear*" in stat_block["text"]


@pytest.mark.parametrize("note", ["", _NOTE])
@pytest.mark.parametrize("icon", ["Limited", None])
def test_an_item_carries_the_pfs_of_its_own_icon(parse_page, icon, note):
    struct = parse_page(_heading("h1", _icon(icon), "Wayfinder", "Item 1") + note + "<hr>Body.")
    assert struct["pfs"] == _pfs(icon, note)


@pytest.mark.parametrize("legacy", [True, False])
def test_a_legacy_heading_makes_a_legacy_item_and_leaves_no_marker(parse_page, legacy):
    heading = '<h3 class="title">Legacy Content</h3>' if legacy else ""
    struct = parse_page(_heading("h1", "", "Wayfinder", "Item 1") + heading + "<hr>Body.")
    assert struct["edition"] == ("legacy" if legacy else "remastered")
    assert "Legacy Content" not in [s.get("name") for s in struct.get("sections", [])]


_TRAIT = '<span class="trait"><a href="/Traits.aspx?ID={}">{}</a></span>'
_ABILITY_H3 = (
    '<h3 class="title"><a href="Actions.aspx?ID=3523">Empty Robes</a>'
    '<span class="action" title="Single Action">[one-action]</span></h3>'
)


def _names(traits):
    return [t["name"] for t in traits]


_CONCENTRATE = _TRAIT.format(561, "Concentrate")


@pytest.mark.parametrize(
    "body",
    [
        f"{_CONCENTRATE}<br>{_SOURCE}<b>Frequency</b> once per hour<hr>You vanish.",
        f"{_CONCENTRATE}<br>{_SOURCE}<b>Frequency</b> once per hour You vanish.",
        f"{_SOURCE}<b>Frequency</b> once per hour<hr>{_CONCENTRATE}<br>You vanish.",
    ],
    ids=["before the hr", "no hr", "after the hr"],
)
def test_a_trait_under_an_h3_ability_is_the_abilitys_not_the_items(parse_page, body):
    ability = _ABILITY_H3 + body
    page = _heading("h1", "", "Hollow Robes", "Item 13") + _TRAIT.format(92, "Illusion")
    struct = parse_page(page + "<br><hr>Robes." + ability)
    assert _names(struct["stat_block"]["traits"]) == ["Illusion"]
    (robes,) = struct["stat_block"]["statistics"]["abilities"]
    assert (robes["name"], _names(robes["traits"])) == ("Empty Robes", ["Concentrate"])
    assert "Concentrate" not in robes.get("effect", "")


def test_each_h3_ability_keeps_its_own_trait(parse_page):
    second = _ABILITY_H3.replace("Empty Robes", "Hollow Target").replace("3523", "3524")
    second += _TRAIT.format(513, "Spellshape") + "<br>" + _SOURCE + "<hr>You aim."
    page = _heading("h1", "", "Hollow Robes", "Item 13") + "<hr>Robes." + _VANISH + second
    abilities = parse_page(page)["stat_block"]["statistics"]["abilities"]
    assert [(a["name"], _names(a["traits"])) for a in abilities] == [
        ("Empty Robes", ["Concentrate"]),
        ("Hollow Target", ["Spellshape"]),
    ]


def test_an_unreadable_trait_span_under_an_h3_ability_fails(parse_page):
    ability = (
        _ABILITY_H3 + '<span class="trait">Concentrate</span><br>' + _SOURCE + "<hr>You vanish."
    )
    page = _heading("h1", "", "Hollow Robes", "Item 13") + "<hr>Robes." + ability
    with pytest.raises(AssertionError, match="Unread trait span under h3 ability 'Empty Robes'"):
        parse_page(page)


_VANISH = _ABILITY_H3 + _CONCENTRATE + "<br>" + _SOURCE + "<b>Frequency</b> once<hr>You vanish."


@pytest.mark.parametrize(
    "stats",
    [_VANISH, '<span class="trait">Illusion</span><br>'],
    ids=["under an h3 ability", "unreadable item trait"],
)
def test_a_trait_span_left_in_the_stats_area_fails(parse_page, stats):
    page = _heading("h1", "", "Hollow Robes", "Item 13") + stats + "<hr>Robes."
    with pytest.raises(AssertionError, match="Unread trait span in the stats area"):
        parse_page(page)


def test_a_trait_under_an_h3_ability_an_affliction_swallows_fails(parse_page):
    page = _heading("h1", "", "Hollow Robes", "Item 13") + "<hr>Robes.<br>"
    page += (
        "<b>Stage 1</b> drained 1 (1 round)<br>" + _ABILITY_H3 + _CONCENTRATE + "<hr>You vanish."
    )
    with pytest.raises(AssertionError, match="1 trait span.* never reached _extract_h3_abilities"):
        parse_page(page)


@pytest.mark.parametrize("heading", [_VANISH, '<h2 class="title">Ram</h2>It rams.'])
def test_a_heading_after_a_vehicles_stats_fails(parse_page, heading):
    page = _heading("h1", "", "Hollow Cart", "Vehicle 13") + "<hr>A cart.<hr>"
    page += "<b>Speed</b> 20 feet<hr>" + heading
    with pytest.raises(AssertionError, match="Hollow Cart: a heading among a vehicle's stats"):
        parse_page(page, "vehicle")


def test_a_trait_under_an_h3_ability_a_stat_swallows_fails(parse_page):
    page = _heading("h1", "", "Hollow Robes", "Item 13") + "<b>Price</b> 10 gp" + _VANISH
    with pytest.raises(AssertionError, match="1 trait span.* never reached _extract_h3_abilities"):
        parse_page(page + "<hr>Robes.")


_MODES = (
    '<h2 class="title">Melee</h2>' + _TRAIT.format(194, "Sweep") + "<br><b>Damage</b> 1d8 S<br>"
    '<h2 class="title">Ranged</h2><b>Damage</b> 1d6 P<br>'
)


def test_a_trait_under_an_h3_ability_on_a_combination_weapon_fails(parse_page):
    # The combination path never hands h3 abilities on; it must not give
    # their traits to the item or a mode instead.
    page = _heading("h1", "", "Hollow Musket", "Item 13") + _TRAIT.format(92, "Illusion")
    with pytest.raises(AssertionError, match="1 trait span.* never reached _extract_h3_abilities"):
        parse_page(page + "<br><hr>A musket." + _VANISH + _MODES, "weapon")


def test_a_trait_under_an_h3_ability_on_a_weapon_is_the_abilitys(parse_page):
    page = _heading("h1", "", "Hollow Blade", "Item 13") + _TRAIT.format(92, "Illusion")
    struct = parse_page(page + "<br><hr>A blade." + _VANISH, "weapon")
    assert _names(struct["stat_block"]["traits"]) == ["Illusion"]
    (vanish,) = struct["stat_block"]["statistics"]["abilities"]
    assert (vanish["name"], _names(vanish["traits"])) == ("Empty Robes", ["Concentrate"])


def test_a_trait_under_an_h3_ability_in_a_variant_fails(parse_page):
    page = (
        _heading("h1", "", "Hollow Robes", "Item 13")
        + "<hr>Robes."
        + _heading("h2", "", "Greater Hollow Robes", "Item 17")
        + "<hr>More robes."
        + _ABILITY_H3
        + _CONCENTRATE
        + "<br>You vanish."
    )
    with pytest.raises(AssertionError, match="Trait span under an h3 ability that nothing reads"):
        parse_page(page)


def test_a_trait_under_an_h3_ability_is_left_for_the_ability_pass():
    soup = BeautifulSoup(_ABILITY_H3 + _CONCENTRATE, "html.parser")
    sb = {}
    _extract_traits(soup, sb, h3_abilities_read_later=True)
    assert "traits" not in sb
    assert soup.find("span", class_="trait")


@pytest.mark.parametrize(
    "before",
    ["", _ABILITY_H3 + "<hr>Vanish."],
    ids=["no ability heading", "ability heading further back"],
)
@pytest.mark.parametrize("heading", ["h3", "h2"])
def test_a_trait_after_a_plain_heading_stays_the_items(before, heading):
    soup = BeautifulSoup(
        before + f'<{heading} class="title">Notes</{heading}>' + _TRAIT.format(92, "Illusion"),
        "html.parser",
    )
    sb = {}
    _extract_traits(soup, sb)
    assert _names(sb["traits"]) == ["Illusion"]


@pytest.mark.parametrize("folder", ["Treasure", "Weapons", "Armor", "Shields", "SiegeEngines"])
def test_an_item_carries_the_clearance_of_its_image(parse_page, monkeypatch, folder):
    post = {"type": "blog_post", "name": "New Gear", "url": "https://x", "date": "2024-05-01"}
    monkeypatch.setattr(universal, "_IMAGE_CLEARANCE", {f"{folder}/Wayfinder.webp": [post]})
    src = f"Images\\{folder}\\Wayfinder.webp"
    image = f'<a href="{src}"><img class="thumbnail" src="{src}"></a>'
    struct = parse_page(_heading("h1", "", "Wayfinder", "Item 1") + image + "<hr>Body.")
    image = struct["stat_block"]["image"]
    assert image["blog_clearance"]["posts"] == [post]


@pytest.mark.parametrize("level", ["Item 6", "Item -1", "Vehicle 6", "1 Sharpness Point"])
@pytest.mark.parametrize("note", ["", _NOTE])
@pytest.mark.parametrize("icon", ["Standard", "Limited", "Restricted", None])
def test_a_variant_carries_the_pfs_of_its_own_icon(parse_page, icon, note, level):
    struct = parse_page(
        _heading("h1", _icon("Standard"), "Wayfinder", "Item 1")
        + "<hr>Body."
        + _heading("h2", _icon(icon), "Lesser Wayfinder", level)
        + f"{note}<hr>Body."
        + _heading("h2", _icon("Limited"), "Greater Wayfinder", "Item 9")
        + "<hr>Body."
    )
    lesser, greater = struct["stat_block"]["variants"]
    assert lesser["name"].startswith("Lesser Wayfinder")
    assert lesser["pfs"] == _pfs(icon, note)
    assert greater["pfs"] == _pfs("Limited", "")
    assert struct["pfs"] == _pfs("Standard", "")
    jsonschema.validate(lesser["pfs"], get_schema("equipment.schema.json")["definitions"]["pfs"])


@pytest.mark.parametrize(
    "stray",
    ["{}", '<h2 class="title">{}</h2>', '<h2 class="title">{}Crafting</h2>', "<h3>{}Item 6</h3>"],
)
def test_a_pfs_icon_nothing_reads_fails(parse_page, stray):
    # It would come out as "Not listed"
    page = _heading("h1", "", "Wayfinder", "Item 1") + "<hr>Body." + stray.format(_icon("Limited"))
    with pytest.raises(AssertionError, match="PFS icon outside"):
        parse_page(page)


# ---------------------------------------------------------------------------
# extract_pfs_availability
# ---------------------------------------------------------------------------
class TestExtractPfsAvailability:
    def test_no_img_returns_none(self):
        bs = BeautifulSoup("<b>Source</b> Core", "html.parser")
        assert extract_pfs_availability(bs) is None

    def test_extracts_standard(self):
        bs = BeautifulSoup('<img alt="PFS Standard" src="x.png"/>', "html.parser")
        assert extract_pfs_availability(bs) == "Standard"
        assert bs.find("img") is None  # img removed

    def test_extracts_limited(self):
        bs = BeautifulSoup('<img alt="PFS Limited" src="x.png"/>', "html.parser")
        assert extract_pfs_availability(bs) == "Limited"

    def test_extracts_restricted(self):
        bs = BeautifulSoup('<img alt="PFS Restricted" src="x.png"/>', "html.parser")
        assert extract_pfs_availability(bs) == "Restricted"

    def test_two_icons_fail(self):
        icons = '<img alt="PFS Standard"/><img alt="PFS Limited"/>'
        with pytest.raises(AssertionError, match="More than one PFS icon"):
            extract_pfs_availability(BeautifulSoup(icons, "html.parser"))

    def test_cleans_empty_parent_wrapper(self):
        bs = BeautifulSoup(
            '<a href="PFS.aspx"><span><img alt="PFS Standard"/></span></a>', "html.parser"
        )
        extract_pfs_availability(bs)
        assert bs.find("a") is None  # empty wrapper removed
        assert bs.find("span") is None

    def test_asserts_on_invalid_availability(self):
        bs = BeautifulSoup('<img alt="PFS Exclusive" src="x.png"/>', "html.parser")
        with pytest.raises(AssertionError, match="Unknown PFS availability"):
            extract_pfs_availability(bs)


# ---------------------------------------------------------------------------
# normalize_pfs_to_object
# ---------------------------------------------------------------------------
class TestNormalizePfsToObject:
    def test_converts_string(self):
        struct = {"pfs": "Limited"}
        normalize_pfs_to_object(struct)
        assert struct["pfs"]["availability"] == "Limited"
        assert struct["pfs"]["type"] == "stat_block_section"

    def test_noop_on_dict(self):
        obj = {"type": "stat_block_section", "subtype": "pfs", "availability": "Standard"}
        struct = {"pfs": obj}
        normalize_pfs_to_object(struct)
        assert struct["pfs"] is obj  # same object, not replaced

    def test_asserts_on_none(self):
        struct = {}
        with pytest.raises(AssertionError, match="must be set"):
            normalize_pfs_to_object(struct)


# ---------------------------------------------------------------------------
# extract_pfs_note
# ---------------------------------------------------------------------------
class TestExtractPfsNote:
    def test_extracts_note(self):
        html = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> All Pathfinders have access.<br><br><b>Price</b>'
        bs = BeautifulSoup(html, "html.parser")
        struct = {"pfs": "Standard"}
        extract_pfs_note(bs, struct)
        assert isinstance(struct["pfs"], dict)
        assert struct["pfs"]["availability"] == "Standard"
        assert struct["pfs"]["note"] == "All Pathfinders have access."
        # NavigableString note text should be removed from soup
        assert "All Pathfinders" not in bs.get_text()

    def test_no_pfs_note(self):
        html = "<b>Source</b> Core Rulebook<br><b>Price</b> 5 gp"
        bs = BeautifulSoup(html, "html.parser")
        struct = {"pfs": "Standard"}
        extract_pfs_note(bs, struct)
        # pfs stays as string when no note found
        assert struct["pfs"] == "Standard"

    def test_stops_at_hr(self):
        html = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Note text.<br><hr>Description here.'
        bs = BeautifulSoup(html, "html.parser")
        struct = {"pfs": "Limited"}
        extract_pfs_note(bs, struct)
        assert struct["pfs"]["note"] == "Note text."
        assert struct["pfs"]["availability"] == "Limited"
        # Description should remain in soup
        assert "Description here" in bs.get_text()

    def test_strips_leading_colon(self):
        html = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u>: Note with colon.<br><br>'
        bs = BeautifulSoup(html, "html.parser")
        struct = {"pfs": "Standard"}
        extract_pfs_note(bs, struct)
        assert struct["pfs"]["note"] == "Note with colon."

    def test_preserves_pfs_availability(self):
        html = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Restricted note<br><br>'
        bs = BeautifulSoup(html, "html.parser")
        struct = {"pfs": "Restricted"}
        extract_pfs_note(bs, struct)
        assert struct["pfs"]["availability"] == "Restricted"

    def test_asserts_on_missing_u_wrapper(self):
        html = "<b><i>PFS Note</i></b> orphan note"
        bs = BeautifulSoup(html, "html.parser")
        struct = {"pfs": "Standard"}
        with pytest.raises(AssertionError, match="expected <u> wrapper"):
            extract_pfs_note(bs, struct)


# ---------------------------------------------------------------------------
# edition_from_alternate_link - list handling
# ---------------------------------------------------------------------------
class TestEditionFromAlternateLinkList:
    def test_single_dict(self):
        struct = {"alternate_link": {"alternate_type": "remastered"}}
        assert edition_from_alternate_link(struct) == "legacy"

    def test_list_with_consistent_types(self):
        struct = {
            "alternate_link": [
                {"alternate_type": "remastered"},
                {"alternate_type": "remastered"},
            ]
        }
        assert edition_from_alternate_link(struct) == "legacy"

    def test_list_with_conflicting_types_asserts(self):
        struct = {
            "alternate_link": [
                {"alternate_type": "remastered"},
                {"alternate_type": "legacy"},
            ]
        }
        with pytest.raises(AssertionError, match="Conflicting"):
            edition_from_alternate_link(struct)

    def test_no_alternate_link(self):
        assert edition_from_alternate_link({}) is None


# ---------------------------------------------------------------------------
# restructure_equipment_v2_pass
# ---------------------------------------------------------------------------
class TestRestructureEquipmentV2Pass:
    def test_basic_restructure(self):
        details = [
            {
                "type": "section",
                "name": "__EQ_META:Standard:5__ Longsword",
                "text": '<a aonid="1" game-obj="Weapons">Longsword</a><b>Source</b> Core',
                "sections": [],
            }
        ]
        struct = restructure_equipment_v2_pass(details, "weapon")
        assert struct["name"] == "Longsword"
        assert struct["pfs"] == "Standard"
        assert struct["type"] == "weapon"
        sb = struct["sections"][0]
        assert sb["level"] == 5
        assert sb["type"] == "stat_block"
        assert sb["subtype"] == "weapon"

    def test_negative_level(self):
        details = [
            {
                "type": "section",
                "name": "__EQ_META:Standard:-1__ Raft",
                "text": '<a aonid="77" game-obj="Vehicles">Raft</a><b>Source</b> GM Core',
                "sections": [],
            }
        ]
        struct = restructure_equipment_v2_pass(details, "vehicle")
        assert struct["name"] == "Raft"
        sb = struct["sections"][0]
        assert sb["level"] == -1

    @pytest.mark.parametrize("icon", ["Standard", "Limited", "Restricted", None])
    def test_pfs_from_the_h1_icon_fits_the_schema(self, icon):
        img = f'<a href="PFS.aspx"><span><img alt="PFS {icon}"/></span></a>' if icon else ""
        soup = BeautifulSoup(
            f'<div id="main"><h1 class="title">{img}<a href="V.aspx?ID=1">Raft</a></h1></div>',
            "html.parser",
        )
        h1 = soup.h1
        _restructure_h1_title(soup.div, h1)
        detail = {"type": "section", "name": h1.get_text(), "text": "", "sections": []}
        struct = restructure_equipment_v2_pass([detail], "vehicle")
        assert (struct["name"], struct["pfs"]) == ("Raft", icon or "Not listed")
        normalize_pfs_to_object(struct)
        pfs = get_schema("equipment.schema.json")["definitions"]["pfs"]
        jsonschema.validate(struct["pfs"], pfs)

    @pytest.mark.parametrize("legacy", [True, False])
    def test_the_legacy_content_heading_decides_the_edition(self, legacy):
        heading = '<h3 class="title">Legacy Content</h3>' if legacy else ""
        details = [
            {
                "type": "section",
                "name": "__EQ_META:Standard:1__ Raft",
                "text": f'{heading}<a aonid="77" game-obj="Vehicles">Raft</a><b>Source</b> Core',
                "sections": [],
            }
        ]
        struct = restructure_equipment_v2_pass(details, "vehicle")
        sb, *rest = struct["sections"]  # restructure_pass lifts the stat block out first
        assert "Legacy Content" not in sb["text"]
        assert edition_pass(rest) == ("legacy" if legacy else "remastered")

    def test_an_image_link_without_a_legacy_heading_is_lifted_out_of_the_text(self):
        details = [
            {
                "type": "section",
                "name": "__EQ_META:Standard:1__ Raft",
                "text": '<a href="Images\\Equipment\\Raft.webp">pic</a><b>Source</b> Core',
                "sections": [],
            }
        ]
        sb = restructure_equipment_v2_pass(details, "vehicle")["sections"][0]
        assert sb["image"]["image"] == "Raft.webp"
        assert "Images" not in sb["text"]

    def test_missing_meta_prefix_asserts(self):
        details = [{"type": "section", "name": "No Prefix", "text": "", "sections": []}]
        with pytest.raises(AssertionError, match="__EQ_META__"):
            restructure_equipment_v2_pass(details, "armor")


_VENOM = "<br><br><b>Saving Throw</b> DC 28 Fortitude; <b>Stage 1</b> slowed 1 (1 round)"


def _venom(stat_block):
    affliction = stat_block.get("affliction")
    return affliction and (affliction["name"], affliction["saving_throw"]["dc"])


def test_an_affliction_is_its_own_stat_blocks(parse_page):
    item = _heading("h1", "", "Venom Spear", "Item 11") + "<hr>A spear of coral and glass."
    variant = _heading("h2", "", "Venom Spear (Greater)", "Item 14") + "Sharper glass."
    on_item = parse_page(item + _VENOM)["stat_block"]
    assert _venom(on_item) == ("Venom Spear", 28)
    on_variant = parse_page(item + variant + _VENOM)["stat_block"]
    assert _venom(on_variant) is None
    assert _venom(on_variant["variants"][0]) == ("Venom Spear (Greater)", 28)


def test_the_schema_has_every_affliction_field_the_parser_writes():
    schema = get_schema("equipment.schema.json")["definitions"]
    fields = {*equipment._AFFLICTION_FIELDS.values(), "traits", "stages", "links"}
    assert fields <= set(schema["affliction"]["properties"])
    assert schema["affliction"]["properties"]["level"] == {"type": "integer"}
    stage = schema["affliction_stage"]["properties"]
    assert stage["abilities"] == {"$ref": "#/definitions/abilities"}


_POISON = '<a href="Traits.aspx?ID=126">poison</a>'
_SPEAR = _heading("h1", "", "Venom Spear", "Item 11") + "<b>Bulk</b> 1"
_SPEAR_ACTIVATE = (
    "<hr>A spear of coral and black glass.<br><br><b>Activate</b>{} "
    '<span class="action" title="Reaction">[reaction]</span> '
    "(concentrate); <b>Frequency</b> once per day; <b>Effect</b> The spear injects venom"
)
_SAVE = "<b>Saving Throw</b> DC 28 Fortitude; "
_STAGES = "<b>Maximum Duration</b> 6 rounds; <b>Stage 1</b> 1d6 poison damage (1 round)"


def _affliction(parse_page, body):
    return parse_page(_SPEAR + body)["stat_block"]["affliction"]


def test_an_affliction_takes_its_printed_name_and_traits(parse_page):
    page = _SPEAR + _SPEAR_ACTIVATE.format("") + f".<br><br><b>Asp Venom</b> ({_POISON}, virulent) "
    stat_block = parse_page(page + _SAVE + _STAGES)["stat_block"]
    affliction = stat_block["affliction"]
    assert affliction["name"] == "Asp Venom"
    assert [t["name"].lower() for t in affliction["traits"]] == ["poison", "virulent"]
    assert affliction["saving_throw"]["dc"] == 28
    assert [s["name"] for s in affliction["stages"]] == ["Stage 1"]
    assert "text" not in affliction and "links" not in affliction
    [ability] = stat_block["statistics"]["abilities"]
    assert ability["effect"] == "The spear injects venom."
    assert "Asp Venom" not in stat_block["text"]


def test_a_sentence_after_the_traits_is_the_afflictions_text(parse_page):
    krakens = '<a href="Monsters.aspx?ID=2">Krakens</a> are immune. '
    heading = f"<hr>Ink.<br><br><b>Ink</b> ({_POISON}) {krakens}"
    affliction = _affliction(parse_page, heading + _SAVE + _STAGES)
    assert affliction["text"] == "Krakens are immune."
    assert [link["name"] for link in affliction["links"]] == ["Krakens"]


def test_an_unnamed_affliction_takes_its_activations_name(parse_page):
    activate = _SPEAR_ACTIVATE.format(" <b>—Asp Bite</b>")
    affliction = _affliction(parse_page, activate + "; " + _SAVE + _STAGES)
    assert affliction["name"] == "Asp Bite"
    assert "traits" not in affliction


def test_an_affliction_without_any_name_takes_the_items(parse_page):
    affliction = _affliction(parse_page, _SPEAR_ACTIVATE.format("") + ".<br><br>" + _SAVE + _STAGES)
    assert affliction["name"] == "Venom Spear"


def test_a_variants_affliction_is_the_variants(parse_page):
    variant = _heading("h2", "", "Venom Spear (Greater)", "Item 14") + "<b>Price</b> 9 gp<br>"
    heading = f"Stronger.<br><br><b>Asp Venom</b> ({_POISON}) "
    stat_block = parse_page(
        _SPEAR + "<hr>A spear of coral and black glass." + variant + heading + _SAVE + _STAGES
    )["stat_block"]
    assert "affliction" not in stat_block
    assert stat_block["variants"][0]["affliction"]["name"] == "Asp Venom"


def test_a_variants_unlinked_source_fails(parse_page):
    variant = _heading("h2", "", "Venom Spear (Greater)", "Item 14").removesuffix(_SOURCE)
    page = _SPEAR + "<hr>A spear of coral and black glass." + variant
    with pytest.raises(AssertionError, match="a Source without a link"):
        parse_page(page + "<b>Source </b> <i>Dark Archive</i> pg. 9<br>Stronger.")


def test_a_variant_may_have_no_source(parse_page):
    variant = _heading("h2", "", "Venom Spear (Greater)", "Item 14").removesuffix(_SOURCE)
    page = _SPEAR + "<hr>A spear of coral and black glass." + variant + "<b>Price</b> 9 gp"
    assert parse_page(page)["name"] == "Venom Spear"


def test_an_affliction_under_a_variants_activate_is_not_lost(parse_page):
    variant = _heading("h2", "", "Venom Spear (Greater)", "Item 14") + "<b>Price</b> 9 gp"
    heading = f".<br><br><b>Asp Venom</b> ({_POISON}); "
    page = _SPEAR + "<hr>A spear of coral and black glass." + variant
    page += _SPEAR_ACTIVATE.format("") + heading + _SAVE + _STAGES
    greater = parse_page(page)["stat_block"]["variants"][0]
    assert greater["affliction"]["name"] == "Asp Venom"
    assert "text" not in greater["affliction"]
    (activation,) = greater["statistics"]["abilities"]
    assert activation["effect"] == "The spear injects venom."


_TABLE = "<table><tr><td>d6</td><td>Effect</td></tr><tr><td>1</td><td>As bigger</td></tr></table>"


def _variant(name, level, body):
    return _heading("h2", "", name, level) + "<b>Price</b> 9 gp<br>" + body


def test_a_variants_untitled_h2_keeps_its_table_and_the_text_after_it(parse_page):
    # Magic Mushrooms (Equipment 5275): AoN puts an empty h2 before the wild variant's table.
    wild = _variant(
        "Venom Spear (Wild)", "Item 14", "Roll on the table.<h2></h2>" + _TABLE + "Reroll 6s."
    )
    (variant,) = parse_page(_SPEAR + "<hr>A spear." + wild)["stat_block"]["variants"]
    assert variant["text"].startswith("Roll on the table.")
    assert "| 1 | As bigger |" in variant["text"]
    assert variant["text"].endswith("Reroll 6s.")


def test_the_variant_after_an_untitled_h2_starts_at_its_own_heading(parse_page):
    wild = _variant("Venom Spear (Wild)", "Item 14", "Roll.<h2></h2>" + _TABLE)
    greater = _variant("Venom Spear (Greater)", "Item 16", "Stronger.")
    first, second = parse_page(_SPEAR + "<hr>A spear." + wild + greater)["stat_block"]["variants"]
    assert (first["name"], second["name"], second["level"]) == (
        "Venom Spear (Wild)",
        "Venom Spear (Greater)",
        16,
    )
    assert "Stronger" not in first["text"] and second["text"] == "Stronger."


def test_tables_on_the_item_and_a_later_variant_are_both_kept(parse_page):
    first = _variant("Venom Spear (Greater)", "Item 14", "Stronger.")
    wild = _variant("Venom Spear (Wild)", "Item 16", "Roll.<h2></h2>" + _TABLE)
    stat_block = parse_page(_SPEAR + "<hr>A spear." + _TABLE + first + wild)["stat_block"]
    assert "| 1 | As bigger |" in stat_block["text"]
    assert "| 1 | As bigger |" in stat_block["variants"][1]["text"]


def test_a_table_right_after_a_variants_stat_is_text_not_the_stats_value(parse_page):
    wild = _heading("h2", "", "Venom Spear (Wild)", "Item 14") + "<b>Bulk</b> 1<h2></h2>" + _TABLE
    (variant,) = parse_page(_SPEAR + "<hr>A spear." + wild)["stat_block"]["variants"]
    assert variant["bulk"]["text"] == "1"
    assert "| 1 | As bigger |" in variant["text"]


def test_a_labelled_heading_after_a_variants_stat_is_not_the_stats_value(parse_page):
    wild = _heading("h2", "", "Venom Spear (Wild)", "Item 14") + "<b>Bulk</b> 1<h2>Effects</h2>"
    (variant,) = parse_page(_SPEAR + "<hr>A spear." + wild + _TABLE)["stat_block"]["variants"]
    assert variant["bulk"]["text"] == "1"


def test_a_table_right_after_a_variants_stat_is_in_its_text(parse_page):
    wild = _heading("h2", "", "Venom Spear (Wild)", "Item 14") + "<b>Bulk</b> 1" + _TABLE
    (variant,) = parse_page(_SPEAR + "<hr>A spear." + wild)["stat_block"]["variants"]
    assert (variant["bulk"]["text"], variant["text"].count("| d6 | Effect |")) == ("1", 1)


_RAM = '<h2 class="title">Ram</h2>It rams.'


def _weapon_stats(bs, stats, recognized, _):
    equipment._extract_weapon_stats(bs, stats, {"recognized_stats": recognized})


@pytest.mark.parametrize(
    "extract,rest",
    [
        (equipment._extract_vehicle_stats, _RAM),
        (equipment._extract_siege_weapon_stats, _RAM),
        # a weapon's heading among its stats stops the parse, so a table shows the stop
        (_weapon_stats, _TABLE),
    ],
    ids=["vehicle", "siege weapon", "weapon"],
)
def test_a_stats_removal_stops_where_its_value_does(extract, rest):
    bs = BeautifulSoup("<b>Bulk</b> 1" + rest, "html.parser")
    stats = {}
    extract(bs, stats, {"Bulk": "bulk"}, "vehicle")
    assert (stats, str(bs)) == ({"bulk": "1"}, str(BeautifulSoup(rest, "html.parser")))


@pytest.mark.parametrize(
    "body",
    [
        "<b>Bulk</b> 1" + _MODES + "<hr>A musket.",
        "<b>Bulk</b> 1<br><hr>A musket." + _MODES.replace("1d8 S<br>", "1d8 S"),
    ],
    ids=["shared stat", "mode stat"],
)
def test_a_stat_right_before_a_mode_keeps_that_mode(parse_page, body):
    page = _heading("h1", "", "Hollow Musket", "Item 13") + body
    sb = parse_page(page, "weapon")["stat_block"]
    assert [m["weapon_type"] for m in sb["offense"]["weapon_modes"]] == ["Melee", "Ranged"]


def test_a_heading_right_after_one_of_the_items_stats_fails(parse_page):
    with pytest.raises(AssertionError, match="a heading right after the Bulk stat"):
        parse_page(_SPEAR + _RAM + "<hr>A spear.")


@pytest.mark.parametrize(
    "page",
    [
        _SPEAR + _RAM,
        _SPEAR + "<br>\n" + _RAM + "<hr>A spear.",
        _SPEAR + "<br><br>" + _RAM + "<hr>A spear.",
        _SPEAR.replace("<b>Bulk</b> 1", '<b>Bulk</b> 1 (<a href="Rules.aspx?ID=1">L</a> each)')
        + _RAM
        + "<hr>A spear.",
    ],
    ids=["no hr", "after a br", "after two brs", "after a value of several nodes"],
)
def test_a_heading_after_one_of_the_items_stats_fails_with_no_hr_or_after_a_br(parse_page, page):
    with pytest.raises(AssertionError, match="a heading right after the Bulk stat"):
        parse_page(page)


def test_a_heading_after_a_variants_stat_is_left_alone_with_an_hr_too():
    bs = BeautifulSoup("<b>Bulk</b> 1" + _RAM + "<hr>After.", "html.parser")
    stats = {}
    equipment._extract_stats_to_dict(bs, stats, {"Bulk": "bulk"}, "equipment", None, variant=True)
    assert "It rams." in str(bs)


def test_a_heading_right_after_a_group_with_no_value_fails():
    # an empty Group has no value nodes, so the check starts from its label
    bs = BeautifulSoup("<b>Group</b>" + _RAM + "<hr>A spear.", "html.parser")
    with pytest.raises(AssertionError, match="a heading right after the Group stat"):
        equipment._extract_weapon_stats(bs, {}, equipment.EQUIPMENT_TYPES["weapon"])


def test_a_heading_right_after_a_weapons_stat_fails():
    bs = BeautifulSoup("<b>Bulk</b> 1" + _RAM + "<hr>A spear.", "html.parser")
    with pytest.raises(AssertionError, match="a heading right after the Bulk stat"):
        _weapon_stats(bs, {}, {"Bulk": "bulk"}, "weapon")


def test_a_heading_before_the_items_stats_is_not_one_after_them(parse_page):
    # AoN's spoiler banner is an h2 between the title and the stats (Battle Lute, Weapons 153)
    banner = '<h2 class="title">This Weapon may contain spoilers</h2>'
    page = _heading("h1", "", "Venom Spear", "Item 11") + banner + "<b>Bulk</b> 1<hr>A spear."
    assert parse_page(page)["stat_block"]["bulk"]["text"] == "1"


def test_a_table_among_the_items_stats_fails(parse_page):
    with pytest.raises(AssertionError, match="a table was dropped or flattened"):
        parse_page(_SPEAR + _TABLE + "<hr>A spear.")


def test_a_table_flattened_into_a_variants_affliction_fails(parse_page):
    variant = _heading("h2", "", "Venom Spear (Greater)", "Item 14") + "<b>Price</b> 9 gp<br>"
    heading = f"Stronger.<br><br><b>Asp Venom</b> ({_POISON}) "
    with pytest.raises(AssertionError, match="a table was dropped or flattened"):
        parse_page(
            _SPEAR + "<hr>A spear." + variant + heading + _SAVE + _STAGES + "<h2></h2>" + _TABLE
        )


def test_a_table_under_neither_the_item_nor_a_variant_fails(parse_page):
    wild = _variant("Venom Spear (Wild)", "Item 14", "Roll.")
    stray = '<h2 class="title">Notes</h2>' + _TABLE
    with pytest.raises(AssertionError, match="a table was dropped or flattened"):
        parse_page(_SPEAR + "<hr>A spear." + wild + stray)


def _drop_first_table(obj):
    """Remove the first HTML table in a record's strings; True once one is gone."""
    items = (
        obj.items() if isinstance(obj, dict) else enumerate(obj) if isinstance(obj, list) else ()
    )
    for key, value in items:
        if isinstance(value, str) and "<table" in value:
            start = value.index("<table")
            obj[key] = value[:start] + value[value.index("</table>", start) + len("</table>") :]
            return True
        if _drop_first_table(value):
            return True
    return False


_TWO_TABLES = _TABLE.replace("d6", "d8") + "<br>" + _TABLE


@pytest.mark.parametrize("kind", ["equipment", "vehicle"])
def test_a_section_pass_that_drops_one_table_fails_naming_it(parse_page, monkeypatch, kind):
    page = {
        "equipment": _SPEAR + "<hr>A spear." + _TWO_TABLES,
        "vehicle": _CART + "An oak cart." + _TWO_TABLES + "<hr>" + _CART_STATS + _CART_ABILITY,
    }[kind]
    section_pass = equipment.section_pass

    def mutant(struct, config, **kwargs):
        section_pass(struct, config, **kwargs)
        assert _drop_first_table(struct)

    monkeypatch.setattr(equipment, "section_pass", mutant)
    with pytest.raises(
        AssertionError, match=r"2 tables before.*1 after.*first lost: 'd8 \| Effect'"
    ):
        parse_page(page, kind)


def test_a_section_pass_that_adds_a_table_fails(parse_page, monkeypatch):
    section_pass = equipment.section_pass

    def mutant(struct, config, **kwargs):
        section_pass(struct, config, **kwargs)
        struct["copy"] = _TABLE

    monkeypatch.setattr(equipment, "section_pass", mutant)
    with pytest.raises(
        AssertionError, match="Venom Spear: 1 tables before.*2 after.*one was added or duplicated"
    ):
        parse_page(_SPEAR + "<hr>A spear." + _TABLE)


def test_the_lost_table_is_found_when_two_tables_are_the_same():
    other = _TABLE.replace("d6", "d8")
    lost = equipment._first_lost_table([_TABLE, _TABLE, other], [_TABLE, other])
    assert lost == repr("d6 | Effect")


def test_tables_counts_each_table_once_closed_or_not():
    record = {"a": [_TABLE + "<table><tr><td>x</td></tr><table><tr>y"], "b": {"c": "<table><tr>"}}
    assert len(equipment._tables(record)) == 4


def test_a_curse_with_only_a_save_and_an_effect_is_an_affliction(parse_page):
    body = "<hr>A book.<br><br><b>Doom</b> (curse, occult) <b>Saving Throw</b> DC 27 Will; "
    affliction = _affliction(parse_page, body + "<b>Effect</b> You are stupefied 2.")
    assert (affliction["name"], affliction["effect"]) == ("Doom", "You are stupefied 2.")
    assert "stages" not in affliction


@pytest.mark.parametrize(
    "heading", ["", "<b>Gaze</b> (visual) ", "<b>Gaze</b> (poisonous) ", "<b>Gaze</b> of poison "]
)
def test_any_other_save_with_an_effect_is_not(parse_page, heading):
    body = f"<hr>A book.<br><br>{heading}<b>Saving Throw</b> DC 27 Will; <b>Effect</b> You blink."
    assert "affliction" not in parse_page(_SPEAR + body)["stat_block"]


_SIDEBAR = (
    '<div class="sidebar"><div><h2>{}</h2>From <a href="Rules.aspx?ID=3">crystal</a>.'
    "<br><br>{}</div></div>"
)


def test_a_sidebar_that_prints_an_affliction_is_the_items(parse_page):
    sidebar = _SIDEBAR.format("Asp Sickness", "<b>Onset</b> 1 day; " + _STAGES)
    stat_block = parse_page(_SPEAR + "<hr>A spear of coral and black glass." + sidebar)[
        "stat_block"
    ]
    affliction = stat_block["affliction"]
    assert (affliction["name"], affliction["onset"]) == ("Asp Sickness", "1 day")
    assert affliction["text"] == "From crystal."
    assert affliction["links"][0]["aonid"] == 3
    assert stat_block["text"] == "A spear of coral and black glass."


def test_any_other_sidebar_is_a_section(parse_page):
    entries = (
        '<b>Asps</b>: They <a href="Conditions.aspx?ID=4">blind</a>.<br><br>'
        "<b>Adders:</b> They bite: <ul><li>Fast</li></ul>"
    )
    sidebar = _SIDEBAR.format("Snake Rules", entries)
    sidebar = sidebar.replace("<div><h2>", "Read this. <div><h2>")
    page = _SPEAR + sidebar + "<hr>A spear of glass.<h2>Lore</h2>It is old."
    stat_block = parse_page(page)["stat_block"]
    assert "affliction" not in stat_block
    assert stat_block["text"] == "A spear of glass."
    lore, rules = stat_block["sections"]
    assert (lore["name"], rules["name"], rules["subtype"]) == ("Lore", "Snake Rules", "sidebar")
    assert (rules["text"], rules["links"][0]["aonid"]) == ("Read this. From crystal.", 3)
    asps, adders = rules["sections"]
    assert (asps["name"], asps["text"], asps["links"][0]["aonid"]) == ("Asps", "They blind.", 4)
    assert (adders["name"], adders["text"]) == ("Adders", "They bite: \n* Fast")


def test_two_sidebars_on_an_item_with_no_other_section(parse_page):
    sidebars = _SIDEBAR.format("One", "") + _SIDEBAR.format("Two", "")
    stat_block = parse_page(_SPEAR + sidebars + "<hr>A spear of glass.")["stat_block"]
    assert [section["name"] for section in stat_block["sections"]] == ["One", "Two"]


def test_abilities_with_the_same_link_each_keep_it(parse_page):
    activate = (
        '<b>Activate</b> Interact; <b>Effect</b> Roll <a href="Skills.aspx?ID=11">Occultism</a>.'
    )
    page = _SPEAR + f"<hr>A spear of glass.<br><br>{activate}<br><br>{activate}"
    abilities = parse_page(page)["stat_block"]["statistics"]["abilities"]
    assert [[link["aonid"] for link in a["links"]] for a in abilities] == [[11], [11]]


@pytest.mark.parametrize(
    "after",
    ["", "<b>Craft Requirements</b> a fang", "<hr>"],
)
def test_a_destruction_runs_to_the_next_label(parse_page, after):
    page = (
        _SPEAR
        + _SPEAR_ACTIVATE.format("")
        + ".<br><br><b>Destruction</b> Feed it to an asp; it melts.<br><br>"
        + f'Or <a href="Planes.aspx?ID=15">bury</a> it.<br><br>{after}'
    )
    stat_block = parse_page(page)["stat_block"]
    assert stat_block["destruction"] == "Feed it to an asp; it melts. Or bury it."
    assert 15 in [link["aonid"] for link in stat_block["links"]]
    (activation,) = stat_block["statistics"]["abilities"]
    assert activation["effect"] == "The spear injects venom."
    assert stat_block.get("craft_requirements") == ("a fang" if "Craft" in after else None)


@pytest.mark.parametrize("tag", ["h2", "h3"])
def test_a_destruction_ends_at_a_heading(parse_page, tag):
    page = _SPEAR + f"<hr><b>Destruction</b> Feed it.<br><br><{tag}>Lore</{tag}>It is old."
    stat_block = parse_page(page)["stat_block"]
    assert stat_block["destruction"] == "Feed it."
    assert [(s["name"], s["text"]) for s in stat_block["sections"]] == [("Lore", "It is old.")]


def test_a_destruction_has_no_footnote_marker_and_keeps_its_spaces(parse_page):
    page = _SPEAR + "<hr><b>Destruction</b> Feed<sup>1</sup> <i>it</i> <i>all</i>."
    assert parse_page(page)["stat_block"]["destruction"] == "Feed *it* *all*."


def test_a_destructions_nested_break_is_a_space(parse_page):
    page = _SPEAR + "<hr><b>Destruction</b> <i>Feed<br>it</i>."
    assert parse_page(page)["stat_block"]["destruction"] == "*Feed it*."


def test_a_raised_word_in_a_value_fails(parse_page):
    page = _SPEAR + "<hr><b>Destruction</b> Cast a 10<sup>th</sup>-rank spell."
    with pytest.raises(AssertionError, match="Not a footnote marker: <sup>th</sup>"):
        parse_page(page)


@pytest.mark.parametrize("html,value", [(False, "9 gp"), (True, "<i>9</i> gp")])
def test_a_stats_value_is_text_or_html(html, value):
    soup = BeautifulSoup("<b>Price</b> <i>9</i>\ngp<sup> 2 </sup>;\n<br>Text", "html.parser")
    assert equipment._extract_stat_value(soup.b, preserve_html=html) == value


def test_text_after_a_stats_semicolon_fails():
    soup = BeautifulSoup("<b>Price</b> 9 gp; or a favor;; or two", "html.parser")
    with pytest.raises(ValueError, match="text: 'or a favor; or two' \\(after '9 gp'\\)"):
        equipment._extract_stat_value(soup.b)


def test_an_empty_destruction_fails(parse_page):
    with pytest.raises(ValueError, match="Empty value"):
        parse_page(_SPEAR + "<hr><b>Destruction</b><br><br>A spear of glass.")


def test_any_other_label_ends_at_a_break(parse_page):
    stat_block = parse_page(_SPEAR + "<hr><b>Special</b> It hisses.<br><br>A spear of glass.")[
        "stat_block"
    ]
    assert (stat_block["special"], stat_block["text"]) == ("It hisses.", "A spear of glass.")


def test_an_item_with_two_afflictions_fails(parse_page):
    page = _SPEAR + "<hr>A spear of coral and black glass.<br><br>" + _SAVE + _STAGES
    with pytest.raises(AssertionError, match="two afflictions"):
        parse_page(page + _SIDEBAR.format("Asp Sickness", _STAGES))


def test_an_affliction_missing_from_the_record_fails(parse_page, monkeypatch):
    monkeypatch.setattr(equipment, "_has_affliction_pattern", lambda soup: False)
    with pytest.raises(AssertionError, match=r"prints 1 affliction\(s\), the record has 0"):
        parse_page(_SPEAR + "<hr>A spear of coral and black glass.<br><br>" + _SAVE + _STAGES)


def test_an_activation_after_an_affliction_is_not_a_stages(parse_page):
    page = (
        _SPEAR
        + "<hr>A spear of coral and black glass.<br><br>"
        + _SAVE
        + _STAGES
        + "<br><br><b>Activate</b> Interact"
    )
    with pytest.raises(AssertionError, match="Activate in a stage"):
        parse_page(page)


def test_text_and_stage_links_are_both_kept(parse_page):
    link = '<a href="Conditions.aspx?ID={}">{}</a>'
    heading = f"<hr>Ink.<br><br><b>Ink</b> ({_POISON}) Not {link.format(1, 'blinded')} foes. "
    stage = f"<b>Stage 1</b> {link.format(2, 'slowed 1')} (1 round)"
    affliction = _affliction(parse_page, heading + _SAVE + stage)
    assert [link["name"] for link in affliction["links"]] == ["blinded", "slowed 1"]


@pytest.mark.parametrize("trait", ["curse", "disease", "poison"])
def test_a_heading_with_an_affliction_trait_starts_one(trait):
    body = f"<b>Doom</b> ({trait}, occult) <b>Saving Throw</b> DC 27 Will; <b>Effect</b> Doom."
    assert len(equipment._affliction_starts(BeautifulSoup(body, "html.parser"))) == 1


@pytest.mark.parametrize(
    "body,starts",
    [
        (_SAVE + _STAGES, ["Saving Throw"]),
        (f"<b>Asp Venom</b> (poison) {_SAVE}{_STAGES}", ["Saving Throw"]),
        ("<b>Stages 1–5</b> 1d6 poison damage", ["Stages 1–5"]),
        (_SAVE + _STAGES + _STAGES, ["Saving Throw", "Stage 1"]),
        (_STAGES + _STAGES, ["Stage 1", "Stage 1"]),
        ("<b>Stage 10</b> dead", []),
    ],
)
def test_each_printed_affliction_is_counted_once(body, starts):
    bolds = equipment._affliction_starts(BeautifulSoup(body, "html.parser"))
    assert [b.get_text() for b in bolds] == starts


@pytest.mark.parametrize(
    "bolds,name",
    [
        ("<b>Activate</b> <b>—Asp Bite</b> <b>Frequency</b> once; ", "Asp Bite"),
        ("<b>Activate</b> <b>–Asp Bite</b> ", "Asp Bite"),
        ("<b>—Asp Bite</b> <b>Activate</b> Interact ", None),
        ("", None),
    ],
)
def test_only_the_activation_right_above_names_an_affliction(bolds, name):
    soup = BeautifulSoup(bolds + _SAVE, "html.parser")
    assert equipment._activation_name(soup.find_all("b")[-1]) == name


def test_a_trait_link_after_an_affliction_headings_traits_is_kept(parse_page):
    mental = '<a href="Traits.aspx?ID=647">mental</a>'
    heading = f"<hr>A spear.<br><b>Asp Venom</b> ({_POISON}) It ignores {mental} resistance. "
    affliction = _affliction(parse_page, heading + _SAVE + _STAGES)
    assert [t["name"].lower() for t in affliction["traits"]] == ["poison"]
    assert affliction["text"] == "It ignores mental resistance."
    assert [link["name"] for link in affliction["links"]] == ["mental"]


def test_an_affliction_heading_without_a_closing_bracket_fails(parse_page):
    with pytest.raises(AssertionError, match="Asp Venom: no closing bracket"):
        _affliction(parse_page, f"<hr>A spear.<br><b>Asp Venom</b> ({_POISON} " + _SAVE + _STAGES)


@pytest.mark.parametrize("label", ["Activate", "Frequency"])
def test_an_activations_own_label_is_no_heading(label):
    soup = BeautifulSoup(f"<b>{label}</b> (poison) " + _SAVE, "html.parser")
    assert equipment._affliction_heading(soup.find_all("b")[-1]) == []


def test_two_texts_in_an_affliction_fail(parse_page):
    body = f"<hr>Ink.<br><br><b>Ink</b> ({_POISON}) Dark. {_SAVE}{_STAGES}; <b>Purging</b> Wash."
    with pytest.raises(AssertionError, match="Ink: two texts"):
        parse_page(_SPEAR + body)


def test_a_line_break_in_a_label_hides_no_affliction():
    body = "<b>Saving\nThrow</b> DC 28 Fortitude; <b>Maximum\nDuration</b> 1 hour"
    assert equipment._has_affliction_pattern(BeautifulSoup(body, "html.parser"))


@pytest.mark.parametrize(
    "heading, found",
    [
        ("(curse, magical)", 1),
        ("(Curse, Magical)", 1),
        ("(mental) It feels like a curse.", 0),
    ],
)
def test_a_save_without_stages_is_an_affliction_by_its_traits(heading, found):
    body = f"<b>Doom</b> {heading} <b>Saving\nThrow</b> DC 28 Will; <b>Effect</b> You fall."
    assert len(equipment._affliction_starts(BeautifulSoup(body, "html.parser"))) == found


def test_a_record_with_an_affliction_the_page_does_not_print_fails(parse_page):
    body = "<hr>A long vial of ink.<br><br><b>Saving Throw</b> DC 9 Will; <b>Stage 2</b> dazed"
    with pytest.raises(AssertionError, match=r"prints 0 affliction\(s\), the record has 1"):
        _affliction(parse_page, body)


_ONE_ACTION = '<span class="action" title="Single Action">[one-action]</span> '


def _abilities(parse_page, body, name="Wayfinder"):
    page = _heading("h1", "", name, "Item 1") + "<b>Bulk</b> 1<hr>A brass compass.<br><br>" + body
    return parse_page(page)["stat_block"]["statistics"]["abilities"]


@pytest.mark.parametrize(
    "label,key,value",
    [
        ("Cost", "cost", "Go"),
        ("Requirement", "requirement", "Go"),
        ("Requirements", "requirement", "Go"),
        ("Prerequisites", "prerequisite", "Go"),
        ("Research", "prerequisite", "Research: Go"),
    ],
)
def test_each_printed_label_has_a_field(parse_page, label, key, value):
    body = f"<b>Activate</b> Interact; <b>{label}</b> Go; <b>Effect</b> It glows."
    [ability] = _abilities(parse_page, body)
    assert (ability[key], ability["effect"]) == (value, "It glows.")


@pytest.mark.parametrize("printed,cost", [("1", "1 charge"), ("2", "2 charges")])
def test_only_one_charge_is_singular(parse_page, printed, cost):
    body = f"<b>Activate</b> Interact; <b>Charges</b> {printed}; <b>Effect</b> It glows."
    assert _abilities(parse_page, body)[0]["cost"] == cost


def test_charges_that_are_not_a_number_fail(parse_page):
    body = "<b>Activate</b> Interact; <b>Charges</b> 3 per day; <b>Effect</b> It glows."
    with pytest.raises(AssertionError, match="Charges isn't a number: '3 per day'"):
        _abilities(parse_page, body)


def test_two_values_for_one_field_fail(parse_page):
    body = "<b>Activate</b> Interact; <b>Cost</b> 1 gp; <b>Charges</b> 2; <b>Effect</b> Go."
    with pytest.raises(AssertionError, match="Two values for cost"):
        _abilities(parse_page, body)


@pytest.mark.parametrize(
    "bold", ["air", "1—Red", "H13", "Mythic Enhancement:", "Arrive", "Depart", "Melee", "Ranged"]
)
def test_a_bold_that_is_part_of_an_effect_stays_in_it(parse_page, bold):
    body = f"<b>Activate</b> Interact; <b>Effect</b> Pick one: <b>{bold}</b> a gust."
    [ability] = _abilities(parse_page, body)
    assert ability["effect"].replace("*", "") == f"Pick one: {bold} a gust."


@pytest.mark.parametrize("strike", ["Melee", "Ranged"])
def test_a_strikes_damage_stays_in_the_effect(parse_page, strike):
    strike = f"<b>{strike} </b> spear +20, <b>Damage</b> 6d6 piercing"
    body = f"<b>Activate</b> Interact; <b>Effect</b> It fights. {strike}"
    [ability] = _abilities(parse_page, body)
    assert ability["effect"].endswith("Damage** 6d6 piercing")


@pytest.mark.parametrize(
    "effect",
    [
        "Go. <b>Saves</b> No.",
        "Go. <b>Damage</b> 1d6.",
        "Go. <b>trigger</b> No.",
        "Go. <b>critical success</b> Yes.",
        "Go. <b>Melee</b> spear, <b>Saves</b> No.",
        "Go. <b>1 Red</b> No.",
        "Go. <b>H13a</b> No.",
        "Go. <b>Melees</b> No.",
        "Go. <i><strong>Spear</strong></i> <b>Damage</b> 1d6.",
        "Go. <b>air</b> a gust, <b>Damage</b> 1d6.",
        "Go. <b>Melee</b> spear, <b>Damage</b> 1d6, <b>Damage</b> 1d6.",
    ],
)
def test_an_unknown_label_in_an_ability_fails(parse_page, effect):
    with pytest.raises(AssertionError, match="unknown label"):
        _abilities(parse_page, f"<b>Activate</b> Interact; <b>Effect</b> {effect}")


@pytest.mark.parametrize("field", ["Effect", "Frequency"])
def test_text_an_activation_leaves_over_fails(parse_page, field):
    body = f"<b>Activate</b> Interact<br>Lost words. <b>{field}</b> Once per day."
    with pytest.raises(AssertionError, match="unread text 'Lost words.'"):
        _abilities(parse_page, body)


def test_a_named_abilitys_plain_text_is_its_effect(parse_page):
    link = '<a href="Conditions.aspx?ID=1">blinded</a>'
    fire = '<a href="Traits.aspx?ID=72">fire</a>'
    body = f"<b>Flash</b> {_ONE_ACTION}({_POISON}, light) A foe is {link} by {fire}."
    [ability] = _abilities(parse_page, body)
    assert ability["effect"] == "A foe is blinded by fire."
    assert [t["name"].lower() for t in ability["traits"]] == ["poison", "light"]
    assert {link["name"] for link in ability["links"]} == {"blinded", "fire"}


def test_a_named_abilitys_linked_traits_are_counted():
    fire = '<a href="Traits.aspx?ID=72" game-obj="Traits">fire</a>'
    page = BeautifulSoup(f"<b>Flash</b> {_ONE_ACTION}({fire}) A foe is blind.", "html.parser")
    assert equipment._extract_abilities_from_description(page, {}) == 1


def test_the_linked_traits_of_every_ability_are_counted():
    fire = '<a href="Traits.aspx?ID=72" game-obj="Traits">fire</a>'
    body = f"<b>Activate</b> Interact ({fire}); <b>Effect</b> Go.<br>"
    named = f"<b>Flash</b> {_ONE_ACTION}({fire}) A foe is blind.<br><b>Flare</b> {_ONE_ACTION}Go."
    page = BeautifulSoup(body + named, "html.parser")
    assert equipment._extract_abilities_from_description(page, {}) == 2


def test_the_links_of_a_field_and_of_the_text_are_both_kept(parse_page):
    link = '<a href="Conditions.aspx?ID={}">{}</a>'
    text = (
        f"You are {link.format(1, 'blinded')}. <b>Trigger</b> You are {link.format(2, 'dazzled')}"
    )
    [ability] = _abilities(parse_page, f"<b>Flash</b> {_ONE_ACTION}{text}")
    assert {link["name"] for link in ability["links"]} == {"blinded", "dazzled"}


def test_text_after_the_source_of_an_h3_ability_is_not_lost(parse_page):
    page = _heading("h1", "", "Wayfinder", "Item 1") + "<b>Bulk</b> 1<hr>A brass compass."
    with pytest.raises(AssertionError, match="unread text 'Lost words.'"):
        parse_page(page + _ABILITY_H3 + "<br>" + _SOURCE + "Lost words.<hr>You vanish.")


def test_a_label_of_two_words_is_one_key(parse_page):
    body = "<b>Activate</b> Interact; <b>Effect</b> Go. <b>Critical Success</b> You win."
    assert _abilities(parse_page, body)[0]["critical_success"] == "You win."


def test_a_named_abilitys_text_is_one_line_and_starts_with_a_word(parse_page):
    body = f"<b>Flash</b> {_ONE_ACTION}({_POISON}); A foe  is blind."
    [ability] = _abilities(parse_page, body)
    assert ability["effect"] == "A foe is blind."
    assert "links" not in ability


def test_a_bracket_inside_the_text_is_not_a_trait_list(parse_page):
    [ability] = _abilities(parse_page, f"<b>Flash</b> {_ONE_ACTION}A foe (or ally) is blind.")
    assert ability["effect"] == "A foe (or ally) is blind."
    assert "traits" not in ability


def test_a_named_abilitys_traits_end_at_the_first_bracket(parse_page):
    body = f"<b>Flash</b> {_ONE_ACTION}({_POISON}) A foe (or ally) is blind."
    [ability] = _abilities(parse_page, body)
    assert ability["effect"] == "A foe (or ally) is blind."
    assert ability["ability_type"] == "offensive"


@pytest.mark.parametrize(
    "sentence,takes",
    [
        (";this activation takes a day", "This activation takes a day"),
        ("; the activation takes a <a>long</a> day; ", "The activation takes a <a>long</a> day"),
        ("; this activation takes a\nday", "This activation takes a day"),
        ("; this gem is red", None),
    ],
)
def test_only_a_sentence_about_the_time_is_split_off(sentence, takes):
    start, effect = "<b>Activate</b> Interact", "<b>Effect</b> Go."
    line, found = equipment._split_activation_takes(f"{start}{sentence}{effect}")
    assert (found or None) == (takes and f"{takes}.")
    assert line == start + ("; " if takes else sentence) + effect


@pytest.mark.parametrize("strike", ["", "<b>Melee</b> spear, <b>Damage</b> 1d6. "])
def test_a_sentence_about_the_time_in_the_effect_stays_there(parse_page, strike):
    text = "It glows; this activation takes a day. It fades."
    [ability] = _abilities(parse_page, f"<b>Activate</b> Interact; <b>Effect </b> {strike}{text}")
    assert ability["effect"].endswith(text)
    assert ability["effect"].count("takes a day") == 1


def test_a_sentence_about_the_time_behind_a_later_field_goes_to_the_effect(parse_page):
    fields = "<b>Effect</b> Go. <b>Frequency</b> once per day; this activation takes a day"
    [ability] = _abilities(parse_page, f"<b>Activate</b> Interact; {fields}")
    assert ability["frequency"] == "once per day"
    assert ability["effect"] == "Go. This activation takes a day."


def test_a_plain_ability_has_no_empty_fields():
    assert equipment._read_ability("<b>Flash</b> (light,) It glows.", "Flash") == (
        {
            "type": "stat_block_section",
            "subtype": "ability",
            "name": "Flash",
            "ability_type": "offensive",
            "traits": universal.build_objects("stat_block_section", "trait", ["light"]),
            "effect": "It glows.",
        },
        0,
    )


def test_a_named_abilitys_name_and_traits_are_trimmed(parse_page):
    [ability] = _abilities(parse_page, f"<b>Flash </b> {_ONE_ACTION}(light, ) It glows.")
    assert ability["name"] == "Flash"
    assert [trait["name"] for trait in ability["traits"]] == ["light"]


def test_an_ability_without_an_effect_keeps_its_other_fields(parse_page):
    [ability] = _abilities(parse_page, "<b>Activate</b> Interact; <b>Frequency</b> once per day")
    assert ability["frequency"] == "once per day"
    assert "effect" not in ability


@pytest.mark.parametrize("effect", ["; <b>Effect</b> It glows.", ""])
def test_a_label_before_the_effect_is_not_part_of_it(parse_page, effect):
    body = f"<b>Activate</b> Interact; <b>a<i>i</i>r </b> a gust{effect}"
    with pytest.raises(AssertionError, match=r"unknown label \['air'\]"):
        _abilities(parse_page, body)


def test_spaces_inside_a_bold_label_do_not_matter(parse_page):
    body = "<b>Activate</b> Interact<br><b>Cost </b> A gem; <b>Effect </b> Go. <b>Arrive </b> Now."
    [ability] = _abilities(parse_page, body)
    assert ability["cost"] == "A gem"
    assert ability["effect"].replace("*", "").split() == ["Go.", "Arrive", "Now."]


def test_what_follows_an_activation_without_fields_describes_the_item(parse_page):
    [ability] = _abilities(parse_page, "<b>Activate </b> Interact<br>The compass points north.")
    assert "effect" not in ability and "links" not in ability


def test_a_sentence_about_an_activation_stays_in_its_effect(parse_page):
    body = "<b>Activate</b> Interact; <b>Effect</b> Go. The activation takes a day off."
    [ability] = _abilities(parse_page, body)
    assert ability["effect"] == "Go. The activation takes a day off."


def test_a_field_word_that_starts_no_field_is_text(parse_page):
    body = "<b>Activate</b> Interact; <b>Effect</b> It has two parts; Cost (none)."
    [ability] = _abilities(parse_page, body)
    assert ability["effect"] == "It has two parts; Cost (none)."


def test_a_named_abilitys_traits_need_a_closing_bracket(parse_page):
    with pytest.raises(AssertionError, match="Flash: no closing bracket"):
        _abilities(parse_page, f"<b>Flash</b> {_ONE_ACTION}({_POISON} A foe is blind.")


def test_a_named_ability_with_two_texts_fails(parse_page):
    body = f"<b>Flash</b> {_ONE_ACTION}Lost words. <b>Effect</b> It glows."
    with pytest.raises(AssertionError, match="Flash: unread text"):
        _abilities(parse_page, body)


def test_what_an_item_does_for_one_wielder_is_an_ability(parse_page):
    body = "<b>Paladin Wielder</b> The compass glows."
    [ability] = _abilities(parse_page, body)
    assert (ability["name"], ability["text"]) == ("Paladin Wielder", "The compass glows.")


def test_an_activation_with_no_fields_is_only_its_line(parse_page):
    body = "<b>Activate</b> Interact<br>The compass points north.<br>It is brass."
    page = _heading("h1", "", "Wayfinder", "Item 1") + "<b>Bulk</b> 1<hr>" + body
    stat_block = parse_page(page)["stat_block"]
    assert "effect" not in stat_block["statistics"]["abilities"][0]
    assert " ".join(stat_block["text"].split()) == "The compass points north. It is brass."


def test_a_drawback_stays_the_items(parse_page):
    body = "<b>Activate</b> Interact; <b>Effect</b> It glows.<br><b>Drawback</b> It is heavy."
    page = _heading("h1", "", "Wayfinder", "Item 1") + "<b>Bulk</b> 1<hr>" + body
    stat_block = parse_page(page)["stat_block"]
    assert stat_block["statistics"]["abilities"][0]["effect"] == "It glows."
    assert "It is heavy." in stat_block["text"]


def test_an_activation_in_a_list_is_its_own_and_in_order(parse_page):
    listed = "<ul><li>Dawn. <b>Activate</b> envision; <b>Effect</b> Sun rises.</li></ul>"
    body = (
        f"<b>Activate</b> command; <b>Effect</b> One of these: {listed}"
        "<b>Activate</b> Interact; <b>Effect</b> It closes."
    )
    abilities = _abilities(parse_page, body)
    assert [a["activation_types"][0]["value"] for a in abilities] == [
        "command",
        "envision",
        "interact",
    ]
    assert abilities[1]["effect"] == "Sun rises."
    assert "Sun rises" not in abilities[0]["effect"]


def test_text_after_a_stages_activate_fails(parse_page):
    stages = (
        "<b>Stage 1</b> hi<br/><b>Activate</b> Interact; <b>Effect</b> Go."
        "<hr/>Extra prose here.<hr/><b>Stage 2</b> dead"
    )
    with pytest.raises(AssertionError, match="text after the Activate in Stage 1"):
        _affliction(parse_page, f"<hr>Ink.<br><br><b>Ink</b> ({_POISON}) {_SAVE}{stages}")


def test_traits_printed_twice_in_an_activation_fail(parse_page):
    body = f"<b>Activate</b> Interact ({_POISON})<br>({_POISON}) <b>Effect</b> It glows."
    with pytest.raises(AssertionError, match="traits printed twice"):
        _abilities(parse_page, body)


@pytest.mark.parametrize("strike", ["Melee", "Ranged"])
def test_a_strike_with_an_action_icon_is_part_of_its_effect(parse_page, strike):
    body = f"<b>Activate</b> Interact; <b>Effect</b> It fights. <b>{strike}</b> {_ONE_ACTION}spear"
    [ability] = _abilities(parse_page, body, "Ancestral Embrace")
    assert strike in ability["effect"]


_TAKES = "This activation takes [two-actions] if the spell normally takes [one-action]"


@pytest.mark.parametrize(
    "line",
    [
        f"Cast a Spell; {_TAKES}; <b>Frequency</b> once per day; ",
        f"Cast a Spell; <b>Frequency</b> once per day; {_TAKES}; ",
        f"Cast a Spell; <b>Frequency</b> once per day; {_TAKES.replace('This', 'the')} ",
    ],
)
def test_how_long_a_wand_takes_is_a_rule(parse_page, line):
    [wand] = _abilities(parse_page, f"<b>Activate</b> {line}<b>Effect</b> You Cast the Spell.")
    assert [t["value"] for t in wand["activation_types"]] == ["cast a spell"]
    assert wand["frequency"] == "once per day"
    takes = _TAKES.replace("This", "The") if "the activation" in line else _TAKES
    assert wand["effect"] == f"You Cast the Spell. {takes}."


@pytest.mark.parametrize(
    "label",
    [
        "Trigger",
        "Frequency",
        "Requirement",
        "Requirements",
        "Effect",
        "Cost",
        "Prerequisite",
        "Prerequisites",
    ],
)
@pytest.mark.parametrize("mark", [";", "."])
def test_an_unbolded_label_in_a_field_fails(parse_page, label, mark):
    body = f"<b>Activate</b> Interact; <b>Frequency</b> once per day{mark} {label} You win; "
    with pytest.raises(AssertionError, match=f"Unbolded '{label}' in Frequency"):
        _abilities(parse_page, body + "<b>Effect</b> It glows.")


def test_a_label_word_right_after_a_mark_fails(parse_page):
    with pytest.raises(AssertionError, match="Unbolded 'Cost'"):
        _abilities(parse_page, "<b>Activate</b> Interact; <b>Effect</b> It glows;Cost ten coins.")


def test_a_label_word_inside_a_sentence_is_text(parse_page):
    body = "<b>Activate</b> Interact; <b>Effect</b> The Cost is yours."
    assert _abilities(parse_page, body)[0]["effect"] == "The Cost is yours."


def test_how_long_a_wand_takes_ends_at_the_line_break(parse_page):
    body = f"<b>Activate</b> Cast a Spell; {_TAKES}<br>Lost words. <b>Effect</b> You win."
    with pytest.raises(AssertionError, match="unread text 'Lost words.'"):
        _abilities(parse_page, body)


def test_an_added_action_needs_an_activation_to_add_to(parse_page):
    with pytest.raises(AssertionError, match="No activation for 'add 1 action'"):
        _abilities(parse_page, "<b>Activate</b> (add 1 action); <b>Effect</b> You win.")


def test_a_named_ability_keeps_its_text_after_a_line_break(parse_page):
    [flash] = _abilities(parse_page, f"<b>Flash</b> {_ONE_ACTION}It glows.<br>It dims.")
    assert "It glows." in flash["effect"] and "It dims." in flash["effect"]


@pytest.mark.parametrize("end", ["", "; <b>Frequency</b> once per day"])
def test_how_long_a_wand_takes_needs_an_effect_to_go_in(parse_page, end):
    with pytest.raises(AssertionError, match="No Effect to put"):
        _abilities(parse_page, f"<b>Activate</b> Cast a Spell; {_TAKES}{end}")


_CART = _heading("h1", "", "Cart", "Vehicle 1") + "<b>Price</b> 1 gp<hr>"
_CART_STATS = "<b>Space</b> 5 feet<hr><b>AC</b> 10<hr><b>Speed</b> 10 feet<br>"
_CART_ABILITY = " <b>Sluggish </b> This cart must move twice its length for each turn it makes."


@pytest.mark.parametrize("stats", [_CART_STATS, _CART_STATS.replace("<hr>", "<br>")])
@pytest.mark.parametrize("description", ["An oak cart.", ""], ids=["described", "not described"])
def test_a_paragraph_after_a_vehicles_abilities_is_in_its_text(parse_page, description, stats):
    link = '<a href="Skills.aspx?ID=6">Diplomacy</a>'
    page = _CART + (description and description + "<hr>") + stats + _CART_ABILITY
    cart = parse_page(page + f"<br> It has a {link} flag.<br> <br> And a bell.", "vehicle")
    paragraphs = [description, "It has a Diplomacy flag.", "And a bell."]
    lines = [line.strip() for line in cart["stat_block"]["text"].splitlines()]
    assert list(filter(None, lines)) == list(filter(None, paragraphs))
    assert _names(cart["stat_block"]["links"]) == ["Diplomacy"]
    [ability] = cart["stat_block"]["offense"]["offensive_abilities"]
    assert ability["text"] == "This cart must move twice its length for each turn it makes."


def test_every_defense_a_vehicle_prints_is_in_its_record(parse_page):
    stats = _CART_STATS.replace(
        "<b>AC</b> 10",
        "<b>AC</b> 10; <b>Fort</b> +4; <b>Ref</b> +3<br><b>Hardness</b> 5, <b>HP</b> 40 (BT 20); <b>Immunities</b> poison;"
        " <b>Weaknesses</b> fire 5; <b>Resistances</b> acid 15, cold 10",
    )
    defense = parse_page(_CART + stats, "vehicle")["stat_block"]["defense"]
    assert (defense["ac"], defense["hitpoints"]["hardness"]) == (10, 5)
    save = {"type": "stat_block_section", "subtype": "save"}
    saves = {"fort": {**save, "value": 4}, "ref": {**save, "value": 3}}
    assert defense["saves"] == {"type": "stat_block_section", "subtype": "saves", **saves}
    assert _names(defense["hitpoints"]["immunities"]) == ["poison"]
    assert [(w["name"], w["value"]) for w in defense["weaknesses"]] == [("fire", 5)]
    resistances = [(r["subtype"], r["name"], r["value"]) for r in defense["resistances"]]
    assert resistances == [("resistance", "acid", 15), ("resistance", "cold", 10)]


@pytest.mark.parametrize("key", ["weaknesses", "resistances", "fort", "ref"])
def test_a_defense_missing_from_a_vehicles_record_fails(key):
    vehicle = {"ac": 10, key: 5}
    with pytest.raises(AssertionError, match=f"{key} != vehicle.{key}"):
        equipment._validate_bucket_data({"vehicle": vehicle}, None, {"ac": 10}, None)


@pytest.mark.parametrize(
    "line, error",
    [
        ("<br>It has a <b>bold</b> word.", "text before a label"),
        ("<br>The <b>Creaky</b> cart makes a loud and awful noise.", "text before a label"),
        ("<br><b>Will</b> +3", "Will"),
        ("<br><b>Type</b> cart", "Type"),
        (" <b>Note</b> short.", "Note"),
        ("<br><b>Requirements</b> A driver.", "'requirement'"),
        ("<br><b>Failure</b> It stops.<br><b>Failure</b> It burns.", "'failure', 'failure'"),
    ],
)
def test_a_vehicles_bold_label_that_no_ability_has_read_fails(parse_page, line, error):
    with pytest.raises(AssertionError, match=f"Cart: .*{error}"):
        parse_page(_CART + _CART_STATS + _CART_ABILITY + line, "vehicle")


@pytest.mark.parametrize("label", ["Requirement", "Requirements"])
def test_a_vehicles_requirement_is_read_in_both_spellings(parse_page, label):
    line = f" <b>{label}</b> A driver."
    cart = parse_page(_CART + _CART_STATS + _CART_ABILITY + line, "vehicle")["stat_block"]
    [ability] = cart["offense"]["offensive_abilities"]
    assert (ability["name"], ability["requirement"]) == ("Sluggish", "A driver.")


def test_an_unread_label_fails_on_a_vehicle_without_abilities(parse_page):
    with pytest.raises(AssertionError, match="Cart: labels .'Will'., but its abilities read .."):
        parse_page(_CART + "<b>Will</b> +3", "vehicle")


def test_an_abilitys_results_are_not_in_a_vehicles_text(parse_page):
    results = " <b>Requirements</b> A horse.<br><b>Critical Success</b> It flies.<br><b>Failure</b> It stops."
    creaky = "<br><b>Creaky</b> The cart makes a loud and awful noise."
    cart = parse_page(_CART + _CART_STATS + _CART_ABILITY + results + creaky, "vehicle")[
        "stat_block"
    ]
    assert "text" not in cart
    [ability, _] = cart["offense"]["offensive_abilities"]
    assert (ability["critical_success"], ability["failure"]) == ("It flies.", "It stops.")


def test_a_snare_page_gets_its_save_and_damage(parse_page):
    page = _heading("h1", "", "Spike Snare", "Item 1") + (
        "<hr>Spikes deal 2d8 piercing damage (DC 17 basic Reflex save)."
    )
    stat_block = parse_page(page, category="Snares")["stat_block"]
    assert stat_block["saving_throw"]["dc"] == 17
    assert stat_block["damage"][0]["formula"] == "2d8"
    schema = get_schema("equipment.schema.json")["definitions"]
    for field in ("saving_throw", "damage"):
        prop = schema["equipment_stat_block"]["properties"][field]
        jsonschema.validate(stat_block[field], {"definitions": schema, **prop})
