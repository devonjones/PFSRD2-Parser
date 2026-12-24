"""A run script for a store-loaded type reloads its pfsrd2.db table, so a seeded
regen can't leave dependents embedding a stale copy (PFSRD2-Parser-vgzm).

Each script runs for real, in a scratch bin/ whose commands are stubs that log
their name: a seed of just `done` parses nothing, and must still reach the loader.
"""

import os
import re
import shutil
import stat
import subprocess

import pytest

BIN = os.path.join(os.path.dirname(__file__), "..", "bin")
LOADERS = {
    "sources": "pf2_source_load",
    "traits": "pf2_trait_load",
    "spells": "pf2_spell_load",
    "monster_abilities": "pf2_monster_ability_load",
    "actions": "pf2_action_load",
    "armor_groups": "pf2_armor_group_load",
    "weapon_groups": "pf2_weapon_group_load",
    "monster_families": "pf2_monster_family_load",
}
STUB = '#!/bin/bash\necho "$(basename "$0")" >> "$CALLS"\nexit "${{FAIL_{name}:-0}}"\n'


def _run(tmp_path, run, **env):
    script = f"pf2_run_{run}.sh"
    shutil.copy(os.path.join(BIN, script), tmp_path)
    with open(os.path.join(BIN, script)) as fp:
        body = fp.read()
    (tmp_path / "dir.conf").write_text(f"export PF2_DATA_DIR={tmp_path}\n")
    for name in set(re.findall(r'"\$BIN_DIR/([\w.]+)"', body)) - {"dir.conf"}:
        if name.startswith("errors."):
            continue
        stub = tmp_path / name
        stub.write_text(STUB.format(name=re.sub(r"\W", "_", name)))
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    seed = re.search(r'test -f "\$BIN_DIR/(errors\.[\w.]+)"', body)[1]
    (tmp_path / seed).write_text("done\n")
    calls = tmp_path / "calls"
    proc = subprocess.run(
        ["bash", str(tmp_path / script)],
        env={**os.environ, "CALLS": str(calls), **env},
        capture_output=True,
    )
    return proc.returncode, calls.read_text().split() if calls.exists() else []


def test_every_loader_has_a_run_script():
    loaders = {f for f in os.listdir(BIN) if f.startswith("pf2_") and f.endswith("_load")}
    assert loaders == set(LOADERS.values())


@pytest.mark.parametrize("run,loader", LOADERS.items())
def test_a_seeded_run_that_parses_nothing_still_reloads(tmp_path, run, loader):
    code, calls = _run(tmp_path, run)
    assert code == 0
    assert calls[-1] == loader


@pytest.mark.parametrize("run,loader", LOADERS.items())
def test_a_failed_schema_copy_fails_the_run(tmp_path, run, loader):
    code, calls = _run(tmp_path, run, FAIL_copy_schema_sh="1")
    assert code != 0
    assert loader not in calls
