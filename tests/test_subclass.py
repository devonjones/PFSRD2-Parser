"""Tests for pfsrd2/subclass.py. run writes a page about a muse, with the parts a test replaces,
and returns the record the parser writes for it."""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import ValidationError, validate

from pfsrd2 import lore as lore_module
from pfsrd2 import subclass

_ROOT = Path(subclass.__file__).parent.parent
_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Core Rulebook pg. 5</i></a><br />'
_ICON = (
    '<a href="PFS.aspx"><span style="float:left;"><img alt="PFS Standard" src="P.png"></a></span>'
)
_ACTION_ICON = '<span class="action" title="Single Action">[one-action]</span>'
_LEGACY = '<h3 class="title">Legacy Content</h3>'
_FEAT = '<a href="Feats.aspx?ID=4">Lore</a>'


def _box(name, body, level=None):
    level = f' <span class="subclass-feature-level">{level}</span>' if level else ""
    return (
        '<div class="subclass-feature"><h2 class="title subclass-feature-header">'
        f'<span class="subclass-feature-name">{name}</span>{level}</h2>'
        f'<p class="subclass-feature-description">{body}</p></div>'
    )


@pytest.fixture
def run(tmp_path, stub_database):
    stub_database(lore_module)

    def _run(
        body="You sing.",
        owner="Bard",
        icon=_ICON,
        legacy="",
        banner="",
        source=_SOURCE,
        aonid=1,
        folder="Muses",
    ):
        details = f'<a href="Classes.aspx?ID=32">{owner} Details</a> | ' if owner else ""
        html = (
            '<span><h1><a href="Classes.aspx?ID=32">Bard</a></h1><hr /></span>'
            f'<span><h2>{details}<a href="{folder}.aspx">All</a></h2></span><hr />'
            f'<span>{banner}<h1 class="title">{icon}<a href="{folder}.aspx?ID={aonid}">Enigma</a></h1>'
            f"</span>{legacy}{source}{body}"
        )
        page = tmp_path / f"{folder}.aspx.ID_{aonid}"
        page.write_text(f'<html><body><div id="main">{html}</div></body></html>')
        options = SimpleNamespace(
            output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=False
        )
        subclass.parse_subclass(str(page), options)
        path = tmp_path / "out/subclasses/core_rulebook/enigma.json"
        assert list((tmp_path / "out").rglob("*.json")) == [path]
        return json.loads(path.read_text())

    return _run


def _sections(record):
    sections = record["subclass"].get("sections", [])
    return [(section["name"], section.get("level"), section.get("text")) for section in sections]


def test_a_page_of_text(run):
    record = run(f"You sing. You gain {_FEAT}.<br /><br />Then rest.")
    link = {"type": "link", "name": "Lore", "alt": "Lore", "game-obj": "Feats", "aonid": 4}
    assert record["subclass"] == {
        "type": "stat_block_section",
        "subtype": "subclass",
        "name": "Enigma",
        "class": "Bard",
        "kind": "Muse",
        "text": "You sing. You gain Lore.  \n  \nThen rest.",
        "links": [link],
    }
    assert (record["name"], record["game-obj"], record["aonid"]) == ("Enigma", "Muses", 1)
    assert record["edition"] == "remastered"
    assert record["pfs"]["availability"] == "Standard"
    assert [(source["name"], source["page"]) for source in record["sources"]] == [
        ("Core Rulebook", 5)
    ]


@pytest.mark.parametrize("icon, status", [(_ICON, "Standard"), ("", "Not listed")])
def test_a_legacy_page_with_and_without_an_icon(run, icon, status):
    banner = (
        '<div class="siderbarlook">There is a Remastered version '
        '<a href="Muses.aspx?ID=5&NoRedirect=1">here</a>.</div>'
    )
    record = run(legacy=_LEGACY, icon=icon, banner=banner)
    assert (record["edition"], record["pfs"]["availability"]) == ("legacy", status)
    assert record["subclass"]["text"] == "You sing."
    assert record["alternate_link"]["aonid"] == 5
    assert record["alternate_link"]["alternate_type"] == "remastered"


