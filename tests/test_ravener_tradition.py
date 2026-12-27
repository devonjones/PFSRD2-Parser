"""Ravener: "Several of these abilities gain the tradition trait"."""

import pytest

from pfsrd2.enrichment import change_extractor
from pfsrd2.monster_family import _GAINS_TRADITION, _tradition_trait_pass


def _family(text, granted=("Consume Soul", "Discorporate", "Soul Ward")):
    target = "$.defense.reactive_abilities"
    effects = [{"operation": "add_items", "target": target, "item": {"name": n}} for n in granted]
    # Other effects of the family, which grant no ability
    effects += [
        {"operation": "add_items", "target": "$.x", "source": "spells"},
        {"operation": "add_item", "target": "$.x", "item": {"formula": "2d6"}},
    ]
    return {
        "monster_family": {"name": "Ravener", "changes": [{"text": "x", "effects": effects}]},
        "sections": [{"name": "Ravener Abilities", "text": text}],
    }


def test_two_abilities_gain_the_dragons_tradition():
    struct = _family(f"A ravener gains the following abilities. {_GAINS_TRADITION} More text.")
    struct["monster_family"]["changes"].append({"text": "A change with no effects"})
    _tradition_trait_pass(struct)
    change = struct["monster_family"]["changes"][-1]
    assert (change["text"], change["change_category"]) == (_GAINS_TRADITION, "abilities")
    assert change["effects"] == [
        {
            "conditional": f"$.creature_type.traits[?(@.name=='{tradition}')] != null",
            "target": f"$.defense.reactive_abilities[?(@.name=='{ability}')].traits",
            "operation": "add_item",
            # The canonical trait object, not a name-only stub
            "item": change_extractor._trait_item(tradition),
        }
        for ability in ("Consume Soul", "Discorporate")
        for tradition in ("Arcane", "Divine", "Occult", "Primal")
    ]


@pytest.mark.parametrize(
    "text",
    [
        "A ravener gains the following abilities.",
        "It gains a claw. Its spells have the dragon's tradition trait.",
    ],
)
def test_a_family_without_the_sentence_is_unchanged(text):
    struct = _family(text)
    struct["monster_family"]["changes"].append({"text": "A change with no effects"})
    _tradition_trait_pass(struct)
    assert len(struct["monster_family"]["changes"]) == 2


@pytest.mark.parametrize(
    "text",
    [
        "Each ability gains the dragon's tradition trait.",
        "These gain the dragon's tradition traits.",
        "Gain the dragon's tradition trait.",
        'These gain the <a href="Traits.aspx">dragon</a> tradition trait.',
        f"{_GAINS_TRADITION} Its breath gains the tradition trait too.",
    ],
)
def test_a_new_wording_fails(text):
    with pytest.raises(AssertionError, match="new tradition trait wording"):
        _tradition_trait_pass(_family(text))


def test_the_sentence_counts_in_a_nested_section():
    struct = _family("")
    struct["sections"] = [{"name": "Ravener", "sections": struct["sections"]}]
    struct["sections"][0]["sections"][0]["text"] = _GAINS_TRADITION
    _tradition_trait_pass(struct)
    assert len(struct["monster_family"]["changes"]) == 2


def test_an_ability_the_family_no_longer_grants_fails():
    with pytest.raises(KeyError, match="Discorporate"):
        _tradition_trait_pass(_family(_GAINS_TRADITION, granted=("Consume Soul",)))
