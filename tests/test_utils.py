import importlib
from types import SimpleNamespace

import jsonschema
import pytest
from bs4 import BeautifulSoup

from pfsrd2.schema import get_schema
from pfsrd2.sql.traits import strip_nested_metadata
from universal.universal import get_links
from universal.utils import (
    clean_html_fields,
    collapse_breaks,
    content_filter,
    dos_filter,
    drop_spoiler_warnings,
    filter_entities,
    pfs_icon_filter,
    pfs_pass,
    recursive_filter_entities,
    split_lines,
    strip_block_tags,
    trim_breaks,
)


class TestFilterEntities:
    def test_mojibake_emdash(self):
        assert filter_entities("\u00e2\u0080\u0094") == "\u2014"

    def test_mojibake_endash(self):
        assert filter_entities("\u00e2\u0080\u0093") == "\u2013"

    def test_mojibake_right_single_quote(self):
        assert filter_entities("\u00e2\u0080\u0099") == "\u2019"

    def test_mojibake_left_single_quote(self):
        assert filter_entities("\u00e2\u0080\u0098") == "\u2018"

    def test_mojibake_left_double_quote(self):
        assert filter_entities("\u00e2\u0080\u009c") == "\u201c"

    def test_mojibake_right_double_quote(self):
        assert filter_entities("\u00e2\u0080\u009d") == "\u201d"

    def test_mojibake_ellipsis(self):
        assert filter_entities("\u00e2\u0080\u00a6") == "\u2026"

    def test_mojibake_multiplication(self):
        assert filter_entities("\u00c3\u0097") == "\u00d7"

    def test_mojibake_degree(self):
        assert filter_entities("\u00c2\u00ba") == "\u00ba"

    def test_mojibake_nonbreaking_hyphen(self):
        assert filter_entities("\u00e2\u0080\u0091") == "\u2011"

    def test_percent_encoded_backslash(self):
        assert filter_entities("%5C") == "\\"

    def test_amp_entity(self):
        assert filter_entities("&amp;") == "&"

    def test_modifier_letter_apostrophe(self):
        assert filter_entities("\u00ca\u00bc") == "\u2019"

    def test_nbsp_c2a0(self):
        assert filter_entities("a\u00c2\u00a0b") == "a b"

    def test_nbsp_a0(self):
        assert filter_entities("a\u00a0b") == "a b"

    def test_html_entity_emdash(self):
        assert filter_entities("\u00e2\u20ac\u201d") == "\u2014"

    def test_html_entity_endash(self):
        assert filter_entities("\u00e2\u20ac\u201c") == "\u2013"

    def test_html_entity_right_single_quote(self):
        assert filter_entities("\u00e2\u20ac\u2122") == "\u2019"

    def test_html_entity_left_double_quote(self):
        assert filter_entities("\u00e2\u20ac\u0153") == "\u201c"

    def test_html_entity_right_double_quote(self):
        assert filter_entities("\u00e2\u20ac\u009d") == "\u201d"

    def test_newline_normalization(self):
        assert filter_entities("line one\nline two") == "line one line two"

    def test_newline_strips_surrounding_whitespace(self):
        assert filter_entities("a \n b") == "a b"


class TestRecursiveFilterEntities:
    def test_nested_dict(self):
        data = {"a": "\u00e2\u0080\u0094", "b": {"c": "\u00e2\u0080\u0093"}}
        recursive_filter_entities(data)
        assert data == {"a": "\u2014", "b": {"c": "\u2013"}}

    def test_nested_list(self):
        data = ["\u00e2\u0080\u0094", ["\u00e2\u0080\u0093"]]
        recursive_filter_entities(data)
        assert data == ["\u2014", ["\u2013"]]

    def test_mixed_structure(self):
        data = {"items": [{"name": "\u00e2\u0080\u0099test"}]}
        recursive_filter_entities(data)
        assert data == {"items": [{"name": "\u2019test"}]}

    def test_does_not_normalize_newlines(self):
        data = {"text": "line one\nline two"}
        recursive_filter_entities(data)
        assert data["text"] == "line one\nline two"

    def test_non_string_values_unchanged(self):
        data = {"count": 42, "flag": True, "empty": None}
        recursive_filter_entities(data)
        assert data == {"count": 42, "flag": True, "empty": None}


