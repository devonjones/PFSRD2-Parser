"""The wave-0 reference blocks that failed their whole book (pfsrd2-1cj), on
invented text: each PM ruling (2026-12-18), and one bad block failing only
itself. Names are the books' own; stats and ids are invented."""

import collections
import os
import runpy
import sys

import pytest

import pfsrd2.corpus_creatures as cc
import pfsrd2.templated_references as tr
from pfsrd2.corpus_creatures import classify_book
from pfsrd2.templated_references import (
    Index,
    book_blocks,
    is_reference_block,
    ledger_reference_bases,
    reference_lines,
)
from universal.utils import error_line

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


_META = {"source": "Battlecry!", "edition": "legacy", "printing": "First"}


def _book_meta(code, corpus_dir, data_dir, record=None):
    return {**_META, "record": record}


def _classify(md, book_recs, index=None):
    failures = []
    out = classify_book(
        "PZO99999", md, _META, index or _index(), collections.Counter(), book_recs, {}, failures
    )
    return out, failures


# Ralthiss (PZOPFS0103) and Kharostan (PZO90155): "Page N" and no descriptor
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


def test_an_in_book_page_cite_finds_the_books_block_on_aon_by_a_longer_name():
    # nmx1b: "KHAROSTAN / Page 88" is AoN's War Champion Kharostan, not a new block
    aon = _index(_creature("War Champion Kharostan", "k" * 32, 88, book="Battlecry!"))
    out, failures = _classify(_ref("KHAROSTAN CREATURE 1", "Page 88\n**Items** a whip"), [], aon)
    assert failures == []
    assert [row["base"] for _, _, row in out] == ["k" * 32]


@pytest.mark.parametrize("label", ["", " (Subtier 1–2)"])
def test_an_in_book_page_cite_by_the_whole_name_beats_a_longer_name(label):
    # nmx1b: a short name may cite a longer block, but not over its own exact name
    blocks = [
        _creature(f"Skulker{label}", "s" * 32, 9, book="Battlecry!"),
        _creature(f"Fen Skulker{label}", "f" * 32, 9, book="Battlecry!"),
    ]
    out, failures = _classify(_ref("SKULKER CREATURE 1", "Page 9\n**Items** a whip"), blocks)
    assert failures == []
    assert [row["base"] for _, _, row in out] == ["s" * 32]


def test_an_in_book_page_cite_finds_a_block_named_for_its_encounter():
    # nmx1b, 9j9k: blocks a book prints per encounter carry the encounter label
    blocks = [_creature("Prefect (Encounter A2, Subtier 3–4)", "p" * 32, 10, book="Battlecry!")]
    out, failures = _classify(_ref("PREFECT CREATURE 1", "Page 10\n**Items** a whip"), blocks)
    assert failures == []
    assert [row["base"] for _, _, row in out] == ["p" * 32]


def test_an_in_book_short_name_matching_a_new_and_an_aon_block_fails():
    # nmx1b: both indexes are one lookup, so neither hides a match in the other
    own = [_creature("Fen Skulker", "f" * 32, 9, book="Battlecry!")]
    aon = _index(_creature("Marsh Skulker", "m" * 32, 9, book="Battlecry!"))
    out, failures = _classify(_ref("SKULKER CREATURE 1", "Page 9\n**Items** a whip"), own, aon)
    assert [name for name, _ in failures] == ["Skulker"]
    assert "2 blocks named" in failures[0][1]


def test_an_in_book_page_cite_strips_only_subtier_and_encounter_labels():
    # nmx1b: "(Elite)" is part of the block's name, not a label to strip
    blocks = [_creature("Prefect (Elite)", "p" * 32, 10, book="Battlecry!")]
    out, failures = _classify(_ref("PREFECT CREATURE 1", "Page 10\n**Items** a whip"), blocks)
    assert [name for name, _ in failures] == ["Prefect"]


