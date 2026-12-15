"""A run reaches ~/.pfsrd2 only when it opts in (PFSRD2-Parser-tdyz)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from pfsrd2.enrichment import llm_cache
from pfsrd2.sql import enrichment

REPO = Path(__file__).resolve().parent.parent
# Runs bin/pf2_enrich_abilities on this checkout's pfsrd2: an editable install's
# finder would otherwise import another checkout's.
RUN_FROM_THIS_CHECKOUT = f"""
import runpy, sys
sys.meta_path[:] = [f for f in sys.meta_path if "__editable__" not in repr(f)]
sys.path.insert(0, {str(REPO)!r})
sys.argv[0] = {str(REPO / "bin" / "pf2_enrich_abilities")!r}
runpy.run_path(sys.argv[0], run_name="__main__")
"""
RESOLVERS = [
    (enrichment.DB_PATH_ENV_VAR, enrichment._get_db_path),
    (llm_cache.DB_PATH_ENV_VAR, llm_cache._get_db_path),
]


def _outside_pytest(monkeypatch, tmp_path, env_var):
    monkeypatch.delenv(env_var)
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    monkeypatch.setenv("HOME", str(tmp_path))


@pytest.mark.parametrize("env_var,resolve", RESOLVERS)
def test_a_run_that_did_not_opt_in_is_refused(monkeypatch, tmp_path, env_var, resolve):
    _outside_pytest(monkeypatch, tmp_path, env_var)
    monkeypatch.setenv(enrichment.LIVE_STORES_ENV_VAR, "true")  # only "1" opts in
    with pytest.raises(RuntimeError, match="did not opt in"):
        resolve()
    assert not (tmp_path / ".pfsrd2").exists()


@pytest.mark.parametrize("env_var,resolve", RESOLVERS)
def test_a_run_that_opted_in_gets_the_live_store(monkeypatch, tmp_path, env_var, resolve):
    _outside_pytest(monkeypatch, tmp_path, env_var)
    monkeypatch.setenv(enrichment.LIVE_STORES_ENV_VAR, "1")
    assert Path(resolve()).parent == tmp_path / ".pfsrd2"


def _stats(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PFSRD2_", "PYTEST_"))}
    env["HOME"] = str(tmp_path)
    return subprocess.run(
        [sys.executable, "-c", RUN_FROM_THIS_CHECKOUT, "--stats", *args],
        env=env,
        capture_output=True,
        text=True,
        cwd=REPO,
    )


def test_a_bare_bin_run_never_opens_the_live_store(tmp_path):
    result = _stats(tmp_path)
    assert result.returncode != 0
    assert "did not opt in" in result.stderr
    assert not (tmp_path / ".pfsrd2").exists()


def test_live_flag_opts_in(tmp_path):
    result = _stats(tmp_path, "--live")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / ".pfsrd2" / "enrichment.db").exists()


def test_dir_conf_does_not_opt_the_run_scripts_in():
    out = subprocess.run(
        ["bash", "-c", f"source {REPO / 'bin' / 'dir.conf'} && echo $PFSRD2_LIVE_STORES"],
        env={k: v for k, v in os.environ.items() if k != "PFSRD2_LIVE_STORES"},
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert out == ""
