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
    "conditions": "pf2_edition_entry_load",
    "domains": "pf2_edition_entry_load",
    "rituals": "pf2_edition_entry_load",
    "skills": "pf2_edition_entry_load",
    "feats": "pf2_edition_entry_load",
    "equipment weapon": "pf2_edition_entry_load",
    "equipment equipment": "pf2_edition_entry_load",
}
STUB = (
    '#!/bin/bash\necho "$(basename "$0") $*" >> "$CALLS"\n'
    '[[ -n "$FAIL_ARG" && " $* " == *" $FAIL_ARG "* ]] && exit 1\n'
    '[[ -n "$KEEP" && "$0" == *_parse ]] && echo "$KEEP $*" >> "$PFSRD2_CORPUS_KEPT"\n'
    'exit "${{FAIL_{name}:-0}}"\n'
)
CHECKS = {
    "creatures": "pf2_check_game_ids",
    "npcs": "pf2_check_game_ids",
    "feats": "pf2_check_game_ids",
    "spells": "pf2_check_game_ids",
    "equipment armor": "pf2_check_game_ids",
    "equipment equipment": "pf2_check_game_ids",
    "equipment shield": "pf2_check_game_ids",
    "equipment siege_weapon": "pf2_check_game_ids",
    "equipment vehicle": "pf2_check_game_ids",
    "equipment weapon": "pf2_check_game_ids",
    "monster_families": "pf2_check_ability_pools",
    "monster_templates": "pf2_check_ability_pools",
}
ID_RUNS = [
    "feats",
    "spells",
    "equipment armor",
    "equipment equipment",
    "equipment shield",
    "equipment siege_weapon",
    "equipment vehicle",
    "equipment weapon",
]


def _run(tmp_path, script, seeded=True, args=(), **env):
    """Run bin/<script> from a scratch dir whose $BIN_DIR commands are stubs."""
    shutil.copy(os.path.join(BIN, script), tmp_path)
    with open(os.path.join(BIN, script)) as fp:
        body = fp.read()
    (tmp_path / "web").mkdir(exist_ok=True)
    (tmp_path / "dir.conf").write_text(
        f"export PF2_DATA_DIR={tmp_path}\nexport PF2_WEB_DIR={tmp_path}/web\n"
    )
    for name in set(re.findall(r'"\$BIN_DIR/([\w.]+)"', body)) - {"dir.conf"}:
        if name.startswith("errors."):
            continue
        stub = tmp_path / name
        stub.write_text(STUB.format(name=re.sub(r"\W", "_", name)))
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    seed = re.search(r'test -f "\$BIN_DIR/(errors\.[^"]+)"', body)
    assert seed or "errors.pf2" not in body, f"{script}: no seed file found, would run in full"
    if seed:
        run = " ".join([script[len("pf2_run_") : -len(".sh")], *args])
        # $ERROR_SUFFIX is the folder the run writes
        name = seed[1].replace("${ERROR_SUFFIX}", STAMPS[run])
        assert "$" not in name, f"{script}: unresolved seed file {name}"
        (tmp_path / name).unlink(missing_ok=True)
        if seeded:
            (tmp_path / name).write_text(seeded if isinstance(seeded, str) else "done\n")
    calls = tmp_path / "calls"
    calls.unlink(missing_ok=True)
    proc = subprocess.run(
        ["bash", str(tmp_path / script), *args],
        # HOME too: pf2_run_deps.sh deletes ~/.pfsrd2/pfsrd2.db
        env={**os.environ, "HOME": str(tmp_path), "CALLS": str(calls), **env},
        capture_output=True,
    )
    (tmp_path / "stderr").write_bytes(proc.stderr)
    lines = calls.read_text().splitlines() if calls.exists() else []
    return proc.returncode, [line.split(" ", 1)[0] for line in lines], lines


def test_every_loader_has_a_run_script():
    loaders = {f for f in os.listdir(BIN) if f.startswith("pf2_") and f.endswith("_load")}
    assert loaders == set(LOADERS.values())


