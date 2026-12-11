"""A --dryrun parse never writes the enrichment store (PFSRD2-Parser-adc2)."""

import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from pfsrd2.sql import get_db_path
from pfsrd2.sql.enrichment import (
    DB_PATH_ENV_VAR,
    get_enrichment_db_connection,
    set_enrichment_read_only,
)

# pfsrd2-web sits beside the parser checkout (or above a worktree of it)
_WEB = next(
    (
        p / "pfsrd2-web" / "2e.aonprd.com" / "Monsters"
        for p in Path(__file__).resolve().parents
        if (p / "pfsrd2-web").is_dir()
    ),
    Path("/nonexistent"),
)
_PAGE = _WEB / "Monsters.aspx.ID_1.html"
needs_corpus = pytest.mark.skipif(
    not _PAGE.exists() or not os.path.exists(get_db_path("pfsrd2.db")),
    reason="needs pfsrd2-web beside the parser and the pfsrd2.db trait DB",
)


def _rows(path):
    conn = sqlite3.connect(path)
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    conn.close()
    return counts


@pytest.fixture
def temp_store(tmp_path, monkeypatch):
    path = str(tmp_path / "enrichment.db")
    monkeypatch.setenv(DB_PATH_ENV_VAR, path)
    get_enrichment_db_connection().close()  # create + migrate, as a real store
    yield path
    set_enrichment_read_only(False)


def _parse(dryrun):
    from pfsrd2.creatures import parse_creature

    options = SimpleNamespace(
        stdout=True, dryrun=dryrun, skip_schema=True, subtype="creature", output=None
    )
    return parse_creature(str(_PAGE), options)


@needs_corpus
def test_a_dryrun_parse_writes_no_rows(temp_store):
    before = _rows(temp_store)
    _parse(dryrun=True)
    assert _rows(temp_store) == before


@needs_corpus
def test_control_a_real_parse_does_write(temp_store):
    # The same parsed creature through the writing pass: proves _rows sees writes.
    from pfsrd2.ability_enrichment import ability_enrichment_pass

    before = _rows(temp_store)

    struct = _parse(dryrun=True)
    set_enrichment_read_only(False)
    ability_enrichment_pass(struct)
    assert _rows(temp_store)["ability_records"] > before["ability_records"]


def test_read_only_connections_refuse_writes(tmp_path, monkeypatch):
    path = str(tmp_path / "enrichment.db")
    monkeypatch.setenv(DB_PATH_ENV_VAR, path)
    get_enrichment_db_connection().close()
    set_enrichment_read_only(True)
    try:
        conn = get_enrichment_db_connection()
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM ability_records")
        conn.close()
    finally:
        set_enrichment_read_only(False)


@needs_corpus
def test_a_real_parse_after_a_dryrun_in_the_same_process_writes(temp_store, tmp_path):
    # The switch is process-global; each parse sets it both ways, so a dry
    # parse can't leave a later real one read-only.
    from pfsrd2.creatures import parse_creature

    _parse(dryrun=True)
    before = _rows(temp_store)
    out = tmp_path / "out"
    options = SimpleNamespace(
        stdout=True, dryrun=False, skip_schema=True, subtype="creature", output=str(out)
    )
    parse_creature(str(_PAGE), options)
    assert _rows(temp_store)["ability_records"] > before["ability_records"]
    assert any(out.rglob("*.json"))
