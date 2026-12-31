"""Tests for pfsrd2/action_page.py and pfsrd2/sql/actions.py. Pages are built as AoN lays them out."""

import importlib.machinery
import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from jsonschema import ValidationError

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
from pfsrd2.action_pairs import REMASTERED_ACTIONS, RENAMED_ACTIONS
from pfsrd2.constants import ORC_LICENSE
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql import dict_factory, get_db_connection
from pfsrd2.sql.actions import (
    check_action_pairs,
    create_actions_table,
    insert_action,
)
from pfsrd2.sql.edition_entries import load_edition_entries
from pfsrd2.sql.sources import insert_source
from pfsrd2.sql.traits import insert_trait
from universal.universal import parse_universal
from universal.utils import content_filter

_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Core Rulebook pg. 240</i></a>'


def _icon(title):
    return f'<span class="action" title="{title}" role="img">[x]</span>'


def _page(tmp_path, body, icons="", name="Squeeze", aonid=31):
    page = tmp_path / f"Actions.aspx.ID_{aonid}.html"
    page.write_text(
        '<html><body><div id="main"><span>Actions | Activities</span><hr><span>'
        f'<h1 class="title"><a href="Actions.aspx?ID=31">{name}</a> {icons} </h1>{body}'
        "</span></div></body></html>"
    )
    return str(page)


