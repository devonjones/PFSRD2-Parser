"""game_id_aliases.json: corpus pairs regenerate; aon_id_changed entries are permanent."""

import json
import os

import pytest

import pfsrd2.corpus_aliases as ca
from pfsrd2.corpus_aliases import (
    PERMANENT,
    corpus_aliases,
    generate,
    is_miss,
    merge,
    published,
    wave_books,
)
from pfsrd2.entry_ids import alias_keys
from universal.files import load_game_id_aliases, vanished_game_ids

_AON = {3308: ("monsters", "aon-id", "Heliocoprion")}


def _entry(name, aon=3308, reason="aon_typo"):
    return {"book": "PZO12005", "creature": name, "aon": aon, "reason": reason, "evidence": "x"}


def test_an_explained_miss_becomes_a_pair():
    (pair,) = corpus_aliases(
        {("PZO12005", "Helicoprion"): "corpus-id"}, [_entry("Helicoprion")], _AON
    )
    assert (pair["alias"], pair["game-id"], pair["reason"]) == ("corpus-id", "aon-id", "aon_typo")


def test_a_pair_has_the_type_the_entry_id_map_needs():
    aon = {**_AON, 9: ("npcs", "guard-id", "Guard")}
    misses = {("PZO12005", "Helicoprion"): "corpus-1", ("PZO12005", "Gaurd"): "corpus-2"}
    pairs = corpus_aliases(misses, [_entry("Helicoprion"), _entry("Gaurd", 9)], aon)
    assert {alias_keys(p) for p in pairs} == {
        (("monsters", "corpus-1"), ("monsters", "aon-id")),
        (("monsters", "corpus-2"), ("npcs", "guard-id")),  # the converter writes to monsters/
    }
    assert "old_type" not in pairs[1]  # Helicoprion: same type


def test_a_creature_not_on_aon_has_no_pair():
    misses = {("PZO12005", "Helicoprion"): "corpus-id"}
    assert corpus_aliases(misses, [_entry("Helicoprion", None, "not_on_aon")], _AON) == []


def test_a_combined_block_has_no_pair():
    # Jaleen And Rhovo: one printed block, two AoN records; no single alias fits
    misses = {("PZO12005", "Jaleen And Rhovo"): "corpus-id"}
    entry = _entry("Jaleen And Rhovo", None, "combined_block")
    assert corpus_aliases(misses, [entry], _AON) == []


def test_an_unexplained_miss_fails():
    with pytest.raises(AssertionError, match="no identity.unmatched"):
        corpus_aliases({("PZO12005", "Helicoprion"): "corpus-id"}, [], _AON)


def test_an_entry_that_now_matches_fails_so_it_gets_removed():
    with pytest.raises(AssertionError, match="no longer a miss"):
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


def _sb(level):
    return {"creature_type": {"level": level}}


def test_published_splits_aon_and_corpus_records(tmp_path):
    (tmp_path / "monsters" / "book").mkdir(parents=True)
    aon = {"aonid": 7, "game-id": "a" * 32, "name": "Wolf", "stat_block": _sb(1)}
    corpus = {"corpus": {"book": "PZO1"}, "game-id": "b" * 32, "name": "Mire Lurker"}
    (tmp_path / "monsters" / "book" / "wolf.json").write_text(json.dumps(aon))
    (tmp_path / "monsters" / "book" / "mire_lurker.json").write_text(json.dumps(corpus))
    (tmp_path / "npcs" / "book").mkdir(parents=True)
    npc = {"aonid": 8, "game-id": "d" * 32, "name": "Guard", "stat_block": _sb(-1)}
    (tmp_path / "npcs" / "book" / "guard.json").write_text(json.dumps(npc))
    assert published(str(tmp_path)) == (
        {7: ("monsters", "a" * 32, "Wolf"), 8: ("npcs", "d" * 32, "Guard")},
        {"b" * 32},
        {("wolf", 1), ("guard", -1)},
    )
    (tmp_path / "monsters" / "book" / "neither.json").write_text(
        json.dumps({"game-id": "c" * 32, "name": "X"})
    )
    with pytest.raises(KeyError, match="aonid"):  # neither AoN's nor the book's
        published(str(tmp_path))


_SETS = {
    "ids": {"aon"},
    "permanent": {"renamed"},
    "corpus_ids": {"corpus"},
    "aon_name_levels": {("wolf", 1)},
}


def _miss(gid, level=1, entry=None, name="Wolf", twin=None):
    return is_miss(gid, name, level, entry, twin, **_SETS)


def test_a_block_with_an_aon_twin_is_not_a_miss_unless_it_has_an_entry():
    twin = {"game-id": "aon-enforcer"}  # "ENFORCERS (2)": convert_book keeps AoN's record
    assert not _miss("other", name="Enforcers", twin=twin)
    # Shredskins: the entry's alias is published, so the entry is not stale
    assert _miss("other", name="Shredskins", twin=twin, entry={"reason": "aon_title"})
    # a failed match (a str) is no twin: convert_book fails the block instead
    assert _miss("other", name="Enforcers", twin="matches AoN x at level 2, printed 1")


def test_an_aon_id_or_a_permanent_alias_key_is_not_a_miss():
    assert not _miss("aon")
    assert not _miss("renamed")


def test_a_published_corpus_record_is_not_a_miss_unless_its_entry_is_not_on_aon():
    assert not _miss("corpus")
    assert _miss("corpus", entry={"reason": "not_on_aon"})  # Verdure's Moonflower: still holds
    assert _miss("corpus", entry={"reason": "combined_block"})
    assert not _miss("corpus", entry={"reason": "reprint_override"})  # so the entry reads stale


