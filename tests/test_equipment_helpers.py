"""Unit tests for equipment.py helper functions."""

import pytest
from bs4 import BeautifulSoup

from pfsrd2.equipment import (
    ABILITY_FIELD_NAMES,
    DEFAULT_FIELD_DESTINATIONS,
    EQUIPMENT_TYPES,
    _clean_activation_cruft_from_text,
    _clean_description_newlines,
    _collapse_br_runs,
    _collect_bold_field_values,
    _collect_equipment_ability_content,
    _collect_front_matter_action_spans,
    _collect_siblings_until,
    _deduplicate_links_across_abilities,
    _detect_and_remove_actions,
    _extract_ability_fields,
    _extract_action_type_from_spans,
    _extract_activation_traits_from_parens,
    _extract_affliction,
    _extract_inline_intelligent_item,
    _extract_save_outcomes,
    _extract_usage_modifiers,
    _find_ability_bolds,
    _has_affliction_pattern,
    _merge_links_dedup,
    _normalize_activate_to_ability,
    _normalize_bulk,
    _parse_activation_content,
    _parse_activation_types,
    _parse_named_activation,
    _parse_variant_name_and_level,
    _process_activate_content,
    _resolve_action_name,
    _should_exclude_link,
    _split_compound_bulk,
    normalize_equipment_fields,
    normalize_shield_fields,
    normalize_siege_weapon_fields,
    populate_equipment_buckets_pass,
)
from universal.utils import handle_trait_value


class TestExtractAbilityFields:
    """Tests for _extract_ability_fields helper."""

    def test_extracts_frequency(self):
        """Should extract Frequency field."""
        html = "<b>Activate</b> command; <b>Frequency</b> once per day"
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _extract_ability_fields(soup, ability)

        assert ability["frequency"] == "once per day"

    def test_extracts_trigger(self):
        """Should extract Trigger field."""
        html = "<b>Activate</b> reaction; <b>Trigger</b> you are hit by an attack"
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _extract_ability_fields(soup, ability)

        assert ability["trigger"] == "you are hit by an attack"

    def test_extracts_effect(self):
        """Should extract Effect field."""
        html = "<b>Activate</b> command; <b>Effect</b> The gem glows brightly."
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _extract_ability_fields(soup, ability)

        assert ability["effect"] == "The gem glows brightly."

    def test_extracts_requirements_as_requirement(self):
        """Should extract Requirements field as 'requirement' key."""
        html = "<b>Activate</b> command; <b>Requirements</b> You are holding the item"
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _extract_ability_fields(soup, ability)

        assert ability["requirement"] == "You are holding the item"

    def test_extracts_multiple_fields(self):
        """Should extract multiple fields from same ability."""
        html = (
            "<b>Activate</b> command; "
            "<b>Frequency</b> once per day; "
            "<b>Trigger</b> you see an enemy; "
            "<b>Effect</b> You strike fear."
        )
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _extract_ability_fields(soup, ability)

        assert ability["frequency"] == "once per day"
        assert ability["trigger"] == "you see an enemy"
        assert ability["effect"] == "You strike fear."

    def test_cleans_leading_semicolons(self):
        """Should remove leading semicolons from values."""
        html = "<b>Activate</b> command; <b>Frequency</b>; once per day"
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _extract_ability_fields(soup, ability)

        assert ability["frequency"] == "once per day"

    def test_extracts_links(self):
        """Should extract links from field values."""
        html = (
            "<b>Activate</b> command; "
            '<b>Effect</b> Cast <a href="Spells.aspx?ID=123" game-obj="Spells">fireball</a>.'
        )
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _extract_ability_fields(soup, ability)

        assert "links" in ability
        assert len(ability["links"]) == 1
        assert ability["links"][0]["name"] == "fireball"

    def test_no_fields_present(self):
        """Should handle HTML with no extractable fields."""
        html = "<b>Activate</b> command"
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _extract_ability_fields(soup, ability)

        assert "frequency" not in ability
        assert "trigger" not in ability
        assert "effect" not in ability
        assert "requirement" not in ability


class TestParseNamedActivation:
    """Tests for _parse_named_activation helper."""

    def test_detects_em_dash_named_activation(self):
        """Should detect named activation with em-dash prefix."""
        html = "<b>—Dim Sight</b>"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        ability_name, next_sib = _parse_named_activation(bold)

        assert ability_name == "Dim Sight"

    def test_detects_en_dash_named_activation(self):
        """Should detect named activation with en-dash prefix."""
        html = "<b>–Power Strike</b>"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        ability_name, next_sib = _parse_named_activation(bold)

        assert ability_name == "Power Strike"

    def test_detects_hyphen_named_activation(self):
        """Should detect named activation with regular hyphen prefix."""
        html = "<b>-Quick Draw</b>"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        ability_name, next_sib = _parse_named_activation(bold)

        assert ability_name == "Quick Draw"

    def test_returns_none_for_non_named(self):
        """Should return None for bold tags without dash prefix."""
        html = "<b>Frequency</b>"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        ability_name, next_sib = _parse_named_activation(bold)

        assert ability_name is None
        assert next_sib == bold

    def test_returns_none_for_non_tag(self):
        """Should return None for non-Tag elements."""
        soup = BeautifulSoup("plain text", "html.parser")
        text_node = soup.string

        ability_name, next_sib = _parse_named_activation(text_node)

        assert ability_name is None

    def test_returns_none_for_empty_bold(self):
        """Should return None for empty bold tag."""
        html = "<b></b>"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        ability_name, next_sib = _parse_named_activation(bold)

        assert ability_name is None

    def test_returns_next_sibling(self):
        """Should return next sibling when named activation detected."""
        html = "<b>—Named</b> following content"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        ability_name, next_sib = _parse_named_activation(bold)

        assert ability_name == "Named"
        assert next_sib is not None
        assert "following" in str(next_sib)

    def test_strips_whitespace_from_name(self):
        """Should strip whitespace from extracted name."""
        html = "<b>—  Spaced Name  </b>"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        ability_name, next_sib = _parse_named_activation(bold)

        assert ability_name == "Spaced Name"


class TestParseActivationContent:
    """Tests for _parse_activation_content helper."""

    def test_extracts_simple_activation_type(self):
        """Should extract simple activation type without parentheses (lowercased)."""
        ability = {}

        _parse_activation_content("Interact", ability)

        assert "activation_types" in ability
        assert len(ability["activation_types"]) == 1
        assert ability["activation_types"][0]["value"] == "interact"  # lowercased

    def test_extracts_multiple_activation_types(self):
        """Should extract comma-separated activation types (lowercased)."""
        ability = {}

        _parse_activation_content("command, Interact", ability)

        assert len(ability["activation_types"]) == 2
        values = [at["value"] for at in ability["activation_types"]]
        assert "command" in values
        assert "interact" in values  # lowercased

    def test_extracts_traits_from_parentheses(self):
        """Should extract traits from parentheses when linked."""
        html = 'command (<a href="Traits.aspx?ID=1" game-obj="Traits">manipulate</a>)'
        ability = {}

        _parse_activation_content(html, ability)

        assert "traits" in ability
        assert len(ability["traits"]) == 1
        assert ability["traits"][0]["name"] == "manipulate"

    def test_activation_before_parentheses(self):
        """Should use text before parentheses as activation type (lowercased)."""
        html = 'Interact (<a href="Traits.aspx?ID=1" game-obj="Traits">manipulate</a>)'
        ability = {}

        _parse_activation_content(html, ability)

        assert ability["activation_types"][0]["value"] == "interact"  # lowercased

    def test_non_trait_links_added_to_links(self):
        """Should add non-trait links from within parentheses to the ability's links array."""
        html = 'command (<a href="Spells.aspx?ID=123" game-obj="Spells">fireball</a>)'
        ability = {}

        _parse_activation_content(html, ability)

        assert "links" in ability
        assert len(ability["links"]) == 1
        assert ability["links"][0]["name"] == "fireball"
        assert "activation_types" in ability
        assert ability["activation_types"][0]["value"] == "command"

    def test_returns_trait_links_converted_count(self):
        """Should return count of trait links converted."""
        html = 'command (<a href="Traits.aspx?ID=1" game-obj="Traits">manipulate</a>)'
        ability = {}

        count = _parse_activation_content(html, ability)

        assert count == 1

    def test_activation_type_objects_have_correct_structure(self):
        """Should create activation_type objects with correct structure."""
        ability = {}

        _parse_activation_content("command", ability)

        at = ability["activation_types"][0]
        assert at["type"] == "stat_block_section"
        assert at["subtype"] == "activation_type"
        assert at["value"] == "command"


class TestParseActivationTypes:
    """Tests for _parse_activation_types helper."""

    def test_empty_string_returns_empty_list(self):
        """Should return empty list for empty string."""
        result = _parse_activation_types("")

        assert result == []

    def test_none_returns_empty_list(self):
        """Should return empty list for None input."""
        result = _parse_activation_types(None)

        assert result == []

    def test_single_value(self):
        """Should parse single activation type."""
        result = _parse_activation_types("command")

        assert len(result) == 1
        assert result[0]["value"] == "command"

    def test_comma_separated_values(self):
        """Should parse comma-separated activation types and lowercase them."""
        result = _parse_activation_types("command, Interact")

        assert len(result) == 2
        values = [at["value"] for at in result]
        assert "command" in values
        assert "interact" in values  # lowercased

    def test_semicolon_separated_values(self):
        """Should parse semicolon-separated activation types and lowercase them."""
        result = _parse_activation_types("command; Interact")

        assert len(result) == 2
        values = [at["value"] for at in result]
        assert "command" in values
        assert "interact" in values  # lowercased

    def test_preserves_parentheses(self):
        """Should preserve text within parentheses when splitting, but lowercase."""
        result = _parse_activation_types("Cast a Spell (arcane, divine)")

        # Should be single value because parentheses protect the comma
        assert len(result) == 1
        assert result[0]["value"] == "cast a spell (arcane, divine)"  # lowercased

    def test_strips_whitespace(self):
        """Should strip whitespace from values and lowercase them."""
        result = _parse_activation_types("  command  ,  Interact  ")

        assert len(result) == 2
        assert result[0]["value"] == "command"
        assert result[1]["value"] == "interact"  # lowercased

    def test_filters_empty_values(self):
        """Should filter out empty values."""
        result = _parse_activation_types("command, , Interact")

        assert len(result) == 2
        values = [at["value"] for at in result]
        assert "" not in values

    def test_correct_object_structure(self):
        """Should create objects with correct structure."""
        result = _parse_activation_types("command")

        assert result[0]["type"] == "stat_block_section"
        assert result[0]["subtype"] == "activation_type"
        assert "value" in result[0]


