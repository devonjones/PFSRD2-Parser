"""Tests for pfsrd2/character_class.py. run writes a page about an imp class, with the parts a
test replaces, and returns the class object of the record the parser writes for it, or with
whole=True the record."""

import json
from types import SimpleNamespace

import pytest
from jsonschema import ValidationError

from pfsrd2 import character_class
from pfsrd2 import lore as lore_module
from universal import universal

_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Core Rulebook pg. 5</i></a><br />'
_ICON = (
    '<a href="PFS.aspx"><span style="float:left;"><img alt="PFS Standard" src="P.png"></a></span>'
)
_NAV = (
    '<span><h1><a href="Classes.aspx?ID=1">Imp</a></h1><hr /></span>'
    '<span><h2><a href="Classes.aspx?ID=1">Imp Details</a> | <a href="Feats.aspx?Traits=4">Imp Feats'
    "</a></h2></span><hr />"
)
_FIRE = '<a href="Traits.aspx?ID=9">Fire</a>'
_TERMS = (
    f'<div class="sidebar-nofloat"><h2>Key Terms </h2>You\'ll see these.<br /><br /><b>{_FIRE}</b>: '
    f"It burns.<br /><br />It hurts.<br /><br /><b>{_FIRE} and <a href='Traits.aspx?ID=7'>Ice</a>:"
    "</b> Both.</div>"
)
_KEY = "<b>Key Ability: STRENGTH OR DEXTERITY</b><br />A boost.<br /><br />"
_HIT_POINTS = "<b>Hit Points: 8 plus your Constitution modifier</b><br />You gain them.<br />"
_LISTS = (
    '<h2 class="title">You Might...</h2><ul><li>Burn.</li></ul>'
    '<h2 class="title">Others Probably...</h2><ul><li>Run.</li></ul>'
)
_SKILLS = (
    'Trained in <a href="Skills.aspx?ID=3">Stealth</a><br /> Trained in a number of additional '
    "skills equal to 3 plus your Intelligence modifier<br />"
)
_PROFICIENCIES = {
    "Perception": "Expert in Perception<br />",
    "Saving Throws": "Trained in Will<br />",
    "Skills": _SKILLS,
    "Attacks": "Trained in claws<br />",
    "Defenses": "Untrained in all armor<br /> Trained in unarmored defense<br />",
}
_FEATURES = '<h2 class="title">Imp Feats </h2>You gain a feat.<br />'
_REACTION = "<span class='action' title='Reaction'>[reaction]</span>"
_ONE = "<span class='action' title='Single Action'>[one-action]</span>"
_THREE = "<span class='action' title='Three Actions'>[three-actions]</span>"

_LEVELS = tuple(range(1, 21))


def _heading(name, right=None, tag="h2"):
    right = f' <span style="margin-left:auto; margin-right:0">{right}</span>' if right else ""
    return f'<{tag} class="title">{name}{right}</{tag}>'


def _action(icons=_REACTION, body="<b>Trigger</b> You are hit.<hr />You sting.", traits=""):
    heading = f'<h3 class="title"><a href="Actions.aspx?ID=7">Sting</a>  {icons} </h3>'
    return f"{heading}{traits}{_SOURCE}{body}"


def _box(*args, **kwargs):
    return f'<div class="calledAction">{_action(*args, **kwargs)}</div>'


def _table(first="Initial proficiencies, imp feat", levels=_LEVELS, columns=None):
    header = "".join(f"<td><b>{c}</b></td>" for c in columns or ["Your Level", "Class Features"])
    rows = "".join(
        f"<tr><td>{level}</td><td>{first if level == 1 else 'Skill feat'}</td></tr>"
        for level in levels
    )
    return f'<table class="inner"><tr>{header}</tr>{rows}</table>'


def _slots(first="2", footnote="", ranks=10, cantrips="5"):
    names = ["1st", "2nd", "3rd", *(f"{rank}th" for rank in range(4, 11))][:ranks]
    header = "".join(f"<td><b>{name}</b></td>" for name in ["Your Level", "Cantrips", *names])
    cells = f"<td>{cantrips}</td><td>{first}</td>" + "<td>&mdash;</td>" * (ranks - 1)
    rows = "".join(f"<tr><td>{level}</td>{cells}</tr>" for level in range(1, 21))
    foot = f'<tfoot><tr><td colspan="12">{footnote}</td></tr></tfoot>' if footnote else ""
    return f'<table class="inner spells-per-day"><tr>{header}</tr>{rows}{foot}</table>'


