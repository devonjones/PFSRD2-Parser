"""Tests for pfsrd2/plane.py.

_parse takes the text and subtitle parse_universal returns for Maelstrom; run takes whole HTML pages.
"""

import json
import re
from types import SimpleNamespace

import jsonschema
import pytest

from pfsrd2 import plane as plane_module
from pfsrd2.plane import find_plane, plane_struct_pass
from pfsrd2.schema import get_schema
from universal.universal import sidebar_fields, single_section_pass


def _link(aonid, game_obj, name):
    return f'<a aonid="{aonid}" game-obj="{game_obj}">{name}</a>'


_LEGACY = '<h3 class="title">Legacy Content</h3>'
_BADGE = '<span class="traitalignment"><a aonid="95" game-obj="Rules">CN</a></span>'
_TRAIT = '<span class="trait"><a aonid="282" game-obj="Traits">Metamorphic</a></span>'
_SOURCE = '<br/><b>Source</b> <a aonid="22" game-obj="Sources"><i>Gamemastery Guide pg. 144</i></a>'
_CATEGORY = "<br/><b>Category</b> Outer Sphere Planes"
_GODS = f"<br/><b>Divinities</b> {_link(32, 'Deities', 'Besmara')}, orc pantheon"
_NATIVES = (
    f"<br/><b>Native Inhabitants</b> {_link(82, 'MonsterFamilies', 'proteans')}, "
    f"{_link(758, 'Monsters', 'petitioners')} (the shapeless), and other "
    f"{_link(160, 'Traits', 'undead')}"
)
_STATS = _SOURCE + _CATEGORY + _GODS + _NATIVES
_PROSE = f"<hr/>Home of {_link(28, 'MonsterFamilies', 'demons')}.<br/><br/>It drifts.<br/>"
_SIDEBAR = (
    r'<div class="sidebar"><div><h2><img alt="Sidebar - Additional Lore" '
    r'src="Images\Icons\Lore.png"/> Galisemni</h2>A city in the '
    f"{_link(19, 'Planes', 'Maelstrom')}.</div></div>"
)


def _parse(text, kind="Plane"):
    section = {"name": _link(19, "Planes", " Maelstrom"), "subname": kind, "text": text}
    struct = single_section_pass([{**section, "type": "section", "sections": []}], "plane")
    plane_struct_pass(struct)
    return struct, find_plane(struct)


def _entries(members):
    return [
        (m["subtype"], m["name"], m["link"] and (m["link"]["game-obj"], m["link"]["aonid"]))
        for m in members
    ]


def test_every_field_is_read():
    struct, plane = _parse(_LEGACY + _BADGE + _TRAIT + _STATS + _PROSE, "Dimension")
    assert struct["name"] == plane["name"] == "Maelstrom"
    assert [(s["name"], s["page"]) for s in struct["sources"]] == [("Gamemastery Guide", 144)]
    assert [s["name"] for s in struct["sections"]] == ["Maelstrom", "Legacy Content"]
    assert plane["plane_type"] == "Dimension" and "subname" not in plane
    assert plane["category"] == "Outer Sphere Planes"
    assert plane["alignment"] == "CN"
    assert [t["name"] for t in plane["traits"]] == ["Metamorphic"]
    assert _entries(plane["divinities"]) == [
        ("divinity", "Besmara", ("Deities", 32)),
        ("divinity", "orc pantheon", None),
    ]
    assert _entries(plane["native_inhabitants"]) == [
        ("native_inhabitant", "proteans", ("MonsterFamilies", 82)),
        ("native_inhabitant", "petitioners (the shapeless)", ("Monsters", 758)),
        ("native_inhabitant", "other undead", ("Traits", 160)),
    ]
    assert plane["text"] == "Home of demons.<br/><br/>It drifts."
    assert [link["name"] for link in plane["links"]] == ["demons"]
    assert "sections" not in plane


@pytest.mark.parametrize("value, unknown", [("none", None), ("unknown", True)])
def test_no_divinities_is_not_unknown_divinities(value, unknown):
    _, plane = _parse(_STATS.replace(_GODS, f"<br/><b>Divinities</b> {value}") + _PROSE)
    assert "divinities" not in plane and plane.get("divinities_unknown") is unknown


