"""The most recent printing wins (PFSRD2-Parser-0o6y)."""

import contextlib
import importlib
import json
import sqlite3
from datetime import date
from types import SimpleNamespace

import pytest

import pfsrd2.creatures as creatures
import pfsrd2.hazard as hazard
import universal.supersede as supersede
from pfsrd2.hazard import write_hazard
from pfsrd2.sql import create_db_v_12, dict_factory
from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR, get_enrichment_db_connection
from pfsrd2.sql.sources import add_source_date_columns, create_sources_table, insert_source
from tests.test_dryrun_enrichment_read_only import _SITE, _rows, needs_site
from universal.supersede import (
    assert_printed_earlier,
    effective_date,
    more_recent_link,
)

NOTE = {
    "alt": "There is a more recent version of this monster. Click here to view.",
    "aonid": 4589,
    "game-obj": "Monsters",
    "name": "There is a more recent version of this monster. Click here to view.",
}


def _source(name, note=None):
    source = {"type": "source", "name": name}
    if note:
        source["note"] = note
    return source


def _book(name, release, errata=None):
    book = {"game-id": name, "name": name, "license": {}, "release_date": release}
    if errata:
        book["errata"] = {"errata_date": errata, "version": 2.0}
    return book


@pytest.fixture
def books(monkeypatch):
    conn = sqlite3.connect(":memory:")
    curs = conn.cursor()
    create_sources_table(curs)
    for book in (
        _book("NPC Core", "2025-02-26"),
        _book("Monster Core 2", "2025-11-05"),
        _book("Bestiary 2", "2020-05-27", errata="2021-02-27"),
        _book("Twin", "2025-11-05"),
        _book("Raw Text", "November 2025"),
        {"game-id": "Undated", "name": "Undated", "license": {}},
    ):
        insert_source(curs, book)
    conn.row_factory = dict_factory
    monkeypatch.setattr(supersede, "get_db_path", lambda name: name)
    monkeypatch.setattr(supersede, "get_db_connection", lambda path: contextlib.nullcontext(conn))
    return conn


def test_no_note_is_no_link():
    assert more_recent_link([_source("Bestiary")]) is None


def test_a_note_that_is_not_a_more_recent_version_is_no_link():
    other = dict(NOTE, alt="See also")
    assert more_recent_link([_source("Bestiary", other)]) is None


def test_the_note_on_every_source_is_one_link():
    sources = [_source("NPC Core", NOTE), _source("Monster Core 2", NOTE)]
    assert more_recent_link(sources) == NOTE


def test_two_more_recent_versions_fail():
    other = dict(NOTE, aonid=1)
    with pytest.raises(AssertionError, match="More than one more recent version"):
        more_recent_link([_source("A", NOTE), _source("B", other)])


def test_an_errata_date_later_than_release_counts(books):
    assert effective_date(books.cursor(), "Bestiary 2") == date(2021, 2, 27)
    assert effective_date(books.cursor(), "NPC Core") == date(2025, 2, 26)


@pytest.mark.parametrize("name", ["Undated", "Not A Book"])
def test_a_missing_date_fails(books, name):
    with pytest.raises(AssertionError, match="No release date"):
        effective_date(books.cursor(), name)


def test_a_date_that_is_not_iso_fails(books):
    with pytest.raises(ValueError):
        effective_date(books.cursor(), "Raw Text")


def test_an_older_book_passes(books):
    assert_printed_earlier("NPC Core", "Monster Core 2")


@pytest.mark.parametrize(
    "own, newer",
    [("Monster Core 2", "Twin"), ("Monster Core 2", "NPC Core")],
    ids=["tie", "inverted"],
)
def test_a_tie_or_an_inverted_order_fails(books, own, newer):
    with pytest.raises(AssertionError, match="is not older than"):
        assert_printed_earlier(own, newer)


def test_migration_12_adds_the_date_columns_to_an_old_table():
    conn = sqlite3.connect(":memory:")
    curs = conn.cursor()
    curs.execute("CREATE TABLE database_version (version TEXT)")
    curs.execute("CREATE TABLE sources (source_id INTEGER PRIMARY KEY, name TEXT)")
    assert create_db_v_12(conn, curs, 11) == 12
    columns = {row[1] for row in curs.execute("PRAGMA table_info(sources)")}
    assert {"release_date", "errata_date"} <= columns
    assert curs.execute("SELECT MAX(version) FROM database_version").fetchone()[0] == "12"


