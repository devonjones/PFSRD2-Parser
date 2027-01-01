"""trait_db_pass resolves a trait held as a change's add_item "item"."""

import contextlib
import json

import pytest

import pfsrd2.sql
from pfsrd2.sql import traits

MAGICAL = {
    "name": "Magical",
    "type": "trait",
    "game-obj": "Traits",
    "edition": "remastered",
    "schema_version": traits.EXPECTED_TRAIT_SCHEMA_VERSION,
}


@pytest.fixture
def trait_db(monkeypatch):
    rows = {"magical": {"trait": json.dumps(MAGICAL), "trait_id": 1}}

    @contextlib.contextmanager
    def fake_connection(_path):
        yield type("Conn", (), {"cursor": lambda self: None})()

    monkeypatch.setattr(pfsrd2.sql, "get_db_path", lambda name: name)
    monkeypatch.setattr(pfsrd2.sql, "get_db_connection", fake_connection)
    monkeypatch.setattr(
        traits,
        "fetch_trait_by_name_preferring_edition",
        lambda curs, name, edition: rows.get(name.lower()),
    )


def _add_item(name):
    item = {"type": "stat_block_section", "subtype": "trait", "name": name}
    return {"edition": "remastered", "change": {"operation": "add_item", "item": item}}


def test_an_add_item_trait_is_resolved_in_place(trait_db):
    struct = _add_item("magical")
    traits.trait_db_pass(struct)
    resolved = struct["change"]["item"]
    assert resolved["name"] == "Magical" and resolved["game-obj"] == "Traits"
    assert "subtype" not in resolved


def test_an_unknown_trait_in_an_add_item_still_fails(trait_db):
    with pytest.raises(AssertionError, match="Trait not found"):
        traits.trait_db_pass(_add_item("not-a-trait"))


def test_a_trait_under_two_keys_fails(trait_db):
    item = {"type": "stat_block_section", "subtype": "trait", "name": "magical"}
    struct = {"edition": "remastered", "change": {"item": item, "also": item}}
    with pytest.raises(AssertionError):
        traits.trait_db_pass(struct)