def test_only_the_and_before_the_last_inhabitant_goes():
    natives = "<br/><b>Native Inhabitants</b> {}"
    _, plane = _parse(
        _STATS.replace(_NATIVES, natives.format("ardandes, nonesuch, the unknown, and elks"))
        + _PROSE
    )
    assert [m["name"] for m in plane["native_inhabitants"]] == [
        "ardandes",
        "nonesuch",
        "the unknown",
        "elks",
    ]
    for value in ("elves, and orcs, elks", "elves, orcs and elks", "elves and elks"):
        with pytest.raises(AssertionError, match="Not one native_inhabitant: .*and "):
            _parse(_STATS.replace(_NATIVES, natives.format(value)) + _PROSE)


@pytest.mark.parametrize("value", ["None", "none, Besmara", "Unknown", "unknown.", "aeons; devils"])
@pytest.mark.parametrize("field, label", [(_GODS, "Divinities"), (_NATIVES, "Native Inhabitants")])
def test_a_value_that_is_not_one_entry_fails(field, label, value):
    with pytest.raises(AssertionError, match="Not one (divinity|native_inhabitant)"):
        _parse(_STATS.replace(field, f"<br/><b>{label}</b> {value}") + _PROSE)


def test_a_sidebar_is_a_section_of_the_plane():
    _, plane = _parse(_SIDEBAR * 2 + _TRAIT + _STATS + _PROSE)
    first, second = plane["sections"]
    assert first == second
    assert re.sub("</?div>", "", first.pop("text")) == "A city in the Maelstrom."
    assert [link["aonid"] for link in first.pop("links")] == [19]
    assert first == {
        "type": "section",
        "subtype": "sidebar",
        "name": "Galisemni",
        "sidebar_type": "additional_lore",
        "sidebar_heading": "Additional Lore",
        "image": {"type": "image", "name": "Additional Lore", "image": "Lore.png"},
    }
    assert [t["name"] for t in plane["traits"]] == ["Metamorphic"]


def test_a_sidebar_icon_can_have_an_escaped_path():
    fields = sidebar_fields({"alt": "Sidebar - Geb", "src": "Images%5CIcons%5CGeb.png"})
    assert fields["image"]["image"] == "Geb.png"


@pytest.mark.parametrize(
    "text, error, message",
    [
        (_CATEGORY + _GODS + _NATIVES + _PROSE, AssertionError, "Maelstrom has no source"),
        (_STATS, AssertionError, "Maelstrom has no stat block"),
        (
            _STATS + "<br/><b>Hazards</b> storms" + _PROSE,
            AssertionError,
            "unknown text in the stat block: <b>Hazards</b> storms",
        ),
        (_STATS + "<br/>storms" + _PROSE, AssertionError, "unknown text in the stat block: storms"),
        (_SOURCE + _GODS + _NATIVES + _PROSE, KeyError, "category"),
        (_SOURCE + _CATEGORY + _NATIVES + _PROSE, KeyError, "divinities"),
        (_SOURCE + _CATEGORY + _GODS + _PROSE, KeyError, "native_inhabitants"),
        (_STATS + "," + _PROSE, AssertionError, "An empty member"),
        (_STATS.replace("</a>, orc", "</a> orc") + _PROSE, AssertionError, "Text beside a deity"),
    ],
)
def test_a_surprise_fails(text, error, message):
    with pytest.raises(error, match=message):
        _parse(text)