class TestHasAfflictionPattern:
    """Tests for _has_affliction_pattern helper."""

    def test_detects_saving_throw_with_stage(self):
        """Should detect affliction pattern with Saving Throw + Stage."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; <b>Stage 1</b> stupefied 1 (1 hour)"
        soup = BeautifulSoup(html, "html.parser")

        assert _has_affliction_pattern(soup) is True

    def test_detects_saving_throw_with_maximum_duration(self):
        """Should detect affliction pattern with Saving Throw + Maximum Duration."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; <b>Maximum Duration</b> 8 hours"
        soup = BeautifulSoup(html, "html.parser")

        assert _has_affliction_pattern(soup) is True

    def test_detects_saving_throw_with_onset(self):
        """Should detect affliction pattern with Saving Throw + Onset."""
        html = "<b>Saving Throw</b> DC 33 Fortitude; <b>Onset</b> 1 minute"
        soup = BeautifulSoup(html, "html.parser")

        assert _has_affliction_pattern(soup) is True

    def test_detects_stage_only_without_saving_throw(self):
        """Should detect stage-only pattern (no Saving Throw) as affliction."""
        html = "<b>Stage 1</b> stupefied 1 (1 hour); <b>Stage 2</b> stupefied 2 (1 hour)"
        soup = BeautifulSoup(html, "html.parser")

        assert _has_affliction_pattern(soup) is True

    def test_returns_false_saving_throw_without_followup(self):
        """Should return False when Saving Throw has no stage/duration/onset."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; <b>Effect</b> something"
        soup = BeautifulSoup(html, "html.parser")

        assert _has_affliction_pattern(soup) is False

    def test_returns_false_for_empty_soup(self):
        """Should return False for empty soup."""
        soup = BeautifulSoup("", "html.parser")

        assert _has_affliction_pattern(soup) is False

    def test_detects_stage_with_saving_throw_in_plain_text(self):
        """Stage-only detection should still trigger even if Saving Throw is plain text."""
        html = "Saving Throw DC 20 Fortitude; <b>Stage 1</b> effect"
        soup = BeautifulSoup(html, "html.parser")

        # Stage bold is present, so stage-only pattern is detected
        assert _has_affliction_pattern(soup) is True

    def test_detects_with_narrative_text_before(self):
        """Should detect affliction even with narrative text before it."""
        html = (
            "This drug is highly addictive.<br/>"
            "<b>Saving Throw</b> DC 20 Fortitude; "
            "<b>Maximum Duration</b> 8 hours; "
            "<b>Stage 1</b> effect (1 hour)"
        )
        soup = BeautifulSoup(html, "html.parser")

        assert _has_affliction_pattern(soup) is True


class TestExtractAffliction:
    """Tests for _extract_affliction helper."""

    def test_returns_none_when_no_saving_throw(self):
        """Should return (None, []) when no Saving Throw tag."""
        html = "<b>Effect</b> something happens"
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert affliction is None

    def test_parses_saving_throw(self):
        """Should parse saving throw DC and type."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; <b>Stage 1</b> effect (1 hour)"
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert affliction["saving_throw"]["dc"] == 20
        assert affliction["saving_throw"]["save_type"] == "Fort"

    def test_parses_maximum_duration(self):
        """Should parse Maximum Duration field."""
        html = (
            "<b>Saving Throw</b> DC 20 Fortitude; "
            "<b>Maximum Duration</b> 8 hours; "
            "<b>Stage 1</b> effect (1 hour)"
        )
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert affliction["maximum_duration"] == "8 hours"

    def test_parses_onset(self):
        """Should parse Onset field."""
        html = (
            "<b>Saving Throw</b> DC 33 Fortitude; "
            "<b>Onset</b> 1 minute; "
            "<b>Maximum Duration</b> 6 minutes; "
            "<b>Stage 1</b> dazzled (1 minute)"
        )
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert affliction["onset"] == "1 minute"

    def test_parses_single_stage(self):
        """Should parse a single stage."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; <b>Stage 1</b> stupefied 1 (1 hour)"
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert len(affliction["stages"]) == 1
        assert affliction["stages"][0]["name"] == "Stage 1"
        assert affliction["stages"][0]["text"] == "stupefied 1 (1 hour)"

    def test_parses_multiple_stages(self):
        """Should parse multiple stages."""
        html = (
            "<b>Saving Throw</b> DC 20 Fortitude; "
            "<b>Maximum Duration</b> 6 hours; "
            "<b>Stage 1</b> flat-footed (1 round); "
            "<b>Stage 2</b> slowed 2 and flat-footed (1 round); "
            "<b>Stage 3</b> unconscious (1 round); "
            "<b>Stage 4</b> unconscious (1 round)"
        )
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert len(affliction["stages"]) == 4
        assert affliction["stages"][0]["name"] == "Stage 1"
        assert affliction["stages"][3]["name"] == "Stage 4"

    def test_stage_objects_have_correct_structure(self):
        """Should create stage objects with correct type/subtype."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; <b>Stage 1</b> effect (1 hour)"
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        stage = affliction["stages"][0]
        assert stage["type"] == "stat_block_section"
        assert stage["subtype"] == "affliction_stage"

    def test_affliction_has_correct_structure(self):
        """Should create affliction object with correct type/subtype/name."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; <b>Stage 1</b> effect (1 hour)"
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Demon Dust")

        assert affliction["type"] == "stat_block_section"
        assert affliction["subtype"] == "affliction"
        assert affliction["name"] == "Demon Dust"

    def test_extracts_links(self):
        """Should extract links from affliction HTML."""
        html = (
            "<b>Saving Throw</b> DC 20 Fortitude; "
            '<b>Stage 1</b> <a href="Conditions.aspx?ID=37" game-obj="Conditions">stupefied 1</a> (1 hour)'
        )
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert [link["name"] for link in affliction["links"]] == ["stupefied 1"]

    def test_no_links_key_when_no_links(self):
        """Should not add links key when no links present."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; <b>Stage 1</b> stupefied 1 (1 hour)"
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert "links" not in affliction

    def test_removes_affliction_nodes_from_soup(self):
        """Should remove affliction nodes from desc_soup after extraction."""
        html = (
            "This drug is addictive.<br/>"
            "<b>Saving Throw</b> DC 20 Fortitude; "
            "<b>Stage 1</b> stupefied 1 (1 hour)"
        )
        soup = BeautifulSoup(html, "html.parser")

        _extract_affliction(soup, "Test Item")

        remaining = soup.get_text().strip()
        assert "Saving Throw" not in remaining
        assert "Stage 1" not in remaining
        assert "addictive" in remaining

    def test_removes_preceding_br_tags(self):
        """Should remove <br> tags between narrative and affliction."""
        html = (
            "Narrative text.<br/><br/>"
            "<b>Saving Throw</b> DC 20 Fortitude; "
            "<b>Stage 1</b> effect (1 hour)"
        )
        soup = BeautifulSoup(html, "html.parser")

        _extract_affliction(soup, "Test Item")

        assert soup.find("br") is None

    def test_normalizes_whitespace_in_stages(self):
        """Should collapse whitespace and fix spaces before punctuation."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; " "<b>Stage 1</b> stupefied\n1 (1\nhour)"
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert affliction["stages"][0]["text"] == "stupefied 1 (1 hour)"

    def test_parses_effect_field(self):
        """Should parse Effect field."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; " "<b>Effect</b> The target is dazed"
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Test Item")

        assert affliction["effect"] == "The target is dazed"

    def test_full_affliction_with_all_fields(self):
        """Should correctly parse a complete affliction with all fields."""
        html = (
            "<b>Saving Throw</b> DC 33 Fortitude; "
            "<b>Onset</b> 1 minute; "
            "<b>Maximum Duration</b> 6 minutes; "
            '<b>Stage 1</b> <a href="Conditions.aspx?ID=12" game-obj="Conditions">dazzled</a> (1 minute); '
            '<b>Stage 2</b> <a href="Conditions.aspx?ID=15" game-obj="Conditions">drained 1</a> (1 minute); '
            '<b>Stage 3</b> <a href="Conditions.aspx?ID=15" game-obj="Conditions">drained 2</a> (1 minute)'
        )
        soup = BeautifulSoup(html, "html.parser")

        affliction = _extract_affliction(soup, "Spectral Nightshade")

        assert affliction["name"] == "Spectral Nightshade"
        assert affliction["saving_throw"]["dc"] == 33
        assert affliction["onset"] == "1 minute"
        assert affliction["maximum_duration"] == "6 minutes"
        assert len(affliction["stages"]) == 3
        assert affliction["stages"][0]["text"] == "dazzled (1 minute)"
        assert affliction["stages"][1]["text"] == "drained 1 (1 minute)"
        assert len(affliction["links"]) == 3

    @staticmethod
    def _parse(html):
        return _extract_affliction(BeautifulSoup(html, "html.parser"), "Test Item")

    def test_semicolon_inside_a_stage_stays_in_it(self):
        affliction = self._parse(
            "<b>Saving Throw</b> DC 19 Fortitude; "
            "<b>Stage 1</b> unconscious (1 hour; the creature dreams); "
            "<b>Stage 2</b> blinded (2d6 hours); stage 2 is an incapacitation effect"
        )

        assert [s["text"] for s in affliction["stages"]] == [
            "unconscious (1 hour; the creature dreams)",
            "blinded (2d6 hours); stage 2 is an incapacitation effect",
        ]
        assert "text" not in affliction

    def test_stage_without_a_semicolon_before_it(self):
        affliction = self._parse(
            "<b>Saving Throw</b> DC 45 Fortitude; "
            "<b>Stage 1</b> doomed 2 (1 round) <b>Stage 2</b> doomed 3 (1 round)"
        )

        assert [s["text"] for s in affliction["stages"]] == [
            "doomed 2 (1 round)",
            "doomed 3 (1 round)",
        ]

    def test_stages_between_rules_and_purging(self):
        affliction = self._parse(
            "<b>Stage 1 (1 Week)</b> You are doomed 1; you shun light.<br/>If you die, you burn."
            "<hr/><b>Stage 2</b> You die.<hr/><b>Purging</b> Find a phoenix; slay it."
        )

        assert [(s["name"], s["text"]) for s in affliction["stages"]] == [
            ("Stage 1 (1 Week)", "You are doomed 1; you shun light. If you die, you burn."),
            ("Stage 2", "You die."),
        ]
        assert affliction["text"] == "Find a phoenix; slay it."

    @pytest.mark.parametrize(
        "after, message",
        [
            ("; Stage 2 paralyzed (1 round)", "unbolded 'Stage 2' in Stage 1"),
            (";Stage 2 paralyzed (1 round)", "unbolded 'Stage 2' in Stage 1"),
            (" Stage 2 paralyzed (1 round)", "unbolded 'Stage 2' in Stage 1"),
            ("; Maximum Duration 4 hours", "unbolded 'Maximum Duration' in Stage 1"),
            ("; Onset 1 hour", "unbolded 'Onset' in Stage 1"),
            ("; Saving Throw DC 20 Will", "unbolded 'Saving Throw' in Stage 1"),
            ("; <b>Onset 1</b> hour", "unknown affliction label 'Onset 1'"),
            ("<b>; Stage 2</b> slowed 1", "unknown affliction label '; Stage 2'"),
            ("; <b>Onset</b> 1 hour; <b>Onset</b> 1 day", "repeated affliction label"),
            ("; <b>Stage 1</b> slowed 2 (1 round)", "repeated affliction label"),
            (". Stage 2 slowed 2", "unbolded 'Stage 2'"),
            ("; Stages 2–5 slowed 2", "unbolded 'Stages 2'"),
            ("; Level 11", "unbolded 'Level 1'"),
            ("; Effect You sleep.", "unbolded 'Effect'"),
            ("; Purging You can eat", "unbolded 'Purging'"),
            (
                " <b>Activate</b> Interact; <b>Effect</b> Go.<br/><b>Craft Requirements</b> a fang",
                "unknown affliction label 'Craft Requirements'",
            ),
        ],
    )
    def test_misprinted_label_fails(self, after, message):
        with pytest.raises(AssertionError, match=f"Test Item: {message}"):
            self._parse(
                f"<b>Saving Throw</b> DC 20 Fortitude; <b>Stage 1</b> slowed 1 (1 round){after}"
            )

    @pytest.mark.parametrize("label", ["Onset", "Maximum Duration"])
    def test_unbolded_saving_throw_fails(self, label):
        with pytest.raises(AssertionError, match=f"'{label}'.*above the start"):
            self._parse(
                "Toxin.<br/> Saving Throw DC 18 Fortitude; "
                f"<b>{label.replace(' ', chr(10))}</b> 5 minutes; "
                "<b>Stage 1</b> sickened 1 (1 minute)"
            )

    def test_label_inside_another_tag_fails(self):
        with pytest.raises(AssertionError, match="Test Item: bold label .'Stage 2'. inside"):
            self._parse(
                "<b>Saving Throw</b> DC 20 Will; <b>Stage 1</b> slowed 1; <i><b>Stage 2</b></i> dead"
            )

    @pytest.mark.parametrize("rule", ["<br/>", "<hr/>"])
    def test_a_break_inside_a_stage_keeps_the_words_apart(self, rule):
        affliction = self._parse(f"<b>Stage 1</b> slowed 1{rule}You may rest.")

        assert affliction["stages"][0]["text"] == "slowed 1 You may rest."

    def test_markup_and_line_breaks_leave_plain_text(self):
        affliction = self._parse(
            "<b>Saving\nThrow</b> DC 20 <i>Fortitude</i><br/><b>Stage\n1</b> <i>slowed</i> 1"
        )

        assert affliction["saving_throw"]["text"] == "DC 20 Fortitude"
        assert affliction["stages"][0]["name"] == "Stage 1"
        assert affliction["stages"][0]["text"] == "slowed 1"

    def test_level_is_a_number(self):
        affliction = self._parse(
            "<b>Saving Throw</b> DC 30 Fortitude; <b>Level</b> 11; <b>Stage 1</b> enfeebled 2"
        )

        assert affliction["level"] == 11

    def test_activation_inside_a_stage(self):
        html = (
            "<b>Stage 1 (8 Days)</b> You have the following activation.<br/><br/>"
            '<b>Activate</b> <span class="action" title="Single Action">[one-action]</span> or '
            '<span class="action" title="Two Actions">[two-actions]</span> '
            '(<a game-obj="Traits" aonid="561">concentrate</a>); <b>Frequency</b> once per hour; '
            "<b>Effect</b> You teleport up to 30 feet; with 2 actions, 60 feet.<hr/>"
            "<b>Stage 2</b> You die."
        )

        affliction = _extract_affliction(BeautifulSoup(html, "html.parser"), "Wisp")

        first, second = affliction["stages"]
        assert first["text"] == "You have the following activation."
        (activation,) = first["abilities"]
        assert activation["action_type"]["name"] == "One or Two Actions"
        assert activation["frequency"] == "once per hour"
        assert activation["effect"] == "You teleport up to 30 feet; with 2 actions, 60 feet."
        assert [t["name"].lower() for t in activation["traits"]] == ["concentrate"]
        assert (second["name"], second["text"]) == ("Stage 2", "You die.")
        assert "abilities" not in second
        assert "links" not in affliction

    @pytest.mark.parametrize(
        "html",
        [
            "<b>Saving Throw</b> DC 20 Will; <b>Activate</b> Interact; <b>Stage 1</b> dazed",
            "<b>Stage 1</b> dazed<hr/><b>Purging</b> Rest. <b>Activate</b> Interact",
            "<b>Stage 1</b> dazed; <b>Maximum Duration</b> 4 days; <b>Activate</b> Interact",
        ],
    )
    def test_activation_outside_a_stage_fails(self, html):
        with pytest.raises(AssertionError, match="Test Item: Activate outside a stage"):
            self._parse(html)

    def test_a_field_printed_twice_in_one_activation_fails(self):
        activation = "<b>Activate</b> Interact; <b>Effect</b> You go."
        assert self._parse(f"<b>Stage 1</b> dazed {activation}<br/>{activation}")
        with pytest.raises(AssertionError, match="Test Item: Effect twice in one Activate"):
            self._parse(f"<b>Stage 1</b> dazed {activation}<hr/><b>Effect</b> You stay.")

    def test_prose_may_name_a_stage(self):
        affliction = self._parse(
            "<b>Saving Throw</b> DC 29 Fortitude; "
            "<b>Stage 1</b> asleep (1 hour; if you wake before reaching Stage 3, you forget)"
        )

        assert affliction["stages"][0]["text"].endswith("before reaching Stage 3, you forget)")


