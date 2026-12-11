"""game_id_pass hashes only registered source names (pfsrd2-2gs)."""

import json
from pathlib import Path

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


_DATA = Path(__file__).resolve().parents[1].parent / "pfsrd2-data" / "sources"


@pytest.mark.skipif(not _DATA.is_dir(), reason="needs a pfsrd2-data checkout beside the parser")
def test_the_registry_matches_pfsrd2_data_sources():
    # A book parsed into pfsrd2-data but not registered (pf2_run_sources.sh
    # not finished) would fail every parse that cites it.
    on_disk = sorted({json.loads(p.read_text())["name"] for p in _DATA.rglob("*.json")})
    assert get_data("source_names.json") == on_disk