@pytest.mark.parametrize(
    "level, read",
    [("Level 9", 9), ("1st", 1), ("2nd", 2), ("3rd", 3), ("5th", 5), (None, None)],
)
@pytest.mark.parametrize("legacy", ["", _LEGACY])
def test_a_feature_in_a_box(run, legacy, level, read):
    record = run(
        "You sing." + _box("Finale", "You bow.", level) + _box("Encore", "Again."), legacy=legacy
    )
    assert record["edition"] == ("legacy" if legacy else "remastered")
    assert record["subclass"]["text"] == "You sing."
    assert _sections(record) == [("Finale", read, "You bow."), ("Encore", None, "Again.")]


def test_a_feature_nested_under_legacy_content(run):
    record = run(legacy='<h2 class="title">Legacy Content</h2>', body="Sing.<h3>Finale</h3>Bow.")
    assert record["subclass"]["text"] == "Sing."
    assert _sections(record) == [("Finale", None, "Bow.")]


def test_named_entries_and_their_levels(run):
    record = run(
        "You sing.<br /><br /><b>First Verse (1st):</b> One.<br /><b>Verse (11th)</b> Two."
        "<br /><b>Verse (2nd)</b> Too.<br /><b>Verse (3rd)</b> Tree."
        f"<br /><b>Muse Feat</b> {_FEAT}<br /><b>Song (loud)</b> Three."
    )
    assert _sections(record) == [
        ("First Verse", 1, "One."),
        ("Verse", 11, "Two."),
        ("Verse", 2, "Too."),
        ("Verse", 3, "Tree."),
        ("Muse Feat", None, "Lore"),
        ("Song (loud)", None, "Three."),
    ]
    assert record["subclass"]["sections"][4]["links"][0]["aonid"] == 4


def test_an_action_under_a_heading(run):
    heading = (
        '<h3 class="title"><a href="Actions.aspx?ID=7">Sting</a> '
        "<span class='action' title='Reaction'>[reaction]</span> </h3>"
    )
    record = run(
        f'You sing.<br /><h2 class="title">Reaction</h2>{heading}{_SOURCE}'
        "<b>Trigger</b> You are hit.<hr />You sting." + _box("Finale", "You bow.", "Level 9")
    )
    reaction, finale = record["subclass"]["sections"]
    ((name, trigger, text),) = [(a["name"], a["trigger"], a["text"]) for a in reaction["abilities"]]
    assert (name, trigger, text) == ("Sting", "You are hit.", "You sting.")
    assert (finale["name"], finale["level"]) == ("Finale", 9)


def test_the_traits_of_an_action_in_the_opening_stay_with_it(run):
    action = (
        'You sing.<br /><div class="calledAction"><h3 class="title">'
        "<a href=\"Actions.aspx?ID=7\">Sting</a> <span class='action' title='Reaction'>[reaction]</span></h3>"
        f'<span class="trait"><a href="/Traits.aspx?ID=13">Bard</a></span><br />{_SOURCE}'
        "<hr />You sting.</div>"
    )
    page = run(action)["subclass"]
    assert "traits" not in page
    assert [trait["name"] for trait in page["abilities"][0]["traits"]] == ["Bard"]


def test_edicts_and_anathema_are_entries(run):
    record = run(
        'You sing.<br /><br /><p class="hanging-indent"><strong>Edicts</strong> sing</p>'
        '<p class="hanging-indent"><strong>Anathema</strong> hush</p>'
    )
    assert record["subclass"]["text"] == "You sing."
    assert _sections(record) == [("Edicts", None, "sing"), ("Anathema", None, "hush")]


def test_the_text_goes_on_after_the_prerequisites(run):
    bard = '<a href="Classes.aspx?ID=32">bard</a>'
    page = run(
        f"You sing {_FEAT}.<br /><br /> <b>Prerequisites</b>: You are a {bard}. <br /><br />You rest."
    )["subclass"]
    assert page["prerequisite"] == "You are a bard."
    assert page["text"] == "You sing Lore.  \n  \nYou rest."
    assert [link["game-obj"] for link in page["links"]] == ["Classes", "Feats"]


