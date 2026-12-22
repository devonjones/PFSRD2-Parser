"""blog_images on invented posts and urls; nothing touches the network."""

import json
import os
import urllib.error

import pytest

from pfsrd2 import blog_images
from pfsrd2.blog_images import canonical, download, run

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
    for code, expected in ((404, len(urls)), (403, blog_images.MAX_FAILURES)):
        calls = []
        fetch = _fetcher({u: _http_error(code) for u in urls}, calls)
        args = (urls, str(tmp_path / str(code)), fetch, lambda s: None, lambda m: None)
        if code == 404:
            download(*args)
        else:
            with pytest.raises(SystemExit):
                download(*args)
        assert len(calls) == expected


def _post(url):
    asset = {"type": "asset", "value": [{"url": url, "description": None}]}
    return {"article": {"elements": {"thumbnail": asset}}, "components": {}}


@pytest.mark.parametrize("status, code", [("ok", 0), ("http 404", 1)])
def test_run_fetches_only_what_pass_1_lacks_and_reports_failure(tmp_path, status, code):
    data, blog = tmp_path / "data", tmp_path / "blog"
    (data / "blog_images" / "2020" / "p").mkdir(parents=True)
    sidecar = {"provenance": {"image_url": A}}
    (data / "blog_images" / "2020" / "p" / "a.jpg.json").write_text(json.dumps(sidecar))
    blog.mkdir()
    (blog / "state.json").write_text("{}")
    (blog / "one.json").write_text(json.dumps(_post(A.replace("cdn", "static1"))))
    (blog / "two.json").write_text(json.dumps(_post(B)))
    asked = []

    def fake(urls, out_dir, log):
        asked.append(urls)
        return {u: {"status": status} for u in urls}

    assert run(str(data), str(blog), "out", download=fake, log=lambda m: None) == code
    assert asked == [[B]]
