import json
from contextlib import closing

from universal.universal import (
    CORPUS_BOOKS,
    SPLIT_SOURCES,
    sources_with_edition,
    test_key_is_value,
    walk,
)

# The source of text we wrote ourselves, such as [Magical Tradition]. It is not a book.
OWN_SOURCE = "Masterwork Tools"


def set_edition_from_db_pass(struct):
    """Set struct edition based on source book edition from DB."""
    from pfsrd2.sql import get_db_connection, get_db_path

    db_path = get_db_path("pfsrd2.db")
    with get_db_connection(db_path) as conn:
        curs = conn.cursor()
        for source in struct.get("sources", []):
            fetch_source_by_name(curs, source["name"])
            row = curs.fetchone()
            if row and row.get("edition"):
                struct["edition"] = row["edition"]
                return
    assert "edition" in struct, (
        f"set_edition_from_db_pass: could not resolve edition from sources "
        f"{[s.get('name') for s in struct.get('sources', [])]}"
    )


def errata_from_book_pass(struct):
    """Give every source in the record its book's errata level from the store.

    AoN stopped printing the mark on record pages, so a page alone can't say.
    Where a page still has one on its own sources, it must name one of its books
    and that book's level. Nested sources are only set. No source, nested or not, may
    have a split book's old name in a piece of the new edition.
    """
    # A corpus book's source record has no errata, and its first conversion runs
    # before the store has the book.
    _set_errata(struct, {OWN_SOURCE: None, **dict.fromkeys(CORPUS_BOOKS), **_book_levels()})


def _book_levels():
    """Every book in the store with its errata level, None when it has none."""
    # pfsrd2.sql imports this module
    from pfsrd2.sql import get_db_connection, get_db_path

    with closing(get_db_connection(get_db_path("pfsrd2.db"))) as conn:
        curs = conn.cursor()
        curs.execute("SELECT name, errata_date, errata_label FROM sources")
        rows = curs.fetchall()
    levels = {row["name"]: row["errata_label"] for row in rows}
    assert any(levels.values()) and all(r["errata_label"] for r in rows if r["errata_date"]), (
        "pfsrd2.db has no errata levels, or dates without levels: run"
        " bin/pf2_run_sources.sh, which parses the sources and loads them"
    )
    return levels


def _check_page_marks(struct, levels):
    own = struct["sources"]
    for source, edition in sources_with_edition(struct):
        assert edition not in SPLIT_SOURCES.get(source["name"], {}), (
            f"{struct['name']}: {edition}, but a source is still called"
            f" {source['name']}: run source_edition_override_pass"
        )
    for mark in [s["errata"] for s in own if "errata" in s]:
        books = {s["name"] for s in own if s["link"].get("aonid") == mark.get("aonid")}
        # AoN has one page, so one level, for both editions of Treasure Vault
        books |= {new for book in books for new in SPLIT_SOURCES.get(book, {}).values()}
        found = {levels.get(book) for book in books} - {None}
        assert found == {mark["name"]}, (
            f"{struct['name']}: the page marks errata {mark['name']} of Sources"
            f" {mark.get('aonid')}, but the record's books there are {sorted(books)}"
            f" with errata {sorted(found)}"
        )


def _set_errata(struct, levels):
    def _set(source, _parent):
        name = source["name"]
        assert name in levels, f"{struct['name']}: {name!r} is not a book in pfsrd2.db"
        source.pop("errata", None)
        level = levels[name]
        if level:
            link = {"type": "link", "name": level, "alt": level, "game-obj": "Sources"}
            if "aonid" in source["link"]:
                link["aonid"] = source["link"]["aonid"]
            source["errata"] = link

    _check_page_marks(struct, levels)
    walk(struct, test_key_is_value("type", "source"), _set)


def create_sources_table(curs):
    sql = """
CREATE TABLE sources (
  source_id INTEGER PRIMARY KEY,
  game_id TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  edition TEXT,
  license TEXT,
  release_date TEXT,
  errata_date TEXT,
  errata_label TEXT
)
"""
    curs.execute(sql)


def create_sources_index(curs):
    sql = """
CREATE INDEX sources_game_id
 ON sources (game_id)
"""
    curs.execute(sql)


def truncate_sources(curs):
    sql = "DELETE FROM sources"
    curs.execute(sql)


def insert_source(curs, source):
    text = json.dumps(source["license"])
    values = [
        source["game-id"],
        source["name"],
        source.get("edition"),
        text,
        source.get("release_date"),
        source.get("errata", {}).get("errata_date"),
        source.get("errata", {}).get("label"),
    ]
    sql = """
INSERT INTO sources
 (game_id, name, edition, license, release_date, errata_date, errata_label)
 VALUES
 (?, ?, ?, ?, ?, ?, ?)
"""
    curs.execute(sql, values)
    return curs.lastrowid


def fetch_source(curs, game_id):
    values = [game_id]
    sql = """
SELECT *
 FROM sources
 WHERE game_id = ?
"""
    curs.execute(sql, values)


def fetch_source_by_name(curs, name):
    values = [name]
    sql = """
SELECT s.*
 FROM sources s
 WHERE s.name = ?
"""
    curs.execute(sql, values)


def add_source_columns(curs):
    # A fresh DB already has them from create_sources_table.
    have = {row[1] for row in curs.execute("PRAGMA table_info(sources)")}
    for column in ("release_date", "errata_date", "errata_label"):
        if column not in have:
            curs.execute(f"ALTER TABLE sources ADD COLUMN {column} TEXT")