@pytest.mark.parametrize("rarity", ["Uncommon", "Rare", "Unique"])
def test_the_rarity_and_the_access_of_a_page(run, rarity):
    trait = f'<span class="trait{rarity.lower()}"><a href="/Traits.aspx?ID=7">{rarity}</a></span>'
    access = '<b>Access</b> You are from <a href="Rules.aspx?ID=9">Tian Xia</a>.<br />'
    page = run(source=trait + _SOURCE, body=f"{access}You sing {_FEAT}.")["subclass"]
    assert [trait["name"] for trait in page["traits"]] == [rarity]
    assert page["access"] == "You are from Tian Xia."
    assert page["text"] == "You sing Lore."
    assert [link["game-obj"] for link in page["links"]] == ["Rules", "Feats"]


def test_the_errata_of_a_source_is_not_a_rarity(run):
    errata = ' <sup><a href="Sources.aspx?ID=1">4.0</a></sup><br />'
    (source,) = run(source=_SOURCE.replace("<br />", errata))["sources"]
    assert source["errata"]["name"] == "4.0"


def test_the_links_of_the_access_come_before_those_of_the_prerequisites(run):
    access = '<b>Access</b> <a href="Rules.aspx?ID=9">Tian Xia</a><br />'
    page = run(f"{access}<b>Prerequisites</b> {_FEAT}<br />You sing.")["subclass"]
    assert (page["access"], page["prerequisite"]) == ("Tian Xia", "Lore")
    assert [link["game-obj"] for link in page["links"]] == ["Rules", "Feats"]


def test_a_heading_with_only_subheadings(run):
    record = run("You sing.<h2>Verses</h2><h3>Finale</h3>You bow.")
    (verses,) = record["subclass"]["sections"]
    assert (verses["name"], verses.get("text")) == ("Verses", None)
    assert [(sub["name"], sub["text"]) for sub in verses["sections"]] == [("Finale", "You bow.")]


def test_a_heading_from_another_book(run):
    source = '<b>Source</b> <a href="Sources.aspx?ID=2"><i>Mwangi Expanse pg. 76</i></a><br />'
    (kin,) = run(f"You sing.<h2>Kin</h2>{source}You bow.")["subclass"]["sections"]
    assert [(book["name"], book["page"]) for book in kin["sources"]] == [("Mwangi Expanse", 76)]
    assert (kin["text"], kin.get("sections")) == ("You bow.", None)


def test_a_table_right_after_the_source_of_a_heading(run):
    source = '<b>Source</b> <a href="Sources.aspx?ID=2"><i>Mwangi Expanse pg. 76</i></a> '
    (kin,) = run(f"You sing.<h2>Kin</h2>{source}<table><tr><td>Song</td></tr></table>")["subclass"][
        "sections"
    ]
    assert kin["sources"][0]["name"] == "Mwangi Expanse"
    assert "Song" in kin["text"]


def test_bold_cells_are_the_headers_of_a_table(run):
    table = "<table><tr><td><b>Song</b></td></tr><tr><td>Dirge</td></tr></table>"
    text = run(f"You sing.<br />{table}")["subclass"]["text"]
    assert "| Song |\n| --- |\n| Dirge |" in text


def test_an_underlined_link_reads_as_print_sets_it(run):
    spell = '<a href="Spells.aspx?ID=1"><i><u>shield</i></u></a>'
    skill = '<u><a href="Skills.aspx?ID=2">Arcana</a></u>'
    page = run(f"You cast {spell} with {skill}.")["subclass"]
    assert page["text"] == "You cast *shield* with Arcana."
    assert [link["name"] for link in page["links"]] == ["shield", "Arcana"]


@pytest.mark.parametrize("inside, after", [("<sup>U</sup>", ""), ("", "<sup>U</sup>")])
def test_an_uncommon_spell_in_a_list(run, inside, after):
    alarm = f'<a href="Spells.aspx?ID=1"><i><u>alarm</i></u>{inside}</a>{after}'
    page = run(f'1st: {alarm}, <a href="Spells.aspx?ID=2"><i>heal</i></a>')["subclass"]
    assert page["text"] == "1st: *alarm* (uncommon), *heal*"
    assert [link["name"] for link in page["links"]] == ["alarm", "heal"]


