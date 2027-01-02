"""Unit tests for skill.py helper functions."""

import json
from contextlib import closing
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from jsonschema import ValidationError

from pfsrd2.schema import validate_against_schema
from pfsrd2.skill import (
    _SKILL_BOLD_LABELS,
    KINGDOM_ATTRIBUTES,
    SKILL_ATTRIBUTES,
    _clean_skill_text,
    _content_filter,
    _extract_action_text,
    _extract_key_ability,
    _promote_skill_fields,
    action_extract_pass,
    action_link_pass,
    find_skill,
    parse_skill,
    skill_struct_pass,
)
from pfsrd2.sql import get_db_connection
from pfsrd2.sql.actions import insert_action
from pfsrd2.sql.sources import insert_source
from universal.action_block import extract_action_type_from_name, extract_sample_tasks
from universal.universal import extract_bold_fields, extract_result_blocks
from universal.utils import is_empty, remove_empty_fields, strip_block_tags

_OGL = {"license": "OPEN GAME LICENSE Version 1.0a"}


def _make_skill_section(name, sections=None):
    """Helper to build a minimal struct with a skill section."""
    skill = {
        "type": "stat_block_section",
        "subtype": "skill",
        "name": name,
        "sections": sections or [],
    }
    return {"sections": [skill]}


class TestFindSkill:
    def test_finds_skill_section(self):
        struct = _make_skill_section("Acrobatics (Dex)")
        assert find_skill(struct) is not None
        assert find_skill(struct)["name"] == "Acrobatics (Dex)"

    def test_returns_none_when_no_skill(self):
        struct = {"sections": [{"type": "section", "name": "Foo"}]}
        assert find_skill(struct) is None


class TestExtractKeyAbility:
    def test_character_skill_dex(self):
        struct = _make_skill_section("Acrobatics (Dex)")
        _extract_key_ability(struct)
        skill = find_skill(struct)
        assert skill["key_ability"] == "dex"
        assert skill["skill_type"] == "character_skill"
        assert skill["name"] == "Acrobatics"

    def test_character_skill_int(self):
        struct = _make_skill_section("Arcana (Int)")
        _extract_key_ability(struct)
        skill = find_skill(struct)
        assert skill["key_ability"] == "int"
        assert skill["skill_type"] == "character_skill"

    def test_kingdom_skill(self):
        struct = _make_skill_section("Engineering (Stability)")
        _extract_key_ability(struct)
        skill = find_skill(struct)
        assert skill["key_kingdom_ability"] == "stability"
        assert skill["skill_type"] == "kingdom_skill"
        assert skill["name"] == "Engineering"
        assert "key_ability" not in skill

    def test_no_parens_is_character_skill(self):
        struct = _make_skill_section("Lore")
        _extract_key_ability(struct)
        skill = find_skill(struct)
        assert skill["skill_type"] == "character_skill"
        assert "key_ability" not in skill

    def test_unknown_parens_asserts(self):
        struct = _make_skill_section("Foo (Unknown)")
        with pytest.raises(AssertionError, match="Unknown parenthesized attribute"):
            _extract_key_ability(struct)

    def test_all_character_abilities(self):
        for attr in SKILL_ATTRIBUTES:
            struct = _make_skill_section(f"Test ({attr.title()})")
            _extract_key_ability(struct)
            skill = find_skill(struct)
            assert skill["key_ability"] == attr

    def test_all_kingdom_abilities(self):
        for attr in KINGDOM_ATTRIBUTES:
            struct = _make_skill_section(f"Test ({attr.title()})")
            _extract_key_ability(struct)
            skill = find_skill(struct)
            assert skill["key_kingdom_ability"] == attr


