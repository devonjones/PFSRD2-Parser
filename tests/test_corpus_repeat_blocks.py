"""A creature or hazard one book prints more than once (PFSRD2-Parser-9j9k): one
record, one per subtier, or one per encounter.

The creatures are invented (no book prose in this repo).
"""

import collections
import json

import pytest

import pfsrd2.corpus_creatures as cc
from pfsrd2.corpus_creatures import (
    block_labels,
    convert_book,
    corpus_game_ids,
    identity_name,
    kind_blocks,
    load_ledger,
    ruled_blocks,
)
from pfsrd2.corpus_markdown import statblocks
from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR
from tests.aon_data import aon_data
from tests.test_corpus_hazards import _GRINDER, _LURKER, _corpus, _needs_data

_DATA = aon_data()
_BOOK = "PZO99999"
_LOW, _HIGH = "Subtier 1–2", "Subtier 3–4"


def _page(n, *blocks, subtier=None):
    head = f"### {subtier}\n" if subtier else ""
    return f"<!-- page pdf={n + 1} printed={n} -->\n{head}" + "\n".join(blocks) + "\n"


def _lurker(header="MIRE LURKER CREATURE 3", old="", new=""):
    assert old in _LURKER
    return _LURKER.replace("MIRE LURKER CREATURE 3", header).replace(old, new, 1 if old else 0)


def _ledger(*entries):
    return {"standing_rules": [], "entries": [{"book": _BOOK, "id": "t", **e} for e in entries]}


_NAME = {"field": "corpus.name", "printed": "Mire Lurkers", "name": "Mire Lurker"}
_DIFFER = _page(10, _lurker()) + _page(11, _lurker(old="[N]", new="[NE]"))


def _printing(md):
    """A ruling made on the printings in md, for the one on page 11."""
    blocks = statblocks(md)
    pins = {blocks[k][1]: cc._digest(lines) for k, lines, *_ in kind_blocks(blocks, "CREATURE")}
    entry = {"field": "corpus.printing", "creature": "Mire Lurker"}
    return {**entry, "page": "11", "printings": pins}


_PRINTING = _printing(_DIFFER)
_ENCOUNTER = {
    "field": "corpus.encounter",
    "creature": "Mire Lurker",
    "page": "11",
    "encounter": "Encounter A2",
}


def _labels(md, *entries, kind="CREATURE"):
    return block_labels(md, statblocks(md), kind, _ledger(*entries), _BOOK)


def _stale(md, *entries):
    return ruled_blocks(statblocks(md), "CREATURE", _ledger(*entries), _BOOK)[1]


def _convert(tmp_path, monkeypatch, md, *entries):
    """(failures, {file: record}, corpus_game_ids' ids if none failed, review rows)"""
    ledger = _ledger(*entries)
    monkeypatch.setattr(cc, "load_ledger", lambda: ledger)
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus, out = _corpus(tmp_path, monkeypatch, md, _BOOK), tmp_path / "json"
    failures, _, review = convert_book(_BOOK, str(corpus), _DATA, str(out), "CREATURE")
    written = {p.name: json.loads(p.read_text()) for p in out.iterdir()} if out.exists() else {}
    ids = set()
    if not failures:
        ids = {gid for _, _, _, gid, _ in corpus_game_ids(_BOOK, str(corpus), _DATA, ledger)}
    return failures, written, ids, review


# --- subtier labels -------------------------------------------------------


def test_a_version_with_other_numbers_takes_its_subtier_and_the_first_keeps_its_name():
    trap = _GRINDER.replace("HAZARD 5", "HAZARD 1")
    other = trap.replace("+12 (trained)", "+14 (trained)")
    md = _page(10, trap, subtier=_LOW) + _page(11, other, subtier=_HIGH)
    assert _labels(md, kind="HAZARD") == {1: _HIGH}
    md += _page(12, trap, subtier="Subtier 5–6")  # the first again
    assert _labels(md, kind="HAZARD") == {1: _HIGH}


@pytest.mark.parametrize(
    "first, second",
    [
        (_lurker(), _lurker()),
        # the count and the page a base line cites are not the creature's
        (_lurker("MIRE LURKERS (2) CREATURE 3"), _lurker("MIRE LURKERS (4) CREATURE 3")),
        (_lurker(), _lurker(old="[ANIMAL]", new="[ANIMAL]\n---\n*Pathfinder Bestiary* 12")),
        # words only: no label, so the second block fails (or a ledger printing settles it)
        (_lurker(), _lurker(old="[N]", new="[NE]")),
    ],
    ids=["same", "count", "base line", "words"],
)
def test_blocks_with_the_same_numbers_take_no_label(first, second):
    md = _page(10, first, subtier=_LOW) + _page(11, second, subtier=_HIGH)
    assert _labels(md) == {}


def test_other_numbers_in_one_subtier_or_with_no_subtier_take_no_label():
    other = _lurker(old="+9", new="+8")
    assert _labels(_page(10, _lurker(), other, subtier=_LOW)) == {}
    assert _labels(_page(10, _lurker(), other)) == {}
    assert _labels(_page(10, _lurker()) + _page(11, other, subtier=_LOW)) == {}


