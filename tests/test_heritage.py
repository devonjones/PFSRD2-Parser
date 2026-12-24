"""Tests for pfsrd2/heritage.py. run writes a heritage page and returns the record the
parser writes for it. run.lore first writes any Ancestries page the heritage needs."""

import json
from types import SimpleNamespace

import pytest
from jsonschema import ValidationError

from pfsrd2 import heritage as heritage_module
from pfsrd2 import lore as lore_module
from pfsrd2.schema import validate_against_schema
from universal import universal

_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Core Rulebook pg. 5</i></a><br />'
_LEGACY = '<h3 class="title">Legacy Content</h3>'
_ICON = (
    '<a href="PFS.aspx"><span style="float:left;"><img alt="PFS Standard" src="PFS.png"></span></a>'
)
_NOTE = '<u><a href="PFS.aspx"><b><i>PFS Note</b></u></a> Ask first.</i><br />'
_FEATS = (
    '<h3 class="title">Feats Requiring Red Imp...</h3>'
    '<u><a href="Feats.aspx?ID=4">Burn</a></u>, <u><a href="Feats.aspx?ID=5">Run</a></u>'
)
_REACTION = "<span class='action' title='Reaction'>[reaction]</span>"
_BOXED = (
    f'<h3 class="title"><a href="Actions.aspx?ID=7">Sting</a>  {_REACTION} </h3>'
    f"{_SOURCE}<b>Trigger</b> You are hit.<hr />You sting."
)
_PRINTED = (
    f'<b>Sting</b> {_REACTION} (<a href="Traits.aspx?ID=9">poison</a>) '
    "<b>Trigger</b> You are hit; <b>Effect</b> You sting."
)
_LORE = (
    f'<span class="trait"><a href="/Traits.aspx?ID=8">Imp</a></span><br />{_SOURCE}'
    "<i>Red imps burn.</i><br /><br />They laugh.<br />"
    '<h2 class="title">You Might...</h2><ul><li>Burn.</li></ul>'
    '<h2 class="title">Others Probably...</h2><ul><li>Run.</li></ul>'
    '<h2 class="title">Society</h2>Red imps gather.<br />'
    '<h3 class="title">Names</h3>Red.'
)
_RUN = '<a href="Rules.aspx?ID=3">run</a>'
_ANCESTRY_PAGE = '<b>Ancestry Page</b> <u><a href="Ancestries.aspx?ID=8">Red Imp</a></u><br />'


def _sidebar(edition, page):
    return (
        f'<div class="siderbarlook">There is a {edition} version <a href="{page}">here</a>.</div>'
    )


def _heritage(text, aonid=1):
    return f'<a href="Heritages.aspx?ID={aonid}">Red Imp</a></h1>{text}'


def _nav(aonid, name, listed=True):
    page = f"Ancestry={aonid}" if listed else "ID=1"
    heritages = f' | <a href="Heritages.aspx?{page}">Heritages</a>'
    return (
        '<span><h1><a href="Ancestries.aspx">Ancestries</a></h1></span><span><h2>'
        f'<a href="Ancestries.aspx?ID={aonid}">{name} Details</a> | '
        f'<a href="Feats.aspx?Traits=467&Ancestry={aonid}">Universal</a>{heritages}</h2></span><hr />'
    )


@pytest.fixture
def run(tmp_path, stub_database):
    licensed = stub_database(lore_module)
    for folder in ("Heritages", "Ancestries"):
        (tmp_path / folder).mkdir()

    def write(page, body):
        text = f'<html><body><div id="main">{body}</div></body></html>'
        (tmp_path / page).write_text(text)

    def _run(text, banner="", nav=(2, "Imp")):
        page = f'{_nav(*nav)}<span>{banner}<h1 class="title">{_ICON}{_heritage(text)}</span>'
        write("Heritages/Heritages.aspx.ID_1", page)
        options = SimpleNamespace(
            output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=False
        )
        heritage_module.parse_heritage(str(tmp_path / "Heritages/Heritages.aspx.ID_1"), options)
        (path,) = (tmp_path / "out").rglob("*.json")
        assert (
            path.relative_to(tmp_path / "out").as_posix() == "heritages/core_rulebook/red_imp.json"
        )
        return json.loads(path.read_text())

    def lore(
        copy,
        aonid=8,
        kind="Versatile Heritage",
        banner="",
        lore=_LORE,
        name="Red Imp",
        her=1,
        beside="()",
        title=None,
    ):
        beside = f'{beside[0]}<a href="Heritages.aspx?ID={her}">{kind}</a>{beside[1]} '
        body = (
            f'<span>{banner}<h1 class="title">{_ICON}</h1></span>'
            f'<a href="Ancestries.aspx?ID={aonid}">{name}</a>&nbsp;{beside}{lore}'
            f'<h1 class="title">{title or kind} </h1><h2 class="title">{_ICON}{_heritage(copy, her)}'
        )
        write(f"Ancestries/Ancestries.aspx.ID_{aonid}.html", f"{_nav(aonid, name)}{body}")

    _run.lore, _run.licensed = lore, licensed
    return _run