class TestExtractActionTypeFromName:
    def _make_section(self, name):
        return {"name": name, "type": "section"}

    def test_single_action(self):
        section = self._make_section(
            'Balance <span class="action" title="Single Action">[#]</span>'
        )
        extract_action_type_from_name(section)
        assert section["action_type"]["name"] == "One Action"

    def test_two_actions(self):
        section = self._make_section('Disarm <span class="action" title="Two Actions">[##]</span>')
        extract_action_type_from_name(section)
        assert section["action_type"]["name"] == "Two Actions"

    def test_reaction(self):
        section = self._make_section('Grab Edge <span class="action" title="Reaction">[@]</span>')
        extract_action_type_from_name(section)
        assert section["action_type"]["name"] == "Reaction"

    def test_no_action_span(self):
        section = self._make_section("Common Lore Subcategories")
        extract_action_type_from_name(section)
        assert "action_type" not in section

    def test_unknown_title_asserts(self):
        section = self._make_section('Foo <span class="action" title="Unknown Action">[?]</span>')
        with pytest.raises(AssertionError, match="Unknown action title"):
            extract_action_type_from_name(section)


class TestExtractSampleTasks:
    def test_parses_proficiency_levels(self):
        section = {
            "name": "Test",
            "sections": [
                {
                    "name": "Sample Acrobatics Tasks",
                    "text": "<b>Untrained</b> cross a narrow ledge<br/>"
                    "<b>Trained</b> walk a tightrope<br/>"
                    "<b>Expert</b> balance on a razor edge<br/>",
                }
            ],
        }
        extract_sample_tasks(section)
        assert "sample_tasks" in section
        tasks = section["sample_tasks"]
        assert len(tasks) == 3
        assert tasks[0]["proficiency"] == "untrained"
        assert tasks[0]["name"] == "cross a narrow ledge"
        assert tasks[1]["proficiency"] == "trained"
        assert tasks[2]["proficiency"] == "expert"

    def test_comma_separated_tasks(self):
        section = {
            "name": "Test",
            "sections": [
                {
                    "name": "Sample Tasks",
                    "text": "<b>Untrained</b> task one, task two, task three<br/>",
                }
            ],
        }
        extract_sample_tasks(section)
        tasks = section["sample_tasks"]
        assert len(tasks) == 3
        assert all(t["proficiency"] == "untrained" for t in tasks)
        assert tasks[0]["name"] == "task one"
        assert tasks[1]["name"] == "task two"
        assert tasks[2]["name"] == "task three"

    def test_non_sample_tasks_preserved(self):
        section = {
            "name": "Test",
            "sections": [
                {"name": "Other Section", "text": "keep me"},
                {
                    "name": "Sample Tasks",
                    "text": "<b>Trained</b> a task<br/>",
                },
            ],
        }
        extract_sample_tasks(section)
        assert len(section["sections"]) == 1
        assert section["sections"][0]["name"] == "Other Section"
        assert len(section["sample_tasks"]) == 1

    def test_no_sample_tasks_no_field(self):
        section = {
            "name": "Test",
            "sections": [{"name": "Other", "text": "nothing here"}],
        }
        extract_sample_tasks(section)
        assert "sample_tasks" not in section

    def test_all_proficiency_levels(self):
        section = {
            "name": "Test",
            "sections": [
                {
                    "name": "Sample Tasks",
                    "text": "<b>Untrained</b> a<br/>"
                    "<b>Trained</b> b<br/>"
                    "<b>Expert</b> c<br/>"
                    "<b>Master</b> d<br/>"
                    "<b>Legendary</b> e<br/>",
                }
            ],
        }
        extract_sample_tasks(section)
        levels = [t["proficiency"] for t in section["sample_tasks"]]
        assert levels == ["untrained", "trained", "expert", "master", "legendary"]


