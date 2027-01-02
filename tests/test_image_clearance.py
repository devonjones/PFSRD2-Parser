"""The clearance index on invented posts, and the committed verdicts and index against each other."""

import copy
import json
import os
import runpy
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

import pfsrd2.data
from pfsrd2 import creatures, image_clearance, monster_family
from pfsrd2.data import get_data
from pfsrd2.image_clearance import build_index, cleared, copy_images, original_file, run
from pfsrd2.schema import get_schema, validate_against_schema
from universal import universal
from universal.universal import image_clearance_pass, remove_uncleared_images

POST = {"type": "blog_post", "name": "New Monsters", "url": "https://x/new", "date": "2024-05-01"}


def _verdict(sha, original, same_art=True, kind="alone"):
    return {"sha256": sha, "original": original, "same_art": same_art, "kind": kind}


def _sidecar(data_dir, slug, sha, date):
    folder = data_dir / "blog_images" / date[:4] / slug
    folder.mkdir(parents=True, exist_ok=True)
    provenance = {"post_url": f"https://x/{slug}", "post_title": slug.title(), "post_date": date}
    (folder / f"{sha}.json").write_text(json.dumps({"sha256": sha, "provenance": provenance}))


def test_only_the_same_art_in_a_kind_that_counts_clears():
    verdicts = [
        _verdict("a", "Monsters/Ogre.png"),
        _verdict("b", "Monsters/Ogre.png"),
        _verdict("c", "Monsters/Ogre.png", kind="photo"),
        _verdict("a", "Monsters/Photo.png", kind="photo"),
        _verdict("a", "Monsters/Cover.png", kind="cover"),
        _verdict("a", "Monsters/Reused.png", same_art=False),
    ]
    assert cleared(verdicts) == {"Monsters/Ogre.png": {"a", "b"}}


@pytest.mark.parametrize("field, value", [("kind", "alonee"), ("same_art", "false")])
def test_a_misspelt_verdict_fails(field, value):
    with pytest.raises(AssertionError, match=value):
        cleared([{**_verdict("a", "Monsters/Ogre.png"), field: value}])


def test_the_index_lists_each_post_once_oldest_first(tmp_path):
    _sidecar(tmp_path, "late", "a", "2024-05-01T17:00:00Z")
    _sidecar(tmp_path, "early", "a", "2020-01-02T17:00:00Z")
    _sidecar(tmp_path, "early", "b", "2020-01-02T17:00:00Z")
    verdicts = [_verdict("a", "Monsters/Ogre.png"), _verdict("b", "Monsters/Ogre.png")]
    assert build_index(verdicts, str(tmp_path)) == {
        "Monsters/Ogre.png": [
            {"type": "blog_post", "name": "Early", "url": "https://x/early", "date": "2020-01-02"},
            {"type": "blog_post", "name": "Late", "url": "https://x/late", "date": "2024-05-01"},
        ]
    }


def test_a_verdict_on_an_image_with_no_sidecar_fails(tmp_path):
    with pytest.raises(AssertionError, match="Monsters/Ogre.png: no blog_images sidecar"):
        build_index([_verdict("a", "Monsters/Ogre.png")], str(tmp_path))


@pytest.fixture
def web(tmp_path):
    folder = tmp_path / "web" / "Images" / "Monsters"
    folder.mkdir(parents=True)
    (folder / "Ogre.png").write_bytes(b"ogre")
    (folder / "Images.Monsters.Troll.webp").write_bytes(b"troll")
    return tmp_path / "web"


def test_original_file_finds_either_stored_name_and_fails_on_none_or_both(web):
    images = str(web / "Images")
    assert original_file(images, "Monsters/Ogre.png").endswith("Monsters/Ogre.png")
    assert original_file(images, "Monsters/Troll.webp").endswith("Images.Monsters.Troll.webp")
    with pytest.raises(AssertionError, match="Monsters/Wyrm.png: expected one"):
        original_file(images, "Monsters/Wyrm.png")
    (web / "Images" / "Monsters" / "Troll.webp").write_bytes(b"another")
    with pytest.raises(AssertionError, match="Monsters/Troll.webp: expected one"):
        original_file(images, "Monsters/Troll.webp")


