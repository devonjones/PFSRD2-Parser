"""Tests for pfsrd2/domain.py.

_parse takes the text parse_universal returns for a page; run takes whole HTML pages.
"""

import json
import re
from hashlib import md5
from types import SimpleNamespace

import jsonschema
import pytest

from pfsrd2 import domain as domain_module
from pfsrd2.domain import (
    domain_struct_pass,
    find_domain,
)
from pfsrd2.schema import get_schema
from universal.universal import edition_pass, single_section_pass

_ICON = '<a href="PFS.aspx"></a>'
_TITLE = '<a aonid="1" game-obj="Domains">Ambition Domain</a>'
_LEGACY = '<h3 class="title">Legacy Content</h3>'
_SOURCE = '<b>Source</b> <a aonid="1" game-obj="Sources"><i>Core Rulebook pg. 441</i></a><br/>'
_DEITIES = (
    '<b>Deities</b> <u><a aonid="234" game-obj="Deities">Conqueror Worm</a></u>, '
    '<u><a aonid="302" game-obj="Deities">Srikalis, Sritaming, and Sribaril</a></u><br/>'
)


def _spell(aonid, name):
    return f'<u><i><a aonid="{aonid}" game-obj="Spells">{name}</a></i></u>'


def _spells(first, second, label="Domain Spell"):
    return f"<b>{label}</b> {first}; <b>Advanced Domain Spell</b> {second}"


_SPELLS = _spells(_spell(404, "Blind Ambition"), _spell(409, "Competitive Edge"))
_APOCRYPHAL = (
    '<h3 class="title">Apocryphal Domain Spells</h3>'
    '<b>Source</b> <a aonid="129" game-obj="Sources"><i>Dark Archive pg. 142</i></a><br/>'
    'Whispered in secret. <a aonid="1728" game-obj="Rules"><u>Full rules</u></a>.<br/><br/>'
    + _spells(_spell(1170, "Hollow Heart"), "—", "Apocryphal Domain Spell")
)


def _parse(body, title=_TITLE, name=_ICON):
    details = [{"name": name, "type": "section", "sections": [], "text": title + body}]
    struct = single_section_pass(details, "domain")
    domain_struct_pass(struct)
    return struct, find_domain(struct)


def _names(links):
    return [link["name"] for link in links]


@pytest.mark.parametrize("title, name", [(_TITLE, _ICON), ("", _TITLE)])
def test_the_name_drops_the_word_domain(title, name):
    # Without a PFS icon the heading itself holds the title.
    struct, domain = _parse(_SOURCE + _SPELLS + "<br/>You strive.", title, name)
    assert struct["name"] == domain["name"] == "Ambition"
    assert domain["text"] == "You strive."


def test_fields():
    struct, domain = _parse(_SOURCE + _DEITIES + _SPELLS + "<br/>You strive.")
    assert [(s["name"], s["page"]) for s in struct["sources"]] == [("Core Rulebook", 441)]
    assert _names(domain["deities"]) == ["Conqueror Worm", "Srikalis, Sritaming, and Sribaril"]
    assert domain["domain_spell"]["aonid"] == 404
    assert domain["advanced_domain_spell"]["aonid"] == 409
    assert domain["text"] == "You strive."
    assert "apocryphal" not in domain
    jsonschema.validate(domain, _definition("domain"))


@pytest.mark.parametrize("change", [{"game-obj": "Feats"}, {"game-obj": None}, {"aonid": None}])
def test_the_schema_takes_only_links_of_the_right_kind(change):
    apocryphal = _APOCRYPHAL.replace("—", _spell(1171, "Hollow Pride"))
    _, domain = _parse(_SOURCE + _DEITIES + _SPELLS + apocryphal)
    links = [domain["deities"][0]]
    for section in (domain, domain["apocryphal"]):
        links += [section["domain_spell"], section["advanced_domain_spell"]]
    for link in links:
        original = dict(link)
        link.update(change)
        for key in [k for k, v in link.items() if v is None]:
            del link[key]
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(domain, _definition("domain"))
        link.update(original)
    jsonschema.validate(domain, _definition("domain"))


def test_the_schema_takes_no_empty_deities():
    _, domain = _parse(_SOURCE + _SPELLS)
    jsonschema.validate(domain, _definition("domain"))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(dict(domain, deities=[]), _definition("domain"))


