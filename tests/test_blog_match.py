import json
import os
import runpy
from concurrent.futures.process import BrokenProcessPool

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from pfsrd2 import blog_match  # noqa: E402
from pfsrd2.blog_crawl import exclusive  # noqa: E402
from pfsrd2.blog_match import BLOG_SIZE, ORIGINAL_SIZE, Index, features  # noqa: E402


def _art(seed, size=400):
    """Random blobs: plenty of features, none shared between seeds."""
    rng = np.random.default_rng(seed)
    image = np.full((size, size), 255, np.uint8)
    for _ in range(150):
        x, y = (int(v) for v in rng.integers(0, size, 2))
        axes = tuple(int(v) for v in rng.integers(5, 40, 2))
        cv2.ellipse(image, (x, y), axes, int(rng.integers(180)), 0, 360, int(rng.integers(230)), -1)
    return image


@pytest.fixture(scope="module")
def index():
    return Index.build(list("abcdef"), [features(_art(n), ORIGINAL_SIZE) for n in range(6)])


def _match(index, image):
    return blog_match.match_both_ways(index, image)


def test_a_rescaled_crop_finds_its_original_and_records_the_transform(index):
    crop = cv2.resize(_art(1)[100:300, 100:300], None, fx=1.5, fy=1.5)
    (match,) = _match(index, crop)
    assert match["original"] == "b" and match["mirrored"] is False
    (a, _, x), (_, d, y) = match["transform"]
    assert [a, d] == pytest.approx([1.5, 1.5], abs=0.03)
    assert [x, y] == pytest.approx([-150, -150], abs=5)
    assert match["original_visible"] == pytest.approx(0.25, abs=0.02)
    assert match["blog_covered"] == pytest.approx(1, abs=0.02)


@pytest.mark.parametrize(
    "place, linear, shift",
    [(np.fliplr, [-3, 0, 0, 3], [1400, 100]), (np.transpose, [0, 3, 3, 0], [200, 100])],
)
def test_flipped_art_is_found_and_placed_in_the_unflipped_file(index, place, linear, shift):
    page = np.full((2400, 3000), 255, np.uint8)  # larger than BLOG_SIZE
    page[100:1300, 200:1400] = place(cv2.resize(_art(1), (1200, 1200)))
    (match,) = _match(index, page)
    assert match["original"] == "b" and match["mirrored"] is True
    (a, b, x), (c, d, y) = match["transform"]
    assert [a, b, c, d] == pytest.approx(linear, abs=0.05)
    assert [x, y] == pytest.approx(shift, abs=10)


@pytest.mark.parametrize("mirrored", [False, True])
def test_a_nearly_symmetric_original_is_reported_once_the_stronger_way(mirrored):
    half = _art(1)[:, :200]
    art = np.hstack([half, cv2.flip(half, 1)])
    art[:150, 200:] = _art(7)[:150, :200]  # what tells the two ways apart
    one = Index.build(["s"], [features(art, ORIGINAL_SIZE)])
    page = cv2.flip(art, 1) if mirrored else art
    ways = [
        blog_match.verify(one.original(0), features(p, BLOG_SIZE))["inliers"]
        for p in (page, cv2.flip(page, 1))
    ]
    (match,) = _match(one, page)
    assert match["inliers"] == max(ways) > min(ways)
    assert match["mirrored"] is mirrored


def test_the_transform_is_in_the_files_own_pixels():
    big = cv2.resize(_art(1), (1600, 1600))  # larger than ORIGINAL_SIZE
    page = np.full((2000, 2000), 255, np.uint8)  # larger than BLOG_SIZE, by another factor
    page[300:1900, 200:1800] = big
    (match,) = _match(Index.build(["b"], [features(big, ORIGINAL_SIZE)]), page)
    (a, _, x), (_, d, y) = match["transform"]
    assert [a, d] == pytest.approx([1, 1], abs=0.02)
    assert [x, y] == pytest.approx([200, 300], abs=10)
    assert match["original_visible"] == pytest.approx(1, abs=0.01)
    assert match["blog_covered"] == pytest.approx(0.64, abs=0.02)


def test_a_composite_finds_every_original(index):
    page = _art(99, 1200)
    page[100:500, 100:500] = _art(0)
    page[700:900, 800:1000] = cv2.resize(_art(4), (200, 200))
    matches = _match(index, page)
    assert {m["original"] for m in matches} == {"a", "e"}


def test_matches_come_strongest_first(index, monkeypatch):
    page = np.hstack([_art(0), cv2.resize(_art(4)[:200, :200], (400, 400))])
    for order in ([0, 4], [4, 0]):
        monkeypatch.setattr(index, "candidates", lambda _, order=order: order)
        assert [m["original"] for m in _match(index, page)] == ["a", "e"]


