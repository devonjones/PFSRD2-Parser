"""Unit tests for spell.py helper functions."""

import pytest
from bs4 import BeautifulSoup

from pfsrd2.spell import (
    _classify_cast_text,
    _clean_spell_name,
    _content_filter,
    _extract_spell_name,
    _extract_stat_fields,
    _extract_traits,
    _label_to_key,
    find_spell,
    spell_link_pass,
    spell_struct_pass,
)
from universal.casting import (
    extract_heightened,
    normalize_title_case,
    parse_heightened_label,
    split_on_hr,
)
from universal.universal import DEGREE_FIELDS, extract_result_blocks, handle_alternate_link
from universal.utils import is_empty, remove_empty_fields

# --- _clean_spell_name ---


class TestCleanSpellName:
    def test_strips_trailing_or(self):
        assert _clean_spell_name("Heal or") == "Heal"

    def test_strips_trailing_to(self):
        assert _clean_spell_name("Heal to") == "Heal"

    def test_strips_trailing_or_more(self):
        assert _clean_spell_name("Heal or more") == "Heal"

    def test_collapses_multiple_spaces(self):
        assert _clean_spell_name("Heal  Me   Now") == "Heal Me Now"

    def test_passthrough_clean_name(self):
        assert _clean_spell_name("Fireball") == "Fireball"

    def test_strips_whitespace(self):
        assert _clean_spell_name("  Fireball  ") == "Fireball"


# --- handle_alternate_link ---


class TestExtractAlternateLinks:
    def test_returns_none_for_empty_details(self):
        assert handle_alternate_link([]) is None

    def test_returns_none_for_non_string_first(self):
        assert handle_alternate_link([{"type": "section"}]) is None

    def test_returns_none_for_no_version_text(self):
        assert handle_alternate_link(["Some random text"]) is None

    def test_single_legacy_link(self):
        html = (
            "<div>Legacy version: "
            '<a href="/Spells.aspx?ID=207" game-obj="Spells" aonid="207">'
            "Neutralize Poison</a></div>"
        )
        details = [html]
        result = handle_alternate_link(details)
        assert result is not None
        assert result["type"] == "alternate_link"
        assert result["game-obj"] == "Spells"
        assert result["aonid"] == 207
        assert result["alternate_type"] == "legacy"
        assert len(details) == 0  # consumed from details

    def test_single_remastered_link(self):
        html = (
            "<div>Remastered version: "
            '<a href="/Spells.aspx?ID=1467" game-obj="Spells" aonid="1467">'
            "Cleanse Affliction</a></div>"
        )
        details = [html]
        result = handle_alternate_link(details)
        assert result["alternate_type"] == "remastered"
        assert result["aonid"] == 1467

    def test_multi_link_returns_array(self):
        html = (
            "<div>Legacy versions: "
            '<a href="/Spells.aspx?ID=207" game-obj="Spells" aonid="207">Neutralize Poison</a>, '
            '<a href="/Spells.aspx?ID=251" game-obj="Spells" aonid="251">Remove Disease</a>, '
            '<a href="/Spells.aspx?ID=250" game-obj="Spells" aonid="250">Remove Curse</a></div>'
        )
        details = [html]
        result = handle_alternate_link(details, allow_multiple=True)
        assert isinstance(result, list)
        assert len(result) == 3
        assert result[0]["aonid"] == 207
        assert result[1]["aonid"] == 251
        assert result[2]["aonid"] == 250
        assert all(r["alternate_type"] == "legacy" for r in result)

    def test_multi_link_asserts_without_allow_multiple(self):
        html = (
            "<div>Legacy versions: "
            '<a href="/Spells.aspx?ID=207" game-obj="Spells" aonid="207">Neutralize Poison</a>, '
            '<a href="/Spells.aspx?ID=251" game-obj="Spells" aonid="251">Remove Disease</a></div>'
        )
        details = [html]
        with pytest.raises(AssertionError):
            handle_alternate_link(details)

    def test_does_not_consume_non_matching(self):
        details = ["Some other text", "more stuff"]
        handle_alternate_link(details)
        assert len(details) == 2


# --- _label_to_key ---


