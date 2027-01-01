import pytest

from pfsrd2.enrichment import change_extractor, llm_cache
from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR
from universal.universal import walk


@pytest.fixture(autouse=True)
def isolated_stores(tmp_path, monkeypatch):
    """Point the enrichment DB and the LLM cache at tmp_path for every test.

    Without this, a test that opens either store with no explicit path writes
    the developer's real ~/.pfsrd2 copy (PFSRD2-Parser-di7z). A test that drops
    these variables still cannot reach it: the path resolvers refuse ~/.pfsrd2
    while pytest is running a test.
    """
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    monkeypatch.setenv(llm_cache.DB_PATH_ENV_VAR, str(tmp_path / "llm_cache.db"))


@pytest.fixture(autouse=True)
def stub_trait_items(monkeypatch):
    """Keep unit tests off the real traits DB (empty in CI).

    trait_item resolves full canonical trait objects from ~/.pfsrd2's
    traits table; unit tests get a deterministic stub instead. The real
    lookup is covered by TestTraitItem, which monkeypatches the fetch
    layer directly.
    """

    def fake_trait_item(name):
        return {
            "name": name.title(),
            "game-id": f"test-{name.lower()}",
            "game-obj": "Traits",
            "classes": [],
            "type": "trait",
        }

    monkeypatch.setattr(change_extractor, "trait_item", fake_trait_item)


@pytest.fixture(autouse=True)
def no_edition_links(monkeypatch):
    """Let link_edition_pass find no links, so a page parsed in this process never makes it read
    the developer's own store. A bin script run as a subprocess is not covered.

    It looks every link up in ~/.pfsrd2, which has other records on every machine and none in
    CI. test_link_edition.py tests the pass, on a store of its own.
    """
    monkeypatch.setattr("universal.link_edition._edition_links", lambda struct: [])


@pytest.fixture(autouse=True)
def no_alternate_links(monkeypatch):
    """Give every record a row without a counterpart, for the same reason as no_edition_links.
    test_alternate_link.py tests the pass, on a store of its own."""
    monkeypatch.setattr(
        "universal.link_edition._entry", lambda game_obj, aonid: {"alternate_aonid": None}
    )


@pytest.fixture(autouse=True)
def no_book_errata(monkeypatch):
    """Leave errata as the page has it, for the same reason as no_edition_links.
    test_errata_from_book.py tests the pass, on a store of its own."""
    monkeypatch.setattr("pfsrd2.sql.sources._book_levels", dict)
    monkeypatch.setattr("pfsrd2.sql.sources._set_errata", lambda struct, levels: None)


@pytest.fixture(autouse=True)
def seeded_creature_types(monkeypatch):
    """Deterministic trait routing regardless of the local/CI DB state.

    The creature_types table is empty in CI and environment-specific
    locally; unit tests pin a known set so effect shapes are stable.
    Tests that need different routing monkeypatch the cache themselves
    (their patch wins — fixtures apply first).
    """
    monkeypatch.setattr(
        change_extractor,
        "_CREATURE_TYPES_CACHE",
        frozenset(
            {
                "aquatic",
                "amphibious",
                "beast",
                "animal",
                "dragon",
                "elemental",
                "ghost",
                "human",
                "humanoid",
                "mindless",
                "plant",
                "skeleton",
                "spirit",
                "undead",
                "vampire",
                "water",
                "wood",
                "zombie",
            }
        ),
    )


@pytest.fixture
def stub_database(monkeypatch):
    """Replace a parser's lookups of licenses and traits. Returns the names it licenses."""

    def stub(module):
        licensed = []

        def license_pass(struct, sources):
            licensed.extend(source["name"] for source in sources)
            struct["license"] = {"type": "section", "name": "License", "sections": []}

        def replace(trait, _):
            link = {"type": "link", "name": "Core", "alt": "Core"}
            source = {"type": "source", "name": "Core", "page": 1, "link": link}
            name = trait["name"]
            trait.clear()
            trait.update({"type": "trait", "name": name, "game-id": "x", "game-obj": "Traits"})
            trait.update(sources=[source], edition="legacy")

        def trait_db_pass(struct):
            walk(struct, lambda o: isinstance(o, dict) and o.get("subtype") == "trait", replace)

        monkeypatch.setattr(module, "license_pass", license_pass)
        monkeypatch.setattr(module, "trait_db_pass", trait_db_pass)
        return licensed

    return stub