def _page(body, other_edition=""):
    """A whole page, with both menus; aonid and game-obj attributes become AoN's hrefs."""
    title = '<h1 class="title"><a aonid="19" game-obj="Planes">Maelstrom</a><span>Plane</span></h1>'
    html = (
        '<html><body><div id="main"><span><h1><a href="Planes.aspx">Planes</a></h1><hr/></span>'
        '<span><h2><a href="Planes.aspx?Category=4">Dimensions</a></h2></span><hr/>'
        f"<span>{other_edition}{title}{body}</span></div></body></html>"
    )
    return re.sub(r'aonid="(\d+)" game-obj="(\w+)"', r'href="\2.aspx?ID=\1"', html)


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Parse a page to files. Traits, editions and licenses come from stubs, not the DB."""

    def add_trait_data(struct):
        source = {"type": "source", "name": "Gamemastery Guide", "page": 137}
        source["link"] = {"type": "link", "name": "x", "alt": "x"}
        for trait in struct["plane"].get("traits", []):
            assert struct["edition"], "trait_db_pass picks the trait by the edition"
            trait.pop("links")
            trait.pop("subtype")
            trait.update({"type": "trait", "game-id": "1", "game-obj": "Traits"})
            trait.update({"edition": struct["edition"], "sources": [source]})
            trait["license"] = {"name": "OGL", "sections": [{"name": "Trait book"}]}

    def set_edition(struct):
        if struct["sources"][0]["name"] == "Bestiary":
            struct["edition"] = "legacy"

    monkeypatch.setattr(plane_module, "trait_db_pass", add_trait_data)
    monkeypatch.setattr(plane_module, "set_edition_from_db_pass", set_edition)
    monkeypatch.setattr("pfsrd2.license.book_is_orc", lambda _sources: False)
    for kind in ("ogl", "orc"):
        monkeypatch.setattr(
            f"pfsrd2.license.get_{kind}_license",
            lambda _sources, _fallback=None: {
                "name": "<b>License</b>",
                "sections": [{"name": "Plane book"}],
            },
        )

    def _run(html, skip_schema=False):
        page = tmp_path / "Planes.aspx.ID_19.html"
        page.write_text(html)
        options = SimpleNamespace(
            output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=skip_schema
        )
        plane_module.parse_plane(str(page), options)
        return [json.loads(path.read_text()) for path in (tmp_path / "out").rglob("*.json")]

    return _run


_OTHER_EDITION = (
    '<div class="siderbarlook">There is a Remastered version '
    '<a href="Planes.aspx?ID=43&amp;NoRedirect=1">here</a>.</div>'
)


def test_parse_plane_writes_a_valid_record(run, tmp_path):
    body = _LEGACY + _SIDEBAR + _BADGE + _TRAIT + _STATS + _PROSE
    (record,) = run(_page(body, _OTHER_EDITION))
    assert (tmp_path / "out/planes/gamemastery_guide/maelstrom.json").exists()
    assert (record["aonid"], record["game-obj"], record["type"]) == (19, "Planes", "plane")
    assert record["edition"] == "legacy" and record["schema_version"] == 1.0
    assert record["alternate_link"]["aonid"] == 43
    assert record["plane"]["text"] == "Home of demons.  \n  \nIt drifts."
    (sidebar,) = record["plane"]["sections"]
    assert sidebar["text"] == "A city in the Maelstrom."
    assert sidebar["sidebar_type"] == "additional_lore" and "image" not in sidebar
    assert "link" not in record["plane"]["divinities"][1]
    assert record["license"]["name"] == "**License**"
    assert [s["name"] for s in record["license"]["sections"]] == ["Plane book", "Trait book"]
    assert "license" not in record["plane"]["traits"][0]
    assert "sections" not in record


def test_a_page_with_no_marker_is_remastered(run):
    (record,) = run(_page(_STATS + _PROSE))
    assert record["edition"] == "remastered"
    assert not {"alternate_link", "alignment", "traits"} & {*record, *record["plane"]}


def test_the_books_edition_overrules_the_page(run):
    (record,) = run(_page((_TRAIT + _STATS + _PROSE).replace("Gamemastery Guide", "Bestiary")))
    assert record["edition"] == record["plane"]["traits"][0]["edition"] == "legacy"


@pytest.mark.parametrize("extra", ["<b>Hazards</b> storms", "<hr/>storms"])
def test_a_label_or_rule_in_the_prose_fails(run, extra):
    with pytest.raises(AssertionError):
        run(_page(_STATS + _PROSE + extra))


def test_the_schema_check_can_be_skipped(run, tmp_path):
    page = _page((_STATS + _PROSE).replace("Outer Sphere Planes", "Astral Planes"))
    with pytest.raises(jsonschema.ValidationError, match="'Astral Planes' is not one of"):
        run(page)
    assert not (tmp_path / "out").exists()
    (record,) = run(page, skip_schema=True)
    assert record["plane"]["category"] == "Astral Planes" and "schema_version" not in record


def test_an_alignment_is_an_abbreviation(run):
    (record,) = run(_page(_LEGACY + _BADGE + _STATS + _PROSE))
    record["plane"]["alignment"] = "Neutral"
    with pytest.raises(jsonschema.ValidationError, match="'Neutral' is not one of"):
        jsonschema.validate(record, get_schema("plane.schema.json"))


@pytest.mark.parametrize(
    "change",
    [
        {"plane_type": "Demiplane"},
        {"alignment": "N"},  # the record is remastered
        {"divinities": []},
        {"divinities_unknown": True},
        {"native_inhabitants": []},
        {
            "native_inhabitants": [
                {"type": "stat_block_section", "subtype": "divinity", "name": "x"}
            ]
        },
        {"domain": "x"},
        {"subtype": "domain"},
    ],
)
def test_the_schema_takes_nothing_else(run, change):
    (record,) = run(_page(_STATS + _PROSE))
    record["plane"].update(change)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(record, get_schema("plane.schema.json"))
