"""pf2_relicense carries a reparse's licence over, and nothing else (vzq2)."""

import json

from pfsrd2.relicense import KEPT, relicense

_ORC = {"license": "Open RPG Creative license", "name": "ORC Notice"}
_OGL = {"license": "OPEN GAME LICENSE Version 1.0a", "name": "OGL"}


def _trees(tmp_path, path, old, new):
    for tree, record in (("data", old), ("reparse", new)):
        f = tmp_path / tree / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(record, indent=2, sort_keys=True))
    return str(tmp_path / "data"), str(tmp_path / "reparse")


def test_only_the_license_is_carried_over(tmp_path):
    path = "feats/rusthenge/x.json"
    data, reparse = _trees(
        tmp_path,
        path,
        {"name": "X", "text": "old", "license": _ORC},
        {"name": "X", "text": "new", "license": _OGL},
    )
    assert relicense(data, reparse, [path]) == {path: (_ORC["license"], _OGL["license"])}
    assert (
        json.loads((tmp_path / "data" / path).read_text())["license"] == _ORC
    )  # not without write
    relicense(data, reparse, [path], write=True)
    assert json.loads((tmp_path / "data" / path).read_text()) == {
        "name": "X",
        "text": "old",
        "license": _OGL,
    }


def test_an_unchanged_license_is_not_reported(tmp_path):
    path = "feats/rusthenge/x.json"
    data, reparse = _trees(tmp_path, path, {"license": _OGL}, {"license": _OGL})
    assert relicense(data, reparse, [path], write=True) == {}


def test_the_54_treasure_vault_and_dark_archive_records_never_flip(tmp_path):
    assert len(KEPT) == 54
    path = "feats/treasure_vault/bear_hug.json"
    assert path in KEPT
    data, reparse = _trees(tmp_path, path, {"license": _ORC}, {"license": _OGL})
    assert relicense(data, reparse, [path], write=True) == {}
    assert json.loads((tmp_path / "data" / path).read_text())["license"] == _ORC
