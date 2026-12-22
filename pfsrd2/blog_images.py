"""Download the blog post images pass 1 missed and write their sidecars (PFSRD2-Parser-ncr7).

The post bodies blog_crawl saved name every image; pass-1 sidecars name the
ones we hold. The rest are fetched into a store of <sha256><ext> files, with
state.json mapping each url to its outcome. A rerun skips urls already done.
write_sidecars then gives every image of every post a blog_images/ sidecar.
"""

import glob
import hashlib
import http.client
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request

from pfsrd2.blog_crawl import DELAY, USER_AGENT, _now, _write_json, exclusive, images
from pfsrd2.schema import validate_against_schema

MAX_FAILURES = 10  # in a row: the site is down or refusing us, so stop asking
LICENSE = {
    "policy": "Paizo Community Use Policy",
    "policy_url": "https://paizo.com/licenses/communityuse",
    "notes": "Blog-published artwork is CUP-eligible; photographs are not.",
}
_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


def canonical(url):
    """One spelling per image: https, no port or query, and cdn.paizo.com for the
    other paizo.com hosts (static1-4 only redirect there)."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname
    assert host and parts.scheme in ("http", "https"), f"not a web url: {url!r}"
    if re.fullmatch(r"(static\d|cdn|www)?\.?paizo\.com", host):
        host = "cdn.paizo.com"
    path = urllib.parse.quote(urllib.parse.unquote(parts.path))
    return f"https://{host}{path}"


def posts(blog_dir):
    """Every saved post body."""
    for path in sorted(glob.glob(os.path.join(glob.escape(blog_dir), "*.json"))):
        if os.path.basename(path) != "state.json":
            with open(path) as fp:
                yield json.load(fp)


def wanted(blog_dir):
    """Canonical urls of every image in the saved post bodies."""
    return {canonical(i["url"]) for post in posts(blog_dir) for i in images(post)}


def sidecars(data_dir):
    """(path, sidecar) for every blog image sidecar."""
    pattern = os.path.join(glob.escape(data_dir), "blog_images", "**", "*.json")
    for path in sorted(glob.glob(pattern, recursive=True)):
        with open(path) as fp:
            yield path, json.load(fp)


def held(data_dir):
    """{canonical url: (image file, sidecar)} for the images we have sidecars for."""
    return {
        canonical(s["provenance"]["image_url"]): (
            os.path.join(os.path.dirname(path), s["image"]),
            s,
        )
        for path, s in sidecars(data_dir)
    }


def fetch(url):
    """(bytes, content type). A short read raises IncompleteRead."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read(), response.headers.get_content_type()


def download(urls, out_dir, fetch=fetch, sleep=time.sleep, log=print):
    """Fetch each url not already done into out_dir; returns the state."""
    os.makedirs(out_dir, exist_ok=True)
    state_path = os.path.join(out_dir, "state.json")
    with exclusive(state_path):
        state = {}
        if os.path.exists(state_path):
            with open(state_path) as fp:
                state = json.load(fp)
        todo = [u for u in urls if state.get(u, {}).get("status") != "ok"]
        log(f"{len(todo)} to fetch, {len(urls) - len(todo)} already done")
        failures = 0
        for n, url in enumerate(todo):
            if n:
                sleep(DELAY)
            if n % 100 == 0:
                log(f"{n}/{len(todo)} {_now()}")
            state[url] = _download_one(url, out_dir, fetch)
            _write_json(state_path, state)  # after every image: a kill loses at most one
            status = state[url]["status"]
            if status != "ok":
                log(f"{url}: {status}")
            answered = status in ("ok", "http 404", "http 410") or status.startswith("not an image")
            failures = 0 if answered else failures + 1
            if failures == MAX_FAILURES:
                raise SystemExit(f"{failures} failures in a row; stopped at {url}")
    return state


def _download_one(url, out_dir, fetch):
    """The url's outcome; writes its file when it is an image."""
    try:
        data, content_type = fetch(url)
    except urllib.error.HTTPError as e:
        return {"status": f"http {e.code}"}
    except (OSError, http.client.HTTPException) as e:
        return {"status": f"network: {type(e).__name__}: {e}"}
    if content_type not in _EXTENSIONS or not data:
        return {"status": f"not an image: {content_type}, {len(data)} bytes"}
    sha256 = hashlib.sha256(data).hexdigest()
    name = sha256 + _EXTENSIONS[content_type]
    tmp = os.path.join(out_dir, name + ".tmp")
    with open(tmp, "wb") as fp:
        fp.write(data)
    os.replace(tmp, os.path.join(out_dir, name))
    return {
        "status": "ok",
        "file": name,
        "sha256": sha256,
        "bytes": len(data),
        "content_type": content_type,
        "fetched_at": _now(),
    }


