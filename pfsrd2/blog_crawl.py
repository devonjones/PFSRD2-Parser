"""Paizo blog post bodies, from public pages only (PFSRD2-Parser-ncr7).

Each paizo.com/blog/<slug> page embeds its Kontent item in a Nuxt payload.
We keep only that item's raw elements and the components its body
references, as pfsrd2-web/paizo.com/blog/<slug>.json. Full HTML is never
kept. The payload is read as data (nuxt_payload), never executed.

Pacing is robots.txt's Crawl-delay: 10. state.json makes a run resumable:
it records each slug's outcome, and a rerun skips slugs already done.
"""

import contextlib
import fcntl
import glob
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from html.parser import HTMLParser

from pfsrd2.nuxt_payload import parse

BASE = "https://paizo.com/blog/"
USER_AGENT = "pfsrd2-blog-indexer/1.0"
DELAY = 10  # seconds; robots.txt Crawl-delay

_NUXT = re.compile(r"<script>(window\.__NUXT__=.*?)</script>", re.S)
_IMAGE_FILE = re.compile(r"\.(?:jpe?g|png|gif|webp)(?:[?#]|$)", re.I)


def extract(html, slug):
    """{article, components} for the page's post; fails if the page isn't that post."""
    m = _NUXT.search(html)
    assert m, f"{slug}: no Nuxt payload"
    data = parse(m[1])["data"]
    posts = [d for d in data if isinstance(d, dict) and "article" in d]
    assert len(posts) == 1, f"{slug}: {len(posts)} articles in payload"
    post = posts[0]
    article = post["article"]["_raw"]
    elements = article["elements"]
    missing = {"url_slug", "thumbnail", "content", "legacy_content", "author"} - elements.keys()
    assert not missing, f"{slug}: post has no {sorted(missing)}"
    found = elements["url_slug"]["value"]
    assert found == slug, f"{slug}: payload is for {found!r}"
    components = {}
    pending = _linked(elements["content"])
    while pending:  # components can nest
        name = pending.pop(0)
        if name in components:
            continue
        item = post["modular_content"].get(name)
        assert item, f"{slug}: component {name} not in payload"
        components[name] = item["_raw"]
        for element in item["_raw"]["elements"].values():
            pending += _linked(element)
    avatars = []  # for classifying sidecars by role; the author items themselves aren't kept
    for name in _linked(elements["author"]):
        item = post["modular_content"].get(name)
        assert item, f"{slug}: author {name} not in payload"
        avatars += [a["name"] for a in item["_raw"]["elements"].get("avatar", {}).get("value", [])]
    return {"article": article, "components": components, "avatars": avatars}


def _linked(element):
    """Codenames an element links to: rich text lists them under
    modular_content, a linked-items element under value."""
    if element["type"] == "modular_content":
        return list(element["value"])
    return list(element["modular_content"]) if element["type"] == "rich_text" else []


def images(body):
    """[{era, role, url, alt, name}] in page order: the thumbnail (role header),
    then body images: legacy <img> tags, Kontent component assets (nested
    components included), inline rich-text images. Assets that aren't images (video) are left out;
    name is the Kontent asset's, None for the other two."""
    elements = body["article"]["elements"]
    out = _assets("header", elements["thumbnail"]["value"])
    out += [
        {"era": "legacy", "role": "body", "url": url, "alt": alt, "name": None}
        for url, alt in _legacy_images(elements["legacy_content"]["value"])
    ]
    for component in body["components"].values():  # extract() already closed over nesting
        for element in component["elements"].values():
            if element["type"] == "asset":
                out += _assets("body", element["value"])
    out += [_asset("body", i, name=None) for i in elements["content"]["images"].values()]
    return out


def _assets(role, assets):
    return [_asset(role, a, a["name"]) for a in assets if a["type"].startswith("image/")]


def _asset(role, asset, name):
    return {
        "era": "kontent",
        "role": role,
        "url": asset["url"],
        "alt": asset["description"],
        "name": name,
    }


class _ImgParser(HTMLParser):
    """Collects (url, alt) per <img>. The url is the biggest rendition offered:
    a wrapping <a href> to an image file (the linked full size), else the widest
    srcset candidate, else data-src (lazy loading), else src."""

    def __init__(self):
        super().__init__(convert_charrefs=True)  # attribute values arrive unescaped (&amp;)
        self.found, self._href = [], None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            href = (attrs.get("href") or "").strip()
            self._href = href if _IMAGE_FILE.search(href) else None
        elif tag == "img":
            url = (
                self._href
                or _widest(attrs.get("srcset"))
                or (attrs.get("data-src") or "").strip()
                or (attrs.get("src") or "").strip()
            )
            assert url, f"<img> with no source: {self.get_starttag_text()}"
            self._href = None  # a link's full size belongs to its first image only
            self.found.append((_absolute(url), (attrs.get("alt") or "").strip() or None))

    def handle_endtag(self, tag):
        if tag == "a":
            self._href = None