class TestLabelToKey:
    def test_traditions(self):
        assert _label_to_key("Traditions") == "traditions"

    def test_saving_throw(self):
        assert _label_to_key("Saving Throw") == "saving_throw"

    def test_bloodline_singular(self):
        assert _label_to_key("Bloodline") == "bloodline"

    def test_bloodlines_plural(self):
        assert _label_to_key("Bloodlines") == "bloodline"

    def test_unknown_label_asserts(self):
        with pytest.raises(AssertionError, match="No key mapping"):
            _label_to_key("UnknownLabel")

    def test_cast(self):
        assert _label_to_key("Cast") == "cast"

    # PFS Note removed from label mapping — now handled by extract_pfs_note in utils


# --- parse_heightened_label ---


class TestParseHeightenedLabel:
    def test_increment(self):
        result = parse_heightened_label("Heightened (+1)")
        assert result["type"] == "stat_block_section"
        assert result["subtype"] == "heightened"
        assert result["increment"] == 1
        assert "level" not in result
        assert "amp" not in result

    def test_level(self):
        result = parse_heightened_label("Heightened (4th)")
        assert result["level"] == 4
        assert "increment" not in result

    def test_amp_increment(self):
        result = parse_heightened_label("Amp Heightened (+2)")
        assert result["amp"] is True
        assert result["increment"] == 2

    def test_tenth_level(self):
        result = parse_heightened_label("Heightened (10th)")
        assert result["level"] == 10

    def test_missing_parens_asserts(self):
        with pytest.raises(AssertionError, match="without parenthetical"):
            parse_heightened_label("Heightened")


# --- _extract_stat_fields ---


class TestExtractStatFields:
    def test_extracts_range(self):
        spell = {}
        text = "<b>Range</b> 30 feet<br/>"
        _extract_stat_fields(spell, text)
        assert spell["range"] == "30 feet"

    def test_extracts_duration(self):
        spell = {}
        text = "<b>Duration</b> 1 minute<br/>"
        _extract_stat_fields(spell, text)
        assert spell["duration"] == "1 minute"

    def test_strips_trailing_semicolon(self):
        spell = {}
        text = "<b>Targets</b> 1 creature;"
        _extract_stat_fields(spell, text)
        assert spell["targets"] == "1 creature"

    def test_skips_source_label(self):
        spell = {}
        text = "<b>Source</b> Core Rulebook<br/><b>Range</b> 30 feet"
        _extract_stat_fields(spell, text)
        assert "source" not in spell
        assert spell["range"] == "30 feet"

    def test_multiple_fields(self):
        spell = {}
        text = "<b>Range</b> 120 feet<br/><b>Targets</b> 1 creature<br/><b>Duration</b> sustained"
        _extract_stat_fields(spell, text)
        assert spell["range"] == "120 feet"
        assert spell["targets"] == "1 creature"
        assert spell["duration"] == "sustained"


# --- _extract_traits ---


class TestExtractTraits:
    def test_extracts_trait_with_link(self):
        spell = {}
        html = '<span class="trait"><a href="/Traits.aspx?ID=1" game-obj="Traits" aonid="1">Fire</a></span>'
        bs = BeautifulSoup(html, "html.parser")
        _extract_traits(bs, spell)
        assert len(spell["traits"]) == 1
        assert spell["traits"][0]["name"] == "Fire"

    def test_removes_letter_spacing_spans(self):
        html = (
            '<span class="trait"><a href="/Traits.aspx?ID=1" game-obj="Traits" aonid="1">Fire</a></span>'
            '<span style="letter-spacing: 3px;"> </span>'
            '<span class="trait"><a href="/Traits.aspx?ID=2" game-obj="Traits" aonid="2">Evocation</a></span>'
        )
        bs = BeautifulSoup(html, "html.parser")
        _extract_traits(bs, spell := {})
        assert len(spell["traits"]) == 2
        # Letter-spacing spans should be removed
        assert not bs.find_all("span", style=lambda s: s and "letter-spacing" in s)

    def test_no_traits(self):
        bs = BeautifulSoup("<p>No traits here</p>", "html.parser")
        spell = {}
        _extract_traits(bs, spell)
        assert "traits" not in spell


# --- extract_result_blocks ---


