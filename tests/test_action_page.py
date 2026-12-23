"""Tests for pfsrd2/action_page.py and pfsrd2/sql/actions.py. Pages are built as AoN lays them out."""

import json
import sqlite3
from types import SimpleNamespace

import pytest

from pfsrd2 import action_page
from pfsrd2.action_page import (
    CHECKS_IN_TEXT,
    ITEM_ACTIVATIONS,
    action_struct_pass,
    alternate_link_pass,
    checks_in_text_pass,
    find_action,
    parse_action,
    restructure_action_pass,
    write_action,
)
from pfsrd2.action_pairs import LEGACY_ACTIONS, REMASTERED_ACTIONS
from pfsrd2.sql import dict_factory
from pfsrd2.sql.actions import (
    check_action_pairs,
    create_actions_table,
    fetch_action_by_link,
    fetch_actions_by_name,
    insert_action,
)
from universal.universal import parse_universal
from universal.utils import content_filter

_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Core Rulebook pg. 240</i></a>'


def _icon(title):
    return f'<span class="action" title="{title}" role="img">[x]</span>'


def _parse(tmp_path, body, icons="", name="Squeeze"):
    page = tmp_path / "Actions.aspx.ID_31.html"
    page.write_text(
        '<html><body><div id="main"><span>Actions | Activities</span><hr><span>'
        f'<h1 class="title"><a href="Actions.aspx?ID=31">{name}</a> {icons} </h1>{body}'
        "</span></div></body></html>"
    )
    details = parse_universal(
        str(page),
        max_title=4,
        cssclass="main",
        pre_filters=[content_filter, action_page.action_icon_filter],
    )
    struct = restructure_action_pass(details)
    action_struct_pass(struct)
    return struct, find_action(struct)


def test_fields_stop_at_the_rule(tmp_path):
    struct, action = _parse(
        tmp_path,
        f"{_SOURCE}<br><b>Requirements</b> You have a fly Speed.<hr>You turn.<br><br>"
        "<b>Success</b> You succeed.<br><b>Failure</b> You fall.",
        _icon("Single Action"),
    )
    assert struct["name"] == action["name"] == "Squeeze"
    assert [s["name"] for s in struct["sources"]] == ["Core Rulebook"]
    assert action["action_type"]["name"] == "One Action"
    assert action["requirement"] == "You have a fly Speed."
    assert action["text"] == "You turn."
    assert (action["success"], action["failure"]) == ("You succeed.", "You fall.")


@pytest.mark.parametrize(
    "first, word, second, expected",
    [
        ("Single Action", "or", "Two Actions", "One or Two Actions"),
        ("Free Action", "or", "Single Action", "Free Action or Single Action"),
        ("Single Action", "to", "Three Actions", "One to Three Actions"),
    ],
)
def test_action_range_in_the_title(tmp_path, first, word, second, expected):
    _, action = _parse(tmp_path, f"{_SOURCE}<hr>Go.", f"{_icon(first)}  {word}  {_icon(second)}")
    assert action["action_type"]["name"] == expected


def test_icon_in_the_description_is_kept(tmp_path):
    _, action = _parse(tmp_path, f"{_SOURCE}<hr>Spend {_icon('Two Actions')} to go.")
    assert "action_type" not in action
    assert 'title="Two Actions"' in action["text"]


def test_icon_opening_the_description_fails(tmp_path):
    with pytest.raises(AssertionError, match="starts with an action icon"):
        _parse(tmp_path, f"{_SOURCE}<hr>{_icon('Two Actions')} You go.")


def test_skill_line_directly_before_the_rule(tmp_path):
    _, action = _parse(
        tmp_path,
        f'{_SOURCE}<br><b>Skill </b><u><a href="Skills.aspx?ID=1">Acrobatics (Trained)</a></u>'
        "<hr>You contort yourself.",
    )
    (check,) = action["checks"]
    assert (check["subtype"], check["name"], check["trained"]) == (
        "action_skill",
        "Acrobatics",
        True,
    )
    assert check["link"]["aonid"] == 1
    assert action["text"] == "You contort yourself."


