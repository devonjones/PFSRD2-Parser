"""blog_crawl and nuxt_payload on invented payloads (no Paizo text)."""

import json
import urllib.error

import pytest

from pfsrd2 import blog_crawl
from pfsrd2.blog_crawl import crawl, extract, images
from pfsrd2.nuxt_payload import parse


def _page(payload):
    return f"<html><body><script>{payload}</script></body></html>"


def _post(slug, *, legacy="", components="", author="", thumbnail="[]", extra=""):
    return (
        "window.__NUXT__=(function(a,b,c){"
        + extra
        + "return {data:[{article:{_raw:{system:{type:a},elements:{"
        f'url_slug:{{type:"url_slug",value:"{slug}"}},'
        f'legacy_content:{{type:"text",value:"{legacy}"}},'
        f'thumbnail:{{type:"asset",value:{thumbnail}}},'
        f'content:{{type:"rich_text",value:b,modular_content:[{components}]}},'
        f'author:{{type:"modular_content",value:[{author}]}}'
        "}}},modular_content:{"
        'comp_1:{_raw:{system:{type:"para"},elements:{image:{type:"asset",value:['
        '{name:"Wyrm.jpg",url:"https://assets.example/Wyrm.jpg",description:"a wyrm"}]},'
        'more:{type:"modular_content",value:["comp_2"]}}}},'
        'comp_2:{_raw:{system:{type:"para"},elements:{image:{type:"asset",value:[]}}}},'
        'jane:{_raw:{system:{type:"blog_author"},elements:{avatar:{type:"asset",value:['
        '{name:"JaneDoe.jpg",url:"https://assets.example/JaneDoe.jpg"}]}}}}'
        "}}]}"
        '}("blog_entry","\\u003Cp\\u003Ehi\\u003C\\u002Fp\\u003E",void 0))'
    )


def test_a_legacy_post_yields_its_body_images_with_absolute_urls():
    body = extract(
        _page(_post("old-post", legacy="<p><img src='/image/content/Wyrm_180.jpeg'></p>")),
        "old-post",
    )
    assert images(body) == [
        {
            "era": "legacy",
            "role": "body",
            "url": "https://cdn.paizo.com/image/content/Wyrm_180.jpeg",
            "alt": None,
        }
    ]


def test_a_kontent_post_yields_header_and_component_images_and_follows_nested_components():
    thumb = '[{name:"Head.jpg",url:"https://assets.example/Head.jpg",description:"a header"}]'
    body = extract(
        _page(_post("new-post", components='"comp_1"', author='"jane"', thumbnail=thumb)),
        "new-post",
    )
    assert sorted(body["components"]) == ["comp_1", "comp_2"]
    assert [(i["role"], i["url"].rsplit("/", 1)[-1], i["alt"]) for i in images(body)] == [
        ("header", "Head.jpg", "a header"),
        ("body", "Wyrm.jpg", "a wyrm"),
    ]
    assert body["avatars"] == ["JaneDoe.jpg"]  # kept for classifying, never an image of the post
    assert body["article"]["elements"]["content"]["value"] == "<p>hi</p>"


def test_legacy_img_variants_take_the_biggest_rendition_unescaped_with_alt():
    legacy = (
        '<p><img src=/image/a.jpg alt=\\"An A\\"></p>'  # unquoted src
        "<img data-src='//cdn.example/b.png?w=1&amp;h=2' src='data:,'>"  # lazy, &amp;
        "<img srcset='/c-300.jpg 300w, /c-900.jpg 900w, /c-600.jpg 600w' src='/c-300.jpg'>"
        "<a href='/image/d-full.jpg'><img src='/image/d-thumb.jpg' alt=''></a>"  # linked full size
        "<a href='/blog/other-post'><img src='/image/e.gif'></a>"  # a link that isn't an image
        "<img alt='no source'>"
    )
    body = extract(_page(_post("old", legacy=legacy)), "old")
    assert [(i["url"], i["alt"]) for i in images(body)] == [
        ("https://cdn.paizo.com/image/a.jpg", "An A"),
        ("https://cdn.example/b.png?w=1&h=2", None),
        ("https://cdn.paizo.com/c-900.jpg", None),
        ("https://cdn.paizo.com/image/d-full.jpg", None),
        ("https://cdn.paizo.com/image/e.gif", None),
    ]


