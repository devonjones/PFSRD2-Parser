"""A trait page in AoN's markup of late 2026, which opens with a banner (t4hn). The trait is invented."""

import json
from types import SimpleNamespace

from pfsrd2.trait import parse_trait

PAGE = """<html><body><div class="main" id="main">
<div class="agreement-banner-wrapper hide-on-print"><div class="agreement-banner">
<a href="https://www.archivesofnethys.com/movingforward.html">Moving Forward Together</a></div>
<hr></div>
<span class="hide-on-print"></span><span>
<div class="siderbarlook hide-on-print">There is a Legacy version
<a href="Traits.aspx?ID=1&amp;NoRedirect=1">here</a>.</div>
<h1 class="title"><a href="Traits.aspx?ID=2">Glimmering</a></h1>
<b>Source</b> <a href="Sources.aspx?ID=221" class="external-link"><i>Monster Core pg. 7</i></a><br>
It glimmers.<br></span></div></body></html>"""


def _parse(page, tmp_path, monkeypatch, capsys):
    # both read ~/.pfsrd2
    monkeypatch.setattr("pfsrd2.trait.errata_from_book_pass", lambda _struct: None)
    monkeypatch.setattr("pfsrd2.trait.license_pass", lambda _struct: None)
    path = tmp_path / "Traits.aspx.ID_2.html"
    path.write_text(page)
    parse_trait(str(path), SimpleNamespace(stdout=True, dryrun=True, output=None, skip_schema=True))
    return json.loads(capsys.readouterr().out)


def test_a_page_with_the_banner_keeps_its_text_and_its_legacy_link(tmp_path, monkeypatch, capsys):
    record = _parse(PAGE, tmp_path, monkeypatch, capsys)
    assert (record["name"], record["text"]) == ("Glimmering", "It glimmers.")
    assert record["edition"] == "remastered"
    assert record["alternate_link"]["alternate_type"] == "legacy"
    assert record["alternate_link"]["aonid"] == 1
    assert "links" not in record


def test_a_line_inside_the_text_takes_no_words_with_it(tmp_path, monkeypatch, capsys):
    page = PAGE.replace("It glimmers.", "It glimmers. <i>At night<hr>it hums.</i>")
    record = _parse(page, tmp_path, monkeypatch, capsys)
    assert "At night" in record["text"] and "it hums." in record["text"]
