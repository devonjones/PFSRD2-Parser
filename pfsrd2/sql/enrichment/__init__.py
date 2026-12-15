"""Enrichment database — separate from the main pfsrd2.db.

This DB persists at ~/.pfsrd2/enrichment.db and survives
main DB rebuilds. It has its own migration chain.
"""

import os
import sqlite3
import sys
from contextlib import contextmanager

# Re-export queries for convenient access
from pfsrd2.sql.enrichment.queries import (  # noqa: F401
    NOTHING_EXTRACTED,
    add_review_reason,
    clear_change_needs_review,
    clear_needs_review,
    count_ability_records,
    count_change_records,
    delete_other_usages,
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
    fetch_usage_enrichment,
    fetch_usage_queue,
    insert_ability_record,
    insert_change_record,
    insert_creature_link,
    mark_change_human_verified,
    mark_change_needs_review,
    mark_change_stale,
    mark_human_verified,
    mark_needs_review,
    mark_stale,
    mark_usage_tried,
    refresh_raw_json,
    update_ability_category,
    update_change_enriched_json,
    update_enriched_json,
    update_identity_hash,
    update_is_uma,
    upsert_creature_type,
    upsert_usage_enrichment,
)
from pfsrd2.sql.enrichment.tables import (
    create_ability_creature_links_index,
    create_ability_creature_links_table,
    create_ability_records_index,
    create_ability_records_table,
    create_ability_usage_enrichment_table,
    create_change_records_index,
    create_change_records_table,
    create_creature_types_table,
)

DB_NAME = "enrichment.db"

# Overrides the default ~/.pfsrd2/enrichment.db location. Exists so tests can
# drive the bin/ CLIs against a temp DB instead of the developer's real one.
DB_PATH_ENV_VAR = "PFSRD2_ENRICHMENT_DB"


def refuse_real_store_under_pytest(env_var):
    """Fail a test that would open a store under ~/.pfsrd2 (PFSRD2-Parser-di7z).

    Keyed on PYTEST_CURRENT_TEST, which pytest sets itself, so a test's
    monkeypatch.undo() cannot lift it the way it lifts the conftest override.
    """
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError(
            f"a test reached the real ~/.pfsrd2 store; set {env_var} (tests/conftest.py does)"
        )


# A run opts in to the live stores under ~/.pfsrd2 with this set to 1; bin/dir.conf
# sets it for the pf2_run_*.sh scripts. Anything else (an ad-hoc bin/ run from a
# reviewer, a python -c) must name a store path instead (PFSRD2-Parser-tdyz).
LIVE_STORES_ENV_VAR = "PFSRD2_LIVE_STORES"


def live_store_dir(env_var):
    """~/.pfsrd2, for a run outside pytest that opted in to the live stores."""
    refuse_real_store_under_pytest(env_var)
    if os.environ.get(LIVE_STORES_ENV_VAR) != "1":
        raise RuntimeError(
            f"this run did not opt in to the live ~/.pfsrd2 stores: set {env_var} to a"
            f" scratch path, or {LIVE_STORES_ENV_VAR}=1 for a real run"
        )
    path = os.path.expanduser("~/.pfsrd2")
    os.makedirs(path, exist_ok=True)
    return path


def _get_db_path():
    env_path = os.environ.get(DB_PATH_ENV_VAR)
    if env_path:
        # Announce the redirect: a leaked/typo'd override would otherwise
        # silently create a fresh empty DB and drop all seeded enrichment.
        sys.stderr.write(f"NOTE: {DB_PATH_ENV_VAR} overrides enrichment DB path: {env_path}\n")
        return env_path
    return os.path.join(live_store_dir(DB_PATH_ENV_VAR), DB_NAME)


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


def _create_db_v_7(conn, curs, ver):
    """Version 7: ability_usage_enrichment (PFSRD2-Parser-xr73).

    A creature's numbers and stale flag live on its own usage, keyed
    (creature_game_id, slot), so errata to one creature no longer stales a
    record it shares with others.
    """
    if ver >= 7:
        return ver
    ver = 7
    create_ability_usage_enrichment_table(curs)
    _set_version(curs, ver)
    conn.commit()
    return ver