@pytest.mark.parametrize(
    "parts, error",
    [
        ({"owner": "Cleric"}, r"Muses is a choice of Bard: \['Cleric'\]"),
        ({"owner": None}, r"Muses is a choice of Bard: \[\]"),
        ({"body": '<p class="hanging-indent"><strong>Edict</strong> sing</p>'}, "Not a creed"),
        ({"body": '<p class="hanging-indent">sing</p>'}, "Not a creed"),
        ({"body": "<strong>Edicts:</strong> sing"}, "A creed outside a hanging indent"),
        ({"body": "<strong>Anathema:</strong> hush"}, "A creed outside a hanging indent"),
        ({"body": "Sing.<br /><b>Verse (1 st)</b> One."}, r"Not a level: Verse \(1 st\)"),
        ({"body": "Sing.<br /><b>Verse (Level 1)</b> One."}, "Not a level: Verse"),
        ({"source": ""}, "Enigma has no source"),
        ({"source": "Sing." + _SOURCE}, "Enigma has text before the source: Sing."),
        ({"body": "You sing." + _box("Finale", "Bow.", "9")}, "Not a level"),
        ({"body": "You sing." + _box("Finale", "Bow.", "Item 9")}, "An item outside a feature"),
        ({"body": "Sing.<br /><b>Prerequisites</b>:<br />Rest."}, "an empty prerequisite"),
        ({"body": "<b>Access</b>:<br />You sing."}, "an empty access"),
        ({"body": '<a href="Spells.aspx?ID=1">alarm<sup>R</sup></a>'}, "Not a rarity"),
        ({"body": "alarm<sup>U</sup>"}, "Not a rarity"),
        ({"body": 'alarm<sup><a href="Rules.aspx?ID=8">U</a></sup>'}, "Not a rarity"),
        ({"body": f"{_FEAT}<sup>U</sup>"}, "Not a spell"),
        ({"source": '<span class="trait">Bard</span>' + _SOURCE}, "Enigma has traits: {'Bard'}"),
        ({"body": "Sing.<h2>Kin</h2><b>Source</b> A book<br />Bow."}, "A source that was not"),
        ({"body": f"Sing.<h2>Kin</h2>{_SOURCE}{_SOURCE}Bow."}, "A source that was not"),
        (
            {"body": _box("Finale", "Bow.").replace("h2", "div")},
            "Not a feature's heading",
        ),
    ],
)
def test_an_unknown_page_fails(run, parts, error):
    with pytest.raises(AssertionError, match=error):
        run(**parts)


def test_the_text_goes_on_after_a_pfs_note(run):
    label = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u>'
    record = run(f"{label} Ask first.<br />You sing.<br />")
    assert record["pfs"]["note"] == "Ask first."
    assert record["subclass"]["text"] == "You sing."


def test_a_second_page_with_the_same_name_and_book_fails(run):
    run()
    with pytest.raises(AssertionError, match="holds Muses 1, not Muses 2"):
        run(aonid=2)


# A page of an innovation that prints a siege weapon, an oracle's curse and an element


_MORTAR = '<h3 class="title"><a href="SiegeWeapons.aspx?ID=36">Mortar</a><span>Item 1</span></h3>'
_BLOCK = (
    '<span class="traituncommon"><a href="/Traits.aspx?ID=7">Uncommon</a></span><br />'
    f"{_SOURCE}<b>Ammunition</b> shot (5 sp)<hr /><b>Usage</b> mounted; <b>Space</b> 5 feet<br />"
    "<b>Crew</b> 1; <b>Proficiency</b> martial<hr />"
    "<b>AC</b> see text; <b>Fort</b> see text; <b>Ref</b> see text<br />"
    "<b>Hardness</b> 5; <b>HP</b> see text (BT see text); <b>Immunities</b> object immunities"
    "<hr /><b>Speed</b> 20 feet<hr />"
    "<i>Nethys Note: No price.</i><br /><br />Aim unlimited<br /><br />Load 1 time"
    "<br /><br />Launch 2d6 bludgeoning"
)
_MODIFICATIONS = "<ul><li><b>Contained</b>: One.</li><li><b>Enhanced</b>: Two.</li><li><b>Sprung</b>: Three.</li></ul>"