@pytest.fixture
def run(tmp_path, stub_database):
    licensed = stub_database(lore_module)

    def _run(
        features=_FEATURES,
        table=None,
        name="Imp",
        banner="",
        after_title="",
        before_summary="",
        statistics=_KEY + _HIT_POINTS + _TERMS,
        roleplaying="Roleplaying the Imp",
        lead="",
        proficiencies=None,
        whole=False,
    ):
        ranks = {**_PROFICIENCIES, **(proficiencies or {})}
        ranks = "".join(_heading(key) + lines for key, lines in ranks.items() if lines)
        body = (
            f'{_NAV}<span></span><span>{banner}<h1 class="title">{_ICON}{name} </h1></span>'
            f"{after_title}{_SOURCE}{before_summary}<i>Imps {_FIRE}.</i><br /><br />{statistics}"
            f'<h1 class="title">{roleplaying}</h1>{lead}{_heading("In Downtime...")}You nap.<br />'
            f'{_LISTS}<h1 class="title">Initial Proficiencies</h1>You have ranks.<br />{ranks}'
            f'<h1 class="title">Class Features</h1>You gain these.{table or _table()}{features}'
        )
        page = tmp_path / "Classes.aspx.ID_1"
        page.write_text(f'<html><body><div id="main">{body}</div></body></html>')
        options = SimpleNamespace(
            output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=False
        )
        character_class.parse_class(str(page), options)
        (path,) = (tmp_path / "out").rglob("*.json")
        assert path.parent.relative_to(tmp_path / "out").as_posix() == "classes/core_rulebook"
        record = json.loads(path.read_text())
        return record if whole else record["class"]

    _run.licensed = licensed
    return _run


def _shape(section):
    """A section, action or feature as (name, text, what is in it)."""
    inner = [_shape(sub) for sub in section.get("abilities", []) + section.get("sections", [])]
    return section["name"], section.get("text"), inner


def _feature(run, html):
    """The feature Alchemy, whose text is "Mix." and html."""
    return run(features=_heading("Alchemy", "Level 3") + "Mix." + html)["features"][0]


def test_the_opening(run):
    record = run(whole=True)
    page = record["class"]
    assert (record["name"], record["type"], record["game-obj"]) == ("Imp", "class", "Classes")
    assert record["edition"] == "remastered" and record["pfs"]["availability"] == "Standard"
    assert page["name"] == "Imp" and page["summary"] == "Imps Fire."
    assert [link["name"] for link in page["links"]] == ["Fire"]
    key = page["key_attribute"]
    assert (key["attributes"], key["text"]) == (["Strength", "Dexterity"], "A boost.")
    assert "or_other" not in key
    assert (page["hit_points"]["value"], page["hit_points"]["text"]) == (8, "You gain them.")
    assert [section["name"] for section in page["roleplaying"]] == ["In Downtime..."]
    assert (page["you_might"], page["others_probably"]) == (["Burn."], ["Run."])
    assert "sidebars" not in page and "spell_slots" not in page and "access" not in page


def test_a_key_term_goes_on_to_the_next_one(run):
    terms = run()["key_terms"]
    assert _shape(terms) == (
        "Key Terms",
        "You'll see these.",
        [("Fire", "It burns.  \n  \nIt hurts.", []), ("Fire and Ice", "Both.", [])],
    )
    links = [[link["aonid"] for link in term["links"]] for term in terms["sections"]]
    assert links == [[9], [9, 7]]


def test_other_sidebars_are_kept_apart_from_the_key_terms(run):
    other = '<div class="sidebar-nofloat"><h2>Naps</h2>Imps nap.</div>'
    page = run(statistics=_KEY + _HIT_POINTS + other + _TERMS)
    assert [_shape(box) for box in page["sidebars"]] == [("Naps", "Imps nap.", [])]
    assert page["key_terms"]["name"] == "Key Terms"
    page = run(statistics=_KEY + _HIT_POINTS + other)
    assert "key_terms" not in page and len(page["sidebars"]) == 1


