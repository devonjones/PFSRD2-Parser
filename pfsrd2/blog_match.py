"""Find AoN originals inside blog images (PFSRD2-Parser-t2ix).

The blog crops, rescales and composes art, so whole-image comparison misses
most of it. Each original's SIFT features are matched against a blog image's,
and a match must agree on one similarity transform (scale, rotation, shift, and
perhaps a flip). One blog image can hold several originals.

The numbers are evidence only: deciding which matches count is a later step.
"""

import contextlib
import glob
import json
import multiprocessing
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

from pfsrd2.blog_crawl import exclusive, sidecars

ORIGINAL_SIZE = (640, 700)  # longest side in pixels, most features kept
BLOG_SIZE = (1200, 2000)
CANDIDATES = 25  # originals verified per blog image
MIN_INLIERS = 6
_RATIO = 0.8  # Lowe's ratio test
_CHUNK = 16384  # descriptors per block
_ART_FOLDERS = (
    "Ancestries",
    "Archetypes",
    "Armor",
    "Class",
    "Classes",
    "Deities",
    "Monsters",
    "NPCs",
    "Shields",
    "SiegeEngines",
    "Treasure",
    "Weapons",
)
_OTHER_FOLDERS = ("Actions", "Icons", "Rules")  # icons and rules diagrams


def originals(images_dir):
    """Paths, relative to images_dir, of the AoN files that are art: not icons,
    logos or the Sidebar_* heading glyphs."""
    folders = {e.name for e in os.scandir(images_dir) if e.is_dir()}
    unknown = folders.difference(_ART_FOLDERS, _OTHER_FOLDERS)
    assert not unknown, f"are these folders of {images_dir} art? {sorted(unknown)}"
    found = []
    for folder in _ART_FOLDERS:
        files = glob.glob(os.path.join(glob.escape(images_dir), folder, "*"))
        assert files, f"no images in {images_dir}/{folder}"
        found += files
    names = (os.path.relpath(p, images_dir) for p in found)
    return sorted(n for n in names if not os.path.basename(n).startswith("Sidebar_"))


def gray(path):
    """The image in 8-bit grey, transparency flattened onto white."""
    image = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    assert image is not None, f"unreadable image {path}"
    if image.dtype == np.uint16:
        image = (image / 257).astype(np.uint8)
    assert image.dtype == np.uint8, f"{path}: {image.dtype} pixels"
    if image.ndim == 2:
        return image
    if image.shape[2] == 4:
        alpha = image[:, :, 3:] / 255.0
        image = (image[:, :, :3] * alpha + 255 * (1 - alpha)).astype(np.uint8)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def features(image, size):
    """(points, RootSIFT descriptors, (height, width, scale)) of a grey image, scaled down
    to size. Points, height and width are of the scaled image."""
    side, count = size
    scale = min(1, side / max(image.shape))
    if scale < 1:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    keypoints, descriptors = cv2.SIFT_create(count).detectAndCompute(image, None)
    frame = (*image.shape, scale)
    if not keypoints:
        return np.zeros((0, 2), np.float32), np.zeros((0, 128), np.float32), frame
    points = np.float32([k.pt for k in keypoints[:count]])
    descriptors = descriptors[:count]
    descriptors = np.sqrt(descriptors / np.maximum(descriptors.sum(1, keepdims=True), 1e-6))
    return points, descriptors.astype(np.float32), frame


class Index:
    """The originals' features in one matrix."""

    def __init__(self, names, points, descriptors, frames, starts):
        self.names, self.points, self.descriptors = names, points, descriptors
        self.frames, self.starts = frames, starts
        self.owner = np.repeat(np.arange(len(names)), np.diff(starts))

    @classmethod
    def build(cls, names, found):
        points, descriptors, frames = zip(*found, strict=True)
        starts = np.cumsum([0, *(len(p) for p in points)])
        return cls(names, np.vstack(points), np.vstack(descriptors), frames, starts)

    def original(self, n):
        part = slice(self.starts[n], self.starts[n + 1])
        return self.points[part], self.descriptors[part], self.frames[n]

    def candidates(self, descriptors):
        """Originals owning the most of the 3 nearest neighbours of each blog feature."""
        best = np.zeros((len(descriptors), 0), np.float32)
        owners = np.zeros((len(descriptors), 0), int)
        rows = np.arange(len(descriptors))[:, None]
        for at in range(0, len(self.descriptors), _CHUNK):
            block = descriptors @ self.descriptors[at : at + _CHUNK].T
            top = np.argpartition(-block, min(3, block.shape[1] - 1), axis=1)[:, :3]
            best = np.hstack([best, block[rows, top]])
            owners = np.hstack([owners, self.owner[at + top]])
            keep = np.argsort(-best, axis=1)[:, :3]
            best, owners = best[rows, keep], owners[rows, keep]
        return [o for o, _ in Counter(owners.ravel().tolist()).most_common(CANDIDATES)]

    def match(self, blog):
        """Matches of a blog image's features, strongest first."""
        if len(blog[0]) < 2:
            return []
        matches = []
        for o in self.candidates(blog[1]):
            m = verify(self.original(o), blog)
            if m:
                matches.append({"original": self.names[o], **m})
        return sorted(matches, key=lambda m: -m["inliers"])


