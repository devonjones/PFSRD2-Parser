"""Every Paizo blog post's slug, date and title, from Kontent's delivery API (PFSRD2-Parser-ncr7).

Public pages list only the newest posts; the rest page through the API.
Devon approved using the delivery key that paizo.com ships in its own
JavaScript bundle (2026-12-11). The key is read at run time from that bundle
and held in memory only: never logged, written, committed or put in data.
"""

import collections
import json
import re
import time
import urllib.parse
import urllib.request

from pfsrd2.blog_crawl import DELAY, USER_AGENT

API = "https://deliver.kontent.ai/{project}/items"
PAGE = 1000  # items per listing request
_BUNDLE = re.compile(r'<script[^>]+src="(/_nuxt/[0-9a-f]+\.js)"')
_KEY = re.compile(
    r'\bblog:\{projectID:"([0-9a-f-]{36})",previewAPI:"[^"]*",productionAPI:"([^"]+)"\}'
)


def _get(url, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8")


def find_key(fetch=_get, sleep=time.sleep):
    """(project id, delivery key) from the blog page's own bundles."""
    found = set()
    for src in _BUNDLE.findall(fetch("https://paizo.com/blog")):
        sleep(DELAY)
        found |= set(_KEY.findall(fetch("https://paizo.com" + src)))
        if found:
            break
    assert (
        len(found) == 1
    ), f"expected one blog delivery key in the page bundles, found {len(found)}"
    return found.pop()


def list_posts(project, key, fetch=_get, sleep=time.sleep, log=print):
    """[{slug, date, title, codename}] for every blog_entry, oldest first."""
    posts, skip = [], 0
    while True:
        query = urllib.parse.urlencode(
            {
                "system.type": "blog_entry",
                "elements": "url_slug,post_date",
                "order": "elements.post_date[asc]",
                "depth": 0,
                "limit": PAGE,
                "skip": skip,
                "includeTotalCount": "true",
            }
        )
        if skip:
            sleep(DELAY)
        page = json.loads(
            fetch(API.format(project=project) + "?" + query, {"Authorization": "Bearer " + key})
        )
        for item in page["items"]:
            posts.append(
                {
                    "slug": item["elements"]["url_slug"]["value"],
                    "date": item["elements"]["post_date"]["value"],
                    "title": item["system"]["name"],
                    "codename": item["system"]["codename"],
                }
            )
        total = page["pagination"]["total_count"]
        log(f"listed {len(posts)}/{total}")
        if not page["items"] or len(posts) >= total:
            break
        skip += PAGE
    assert len(posts) == total, f"listed {len(posts)} of {total} blog posts"
    return posts


def by_year(posts, known):
    """Counter of year (or "undated") for posts whose slug isn't in known."""
    return collections.Counter(
        (p["date"] or "")[:4] or "undated" for p in posts if p["slug"] not in known
    )