class TestExtractActivationTraitsFromParens:
    """Tests for _extract_activation_traits_from_parens shared helper."""

    def test_no_parentheses_returns_full_text(self):
        """Should return empty traits and full text when no parentheses."""
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command", [{"name": "Fire", "game-obj": "Traits"}]
        )

        assert traits == []
        assert text_before == "command"
        assert len(other_links) == 1
        assert count == 0

    def test_extracts_linked_trait(self):
        """Should extract linked trait from parentheses."""
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (manipulate)", [{"name": "manipulate", "game-obj": "Traits"}]
        )

        assert len(traits) == 1
        assert traits[0]["name"] == "manipulate"
        assert text_before == "command"
        assert other_links == []
        assert count == 1

    def test_extracts_multiple_linked_traits(self):
        """Should extract multiple linked traits."""
        trait_links = [
            {"name": "manipulate", "game-obj": "Traits"},
            {"name": "divine", "game-obj": "Traits"},
        ]
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (manipulate, divine)", trait_links
        )

        assert len(traits) == 2
        assert text_before == "command"
        assert count == 2

    def test_unlinked_text_ignored_by_default(self):
        """Should not treat unlinked text as traits by default."""
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (magical)", []
        )

        assert traits == []
        assert text_before == "command"
        assert count == 0

    def test_unlinked_text_included_when_flag_set(self):
        """Should include unlinked text as traits when include_unlinked_traits=True."""
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (magical)", [], include_unlinked_traits=True
        )

        assert len(traits) == 1
        assert traits[0]["name"] == "magical"
        assert text_before == "command"
        assert count == 0  # No links converted, just unlinked text

    def test_non_matching_trait_link_goes_to_other(self):
        """Trait links not found in parens should go to other_links."""
        trait_links = [
            {"name": "manipulate", "game-obj": "Traits"},
            {"name": "fire", "game-obj": "Traits"},
        ]
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (manipulate)", trait_links
        )

        assert len(traits) == 1
        assert len(other_links) == 1
        assert other_links[0]["name"] == "fire"
        assert count == 1

    def test_case_insensitive_matching(self):
        """Should match trait names case-insensitively."""
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (Manipulate)", [{"name": "manipulate", "game-obj": "Traits"}]
        )

        assert len(traits) == 1
        assert count == 1

    def test_malformed_parens_returns_full_text(self):
        """Should handle malformed parentheses gracefully."""
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (oops", [{"name": "oops", "game-obj": "Traits"}]
        )

        # paren_end < paren_start, so should return full text
        assert traits == []
        assert text_before == "command (oops"
        assert count == 0

    def test_does_not_mutate_input_list(self):
        """Should not mutate the input trait_links list."""
        original = [{"name": "fire", "game-obj": "Traits"}]
        _extract_activation_traits_from_parens("command", original)

        assert len(original) == 1  # Not modified

    def test_semicolon_separated_traits(self):
        """Should handle semicolon-separated traits via split_comma_and_semicolon."""
        trait_links = [
            {"name": "manipulate", "game-obj": "Traits"},
            {"name": "divine", "game-obj": "Traits"},
        ]
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (manipulate; divine)", trait_links
        )

        assert len(traits) == 2
        assert text_before == "command"
        assert count == 2

    def test_mixed_comma_semicolon_traits(self):
        """Should handle mixed comma and semicolon separators."""
        trait_links = [
            {"name": "manipulate", "game-obj": "Traits"},
            {"name": "divine", "game-obj": "Traits"},
            {"name": "fire", "game-obj": "Traits"},
        ]
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (manipulate, divine; fire)", trait_links
        )

        assert len(traits) == 3
        assert text_before == "command"
        assert count == 3


class TestFindAbilityBolds:
    """Tests for _find_ability_bolds helper."""

    def test_finds_activate_bold(self):
        """Should find <b>Activate</b> tags."""
        html = "<b>Activate</b> command"
        soup = BeautifulSoup(html, "html.parser")

        result = _find_ability_bolds(soup)

        assert len(result) == 1
        assert result[0].get_text().strip() == "Activate"

    def test_finds_action_icon_bold(self):
        """Should find bold tags followed by action icon spans."""
        html = '<b>Divert Lightning</b> <span class="action">[reaction]</span>'
        soup = BeautifulSoup(html, "html.parser")

        result = _find_ability_bolds(soup)

        assert len(result) == 1
        assert result[0].get_text().strip() == "Divert Lightning"

    def test_skips_sub_field_bolds(self):
        """Should skip Frequency, Trigger, Effect, etc."""
        html = "<b>Frequency</b> once per day; <b>Trigger</b> you are hit"
        soup = BeautifulSoup(html, "html.parser")

        result = _find_ability_bolds(soup)

        assert len(result) == 0

    def test_skips_named_activation_bolds(self):
        """Should skip dash-prefixed named activation bolds."""
        html = "<b>\u2014Dim Sight</b> some text"
        soup = BeautifulSoup(html, "html.parser")

        result = _find_ability_bolds(soup)

        assert len(result) == 0

    def test_skips_regular_bolds_without_action(self):
        """Should skip bold tags not followed by action icon."""
        html = "<b>Unknown</b> some text"
        soup = BeautifulSoup(html, "html.parser")

        result = _find_ability_bolds(soup)

        assert len(result) == 0

    def test_finds_multiple_abilities(self):
        """Should find multiple ability bolds."""
        html = "<b>Activate</b> command; <b>Frequency</b> once per day; " "<b>Activate</b> Interact"
        soup = BeautifulSoup(html, "html.parser")

        result = _find_ability_bolds(soup)

        assert len(result) == 2

    def test_returns_empty_for_no_bolds(self):
        """Should return empty list when no bolds in soup."""
        soup = BeautifulSoup("just text", "html.parser")

        result = _find_ability_bolds(soup)

        assert result == []


class TestCollectEquipmentAbilityContent:
    """Tests for _collect_equipment_ability_content helper."""

    def test_collects_until_next_ability(self):
        """Should collect content until next ability bold."""
        html = "<b>Activate</b> command; <b>Effect</b> boom; <b>Activate</b> Interact"
        soup = BeautifulSoup(html, "html.parser")
        bolds = soup.find_all("b")
        first_activate = bolds[0]
        second_activate = bolds[2]  # "Activate" #2

        ability_html, elements = _collect_equipment_ability_content(
            first_activate, second_activate, [second_activate]
        )

        assert "command" in ability_html
        assert "Effect" in ability_html
        assert len(elements) >= 1

    def test_collects_until_end_when_no_next(self):
        """Should collect all remaining content when no next ability."""
        html = "<b>Activate</b> command; effect text"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        ability_html, elements = _collect_equipment_ability_content(bold, None, [])

        assert "command" in ability_html
        assert "effect text" in ability_html

    def test_stops_at_hr(self):
        """Should stop at <hr> tags."""
        html = "<b>Activate</b> command<hr>description after"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        ability_html, elements = _collect_equipment_ability_content(bold, None, [])

        assert "command" in ability_html
        assert "description after" not in ability_html

    def test_includes_bold_in_elements(self):
        """Should include the ability bold itself in elements list."""
        html = "<b>Activate</b> command"
        soup = BeautifulSoup(html, "html.parser")
        bold = soup.find("b")

        _, elements = _collect_equipment_ability_content(bold, None, [])

        assert bold in elements