def test_the_date_columns_are_not_added_twice():
    curs = sqlite3.connect(":memory:").cursor()
    create_sources_table(curs)
    add_source_date_columns(curs)


def _web(tmp_path, linked=True):
    (tmp_path / "NPCs").mkdir()
    (tmp_path / "Monsters").mkdir()
    page = tmp_path / "NPCs" / "NPCs.aspx.ID_3673.html"
    page.write_text("")
    if linked:
        (tmp_path / "Monsters" / "Monsters.aspx.ID_4589.html").write_text("")
    return str(page)


def _newer(read, sources, edition="remastered"):
    def fxn(path):
        read.append(path)
        return {"sources": sources, "edition": edition}

    return fxn


def _struct(edition="remastered"):
    return {
        "sources": [_source("NPC Core", NOTE), _source("Monster Core 2", NOTE)],
        "edition": edition,
    }


def test_supersede_pass_dates_the_linked_page_by_its_first_source(tmp_path, monkeypatch):
    page = _web(tmp_path)
    read, compared = [], []
    monkeypatch.setattr(
        supersede, "assert_printed_earlier", lambda own, newer: compared.append((own, newer))
    )
    newer = _newer(read, [_source("Monster Core 2")])
    assert supersede.supersede_pass(_struct(), page, newer) == NOTE
    assert read == [str(tmp_path / "Monsters" / "Monsters.aspx.ID_4589.html")]
    assert compared == [("NPC Core", "Monster Core 2")]


def _compared(monkeypatch):
    compared = []
    monkeypatch.setattr(
        supersede, "assert_printed_earlier", lambda own, newer: compared.append((own, newer))
    )
    return compared


def test_the_same_books_in_reverse_order_follow_the_link_without_dates(tmp_path, monkeypatch):
    compared = _compared(monkeypatch)
    newer = _newer([], [_source("Monster Core 2"), _source("NPC Core")])
    assert supersede.supersede_pass(_struct(), _web(tmp_path), newer) == NOTE
    assert compared == []


def test_a_book_cited_twice_is_still_the_same_books(tmp_path, monkeypatch):
    compared = _compared(monkeypatch)
    struct = {
        "sources": [_source("NPC Core", NOTE), _source("NPC Core", NOTE)],
        "edition": "remastered",
    }
    newer = _newer([], [_source("NPC Core")])
    assert supersede.supersede_pass(struct, _web(tmp_path), newer) == NOTE
    assert compared == []


def test_different_books_dated_in_the_link_order_pass(tmp_path, books):
    struct = {"sources": [_source("NPC Core", NOTE)], "edition": "remastered"}
    newer = _newer([], [_source("Monster Core 2")])
    assert supersede.supersede_pass(struct, _web(tmp_path), newer) == NOTE


def test_different_books_dated_against_the_link_fail(tmp_path, books):
    struct = {"sources": [_source("Monster Core 2", NOTE)], "edition": "remastered"}
    newer = _newer([], [_source("NPC Core")])
    with pytest.raises(AssertionError, match="is not older than"):
        supersede.supersede_pass(struct, _web(tmp_path), newer)


def test_the_same_books_still_check_the_edition(tmp_path, monkeypatch):
    _compared(monkeypatch)
    newer = _newer([], [_source("Monster Core 2"), _source("NPC Core")], edition="legacy")
    with pytest.raises(AssertionError, match="legacy page the more recent version"):
        supersede.supersede_pass(_struct("remastered"), _web(tmp_path), newer)


def test_supersede_pass_leaves_a_page_without_the_note():
    fxn = lambda path: pytest.fail("read a newer page")  # noqa: E731
    assert supersede.supersede_pass({"sources": [_source("Bestiary")]}, "x.html", fxn) is None


def test_an_unscraped_linked_page_fails(tmp_path):
    page = _web(tmp_path, linked=False)
    with pytest.raises(AssertionError, match="was not scraped"):
        supersede.supersede_pass(_struct(), page, _newer([], []))


def test_a_linked_page_saved_without_an_extension_is_found(tmp_path):
    (tmp_path / "Feats").mkdir()
    page = tmp_path / "Feats" / "Feats.aspx.ID_1167"
    page.write_text("")
    (tmp_path / "Feats" / "Feats.aspx.ID_5880").write_text("")
    link = {"game-obj": "Feats", "aonid": 5880}
    assert supersede.newer_page_path(str(page), link) == str(
        tmp_path / "Feats" / "Feats.aspx.ID_5880"
    )


