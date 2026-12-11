"""game_id_aliases.json: corpus pairs regenerate; aon_id_changed entries are permanent."""

import pytest

from pfsrd2.corpus_aliases import corpus_aliases, merge
from universal.files import vanished_game_ids

_AON = {3308: ("aon-id", "Heliocoprion")}


def _entry(name, aon=3308, reason="aon_typo"):
    return {"book": "PZO12005", "creature": name, "aon": aon, "reason": reason, "evidence": "x"}


def test_an_explained_miss_becomes_a_pair():
    (pair,) = corpus_aliases(
        {("PZO12005", "Helicoprion"): "corpus-id"}, [_entry("Helicoprion")], _AON
    )
    assert (pair["alias"], pair["game-id"], pair["reason"]) == ("corpus-id", "aon-id", "aon_typo")


def test_a_creature_not_on_aon_has_no_pair():
    misses = {("PZO12005", "Helicoprion"): "corpus-id"}
    assert corpus_aliases(misses, [_entry("Helicoprion", None, "not_on_aon")], _AON) == []


def test_an_unexplained_miss_fails():
    with pytest.raises(AssertionError, match="no identity.unmatched"):
        corpus_aliases({("PZO12005", "Helicoprion"): "corpus-id"}, [], _AON)


def test_an_entry_that_now_matches_fails_so_it_gets_removed():
    with pytest.raises(AssertionError, match="now match AoN"):
        corpus_aliases({}, [_entry("Helicoprion")], _AON)


def test_regenerating_keeps_aon_id_changed_entries_and_drops_old_corpus_pairs():
    permanent = {"alias": "old-aon", "game-id": "new-aon", "reason": "aon_id_changed"}
    stale = {"alias": "corpus-id", "game-id": "old-aon", "reason": "aon_typo"}
    fresh = {"alias": "corpus-2", "game-id": "x", "reason": "corpus_extraction"}
    assert merge([permanent, stale], [fresh]) == [permanent, fresh]


def test_an_id_that_vanishes_without_an_alias_is_reported():
    aliases = [{"alias": "renamed", "game-id": "new", "reason": "aon_id_changed"}]
    assert vanished_game_ids({"kept", "renamed", "lost"}, {"kept", "new"}, aliases) == ["lost"]
