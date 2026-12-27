"""Ravener: "Several of these abilities gain the tradition trait"."""

import pytest

from pfsrd2 import monster_family
from pfsrd2.enrichment import change_extractor
from pfsrd2.monster_family import _GAINS_TRADITION, _tradition_trait_pass


@pytest.fixture(autouse=True)
def _trait_items(monkeypatch):
    monkeypatch.setattr(change_extractor, "_trait_item", lambda name: {"name": name})


def _family(text, granted=("Consume Soul", "Discorporate", "Soul Ward")):
    target = "$.defense.reactive_abilities"
    effects = [{"operation": "add_items", "target": target, "item": {"name": n}} for n in granted]
    return {
        "monster_family": {"name": "Ravener", "changes": [{"text": "x", "effects": effects}]},
        "sections": [{"name": "Ravener Abilities", "text": text}],
    }


def test_two_abilities_gain_the_dragons_tradition():
    struct = _family(f"A ravener gains the following abilities. {_GAINS_TRADITION}")
    _tradition_trait_pass(struct)
    change = struct["monster_family"]["changes"][-1]
    assert change["text"] == _GAINS_TRADITION
    assert [(e["conditional"], e["target"], e["item"]["name"]) for e in change["effects"]] == [
        (
            f"$.creature_type.traits[?(@.name=='{tradition}')] != null",
            f"$.defense.reactive_abilities[?(@.name=='{ability}')].traits",
            tradition,
        )
        for ability in monster_family._TRADITION_ABILITIES
        for tradition in ("Arcane", "Divine", "Occult", "Primal")
    ]


def test_a_family_without_the_sentence_is_unchanged():
    struct = _family("A ravener gains the following abilities.")
    _tradition_trait_pass(struct)
    assert len(struct["monster_family"]["changes"]) == 1


def test_a_new_wording_fails():
    with pytest.raises(AssertionError, match="new tradition trait wording"):
        _tradition_trait_pass(_family("Each ability gains the dragon's tradition trait."))


def test_an_ability_the_family_no_longer_grants_fails():
    with pytest.raises(KeyError, match="Discorporate"):
        _tradition_trait_pass(_family(_GAINS_TRADITION, granted=("Consume Soul",)))