# --- Connection ---


class _DryRunConnection(sqlite3.Connection):
    """The one connection a dry run shares: commit and close do nothing.

    Every write lands in a single open transaction that the scope rolls back.
    """

    def commit(self):
        pass

    def close(self):
        pass

    def rollback(self):
        pass  # only the scope ends the transaction

    def __exit__(self, *exc):
        return False  # `with conn:` would otherwise commit at C level

    def discard(self):
        self.set_authorizer(None)
        sqlite3.Connection.rollback(self)
        sqlite3.Connection.close(self)


def _deny_transaction_control(action, *_args):
    # COMMIT, ROLLBACK, BEGIN and SAVEPOINT from anyone but the scope (a raw
    # "COMMIT", executescript's implicit commit) fail loudly instead of
    # ending the dry transaction and autocommitting to disk.
    if action in (sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


_DRY = None  # the shared _DryRunConnection while enrichment_read_only(True) is active


@contextmanager
def enrichment_read_only(flag):
    """Within the block, no enrichment write reaches disk if `flag` is set.

    A --dryrun parse (and so every corpus conversion) runs inside this
    (PFSRD2-Parser-adc2). Every get_enrichment_db_connection() in the block
    returns one shared connection to the real store, inside a transaction
    that is always rolled back on exit: every writer still works, and reads
    see the block's own writes. Ending the transaction any other way (a raw
    COMMIT, executescript, `with conn:`) is refused. The store is
    write-locked for the whole block. Nested blocks keep the outer setting.
    """
    global _DRY
    if not flag or _DRY is not None:
        yield
        return
    _DRY = _open_dry_connection(_get_db_path())
    try:
        yield
    finally:
        dry, _DRY = _DRY, None
        dry.discard()


def _open_dry_connection(db_path):
    # A missing store is not created: an empty in-memory one stands in.
    target = db_path if os.path.exists(db_path) else ":memory:"
    conn = sqlite3.connect(target, timeout=30, factory=_DryRunConnection, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=30000")
    # IMMEDIATE: take the write lock now (waiting on busy_timeout), not at the
    # first write, where a writer committing in between fails it at once
    try:
        conn.execute("BEGIN IMMEDIATE")
        _migrate(conn)
    except BaseException:
        conn.discard()  # don't hold the write lock until gc
        raise
    conn.set_authorizer(_deny_transaction_control)
    conn.row_factory = _dict_factory
    return conn


def _migrate(conn):
    curs = conn.cursor()
    try:
        ver = _create_db_v_1(conn, curs)
        ver = _create_db_v_2(conn, curs, ver)
        ver = _create_db_v_3(conn, curs, ver)
        ver = _create_db_v_4(conn, curs, ver)
        ver = _create_db_v_5(conn, curs, ver)
        ver = _create_db_v_6(conn, curs, ver)
        ver = _create_db_v_7(conn, curs, ver)
    finally:
        curs.close()


def get_enrichment_db_connection(db_path=None):
    """Get a connection to the enrichment database.

    Creates the DB and runs migrations if needed.
    Uses WAL mode and a busy timeout so concurrent processes wait
    instead of failing with "database is locked".
    Pass db_path=":memory:" for testing.
    Inside enrichment_read_only(True) and with no db_path, returns the dry
    run's shared connection instead, whose writes are rolled back (see
    there); an explicit db_path is the caller's own store and is not
    intercepted.
    """
    if _DRY is not None and db_path is None:
        # a write outside the transaction would autocommit to disk
        assert _DRY.in_transaction, "dry-run enrichment transaction ended early"
        return _DRY
    if db_path is None:
        db_path = _get_db_path()
    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    _migrate(conn)
    conn.row_factory = _dict_factory
    return conn