class TestGetLinks:
    """Tests for get_links in universal.py."""

    def test_extracts_game_obj_links(self):
        """Should extract links with game-obj attribute."""
        html = '<a href="Spells.aspx?ID=1" game-obj="Spells">fireball</a>'
        soup = BeautifulSoup(html, "html.parser")

        links = get_links(soup)

        assert len(links) == 1
        assert links[0]["name"] == "fireball"

    def test_extracts_non_game_obj_links(self):
        """Should extract links WITHOUT game-obj attribute (new behavior)."""
        html = '<a href="Rules.aspx?ID=123">some rule</a>'
        soup = BeautifulSoup(html, "html.parser")

        links = get_links(soup)

        assert len(links) == 1
        assert links[0]["name"] == "some rule"

    def test_excludes_pfs_links(self):
        """Should exclude PFS icon links."""
        html = (
            '<a href="PFS.aspx?ID=1">PFS Standard</a>'
            '<a href="Spells.aspx?ID=1" game-obj="Spells">fireball</a>'
        )
        soup = BeautifulSoup(html, "html.parser")

        links = get_links(soup)

        assert len(links) == 1
        assert links[0]["name"] == "fireball"

    def test_unwrap_removes_pfs_tags(self):
        """Should unwrap PFS links when unwrap=True."""
        html = '<a href="PFS.aspx?ID=1">PFS</a> text'
        soup = BeautifulSoup(html, "html.parser")

        get_links(soup, unwrap=True)

        assert soup.find("a") is None  # PFS link tag was unwrapped

    def test_mixed_links(self):
        """Should handle a mix of game-obj, non-game-obj, and PFS links."""
        html = (
            '<a href="Spells.aspx?ID=1" game-obj="Spells">fireball</a>'
            '<a href="Rules.aspx?ID=5">rule</a>'
            '<a href="PFS.aspx?ID=1">PFS</a>'
        )
        soup = BeautifulSoup(html, "html.parser")

        links = get_links(soup)

        assert len(links) == 2
        names = [l["name"] for l in links]
        assert "fireball" in names
        assert "rule" in names


class TestStripNestedMetadata:
    def test_strips_matching_version(self):
        obj = {"name": "Fire", "schema_version": 1.1}
        strip_nested_metadata(obj, 1.1)
        assert "schema_version" not in obj
        assert obj["name"] == "Fire"

    def test_assertion_on_version_mismatch(self):
        obj = {"name": "Fire", "schema_version": 2.0}
        with pytest.raises(AssertionError, match="expected 1.1"):
            strip_nested_metadata(obj, 1.1)

    def test_assertion_on_missing_version(self):
        obj = {"name": "Fire"}
        with pytest.raises(AssertionError, match="expected 1.1"):
            strip_nested_metadata(obj, 1.1)


class TestContentFilter:
    def test_strips_nav_before_hr(self):
        html = '<div id="main"><nav>Nav</nav><hr/><span><h1>Title</h1>Content</span></div>'
        soup = BeautifulSoup(html, "html.parser")
        content_filter(soup)
        main = soup.find(id="main")
        assert main.find("nav") is None
        assert main.find("hr") is None

    def test_unwraps_span_with_h1(self):
        html = '<div id="main"><span><h1>Title</h1>Content</span></div>'
        soup = BeautifulSoup(html, "html.parser")
        content_filter(soup)
        main = soup.find(id="main")
        assert main.find("h1") is not None
        # span should be unwrapped (content accessible directly)
        assert main.find("span") is None

    def test_no_hr_does_not_crash(self):
        html = '<div id="main"><span><h1>Title</h1></span></div>'
        soup = BeautifulSoup(html, "html.parser")
        content_filter(soup)  # Should not raise

    def test_no_main_does_nothing(self):
        html = "<div>No main div</div>"
        soup = BeautifulSoup(html, "html.parser")
        content_filter(soup)  # Should not raise