@pytest.mark.parametrize("tag", ["h2", "h3"])
@pytest.mark.parametrize("legacy", ["", *(_heading("Legacy Content", tag=t) for t in ("h2", "h3"))])
def test_any_other_heading_in_the_opening_fails(run, tag, legacy):
    with pytest.raises(AssertionError, match="A heading in the opening"):
        naps = _heading("Naps", tag=tag) + "Imps nap."
        run(after_title=legacy, statistics=_KEY + _HIT_POINTS + naps)


def test_a_legacy_page_with_an_image_a_rarity_and_another_edition(run, monkeypatch):
    post = {"type": "blog_post", "name": "Imps", "url": "https://x", "date": "2026-01-01"}
    monkeypatch.setattr(universal, "_IMAGE_CLEARANCE", {"Classes/Imp.png": [post]})
    banner = (
        '<div class="siderbarlook">There is a Remastered version <a href="Classes.aspx?ID=5">here'
        "</a>.</div>"
    )
    after = (
        '<h3 class="title">Legacy Content</h3><a href="Images\\Classes\\Imp.png">'
        '<img class="thumbnail" src="Images\\Classes\\Imp.png"></a>'
        '<span class="traitrare"><a href="/Traits.aspx?ID=6">Rare</a></span><br />'
    )
    record = run(banner=banner, after_title=after, whole=True)
    assert record["edition"] == "legacy"
    assert record["alternate_link"]["aonid"] == 5
    assert [image["image"] for image in record["class"]["images"]] == ["Imp.png"]
    assert [trait["name"] for trait in record["class"]["traits"]] == ["Rare"]


def test_access_and_a_pfs_note(run):
    before = (
        "<b>Access</b>: Imps from here.<br />"
        '<u><a href="PFS.aspx"><b><i>PFS Note</b></u></a> Ask first.</i><br />'
    )
    record = run(before_summary=before, whole=True)
    assert record["class"]["access"] == "Imps from here."
    assert record["pfs"]["note"] == "Ask first."
    assert record["class"]["summary"] == "Imps Fire."


def test_a_key_attribute_the_text_adds_to(run):
    key = "<b>Key Attribute: DEXTERITY OR OTHER</b><br />Dexterity or your racket's.<br />"
    key = run(statistics=key + _HIT_POINTS)["key_attribute"]
    assert (key["attributes"], key["or_other"]) == (["Dexterity"], True)


def test_proficiencies(run):
    ranks = {"Class DC": "Trained in imp class DC<br />", "Spells": "Trained in spell DC<br />"}
    read = run(proficiencies=ranks)["proficiencies"]
    assert read["text"] == "You have ranks." and read["additional_skills"] == 3
    lines = {
        key: [(line["rank"], line["name"]) for line in value]
        for key, value in read.items()
        if isinstance(value, list)
    }
    assert lines == {
        "perception": [("expert", "Perception")],
        "saving_throws": [("trained", "Will")],
        "skills": [
            ("trained", "Stealth"),
            (
                "trained",
                "a number of additional skills equal to 3 plus your Intelligence modifier",
            ),
        ],
        "attacks": [("trained", "claws")],
        "defenses": [("untrained", "all armor"), ("trained", "unarmored defense")],
        "class_dc": [("trained", "imp class DC")],
        "spells": [("trained", "spell DC")],
    }
    assert read["skills"][0]["links"][0]["aonid"] == 3


def test_the_advancement_table(run):
    table = _table("Imp feat, kinds (claw, tail), hide")
    advancement = run(table=table)["advancement"]
    assert advancement["text"] == "You gain these."
    assert [row["level"] for row in advancement["levels"]] == list(range(1, 21))
    assert advancement["levels"][0]["features"] == ["Imp feat", "kinds (claw, tail)", "hide"]
    assert advancement["levels"][19]["features"] == ["Skill feat"]


