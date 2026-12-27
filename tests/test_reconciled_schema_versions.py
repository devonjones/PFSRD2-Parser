"""creature 1.5 and hazard 1.1: a record reconciled from both sources carries
aonid and corpus; at 1.4 / 1.0 a record carries exactly one (docs/source-layers.md
in the superrepo, section 3). copy_schema.sh writes one file per version."""

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path

import jsonschema
import pytest
from jsonschema.exceptions import ValidationError

from pfsrd2.schema import validate_against_schema

TESTS = Path(__file__).parent
ROOT = TESTS.parent
CITATION = {"book": "PZO2102", "page": 56, "printing": "unknown"}
TYPES = {
    "creature": ("creature_phantasmal_minion.json", 1.4, 1.5),
    "hazard": ("hazard_cave_in.json", 1.0, 1.1),
}


def _record(kind, version, ids):
    rec = json.loads((TESTS / "fixtures" / TYPES[kind][0]).read_text())
    aonid = rec.pop("aonid")
    if "aonid" in ids:
        rec["aonid"] = aonid
    if "corpus" in ids:
        rec["corpus"] = copy.deepcopy(CITATION)
    rec["schema_version"] = version
    return rec


@pytest.mark.parametrize("kind", sorted(TYPES))
@pytest.mark.parametrize(
    "new, ids, ok",
    [
        (False, ["aonid"], True),
        (False, ["corpus"], True),
        (False, ["aonid", "corpus"], False),
        (False, [], False),
        (True, ["aonid", "corpus"], True),
        (True, ["aonid"], True),
        (True, ["corpus"], True),
        (True, [], False),
    ],
)
def test_each_version_has_its_own_id_rule(kind, new, ids, ok):
    rec = _record(kind, TYPES[kind][2 if new else 1], ids)
    if ok:
        validate_against_schema(rec, f"{kind}.schema.json")
    else:
        with pytest.raises(ValidationError):
            validate_against_schema(rec, f"{kind}.schema.json")


@pytest.mark.parametrize("kind", sorted(TYPES))
def test_an_unknown_version_fails(kind):
    rec = _record(kind, 9.9, ["aonid"])
    with pytest.raises(ValidationError):
        validate_against_schema(rec, f"{kind}.schema.json")


def _copy_schemas(tmp_path, names, unpublished=None):
    (tmp_path / "bin").mkdir()
    script = (ROOT / "bin" / "copy_schema.sh").read_text()
    if unpublished is not None:
        assert 'UNPUBLISHED=" "' in script
        script = script.replace('UNPUBLISHED=" "', f'UNPUBLISHED="{unpublished}"')
    (tmp_path / "bin" / "copy_schema.sh").write_text(script)
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "bin" / "dir.conf").write_text(f"export PF2_DATA_DIR={data}\n")
    shutil.copytree(ROOT / "pfsrd2" / "schema", tmp_path / "pfsrd2" / "schema")
    for name in names:
        proc = subprocess.run(
            ["bash", str(tmp_path / "bin" / "copy_schema.sh"), name], capture_output=True
        )
        assert proc.returncode == 0, proc.stderr
    return data


def test_copy_schema_publishes_every_version(tmp_path):
    data = _copy_schemas(tmp_path, ["creature", "hazard"])
    assert sorted(os.listdir(data)) == [
        "creature.schema.1.4.json",
        "creature.schema.1.5.json",
        "hazard.schema.1.0.json",
        "hazard.schema.1.1.json",
    ]


def test_copy_schema_holds_back_a_listed_version(tmp_path):
    data = _copy_schemas(tmp_path, ["creature"], unpublished=" creature:1.5 ")
    assert os.listdir(data) == ["creature.schema.1.4.json"]


def test_copy_schema_copies_a_one_version_schema_as_it_is(tmp_path):
    data = _copy_schemas(tmp_path, ["spell", "blog_image"])
    for name, version in (("spell", "1.0"), ("blog_image", "1.0")):
        published = (data / f"{name}.schema.{version}.json").read_bytes()
        assert published == (ROOT / "pfsrd2" / "schema" / f"{name}.schema.json").read_bytes()


def test_copy_schema_holds_back_an_unreleased_one_version_schema(tmp_path):
    data = _copy_schemas(tmp_path, ["spell"], unpublished=" spell:1.0 ")
    assert os.listdir(data) == []


def test_copy_schema_fails_on_a_schema_without_versions(tmp_path):
    _copy_schemas(tmp_path, [])
    (tmp_path / "pfsrd2" / "schema" / "empty.schema.json").write_text('{"properties": {}}')
    proc = subprocess.run(
        ["bash", str(tmp_path / "bin" / "copy_schema.sh"), "empty"], capture_output=True
    )
    assert proc.returncode == 1 and b"No schema_version" in proc.stdout


def test_copy_schema_fails_when_a_version_cannot_be_written(tmp_path):
    data = _copy_schemas(tmp_path, [], unpublished="")
    data.chmod(0o500)
    try:
        script = tmp_path / "bin" / "copy_schema.sh"
        proc = subprocess.run(["bash", str(script), "creature"], capture_output=True, text=True)
    finally:
        data.chmod(0o700)
    assert proc.returncode == 1 and "Schema copied" not in proc.stdout


@pytest.mark.parametrize("kind", sorted(TYPES))
def test_each_published_file_takes_only_its_own_version(tmp_path, kind):
    _, old, new = TYPES[kind]
    data = _copy_schemas(tmp_path, [kind], unpublished="")
    old_file = json.loads((data / f"{kind}.schema.{old}.json").read_text())
    new_file = json.loads((data / f"{kind}.schema.{new}.json").read_text())
    jsonschema.validate(_record(kind, old, ["aonid"]), old_file)
    jsonschema.validate(_record(kind, new, ["aonid", "corpus"]), new_file)
    with pytest.raises(ValidationError):
        jsonschema.validate(_record(kind, new, ["aonid", "corpus"]), old_file)
    with pytest.raises(ValidationError):
        jsonschema.validate(_record(kind, old, ["aonid"]), new_file)
