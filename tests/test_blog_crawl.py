"""blog_crawl and nuxt_payload on invented payloads (no Paizo text)."""

import json
import os
import re
import urllib.error

import pytest

from pfsrd2 import blog_crawl, blog_listing
from pfsrd2.blog_crawl import crawl, extract, images
from pfsrd2.nuxt_payload import parse


def _page(payload):
    return f"<html><body><script>{payload}</script></body></html>"


def _post(slug, *, legacy="", components="", author="", thumbnail="[]"):
    return (
        "window.__NUXT__=(function(a,b,c){"
        "return {data:[{article:{_raw:{system:{type:a},elements:{"
        f'url_slug:{{type:"url_slug",value:"{slug}"}},'
        f'legacy_content:{{type:"text",value:"{legacy}"}},'
        f'thumbnail:{{type:"asset",value:{thumbnail}}},'
        f'content:{{type:"rich_text",value:b,modular_content:[{components}],images:{{}}}},'
        f'author:{{type:"modular_content",value:[{author}]}}'
        "}}},modular_content:{"
        'comp_1:{_raw:{system:{type:"para"},elements:{image:{type:"asset",value:['
        '{name:"Wyrm.jpg",type:"image/jpeg",url:"https://assets.example/Wyrm.jpg",description:"a wyrm"},'
        '{name:"Wyrm.mp4",type:"video/mp4",url:"https://assets.example/Wyrm.mp4"}]},'
        'more:{type:"modular_content",value:["comp_2"]}}}},'
        'comp_2:{_raw:{system:{type:"para"},elements:{image:{type:"asset",value:[]}}}},'
        'jane:{_raw:{system:{type:"blog_author"},elements:{avatar:{type:"asset",value:['
        '{name:"JaneDoe.jpg",type:"image/jpeg",url:"https://assets.example/JaneDoe.jpg"}]}}}}'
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
            "name": None,
        }
    ]


