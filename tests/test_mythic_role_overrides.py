"""The mythic role templates' hand-encoded changes (PFSRD2-Parser-1k7d, -ae8l)."""

import pytest

from pfsrd2.enrichment.overrides import load_overrides

ROLES = ["Mythic Ambusher", "Mythic Brute", "Mythic Caster", "Mythic Striker"]


def _effects(role):
    (entry,) = [
        o
        for o in load_overrides("change_overrides.json")
        if o["source_name"] == role and o["change_text"].startswith("Add the listed mythic")
    ]
    return entry["enriched"]["effects"]


@pytest.mark.parametrize("role", ROLES)
def test_each_role_adds_the_mythic_trait(role):
    # Not printed in the template; inferred from the published mythic
    # creatures, every one of which carries it (Devon, ae8l).
    assert {
        "name": "Mythic",
        "operation": "add_item",
        "target": "$.creature_type.creature_types",
    } in _effects(role)


@pytest.mark.parametrize("role", ROLES)
def test_each_role_keeps_its_mythic_weakness(role):
    names = [n for e in _effects(role) for n in e.get("names", [])]
    assert any(n.startswith("Mythic Weakness (") for n in names), names


def test_brute_adds_mythic_resistance_as_an_ability():
    # Devon (dvjq): keep the template text; it is not turned into a number.
    (effect,) = [e for e in _effects("Mythic Brute") if e.get("names") == ["Mythic Resistance"]]
    assert effect["operation"] == "add_items"
    assert effect["source"] == "$.changes[*].abilities[?(@.name=='Mythic Resistance')]"
    assert effect["target"] == "$.defense.automatic_abilities"


def test_caster_sets_its_tradition_skill_to_extreme():
    # Devon GO (5eva): the engine maps the tradition to its skill.
    assert {
        "operation": "set_tradition_skill",
        "target": "$.statistics.skills",
        "value_from": "$.creature_type.level | extreme_for_level",
    } in _effects("Mythic Caster")


@pytest.mark.parametrize("schema", ["monster_template.schema.json", "monster_family.schema.json"])
def test_the_schemas_accept_set_tradition_skill(schema):
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "pfsrd2" / "schema" / schema
    ops = json.loads(path.read_text())["definitions"]["effect"]["properties"]["operation"]["enum"]
    assert {"set_tradition_skill", "raise_to"} <= set(ops)


def test_caster_raises_spell_dc_and_attack_to_extreme_from_11th_level():
    raises = [e for e in _effects("Mythic Caster") if e["operation"] == "raise_to"]
    assert sorted(
        (e["target"].rsplit(".", 1)[-1], e["value_from"].split()[-1], e["conditional"])
        for e in raises
    ) == [
        ("dc", "extreme_spell_dc_for_level", "$.creature_type.level >= 11"),
        ("dc", "high_spell_dc_for_level", "default"),
        ("spell_attack", "extreme_spell_attack_for_level", "$.creature_type.level >= 11"),
        ("spell_attack", "high_spell_attack_for_level", "default"),
    ]