class TestStripBlockTagsExtraTags:
    def test_strips_extra_tags(self):
        struct = {"text": "<u>underlined</u> normal"}
        strip_block_tags(struct, extra_tags=["u"])
        assert "<u>" not in struct["text"]
        assert "underlined" in struct["text"]

    def test_a_div_or_p_with_text_is_unwrapped_and_an_empty_div_dropped(self):
        struct = {"div": "<div>a</div><div><img/> </div>", "p": "<p>b</p>"}
        strip_block_tags(struct)
        assert struct == {"div": "a", "p": "b"}

    def test_reaches_nested_dicts_and_lists_with_the_extra_tags(self):
        struct = {"a": {"text": "<u>x</u>"}, "b": ["<u>kept</u>", {"text": "<u>y</u>"}]}
        strip_block_tags(struct, extra_tags=["u"])
        assert struct == {"a": {"text": "x"}, "b": ["<u>kept</u>", {"text": "y"}]}

    def test_a_text_with_nothing_to_strip_stays_as_written(self):
        struct = {"text": '<i>5 > 4&nbsp;</i><span style="float:left">x</span>'}
        strip_block_tags(struct)
        assert struct["text"] == '<i>5 > 4&nbsp;</i><span style="float:left">x</span>'

    def test_strips_nethys_search(self):
        struct = {"text": "before<nethys-search>search</nethys-search>after"}
        strip_block_tags(struct)
        assert "nethys-search" not in struct["text"]
        assert "before" in struct["text"]
        assert "after" in struct["text"]

    def test_strips_margin_left_span(self):
        struct = {"text": 'before<span style="margin-left:auto">junk</span>after'}
        strip_block_tags(struct)
        assert "junk" not in struct["text"]

    @pytest.mark.parametrize("tag", ["spells%6%%", "action.types#2%%"])  # Spells 16, 861
    def test_an_unfilled_template_tag_fails(self, tag):
        struct = {"sections": [{"text": f"Speed 70 feet, <{tag}> <i>air walk</i>"}]}
        with pytest.raises(AssertionError, match=f"Unfilled AoN template tag <{tag}>: fix"):
            strip_block_tags(struct)

    def test_a_percent_sign_in_the_text_passes(self):
        struct = {"text": "<p>A 50% chance</p>"}
        strip_block_tags(struct)
        assert struct["text"] == "A 50% chance"

    def test_extra_tags_h2_h3(self):
        struct = {"text": "<h2>heading</h2><h3>sub</h3>text"}
        strip_block_tags(struct, extra_tags=["h2", "h3"])
        assert "<h2>" not in struct["text"]
        assert "<h3>" not in struct["text"]
        assert "heading" in struct["text"]


def _title(icon, name, badge):
    """A title as AoN writes it: with an icon, the <h1> holds nothing else."""
    rest = f'{name} <span style="margin-left:auto; margin-right:0">{badge}</span>'
    if not icon:
        return f'<h1 class="title">{rest}</h1>'
    img = f'<img alt="PFS {icon}" src="PFS_{icon}.png">'
    return f'<h1 class="title"><a href="PFS.aspx"><span style="float:left;">{img}</span></a></h1>{rest}'


class TestPfsIconFilter:
    @pytest.mark.parametrize("icon", ["Standard", "Limited", "Restricted", None])
    def test_reads_the_title_icon_and_leaves_the_page_alone(self, icon):
        soup = BeautifulSoup(f'<div id="main">{_title(icon, "X", "Feat 1")}</div>', "lxml")
        before, found = str(soup), []
        pfs_icon_filter(found)(soup)
        assert found == [icon]
        assert str(soup) == before

    def test_two_icons_fail(self):
        page = _title("Limited", "X", "Feat 1") + _title("Standard", "Y", "Feat 2")
        with pytest.raises(AssertionError, match="More than one PFS icon"):
            pfs_icon_filter([])(BeautifulSoup(f'<div id="main">{page}</div>', "lxml"))

    def test_unreadable_icon_fails(self):
        soup = BeautifulSoup('<img alt="PFS_Limited">', "lxml")
        with pytest.raises(AssertionError, match="doesn't match expected format"):
            pfs_icon_filter([])(soup)