class TestExtractResultBlocks:
    def test_extracts_all_four_results(self):
        spell = {}
        html = (
            "<b>Critical Success</b> No damage"
            "<br/><b>Success</b> Half damage"
            "<br/><b>Failure</b> Full damage"
            "<br/><b>Critical Failure</b> Double damage"
        )
        bs = BeautifulSoup(html, "html.parser")
        extract_result_blocks(spell, bs)
        assert spell["critical_success"] == "No damage"
        assert spell["success"] == "Half damage"
        assert spell["failure"] == "Full damage"
        assert spell["critical_failure"] == "Double damage"

    def test_partial_results(self):
        spell = {}
        html = "<b>Success</b> You resist<br/><b>Failure</b> You take damage"
        bs = BeautifulSoup(html, "html.parser")
        extract_result_blocks(spell, bs)
        assert "critical_success" not in spell
        assert spell["success"] == "You resist"
        assert spell["failure"] == "You take damage"

    def test_a_spell_degree_is_modelled_like_any_other_degree(self):
        # spell.py calls extract_result_blocks directly too. "Half damage" and
        # "Double damage" carry no dice and correctly yield nothing; a degree
        # that names its own dice does.
        spell = {}
        bs = BeautifulSoup(
            "<b>Success</b> The creature takes 3d6 fire damage."
            "<br/><b>Failure</b> The creature takes 6d6 fire damage"
            " and 1d6 persistent fire damage.",
            "html.parser",
        )
        extract_result_blocks(spell, bs)
        effects = {e["degree"]: e for e in spell["degree_effects"]}
        assert sorted(effects) == ["failure", "success"]
        assert effects["success"]["damage"][0]["formula"] == "3d6"
        assert len(effects["failure"]["damage"]) == 2
        assert any(d.get("persistent") for d in effects["failure"]["damage"])

    def test_degree_effects_travel_with_the_degrees_into_spell_defense(self):
        # extract_result_blocks writes the degrees, and the modelling, onto the
        # spell; _build_spell_defense then moves the degrees into a
        # spell_defense object. Structure left behind on the spell is both
        # stranded and rejected by the schema.
        from pfsrd2.spell import _build_spell_defense

        spell = {
            "saving_throw": "basic Reflex",
            "critical_success": "No damage.",
            "success": "Half damage.",
            "failure": "The creature takes 6d6 fire damage.",
            "critical_failure": "Double damage.",
            "degree_effects": [
                {
                    "type": "stat_block_section",
                    "subtype": "degree_effect",
                    "degree": "failure",
                    "damage": [{"formula": "6d6"}],
                }
            ],
        }
        _build_spell_defense(spell)
        assert "degree_effects" not in spell
        assert spell["defense"]["degree_effects"][0]["degree"] == "failure"
        # All four degrees move, not just the ones a truncated list reaches:
        # result_keys drives both the has_results test and the move, so a
        # short list strands the tail on the spell and the schema rejects it.
        for degree in ("critical_success", "success", "failure", "critical_failure"):
            assert degree not in spell, f"{degree} stranded on the spell"
            assert degree in spell["defense"]

    def test_a_degree_without_dice_gets_no_effect(self):
        # The neighbouring fixture is "Half damage" / "Double damage" — real
        # published wording that names damage without naming any. Emitting an
        # effect for it would be an invented object.
        spell = {}
        bs = BeautifulSoup(
            "<b>Success</b> Half damage<br/><b>Failure</b> Full damage", "html.parser"
        )
        extract_result_blocks(spell, bs)
        assert "degree_effects" not in spell

    def test_non_result_bold_preserved(self):
        spell = {}
        html = "<b>Other Label</b> Some text<br/><b>Success</b> You win"
        bs = BeautifulSoup(html, "html.parser")
        extract_result_blocks(spell, bs)
        assert spell["success"] == "You win"
        assert "other_label" not in spell
        # Non-result bold should still be in the soup
        assert bs.find("b", string="Other Label")


# --- extract_heightened ---