def test_a_siege_weapon_is_a_link_and_the_modifications_after_it_stay(run):
    later = '<h2 class="title">Breakthrough<span>7th</span></h2>Four.'
    record = run(f"You build. Choose one.{_MORTAR}{_BLOCK}{_MODIFICATIONS}{later}")
    assert record["subclass"]["text"] == "You build. Choose one."
    assert _sections(record) == [
        ("Mortar", None, None),
        ("Contained", None, "One."),
        ("Enhanced", None, "Two."),
        ("Sprung", None, "Three."),
        ("Breakthrough", 7, "Four."),
    ]
    (link,) = record["subclass"]["sections"][0]["links"]
    assert (link["game-obj"], link["aonid"]) == ("SiegeWeapons", 36)


@pytest.mark.parametrize(
    "old, new, error",
    [
        ("<b>Speed</b>", "<b>Bulk</b> 5; <b>Speed</b>", "other labels"),
        ("<b>Crew</b> 1; ", "", "other labels"),
        ("Load 1 time", "Load 1 time<br />Repair 1 hour", "other lines"),
        ("Load 1 time", "Repair 1 hour", "other lines"),
        ("Launch 2d6 bludgeoning", "", "other lines"),
        ("Launch 2d6 bludgeoning", "Launch 2d6<br />You can fly.", "other lines"),
        ("Uncommon</a></span>", "Uncommon</a></span> Strange", "other lines"),
    ],
)
def test_a_siege_weapon_with_an_unexpected_part_fails(run, old, new, error):
    assert old in _BLOCK
    with pytest.raises(AssertionError, match=error):
        run(f"You build.{_MORTAR}{_BLOCK.replace(old, new)}{_MODIFICATIONS}")


@pytest.mark.parametrize(
    "mortar, error",
    [
        (_MORTAR.replace("</a>", "</a> (heavy)"), "Not a siege weapon"),
        (_MORTAR.replace("Item 1", "1st"), "Not a siege weapon"),
        (_MORTAR.replace("h3", "h2"), "headings under it"),
    ],
)
def test_a_siege_weapon_with_an_unexpected_heading_fails(run, mortar, error):
    with pytest.raises(AssertionError, match=error):
        run(f'You build.{mortar}{_BLOCK}{_MODIFICATIONS}<h3 class="title">More</h3>Five.')


@pytest.mark.parametrize(
    "links",
    [
        [],
        [{"type": "link", "name": "Lore", "alt": "Lore", "game-obj": "Feats", "aonid": 4}],
        [{"type": "link", "name": "Lore", "alt": "Lore", "href": "https://example.com"}],
    ],
)
def test_only_a_link_to_a_siege_weapon_can_stand_without_text(run, links):
    record = run(f"You build.{_MORTAR}{_BLOCK}{_MODIFICATIONS}")
    schema = json.loads((_ROOT / "pfsrd2/schema/subclass.schema.json").read_text())
    validate(record, schema)
    section = record["subclass"]["sections"][0]
    section["links"] = links
    with pytest.raises(ValidationError):
        validate(record, schema)
    section["text"] = "Lore"
    validate(record, schema)


def _curse(icon=_ICON, legacy="", body=""):
    return f'<h2 class="title">{icon}Curse</h2>{legacy}{body}'


@pytest.mark.parametrize("legacy", ["", _LEGACY])
def test_a_curse_has_its_traits_source_and_stages(run, legacy):
    stages = "".join(
        f'<span class="hanging-indent"><b>Cursebound {n}</b> Stage {n}.</span>' for n in (1, 2)
    )
    trait = '<span class="trait"><a href="/Traits.aspx?ID=9">Divine</a></span><br />'
    record = run(
        "You see." + _curse(legacy=legacy, body=f"{trait}{_SOURCE}You burn.<br /><br />{stages}")
    )
    (curse,) = record["subclass"]["sections"]
    assert (curse["name"], curse["text"]) == ("Curse", "You burn.")
    assert [trait["name"] for trait in curse["traits"]] == ["Divine"]
    assert [source["name"] for source in curse["sources"]] == ["Core Rulebook"]
    assert [(stage["name"], stage["text"]) for stage in curse["sections"]] == [
        ("Cursebound 1", "Stage 1."),
        ("Cursebound 2", "Stage 2."),
    ]


