"""Download the blog post images pass 1 missed (PFSRD2-Parser-ncr7).

The post bodies blog_crawl saved name every image; pass-1 sidecars name the
ones we hold. The rest are fetched into a store of <sha256><ext> files, with
state.json mapping each url to its outcome. A rerun skips urls already done.
"""

import glob
import hashlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from pfsrd2.blog_crawl import DELAY, USER_AGENT, _now, _write_json, exclusive, images

MAX_FAILURES = 10  # in a row: the site is down or refusing us, so stop asking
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


def wanted(blog_dir):
    """Canonical urls of every image in the saved post bodies."""
    urls = set()
    for path in glob.glob(os.path.join(glob.escape(blog_dir), "*.json")):
        if os.path.basename(path) != "state.json":
            with open(path) as fp:
                urls |= {canonical(i["url"]) for i in images(json.load(fp))}
    return urls


def held(data_dir):
    """Canonical urls of the images pass-1 sidecars describe."""
    urls = set()
    pattern = os.path.join(glob.escape(data_dir), "blog_images", "**", "*.json")
    for path in glob.glob(pattern, recursive=True):
        with open(path) as fp:
            urls.add(canonical(json.load(fp)["provenance"]["image_url"]))
    return urls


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
            answered = status == "ok" or status in ("http 404", "http 410")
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


def run(data_dir, blog_dir, out_dir, download=download, log=print):
    """bin/pf2_blog_images: download what the posts show and pass 1 lacks. Returns the exit status."""
    have, want = held(data_dir), wanted(blog_dir)
    assert have, f"no blog_images sidecars under {data_dir}"
    assert want, f"no crawled posts under {blog_dir}"
    log(f"{len(want)} images in posts, {len(want & have)} held")
    todo = sorted(want - have)
    state = download(todo, out_dir, log=log)
    failed = [u for u in todo if state[u]["status"] != "ok"]
    log(f"{len(todo) - len(failed)} ok, {len(failed)} not")
    return 1 if failed else 0