def test_an_in_book_page_cite_takes_the_books_new_block_before_aon():
    # nmx1b: the book's own new block wins over an AoN block on the same page
    own = [_creature("Kharostan", "o" * 32, 88, book="Battlecry!")]
    aon = _index(_creature("War Champion Kharostan", "k" * 32, 88, book="Battlecry!"))
    out, failures = _classify(_ref("KHAROSTAN CREATURE 1", "Page 88\n**Items** a whip"), own, aon)
    assert failures == []
    assert [row["base"] for _, _, row in out] == ["o" * 32]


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
    [
        "Chaotic neutral mire lurker",
        "true neutral mire lurker",
        "Neutral mire lurker",
        "Female and male mire lurkers",
        "Nonbinary mire lurker",  # PZO90146 Chioma, "Nonbinary choral angel"
    ],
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


def test_an_in_book_page_cite_may_print_the_name_plural():
    lurker = _creature("Mire Lurker", "m" * 32, 29, book="Battlecry!")
    out, failures = _classify(
        _ref("MIRE LURKERS (2) CREATURE 1", "Page 29\n**Items** a net"), [lurker]
    )
    assert failures == [] and [row["base"] for _, _, row in out] == ["m" * 32]


def test_two_blocks_of_that_name_on_the_page_fail():
    twins = [
        _creature("Mire Lurker", "1" * 32, 29, book="Battlecry!"),
        _creature("Mire Lurker", "2" * 32, 29, book="Battlecry!"),
    ]
    out, [(name, error)] = _classify(_ref("MIRE LURKER CREATURE 1", "Page 29"), twins)
    assert out == [] and "2 blocks named 'Mire Lurker'" in error


def test_a_family_of_several_words_is_description():
    index = _index(_creature("Interlocutor", "i" * 32, 284, family="Animated Object"))
    ref = _one(
        "EKIMILIXUS CREATURE 12", "Animated object interlocutor (*Pathfinder Bestiary* 284)", index
    )
    assert ref["base"]["game-id"] == "i" * 32 and ref["adjustments"] == []


def test_a_block_printed_twice_resolves_by_name_off_both_pages():
    # one block printed on pages 4 and 30 is one record listed twice; a cite of
    # neither page still finds it by name
    lurker = _creature("Mire Lurker", "m" * 32, 4, book="Battlecry!")
    again = {**lurker, "sources": [{"name": "Battlecry!", "page": 30}]}
    out, failures = _classify(
        _ref("MIRE LURKER CREATURE 1", "Page 31\n**Items** a net"), [lurker, again]
    )
    assert failures == [] and [row["base"] for _, _, row in out] == ["m" * 32]


def test_a_bad_hazard_reference_fails_only_itself(monkeypatch):
    def row(code, page, lines, source, index, counts):
        assert lines[0] != "BAD", "bad hazard"
        return {"name": lines[0]}

    monkeypatch.setattr(cc, "hazard_reference_row", row)
    failures = []
    rows = cc._hazard_reference_rows(
        "PZO99999", "", _META, _index(), None, [], {}, [(1, ["BAD"]), (2, ["GOOD"])], failures
    )
    assert rows == [{"name": "GOOD"}]
    [(name, error)] = failures
    assert name == "BAD" and "bad hazard" in error


def test_a_bad_reference_block_fails_only_itself():
    md = _ref("RALTHISS CREATURE 2", "Page 29") + _ref(
        "MIRE LURKER CREATURE 1", "*Pathfinder Bestiary* 999"
    )
    out, [(name, error)] = _classify(md, [], _LURKER)
    assert [n for n, _, _ in out] == ["Mire Lurker"]
    assert name == "Ralthiss" and "in-book base on page [29] has no block named" in error


def test_a_longer_printed_name_is_not_the_shorter_block_on_the_page():
    out, failures = _classify(
        _ref("GIANT MIRE LURKER CREATURE 1", "Page 29\n**Items** a net"),
        [_creature("Mire Lurker", "m" * 32, 29, book="Battlecry!")],
    )
    [(_, _, row)] = out
    assert failures == [] and row["base"] == "" and row["reason"] == "base unresolved: Page 29"