class TestExtractHeightened:
    def test_breaks_around_each_entry_are_dropped(self):
        spell = {}
        extract_heightened(
            spell, "<b>Heightened (4th)</b> Two.<br/><br/><b>Heightened (6th)</b><br/>Three.<br/>"
        )
        assert [h["text"] for h in spell["heightened"]] == ["Two.", "Three."]

    def test_increment_heightened(self):
        spell = {}
        text = "<b>Heightened (+1)</b> Damage increases by 1d6"
        extract_heightened(spell, text)
        assert len(spell["heightened"]) == 1
        h = spell["heightened"][0]
        assert h["increment"] == 1
        assert h["text"] == "Damage increases by 1d6"

    def test_level_heightened(self):
        spell = {}
        text = "<b>Heightened (4th)</b> Target up to 4 creatures"
        extract_heightened(spell, text)
        assert spell["heightened"][0]["level"] == 4

    def test_amp_heightened(self):
        spell = {}
        text = "<b>Amp Heightened (+2)</b> Extra focus damage"
        extract_heightened(spell, text)
        h = spell["heightened"][0]
        assert h["amp"] is True
        assert h["increment"] == 2

    def test_multiple_heightened(self):
        spell = {}
        text = "<b>Heightened (+1)</b> More damage<br/><b>Heightened (4th)</b> Extra targets"
        extract_heightened(spell, text)
        assert len(spell["heightened"]) == 2

    def test_no_heightened(self):
        spell = {}
        text = "<b>Some other label</b> Not heightened"
        extract_heightened(spell, text)
        assert "heightened" not in spell


# --- find_spell ---