class TestExtractActionTypeFromSpans:
    """Tests for _extract_action_type_from_spans helper."""

    def test_single_action(self):
        """Should extract single action type."""
        html = '<span class="action" title="One Action">[one-action]</span> text'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result is not None
        assert result["name"] == "One Action"
        assert result["type"] == "stat_block_section"
        assert result["subtype"] == "action_type"

    def test_normalizes_single_action(self):
        """Should normalize 'Single Action' to 'One Action'."""
        html = '<span class="action" title="Single Action">[one-action]</span>'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "One Action"

    def test_variable_action_cost(self):
        """Should handle variable action costs."""
        html = (
            '<span class="action" title="One Action">[one-action]</span> to '
            '<span class="action" title="Two Actions">[two-actions]</span>'
        )
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "One or Two Actions"

    def test_reaction(self):
        """Should handle reaction type."""
        html = '<span class="action" title="Reaction">[reaction]</span>'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "Reaction"

    def test_no_spans_returns_none(self):
        """Should return None when no action spans present."""
        html = "just text without spans"
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result is None

    def test_deduplicates_action_titles(self):
        """Should deduplicate action titles from nested abilities."""
        html = (
            '<span class="action" title="One Action">[one-action]</span> '
            '<span class="action" title="One Action">[one-action]</span>'
        )
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "One Action"

    def test_decomposes_spans(self):
        """Should remove action spans from soup."""
        html = '<span class="action" title="One Action">[one-action]</span> text'
        soup = BeautifulSoup(html, "html.parser")

        _extract_action_type_from_spans(soup)

        assert soup.find("span", class_="action") is None


class TestDeduplicateLinksAcrossAbilities:
    """Tests for _deduplicate_links_across_abilities helper."""

    def test_removes_duplicate_from_earlier_ability(self):
        """Should remove links from earlier abilities that appear in later ones."""
        abilities = [
            {"links": [{"name": "Fireball", "game-obj": "Spells", "aonid": "1"}]},
            {"links": [{"name": "Fireball", "game-obj": "Spells", "aonid": "1"}]},
        ]

        _deduplicate_links_across_abilities(abilities)

        assert "links" not in abilities[0]
        assert len(abilities[1]["links"]) == 1

    def test_keeps_unique_links(self):
        """Should keep links that are unique to each ability."""
        abilities = [
            {"links": [{"name": "Fireball", "game-obj": "Spells", "aonid": "1"}]},
            {"links": [{"name": "Lightning Bolt", "game-obj": "Spells", "aonid": "2"}]},
        ]

        _deduplicate_links_across_abilities(abilities)

        assert len(abilities[0]["links"]) == 1
        assert len(abilities[1]["links"]) == 1

    def test_handles_single_ability(self):
        """Should do nothing for single ability."""
        abilities = [
            {"links": [{"name": "Fireball", "game-obj": "Spells", "aonid": "1"}]},
        ]

        _deduplicate_links_across_abilities(abilities)

        assert len(abilities[0]["links"]) == 1

    def test_handles_abilities_without_links(self):
        """Should handle abilities without links key."""
        abilities = [
            {"name": "Activate"},
            {"links": [{"name": "Fireball", "game-obj": "Spells", "aonid": "1"}]},
        ]

        _deduplicate_links_across_abilities(abilities)

        assert "links" not in abilities[0]
        assert len(abilities[1]["links"]) == 1

    def test_handles_empty_list(self):
        """Should handle empty abilities list."""
        abilities = []

        _deduplicate_links_across_abilities(abilities)

        assert abilities == []


class TestCleanActivationCruftFromText:
    """Tests for _clean_activation_cruft_from_text helper."""

    def test_removes_html_activate_pattern(self):
        """Should remove <b>Activate</b> pattern from text."""
        sb = {"text": "Item description.<br/><b>Activate</b> command; <b>Effect</b> boom"}

        _clean_activation_cruft_from_text(sb)

        assert "Activate" not in sb["text"]
        assert "Item description." in sb["text"]

    def test_removes_markdown_activate_pattern(self):
        """Should remove **Activate** pattern from text."""
        sb = {"text": "Item description. **Activate** command"}

        _clean_activation_cruft_from_text(sb)

        assert "Activate" not in sb["text"]
        assert "Item description." in sb["text"]

    def test_deletes_text_key_if_empty_after_cleanup(self):
        """Should delete text key if nothing remains after cleanup."""
        sb = {"text": "<b>Activate</b> command; <b>Effect</b> boom"}

        _clean_activation_cruft_from_text(sb)

        assert "text" not in sb

    def test_no_op_when_no_text_key(self):
        """Should do nothing when no text key exists."""
        sb = {"name": "Item"}

        _clean_activation_cruft_from_text(sb)

        assert "text" not in sb

    def test_no_op_when_text_empty(self):
        """Should do nothing when text is empty."""
        sb = {"text": ""}

        _clean_activation_cruft_from_text(sb)

    def test_preserves_text_without_activate(self):
        """Should preserve text that doesn't contain activation patterns."""
        sb = {"text": "This is a normal item description."}

        _clean_activation_cruft_from_text(sb)

        assert sb["text"] == "This is a normal item description."


class TestProcessActivateContent:
    """Tests for _process_activate_content helper."""

    def test_extracts_activation_type(self):
        """Should extract activation type from Activate content."""
        html = '<b>Activate</b> <a game-obj="Traits" href="">command</a>'
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _process_activate_content(soup, ability)

        assert ability["subtype"] == "activation"
        assert "activation_types" in ability

    def test_sets_subtype_activation(self):
        """Should set subtype to 'activation'."""
        html = "<b>Activate</b> Interact"
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _process_activate_content(soup, ability)

        assert ability["subtype"] == "activation"

    def test_no_activate_bold_returns_zero(self):
        """Should return 0 if no Activate bold found."""
        html = "<b>Other</b> something"
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        result = _process_activate_content(soup, ability)

        assert result == 0
        assert "subtype" not in ability

    def test_extracts_named_activation(self):
        """Should extract named activation (em-dash prefixed bold)."""
        html = "<b>Activate</b> <b>\u2014Dim Sight</b> command"
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _process_activate_content(soup, ability)

        assert ability.get("activation_name") == "Dim Sight"
        assert ability["subtype"] == "activation"

    def test_strips_leading_semicolons(self):
        """Should strip leading semicolons from activation content."""
        html = "<b>Activate</b> ; command"
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        _process_activate_content(soup, ability)

        assert ability["subtype"] == "activation"

    def test_returns_trait_links_converted_count(self):
        """Should return count of trait links converted."""
        html = '<b>Activate</b> command (<a game-obj="Traits" href="">manipulate</a>)'
        soup = BeautifulSoup(html, "html.parser")
        ability = {}

        result = _process_activate_content(soup, ability)

        assert result >= 1


class TestParseActivationContentTimeBugFix:
    """Regression tests for the 'time as activation_type' bug fix.

    Previously, text like '1 minute' without parentheses was treated as
    activation_type instead of activation_time. The fix applies the time
    detection regex unconditionally, not just inside the parentheses branch.
    This affected items like Ring of Stoneshifting.
    """

    def test_bare_time_value_becomes_activation_time(self):
        """'1 minute' should become activation_time, not activation_type."""
        ability = {}
        _parse_activation_content("1 minute", ability)

        assert ability.get("activation_time") == "1 minute"
        assert "activation_types" not in ability

    def test_bare_time_with_hours(self):
        """'10 hours' should become activation_time."""
        ability = {}
        _parse_activation_content("10 hours", ability)

        assert ability.get("activation_time") == "10 hours"
        assert "activation_types" not in ability

    def test_bare_time_with_rounds(self):
        """'3 rounds' should become activation_time."""
        ability = {}
        _parse_activation_content("3 rounds", ability)

        assert ability.get("activation_time") == "3 rounds"
        assert "activation_types" not in ability

    def test_command_is_not_time(self):
        """'command' should remain an activation_type, not time."""
        ability = {}
        _parse_activation_content("command", ability)

        assert "activation_types" in ability
        assert "activation_time" not in ability

    def test_time_after_semicolon_still_works(self):
        """'command; 1 minute' should have both activation_type and time."""
        ability = {}
        _parse_activation_content("command; 1 minute", ability)

        assert "activation_types" in ability
        assert ability.get("activation_time") == "1 minute"


class TestNormalizeActivateToAbility:
    """Tests for _normalize_activate_to_ability."""

    def test_basic_activate_with_action(self):
        """Should convert basic activate HTML to ability with action type."""
        statistics = {
            "activate": '<span class="action" title="Single Action">[one-action]</span> Interact'
        }
        sb = {}

        _normalize_activate_to_ability(statistics, sb)

        assert "activate" not in statistics
        assert "abilities" in statistics
        ability = statistics["abilities"][0]
        assert ability["subtype"] == "activation"
        assert ability["action_type"]["name"] == "One Action"
        assert ability["activation_types"][0]["value"] == "interact"

    def test_no_activate_field_returns_zero(self):
        """Should return 0 when no activate field present."""
        statistics = {}
        sb = {}

        result = _normalize_activate_to_ability(statistics, sb)

        assert result == 0
        assert "abilities" not in statistics

    def test_activate_with_traits(self):
        """Should extract traits from parenthesized content."""
        statistics = {
            "activate": (
                '<span class="action" title="Single Action">[one-action]</span> '
                'command (<a game-obj="Traits" href="">manipulate</a>, '
                '<a game-obj="Traits" href="">divine</a>)'
            )
        }
        sb = {}

        result = _normalize_activate_to_ability(statistics, sb)

        ability = statistics["abilities"][0]
        assert "traits" in ability
        assert len(ability["traits"]) == 2
        assert result == 2  # Two trait links converted

    def test_activate_with_unlinked_traits(self):
        """Should include unlinked traits (legacy activate uses include_unlinked_traits=True)."""
        statistics = {
            "activate": (
                '<span class="action" title="Single Action">[one-action]</span> '
                "command (magical)"
            )
        }
        sb = {}

        _normalize_activate_to_ability(statistics, sb)

        ability = statistics["abilities"][0]
        assert "traits" in ability
        assert len(ability["traits"]) == 1
        assert ability["traits"][0]["name"] == "magical"

    def test_empty_activate_returns_zero(self):
        """Should return 0 for empty activate field."""
        statistics = {"activate": ""}
        sb = {}

        result = _normalize_activate_to_ability(statistics, sb)

        assert result == 0


