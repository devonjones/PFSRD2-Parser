"""Tests for pfsrd2/archetype.py. run writes a page about an archetype of bards, with the parts a
test replaces, and returns the record the parser writes for it."""

import difflib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import ValidationError, validate

from pfsrd2 import archetype, subclass
from pfsrd2 import lore as lore_module
from tests.test_monster_family_grants_pipeline import _SITE, needs_site
from tests.test_subclass import _BLOCK, _MODIFICATIONS, _MORTAR

_ROOT = Path(archetype.__file__).parent.parent
_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Core Rulebook pg. 5</i></a><br />'
# As on AoN, where the tags are closed in the wrong order
_ICON = (
    '<a href="PFS.aspx"><span style="float:left;"><img alt="PFS Standard" src="P.png"></a></span>'
)
_LEGACY = '<h3 class="title">Legacy Content</h3>'
_BARD = '<a href="Classes.aspx?ID=32">bard</a>'
_ADJUSTMENT = "<b>Piper Adjustments:</b> You pipe."
_FIRST = (
    '<h3 class="title">Piper 1st</h3>You must select Piper Dedication.<br /><br />'
    f"<b>Prerequisites:</b> You must be a {_BARD}. <br /><br />"
)


def _feat(name, aonid, trait):
    return (
        f'<h2 class="title">{_ICON}<a href="Feats.aspx?ID={aonid}">{name}</a> '
        f'<span style="margin-left:auto">Feat 2</span></h2><span class="trait">'
        f'<a href="/Traits.aspx?ID=5">{trait}</a></span><br />{_SOURCE}<hr />You toot.<br />'
    )


_FEATS = (
    '<h1 class="title">Additional Feats</h1><b>Source</b> Some book<br />Some archetypes.<br />'
    + _feat("Loud Pipes", 8, "Bard")
    + _feat("Piper Dedication", 9, "Dedication")
)


@pytest.fixture
def run(tmp_path, stub_database, monkeypatch):
    stub_database(lore_module)
    seen = []
    monkeypatch.setattr(archetype, "link_edition_pass", lambda s: seen.append(json.dumps(s)))

    def _run(
        body=_FIRST + _ADJUSTMENT,
        rarity="",
        legacy="",
        feats=_FEATS,
        note="",
        source=_SOURCE,
        aonid=1,
    ):
        html = (
            '<span><h1><a href="Archetypes.aspx">All Archetypes</a></h1></span><span></span><hr />'
            f'<span>{note}<h1 class="title">{_ICON}<a href="Archetypes.aspx?ID={aonid}">Piper</a></h1>'
            f"{legacy}{rarity}{source}You march.<br />"
            f"{body}{feats}"
        )
        page = tmp_path / f"Archetypes.aspx.ID_{aonid}"
        page.write_text(f'<html><body><div id="main">{html}</div></body></html>')
        options = SimpleNamespace(
            output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=False
        )
        archetype.parse_archetype(str(page), options)
        (path,) = (tmp_path / "out/archetypes/core_rulebook").glob("*.json")
        return json.loads(path.read_text())

    _run.seen = seen
    return _run


def _brief(section):
    return section.get("name"), section.get("level"), section.get("text")


def test_a_page(run):
    record = run()
    page = record["archetype"]
    assert (record["name"], record["type"], record["game-obj"]) == (
        "Piper",
        "archetype",
        "Archetypes",
    )
    assert (record["edition"], record["pfs"]["availability"]) == ("remastered", "Standard")
    assert (page["category"], page["text"]) == ("class", "You march.")
    assert page["prerequisite"] == "You must be a bard."
    assert [link["game-obj"] for link in page["links"]] == ["Classes"]
    assert page["adjustments"] == [
        {"type": "section", "name": "Piper Adjustments", "text": "You pipe."}
    ]
    assert [_brief(s) for s in page["sections"]] == [
        ("Piper", 1, "You must select Piper Dedication.")
    ]


@pytest.mark.parametrize("title", [True, False])
def test_the_feats_are_cut_off_but_the_dedication_is_linked(run, title):
    feats = _FEATS if title else _FEATS[_FEATS.index("<h2") :]
    record = run(feats=feats)
    name = "Piper Dedication"
    link = {"type": "link", "name": name, "alt": name, "game-obj": "Feats", "aonid": 9}
    assert record["archetype"]["dedication"] == link
    assert "toot" not in json.dumps(record) and "Some archetypes" not in json.dumps(record)


