"""data/blog_book_pages.json: the book pages that print a blog image's whole picture (PFSRD2-Parser-tc4y).

One record per blog image, keyed by the sha256 its blog_images sidecar carries,
each pair checked by eye. `book` is the corpus manifest's `book` value. `page` is
the number printed on the page; a page without one has `pdf_page`, its 1-based
place in the PDF. Crops and composites are not looked for, so an image that is
missing here may still come from a book.
"""

import re

from pfsrd2.data import get_data


def test_blog_book_pages_shape():
    records = get_data("blog_book_pages.json")
    assert records
    shas = [r["sha256"] for r in records]
    assert shas == sorted(set(shas))
    for r in records:
        assert r.keys() == {"sha256", "match", "books"}, r
        assert re.fullmatch(r"[0-9a-f]{64}", r["sha256"]), r
        assert r["match"] == "whole", r
        assert r["books"], r
        for b in r["books"]:
            assert re.fullmatch(r"(PZO|ROW)[0-9A-Z]+(-\d+)?", b["book"]), r
            if "page" in b:
                assert b.keys() == {"book", "page"}, r
                assert re.fullmatch(r"[1-9]\d{0,2}", b["page"]), r
            else:
                assert b.keys() == {"book", "pdf_page"}, r
                assert isinstance(b["pdf_page"], int) and b["pdf_page"] > 0, r
        assert len({tuple(b.items()) for b in r["books"]}) == len(r["books"]), r