@pytest.mark.parametrize("run,loader", LOADERS.items())
@pytest.mark.parametrize("seeded", [True, False], ids=["seeded", "full"])
def test_a_run_ends_by_reloading_its_table(tmp_path, run, loader, seeded):
    name, *args = run.split()
    code, _, lines = _run(tmp_path, f"pf2_run_{name}.sh", seeded, args)
    assert code == 0
    assert lines[-1] == f"{loader} -o {tmp_path}"


@pytest.mark.parametrize("run", LOADERS)
@pytest.mark.parametrize("seeded", [True, False], ids=["seeded", "full"])
def test_any_failed_step_after_parsing_fails_the_run(tmp_path, run, seeded):
    name, *args = run.split()
    script = f"pf2_run_{name}.sh"
    _, steps, _ = _run(tmp_path, script, seeded, args)
    for step in sorted(set(steps) - set(CHECKS.values())):
        code, calls, _ = _run(
            tmp_path, script, seeded, args, **{"FAIL_" + re.sub(r"\W", "_", step): "1"}
        )
        assert code != 0, step
        assert calls[-1] == step, step  # nothing after a failed step runs


@pytest.mark.parametrize("run", CHECKS)
@pytest.mark.parametrize("seeded", [True, False], ids=["seeded", "full"])
def test_a_clean_run_exits_0(tmp_path, run, seeded):
    assert _run_type(tmp_path, run, seeded)[0] == 0


@pytest.mark.parametrize("run", CHECKS)
def test_an_exported_checked_does_not_fail_a_seeded_run(tmp_path, run):
    assert _run_type(tmp_path, run, checked="1")[0] == 0


@pytest.mark.parametrize("run,check", CHECKS.items())
def test_a_failed_check_fails_the_run_after_its_last_step(tmp_path, run, check):
    _, steps, _ = _run_type(tmp_path, run, seeded=False)
    assert check in steps
    # the game-id check also snapshots ids first (--save); fail only the check
    fail = {"FAIL_ARG": "--before"} if check == "pf2_check_game_ids" else {"FAIL_" + check: "1"}
    code, calls, _ = _run_type(tmp_path, run, seeded=False, **fail)
    assert code != 0
    assert calls == steps  # the schema copy and the loader still ran
    assert _run_type(tmp_path, run, seeded=False, FAIL_copy_schema_sh="1")[0] != 0


@pytest.mark.parametrize("run", ["creatures", "npcs", "hazards"])
def test_a_run_counts_the_corpus_records_its_parser_kept(tmp_path, run):
    # pfsrd2-l6kg.1: a kept record is never silent; a stale list from an earlier run is dropped
    kept = tmp_path / f"corpus_kept.{run}"
    kept.write_text("stale\tlist\n")
    code, _, _ = _run(tmp_path, f"pf2_run_{run}.sh", "page1\npage2\ndone\n", KEEP="x.html")
    assert code == 0
    assert len(kept.read_text().splitlines()) == 2
    assert f"2 corpus records kept, not overwritten (pfsrd2-l6kg.1): {kept}" in (
        (tmp_path / "stderr").read_text()
    )


@pytest.mark.parametrize("run", ["creatures", "npcs", *ID_RUNS])
def test_a_failed_id_snapshot_stops_the_run(tmp_path, run):
    # else --before would compare against an earlier run's snapshot
    _, steps, _ = _run_type(tmp_path, run, seeded=False)
    code, calls, _ = _run_type(tmp_path, run, seeded=False, FAIL_ARG="--save")
    assert code != 0
    assert calls == steps[: steps.index("pf2_check_game_ids") + 1]