class TestPfsPass:
    def test_note_moves_out_of_the_text(self):
        section = {
            "text": "Body.<br/><br/>"
            '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Ask first.'
        }
        struct = {}
        pfs_pass(struct, section, ["Limited"])
        assert struct["pfs"]["availability"] == "Limited"
        assert struct["pfs"]["note"] == "Ask first."
        assert section["text"].startswith("Body.")
        assert "PFS" not in section["text"]

    def test_a_note_on_one_line_leaves_the_text_after_it(self):
        note = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Ask first.'
        section, struct = {"text": f"{note}<br/>Body.<br/>More."}, {}
        pfs_pass(struct, section, [None], stop_at_br=True)
        assert struct["pfs"]["note"] == "Ask first."
        assert section["text"] == "Body.<br/>More."

    @pytest.mark.parametrize("stop_at_br", [True, False])
    def test_a_rule_after_a_note_stays(self, stop_at_br):
        note = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Ask first.'
        section, struct = {"text": f"{note}<br/><hr/>Body."}, {}
        pfs_pass(struct, section, [None], stop_at_br=stop_at_br)
        assert (struct["pfs"]["note"], section["text"]) == ("Ask first.", "<hr/>Body.")

    def test_a_note_on_the_last_line(self):
        note = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Ask first.'
        section, struct = {"text": f"{note}<br/>"}, {}
        pfs_pass(struct, section, [None], stop_at_br=True)
        assert (struct["pfs"]["note"], section["text"]) == ("Ask first.", "")

    def test_no_icon_is_not_listed(self):
        struct = {}
        pfs_pass(struct, {"text": "Body."}, [None])
        assert struct["pfs"] == {
            "type": "stat_block_section",
            "subtype": "pfs",
            "availability": "Not listed",
        }

    def test_filter_that_never_ran_fails(self):
        with pytest.raises(ValueError, match="not enough values"):
            pfs_pass({}, {"text": "Body."}, [])

    def test_no_text_fails(self):
        with pytest.raises(KeyError, match="text"):
            pfs_pass({}, {"name": "Bare"}, [None])


class _Stop(Exception):
    pass


_FEAT = ("feat", "_feat_struct", "feat_extract_pass", '<a href="Feats.aspx?ID=1">X</a>', "Feat 1")
_SPELL = ("spell", "_spell_struct", "spell_struct_pass", "X", "Spell 1")
_ICONS = ["Standard", "Limited", "Restricted", None]


@pytest.mark.parametrize(
    "module, parse, next_pass, name, badge, icon",
    [(*parser, icon) for parser in (_FEAT, _SPELL) for icon in _ICONS]
    + [
        # AoN puts no icon on these pages.
        ("hazard", "parse_hazard", "hazard_extract_pass", "X", "Hazard 1", None),
        ("affliction", "parse_affliction", "affliction_extract_pass", "X", "Disease 1", None),
    ],
)
def test_parser_takes_pfs_from_the_title_icon(
    tmp_path, monkeypatch, module, parse, next_pass, name, badge, icon
):
    """Runs each parser up to the pass after pfs_pass, so no database is needed."""
    seen = {}

    def stop(struct):
        seen.update(struct)
        raise _Stop

    mod = importlib.import_module(f"pfsrd2.{module}")
    monkeypatch.setattr(mod, next_pass, stop)
    page = tmp_path / "Page.aspx.ID_1.html"
    page.write_text(
        f'<html><body><div id="main"><hr>{_title(icon, name, badge)}'
        '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Book pg. 1</i></a><hr>Body.</div></body></html>'
    )
    with pytest.raises(_Stop):
        getattr(mod, parse)(str(page), SimpleNamespace(stdout=True, subtype="disease"))
    assert seen["pfs"]["availability"] == (icon or "Not listed")
    jsonschema.validate(seen["pfs"], get_schema(f"{module}.schema.json")["definitions"]["pfs"])