class TestSpellSources:
    def test_every_book_is_kept(self):
        # Spells 825 printed only Impossible Lands (PFSRD2-Parser-j2m4)
        html = (
            '<b>Source</b> <a href="Sources.aspx?ID=146"><i>Impossible Lands pg. 225</i></a>, '
            '<a href="Sources.aspx?ID=47"><i>Pathfinder #158: Sixty Feet Under pg. 79</i></a><br/>'
            "<b>Saving Throw</b> Fortitude<hr/>The creature falls."
        )
        spell = {
            "type": "stat_block_section",
            "subtype": "spell",
            "name": "X",
            "text": html,
            "sections": [],
        }
        spell_struct_pass({"name": "X", "sections": [spell]})
        assert [s["name"] for s in spell["sources"]] == [
            "Impossible Lands",
            "Pathfinder #158: Sixty Feet Under",
        ]
        assert spell["saving_throw"] == "Fortitude"

    def test_the_legacy_marker_and_outer_breaks_leave_the_text(self):
        html = (
            '<h3>Legacy Content</h3><b>Source</b> <a href="Sources.aspx?ID=146">'
            "<i>Impossible Lands pg. 225</i></a><hr/><br/>The creature falls.<br/>"
        )
        spell = {"type": "stat_block_section", "subtype": "spell", "name": "X", "text": html}
        struct = {"name": "X", "sections": [spell]}
        spell_struct_pass(struct)
        assert spell["text"] == "The creature falls."
        assert [s["name"] for s in struct["sections"]] == ["X", "Legacy Content"]

    @staticmethod
    def _body(body):
        html = f'<b>Source</b> <a href="Sources.aspx?ID=146"><i>X pg. 2</i></a><hr/>{body}'
        spell = {"type": "stat_block_section", "subtype": "spell", "name": "X", "text": html}
        spell_struct_pass({"name": "X", "sections": [spell]})
        return spell

    @pytest.mark.parametrize(
        "body",
        [
            # Tempest of Shades: paragraphs
            "Dead rise.<br/><br/><b>Arrive</b> <i>Vortex</i> Save.<br/><br/><b>Success</b> A.<br/>"
            "<b>Failure</b> B.<br/><br/><b>Depart</b> <i>Howl</i> Save.<br/><br/>"
            "<b>Success</b> C.<br/><b>Failure</b> D.",
            # Mad Monkeys: a list
            "Pick.<ul><li><b>Theft</b> They steal.</li><li><b>Din</b> Save.<br/><b>Success</b> A."
            "<br/><b>Failure</b> B.</li><li><b>Leaps</b> Save.<br/><b>Success</b> C.<br/>"
            "<b>Failure</b> D.</li></ul>",
            # Pyrotechnics: a list, one set a degree short
            "Pick.<ul><li><b>Fireworks</b> Save.<br/><b>Critical Success</b> A.<br/>"
            "<b>Success</b> B.</li><li><b>Smoke</b> Save.<br/><b>Success</b> C.</li></ul>",
        ],
    )
    def test_named_options_keep_their_degrees_in_the_text(self, body):
        spell = self._body(body)
        assert spell["text"] == body
        assert not spell.keys() & {*DEGREE_FIELDS, "degree_effects"}

    @pytest.mark.parametrize(
        "body",
        [
            "Save.<br/><b>Success</b> A.<br/><b>Success</b> B.",
            "Save.<br/><b>Success</b> A.<br/><b>Leaps</b> Save.<br/><b>Success</b> B.",
            "<b>Din</b> Save.<br/><b>Success</b> A.<br/><b>Leaps</b> Save.<br/><b>Success</b> B."
            "<br/><b>Success</b> C.",
            # a label is not an option's name
            "<b>Din</b> Save.<br/><b>Success</b> A.<br/><b>Special</b> Y.<br/><b>Success</b> B.",
            "<b>Din</b> Save.<br/><b>Success</b> A.<br/><b>Amp</b> Y.<br/><b>Success</b> B.",
            "<b>Din</b> Save.<br/><b>Success</b> A.<br/><b>Stage 1</b> Y.<br/><b>Success</b> B.",
            # nor is a table's heading
            "<b>Din</b> Save.<br/><b>Success</b> A.<br/><table><tr><td><b>Result</b></td></tr>"
            "</table><b>Success</b> B.",
            # nor is the bold above the label nearest the degrees
            "<b>Din</b> Save.<br/><b>Success</b> A.<br/><b>Leaps</b> Y.<br/><b>Special</b> Z.<br/>"
            "<b>Success</b> B.",
        ],
    )
    def test_a_repeated_degree_without_a_name_before_each_set_fails(self, body):
        with pytest.raises(AssertionError, match="'Success' is printed twice"):
            self._body(body)

    def test_an_option_with_an_empty_degree_fails(self):
        body = (
            "<b>Din</b> Save.<br/><b>Failure</b><br/><br/><b>Leaps</b> Save.<br/><b>Failure</b> B."
        )
        with pytest.raises(AssertionError, match="'Failure' "):
            self._body(body)

    def test_one_option_with_degrees_is_the_spells(self):
        spell = self._body("<b>Din</b> Save.<br/><b>Success</b> A.<br/><b>Failure</b> B.")
        assert (spell["success"], spell["failure"]) == ("A.", "B.")

    def test_a_spell_with_no_source_fails(self):
        spell = {"type": "stat_block_section", "subtype": "spell", "name": "X"}
        spell.update(text="<b>Saving Throw</b> Fortitude<hr/>Text", sections=[])
        with pytest.raises(AssertionError, match="No source found for spell"):
            spell_struct_pass({"name": "X", "sections": [spell]})


class TestFindSpell:
    def test_finds_spell_section(self):
        struct = {
            "sections": [
                {
                    "type": "stat_block_section",
                    "subtype": "spell",
                    "name": "Fireball",
                }
            ]
        }
        result = find_spell(struct)
        assert result is not None
        assert result["name"] == "Fireball"

    def test_returns_none_when_not_found(self):
        struct = {"sections": [{"type": "section", "name": "Description"}]}
        assert find_spell(struct) is None


# --- is_empty ---


class TestIsEmpty:
    def test_noneis_empty(self):
        assert is_empty(None) is True

    def test_empty_stringis_empty(self):
        assert is_empty("") is True

    def test_whitespace_stringis_empty(self):
        assert is_empty("   ") is True

    def test_empty_listis_empty(self):
        assert is_empty([]) is True

    def test_empty_dictis_empty(self):
        assert is_empty({}) is True

    def test_non_empty_string(self):
        assert is_empty("hello") is False

    def test_non_empty_list(self):
        assert is_empty([1]) is False

    def test_zero_is_not_empty(self):
        assert is_empty(0) is False

    def test_false_is_not_empty(self):
        assert is_empty(False) is False


# --- remove_empty_fields ---