def test_a_page_without_one_dedication_fails(run):
    with pytest.raises(ValueError):
        run(feats=_feat("Loud Pipes", 8, "Bard"))
    with pytest.raises(ValueError):
        run(feats=_FEATS + _feat("Drum Dedication", 10, "Dedication"))
    with pytest.raises(AssertionError, match="no feats"):
        run(feats="")


@pytest.mark.parametrize(
    "feats, error",
    [
        (_FEATS.replace("Feats.aspx?ID=9", "Feats.aspx?ID=x"), "No link to the feat"),
        (f"<div>{_FEATS}</div>", "Feats in a box"),
        (_FEATS.replace("<h1", "<div><h1").replace("</h1>", "</h1></div>"), "Feats in a box"),
        (_FEATS.replace("<h2", "<div><h2", 1) + "</div>", "Feats in a box"),
        (_FEATS + '<h3 class="title">Encore 5th</h3>Again.', "After the feats: .*Encore 5th"),
        (
            _FEATS + '<div class="sidebar"><h2>Pipes</h2>All sorts.</div>',
            "After the feats: .*Pipes",
        ),
    ],
)
def test_what_the_feats_can_not_have(run, feats, error):
    with pytest.raises(AssertionError, match=error):
        run(feats=feats)


def test_headings_inside_the_feats_are_cut_with_them(run):
    spoilers = '<h3 class="title">This Feat may contain spoilers from the Piper Adventure</h3>'
    record = run(feats=_FEATS + _LEGACY + spoilers)
    assert record["edition"] == "remastered"
    assert "spoilers" not in json.dumps(record)


def test_the_opening_is_read(run):
    page = run(f"See {_BARD}.<br /><br /><b>Home</b> Ustalav" + _FIRST + _ADJUSTMENT)["archetype"]
    assert re.split(r"\s*\n\s*", page["text"]) == ["You march.", "See bard."]
    assert page["links"][0]["aonid"] == 32
    assert _brief(page["sections"][0]) == ("Home", None, "Ustalav")


def test_a_source_that_names_no_book_fails(run):
    with pytest.raises(AssertionError, match="Piper has no source"):
        run(source="<b>Source</b> Core Rulebook<br />")


def test_a_label_with_the_colon_outside_the_bold(run):
    first = _FIRST.replace("Prerequisites:</b>", "Prerequisites</b>:")
    page = run(first + "<b>Piper Adjustments</b>: You pipe.")["archetype"]
    assert page["prerequisite"] == "You must be a bard."
    assert _brief(page["adjustments"][0]) == ("Piper Adjustments", None, "You pipe.")


def test_spaces_around_a_label_and_its_colon(run):
    first = _FIRST.replace("Prerequisites:</b>", " Prerequisites </b> :")
    page = run(
        first + "<b>Piper Adjustments : </b>Check. <b>Success </b>Good.<br /><br />"
        "<b>Font Adjustment </b> : You gain it."
    )["archetype"]
    assert page["prerequisite"] == "You must be a bard."
    assert [_brief(a) for a in page["adjustments"]] == [
        ("Piper Adjustments", None, "Check."),
        ("Font Adjustment", None, "You gain it."),
    ]
    assert page["adjustments"][0]["success"] == "Good."
    assert "sections" not in page["sections"][0]


def test_spaces_in_the_headings_of_the_feats(run):
    feats = _FEATS.replace("Piper Dedication</a>", " Piper Dedication </a>")
    feats = feats.replace("Feat 2</span>", "Feat 2 </span>")
    feats += "<h3> </h3><h3>Legacy Content </h3>Old."
    record = run(feats=feats)
    assert record["archetype"]["dedication"]["name"] == "Piper Dedication"


def test_the_pfs_note(run):
    label = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u>'
    record = run(rarity=f"{label} Ask first.<br />")
    assert record["pfs"]["note"] == "Ask first."
    assert record["archetype"]["text"] == "You march."


def test_an_action_of_a_feature(run):
    action = (
        '<h3 class="title">Encore 5th</h3><div class="calledAction"><h3 class="title">'
        "<a href='Actions.aspx?ID=7'>Sting</a> <span class='action' title='Reaction'>[reaction]</span>"
        f"</h3>{_SOURCE}<b>Trigger</b> You are hit.<hr />You sting.</div>"
    )
    record = run(_FIRST + _ADJUSTMENT + action)
    (ability,) = record["archetype"]["sections"][1]["abilities"]
    parts = (ability["name"], ability["trigger"], ability["text"])
    assert parts == ("Sting", "You are hit.", "You sting.")
    validate(record, _schema())


