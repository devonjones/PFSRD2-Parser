"""blog_images on invented posts and urls; nothing touches the network."""

import hashlib
import json
import os
import urllib.error

import pytest

from pfsrd2 import blog_images
from pfsrd2.blog_images import canonical, download, run, write_sidecars
from pfsrd2.schema import validate_against_schema

A, B, C = (f"https://cdn.paizo.com/image/content/{n}.jpg" for n in "abc")


@pytest.mark.parametrize(
    "url, expected",
    [
        ("http://static3.paizo.com/image/content/a.jpg", A),
        ("https://paizo.com/image/content/a.jpg?w=300", A),
        (A, A),
        ("https://cdn.paizo.com/image/content/Riding Horse.jpg", A[:-5] + "Riding%20Horse.jpg"),
        ("https://cdn.paizo.com/image/content/Riding%20Horse.jpg", A[:-5] + "Riding%20Horse.jpg"),
        ("https://assets.example:443/x/Wyrm.png", "https://assets.example/x/Wyrm.png"),
        ("https://notpaizo.com/a.jpg", "https://notpaizo.com/a.jpg"),
    ],
)
def test_canonical_gives_one_spelling_per_image(url, expected):
    assert canonical(url) == expected


def test_canonical_rejects_a_url_that_is_not_web():
    with pytest.raises(AssertionError):
        canonical("data:image/png;base64,AAAA")


def _http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, None)


def _fetcher(answers, calls):
    def fetch(url):
        calls.append(url)
        answer = answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer

    return fetch


def test_download_stores_images_and_a_rerun_retries_only_failures(tmp_path):
    out, calls, naps = str(tmp_path / "store"), [], []
    answers = {A: (b"same", "image/jpeg"), B: (b"same", "image/jpeg"), C: TimeoutError("slow")}
    state = download([A, B, C], out, _fetcher(answers, calls), naps.append, lambda m: None)
    assert naps == [blog_images.DELAY] * 2
    assert state[A]["file"] == state[B]["file"]  # same bytes, one file
    with open(os.path.join(out, state[A]["file"]), "rb") as fp:
        assert fp.read() == b"same"
    assert state[C]["status"].startswith("network: TimeoutError")

    calls.clear()
    answers[C] = (b"new", "image/png")
    state = download([A, B, C], out, _fetcher(answers, calls), naps.append, lambda m: None)
    assert calls == [C]
    assert state[C]["file"].endswith(".png")
    with open(os.path.join(out, "state.json")) as fp:
        assert json.load(fp) == state


@pytest.mark.parametrize("answer", [(b"<html>", "text/html"), (b"", "image/jpeg")])
def test_a_reply_that_is_not_an_image_is_recorded_and_not_stored(tmp_path, answer):
    state = download([A], str(tmp_path), _fetcher({A: answer}, []), log=lambda m: None)
    assert state[A]["status"].startswith("not an image")
    assert not [n for n in os.listdir(tmp_path) if not n.startswith("state.json")]


def test_failures_in_a_row_stop_the_run_but_missing_images_do_not(tmp_path):
    urls = [f"{A}{n}" for n in range(blog_images.MAX_FAILURES + 5)]
    quiet = {"sleep": lambda s: None, "log": lambda m: None}
    for n, answer in enumerate((_http_error(404), (b"x", "video/mp4"))):
        calls = []
        download(
            urls, str(tmp_path / str(n)), _fetcher(dict.fromkeys(urls, answer), calls), **quiet
        )
        assert calls == urls
    calls = []
    with pytest.raises(SystemExit):
        fetch = _fetcher(dict.fromkeys(urls, _http_error(403)), calls)
        download(urls, str(tmp_path / "403"), fetch, **quiet)
    assert calls == urls[: blog_images.MAX_FAILURES]


def _post(slug, *urls):
    """A saved post whose legacy body shows urls."""
    elements = {
        "legacy_content": {"value": "".join(f'<img src="{u}" alt="a wyrm">' for u in urls)},
        "post_date": {"value": "2009-07-21T07:00:00Z"},
        "tags": {"value": [{"codename": "art", "name": "Art"}]},
        "author": {"value": ["jane"]},
    }
    article = {"system": {"name": "A Post"}, "elements": elements}
    return {"slug": slug, "url": f"https://x/{slug}", "article": article, "components": {}}


@pytest.fixture
def tree(tmp_path):
    """A data dir holding A for post "p", and an empty blog dir and store."""
    paths = [tmp_path / n for n in ("data", "blog", "store")]
    folder = paths[0] / "blog_images" / "2009" / "p"
    for path in (folder, *paths[1:]):
        path.mkdir(parents=True)
    (folder / "a.jpg").write_bytes(b"held")
    sidecar = {
        "image": "a.jpg",
        "sha256": "0" * 64,
        "bytes": 4,
        "content_type": "image/jpeg",
        "crawled_at": "then",
        "provenance": {"post_slug": "p", "image_url": A},
    }
    (folder / "a.jpg.json").write_text(json.dumps(sidecar))
    (paths[1] / "state.json").write_text("{}")
    return paths