def test_a_legacy_page_never_supersedes_a_remastered_one(tmp_path, monkeypatch):
    page = _web(tmp_path)
    monkeypatch.setattr(supersede, "assert_printed_earlier", lambda own, newer: None)
    newer = _newer([], [_source("Monster Core 2")], edition="legacy")
    with pytest.raises(AssertionError, match="legacy page the more recent version"):
        supersede.supersede_pass(_struct("remastered"), page, newer)


@pytest.mark.parametrize(
    "own, newer",
    [("legacy", "remastered"), ("legacy", "legacy"), ("remastered", "remastered")],
)
def test_editions_that_agree_with_the_link_pass(own, newer):
    supersede.assert_edition_agrees(own, newer)


def _options(tmp_path):
    return SimpleNamespace(dryrun=False, stdout=False, output=str(tmp_path))


@pytest.mark.parametrize("newer", [None, NOTE])
def test_parse_and_write_runs_the_edition_pass_last_on_a_current_page(tmp_path, monkeypatch, newer):
    """After the page's own passes, before the write; a superseded page writes nothing."""
    calls = []
    struct = {"name": "Heal", "game-obj": "Spells", "sources": []}
    for name in ("link_edition_pass", "write_unless_superseded"):
        monkeypatch.setattr(supersede, name, lambda *a, _n=name, **k: calls.append((_n, a[0])))
    monkeypatch.setattr(supersede, "supersede_pass", lambda *a: newer)

    def build(filename, options):
        calls.append(("build", struct))
        return struct

    assert supersede.parse_and_write("x.html", _options(tmp_path), build) is struct
    order = ["build", *([] if newer else ["link_edition_pass"]), "write_unless_superseded"]
    assert calls == [(name, struct) for name in order]


def test_a_superseded_page_is_not_written(tmp_path, monkeypatch):
    monkeypatch.setattr(creatures, "prune_usages", lambda struct: pytest.fail("pruned"))
    struct = {"name": "Tripkee Scout", "game-obj": "NPCs", "sources": [_source("NPC Core")]}
    creatures._write_unless_superseded(struct, _options(tmp_path), "x.html", NOTE)
    assert list(tmp_path.iterdir()) == []


def test_a_current_page_is_written_once_per_source(tmp_path, monkeypatch):
    monkeypatch.setattr(creatures, "prune_usages", lambda struct: None)
    struct = {
        "name": "Tripkee Scout",
        "game-obj": "Monsters",
        "sources": [_source("Monster Core 2"), _source("NPC Core")],
    }
    creatures._write_unless_superseded(struct, _options(tmp_path), "x.html", None)
    written = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.json"))
    assert written == [
        "monsters/monster_core_2/tripkee_scout.json",
        "monsters/npc_core/tripkee_scout.json",
    ]


@pytest.fixture
def enrichment(tmp_path, monkeypatch):
    path = str(tmp_path / "enrichment.db")
    monkeypatch.setenv(DB_PATH_ENV_VAR, path)
    get_enrichment_db_connection().close()
    return path


def _site_options(tmp_path, subtype):
    return SimpleNamespace(
        stdout=False, dryrun=False, skip_schema=True, subtype=subtype, output=str(tmp_path)
    )


_OLD_NPC = _SITE / "NPCs" / "NPCs.aspx.ID_3673.html"
_NEWER = _SITE / "Monsters" / "Monsters.aspx.ID_4589.html"


@needs_site
def test_a_superseded_page_is_parsed_but_writes_no_file_and_no_enrichment(enrichment, tmp_path):
    before = _rows(enrichment)
    struct = creatures.parse_creature(str(_OLD_NPC), _site_options(tmp_path / "out", "npc"))
    assert struct["aonid"] == 3673
    assert not list((tmp_path / "out").rglob("*.json"))
    assert _rows(enrichment) == before


@needs_site
def test_the_page_that_supersedes_it_is_written(enrichment, tmp_path):
    creatures.parse_creature(str(_NEWER), _site_options(tmp_path / "out", "creature"))
    assert sorted(
        p.relative_to(tmp_path / "out").as_posix() for p in (tmp_path / "out").rglob("*.json")
    ) == [
        "monsters/monster_core_2/tripkee_scout.json",
        "monsters/npc_core/tripkee_scout.json",
    ]