def test_a_printed_descriptor_names_the_base_not_the_header():
    blocks = [
        _creature("Mire Lurker", "m" * 32, 29, book="Battlecry!"),
        _creature("Bog Lurker", "b" * 32, 29, book="Battlecry!"),
    ]
    out, failures = _classify(
        _ref("MIRE LURKER CREATURE 1", "Bog lurker (page 29)\n**Items** a net"), blocks
    )
    assert failures == [] and [row["base"] for _, _, row in out] == ["b" * 32]


# pfsrd2-h4o: some books print the traits line, and a rule, between a
# reference's header and its cite (PZOPFS0103 Skeletal Champion)
_TRAITS = "[NE] [MEDIUM] [SKELETON] [UNDEAD]\n---\n"


def test_a_traits_line_before_the_cite_is_still_a_reference():
    champion = _creature("Skeletal Champion", "s" * 32, 298)
    md = _ref("SKELETAL CHAMPION CREATURE 1", _TRAITS + "*Pathfinder Bestiary* 298")
    out, failures = _classify(md, [], _index(champion))
    assert failures == [] and out == [("Skeletal Champion", "plain", None)]
    (ref,) = book_blocks("PZO99999", md, _CTX, _index(champion))
    assert ref["cited_label"] == "*Pathfinder Bestiary* 298"
    assert ref["base"]["game-id"] == "s" * 32 and ref["printed"]["initiative"] == 9


_CHAMPION = ["SKELETAL CHAMPION CREATURE 1", "[NE] [UNDEAD]", "---", "*Pathfinder Bestiary* 298"]


def test_the_traits_line_and_rule_before_a_cite_are_dropped():
    unruled = [*_CHAMPION[:2], _CHAMPION[3]]
    for lines in (_CHAMPION, unruled):
        assert reference_lines(lines) == [_CHAMPION[0], _CHAMPION[3]]
        assert is_reference_block(lines)


@pytest.mark.parametrize(
    "lines",
    [
        _CHAMPION[:3],  # no cite
        _CHAMPION[:2],
        [_CHAMPION[0], "NE UNDEAD", *_CHAMPION[2:]],  # no traits line
        [*_CHAMPION[:2], "Variant skeleton", _CHAMPION[3]],  # a line above the cite
        [*_CHAMPION[:3], "**Initiative** Perception +9"],  # a stat, not a cite
    ],
)
def test_lines_not_shaped_traits_rule_cite_are_kept(lines):
    assert reference_lines(lines) == lines


def test_a_cite_between_the_traits_and_the_ac_is_a_full_block_not_a_reference():
    assert not is_reference_block([*_CHAMPION, "**AC** 27"])


def test_a_hazard_with_a_description_is_not_a_reference():
    lines = ["PIT HAZARD 0", "[TRAP]", "---", "Page 12", "**Description** A pit."]
    assert not cc.is_hazard_reference(lines)


def _hazard(name, gid, book, page, dc):
    return {
        "name": name,
        "game-id": gid,
        "sources": [{"name": book, "page": page}],
        "hazard": {"level": 0, "stealth": {"dc": dc}},
    }


# PZOPFQ0001 Hidden Pit: "*Pathfinder Core Rulebook* 522 (see page 12)"; page
# 12 is the book's own printing, built from the CRB's
_PIT = ["HIDDEN PIT HAZARD 0", "[MECHANICAL] [TRAP]", "---"]
_PIT_CITE = "*Pathfinder Core Rulebook* 522 (see page 12)"
_CRB_PIT = _hazard("Hidden Pit", "c" * 32, "Core Rulebook", 522, 18)


def _pit_row(cite, *hazards):
    counts = collections.Counter()
    lines = [*_PIT, cite, "**Stealth** DC 20"]
    row = cc.hazard_reference_row(
        "PZO99999", 7, lines, "Battlecry!", Index(hazards, [], []), counts
    )
    return row, counts


def test_a_hazard_reference_prefers_the_book_page_it_cites():
    assert cc.is_hazard_reference([*_PIT, _PIT_CITE, "**Stealth** DC 20"])
    own = _hazard("Hidden Pit", "o" * 32, "Battlecry!", 12, 20)
    row, counts = _pit_row(_PIT_CITE, _CRB_PIT, own)
    assert row is None and counts == {"hazard-reference-plain": 1}