def test_a_stronger_flipped_match_comes_before_a_weaker_plain_one(index):
    part = np.full((400, 400), 255, np.uint8)
    part[:150] = _art(4)[:150]
    page = np.hstack([cv2.flip(_art(0), 1), part])
    matches = _match(index, page)
    assert [(m["original"], m["mirrored"]) for m in matches] == [("a", True), ("e", False)]


@pytest.mark.parametrize("image", [_art(50), np.full((300, 300), 255, np.uint8)])
def test_unrelated_art_and_a_blank_image_match_nothing(index, image):
    assert _match(index, image) == []


def test_a_featureless_original_and_a_one_feature_blog_image_match_nothing(index):
    blank = features(np.full((300, 300), 255, np.uint8), ORIGINAL_SIZE)
    art = features(_art(1), ORIGINAL_SIZE)
    (match,) = _match(Index.build(["blank", "b"], [blank, art]), _art(1))
    assert match["original"] == "b"
    assert blog_match.verify(blank, art) is None
    points, descriptors, frame = art
    assert index.match((points[:1], descriptors[:1], frame)) == []


def test_candidates_are_found_in_every_block(index, monkeypatch):
    monkeypatch.setattr(blog_match, "_CHUNK", 500)
    monkeypatch.setattr(blog_match, "CANDIDATES", 1)
    assert [index.candidates(features(_art(n), BLOG_SIZE)[1]) for n in range(6)] == [
        [n] for n in range(6)
    ]


def _pair(place, copies=1, source=lambda p: p):
    """verify() on 30 made-up features, each put in the blog image at place(point)
    and in the original at source(point)."""
    rng = np.random.default_rng(3)
    points = rng.uniform(0, 400, (30, 2)).astype(np.float32)
    descriptors = rng.random((30, 128), np.float32) ** 4
    descriptors /= np.linalg.norm(descriptors, axis=1, keepdims=True)
    there = np.float32([place(p) for p in points])
    points = np.float32([source(p) for p in points])
    noisy = descriptors + rng.normal(0, 0.005, (copies, 30, 128)).astype(np.float32)
    noisy /= np.linalg.norm(noisy, axis=2, keepdims=True)
    blog = np.vstack([there + 50 * n for n in range(copies)]), noisy.reshape(-1, 128)
    return blog_match.verify((points, descriptors, (400, 400, 1)), (*blog, (400, 400, 1)))


def test_verify_needs_distinct_points_clear_matches_and_a_sane_scale():
    whole = _pair(lambda p: p)
    assert (whole["inliers"], whole["matched"]) == (30, 30)
    some_astray = _pair(lambda p: p if p[0] < 300 else (0, 0))
    assert some_astray["inliers"] < some_astray["matched"] == 30
    assert _pair(lambda p: p, copies=2) is None  # every feature has two equal matches
    assert _pair(lambda p: (200, 200)) is None
    assert _pair(lambda p: p, source=lambda p: (200, 200)) is None
    two = lambda p: (100 if p[0] < 200 else 300, 100)  # noqa: E731
    assert _pair(two, source=two) is None  # any two points fit some transform
    assert _pair(lambda p: p * 50) is None
    assert _pair(lambda p: p * 0.02) is None


def test_features_keeps_at_most_the_count_asked_for():
    points, descriptors, _ = features(_art(1), (640, 50))
    assert len(points) == len(descriptors) == 50


@pytest.mark.parametrize(
    "pixel, grey",
    [(np.uint16(0x4000), 63), (np.uint8([255, 0, 0]), 29), (np.uint8([0, 0, 255]), 76)],
)
def test_gray_reads_sixteen_bit_and_colour_images(tmp_path, pixel, grey):
    cv2.imwrite(str(tmp_path / "a.png"), np.full((4, 4, *pixel.shape), pixel))
    assert blog_match.gray(str(tmp_path / "a.png")).tolist() == [[grey] * 4] * 4


def test_gray_refuses_what_it_cannot_read(tmp_path):
    (tmp_path / "a.png").write_text("not an image")
    with pytest.raises(AssertionError, match="unreadable image"):
        blog_match.gray(str(tmp_path / "a.png"))
    cv2.imwrite(str(tmp_path / "a.tiff"), np.zeros((4, 4), np.float32))
    with pytest.raises(AssertionError, match="float32 pixels"):
        blog_match.gray(str(tmp_path / "a.tiff"))