def test_a_sign_is_part_of_a_number():
    md = _page(10, _lurker(old="+9", new="–9"), subtier=_LOW) + _page(11, _lurker(), subtier=_HIGH)
    assert _labels(md) == {1: _HIGH}


@pytest.mark.parametrize("dash", ["\u2013", "\u2014", "\u2212"])
def test_another_dash_is_not_another_number(dash):
    md = _page(10, _lurker(old="+9", new="-9"), subtier=_LOW)
    md += _page(11, _lurker(old="+9", new=f"{dash}9"), subtier=_HIGH)
    assert _labels(md) == {}


def test_a_ledger_printing_overrides_the_number_rule_but_not_the_level_rule():
    other = _lurker(old="+9", new="+8")
    md = _page(10, _lurker(), subtier=_LOW) + _page(11, other, subtier=_HIGH)
    assert _labels(md, _PRINTING) == {}
    md += _page(12, _lurker("MIRE LURKER CREATURE 5"), subtier="Subtier 5–6")
    assert _labels(md, _PRINTING) == {0: _LOW, 1: _HIGH, 2: "Subtier 5–6"}


def test_an_encounter_comes_before_the_subtier():
    md = _page(10, _lurker(), subtier=_LOW) + _page(11, _lurker(), subtier=_LOW)
    assert _labels(md, _ENCOUNTER) == {1: "Encounter A2"}
    md += _page(12, _lurker("MIRE LURKER CREATURE 5"), subtier=_HIGH)
    assert _labels(md, _ENCOUNTER) == {0: _LOW, 1: f"Encounter A2, {_LOW}", 2: _HIGH}


def test_an_encounter_does_not_stand_in_for_a_missing_subtier():
    md = _page(10, _lurker()) + _page(11, _lurker("MIRE LURKER CREATURE 5"), subtier=_HIGH)
    assert _labels(md, {**_ENCOUNTER, "page": "10"}) == {0: None, 1: _HIGH}


def test_an_encounter_stays_in_the_name_the_id_is_made_from():
    name = f"Mire Lurker (Encounter A2, {_LOW})"
    assert identity_name(name, collections.Counter()) == name


# --- stale rulings --------------------------------------------------------


def test_a_ruling_the_book_bears_out_is_not_stale():
    assert _stale(_DIFFER, _PRINTING, _ENCOUNTER) == []


def test_a_ruling_may_list_a_page_s_text_before_and_after_a_reconversion():
    joined = _DIFFER.replace("+9", "+9 ", 1)
    old, new = _PRINTING["printings"], _printing(joined)["printings"]
    both = {**_PRINTING, "printings": {page: [old[page], new[page]] for page in old}}
    assert old["10"] != new["10"]
    assert _stale(_DIFFER, both) == _stale(joined, both) == []
    other = _DIFFER.replace("+9", "+2", 1)
    [(_, error)] = _stale(other, both)
    assert error.startswith("t: page 10 prints [") and old["10"] in error and new["10"] in error
    [(_, error)] = _stale(_DIFFER + _page(10, _lurker()), both)  # there twice
    assert error.startswith("t: page 10 prints [")


@pytest.mark.parametrize(
    "md, page",
    [
        # either printing says something else now, a number or a word
        (_page(10, _lurker(old="+9", new="+2")) + _DIFFER[_DIFFER.index("<!-- page pdf=12") :], 10),
        (_page(10, _lurker()) + _page(11, _lurker()), 11),
        # or another level
        (
            _page(10, _lurker()) + _page(11, _lurker("MIRE LURKER CREATURE 5", "[N]", "[NE]")),
            11,
        ),
        # it is gone, or there twice, or another creature's
        (_page(10, _lurker()), 11),
        (_page(11, _lurker(old="[N]", new="[NE]")), 10),
        (_DIFFER + _page(11, _lurker()), 11),
        (_page(10, _lurker()) + _page(11, _GRINDER), 11),
    ],
)
def test_a_printing_that_is_not_what_was_ruled_on_fails(md, page):
    [(name, error)] = _stale(md, _PRINTING)
    assert name == "Mire Lurker" and error.startswith(f"t: page {page} prints [")


def test_a_ruling_does_not_depend_on_the_count_or_the_base_line():
    based = _lurker(
        "MIRE LURKERS (4) CREATURE 3",
        "[N] [MEDIUM] [ANIMAL]",
        "[NE] [MEDIUM] [ANIMAL]\n---\n*Pathfinder Bestiary* 12",
    )
    assert _stale(_page(10, _lurker()) + _page(11, based), _NAME, _PRINTING) == []


def test_a_reference_on_a_ruled_page_is_not_a_printing():
    ref = "```statblock\nMIRE LURKER CREATURE 3\nPage 10\n**Initiative** Perception +9\n```"
    assert _stale(_DIFFER + _page(11, ref), _PRINTING, _ENCOUNTER) == []


def test_a_creature_s_ruling_leaves_a_hazard_alone():
    md = _page(10, _GRINDER)
    ruling = {**_PRINTING, "creature": "Clatter Grinder"}
    walk, failures = ruled_blocks(statblocks(md), "HAZARD", _ledger(ruling), _BOOK)
    assert len(walk) == 1 and failures == []


