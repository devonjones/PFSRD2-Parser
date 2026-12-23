"""The clearance index on invented posts, and the committed verdicts and index against each other."""

import copy
import json

import jsonschema
import pytest

from pfsrd2 import image_clearance
from pfsrd2.data import get_data
from pfsrd2.image_clearance import COUNTED, build_index, cleared, copy_images, original_file, run
from pfsrd2.schema import get_schema
from universal import universal
from universal.universal import image_clearance_pass

# Devon, 2026-12-23
REFUSED = {
    "photo",
    "product",
    "cover",
    "group_banner",
    "screenshot",
    "partner_ad",
    "game_card",
    "book_page",
    "concept_sheet",
}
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


def test_the_committed_index_is_what_the_committed_verdicts_clear():
    index = get_data("image_clearance.json")
    assert list(index) == sorted(cleared(get_data(image_clearance.VERDICTS_FILE)))


def test_the_committed_verdicts_are_one_per_pair_over_the_cutoff():
    verdicts = get_data(image_clearance.VERDICTS_FILE)
    pairs = [(v["original"], v["sha256"]) for v in verdicts]
    assert pairs == sorted(set(pairs))
    for v in verdicts:
        assert v["inliers"] >= 20 and v["kind"] in COUNTED | REFUSED, v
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
    image_clearance_pass(struct, ("Monsters",))
    expected = {**_image("Ogre.png"), "blog_clearance": {"type": "blog_clearance", "posts": [POST]}}
    assert struct["stat_block"]["image"] == expected
    assert family["family"]["image"] == expected
    struct["stat_block"]["image"]["blog_clearance"]["posts"][0]["name"] = "changed"
    assert index["Monsters/Ogre.png"][0]["name"] == "New Monsters"


def test_the_pass_decodes_a_quoted_name(index):
    image = _image("Reaper%E2%80%99s_Shadow.webp")
    image_clearance_pass(image, ("Treasure",))
    assert image["blog_clearance"]["posts"] == [POST]


@pytest.mark.parametrize("name", ["Treerazer.webp", "Troll.png", "Sidebar_2_AdditionalLore.png"])
def test_the_pass_leaves_an_image_from_another_folder_or_not_cleared(index, name):
    image = _image(name)
    image_clearance_pass(image, ("Monsters", "NPCs"))
    assert image == _image(name)


def test_the_pass_fails_when_a_name_is_cleared_in_two_folders(index):
    index["NPCs/Ogre.png"] = [POST]
    with pytest.raises(AssertionError, match="more than one cleared image"):
        image_clearance_pass(_image("Ogre.png"), ("Monsters", "NPCs"))


@pytest.mark.parametrize("schema", ["creature", "equipment", "monster_family"])
def test_the_schemas_take_the_field_and_nothing_malformed(index, schema):
    full = get_schema(f"{schema}.schema.json")
    image_schema = {"definitions": full["definitions"], "$ref": "#/definitions/image"}
    image = _image("Ogre.png")
    jsonschema.validate(image, image_schema)
    image_clearance_pass(image, ("Monsters",))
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