class TestExtractActionTypeFromSpansEdgeCases:
    """Additional edge case tests for _extract_action_type_from_spans."""

    def test_two_or_three_actions(self):
        """Should map Two Actions + Three Actions to 'Two or Three Actions'."""
        html = '<span class="action" title="Two Actions"></span><span class="action" title="Three Actions"></span>'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "Two or Three Actions"

    def test_one_to_three_actions(self):
        """Should map One + Two + Three Actions to 'One to Three Actions'."""
        html = (
            '<span class="action" title="Single Action"></span>'
            '<span class="action" title="Two Actions"></span>'
            '<span class="action" title="Three Actions"></span>'
        )
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "One to Three Actions"

    def test_free_action_or_single_action(self):
        """Should map Free Action + Single Action to 'Free Action or Single Action'."""
        html = '<span class="action" title="Free Action"></span><span class="action" title="Single Action"></span>'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "Free Action or Single Action"

    def test_reaction_or_one_action(self):
        """Should map Reaction + Single Action to 'Reaction or One Action'."""
        html = '<span class="action" title="Reaction"></span><span class="action" title="Single Action"></span>'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "Reaction or One Action"

    def test_one_to_three_actions_no_connector(self):
        """Should map One Action + Three Actions to 'One to Three Actions' (no connector text)."""
        html = '<span class="action" title="Single Action"></span><span class="action" title="Three Actions"></span>'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "One to Three Actions"

    def test_one_to_three_actions_with_to_connector(self):
        """Should detect 'to' connector text between spans."""
        html = '<span class="action" title="Single Action"></span> to <span class="action" title="Three Actions"></span>'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "One to Three Actions"

    def test_two_or_three_actions_with_or_connector(self):
        """Should map Two Actions + Three Actions with explicit 'or' connector."""
        html = '<span class="action" title="Two Actions"></span> or <span class="action" title="Three Actions"></span>'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result["name"] == "Two or Three Actions"


class TestFindAbilityBoldsEdgeCases:
    """Additional edge case tests for _find_ability_bolds."""

    def test_skips_en_dash_prefixed_bold(self):
        """Should skip bolds prefixed with en-dash (\\u2013)."""
        html = "<b>Activate</b> command <b>\u2013Special Power</b> text"
        soup = BeautifulSoup(html, "html.parser")

        result = _find_ability_bolds(soup)

        assert len(result) == 1
        assert result[0].get_text().strip() == "Activate"

    def test_skips_hyphen_prefixed_bold(self):
        """Should skip bolds prefixed with regular hyphen."""
        html = "<b>Activate</b> command <b>-Quick Strike</b> text"
        soup = BeautifulSoup(html, "html.parser")

        result = _find_ability_bolds(soup)

        assert len(result) == 1
        assert result[0].get_text().strip() == "Activate"

    def test_skips_all_sub_field_names(self):
        """A field label isn't an ability, even with an action icon after it."""
        icon = '<span class="action">[one-action]</span>'
        html = "<b>Activate</b> command"
        for label in ABILITY_FIELD_NAMES:
            html += f" <b>{label}</b> {icon} text"
        soup = BeautifulSoup(html, "html.parser")

        result = _find_ability_bolds(soup)

        assert len(result) == 1
        assert result[0].get_text().strip() == "Activate"


class TestExtractActivationTraitsDigitFiltering:
    """Test that digit-only strings are filtered from unlinked traits."""

    def test_digit_only_text_excluded_from_unlinked_traits(self):
        """Digit-only text in parens should not become a trait."""
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (2, magical)", [], include_unlinked_traits=True
        )

        trait_names = [t["name"] for t in traits]
        assert "magical" in trait_names
        assert "2" not in trait_names

    def test_digit_only_text_ignored_by_default(self):
        """Without include_unlinked_traits, digit text is irrelevant (no traits at all)."""
        traits, text_before, other_links, count = _extract_activation_traits_from_parens(
            "command (2, magical)", []
        )

        assert traits == []


class TestDefaultFieldDestinations:
    """Tests for DEFAULT_FIELD_DESTINATIONS consolidation."""

    TYPES_USING_DEFAULTS = ["armor", "shield", "equipment"]

    def test_base_fields_present_in_all_types(self):
        """Every base field from DEFAULT_FIELD_DESTINATIONS should appear in all 3 types."""
        for eq_type in self.TYPES_USING_DEFAULTS:
            fd = EQUIPMENT_TYPES[eq_type]["field_destinations"]
            for field, dest in DEFAULT_FIELD_DESTINATIONS.items():
                assert field in fd, f"'{field}' missing from {eq_type} field_destinations"
                assert (
                    fd[field] == dest
                ), f"'{field}' in {eq_type} is {fd[field]!r}, expected {dest!r}"

    def test_armor_has_defense_fields(self):
        """Armor should have its defense-routed fields."""
        fd = EQUIPMENT_TYPES["armor"]["field_destinations"]
        for field in ("ac_bonus", "dex_cap", "check_penalty", "speed_penalty", "armor_group"):
            assert fd[field] == "defense", f"armor '{field}' should route to defense"

    def test_armor_has_statistics_fields(self):
        """Armor should have category and strength in statistics."""
        fd = EQUIPMENT_TYPES["armor"]["field_destinations"]
        assert fd["category"] == "statistics"
        assert fd["strength"] == "statistics"

    def test_shield_has_defense_fields(self):
        """Shield should have its defense-routed fields."""
        fd = EQUIPMENT_TYPES["shield"]["field_destinations"]
        for field in ("ac_bonus", "speed_penalty", "hardness", "hp_bt"):
            assert fd[field] == "defense", f"shield '{field}' should route to defense"

    def test_shield_lacks_armor_specific_fields(self):
        """Shield should not have armor-specific fields like category or strength."""
        fd = EQUIPMENT_TYPES["shield"]["field_destinations"]
        assert "category" not in fd
        assert "strength" not in fd

    def test_equipment_has_statistics_fields(self):
        """Equipment should have its statistics-routed fields."""
        fd = EQUIPMENT_TYPES["equipment"]["field_destinations"]
        for field in (
            "hands",
            "usage",
            "activate",
            "perception",
            "communication",
            "languages",
            "skills",
            "int",
            "wis",
            "cha",
            "will",
        ):
            assert fd[field] == "statistics", f"equipment '{field}' should route to statistics"

    def test_equipment_has_offense_fields(self):
        """Equipment should have ammunition and base_weapon in offense."""
        fd = EQUIPMENT_TYPES["equipment"]["field_destinations"]
        assert fd["ammunition"] == "offense"
        assert fd["base_weapon"] == "offense"

    def test_equipment_has_defense_fields(self):
        """Equipment should have base_armor and base_shield in defense."""
        fd = EQUIPMENT_TYPES["equipment"]["field_destinations"]
        assert fd["base_armor"] == "defense"
        assert fd["base_shield"] == "defense"

    def test_legacy_types_not_affected(self):
        """Weapon, siege_weapon, vehicle should not have field_destinations."""
        for eq_type in ("weapon", "siege_weapon", "vehicle"):
            assert (
                "field_destinations" not in EQUIPMENT_TYPES[eq_type]
            ), f"{eq_type} should use shared_fields/nested_fields, not field_destinations"


class TestShouldExcludeLink:
    """Tests for _should_exclude_link helper."""

    def test_excludes_pfs_link(self):
        """Should exclude PFS icon links."""
        html = '<a href="PFS.aspx?ID=1">PFS Standard</a>'
        link = BeautifulSoup(html, "html.parser").find("a")
        assert _should_exclude_link(link) is True

    def test_does_not_exclude_regular_link(self):
        """Should not exclude regular game links."""
        html = '<a href="Spells.aspx?ID=1" game-obj="Spells">fireball</a>'
        link = BeautifulSoup(html, "html.parser").find("a")
        assert _should_exclude_link(link) is False

    def test_excludes_trait_link_in_trait_span(self):
        """Should exclude trait links inside trait spans."""
        html = '<span class="trait"><a href="Traits.aspx?ID=1" game-obj="Traits">magical</a></span>'
        link = BeautifulSoup(html, "html.parser").find("a")
        assert _should_exclude_link(link) is True

    def test_does_not_exclude_trait_link_outside_span(self):
        """Should not exclude trait links outside of trait spans."""
        html = '<a href="Traits.aspx?ID=1" game-obj="Traits">magical</a>'
        link = BeautifulSoup(html, "html.parser").find("a")
        assert _should_exclude_link(link) is False

    def test_does_not_exclude_non_game_obj_link(self):
        """Should not exclude links without game-obj (they're now tracked)."""
        html = '<a href="Rules.aspx?ID=123">some rule</a>'
        link = BeautifulSoup(html, "html.parser").find("a")
        assert _should_exclude_link(link) is False


class TestHasAfflictionPatternStageOnly:
    """Tests for stage-only affliction detection (no Saving Throw)."""

    def test_detects_stage_only_pattern(self):
        """Should detect Stage-only patterns without Saving Throw."""
        html = "<b>Stage 1</b> effect (1 hour); <b>Stage 2</b> effect (1 hour)"
        soup = BeautifulSoup(html, "html.parser")
        assert _has_affliction_pattern(soup) is True

    def test_single_stage_without_saving_throw(self):
        """Should detect single Stage without Saving Throw."""
        html = "<b>Stage 1</b> stupefied 1 (1 round)"
        soup = BeautifulSoup(html, "html.parser")
        assert _has_affliction_pattern(soup) is True

    def test_stage_only_with_multiple_stages(self):
        """Should detect multiple stages without Saving Throw."""
        html = (
            "<b>Stage 1</b> 1d6 poison damage (1 round); "
            "<b>Stage 2</b> 2d6 poison damage (1 round); "
            "<b>Stage 3</b> 3d6 poison damage (1 round)"
        )
        soup = BeautifulSoup(html, "html.parser")
        assert _has_affliction_pattern(soup) is True


class TestExtractActionTypeFromSpansSemicolon:
    """Tests for action span semicolon filtering."""

    def test_ignores_span_after_semicolon(self):
        """Action spans after first semicolon should be ignored (they're in description text)."""
        html = 'some text; <span class="action" title="One Action">[one-action]</span> more text'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result is None

    def test_extracts_span_before_semicolon(self):
        """Action spans before first semicolon should be extracted normally."""
        html = '<span class="action" title="One Action">[one-action]</span> command; effect text'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result is not None
        assert result["name"] == "One Action"

    def test_extracts_span_when_no_semicolon(self):
        """Action spans should be extracted when there's no semicolon at all."""
        html = '<span class="action" title="Reaction">[reaction]</span> text'
        soup = BeautifulSoup(html, "html.parser")

        result = _extract_action_type_from_spans(soup)

        assert result is not None
        assert result["name"] == "Reaction"


class TestDeduplicateLinksReturnValue:
    """Tests for _deduplicate_links_across_abilities return value."""

    def test_returns_removed_count(self):
        """Should return the count of removed duplicate links."""
        abilities = [
            {"links": [{"name": "Fireball", "game-obj": "Spells", "aonid": "1"}]},
            {"links": [{"name": "Fireball", "game-obj": "Spells", "aonid": "1"}]},
        ]

        removed = _deduplicate_links_across_abilities(abilities)

        assert removed == 1

    def test_returns_zero_when_no_duplicates(self):
        """Should return 0 when no duplicates found."""
        abilities = [
            {"links": [{"name": "Fireball", "game-obj": "Spells", "aonid": "1"}]},
            {"links": [{"name": "Lightning", "game-obj": "Spells", "aonid": "2"}]},
        ]

        removed = _deduplicate_links_across_abilities(abilities)

        assert removed == 0

    def test_returns_zero_for_empty_list(self):
        """Should return 0 for empty abilities list."""
        removed = _deduplicate_links_across_abilities([])

        assert removed == 0