def test_a_heritage_belongs_to_the_ancestry_in_the_navigation(run):
    rare = '<span class="traitrare"><a href="/Traits.aspx?ID=137">Rare</a></span><br />'
    record = run(f'{_LEGACY}{rare}{_SOURCE}You <a href="Rules.aspx?ID=3">burn</a>.{_FEATS}')
    assert record["name"] == "Red Imp"
    assert (record["game-obj"], record["aonid"], record["edition"]) == ("Heritages", 1, "legacy")
    assert record["pfs"]["availability"] == "Standard"
    heritage = record["heritage"]
    assert heritage["text"] == "You burn."
    assert [trait["name"] for trait in heritage["traits"]] == ["Rare"]
    assert [link["aonid"] for link in heritage["links"]] == [3]
    assert "alternate_link" not in record
    ancestry = {"type": "link", "name": "Imp", "alt": "Imp", "game-obj": "Ancestries", "aonid": 2}
    assert heritage["ancestry"] == ancestry
    assert not {"versatile", "ancestry_page", "sections", "abilities"} & set(heritage)


def test_the_text_after_a_pfs_note_is_the_heritages(run):
    record = run(f"{_SOURCE}{_NOTE}You burn.")
    assert record["pfs"]["note"] == "Ask first."
    assert record["heritage"]["text"] == "You burn."


def test_an_additional_edict(run):
    heritage = run(f"{_SOURCE}You burn.<br /><b>Additional Edict</b> burn imps")["heritage"]
    assert (heritage["edicts"], heritage["text"]) == ("burn imps", "You burn.")


@pytest.mark.parametrize("box", ["{}", '<div class="calledAction">{}</div>'])
def test_an_action_under_a_heading(run, box):
    heritage = run(f"{_SOURCE}You gain Sting.{box.format(_BOXED)}")["heritage"]
    (action,) = heritage["abilities"]
    assert (action["name"], action["action_type"]["name"]) == ("Sting", "Reaction")
    assert (action["trigger"], action["text"]) == ("You are hit.", "You sting.")
    assert (action["link"]["aonid"], action["sources"][0]["page"]) == (7, 5)
    assert heritage["text"] == "You gain Sting."


def test_a_heading_after_an_unboxed_action_starts_a_section(run):
    heritage = run(f'{_SOURCE}You burn.{_BOXED}<h3 class="title">More</h3>Run.')["heritage"]
    assert [ability["text"] for ability in heritage["abilities"]] == ["You sting."]
    assert [(section["name"], section["text"]) for section in heritage["sections"]] == [
        ("More", "Run.")
    ]


def test_an_action_printed_in_the_text(run):
    heritage = run(f"{_SOURCE}You gain Sting.<br />{_PRINTED}")["heritage"]
    (action,) = heritage["abilities"]
    assert (action["name"], action["trigger"]) == ("Sting", "You are hit")
    assert action["effect"] == "You sting."
    assert [trait["name"] for trait in action["traits"]] == ["poison"]
    assert heritage["text"] == "You gain Sting."


def test_two_printed_actions_and_a_boxed_one(run):
    other = _PRINTED.replace("Sting", "Bite")
    text = f"{_SOURCE}You gain both.<br />{_PRINTED}<br />{other}{_BOXED.replace('Sting', 'Flee')}"
    actions = run(text)["heritage"]["abilities"]
    assert [action["name"] for action in actions] == ["Sting", "Bite", "Flee"]
    assert [action.get("effect") for action in actions] == ["You sting.", "You sting.", None]


def test_each_option_is_a_section_with_the_actions_it_grants(run):
    options = f"<ul><li><b>Evolution</b> You sting.<br />{_PRINTED}</li><li><b>Evolution</b> : You {_RUN}.</li></ul>"
    heritage = run(f"{_SOURCE}Choose one.{options}")["heritage"]
    sting, other = heritage["sections"]
    assert (sting["name"], sting["text"]) == ("Evolution", "You sting.")
    assert [action["name"] for action in sting["abilities"]] == ["Sting"]
    assert (other["name"], other["text"]) == ("Evolution", "You run.")
    assert [link["aonid"] for link in other["links"]] == [3]
    assert "abilities" not in heritage and "abilities" not in other
    assert heritage["text"] == "Choose one."


def test_a_list_with_no_names_stays_in_the_text(run):
    heritage = run(f"{_SOURCE}Choose one.<ul><li>You burn.</li><li>You run.</li></ul>")["heritage"]
    assert heritage["text"] == "Choose one.\n* You burn.\n* You run."
    assert "sections" not in heritage