def test_a_legacy_page_and_its_remastered_version(run):
    note = (
        '<div class="siderbarlook">There is a Remastered version '
        '<a href="Archetypes.aspx?ID=5&NoRedirect=1">here</a>.</div>'
    )
    record = run(legacy=_LEGACY, note=note)
    assert record["edition"] == "legacy"
    assert record["archetype"]["text"] == "You march."
    assert (record["alternate_link"]["aonid"], record["alternate_link"]["alternate_type"]) == (
        5,
        "remastered",
    )


def test_features_nested_under_legacy_content(run):
    page = run(_FIRST.replace("h3", "h4") + _ADJUSTMENT, legacy=_LEGACY)["archetype"]
    assert [_brief(s)[:2] for s in page["sections"]] == [("Piper", 1)]


def test_a_second_page_with_the_same_name_and_book_fails(run):
    run()
    with pytest.raises(AssertionError, match="holds Archetypes 1, not Archetypes 2"):
        run(aonid=2)


def test_the_rarity(run):
    def span(name):
        return f'<span class="trait"><a href="/Traits.aspx?ID=7">{name}</a></span><br />'

    for name in ("Uncommon", "Rare", "Unique"):
        traits = run(rarity=span(name))["archetype"]["traits"]
        assert [trait["name"] for trait in traits] == [name]
    with pytest.raises(AssertionError, match="has traits"):
        run(rarity=span("Bard"))


def test_the_edition_pass_sees_the_embedded_traits(run):
    """A trait's own links follow the record's edition too (9glj)."""
    run(rarity='<span class="trait"><a href="/Traits.aspx?ID=7">Rare</a></span><br />')
    (seen,) = run.seen
    assert '"type": "trait"' in seen


def test_a_space_before_the_source(run):
    assert run(rarity=" ")["archetype"]["text"] == "You march."


def test_adjustments(run):
    page = run(
        _FIRST.replace("<br /><br />", "<br />You lose Muses.<br /><br />", 2).replace(
            "Dedication.<br />You lose Muses.", "Dedication."
        )
        + "<b>Font Adjustment:</b> You gain <a href='Feats.aspx?ID=4'>Lore</a>.<br /><br />More."
        "<br /><br /><b>Druid Piper Adjustments</b>: You growl.<br /><br /><b>Way Skill</b> Arcana"
        "<br /><br /><b>Adjustment Period</b> A week."
    )["archetype"]
    assert page["prerequisite"] == "You must be a bard."
    assert [_brief(a) for a in page["adjustments"]] == [
        (None, None, "You lose Muses."),
        ("Font Adjustment", None, "You gain Lore.  \n  \nMore."),
        ("Druid Piper Adjustments", None, "You growl."),
    ]
    assert page["adjustments"][1]["links"][0]["aonid"] == 4
    (first,) = page["sections"]
    assert _brief(first) == ("Piper", 1, "You must select Piper Dedication.")
    assert [_brief(s) for s in first["sections"]] == [
        ("Way Skill", None, "Arcana"),
        ("Adjustment Period", None, "A week."),
    ]


def test_a_bold_name_inside_a_line_is_no_label(run):
    with pytest.raises(AssertionError, match="see <b>Font Adjustment</b> there"):
        run(_FIRST + "<b>Piper Adjustments:</b> You pipe, see <b>Font Adjustment</b> there.")


def test_the_results_of_a_check_in_an_adjustment(run):
    (adjustment,) = run(
        _FIRST + "<b>Piper Adjustments:</b> Attempt a flat check. <b>Critical Success</b> Loud. "
        "<br /><b>Success</b> Good.<br /><b>Failure</b> Bad.<br /><br />Once per day."
    )["archetype"]["adjustments"]
    assert re.split(r"\s*\n\s*", adjustment["text"]) == [
        "Attempt a flat check.",
        "Once per day.",
    ]
    results = [adjustment[key] for key in ("critical_success", "success", "failure")]
    assert results == ["Loud.", "Good.", "Bad."]


def test_a_page_with_no_adjustments_or_prerequisites_fails(run):
    with pytest.raises(AssertionError, match="has no adjustments"):
        run(_FIRST)
    with pytest.raises(ValueError):
        run('<h3 class="title">Piper 1st</h3>You pipe.<br /><br />' + _ADJUSTMENT)
    with pytest.raises(AssertionError, match="has empty prerequisites"):
        run(_FIRST.replace(f"You must be a {_BARD}. ", "") + _ADJUSTMENT)
    with pytest.raises(AssertionError, match="An adjustment with no text"):
        run(_FIRST + "<b>Piper Adjustments:</b>")


