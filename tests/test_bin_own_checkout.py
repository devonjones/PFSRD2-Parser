"""A bin/ script imports the packages of its own checkout (PFSRD2-Parser-rtu0).

The venv puts the main checkout ahead of PYTHONPATH, so a script run from a
worktree or a copy used to load main's code without a word.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "bin"
PACKAGES = ("pfsrd2", "universal", "pfsrd", "sfsrd")
IMPORT = re.compile(rf"^\s*(?:from|import) (?:{'|'.join(PACKAGES)})\b", re.M)


def _imports_a_package(path):
    if not path.is_file():
        return False
    text = path.read_text()
    return "python" in text.partition("\n")[0] and bool(IMPORT.search(text))


SCRIPTS = sorted(p.name for p in BIN.iterdir() if _imports_a_package(p))


def _checkout(root):
    """A checkout whose packages print where they are and end the process."""
    for name in PACKAGES:
        (root / name).mkdir(parents=True)
        (root / name / "__init__.py").write_text(
            "import os\nprint(os.path.dirname(os.path.dirname(__file__)), flush=True)\nos._exit(0)\n"
        )
    return root


def test_the_scripts_are_found():
    assert {"pf2_creature_parse", "pf2_enrich_abilities", "pf2_check_completeness"} <= set(SCRIPTS)


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_imports_its_own_checkout(name, tmp_path):
    main = _checkout(tmp_path / "main")
    copy = _checkout(tmp_path / "copy")
    (copy / "bin").mkdir()
    shutil.copy(BIN / name, copy / "bin")
    # Started through a link from outside, as from a directory on PATH
    link = tmp_path / "links" / name
    link.parent.mkdir()
    link.symlink_to(copy / "bin" / name)
    # -S keeps the venv's .pth out. With it, a script without its sys.path line would
    # run for real on the developer's main checkout, and not stop at the stubs in `main`.
    path = os.pathsep.join([str(main), *filter(None, sys.path)])
    result = subprocess.run(
        [sys.executable, "-S", str(link)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=main,
        env={**os.environ, "HOME": str(tmp_path), "PYTHONPATH": path},
    )
    assert result.stdout.strip() == str(copy.resolve()), result.stderr