def test_a_hazard_reference_with_no_page_of_its_own_takes_the_cited_book():
    own = _hazard("Hidden Pit", "o" * 32, "Battlecry!", 12, 20)
    row, _ = _pit_row("*Pathfinder Core Rulebook* 522", _CRB_PIT, own)
    assert row["base"] == "c" * 32 and row["reason"] == "Stealth DC 20 vs base DC 18"


def test_a_hazard_missing_from_its_own_page_falls_back_to_the_cited_book():
    row, _ = _pit_row(_PIT_CITE, _CRB_PIT)
    assert row["base"] == "c" * 32 and row["reason"] == "Stealth DC 20 vs base DC 18"


def test_another_hazard_on_its_own_page_is_not_the_base():
    rockfall = _hazard("Rockfall", "r" * 32, "Battlecry!", 12, 20)
    row, _ = _pit_row(_PIT_CITE, _CRB_PIT, rockfall)
    assert row["base"] == "c" * 32 and row["reason"] == "Stealth DC 20 vs base DC 18"


# AV1 Majordomo (pfsrd2-1yr): the printed name is a role, so the ledger names the base
def _majordomo(monkeypatch, entries):
    monkeypatch.setattr(cc, "load_ledger", lambda: {"standing_rules": [], "entries": entries})
    index = _index(_creature("Greater Shadow", "g" * 32, 289), _creature("Shadow", "s" * 32, 289))
    return _classify(
        _ref("MAJORDOMO CREATURE 4", "*Pathfinder Bestiary* 289\n**Items** a ledger"), [], index
    )


def test_a_ledgered_base_resolves_on_the_cited_page(monkeypatch):
    entry = {
        "book": "PZO99999",
        "creature": "Majordomo",
        "field": "reference.base",
        "aon": "Shadow",
    }
    out, failures = _majordomo(monkeypatch, [entry])
    assert failures == [] and [row["base"] for _, _, row in out] == ["s" * 32]


def test_without_the_ledger_entry_a_role_name_stays_unresolved(monkeypatch):
    out, failures = _majordomo(monkeypatch, [])
    assert failures == [] and [row["base"] for _, _, row in out] == [""]


_MAJORDOMO = {
    "book": "PZO99999",
    "creature": "Majordomo",
    "field": "reference.base",
    "aon": "Shadow",
}


def test_a_ledgered_base_counts_only_for_its_own_book_and_field():
    other_book = {**_MAJORDOMO, "book": "PZO11111", "aon": "Greater Shadow"}
    other_field = {**_MAJORDOMO, "field": "corpus.name", "aon": "Butler"}
    ledger = {"entries": [_MAJORDOMO, other_book, other_field]}
    assert ledger_reference_bases(ledger, "PZO99999") == {"Majordomo": "Shadow"}


def _ruled(cite, ruled):
    shadows = _index(_creature("Greater Shadow", "g" * 32, 289), _creature("Shadow", "s" * 32, 289))
    md = _ref("MAJORDOMO CREATURE 4", cite)
    return book_blocks("PZO99999", md, _CTX, shadows, ruled_bases=ruled)


def test_the_written_record_takes_the_ledgered_base():
    (ref,) = _ruled("*Pathfinder Bestiary* 289", {"Majordomo": "Shadow"})
    assert ref["base"]["game-id"] == "s" * 32


def test_a_ledgered_base_never_replaces_a_printed_descriptor():
    with pytest.raises(AssertionError, match="ledgered base, but the block prints"):
        _ruled("Elite butler (*Pathfinder Bestiary* 289)", {"Majordomo": "Shadow"})


def test_a_ledgered_base_that_names_no_record_fails():
    with pytest.raises(AssertionError, match="not in a cited book"):
        _ruled("*Pathfinder Bestiary* 289", {"Majordomo": "Shadwo"})


def test_a_ledger_entry_that_matches_no_block_fails(monkeypatch):
    with pytest.raises(AssertionError, match="match no reference block"):
        _ruled("*Pathfinder Bestiary* 289", {"Majordomo": "Shadow", "Butler": "Shadow"})
    with pytest.raises(AssertionError, match="match no reference block"):
        _majordomo(monkeypatch, [_MAJORDOMO, {**_MAJORDOMO, "creature": "Butler"}])