def test_text_under_a_heading_keeps_its_table(run):
    table = "<table><tr><td>Imp</td></tr><tr><td>fire<sup>R</sup></td></tr></table>"
    heading = '<h3 class="title">Exemplars </h3>'
    comment, empty = "<!-- <br /> -->", "<h2> </h2>"
    heritage = run(f"{_SOURCE}You burn.{heading}{comment}You {_RUN}.{empty}{table}")["heritage"]
    (section,) = heritage["sections"]
    assert section["name"] == "Exemplars"
    assert [link["aonid"] for link in section["links"]] == [3]
    assert section["text"] == "You run.\n\n| Imp |\n| --- |\n| fire R |"
    assert heritage["text"] == "You burn."


def test_a_table_stays_with_the_text_it_illustrates(run):
    table = "<table><tr><td><b>Imp</b></td></tr><tr><td>Red</td></tr></table>"
    heritage = run(f'{_SOURCE}You burn.<h2 class="title">Table 1: Imps</h2>{table}')["heritage"]
    assert "sections" not in heritage
    lines = [line.strip() for line in heritage["text"].split("\n")]
    assert [line for line in lines if line] == [
        "You burn.",
        "Table 1: Imps",
        "| Imp |",
        "| --- |",
        "| Red |",
    ]


def test_a_versatile_heritage_has_its_ancestries_page(run):
    text = f"{_SOURCE}{_ANCESTRY_PAGE}You burn."
    note = _NOTE.replace("</b></u></a>", "</b></i></a></u>").replace("</i><br />", "<br /><br />")
    comment = "<!-- <br /> -->"
    other = _LORE.replace("Core Rulebook pg. 5", "Imp Guide pg. 9")
    other = other.replace("<i>Red", f"{note}{comment}<i>Red")
    run.lore(text + _FEATS, lore=other)
    record = run(text + _FEATS, nav=(8, "Red Imp"))
    heritage = record["heritage"]
    assert heritage["versatile"] is True and "ancestry" not in heritage
    assert heritage["text"] == "You burn."
    page = heritage["ancestry_page"]
    assert (page["link"]["game-obj"], page["link"]["aonid"]) == ("Ancestries", 8)
    assert (page["summary"], page["text"]) == ("Red imps burn.", "They laugh.")
    assert [section["name"] for section in page["sections"]] == ["Society"]
    assert [section["name"] for section in page["sections"][0]["sections"]] == ["Names"]
    assert page["pfs"]["note"] == "Ask first." and "note" not in record["pfs"]
    assert [source["name"] for source in record["sources"]] == ["Core Rulebook"]
    assert [source["name"] for source in page["sources"]] == ["Imp Guide"]
    assert run.licensed == ["Core Rulebook", "Imp Guide"]


def test_half_elf_and_half_orc_keep_their_ancestry(run):
    text = f"{_SOURCE}{_ANCESTRY_PAGE}You burn."
    run.lore(text, kind="Human Heritage")
    heritage = run(text, nav=(6, "Human"))["heritage"]
    assert heritage["ancestry"]["name"] == "Human" and "versatile" not in heritage
    assert heritage["ancestry_page"]["name"] == "Red Imp"


def test_the_other_edition_is_a_heritage(run):
    text = f"{_SOURCE}{_ANCESTRY_PAGE}You burn."
    run.lore(text, banner=_sidebar("Legacy", "Ancestries.aspx?ID=9"))
    run.lore(text, aonid=9, name="Old Imp", her=33)
    link = run(text, nav=(8, "Red Imp"))["alternate_link"]
    assert (link["game-obj"], link["aonid"], link["alternate_type"]) == ("Heritages", 33, "legacy")


def test_an_image_paizo_posted_says_where(run, monkeypatch):
    posts = [
        {"type": "blog_post", "name": "Imps", "url": "https://paizo.com/x", "date": "2026-01-01"}
    ]
    monkeypatch.setattr(universal, "_IMAGE_CLEARANCE", {"Ancestries/Imp01.png": posts})
    image = (
        '<a target="_blank" href="Images\\Ancestries\\Imp01.png"><img class="thumbnail" '
        'src="Images\\Ancestries\\Imp01.png"></a>'
    )
    text = f"{_SOURCE}{_ANCESTRY_PAGE}You burn."
    run.lore(text, lore=image + _LORE)
    (picture,) = run(text, nav=(8, "Red Imp"))["heritage"]["ancestry_page"]["images"]
    assert picture["blog_clearance"]["posts"] == posts


def test_the_copy_may_link_the_other_edition(run):
    text = f"{_SOURCE}{_ANCESTRY_PAGE}You burn."
    run.lore(text + _sidebar("Remastered", "Heritages.aspx?ID=5"))
    assert run(text, nav=(8, "Red Imp"))["heritage"]["versatile"] is True