STAMPS = {
    "actions": "actions",
    "afflictions curse": "curses",
    "afflictions disease": "diseases",
    "ancestries": "ancestries",
    "animal_companions": "animal_companions",
    "armor_groups": "armor_groups",
    "backgrounds": "backgrounds",
    "classes": "classes",
    "companion_advancements": "companion_advancements",
    "conditions": "conditions",
    "creatures": "monsters",
    "deities": "deities",
    "deity_categories": "deity_categories",
    "domains": "domains",
    "equipment armor": "armor",
    "equipment equipment": "equipment",
    "equipment shield": "shields",
    "equipment siege_weapon": "siege_weapons",
    "equipment vehicle": "vehicles",
    "equipment weapon": "weapons",
    "feats": "feats",
    "hazards": "hazards weatherhazards",
    "heritages": "heritages",
    "languages": "languages",
    "monster_abilities": "monster_abilities",
    "monster_families": "monster_families",
    "monster_templates": "monster_templates",
    "npcs": "npcs",
    "planes": "planes",
    "rituals": "rituals",
    "skills": "skills",
    "sources": "sources",
    "spells": "spells",
    "subclasses": "subclasses",
    "archetypes": "archetypes",
    "traits": "traits",
    "weapon_groups": "weapon_groups",
}


def test_every_run_script_is_listed_as_stamping():
    runs = {f[len("pf2_run_") : -len(".sh")] for f in os.listdir(BIN) if f.startswith("pf2_run_")}
    # deps only calls the others; the license has no game-id
    assert {run.split()[0] for run in STAMPS} == runs - {"deps", "licenses"}


def _run_type(tmp_path, run, seeded=True, **env):
    """_run for a key of STAMPS or CHECKS, with the source pages that the afflictions script looks for."""
    name, *args = run.split()
    for folder in ("Curses", "Diseases"):
        (tmp_path / "web" / folder).mkdir(parents=True, exist_ok=True)
        (tmp_path / "web" / folder / f"{folder}.aspx.ID_1").touch()
    return _run(tmp_path, f"pf2_run_{name}.sh", seeded, args, **env)


@pytest.mark.parametrize("run", STAMPS)
def test_a_seeded_run_parses_only_its_seed(tmp_path, run):
    # else a "seeded" test id is really a full run
    code, _, lines = _run_type(tmp_path, run, "page1\ndone\npage2\n")
    assert code == 0
    assert [line.split()[-1] for line in lines if "_parse " in line] == ["page1"]
    assert not any(line.startswith("pf2_check_game_ids ") for line in lines)


@pytest.mark.parametrize("run", ID_RUNS)
def test_the_id_check_reads_the_types_own_folder_and_snapshot(tmp_path, run):
    # two types sharing one snapshot would overwrite each other's ids
    folder = STAMPS[run]
    data, snapshot = tmp_path / folder, tmp_path / f"game_ids.before.{folder}"
    aliases = tmp_path / "game_id_aliases.json"
    pages = folder.title().replace("_", "")
    page = tmp_path / "web" / pages / f"{pages}.aspx.ID_1.html"
    page.parent.mkdir(parents=True)
    page.touch()
    msort = tmp_path / "msort"  # CI has none
    msort.write_text("#!/bin/bash\ncat\n")
    msort.chmod(0o755)
    path = f"{tmp_path}:{os.environ['PATH']}"
    _, _, lines = _run_type(tmp_path, run, seeded=False, PATH=path)
    steps = [line for line in lines if "_parse " in line or line.startswith("pf2_check_game_ids ")]
    parsed = steps.pop(1)
    assert "_parse " in parsed and parsed.endswith(f" {page}")
    assert steps == [
        f"pf2_check_game_ids --save {snapshot} {data}",
        f"pf2_check_game_ids --before {snapshot} --aliases {aliases} {data}",
    ]


@pytest.mark.parametrize("run,types", STAMPS.items())
def test_a_run_stamps_the_types_it_wrote(tmp_path, run, types):
    # a parse drops the entry ids of the records it rewrites (PFSRD2-Parser-vm96)
    code, steps, lines = _run_type(tmp_path, run)
    assert code == 0
    assert f"pf2_entry_ids --stamp {tmp_path} {types}" in lines
    assert not any(step.endswith("_parse") for step in steps[steps.index("pf2_entry_ids") :])
    assert _run_type(tmp_path, run, FAIL_pf2_entry_ids="1")[0] != 0


