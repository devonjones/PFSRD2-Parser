"""Conditions and monster abilities name their counterpart in the other edition
(PFSRD2-Parser-9glj.4): the pair edition_entries holds."""

import inspect
import sqlite3
from contextlib import closing

import pytest

import universal.link_edition as link_edition
from pfsrd2 import condition, monster_ability
from pfsrd2.sql import dict_factory
from pfsrd2.sql.edition_entries import create_edition_entries_table, load_edition_entries
from tests.test_link_edition import RECORDS as LINK_RECORDS
from universal.link_edition import alternate_link_pass

_COUNTERPART = link_edition._counterpart  # conftest.py stubs it


def _record(game_obj, aonid, name, edition):
    return {"game-obj": game_obj, "aonid": aonid, "name": name, "edition": edition}


# The pairs table needs every renamed pair's records; these types carry no alternate_link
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


@pytest.fixture
def store(monkeypatch, tmp_path):
    db = str(tmp_path / "pfsrd2.db")
    with closing(_connect(db)) as conn:
        _load(conn.cursor(), RECORDS)
        conn.commit()
    monkeypatch.setattr(link_edition, "_counterpart", _COUNTERPART)
    monkeypatch.setattr(link_edition, "get_db_path", lambda name: db)
    monkeypatch.setattr(link_edition, "get_db_connection", _connect)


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
def test_a_monster_ability_with_no_one_counterpart_names_none(store, aonid):
    assert _linked(_record("MonsterAbilities", aonid, "x", "legacy")) is None


def test_a_condition_with_no_counterpart_names_none(store):
    assert _linked(_BY_KEY["Conditions", 90]) is None


def test_a_record_not_in_the_table_stops_the_parse(store):
    with pytest.raises(AssertionError, match="not in edition_entries"):
        _linked(_record("Conditions", 999, "New", "remastered"))


def test_a_record_that_already_names_one_stops_the_parse(store):
    with pytest.raises(AssertionError, match="alternate_link already set"):
        _linked({**_BY_KEY["Conditions", 7], "alternate_link": {}})


def test_the_links_leave_the_pairs_as_they_were(store):
    linked = [{**r, **({"alternate_link": a} if (a := _linked(r)) else {})} for r in RECORDS]
    rows = "SELECT * FROM edition_entries ORDER BY game_obj, aonid"
    assert _table(linked).execute(rows).fetchall() == _table(RECORDS).execute(rows).fetchall()


@pytest.mark.parametrize(
    "parse", [condition.parse_condition, monster_ability.parse_monster_ability]
)
def test_both_parsers_name_the_counterpart_before_the_schema_check(parse):
    source = inspect.getsource(parse)
    assert 0 < source.find("alternate_link_pass(struct)") < source.find("validate_against_schema")
