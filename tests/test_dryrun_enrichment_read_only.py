"""A --dryrun parse never writes the enrichment store on disk (PFSRD2-Parser-adc2)."""

import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from pfsrd2.sql import get_db_path
from pfsrd2.sql.enrichment import (
    DB_PATH_ENV_VAR,
    enrichment_read_only,
    get_enrichment_db_connection,
    upsert_creature_type,
)

# pfsrd2-web sits beside the parser checkout (or above a worktree of it)
_SITE = next(
    (
        p / "pfsrd2-web" / "2e.aonprd.com"
        for p in Path(__file__).resolve().parents
        if (p / "pfsrd2-web").is_dir()
    ),
    Path("/nonexistent"),
)
_CREATURE = _SITE / "Monsters" / "Monsters.aspx.ID_1.html"
_TEMPLATE = _SITE / "MonsterTemplates" / "MonsterTemplates.aspx.ID_1.html"
_FAMILY = _SITE / "MonsterFamilies" / "MonsterFamilies.aspx.ID_1.html"
needs_site = pytest.mark.skipif(
    not _CREATURE.exists() or not os.path.exists(get_db_path("pfsrd2.db")),
    reason="needs pfsrd2-web beside the parser and the pfsrd2.db trait DB",
)


def _rows(path):
    conn = sqlite3.connect(path)
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    conn.close()
    return counts


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = str(tmp_path / "enrichment.db")
    monkeypatch.setenv(DB_PATH_ENV_VAR, path)
    get_enrichment_db_connection().close()  # create + migrate, as a real store
    return path


def _options(dryrun, out=None):
    return SimpleNamespace(
        stdout=True, dryrun=dryrun, skip_schema=True, subtype="creature", output=out
    )


@needs_site
def test_a_dryrun_creature_parse_writes_no_rows(store):
    from pfsrd2.creatures import parse_creature

    before = _rows(store)
    parse_creature(str(_CREATURE), _options(True))
    assert _rows(store) == before


@needs_site
def test_dryrun_template_and_family_parses_run_and_write_no_rows(store):
    # Their change and ability passes write too; in a dry run they write the
    # in-memory copy instead of failing or touching disk.
    from pfsrd2.monster_family import parse_monster_family
    from pfsrd2.monster_template import parse_monster_template

    before = _rows(store)
    parse_monster_template(str(_TEMPLATE), _options(True))
    parse_monster_family(str(_FAMILY), _options(True))
    assert _rows(store) == before


@needs_site
def test_a_real_parse_after_a_dryrun_in_the_same_process_writes(store, tmp_path):
    from pfsrd2.creatures import parse_creature

    parse_creature(str(_CREATURE), _options(True))
    before = _rows(store)
    out = tmp_path / "out"
    parse_creature(str(_CREATURE), _options(False, str(out)))
    assert _rows(store)["ability_records"] > before["ability_records"]
    assert any(out.rglob("*.json"))


def test_dry_writes_are_visible_in_the_run_and_rolled_back_after(store):
    before = _rows(store)
    with enrichment_read_only(True):
        conn = get_enrichment_db_connection()
        upsert_creature_type(conn.cursor(), "scratch-only")
        conn.commit()
        conn.close()
        again = get_enrichment_db_connection()  # the same shared transaction
        assert again.execute("SELECT COUNT(*) AS n FROM creature_types").fetchone()["n"] == 1
        again.close()
    assert _rows(store) == before


def test_a_missing_store_is_not_created_by_a_dry_run(tmp_path, monkeypatch):
    path = tmp_path / "absent.db"
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(path))
    with enrichment_read_only(True):
        get_enrichment_db_connection().close()
    assert not path.exists()


def test_the_scope_is_restored_even_after_an_error(store):
    with pytest.raises(RuntimeError), enrichment_read_only(True):
        raise RuntimeError
    conn = get_enrichment_db_connection()
    upsert_creature_type(conn.cursor(), "on-disk")
    conn.commit()
    conn.close()
    assert _rows(store)["creature_types"] == 1


def test_a_writer_committing_or_closing_cannot_end_the_dry_transaction(store):
    before = _rows(store)
    with enrichment_read_only(True):
        conn = get_enrichment_db_connection()
        upsert_creature_type(conn.cursor(), "first")
        conn.commit()
        conn.rollback()
        conn.close()
        conn = get_enrichment_db_connection()
        upsert_creature_type(conn.cursor(), "second")
        conn.commit()
    assert _rows(store) == before


@pytest.mark.parametrize(
    "escape",
    [
        lambda conn: conn.execute("COMMIT"),
        lambda conn: conn.executescript("SELECT 1;"),
        lambda conn: conn.execute("SAVEPOINT x"),
    ],
    ids=["raw COMMIT", "executescript", "savepoint"],
)
def test_ending_the_dry_transaction_any_other_way_is_refused(store, escape):
    before = _rows(store)
    with enrichment_read_only(True):
        conn = get_enrichment_db_connection()
        upsert_creature_type(conn.cursor(), "written-in-dry-run")
        with pytest.raises(sqlite3.DatabaseError):
            escape(conn)
        upsert_creature_type(conn.cursor(), "after-the-attempt")
    assert _rows(store) == before


def test_with_conn_does_not_commit_a_dry_run(store):
    before = _rows(store)
    with enrichment_read_only(True):
        with get_enrichment_db_connection() as conn:
            upsert_creature_type(conn.cursor(), "inside-with")
        upsert_creature_type(get_enrichment_db_connection().cursor(), "after-with")
    assert _rows(store) == before


def test_migrating_an_old_store_in_a_dry_run_leaves_it_as_it_was(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE unrelated (x)")
    conn.commit()
    conn.close()
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(path))
    with enrichment_read_only(True):
        dry = get_enrichment_db_connection()
        tables = {
            r["name"] for r in dry.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "ability_records" in tables  # migrated inside the transaction
    assert set(_rows(str(path))) == {"unrelated"}


def test_an_error_after_a_dry_write_rolls_it_back_and_frees_the_lock(store):
    before = _rows(store)
    with pytest.raises(RuntimeError), enrichment_read_only(True):
        upsert_creature_type(get_enrichment_db_connection().cursor(), "doomed")
        raise RuntimeError("parse failed")
    assert _rows(store) == before
    conn = get_enrichment_db_connection()  # the lock is free: a real write goes through
    upsert_creature_type(conn.cursor(), "real")
    conn.commit()
    assert _rows(store) != before