def _save(blog, *posts):
    for post in posts:
        (blog / f"{post['slug']}.json").write_text(json.dumps(post))


def _store(store, **files):
    """Download outcomes: {url name: bytes, or None for a failure}."""
    answers = {
        f"https://cdn.paizo.com/image/content/{n}.jpg": (
            _http_error(404) if data is None else (data, "image/jpeg")
        )
        for n, data in files.items()
    }
    quiet = {"sleep": lambda s: None, "log": lambda m: None}
    download(list(answers), str(store), _fetcher(answers, []), **quiet)


def _written(data):
    return {
        str(p.relative_to(data / "blog_images")): json.loads(p.read_text())
        for p in (data / "blog_images").rglob("*.json")
        if p.parent.name != "p" or p.name != "a.jpg.json"
    }


def test_write_sidecars_covers_each_post_that_shows_an_image(tree):
    data, blog, store = tree
    # p already has A; q shows A (held by p) and B (downloaded); C failed to download
    _save(blog, _post("p", A), _post("q", A.replace("cdn", "static1"), B, B, C))
    _store(store, b=b"new", c=None)
    assert write_sidecars(str(data), str(blog), str(store), log=lambda m: None) == 2
    written = _written(data)
    assert set(written) == {"2009/q/a.jpg.json", "2009/q/b.jpg.json"}
    assert (data / "blog_images/2009/q/a.jpg").read_bytes() == b"held"
    assert (data / "blog_images/2009/q/b.jpg").read_bytes() == b"new"
    b = written["2009/q/b.jpg.json"]
    validate_against_schema(b, "blog_image.schema.json")
    assert b["sha256"] == hashlib.sha256(b"new").hexdigest()
    assert b["provenance"] == {
        "source": "public_page",
        "post_slug": "q",
        "post_url": "https://x/q",
        "post_title": "A Post",
        "post_year": 2009,
        "post_date": "2009-07-21T07:00:00Z",
        "post_tags": ["Art"],
        "post_authors": ["jane"],
        "image_url": B,
        "image_role": "body",
        "alt": "a wyrm",
    }
    assert write_sidecars(str(data), str(blog), str(store), log=lambda m: None) == 0


def test_a_kontent_image_keeps_its_asset_name_and_description(tree):
    data, blog, store = tree
    post = _post("q")
    asset = {"type": "image/jpeg", "url": B, "name": "Wyrm.jpg", "description": "Art by Jane"}
    post["article"]["elements"]["thumbnail"] = {"value": [asset]}
    _save(blog, post)
    _store(store, b=b"new")
    write_sidecars(str(data), str(blog), str(store), log=lambda m: None)
    provenance = _written(data)["2009/q/b.jpg.json"]["provenance"]
    assert (provenance["asset_name"], provenance["asset_description"]) == (
        "Wyrm.jpg",
        "Art by Jane",
    )
    assert provenance["image_role"] == "header"
    assert "alt" not in provenance


@pytest.mark.parametrize("slug", ["", "/etc", "a/../../b"])
def test_a_slug_that_would_leave_the_data_dir_is_refused(tree, slug):
    data, blog, store = tree
    (blog / "odd.json").write_text(json.dumps(_post(slug, B)))
    _store(store, b=b"new")
    with pytest.raises(AssertionError, match="unsafe slug"):
        write_sidecars(str(data), str(blog), str(store), log=lambda m: None)


def test_two_images_with_one_file_name_get_two_sidecars(tree):
    data, blog, store = tree
    other = "https://cdn.paizo.com/image/content/old/b.jpg"
    _save(blog, _post("q", B, other))
    _store(store, **{"b": b"one", "old/b": b"two"})
    assert write_sidecars(str(data), str(blog), str(store), log=lambda m: None) == 2
    for sidecar in _written(data).values():
        image = data / "blog_images/2009/q" / sidecar["image"]
        assert hashlib.sha256(image.read_bytes()).hexdigest() == sidecar["sha256"]
    assert {s["provenance"]["image_url"] for s in _written(data).values()} == {B, other}


@pytest.mark.parametrize("status, code", [("ok", 0), ("http 404", 1)])
def test_run_fetches_only_what_we_lack_and_reports_failure(tree, status, code):
    data, blog, store = tree
    _save(blog, _post("p", A.replace("cdn", "static1")), _post("q", B))
    asked = []

    def fake(urls, out_dir, log):
        asked.append(urls)
        _store(store, b=b"new" if status == "ok" else None)
        return {u: {"status": status} for u in urls}

    result = run(str(data), str(blog), str(store), download=fake, log=lambda m: None)
    assert (result, asked) == (code, [[B]])
    assert len(_written(data)) == (1 if status == "ok" else 0)