def test_a_ruling_under_an_unlisted_book_fails(tmp_path):
    (tmp_path / "printings.tsv").write_text(
        "code\taon_source\tbook_edition\tprinting\nPZO99999\tnot on AoN\tlegacy\tFirst\n"
    )
    typo = {"entries": [{**_MAJORDOMO, "book": "PZO9999"}]}
    with pytest.raises(AssertionError, match=r"not in printings.tsv: \['PZO9999'\]"):
        tr.generate(str(tmp_path), "unused", [], typo, _book_meta)


def test_two_rulings_for_one_reference_fail():
    ledger = {"entries": [_MAJORDOMO, {**_MAJORDOMO, "aon": "Greater Shadow"}]}
    with pytest.raises(AssertionError, match="two reference.base rulings"):
        ledger_reference_bases(ledger, "PZO99999")


def test_a_ledgered_base_must_name_the_whole_record():
    # "Greater Shadow" must not resolve to Shadow plus an invented "Greater" template
    shadow = _index(_creature("Shadow", "s" * 32, 289))
    md = _ref("MAJORDOMO CREATURE 4", "*Pathfinder Bestiary* 289")
    with pytest.raises(AssertionError, match="not in a cited book"):
        book_blocks("PZO99999", md, _CTX, shadow, ruled_bases={"Majordomo": "Greater Shadow"})


@pytest.mark.parametrize("aon", [None, ""])
def test_a_ruling_that_names_no_base_fails(aon):
    with pytest.raises(AssertionError, match="names no base"):
        ledger_reference_bases({"entries": [{**_MAJORDOMO, "aon": aon}]}, "PZO99999")


def test_a_ledgered_base_only_in_the_citing_book_fails():
    # Shadow is only in the citing book: its default for an uncited base is not a citation
    here = _index(_creature("Shadow", "s" * 32, 12, book="Battlecry!"))
    md = _ref("MAJORDOMO CREATURE 4", "*Pathfinder Bestiary* 289")
    with pytest.raises(AssertionError, match="not in a cited book"):
        book_blocks("PZO99999", md, _CTX, here, ruled_bases={"Majordomo": "Shadow"})


def test_an_earlier_books_failure_does_not_hide_a_stale_ruling(monkeypatch):
    stale = [_MAJORDOMO, {**_MAJORDOMO, "creature": "Butler"}]
    monkeypatch.setattr(cc, "load_ledger", lambda: {"standing_rules": [], "entries": stale})
    md = _ref("MAJORDOMO CREATURE 4", "*Pathfinder Bestiary* 289")
    index = _index(_creature("Shadow", "s" * 32, 289))
    failures = [("Earlier", "an earlier book's traceback")]
    with pytest.raises(AssertionError, match="match no reference block"):
        classify_book("PZO99999", md, _META, index, collections.Counter(), [], {}, failures)


def test_a_ledgered_base_outside_the_cited_books_fails():
    # Shadow is only in Bestiary 2: a unique-name fallback is not the cited book
    elsewhere = Index(
        [_creature("Shadow", "s" * 32, 50, book="Bestiary 2")],
        [],
        [*_SOURCES, {"name": "Bestiary 2", "aonid": 4}],
    )
    md = _ref("MAJORDOMO CREATURE 4", "*Pathfinder Bestiary* 289")
    with pytest.raises(AssertionError, match="not in a cited book"):
        book_blocks("PZO99999", md, _CTX, elsewhere, ruled_bases={"Majordomo": "Shadow"})


def test_a_ruled_block_that_fails_keeps_its_own_error(monkeypatch):
    def broken(*args):
        raise ValueError("bad header")

    monkeypatch.setattr(cc, "_reference_ctx", broken)
    out, failures = _majordomo(monkeypatch, [_MAJORDOMO])
    assert out == [] and [n for n, _ in failures] == ["Majordomo"]
    assert "bad header" in failures[0][1]


