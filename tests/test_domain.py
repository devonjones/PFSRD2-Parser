"""Tests for pfsrd2/domain.py. Each input is the text parse_universal returns for a Domains page."""

import jsonschema
import pytest

from pfsrd2 import domain as domain_module
from pfsrd2.domain import (
    domain_license_pass,
    domain_struct_pass,
    find_domain,
    restructure_domain_pass,
)
from pfsrd2.schema import get_schema
from universal.universal import edition_pass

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
    struct = restructure_domain_pass(details)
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


def _definition(name):
    schema = get_schema("domain.schema.json")
    return {"$ref": f"#/definitions/{name}", "definitions": schema["definitions"]}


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
        (_SOURCE + _spells(_spell(1, "A") + ", " + _spell(2, "B"), "—"), "Expected one spell"),
        (_SOURCE + _spells(_spell(1, "A") + " (rare)", "—"), "Text between the links"),
        (_SOURCE + _spells("none", "—"), "Text between the links"),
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


@pytest.mark.parametrize(
    "apocryphal, books",
    [
        (["Dark Archive"], ["Core Rulebook", "Dark Archive"]),
        (["Core Rulebook"], ["Core Rulebook"]),
        (None, ["Core Rulebook"]),
    ],
)
def test_the_apocryphal_book_joins_the_license(monkeypatch, apocryphal, books):
    licensed = []
    monkeypatch.setattr(domain_module, "license_pass", lambda _, sources: licensed.extend(sources))
    monkeypatch.setattr(domain_module, "license_consolidation_pass", lambda _: None)
    struct = {"sources": [{"name": "Core Rulebook"}], "domain": {}}
    if apocryphal:
        struct["domain"]["apocryphal"] = {"sources": [{"name": n} for n in apocryphal]}
    domain_license_pass(struct)
    assert [book["name"] for book in licensed] == books
    assert [book["name"] for book in struct["sources"]] == ["Core Rulebook"]


def test_a_subsection_fails():
    details = [{"name": _ICON, "type": "section", "sections": [{"name": "X"}], "text": _TITLE}]
    with pytest.raises(AssertionError, match="no subsections"):
        restructure_domain_pass(details)
