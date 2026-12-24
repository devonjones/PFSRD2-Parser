"""Tests for markdown_pass div/p stripping and validation."""

import importlib

import pytest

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
