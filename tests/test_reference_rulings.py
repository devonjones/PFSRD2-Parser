"""The seven wave-0 reference blocks that failed their whole book (pfsrd2-1cj),
on invented text: each PM ruling (2026-12-18), and one bad block failing only
itself. Names are the books' own; stats and ids are invented."""

import collections

import pytest

from pfsrd2.corpus_creatures import classify_book
from pfsrd2.templated_references import Index, book_blocks

_CTX = {"book": "PZO99999", "source": "Battlecry!", "edition": "legacy", "printing": "First"}
_SOURCES = [{"name": "Bestiary", "aonid": 1}, {"name": "Battlecry!", "aonid": 3}]


def _creature(name, gid, page, book="Bestiary", family=None):
    creature_type = {"level": 1} | ({"family": {"name": family}} if family else {})
    return {
        "name": name,
        "game-id": gid,
        "edition": "legacy",
        "sources": [{"name": book, "page": page}],
        "stat_block": {"creature_type": creature_type, "senses": {"perception": {"value": 9}}},
    }


def _index(*creatures):
    return Index(creatures, [], _SOURCES)


def _ref(header, cite):
    return f"<!-- page pdf=41 printed=40 -->\n```statblock\n{header}\n{cite}\n**Initiative** Perception +9\n```\n"


def _one(header, cite, index):
    (ref,) = book_blocks("PZO99999", _ref(header, cite), _CTX, index)
    return ref


# Ralthiss (PZOPFS0103) and Kharostan (PZO90155): "Page N" and no descriptor
_META = {"source": "Battlecry!", "edition": "legacy", "printing": "First"}


def _classify(md, book_recs, index=None):
    failures = []
    out = classify_book(
        "PZO99999", md, _META, index or _index(), collections.Counter(), book_recs, {}, failures
    )
    return out, failures


def test_an_in_book_page_cite_is_the_book_block_of_that_name_on_that_page():
    twins = [
        _creature("Ralthiss", "2" * 32, 29, book="Battlecry!"),
        _creature("Ralthiss", "4" * 32, 33, book="Battlecry!"),
    ]
    md = _ref("RALTHISS CREATURE 2", "Page 29; art on page 38\n**Items** a whip") + _ref(
        "RALTHISS CREATURE 4", "Page 33; art on page 38\n**Items** a whip"
    )
    out, failures = _classify(md, twins)
    assert failures == []
    assert [row["base"] for _, _, row in out] == ["2" * 32, "4" * 32]


def test_an_in_book_page_with_no_block_of_that_name_fails():
    out, [(name, error)] = _classify(
        _ref("RALTHISS CREATURE 2", "Page 29"),
        [_creature("Ralthiss", "2" * 32, 30, book="Battlecry!")],
    )
    assert out == [] and name == "Ralthiss"
    assert "in-book base on page [29] has no block named 'Ralthiss'" in error


# Ralldar (PZO90145): the cite names the family page, the variant follows it
_RALLDAR = ("RALLDAR CREATURE 7", "Male greater barghest (*Pathfinder Bestiary* 36)")


def test_a_longer_name_within_three_pages_of_the_cite_wins():
    index = _index(_creature("Barghest", "b" * 32, 36), _creature("Greater Barghest", "g" * 32, 37))
    ref = _one(*_RALLDAR, index)
    assert ref["base"]["game-id"] == "g" * 32 and ref["adjustments"] == []


def test_a_variant_past_the_window_is_not_found():
    index = _index(_creature("Barghest", "b" * 32, 36), _creature("Greater Barghest", "g" * 32, 40))
    with pytest.raises(AssertionError, match=r"\['greater'\]"):
        _one(*_RALLDAR, index)


def test_two_bases_equally_near_fail():
    index = _index(
        _creature("Greater Barghest", "g" * 32, 37), _creature("Greater Barghest", "h" * 32, 38)
    )
    with pytest.raises(AssertionError, match="equally near"):
        _one(*_RALLDAR, index)


def test_one_record_listed_twice_is_no_tie():
    # a reprint is one object in two files (Kishi: Bestiary 3 and Pathfinder #146)
    greater = _creature("Greater Barghest", "g" * 32, 37)
    ref = _one(*_RALLDAR, _index(greater, dict(greater)))
    assert ref["base"]["game-id"] == "g" * 32


_LURKER = _index(_creature("Mire Lurker", "a" * 32, 999))


# Kyrion (PZO90150), Grunka and Pelmo (PZO90157): description words
@pytest.mark.parametrize(
    "descriptor",
    ["Chaotic neutral mire lurker", "true neutral mire lurker", "Female and male mire lurkers"],
)
def test_printed_description_is_not_an_adjustment(descriptor):
    ref = _one("KYRION CREATURE 10", f"{descriptor} (*Pathfinder Bestiary* 999)", _LURKER)
    assert ref["base"]["game-id"] == "a" * 32 and ref["adjustments"] == []


@pytest.mark.parametrize("descriptor", ["Spectral and male mire lurker", "Male and mire lurker"])
def test_and_beside_a_word_that_is_not_description_fails(descriptor):
    with pytest.raises(AssertionError, match="neither description nor adjustment"):
        _one("GRUNKA CREATURE 1", f"{descriptor} (*Pathfinder Bestiary* 999)", _LURKER)


# Jiareff (PZO90156): Gamemastery Guide 204 is "NPC Ancestry Adjustments"
def test_a_half_elf_is_a_printed_adjustment():
    ref = _one(
        "JIAREFF CREATURE 7", "NG male half-elf mire lurker (*Pathfinder Bestiary* 999)", _LURKER
    )
    assert ref["base"]["game-id"] == "a" * 32
    assert [(a["kind"], a["name"]) for a in ref["adjustments"]] == [("template", "half-elf")]


# Ekimilixus (PZO90159): the base's own family is description
def test_the_base_family_is_description():
    index = _index(_creature("Interlocutor", "i" * 32, 284, family="Velstrac"))
    ref = _one("EKIMILIXUS CREATURE 12", "Velstrac interlocutor (*Pathfinder Bestiary* 284)", index)
    assert ref["base"]["game-id"] == "i" * 32 and ref["adjustments"] == []
    index = _index(_creature("Interlocutor", "i" * 32, 284))
    with pytest.raises(AssertionError, match=r"\['velstrac'\]"):
        _one("EKIMILIXUS CREATURE 12", "Velstrac interlocutor (*Pathfinder Bestiary* 284)", index)


def test_a_bad_reference_block_fails_only_itself():
    md = _ref("RALTHISS CREATURE 2", "Page 29") + _ref(
        "MIRE LURKER CREATURE 1", "*Pathfinder Bestiary* 999"
    )
    out, [(name, error)] = _classify(md, [], _LURKER)
    assert [n for n, _, _ in out] == ["Mire Lurker"]
    assert name == "Ralthiss" and "in-book base on page [29] has no block named" in error
