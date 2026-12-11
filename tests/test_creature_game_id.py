"""Every creature carries game-id md5("{source}: {page}: {name}") (odnx)."""

import json
from hashlib import md5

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
    assert duplicate_game_ids([a, b]) == {}


def test_two_objects_sharing_a_game_id_are_reported(tmp_path):
    a = _write(tmp_path, "a.json", **{"game-id": "x", "aonid": 1})
    b = _write(tmp_path, "b.json", **{"game-id": "x", "corpus": {"book": "PZO2102", "page": 1}})
    (ids,) = duplicate_game_ids([a, b]).values()
    assert len(ids) == 2
