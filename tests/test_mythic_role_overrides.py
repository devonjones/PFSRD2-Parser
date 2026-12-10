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
