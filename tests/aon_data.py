"""pfsrd2-data as AoN printed it, for the corpus tests: a symlink view of the
checkout beside this repo with every corpus-written record left out.

The tests invent blocks and resolve them against real AoN records. Corpus
output committed to pfsrd2-data would otherwise collide with the invented
blocks, so they would read as already present or as possible reprints
(PFSRD2-Parser-1uuo).
"""

import atexit
import functools
import glob
import json
import os
import re
import shutil
import tempfile

# every pfsrd2-data directory the corpus converters read
_DIRS = ("hazards", "monsters", "monster_templates", "npcs", "sources")


def _checkout():
    d = os.path.dirname(os.path.abspath(__file__))
    while d != os.path.dirname(d):
        if os.path.isdir(os.path.join(d, "pfsrd2-data", "sources")):
            return os.path.join(d, "pfsrd2-data")
        d = os.path.dirname(d)
    return ""


def _remove_dead_views():
    """Remove the views of processes that ended without running atexit: killed
    test runs, and forked workers, which leave through os._exit.

    162 of them once used up every inode of /tmp (PFSRD2-Parser-lsuc). pytest's
    own temp folder is no help: it keeps a killed run's files for three days.
    """
    for view in glob.glob(os.path.join(tempfile.gettempdir(), "aon-data-*")):
        pid = re.match(r"aon-data-(\d+)-", os.path.basename(view))
        if not pid:
            continue
        try:
            os.kill(int(pid[1]), 0)
        except ProcessLookupError:
            shutil.rmtree(view, ignore_errors=True)
        except PermissionError:
            pass  # alive, another user's


@functools.cache
def aon_data():
    """Path to the view, or "" with no pfsrd2-data checkout (tests then skip)."""
    real = _checkout()
    if not real:
        return ""
    _remove_dead_views()
    view = tempfile.mkdtemp(prefix=f"aon-data-{os.getpid()}-")
    atexit.register(shutil.rmtree, view, True)
    for sub in _DIRS:
        for root, _, files in os.walk(os.path.join(real, sub)):
            for name in files:
                path = os.path.join(root, name)
                if not name.endswith(".json"):
                    continue
                with open(path) as fp:
                    if "corpus" in json.load(fp):
                        continue
                dest = os.path.join(view, os.path.relpath(path, real))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                os.symlink(path, dest)
    os.symlink(
        os.path.join(real, "game_id_aliases.json"), os.path.join(view, "game_id_aliases.json")
    )
    return view
