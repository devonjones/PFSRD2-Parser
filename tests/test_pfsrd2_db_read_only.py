"""Under pytest the live trait DB opens read-only (PFSRD2-Parser-tpfa)."""

import os
import sqlite3

import pytest

from pfsrd2.sql import DB_VERSION, create_db, get_db_connection, get_db_path


@pytest.fixture
def live_store(tmp_path, monkeypatch):
    """A current ~/.pfsrd2/pfsrd2.db under a scratch HOME, migrated as a real run would."""
    monkeypatch.setenv("HOME", str(tmp_path))
    current = os.environ["PYTEST_CURRENT_TEST"]
    monkeypatch.delenv("PYTEST_CURRENT_TEST")  # migrate as a run outside pytest
    get_db_connection(get_db_path("pfsrd2.db")).close()
    monkeypatch.setenv("PYTEST_CURRENT_TEST", current)
    return get_db_path("pfsrd2.db")


def test_a_test_cannot_write_the_live_store(live_store):
    conn = get_db_connection(live_store)
    assert (
        conn.execute("SELECT MAX(version) AS v FROM database_version").fetchone()["v"] == DB_VERSION
    )
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute("INSERT INTO database_version (version) VALUES (99)")
    conn.close()


def test_a_stale_live_store_is_refused_not_migrated(live_store):
    conn = sqlite3.connect(live_store)
    with conn:
        conn.execute("DELETE FROM database_version WHERE version = ?", (DB_VERSION,))
    conn.close()
    with pytest.raises(AssertionError, match="migrate it outside pytest"):
        get_db_connection(live_store)


def test_a_store_outside_the_live_dir_stays_writable(tmp_path):
    conn = get_db_connection(str(tmp_path / "scratch.db"))
    conn.execute("INSERT INTO database_version (version) VALUES (99)")
    conn.close()


def test_a_test_cannot_replace_the_live_store(live_store):
    with pytest.raises(AssertionError, match="may not replace the live store"):
        create_db(live_store, replace=True)
    assert os.path.exists(live_store)


def _open_fds_on(path):
    fds = "/proc/self/fd"
    return sum(1 for fd in os.listdir(fds) if os.path.realpath(os.path.join(fds, fd)) == path)


def test_a_refused_open_closes_its_connection(live_store):
    conn = sqlite3.connect(live_store)
    with conn:
        conn.execute("DELETE FROM database_version WHERE version = ?", (DB_VERSION,))
    conn.close()
    before = _open_fds_on(os.path.realpath(live_store))
    with pytest.raises(AssertionError):
        get_db_connection(live_store)
    assert _open_fds_on(os.path.realpath(live_store)) == before


def test_replace_recreates_a_scratch_store(tmp_path):
    db = str(tmp_path / "scratch.db")
    conn = create_db(db)
    conn.execute("INSERT INTO database_version (version) VALUES (99)")
    conn.commit()
    conn.close()
    conn = create_db(db, replace=True)
    assert (
        conn.execute("SELECT MAX(version) AS v FROM database_version").fetchone()["v"] == DB_VERSION
    )
    conn.close()