def _definition(name):
    schema = get_schema("domain.schema.json")
    return {"$ref": f"#/definitions/{name}", "definitions": schema["definitions"]}


def test_a_link_in_the_text_joins_the_domains_links():
    link = '<a aonid="620" game-obj="Deities">Ravithra</a>'
    _, domain = _parse(_SOURCE + _SPELLS + f"<br/>Forces {link} once controlled.")
    assert domain["text"] == "Forces Ravithra once controlled."
    assert _names(domain["links"]) == ["Ravithra"]
    jsonschema.validate(domain, _definition("domain"))


def test_a_dash_is_no_spell():
    _, domain = _parse(_SOURCE + _spells("—", "—") + "<br/>No information.")
    assert domain["domain_spell"] is None and domain["advanced_domain_spell"] is None


def test_apocryphal_spells_do_not_mix_with_the_domains_own():
    _, domain = _parse(_SOURCE + _SPELLS + "<br/>You strive." + _APOCRYPHAL)
    assert domain["advanced_domain_spell"]["name"] == "Competitive Edge"
    assert domain["text"] == "You strive."
    apocryphal = domain["apocryphal"]
    assert apocryphal["domain_spell"]["name"] == "Hollow Heart"
    assert apocryphal["advanced_domain_spell"] is None
    assert [s["name"] for s in apocryphal["sources"]] == ["Dark Archive"]
    assert "Whispered in secret." in apocryphal["text"] and "<b>" not in apocryphal["text"]
    assert _names(apocryphal["links"]) == ["Full rules"]


@pytest.mark.parametrize("marker, edition", [(_LEGACY, "legacy"), ("", "remastered")])
def test_the_legacy_marker_sets_the_edition(marker, edition):
    struct, _ = _parse(marker + _SOURCE + _SPELLS)
    struct["sections"].remove(find_domain(struct))
    assert edition_pass(struct["sections"]) == edition


@pytest.mark.parametrize(
    "body, message",
    [
        (_SPELLS, "No source found"),
        (_SOURCE + _SPELLS + "<br/><b>Edicts</b> strive", "Unknown label"),
        (_SOURCE + _SPELLS + "<h3>Tenets</h3>", "Unknown heading"),
        (_SOURCE + _SPELLS + '<br/>Ask <a href="PFS.aspx">PFS</a>.', "PFS link with text"),
        (_SOURCE + _spells(_spell(1, "A") + ", " + _spell(2, "B"), "—"), "Expected one spell"),
        (_SOURCE + _spells(_spell(1, "A") + " (rare)", "—"), "Text between the links"),
        (_SOURCE + _spells("none", "—"), "Text between the links"),
        (_SOURCE + _DEITIES.replace("</u>, ", "</u> ") + _SPELLS, "Text between the links"),
        (_SOURCE + _spells('<a aonid="1" game-obj="Feats">A</a>', "—"), "Not a Spells link"),
    ],
)
def test_a_surprise_fails(body, message):
    with pytest.raises(AssertionError, match=message):
        _parse(body)


def test_a_page_without_a_domain_spell_fails():
    with pytest.raises(KeyError, match="domain_spell"):
        _parse(_SOURCE + "You strive.")


@pytest.mark.parametrize(
    "title, message",
    [
        ('<a aonid="1" game-obj="Domains">Ambition</a>', "does not end in Domain"),
        ('<a aonid="1" game-obj="Spells">Ambition Domain</a>', "not its title"),
    ],
)
def test_an_unexpected_title_fails(title, message):
    with pytest.raises(AssertionError, match=message):
        _parse(_SOURCE + _SPELLS, title)


@pytest.mark.parametrize("names, message", [("X", "no subsections"), ("", "Expected one section")])
def test_a_page_of_more_than_one_section_fails(names, message):
    section = {"name": _ICON, "type": "section", "sections": [{"name": n} for n in names]}
    details = [dict(section, text=_TITLE)] * (1 if names else 2)
    with pytest.raises(AssertionError, match=message):
        single_section_pass(details, "domain")


def _page(aonid, body, sidebar=""):
    icon = '<a href="PFS.aspx"><span style="float:left;"><img alt="PFS Limited"></span></a>'
    return (
        f'<html><body><div id="main"><a href="Domains.aspx">Domains</a><hr>{sidebar}\n'
        f'<h1 class="title">{icon}</h1><a href="Domains.aspx?ID={aonid}">Duty Domain</a>'
        f"{body}</div></body></html>"
    )


