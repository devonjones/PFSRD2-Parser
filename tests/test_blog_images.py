"""blog_images on invented posts and urls; nothing touches the network."""

import email
import hashlib
import http.client
import io
import json
import os
import urllib.error
import urllib.request
import urllib.response

import jsonschema
import pytest

from pfsrd2 import blog_crawl, blog_images
from pfsrd2.blog_images import canonical, download, run, write_sidecars
from pfsrd2.schema import validate_against_schema

A, B, C = (f"https://cdn.paizo.com/image/content/{n}.jpg" for n in "abc")


@pytest.mark.parametrize(
    "url, expected",
    [
        ("http://static3.paizo.com/image/content/a.jpg", A),
        ("https://paizo.com/image/content/a.jpg?w=300", A),
        ("https://www.paizo.com/image/content/a.jpg", A),
        (A, A),
        ("https://cdn.paizo.com/image/content/Riding Horse.jpg", A[:-5] + "Riding%20Horse.jpg"),
        ("https://cdn.paizo.com/image/content/Riding%20Horse.jpg", A[:-5] + "Riding%20Horse.jpg"),
        ("https://assets.example:443/x/Wyrm.png", "https://assets.example/x/Wyrm.png"),
        ("https://notpaizo.com/a.jpg", "https://notpaizo.com/a.jpg"),
        ("https://cdnpaizo.com/a.jpg", "https://cdnpaizo.com/a.jpg"),
    ],
)
def test_canonical_gives_one_spelling_per_image(url, expected):
    assert canonical(url) == expected


@pytest.mark.parametrize("url", ["data:image/png;base64,AAAA", "ftp://paizo.com/a.jpg"])
def test_canonical_rejects_a_url_that_is_not_web(url):
    with pytest.raises(AssertionError):
        canonical(url)


def test_fetch_identifies_itself_and_returns_the_bytes_and_type(monkeypatch):
    calls = []

    def urlopen(request, timeout):
        calls.append((request.full_url, request.get_header("User-agent"), timeout))
        headers = email.message_from_string("Content-Type: image/png; charset=x")
        return urllib.response.addinfourl(io.BytesIO(b"img"), headers, A)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert blog_images.fetch(A) == (b"img", "image/png")
    assert calls == [(A, blog_crawl.USER_AGENT, 60)]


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


@pytest.mark.parametrize("error", [http.client.IncompleteRead(b""), TimeoutError("slow")])
def test_download_stores_images_and_a_rerun_retries_only_failures(tmp_path, error):
    out, calls, naps = str(tmp_path), [], []
    answers = {
        A: (b"same", "image/jpeg"),
        B: (b"same", "image/jpeg"),
        C: error,
    }
    state = download([A, B, C], out, _fetcher(answers, calls), naps.append, lambda m: None)
    assert naps == [blog_images.DELAY] * 2
    assert state[A]["file"] == state[B]["file"]  # same bytes, one file
    with open(os.path.join(out, state[A]["file"]), "rb") as fp:
        assert fp.read() == b"same"
    assert state[C]["status"].startswith(f"network: {type(error).__name__}")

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


QUIET = {"sleep": lambda s: None, "log": lambda m: None}
URLS = [f"{A}{n:02}" for n in range(3 * blog_images.MAX_FAILURES)]


def test_failures_in_a_row_stop_the_run_with_every_outcome_saved(tmp_path):
    calls = []
    fetch = _fetcher(dict.fromkeys(URLS, _http_error(403)), calls)
    with pytest.raises(SystemExit):
        download(URLS, str(tmp_path), fetch, **QUIET)
    assert calls == URLS[: blog_images.MAX_FAILURES]
    assert set(json.loads((tmp_path / "state.json").read_text())) == set(calls)


@pytest.mark.parametrize(
    "answer", [(b"x", "image/png"), (b"x", "video/mp4"), _http_error(404), _http_error(410)]
)
def test_any_real_answer_restarts_the_count_of_failures(tmp_path, answer):
    calls = []
    answers = dict.fromkeys(URLS, _http_error(403))
    for url in URLS[blog_images.MAX_FAILURES - 1 :: blog_images.MAX_FAILURES]:
        answers[url] = answer
    download(URLS, str(tmp_path), _fetcher(answers, calls), **QUIET)
    assert calls == URLS


def _post(slug, *urls):
    """A saved post whose legacy body shows urls."""
    elements = {
        "legacy_content": {"value": "".join(f'<img src="{u}" alt="a wyrm">' for u in urls)},
        "thumbnail": {"value": []},
        "content": {"images": {}},
        "post_date": {"value": "2009-07-21T07:00:00Z"},
        "tags": {"value": [{"codename": "art", "name": "Art"}]},
        "author": {"value": ["jane"]},
    }
    article = {"system": {"name": "A Post"}, "elements": elements}
    return {"slug": slug, "url": f"https://x/{slug}", "article": article, "components": {}}