class TestRemoveEmptyFields:
    def test_removes_none_values(self):
        obj = {"a": 1, "b": None}
        remove_empty_fields(obj)
        assert obj == {"a": 1}

    def test_removes_empty_strings(self):
        obj = {"a": "hello", "b": ""}
        remove_empty_fields(obj)
        assert obj == {"a": "hello"}

    def test_removes_whitespace_strings(self):
        obj = {"a": "hello", "b": "   "}
        remove_empty_fields(obj)
        assert obj == {"a": "hello"}

    def test_removes_empty_lists(self):
        obj = {"a": [1], "b": []}
        remove_empty_fields(obj)
        assert obj == {"a": [1]}

    def test_removes_empty_dicts(self):
        obj = {"a": {"x": 1}, "b": {}}
        remove_empty_fields(obj)
        assert obj == {"a": {"x": 1}}

    def test_recursive_cleanup(self):
        obj = {"a": {"nested": None, "keep": "yes"}}
        remove_empty_fields(obj)
        assert obj == {"a": {"keep": "yes"}}

    def test_preserves_zero_and_false(self):
        obj = {"a": 0, "b": False, "c": None}
        remove_empty_fields(obj)
        assert obj == {"a": 0, "b": False}

    def test_list_cleanup(self):
        obj = {"items": [{"a": 1}, {"b": None}]}
        remove_empty_fields(obj)
        assert obj == {"items": [{"a": 1}]}


class TestSplitOnHr:
    def test_before_extracts_content_before_hr(self):
        html = "before text<hr/>after text"
        bs = BeautifulSoup(html, "html.parser")
        result = split_on_hr(bs, before=True)
        assert result == "before text"
        assert bs.find("hr") is None

    def test_after_extracts_content_after_hr(self):
        html = "before text<hr/>after text"
        bs = BeautifulSoup(html, "html.parser")
        result = split_on_hr(bs, before=False)
        assert result == "after text"
        assert bs.find("hr") is None

    def test_no_hr_returns_none(self):
        html = "just text"
        bs = BeautifulSoup(html, "html.parser")
        result = split_on_hr(bs, before=True)
        assert result is None

    def test_multiple_hrs_splits_on_first(self):
        html = "part1<hr/>part2<hr/>part3"
        bs = BeautifulSoup(html, "html.parser")
        result = split_on_hr(bs, before=True)
        assert result == "part1"
        # Second hr should still be present
        assert bs.find("hr") is not None


class TestClassifyCastText:
    def test_timed_cast(self):
        cast_obj = {}
        _classify_cast_text(cast_obj, "1 minute", [])
        assert cast_obj["time"] == "1 minute"

    def test_note_cast(self):
        cast_obj = {}
        _classify_cast_text(cast_obj, "*(none printed)*", [])
        assert cast_obj["note"] == "*(none printed)*"

    def test_plain_text_components(self):
        cast_obj = {}
        components = []
        _classify_cast_text(cast_obj, "somatic, verbal", components)
        assert len(components) == 2
        assert components[0]["name"] == "somatic"
        assert components[1]["name"] == "verbal"

    def test_plain_text_with_existing_components_does_nothing(self):
        cast_obj = {}
        existing = [
            {"name": "somatic", "type": "stat_block_section", "subtype": "spell_cast_component"}
        ]
        _classify_cast_text(cast_obj, "somatic", existing)
        assert len(existing) == 1  # No duplicates added

    def test_empty_text_does_nothing(self):
        cast_obj = {}
        _classify_cast_text(cast_obj, "", [])
        assert "time" not in cast_obj
        assert "note" not in cast_obj


class TestTitleNormalization:
    def test_minor_words_lowercase_mid_title(self):
        assert normalize_title_case("Arms Of Nature") == "Arms of Nature"
        assert normalize_title_case("Show The Way") == "Show the Way"
        assert normalize_title_case("Bounty of The Sky") == "Bounty of the Sky"

    def test_first_and_last_words_untouched(self):
        assert normalize_title_case("The Four Hunters") == "The Four Hunters"
        assert normalize_title_case("Attacked From Within") == "Attacked from Within"

    def test_never_capitalizes(self):
        assert normalize_title_case("gale blast") == "gale blast"

    def test_phrase_start_after_punctuation_keeps_case(self):
        assert normalize_title_case("For Love, For Lightning") == "For Love, For Lightning"

    def test_strip_then_normalize_order(self):
        # trailing-conjunction strip runs first, so normalization sees the
        # final word positions ("Way" last, "The" mid)
        assert _clean_spell_name("Show The Way or") == "Show the Way"