class TestCountLinksInHtmlNoAfflictionFalsePositive:
    """Regression test: ensure _has_affliction_pattern returns False for non-affliction content."""

    def test_no_stage_no_saving_throw(self):
        """Should return False when neither Stage nor Saving Throw present."""
        html = "<b>Effect</b> something happens; <b>Frequency</b> once per day"
        soup = BeautifulSoup(html, "html.parser")
        assert _has_affliction_pattern(soup) is False

    def test_saving_throw_without_stage_or_duration(self):
        """Should return False for Saving Throw without follow-up affliction markers."""
        html = "<b>Saving Throw</b> DC 20 Fortitude; <b>Effect</b> something"
        soup = BeautifulSoup(html, "html.parser")
        assert _has_affliction_pattern(soup) is False


class TestExtractUsageModifiers:
    """Tests for _extract_usage_modifiers - extracts parenthesized modifiers from usage objects."""

    def _make_usage(self, text):
        return {"type": "stat_block_section", "subtype": "usage", "text": text}

    def test_basic_modifier_extraction(self):
        """Should extract (black powder) as a modifier."""
        usage = self._make_usage("mounted (black powder)")
        _extract_usage_modifiers(usage)
        assert usage["text"] == "mounted"
        assert len(usage["modifiers"]) == 1
        assert usage["modifiers"][0]["name"] == "black powder"
        assert usage["modifiers"][0]["type"] == "stat_block_section"
        assert usage["modifiers"][0]["subtype"] == "modifier"

    def test_no_parentheses(self):
        """Should return early with no changes when no parens present."""
        usage = self._make_usage("mounted")
        _extract_usage_modifiers(usage)
        assert usage["text"] == "mounted"
        assert "modifiers" not in usage

    def test_pluralization_marker_preserved(self):
        """Should skip (s) pluralization marker."""
        usage = self._make_usage("held in 1+ hand(s)")
        _extract_usage_modifiers(usage)
        assert usage["text"] == "held in 1+ hand(s)"
        assert "modifiers" not in usage

    def test_multiple_modifiers(self):
        """Should extract multiple parenthesized groups."""
        usage = self._make_usage("worn (light) armor (magical)")
        _extract_usage_modifiers(usage)
        assert usage["text"] == "worn armor"
        assert len(usage["modifiers"]) == 2
        assert usage["modifiers"][0]["name"] == "light"
        assert usage["modifiers"][1]["name"] == "magical"

    def test_modifier_with_comma_in_text(self):
        """Should extract modifier when text also has commas."""
        usage = self._make_usage("portable (black powder), held in 8 hands")
        _extract_usage_modifiers(usage)
        assert usage["text"] == "portable, held in 8 hands"
        assert len(usage["modifiers"]) == 1
        assert usage["modifiers"][0]["name"] == "black powder"

    def test_double_space_stripped(self):
        """Should strip extra whitespace from text after modifier removal."""
        usage = self._make_usage("mounted  (black powder)")
        _extract_usage_modifiers(usage)
        assert usage["text"] == "mounted"

    def test_only_pluralization_no_modifiers(self):
        """Should not add modifiers key when only (s) is found."""
        usage = self._make_usage("glove(s)")
        _extract_usage_modifiers(usage)
        assert "modifiers" not in usage


class TestParseVariantNameAndLevel:
    """Tests for _parse_variant_name_and_level."""

    def _make_h2(self, text):
        soup = BeautifulSoup(f"<h2>{text}</h2>", "html.parser")
        return soup.find("h2")

    def test_with_item_level(self):
        """Should extract name and level from 'Foo Item 5'."""
        h2 = self._make_h2("Artisan's Tools<span>Item 3</span>")
        name, level = _parse_variant_name_and_level(h2)
        assert name == "Artisan's Tools"
        assert level == 3

    def test_without_item_level(self):
        """Should return None level when no 'Item N' pattern."""
        h2 = self._make_h2("1 Sharpness Point")
        name, level = _parse_variant_name_and_level(h2)
        assert name == "1 Sharpness Point"
        assert level is None

    def test_with_trailing_plus(self):
        """Should extract level from 'Item 10+' pattern."""
        h2 = self._make_h2("Greater Boots Item 10+")
        name, level = _parse_variant_name_and_level(h2)
        assert name == "Greater Boots"
        assert level == 10


class TestNormalizeBulkCompound:
    """Tests for _normalize_bulk compound value splitting."""

    def test_dash_with_L_remainder(self):
        """'- L' should resolve to L bulk (dash is noise)."""
        sb = {"bulk": "- L"}
        _normalize_bulk(sb)
        assert sb["bulk"]["text"] == "L"
        assert sb["bulk"]["value"] is None

    def test_dash_with_varies(self):
        """'- varies' should resolve to varies bulk."""
        sb = {"bulk": "- varies"}
        _normalize_bulk(sb)
        assert sb["bulk"]["text"] == "varies"
        assert sb["bulk"]["value"] is None

    def test_dash_with_descriptive_text(self):
        """'- when not activated' should keep dash as bulk with modifier."""
        sb = {"bulk": "- when not activated"}
        _normalize_bulk(sb)
        assert sb["bulk"]["text"] == "-"
        assert sb["bulk"]["value"] is None
        assert len(sb["bulk"]["modifiers"]) == 1
        assert sb["bulk"]["modifiers"][0]["name"] == "when not activated"

    def test_plain_dash(self):
        """Plain '-' should work unchanged."""
        sb = {"bulk": "-"}
        _normalize_bulk(sb)
        assert sb["bulk"]["text"] == "-"
        assert sb["bulk"]["value"] is None

    def test_simple_numeric(self):
        """Simple numeric bulk like '2'."""
        sb = {"bulk": "2"}
        _normalize_bulk(sb)
        assert sb["bulk"]["text"] == "2"
        assert sb["bulk"]["value"] == 2

    def test_L_with_modifier(self):
        """'L (when not activated)' should have L bulk with modifier."""
        sb = {"bulk": "L (when not activated)"}
        _normalize_bulk(sb)
        assert sb["bulk"]["text"] == "L"
        assert sb["bulk"]["value"] is None
        assert len(sb["bulk"]["modifiers"]) == 1
        assert sb["bulk"]["modifiers"][0]["name"] == "when not activated"


class TestExtractInlineIntelligentItem:
    """Tests for _extract_inline_intelligent_item."""

    def test_basic_extraction(self):
        """Should extract Perception and other fields into intelligent_item."""
        html = (
            "<b>Perception</b> +30"
            "<br>"
            "<b>Communication</b> speech"
            "<br>"
            "<b>Skills</b> Diplomacy +28"
            "<br>"
            "<b>Int</b> +4, <b>Wis</b> +5, <b>Cha</b> +6"
            "<br>"
            "<b>Will</b> +28"
        )
        bs = BeautifulSoup(html, "html.parser")
        sb = {}
        _extract_inline_intelligent_item(bs, sb)
        assert "intelligent_item" in sb
        assert sb["intelligent_item"]["perception"] == "+30"
        assert sb["intelligent_item"]["communication"] == "speech"
        assert sb["intelligent_item"]["skills"] == "Diplomacy +28"
        assert sb["intelligent_item"]["will"] == "+28"

    def test_no_perception_returns_early(self):
        """Should not extract anything when no Perception bold."""
        html = "<b>Activate</b> command; <b>Frequency</b> once per day"
        bs = BeautifulSoup(html, "html.parser")
        sb = {}
        _extract_inline_intelligent_item(bs, sb)
        assert "intelligent_item" not in sb

    def test_perception_only_returns_early(self):
        """Should return early when Perception has no other intelligent item fields."""
        html = "<b>Perception</b> +30 <b>Activate</b> command"
        bs = BeautifulSoup(html, "html.parser")
        sb = {}
        _extract_inline_intelligent_item(bs, sb)
        assert "intelligent_item" not in sb

    def test_non_intelligent_bold_stops_collection(self):
        """Should stop collecting at non-intelligent-item bold like Activate."""
        html = (
            "<b>Perception</b> +30"
            "<br>"
            "<b>Communication</b> speech"
            "<br>"
            "<b>Activate</b> command"
        )
        bs = BeautifulSoup(html, "html.parser")
        sb = {}
        _extract_inline_intelligent_item(bs, sb)
        assert "intelligent_item" in sb
        assert "perception" in sb["intelligent_item"]
        assert "communication" in sb["intelligent_item"]
        # Activate should NOT be consumed
        assert bs.find("b", string="Activate") is not None

    def test_removes_elements_from_soup(self):
        """Should remove extracted elements from the soup."""
        html = (
            "<b>Perception</b> +30"
            "<br>"
            "<b>Communication</b> speech"
            "<br>"
            "<b>Will</b> +28"
            "<br>"
            "<b>Activate</b> command"
        )
        bs = BeautifulSoup(html, "html.parser")
        sb = {}
        _extract_inline_intelligent_item(bs, sb)
        # Perception, Communication, Will bolds should be removed
        remaining_bolds = [b.get_text().strip() for b in bs.find_all("b")]
        assert "Perception" not in remaining_bolds
        assert "Communication" not in remaining_bolds
        assert "Will" not in remaining_bolds
        assert "Activate" in remaining_bolds


class TestExtractActionTypeOrMore:
    """Tests for 'or more' handling in _extract_action_type_from_spans."""

    def test_one_action_or_more(self):
        """Single action span + 'or more' should return 'One Action or more'."""
        html = '<span class="action" title="Single Action"></span> or more (Interact)'
        soup = BeautifulSoup(html, "html.parser")
        result = _extract_action_type_from_spans(soup)
        assert result["name"] == "One Action or more"

    def test_two_actions_or_more(self):
        """Two actions span + 'or more' should return 'Two Actions or more'."""
        html = '<span class="action" title="Two Actions"></span> or more'
        soup = BeautifulSoup(html, "html.parser")
        result = _extract_action_type_from_spans(soup)
        assert result["name"] == "Two Actions or more"

    def test_or_more_text_removed_from_soup(self):
        """'or more' text should be removed from the soup."""
        html = '<span class="action" title="Single Action"></span> or more (Interact); some text'
        soup = BeautifulSoup(html, "html.parser")
        _extract_action_type_from_spans(soup)
        text = soup.get_text().strip()
        assert "or more" not in text


class TestNormalizeEquipmentFieldsDestruction:
    """Tests for destruction normalization in normalize_equipment_fields."""

    def test_destruction_with_links(self):
        """Should extract links from destruction HTML."""
        sb = {
            "destruction": 'Throw it into a <a game-obj="Equipment" aonid="123">volcano</a>',
        }
        normalize_equipment_fields(sb)
        assert "links" in sb
        assert len(sb["links"]) == 1
        assert sb["links"][0]["name"] == "volcano"
        assert "volcano" in sb["destruction"]

    def test_destruction_without_links(self):
        """Should normalize whitespace without links."""
        sb = {"destruction": "Throw it   into   a   volcano"}
        normalize_equipment_fields(sb)
        assert sb["destruction"] == "Throw it into a volcano"
        assert "links" not in sb

    def test_non_string_destruction_ignored(self):
        """Non-string destruction should be left alone."""
        sb = {"destruction": {"already": "normalized"}}
        normalize_equipment_fields(sb)
        assert sb["destruction"] == {"already": "normalized"}