def test_the_companion_runs_share_the_pages_of_one_folder(tmp_path):
    folder = tmp_path / "web" / "AnimalCompanions"
    folder.mkdir(parents=True)
    pages = ("7", "38", "38.Undead_true", "1.Unique_true", "7.Advanced_true", "7.Specialized_true")
    for page in ("", *pages):
        (folder / f"AnimalCompanions.aspx.ID_{page}").touch()

    def parsed(script):
        lines = _run(tmp_path, script, seeded=False)[2]
        return {line.rsplit("ID_", 1)[1] for line in lines if "_parse " in line}

    assert parsed("pf2_run_animal_companions.sh") == {"7", "38.Undead_true", "1.Unique_true"}
    options = {"7.Advanced_true", "7.Specialized_true"}
    assert parsed("pf2_run_companion_advancements.sh") == options


@pytest.mark.parametrize("run", STAMPS)
def test_a_failed_schema_copy_fails_the_run(tmp_path, run):
    code, steps, _ = _run_type(tmp_path, run, FAIL_copy_schema_sh="1")
    assert code != 0 and "copy_schema.sh" in steps


def test_deps_runs_every_store_loaded_type(tmp_path):
    code, calls, lines = _run(tmp_path, "pf2_run_deps.sh")
    assert code == 0
    own_table = {run for run, loader in LOADERS.items() if loader != "pf2_edition_entry_load"}
    assert {f"pf2_run_{run}.sh" for run in own_table} <= set(calls)
    # the two tables link_edition_pass reads are filled before any page is parsed
    loads = [f"pf2_edition_entry_load -o {tmp_path}", f"pf2_spell_load -o {tmp_path}"]
    assert lines[:2] == loads
    assert lines[-1] == loads[0]


@pytest.mark.parametrize("loader", ["pf2_edition_entry_load", "pf2_spell_load"])
def test_deps_stops_when_the_published_records_do_not_load(tmp_path, loader):
    code, calls, _ = _run(tmp_path, "pf2_run_deps.sh", **{f"FAIL_{loader}": "1"})
    assert code != 0
    assert calls[-1] == loader and not any(call.endswith(".sh") for call in calls)


@pytest.mark.parametrize("kind", ["armor", "shield", "siege_weapon", "vehicle"])
def test_only_weapon_and_equipment_runs_reload_the_edition_entries(tmp_path, kind):
    code, steps, _ = _run(tmp_path, "pf2_run_equipment.sh", args=[kind])
    assert code == 0 and "pf2_edition_entry_load" not in steps


def test_deps_stops_at_a_failed_run_script(tmp_path):
    code, calls, _ = _run(tmp_path, "pf2_run_deps.sh", FAIL_pf2_run_traits_sh="1")
    assert code != 0
    assert calls[-1] == "pf2_run_traits.sh"


@pytest.mark.parametrize("dest_exists", [True, False])
def test_copy_schema_fails_when_the_copy_fails(tmp_path, dest_exists):
    (tmp_path / "bin").mkdir()
    shutil.copy(os.path.join(BIN, "copy_schema.sh"), tmp_path / "bin")
    data = tmp_path / "data"
    if dest_exists:
        data.mkdir()
    (tmp_path / "bin" / "dir.conf").write_text(f"export PF2_DATA_DIR={data}\n")
    schema = tmp_path / "pfsrd2" / "schema" / "x.schema.json"
    schema.parent.mkdir(parents=True)
    schema.write_text('{"properties": {"schema_version": {"enum": ["1.0"]}}}')
    proc = subprocess.run(
        ["bash", str(tmp_path / "bin" / "copy_schema.sh"), "x"], capture_output=True
    )
    assert (proc.returncode == 0) == dest_exists
    assert (data / "x.schema.1.0.json").exists() == dest_exists


@pytest.mark.parametrize("run", ["traits", "actions", "monster_abilities", "feats"])
@pytest.mark.parametrize("seeded", [True, False], ids=["seeded", "full"])
def test_a_run_of_a_type_links_name_reloads_the_edition_entries(tmp_path, run, seeded):
    """Links to these types follow the edition (PFSRD2-Parser-9glj), so their run reloads
    edition_entries."""
    code, steps, _ = _run(tmp_path, f"pf2_run_{run}.sh", seeded)
    assert code == 0 and "pf2_edition_entry_load" in steps