def test_transparency_is_flattened_onto_white(tmp_path):
    image = np.zeros((4, 4, 4), np.uint8)
    image[0, 0] = (0, 0, 0, 255)
    cv2.imwrite(str(tmp_path / "a.png"), image)
    flat = blog_match.gray(str(tmp_path / "a.png"))
    assert flat[0, 0] == 0 and flat[1, 1] == 255


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """(data_dir, images_dir, out_path) with one original, a, and blog images x (a, flipped) and
    y (not)."""
    monkeypatch.setattr(blog_match, "_ART_FOLDERS", ("Monsters",))
    images, blog = tmp_path / "Images", tmp_path / "data" / "blog_images" / "2024" / "post"
    for name in ("Monsters/a.png", "Monsters/Sidebar_a.png", "Icons/a.png", "logo.png"):
        (images / name).parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(images / name), _art(0))
    blog.mkdir(parents=True)
    for sha256, seed in (("x", 0), ("y", 9)):
        cv2.imwrite(str(blog / f"{sha256}.png"), cv2.flip(_art(seed), 1))
        for copy in "12":  # two posts can show one image
            sidecar = {"sha256": sha256, "image": f"{sha256}.png"}
            (blog / f"{sha256}{copy}.json").write_text(json.dumps(sidecar))
    return str(tmp_path / "data"), str(images), str(tmp_path / "matches.jsonl")


def _run(folders, **kwargs):
    return blog_match.run(*folders, 1, log=lambda m: None, **kwargs)


def test_run_skips_icons_and_logos_and_resumes(folders):
    assert _run(folders, limit=1) == 1
    os.remove(os.path.join(folders[0], "blog_images/2024/post/x.png"))  # done: not read again
    assert _run(folders) == 0
    assert _run(folders) == 0
    with open(folders[2]) as fp:
        lines = [json.loads(line) for line in fp]
    assert [(r["sha256"], [m["original"] for m in r["matches"]]) for r in lines] == [
        ("x", ["Monsters/a.png"]),
        ("y", []),
    ]
    assert not os.path.exists(folders[2] + ".descriptors.npy")


def test_run_refuses_an_output_without_mirrored_matching(folders):
    new = {"sha256": "x", "both_ways": True, "matches": []}
    old = {"sha256": "y", "matches": []}
    with open(folders[2], "w") as fp:
        fp.writelines(json.dumps(row) + "\n" for row in (new, old, new))
    with pytest.raises(AssertionError, match="predates mirrored matching"):
        _run(folders)


def test_run_refuses_a_second_run_on_the_same_output(folders):
    with exclusive(folders[2]), pytest.raises(SystemExit, match="another run holds"):
        _run(folders)


def test_run_needs_sidecars(folders, tmp_path):
    with pytest.raises(AssertionError, match="no blog_images sidecars"):
        _run((str(tmp_path / "empty"), *folders[1:]))


def test_every_art_folder_must_have_images_and_every_folder_be_known(folders, monkeypatch):
    os.mkdir(os.path.join(folders[1], "Vehicles"))
    with pytest.raises(AssertionError, match="Vehicles"):
        _run(folders)
    monkeypatch.setattr(blog_match, "_ART_FOLDERS", ("Monsters", "Vehicles"))
    with pytest.raises(AssertionError, match="no images in .*Vehicles"):
        _run(folders)


def test_a_run_that_fails_part_way_keeps_what_it_finished(folders):
    with open(os.path.join(folders[0], "blog_images/2024/post/y.png"), "w") as fp:
        fp.write("not an image")
    with pytest.raises(AssertionError, match="unreadable image"):
        _run(folders)
    with open(folders[2]) as fp:
        assert [json.loads(line)["sha256"] for line in fp] == ["x"]


def _die(_):
    os._exit(1)


def test_a_killed_worker_stops_the_run_and_leaves_no_index_behind(folders, monkeypatch):
    monkeypatch.setattr(blog_match, "_match_file", _die)
    with pytest.raises(BrokenProcessPool):
        _run(folders)
    assert not os.path.exists(folders[2] + ".descriptors.npy")


@pytest.mark.parametrize("args, limit, left, status", [([], None, 0, 0), (["5"], 5, 2, 3)])
def test_the_command_passes_its_arguments_and_reports_what_is_left(
    monkeypatch, args, limit, left, status
):
    calls = []
    monkeypatch.setattr(blog_match, "run", lambda *a, **k: calls.append((a, k["limit"])) or left)
    monkeypatch.setenv("PF2_DATA_DIR", "/data")
    monkeypatch.setenv("PF2_WEB_DIR", "/web")
    monkeypatch.setattr("sys.argv", ["pf2_blog_match", "out", "4", *args])
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_blog_match")
    assert runpy.run_path(script)["main"]() == status
    assert calls == [(("/data", "/web/Images", "out", 4), limit)]