def _span(title, glyph):
    return f"<span class='action' title='{title}'>[{glyph}]</span>"


class TestVariableActionSpells:
    """PFSRD2-Parser-7p7s: Heal's '[one-action] to [three-actions]' range and
    the per-variant glyphs in its body."""

    _TITLE = (
        "<h1 class='title'>Heal  "
        + _span("Single Action", "one-action")
        + "  to  "
        + _span("Three Actions", "three-actions")
        + " <span style='margin-left:auto; margin-right:0'>Spell 1</span></h1>"
    )

    def _body(self):
        soup = BeautifulSoup(f"<div id='main'>{self._TITLE}</div>", "html.parser")
        _content_filter(soup)
        h1 = soup.find("h1")
        body = "".join(str(n) for n in h1.next_siblings)
        variants = (
            "<br/>"
            + _span("Single Action", "one-action")
            + " The spell has a range of touch."
            + "<br/>"
            + _span("Two Actions", "two-actions")
            + " (concentrate) 30 feet."
        )
        return h1.get_text().strip() + " " + body + variants

    def test_range_survives_title_move(self):
        spell, struct = {"name": "Heal"}, {"name": "Heal"}
        bs = BeautifulSoup(self._body(), "html.parser")
        _extract_spell_name(bs, spell, struct)
        assert spell["action_type"]["name"] == "One to Three Actions"
        assert spell["name"] == "Heal"

    def test_variant_glyphs_stay_in_body(self):
        spell, struct = {"name": "Heal"}, {"name": "Heal"}
        bs = BeautifulSoup(self._body(), "html.parser")
        _extract_spell_name(bs, spell, struct)
        titles = [s["title"] for s in bs.find_all("span", class_="action")]
        assert titles == ["Single Action", "Two Actions"]

    def test_rank_badge_still_moved(self):
        soup = BeautifulSoup(f"<div id='main'>{self._TITLE}</div>", "html.parser")
        _content_filter(soup)
        assert soup.find("h1").get_text().strip() == "Heal"
        assert "Spell 1" in soup.find("div").get_text()

    def test_granted_reaction_is_not_the_cast(self):
        """Ocular Overload casts in 10 minutes and grants a reaction; the
        reaction's [@] in the body used to become cast.action_type."""
        spell, struct = {"name": "Ocular Overload"}, {"name": "Ocular Overload"}
        body = (
            "Ocular Overload <span class='trait'><a>Uncommon</a></span><br/>"
            "<b>Overload Vision</b> " + _span("Reaction", "reaction") + " (concentrate)"
        )
        bs = BeautifulSoup(body, "html.parser")
        _extract_spell_name(bs, spell, struct)
        assert "action_type" not in spell
        assert bs.find("span", class_="action")["title"] == "Reaction"

    def test_body_action_after_another_tag_is_not_the_cast(self):
        """Only a leading tag can be the cast; here the first tag is <br/>."""
        spell, struct = {"name": "Ocular Overload"}, {"name": "Ocular Overload"}
        body = "Ocular Overload <br/><b>Overload Vision</b> " + _span("Reaction", "reaction")
        _extract_spell_name(BeautifulSoup(body, "html.parser"), spell, struct)
        assert "action_type" not in spell


def _title_soup(*parts):
    """<div id=main><h1 class=title>Name <parts></h1></div>; strings stay text, tuples become spans."""
    inner = "".join(p if isinstance(p, str) else _span(*p) for p in parts)
    return BeautifulSoup(
        f"<div id='main'><h1 class='title'>Name  {inner}</h1></div>", "html.parser"
    )


def _cast_action(*parts):
    soup = _title_soup(*parts)
    _content_filter(soup)
    h1 = soup.find("h1")
    body = h1.get_text().strip() + " " + "".join(str(n) for n in h1.next_siblings)
    spell, struct = {"name": "Name"}, {"name": "Name"}
    _extract_spell_name(BeautifulSoup(body, "html.parser"), spell, struct)
    return spell["action_type"]["name"]


