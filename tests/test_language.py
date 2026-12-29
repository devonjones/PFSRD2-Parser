"""Tests for pfsrd2/language.py.

_parse takes the text parse_universal returns for a page; run takes whole HTML pages.
"""

import json
import re
from hashlib import md5
from types import SimpleNamespace

import jsonschema
import pytest

from pfsrd2 import language as language_module
from pfsrd2.language import find_language, language_struct_pass
from pfsrd2.schema import get_schema
from universal.universal import single_section_pass

_LEGACY = '<h3 class="title">Legacy Content</h3>'
_SOURCE = '<b>Source</b> <a aonid="1" game-obj="Sources"><i>Core Rulebook pg. 65</i></a><br/>'
_SPEAKERS = "The below entries contain speakers of Hallit."
_NO_SPEAKERS = "No speakers of this language can be found in the Archives."


def _link(aonid, game_obj, name):
    return f'<a aonid="{aonid}" game-obj="{game_obj}"><u>{name}</u></a>'


def _list(name, *entries, count=None):
    count = len(entries) if count is None else count
    return f'<h2 class="title">{name} ({count})</h2>{", ".join(entries)}'


_ANCESTRIES = _list("Ancestries", _link(6, "Ancestries", "Human"))
_CREATURES = _list("Creatures", _link(1, "NPCs", "Amiri"), _link(2, "Monsters", "Frost Giant"))
_REGIONS = _list("Regions", "Broken Lands", "Saga Lands") + " "


def _parse(body, name="Hallit"):
    struct = single_section_pass(
        [{"name": name, "type": "section", "sections": [], "text": body}], "language"
    )
    language_struct_pass(struct)
    return struct, find_language(struct)


@pytest.mark.parametrize("speakers", [_ANCESTRIES, _CREATURES, _ANCESTRIES + _CREATURES])
def test_the_regions_stay_and_the_speakers_go(speakers):
    struct, language = _parse(_SOURCE + _SPEAKERS + " " + speakers + _REGIONS)
    assert [(s["name"], s["page"]) for s in struct["sources"]] == [("Core Rulebook", 65)]
    assert language == {
        "type": "stat_block_section",
        "subtype": "language",
        "name": "Hallit",
        "regions": ["Broken Lands", "Saga Lands"],
    }


@pytest.mark.parametrize(
    "regions, expected", [("", None), (_REGIONS, ["Broken Lands", "Saga Lands"])]
)
def test_a_language_nobody_speaks(regions, expected):
    struct, language = _parse(_SOURCE + _NO_SPEAKERS + regions, "Jistka\n")
    assert struct["name"] == language["name"] == "Jistka"
    assert language["regions"] == expected


@pytest.mark.parametrize(
    "body, message",
    [
        (_SPEAKERS + _CREATURES, "Hallit has no source"),
        (_SOURCE + _SPEAKERS + _list("Feats", _link(1, "Feats", "A")), "Unknown heading"),
        (_SOURCE + _SPEAKERS + _CREATURES.replace(" (2)", ""), "Unknown heading"),
        (_SOURCE + _NO_SPEAKERS + _REGIONS.replace("(2)", "(2) more"), "Unknown heading"),
        (_SOURCE + _SPEAKERS + _CREATURES * 2, "Two Creatures lists"),
        (_SOURCE + _SPEAKERS + _list("Creatures", _link(1, "NPCs", "A"), count=2), "says 2"),
        (_SOURCE + _NO_SPEAKERS + _list("Regions", "Saga Lands", count=2), "says 2"),
        (_SOURCE + _NO_SPEAKERS + _list("Regions", "Saga Lands", "High Seas", count=1), "says 1"),
        (_SOURCE + f"<i>{_NO_SPEAKERS}</i>", "unknown text"),
        (
            _SOURCE + _SPEAKERS + _list("Creatures", _link(1, "Ancestries", "Human")),
            "Not a Monsters or NPCs link",
        ),
        (
            _SOURCE + _SPEAKERS + _list("Ancestries", _link(1, "Monsters", "Frost Giant")),
            "Not a Ancestries link",
        ),
        (_SOURCE + _SPEAKERS + _list("Creatures", "Amiri"), "Text between the links"),
        (_SOURCE + _SPEAKERS, "unknown text"),
        (_SOURCE + _NO_SPEAKERS[:-1], "unknown text"),
        (_SOURCE + _NO_SPEAKERS + _CREATURES, "unknown text"),
        (_SOURCE + _SPEAKERS + " It is old." + _CREATURES, "unknown text"),
        (_SOURCE + _SPEAKERS.replace("Hallit", "Skald") + _CREATURES, "unknown text"),
        (_SOURCE + "<b>Script</b> runes<br/>" + _SPEAKERS + _CREATURES, "unknown text"),
    ],
)
def test_a_surprise_fails(body, message):
    with pytest.raises(AssertionError, match=message):
        _parse(body)


def test_find_language_passes_over_other_sections():
    language = {"name": "Hallit", "subtype": "language"}
    assert find_language({"sections": [{"name": "Legacy Content"}, language]}) is language