def _stale(tmp_path, book, aonid, game_obj="Monsters"):
    path = tmp_path / "monsters" / book / "tripkee_scout.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"game-obj": game_obj, "aonid": aonid}))
    return path


def test_a_superseded_page_removes_only_the_files_it_wrote_before(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(creatures, "prune_usages", lambda struct: pytest.fail("pruned"))
    own = _stale(tmp_path, "npc_core", 3673)
    newer = _stale(tmp_path, "monster_core_2", 4589)
    other = _stale(tmp_path, "bestiary", 3673, "NPCs")
    struct = {
        "name": "Tripkee Scout",
        "game-obj": "Monsters",
        "aonid": 3673,
        "sources": [_source("NPC Core"), _source("Monster Core 2"), _source("Bestiary")],
    }
    creatures._write_unless_superseded(struct, _options(tmp_path), "x.html", NOTE)
    assert not own.exists()
    assert json.loads(newer.read_text())["aonid"] == 4589
    assert json.loads(other.read_text())["game-obj"] == "NPCs"
    assert "x.html: superseded by Monsters" in capsys.readouterr().err


@pytest.mark.parametrize("game_obj, aonid", [("Muses", 2), ("Styles", 1)])
def test_a_unique_page_fails_on_the_file_of_another_page(tmp_path, game_obj, aonid):
    def write(game_obj, aonid, **kwargs):
        struct = {"name": "X", "game-obj": game_obj, "aonid": aonid, "sources": [_source("Book")]}
        supersede.write_unless_superseded(struct, _options(tmp_path), "x", None, "Out", **kwargs)

    write("Muses", 1, unique=True)
    write("Muses", 1, unique=True)  # a later run
    with pytest.raises(AssertionError, match=f"holds Muses 1, not {game_obj} {aonid}"):
        write(game_obj, aonid, unique=True)
    write(game_obj, aonid)
    (path,) = tmp_path.rglob("*.json")
    assert json.loads(path.read_text())["aonid"] == aonid


def test_a_dryrun_writes_nothing_and_prints_with_stdout(tmp_path, capsys):
    options = SimpleNamespace(dryrun=True, stdout=True, output=str(tmp_path))
    struct = {"name": "X", "game-obj": "Feats", "aonid": 1, "sources": [_source("Book")]}
    supersede.write_unless_superseded(struct, options, "x", NOTE, "Feats")
    assert json.loads(capsys.readouterr().out) == struct
    assert list(tmp_path.iterdir()) == []


_PARSERS = [
    ("pfsrd2.feat", "parse_feat", "_feat_struct", "Feats", None, "feats"),
    ("pfsrd2.spell", "parse_spell", "_spell_struct", "Spells", None, "spells"),
    ("pfsrd2.domain", "parse_domain", "_domain_struct", "Domains", None, "domains"),
    (
        "pfsrd2.equipment",
        "parse_equipment_v2",
        "_equipment_struct",
        "Equipment",
        "equipment",
        "equipment",
    ),
    (
        "pfsrd2.deity_category",
        "parse_deity_category",
        "_deity_category_struct",
        "DeityCategories",
        None,
        "deity_categories",
    ),
    ("pfsrd2.ancestry", "parse_ancestry", "_ancestry_struct", "Ancestries", None, "ancestries"),
    ("pfsrd2.heritage", "parse_heritage", "_heritage_struct", "Heritages", None, "heritages"),
    (
        "pfsrd2.animal_companion",
        "parse_animal_companion",
        "_companion_struct",
        "AnimalCompanions",
        None,
        "animal_companions",
    ),
    (
        "pfsrd2.animal_companion",
        "parse_companion_advancement",
        "_advancement_struct",
        "SpecializedCompanions",
        None,
        "companion_advancements",
    ),
    ("pfsrd2.character_class", "parse_class", "_class_struct", "Classes", None, "classes"),
    ("pfsrd2.subclass", "parse_subclass", "_subclass_struct", "Muses", None, "subclasses"),
    ("pfsrd2.archetype", "parse_archetype", "_archetype_struct", "Archetypes", None, "archetypes"),
]


@pytest.mark.parametrize("module, parse, build, obj, equipment_type, folder", _PARSERS)
def test_each_parser_writes_a_current_page_and_removes_it_once_superseded(
    tmp_path, monkeypatch, module, parse, build, obj, equipment_type, folder
):
    mod = importlib.import_module(module)
    struct = {"name": "Item", "game-obj": obj, "aonid": 1, "edition": "legacy"}
    struct["sources"] = [_source("Book")]
    built = []
    monkeypatch.setattr(mod, build, lambda path, options: built.append(path) or struct)

    superseded = []

    def fake_supersede(own, filename, fxn_newer_struct):
        assert fxn_newer_struct("newer-page") is struct
        return NOTE if superseded else None

    monkeypatch.setattr(mod if equipment_type else supersede, "supersede_pass", fake_supersede)
    options = SimpleNamespace(
        dryrun=False, stdout=False, output=str(tmp_path), equipment_type=equipment_type
    )
    assert getattr(mod, parse)("page", options) is struct
    assert built == ["page", "newer-page"]
    written = [p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.json")]
    assert written == [f"{folder}/book/item.json"]
    superseded.append(True)
    getattr(mod, parse)("page", options)
    assert list(tmp_path.rglob("*.json")) == []


def _held(tmp_path, record):
    path = tmp_path / "out" / "book" / "x.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record))
    return path


def _write_x(tmp_path, **kwargs):
    struct = {"name": "X", "game-obj": "Monsters", "aonid": 7, "sources": [_source("Book")]}
    supersede.write_unless_superseded(struct, _options(tmp_path), "x.html", None, "Out", **kwargs)


@pytest.mark.parametrize("unique", [False, True])
def test_a_corpus_record_is_kept_listed_and_announced(tmp_path, monkeypatch, capsys, unique):
    kept = tmp_path / "kept.tsv"
    monkeypatch.setenv("PFSRD2_CORPUS_KEPT", str(kept))
    path = _held(tmp_path, {"name": "X", "corpus": {"book": "PZO1"}})
    _write_x(tmp_path, unique=unique)
    assert json.loads(path.read_text()) == {"name": "X", "corpus": {"book": "PZO1"}}
    assert f"x.html: kept {path}, a corpus record" in capsys.readouterr().err
    assert kept.read_text() == f"x.html\t{path}\n"


def test_a_corpus_record_is_announced_without_a_list(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("PFSRD2_CORPUS_KEPT", raising=False)
    _held(tmp_path, {"name": "X", "corpus": {"book": "PZO1"}})
    _write_x(tmp_path)
    assert "a corpus record" in capsys.readouterr().err


def test_the_kept_list_gathers_every_kept_record(tmp_path, monkeypatch):
    kept = tmp_path / "kept.tsv"
    monkeypatch.setenv("PFSRD2_CORPUS_KEPT", str(kept))
    path = _held(tmp_path, {"name": "X", "corpus": {"book": "PZO1"}})
    _write_x(tmp_path)
    _write_x(tmp_path)
    assert kept.read_text() == f"x.html\t{path}\n" * 2


def test_a_corpus_record_in_one_sources_folder_leaves_the_others_written(tmp_path):
    path = _held(tmp_path, {"name": "X", "corpus": {"book": "PZO1"}})
    struct = {
        "name": "X",
        "game-obj": "Monsters",
        "aonid": 7,
        "sources": [_source("Book"), _source("Other")],
    }
    supersede.write_unless_superseded(struct, _options(tmp_path), "x.html", None, "Out")
    assert "corpus" in json.loads(path.read_text())
    assert json.loads((tmp_path / "out" / "other" / "x.json").read_text())["aonid"] == 7


def test_a_record_with_an_aonid_is_overwritten(tmp_path):
    path = _held(tmp_path, {"name": "X", "game-obj": "Monsters", "aonid": 7, "corpus": {}})
    _write_x(tmp_path)
    assert "corpus" not in json.loads(path.read_text())


def test_a_record_with_neither_an_aonid_nor_a_corpus_field_fails(tmp_path):
    _held(tmp_path, {"name": "X"})
    with pytest.raises(AssertionError, match="neither an aonid nor a corpus field"):
        _write_x(tmp_path)


def _hazard_folder(tmp_path, files):
    folder = tmp_path / "hazards" / "book"
    folder.mkdir(parents=True)
    for name, record in files.items():
        (folder / name).write_text(json.dumps(record))
    return folder


def _write_hazard(folder):
    struct = {"name": "X", "game-obj": "Hazards", "aonid": 7, "game-id": "g7"}
    write_hazard(str(folder), struct, "book", "x.html")


_CORPUS = {"name": "X", "corpus": {"book": "PZO1"}}


def test_a_hazard_page_keeps_a_corpus_record_at_its_name(tmp_path, monkeypatch, capsys):
    kept = tmp_path / "kept.tsv"
    monkeypatch.setenv("PFSRD2_CORPUS_KEPT", str(kept))
    folder = _hazard_folder(tmp_path, {"x.json": _CORPUS})
    _write_hazard(folder)
    assert [p.name for p in folder.iterdir()] == ["x.json"]
    assert json.loads((folder / "x.json").read_text()) == _CORPUS
    assert f"x.html: kept {folder / 'x.json'}, a corpus record" in capsys.readouterr().err
    assert kept.read_text() == f"x.html\t{folder / 'x.json'}\n"


def test_a_hazard_page_keeps_a_corpus_twin_at_its_name_and_aonid(tmp_path, capsys):
    # A twin is the corpus copy of one of two same-named AoN hazards: x_7.json (l6kg.1)
    folder = _hazard_folder(tmp_path, {"x_7.json": _CORPUS})
    _write_hazard(folder)
    assert json.loads((folder / "x_7.json").read_text()) == _CORPUS
    assert "a corpus record" in capsys.readouterr().err


def test_a_hazard_that_would_move_another_onto_a_corpus_twin_fails(tmp_path):
    # x.json is AoN hazard 5; moving it aside to x_5.json would overwrite the corpus twin
    folder = _hazard_folder(tmp_path, {"x.json": {"name": "X", "aonid": 5}, "x_5.json": _CORPUS})
    with pytest.raises(AssertionError, match=r"x\.json would move onto .*x_5\.json, a corpus"):
        _write_hazard(folder)
    assert json.loads((folder / "x_5.json").read_text()) == _CORPUS


def test_a_hazard_moves_an_aon_record_onto_an_aon_twin(tmp_path):
    # x.json is AoN hazard 5 and x_5.json an older copy of it: the move replaces that copy
    moved = {"name": "X", "aonid": 5, "game-id": "g5"}
    folder = _hazard_folder(tmp_path, {"x.json": moved, "x_5.json": {"name": "X", "aonid": 5}})
    _write_hazard(folder)
    assert sorted(p.name for p in folder.iterdir()) == ["x_5.json", "x_7.json"]
    assert json.loads((folder / "x_5.json").read_text()) == moved
    assert json.loads((folder / "x_7.json").read_text())["game-id"] == "g7"


def test_parse_hazard_keeps_a_corpus_record_under_its_page_name(tmp_path, monkeypatch):
    # every other call in parse_hazard is stubbed: the struct goes straight to the writer
    struct = {"name": "X", "game-obj": "Hazards", "aonid": 7, "hazard": {}, "sections": []}
    struct["sources"] = [{"name": "Book"}]
    real = {"write_hazard", "makedirs", "char_replace"}
    for name in hazard.parse_hazard.__code__.co_names:
        if name not in real and callable(getattr(hazard, name, None)):
            monkeypatch.setattr(hazard, name, lambda *a, **k: None)
    stubs = {"parse_universal": [], "entity_pass": [], "restructure_hazard_pass": struct}
    for name, value in stubs.items():
        monkeypatch.setattr(hazard, name, lambda *a, _v=value, **k: _v)
    kept = tmp_path / "kept.tsv"
    monkeypatch.setenv("PFSRD2_CORPUS_KEPT", str(kept))
    folder = _hazard_folder(tmp_path, {"x.json": _CORPUS})
    options = SimpleNamespace(stdout=True, dryrun=False, skip_schema=True, output=str(tmp_path))
    hazard.parse_hazard("site/Hazards.aspx.ID_7.html", options)
    assert json.loads((folder / "x.json").read_text()) == _CORPUS
    assert kept.read_text().split("\t")[0] == "Hazards.aspx.ID_7.html"


def test_a_hazard_page_overwrites_its_own_record(tmp_path):
    folder = _hazard_folder(tmp_path, {"x.json": {"name": "X", "aonid": 7}})
    _write_hazard(folder)
    assert json.loads((folder / "x.json").read_text())["game-id"] == "g7"


def test_a_hazard_file_with_neither_an_aonid_nor_a_corpus_field_fails(tmp_path):
    folder = _hazard_folder(tmp_path, {"x.json": {"name": "X"}})
    with pytest.raises(AssertionError, match="neither an aonid nor a corpus field"):
        _write_hazard(folder)
