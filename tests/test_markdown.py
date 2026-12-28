"""Tests for markdown_pass div/p stripping and validation."""

import importlib

import pytest
from markdownify import markdownify

import universal.markdown
from tests.test_dryrun_enrichment_read_only import (  # noqa: F401 (store is a fixture)
    _SITE,
    _options,
    needs_site,
    store,
)
from universal.markdown import forbid_labels, markdown_pass


class TestMarkdownDivStripping:
    """Tests that div and p tags are stripped before markdown validation."""

    def test_empty_div_stripped(self):
        struct = {"text": '<div class="clear"></div>Some text'}
        markdown_pass(struct, "test", "/test")
        assert "<div" not in struct["text"]
        assert "Some text" in struct["text"]

    def test_whitespace_only_div_stripped(self):
        struct = {"text": "<div> </div><i>Some</i> text"}
        markdown_pass(struct, "test", "/test")
        assert struct["text"] == "*Some* text"

    def test_non_empty_div_rejected(self):
        """Non-empty divs indicate unparsed content and must fail validation."""
        struct = {"text": "<div>Content inside div</div>"}
        with pytest.raises(AssertionError):
            markdown_pass(struct, "test", "/test")

    def test_no_html_unchanged(self):
        struct = {"text": "Plain text no tags"}
        markdown_pass(struct, "test", "/test")
        assert struct["text"] == "Plain text no tags"

    def test_allowed_tags_pass(self):
        struct = {"text": "<b>bold</b> and <i>italic</i>"}
        markdown_pass(struct, "test", "/test")
        assert "bold" in struct["text"]
        assert "italic" in struct["text"]

    def test_p_tag_rejected(self):
        """p tags indicate unparsed content and must fail validation."""
        struct = {"text": "<p>Paragraph content</p>"}
        with pytest.raises(AssertionError):
            markdown_pass(struct, "test", "/test")

    def test_nested_dict_processed(self):
        struct = {"inner": {"text": "<b>nested bold</b>"}}
        markdown_pass(struct, "test", "/test")
        assert "nested bold" in struct["inner"]["text"]

    def test_license_path_allows_div_and_p(self):
        """License paths should allow div and p tags."""
        struct = {"text": "<p>License paragraph</p><div>License div</div>"}
        # /license path allows p and div
        markdown_pass(struct, "test", "/license")
        assert struct["text"] == "License paragraph\n\nLicense div"


class TestMarkdownValidTagsHook:
    """fxn_valid_tags widens the validset, and reaches nested dicts and lists."""

    @staticmethod
    def _allow_h2(struct, name, path, validset):
        validset.add("h2")

    def test_hook_widens_validset(self):
        struct = {"text": "<h2>Title</h2>"}
        markdown_pass(struct, "test", "/test", self._allow_h2)
        assert "Title" in struct["text"]

    def test_tag_rejected_without_hook(self):
        with pytest.raises(AssertionError):
            markdown_pass({"text": "<h2>Title</h2>"}, "test", "/test")

    def test_hook_reaches_nested_dict(self):
        struct = {"inner": {"text": "<h2>Title</h2>"}}
        markdown_pass(struct, "test", "/test", self._allow_h2)
        assert "Title" in struct["inner"]["text"]

    def test_hook_reaches_dicts_in_lists(self):
        struct = {"items": [{"text": "<h2>Title</h2>"}]}
        markdown_pass(struct, "test", "/test", self._allow_h2)
        assert "Title" in struct["items"][0]["text"]


class TestMarkdownTaggedStrings:
    def test_tagged_output_stripped(self):
        struct = {"text": "  <i>x</i>  "}
        markdown_pass(struct, "test", "/test")
        assert struct["text"] == "*x*"

    def test_tag_in_string_list_rejected(self):
        with pytest.raises(AssertionError):
            markdown_pass({"names": ["<i>x</i>"]}, "test", "/test")