@pytest.fixture
def tree(tmp_path):
    """A data dir holding A for post "p", and an empty blog dir and store."""
    paths = [tmp_path / n for n in ("data[1]", "blog[1]", "store")]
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
        "provenance": {"post_slug": "p", "image_url": A.replace("https://cdn", "http://static3")},
    }
    (folder / "a.jpg.json").write_text(json.dumps(sidecar))
    (paths[1] / "state.json").write_text("{}")
    return paths


def _save(blog, *posts):
    for post in posts:
        (blog / f"{post['slug']}.json").write_text(json.dumps(post))


def _store(store, **files):
    """The state after downloading {url name: bytes, or None for a failure}."""
    answers = {
        f"https://cdn.paizo.com/image/content/{n}.jpg": (
            _http_error(404) if data is None else (data, "image/jpeg")
        )
        for n, data in files.items()
    }
    return download(list(answers), str(store), _fetcher(answers, []), **QUIET)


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
    state = _store(store, b=b"new", c=None)
    assert write_sidecars(str(data), str(blog), str(store), state, log=lambda m: None) == 2
    written = _written(data)
    assert set(written) == {"2009/q/a.jpg.json", "2009/q/b.jpg.json"}
    assert (data / "blog_images/2009/q/a.jpg").read_bytes() == b"held"
    assert (data / "blog_images/2009/q/b.jpg").read_bytes() == b"new"
    b = written["2009/q/b.jpg.json"]
    assert written["2009/q/a.jpg.json"]["crawled_at"] == "then"
    assert b["crawled_at"] == state[B]["fetched_at"]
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
    assert write_sidecars(str(data), str(blog), str(store), state, log=lambda m: None) == 0


def test_a_kontent_image_keeps_its_asset_name_and_description(tree):
    data, blog, store = tree
    post = _post("q")
    asset = {"type": "image/jpeg", "url": B, "name": "Wyrm.jpg", "description": "Art by Jane"}
    post["article"]["elements"]["thumbnail"] = {"value": [asset]}
    _save(blog, post)
    state = _store(store, b=b"new")
    write_sidecars(str(data), str(blog), str(store), state, log=lambda m: None)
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
    state = _store(store, b=b"new")
    with pytest.raises(AssertionError, match="unsafe slug"):
        write_sidecars(str(data), str(blog), str(store), state, log=lambda m: None)


def test_a_file_name_is_made_safe(tree):
    data, blog, store = tree
    _save(blog, _post("q", "https://cdn.paizo.com/image/content/Riding Horse (1).jpg"))
    state = _store(store, **{"Riding%20Horse%20%281%29": b"new"})
    write_sidecars(str(data), str(blog), str(store), state, log=lambda m: None)
    assert set(_written(data)) == {"2009/q/Riding_Horse__1_.jpg.json"}


def test_an_invalid_sidecar_stops_the_run_and_writes_nothing(tree):
    data, blog, store = tree
    held = data / "blog_images/2009/p/a.jpg.json"
    held.write_text(held.read_text().replace("0" * 64, "not a hash"))
    _save(blog, _post("q", A))
    with pytest.raises(jsonschema.ValidationError):
        write_sidecars(str(data), str(blog), str(store), {}, log=lambda m: None)
    assert not (data / "blog_images/2009/q").exists()


def test_two_images_with_one_file_name_get_two_sidecars(tree):
    data, blog, store = tree
    other = "https://cdn.paizo.com/image/content/old/b.jpg"
    _save(blog, _post("q", B, other))
    state = _store(store, **{"b": b"one", "old/b": b"two"})
    assert write_sidecars(str(data), str(blog), str(store), state, log=lambda m: None) == 2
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
        return _store(store, b=b"new" if status == "ok" else None)

    result = run(str(data), str(blog), str(store), download=fake, log=lambda m: None)
    assert (result, asked) == (code, [[B]])
    assert len(_written(data)) == (1 if status == "ok" else 0)


@pytest.mark.parametrize("missing, message", [("data", "sidecars"), ("blog", "posts")])
def test_run_refuses_to_start_without_its_inputs(tree, tmp_path, missing, message):
    data, blog, store = tree
    _save(blog, _post("q", B))
    paths = {"data": str(data), "blog": str(blog), missing: str(tmp_path / "nowhere")}
    with pytest.raises(AssertionError, match=message):
        run(paths["data"], paths["blog"], str(store), download=None, log=lambda m: None)


def test_run_creates_its_store(tree, tmp_path):
    data, blog, _ = tree
    _save(blog, _post("p", A))
    out = tmp_path / "new" / "store"
    assert run(str(data), str(blog), str(out), log=lambda m: None) == 0
    assert out.is_dir()


def test_run_holds_its_lock_until_the_sidecars_are_written(tree, monkeypatch):
    data, blog, store = tree
    _save(blog, _post("q", B))
    args = (str(data), str(blog), str(store))
    refused = []

    def second_run(*_, **__):
        with pytest.raises(SystemExit, match="another run holds"):
            run(*args, download=None, log=lambda m: None)
        refused.append(True)
        return {B: {"status": "ok"}}

    monkeypatch.setattr(blog_images, "write_sidecars", second_run)
    run(*args, download=second_run, log=lambda m: None)
    assert refused == [True, True]
