"""Paizo blog post bodies, from public pages only (PFSRD2-Parser-ncr7).

Each paizo.com/blog/<slug> page embeds its Kontent item in a Nuxt payload.
We keep only that item's raw elements and the components its body
references, as pfsrd2-web/paizo.com/blog/<slug>.json. Full HTML is never
kept. The payload is read as data (nuxt_payload), never executed.

Pacing is robots.txt's Crawl-delay: 10. state.json makes a run resumable:
it records each slug's outcome, and a rerun skips slugs already done.
"""

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime

from pfsrd2.nuxt_payload import parse

BASE = "https://paizo.com/blog/"
USER_AGENT = "pfsrd2-blog-indexer/1.0"
DELAY = 10  # seconds; robots.txt Crawl-delay

_NUXT = re.compile(r"<script>(window\.__NUXT__=.*?)</script>", re.S)
_IMG = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["']""", re.I)


def extract(html, slug):
    """{article, components} for the page's post; fails if the page isn't that post."""
    m = _NUXT.search(html)
    assert m, f"{slug}: no Nuxt payload"
    data = parse(m[1])["data"]
    posts = [d for d in data if isinstance(d, dict) and "article" in d]
    assert len(posts) == 1, f"{slug}: {len(posts)} articles in payload"
    post = posts[0]
    article = post["article"]["_raw"]
    found = article["elements"].get("url_slug", {}).get("value")
    assert found == slug, f"{slug}: payload is for {found!r}"
    components = {}
    pending = list(article["elements"].get("content", {}).get("modular_content", []))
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
    for name in _linked(article["elements"].get("author", {})):
        item = post["modular_content"].get(name)
        assert item, f"{slug}: author {name} not in payload"
        avatars += [a["name"] for a in item["_raw"]["elements"].get("avatar", {}).get("value", [])]
    return {"article": article, "components": components, "avatars": avatars}


def _linked(element):
    """Codenames an element links to: rich text lists them under
    modular_content, a linked-items element under value."""
    if element.get("type") == "modular_content":
        return list(element["value"])
    return list(element.get("modular_content", []))


def images(body):
    """[{era, role, url, alt}] in page order: the thumbnail (role header),
    then body images: legacy <img> tags, Kontent component assets, inline
    rich-text images."""
    elements = body["article"]["elements"]
    out = [
        {"era": "kontent", "role": "header", "url": a["url"], "alt": a.get("description")}
        for a in elements.get("thumbnail", {}).get("value", [])
    ]
    for src in _IMG.findall(elements.get("legacy_content", {}).get("value", "")):
        url = (
            "https://cdn.paizo.com" + src
            if src.startswith("/") and not src.startswith("//")
            else src
        )
        url = "https:" + url if url.startswith("//") else url
        out.append({"era": "legacy", "role": "body", "url": url, "alt": None})
    for name in elements.get("content", {}).get("modular_content", []):
        for element in body["components"][name]["elements"].values():
            if element["type"] == "asset":
                out += [
                    {"era": "kontent", "role": "body", "url": a["url"], "alt": a.get("description")}
                    for a in element["value"]
                ]
    for image in elements.get("content", {}).get("images", {}).values():
        out.append(
            {"era": "kontent", "role": "body", "url": image["url"], "alt": image.get("description")}
        )
    return out


def url_for(slug):
    """Some pass-1 slugs are titles ("Black Friday Sale - Save 25% ..."): encode them."""
    return BASE + urllib.parse.quote(slug, safe="")


def file_for(slug):
    """<slug>.json; title-shaped slugs are encoded so "/" can't make a path."""
    return urllib.parse.quote(slug, safe="") + ".json"


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", errors="replace")


def crawl(slugs, out_dir, fetch=fetch, sleep=time.sleep, log=print):
    """Fetch each slug not already done; write <slug>.json; record outcomes in state.json."""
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


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as fp:
        json.dump(obj, fp, indent=1, ensure_ascii=False, sort_keys=True)
        fp.write("\n")
    os.replace(tmp, path)