def test_nested_component_assets_and_inline_rich_text_images_are_body_images():
    nested = '[{name:"Deep.jpg",url:"https://assets.example/Deep.jpg",description:"deep"}]'
    inline = (
        'images:{"img-1":{image_id:"img-1",url:"https://assets.example/Inline.png",'
        'description:"inline"}},'
    )
    post = (
        _post("n", components='"comp_1"')
        .replace(
            'comp_2:{_raw:{system:{type:"para"},elements:{image:{type:"asset",value:[]}}}}',
            f'comp_2:{{_raw:{{system:{{type:"para"}},elements:{{image:{{type:"asset",value:{nested}}}}}}}}}',
        )
        .replace('content:{type:"rich_text",', "content:{" + inline + 'type:"rich_text",')
    )
    assert [
        (i["role"], i["url"].rsplit("/", 1)[-1]) for i in images(extract(_page(post), "n"))
    ] == [
        ("body", "Wyrm.jpg"),
        ("body", "Deep.jpg"),
        ("body", "Inline.png"),
    ]


def test_a_second_crawl_of_the_same_directory_refuses_to_start(tmp_path):
    def nested_crawl(url):
        with pytest.raises(SystemExit, match="another crawl"):
            crawl(["b"], str(tmp_path), fetch=None, sleep=None, log=lambda *_: None)
        return _page(_post("a"))

    state = crawl(["a"], str(tmp_path), fetch=nested_crawl, sleep=None, log=lambda *_: None)
    assert state["a"]["status"] == "ok"


def test_a_payload_for_a_different_post_fails():
    with pytest.raises(AssertionError, match="payload is for 'other'"):
        extract(_page(_post("other")), "asked-for")


def test_the_payload_parser_handles_nuxt_data_forms():
    script = (
        "window.__NUXT__=(function(a,b,c){a[0]={x:b};c.k=Array(2);"
        'return {list:a,obj:c,when:new Date(5),none:void 0,s:"\\u002F",n:-1.5e2,t:true,b}}([],"v",{}))'
    )
    assert parse(script) == {
        "list": [{"x": "v"}],
        "obj": {"k": [None, None]},
        "when": {"$date": 5},
        "none": None,
        "s": "/",
        "n": -150.0,
        "t": True,
        "b": "v",
    }


def test_the_payload_parser_reads_js_escapes_and_finds_the_arguments_past_tricky_strings():
    script = (
        'window.__NUXT__=(function(a,b){a[1]="}(";'
        'return {s:"\\x41\\u{1F409}\\uD83D\\uDC09\\v\\\'",t:"}(1)",a,b}}({},"x"))'
    )
    assert parse(script) == {
        "s": "A\U0001F409\U0001F409\v'",
        "t": "}(1)",
        "a": {"1": "}("},  # JS object keys are strings
        "b": "x",
    }


def test_the_payload_parser_rejects_anything_but_data():
    with pytest.raises(AssertionError):
        parse("window.__NUXT__=(function(a){return {x:alert(1)}}(1))")  # a call
    with pytest.raises(AssertionError):
        parse("window.__NUXT__=(function(a){return {x:a}}(1,2))")  # more arguments than parameters
    with pytest.raises(AssertionError):
        parse("window.__NUXT__=(function(a){a=1;return {x:a}}(1))")  # rebinding a name