def verify(original, blog):
    """How the original sits in the blog image, or None if no transform fits."""
    points, descriptors, frame = original
    similarity = descriptors @ blog[1].T
    rows = np.arange(len(similarity))[:, None]
    top = np.argpartition(-similarity, 1, axis=1)[:, :2]
    score = similarity[rows, top]
    order = np.argsort(-score, axis=1)
    top, score = top[rows, order], score[rows, order]
    distance = 2 - 2 * score  # squared, of unit vectors
    good = distance[:, 0] < _RATIO**2 * distance[:, 1]
    if good.sum() < MIN_INLIERS:
        return None
    here, there = points[good], blog[0][top[good, 0]]
    transform, mask = cv2.estimateAffinePartial2D(here, there, ransacReprojThreshold=5)
    if transform is None:
        return None
    # features piled on one blog point agree with any transform: count points, not pairs
    inliers = len(np.unique(np.round(there[mask.ravel() == 1]), axis=0))
    scale = float(np.hypot(transform[0, 0], transform[0, 1]))
    if inliers < MIN_INLIERS or not 0.03 < scale < 30:
        return None
    original_part, blog_part = coverage(transform, frame, blog[2])
    transform[:, :2] *= frame[2]  # from the scaled images to the files' own pixels
    transform /= blog[2][2]
    return {
        "inliers": inliers,
        "matched": int(good.sum()),
        "transform": [[round(float(v), 4) for v in row] for row in transform],
        "original_visible": original_part,
        "blog_covered": blog_part,
    }


def match_both_ways(index, image):
    """Matches of a grey blog image, as it is or flipped, strongest first. A symmetric
    original fits both ways: the stronger one stands."""
    found = [{**m, "mirrored": False} for m in index.match(features(image, BLOG_SIZE))]
    for m in index.match(features(cv2.flip(image, 1), BLOG_SIZE)):
        (a, b, x), y_row = m["transform"]  # to the flipped image; make it the file's own
        x_row = [-a, -b, round(image.shape[1] - 1 - x, 4)]
        found.append({**m, "transform": [x_row, y_row], "mirrored": True})
    best = {}
    for m in sorted(found, key=lambda m: -m["inliers"]):
        best.setdefault(m["original"], m)
    return list(best.values())


def coverage(transform, original_frame, blog_frame):
    """(share of the original inside the blog image, share of the blog image it covers)."""
    h, w, _ = original_frame
    corners = np.float32([[[0, 0], [w, 0], [w, h], [0, h]]])
    placed = cv2.transform(corners, transform)[0]
    h, w, _ = blog_frame
    frame = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    area, _ = cv2.intersectConvexConvex(placed, frame)
    return round(area / cv2.contourArea(placed), 3), round(area / (h * w), 3)


_index = None  # each worker's own, over one shared copy of the descriptors


def _load_index(path, *rest):
    global _index
    names, points, frames, starts = rest
    cv2.setNumThreads(1)
    _index = Index(names, points, np.load(path, mmap_mode="r"), frames, starts)


def _original_features(path):
    return features(gray(path), ORIGINAL_SIZE)


def _match_file(item):
    sha256, path = item
    return sha256, match_both_ways(_index, gray(path))


def _workers(count, initializer, *args):
    # Not fork: it can deadlock once OpenCV or numpy has started threads. Not
    # multiprocessing.Pool: it waits forever for a worker that was killed.
    context = multiprocessing.get_context("forkserver")
    return ProcessPoolExecutor(count, context, initializer, args)


def _build_index(images_dir, workers):
    names = originals(images_dir)
    paths = [os.path.join(images_dir, n) for n in names]
    with _workers(workers, cv2.setNumThreads, 1) as pool:
        return Index.build(names, pool.map(_original_features, paths, chunksize=16))


@contextlib.contextmanager
def _saved(descriptors, path):
    try:
        np.save(path, descriptors)
        yield path
    finally:
        if os.path.exists(path):
            os.remove(path)


def _match_all(todo, index, out_path, workers, log):
    rest = index.names, index.points, index.frames, index.starts
    with (
        _saved(index.descriptors, f"{out_path}.descriptors.npy") as shared,
        _workers(workers, _load_index, shared, *rest) as pool,
        open(out_path, "a") as fp,
    ):
        for n, (sha256, matches) in enumerate(pool.map(_match_file, todo), 1):
            row = {"sha256": sha256, "both_ways": True, "matches": matches}
            fp.write(json.dumps(row) + "\n")
            fp.flush()
            if n % 100 == 0:
                log(f"{n}/{len(todo)}")


def _done(out_path):
    if not os.path.exists(out_path):
        return set()
    with open(out_path) as fp:
        rows = [json.loads(line) for line in fp]
    both_ways = all("both_ways" in r for r in rows)
    assert both_ways, f"{out_path} predates mirrored matching: start a new file"
    return {r["sha256"] for r in rows}


def run(data_dir, images_dir, out_path, workers, *, limit=None, log=print):
    """bin/pf2_blog_match: match every sidecar's image, once per sha256, against the
    originals under images_dir, appending one JSON line per image to out_path. Images
    already there are skipped. Returns how many are left, which only limit makes nonzero."""
    blog = {
        s["sha256"]: os.path.join(os.path.dirname(path), s["image"])
        for path, s in sidecars(data_dir)
    }
    assert blog, f"no blog_images sidecars under {data_dir}"
    with exclusive(out_path):
        left = sorted(blog.keys() - _done(out_path))
        todo = [(sha256, blog[sha256]) for sha256 in left[:limit]]
        log(f"{len(blog)} blog images, {len(blog) - len(left)} done, {len(todo)} to match")
        if todo:
            index = _build_index(images_dir, workers)
            log(f"{len(index.names)} originals")
            _match_all(todo, index, out_path, workers, log)
    return len(left) - len(todo)