@pytest.mark.parametrize(
    "curse, error",
    [
        (_curse(icon=_ICON.replace("Standard", "Limited"), body="You burn."), "Not the page's PFS"),
        (_curse(icon=_ICON.replace("</a>", "The </a>"), body="You burn."), "Text in the link"),
        (_curse(legacy=f"Loose.{_LEGACY}", body="You burn."), "before Legacy Content"),
        (_curse(body=f"Loose.<br />{_SOURCE}You burn."), "text before the source"),
    ],
)
def test_a_curse_with_an_unexpected_part_fails(run, curse, error):
    with pytest.raises(AssertionError, match=error):
        run(f"You see.{curse}")


def test_a_legacy_curse_keeps_the_headings_after_its_text(run):
    record = run("You see." + _curse(legacy=_LEGACY, body='Burn.<h3 class="title">Ash</h3>Cough.'))
    (curse,) = record["subclass"]["sections"]
    assert curse["text"] == "Burn."
    assert [(entry["name"], entry["text"]) for entry in curse["sections"]] == [("Ash", "Cough.")]


def test_an_action_that_is_its_own_heading(run):
    heading = f'<h2 class="title"><a href="Actions.aspx?ID=5">Restore</a> {_ACTION_ICON} </h2>'
    record = run(f"You feel.{heading}{_SOURCE}<hr />You heal.")
    (ability,) = record["subclass"]["abilities"]
    assert (ability["name"], ability["text"]) == ("Restore", "You heal.")
    assert record["subclass"]["text"] == "You feel."


def test_the_link_to_the_feats_of_an_element_is_dropped(run):
    feats = (
        '<h2 class="title">Impulse Feats</h2><u>Click here for a list of all {} impulse feats</u>.'
    )
    blast = '<h2 class="title">Blast<span>Level 1</span></h2>1d6 fire'
    record = run(f"You burn.{feats.format('Enigma')}{blast}")
    assert _sections(record) == [("Blast", 1, "1d6 fire")]
    with pytest.raises(AssertionError, match="Not a link"):
        run(f"You burn.{feats.format('Fire')}{blast}")
    with pytest.raises(AssertionError, match="Headings under the link"):
        run(f"You burn.{feats.format('Enigma')}{blast.replace('h2', 'h3')}")


def test_a_heading_with_nothing_under_it_fails(run):
    with pytest.raises(ValidationError):
        run('You sing.<h2 class="title">Verse</h2>')


@pytest.mark.parametrize("pair", list(subclass.KINDS.values()))
def test_only_an_element_can_have_no_text(run, monkeypatch, pair):
    monkeypatch.setitem(subclass.KINDS, "Muses", ("Bard", pair[1]))
    if pair[1] == "Element":
        assert "text" not in run('<h2 class="title">Blast</h2>1d6 fire')["subclass"]
        with pytest.raises(ValidationError):
            run("")
        return
    with pytest.raises(ValidationError):
        run('<h2 class="title">Blast</h2>1d6 fire')


_STATISTICS = (
    "You bond.<br /><b>Tradition</b> Primal<hr /><b>Size</b> Medium<br />"
    "<b>Brute</b> <i>Str</i> 18, <i>Dex</i> 14; +2 AC (+3 Dex cap)<br /><b>Speed</b> 25 feet"
    "<hr /><b>Eidolon Abilities</b> <i>Initial</i> bite"
)
_EIDOLON = {
    "folder": "Eidolons",
    "owner": "",
    "source": "".join(
        f'<span class="trait"><a href="/Traits.aspx?ID={aonid}">{name}</a></span>'
        for aonid, name in ((386, "Eidolon"), (15, "Beast"))
    )
    + _SOURCE,
}


def test_the_statistics_of_an_eidolon_are_entries(run):
    page = run(_STATISTICS + _box("Bite", "It bites.", "Level 7"), **_EIDOLON)["subclass"]
    assert (page["class"], page["kind"], page["text"]) == ("Summoner", "Eidolon", "You bond.")
    assert [trait["name"] for trait in page["traits"]] == ["Eidolon", "Beast"]
    assert [(s["name"], s["text"]) for s in page["sections"]] == [
        ("Tradition", "Primal"),
        ("Size", "Medium"),
        ("Brute", "*Str* 18, *Dex* 14; +2 AC (+3 Dex cap)"),
        ("Speed", "25 feet"),
        ("Eidolon Abilities", "*Initial* bite"),
        ("Bite", "It bites."),
    ]