class TestExtractBoldFields:
    def test_extracts_requirement(self):
        section = {}
        text = "<b>Requirements</b> You have a shield raised."
        extract_bold_fields(section, BeautifulSoup(text, "html.parser"), _SKILL_BOLD_LABELS)
        assert section["requirement"] == "You have a shield raised."

    def test_singular_requirement_normalizes(self):
        section = {}
        text = "<b>Requirement</b> You are trained."
        extract_bold_fields(section, BeautifulSoup(text, "html.parser"), _SKILL_BOLD_LABELS)
        assert section["requirement"] == "You are trained."

    def test_extracts_trigger(self):
        section = {}
        text = "<b>Trigger</b> An enemy hits you."
        extract_bold_fields(section, BeautifulSoup(text, "html.parser"), _SKILL_BOLD_LABELS)
        assert section["trigger"] == "An enemy hits you."

    def test_extracts_frequency(self):
        section = {}
        text = "<b>Frequency</b> once per day"
        extract_bold_fields(section, BeautifulSoup(text, "html.parser"), _SKILL_BOLD_LABELS)
        assert section["frequency"] == "once per day"

    def test_extracts_cost(self):
        section = {}
        text = "<b>Cost</b> 1 Focus Point"
        extract_bold_fields(section, BeautifulSoup(text, "html.parser"), _SKILL_BOLD_LABELS)
        assert section["cost"] == "1 Focus Point"

    def test_strips_trailing_semicolon(self):
        section = {}
        text = "<b>Requirements</b> You have a shield raised;"
        extract_bold_fields(section, BeautifulSoup(text, "html.parser"), _SKILL_BOLD_LABELS)
        assert section["requirement"] == "You have a shield raised"

    def test_multiple_fields(self):
        section = {}
        text = "<b>Requirements</b> trained;<b>Trigger</b> enemy moves"
        extract_bold_fields(section, BeautifulSoup(text, "html.parser"), _SKILL_BOLD_LABELS)
        assert section["requirement"] == "trained"
        assert section["trigger"] == "enemy moves"

    def test_ignores_unknown_bold(self):
        section = {}
        text = "<b>Unknown</b> some text"
        extract_bold_fields(section, BeautifulSoup(text, "html.parser"), _SKILL_BOLD_LABELS)
        assert "unknown" not in section


class TestExtractResultBlocks:
    def test_extracts_all_results(self):
        section = {}
        html = (
            "<b>Critical Success</b> You do great."
            "<b>Success</b> You do OK."
            "<b>Failure</b> You fail."
            "<b>Critical Failure</b> You fail badly."
        )
        bs = BeautifulSoup(html, "html.parser")
        extract_result_blocks(section, bs)
        assert section["critical_success"] == "You do great."
        assert section["success"] == "You do OK."
        assert section["failure"] == "You fail."
        assert section["critical_failure"] == "You fail badly."

    def test_partial_results(self):
        section = {}
        html = "<b>Success</b> You succeed.<b>Failure</b> You fail."
        bs = BeautifulSoup(html, "html.parser")
        extract_result_blocks(section, bs)
        assert section["success"] == "You succeed."
        assert section["failure"] == "You fail."
        assert "critical_success" not in section
        assert "critical_failure" not in section

    def test_non_result_bold_preserved(self):
        section = {}
        html = "<b>Note</b> This is important.<b>Success</b> You succeed."
        bs = BeautifulSoup(html, "html.parser")
        extract_result_blocks(section, bs)
        assert section["success"] == "You succeed."
        # The non-result bold should still be in the soup
        remaining = str(bs)
        assert "Note" in remaining

    def test_result_blocks_removed_from_soup(self):
        section = {}
        html = "Some text.<b>Success</b> You succeed.<b>Failure</b> You fail."
        bs = BeautifulSoup(html, "html.parser")
        extract_result_blocks(section, bs)
        remaining = str(bs)
        assert "Success" not in remaining
        assert "Failure" not in remaining
        assert "Some text." in remaining


class TestIsEmpty:
    def test_noneis_empty(self):
        assert is_empty(None) is True

    def test_empty_stringis_empty(self):
        assert is_empty("") is True

    def test_empty_listis_empty(self):
        assert is_empty([]) is True

    def test_empty_dictis_empty(self):
        assert is_empty({}) is True

    def test_nonempty_string(self):
        assert is_empty("hello") is False

    def test_nonempty_list(self):
        assert is_empty([1]) is False

    def test_nonempty_dict(self):
        assert is_empty({"a": 1}) is False

    def test_zero_is_not_empty(self):
        assert is_empty(0) is False

    def test_false_is_not_empty(self):
        assert is_empty(False) is False


