"""A page's license is its book's, from overrides/source_licenses.json (PFSRD2-Parser-e7b1, vzq2)."""

import json
import os

import pytest

import pfsrd2.license as lic
from pfsrd2.source import license_pass_source


@pytest.fixture
def table(tmp_path, monkeypatch):
    def use(entries):
        path = tmp_path / "source_licenses.json"
        path.write_text(json.dumps(entries))
        monkeypatch.setattr(lic, "SOURCE_LICENSES", str(path))
        lic.source_licenses.cache_clear()

    yield use
    lic.source_licenses.cache_clear()


def _entry(license):
    return {"license": license, "evidence": {"kind": "print", "ref": "PZO0000"}}


@pytest.fixture
def built(monkeypatch):
    kinds = []
    for kind in ("ogl", "orc"):
        monkeypatch.setattr(
            lic,
            f"get_{kind}_license",
            lambda sources, fallback=None, kind=kind: kinds.append(kind) or {"sections": []},
        )
    return kinds


@pytest.mark.parametrize(
    "book, license, edition, kind",
    [
        ("Guns & Gears", "OGL", "remastered", "ogl"),
        ("Pathfinder #200: Seven Dooms for Sandpoint", "OGL", "remastered", "ogl"),
        ("Player Core", "ORC", "legacy", "orc"),
    ],
)
def test_the_book_decides_over_the_edition(table, built, book, license, edition, kind):
    table({book: _entry(license)})
    lic.license_pass({"edition": edition, "sources": [{"name": book}]})
    assert built == [kind]


@pytest.mark.parametrize("edition", ["remastered", "legacy"])
def test_a_book_the_table_lacks_is_an_error_not_an_edition_guess(table, built, edition):
    table({"Guns & Gears": _entry("OGL")})
    with pytest.raises(AssertionError, match="Feybound"):
        lic.license_pass({"edition": edition, "sources": [{"name": "Feybound"}]})
    assert built == []


def test_an_orc_override_skips_the_table(table, built):
    table({})
    lic.license_pass({"sources": [{"name": "Corpus Only"}]}, orc=False)
    assert built == ["ogl"]


def test_the_first_book_decides(table):
    table({"Treasure Vault (Remastered)": _entry("ORC"), "Secrets of Magic": _entry("OGL")})
    books = ["Treasure Vault (Remastered)", "Secrets of Magic"]
    assert lic.book_is_orc([{"name": b} for b in books]) is True
    assert lic.book_is_orc([{"name": b} for b in reversed(books)]) is False


def test_an_unknown_first_book_fails_though_a_later_one_is_known(table):
    table({"Secrets of Magic": _entry("OGL")})
    with pytest.raises(AssertionError, match="Feybound"):
        lic.book_is_orc([{"name": "Feybound"}, {"name": "Secrets of Magic"}])


@pytest.mark.parametrize(
    "entry",
    [
        {"license": "CC-BY", "evidence": {"kind": "print"}},
        {"license": "OGL"},
        {"license": "OGL", "evidence": {"kind": "decision"}, "decided_by": "Devon"},
        {"license": "OGL", "evidence": {"kind": "decision"}, "date": "2026-12-29"},
        {"license": "OGL", "evidence": {"kind": "decison"}},
        {"license": "OGL", "evidence": {"ref": "PZO0000"}},
    ],
)
def test_a_table_entry_needs_a_known_license_and_evidence(table, entry):
    table({"Odd Book": entry})
    with pytest.raises(AssertionError, match="Odd Book"):
        lic.source_is_orc("Odd Book")


def test_a_source_listed_twice_fails(table, tmp_path):
    table({})
    entry = json.dumps(_entry("OGL"))
    (tmp_path / "source_licenses.json").write_text(f'{{"Odd Book": {entry}, "Odd Book": {entry}}}')
    with pytest.raises(AssertionError, match="Odd Book"):
        lic.source_is_orc("Odd Book")


@pytest.mark.parametrize("license, name", [("OGL", "OPEN GAME LICENSE"), ("ORC", "ORC")])
def test_a_source_record_takes_the_table_license_whatever_its_edition(
    table, tmp_path, monkeypatch, license, name
):
    store = {"name": "OPEN GAME LICENSE Version 1.0a", "text": "ogl", "sections": []}
    store["sections"].append({"name": "Rage of Elements", "type": "section", "text": "x"})
    path = tmp_path / "open_game_license_version_10a.json"
    path.write_text(json.dumps(store))
    monkeypatch.setattr(lic, "get_db_path", lambda _name: str(path))
    table({"Rage of Elements": _entry(license)})
    struct = {"name": "Rage of Elements", "edition": "remastered"}
    license_pass_source(struct)
    assert struct["license"]["name"].startswith(name)


def test_a_source_record_the_table_lacks_fails_naming_it(table):
    table({})
    with pytest.raises(AssertionError, match="Brand New Book"):
        license_pass_source({"name": "Brand New Book", "edition": "remastered"})


def test_the_ten_books_and_the_two_2023_players_guides_are_ogl():
    # vzq2: each prints the OGL, though AoN marks their pages remastered
    lic.source_licenses.cache_clear()
    table = lic.source_licenses()
    books = [n for n in table if n.startswith(tuple(f"Pathfinder #{i}:" for i in range(193, 201)))]
    assert len(books) == 8
    books += [
        "Rusthenge",
        "Rage of Elements",
        "Season of Ghosts Player's Guide",
        "Pathfinder Seven Dooms for Sandpoint Player’s Guide",
    ]
    assert {table[b]["license"] for b in books} == {"OGL"}


def test_a_remastered_treasure_vault_page_stays_orc():
    # its pages cite "Treasure Vault (Remastered)" since kel2, so a reparse of
    # the kel2 leftovers' pages keeps them ORC
    lic.source_licenses.cache_clear()
    assert lic.source_is_orc("Treasure Vault (Remastered)")
    assert not lic.source_is_orc("Treasure Vault")


def test_dark_archive_remastered_and_high_seas_are_orc_with_a_credit():
    # t4hn: each prints the ORC Notice; the 2022 Dark Archive prints the OGL
    lic.source_licenses.cache_clear()
    credited = {credit["name"] for credit in lic.load_orc_credits()}
    for name in ("Dark Archive (Remastered)", "High Seas"):
        assert lic.source_is_orc(name) and name in credited
    assert not lic.source_is_orc("Dark Archive")


def test_every_registered_source_has_a_license():
    # unknown fails at parse time; this catches it when a source is registered
    with open(os.path.join(os.path.dirname(lic.__file__), "data", "source_names.json")) as f:
        names = json.load(f)
    lic.source_licenses.cache_clear()
    assert sorted(set(names) - set(lic.source_licenses())) == []


def test_wake_the_dead_3_to_5_are_ogl_by_decision():
    # Devon, 2026-12-29 (vzq2): AoN gives them OGL section 15 entries
    lic.source_licenses.cache_clear()
    for n in (3, 4, 5):
        entry = lic.source_licenses()[f"Wake the Dead #{n}"]
        assert (entry["license"], entry["decided_by"]) == ("OGL", "Devon")