def test_a_same_name_same_level_reprint_is_not_a_miss():
    assert not _miss("other")
    assert not _miss("other", name="Wolf (Pack Leader)")  # identity rules apply to the name


def test_a_same_name_reprint_at_another_level_is_a_miss():
    assert _miss("other", level=2)  # "Skeleton", "Zombie": a name alone is not the creature


def test_a_block_with_no_aon_name_is_a_miss():
    assert _miss("other", name="Sir Truke")


def test_a_reprint_with_an_entry_stays_a_miss_so_the_entry_is_not_stale():
    assert _miss("other", entry={"reason": "reprint_override"})  # Boggard Scout


def test_only_books_on_aon_get_aliases(tmp_path):
    rows = [("PZO1", "bestiary"), ("PZO2", "not on AoN"), ("PZO3", "not in pfsrd2-data sources")]
    for code, _ in rows:
        (tmp_path / code).mkdir()
        (tmp_path / code / f"{code}.md").write_text("")
    tsv = "".join(f"{code}\t{src}\n" for code, src in rows)
    (tmp_path / "printings.tsv").write_text("code\taon_source\n" + tsv)
    assert wave_books(str(tmp_path)) == ["PZO1"]  # neither sentinel has AoN ids to alias (9qvq)


def test_a_book_that_fails_stops_the_aliases_run_by_name(tmp_path):
    (tmp_path / "PZO1").mkdir()
    (tmp_path / "PZO1" / "PZO1.md").write_text("")
    (tmp_path / "printings.tsv").write_text("code\taon_source\nPZO1\tno_such_source\n")
    (tmp_path / "data" / "monsters").mkdir(parents=True)
    with pytest.raises(RuntimeError, match=r"^PZO1: FileNotFoundError: .*no_such_source\.json"):
        generate(str(tmp_path), str(tmp_path / "data"), {"entries": []}, [])


@pytest.mark.parametrize("twin, miss", [({"game-id": "aon-enforcer"}, False), (None, True)])
def test_generate_gives_is_miss_each_blocks_twin(tmp_path, monkeypatch, twin, miss):
    (tmp_path / "monsters").mkdir()
    monkeypatch.setattr(ca, "wave_books", lambda _: ["PZO1"])
    monkeypatch.setattr(ca, "corpus_game_ids", lambda *_: [("Enforcers", 10, 1, "book-e", twin)])
    if miss:
        with pytest.raises(AssertionError, match=r"\('PZO1', 'Enforcers'\)"):
            generate(str(tmp_path), str(tmp_path), {"entries": []}, [])
    else:
        assert generate(str(tmp_path), str(tmp_path), {"entries": []}, []) == []


def test_generate_counts_only_real_misses(tmp_path, monkeypatch):
    def rec(name, gid, level=1, **extra):
        return {"game-id": gid, "name": name, "stat_block": _sb(level), "sources": [], **extra}

    (tmp_path / "monsters").mkdir()
    records = {
        "wolf": rec("Wolf", "aon-wolf", aonid=1),
        "boar": rec("Boar", "aon-boar", aonid=2),
        "lurker": rec("Mire Lurker", "corpus-lurker", corpus={"book": "PZO1"}),
    }
    for slug, r in records.items():
        (tmp_path / "monsters" / f"{slug}.json").write_text(json.dumps(r))
    blocks = [
        ("Fang", 9, "aon-wolf"),  # AoN's own id, under another name
        ("Renamed", 1, "old-id"),  # a permanent alias key
        ("Mire Lurker", 1, "corpus-lurker"),  # published corpus record
        ("Wolf", 1, "book-wolf"),  # same-name, same-level reprint
        ("Boar", 3, "book-boar"),  # same name, other level: a miss
        ("Sir Truke", 2, "book-truke"),  # no AoN name: a miss
    ]
    monkeypatch.setattr(ca, "wave_books", lambda _: ["PZO1"])
    monkeypatch.setattr(
        ca, "corpus_game_ids", lambda *_: [(n, 10, lvl, gid, None) for n, lvl, gid in blocks]
    )
    existing = [
        {"alias": "old-id", "game-id": "aon-wolf", "reason": PERMANENT},
        {"alias": "book-truke", "game-id": "aon-wolf", "reason": "aon_typo"},  # regenerated
    ]
    with pytest.raises(AssertionError) as err:
        generate(str(tmp_path), str(tmp_path), {"entries": []}, existing)
    assert "[('PZO1', 'Boar'), ('PZO1', 'Sir Truke')]" in str(err.value)
    # an entry explains a miss, even one that reads as a reprint (Boggard
    # Scout); an entry of another field does not count
    unmatched = {"book": "PZO1", "field": "identity.unmatched"}
    ledger = {
        "entries": [
            _entry("Boar", 2, "aon_typo") | unmatched,
            _entry("Sir Truke", None, "not_on_aon") | unmatched,
            _entry("Wolf", 1, "reprint_override") | unmatched,
            _entry("Mire Lurker", 1, "x") | {"book": "PZO1", "field": "identity.name"},
        ]
    }
    pairs = generate(str(tmp_path), str(tmp_path), ledger, existing)
    assert [(p["alias"], p["game-id"]) for p in pairs] == [
        ("old-id", "aon-wolf"),
        ("book-boar", "aon-boar"),
        ("book-wolf", "aon-wolf"),
    ]