def test_generate_applies_the_ledgered_base(tmp_path, monkeypatch):
    book = tmp_path / "PZO99999"
    book.mkdir()
    (book / "PZO99999.md").write_text(_ref("MAJORDOMO CREATURE 4", "*Pathfinder Bestiary* 289"))
    (tmp_path / "printings.tsv").write_text(
        "code\taon_source\tbook_edition\tprinting\nPZO99999\tnot on AoN\tlegacy\tFirst\n"
    )
    shadows = _index(_creature("Greater Shadow", "g" * 32, 289), _creature("Shadow", "s" * 32, 289))
    monkeypatch.setattr(tr, "load_index", lambda data_dir: shadows)
    records, _ = tr.generate(str(tmp_path), "unused", [], {"entries": [_MAJORDOMO]}, _book_meta)
    assert [r["base"].get("game-id") for r in records] == ["s" * 32]


def _two_books(tmp_path, monkeypatch, second_md):
    for code, md in (
        ("PZO99998", second_md),
        ("PZO99999", _ref("GHOUL CREATURE 2", "*Pathfinder Bestiary* 289")),
    ):
        (tmp_path / code).mkdir()
        (tmp_path / code / f"{code}.md").write_text(md)
    (tmp_path / "printings.tsv").write_text(
        "code\taon_source\tbook_edition\tprinting\n"
        "PZO99998\tnot on AoN\tlegacy\tFirst\nPZO99999\tnot on AoN\tlegacy\tFirst\n"
    )
    monkeypatch.setattr(
        tr, "load_index", lambda data_dir: _index(_creature("Ghoul", "a" * 32, 289))
    )


def test_generate_lists_a_failing_book_and_keeps_the_others(tmp_path, monkeypatch):
    _two_books(tmp_path, monkeypatch, "")

    def meta(code, corpus_dir, data_dir):
        if code == "PZO99998":
            raise AssertionError("PZO99998: 0 section 15 notices")
        return _book_meta(code, corpus_dir, data_dir)

    records, summary = tr.generate(str(tmp_path), "unused", [], {"entries": []}, meta)
    assert [r["base"].get("game-id") for r in records] == ["a" * 32]
    assert summary["failed_books"] == [
        ["PZO99998", "AssertionError: PZO99998: 0 section 15 notices"]
    ]


def test_generate_cites_a_book_not_on_aon_by_its_own_record(tmp_path, monkeypatch):
    _two_books(tmp_path, monkeypatch, _ref("GHOUL CREATURE 2", "Page 12"))
    own = {"name": "Battlecry!", "corpus": {"book": "PZO99998"}}
    ghoul = _creature("Ghoul", "b" * 32, 12, book="Battlecry!")  # the book's own, converted
    rival = _creature("Ghoul", "c" * 32, 12, book="Bestiary")  # wins if the book's source is lost
    battlecry_off_aon = Index([ghoul, rival], [], [{"name": "Bestiary", "aonid": 1}])
    monkeypatch.setattr(tr, "load_index", lambda data_dir: battlecry_off_aon)

    def meta(code, corpus_dir, data_dir):
        return _book_meta(code, corpus_dir, data_dir, own if code == "PZO99998" else None)

    records, summary = tr.generate(str(tmp_path), "unused", [], {"entries": []}, meta)
    assert summary["failed_books"] == []
    (mine,) = [r for r in records if r["corpus"]["book"] == "PZO99998"]
    assert mine["base"]["game-id"] == "b" * 32


def test_generate_lists_a_book_that_fails_while_parsing(tmp_path, monkeypatch, capsys):
    _two_books(tmp_path, monkeypatch, "")
    blocks = tr.book_blocks

    def book_blocks(code, *args, **kwargs):
        if code == "PZO99998":
            raise KeyError("aonid")
        return blocks(code, *args, **kwargs)

    monkeypatch.setattr(tr, "book_blocks", book_blocks)
    records, summary = tr.generate(str(tmp_path), "unused", [], {"entries": []}, _book_meta)
    assert [r["corpus"]["book"] for r in records] == ["PZO99999"]
    assert summary["failed_books"] == [["PZO99998", "KeyError: 'aonid'"]]
    assert "Traceback" in capsys.readouterr().err