def test_copy_images_updates_what_differs_and_removes_nothing(web, tmp_path):
    images = tmp_path / "data" / "images" / "Monsters"
    images.mkdir(parents=True)
    (images / "Ogre.png").write_bytes(b"old")
    (images / "Uncleared.png").write_bytes(b"stays")
    index = {"Monsters/Ogre.png": [], "Monsters/Troll.webp": []}
    args = (index, str(web / "Images"), str(tmp_path / "data"))
    assert copy_images(*args) == list(index)
    held = {p.name: p.read_bytes() for p in images.iterdir()}
    assert held == {"Ogre.png": b"ogre", "Troll.webp": b"troll", "Uncleared.png": b"stays"}
    assert copy_images(*args) == []


def test_copy_images_copies_nothing_when_an_original_is_missing(web, tmp_path):
    index = {"Monsters/Ogre.png": [], "Monsters/Wyrm.png": []}
    with pytest.raises(AssertionError):
        copy_images(index, str(web / "Images"), str(tmp_path / "data"))
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("name", ["Ogre.png", "Images.NPCs.Ogre.png"])
def test_copy_images_fails_on_a_namesake_in_the_same_parsers_folders(web, tmp_path, name):
    args = ({"Monsters/Ogre.png": []}, str(web / "Images"), str(tmp_path / "data"))
    for folder, stored in (("Deities", "Ogre.png"), ("NPCs", name)):
        (web / "Images" / folder).mkdir()
        (web / "Images" / folder / stored).write_bytes(b"another ogre")
        if folder == "Deities":  # no parser reads both
            assert copy_images(*args) == ["Monsters/Ogre.png"]
    with pytest.raises(AssertionError, match="Monsters/Ogre.png: another image has its name"):
        copy_images(*args)


@pytest.fixture
def script(monkeypatch):
    """Run bin/pf2_image_clearance with these arguments; returns what it passed to run."""
    monkeypatch.setenv("PF2_DATA_DIR", "env_data")
    monkeypatch.setenv("PF2_WEB_DIR", "env_web")
    path = Path(__file__).parents[1] / "bin" / "pf2_image_clearance"

    def main(*argv):
        calls = []
        monkeypatch.setattr(image_clearance, "run", lambda *args: calls.append(args))
        monkeypatch.setattr(sys, "argv", [str(path), *argv])
        runpy.run_path(str(path), run_name="__main__")
        return calls

    return main


@pytest.mark.parametrize(
    "argv, dirs",
    [
        ((), ("env_data", "env_web")),
        (("data",), ("data", "env_web")),
        (("data", "web"), ("data", "web")),
    ],
)
def test_the_script_takes_its_directories_from_argv_then_the_environment(script, argv, dirs):
    index = os.path.join(os.path.dirname(pfsrd2.data.__file__), "image_clearance.json")
    assert script(*argv) == [(*dirs, index)]


@pytest.mark.parametrize("argv", [("--help",), ("-h",), ("a", "b", "c")])
def test_the_script_prints_its_usage(script, argv):
    with pytest.raises(SystemExit, match="usage: pf2_image_clearance"):
        script(*argv)


def test_run_writes_the_index_and_copies(web, tmp_path, monkeypatch):
    data = tmp_path / "data"
    _sidecar(data, "early", "a", "2020-01-02T17:00:00Z")
    monkeypatch.setattr(
        image_clearance, "get_data", lambda name: [_verdict("a", "Monsters/Ogre.png")]
    )
    log = []
    run(str(data), str(web), str(tmp_path / "index.json"), log=log.append)
    assert list(json.loads((tmp_path / "index.json").read_text())) == ["Monsters/Ogre.png"]
    assert (data / "images" / "Monsters" / "Ogre.png").read_bytes() == b"ogre"
    assert log == ["1 images cleared, 1 copied", "  Monsters/Ogre.png"]


def test_run_leaves_the_index_alone_when_the_copy_fails(web, tmp_path, monkeypatch):
    _sidecar(tmp_path / "data", "early", "a", "2020-01-02T17:00:00Z")
    verdicts = [_verdict("a", "Monsters/Wyrm.png")]
    monkeypatch.setattr(image_clearance, "get_data", lambda name: verdicts)
    with pytest.raises(AssertionError, match="Monsters/Wyrm.png: expected one"):
        run(str(tmp_path / "data"), str(web), str(tmp_path / "index.json"))
    assert not (tmp_path / "index.json").exists()


