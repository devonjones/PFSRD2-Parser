"""A record's errata level comes from the book, not the record's page (PFSRD2-Parser-xsuq)."""

import glob
import json
import os
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import jsonschema
import pytest

from pfsrd2.source import extract_product_page_fields_pass, parse_source
from pfsrd2.sql import get_db_connection
from pfsrd2.sql.sources import _book_levels, _set_errata, errata_from_book_pass, insert_source
from universal import universal

PARSERS = os.path.join(os.path.dirname(__file__), "..", "pfsrd2", "*.py")


def _link(aonid, name):
    return {"type": "link", "name": name, "alt": name, "game-obj": "Sources", "aonid": aonid}


def _source(name, aonid, errata=None):
    source = {"type": "source", "name": name, "link": _link(aonid, f"{name} pg. 1")}
    if errata:
        source["errata"] = errata
    return source


def _record(*sources, **fields):
    return {"name": "Test", "type": "x", "sources": list(sources), **fields}


@pytest.fixture
def books(tmp_path, monkeypatch):
    monkeypatch.setattr("pfsrd2.sql.sources._book_levels", _book_levels)
    monkeypatch.setattr("pfsrd2.sql.sources._set_errata", _set_errata)
    monkeypatch.setattr("pfsrd2.sql.get_db_path", lambda name: str(tmp_path / name))
    rows = [
        ("Core Rulebook", "4.0"),
        ("Impossible Magic", "Summer 2026, 1st Printing"),
        ("Treasure Vault (Remastered)", "2.0"),
    ]
    with closing(get_db_connection(str(tmp_path / "pfsrd2.db"))) as conn:
        curs = conn.cursor()
        for name, level in rows:
            errata = {"label": level, "errata_date": "2023-01-03"}
            insert_source(curs, {"game-id": name, "name": name, "license": {}, "errata": errata})
        for name in ("Bestiary", "Treasure Vault"):
            insert_source(curs, {"game-id": name, "name": name, "license": {}})
        conn.commit()
    return str(tmp_path / "pfsrd2.db")


def test_a_page_without_the_mark_gets_the_books_level(books):
    record = _record(_source("Core Rulebook", 1), _source("Impossible Magic", 355))
    errata_from_book_pass(record)
    assert [s["errata"] for s in record["sources"]] == [
        _link(1, "4.0"),
        _link(355, "Summer 2026, 1st Printing"),
    ]


def test_another_books_mark_is_removed(books):
    """creatures.py puts a page's one mark on every source of the page."""
    mark = _link(1, "4.0")
    record = _record(_source("Bestiary", 2, mark), _source("Core Rulebook", 1, mark))
    errata_from_book_pass(record)
    assert "errata" not in record["sources"][0]
    assert record["sources"][1]["errata"] == mark


def test_the_legacy_half_of_a_split_book_loses_the_remastered_level(books):
    record = _record(_source("Treasure Vault", 191, _link(191, "2.0")))
    errata_from_book_pass(record)
    assert "errata" not in record["sources"][0]


def test_nested_sources_are_set_and_an_embedded_old_level_is_replaced(books):
    trait = {"type": "trait", "sources": [_source("Core Rulebook", 1, _link(1, "2.0"))]}
    record = _record(_source("Bestiary", 2), traits=[trait])
    errata_from_book_pass(record)
    assert trait["sources"][0]["errata"] == _link(1, "4.0")


def test_a_book_cited_without_an_aonid(books):
    source = {"type": "source", "name": "Core Rulebook", "link": {"href": "https://paizo.com"}}
    record = _record(_source("Bestiary", 2), traits=[{"type": "trait", "sources": [source]}])
    errata_from_book_pass(record)
    assert source["errata"]["name"] == "4.0" and "aonid" not in source["errata"]


@pytest.mark.parametrize(
    "source",
    [
        _source("Core Rulebook", 1, _link(1, "3.0")),
        _source("Bestiary", 2, _link(2, "2.0")),
        _source("Bestiary", 2, _link(1, "4.0")),
    ],
    ids=["another level", "a book without errata", "a book the record does not cite"],
)
def test_a_page_mark_the_books_contradict_fails(books, source):
    with pytest.raises(AssertionError, match="the page marks errata"):
        errata_from_book_pass(_record(source))


def test_a_mark_with_another_cited_books_level_fails(books):
    record = _record(_source("Core Rulebook", 1), _source("Bestiary", 2, _link(2, "4.0")))
    with pytest.raises(AssertionError, match="the page marks errata 4.0 of Sources 2"):
        errata_from_book_pass(record)


