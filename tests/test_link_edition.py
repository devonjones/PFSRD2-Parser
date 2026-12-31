"""Links follow the edition of the record they stand in (PFSRD2-Parser-gbvs, -9glj)."""

import ast
import importlib
import importlib.machinery
import importlib.util
import inspect
import json
import re
import sqlite3
import textwrap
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
from pfsrd2.sql.edition_pairs import (
    ACTIVATION,
    BY_LINK_NAME,
    DIFFERENT_RULE,
    GENERAL_TWINS,
    MISSING_TARGETS,
    NO_PAGE,
    NOT_PAIRED,
    RENAMED,
    SUPERSEDED,
    TWIN_OWNERS,
)
from pfsrd2.sql.spells import create_spells_table, insert_spell
from universal.link_edition import NO_COUNTERPART, link_edition_pass

LEGACY, REMASTERED = "legacy", "remastered"
_EDITION_LINKS = link_edition._edition_links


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
    _record("Weapons", 158, "Rhoka Sword", LEGACY, ("Weapons", 543)),
    _record("Weapons", 543, "Rhoka Sword", REMASTERED, ("Weapons", 158)),
    _record("Weapons", 433, "Bola", REMASTERED),
    _record("Actions", 53, "Demoralize", LEGACY, ("Actions", 2395)),
    _record("Actions", 2395, "Demoralize", REMASTERED, ("Actions", 53)),
    _record("Actions", 89, "Strike", LEGACY, ("Actions", 2306)),
    _record("Actions", 2306, "Strike", REMASTERED, ("Actions", 89)),
    _record("Actions", 1167, "Strike", LEGACY),
    _record("Actions", 48, "Feint", LEGACY, ("Actions", 2390)),
    _record("Actions", 2390, "Feint", REMASTERED, ("Actions", 48)),
    _record("Actions", 1434, "Feint", LEGACY),
    _record("Traits", 9, "Animal", LEGACY, ("Traits", 1424)),
    _record("Traits", 1424, "Animal", REMASTERED, ("Traits", 9)),
    _record("Feats", 1, "Power Attack", LEGACY, ("Feats", 4790)),
    _record("Feats", 4790, "Power Attack", REMASTERED, ("Feats", 1)),
    _record("Equipment", 2, "Rope", LEGACY, ("Equipment", 2700)),
    _record("Equipment", 2700, "Rope", REMASTERED, ("Equipment", 2)),
    _record("Equipment", 1546, "Lady's Chalice", LEGACY),
    _record("Equipment", 1167, "Not a twin", LEGACY),  # the number of the Strike twin
    _record("MonsterAbilities", 12, "Darkvision", LEGACY),
    _record("MonsterAbilities", 59, "Darkvision", REMASTERED),
    _record("MonsterAbilities", 3, "Attack of Opportunity", LEGACY),
    _record("MonsterAbilities", 48, "Reactive Strike", REMASTERED),
    _record("MonsterAbilities", 27, "Improved Grab", LEGACY),
    _record("MonsterAbilities", 28, "Improved Knockdown", LEGACY),
    _record("MonsterAbilities", 29, "Improved Push", LEGACY),
    _record(
        "MonsterAbilities", 66, "Improved Grab, Improved Knockdown, or Improved Push", REMASTERED
    ),
    _record("MonsterAbilities", 42, "Negative Healing", LEGACY),
    _record("MonsterAbilities", 83, "Void Healing", REMASTERED),
    _record("MonsterAbilities", 43, "Form Up", LEGACY),
    _record("MonsterAbilities", 85, "Troop Movement", REMASTERED),
    _record("MonsterAbilities", 44, "Troop Defenses", LEGACY),
    _record("MonsterAbilities", 86, "Troop Defenses", REMASTERED),
]
# A load wants a record for every aonid SUPERSEDED goes to. Spells load into a table of their own.
RECORDS += [
    _record(obj, aonid, f"{obj} {aonid}", REMASTERED)
    for obj, aonid in sorted({(obj, new) for (obj, _), new in SUPERSEDED.items()})
    if obj != "Spells" and (obj, aonid) not in {(r["game-obj"], r["aonid"]) for r in RECORDS}
]
FOLDERS = {"MonsterAbilities": "monster_abilities"}
SPELLS = [
    (148, LEGACY, 1554),
    (1554, REMASTERED, 148),
    (171, LEGACY, 1585),
    (58, LEGACY, 1585),
    (1585, REMASTERED, 171),
    (280, LEGACY, None),
    (2000, REMASTERED, None),
    (2421, REMASTERED, 1554),  # no legacy spell names it
    (1304, REMASTERED, None),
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
    monkeypatch.setattr(link_edition, "_edition_links", _EDITION_LINKS)  # conftest.py stubs it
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
        ("Actions", 53, 2395),
        ("Traits", 9, 1424),
        ("Feats", 1, 4790),
        ("Equipment", 2, 2700),
        ("MonsterAbilities", 12, 59),  # by name
        ("MonsterAbilities", 3, 48),  # renamed, edition_pairs.RENAMED
        ("MonsterAbilities", 42, 83),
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
    ((stays, reason),) = link_edition_pass({"edition": edition, "links": [link]})
    assert (stays, reason) == (link, NO_COUNTERPART)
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
    links = [_link("Skills", 1), _link("Actions", 1167)]
    link_edition_pass({"game-obj": "Monsters", "edition": LEGACY, "links": links}, REMASTERED)
    assert links == [_link("Skills", 34), _link("Actions", 2306)]


def test_the_caller_must_name_an_edition_the_record_lacks(store):
    struct = {"link": _link("Skills", 1)}
    with pytest.raises(KeyError, match="edition"):
        link_edition_pass(struct)
    link_edition_pass(struct, REMASTERED)
    assert struct == {"link": _link("Skills", 34)}


def test_other_links_and_alternate_links_are_left_alone(store):
    struct = {
        "edition": REMASTERED,
        "aonid": 148,
        "game-obj": "Spells",
        "alternate_link": _link("Spells", 148),
        "links": [_link("Deities", 148)],
    }
    before = json.loads(json.dumps(struct))
    assert link_edition_pass(struct) == []
    assert struct == before


def test_a_feat_keeps_its_archetype_of_the_other_edition(store):
    """Water Step (Feats 6007, remastered) is on the list of the legacy Elementalist (Secrets of
    Magic) only; the remastered one, 207, prints a Water Step of its own (PFSRD2-Parser-9p1x)."""
    archetype = {"type": "feat_archetype", "link": _link("Archetypes", 98, "Elementalist")}
    struct = {"edition": REMASTERED, "feat": {"archetype": [archetype]}}
    assert link_edition_pass(struct) == []
    assert archetype["link"] == _link("Archetypes", 98, "Elementalist")


@pytest.mark.parametrize(
    "game_obj, loader",
    [
        ("Spells", "pf2_spell_load"),
        ("Weapons", "pf2_edition_entry_load"),
        ("Actions", "pf2_edition_entry_load"),
        ("Equipment", "pf2_edition_entry_load"),
        ("MonsterAbilities", "pf2_edition_entry_load"),
    ],
)
def test_a_link_to_no_record_stops(store, game_obj, loader):
    with pytest.raises(AssertionError, match=rf"{game_obj} 9999 \(x\) .* run {loader}"):
        link_edition_pass({"edition": LEGACY, "links": [_link(game_obj, 9999)]})


@pytest.mark.parametrize("key", [("Actions", 639), ("Actions", 2986), ("Equipment", 3611)])
@pytest.mark.parametrize("edition", [LEGACY, REMASTERED])
def test_a_pinned_missing_target_stays_and_is_returned_with_its_class(store, key, edition):
    link = _link(*key)
    assert link_edition_pass({"edition": edition, "links": [link]}) == [
        (_link(*key), MISSING_TARGETS[key])
    ]


def test_every_pin_has_a_known_class():
    assert set(MISSING_TARGETS.values()) == {ACTIVATION, NO_PAGE}


@pytest.mark.parametrize(
    "game_obj, old, edition, new, reason",
    [
        ("Weapons", 120, LEGACY, 158, None),  # Rhoka Sword has a legacy record, 158
        ("Weapons", 120, REMASTERED, 543, None),
        ("Weapons", 92, LEGACY, 433, NO_COUNTERPART),  # Bola has a remastered record only
        ("Weapons", 92, REMASTERED, 433, None),
        ("Spells", 1058, LEGACY, 1304, NO_COUNTERPART),  # Updraft
        ("Spells", 1058, REMASTERED, 1304, None),
    ],
)
def test_a_link_to_a_superseded_page_goes_to_the_record_that_stands_for_it(
    store, game_obj, old, edition, new, reason
):
    link = _link(game_obj, old)
    kept = link_edition_pass({"edition": edition, "links": [link]})
    assert link == _link(game_obj, new)
    assert kept == ([(link, reason)] if reason else [])


def test_a_superseded_aonid_of_another_type_stays(store, monkeypatch):
    """Aonids are per type: Actions 53 is Demoralize, whatever took the place of weapon 53."""
    monkeypatch.setattr(link_edition, "SUPERSEDED", {("Weapons", 53): 433})
    link = _link("Actions", 53)
    link_edition_pass({"edition": LEGACY, "links": [link]})
    assert link == _link("Actions", 53)


def test_no_table_names_a_superseded_aonid():
    """Outside the keys of SUPERSEDED, no table has one: not as a key, not as a target."""
    targets = {(obj, new) for (obj, _), new in SUPERSEDED.items()}
    for table in (GENERAL_TWINS, BY_LINK_NAME):
        targets |= {(obj, new) for (obj, _), to in table.items() for new in to.values()}
    keys = {*MISSING_TARGETS, *GENERAL_TWINS, *TWIN_OWNERS, *NOT_PAIRED, *BY_LINK_NAME}
    assert not SUPERSEDED.keys() & (targets | keys)


def test_every_rename_cites_its_print():
    assert all(source for pairs in RENAMED.values() for *_, source in pairs)


@pytest.mark.parametrize(
    "name, aonid", [("Improved Grab", 27), ("Improved Knockdown", 28), ("improved push", 29)]
)
def test_a_folded_record_goes_back_by_the_links_own_name(store, name, aonid):
    links = [_link("MonsterAbilities", 27, name), _link("MonsterAbilities", 66, name)]
    assert link_edition_pass({"edition": LEGACY, "links": links}) == []
    assert [l["aonid"] for l in links] == [27, aonid]


@pytest.mark.parametrize("aonid", [27, 28, 29])
def test_each_folded_legacy_record_goes_forward_to_the_one_record(store, aonid):
    link = _link("MonsterAbilities", aonid)
    assert link_edition_pass({"edition": REMASTERED, "links": [link]}) == []
    assert link["aonid"] == 66


def test_a_remastered_records_link_to_the_folded_record_stays(store):
    """66 is itself remastered: only a legacy record's link goes back by its name."""
    link = _link("MonsterAbilities", 66, "Improved Grab")
    assert link_edition_pass({"edition": REMASTERED, "links": [link]}) == []
    assert link["aonid"] == 66


def test_a_folded_record_under_another_name_stops(store):
    with pytest.raises(AssertionError, match="link name 'Grab' not in"):
        link_edition_pass({"edition": LEGACY, "links": [_link("MonsterAbilities", 66, "Grab")]})


@pytest.mark.parametrize(
    "twin, edition, general",
    [(1167, LEGACY, 89), (1167, REMASTERED, 2306), (1434, LEGACY, 48), (1434, REMASTERED, 2390)],
)
@pytest.mark.parametrize("record", [("Monsters", 1167), ("Equipment", 1167), ("Actions", 1546)])
def test_a_link_to_a_twin_goes_to_the_general_action(store, twin, edition, general, record):
    """Every such link, in a record that shares only the type or only the number of an owner too."""
    game_obj, aonid = record
    links = [_link("Actions", twin), _link("Actions", twin)]
    struct = {"game-obj": game_obj, "aonid": aonid, "edition": edition, "links": links}
    assert link_edition_pass(struct) == []
    assert links == [_link("Actions", general)] * 2


def test_a_link_of_another_type_with_a_twins_number_stays(store):
    link = _link("Equipment", 1167)
    assert link_edition_pass({"edition": LEGACY, "links": [link]}) == []
    assert link == _link("Equipment", 1167)


def test_a_twin_link_in_a_corpus_record_moves(store):
    """corpus_pass takes the aonid away."""
    link = _link("Actions", 1167)
    assert link_edition_pass({"game-obj": "Monsters", "edition": LEGACY, "links": [link]}) == []
    assert link == _link("Actions", 89)


def test_a_twin_link_in_a_record_without_a_type_stops(store):
    """It could be an owner."""
    struct = {"aonid": 1546, "edition": LEGACY, "links": [_link("Actions", 1167)]}
    with pytest.raises(KeyError, match="game-obj"):
        link_edition_pass(struct)


@pytest.mark.parametrize(
    "game_obj, aonid", [("Actions", 1167), ("Actions", 1434), ("Equipment", 1546)]
)
def test_a_twins_owner_keeps_its_link(store, game_obj, aonid):
    """Lady's Chalice (Equipment 1546) and the twins' own pages mean the twin."""
    links = [_link(*twin) for twin in GENERAL_TWINS]
    struct = {"game-obj": game_obj, "aonid": aonid, "edition": LEGACY, "links": links}
    assert link_edition_pass(struct) == []
    assert links == [_link(*twin) for twin in GENERAL_TWINS]


@pytest.mark.parametrize(
    "aonid, edition", [(44, REMASTERED), (86, LEGACY), (43, REMASTERED), (85, LEGACY)]
)
def test_troop_rules_are_kept_as_different_rules(store, aonid, edition):
    link = _link("MonsterAbilities", aonid)
    assert link_edition_pass({"edition": edition, "links": [link]}) == [(link, DIFFERENT_RULE)]
    assert link["aonid"] == aonid


def test_a_record_without_such_links_needs_no_store(monkeypatch):
    monkeypatch.setattr(link_edition, "get_db_connection", None)
    assert link_edition_pass({"edition": LEGACY, "links": [_link("Deities", 1)]}) == []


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

    def run(records, extra=None):
        """extra: {path under the data dir: record}, written as it stands."""
        for path, record in (extra or {}).items():
            (tmp_path / "data" / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / "data" / path).write_text(json.dumps(record))
        for number, record in enumerate(records):
            game_obj = record["game-obj"]
            folder = tmp_path / "data" / FOLDERS.get(game_obj, game_obj.lower()) / "book"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{number}.json").write_text(json.dumps({**record, "entry-id": "1"}))
        module.main()
        return db

    return run


@pytest.mark.parametrize("folder", EDITION_FOLDERS)
def test_the_loader_stops_on_a_folder_without_records(run_loader, folder):
    with pytest.raises(AssertionError, match=f"no records: .*{folder}"):
        run_loader(
            [r for r in RECORDS if FOLDERS.get(r["game-obj"], r["game-obj"].lower()) != folder]
        )


def test_the_loader_reads_every_folder_into_the_store(run_loader):
    conn = create_db(run_loader(RECORDS))
    try:
        count = conn.execute("SELECT COUNT(*) AS n FROM edition_entries").fetchone()["n"]
    finally:
        conn.close()
    assert count == len(RECORDS)


UNIVERSAL_ANCESTRY = _record("Traits", 467, "Universal Ancestry", LEGACY)
ALL_ANCESTRIES = {**UNIVERSAL_ANCESTRY, "name": "All Ancestries"}


def _count(db):
    conn = create_db(db)
    try:
        return conn.execute("SELECT COUNT(*) AS n FROM edition_entries").fetchone()["n"]
    finally:
        conn.close()


def test_the_loader_leaves_out_custom_traits_and_the_one_orphan_by_name(run_loader):
    extra = {
        "traits/custom/any.json": {"game-obj": "Traits", "name": "Any", "edition": LEGACY},
        "traits/core_rulebook/universal_ancestry.json": UNIVERSAL_ANCESTRY,
        "traits/core_rulebook/all_ancestries.json": ALL_ANCESTRIES,  # PFSRD2-Parser-gjv6
    }
    assert _count(run_loader(RECORDS, extra)) == len(RECORDS) + 1


@pytest.mark.parametrize(
    "extra, error",
    [
        ({"traits/other_book/any.json": {"game-obj": "Traits", "name": "Any"}}, "Any: no aonid"),
        (
            {
                "traits/core_rulebook/universal_ancestry.json": UNIVERSAL_ANCESTRY,
                "traits/other_book/all_ancestries.json": ALL_ANCESTRIES,
            },
            "copies differ",
        ),
    ],
)
def test_any_other_record_without_an_aonid_or_disagreeing_copy_stops(run_loader, extra, error):
    with pytest.raises(AssertionError, match=error):
        run_loader(RECORDS, extra)


@pytest.mark.parametrize("aonid", [44, 86])
def test_the_table_pairs_no_rule_that_differs(aonid):
    curs = _curs()
    load_edition_entries(curs, RECORDS)
    assert fetch_edition_entry(curs, "MonsterAbilities", aonid)["alternate_aonid"] is None


BIN = Path(__file__).resolve().parents[1] / "bin"
# A source or a license is no edition's text: these two run no link_edition_pass
NO_EDITION = {"pf2_license_parse", "pf2_source_parse"}


def _parse_function(script):
    """The function a bin script parses a page with, as (module, name)."""
    ((module, name),) = re.findall(
        r"^from (pfsrd2\.\w+) import .*?\b(parse_\w+)", script.read_text(), re.M
    )
    return importlib.import_module(module), name


def _calls(module, name, seen):
    """The names a function uses, in order. A function of its own module, called or passed on
    (parse_and_write gets the builder), is followed by the names it uses, the first time."""
    seen.add(name)
    tree = ast.parse(textwrap.dedent(inspect.getsource(getattr(module, name))))
    nodes = (n for n in ast.walk(tree) if isinstance(n, ast.Name | ast.Attribute))
    for node in sorted(nodes, key=lambda n: (n.lineno, n.col_offset)):
        used = getattr(node, "attr", None) or node.id
        yield used
        local = getattr(module, used, None) if isinstance(node, ast.Name) else None
        if inspect.isfunction(local) and local.__module__ == module.__name__ and used not in seen:
            yield from _calls(module, used, seen)


@pytest.mark.parametrize("script", sorted(BIN.glob("pf2_*_parse")), ids=lambda script: script.name)
def test_every_parser_runs_the_pass_last(script):
    """Last, so links in everything a parse embeds follow the record's edition too."""
    calls = list(_calls(*_parse_function(script), set()))
    if script.name in NO_EDITION:
        assert "link_edition_pass" not in calls and "parse_and_write" not in calls
    elif "parse_and_write" in calls:  # runs the pass itself, see test_supersede.py
        assert "link_edition_pass" not in calls
    else:
        assert calls.count("link_edition_pass") == 1
        before_schema = calls[: calls.index("validate_against_schema")]
        passes = [call for call in before_schema if call.endswith("_pass")]
        assert passes[-1] == "link_edition_pass"


def _without(game_obj, aonid):
    return [r for r in RECORDS if (r["game-obj"], r["aonid"]) != (game_obj, aonid)]


@pytest.mark.parametrize(
    "records, error",
    [
        (_without("MonsterAbilities", 83), "no remastered record named 'void healing'"),
        (_without("Conditions", 16), "no legacy record named 'flat-footed'"),
        (_without("MonsterAbilities", 86), "MonsterAbilities 86: no record"),
        (_without("Actions", 1167), "Actions 1167: no record"),
        (_without("Equipment", 1546), "Equipment 1546: no record"),
    ],
)
def test_a_load_stops_when_edition_pairs_names_no_record(records, error):
    """A typo in edition_pairs.py must not pass as 'no counterpart'."""
    with pytest.raises(AssertionError, match=error):
        load_edition_entries(_curs(), records)


@pytest.mark.parametrize(
    "by_name",
    [
        {("MonsterAbilities", 66): {"improved grab": 9999}},
        {("MonsterAbilities", 9999): {"improved grab": 27}},
    ],
    ids=["target", "folded record"],
)
def test_a_load_stops_when_a_folded_records_target_is_no_record(monkeypatch, by_name):
    monkeypatch.setattr("pfsrd2.sql.edition_entries.BY_LINK_NAME", by_name)
    with pytest.raises(AssertionError, match="MonsterAbilities 9999: no record"):
        load_edition_entries(_curs(), RECORDS)


@pytest.mark.parametrize(
    "twin, general, error",
    [
        (9999, {}, "Actions 9999: no record"),
        (1167, {LEGACY: 9999}, "Actions 9999: no legacy record"),
        (1167, {LEGACY: 2306}, "Actions 2306: no legacy record"),
        (1167, {LEGACY: 89, REMASTERED: 48}, "Actions 48: no remastered record"),
    ],
)
def test_a_load_stops_when_a_twin_or_its_general_action_is_wrong(monkeypatch, twin, general, error):
    monkeypatch.setattr("pfsrd2.sql.edition_entries.GENERAL_TWINS", {("Actions", twin): general})
    with pytest.raises(AssertionError, match=error):
        load_edition_entries(_curs(), RECORDS)


@pytest.mark.parametrize("key", [("Actions", 639), ("Weapons", 120)])
def test_a_load_stops_when_a_pinned_or_superseded_aonid_has_a_record(key):
    """Its entry must go once it is loaded, or it hides the fix."""
    with pytest.raises(AssertionError, match=f"{key[0]} {key[1]} is loaded: remove it"):
        load_edition_entries(_curs(), [*RECORDS, _record(*key, "found", LEGACY)])


def test_a_load_stops_when_a_superseded_aonid_goes_to_no_record():
    with pytest.raises(AssertionError, match=r"Weapons 158 \(for 120\): no record"):
        load_edition_entries(
            _curs(), [dict(r, alternate_link=[]) for r in _without("Weapons", 158)]
        )


@pytest.mark.parametrize(
    "records, error",
    [
        (RECORDS, "Weapons 158 is loaded"),
        (
            [dict(r, alternate_link=[]) for r in _without("Weapons", 158)],
            r"Weapons 158 \(for 120\): no record",
        ),
    ],
    ids=["with a record", "without"],
)
def test_a_load_stops_when_a_superseded_aonid_goes_to_a_superseded_one(monkeypatch, records, error):
    chain = {("Weapons", 120): 158, ("Weapons", 158): 543}
    monkeypatch.setattr("pfsrd2.sql.edition_pairs.SUPERSEDED", chain)
    with pytest.raises(AssertionError, match=error):
        load_edition_entries(_curs(), records)


def test_every_type_edition_pairs_names_is_a_linked_type():
    """A misspelled type key would make every check of it pass silently."""
    keys = set(RENAMED) | {obj for obj, _ in NOT_PAIRED}
    keys |= {obj for obj, _ in BY_LINK_NAME} | {obj for obj, _ in MISSING_TARGETS}
    keys |= {obj for obj, _ in GENERAL_TWINS} | {obj for obj, _ in TWIN_OWNERS}
    keys |= {obj for obj, _ in SUPERSEDED}
    assert keys <= set(link_edition._LINK_TYPES)
