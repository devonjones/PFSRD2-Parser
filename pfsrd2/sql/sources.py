import json

from universal.universal import SPLIT_SOURCES, test_key_is_value, walk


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
    and that book's level. Nested sources are only set: an embedded trait's came
    from the store.
    """
    from pfsrd2.sql import get_db_connection, get_db_path

    with get_db_connection(get_db_path("pfsrd2.db")) as conn:
        curs = conn.cursor()
        curs.execute("SELECT name, errata_label FROM sources WHERE errata_date IS NOT NULL")
        levels = {row["name"]: row["errata_label"] for row in curs.fetchall()}
    assert all(levels.values()), (
        "pfsrd2.db has errata dates without levels: run bin/pf2_run_sources.sh, which"
        " parses the sources and loads them"
    )
    own = struct["sources"]
    for mark in [s["errata"] for s in own if "errata" in s]:
        books = {s["name"] for s in own if s["link"].get("aonid") == mark.get("aonid")}
        # AoN has one page, so one level, for both editions of Treasure Vault
        books |= {new for book in books for new in SPLIT_SOURCES.get(book, {}).values()}
        found = {levels[book] for book in books if book in levels}
        assert found == {mark["name"]}, (
            f"{struct['name']}: the page marks errata {mark['name']} of Sources"
            f" {mark.get('aonid')}, but the record's books there are {sorted(books)}"
            f" with errata {sorted(found)}"
        )

    def _set(source, _parent):
        source.pop("errata", None)
        level = levels.get(source["name"])
        if level:
            link = {"type": "link", "name": level, "alt": level, "game-obj": "Sources"}
            if "aonid" in source.get("link", {}):
                link["aonid"] = source["link"]["aonid"]
            source["errata"] = link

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