@pytest.mark.parametrize("names, message", [("X", "no subsections"), ("", "Expected one section")])
def test_a_page_of_more_than_one_section_fails(names, message):
    section = {"name": "Hallit", "type": "section", "sections": [{"name": n} for n in names]}
    details = [dict(section, text=_SOURCE)] * (1 if names else 2)
    with pytest.raises(AssertionError, match=message):
        single_section_pass(details, "language")


def _page(body, sidebar=""):
    """A whole page; its aonid and game-obj attributes become the hrefs AoN writes."""
    body = re.sub(r'aonid="(\d+)" game-obj="(\w+)"', r'href="\2.aspx?ID=\1"', sidebar + "{}" + body)
    return (
        '<html><body><div id="main"><span><h1><a href="Languages.aspx">Languages</a></h1></span><hr>'
        f"<span>{body.format('<h1 class=title>Hallit</h1>')}</span></div></body></html>"
    )


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Parse a page to files. The books' editions and licenses come from stubs, not the DB."""

    def set_edition(struct):
        if struct["sources"][0]["name"] == "Bestiary":
            struct["edition"] = "legacy"

    monkeypatch.setattr(language_module, "set_edition_from_db_pass", set_edition)
    monkeypatch.setattr("pfsrd2.license.book_is_orc", lambda _sources: False)
    for kind in ("ogl", "orc"):
        monkeypatch.setattr(
            f"pfsrd2.license.get_{kind}_license",
            lambda _sources, _fallback=None: {"name": "<b>Core Rulebook</b>"},
        )

    def _run(html, skip_schema=False):
        page = tmp_path / "Languages.aspx.ID_37.html"
        page.write_text(html)
        options = SimpleNamespace(
            output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=skip_schema
        )
        language_module.parse_language(str(page), options)
        return [json.loads(path.read_text()) for path in (tmp_path / "out").rglob("*.json")]

    return _run


_SIDEBAR = (
    '<div class="siderbarlook">There is a Remastered version '
    '<a href="Languages.aspx?ID=167&amp;NoRedirect=1">here</a>.</div>'
)
_NOTE = (
    '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Characters from Absalom have it<br/><br/>'
)


def test_parse_language_writes_a_valid_record(run):
    (record,) = run(_page(_LEGACY + _SOURCE + _NOTE + _SPEAKERS + _CREATURES + _REGIONS, _SIDEBAR))
    assert record["name"] == record["language"]["name"] == "Hallit"
    assert (record["aonid"], record["game-obj"], record["type"]) == (37, "Languages", "language")
    assert record["edition"] == "legacy" and record["schema_version"] == 1.0
    assert record["pfs"]["availability"] == "Not listed"
    assert record["pfs"]["note"] == "Characters from Absalom have it"
    assert record["alternate_link"]["aonid"] == 167
    assert record["game-id"] == md5(b"Core Rulebook: 65: Hallit").hexdigest()
    assert record["language"]["regions"] == ["Broken Lands", "Saga Lands"]
    assert record["license"]["name"] == "**Core Rulebook**"
    assert "sections" not in record


def test_a_page_with_no_marker_is_remastered(run):
    (record,) = run(_page(_SOURCE + _NO_SPEAKERS))
    assert record["edition"] == "remastered"
    assert "alternate_link" not in record and "regions" not in record["language"]


def test_a_pfs_icon_fails(run):
    icon = '<a href="PFS.aspx"><span><img alt="PFS Standard"></span></a>'
    with pytest.raises(AssertionError, match="PFS.aspx"):
        run(_page(_SOURCE + _NO_SPEAKERS).replace("Hallit</h1>", f"{icon}Hallit</h1>"))


def test_the_books_edition_overrules_the_page(run):
    (record,) = run(_page(_SOURCE.replace("Core Rulebook", "Bestiary") + _NO_SPEAKERS))
    assert record["edition"] == "legacy"


def test_the_schema_check_can_be_skipped(run):
    page = _page(_SOURCE + _NO_SPEAKERS + _list("Regions", "Atlantis"))
    (record,) = run(page, skip_schema=True)
    assert record["language"]["regions"] == ["Atlantis"] and "schema_version" not in record


def test_an_unknown_region_is_not_written(run, tmp_path):
    regions = _list("Regions", "Saga Lands", "Atlantis")
    with pytest.raises(jsonschema.ValidationError, match="'Atlantis' is not one of"):
        run(_page(_SOURCE + _NO_SPEAKERS + regions))
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "change",
    [{"regions": []}, {"regions": ["Saga Lands"] * 2}, {"text": "x"}, {"subtype": "domain"}],
)
def test_the_schema_takes_nothing_else(change):
    _, language = _parse(_SOURCE + _NO_SPEAKERS + _REGIONS)
    schema = get_schema("language.schema.json")
    definition = {"$ref": "#/definitions/language", "definitions": schema["definitions"]}
    jsonschema.validate(language, definition)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**language, **change}, definition)


def test_the_other_edition_is_a_language():
    schema = get_schema("language.schema.json")
    definition = {"$ref": "#/definitions/alternate_link", "definitions": schema["definitions"]}
    jsonschema.validate({"game-obj": "Languages", "aonid": 1}, definition)
    with pytest.raises(jsonschema.ValidationError, match="'Spells' is not one of"):
        jsonschema.validate({"game-obj": "Spells", "aonid": 1}, definition)