def test_unknown_skill_line_fails(tmp_path):
    with pytest.raises(AssertionError, match="Unknown skill"):
        _parse(
            tmp_path, f'{_SOURCE}<br><b>Skill </b><u><a href="Skills.aspx?ID=1">Luck</a></u><hr>Go.'
        )


def test_scaling_after_a_second_rule(tmp_path):
    _, action = _parse(
        tmp_path,
        f"{_SOURCE}<hr>You blast.<br><br><b>Success</b> Full damage."
        "<hr><b>Level (+4)</b> The damage increases by one die.",
    )
    (scaling,) = action["heightened"]
    assert (scaling["increment"], scaling["text"]) == (4, "The damage increases by one die.")
    assert (action["text"], action["success"]) == ("You blast.", "Full damage.")


def test_special_after_a_second_rule(tmp_path):
    _, action = _parse(tmp_path, f"{_SOURCE}<hr>You shift.<hr><b>Special</b> Only once.")
    assert (action["text"], action["special"]) == ("You shift.", "Only once.")


def test_other_text_after_a_second_rule_fails(tmp_path):
    with pytest.raises(AssertionError, match="unparsed text after a rule"):
        _parse(tmp_path, f"{_SOURCE}<hr>You shift.<hr>You shift again.")


def test_called_action_becomes_a_link(tmp_path):
    _, action = _parse(
        tmp_path,
        f'{_SOURCE}<hr>You defend.<div class="calledAction"><h3 class="title">'
        f'<a href="Actions.aspx?ID=98">Raise a Shield</a></h3>{_SOURCE}<hr>You raise it.</div>',
    )
    assert action["text"] == "You defend."
    assert [(link["name"], link["aonid"]) for link in action["links"]] == [("Raise a Shield", 98)]


def test_degrees_printed_after_a_table_belong_to_the_action(tmp_path):
    _, action = _parse(
        tmp_path,
        f'{_SOURCE}<hr>You treat it.<h3 class="title">Treat Wounds</h3>'
        "<table><tr><td>Trained</td></tr></table> * Optional.<br><br>"
        "<b>Success</b> It heals.<br><b>Critical Failure</b> It takes 1d8 damage.",
    )
    assert (action["success"], action["critical_failure"]) == (
        "It heals.",
        "It takes 1d8 damage.",
    )
    (section,) = action["sections"]
    assert "Trained" in section["text"] and "Optional" in section["text"]
    assert "heals" not in section["text"]


def test_sample_tasks_keep_their_introduction(tmp_path):
    _, action = _parse(
        tmp_path,
        f'{_SOURCE}<hr>You recall.<h3 class="title">Sample Recall Knowledge Tasks</h3>'
        "These examples use Society.<br><b>Untrained</b> a ruler<br><b>Master</b> a court",
    )
    assert [(t["proficiency"], t["name"]) for t in action["sample_tasks"]] == [
        ("untrained", "a ruler"),
        ("master", "a court"),
    ]
    assert [s["text"] for s in action["sections"]] == ["These examples use Society."]


@pytest.mark.parametrize("name", ["", "(concentration)"])
def test_page_without_a_name_fails(tmp_path, name):
    with pytest.raises(AssertionError, match="no action name"):
        _parse(tmp_path, f"{_SOURCE}<hr>Go.", name=name)


def test_page_without_a_source_fails(tmp_path):
    with pytest.raises(AssertionError, match="has no source"):
        _parse(tmp_path, "Go.")


def test_only_listed_item_activations_are_skipped(monkeypatch):
    parsed = []

    def struct(filename, options):
        parsed.append(filename)

    monkeypatch.setattr(action_page, "_action_struct", struct)
    options = SimpleNamespace(stdout=True, dryrun=True)
    monkeypatch.setattr(action_page.json, "dumps", lambda *a, **k: "")
    parse_action(f"Actions.aspx.ID_{min(ITEM_ACTIVATIONS)}.html", options)
    parse_action("Actions.aspx.ID_79.html", options)
    assert parsed == ["Actions.aspx.ID_79.html"]