@pytest.mark.parametrize(
    "cell, footnote",
    [
        ("2", ""),
        ("2+1", "Both."),
        ("1*", "* A."),
        ("1†", "† A."),
        ("1* †", "* A. † B."),
        ("0+1*", "* A."),
        ("—*", "* A."),
    ],
)
def test_spell_slots(run, cell, footnote):
    slots = run(table=_table() + _slots(cell, footnote))["spell_slots"]
    dashes = {str(rank): "—" for rank in range(2, 11)}
    assert slots["rows"][0] == {"level": 1, "cantrips": "5", "slots": {"1": cell, **dashes}}
    assert len(slots["rows"]) == 20 and slots.get("footnote", "") == footnote


def test_a_class_with_no_10th_rank_and_a_footnote_run_together(run):
    slots = run(table=_table() + _slots("1†", "* A.† B.", ranks=9, cantrips="3*"))["spell_slots"]
    assert list(slots["rows"][0]["slots"]) == [str(rank) for rank in range(1, 10)]
    assert slots["footnote"] == "* A. † B."


@pytest.mark.parametrize("cell", ["2 3", "x", "2-1", "1**", "+1"])
def test_the_schema_rejects_any_other_slot(run, cell):
    with pytest.raises(ValidationError):
        run(table=_table() + _slots(cell, "*" if "*" in cell else ""))


def test_a_feature_with_no_level_is_gained_at_level_1(run):
    features = _heading("Initial Proficiencies") + "Yes." + _FEATURES
    read = run(features=features + _heading("Hide", "Level 3") + "Tough.")["features"]
    levels = [(feature["name"], feature["level"]) for feature in read]
    assert levels == [("Initial Proficiencies", 1), ("Imp Feats", 1), ("Hide", 3)]
    assert not any("level_printed" in feature for feature in read)


@pytest.mark.parametrize(
    "name, listed",
    [
        ("Muses", "muse"),
        ("Sneak Attack", "sneak attack 1d6"),
        ("Imp's", "imp’s"),
        ("Imp’s", "imp's"),
    ],
)
def test_the_table_may_name_a_feature_in_the_ordinary_other_ways(run, name, listed):
    (feature,) = run(features=_heading(name) + "Yes.", table=_table(listed))["features"]
    assert feature["level"] == 1


@pytest.mark.parametrize("listed", ["skill feat", "amuse"])
def test_a_feature_with_no_level_that_the_table_lacks_fails(run, listed):
    with pytest.raises(AssertionError, match="muse is not at level 1"):
        run(features=_heading("Muses") + "Yes.", table=_table(listed))


def test_only_the_witch_calls_hex_spells_hexes(run):
    kwargs = {"features": _heading("Hex Spells") + "Yes.", "table": _table("hexes")}
    witch = run(name="Witch", roleplaying="Roleplaying the Witch", **kwargs)
    assert witch["features"][0]["name"] == "Hex Spells"
    with pytest.raises(AssertionError, match="hex spell is not at level 1"):
        run(**kwargs)


@pytest.mark.parametrize("box", [_action, _box])
def test_an_action_in_a_feature(run, box):
    after = _heading("Feats", "Level 4") + "More." if box is _action else "Then rest."
    features = run(features=_heading("Hide", "Level 3") + "You sting:" + box() + after)["features"]
    (action,) = features[0]["abilities"]
    assert (action["name"], action["action_type"]["name"]) == ("Sting", "Reaction")
    assert (action["trigger"], action["text"]) == ("You are hit.", "You sting.")
    if box is _action:
        assert [feature["name"] for feature in features] == ["Hide", "Feats"]
        assert features[0]["text"] == "You sting:"
    else:
        assert features[0]["text"] == "You sting:  \n  \nThen rest."


@pytest.mark.parametrize("word", ["to", "or"])
def test_an_action_with_two_icons(run, word):
    (action,) = _feature(run, _box(f"{_ONE}  {word}  {_THREE}"))["abilities"]
    assert action["action_type"]["name"] == f"One {word} Three Actions"


@pytest.mark.parametrize(
    "icons", [_ONE + _THREE, f"{_ONE} {_THREE}", f"{_ONE} to {_ONE} to {_THREE}", f"{_ONE} to"]
)
def test_any_other_mix_of_action_icons_fails(run, icons):
    with pytest.raises(AssertionError, match="Sting: heading"):
        _feature(run, _box(icons))


