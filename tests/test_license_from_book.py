"""A page's license is its book's, from the sources store (PFSRD2-Parser-e7b1)."""

from contextlib import closing

import pytest

import pfsrd2.license as lic
from pfsrd2.constants import ORC_LICENSE
from pfsrd2.sql import get_db_connection
from pfsrd2.sql.sources import book_is_orc, insert_source

_OGL = {"name": "OPEN GAME LICENSE Version 1.0a", "license": "OPEN GAME LICENSE Version 1.0a"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    db = str(tmp_path / "pfsrd2.db")
    monkeypatch.setattr("pfsrd2.sql.get_db_path", lambda _name: db)

    def add(name, license):
        with closing(get_db_connection(db)) as conn:
            insert_source(conn.cursor(), {"game-id": name, "name": name, "license": license})
            conn.commit()

    return add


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
        ("Guns & Gears", _OGL, "remastered", "ogl"),
        ("Pathfinder #200: Seven Dooms for Sandpoint", ORC_LICENSE, "legacy", "orc"),
    ],
)
def test_the_book_decides_over_the_edition(store, built, book, license, edition, kind):
    store(book, license)
    lic.license_pass({"edition": edition, "sources": [{"name": book}]})
    assert built == [kind]


@pytest.mark.parametrize("edition, kind", [("remastered", "orc"), ("legacy", "ogl")])
def test_a_book_the_store_lacks_falls_back_to_the_edition(store, built, edition, kind):
    store("Guns & Gears", _OGL)
    lic.license_pass({"edition": edition, "sources": [{"name": "Feybound"}]})
    assert built == [kind]


def test_the_first_book_the_store_holds_decides(store):
    store("Treasure Vault (Remastered)", ORC_LICENSE)
    store("Secrets of Magic", _OGL)
    books = ["Feybound", "Treasure Vault (Remastered)", "Secrets of Magic"]
    assert book_is_orc([{"name": b} for b in books]) is True
    assert book_is_orc([{"name": b} for b in reversed(books)]) is False


def test_an_unknown_license_kind_is_an_error(store):
    store("Odd Book", {"name": "Odd", "license": "Some Other License"})
    with pytest.raises(AssertionError, match="Some Other License"):
        book_is_orc([{"name": "Odd Book"}])


def test_an_empty_store_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr("pfsrd2.sql.get_db_path", lambda _name: str(tmp_path / "pfsrd2.db"))
    with pytest.raises(AssertionError, match="sources store is empty"):
        book_is_orc([{"name": "Guns & Gears"}])