@pytest.mark.parametrize(
    "heading, name, level",
    [
        ("Encore 5th", "Encore", 5),
        ("Encore (1st)", "Encore", 1),
        ("Encore <span>17th</span>", "Encore", 17),
        ("Table 5-1: Pipes", "Table 5-1: Pipes", None),
    ],
)
def test_the_level_of_a_feature(run, heading, name, level):
    body = _FIRST + _ADJUSTMENT + f'<h3 class="title">{heading}</h3>Again.'
    assert _brief(run(body)["archetype"]["sections"][1]) == (name, level, "Again.")


def test_two_levels_on_a_feature_fail(run):
    with pytest.raises(AssertionError, match="Two levels"):
        run(_FIRST + _ADJUSTMENT + '<h3 class="title">Encore 5th <span>7th</span></h3>Again.')


def test_features_one_heading_level_below_the_first(run):
    first = _FIRST.replace("h3", "h2")
    body = first + _ADJUSTMENT + '<h3 class="title">Encore<span>7th</span></h3>Again.'
    body += '<h2 class="title">Finale 9th</h2>Last.'
    names = [_brief(s)[:2] for s in run(body)["archetype"]["sections"]]
    assert names == [("Piper", 1), ("Encore", 7), ("Finale", 9)]


def test_a_sidebar_and_a_pointer_to_the_rules(run):
    sidebar = '<div class="sidebar"><div><h2>Pipes</h2>All sorts.</div></div>'
    pointer = (
        "<br /><br /><u><a href='Rules.aspx?ID=2'>Click here for more rules on using this "
        "archetype.</a></u><br />"
    )
    record = run(sidebar + _FIRST + _ADJUSTMENT + pointer)
    assert _brief(record["archetype"]["sections"][-1]) == ("Pipes", None, "All sorts.")
    assert "Click here" not in json.dumps(record)
    with pytest.raises(AssertionError, match="Not a link to the rules"):
        run(_FIRST + _ADJUSTMENT + pointer.replace("Rules.aspx", "Feats.aspx"))


def test_a_list_of_entries_under_an_entry(run):
    body = (
        _FIRST + _ADJUSTMENT + "<br /><br /><b>Pipe Spells</b> <ul><li><b>Air</b> "
        "<a href='Spells.aspx?ID=3'>gust</a></li><li><b>Fire</b> spark</li></ul>"
    )
    (first,) = run(body)["archetype"]["sections"]
    (spells,) = first["sections"]
    assert [_brief(s) for s in spells["sections"]] == [
        ("Air", None, "gust"),
        ("Fire", None, "spark"),
    ]
    assert spells["sections"][0]["links"][0]["aonid"] == 3


def test_sections_that_repeat_a_subclass_record_are_linked(run, monkeypatch):
    repeated = [None, "Piper", "Tune"]
    monkeypatch.setitem(archetype.REPRINTS, "Piper", (("Muses", 6, "Pipes"), repeated))
    body = (
        _FIRST.replace("</a>. <br />", "</a>. <br />You lose Muses.<br />")
        + _ADJUSTMENT
        + '<br /><br /><b>Tune</b> Inside.<h3 class="title">Encore 5th</h3>Again.'
        "<br /><br /><b>Tune</b> La."
    )
    page = run(body)["archetype"]
    link = {"type": "link", "name": "Pipes", "alt": "Pipes", "game-obj": "Muses", "aonid": 6}
    lost, piper_adjustment = page["adjustments"]
    first, encore = page["sections"]
    assert lost["link"] == first["link"] == encore["sections"][0]["link"] == link
    # Only the outermost section has the link
    assert not any("link" in s for s in (piper_adjustment, first["sections"][0], encore))
    for wrong in ([*repeated, "Gone"], ["Piper", None, "Tune"]):
        monkeypatch.setitem(archetype.REPRINTS, "Piper", (("Muses", 6, "Pipes"), wrong))
        with pytest.raises(AssertionError, match="links"):
            run(body)


