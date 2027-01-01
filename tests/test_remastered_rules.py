"""Remastered records take remastered words, and drop two older rules (PFSRD2-Parser-t4hn)."""

import sqlite3
from contextlib import closing
from functools import partial

import pytest

from pfsrd2 import creatures
from pfsrd2.sql import get_db_connection, traits
from pfsrd2.sql.traits import insert_trait

NAMES = ("Medium", "[Magical Tradition]")


def _row(name, edition):
    return {
        "type": "trait",
        "name": name,
        "game-id": f"{name} {edition}",
        "game-obj": "Traits",
        "edition": edition,
        "schema_version": traits.EXPECTED_TRAIT_SCHEMA_VERSION,
    }


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Both editions of each trait, not linked to each other, as in traits/custom."""
    path = str(tmp_path / "pfsrd2.db")
    monkeypatch.setattr("pfsrd2.sql.get_db_path", lambda name: path)
    with closing(get_db_connection(path)) as conn:
        curs = conn.cursor()
        for name in NAMES:
            for edition in ("legacy", "remastered"):
                insert_trait(curs, _row(name, edition))
        conn.commit()
    return path


@pytest.mark.parametrize("edition", ["legacy", "remastered"])
def test_a_trait_without_a_link_comes_from_the_records_edition(store, edition):
    struct = {"edition": edition, "traits": [{"subtype": "trait", "type": "x", "name": "Medium"}]}
    traits.trait_db_pass(struct)
    assert struct["traits"][0]["game-id"] == f"Medium {edition}"


def test_a_trait_with_one_edition_serves_both(store):
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("DELETE FROM traits WHERE edition = 'remastered'")
    struct = {
        "edition": "remastered",
        "traits": [{"subtype": "trait", "type": "x", "name": "Medium"}],
    }
    traits.trait_db_pass(struct)
    assert struct["traits"][0]["edition"] == "legacy"


@pytest.mark.parametrize("edition", ["legacy", "remastered"])
def test_our_magical_tradition_text_comes_from_the_creatures_edition(store, edition):
    rule = {"traits": [{"type": "trait_template", "name": "magical tradition"}]}
    fill = partial(creatures._handle_trait_template, edition)
    with closing(get_db_connection(store)) as conn:
        fill(conn.cursor(), {"name": "Spell Shield"}, rule)
    assert [t["game-id"] for t in rule["traits"]] == [f"[Magical Tradition] {edition}"]


@pytest.mark.parametrize(
    "creature, name, rule, kept",
    [
        ("remastered", "Sneak Attack", "legacy", False),
        ("legacy", "Sneak Attack", "legacy", True),
        ("remastered", "Sneak Attack", "remastered", True),
        ("remastered", "Form Up", "legacy", True),
    ],
)
def test_a_remastered_creature_drops_only_the_older_sneak_attack(creature, name, rule, kept):
    ability = {
        "type": "stat_block_section",
        "subtype": "ability",
        "name": name,
        "text": "1d6",
        "universal_monster_ability": {"name": name, "edition": rule},
    }
    creatures.drop_legacy_sneak_attack_pass({"edition": creature, "abilities": [ability]})
    assert ("universal_monster_ability" in ability) is kept
    assert ability["text"] == "1d6"


@pytest.mark.parametrize(
    "creature, name, text",
    [("remastered", "Golem", False), ("legacy", "Golem", True), ("remastered", "Wight", True)],
)
def test_a_remastered_golem_names_the_older_family_without_its_text(
    store, monkeypatch, creature, name, text
):
    monkeypatch.setattr(creatures, "get_db_path", lambda name: store)
    rules = {"text": "old", "links": [], "sections": [], "monster_family": {}}
    family = {"name": name, "edition": "legacy", "aonid": 57}
    monkeypatch.setattr(
        creatures, "_fetch_edition_matched_family", lambda *args: {**family, **rules}
    )
    link = {"type": "link", "name": name, "aonid": 57}
    own = {"name": name, "text": "new"}
    struct = {
        "edition": creature,
        "stat_block": {"creature_type": {"family": {"name": name, "link": link}}},
        "sections": [own, {"name": name, creatures.FAMILY_SECTION_MARK: 57}],
    }
    creatures.monster_family_db_pass(struct)
    result = struct["stat_block"]["creature_type"]["family"]
    assert result == {**family, **(rules if text else {}), "link": link}
    assert struct["sections"] == [own]
