"""Links follow the edition of the record they stand in (PFSRD2-Parser-gbvs)."""

import importlib.machinery
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

import universal.link_edition as link_edition
from pfsrd2.sql import create_db, dict_factory
from pfsrd2.sql.edition_entries import (
    EDITION_FOLDERS,
    create_edition_entries_table,
    fetch_edition_entry,
    load_edition_entries,
)
from pfsrd2.sql.spells import create_spells_table, insert_spell
from universal.link_edition import link_edition_pass

LEGACY, REMASTERED = "legacy", "remastered"


def _record(game_obj, aonid, name, edition, *alternates):
    alts = [{"game-obj": o, "aonid": a} for o, a in alternates]
    record = {"game-obj": game_obj, "aonid": aonid, "name": name, "edition": edition}
    return {**record, "alternate_link": alts} if alts else record


RECORDS = [
    _record("Conditions", 16, "Flat-Footed", LEGACY),
    _record("Conditions", 58, "Off-Guard", REMASTERED),
    _record("Conditions", 7, "Blinded", LEGACY),
    _record("Conditions", 59, "blinded", REMASTERED),
    _record("Conditions", 90, "Pinned (Army)", LEGACY),
    _record("Domains", 34, "Void", LEGACY, ("Domains", 80)),
    _record("Domains", 80, "Nothingness", REMASTERED, ("Domains", 34)),
    _record("Domains", 61, "Toil", REMASTERED, ("Domains", 122)),
    _record("Domains", 122, "Toil", REMASTERED, ("Domains", 61)),
    _record("Rituals", 6, "Commune", LEGACY, ("Rituals", 114)),
    _record("Rituals", 7, "Commune with Nature", LEGACY, ("Rituals", 114)),
    _record("Rituals", 114, "Commune", REMASTERED, ("Rituals", 6), ("Rituals", 7)),
    _record("Rituals", 125, "Wish", REMASTERED, ("Spells", 6)),
    _record("Skills", 1, "Acrobatics", LEGACY, ("Skills", 34)),
    _record("Skills", 34, "Acrobatics", REMASTERED, ("Skills", 1)),
    _record("Weapons", 34, "Pick", LEGACY, ("Weapons", 389)),
    _record("Weapons", 389, "Pick", REMASTERED, ("Weapons", 34)),
    _record("Weapons", 523, "Hand Cannon", REMASTERED, ("Weapons", 193)),
]
SPELLS = [
    (148, LEGACY, 1554),
    (1554, REMASTERED, 148),
    (171, LEGACY, 1585),
    (58, LEGACY, 1585),
    (1585, REMASTERED, 171),
    (280, LEGACY, None),
    (2000, REMASTERED, None),
    (2421, REMASTERED, 1554),  # no legacy spell names it
]


def _curs():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = dict_factory
    curs = conn.cursor()
    create_edition_entries_table(curs)
    create_spells_table(curs)
    return curs


@pytest.fixture
def store(monkeypatch):
    curs = _curs()
    load_edition_entries(curs, RECORDS)
    for row in SPELLS:
        insert_spell(curs, *row)
    monkeypatch.setattr(link_edition, "get_db_path", lambda name: name)
    monkeypatch.setattr(link_edition, "get_db_connection", lambda path: curs.connection)


def _link(game_obj, aonid, name="x"):
    return {"type": "link", "game-obj": game_obj, "name": name, "alt": name, "aonid": aonid}


@pytest.mark.parametrize(
    "game_obj, legacy, remastered",
    [
        ("Conditions", 7, 59),
        ("Conditions", 16, 58),
        ("Domains", 34, 80),
        ("Skills", 1, 34),
        ("Spells", 148, 1554),
        ("Weapons", 34, 389),
    ],
)
@pytest.mark.parametrize("edition", [LEGACY, REMASTERED])
def test_a_link_follows_its_record_both_ways(store, game_obj, legacy, remastered, edition):
    links = [_link(game_obj, legacy), _link(game_obj, remastered)]
    assert link_edition_pass({"edition": edition, "links": links}) == []
    assert links == [_link(game_obj, legacy if edition == LEGACY else remastered)] * 2


@pytest.mark.parametrize(
    "game_obj, aonid, edition",
    [
        ("Conditions", 90, REMASTERED),
        ("Domains", 61, LEGACY),
        ("Rituals", 114, LEGACY),  # two legacy rituals
        ("Rituals", 125, LEGACY),  # its legacy version is a spell
        ("Spells", 280, REMASTERED),
        ("Spells", 1585, LEGACY),  # two legacy spells
        ("Spells", 2000, LEGACY),
        ("Spells", 2421, LEGACY),
        ("Weapons", 523, LEGACY),
    ],
)
def test_a_link_without_a_single_counterpart_stays_and_is_returned(store, game_obj, aonid, edition):
    link = _link(game_obj, aonid)
    (stays,) = link_edition_pass({"edition": edition, "links": [link]})
    assert stays is link
    assert link == _link(game_obj, aonid)


