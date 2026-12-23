"""Which AoN images may be shown: those whose own art appeared on the Paizo blog (PFSRD2-Parser-tioq).

data/blog_match_verdicts.json holds every blog image / AoN original pair the
matcher accepted (20+ inliers), each checked by eye: whether it is the same
art, and what kind of image the blog showed. Devon's rule (2026-12-23): the
kinds in COUNTED clear the art, those in NOT_COUNTED don't.

`run` joins the verdicts with the blog_images sidecars into
data/image_clearance.json, which image_clearance_pass reads, and copies the
cleared originals into pfsrd2-data/images. It never removes an image.

An original is named by its AoN path, FOLDER/NAME. Some files in pfsrd2-web are
stored as FOLDER/Images.FOLDER.NAME instead.
"""

import collections
import filecmp
import json
import os
import shutil

from pfsrd2.blog_crawl import sidecars
from pfsrd2.constants import IMAGE_FOLDERS
from pfsrd2.data import get_data

VERDICTS_FILE = "blog_match_verdicts.json"
COUNTED = {
    "alone",  # the art by itself on a plain background
    "one_on_background",  # one figure on a coloured background, cropped or with a logo too
    "few_on_background",  # two or three figures
    "lineup",  # several pieces on plain white
}
NOT_COUNTED = {
    "photo",
    "product",
    "cover",
    "group_banner",  # four or more figures
    "screenshot",  # token sheets too
    "partner_ad",
    "game_card",
    "book_page",
    "concept_sheet",
}


def cleared(verdicts):
    """{AoN path: sha256s of the blog images that clear it}. Another painting
    that reuses part of the art clears nothing."""
    shas = collections.defaultdict(set)
    for v in verdicts:
        assert isinstance(v["same_art"], bool) and v["kind"] in COUNTED | NOT_COUNTED, v
        if v["same_art"] and v["kind"] in COUNTED:
            shas[v["original"]].add(v["sha256"])
    return dict(shas)


def build_index(verdicts, data_dir):
    """{AoN path: the posts that show its art, oldest first}."""
    posts = collections.defaultdict(dict)
    for _, s in sidecars(data_dir):
        p = s["provenance"]
        posts[s["sha256"]][p["post_url"]] = {
            "type": "blog_post",
            "name": p["post_title"],
            "url": p["post_url"],
            "date": p["post_date"][:10],
        }
    index = {}
    for original, shas in sorted(cleared(verdicts).items()):
        missing = sorted(sha for sha in shas if sha not in posts)
        assert not missing, f"{original}: no blog_images sidecar for {missing}"
        by_url = {url: post for sha in shas for url, post in posts[sha].items()}
        index[original] = sorted(by_url.values(), key=lambda p: (p["date"], p["url"]))
    return index


def original_file(images_dir, original):
    """Where pfsrd2-web keeps the original at this AoN path."""
    paths = _stored_names(images_dir, original)
    found = [p for p in paths if os.path.exists(p)]
    assert len(found) == 1, f"{original}: expected one of {paths}, found {found}"
    return found[0]


def _stored_names(images_dir, original):
    folder, name = original.split("/")
    return [os.path.join(images_dir, folder, n) for n in (name, f"Images.{folder}.{name}")]


def _assert_no_namesake(images_dir, original):
    """image_clearance_pass sees only a file name, so it would clear a namesake
    in another folder of the same parser too."""
    folder, name = original.split("/")
    for folders in IMAGE_FOLDERS.values():
        for other in set(folders) - {folder} if folder in folders else ():
            found = [p for p in _stored_names(images_dir, f"{other}/{name}") if os.path.exists(p)]
            assert not found, f"{original}: another image has its name: {found}"


def copy_images(index, images_dir, data_dir):
    """Copy each cleared original that data_dir/images lacks or has other bytes for.
    Returns the AoN paths copied."""
    for original in index:
        _assert_no_namesake(images_dir, original)
    sources = {original: original_file(images_dir, original) for original in index}
    copied = []
    for original, source in sources.items():
        target = os.path.join(data_dir, "images", original)
        if os.path.exists(target) and filecmp.cmp(target, source, shallow=False):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)
        copied.append(original)
    return copied


def run(data_dir, web_dir, index_path, log=print):
    """bin/pf2_image_clearance: rebuild the index, then copy the cleared images."""
    index = build_index(get_data(VERDICTS_FILE), data_dir)
    copied = copy_images(index, os.path.join(web_dir, "Images"), data_dir)
    with open(index_path, "w") as fp:
        json.dump(index, fp, indent=2, ensure_ascii=False)
        fp.write("\n")
    log(f"{len(index)} images cleared, {len(copied)} copied")
    for original in copied:
        log(f"  {original}")