def _escape(*skills):
    links = [{"name": s, "game-obj": "Skills", "aonid": 1} for s in skills]
    return {"name": "Escape", "aonid": 2296, "action": {"name": "Escape", "links": links}}


def test_escape_allows_a_modifier_that_is_not_a_skill():
    struct = _escape("Athletics", "Thievery", "Acrobatics")
    checks_in_text_pass(struct)
    checks = struct["action"]["checks"]
    assert [(c["subtype"], c["name"]) for c in checks] == [
        ("action_modifier", "Unarmed Attack"),
        ("action_skill", "Acrobatics"),
        ("action_skill", "Athletics"),
    ]
    assert {c["name"]: c["link"]["aonid"] for c in checks[1:]} == CHECKS_IN_TEXT[2296][1]


def test_escape_fails_when_the_page_stops_linking_a_skill():
    with pytest.raises(AssertionError, match="no longer links"):
        checks_in_text_pass(_escape("Athletics"))


def test_alternate_link_goes_both_ways():
    legacy, remastered = {"aonid": 79, "edition": "legacy"}, {"aonid": 2296}
    remastered["edition"] = "remastered"
    alternate_link_pass(legacy)
    alternate_link_pass(remastered)
    assert (legacy["alternate_link"]["aonid"], legacy["alternate_link"]["alternate_type"]) == (
        2296,
        "remastered",
    )
    assert (
        remastered["alternate_link"]["aonid"],
        remastered["alternate_link"]["alternate_type"],
    ) == (79, "legacy")


def test_no_action_is_both_legacy_and_remastered():
    assert not REMASTERED_ACTIONS.keys() & LEGACY_ACTIONS.keys()


def _written(aonid, name="Change Shape"):
    return {
        "aonid": aonid,
        "name": name,
        "game-obj": "Actions",
        "sources": [{"name": "Ancestry Guide"}],
    }


def test_two_actions_of_one_name_get_their_own_files(tmp_path):
    write_action(_written(700), str(tmp_path))
    write_action(_written(701), str(tmp_path))
    write_action(_written(701), str(tmp_path))
    assert len(list(tmp_path.rglob("*.json"))) == 2


def test_an_unlisted_name_clash_fails(tmp_path):
    write_action(_written(1, "Leap"), str(tmp_path))
    with pytest.raises(AssertionError, match="already holds action 1"):
        write_action(_written(2, "Leap"), str(tmp_path))


@pytest.fixture
def curs():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = dict_factory
    cursor = conn.cursor()
    create_actions_table(cursor)
    yield cursor
    conn.close()


def _row(curs, aonid, edition, twin=None, name="Escape"):
    action = {"game-id": f"id{aonid}", "aonid": aonid, "name": name, "edition": edition}
    if twin:
        action["alternate_link"] = {"aonid": twin}
    insert_action(curs, action)


def test_link_resolves_to_the_matching_edition(curs):
    _row(curs, 79, "legacy", 2296)
    _row(curs, 2296, "remastered", 79)
    _row(curs, 465, "legacy", name="Bribe Contact")
    assert fetch_action_by_link(curs, 79, "remastered")["aonid"] == 2296
    assert fetch_action_by_link(curs, 79, "legacy")["aonid"] == 79
    assert fetch_action_by_link(curs, 465, "remastered")["aonid"] == 465
    assert fetch_action_by_link(curs, 1, "legacy") is None
    rows = fetch_actions_by_name(curs, "ESCAPE", "remastered")
    assert [json.loads(row["action"])["aonid"] for row in rows] == [2296]
    check_action_pairs(curs)


@pytest.mark.parametrize(
    "twin",
    [
        None,
        (2296, "remastered", None, "Escape"),
        (2296, "legacy", 79, "Escape"),
        (2296, "remastered", 79, "Leap"),
    ],
)
def test_broken_pair_fails(curs, twin):
    _row(curs, 79, "legacy", 2296)
    if twin:
        aonid, edition, back, name = twin
        _row(curs, aonid, edition, back, name)
    with pytest.raises(AssertionError):
        check_action_pairs(curs)