class TestRemoveEmptyFields:
    def test_removes_empty_string(self):
        obj = {"a": "hello", "b": ""}
        remove_empty_fields(obj)
        assert obj == {"a": "hello"}

    def test_removes_none(self):
        obj = {"a": 1, "b": None}
        remove_empty_fields(obj)
        assert obj == {"a": 1}

    def test_removes_empty_list(self):
        obj = {"a": [1], "b": []}
        remove_empty_fields(obj)
        assert obj == {"a": [1]}

    def test_removes_empty_dict(self):
        obj = {"a": {"x": 1}, "b": {}}
        remove_empty_fields(obj)
        assert obj == {"a": {"x": 1}}

    def test_recursive_dict(self):
        obj = {"a": {"b": {"c": ""}}}
        remove_empty_fields(obj)
        assert obj == {}

    def test_recursive_list(self):
        obj = {"a": [{"b": ""}]}
        remove_empty_fields(obj)
        assert obj == {}

    def test_preserves_nonempty(self):
        obj = {"a": "x", "b": 0, "c": False, "d": [1], "e": {"f": "g"}}
        remove_empty_fields(obj)
        assert obj == {"a": "x", "b": 0, "c": False, "d": [1], "e": {"f": "g"}}

    def test_list_filtering(self):
        obj = {"items": [{"a": ""}, {"b": "keep"}]}
        remove_empty_fields(obj)
        assert obj == {"items": [{"b": "keep"}]}


class TestStripBlockTags:
    def test_unwraps_p_tags(self):
        struct = {"text": "<p>Hello world</p>"}
        strip_block_tags(struct)
        assert "<p" not in struct["text"]
        assert "Hello world" in struct["text"]

    def test_unwraps_nonempty_div(self):
        struct = {"text": '<div class="something">Content</div>'}
        strip_block_tags(struct)
        assert "<div" not in struct["text"]
        assert "Content" in struct["text"]

    def test_decomposes_empty_div(self):
        struct = {"text": '<div class="clear"></div>More text'}
        strip_block_tags(struct)
        assert "<div" not in struct["text"]
        assert "More text" in struct["text"]

    def test_no_block_tags_unchanged(self):
        struct = {"text": "plain text with <b>bold</b>"}
        strip_block_tags(struct)
        assert struct["text"] == "plain text with <b>bold</b>"

    def test_recursive(self):
        struct = {"inner": {"text": "<p>nested</p>"}}
        strip_block_tags(struct)
        assert "<p" not in struct["inner"]["text"]

    def test_recursive_list(self):
        struct = {"items": [{"text": "<p>in list</p>"}]}
        strip_block_tags(struct)
        assert "<p" not in struct["items"][0]["text"]


class TestContentFilter:
    def _make_soup(self, html):
        return BeautifulSoup(html, "html.parser")

    def test_strips_nav_before_hr(self):
        soup = self._make_soup('<div id="main"><nav>Nav</nav><a>Link</a><hr/><h1>Title</h1></div>')
        _content_filter(soup)
        main = soup.find(id="main")
        assert main.find("nav") is None
        assert main.find("hr") is None
        assert main.find("h1") is not None

    def test_unwraps_span_containing_h1(self):
        soup = self._make_soup('<div id="main"><span><h1>Skill Name</h1></span></div>')
        _content_filter(soup)
        main = soup.find(id="main")
        # span should be unwrapped, h1 should remain
        assert main.find("span") is None
        assert main.find("h1") is not None

    def test_no_main_div_is_noop(self):
        soup = self._make_soup("<div>No main here</div>")
        _content_filter(soup)
        assert "No main here" in str(soup)

    def test_no_hr_keeps_content(self):
        soup = self._make_soup('<div id="main"><h1>Title</h1><p>Content</p></div>')
        _content_filter(soup)
        assert soup.find("h1") is not None
        assert soup.find("p") is not None

    def test_only_first_span_with_h1_unwrapped(self):
        soup = self._make_soup(
            '<div id="main">' "<span><h1>Title</h1></span>" "<span>Other span</span>" "</div>"
        )
        _content_filter(soup)
        main = soup.find(id="main")
        # First span unwrapped, second span preserved
        spans = main.find_all("span")
        assert len(spans) == 1
        assert "Other span" in spans[0].text


_BALANCE = '<a aonid="28" game-obj="Actions">Balance</a>'


