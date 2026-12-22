import json

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from pfsrd2 import blog_match  # noqa: E402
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
    return index.match(features(image, BLOG_SIZE))


def test_a_rescaled_crop_finds_its_original_and_records_the_transform(index):
    crop = cv2.resize(_art(1)[100:300, 100:300], None, fx=1.5, fy=1.5)
    (match,) = _match(index, crop)
    assert match["original"] == "b"
    (a, _, x), (_, d, y) = match["transform"]
    assert [a, d] == pytest.approx([1.5, 1.5], abs=0.03)
    assert [x, y] == pytest.approx([-150, -150], abs=5)
    assert match["original_visible"] == pytest.approx(0.25, abs=0.02)
    assert match["blog_covered"] == pytest.approx(1, abs=0.02)


def test_a_composite_finds_every_original(index):
    page = _art(99, 1200)
    page[100:500, 100:500] = _art(0)
    page[700:900, 800:1000] = cv2.resize(_art(4), (200, 200))
    matches = _match(index, page)
    assert {m["original"] for m in matches} == {"a", "e"}
    assert [m["inliers"] for m in matches] == sorted((m["inliers"] for m in matches), reverse=True)


@pytest.mark.parametrize("image", [_art(50), np.full((300, 300), 255, np.uint8)])
def test_unrelated_art_and_a_blank_image_match_nothing(index, image):
    assert _match(index, image) == []


def test_transparency_is_flattened_onto_white(tmp_path):
    image = np.zeros((4, 4, 4), np.uint8)
    image[0, 0] = (0, 0, 0, 255)
    cv2.imwrite(str(tmp_path / "a.png"), image)
    flat = blog_match.gray(str(tmp_path / "a.png"))
    assert flat[0, 0] == 0 and flat[1, 1] == 255


def test_run_skips_icons_and_logos_and_resumes(tmp_path):
    images, out = tmp_path / "Images", tmp_path / "matches.jsonl"
    for name in ("Monsters/a.png", "Monsters/Sidebar_a.png", "Logos/a.png"):
        (images / name).parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(images / name), _art(0))
    cv2.imwrite(str(tmp_path / "x.png"), _art(0))
    cv2.imwrite(str(tmp_path / "y.png"), _art(9))
    blog = {"x": str(tmp_path / "x.png")}
    blog_match.run(blog, str(images), str(out), 1, log=lambda m: None)
    blog["x"] = "gone"  # already matched, so not read again
    blog["y"] = str(tmp_path / "y.png")
    blog_match.run(blog, str(images), str(out), 1, log=lambda m: None)
    lines = [json.loads(line) for line in out.read_text().splitlines()]
    assert [(r["sha256"], [m["original"] for m in r["matches"]]) for r in lines] == [
        ("x", ["Monsters/a.png"]),
        ("y", []),
    ]