class TestTitleActionRanges:
    def test_or(self):
        assert (
            _cast_action(("Two Actions", "two-actions"), " or ", ("Three Actions", "three-actions"))
            == "Two or Three Actions"
        )

    def test_or_more(self):
        assert _cast_action(("Single Action", "one-action"), "  or more ") == "One Action or more"

    def test_bare_or_is_not_a_range(self):
        """ "or" with no second span is title text, not part of the action."""
        assert _cast_action(("Single Action", "one-action"), " or ") == "One Action"

    def test_no_action_spans(self):
        soup = BeautifulSoup(
            "<div id='main'><h1 class='title'>Fireball "
            "<span style='margin-left:auto; margin-right:0'>Spell 3</span></h1></div>",
            "html.parser",
        )
        _content_filter(soup)
        assert soup.find("h1").get_text().strip() == "Fireball"
        assert "Spell 3" in soup.find("div").get_text()

    def test_span_outside_the_run_fails(self):
        soup = _title_soup(("Single Action", "one-action"), " foo ", ("Two Actions", "two-actions"))
        with pytest.raises(AssertionError, match="outside the title's action run"):
            _content_filter(soup)

    def test_unparsed_range_fails(self):
        """A run extract_action_type only partly reads ("[#] to [###] or more")."""
        bs = BeautifulSoup(
            "Name "
            + _span("Single Action", "one-action")
            + " to "
            + _span("Three Actions", "three-actions")
            + " or more",
            "html.parser",
        )
        with pytest.raises(AssertionError, match="unparsed text"):
            _extract_spell_name(bs, {"name": "Name"}, {"name": "Name"})


def test_link_pass_collects_links_from_every_place_a_spell_has_them():
    link = '<a href="Traits.aspx?ID=1" game-obj="Traits" aonid="1">fire</a>'
    defense = {"failure": link}
    heightened = {"text": link}
    form = {"text": link}
    nested = {"text": link}
    section = {
        "subtype": "spell",
        "name": link,
        "text": link,
        "defense": defense,
        "heightened": [heightened],
        "deity_forms": [form],
        "sections": [nested],
    }
    spell_link_pass({"sections": [section]})
    assert (section["name"], section["text"], defense["failure"]) == ("fire", "fire", "fire")
    assert (heightened["text"], form["text"], nested["text"]) == ("fire", "fire", "fire")
    places = (section, defense, heightened, form, nested)
    assert [len(d["links"]) for d in places] == [2, 1, 1, 1, 1]


def test_link_pass_keeps_action_spans():
    """Body action spans survive the link pass, so markdown renders [#]/[##]."""
    text = "<br/>" + _span("Two Actions", "two-actions") + " (concentrate) 30 feet."
    heightened = {"text": text}
    section = {"subtype": "spell", "name": "Heal", "text": text, "heightened": [heightened]}
    spell_link_pass({"sections": [section]})
    for entry in (section, heightened):
        assert BeautifulSoup(entry["text"], "html.parser").find("span", class_="action")


def test_current_markup_degrees_reach_the_defense():
    """Spell 2955 (Curse of Verse) writes its degrees in AoN's div.dos markup;
    the content filter rewrites them so extract_result_blocks finds all four."""
    entries = "".join(
        f'<div class="dos-entry"><span class="dos-name">{n}</span>{t}</div>'
        for n, t in (
            ("Critical Success", "Unaffected."),
            ("Success", "Rhymes for 1 round."),
            ("Failure", "Rhymes for 1 hour."),
            ("Critical Failure", "Rhymes forever."),
        )
    )
    soup = BeautifulSoup(
        f'<div id="main"><h1 class="title">Curse of Verse</h1>'
        f'Will save.<div class="dos">{entries}</div></div>',
        "html.parser",
    )
    _content_filter(soup)
    section = {}
    extract_result_blocks(section, soup.find(id="main"))
    assert section == {
        "critical_success": "Unaffected.",
        "success": "Rhymes for 1 round.",
        "failure": "Rhymes for 1 hour.",
        "critical_failure": "Rhymes forever.",
    }