def test_only_an_exploration_activity_has_no_action_icon(run):
    traits = '<span class="trait"><a href="/Traits.aspx?ID=66">Exploration</a></span>'
    (action,) = _feature(run, _box("", traits=traits))["abilities"]
    assert action["name"] == "Sting" and "action_type" not in action
    linked = _box("", '<hr />Go on an <span><a href="Traits.aspx?ID=66">Exploration</a></span>.')
    unknown = _box("<span class='action' title='Nap'>[nap]</span>", traits=traits)
    for box in (linked, unknown):
        with pytest.raises(AssertionError, match="Sting: heading"):
            _feature(run, box)


def test_the_named_parts_of_an_action(run):
    body = (
        "<hr />Pick one:<ul> <li><b>Claw </b> : It cuts.</li><li><b>Tail</b> It "
        "whips.</li></ul>Then go.<hr /><b>Level (+4)</b> More."
    )
    (action,) = _feature(run, _box(body=body))["abilities"]
    parts = [("Claw", "It cuts.", []), ("Tail", "It whips.", []), ("Level (+4)", "More.", [])]
    assert _shape(action) == ("Sting", "Pick one:  \n  \nThen go.", parts)


def test_the_named_parts_and_subheadings_of_a_feature(run):
    html = (
        f"<br /><br /> <b>Good:</b> {_FIRE}.<br /><br />And calm.<br /><b>Bad</b>: Not."
        + _heading("Cantrips", tag="h3")
        + f"See {_FIRE}."
    )
    feature = _feature(run, html)
    parts = [("Good", "Fire.  \n  \nAnd calm.", []), ("Bad", "Not.", [])]
    assert _shape(feature) == ("Alchemy", "Mix.", [*parts, ("Cantrips", "See Fire.", [])])
    for section in (feature["sections"][0], feature["sections"][2]):
        assert [link["name"] for link in section["links"]] == ["Fire"]
    assert "links" not in feature


def test_a_list_with_no_names_and_a_bold_term_stay_in_the_text(run):
    html = " Roll an <b>impulse attack roll</b>.<ul><li>A <b>critical blast</b> hits.</li></ul>"
    feature = _feature(run, html)
    assert "sections" not in feature
    assert feature["text"] == "Mix. Roll an impulse attack roll.\n* A critical blast hits."


@pytest.mark.parametrize("before", ["<br />", "<br /> ", "<ul><li>Stir.</li></ul>"])
@pytest.mark.parametrize("name", ["Bomber", "Imp"])
def test_a_bold_after_a_break_or_a_list_is_a_name(run, before, name):
    feature = _feature(run, f"{before}<b>{name}</b> You throw.")
    assert _shape(feature)[2] == [(name, "You throw.", [])]


def test_a_bold_term_under_a_subheading_is_a_name(run):
    feature = _feature(run, _heading("Field", tag="h3") + "<b>Bomber</b> You throw.")
    assert _shape(feature)[2] == [("Field", None, [("Bomber", "You throw.", [])])]


@pytest.mark.parametrize(
    "html", ["Roll a <b>die</b>.", "<table><tr><td>x</td></tr></table><b>Bomber</b> Hi."]
)
def test_any_other_bold_in_a_sentence_fails(run, html):
    with pytest.raises(AssertionError, match="'b'"):
        _feature(run, html)


_ITEM = (
    _heading("Vial", tag="h3")
    + '<span class="trait"><a href="/Traits.aspx?ID=3">Bomb</a></span><br /><b>Usage</b> held; '
    + f"<b>Bulk</b> L<br /><b>Activate</b> {_ONE} Strike<hr />It breaks."
    + _heading("lesser", "<b>Item 1</b>", "h3")
    + "1d6."
    + _heading("greater", "<b>Item 12</b>", "h3")
    + "3d6."
)


def test_an_item_in_a_feature_and_its_versions(run):
    (item,) = _feature(run, _ITEM)["sections"]
    versions = [("lesser", "1d6.", []), ("greater", "3d6.", [])]
    assert _shape(item) == ("Vial", "It breaks.", versions)
    assert [version["level"] for version in item["sections"]] == [1, 12]
    assert (item["usage"], item["bulk"], item["activate"]) == ("held", "L", "Strike")
    assert item["action_type"]["name"] == "One Action"
    assert [trait["name"] for trait in item["traits"]] == ["Bomb"]


