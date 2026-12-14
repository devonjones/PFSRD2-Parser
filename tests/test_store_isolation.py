"""No test may open the real ~/.pfsrd2 stores (PFSRD2-Parser-di7z)."""

import os

import pytest

from pfsrd2.enrichment import llm_cache
from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR, get_enrichment_db_connection


def test_every_test_gets_tmp_stores(tmp_path):
    assert os.environ[DB_PATH_ENV_VAR] == str(tmp_path / "enrichment.db")
    assert os.environ[llm_cache.DB_PATH_ENV_VAR] == str(tmp_path / "llm_cache.db")
    assert llm_cache._get_db_path() == str(tmp_path / "llm_cache.db")


@pytest.mark.parametrize(
    "env_var, open_store",
    [
        (DB_PATH_ENV_VAR, get_enrichment_db_connection),
        (llm_cache.DB_PATH_ENV_VAR, llm_cache._get_db_path),
    ],
)
def test_dropping_the_override_cannot_reach_the_real_store(monkeypatch, env_var, open_store):
    monkeypatch.undo()  # what a careless test does: the conftest override is gone
    monkeypatch.delenv(env_var, raising=False)  # undo() restores any shell export
    with pytest.raises(RuntimeError, match="real ~/.pfsrd2 store"):
        open_store()