def test_the_committed_index_is_what_the_committed_verdicts_clear():
    index = get_data("image_clearance.json")
    assert list(index) == sorted(cleared(get_data(image_clearance.VERDICTS_FILE)))


def test_the_committed_verdicts_are_one_per_pair_over_the_cutoff():
    verdicts = get_data(image_clearance.VERDICTS_FILE)
    pairs = [(v["original"], v["sha256"]) for v in verdicts]
    assert pairs == sorted(set(pairs))
    for v in verdicts:
        assert v["inliers"] >= 20, v
        folder, name = v["original"].split("/")
        assert not name.startswith("Images."), v


def test_one_blog_image_is_one_kind():
    kinds = {}
    for v in get_data(image_clearance.VERDICTS_FILE):
        assert kinds.setdefault(v["sha256"], v["kind"]) == v["kind"], v


@pytest.mark.parametrize(
    "original, cleared_by_another_image",
    [
        ("Classes/Iconic_Mios.png", True),  # b736c1c7 reuses only the lantern
        ("Monsters/Sedacthy_Scout.webp", False),  # reuses the head and shoulder
    ],
)
def test_reused_paint_is_recorded_and_does_not_clear(original, cleared_by_another_image):
    reused = [
        v
        for v in get_data(image_clearance.VERDICTS_FILE)
        if v["original"] == original and not v["same_art"]
    ]
    assert len(reused) == 1
    assert (original in get_data("image_clearance.json")) == cleared_by_another_image


@pytest.fixture
def index(monkeypatch):
    index = {
        "Monsters/Ogre.png": [POST],
        "Deities/Treerazer.webp": [POST],
        "Treasure/Reaper\u2019s_Shadow.webp": [POST],
    }
    monkeypatch.setattr(universal, "_IMAGE_CLEARANCE", index)
    return index


def _image(name):
    return {"type": "image", "name": "x", "image": name}


def test_the_pass_marks_cleared_images_at_any_depth(index):
    family = {"family": {"image": _image("Ogre.png")}}
    struct = {"stat_block": {"image": _image("Ogre.png"), "types": [family]}}
    image_clearance_pass(struct, "monster_family")
    expected = {**_image("Ogre.png"), "blog_clearance": {"type": "blog_clearance", "posts": [POST]}}
    assert struct["stat_block"]["image"] == expected
    assert family["family"]["image"] == expected
    struct["stat_block"]["image"]["blog_clearance"]["posts"][0]["name"] = "changed"
    assert index["Monsters/Ogre.png"][0]["name"] == "New Monsters"


def test_the_pass_decodes_a_quoted_name(index):
    image = _image("Reaper%E2%80%99s_Shadow.webp")
    image_clearance_pass(image, "equipment")
    assert image["blog_clearance"]["posts"] == [POST]


@pytest.mark.parametrize("name", ["Treerazer.webp", "Troll.png", "Sidebar_2_AdditionalLore.png"])
def test_the_pass_removes_an_image_from_another_folder_or_not_cleared(index, name):
    struct = {"stat_block": {"name": "Ogre", "image": _image(name)}}
    image_clearance_pass(struct, "creature")
    assert struct == {"stat_block": {"name": "Ogre"}}


def test_the_pass_removes_the_image_of_a_nested_section_and_keeps_the_section(index):
    sidebar = {"type": "section", "name": "Ogre Food", "text": "Meat.", "sidebar_type": "lore"}
    section = {"type": "section", "name": "Ogre", "sections": [sidebar]}
    struct = {"sections": [copy.deepcopy(section)]}
    struct["sections"][0]["sections"][0]["image"] = _image("Sidebar_2_AdditionalLore.png")
    image_clearance_pass(struct, "creature")
    assert struct == {"sections": [section]}