def test_the_crawl_resumes_records_gone_posts_and_paces_itself(tmp_path):
    pages = {"a": _page(_post("a")), "b": _page(_post("b"))}
    fetched, slept = [], []

    def fetch(url):
        slug = url.rsplit("/", 1)[-1]
        fetched.append(slug)
        if slug == "gone":
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        if slug == "flaky":
            raise urllib.error.URLError("timed out")
        if slug == "odd":
            return "<html>no payload</html>"
        return pages[slug]

    state = crawl(
        ["a", "gone", "flaky", "odd", "b"],
        str(tmp_path),
        fetch=fetch,
        sleep=slept.append,
        log=lambda *_: None,
    )
    assert state == {
        "a": {"status": "ok", "images": 0},
        "gone": {"status": "http 404"},
        "flaky": {"status": "network: URLError: <urlopen error timed out>"},
        "odd": {"status": "unparsed: AssertionError: odd: no Nuxt payload"},
        "b": {"status": "ok", "images": 0},
    }
    assert slept == [blog_crawl.DELAY] * 4
    saved = json.loads((tmp_path / "a.json").read_text())
    assert saved["slug"] == "a" and saved["url"] == blog_crawl.BASE + "a" and "article" in saved
    assert not list(tmp_path.glob("*.html"))  # full HTML is never kept
    fetched.clear()
    crawl(
        ["a", "gone", "flaky", "odd", "b"],
        str(tmp_path),
        fetch=fetch,
        sleep=slept.append,
        log=lambda *_: None,
    )
    assert fetched == ["gone", "flaky", "odd"]  # done posts are skipped; the rest are retried


def test_a_slug_that_is_a_title_is_url_encoded():
    assert (
        blog_crawl.url_for("Sale - Save 25% Now")
        == blog_crawl.BASE + "Sale%20-%20Save%2025%25%20Now"
    )
    assert blog_crawl.url_for("plain-slug") == blog_crawl.BASE + "plain-slug"


def test_any_error_reading_a_page_is_recorded_not_fatal(tmp_path):
    bad_list_key = (
        "window.__NUXT__=(function(a){a.k=1;return {data:[]}}([]))"  # a list given a string key
    )
    state = crawl(
        ["broken"],
        str(tmp_path),
        fetch=lambda url: _page(bad_list_key),
        sleep=lambda s: None,
        log=lambda *_: None,
    )
    assert state["broken"]["status"].startswith("unparsed: AssertionError: a: list given key 'k'")
    assert not (tmp_path / "broken.json").exists()


def test_the_listing_finds_the_key_in_the_bundle_and_pages_every_post():
    from pfsrd2 import blog_listing

    project = "00000000-0000-0000-0000-000000000000"
    bundle = f'x={{blog:{{projectID:"{project}",previewAPI:"p",productionAPI:"invented-key"}},faqs:{{}}}}'
    pages = {
        "https://paizo.com/blog": '<script src="/_nuxt/aa.js"></script><script src="/_nuxt/bb.js"></script>',
        "https://paizo.com/_nuxt/aa.js": "nothing here",
        "https://paizo.com/_nuxt/bb.js": bundle,
    }
    assert blog_listing.find_key(fetch=pages.__getitem__, sleep=lambda s: None) == (
        project,
        "invented-key",
    )

    def item(n):
        return {
            "system": {"name": f"Post {n}", "codename": f"post_{n}"},
            "elements": {
                "url_slug": {"value": f"post-{n}"},
                "post_date": {"value": f"200{n}-01-01T00:00:00Z"},
            },
        }

    seen = []

    def fetch(url, headers):
        seen.append((url, headers))
        skip = int(url.split("skip=")[1].split("&")[0])
        items = [item(1), item(2)] if skip == 0 else [item(3)]
        return json.dumps({"items": items, "pagination": {"total_count": 3}})

    blog_listing.PAGE, old = 2, blog_listing.PAGE
    try:
        posts = blog_listing.list_posts(
            project, "invented-key", fetch=fetch, sleep=lambda s: None, log=lambda *_: None
        )
    finally:
        blog_listing.PAGE = old
    assert [p["slug"] for p in posts] == ["post-1", "post-2", "post-3"]
    assert posts[0] == {
        "slug": "post-1",
        "date": "2001-01-01T00:00:00Z",
        "title": "Post 1",
        "codename": "post_1",
    }
    assert all(h == {"Authorization": "Bearer invented-key"} for _, h in seen) and len(seen) == 2
