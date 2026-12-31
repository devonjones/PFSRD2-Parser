"""Conditions and monster abilities name their counterpart in the other edition
(PFSRD2-Parser-9glj.4): the pair edition_entries holds."""

import ast
import inspect
import sqlite3
import textwrap
from contextlib import closing

import pytest

import universal.link_edition as link_edition
from pfsrd2 import condition, monster_ability
from pfsrd2.sql import dict_factory
from pfsrd2.sql.edition_entries import create_edition_entries_table, load_edition_entries
from tests.test_link_edition import RECORDS as LINK_RECORDS
from universal.link_edition import alternate_link_pass

_ENTRY = link_edition._entry  # conftest.py stubs it


def _record(game_obj, aonid, name, edition):
    return {"game-obj": game_obj, "aonid": aonid, "name": name, "edition": edition}


# The pairs table needs every renamed pair's records
RECORDS = [r for r in LINK_RECORDS if r["game-obj"] in ("Conditions", "MonsterAbilities")]
_BY_KEY = {(r["game-obj"], r["aonid"]): r for r in RECORDS}


def _load(curs, records):
    create_edition_entries_table(curs)
    load_edition_entries(curs, records)
    return curs


def _table(records):
    return _load(_connect(":memory:").cursor(), records)


def _connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = dict_factory
    return conn


def _store(monkeypatch, tmp_path, delete=None):
    db = str(tmp_path / "pfsrd2.db")
    with closing(_connect(db)) as conn:
        _load(conn.cursor(), RECORDS)
        if delete:
            conn.execute("DELETE FROM edition_entries WHERE game_obj = ? AND aonid = ?", delete)
        conn.commit()
    monkeypatch.setattr(link_edition, "_entry", _ENTRY)
    monkeypatch.setattr(link_edition, "get_db_path", lambda name: db)
    monkeypatch.setattr(link_edition, "get_db_connection", _connect)


@pytest.fixture
def store(monkeypatch, tmp_path):
    _store(monkeypatch, tmp_path)


def _linked(record):
    struct = dict(record)
    alternate_link_pass(struct)
    return struct.get("alternate_link")


@pytest.mark.parametrize(
    "game_obj, aonid, other, edition",
    [
        ("Conditions", 7, 59, "remastered"),
        ("Conditions", 59, 7, "legacy"),
        ("Conditions", 16, 58, "remastered"),  # renamed: Flat-Footed is Off-Guard
        ("MonsterAbilities", 27, 66, "remastered"),  # one of the three it folds
    ],
)
def test_a_record_names_its_counterpart(store, game_obj, aonid, other, edition):
    assert _linked(_BY_KEY[game_obj, aonid]) == {
        "type": "alternate_link",
        "game-obj": game_obj,
        "aonid": other,
        "alternate_type": edition,
    }


@pytest.mark.parametrize(
    "aonid",
    [66, 44, 86, 43, 85],
    ids=[
        "folds three",
        "troop defenses",
        "troop defenses (remastered)",
        "form up",
        "troop movement",
    ],
)
def test_a_monster_ability_with_no_one_counterpart_names_none(store, capsys, aonid):
    assert _linked(_record("MonsterAbilities", aonid, "x", "legacy")) is None
    assert capsys.readouterr().err == ""


def test_a_condition_with_no_counterpart_names_none(store, capsys):
    assert _linked(_BY_KEY["Conditions", 90]) is None
    assert capsys.readouterr().err == ""


def test_a_record_new_to_aon_names_none_and_says_to_run_again(store, capsys):
    assert _linked(_record("Conditions", 999, "New", "remastered")) is None
    assert capsys.readouterr().err == (
        "Conditions 999 (New): not in edition_entries, no alternate_link;"
        " run this script again after pf2_edition_entry_load\n"
    )


@pytest.mark.parametrize(
    "aonid, name, was, now",
    [(7, "Blinded", "legacy", "remastered"), (59, "blinded", "remastered", "legacy")],
)
def test_a_record_whose_edition_changed_since_the_load_names_none_and_says_to_run_again(
    store, capsys, aonid, name, was, now
):
    assert _linked({**_BY_KEY["Conditions", aonid], "edition": now}) is None
    assert capsys.readouterr().err == (
        f"Conditions {aonid} ({name}): {was} in edition_entries, no alternate_link;"
        " run this script again after pf2_edition_entry_load\n"
    )


def test_a_stale_row_with_no_counterpart_stays_silent(store, capsys):
    assert _linked({**_BY_KEY["Conditions", 90], "edition": "remastered"}) is None
    assert capsys.readouterr().err == ""


def test_a_counterpart_with_no_row_stops_the_parse(monkeypatch, tmp_path):
    _store(monkeypatch, tmp_path, delete=("Conditions", 59))
    with pytest.raises(AssertionError, match="Conditions 7: alternate 59 has no row"):
        _linked(_BY_KEY["Conditions", 7])


def test_a_record_that_already_names_one_stops_the_parse(store):
    with pytest.raises(AssertionError, match="alternate_link already set"):
        _linked({**_BY_KEY["Conditions", 7], "alternate_link": {}})


def test_the_links_leave_the_pairs_as_they_were(store):
    linked = [{**r, **({"alternate_link": a} if (a := _linked(r)) else {})} for r in RECORDS]
    rows = "SELECT * FROM edition_entries ORDER BY game_obj, aonid"
    assert _table(linked).execute(rows).fetchall() == _table(RECORDS).execute(rows).fetchall()


def _statement(node):
    return ast.unparse(node).split("\n")[0]


@pytest.mark.parametrize(
    "parse", [condition.parse_condition, monster_ability.parse_monster_ability]
)
def test_both_parsers_always_name_the_counterpart_before_the_schema_check(parse):
    """A statement of the parse function itself, so never commented out or under an if."""
    body = ast.parse(textwrap.dedent(inspect.getsource(parse))).body[0].body
    lines = [_statement(node) for node in body]
    assert lines.count("alternate_link_pass(struct)") == 1
    assert lines.index("alternate_link_pass(struct)") < lines.index("if not options.skip_schema:")