@pytest.mark.parametrize("md", [_page(10, _lurker()), _page(11, _lurker(), _lurker())])
def test_an_encounter_without_its_one_block_fails(md):
    [(name, error)] = _stale(md, _ENCOUNTER)
    assert name == "Mire Lurker" and "page 11: not one block" in error


def test_the_ledger_s_printings_and_encounters_are_complete():
    entries = load_ledger()["entries"]
    printings = [e for e in entries if e["field"] == "corpus.printing"]
    encounters = [e for e in entries if e["field"] == "corpus.encounter"]
    assert printings and encounters
    # one entry a name: a second would silently replace the first
    keys = [(e["book"], e["creature"]) for e in printings]
    keys += [(e["book"], e["creature"], e["page"]) for e in encounters]
    assert len(keys) == len(set(keys))
    for e in printings + encounters:
        assert e["evidence"] and e["encoding"], e["id"]
        assert e["page"].isdigit(), e["id"]
    for e in encounters:
        # any other parenthetical is dropped from the name the id is made from
        name = f"{e['creature']} ({e['encounter']})"
        assert identity_name(name, collections.Counter()) == name, e["id"]
    for e in printings:
        # the page to use and at least one other, and no two that agree
        assert e["page"] in e["printings"] and len(e["printings"]) > 1, e["id"]
        pins = [p if isinstance(p, list) else [p] for p in e["printings"].values()]
        assert all(pins) and len({d for p in pins for d in p}) == sum(map(len, pins)), e["id"]


# --- convert_book ---------------------------------------------------------


@_needs_data
def test_a_plural_the_ledger_renames_is_one_record_whatever_its_count(tmp_path, monkeypatch):
    md = _page(10, _lurker()) + _page(11, _lurker("MIRE LURKERS (2) CREATURE 3"))
    failures, written, *_ = _convert(tmp_path, monkeypatch, md, _NAME)
    assert failures == [] and list(written) == ["mire_lurker.json"]


@_needs_data
def test_words_that_differ_fail_the_second_block(tmp_path, monkeypatch):
    failures, written, *_ = _convert(tmp_path, monkeypatch, _DIFFER)
    [(_, error)] = failures
    assert "printed twice with different stat blocks: pages 10 and 11" in error
    assert list(written) == ["mire_lurker.json"]


@_needs_data
def test_a_ledger_printing_is_used_and_the_other_passed_over(tmp_path, monkeypatch):
    # an in-book reference may still cite the page passed over
    ref = "```statblock\nMIRE LURKER CREATURE 3\nPage 10\n**Initiative** Perception +9\n```"
    md = _DIFFER + _page(12, ref)
    failures, written, ids, review = _convert(tmp_path, monkeypatch, md, _PRINTING)
    assert failures == []
    [(name, rec)] = written.items()
    assert name == "mire_lurker.json" and rec["sources"][0]["page"] == 11
    assert rec["stat_block"]["creature_type"]["alignment"] == "Neutral Evil"
    assert ids == {rec["game-id"]}
    assert review == []  # an unresolved base would have a row


@_needs_data
def test_a_printing_passed_over_may_be_under_the_plural(tmp_path, monkeypatch):
    plural = _lurker("MIRE LURKERS (2) CREATURE 3", "[N]", "[NE]")
    md = _page(10, plural) + _page(11, _lurker())
    failures, written, ids, _ = _convert(tmp_path, monkeypatch, md, _NAME, _printing(md))
    assert failures == [] and list(written) == ["mire_lurker.json"] and len(ids) == 1


@_needs_data
def test_a_stale_ruling_fails_the_book(tmp_path, monkeypatch):
    md = _page(10, _lurker()) + _page(11, _lurker())
    failures, *_ = _convert(tmp_path, monkeypatch, md, _PRINTING)
    assert [error[:15] for _, error in failures] == ["t: page 11 prin"]
    with pytest.raises(AssertionError, match="t: page 11 prints"):  # nor may the alias gate go on
        corpus_game_ids(_BOOK, str(tmp_path / "corpus"), _DATA, _ledger(_PRINTING))


@_needs_data
def test_an_encounter_is_in_the_name_the_file_and_the_id(tmp_path, monkeypatch):
    other = _lurker(old="+9", new="+8")
    high = _lurker("MIRE LURKER CREATURE 5")
    md = _page(10, _lurker(), subtier=_LOW) + _page(11, other, subtier=_LOW)
    md += _page(12, high, subtier=_HIGH)
    failures, written, ids, _ = _convert(tmp_path, monkeypatch, md, _ENCOUNTER)
    assert failures == []
    assert {f: r["name"] for f, r in written.items()} == {
        "mire_lurker_subtier_1-2.json": f"Mire Lurker ({_LOW})",
        "mire_lurker_encounter_a2_subtier_1-2.json": f"Mire Lurker (Encounter A2, {_LOW})",
        "mire_lurker_subtier_3-4.json": f"Mire Lurker ({_HIGH})",
    }
    assert ids == {r["game-id"] for r in written.values()} and len(ids) == 3
