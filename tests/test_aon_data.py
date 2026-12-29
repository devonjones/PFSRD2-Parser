"""The AoN view cleans up after killed test runs (PFSRD2-Parser-lsuc)."""

import os
import signal
import subprocess
import sys
import tempfile

import pytest

from tests import aon_data

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _killed_run(tmp_path):
    """A process that builds its view of a one-record checkout, then is killed."""
    code = (
        "import os, signal\n"
        "from tests import aon_data\n"
        f"aon_data._checkout = lambda: {str(tmp_path / 'checkout')!r}\n"
        "print(aon_data.aon_data(), flush=True)\n"
        "os.kill(os.getpid(), signal.SIGKILL)\n"
    )
    env = {**os.environ, "TMPDIR": str(tmp_path), "PYTHONPATH": _ROOT}
    run = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert run.returncode == -signal.SIGKILL, run.stderr
    return run.stdout.strip()


def test_next_run_removes_the_view_of_a_killed_one(tmp_path):
    record = tmp_path / "checkout" / "monsters" / "book" / "a.json"
    record.parent.mkdir(parents=True)
    record.write_text("{}")
    first = _killed_run(tmp_path)
    assert os.path.exists(first), "a killed run leaves its view"
    second = _killed_run(tmp_path)
    assert not os.path.exists(first)
    assert os.path.exists(os.path.join(second, "monsters", "book", "a.json"))
    assert record.exists(), "only the links go, not the records"


@pytest.mark.parametrize("name", [f"aon-data-{os.getpid()}-x", "aon-data-99999999ab_x9", "other-1-x"])
def test_keeps_live_and_unknown_folders(tmp_path, monkeypatch, name):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    (tmp_path / name).mkdir()
    aon_data._remove_dead_views()
    assert (tmp_path / name).exists()


def test_keeps_another_users_view(tmp_path, monkeypatch):
    def not_ours(pid, sig):
        raise PermissionError

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(os, "kill", not_ours)
    (tmp_path / "aon-data-1-x").mkdir()
    aon_data._remove_dead_views()
    assert (tmp_path / "aon-data-1-x").exists()