class TestActionExtractPass:
    def _make_struct(self, action_sections, section_name="Untrained Actions"):
        skill = {
            "type": "stat_block_section",
            "subtype": "skill",
            "name": "TestSkill",
            "sections": [],
        }
        actions_section = {
            "name": section_name,
            "type": "section",
            "sections": action_sections,
        }
        return {"name": "TestSkill", "type": "skill", "sections": [skill, actions_section]}

    def test_extracts_action_with_source(self):
        action = {
            "name": _BALANCE,
            "type": "section",
            "text": '<b>Source</b> <a href="/Sources.aspx?ID=1">Core Rulebook pg. 1</a>',
            "sections": [],
        }
        struct = self._make_struct([action])
        action_extract_pass(struct)
        skill = find_skill(struct)
        assert "actions" in skill
        assert skill["actions"][0]["subtype"] == "skill_action"
        assert skill["actions"][0]["name"] == _BALANCE

    def test_trained_flag_set(self):
        action = {
            "name": _BALANCE,
            "type": "section",
            "text": '<b>Source</b> <a href="/Sources.aspx?ID=1">Core Rulebook pg. 1</a>',
            "sections": [],
        }
        struct = self._make_struct([action], section_name="Trained Actions")
        action_extract_pass(struct)
        skill = find_skill(struct)
        assert skill["actions"][0]["trained"] is True

    def test_untrained_flag_set(self):
        action = {
            "name": _BALANCE,
            "type": "section",
            "text": '<b>Source</b> <a href="/Sources.aspx?ID=1">Core Rulebook pg. 1</a>',
            "sections": [],
        }
        struct = self._make_struct([action], section_name="Untrained Actions")
        action_extract_pass(struct)
        skill = find_skill(struct)
        assert skill["actions"][0]["trained"] is False

    def test_descriptive_section_attached_to_preceding_action(self):
        real_action = {
            "name": _BALANCE,
            "type": "section",
            "text": '<b>Source</b> <a href="/Sources.aspx?ID=1">Core Rulebook pg. 1</a>',
            "sections": [],
        }
        descriptive = {
            "name": "Table of DCs",
            "type": "section",
            "text": "Some table data",
            "sections": [],
        }
        struct = self._make_struct([real_action, descriptive])
        action_extract_pass(struct)
        skill = find_skill(struct)
        assert len(skill["actions"]) == 1
        assert "sections" in skill["actions"][0]
        assert skill["actions"][0]["sections"][0]["name"] == "Table of DCs"

    def test_related_feats_skipped(self):
        related = {
            "name": "Related Feats",
            "type": "section",
            "text": "Some feats",
            "sections": [],
        }
        action = {
            "name": _BALANCE,
            "type": "section",
            "text": '<b>Source</b> <a href="/Sources.aspx?ID=1">Core Rulebook pg. 1</a>',
            "sections": [],
        }
        struct = self._make_struct([related, action])
        action_extract_pass(struct)
        skill = find_skill(struct)
        assert len(skill["actions"]) == 1
        assert skill["actions"][0]["name"] == _BALANCE

    def test_non_actions_section_preserved(self):
        other = {"name": "Description", "type": "section", "text": "Desc"}
        skill = {
            "type": "stat_block_section",
            "subtype": "skill",
            "name": "TestSkill",
            "sections": [],
        }
        struct = {"name": "TestSkill", "type": "skill", "sections": [skill, other]}
        action_extract_pass(struct)
        assert any(s.get("name") == "Description" for s in struct["sections"])

    def test_no_actions_no_key(self):
        skill = {
            "type": "stat_block_section",
            "subtype": "skill",
            "name": "TestSkill",
            "sections": [],
        }
        struct = {"name": "TestSkill", "type": "skill", "sections": [skill]}
        action_extract_pass(struct)
        assert "actions" not in find_skill(struct)


