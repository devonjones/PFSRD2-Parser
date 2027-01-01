import os
import sqlite3

from pfsrd2.sql.actions import create_actions_index, create_actions_table
from pfsrd2.sql.armor_groups import create_armor_groups_index, create_armor_groups_table
from pfsrd2.sql.edition_entries import create_edition_entries_table
from pfsrd2.sql.monster_abilities import (
    create_monster_abilities_index,
    create_monster_abilities_table,
)
from pfsrd2.sql.monster_families import (
    create_monster_families_aonid_index,
    create_monster_families_index,
    create_monster_families_name_index,
    create_monster_families_table,
    create_monster_family_link_index,
    create_monster_family_link_table,
)
from pfsrd2.sql.sources import (
    add_source_columns,
    create_sources_index,
    create_sources_table,
)
from pfsrd2.sql.spells import create_spells_table
from pfsrd2.sql.traits import (
    create_trait_link_index,
    create_trait_link_table,
    create_traits_index,
    create_traits_table,
)
from pfsrd2.sql.weapon_groups import create_weapon_groups_index, create_weapon_groups_table


def get_db_path(db_name):
    path = os.path.expanduser("~/.pfsrd2")
    if not os.path.exists(path):
        os.makedirs(path)
    return os.path.abspath(path + "/" + db_name)


def create_db(db_path, replace=False):
    assert not (
        replace and _test_reaches_live_store(db_path)
    ), "a test may not replace the live store"
    if os.path.exists(db_path) and replace:
        os.remove(db_path)
    return get_db_connection(db_path)


def check_db_version(curs):
    sql = "".join(["SELECT MAX(version)", " FROM database_version"])
    curs.execute(sql)
    row = curs.fetchone()
    return row[0]


def set_version(curs, ver):
    sql = "".join(["INSERT INTO database_version", " (version)", " VALUES (?)"])
    curs.execute(sql, (str(ver),))


def create_db_v_1(conn, curs):
    sql = "".join(
        [
            "CREATE TABLE IF NOT EXISTS database_version(",
            "  id INTEGER PRIMARY KEY,",
            "  version INTEGER)",
        ]
    )
    curs.execute(sql)
    ver = check_db_version(curs)
    if not ver:
        ver = 1
        set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_2(conn, curs, ver, source=None):
    if ver >= 2:
        return ver
    ver = 2
    create_traits_table(curs)
    create_traits_index(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_3(conn, curs, ver, source=None):
    if ver >= 3:
        return ver
    ver = 3
    create_monster_abilities_table(curs)
    create_monster_abilities_index(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_4(conn, curs, ver, source=None):
    if ver >= 4:
        return ver
    ver = 4
    create_trait_link_table(curs)
    create_trait_link_index(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_5(conn, curs, ver, source=None):
    if ver >= 5:
        return ver
    ver = 5
    create_sources_table(curs)
    create_sources_index(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_6(conn, curs, ver, source=None):
    # Version 6 previously created armor table, but armor is no longer stored in DB
    # (like creatures, armor is parsed to JSON only)
    if ver >= 6:
        return ver
    ver = 6
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_7(conn, curs, ver, source=None):
    if ver >= 7:
        return ver
    ver = 7
    create_armor_groups_table(curs)
    create_armor_groups_index(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_8(conn, curs, ver, source=None):
    if ver >= 8:
        return ver
    ver = 8
    create_weapon_groups_table(curs)
    create_weapon_groups_index(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_9(conn, curs, ver, source=None):
    if ver >= 9:
        return ver
    ver = 9
    create_monster_families_table(curs)
    create_monster_families_index(curs)
    create_monster_families_aonid_index(curs)
    create_monster_families_name_index(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_10(conn, curs, ver, source=None):
    if ver >= 10:
        return ver
    ver = 10
    create_monster_family_link_table(curs)
    create_monster_family_link_index(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_11(conn, curs, ver, source=None):
    if ver >= 11:
        return ver
    ver = 11
    # edition column is now in the CREATE TABLE definition.
    # This migration is a no-op for fresh DBs.
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_12(conn, curs, ver, source=None):
    if ver >= 12:
        return ver
    ver = 12
    # Dates come from pf2_source_load, so rerun it after this migration.
    add_source_columns(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_13(conn, curs, ver, source=None):
    if ver >= 13:
        return ver
    ver = 13
    # Rows come from pf2_spell_load, so run it after this migration.
    create_spells_table(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_14(conn, curs, ver, source=None):
    if ver >= 14:
        return ver
    ver = 14
    # Rows come from pf2_action_load, so run it after this migration.
    create_actions_table(curs)
    create_actions_index(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_15(conn, curs, ver, source=None):
    if ver >= 15:
        return ver
    ver = 15
    # Rows come from pf2_edition_entry_load, so run it after this migration.
    create_edition_entries_table(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def create_db_v_16(conn, curs, ver, source=None):
    if ver >= 16:
        return ver
    ver = 16
    # Errata levels come from pf2_source_load, so rerun it after this migration.
    add_source_columns(curs)
    set_version(curs, ver)
    conn.commit()
    return ver


def dict_factory(cursor, row):
    d = {}
    for idx, col in enumerate(cursor.description):
        d[col[0]] = row[idx]
    return d


_MIGRATIONS = (
    create_db_v_2,
    create_db_v_3,
    create_db_v_4,
    create_db_v_5,
    create_db_v_6,
    create_db_v_7,
    create_db_v_8,
    create_db_v_9,
    create_db_v_10,
    create_db_v_11,
    create_db_v_12,
    create_db_v_13,
    create_db_v_14,
    create_db_v_15,
    create_db_v_16,
)
DB_VERSION = len(_MIGRATIONS) + 1


def _test_reaches_live_store(db):
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) and os.path.dirname(
        os.path.abspath(os.path.expanduser(db))
    ) == os.path.abspath(os.path.expanduser("~/.pfsrd2"))


def _read_only_connection(db):
    """A test may read the live trait DB but never write it (PFSRD2-Parser-tpfa).

    Migrations write, so instead of running them this requires the store to be
    current already.
    """
    conn = sqlite3.connect(f"file:{os.path.abspath(os.path.expanduser(db))}?mode=ro", uri=True)
    try:
        ver = conn.execute("SELECT MAX(version) FROM database_version").fetchone()[0]
        assert (
            ver == DB_VERSION
        ), f"{db} is at version {ver}, not {DB_VERSION}: migrate it outside pytest"
    except BaseException:
        conn.close()
        raise
    conn.row_factory = dict_factory
    return conn


def get_db_connection(db, source=None):
    if _test_reaches_live_store(db):
        return _read_only_connection(db)
    conn = sqlite3.connect(os.path.expanduser(db))
    curs = conn.cursor()
    try:
        ver = create_db_v_1(conn, curs)
        for migrate in _MIGRATIONS:
            ver = migrate(conn, curs, ver, source)
    finally:
        curs.close()
    conn.row_factory = dict_factory
    return conn