class TestMarkdownPlainStrings:
    """Tagless strings get the whitespace and entity handling md() gives tagged ones."""

    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("Griffon  Cane", "Griffon Cane"),
            ("a   b\t\tc", "a b c"),
            ("a\tb", "a b"),
            ("magical.  ", "magical. "),
            ("legs &amp; tail", "legs & tail"),
            ("line one\nline two", "line one\nline two"),
            ("para\n\npara", "para\n\npara"),
            ("a\n  b", "a\n b"),
            ("a  \nb", "a \nb"),
            ("", ""),
            ("5 &lt; 6", "5 < 6"),
            ("one space", "one space"),
        ],
    )
    def test_plain_string_normalised(self, raw, expected):
        struct = {"name": raw}
        markdown_pass(struct, "test", "/test")
        assert struct["name"] == expected

    def test_nested_plain_string_normalised(self):
        struct = {"inner": {"text": "Uomoto  characters"}}
        markdown_pass(struct, "test", "/test")
        assert struct["inner"]["text"] == "Uomoto characters"

    def test_non_prose_key_untouched(self):
        conditional = "$.creature_type[?(@  == 'a &amp; b')]"
        struct = {"conditional": conditional}
        markdown_pass(struct, "test", "/test")
        assert struct["conditional"] == conditional

    def test_encoded_tag_rejected(self):
        struct = {"text": "x &lt;b&gt;y&lt;/b&gt;"}
        with pytest.raises(AssertionError):
            markdown_pass(struct, "test", "/test")

    def test_strings_in_lists_untouched(self):
        struct = {"names": ["a  b", "c &amp; d"]}
        markdown_pass(struct, "test", "/test")
        assert struct["names"] == ["a  b", "c &amp; d"]


class TestMarkdownDisallowedTags:
    """Verify that unexpected tags cause assertion errors."""

    def test_script_tag_rejected(self):
        struct = {"text": "<script>alert('bad')</script>"}
        with pytest.raises(AssertionError):
            markdown_pass(struct, "test", "/test")

    def test_span_tag_rejected_without_callback(self):
        """span is not in the base validset."""
        struct = {"text": '<span class="action" title="Single Action">[#]</span>'}
        # Without a fxn_valid_tags callback, span should fail validation
        # But PFSRDConverter handles span with title attr, so it would be
        # caught by validation first
        with pytest.raises(AssertionError):
            markdown_pass(struct, "test", "/test")


@pytest.mark.parametrize("module", ["pfsrd2.condition", "pfsrd2.trait"])
def test_parser_uses_shared_markdown_pass(module):
    # A private copy carried its own validset with b and hr (PFSRD2-Parser-dxep.8).
    assert importlib.import_module(module).markdown_pass is markdown_pass


@needs_site
@pytest.mark.usefixtures("store")
@pytest.mark.parametrize(
    "module, entry, name, page",
    [
        (
            "pfsrd2.condition",
            "parse_condition",
            "markdown_pass",
            "Conditions/Conditions.aspx.ID_1.html",
        ),
        ("pfsrd2.trait", "parse_trait", "markdown_pass", "Traits/Traits.aspx.ID_1.html"),
        ("pfsrd2.feat", "_feat_struct", "universal_markdown_pass", "Feats/Feats.aspx.ID_879.html"),
        ("pfsrd2.skill", "parse_skill", "universal_markdown_pass", "Skills/Skills.aspx.ID_1.html"),
    ],
)
def test_parser_runs_shared_markdown_pass(monkeypatch, module, entry, name, page):
    mod = importlib.import_module(module)
    seen = []

    def spy(struct, *args, **kwargs):
        seen.append(struct)
        universal.markdown.markdown_pass(struct, *args, **kwargs)

    monkeypatch.setattr(mod, name, spy)
    getattr(mod, entry)(str(_SITE / page), _options(True))
    assert len(seen) == 1


@pytest.mark.parametrize("tag", ["<b>Note</b>", "<hr/>"])
def test_forbid_labels_fails_a_leftover_label_or_rule(tag):
    with pytest.raises(AssertionError):
        markdown_pass({"text": f"Some {tag} text"}, "X", "", fxn_valid_tags=forbid_labels)


def test_forbid_labels_leaves_a_license_alone():
    struct = {"license": {"text": "The <b>OGL</b>"}}
    markdown_pass(struct, "X", "", fxn_valid_tags=forbid_labels)
    assert "**OGL**" in struct["license"]["text"]


def _table(*rows, tag="<table>"):
    return {"text": tag + "".join(f"<tr>{r}</tr>" for r in rows) + "</table>"}


def _rows(struct):
    return struct["text"].splitlines()[2:]


def test_a_rowspan_cell_is_repeated_in_each_row_it_covers():
    struct = _table(
        '<td rowspan="2">Light</td><td>Small</td><td>10 gp</td>', "<td>Large</td><td>20 gp</td>"
    )
    markdown_pass(struct, "test", "/test")
    assert _rows(struct) == ["| Light | Small | 10 gp |", "| Light | Large | 20 gp |"]


def test_a_colspan_cell_keeps_its_text_in_its_first_column():
    struct = _table('<td></td><td colspan="2">Climb</td>', "<td>Speed</td><td>S</td><td>CS</td>")
    markdown_pass(struct, "test", "/test")
    assert _rows(struct) == ["|  | Climb |  |", "| Speed | S | CS |"]


