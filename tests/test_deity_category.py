"""Tests for pfsrd2/deity_category.py. run takes a page's body, below the title, and
returns the records it writes."""

import json
from types import SimpleNamespace

import jsonschema
import pytest

from pfsrd2 import deity_category as deity_category_module
from pfsrd2.schema import get_schema

_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=17"><i>Gods &amp; Magic pg. 74</i></a><br>'
_PROSE = 'The rulers of <a style="text-decoration:underline" href="Planes.aspx?ID=1">Hell</a> plot.<br><br>They scheme.<br>'
_NOTE = (
    "<i>Note from Nethys: This category represents a group of deities. "
    "No official description was provided.</i>"
)
_HEADING = '<h3 class="framing">Members</h3>'
_GODS = (
    '<a href="Deities.aspx?ID=25"><u>Asmodeus</u></a>, '
    '<a href="Deities.aspx?ID=26"><u>Dispater, the Iron Lord</u></a>'
)
_MEMBERS = _HEADING + _GODS


def _page(body):
    return (
        '<html><body><div id="main"><span><h1><a href="Deities.aspx">Deities</a></h1></span><hr>'
        '<span><h1 class="title"><a href="DeityCategories.aspx?ID=0">Archdevils\n</a></h1>'
        f"{body}</span></div></body></html>"
    )


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(
        deity_category_module,
        "set_edition_from_db_pass",
        lambda struct: struct.update(edition="legacy"),
    )
    monkeypatch.setattr(
        deity_category_module,
        "license_pass",
        lambda struct: struct.update(license={"type": "section", "name": "**License**"}),
    )

    def _run(body, skip_schema=False):
        page = tmp_path / "DeityCategories.aspx.ID_0.html"
        page.write_text(_page(body))
        options = SimpleNamespace(
            output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=skip_schema
        )
        deity_category_module.parse_deity_category(str(page), options)
        return [json.loads(path.read_text()) for path in (tmp_path / "out").rglob("*.json")]

    return _run


def test_a_page_becomes_a_valid_record(run, tmp_path):
    (record,) = run(_SOURCE + _PROSE + _MEMBERS)
    assert (tmp_path / "out/deity_categories/gods__magic/archdevils.json").exists()
    category = record.pop("deity_category")
    links, members = category.pop("links"), category.pop("members")
    assert category == {
        "type": "stat_block_section",
        "subtype": "deity_category",
        "name": "Archdevils",
        "text": "The rulers of Hell plot.  \n  \nThey scheme.",
    }
    assert [(k["game-obj"], k["aonid"], k["name"]) for k in links] == [("Planes", 1, "Hell")]
    assert [(m["game-obj"], m["aonid"], m["name"]) for m in members] == [
        ("Deities", 25, "Asmodeus"),
        ("Deities", 26, "Dispater, the Iron Lord"),
    ]
    assert [(s["name"], s["page"]) for s in record.pop("sources")] == [("Gods & Magic", 74)]
    assert len(record.pop("game-id")) == 32
    # ID 0 is a real category, so it must survive as a number
    assert record == {
        "name": "Archdevils",
        "type": "deity_category",
        "game-obj": "DeityCategories",
        "aonid": 0,
        "edition": "legacy",
        "schema_version": 1.0,
        "license": {"type": "section", "name": "**License**"},
    }


@pytest.mark.parametrize("prose", [_NOTE, _NOTE + "<br>"])
def test_aons_own_note_is_not_a_description(run, prose):
    (record,) = run(_SOURCE + prose + _MEMBERS)
    assert not {"text", "links"} & set(record["deity_category"])


@pytest.mark.parametrize(
    "prose",
    [
        "",
        "<br>",
        _PROSE + _NOTE,
        _NOTE + "<br>" + _PROSE,
        _NOTE.replace("was provided", "is available"),
        "Nethys Note: no description has been provided for this category.",
    ],
)
def test_a_page_with_neither_a_description_nor_the_exact_note_fails(run, prose):
    with pytest.raises(AssertionError, match="Neither a description nor AoN's note"):
        run(_SOURCE + prose + _MEMBERS)


@pytest.mark.parametrize(
    "body, message",
    [
        (_PROSE + _MEMBERS, "Archdevils has text above its source"),
        ("Sources vary. " + _SOURCE + _PROSE + _MEMBERS, "Archdevils has text above its source"),
        ("<b>Source</b> Gods<br>" + _PROSE + _MEMBERS, "Archdevils has no source"),
        (_SOURCE + _PROSE, r"Expected one Members heading, got \[\]"),
        (_SOURCE + _MEMBERS * 2, "Expected one Members heading"),
        (_SOURCE + _MEMBERS.replace("Members", "Servants"), "Expected one Members heading"),
        (_SOURCE + '<h3 class="title">Legacy Content</h3>' + _MEMBERS, "Expected one Members"),
        (_SOURCE + "<h4>Allies</h4>" + _MEMBERS, "unexpected tags: {'h4'}"),
        (_SOURCE + _NOTE + "<img src='x.png'>" + _MEMBERS, "unexpected tags: {'img'}"),
        (_SOURCE + _MEMBERS + "<img src='x.png'>", "unexpected tags: {'img'}"),
        (_SOURCE + _PROSE + f"<div>{_MEMBERS}</div>More.", "unexpected tags: {'div'}"),
        (_SOURCE + _HEADING, "Text between the links"),
        (_SOURCE + _MEMBERS + ", Mephistopheles", "Text between the links"),
        (_SOURCE + _MEMBERS + "<br>They scheme.", "Text between the links"),
        (_SOURCE + _MEMBERS.replace("Deities", "Domains"), "Not a Deities link"),
        (_SOURCE + "<b>Domains</b> fire<br>" + _MEMBERS, "unexpected tags: {'b'}"),
        (_SOURCE + "One.<hr>Two." + _MEMBERS, "unexpected tags: {'hr'}"),
    ],
)
def test_a_surprise_fails(run, tmp_path, body, message):
    with pytest.raises(AssertionError, match=message):
        run(body)
    assert not (tmp_path / "out").exists()