def test_a_list_keeps_only_its_cleared_images_and_goes_when_none_is_left(index):
    names = ["Troll.png", "Ogre.png", "Giant.png"]
    struct = {
        "some": {"images": [_image(name) for name in names]},
        "none": {"name": "Troll", "images": [_image("Troll.png"), _image("Giant.png")]},
    }
    image_clearance_pass(struct, "creature")
    (kept,) = struct["some"]["images"]
    assert kept["image"] == "Ogre.png" and kept["blog_clearance"]["posts"] == [POST]
    assert struct["none"] == {"name": "Troll"}


def test_a_published_record_keeps_its_cleared_images_as_they_are():
    # Troll.png is not in the index: what the record says counts
    cleared_image = {**_image("Troll.png"), "blog_clearance": {"type": "blog_clearance"}}
    record = {"b": [], "a": {"image": cleared_image, "sections": []}, "images": [cleared_image]}
    record["mixed"] = [{"name": "y"}]
    before = json.dumps(record)
    dirty = json.loads(before)
    dirty["a"]["sections"].append({"name": "x", "image": _image("Ogre.png")})
    dirty["images"].insert(0, _image("Ogre.png"))
    dirty["mixed"].append(_image("Ogre.png"))
    remove_uncleared_images(record)
    remove_uncleared_images(dirty)
    assert json.dumps(record) == before
    assert dirty["a"]["sections"].pop() == {"name": "x"}
    assert json.dumps(dirty) == before


@pytest.mark.parametrize("schema", ["action", "creature", "equipment", "plane"])
def test_no_parser_can_publish_an_uncleared_image(schema):
    struct = {"sections": [{"image": _image("Ogre.png")}]}
    with pytest.raises(AssertionError, match="Ogre.png has no blog_clearance"):
        validate_against_schema(struct, f"{schema}.schema.json")


def test_the_pass_fails_when_a_name_is_cleared_in_two_folders(index):
    index["NPCs/Ogre.png"] = [POST]
    with pytest.raises(AssertionError, match="more than one cleared image"):
        image_clearance_pass(_image("Ogre.png"), "creature")


def test_the_pass_loads_the_committed_index(monkeypatch):
    monkeypatch.setattr(universal, "_IMAGE_CLEARANCE", None)
    original, posts = next(
        (o, p) for o, p in get_data("image_clearance.json").items() if o.startswith("Monsters/")
    )
    image = _image(original.split("/")[1])
    image_clearance_pass(image, "creature")
    assert image["blog_clearance"]["posts"] == posts


@pytest.mark.parametrize(
    "module, function, args, parser",
    [
        (creatures, "_finish_creature", ({"name": "Ogre", "stat_block": {}},), "creature"),
        (
            monster_family,
            "_parse_monster_family",
            ("MonsterFamilies.aspx.ID_1.html",),
            "monster_family",
        ),
    ],
)
def test_the_parser_runs_the_pass_as_itself(monkeypatch, module, function, args, parser):
    # Every other call is stubbed: the real ones need the site and a store (CI has neither).
    calls = []
    function = getattr(module, function)
    for name in function.__code__.co_names:
        if callable(getattr(module, name, None)):
            monkeypatch.setattr(module, name, lambda *a, **k: defaultdict(dict))
    monkeypatch.setattr(module, "image_clearance_pass", lambda struct, p: calls.append(p))
    function(*args, SimpleNamespace(skip_schema=True, dryrun=True, stdout=True))
    assert calls == [parser]


@pytest.mark.parametrize("schema", ["creature", "equipment", "monster_family"])
def test_the_schemas_take_the_field_and_nothing_malformed(index, schema):
    full = get_schema(f"{schema}.schema.json")
    image_schema = {"definitions": full["definitions"], "$ref": "#/definitions/image"}
    image = _image("Ogre.png")
    jsonschema.validate(image, image_schema)
    image_clearance_pass(image, "monster_family")
    jsonschema.validate(image, image_schema)
    for broken in ({"posts": []}, {"type": "x"}, {"posts": [{**POST, "date": "May 2024"}]}):
        bad = copy.deepcopy(image)
        bad["blog_clearance"].update(broken)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, image_schema)


def test_every_committed_post_fits_the_schema():
    full = get_schema("creature.schema.json")
    schema = {"definitions": full["definitions"], "$ref": "#/definitions/blog_clearance"}
    for posts in get_data("image_clearance.json").values():
        jsonschema.validate({"type": "blog_clearance", "posts": posts}, schema)