def test_a_siege_weapon_goes_with_the_last_adjustment(run):
    modifications = "<br /><br /> Choose one modification." + _MODIFICATIONS
    first = _FIRST + "<b>Font Adjustment:</b> You gain it.<br /><br />" + _ADJUSTMENT
    page = run(first + _MORTAR + _BLOCK + modifications)["archetype"]
    other, adjustment = page["adjustments"]
    assert "sections" not in other
    (mortar,) = adjustment["sections"]
    assert mortar["links"][0]["game-obj"] == "SiegeWeapons"
    (first,) = page["sections"]
    text = "You must select Piper Dedication.  \n  \nChoose one modification."
    assert first["text"] == text
    assert [s["name"] for s in first["sections"]] == ["Contained", "Enhanced", "Sprung"]
    with pytest.raises(AssertionError, match="has 2 siege weapons"):
        run(_FIRST + _ADJUSTMENT + (_MORTAR + _BLOCK + modifications) * 2)


def _walk(sections):
    for section in sections:
        yield section
        yield from _walk(section.get("sections", []))


def _words(part):
    """The words of a section with everything inside it."""
    inside = part.get("abilities", []) + part.get("sections", [])
    text = re.sub("['’]", "", part.get("text") or "").lower()
    return re.findall(r"[a-z0-9]+", text) + [word for each in inside for word in _words(each)]


@needs_site
@pytest.mark.parametrize(
    "aonid, name",
    [
        *((122, "Spellshot"), (282, "Avenger"), (283, "Bloodrager"), (285, "Vindicator")),
        *((304, "Battle Harbinger"), (329, "Munitions Master")),
    ],
)
def test_the_linked_subclass_record_has_the_text(aonid, name, monkeypatch):
    # The pass reads the developer's own store, and only changes aonids
    monkeypatch.setattr(archetype, "link_edition_pass", lambda struct: None)
    (folder, subclass_id, title), repeated = archetype.REPRINTS[name]
    options = SimpleNamespace(dryrun=True, stdout=False, skip_schema=False)

    def build(fxn, folder, aonid):
        (page,) = (_SITE / folder).glob(f"{folder}.aspx.ID_{aonid}")
        return fxn(str(page), options)

    record = build(subclass._subclass_struct, folder, subclass_id)
    assert record["name"] == title
    page = build(archetype._archetype_struct, "Archetypes", aonid)["archetype"]
    linked = [s for s in _walk(page["adjustments"] + page["sections"]) if "link" in s]
    assert len(linked) == len(repeated)
    for section in linked:
        words, there = _words(section), _words(record["subclass"])
        diff = difflib.SequenceMatcher(None, words, there, autojunk=False).get_opcodes()
        # A level or a name that is a field of its own in the subclass record
        missing = [words[a:b] for kind, a, b, _, _ in diff if kind in ("delete", "replace")]
        assert all(len(run) <= 3 for run in missing), (section["name"], missing)


def test_every_reprint_is_checked_against_its_page():
    mark = test_the_linked_subclass_record_has_the_text.pytestmark
    (cases,) = [m.args[1] for m in mark if m.name == "parametrize"]
    assert {name for _, name in cases} == set(archetype.REPRINTS)


def _schema():
    return json.loads((_ROOT / "pfsrd2/schema/archetype.schema.json").read_text())


@pytest.mark.parametrize("key", ["prerequisite", "dedication", "adjustments", "sections"])
def test_the_schema_requires_what_a_class_archetype_has(run, key):
    record = run()
    validate(record, _schema())
    del record["archetype"][key]
    with pytest.raises(ValidationError):
        validate(record, _schema())


def test_the_schema_takes_no_unknown_key(run):
    for part in ("adjustments", "sections"):
        record = run()
        record["archetype"][part][0]["links_to"] = "x"
        with pytest.raises(ValidationError):
            validate(record, _schema())


@pytest.mark.parametrize(
    "part, key, value",
    [
        ("sections", "text", None),  # nothing but a name
        ("sections", "name", None),
        ("adjustments", "text", None),
        ("sections", "level", 21),
        ("sections", "level", 0),
    ],
)
def test_what_the_schema_refuses_in_a_part(run, part, key, value):
    record = run()
    validate(record, _schema())
    section = record["archetype"][part][0]
    if value is None:
        del section[key]
    else:
        section[key] = value
    with pytest.raises(ValidationError):
        validate(record, _schema())


def test_only_a_link_to_a_siege_weapon_can_stand_without_text(run):
    record = run()
    section = record["archetype"]["sections"][0]
    del section["text"]
    link = {"type": "link", "name": "Mortar", "alt": "Mortar", "aonid": 36}
    section["links"] = [link | {"game-obj": "SiegeWeapons"}]
    validate(record, _schema())
    section["links"] = [link | {"game-obj": "Weapons"}]
    with pytest.raises(ValidationError):
        validate(record, _schema())
