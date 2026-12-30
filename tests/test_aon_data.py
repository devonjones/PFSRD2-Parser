"""The AoN view cleans up after killed test runs (PFSRD2-Parser-lsuc)."""

import functools
import multiprocessing
import os
import shutil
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
    env = {**os.environ, "TMPDIR": str(tmp_path)}
    run = subprocess.run(
        [sys.executable, "-c", code], cwd=_ROOT, env=env, capture_output=True, text=True
    )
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


@pytest.fixture
def small_view(tmp_path, monkeypatch):
    """aon_data() on an empty checkout, with its views under tmp_path."""
    (tmp_path / "checkout").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(aon_data, "_checkout", lambda: str(tmp_path / "checkout"))
    # a cache of its own: the other test modules keep the real view
    monkeypatch.setattr(aon_data, "aon_data", functools.cache(aon_data.aon_data.__wrapped__))
    return tmp_path


def _in_forked_worker(fxn):
    worker = multiprocessing.get_context("fork").Process(target=fxn)
    worker.start()
    worker.join()
    assert worker.exitcode == 0


def test_removes_the_view_a_forked_worker_built(small_view):
    _in_forked_worker(aon_data.aon_data)
    (left,) = small_view.glob("aon-data-*")
    view = aon_data.aon_data()
    assert not left.exists(), "a forked worker never runs atexit"
    assert os.path.isdir(view)


def test_forked_worker_keeps_its_parents_view(small_view):
    view = aon_data.aon_data()

    def worker():
        assert aon_data.aon_data() == view
        aon_data._remove_dead_views()

    _in_forked_worker(worker)
    assert os.path.isdir(view)


@pytest.mark.parametrize(
    "name", [f"aon-data-{os.getpid()}-x", "aon-data-99999999ab_x9", "other-1-x"]
)
def test_keeps_live_and_unknown_folders(tmp_path, monkeypatch, name):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    (tmp_path / name).mkdir()
    aon_data._remove_dead_views()
    assert (tmp_path / name).exists()


def test_goes_on_past_another_users_view(tmp_path, monkeypatch):
    answers = iter([PermissionError, ProcessLookupError])

    def kill(pid, sig):
        raise next(answers)

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(os, "kill", kill)
    (tmp_path / "aon-data-1-x").mkdir()
    (tmp_path / "aon-data-2-x").mkdir()
    aon_data._remove_dead_views()
    assert len(list(tmp_path.iterdir())) == 1


def test_another_run_may_remove_the_same_views(tmp_path, monkeypatch):
    rmtree = shutil.rmtree

    def second_to_remove(path, **kwargs):
        rmtree(path)
        rmtree(path, **kwargs)

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(shutil, "rmtree", second_to_remove)
    (tmp_path / "aon-data-99999999-x").mkdir()
    (tmp_path / "aon-data-99999999-y").mkdir()
    aon_data._remove_dead_views()
    assert not list(tmp_path.iterdir())