def test_a_sidebar_that_repeats_the_text_is_dropped(run):
    sidebar = '<div class="sidebar"> <div><h2>Vials</h2>They break.</div></div>'
    feature = _feature(run, sidebar + _heading("Vials", tag="h3") + "They <i>break</i>.")
    assert _shape(feature) == ("Alchemy", "Mix.", [("Vials", "They *break*.", [])])
    with pytest.raises(AssertionError, match="Printed only in a sidebar: VialsTheybreak."):
        _feature(run, sidebar)


def test_the_books_an_action_names_are_licensed(run):
    _feature(run, _box().replace("Core Rulebook", "Secrets"))
    assert sorted(run.licensed) == ["Core Rulebook", "Secrets"]


@pytest.mark.parametrize(
    "parts, message",
    [
        ({"roleplaying": "Playing"}, "Expected Roleplaying the Imp: Playing"),
        ({"lead": "Hello."}, "Text above the roleplaying"),
        ({"statistics": _KEY + _HIT_POINTS + "Hello."}, "Unknown text under Hit Points"),
        ({"statistics": "Hello.<br />" + _KEY + _HIT_POINTS}, "Unknown text in the opening"),
        ({"statistics": _KEY.replace("A boost.", "") + _HIT_POINTS}, "Unknown text under Key"),
        ({"proficiencies": {"Attacks": "Good with claws<br />"}}, "Unknown proficiency: Good"),
        ({"table": _table(columns=["Level", "Features"])}, "Unknown columns"),
        ({"table": _table(levels=range(1, 20))}, "Not levels 1 to 20"),
        ({"table": _table() + _slots("1*")}, "are not in: $"),
        ({"table": _table() + _slots("1", "* A.")}, "are not in: "),
        ({"table": _table("a</td><td>b")}, "A row with a cell missing"),
        ({"table": _table() + _slots("")}, "A row with a cell missing"),
        ({"table": _table(" ")}, "A row with a cell missing"),
        ({"features": _heading("Hide", "Tier 3") + "Yes."}, "Not a level"),
        ({"features": _heading("Hide", "Item 3") + "Yes."}, "An item outside a feature: Hide"),
        ({"features": _heading("Hide", "Level 3") + "Yes." + _FEATURES}, "not in order: .3, 1."),
        ({"proficiencies": {"Attacks": "Trained in claws Expert in tails"}}, "Unknown profici"),
        ({"table": _table() + _slots("1*", "*</tfoot><tfoot>A.")}, "Two footnotes"),
        (
            {
                "features": _heading("A", "Level 3")
                + "Yes."
                + _heading("B", "Level 4", "h3")
                + "No."
            },
            "A level on a heading inside a feature: B",
        ),
        ({"features": _heading("A", "Level 3") + "<b>Good</b>:<br />"}, "An entry with no text"),
    ],
)
def test_a_page_that_reads_no_known_way_fails(run, parts, message):
    with pytest.raises(AssertionError, match=message):
        run(**parts)


def test_a_proficiency_heading_printed_twice_fails(run):
    twice = _heading("Attacks") + "Trained in tails<br />"
    with pytest.raises(AssertionError, match="A heading twice or inside: Attacks"):
        run(proficiencies={"Defenses": "Trained in all armor<br />" + twice})


def test_a_heading_inside_a_proficiency_fails(run):
    inner = _heading("Claws", tag="h3") + "Sharp."
    with pytest.raises(AssertionError, match="A heading twice or inside: Attacks"):
        run(proficiencies={"Attacks": "Trained in claws<br />" + inner})


def test_a_proficiency_heading_with_nothing_under_it_fails(run):
    with pytest.raises(AssertionError, match="Nothing under Class DC"):
        run(proficiencies={"Class DC": "<br />"})


def test_a_third_table_fails(run):
    with pytest.raises(ValueError, match="too many values"):
        run(table=_table() + _slots() + _slots())


def test_a_page_with_no_count_of_additional_skills_fails(run):
    with pytest.raises(ValueError, match="not enough values"):
        run(proficiencies={"Skills": "Trained in Stealth<br />"})
