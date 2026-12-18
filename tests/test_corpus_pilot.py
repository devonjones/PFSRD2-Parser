"""pfsrd2-7ar pilot: named reference blocks in the real books land in their class.

Needs the private corpus and pfsrd2-data, so it skips where they are absent
(CI). Named examples, not counts: counts drift and go in the run report.
"""

import collections
import json
import os

import pytest

from pfsrd2.corpus_creatures import classify_book, ledger_corpus_names, load_ledger
from pfsrd2.templated_references import load_index


def _find_data():
    d = os.path.dirname(os.path.abspath(__file__))
    while d != os.path.dirname(d):
        if os.path.isdir(os.path.join(d, "pfsrd2-data", "sources")):
            return os.path.join(d, "pfsrd2-data")
        d = os.path.dirname(d)
    return ""


_DATA = _find_data()
_BOOKS = {
    "PZO9555": ("~/pfsrd2-corpus-wave0-data", "the_fall_of_plaguestone"),
    "PZO90163": ("~/pfsrd2-corpus-data/full", "pathfinder_163_ruins_of_gauntlight"),
    "PZO90164": ("~/pfsrd2-corpus-data/full", "pathfinder_164_hands_of_the_devil"),
}


def _md(code):
    root, _ = _BOOKS[code]
    return os.path.join(os.path.expanduser(root), code, code + ".md")


pytestmark = pytest.mark.skipif(
    not (
        os.path.isdir(os.path.join(_DATA, "sources")) and all(map(os.path.exists, map(_md, _BOOKS)))
    ),
    reason="needs the private corpus and pfsrd2-data",
)


@pytest.fixture(scope="module")
def classes():
    index = load_index(_DATA)
    out = {}
    for code, (_, slug) in _BOOKS.items():
        with open(os.path.join(_DATA, "sources", slug + ".json")) as fp:
            meta = {"source": json.load(fp)["name"], "edition": "legacy", "printing": "unknown"}
        with open(_md(code)) as fp:
            md = fp.read()
        # the book's ledger names, as production passes; no full blocks are
        # converted here, so an in-book "Page N" reference stays unresolved
        names = ledger_corpus_names(load_ledger(), code)
        out[code] = classify_book(code, md, meta, index, collections.Counter(), [], names, [])
    return out


def _named(classes, code, name):
    found = [(kind, row) for n, kind, row in classes[code] if n == name]
    assert found, f"{code}: no reference block named {name!r}"
    return found


@pytest.mark.parametrize(
    "code, name, kind",
    [
        ("PZO9555", "Weak Ghost Commoner", "adjustment"),
        ("PZO90164", "Cratonys", "delta"),
        ("PZO90164", "Seugathi Guard", "delta"),
        ("PZO90164", "Sarglagon", "delta"),
        ("PZO90164", "Carman Rajani", "plain"),
    ],
)
def test_named_blocks_land_in_their_class(classes, code, name, kind):
    assert {k for k, _ in _named(classes, code, name)} == {kind}


def test_a_full_block_is_not_a_reference(classes):
    names = {n for n, _, _ in classes["PZO9555"]}
    assert "Mangy Wolves" not in names and "Weak Ghost Commoner" in names


def test_a_plain_reference_that_agrees_with_its_base_needs_no_review(classes):
    ((_, row),) = _named(classes, "PZO90164", "Carman Rajani")
    assert row is None


def test_a_delta_keeps_every_printed_strike_for_review(classes):
    # Morlocks (4), AV2 p31: Devon's canonical delta (computing it is rb0)
    ((_, row),) = _named(classes, "PZO90164", "Morlocks")
    for strike in ("wooden chair +7", "jaws +9", "pewter mug +8"):
        assert strike in row["printed"], strike
    assert row["base"]


def test_an_encounter_only_value_is_reviewed_as_encounter_state(classes):
    # Morlocks (2), AV1 p24: "+5 (+7 while not distracted)"; the base stays +7
    ((kind, row),) = _named(classes, "PZO90163", "Morlocks")
    assert kind == "plain"
    assert row["reason"].startswith("situational: encounter state")