def test_several_legacy_records_can_share_a_remastered_one(store):
    links = [_link("Rituals", 6), _link("Rituals", 7), _link("Spells", 58)]
    assert link_edition_pass({"edition": REMASTERED, "links": links}) == []
    assert [l["aonid"] for l in links] == [114, 114, 1585]


def test_the_whole_tree_follows_the_outer_record(store):
    inner = {"edition": LEGACY, "effects": [{"text": "a", "links": [_link("Conditions", 16)]}]}
    struct = {"edition": REMASTERED, "stat_block": {"abilities": [inner]}}
    link_edition_pass(struct)
    assert inner["effects"][0]["links"] == [_link("Conditions", 58)]
    assert inner["edition"] == LEGACY


def test_the_caller_can_name_the_edition(store):
    struct = {"link": _link("Skills", 1)}
    link_edition_pass(struct, REMASTERED)
    assert struct == {"link": _link("Skills", 34)}


def test_other_links_and_alternate_links_are_left_alone(store):
    struct = {
        "edition": REMASTERED,
        "aonid": 148,
        "game-obj": "Spells",
        "alternate_link": _link("Spells", 148),
        "links": [_link("Traits", 148)],
    }
    before = json.loads(json.dumps(struct))
    assert link_edition_pass(struct) == []
    assert struct == before


@pytest.mark.parametrize(
    "game_obj, loader", [("Spells", "pf2_spell_load"), ("Weapons", "pf2_edition_entry_load")]
)
def test_a_link_to_no_record_stops(store, game_obj, loader):
    with pytest.raises(AssertionError, match=rf"{game_obj} 9999 \(x\) .* run {loader}"):
        link_edition_pass({"edition": LEGACY, "links": [_link(game_obj, 9999)]})


def test_a_record_without_such_links_needs_no_store(monkeypatch):
    monkeypatch.setattr(link_edition, "get_db_connection", None)
    assert link_edition_pass({"edition": LEGACY, "links": [_link("Traits", 1)]}) == []


def test_a_load_replaces_the_table():
    curs = _curs()
    assert load_edition_entries(curs, RECORDS + RECORDS[:1]) == len(RECORDS)
    assert load_edition_entries(curs, RECORDS[:2]) == 2
    assert fetch_edition_entry(curs, "Conditions", 16) == {
        "game_obj": "Conditions",
        "aonid": 16,
        "edition": LEGACY,
        "alternate_aonid": 58,
    }
    assert fetch_edition_entry(curs, "Skills", 1) is None


@pytest.mark.parametrize(
    "records, error",
    [
        ([], "no records to load"),
        ([_record("Skills", 1, "Acrobatics", LEGACY, ("Skills", 34))], "to no record"),
        ([RECORDS[0], {**RECORDS[0], "edition": REMASTERED}], "copies differ"),
        ([RECORDS[0], {**RECORDS[0], "name": "Prone"}], "copies differ"),
        ([RECORDS[5], _record("Domains", 34, "Void", LEGACY)], "copies differ"),
    ],
)
def test_a_load_stops_on(records, error):
    with pytest.raises(AssertionError, match=error):
        load_edition_entries(_curs(), records)


@pytest.fixture
def run_loader(tmp_path, monkeypatch):
    """Write records to a data directory and load them; returns the store's path."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    path = str(Path(__file__).resolve().parents[1] / "bin" / "pf2_edition_entry_load")
    loader = importlib.machinery.SourceFileLoader("pf2_edition_entry_load", path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    db = str(tmp_path / "pfsrd2.db")
    monkeypatch.setattr(module, "get_db_path", lambda name: db)
    monkeypatch.setattr("sys.argv", ["load", "-o", str(tmp_path / "data")])

    def run(records):
        for number, record in enumerate(records):
            folder = tmp_path / "data" / record["game-obj"].lower() / "book"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{number}.json").write_text(json.dumps({**record, "entry-id": "1"}))
        module.main()
        return db

    return run


@pytest.mark.parametrize("folder", EDITION_FOLDERS)
def test_the_loader_stops_on_a_folder_without_records(run_loader, folder):
    with pytest.raises(AssertionError, match=f"no records: .*{folder}"):
        run_loader([r for r in RECORDS if r["game-obj"].lower() != folder])


def test_the_loader_reads_every_folder_into_the_store(run_loader):
    conn = create_db(run_loader(RECORDS))
    try:
        count = conn.execute("SELECT COUNT(*) AS n FROM edition_entries").fetchone()["n"]
    finally:
        conn.close()
    assert count == len(RECORDS)