def test_every_mark_is_checked(books):
    good, bad = _link(1, "4.0"), _link(355, "1.0")
    record = _record(_source("Core Rulebook", 1, good), _source("Impossible Magic", 355, bad))
    with pytest.raises(AssertionError, match="the page marks errata 1.0 of Sources 355"):
        errata_from_book_pass(record)


@pytest.mark.parametrize("others", [[], [_source("Core Rulebook", 1)]], ids=["only", "second"])
def test_a_remastered_record_under_the_legacy_half_of_a_split_book_fails(books, others):
    record = _record(*others, _source("Treasure Vault", 191), edition="remastered")
    with pytest.raises(AssertionError, match="still called Treasure Vault"):
        errata_from_book_pass(record)


@pytest.mark.parametrize(
    "record, piece",
    [("remastered", {}), ("legacy", {"edition": "remastered"})],
    ids=["a variant", "a piece with its own edition"],
)
def test_a_remastered_piece_under_the_legacy_half_of_a_split_book_fails(books, record, piece):
    nested = {"type": "stat_block", "sources": [_source("Treasure Vault", 191)], **piece}
    record = _record(_source("Core Rulebook", 1), edition=record, variants=[nested])
    with pytest.raises(AssertionError, match="still called Treasure Vault"):
        errata_from_book_pass(record)


def test_a_legacy_piece_of_a_remastered_record_keeps_the_old_book(books):
    nested = {"type": "trait", "edition": "legacy", "sources": [_source("Treasure Vault", 191)]}
    record = _record(_source("Core Rulebook", 1), edition="remastered", traits=[nested])
    errata_from_book_pass(record)
    assert nested["sources"][0]["name"] == "Treasure Vault"


def test_a_book_the_store_does_not_know_fails(books):
    record = _record(_source("Bestiary", 2), traits=[_source("Mwangi Expanse", 89)])
    with pytest.raises(AssertionError, match="'Mwangi Expanse' is not a book"):
        errata_from_book_pass(record)


def test_our_own_text_has_no_errata(books):
    own = {"type": "source", "name": "Masterwork Tools", "link": {"name": "Masterwork Tools"}}
    trait = {"type": "trait", "sources": [own]}
    record = _record(_source("Core Rulebook", 1), traits=[trait])
    errata_from_book_pass(record)
    assert "errata" not in own
    assert record["sources"][0]["errata"]["name"] == "4.0"


def test_only_our_exact_name_is_let_through(books):
    own = {"type": "source", "name": "Masterwork Tools LLC", "link": {"name": "x"}}
    record = _record(_source("Bestiary", 2), traits=[{"type": "trait", "sources": [own]}])
    with pytest.raises(AssertionError, match="'Masterwork Tools LLC' is not a book"):
        errata_from_book_pass(record)


def test_a_corpus_book_has_the_stores_level_or_none_before_the_store_has_it(books, monkeypatch):
    monkeypatch.setattr(universal, "_SOURCE_NAMES", universal._source_names())
    monkeypatch.setattr(universal, "CORPUS_BOOKS", corpus_books := set())
    monkeypatch.setattr("pfsrd2.sql.sources.CORPUS_BOOKS", corpus_books)
    for name in ("The Invented Vault", "Core Rulebook"):
        universal.register_source_name(name)
    record = _record(_source("The Invented Vault", 1), _source("Core Rulebook", 1))
    errata_from_book_pass(record)
    assert [s.get("errata", {}).get("name") for s in record["sources"]] == [None, "4.0"]


def test_an_empty_store_fails(books):
    with closing(sqlite3.connect(books)) as conn, conn:
        conn.execute("DELETE FROM sources")
    with pytest.raises(AssertionError, match="no errata levels"):
        errata_from_book_pass(_record(_source("Bestiary", 2)))


def test_an_older_store_gets_the_column(books):
    with closing(sqlite3.connect(books)) as conn, conn:
        conn.execute("ALTER TABLE sources DROP COLUMN errata_label")
        conn.execute("DELETE FROM database_version WHERE version = 16")
    with closing(get_db_connection(books)) as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(sources)")}
    assert "errata_label" in columns


