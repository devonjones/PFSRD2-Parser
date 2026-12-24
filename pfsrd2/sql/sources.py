import json
from contextlib import closing

from pfsrd2.constants import ORC_LICENSE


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


def book_is_orc(sources):
    """Whether the first of `sources` the sources store holds was published
    under the ORC, or None if it holds none of them. AoN marks pages by rules
    edition, not license: Guns & Gears pages lack Legacy Content though the
    book is OGL, and Pathfinder #193-#200 carry it though they are ORC."""
    from pfsrd2.sql import get_db_connection, get_db_path

    with closing(get_db_connection(get_db_path("pfsrd2.db"))) as conn:
        curs = conn.cursor()
        curs.execute("SELECT COUNT(*) AS n FROM sources")
        assert curs.fetchone()["n"], "the sources store is empty: load sources first"
        for source in sources:
            fetch_source_by_name(curs, source["name"])
            row = curs.fetchone()
            if row:
                kind = json.loads(row["license"])["license"]
                assert kind in (ORC_LICENSE["license"], "OPEN GAME LICENSE Version 1.0a"), (
                    source["name"],
                    kind,
                )
                return kind == ORC_LICENSE["license"]
    return None


def create_sources_table(curs):
    sql = """
CREATE TABLE sources (
  source_id INTEGER PRIMARY KEY,
  game_id TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  edition TEXT,
  license TEXT,
  release_date TEXT,
  errata_date TEXT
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
    ]
    sql = """
INSERT INTO sources
 (game_id, name, edition, license, release_date, errata_date)
 VALUES
 (?, ?, ?, ?, ?, ?)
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


def add_source_date_columns(curs):
    # A fresh DB already has them from create_sources_table.
    have = {row[1] for row in curs.execute("PRAGMA table_info(sources)")}
    for column in ("release_date", "errata_date"):
        if column not in have:
            curs.execute(f"ALTER TABLE sources ADD COLUMN {column} TEXT")