def test_an_empty_row_is_dropped_and_counts_under_a_rowspan():
    struct = _table(
        '<td rowspan="3">Bear</td><td rowspan="2">Jaws</td>',
        "",
        "<td>Claw</td>",
        "<td>Bull</td><td>Horn</td>",
        "",
    )
    markdown_pass(struct, "test", "/test")
    assert _rows(struct) == ["| Bear | Jaws |", "| Bear | Claw |", "| Bull | Horn |"]


@pytest.mark.parametrize(
    "rows, expected",
    [
        (
            ('<td rowspan="3">L</td><td>a</td>', "<td>b</td>", "<td>c</td>"),
            ["| L | a |", "| L | b |", "| L | c |"],
        ),
        (('<td>a</td><td rowspan="2">L</td>', "<td>b</td>"), ["| a | L |", "| b | L |"]),
        (
            ('<td rowspan="2" colspan="2">X</td><td>a</td>', "<td>b</td>"),
            ["| X |  | a |", "| X |  | b |"],
        ),
    ],
)
def test_rowspans_over_full_rows_in_the_last_column_and_with_a_colspan(rows, expected):
    struct = _table(*rows)
    markdown_pass(struct, "test", "/test")
    assert _rows(struct) == expected


def test_a_th_colspan_stays_the_header_row():
    struct = _table('<th colspan="2">H</th>', "<td>1</td><td>2</td>")
    markdown_pass(struct, "test", "/test")
    assert struct["text"].splitlines() == ["| H |  |", "| --- | --- |", "| 1 | 2 |"]


def test_each_table_in_a_text_is_aligned_on_its_own():
    one = _table("<td>a</td><td>b</td><td>c</td>")
    two = _table('<td rowspan="2">d</td><td>e</td>', "<td>f</td>")
    struct = {"text": one["text"] + two["text"]}
    markdown_pass(struct, "test", "/test")
    assert "| a | b | c |" in struct["text"] and "| d | f |" in struct["text"]


def test_a_table_without_spans_is_unchanged():
    struct = _table("<th><i>A</i></th><th>B</th>", "<td><i><sup>1</sup></i></td><td>2</td>")
    expected = markdownify(struct["text"]).strip()
    markdown_pass(struct, "test", "/test")
    assert struct["text"] == expected


@pytest.mark.parametrize(
    "rows, match",
    [
        (("<td>A</td><td>B</td>", "<td>1</td>"), "rows have"),
        (("<td>A</td><td>B</td>", "<td>1</td><td>2</td>", "<td>3</td>"), "rows have"),
        (('<td rowspan="3">A</td><td>B</td>', "<td>1</td>"), "runs past the end"),
        (("<td><table><tr><td>x</td></tr></table></td>",), "nested table"),
        (
            ('<td>A</td><td rowspan="2">B</td>', '<td colspan="2">C</td>', "<td>D</td>"),
            "runs into a rowspan",
        ),
        (("<td>A</td>", "LOST", "<td>B</td>"), "outside its cells"),
        (("<td>A</td>", "<b>T</b>", "<td>B</td>"), "outside its cells"),
        (("<td>A</td>", "<br/>", "<td>B</td>"), "outside its cells"),
        (('<td colspan="0">A</td>',), "span below 1"),
        (('<td rowspan="0">A</td>',), "span below 1"),
        (("<td>a</td><td>b</td>LOOSE",), "outside its cells"),
        (("<td>a</td><b><td>WRAP</td></b>",), "outside its cells"),
        (("<td>a</td><tr><td>c</td></tr>",), "outside its cells"),
    ],
)
def test_a_table_that_does_not_line_up_fails(rows, match):
    with pytest.raises(AssertionError, match=match):
        markdown_pass(_table(*rows), "test", "/test")


@pytest.mark.parametrize(
    "text",
    [
        "<table><tr><td>a</td><td>b</td></tr><td>c</td><td>d</td></tr></table>",
        "<table><tr><td>a</td></tr>LOOSE<tr><td>c</td></tr></table>",
        "<table><tr><td>a</td><td>b<tr><td>c</td><td>d</td></tr></table>",
        "<table><tr><td>a</td></tr><br/></table>",
    ],
)
def test_a_cell_or_text_outside_the_rows_fails(text):
    with pytest.raises(AssertionError, match="outside its cells"):
        markdown_pass({"text": text}, "test", "/test")


def test_a_table_with_attributes_and_a_whitespace_row_is_unspanned():
    rows = ['<td rowspan="3">L</td><td>a</td>', "\n", "<td>b</td>"]
    struct = _table(*rows, tag='<TABLE class="inner">')
    markdown_pass(struct, "test", "/test")
    assert _rows(struct) == ["| L | a |", "| L | b |"]
