"""Tests for universal.monster_ability._pick_best_ability."""

import json

import pytest

from universal.monster_ability import _pick_best_ability


def _row(name, edition=None):
    ability = {"name": name}
    if edition is not None:
        ability["edition"] = edition
    return {"monster_ability": json.dumps(ability)}


def test_empty_returns_none():
    assert _pick_best_ability([], "remastered") is None


def test_single_ability_returns_it_in_any_edition():
    # a legacy creature using Stench links the only (remastered) page
    row = _row("Stench", "remastered")
    assert _pick_best_ability([row], "legacy") is row


@pytest.mark.parametrize("target", ["legacy", "remastered"])
def test_matches_target_edition(target):
    legacy, remastered = _row("Grab", "legacy"), _row("Grab", "remastered")
    want = legacy if target == "legacy" else remastered
    assert _pick_best_ability([remastered, legacy], target) is want


def test_no_edition_match_fails_instead_of_taking_the_first_row():
    # the legacy UMA pages once had no edition, so legacy creatures got
    # whichever Grab the DB returned first
    rows = [_row("Grab", "remastered"), _row("Grab")]
    with pytest.raises(AssertionError, match="no 'legacy' page"):
        _pick_best_ability(rows, "legacy")
