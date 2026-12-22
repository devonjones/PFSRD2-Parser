"""game_id_aliases.json: corpus pairs regenerate; aon_id_changed entries are permanent."""

import json
import os

import pytest

from pfsrd2.corpus_aliases import aon_records, corpus_aliases, merge
from universal.files import load_game_id_aliases, vanished_game_ids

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


def test_a_missing_alias_file_is_no_aliases(tmp_path):
    assert load_game_id_aliases(str(tmp_path / "none.json")) == []


def _check(*args):
    import runpy
    import sys

    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_check_game_ids")
    saved = sys.argv
    sys.argv = [script, *args]
    try:
        with pytest.raises(SystemExit) as done:
            runpy.run_path(script, run_name="__main__")
    finally:
        sys.argv = saved
    return done.value.code


def test_the_run_gate_fails_on_a_vanished_id_and_passes_when_aliased(tmp_path):
    data = tmp_path / "monsters"
    data.mkdir()
    (data / "a.json").write_text(json.dumps({"game-id": "kept", "aonid": 1}))
    (data / "b.json").write_text(json.dumps({"game-id": "old", "aonid": 2}))
    before, aliases = tmp_path / "before", tmp_path / "aliases.json"
    assert _check("--save", str(before), str(data)) == 0
    (data / "b.json").write_text(json.dumps({"game-id": "new", "aonid": 2}))  # a rename
    assert _check("--before", str(before), "--aliases", str(aliases), str(data)) == 1
    aliases.write_text(json.dumps([{"alias": "old", "game-id": "new", "reason": "aon_id_changed"}]))
    assert _check("--before", str(before), "--aliases", str(aliases), str(data)) == 0


def test_aon_records_skip_corpus_written_records(tmp_path):
    (tmp_path / "monsters" / "book").mkdir(parents=True)
    aon = {"aonid": 7, "game-id": "a" * 32, "name": "Wolf"}
    corpus = {"corpus": {"book": "PZO1"}, "game-id": "b" * 32, "name": "Mire Lurker"}
    (tmp_path / "monsters" / "book" / "wolf.json").write_text(json.dumps(aon))
    (tmp_path / "monsters" / "book" / "mire_lurker.json").write_text(json.dumps(corpus))
    (tmp_path / "npcs" / "book").mkdir(parents=True)
    npc = {"aonid": 8, "game-id": "d" * 32, "name": "Guard"}
    (tmp_path / "npcs" / "book" / "guard.json").write_text(json.dumps(npc))
    assert aon_records(str(tmp_path)) == {7: ("a" * 32, "Wolf"), 8: ("d" * 32, "Guard")}
    (tmp_path / "monsters" / "book" / "neither.json").write_text(
        json.dumps({"game-id": "c" * 32, "name": "X"})
    )
    with pytest.raises(KeyError, match="aonid"):  # neither AoN's nor the book's
        aon_records(str(tmp_path))