class TestTrimBreaks:
    @pytest.mark.parametrize(
        "text, expected",
        [
            (" <br/> <br>\n One<br/>Two <br/>\n<br> ", "One<br/>Two"),
            ("<br/><br/>", ""),
            ("plain", "plain"),
        ],
    )
    def test_only_the_ends(self, text, expected):
        assert trim_breaks(text) == expected


def test_collapse_breaks_leaves_two_of_three_or_more():
    text = "One<br/><br/>Two<br/> <br/>\n<br/>Three<br/><br/><br/><br/>Four"
    assert collapse_breaks(text) == "One<br/><br/>Two<br/><br/>Three<br/><br/>Four"


class TestCleanHtmlFields:
    def test_renames_at_every_depth(self):
        inner = {"name": "Inner", "html": "inner html"}
        plain = {"name": "Plain", "text": "already text"}
        struct = {"sections": [{"name": "Outer", "html": "outer html", "sections": [inner]}, plain]}
        clean_html_fields(struct)
        assert struct["sections"][0]["text"] == "outer html"
        assert "html" not in struct["sections"][0]
        assert inner == {"name": "Inner", "text": "inner html"}
        assert plain == {"name": "Plain", "text": "already text"}


class TestDosFilter:
    DOS = (
        '<div id="main">Save.<div class="dos">'
        '<div class="dos-entry"><span class="dos-name">Success</span>Fine.</div>'
        '<div class="dos-entry"><span class="dos-name">Failure</span>Not fine.</div>'
        "</div></div>"
    )

    def _filtered(self, html):
        soup = BeautifulSoup(html, "html.parser")
        dos_filter(soup, soup.find(id="main"))
        return str(soup)

    def test_rewrites_to_the_snapshot_form(self):
        assert self._filtered(self.DOS) == (
            '<div id="main">Save.<br/><b>Success</b> Fine.<br/><b>Failure</b> Not fine.</div>'
        )

    def test_a_page_without_dos_is_untouched(self):
        html = '<div id="main">Save.<br/><b>Success</b> Fine.</div>'
        assert self._filtered(html) == html

    def test_without_main_it_works_on_the_pages_main(self):
        soup = BeautifulSoup(f"<html>{self.DOS}</html>", "html.parser")
        dos_filter(soup)
        assert str(soup) == (
            '<html><div id="main">Save.<br/><b>Success</b> Fine.<br/><b>Failure</b> Not fine.'
            "</div></html>"
        )

    def test_a_page_without_main_is_untouched(self):
        html = '<div class="dos"><div class="dos-entry"><span class="dos-name">Success</span>A.</div></div>'
        soup = BeautifulSoup(html, "html.parser")
        dos_filter(soup)
        assert str(soup) == html

    @pytest.mark.parametrize(
        "module, parse",
        [
            ("pfsrd2.feat", "parse_feat"),
            ("pfsrd2.action_page", "parse_action"),
            ("pfsrd2.equipment", "parse_equipment_v2"),
        ],
    )
    def test_the_parse_runs_it_as_a_pre_filter(self, monkeypatch, module, parse):
        """Without it, a page in AoN's current form stops on its <span> (PFSRD2-Parser-zbwx)."""
        seen = {}

        def stop(filename, **kwargs):
            seen.update(kwargs)
            raise RuntimeError("stop")

        mod = importlib.import_module(module)
        monkeypatch.setattr(mod, "parse_universal", stop)
        options = SimpleNamespace(
            equipment_type="equipment", output=None, dryrun=True, stdout=False
        )
        with pytest.raises(RuntimeError, match="stop"):
            getattr(mod, parse)("x/Page.aspx.ID_1.html", options)
        assert dos_filter in seen["pre_filters"]