class TestCollectBoldFieldValues:
    """Tests for _collect_bold_field_values extracted helper."""

    def test_collects_matching_fields(self):
        """Should collect fields matching the given field names."""
        html = "<b>Perception</b> +30" "<br>" "<b>Skills</b> Diplomacy +28"
        bs = BeautifulSoup(html, "html.parser")
        fields, elements = _collect_bold_field_values(
            bs, {"Perception", "Skills", "Communication"}, "Perception"
        )
        assert "Perception" in fields
        assert fields["Perception"] == "+30"
        assert "Skills" in fields
        assert fields["Skills"] == "Diplomacy +28"

    def test_stops_at_non_matching_bold(self):
        """Should stop collecting at a bold not in field_names."""
        html = "<b>Perception</b> +30" "<br>" "<b>Activate</b> command"
        bs = BeautifulSoup(html, "html.parser")
        fields, elements = _collect_bold_field_values(bs, {"Perception", "Skills"}, "Perception")
        assert "Perception" in fields
        assert "Activate" not in fields

    def test_returns_empty_when_start_label_missing(self):
        """Should return empty when start_label not found."""
        html = "<b>Skills</b> Diplomacy +28"
        bs = BeautifulSoup(html, "html.parser")
        fields, elements = _collect_bold_field_values(bs, {"Perception", "Skills"}, "Perception")
        assert fields == {}
        assert elements == []

    def test_strips_trailing_commas(self):
        """Should strip trailing commas from field values."""
        html = "<b>Perception</b> +30, <b>Skills</b> Diplomacy"
        bs = BeautifulSoup(html, "html.parser")
        fields, _ = _collect_bold_field_values(bs, {"Perception", "Skills"}, "Perception")
        assert fields["Perception"] == "+30"


class TestCollectFrontMatterActionSpans:
    """Tests for _collect_front_matter_action_spans extracted helper."""

    def test_collects_single_span(self):
        """Should collect a single action span."""
        html = '<span class="action" title="Single Action"></span> text'
        soup = BeautifulSoup(html, "html.parser")
        titles, connector, spans = _collect_front_matter_action_spans(soup, -1)
        assert titles == ["One Action"]

    def test_detects_to_connector(self):
        """Should detect 'to' connector between spans."""
        html = (
            '<span class="action" title="Single Action"></span>'
            " to "
            '<span class="action" title="Three Actions"></span>'
        )
        soup = BeautifulSoup(html, "html.parser")
        titles, connector, spans = _collect_front_matter_action_spans(soup, -1)
        assert connector == "to"
        assert titles == ["One Action", "Three Actions"]

    def test_detects_or_connector(self):
        """Should detect 'or' connector between spans."""
        html = (
            '<span class="action" title="Two Actions"></span>'
            " or "
            '<span class="action" title="Three Actions"></span>'
        )
        soup = BeautifulSoup(html, "html.parser")
        titles, connector, spans = _collect_front_matter_action_spans(soup, -1)
        assert connector == "or"
        assert titles == ["Two Actions", "Three Actions"]

    def test_skips_spans_after_semicolon(self):
        """Should not collect spans after the semicolon position."""
        html = (
            "<b>Activate</b> "
            '<span class="action" title="Single Action"></span>'
            " command; <b>Effect</b> "
            '<span class="action" title="Reaction"></span>'
            " triggers"
        )
        soup = BeautifulSoup(html, "html.parser")
        full_text = soup.get_text()
        semicolon_pos = full_text.find(";")
        titles, connector, spans = _collect_front_matter_action_spans(soup, semicolon_pos)
        assert titles == ["One Action"]
        # Reaction after semicolon should not be collected

    def test_deduplicates_titles(self):
        """Should deduplicate action titles."""
        html = (
            '<span class="action" title="Single Action"></span>'
            '<span class="action" title="Single Action"></span>'
        )
        soup = BeautifulSoup(html, "html.parser")
        titles, _, _ = _collect_front_matter_action_spans(soup, -1)
        assert titles == ["One Action"]


class TestResolveActionName:
    """Tests for _resolve_action_name extracted helper."""

    def test_two_actions_with_or(self):
        """Should resolve two actions with 'or' connector."""
        result = _resolve_action_name(["Two Actions", "Three Actions"], "or")
        assert result == "Two or Three Actions"

    def test_two_actions_with_to(self):
        """Should resolve two actions with 'to' connector."""
        result = _resolve_action_name(["One Action", "Three Actions"], "to")
        assert result == "One to Three Actions"

    def test_three_actions(self):
        """Should resolve three standard actions."""
        result = _resolve_action_name(["One Action", "Two Actions", "Three Actions"], "or")
        assert result == "One to Three Actions"

    def test_unknown_combo_raises(self):
        """Should raise on unknown action combination."""
        with pytest.raises(AssertionError):
            _resolve_action_name(["Reaction", "Three Actions"], "or")

    def test_four_actions_raises(self):
        """Should raise on 4+ action titles."""
        with pytest.raises(AssertionError):
            _resolve_action_name(["One Action", "Two Actions", "Three Actions", "Reaction"], "or")


class TestSplitCompoundBulk:
    """Tests for _split_compound_bulk extracted helper."""

    def test_dash_L(self):
        """'- L' should resolve to L (dash is noise)."""
        value, mods = _split_compound_bulk("- L")
        assert value == "L"
        assert mods == []

    def test_dash_varies(self):
        """'- varies' should resolve to varies."""
        value, mods = _split_compound_bulk("- varies")
        assert value == "varies"
        assert mods == []

    def test_dash_descriptive(self):
        """'- when not activated' should keep dash with modifier."""
        value, mods = _split_compound_bulk("- when not activated")
        assert value == "-"
        assert len(mods) == 1
        assert mods[0]["name"] == "when not activated"

    def test_non_compound(self):
        """Non-compound values should pass through unchanged."""
        value, mods = _split_compound_bulk("2")
        assert value == "2"
        assert mods == []

    def test_plain_dash(self):
        """Plain dash without space should not trigger compound splitting."""
        value, mods = _split_compound_bulk("-")
        assert value == "-"
        assert mods == []


class TestEquipmentHandleValue:
    def _make_trait(self, name):
        return {"name": name, "type": "trait"}

    def test_range_increment_case_insensitive(self):
        # Only "range " comes off; "increment" is part of the published value.
        trait = self._make_trait("Range Increment 30 feet")
        handle_trait_value(trait)
        assert trait["name"] == "range"
        assert trait["value"] == "Increment 30 feet"

    def test_numeric_dice_value(self):
        trait = self._make_trait("Deadly d8")
        handle_trait_value(trait)
        assert trait["name"] == "Deadly"
        assert trait["value"] == "d8"

    def test_word_value_split(self):
        trait = self._make_trait("Entrench Melee")
        handle_trait_value(trait)
        assert trait["name"] == "Entrench"
        assert trait["value"] == "Melee"

    def test_single_word_unchanged(self):
        trait = self._make_trait("Fire")
        handle_trait_value(trait)
        assert trait["name"] == "Fire"
        assert "value" not in trait

    def test_plus_numeric(self):
        trait = self._make_trait("Potency +1")
        handle_trait_value(trait)
        assert trait["name"] == "Potency"
        assert trait["value"] == "+1"


class TestCollectSiblingsUntil:
    """Tests for _collect_siblings_until helper."""

    def test_stops_at_bold_by_default(self):
        soup = BeautifulSoup("hello <b>stop</b> after", "html.parser")
        start = soup.contents[0]  # "hello "
        parts, nodes = _collect_siblings_until(start)
        assert "".join(parts) == "hello "
        assert len(nodes) == 1

    def test_stops_at_custom_tags(self):
        soup = BeautifulSoup("value<br/>more<b>end</b>", "html.parser")
        start = soup.contents[0]  # "value"
        parts, nodes = _collect_siblings_until(start, stop_tags=("br", "b"))
        assert "".join(parts) == "value"

    def test_stops_at_hr(self):
        soup = BeautifulSoup("text<hr/>after", "html.parser")
        start = soup.contents[0]
        parts, nodes = _collect_siblings_until(start, stop_tags=("b", "hr", "br"))
        assert "".join(parts) == "text"

    def test_collects_all_when_no_stop_tag(self):
        soup = BeautifulSoup("hello <i>world</i> end", "html.parser")
        start = soup.contents[0]
        parts, nodes = _collect_siblings_until(start)
        assert len(nodes) == 3  # text, <i>, text

    def test_empty_start(self):
        parts, nodes = _collect_siblings_until(None)
        assert parts == []
        assert nodes == []


class TestMergeLinksDedup:
    """Tests for _merge_links_dedup helper."""

    def _link(self, name, game_obj="Traits"):
        return {"name": name, "type": "link", "alt": name, "game-obj": game_obj}

    def test_basic_merge(self):
        existing = [self._link("A")]
        new = [self._link("B")]
        deduped = _merge_links_dedup(existing, new)
        assert len(existing) == 2
        assert existing[1]["name"] == "B"
        assert deduped == 0

    def test_duplicate_skipped(self):
        existing = [self._link("A")]
        new = [self._link("A")]
        deduped = _merge_links_dedup(existing, new)
        assert len(existing) == 1
        assert deduped == 1

    def test_skip_names(self):
        existing = []
        new = [self._link("Self"), self._link("Other")]
        _merge_links_dedup(existing, new, skip_names={"Self"})
        assert len(existing) == 1
        assert existing[0]["name"] == "Other"

    def test_different_game_obj_not_duplicate(self):
        existing = [self._link("Fire", "Traits")]
        new = [self._link("Fire", "Spells")]
        deduped = _merge_links_dedup(existing, new)
        assert len(existing) == 2
        assert deduped == 0

    def test_empty_inputs(self):
        existing = []
        deduped = _merge_links_dedup(existing, [])
        assert existing == []
        assert deduped == 0


class TestDetectAndRemoveActions:
    """Tests for _detect_and_remove_actions helper."""

    def test_removes_activate_and_after(self):
        html = "Description text.<br/><b>Activate</b> command; <b>Effect</b> something"
        soup = BeautifulSoup(html, "html.parser")
        _detect_and_remove_actions(soup)
        text = soup.get_text().strip()
        assert "Description text." in text
        assert "Activate" not in text

    def test_removes_effect_action(self):
        html = "Some text<br/><b>Effect</b> does a thing"
        soup = BeautifulSoup(html, "html.parser")
        _detect_and_remove_actions(soup)
        assert "Effect" not in soup.get_text()

    def test_no_actions_leaves_soup_unchanged(self):
        html = "Just plain description text with <i>italics</i>."
        soup = BeautifulSoup(html, "html.parser")
        original_text = soup.get_text()
        _detect_and_remove_actions(soup)
        assert soup.get_text() == original_text

    def test_earliest_action_wins(self):
        html = "Text<br/><b>Effect</b> first<br/><b>Activate</b> second"
        soup = BeautifulSoup(html, "html.parser")
        _detect_and_remove_actions(soup)
        # Effect comes first in document order, so everything from Effect onward removed
        assert "Effect" not in soup.get_text()
        assert "Activate" not in soup.get_text()


