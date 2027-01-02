"""Every creature carries game-id md5("{source}: {page}: {name}") (odnx)."""

import json
import runpy
import sys
from hashlib import md5
from pathlib import Path

from universal.files import duplicate_game_ids
from universal.universal import game_id_pass


def test_game_id_is_the_standard_hash_of_the_first_source():
    struct = {"name": "Great Cyclops", "sources": [{"name": "Monster Core", "page": 71}]}
    game_id_pass(struct)
    assert struct["game-id"] == md5(b"Monster Core: 71: Great Cyclops").hexdigest()


def _write(tmp_path, name, **obj):
    path = tmp_path / name
    path.write_text(json.dumps(obj))
    return str(path)


def test_a_reprint_written_twice_is_not_a_duplicate(tmp_path):
    a = _write(tmp_path, "a.json", **{"game-id": "x", "aonid": 4000})
    b = _write(tmp_path, "b.json", **{"game-id": "x", "aonid": 4000})
    assert duplicate_game_ids([a, b]) == ({}, [])


def test_two_objects_sharing_a_game_id_are_reported(tmp_path):
    a = _write(tmp_path, "a.json", **{"game-id": "x", "aonid": 1})
    b = _write(tmp_path, "b.json", **{"game-id": "x", "corpus": {"book": "PZO2102", "page": 1}})
    dupes, _ = duplicate_game_ids([a, b])
    (ids,) = dupes.values()
    assert len(ids) == 2


def test_a_corpus_reprint_written_twice_is_not_a_duplicate(tmp_path):
    a = _write(tmp_path, "a.json", **{"game-id": "x", "corpus": {"book": "PZO2102", "page": 1}})
    b = _write(tmp_path, "b.json", **{"game-id": "x", "corpus": {"page": 1, "book": "PZO2102"}})
    assert duplicate_game_ids([a, b]) == ({}, [])


def test_two_corpus_records_sharing_a_game_id_are_reported(tmp_path):
    a = _write(tmp_path, "a.json", **{"game-id": "x", "corpus": {"book": "PZO2102", "page": 1}})
    b = _write(tmp_path, "b.json", **{"game-id": "x", "corpus": {"book": "PZO2102", "page": 2}})
    dupes, _ = duplicate_game_ids([a, b])
    (ids,) = dupes.values()
    assert len(ids) == 2


def test_a_hand_made_record_with_neither_aonid_nor_corpus_passes(tmp_path):
    a = _write(tmp_path, "a.json", **{"game-id": "x"})
    assert duplicate_game_ids([a]) == ({}, [])


def test_two_hand_made_records_sharing_a_game_id_are_reported(tmp_path):
    a = _write(tmp_path, "a.json", **{"game-id": "x"})
    b = _write(tmp_path, "b.json", **{"game-id": "x"})
    dupes, _ = duplicate_game_ids([a, b])
    (ids,) = dupes.values()
    assert ids == {a, b}


def test_a_file_without_a_game_id_is_reported_not_raised(tmp_path):
    a = _write(tmp_path, "a.json", aonid=1)
    assert duplicate_game_ids([a]) == ({}, [a])


def _check(capsys, *dirs):
    script = Path(__file__).resolve().parent.parent / "bin" / "pf2_check_game_ids"
    main = runpy.run_path(str(script))["main"]
    argv = sys.argv
    sys.argv = ["pf2_check_game_ids", *map(str, dirs)]
    try:
        code = main()
    finally:
        sys.argv = argv
    return code, capsys.readouterr().err


def test_the_check_passes_clean_output(tmp_path, capsys):
    _write(tmp_path, "a.json", **{"game-id": "x", "aonid": 1})
    assert _check(capsys, tmp_path) == (0, "")


def test_the_check_fails_on_a_duplicate(tmp_path, capsys):
    _write(tmp_path, "a.json", **{"game-id": "x", "aonid": 1})
    _write(tmp_path, "b.json", **{"game-id": "x", "aonid": 2})
    code, err = _check(capsys, tmp_path)
    assert code == 1
    assert "duplicate game-id x" in err