def test_a_kontent_post_yields_header_and_component_images_and_follows_nested_components():
    thumb = '[{name:"Head.jpg",type:"image/jpeg",url:"https://assets.example/Head.jpg",description:"a header"}]'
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
    nested = '[{name:"Deep.jpg",type:"image/jpeg",url:"https://assets.example/Deep.jpg",description:"deep"}]'
    inline = (
        'images:{"img-1":{image_id:"img-1",url:"https://assets.example/Inline.png",'
        'description:"inline"}}'
    )
    post = (
        _post("n", components='"comp_1"')
        .replace(
            'comp_2:{_raw:{system:{type:"para"},elements:{image:{type:"asset",value:[]}}}}',
            f'comp_2:{{_raw:{{system:{{type:"para"}},elements:{{image:{{type:"asset",value:{nested}}}}}}}}}',
        )
        .replace("images:{}", inline)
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
        with pytest.raises(SystemExit, match="another run"):
            crawl(["b"], str(tmp_path), fetch=None, sleep=None, log=lambda *_: None)
        return _page(_post("a"))

    state = crawl(["a"], str(tmp_path), fetch=nested_crawl, sleep=None, log=lambda *_: None)
    assert state["a"]["status"] == "ok"


def test_img_links_belong_to_their_first_image_and_x_descriptors_rank():
    legacy = (
        "<a href='/full.jpg'><img src='/t1.jpg'><img src='/t2.jpg'></a>"  # one link, two images
        "<a href='/other.png'>text only</a><img src='/after.jpg'>"  # </a> closes the link
        "<img srcset='/a.jpg 1x, /b.jpg 2x' alt='  spaced  '>"
    )
    body = extract(_page(_post("o", legacy=legacy)), "o")
    assert [(i["url"].rsplit("/", 1)[-1], i["alt"]) for i in images(body)] == [
        ("full.jpg", None),
        ("t2.jpg", None),
        ("after.jpg", None),
        ("b.jpg", "spaced"),
    ]


def test_a_srcset_url_with_no_size_ranks_as_1x():
    legacy = "<img srcset='/a.jpg 0.5x, /b.jpg'><img srcset='/c.jpg, /d.jpg 2x'>"
    body = extract(_page(_post("o", legacy=legacy)), "o")
    assert [i["url"].rsplit("/", 1)[-1] for i in images(body)] == ["b.jpg", "d.jpg"]


def test_a_srcset_size_other_than_w_or_x_fails_rather_than_ranking_as_1x():
    body = extract(_page(_post("o", legacy="<img srcset='/a.jpg 100h'>")), "o")
    with pytest.raises(AssertionError, match="srcset '/a.jpg 100h'"):
        images(body)


def test_a_srcset_missing_a_comma_fails_rather_than_dropping_an_image():
    body = extract(_page(_post("o", legacy="<img srcset='/a.jpg 300w /b.jpg 900w'>")), "o")
    with pytest.raises(AssertionError, match="srcset '/a.jpg 300w /b.jpg 900w'"):
        images(body)


def test_an_img_with_no_source_fails_rather_than_vanishing():
    body = extract(_page(_post("o", legacy="<img alt='lost'>")), "o")
    with pytest.raises(AssertionError, match="<img> with no source"):
        images(body)


def test_extract_fails_on_payloads_that_are_not_one_whole_post():
    with pytest.raises(AssertionError, match="0 articles"):
        extract(_page("window.__NUXT__=(function(){return {data:[{}]}}())"), "x")
    two = _post("x").replace("return {data:[{article", "return {data:[{article:{}},{article")
    with pytest.raises(AssertionError, match="2 articles"):
        extract(_page(two), "x")
    with pytest.raises(AssertionError, match="component nope not in payload"):
        extract(_page(_post("x", components='"nope"')), "x")
    with pytest.raises(AssertionError, match="author nobody not in payload"):
        extract(_page(_post("x", author='"nobody"')), "x")


@pytest.mark.parametrize("name", ["url_slug", "thumbnail", "content", "legacy_content", "author"])
def test_extract_names_an_element_the_post_lacks(name):
    post = re.sub(rf"\b{name}:{{type:", "renamed:{type:", _post("x"))
    with pytest.raises(AssertionError, match=f"no \\['{name}'\\]"):
        extract(_page(post), "x")


@pytest.mark.parametrize(
    "path",
    [
        ("legacy_content", "value"),
        ("content", "images"),
        ("thumbnail", "value"),
        ("thumbnail", "value", 0, "name"),
        ("thumbnail", "value", 0, "description"),
    ],
)
def test_images_fails_on_a_missing_key(path):
    thumb = '[{name:"H.jpg",type:"image/jpeg",url:"https://assets.example/H.jpg",description:"h"}]'
    body = extract(_page(_post("x", thumbnail=thumb)), "x")
    *parents, key = path
    found = body["article"]["elements"]
    for part in parents:
        found = found[part]
    del found[key]
    with pytest.raises(KeyError, match=key):
        images(body)


@pytest.mark.parametrize("element, key", [({}, "type"), ({"type": "rich_text"}, "modular_content")])
def test_linked_fails_on_a_missing_key(element, key):
    with pytest.raises(KeyError, match=key):
        blog_crawl._linked(element)


def test_components_that_link_each_other_are_kept_once():
    loop = _post("x", components='"comp_1","comp_1"').replace(
        'comp_2:{_raw:{system:{type:"para"},elements:{image:{type:"asset",value:[]}}}}',
        'comp_2:{_raw:{system:{type:"para"},elements:{back:{type:"modular_content",value:["comp_1"]}}}}',
    )
    body = extract(_page(loop), "x")
    assert sorted(body["components"]) == ["comp_1", "comp_2"]


def test_a_slug_with_a_slash_cannot_make_a_path():
    assert blog_crawl.file_for("a/../b") == "a%2F..%2Fb.json"


def test_run_crawls_sidecar_and_cached_slugs_and_deletes_html_only_when_ok(tmp_path):
    sidecar = tmp_path / "data" / "blog_images" / "2020"
    sidecar.mkdir(parents=True)
    (sidecar / "x.json").write_text(json.dumps({"provenance": {"post_slug": "side"}}))
    out = tmp_path / "web"
    out.mkdir()
    (out / "cached-ok.html").write_text("<html/>")
    (out / "cached-bad.html").write_text("<html/>")
    seen, lines = [], []

    def fake_crawl(slugs, out_dir, log):
        seen.extend(slugs)
        return {s: {"status": "http 500" if s == "cached-bad" else "ok"} for s in slugs}

    status = blog_crawl.run(str(tmp_path / "data"), str(out), crawl=fake_crawl, log=lines.append)
    assert seen == ["cached-bad", "cached-ok", "side"]
    assert sorted(p.name for p in out.iterdir()) == ["cached-bad.html"]
    assert status == 1 and lines[0] == "2 ok, 1 not"
    assert lines[1] == "  'cached-bad': http 500"
    with pytest.raises(AssertionError, match="no blog_images sidecars"):
        blog_crawl.run(str(tmp_path / "empty"), str(out), crawl=fake_crawl, log=lines.append)


def test_run_creates_the_output_directory_before_crawling(tmp_path):
    sidecar = tmp_path / "data" / "blog_images" / "2020"
    sidecar.mkdir(parents=True)
    (sidecar / "x.json").write_text(json.dumps({"provenance": {"post_slug": "side"}}))
    existed = []

    def fake_crawl(slugs, out_dir, log):
        existed.append(os.path.isdir(out_dir))
        return {s: {"status": "ok"} for s in slugs}

    status = blog_crawl.run(
        str(tmp_path / "data"), str(tmp_path / "web"), crawl=fake_crawl, log=lambda *_: None
    )
    assert existed == [True] and status == 0


def test_the_listing_counts_posts_outside_the_crawl_set_by_year():
    posts = [
        {"slug": "a", "date": "2008-03-01T00:00:00Z"},
        {"slug": "b", "date": "2008-07-01T00:00:00Z"},
        {"slug": "c", "date": None},
        {"slug": "known", "date": "2021-01-01T00:00:00Z"},
    ]
    assert blog_listing.by_year(posts, {"known"}) == {"2008": 2, "undated": 1}


def test_the_listing_wants_exactly_one_key_and_stops_on_an_empty_page():
    def bundles(*texts):
        pages = {
            "https://paizo.com/blog": "".join(
                f'<script src="/_nuxt/{i}a.js"></script>' for i in range(len(texts))
            )
        }
        pages.update({f"https://paizo.com/_nuxt/{i}a.js": t for i, t in enumerate(texts)})
        return pages.__getitem__

    def key(n):
        return f'blog:{{projectID:"{"0" * 36}",previewAPI:"p",productionAPI:"k{n}"}}'

    with pytest.raises(AssertionError, match="found 0"):
        blog_listing.find_key(fetch=bundles("none", "none"), sleep=lambda s: None)
    with pytest.raises(AssertionError, match="found 2"):
        blog_listing.find_key(fetch=bundles(key(1) + key(2)), sleep=lambda s: None)
    calls = []

    def empty(url, headers):
        calls.append(url)
        return json.dumps({"items": [], "pagination": {"total_count": 5}})

    with pytest.raises(AssertionError, match="listed 0 of 5"):
        blog_listing.list_posts("p", "k", fetch=empty, sleep=lambda s: None, log=lambda *_: None)
    assert len(calls) == 1  # an empty page ends the listing instead of paging forever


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
    with pytest.raises(AssertionError, match="unknown name 'alert'"):
        parse("window.__NUXT__=(function(a){return {x:alert(1)}}(1))")
    with pytest.raises(AssertionError, match="more arguments than parameters"):
        parse("window.__NUXT__=(function(a){return {x:a}}(1,2))")
    with pytest.raises(AssertionError, match="assignment to bare name"):
        parse("window.__NUXT__=(function(a){a=1;return {x:a}}(1))")
    with pytest.raises(AssertionError, match="expected ','"):
        parse("window.__NUXT__=(function(a){return {x:[1 2]}}(1))")  # a missing separator
    with pytest.raises(AssertionError, match="expected ','"):
        parse("window.__NUXT__=(function(a){return {x:1 y:2}}(1))")


def test_assignments_chain_through_lists_and_objects_and_missing_arguments_are_undefined():
    script = (
        'window.__NUXT__=(function(a,b,c){a[0].x=1;b.k.j=2;b["q"]=3;b[7]=a;'
        'return {a,b,c,s:"one\\\ntwo"}}([{}],{k:{}}))'  # c: no argument; "\<newline>" continues
    )
    out = parse(script)
    assert out["a"] == [{"x": 1}]
    assert out["b"] == {"k": {"j": 2}, "q": 3, "7": [{"x": 1}]}
    assert out["c"] is None and out["s"] == "onetwo"
    chained = parse(
        "window.__NUXT__=(function(a){a[0]={};a[0].y=1;return {a}}({}))"  # a dict reached by [0]
    )
    assert chained == {"a": {"0": {"y": 1}}}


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