def _parse(tmp_path, body, icons="", name="Squeeze"):
    page = _page(tmp_path, body, icons, name)
    details = parse_universal(
        page,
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


_SKILL = '<b>Skill </b><u><a href="Skills.aspx?ID=1">Acrobatics (Trained)</a></u>'
_HEALS = "<b>Success</b> It heals."


@pytest.mark.parametrize("end", ["", "<br>"])
@pytest.mark.parametrize("word, trained", [("Trained", True), ("Untrained", False)])
def test_skill_line_ends_at_a_break_or_the_rule(tmp_path, word, trained, end):
    _, action = _parse(
        tmp_path,
        f"{_SOURCE}<br>{_SKILL.replace('Trained', word)}{end}<hr>You contort yourself.",
    )
    (check,) = action["checks"]
    assert (check["subtype"], check["name"], check["trained"]) == (
        "action_skill",
        "Acrobatics",
        trained,
    )
    assert check["link"]["aonid"] == 1
    assert action["text"] == "You contort yourself."


@pytest.mark.parametrize(
    "body, error",
    [
        (f"{_SKILL.replace(' (Trained)', '')}<hr>Go.", "Unknown skill"),
        (f"{_SKILL.replace('Skills', 'Feats')}<hr>Go.", "Unknown skill"),
        (f"{_SKILL.replace('</u>', ' or Athletics</u>')}<hr>Go.", "more than one skill"),
        (f"{_SKILL} or Athletics<hr>Go.", "text after the skill"),
        ("<hr>Go.<hr><b>Level (+4)</b> More.<hr>Go.", "a third rule"),
        ("<hr>Go.<hr><b>Special</b> Once.<hr>Go.", "a third rule"),
        ("<hr>Go.<hr><b>Level (+4)</b> More.<b>Level (+6)</b> Most.", "two scalings"),
        ("<b>Trigger</b> You go.<hr>Go.<br><b>Trigger</b> You stop.", "two values for trigger"),
        ("<u>Lead.<hr>Go.</u>", "the rule is inside a tag"),
        (f'<hr>{_HEALS}<h3 class="title">Table</h3>* Optional.<br>{_HEALS}', "two results"),
        (
            '<hr>Go.<div class="calledAction"><h3 class="title">'
            '<a href="Feats.aspx?ID=9">Leap</a></h3></div>',
            "Not an action",
        ),
        (
            '<hr>Go.<h3 class="title">Sample Leap Tasks</h3><b>Trained</b> a <i>wide</i> gap',
            "Unparsed sample task",
        ),
        (
            '<hr>Go.<h3 class="title">Sample Leap Tasks</h3><b>Trained</b> a gap'
            "<br><b>Expert or better</b> a gorge",
            "Unparsed sample task",
        ),
        (
            '<hr>Go.<h3 class="title">Sample Leap Tasks</h3><b>Trained</b> a gap'
            '<h3 class="title">Sample Jump Tasks</h3><b>Trained</b> a wall',
            "two sample task lists",
        ),
    ],
)
def test_layouts_the_parser_does_not_know_fail(tmp_path, body, error):
    with pytest.raises(AssertionError, match=error):
        _parse(tmp_path, f"{_SOURCE}<br>{body}")


def test_links_on_both_sides_of_the_rule_are_kept(tmp_path):
    trait = '<u><a href="Traits.aspx?ID={}">{}</a></u>'
    _, action = _parse(
        tmp_path,
        f"{_SOURCE}<br><b>Requirements</b> {trait.format(1, 'Fly')}"
        f"<hr>You {trait.format(2, 'move')}.",
    )
    assert [link["name"] for link in action["links"]] == ["Fly", "move"]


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


def test_sample_tasks_section_keeps_what_is_not_a_task(tmp_path):
    heading = '<h2 class="title">Sample Leap Tasks</h2>'
    more = '<h3 class="title">Going Further</h3>Ask the GM.'
    _, action = _parse(tmp_path, f"{_SOURCE}<hr>Go.{heading}<b>Trained</b> a gap{more}")
    assert [t["name"] for t in action["sample_tasks"]] == ["a gap"]
    assert [s["name"] for s in action["sections"][0]["sections"]] == ["Going Further"]

    _, action = _parse(tmp_path, f"{_SOURCE}<hr>Go.{heading}<br>One.<br><br>Two.<br>")
    assert "sample_tasks" not in action
    assert action["sections"][0]["text"] == "One.<br/><br/>Two."


def test_sample_tasks_under_a_table_belong_to_the_action(tmp_path):
    _, action = _parse(
        tmp_path,
        f'{_SOURCE}<hr>You work.<h2 class="title">Income Earned</h2>By level.'
        '<h3 class="title">Sample Earn Income Tasks</h3><b>Trained</b> bartend',
    )
    assert [t["name"] for t in action["sample_tasks"]] == ["bartend"]
    (table,) = action["sections"]
    assert (table["name"], table["sections"]) == ("Income Earned", [])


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


def test_escape_fails_when_the_page_gains_a_skill_line():
    struct = _escape("Athletics", "Acrobatics")
    struct["action"]["checks"] = []
    with pytest.raises(AssertionError, match="prints a Skill line now"):
        checks_in_text_pass(struct)


def test_page_that_is_not_one_titled_entry_fails():
    with pytest.raises(AssertionError, match="no title"):
        action_page.action_icon_filter(BeautifulSoup("<h1>Leap</h1>", "html.parser"))
    with pytest.raises(AssertionError, match="Expected one section, got 2"):
        restructure_action_pass([{}, {}])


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


def test_sustain_replaces_two_legacy_actions():
    links = []
    for aonid, edition in ((73, "legacy"), (99, "legacy"), (2317, "remastered")):
        struct = {"aonid": aonid, "edition": edition}
        alternate_link_pass(struct)
        links.append(struct["alternate_link"])
    assert (links[0]["aonid"], links[1]["aonid"]) == (2317, 2317)
    assert [(link["aonid"], link["alternate_type"]) for link in links[2]] == [
        (73, "legacy"),
        (99, "legacy"),
    ]


def test_pairs_run_from_legacy_to_remastered():
    assert not REMASTERED_ACTIONS.keys() & RENAMED_ACTIONS.keys()
    pairs = [*REMASTERED_ACTIONS.items(), *RENAMED_ACTIONS.items()]
    assert all(legacy < remastered for legacy, remastered in pairs)
    assert not {pair[0] for pair in pairs} & {pair[1] for pair in pairs}


def _check(subtype, **fields):
    return {"type": "stat_block_section", "subtype": subtype, "name": "Athletics", **fields}


_LINK = {"type": "link", "name": "Athletics", "alt": "Athletics", "game-obj": "Skills", "aonid": 3}


@pytest.mark.parametrize(
    "check, valid",
    [
        (_check("action_skill", link=_LINK, trained=False), True),
        (_check("action_modifier"), True),
        (_check("action_skill"), False),
        (_check("action_skill", link={**_LINK, "game-obj": "Spells"}), False),
        (_check("action_modifier", link=_LINK), False),
        (_check("action_modifier", trained=True), False),
    ],
)
def test_schema_tells_the_two_kinds_of_check_apart(tmp_path, stores, check, valid):
    _, struct = _run(tmp_path, "<hr>Go.")
    struct["action"]["checks"] = [check]
    if valid:
        validate_against_schema(struct, "action.schema.json")
    else:
        with pytest.raises(ValidationError):
            validate_against_schema(struct, "action.schema.json")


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


def test_an_action_is_written_under_each_of_its_books(tmp_path):
    struct = _written(1, "Leap")
    struct["sources"].append({"name": "Core Rulebook"})
    write_action(struct, str(tmp_path))
    assert len(list(tmp_path.rglob("leap.json"))) == 2


def test_an_unlisted_name_clash_fails(tmp_path):
    write_action(_written(1, "Leap"), str(tmp_path))
    with pytest.raises(AssertionError, match="already holds action 1"):
        write_action(_written(2, "Leap"), str(tmp_path))


def _source_row(name, edition):
    kind = "OPEN GAME LICENSE Version 1.0a" if edition == "legacy" else ORC_LICENSE["license"]
    return {"game-id": name, "name": name, "edition": edition, "license": {"license": kind}}


@pytest.fixture
def stores(tmp_path, monkeypatch):
    """The books, traits and licenses a page needs to be parsed all the way to its file."""

    def path(name):
        return str(tmp_path / name)

    for module in ("pfsrd2.sql", "pfsrd2.license", "universal.link_edition"):
        monkeypatch.setattr(f"{module}.get_db_path", path)
    ogl = {"name": "OPEN GAME LICENSE Version 1.0a", "type": "section", "sections": []}
    (tmp_path / "open_game_license_version_10a.json").write_text(json.dumps(ogl))
    with closing(get_db_connection(path("pfsrd2.db"))) as conn:
        curs = conn.cursor()
        insert_source(curs, _source_row("Core Rulebook", "legacy"))
        insert_source(curs, _source_row("Treasure Vault (Remastered)", "remastered"))
        book = {"type": "source", "name": "Core Rulebook", "link": _LINK}
        attack = {"name": "Attack", "type": "trait", "game-id": "attack", "game-obj": "Traits"}
        insert_trait(
            curs, {**attack, "edition": "legacy", "schema_version": 1.1, "sources": [book]}
        )
        skill = {"game-obj": "Skills", "edition": "legacy"}
        names = {1: "Acrobatics", 3: "Athletics"}
        load_edition_entries(curs, [{**skill, "aonid": i, "name": n} for i, n in names.items()])
        conn.commit()


def _run(tmp_path, body, source=_SOURCE, **page):
    out = tmp_path / "data"
    options = SimpleNamespace(stdout=False, dryrun=False, skip_schema=False, output=str(out))
    parse_action(_page(tmp_path, f"{source}{body}", **page), options)
    (path,) = out.rglob("*.json")
    return path, json.loads(path.read_text())


def test_a_page_is_parsed_to_its_file(tmp_path, stores):
    skill = '<u><a href="Skills.aspx?ID={}">{}</a></u>'
    path, struct = _run(
        tmp_path,
        f"<hr>Spend {_icon('Two Actions')} on {skill.format(1, 'Acrobatics')}"
        f" or {skill.format(3, 'Athletics')}.",
        source='<span class="trait"><a href="Traits.aspx?ID=15">Attack</a></span>' + _SOURCE,
        name="Escape",
        aonid=79,
    )
    assert path.relative_to(tmp_path / "data").as_posix() == "actions/core_rulebook/escape.json"
    assert (struct["edition"], struct["alternate_link"]["aonid"]) == ("legacy", 2296)
    assert len(struct["action"]["checks"]) == 3
    assert [t["game-id"] for t in struct["action"]["traits"]] == ["attack"]
    assert struct["action"]["text"] == "Spend [##] on Acrobatics or Athletics."


def test_a_page_that_breaks_the_schema_fails(tmp_path, stores, monkeypatch):
    monkeypatch.setattr(action_page, "alternate_link_pass", lambda struct: struct.update(junk=1))
    with pytest.raises(ValidationError, match="junk"):
        _run(tmp_path, "<hr>Go.")


def test_schema_allows_a_list_of_links(tmp_path, stores):
    _, struct = _run(tmp_path, "<hr>Go.", aonid=2317)
    assert len(struct["alternate_link"]) == 2


def test_a_reissued_book_gets_its_new_name(tmp_path, stores):
    source = '<b>Source</b> <a href="Sources.aspx?ID=9"><i>Treasure Vault pg. 5</i></a>'
    _, struct = _run(tmp_path, "<hr>Go.", source=source)
    assert struct["sources"][0]["name"] == "Treasure Vault (Remastered)"
    assert struct["edition"] == "remastered"


@pytest.fixture
def curs():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = dict_factory
    cursor = conn.cursor()
    create_actions_table(cursor)
    yield cursor
    conn.close()


def _action(aonid, edition, *twins, name="Escape"):
    links = [{"aonid": twin} for twin in twins]
    return {
        "game-id": f"id{aonid}",
        "aonid": aonid,
        "name": name,
        "edition": edition,
        "alternate_link": links[0] if len(links) == 1 else links,
    }


def test_good_pairs_pass(curs):
    insert_action(curs, _action(79, "legacy", 2296))
    insert_action(curs, _action(2296, "remastered", 79))
    insert_action(curs, _action(73, "legacy", 2317, name="Sustain a Spell"))
    insert_action(curs, _action(99, "legacy", 2317, name="Sustain an Activation"))
    insert_action(curs, _action(2317, "remastered", 73, 99, name="Sustain"))
    insert_action(curs, _action(465, "legacy", name="Bribe Contact"))
    check_action_pairs(curs)


@pytest.mark.parametrize(
    "other, error",
    [
        (None, "2296 was not loaded"),
        (_action(2296, "remastered"), "no link back"),
        (_action(2296, "legacy", 79), "both legacy"),
        (_action(2296, "remastered", 79, name="Leap"), "names differ"),
    ],
)
def test_broken_pair_fails(curs, other, error):
    insert_action(curs, _action(79, "legacy", 2296))
    if other:
        insert_action(curs, other)
    with pytest.raises(AssertionError, match=error):
        check_action_pairs(curs)


def test_every_link_in_a_list_is_checked(curs):
    insert_action(curs, _action(73, "legacy", 2317, name="Sustain a Spell"))
    insert_action(curs, _action(2317, "remastered", 73, 99, name="Sustain"))
    with pytest.raises(AssertionError, match="99 was not loaded"):
        check_action_pairs(curs)


def _load_actions():
    path = Path(__file__).resolve().parents[1] / "bin" / "pf2_action_load"
    loader = importlib.machinery.SourceFileLoader("pf2_action_load", str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module.load_actions


def test_loading_again_replaces_the_table_and_checks_the_pairs(tmp_path):
    path = tmp_path / "actions" / "book" / "escape.json"
    path.parent.mkdir(parents=True)
    options = SimpleNamespace(output=str(tmp_path))
    load_actions = _load_actions()
    with closing(get_db_connection(str(tmp_path / "pfsrd2.db"))) as conn:
        for name in ("Escape", "Leap"):
            path.write_text(json.dumps(_action(1, "legacy", name=name)))
            load_actions(conn, options)
        rows = conn.execute("SELECT name FROM actions").fetchall()
        assert [row["name"] for row in rows] == ["leap"]
        path.write_text(json.dumps(_action(79, "legacy", 2296)))
        with pytest.raises(AssertionError, match="was not loaded"):
            load_actions(conn, options)