class TestExtractActionText:
    def test_extracts_traits(self):
        section = {
            "text": '<span class="trait"><a href="/Traits.aspx?ID=1">Auditory</a></span> Some text',
            "sections": [],
        }
        _extract_action_text(section)
        assert "traits" in section
        assert section["traits"][0]["name"] == "Auditory"
        assert "<span" not in section["text"]

    def test_extracts_source(self):
        section = {
            "text": '<b>Source</b> <a href="/Sources.aspx?ID=1">Core Rulebook pg. 240</a><br/>Description here',
            "sections": [],
        }
        _extract_action_text(section)
        assert "source" in section

    def test_two_books_fail(self):
        section = {
            "text": '<b>Source</b> <a href="/S">Core pg. 1</a>, <a href="/S">GM Core pg. 2</a><br/>X',
            "sections": [],
        }
        with pytest.raises(AssertionError, match="Skill action cites 2 books"):
            _extract_action_text(section)

    def test_extracts_fields_from_pre_hr(self):
        section = {
            "text": "<b>Requirements</b> You have a shield raised<hr/>Description text",
            "sections": [],
        }
        _extract_action_text(section)
        assert section["requirement"] == "You have a shield raised"
        assert "Description text" in section["text"]

    def test_extracts_result_blocks(self):
        section = {
            "text": "<b>Success</b> You succeed.<b>Failure</b> You fail.",
            "sections": [],
        }
        _extract_action_text(section)
        assert section["success"] == "You succeed."
        assert section["failure"] == "You fail."

    def test_strips_leading_trailing_br(self):
        section = {
            "text": "<br/><br/>Some text<br/>",
            "sections": [],
        }
        _extract_action_text(section)
        assert section["text"] == "Some text"

    def test_strips_letter_spacing_spans(self):
        section = {
            "text": '<span style="letter-spacing:5px"> </span>Content',
            "sections": [],
        }
        _extract_action_text(section)
        assert "<span" not in section["text"]
        assert "Content" in section["text"]


class TestConvertSkillText:
    def test_leaves_html_for_markdown_pass(self):
        # markdown_pass validates the tags and converts; converting here would skip that.
        skill = {"text": "<b>Trained</b> text"}
        _clean_skill_text(skill)
        assert skill["text"] == "<b>Trained</b> text"

    def test_strips_nethys_note(self):
        skill = {"text": "<i>Note from Nethys: blah blah</i>Real content"}
        _clean_skill_text(skill)
        assert "Nethys" not in skill.get("text", "")

    def test_strips_details_tags(self):
        skill = {"text": "<details>Widget</details>Content"}
        _clean_skill_text(skill)
        assert "details" not in skill.get("text", "")
        assert "Content" in skill.get("text", "")

    def test_no_text_is_noop(self):
        skill = {"name": "Test"}
        _clean_skill_text(skill)
        assert "text" not in skill


class TestSkillStructPassSources:
    def test_every_book_is_kept(self):
        text = '<b>Source</b> <a href="/S">Core pg. 1</a>, <a href="/S">GM Core pg. 2</a><br/>Body'
        section = {"name": "X", "text": text, "sections": []}
        struct = {"name": "X", "sections": [section]}
        skill_struct_pass(struct)
        assert [s["name"] for s in section["sources"]] == ["Core", "GM Core"]
        assert [s["name"] for s in struct["sources"]] == ["Core", "GM Core"]
        assert section["text"] == "Body"


class TestPromoteSkillFields:
    def test_promotes_name_and_sources(self):
        skill = {
            "name": "Acrobatics",
            "sources": [{"name": "CR", "type": "source"}],
            "type": "stat_block_section",
            "subtype": "skill",
        }
        struct = {"skill": skill, "sections": []}
        _promote_skill_fields(struct, skill)
        assert struct["name"] == "Acrobatics"
        assert struct["sources"] == [{"name": "CR", "type": "source"}]
        assert "sources" not in skill

    def test_retains_key_ability_in_skill(self):
        skill = {
            "name": "Test",
            "sources": [],
            "key_ability": "dex",
            "skill_type": "character_skill",
            "type": "stat_block_section",
            "subtype": "skill",
        }
        struct = {"skill": skill, "sections": []}
        _promote_skill_fields(struct, skill)
        assert "key_ability" not in struct
        assert "skill_type" not in struct
        assert skill["key_ability"] == "dex"
        assert skill["skill_type"] == "character_skill"

    def test_retains_kingdom_ability_in_skill(self):
        skill = {
            "name": "Test",
            "sources": [],
            "key_kingdom_ability": "stability",
            "skill_type": "kingdom_skill",
            "type": "stat_block_section",
            "subtype": "skill",
        }
        struct = {"skill": skill, "sections": []}
        _promote_skill_fields(struct, skill)
        assert "key_kingdom_ability" not in struct
        assert skill["key_kingdom_ability"] == "stability"

    def test_retains_links_in_skill(self):
        skill = {
            "name": "Test",
            "sources": [],
            "links": [{"name": "link1"}],
            "type": "stat_block_section",
            "subtype": "skill",
        }
        struct = {"skill": skill, "sections": []}
        _promote_skill_fields(struct, skill)
        assert "links" not in struct
        assert skill["links"] == [{"name": "link1"}]


