"""Remastered records take remastered words, and drop two older rules (PFSRD2-Parser-t4hn)."""

import sqlite3
from contextlib import closing

import pytest

from pfsrd2 import creatures
from pfsrd2.sql import get_db_connection, traits
from pfsrd2.sql.monster_abilities import insert_monster_ability
from pfsrd2.sql.traits import insert_trait, insert_trait_link
from universal import monster_ability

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
    """Both editions of each trait, not linked to each other."""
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


@pytest.mark.parametrize(
    "edition, name, other",
    [
        ("legacy", "Void", "Negative"),
        ("remastered", "Negative", "Void"),
        # Already in the record's edition: the link to the other one is not followed
        ("legacy", "Negative", "Negative"),
        ("remastered", "Void", "Void"),
    ],
)
def test_a_renamed_trait_ends_in_the_records_edition(store, edition, name, other):
    with closing(get_db_connection(store)) as conn:
        curs = conn.cursor()
        ids = [
            insert_trait(curs, {**_row(trait, row_edition), "alternate_link": {}})
            for trait, row_edition in (("Negative", "legacy"), ("Void", "remastered"))
        ]
        insert_trait_link(curs, *ids)
        conn.commit()
    struct = {"edition": edition, "traits": [{"subtype": "trait", "type": "x", "name": name}]}
    traits.trait_db_pass(struct)
    assert struct["traits"][0]["game-id"] == f"{other} {edition}"


def test_a_record_without_an_edition_fails(store):
    with pytest.raises(AssertionError, match="struct missing 'edition'"):
        traits.trait_db_pass({"traits": [{"subtype": "trait", "type": "x", "name": "Medium"}]})


@pytest.mark.parametrize("edition", ["legacy", "remastered"])
def test_our_magical_tradition_text_comes_from_the_creatures_edition(store, monkeypatch, edition):
    monkeypatch.setattr(monster_ability, "get_db_path", lambda name: store)
    rule = {
        "name": "Change Shape",
        "game-id": "change-shape",
        "edition": "legacy",
        "traits": [{"type": "trait_template", "name": "magical tradition"}],
    }
    with closing(get_db_connection(store)) as conn:
        insert_monster_ability(conn.cursor(), rule)
        conn.commit()
    ability = {"type": "x", "subtype": "ability", "name": "Change Shape"}
    monster_ability.monster_ability_db_pass(
        {"edition": edition, "stat_block": {"abilities": [ability]}},
        fxn_handle_trait_template=creatures._handle_trait_template,
    )
    found = ability["universal_monster_ability"]["traits"]
    assert [t["game-id"] for t in found] == [f"[Magical Tradition] {edition}"]


def test_an_abilitys_own_tradition_replaces_our_magical_tradition_text():
    arcane = {"type": "trait", "name": "Arcane"}
    rule = {"traits": [{"type": "trait_template", "name": "magical tradition"}]}
    creatures._handle_trait_template(None, {"traits": [arcane]}, rule, "remastered")
    assert rule["traits"] == [arcane]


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
    abilities = [
        {
            "type": "stat_block_section",
            "subtype": "ability",
            "name": name,
            "text": "1d6",
            "universal_monster_ability": {"name": name, "edition": rule},
        }
        for _ in range(2)
    ]
    offense, defense = ({"abilities": [ability]} for ability in abilities)
    creatures.drop_legacy_sneak_attack_pass(
        {"edition": creature, "stat_block": {"offense": offense, "defense": defense}}
    )
    for ability in abilities:
        assert ("universal_monster_ability" in ability) is kept
        assert ability["text"] == "1d6"


@pytest.mark.parametrize(
    "creature, name, edition, text",
    [
        ("remastered", "Golem", "legacy", False),
        ("legacy", "Golem", "legacy", True),
        ("remastered", "Golem", "remastered", True),
        ("remastered", "Wight", "legacy", True),
    ],
)
def test_a_remastered_golem_names_the_older_family_without_its_text(
    store, monkeypatch, creature, name, edition, text
):
    monkeypatch.setattr(creatures, "get_db_path", lambda name: store)
    rules = {"text": "old", "links": [], "sections": [], "monster_family": {}}
    family = {"name": name, "edition": edition, "aonid": 57}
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


@pytest.mark.parametrize(
    "pages, edition, page",
    [
        ({"legacy": 12, "remastered": 34}, "remastered", 34),
        ({"legacy": 12, "remastered": 34}, "legacy", 12),
        ({"legacy": 12, "remastered": None}, "remastered", 12),  # ours: the other edition's page
        ({"legacy": None, "remastered": 34}, "legacy", 34),
        ({"legacy": 12}, "remastered", 12),
        ({}, "remastered", None),
    ],
)
def test_a_trait_link_has_a_page_even_when_the_record_is_ours(store, pages, edition, page):
    with closing(get_db_connection(store)) as conn:
        curs = conn.cursor()
        for row_edition, aonid in pages.items():
            row = _row("Brutal", row_edition)
            insert_trait(curs, {**row, "aonid": aonid} if aonid else row)
        assert traits.fetch_trait_page(curs, "Brutal", edition) == page


def test_a_trait_link_without_a_page_in_any_edition_fails(store):
    with closing(get_db_connection(store)) as conn:
        curs = conn.cursor()
        insert_trait(curs, _row("Brutal", "remastered"))
        with pytest.raises(AssertionError, match="'Brutal': no edition"):
            traits.fetch_trait_page(curs, "Brutal", "remastered")