def test_a_book_cites_one_not_on_aon_that_comes_after_it(tmp_path, monkeypatch):
    _two_books(tmp_path, monkeypatch, _ref("GHOUL CREATURE 2", "Page 12"))
    other = _creature("Ghoul", "d" * 32, 12, book="Other!")
    monkeypatch.setattr(tr, "load_index", lambda data_dir: Index([other], [], []))
    own = {"name": "Other!", "corpus": {"book": "PZO99999"}}

    def meta(code, corpus_dir, data_dir):
        return _book_meta(code, corpus_dir, data_dir, own if code == "PZO99999" else None)

    records, summary = tr.generate(str(tmp_path), "unused", [], {"entries": []}, meta)
    assert summary["failed_books"] == []
    (first,) = [r for r in records if r["corpus"]["book"] == "PZO99998"]
    assert first["base"]["game-id"] == "d" * 32


def test_error_line_keeps_a_multi_line_error_on_one_line():
    assert error_line(ValueError("bad\n  record\n")) == "ValueError: bad record"


def _run_bin(tmp_path, monkeypatch, meta):
    monkeypatch.setattr(cc, "book_meta", meta)
    monkeypatch.setattr(cc, "load_ledger", lambda: {"entries": []})  # not the real books
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_templated_references")
    data = tmp_path / "data"
    monkeypatch.setattr(sys, "argv", ["pf2_templated_references", str(tmp_path), str(data)])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")
    return done.value.code, (data / "templated_references" / "wave0.jsonl").read_text()


def test_the_bin_script_keeps_a_failed_books_records_and_exits_1(tmp_path, monkeypatch, capsys):
    _two_books(tmp_path, monkeypatch, _ref("GHOUL CREATURE 2", "*Pathfinder Bestiary* 289"))

    def meta(code, corpus_dir, data_dir):
        if code == "PZO99998":
            raise AssertionError("PZO99998: 0 section 15 notices")
        return _book_meta(code, corpus_dir, data_dir)

    code, first = _run_bin(tmp_path, monkeypatch, meta)  # no wave0.jsonl to carry from yet
    assert (code, len(first.splitlines())) == (1, 1)
    code, clean = _run_bin(tmp_path, monkeypatch, _book_meta)
    assert code == 0
    assert len(clean.splitlines()) == 2
    capsys.readouterr()

    code, after = _run_bin(tmp_path, monkeypatch, meta)
    assert code == 1
    err = capsys.readouterr().err
    assert "BOOK FAIL\tPZO99998\tAssertionError" in err
    assert '"records_carried_forward": 1' in err
    assert after == clean

    (tmp_path / "data" / "templated_references" / "wave0.jsonl").write_text('{"cut')
    assert _run_bin(tmp_path, monkeypatch, _book_meta) == (0, clean)  # a clean run never reads it


# italics run over page 6, the elite and weak adjustments page (pfsrd2-zts0)
_CROCODILE = ("ELITE CROCODILE CREATURE 3", "*Pathfinder Bestiary 6*, 67")


@pytest.mark.parametrize(
    "cite, want",
    [
        ("*Pathfinder Bestiary 6*, 201", [("Pathfinder Bestiary", [6, 201])]),
        ("*Pathfinder Bestiary* 6, 67", [("Pathfinder Bestiary", [6, 67])]),
        ("*Pathfinder Bestiary 2*, 50", [("Pathfinder Bestiary 2", [50])]),
        ("*Pathfinder Bestiary 2* 6, 50", [("Pathfinder Bestiary 2", [6, 50])]),
        ("*Pathfinder Bestiary 7*, 201", [("Pathfinder Bestiary 7", [201])]),
        ("*Gnome Ghost Stories 6*, 3", [("Gnome Ghost Stories 6", [3])]),
    ],
)
def test_page_six_inside_the_italics_is_a_page(cite, want):
    assert tr.parse_citations(cite) == want