def write_sidecars(data_dir, blog_dir, store, log=print):
    """A sidecar, with its image file beside it, for each image of each post that
    has none. Images whose download failed are skipped. Returns how many were written."""
    with open(os.path.join(store, "state.json")) as fp:
        state = json.load(fp)
    sources = {
        url: (path, s["sha256"], s["bytes"], s["content_type"], s["crawled_at"])
        for url, (path, s) in held(data_dir).items()
    }
    for url, s in state.items():
        if s["status"] == "ok":
            path = os.path.join(store, s["file"])
            sources[url] = (path, s["sha256"], s["bytes"], s["content_type"], s["fetched_at"])
    done = {
        (s["provenance"]["post_slug"], canonical(s["provenance"]["image_url"]))
        for _, s in sidecars(data_dir)
    }
    written = skipped = 0
    for post in posts(blog_dir):
        for image in images(post):
            url = canonical(image["url"])
            if (post["slug"], url) in done:
                continue
            done.add((post["slug"], url))
            if url not in sources:
                skipped += 1
                continue
            _write_sidecar(data_dir, post, image, url, sources[url])
            written += 1
    log(f"{written} sidecars written, {skipped} images not downloaded")
    return written


def _write_sidecar(data_dir, post, image, url, source):
    path, sha256, size, content_type, fetched_at = source
    elements = post["article"]["elements"]
    date = elements["post_date"]["value"]
    slug = post["slug"]
    assert slug and ".." not in slug and not slug.startswith("/"), f"unsafe slug {slug!r}"
    folder = os.path.join(data_dir, "blog_images", date[:4], slug)
    name = _file_name(folder, url)
    if image["era"] == "legacy":
        described = {"alt": image["alt"]}
    else:
        described = {"asset_name": image["name"], "asset_description": image["alt"]}
    sidecar = {
        "type": "blog_image",
        "schema_version": "1.0",
        "name": name,
        "image": name,
        "sha256": sha256,
        "bytes": size,
        "content_type": content_type,
        "provenance": {
            "source": "public_page",
            "post_slug": slug,
            "post_url": post["url"],
            "post_title": post["article"]["system"]["name"],
            "post_year": int(date[:4]),
            "post_date": date,
            "post_tags": [t["name"] for t in elements["tags"]["value"]],
            "post_authors": elements["author"]["value"],
            "image_url": url,
            "image_role": image["role"],
            **described,
        },
        "license": LICENSE,
        "subject": None,
        "crawled_at": fetched_at,
    }
    validate_against_schema(sidecar, "blog_image.schema.json")
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, name)
    shutil.copyfile(path, target)
    _write_json(target + ".json", sidecar)


def _file_name(folder, url):
    """The url's own file name, with a hash of the url added when another image has it."""
    name = re.sub(r"[^A-Za-z0-9._-]", "_", urllib.parse.unquote(url.rsplit("/", 1)[-1]))
    if os.path.exists(os.path.join(folder, name + ".json")):
        stem, ext = os.path.splitext(name)
        name = f"{stem}-{hashlib.sha256(url.encode()).hexdigest()[:8]}{ext}"
    return name


def run(data_dir, blog_dir, out_dir, download=download, log=print):
    """bin/pf2_blog_images: download what the posts show and we lack, then write
    sidecars. Returns the exit status."""
    have, want = set(held(data_dir)), wanted(blog_dir)
    assert have, f"no blog_images sidecars under {data_dir}"
    assert want, f"no crawled posts under {blog_dir}"
    log(f"{len(want)} images in posts, {len(want & have)} held")
    todo = sorted(want - have)
    state = download(todo, out_dir, log=log)
    failed = [u for u in todo if state[u]["status"] != "ok"]
    log(f"{len(todo) - len(failed)} ok, {len(failed)} not")
    write_sidecars(data_dir, blog_dir, out_dir, log=log)
    return 1 if failed else 0