@pytest.mark.parametrize(
    "errata, valid",
    [
        ({"label": "2.1", "version": 2.1, "errata_date": "2024-12-16"}, True),
        ({"label": "Summer 2026, 1st Printing", "errata_date": "2026-07-30"}, True),
        ({"version": 2.1, "errata_date": "2024-12-16"}, False),
    ],
    ids=["a number", "words", "no label"],
)
def test_the_source_schema_takes_a_level_in_words(errata, valid):
    with open(os.path.join(os.path.dirname(PARSERS), "schema", "source.schema.json")) as fp:
        schema = json.load(fp)
    errors = list(jsonschema.Draft7Validator(schema["properties"]["errata"]).iter_errors(errata))
    assert (errors == []) is valid


def test_a_store_loaded_before_levels_fails(books):
    with closing(sqlite3.connect(books)) as conn, conn:
        conn.execute("UPDATE sources SET errata_label = NULL")
    with pytest.raises(AssertionError, match="dates without levels"):
        errata_from_book_pass(_record(_source("Bestiary", 2)))


def test_a_store_with_one_date_without_a_level_fails(books):
    with closing(sqlite3.connect(books)) as conn, conn:
        conn.execute("UPDATE sources SET errata_label = NULL WHERE name = 'Core Rulebook'")
    with pytest.raises(AssertionError, match="dates without levels"):
        errata_from_book_pass(_record(_source("Bestiary", 2)))


def _errata(html):
    struct = {
        "sections": [{"text": f"<b>Latest Errata</b> {html}<br/><b>Release Date</b> 1/1/2020"}]
    }
    extract_product_page_fields_pass(struct)
    return struct["errata"]


@pytest.mark.parametrize(
    "html, expected",
    [
        (
            '<a href="https://paizo.com/pathfinder/faq"><u>\n4.0</u>\n</a> - 1/3/2023',
            {"label": "4.0", "version": 4.0, "errata_date": "2023-01-03"},
        ),
        ("3 - 1/3/2023", {"label": "3", "version": 3.0, "errata_date": "2023-01-03"}),
        ("2.1 - 12/16/2024", {"label": "2.1", "version": 2.1, "errata_date": "2024-12-16"}),
        (
            "Summer 2026, 1st Printing - 7/30/2026",
            {"label": "Summer 2026, 1st Printing", "errata_date": "2026-07-30"},
        ),
    ],
    ids=["linked", "whole", "plain", "words"],
)
def test_latest_errata_on_a_source_page(html, expected):
    assert _errata(html) == expected


def test_latest_errata_in_another_form_fails():
    with pytest.raises(AssertionError, match="Latest Errata is not"):
        _errata("2.0, soon")


def test_a_source_page_becomes_a_valid_record_with_its_level(tmp_path, monkeypatch):
    def license_pass_source(struct):  # the real one needs ~/.pfsrd2
        struct["license"] = {"type": "section", "name": "License", "sections": []}

    monkeypatch.setattr("pfsrd2.source.license_pass_source", license_pass_source)
    page = tmp_path / "Sources.aspx.ID_12.html"
    page.write_text(
        '<html><body><div id="main" class="main"><span></span><hr><span>'
        '<h1 class="title"><a href="Sources.aspx?ID=12">Character Guide</a></h1>'
        '<b>Product Page</b> <u><a href="https://paizo.com">Paizo Store</a></u><br>'
        "<b>Latest Errata</b> 2.0 - 7/9/2021<br><b>Release Date</b> 10/16/2019<br>"
        "</span></div></body></html>"
    )
    options = SimpleNamespace(output=str(tmp_path), dryrun=False, stdout=False, skip_schema=False)
    parse_source(str(page), options)
    record = json.loads((tmp_path / "sources" / "character_guide.json").read_text())
    assert record["schema_version"] == 1.1
    assert record["errata"] == {"label": "2.0", "version": 2.0, "errata_date": "2021-07-09"}


def test_every_parser_runs_the_pass_after_all_that_add_sources():
    """Only the link edition and empty-field passes may come between it and the schema."""
    may_follow = {"link_edition_pass(struct)", "remove_empty_fields(struct)"}
    checked = 0
    for path in glob.glob(PARSERS):
        if path.endswith(("source.py", "license.py", "blog_images.py")):
            continue
        with open(path) as fp:
            lines = [line.strip() for line in fp if not line.strip().startswith("#")]
        lines = [line for line in lines if line]
        for end in [i for i, line in enumerate(lines) if line == "if not options.skip_schema:"]:
            start = end - 1
            while lines[start] in may_follow:
                start -= 1
            assert lines[start] == "errata_from_book_pass(struct)", path
            checked += 1
    assert checked == 22
