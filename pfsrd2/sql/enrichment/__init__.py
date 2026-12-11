"""Enrichment database — separate from the main pfsrd2.db.

This DB persists at ~/.pfsrd2/enrichment.db and survives
main DB rebuilds. It has its own migration chain.
"""

import os
import sqlite3
import sys

# Re-export queries for convenient access
from pfsrd2.sql.enrichment.queries import (  # noqa: F401
    add_review_reason,
    clear_change_needs_review,
    clear_needs_review,
    count_ability_records,
    count_change_records,
    fetch_abilities_by_name,
    fetch_abilities_for_creature,
    fetch_ability_by_hash,
    fetch_ability_by_id,
    fetch_all_creature_types,
    fetch_change_by_hash,
    fetch_changes_for_source,
    fetch_changes_needing_enrichment,
    fetch_creatures_for_ability,
    fetch_majority_category_for_name,
    fetch_needing_enrichment,
    fetch_needs_review,
    fetch_stale,
    fetch_uncategorized_abilities,
    fetch_unenriched,
    insert_ability_record,
    insert_change_record,
    insert_creature_link,
    mark_change_human_verified,
    mark_change_needs_review,
    mark_change_stale,
    mark_human_verified,
    mark_needs_review,
    mark_stale,
    refresh_raw_json,
    update_ability_category,
    update_change_enriched_json,
    update_enriched_json,
    update_identity_hash,
    update_is_uma,
    upsert_creature_type,
)
from pfsrd2.sql.enrichment.tables import (
    create_ability_creature_links_index,
    create_ability_creature_links_table,
    create_ability_records_index,
    create_ability_records_table,
    create_change_records_index,
    create_change_records_table,
    create_creature_types_table,
)

DB_NAME = "enrichment.db"

# Overrides the default ~/.pfsrd2/enrichment.db location. Exists so tests can
# drive the bin/ CLIs against a temp DB instead of the developer's real one.
DB_PATH_ENV_VAR = "PFSRD2_ENRICHMENT_DB"


def _get_db_path():
    env_path = os.environ.get(DB_PATH_ENV_VAR)
    if env_path:
        # Announce the redirect: a leaked/typo'd override would otherwise
        # silently create a fresh empty DB and drop all seeded enrichment.
        sys.stderr.write(f"NOTE: {DB_PATH_ENV_VAR} overrides enrichment DB path: {env_path}\n")
        return env_path
    path = os.path.expanduser("~/.pfsrd2")
    if not os.path.exists(path):
        os.makedirs(path)
    return os.path.join(path, DB_NAME)


def _dict_factory(cursor, row):
    d = {}
    for idx, col in enumerate(cursor.description):
        d[col[0]] = row[idx]
    return d


def _check_version(curs):
    sql = "SELECT MAX(version) FROM enrichment_db_version"
    curs.execute(sql)
    row = curs.fetchone()
    return row[0]


def _set_version(curs, ver):
    sql = "INSERT INTO enrichment_db_version (version) VALUES (?)"
    curs.execute(sql, (str(ver),))


# --- Migration chain ---


def _create_db_v_1(conn, curs):
    """Version 1: Create version tracking table."""
    sql = "\n".join(
        [
            "CREATE TABLE IF NOT EXISTS enrichment_db_version(",
            "  id INTEGER PRIMARY KEY,",
            "  version INTEGER)",
        ]
    )
    curs.execute(sql)
    ver = _check_version(curs)
    if not ver:
        ver = 1
        _set_version(curs, ver)
    conn.commit()
    return ver


def _create_db_v_2(conn, curs, ver):
    """Version 2: Create ability_records and ability_creature_links tables."""
    if ver >= 2:
        return ver
    ver = 2
    create_ability_records_table(curs)
    create_ability_records_index(curs)
    create_ability_creature_links_table(curs)
    create_ability_creature_links_index(curs)
    _set_version(curs, ver)
    conn.commit()
    return ver


def _create_db_v_3(conn, curs, ver):
    """Version 3: Add needs_review flag and review_reason to ability_records."""
    if ver >= 3:
        return ver
    ver = 3
    curs.execute("ALTER TABLE ability_records" " ADD COLUMN needs_review INTEGER DEFAULT 0")
    curs.execute("ALTER TABLE ability_records" " ADD COLUMN review_reason TEXT")
    curs.execute("CREATE INDEX ability_records_needs_review" " ON ability_records (needs_review)")
    _set_version(curs, ver)
    conn.commit()
    return ver


def _create_db_v_4(conn, curs, ver):
    """Version 4: Create change_records table for template/family rule enrichment."""
    if ver >= 4:
        return ver
    ver = 4
    create_change_records_table(curs)
    create_change_records_index(curs)
    _set_version(curs, ver)
    conn.commit()
    return ver


def _create_db_v_5(conn, curs, ver):
    """Version 5: Add ability_category and is_uma to ability_records.

    ability_category: which creature stat block list this ability belongs to
    (automatic, reactive, offensive, interaction, special_sense, hp_automatic,
    communication). Populated by enrichment from creature data or LLM.

    is_uma: whether this ability is a Universal Monster Ability. Populated
    mechanistically by checking the monster_abilities DB.
    """
    if ver >= 5:
        return ver
    ver = 5
    curs.execute("ALTER TABLE ability_records ADD COLUMN ability_category TEXT")
    curs.execute("ALTER TABLE ability_records ADD COLUMN is_uma INTEGER DEFAULT 0")
    curs.execute(
        "CREATE INDEX ability_records_ability_category" " ON ability_records (ability_category)"
    )
    _set_version(curs, ver)
    conn.commit()
    return ver


def _create_db_v_6(conn, curs, ver):
    """Version 6: Creature types table (case-insensitive name).

    Source of truth for "is this name a creature type?" — populated by the
    creature parser as it encounters types, and queried by the template/family
    enrichment code to decide trait vs creature_type routing. The name column
    is COLLATE NOCASE so trait links that lowercase names still match the
    canonical title-cased form stored by the creature parser.
    """
    if ver >= 6:
        return ver
    ver = 6
    create_creature_types_table(curs)
    _set_version(curs, ver)
    conn.commit()
    return ver


# --- Connection ---


# Set by a parse run with --dryrun (or a corpus conversion): every connection
# this process opens is then read-only, so no caller can write the shared store
# from a run that promised not to write (PFSRD2-Parser-adc2).
_READ_ONLY = False


def set_enrichment_read_only(flag):
    global _READ_ONLY
    _READ_ONLY = bool(flag)


def enrichment_read_only():
    return _READ_ONLY


def get_enrichment_db_connection(db_path=None):
    """Get a connection to the enrichment database.

    Creates the DB and runs migrations if needed.
    Uses WAL mode and a busy timeout so concurrent processes wait
    instead of failing with "database is locked".
    Pass db_path=":memory:" for testing.
    """
    if db_path is None:
        db_path = _get_db_path()
    if _READ_ONLY and db_path != ":memory:":
        # mode=ro: sqlite refuses any write; no migrations (they write)
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
        conn.execute("PRAGMA busy_timeout=30000")
        conn.row_factory = _dict_factory
        return conn
    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    curs = conn.cursor()
    try:
        ver = _create_db_v_1(conn, curs)
        ver = _create_db_v_2(conn, curs, ver)
        ver = _create_db_v_3(conn, curs, ver)
        ver = _create_db_v_4(conn, curs, ver)
        ver = _create_db_v_5(conn, curs, ver)
        ver = _create_db_v_6(conn, curs, ver)
    finally:
        curs.close()
    conn.row_factory = _dict_factory
    return conn