def test_the_source_line_keeps_its_errata(run):
    errata = '<sup><a href="Sources.aspx?ID=17">2.0</a></sup><br>'
    (record,) = run(_SOURCE.replace("<br>", errata) + _PROSE + _MEMBERS)
    (source,) = record["sources"]
    assert (source["name"], source["page"]) == ("Gods & Magic", 74)
    assert (source["errata"]["aonid"], source["errata"]["name"]) == (17, "2.0")


def test_a_link_to_a_newer_printing_is_followed(run):
    note = (
        ' <strong><a href="DeityCategories.aspx?ID=5">There is a more recent version of this '
        "category. Click here to view.</a></strong><br>"
    )
    with pytest.raises(AssertionError, match="DeityCategories.aspx.ID_5.html was not scraped"):
        run(_SOURCE.replace("<br>", note) + _PROSE + _MEMBERS)


def test_another_editions_link_fails(run, tmp_path):
    """No category has one, so the schema has no place for it."""
    body = _SOURCE + _MEMBERS
    sidebar = (
        '<div>There is a Remastered version <a href="DeityCategories.aspx?ID=1">here</a>.</div>'
    )
    page = tmp_path / "DeityCategories.aspx.ID_0.html"
    page.write_text(
        _page(body).replace('<span><h1 class="title">', f'<span>{sidebar}<h1 class="title">')
    )
    options = SimpleNamespace(
        output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=False
    )
    with pytest.raises(AssertionError, match="Expected one section, got 2"):
        deity_category_module.parse_deity_category(str(page), options)


def test_a_book_of_unknown_edition_fails(run, monkeypatch):
    def look_up(struct):
        assert "edition" in struct, "could not resolve edition"

    monkeypatch.setattr(deity_category_module, "set_edition_from_db_pass", look_up)
    with pytest.raises(AssertionError, match="could not resolve edition"):
        run(_SOURCE + _PROSE + _MEMBERS)


def test_the_schema_check_can_be_skipped(run, monkeypatch):
    def fail(*_):
        raise jsonschema.ValidationError("checked")

    monkeypatch.setattr(deity_category_module, "validate_against_schema", fail)
    with pytest.raises(jsonschema.ValidationError, match="checked"):
        run(_SOURCE + _PROSE + _MEMBERS)
    (record,) = run(_SOURCE + _PROSE + _MEMBERS, skip_schema=True)
    assert "schema_version" not in record


def _change_member(record, **change):
    member = record["deity_category"]["members"][0]
    member.update(change)
    for key in [k for k, v in member.items() if v is None]:
        del member[key]


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r["deity_category"].update(members=[]),
        lambda r: r["deity_category"]["members"].append(r["deity_category"]["members"][0]),
        lambda r: r["deity_category"].update(domain="x"),
        lambda r: r["deity_category"].update(subtype="deity"),
        lambda r: r["deity_category"].update(type="section"),
        lambda r: r["deity_category"].update(text=""),
        lambda r: _change_member(r, **{"game-obj": "Domains"}),
        lambda r: _change_member(r, **{"game-obj": None}),
        lambda r: _change_member(r, aonid=None),
        lambda r: _change_member(r, domain="x"),
        lambda r: r.update(type="deity"),
        lambda r: r.update({"game-obj": "Deities"}),
        lambda r: r.update(edition="remaster"),
        lambda r: r.update(schema_version=1.1),
        lambda r: r.update(pfs="x"),
    ],
)
def test_the_schema_takes_nothing_else(run, change):
    (record,) = run(_SOURCE + _PROSE + _MEMBERS)
    schema = get_schema("deity_category.schema.json")
    jsonschema.validate(record, schema)
    change(record)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(record, schema)


def test_every_field_but_the_description_is_required(run):
    (record,) = run(_SOURCE + _PROSE + _MEMBERS)
    schema = get_schema("deity_category.schema.json")
    for part, optional in ((record, set()), (record["deity_category"], {"text", "links"})):
        for key in list(part):
            value = part.pop(key)
            if key in optional:
                jsonschema.validate(record, schema)
            else:
                with pytest.raises(jsonschema.ValidationError, match=f"'{key}' is a required"):
                    jsonschema.validate(record, schema)
            part[key] = value


def test_every_field_has_a_type(run):
    (record,) = run(_SOURCE + _PROSE + _MEMBERS)
    schema = get_schema("deity_category.schema.json")
    category = record["deity_category"]
    for part in (record, category, category["members"][0]):
        for key, value in list(part.items()):
            part[key] = None
            with pytest.raises(jsonschema.ValidationError):
                jsonschema.validate(record, schema)
            part[key] = value


def test_the_schema_takes_both_editions(run):
    (record,) = run(_SOURCE + _PROSE + _MEMBERS)
    for edition in ("legacy", "remastered"):
        record["edition"] = edition
        jsonschema.validate(record, get_schema("deity_category.schema.json"))