def test_the_copy_may_differ_in_whitespace(run):
    text = f"{_SOURCE}{_ANCESTRY_PAGE}You burn."
    run.lore(text.replace("You burn", " You burn"))
    assert run(text, nav=(8, "Red Imp"))["heritage"]["text"] == "You burn."


def test_an_alternate_link_to_a_feat_is_kept(run):
    text = f"{_LEGACY}{_SOURCE}{_ANCESTRY_PAGE}You burn."
    banner = _sidebar("Remastered", "Feats.aspx?ID=9")
    run.lore(text, banner=banner, lore=_LEGACY + _LORE)
    link = run(text, nav=(8, "Red Imp"))["alternate_link"]
    assert (link["game-obj"], link["aonid"]) == ("Feats", 9)


@pytest.mark.parametrize(
    "text, message",
    [
        ("You burn.", "Red Imp has no source"),
        (_SOURCE, "'text' is a required property"),
        (f"{_SOURCE}You burn.<br /><b>Speed</b> 5", "<b>Speed</b>"),
        (f"{_SOURCE}Your <b>eyes</b> glow as a {_REACTION}.", "<b>eyes</b>"),
        (f'{_SOURCE}<i>Your <b>eyes</b> <span class="x">glow</span></i>.', "<b>eyes</b>"),
        (f'{_SOURCE}You burn.<h3 class="title">Feats Requiring Red Imp</h3>', "Feats Requiring"),
        (f"{_SOURCE}You burn.{_FEATS} and others", "Text beside the feats"),
        (f"{_SOURCE}You burn.{_FEATS.replace('</a>', '</a> and others')}", "Text beside the feats"),
        (f"{_SOURCE}You burn.{_FEATS.replace('Feats.aspx', 'Rules.aspx', 1)}", "Rules.aspx"),
        (f"{_SOURCE}<ul><li><b>Aquatic</b> Swim.</li><li>Run.</li></ul>", "list item with no name"),
    ],
)
def test_a_page_that_reads_no_known_way_fails(run, text, message):
    with pytest.raises(Exception, match=message):
        run(text)


@pytest.mark.parametrize(
    "change, nav, message",
    [
        ({"copy": f"{_SOURCE}{_ANCESTRY_PAGE}You run."}, (8, "Red Imp"), "prints another text"),
        ({"lore": _LEGACY + _LORE}, (8, "Red Imp"), "two editions"),
        ({"name": "Blue Imp"}, (8, "Red Imp"), "Blue Imp is not Red Imp"),
        ({"kind": "Human Heritage"}, (8, "Red Imp"), "Human Heritage under"),
        ({}, (6, "Human"), "Versatile Heritage under"),
        ({"beside": "[]"}, (8, "Red Imp"), "Not beside the title"),
        ({"title": "Red Imp"}, (8, "Red Imp"), "Not the heritage"),
    ],
)
def test_an_ancestries_page_that_disagrees_fails(run, change, nav, message):
    text = f"{_SOURCE}{_ANCESTRY_PAGE}You burn."
    run.lore(**{"copy": text, **change})
    with pytest.raises(AssertionError, match=message):
        run(text, nav=nav)


def test_a_different_alternate_link_on_the_ancestries_page_fails(run):
    text = f"{_SOURCE}{_ANCESTRY_PAGE}You burn."
    run.lore(text)
    with pytest.raises(AssertionError, match="Red Imp: "):
        run(text, banner=_sidebar("Legacy", "Heritages.aspx?ID=5"), nav=(8, "Red Imp"))


def test_a_navigation_link_to_something_else_fails(run):
    with pytest.raises(AssertionError, match="Not a link to an ancestry"):
        run(f"{_SOURCE}You burn.", nav=(2, "Imp Heritages</a><a>"))


def test_a_heritage_that_no_ancestry_lists_needs_its_ancestries_page(run):
    with pytest.raises(AssertionError, match="not an ancestry with heritages"):
        run(f"{_SOURCE}You burn.", nav=(8, "Red Imp", False))


def test_the_schema_rejects_a_versatile_heritage_with_no_ancestries_page(run):
    record = run(f"{_SOURCE}You burn.")
    validate_against_schema(record, "heritage.schema.json")
    record["heritage"]["versatile"] = True
    with pytest.raises(ValidationError, match="ancestry_page"):
        validate_against_schema(record, "heritage.schema.json")


def test_two_ancestries_in_the_navigation_fail(run):
    with pytest.raises(AssertionError, match="Expected one ancestry"):
        run(f"{_SOURCE}You burn.", nav=(2, 'Imp</a> <a href="Ancestries.aspx?ID=3">Elf'))