@pytest.mark.parametrize(
    "body, changed, error",
    [
        (_STATISTICS.replace("<hr /><b>Size", "<br /><b>Size"), {}, "Rules above"),
        (_STATISTICS.replace("<b>Speed", "<hr /><b>Speed"), {}, "Rules above"),
        (
            _STATISTICS.replace("<hr /><b>Size", "<br /><b>Size").replace(
                "<br /><b>Speed", "<hr /><b>Speed"
            ),
            {},
            "Rules above",
        ),
        (_STATISTICS, {"source": _SOURCE}, "has traits"),
        (_STATISTICS, {"source": _EIDOLON["source"].replace("Eidolon", "Fey")}, "has traits"),
        (_STATISTICS, {"owner": "Summoner"}, "is a choice of Summoner"),
    ],
)
def test_an_unexpected_part_of_an_eidolon_fails(run, body, changed, error):
    with pytest.raises(AssertionError, match=error):
        run(body, **(_EIDOLON | changed))


def _sidebar(content):
    return f'<div class="sidebar"> <div>{content}</div></div>'


@pytest.mark.parametrize("legacy", ["", _LEGACY])
def test_sidebars_are_the_last_sections(run, legacy):
    sidebars = _sidebar("<h2>Sins</h2>Sins vary.") + _sidebar("<h2>Virtues</h2>So do they.")
    body = "You sing." + _box("Finale", "You bow.")
    page = run(body, legacy=legacy + sidebars)["subclass"]
    assert page["text"] == "You sing."
    assert [(s["name"], s["text"]) for s in page["sections"]] == [
        ("Finale", "You bow."),
        ("Sins", "Sins vary."),
        ("Virtues", "So do they."),
    ]


@pytest.mark.parametrize("content", ["", "Sins vary.", "Sins vary.<h2>Sins</h2>They do."])
def test_a_sidebar_that_does_not_start_with_a_heading_fails(run, content):
    with pytest.raises(AssertionError, match="A sidebar with no heading"):
        run("You sing." + _box("Finale", "You bow."), legacy=_sidebar(content))


def _drain(name):
    icon = "<span class='action' title='Two Actions'>[two-actions]</span>"
    return f'You sing.<h3 class="title">{name}{icon} </h3>{_SOURCE}<hr />You drain.'


@pytest.mark.parametrize(
    "name",
    [
        "",
        "<b>Drain</b>",
        "<a>Drain</a>",
        '<a href="">Drain</a>',
        '<a href="Actions.aspx">Drain</a>',
        '<a href="Actions.aspx?ID=">Drain</a>',
        '<a href="javascript:void(0);">Drain</a>',
        '<a href="Spells.aspx?ID=7">Drain</a>',
        '<a href="Actions.aspx?ID=7"></a>Drain',
    ],
)
def test_an_action_with_a_broken_heading_fails(run, name):
    with pytest.raises(AssertionError, match="heading|no name"):
        run(_drain(name))


def test_an_action_without_a_page_has_no_link(run):
    (action,) = run(_drain("Drain "))["subclass"]["abilities"]
    assert (action["name"], action["text"]) == ("Drain", "You drain.")
    assert action["action_type"]["name"] == "Two Actions"
    assert "link" not in action


def test_the_kinds_are_in_the_schema_and_the_run_script():
    script = (_ROOT / "bin/pf2_run_subclasses.sh").read_text()
    assert re.search('FOLDERS="(.*)"', script)[1].split() == list(subclass.KINDS)
    schema = json.loads((_ROOT / "pfsrd2/schema/subclass.schema.json").read_text())
    page = schema["definitions"]["subclass"]
    assert schema["properties"]["game-obj"]["enum"] == list(subclass.KINDS)
    classes, kinds = zip(*subclass.KINDS.values(), strict=True)
    assert page["properties"]["class"]["enum"] == sorted(set(classes))
    assert page["properties"]["kind"]["enum"] == sorted(kinds)
    assert {"class", "kind"} <= set(page["required"])