def test_split_lines_trims_each_line_and_drops_blank_ones():
    assert split_lines(" Small <br/><br> <br/>Medium") == ["Small", "Medium"]


_SIDEBAR_HEAD = (
    '<h3 class="title"><img alt="Sidebar - Advice and Rules" src="x.png"/> Rotbomber Variants</h3>'
)
_SPOILER_LINE = "Warning - this sidebar contains spoilers for the Kingmaker adventure path."


def test_the_spoiler_warning_after_a_sidebar_heading_is_dropped():
    soup = BeautifulSoup(
        f'<div id="main">{_SIDEBAR_HEAD} <b> Warning - this sidebar contains spoilers for the'
        " Blood Lords adventure path.</b> <br/> Though the stat block <b>Keep</b></div>",
        "html.parser",
    )
    drop_spoiler_warnings(soup.find(id="main"))
    main = str(soup.find(id="main"))
    assert "Warning" not in main and "<br/>" not in main
    assert "Though the stat block <b>Keep</b>" in main


def test_a_break_after_text_is_kept():
    soup = BeautifulSoup(
        f'<div id="main">{_SIDEBAR_HEAD}<b>{_SPOILER_LINE}</b> First<br/>Second</div>',
        "html.parser",
    )
    drop_spoiler_warnings(soup.find(id="main"))
    assert "First<br/>Second" in str(soup)


def test_a_spoiler_warning_after_body_text_fails():
    soup = BeautifulSoup(
        f'<div id="main">{_SIDEBAR_HEAD} Body. <b>{_SPOILER_LINE}</b> text</div>',
        "html.parser",
    )
    with pytest.raises(AssertionError, match="not right after a sidebar heading"):
        drop_spoiler_warnings(soup.find(id="main"))


@pytest.mark.parametrize(
    "bold",
    [f"Variants. {_SPOILER_LINE}", f"{_SPOILER_LINE} Variants", f"{_SPOILER_LINE} Variants."],
)
def test_a_bold_that_only_contains_the_warning_is_kept(bold):
    soup = BeautifulSoup(f'<div id="main">{_SIDEBAR_HEAD}<b>{bold}</b> text</div>', "html.parser")
    drop_spoiler_warnings(soup.find(id="main"))
    assert soup.find("b") is not None


def test_a_spoiler_warning_anywhere_else_fails():
    soup = BeautifulSoup(
        f'<div id="main"><h3 class="title">Lore</h3><b>{_SPOILER_LINE}</b> text</div>',
        "html.parser",
    )
    with pytest.raises(AssertionError, match="not right after a sidebar heading"):
        drop_spoiler_warnings(soup.find(id="main"))


def test_every_spoiler_warning_on_a_page_is_dropped():
    soup = BeautifulSoup(
        f'<div id="main">{_SIDEBAR_HEAD}<b>{_SPOILER_LINE}</b><br/>First'
        f"{_SIDEBAR_HEAD}<b>{_SPOILER_LINE}</b><br/>Second</div>",
        "html.parser",
    )
    drop_spoiler_warnings(soup.find(id="main"))
    assert "Warning" not in str(soup)
    assert "First" in str(soup) and "Second" in str(soup)


def test_a_spoiler_warning_after_a_heading_with_another_icon_fails():
    soup = BeautifulSoup(
        f'<div id="main"><h3 class="title"><img alt="Trained"/> Lore</h3><b>{_SPOILER_LINE}</b>'
        " text</div>",
        "html.parser",
    )
    with pytest.raises(AssertionError, match="not right after a sidebar heading"):
        drop_spoiler_warnings(soup.find(id="main"))


def test_only_the_spoiler_warning_goes_when_other_tags_surround_it():
    soup = BeautifulSoup(
        f'<div id="main"><b>Before</b>{_SIDEBAR_HEAD}<b>{_SPOILER_LINE}</b><i>After</i></div>',
        "html.parser",
    )
    drop_spoiler_warnings(soup.find(id="main"))
    assert "Warning" not in str(soup)
    assert "<b>Before</b>" in str(soup) and "<i>After</i>" in str(soup)