@pytest.mark.parametrize(
    "cite, want",
    [
        ("Pages 92–93", [(None, [92, 93])]),
        ("Pages 27 & 31", [(None, [27, 31])]),
        ("pages 92–93", [(None, [92, 93])]),
        ("Pages 92–94", [(None, [92, 93, 94])]),
    ],
)
def test_a_reference_citing_two_of_its_books_pages_is_one(cite, want):
    # nmx1b: PZO90149 Uri Zandivar, PZOPFS0103 Larraz Virtanne
    assert tr.parse_citations(cite) == want
    assert is_reference_block(["URI ZANDIVAR CREATURE 19", cite, "**Initiative** Perception +35"])


@pytest.mark.parametrize(
    "cite",
    [
        "Pages 92-93",
        "Pages 27 and 31",
        "Pages 27, 31",
        "Pages 93–92",
        "Pages 27 & 31 & 35",
        "Pages 92–93 and 95",
        "Pages 27 & 31 and 35",
        "Pages 27 & 31 or 35",
        "Pages 92–93 to 95",
        "Pages 92–93; 95",
        "Pages 92–92",
    ],
)
def test_a_pages_cite_read_in_part_fails(cite):
    with pytest.raises(AssertionError, match="pages"):
        tr.parse_citations(cite)


def test_a_page_six_cite_resolves_the_base_on_the_cited_page():
    index = _index(
        _creature("Crocodile", "c" * 32, 67), _creature("Crocodile", "d" * 32, 5, "Bestiary 2")
    )
    ref = _one(*_CROCODILE, index)
    assert ref["base"]["game-id"] == "c" * 32 and "inferred" not in ref["base"]
    assert ref["cited_label"] == _CROCODILE[1]  # as printed


def test_a_page_six_cite_resolves_on_the_full_block_path_too():
    cites = tr.parse_citations("*Pathfinder Bestiary 6*, 169")
    found, _ = tr.find_base("ghast", cites, "Battlecry!", _index(_creature("Ghast", "g" * 32, 169)))
    assert found[2]["game-id"] == "g" * 32


def test_a_registered_book_ending_in_six_keeps_its_name(monkeypatch):
    real = tr.find_source_name_for_label
    monkeypatch.setattr(
        tr,
        "find_source_name_for_label",
        lambda lb: "B6" if lb == "Pathfinder Bestiary 6" else real(lb),
    )
    assert tr.parse_citations("*Pathfinder Bestiary 6*, 201") == [("Pathfinder Bestiary 6", [201])]


@pytest.mark.parametrize("label", ["Pathfinder Bestiary 6", "Bestiary 6"])
def test_no_bestiary_6_is_registered(label):
    # PF2 has no Bestiary 6, so the page-6 rule reads these labels as page 6.
    # If PF1's real Bestiary 6 is registered, the rule would stop firing for the
    # PF2 books that print the overrun: guard them before registering it.
    assert tr.find_source_name_for_label(label) is None


def test_a_cite_printed_in_the_initiative_line_is_the_references_cite():
    # nmx1b, PZOPFQ0001 Animated Statue: traits, then the cite inside Initiative
    lines = [
        "ANIMATED STATUE CREATURE 3",
        "[N] [MEDIUM] [CONSTRUCT]",
        "**Initiative** Perception +9 (*Pathfinder Bestiary* 21, see page 12)",
        "**Items** a whip",
    ]
    assert is_reference_block(lines)
    assert tr.reference_lines(lines) == [
        "ANIMATED STATUE CREATURE 3",
        "*Pathfinder Bestiary* 21, see page 12",
        "**Initiative** Perception +9",
        "**Items** a whip",
    ]


@pytest.mark.parametrize(
    "initiative",
    [
        "**Initiative** Perception +9 (*Pathfinder Bestiary* 21) or Stealth +12",
        "**Initiative** Perception +9 (*Pathfinder Bestiary* 21) (see page 12)",
    ],
)
def test_text_after_a_cite_in_the_initiative_line_leaves_the_line_alone(initiative):
    # nmx1b: only a cite that ends the Initiative line is the reference's cite
    lines = ["ANIMATED STATUE CREATURE 3", "[N] [MEDIUM] [CONSTRUCT]", initiative]
    assert tr.reference_lines(lines) == lines