class TestDegreeEffectsSurviveTheCopyLists:
    """skill.py rebuilds its section from a fixed key list, twice.

    _extract_action_text copies chosen keys OFF the parsed ability, and
    _strip_action_fields removes chosen keys when a section stops being an
    action. A degree field missing from either list is dropped in silence:
    the first drops the structure, the second leaves it on an object whose
    schema has no degrees and fails the parse. Both lists are now derived from
    DEGREE_FIELDS_WITH_EFFECTS, and these pin that they stay derived.
    """

    ACTION_TEXT = (
        "<b>Trip</b> You try to knock a creature down.<hr/>"
        "<b>Critical Success</b> The target falls and takes 1d6 bludgeoning damage."
        "<b>Failure</b> You have no effect."
    )

    def test_the_copy_list_carries_degree_effects_off_the_ability(self):
        section = {"name": "Trip", "text": self.ACTION_TEXT}
        _extract_action_text(section)
        effects = section["degree_effects"]
        assert [e["degree"] for e in effects] == ["critical_success"]
        assert effects[0]["damage"][0]["formula"] == "1d6"
        assert effects[0]["damage"][0]["damage_type"] == "bludgeoning"

    def test_reclassifying_a_section_strips_degree_effects_with_the_degrees(self):
        from pfsrd2.skill import _strip_action_fields

        section = {"name": "Trip", "text": self.ACTION_TEXT}
        _extract_action_text(section)
        assert "degree_effects" in section
        _strip_action_fields(section)
        assert "degree_effects" not in section, (
            "a plain section has no degrees, so structure describing one is "
            "rejected by the schema"
        )
        assert "critical_success" not in section


