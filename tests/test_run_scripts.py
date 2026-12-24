"""A run script for a store-loaded type reloads its pfsrd2.db table, so a seeded
regen can't leave dependents embedding a stale copy (PFSRD2-Parser-vgzm)."""

import os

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


def test_every_loader_has_a_run_script():
    loaders = {f for f in os.listdir(BIN) if f.startswith("pf2_") and f.endswith("_load")}
    assert loaders == set(LOADERS.values())


@pytest.mark.parametrize("run,loader", LOADERS.items())
def test_a_run_script_ends_by_reloading_its_table(run, loader):
    with open(os.path.join(BIN, f"pf2_run_{run}.sh")) as fp:
        lines = [line for line in fp.read().splitlines() if line.strip()]
    assert lines[-1] == f'"$BIN_DIR/{loader}" -o "$PF2_DATA_DIR"'
