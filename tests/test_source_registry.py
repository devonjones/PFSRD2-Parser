"""game_id_pass hashes only registered source names (pfsrd2-2gs)."""

import pytest

from pfsrd2.data import get_data
from universal.universal import canonical_source_name, game_id_pass


def test_the_registry_is_sorted_and_unique():
    names = get_data("source_names.json")
    assert names == sorted(set(names))
    assert "Bestiary" in names and "Monster Core" in names


def test_a_registered_name_passes_and_hashes():
    struct = {"name": "Goblin Warrior", "sources": [{"name": "Monster Core", "page": 186}]}
    game_id_pass(struct)
    assert len(struct["game-id"]) == 32


@pytest.mark.parametrize(
    "variant", ["monster core", "Mwangi Expanse", "Lost Omens Travel Guide", "Bestiary "]
)
def test_a_variant_fails_instead_of_minting_another_id(variant):
    with pytest.raises(AssertionError, match="Unregistered source name"):
        canonical_source_name(variant)
    with pytest.raises(AssertionError):
        game_id_pass({"name": "X", "sources": [{"name": variant, "page": 1}]})