def _links(html):
    """Turn the aonid and game-obj attributes back into the hrefs AoN writes."""
    return re.sub(r'aonid="(\d+)" game-obj="(\w+)"', r'href="\2.aspx?ID=\1"', html)


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Parse a page to files. The books' editions, dates and licenses come from stubs, not the DB."""

    def set_edition(struct):
        # This stub knows only page 108's book, and overrules that page's Legacy marker.
        if struct["aonid"] == 108:
            struct["edition"] = "remastered"

    def fake_license(kind):
        def build(sources, fallback=None):
            return {"name": kind, "sections": [{"name": s["name"]} for s in sources]}

        return build

    monkeypatch.setattr(domain_module, "set_edition_from_db_pass", set_edition)
    monkeypatch.setattr("pfsrd2.license.book_is_orc", lambda _sources: False)
    monkeypatch.setattr("pfsrd2.license.get_ogl_license", fake_license("OGL"))
    monkeypatch.setattr("pfsrd2.license.get_orc_license", fake_license("ORC"))
    monkeypatch.setattr("universal.supersede.assert_printed_earlier", lambda own, newer: None)
    web = tmp_path / "web" / "Domains"
    web.mkdir(parents=True)

    def _run(pages, aonid):
        for page_id, html in pages.items():
            (web / f"Domains.aspx.ID_{page_id}.html").write_text(html)
        options = SimpleNamespace(
            output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=False
        )
        domain_module.parse_domain(str(web / f"Domains.aspx.ID_{aonid}.html"), options)
        return [json.loads(p.read_text()) for p in (tmp_path / "out").rglob("*.json")]

    return _run


def test_parse_domain_writes_a_valid_record(run):
    sidebar = (
        '<div class="siderbarlook">There is a Remastered version '
        '<a href="Domains.aspx?ID=108&NoRedirect=1">here</a>.</div>'
    )
    text = "<br/>You <u>strive</u>.<br/><br/>And <i>win</i>."
    body = _links(_LEGACY + _SOURCE + _DEITIES + _SPELLS + text + _APOCRYPHAL)
    (record,) = run({38: _page(38, body, sidebar)}, 38)

    assert record["name"] == record["domain"]["name"] == "Duty"
    assert (record["aonid"], record["game-obj"], record["type"]) == (38, "Domains", "domain")
    assert record["edition"] == "legacy" and record["schema_version"] == 1.0
    assert record["pfs"]["availability"] == "Limited"
    assert record["alternate_link"]["aonid"] == 108
    assert record["game-id"] == md5(b"Core Rulebook: 441: Duty").hexdigest()
    assert "sections" not in record
    assert record["domain"]["text"] == "You strive.  \n  \nAnd *win*."
    assert record["domain"]["domain_spell"]["aonid"] == 404
    # A dash is left out, not written as null.
    assert "advanced_domain_spell" not in record["domain"]["apocryphal"]
    books = [{"name": "Core Rulebook"}, {"name": "Dark Archive"}]
    assert record["license"] == {"name": "OGL", "sections": books}
    jsonschema.validate(record, get_schema("domain.schema.json"))


def test_a_superseded_page_writes_nothing(run):
    note = (
        '; <strong><u><a href="Domains.aspx?ID=108">There is a more recent version of this '
        "domain. Click here to view.</a></u></strong><br/>"
    )
    old = _links(_LEGACY + _SOURCE).removesuffix("<br/>") + note
    old += _spells("—", "—") + "<br/>No information provided yet for this domain."
    new = _links(_LEGACY + _SOURCE + _SPELLS) + "<br/>You strive."
    pages = {38: _page(38, old), 108: _page(108, new)}
    assert run(pages, 38) == []
    assert [(r["aonid"], r["edition"]) for r in run(pages, 108)] == [(108, "remastered")]


def test_a_record_that_breaks_the_schema_is_not_written(run):
    no_page = _links(_SOURCE.replace(" pg. 441", "") + _SPELLS) + "<br/>You strive."
    with pytest.raises(jsonschema.ValidationError, match="'page' is a required property"):
        run({108: _page(108, no_page)}, 108)