class TestActionLinks:
    """Actions are records of their own; a skill's copy names its record."""

    def _struct(self, *sections):
        struct = _make_skill_section("Medicine")
        struct["sections"].append(
            {"type": "section", "name": "Medicine Trained Actions", "sections": list(sections)}
        )
        action_extract_pass(struct)
        return find_skill(struct)["actions"]

    def _action(self, link='<a aonid="57" game-obj="Actions">Treat Wounds</a>'):
        source = '<b>Source</b> <a aonid="1" game-obj="Sources">Core Rulebook pg. 249</a>'
        return {"name": link, "type": "section", "sections": [], "text": f"{source}<hr/>You treat."}

    def test_heading_gives_the_action_id(self):
        (action,) = self._struct(self._action())
        assert (action["game-obj"], action["aonid"]) == ("Actions", 57)

    def test_heading_linking_something_else_fails(self):
        with pytest.raises(AssertionError, match="Not an action"):
            self._struct(self._action('<a aonid="57" game-obj="Feats">Treat Wounds</a>'))

    def test_degrees_after_a_table_go_to_the_action_before_it(self):
        table = {
            "name": "Treat Wounds",
            "type": "section",
            "sections": [],
            "text": "* Optional.<br/><br/><b>Success</b> It heals.",
        }
        (action,) = self._struct(self._action(), table)
        assert action["success"] == "It heals."
        assert "success" not in action["sections"][0]

    def test_degrees_the_action_already_has_fail(self):
        action = self._action()
        action["text"] += "<br/><b>Success</b> It heals."
        table = {"name": "Table", "type": "section", "text": "<b>Success</b> It heals more."}
        with pytest.raises(AssertionError, match="two results"):
            self._struct(action, table)

    def test_description_before_the_first_action_stays_a_section(self):
        intro = {"name": "Common Lore Subcategories", "type": "section", "text": "Many."}
        struct = _make_skill_section("Lore")
        struct["sections"].append(
            {"type": "section", "name": "Lore Trained Actions", "sections": [intro, self._action()]}
        )
        action_extract_pass(struct)
        assert intro in struct["sections"]
        assert not find_skill(struct)["actions"][0]["sections"]

    def test_degrees_with_no_action_before_them_fail(self):
        table = {"name": "Table", "type": "section", "text": "<b>Success</b> It heals."}
        with pytest.raises(AssertionError, match="no action before them"):
            self._struct(table)

    @pytest.mark.parametrize(
        "row, error",
        [
            (None, "is not in pfsrd2.db"),
            (("Treat Disease", "legacy"), "links legacy treat disease"),
            (("Treat Wounds", "remastered"), "links remastered treat wounds"),
        ],
    )
    def test_record_must_exist_and_agree(self, tmp_path, monkeypatch, row, error):
        struct = self._linked(tmp_path, monkeypatch, row)
        with pytest.raises(AssertionError, match=error):
            action_link_pass(struct)

    def test_record_gives_the_game_id(self, tmp_path, monkeypatch):
        struct = self._linked(tmp_path, monkeypatch, ("Treat Wounds", "legacy"))
        action_link_pass(struct)
        assert struct["skill"]["actions"][0]["game-id"] == "abc"

    def _linked(self, tmp_path, monkeypatch, row):
        db = str(tmp_path / "pfsrd2.db")
        with closing(get_db_connection(db)) as conn:
            if row:
                name, edition = row
                insert_action(
                    conn.cursor(),
                    {"game-id": "abc", "aonid": 57, "name": name, "edition": edition},
                )
                conn.commit()
        monkeypatch.setattr("pfsrd2.skill.get_db_path", lambda name: db)
        action = {"name": "Treat Wounds", "aonid": 57}
        return {"name": "Medicine", "edition": "legacy", "skill": {"actions": [action]}}

    def test_a_page_is_parsed_with_its_links(self, tmp_path, monkeypatch):
        self._linked(tmp_path, monkeypatch, ("Treat Wounds", "legacy"))
        monkeypatch.setattr("pfsrd2.sql.get_db_path", lambda name: str(tmp_path / name))
        monkeypatch.setattr("pfsrd2.license.get_db_path", lambda name: str(tmp_path / name))
        credit = {"name": "Core Rulebook", "type": "section", "text": "credit"}
        ogl = {"name": "OPEN GAME LICENSE Version 1.0a", "type": "section", "sections": [credit]}
        (tmp_path / "open_game_license_version_10a.json").write_text(json.dumps(ogl))
        with closing(get_db_connection(str(tmp_path / "pfsrd2.db"))) as conn:
            book = {"game-id": "crb", "name": "Core Rulebook", "edition": "legacy", "license": _OGL}
            insert_source(conn.cursor(), book)
            conn.commit()
        source = '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Core Rulebook pg. 249</i></a>'
        icon = '<span class="action" title="Single Action" role="img">[x]</span>'
        page = tmp_path / "Skills.aspx.ID_10.html"
        page.write_text(
            '<html><body><div id="main"><span>Skills</span><hr><span>'
            f'<h1 class="title"><a href="Skills.aspx?ID=10">Medicine</a> (Wis)</h1>{source}<br>'
            f'You patch up.<h1 class="title">Medicine Trained Actions</h1><h2 class="title">'
            f'<a href="Actions.aspx?ID=57">Treat Wounds</a> {icon}</h2>{source}<hr>You treat.'
            "</span></div></body></html>"
        )
        out = tmp_path / "data"
        options = {"stdout": False, "dryrun": False, "skip_schema": False, "output": str(out)}
        parse_skill(str(page), SimpleNamespace(**options))
        (path,) = out.rglob("*.json")
        struct = json.loads(path.read_text())
        (action,) = struct["skill"]["actions"]
        assert (action["aonid"], action["game-id"]) == (57, "abc")

        link = {key: action.pop(key) for key in ("aonid", "game-id", "game-obj")}
        for key, value in link.items():
            action[key] = value
            with pytest.raises(ValidationError, match=f"dependency of '{key}'"):
                validate_against_schema(struct, "skill.schema.json")
            del action[key]
        # as in the 1.0 files already published
        validate_against_schema(struct, "skill.schema.json")