class TestExtractSaveOutcomes:
    """Tests for _extract_save_outcomes helper."""

    def test_extracts_all_outcomes(self):
        html = (
            "<b>Critical Success</b> Great result<br/>"
            "<b>Success</b> Good result<br/>"
            "<b>Failure</b> Bad result<br/>"
            "<b>Critical Failure</b> Terrible result"
        )
        soup = BeautifulSoup(html, "html.parser")
        outcomes, links = _extract_save_outcomes(soup)
        assert outcomes["critical_success"] == "Great result"
        assert outcomes["success"] == "Good result"
        assert outcomes["failure"] == "Bad result"
        assert outcomes["critical_failure"] == "Terrible result"

    def test_removes_extracted_elements(self):
        html = "<b>Success</b> Good result<br/>remaining text"
        soup = BeautifulSoup(html, "html.parser")
        _extract_save_outcomes(soup)
        text = soup.get_text().strip()
        assert "Success" not in text
        assert "Good result" not in text

    def test_no_outcomes_returns_empty(self):
        html = "<b>Price</b> 10 gp"
        soup = BeautifulSoup(html, "html.parser")
        outcomes, links = _extract_save_outcomes(soup)
        assert outcomes == {}
        assert links == []

    def test_extracts_links_from_outcomes(self):
        html = '<b>Success</b> The <a game-obj="Conditions" aonid="1">stunned</a> condition ends'
        soup = BeautifulSoup(html, "html.parser")
        outcomes, links = _extract_save_outcomes(soup)
        assert outcomes["success"] == "The stunned condition ends"
        assert len(links) == 1


class TestCollapseBrRuns:
    """Tests for _collapse_br_runs helper."""

    def test_three_brs_collapsed_to_two(self):
        html = "text<br/><br/><br/>more"
        soup = BeautifulSoup(html, "html.parser")
        _collapse_br_runs(soup)
        assert len(soup.find_all("br")) == 2

    def test_four_brs_collapsed_to_two(self):
        html = "text<br/><br/><br/><br/>more"
        soup = BeautifulSoup(html, "html.parser")
        _collapse_br_runs(soup)
        assert len(soup.find_all("br")) == 2

    def test_two_brs_unchanged(self):
        html = "text<br/><br/>more"
        soup = BeautifulSoup(html, "html.parser")
        _collapse_br_runs(soup)
        assert len(soup.find_all("br")) == 2

    def test_single_br_unchanged(self):
        html = "text<br/>more"
        soup = BeautifulSoup(html, "html.parser")
        _collapse_br_runs(soup)
        assert len(soup.find_all("br")) == 1

    def test_no_brs(self):
        html = "just text"
        soup = BeautifulSoup(html, "html.parser")
        _collapse_br_runs(soup)
        assert len(soup.find_all("br")) == 0


class TestCleanDescriptionNewlines:
    """Tests for _clean_description_newlines helper."""

    def test_removes_newlines_from_content(self):
        html = "\n.\n"
        soup = BeautifulSoup(html, "html.parser")
        _clean_description_newlines(soup)
        assert "\n" not in soup.get_text()
        assert "." in soup.get_text()

    def test_whitespace_between_tags_becomes_space(self):
        html = "<a>first</a>\n<a>second</a>"
        soup = BeautifulSoup(html, "html.parser")
        _clean_description_newlines(soup)
        text = soup.get_text()
        assert "first" in text
        assert "second" in text
        # Should have space between, not newline
        assert "\n" not in text

    def test_trailing_whitespace_removed(self):
        html = "<b>bold</b>\n"
        soup = BeautifulSoup(html, "html.parser")
        _clean_description_newlines(soup)
        assert "\n" not in str(soup)

    def test_no_newlines_unchanged(self):
        html = "plain text"
        soup = BeautifulSoup(html, "html.parser")
        _clean_description_newlines(soup)
        assert soup.get_text() == "plain text"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestHandleTraitValuePrefixes:
    """The prefix_traits argument, which creatures use to keep their own shape."""

    def test_range_increment_keeps_increment_in_the_value(self):
        # Equipment and creatures both publish it this way; 40 equipment and
        # 918 creature files carry the "increment N feet" form.
        trait = {"name": "range increment 30 feet"}
        handle_trait_value(trait, prefix_traits=["versatile"])
        assert (trait["name"], trait["value"]) == ("range", "increment 30 feet")

    def test_non_numeric_prefix_splits(self):
        trait = {"name": "versatile B"}
        handle_trait_value(trait, prefix_traits=["versatile"])
        assert (trait["name"], trait["value"]) == ("versatile", "B")

    def test_naming_prefixes_switches_off_the_blind_split(self):
        # Otherwise any unknown two-word trait is invented into name + value.
        trait = {"name": "some unknown trait"}
        handle_trait_value(trait, prefix_traits=["versatile"])
        assert trait == {"name": "some unknown trait"}

    def test_without_prefixes_the_blind_split_still_applies(self):
        trait = {"name": "thrown 10 feet"}
        handle_trait_value(trait)
        assert (trait["name"], trait["value"]) == ("thrown", "10 feet")


class TestDefenseWithoutHitPoints:
    """hitpoints requires hp, so hardness and immunities need another place without it."""

    PRINTED = {
        **{"ac": "see text", "fort": "see text", "ref": "see text", "hardness": "5"},
        **{"hp_bt": "see text (BT see text)", "immunities": "object immunities"},
    }
    IMMUNITIES = [
        {"type": "stat_block_section", "subtype": "immunity", "name": "object immunities"}
    ]
    BUCKET = {"type": "stat_block_section", "subtype": "defense"}

    def _defense(self, **fields):
        sb = {"siege_weapon": fields}
        normalize_siege_weapon_fields(sb)
        populate_equipment_buckets_pass({"stat_block": sb})
        return sb["defense"]

    def test_see_text_gives_no_number_and_keeps_the_rest(self):
        expected = self.BUCKET | {"hardness": 5, "immunities": self.IMMUNITIES}
        assert self._defense(**self.PRINTED) == expected

    def test_hardness_and_immunities_stay_without_an_hp_field(self):
        expected = self.BUCKET | {"hardness": 5, "immunities": self.IMMUNITIES}
        assert self._defense(hardness="5", immunities="object immunities") == expected

    def test_numbers_go_under_hitpoints_and_saves(self):
        defense = self._defense(
            **{"ac": "20", "fort": "+15", "ref": "+8", "hardness": "12"},
            **{"hp_bt": "40 (BT 20)", "immunities": "object immunities"},
        )
        assert set(defense) == {"type", "subtype", "ac", "saves", "hitpoints"}
        assert (defense["ac"], defense["saves"]["fort"]["value"]) == (20, 15)
        assert defense["saves"]["ref"]["value"] == 8
        assert defense["hitpoints"] == {
            **{"type": "stat_block_section", "subtype": "hitpoints"},
            **{"hp": 40, "break_threshold": 20, "hardness": 12, "immunities": self.IMMUNITIES},
        }

    def test_a_shield_keeps_its_hardness_without_hp(self):
        sb = {"defense": self.BUCKET | {"hardness": "5"}}
        normalize_shield_fields(sb)
        assert sb["defense"] == self.BUCKET | {"hardness": 5}

    @pytest.mark.parametrize(
        "field, junk, error",
        [
            *((field, "see page 64", ValueError) for field in PRINTED if field != "immunities"),
            *((field, "see text below", ValueError) for field in ("ac", "fort", "ref")),
            ("hardness", "see text", ValueError),
            ("hp_bt", "see text", ValueError),
            ("hp_bt", "see text (BT 20)", ValueError),
            ("hp_bt", "40 (BT 20), see text", ValueError),
            ("hp_bt", "", ValueError),
            ("immunities", ";", AssertionError),
        ],
    )
    def test_anything_else_that_is_not_a_number_fails(self, field, junk, error):
        with pytest.raises(error):
            self._defense(**self.PRINTED | {field: junk})


_MENTAL = '<a href="Traits.aspx?ID=1" game-obj="Traits">mental</a>'
_AUDITORY = '<a href="Traits.aspx?ID=2" game-obj="Traits">auditory</a>'


@pytest.mark.parametrize(
    "line,types,traits,time",
    [
        ("1 minute (envision, Interact)", ["envision", "interact"], [], "1 minute"),
        ("command (focus)", ["command", "focus"], [], None),
        ("command (magical)", ["command"], ["magical"], None),
        (f"command ({_MENTAL}); 1 minute", ["command"], ["mental"], "1 minute"),
        (f"envision, {_AUDITORY}; 1 minute", ["envision"], ["auditory"], "1 minute"),
        (f"envision, {_MENTAL.replace('mental', 'Mental')}", ["envision"], ["Mental"], None),
        (f"10 minutes (command; {_AUDITORY})", ["command"], ["auditory"], "10 minutes"),
        (f"command ({_MENTAL}) ({_AUDITORY})", ["command"], ["mental", "auditory"], None),
        ("Cast a Spell (add 1 action)", ["cast a spell (add 1 action)"], [], None),
        ("Cast a Spell (add one action)", ["cast a spell (add one action)"], [], None),
        ("envision (daily preparations)", ["envision"], [], "daily preparations"),
        (
            "Interact or 10 minutes (concentrate, Interact)",
            ["interact"],
            [],
            "or 10 minutes (concentrate, Interact)",
        ),
        (
            "command or 1 minute (envision) or 2 hours (envision)",
            ["command"],
            [],
            "or 1 minute (envision) or 2 hours (envision)",
        ),
        ("command or envision", ["command or envision"], [], None),
        ("door 2", ["door 2"], [], None),
        ("command, Interact (add 1 action)", ["command", "interact (add 1 action)"], [], None),
        ("command, add 1 action twice", ["command", "add 1 action twice"], [], None),
        ("command, please add 1 action", ["command", "please add 1 action"], [], None),
        ("command (3 days)", ["command"], [], "3 days"),
        ("command; 2 Actions", ["command"], [], "2 Actions"),
        ("command; 10minutes", ["command"], [], "10minutes"),
        ("command, 10 minutes apart", ["command", "10 minutes apart"], [], None),
        ("command, daily preparations only", ["command", "daily preparations only"], [], None),
        ("(manipulate); ", None, ["manipulate"], None),
    ],
)
def test_each_word_of_an_activation_line_has_its_place(line, types, traits, time):
    ability = {}
    assert _parse_activation_content(line, ability) == line.count("<a ")
    assert "links" not in ability
    found = ability.get("activation_types")
    assert (found and [t["value"] for t in found]) == types
    assert [t["name"] for t in ability.get("traits", [])] == traits
    assert ability.get("activation_time") == time


@pytest.mark.parametrize(
    "line,error",
    [
        ("envision, linguistic)", "Unpaired bracket"),
        ("command (mental", "Unpaired bracket"),
        ("1 minute (command); 2 hours", "Two activation times"),
        ("(mental) (mental)", "A trait twice"),
    ],
)
def test_an_activation_line_we_cannot_read_fails(line, error):
    with pytest.raises(AssertionError, match=error):
        _parse_activation_content(line, {})


def test_a_line_break_in_an_activation_line_is_a_space():
    ability = {}
    _parse_activation_content("Cast\na Spell", ability)
    assert ability["activation_types"][0]["value"] == "cast a spell"


def test_a_second_way_keeps_its_trait_as_a_link():
    ability = {"links": ["an earlier link"]}
    assert _parse_activation_content(f"Interact or 1 minute ({_MENTAL})", ability) == 0
    earlier, mental = ability["links"]
    assert (earlier, mental["name"]) == ("an earlier link", "mental")


@pytest.mark.parametrize("trait", [_MENTAL, _MENTAL.replace("mental", "Mental")])
def test_a_trait_link_is_not_kept_as_a_link_too(trait):
    ability = {}
    assert _parse_activation_content(f"command ({trait})", ability) == 1
    [built] = ability["traits"]
    assert (built["type"], built["subtype"]) == ("stat_block_section", "trait")
    assert "links" not in ability