def _widest(srcset):
    """The candidate with the largest w/x descriptor; a bare url counts as 1x."""
    best, size = None, -1.0
    for candidate in (srcset or "").split(","):
        parts = candidate.split()
        if not parts:
            continue
        if len(parts) > 1:
            assert (
                len(parts) == 2 and parts[1][-1] in "wx"
            ), f"srcset {candidate.strip()!r} is not a url and one w or x size"
        n = float(parts[1][:-1]) if len(parts) > 1 else 1.0
        if n > size:
            best, size = parts[0], n
    return best


def _legacy_images(html):
    parser = _ImgParser()
    parser.feed(html)
    parser.close()
    return parser.found


def _absolute(src):
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("/"):
        return "https://cdn.paizo.com" + src
    return src


def url_for(slug):
    """Some pass-1 slugs are titles ("Black Friday Sale - Save 25% ..."): encode them."""
    return BASE + urllib.parse.quote(slug, safe="")


def file_for(slug):
    """<slug>.json; title-shaped slugs are encoded so "/" can't make a path."""
    return urllib.parse.quote(slug, safe="") + ".json"


def open_url(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(request, timeout=60)


def fetch(url):
    with open_url(url) as response:
        return response.read().decode("utf-8", errors="replace")


def crawl(slugs, out_dir, fetch=fetch, sleep=time.sleep, log=print):
    """Fetch each slug not already done; write <slug>.json; record outcomes in state.json."""
    with exclusive(os.path.join(out_dir, "state.json")):
        return _crawl(slugs, out_dir, fetch, sleep, log)


@contextlib.contextmanager
def exclusive(state_path):
    """Hold state_path's lock. A second run fails at once rather than clobber the state."""
    with open(state_path + ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # released when the process dies
        except BlockingIOError:
            raise SystemExit(f"another run holds {state_path}.lock") from None
        yield


def _crawl(slugs, out_dir, fetch, sleep, log):
    state_path = os.path.join(out_dir, "state.json")
    state = {}
    if os.path.exists(state_path):
        with open(state_path) as fp:
            state = json.load(fp)
    todo = [s for s in slugs if state.get(s, {}).get("status") != "ok"]
    log(f"{len(todo)} to fetch, {len(slugs) - len(todo)} already done")
    for n, slug in enumerate(todo):
        if n:
            sleep(DELAY)
        if n % 100 == 0:
            log(f"{n}/{len(todo)} {_now()}")
        try:
            body = extract(fetch(url_for(slug)), slug)
            count = len(images(body))
        except urllib.error.HTTPError as e:  # a gone post is an outcome to record, not a crash
            state[slug] = {"status": f"http {e.code}"}
        except (OSError, http.client.HTTPException) as e:  # transport: recorded, retried on rerun
            state[slug] = {"status": f"network: {type(e).__name__}: {e}"}
        except Exception as e:  # noqa: BLE001 - an unreadable page is recorded with its type,
            # reported in the summary and retried on rerun; one odd page must not stop
            # a multi-hour crawl or block every slug sorted after it
            state[slug] = {"status": f"unparsed: {type(e).__name__}: {e}"}
        else:
            body = {"slug": slug, "url": url_for(slug), "fetched_at": _now(), **body}
            _write_json(os.path.join(out_dir, file_for(slug)), body)
            state[slug] = {"status": "ok", "images": count}
        if state[slug]["status"] != "ok":
            log(f"{slug}: {state[slug]['status']}")
        _write_json(state_path, state)  # after every post: a kill loses at most one
    return state


def sidecars(data_dir):
    """(path, sidecar) for every blog image sidecar."""
    pattern = os.path.join(glob.escape(data_dir), "blog_images", "**", "*.json")
    for path in sorted(glob.glob(pattern, recursive=True)):
        with open(path) as fp:
            yield path, json.load(fp)


def sidecar_slugs(data_dir):
    """Post slugs named by blog_images sidecars."""
    return {s["provenance"]["post_slug"] for _, s in sidecars(data_dir)}


def run(data_dir, out_dir, crawl=crawl, log=print):
    """bin/pf2_blog_crawl: crawl sidecar slugs plus cached <slug>.html pages, delete
    each .html once its post is ok, report failures. Returns the exit status."""
    os.makedirs(out_dir, exist_ok=True)
    slugs = sidecar_slugs(data_dir)
    assert slugs, f"no blog_images sidecars under {data_dir}"
    cached = {
        os.path.basename(p)[: -len(".html")] for p in glob.glob(os.path.join(out_dir, "*.html"))
    }
    state = crawl(sorted(slugs | cached), out_dir, log=log)
    for slug in cached:
        if state.get(slug, {}).get("status") == "ok":
            os.remove(os.path.join(out_dir, slug + ".html"))  # its .json now exists
    failed = {s: v["status"] for s, v in state.items() if v["status"] != "ok"}
    log(f"{len(state) - len(failed)} ok, {len(failed)} not")
    for slug, status in sorted(failed.items()):
        log(f"  {slug!r}: {status}")
    return 1 if failed else 0


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as fp:
        json.dump(obj, fp, indent=1, ensure_ascii=False, sort_keys=True)
        fp.write("\n")
    os.replace(tmp, path)
