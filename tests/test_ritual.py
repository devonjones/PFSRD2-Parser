"""Tests for pfsrd2/ritual.py. _parse takes the text parse_universal returns for a page."""

import pytest
from bs4 import BeautifulSoup

from pfsrd2.ritual import (
    _check,
    _primary_skills,
    _secondary_casters,
    _valid_tags,
    find_ritual,
    restructure_ritual_pass,
    ritual_struct_pass,
)
from pfsrd2.schema import get_schema
from universal.markdown import markdown_pass
from universal.universal import edition_pass

_SOURCE = '<b>Source</b> <a aonid="1" game-obj="Sources"><i>Core Rulebook pg. 409</i></a><br/>'
_DEGREES = (
    "<b>Critical Success</b> Great.<br/><b>Success</b> Good.<br/>"
    "<b>Failure</b> Bad.<br/><b>Critical Failure</b> Awful."
)


def _link(aonid, game_obj, name):
    return f'<a aonid="{aonid}" game-obj="{game_obj}">{name}</a>'


_ARCANA = _link(2, "Skills", "Arcana")
_OCCULTISM = _link(11, "Skills", "Occultism")
_STATS = f"<b>Cast</b> 1 day<br/><b>Primary Check</b> {_ARCANA} (expert)"


def _parse(body=f"You act.<br/><br/>{_DEGREES}", *, stats=_STATS, before="", after="", icon=False):
    """icon: the heading holds the PFS icon, so the name and the rank fall out of it."""
    text = f"{before}{_SOURCE}{stats}<hr/>{body}{after}"
    details = {"type": "section", "sections": []}
    if icon:
        details["name"] = '<a href="PFS.aspx"></a>'
        details["text"] = "Animate Object" + text
        details["sections"] = [{"name": "Ritual 2", "type": "section", "sections": []}]
    else:
        details.update({"name": "Animate Object", "subname": "Ritual 2", "text": text})
    struct = restructure_ritual_pass([details])
    ritual_struct_pass(struct)
    return struct, find_ritual(struct)


def _skills(value):
    return [
        (skill["name"], skill.get("proficiency"), skill["dc"])
        for skill in _primary_skills(_check(value))
    ]


@pytest.mark.parametrize("icon", [True, False])
def test_name_and_rank(icon):
    struct, ritual = _parse(icon=icon)
    assert (struct["name"], ritual["name"], ritual["rank"]) == (
        "Animate Object",
        "Animate Object",
        2,
    )


def test_minor_words_in_the_name_are_lowercase():
    details = {"name": "Band Of Heroes", "subname": "Ritual 3", "type": "section", "sections": []}
    details["text"] = f"{_SOURCE}{_STATS}<hr/>You act."
    struct = restructure_ritual_pass([details])
    ritual_struct_pass(struct)
    assert struct["name"] == "Band of Heroes"


@pytest.mark.parametrize("badge", ["Spell 2", "Ritual", ""])
def test_unknown_rank_fails(badge):
    details = {"name": "X", "subname": badge, "type": "section", "sections": []}
    details["text"] = f"{_SOURCE}{_STATS}<hr/>You act."
    with pytest.raises(AssertionError, match="unknown rank"):
        ritual_struct_pass(restructure_ritual_pass([details]))


def test_missing_rank_fails():
    details = {"name": "X", "type": "section", "sections": [], "text": _SOURCE}
    with pytest.raises(AssertionError, match="no single rank"):
        ritual_struct_pass(restructure_ritual_pass([details]))


def test_header():
    spoiler = "This Ritual may contain spoilers from the Season of Ghosts Adventure Path"
    struct, ritual = _parse(
        before=f'<h2 class="title">{spoiler}</h2><h3 class="title">Legacy Content</h3>'
        f'<span class="traitrare">{_link(137, "Traits", "Rare")}</span>'
    )
    assert ritual["spoilers"] == "Season of Ghosts Adventure Path"
    assert edition_pass(struct["sections"][1:]) == "legacy"
    assert [trait["name"] for trait in ritual["traits"]] == ["Rare"]
    assert [source["name"] for source in struct["sources"]] == ["Core Rulebook"]
    assert ritual["text"] == "You act."


def test_unknown_heading_fails():
    with pytest.raises(AssertionError, match="Unknown heading"):
        _parse(before='<h2 class="title">Something new</h2>')


def test_stat_block():
    _, ritual = _parse(
        stats=f"<b>Access</b> all players<br/><b>Cast</b> 1 day; <b>Cost</b> rare oils; "
        f"<b>Secondary Casters</b> 2<br/><b>Primary Check</b> {_ARCANA} (expert); "
        f"<b>Secondary Checks</b> {_link(4, 'Skills', 'Crafting')} or Religion<br/>"
        f"<b>Area</b> 10-foot burst; <b>Range</b> 20 feet; <b>Target(s)</b> 1 "
        f"{_link(9, 'Traits', 'animal')}<br/><b>Duration</b> 1 year<br/>"
        "<b>Requirements</b> You must be a dragon"
    )
    assert ritual["cast"]["time"] == "1 day"
    assert ritual["secondary_casters"]["count"] == 2
    assert ritual["secondary_checks"]["text"] == "Crafting or Religion"
    assert [link["name"] for link in ritual["secondary_checks"]["links"]] == ["Crafting"]
    assert "skills" not in ritual["secondary_checks"]
    assert (ritual["area"]["size"], ritual["area"]["shape"]) == (10, "burst")
    assert (ritual["range"]["range"], ritual["range"]["unit"]) == (20, "feet")
    assert ritual["targets"] == "1 animal"
    assert [link["name"] for link in ritual["links"]] == ["animal"]
    for key, value in {
        "access": "all players",
        "cost": "rare oils",
        "duration": "1 year",
        "requirement": "You must be a dragon",
    }.items():
        assert ritual[key] == value


def test_unknown_stat_label_fails():
    with pytest.raises(AssertionError, match="unparsed stat block"):
        _parse(stats=_STATS + "<br/><b>Trigger</b> you fall")


@pytest.mark.parametrize(
    "text, count, note",
    [
        ("2", 2, None),
        ("2, must share your religion", 2, "must share your religion"),
        ("up to 5", None, None),
        ("2, up to a maximum of 6", None, None),
        ("1 (or more)", None, None),
    ],
)
def test_secondary_casters(text, count, note):
    casters = _secondary_casters(text)
    assert (casters["text"], casters.get("count"), casters.get("note")) == (text, count, note)


@pytest.mark.parametrize(
    "value, expected",
    [
        (_ARCANA, [("Arcana", None, None)]),
        (f"{_ARCANA} (Expert)", [("Arcana", "expert", None)]),
        (
            f"{_ARCANA} or {_OCCULTISM} (expert)",
            [("Arcana", "expert", None), ("Occultism", "expert", None)],
        ),
        (
            f"{_ARCANA} (master) or {_OCCULTISM} (expert)",
            [("Arcana", "master", None), ("Occultism", "expert", None)],
        ),
        (
            f"{_ARCANA} (expert) or {_OCCULTISM}",
            [("Arcana", "expert", None), ("Occultism", None, None)],
        ),
        (
            f"{_ARCANA} or {_OCCULTISM}, matching the ley line's tradition (legendary)",
            [("Arcana", "legendary", None), ("Occultism", "legendary", None)],
        ),
        (
            f"{_ARCANA} (expert; you must be a {_link(1, 'MonsterFamilies', 'demon')})",
            [("Arcana", "expert", None)],
        ),
        (
            f"DC 29 {_ARCANA} or {_OCCULTISM}",
            [("Arcana", None, 29), ("Occultism", None, 29)],
        ),
        (
            f"DC 24 {_ARCANA} (master) or DC 29 Arcana (expert)",
            [("Arcana", "master", 24), ("Arcana", "expert", 29)],
        ),
        (f"{_link(9, 'Rules', 'Perception')} (master)", [("Perception", "master", None)]),
        ("skill corresponding to the target's casting tradition (trained)", []),
    ],
)
def test_primary_skills(value, expected):
    assert _skills(value) == expected


def test_primary_check_without_a_linked_skill_fails():
    with pytest.raises(AssertionError, match="No skill"):
        _skills("Occultism (trained)")


def test_doubled_separator_fails():
    with pytest.raises(AssertionError, match="doubled separator"):
        _check(f"{_ARCANA} (mythic);")


def test_degrees():
    _, ritual = _parse()
    assert ritual["text"] == "You act."
    assert [ritual[k] for k in ("critical_success", "success", "failure", "critical_failure")] == [
        "Great.",
        "Good.",
        "Bad.",
        "Awful.",
    ]


def test_heightened():
    _, ritual = _parse(
        after=f"<hr/><b>Heightened (6th)</b> See {_link(1, 'Spells', 'fly')}.<br/>"
        "<b>Heightened (+1)</b> More."
    )
    sixth, plus_one = ritual["heightened"]
    assert (sixth["level"], sixth["text"], sixth["links"][0]["name"]) == (6, "See fly.", "fly")
    assert (plus_one["increment"], plus_one["text"]) == (1, "More.")
    assert ritual["critical_failure"] == "Awful."


def test_heightened_with_its_own_degrees():
    """Transmigrate's heightened version prints a second set of degrees."""
    degrees = _DEGREES.replace("Good", "Better")
    _, ritual = _parse(after=f"<hr/><b>Heightened (5th)</b> Everyone.<br/><br/>{degrees}")
    (fifth,) = ritual["heightened"]
    assert (fifth["text"], fifth["success"], ritual["success"]) == ("Everyone.", "Better.", "Good.")


def test_unknown_text_after_a_rule_fails():
    with pytest.raises(AssertionError, match="unparsed text after a rule"):
        _parse(after="<hr/>More text.")


def test_table():
    _, ritual = _parse(
        "You act.<h2>Creature Creation Rituals</h2><table><tr><td><b>Level</b></td>"
        f"<td><b>Cost</b></td></tr><tr><td>1</td><td>60 gp</td></tr></table><br/><br/>{_DEGREES}"
    )
    (section,) = ritual["sections"]
    assert section["name"] == "Creature Creation Rituals"
    assert "<th>Level</th>" in section["text"] and "<td>60 gp</td>" in section["text"]
    assert ritual["text"] == "You act."


def test_table_after_the_last_degree():
    _, ritual = _parse(
        f"You act.<br/><br/>{_DEGREES}<br/><br/><h2>Suits</h2>"
        "<table><tr><td><b>Suit</b></td></tr></table>"
    )
    assert (ritual["sections"][0]["name"], ritual["critical_failure"]) == ("Suits", "Awful.")


def test_choices_in_lists():
    _, ritual = _parse(
        f"Choose.<ul><li><b>Key</b> Make a {_link(1, 'Equipment', 'key')}.</li></ul>"
        f"<ul><li><b>Scope</b> Unbounded.</li></ul> Then act.<br/><br/>{_DEGREES}"
    )
    assert [(s["name"], s["text"]) for s in ritual["sections"]] == [
        ("Key", "Make a key."),
        ("Scope", "Unbounded."),
    ]
    assert ritual["sections"][0]["links"][0]["name"] == "key"
    assert ritual["text"] == "Choose. Then act."


def test_a_list_without_labels_stays_in_the_text():
    _, ritual = _parse(f"Choose.<ul><li>Your dignity.</li></ul>{_DEGREES}")
    assert ritual["text"] == "Choose.<ul><li>Your dignity.</li></ul>"
    assert "sections" not in ritual


def test_choices_in_paragraphs():
    """Awaken Portal lists a creature per level after its last degree."""
    _, ritual = _parse(
        f"You act.<br/><br/>{_DEGREES}<br/><br/><b>First Level</b> mist<br/>"
        "<b>Second Level</b> scalathrax"
    )
    assert [(s["name"], s["text"]) for s in ritual["sections"]] == [
        ("First Level", "mist"),
        ("Second Level", "scalathrax"),
    ]
    assert (ritual["critical_failure"], ritual["text"]) == ("Awful.", "You act.")


def test_unknown_label_in_the_text_fails():
    with pytest.raises(AssertionError, match="unparsed: <b>Special</b>"):
        _parse(f"You act.<br/><br/><b>Special</b> Beware.<br/><br/>{_DEGREES}")


_STAGES = "<b>Stage 1</b> sick (1 day); <b>Stage 2</b> death"


def test_affliction():
    _, ritual = _parse(
        f"You act.<br/><br/><b>Siege Sickness</b> ({_link(578, 'Traits', 'disease')}) It spreads; "
        f"<b>Level</b> 8; <b>Saving Throw</b> DC 24 Fortitude; <b>Onset</b> 1 day; {_STAGES}"
        f"<br/><br/>It is grim.<br/><br/>{_DEGREES}"
    )
    affliction = ritual["affliction"]
    assert (affliction["name"], affliction["level"]) == ("Siege Sickness", 8)
    assert [trait["name"] for trait in affliction["traits"]] == ["Disease"]
    assert affliction["saving_throw"]["dc"] == 24
    assert (affliction["onset"], affliction["text"]) == ("1 day", "It spreads")
    assert [(s["effect"], s.get("duration")) for s in affliction["stages"]] == [
        ("sick", "1 day"),
        ("death", None),
    ]
    assert BeautifulSoup(ritual["text"], "html.parser").get_text() == "You act.It is grim."


def test_affliction_without_a_name_takes_the_rituals():
    _, ritual = _parse(
        "Drink.<br/><br/><b>Saving Throw</b> DC 43 Fortitude; <b>Maximum Duration</b> 5 days; "
        f"{_STAGES}<br/><br/>{_DEGREES}"
    )
    affliction = ritual["affliction"]
    assert (affliction["name"], affliction["maximum_duration"]) == ("Animate Object", "5 days")


def test_affliction_level_that_is_not_a_number():
    _, ritual = _parse(
        f"X.<br/><br/><b>Rot</b> ({_link(38, 'Traits', 'curse')}) <b>Level</b> equal to yours; "
        f"{_STAGES}<br/><br/>{_DEGREES}"
    )
    assert ritual["affliction"]["level_text"] == "equal to yours"
    assert "level" not in ritual["affliction"]


def test_affliction_stage_without_a_bold_label_fails():
    with pytest.raises(AssertionError, match="later stage is not bold"):
        _parse(
            f"X.<br/><br/><b>Rot</b> ({_link(38, 'Traits', 'curse')}) {_STAGES}; Stage 3 worse"
            f"<br/><br/>{_DEGREES}"
        )


@pytest.mark.parametrize("tag", ["b", "hr"])
def test_a_leftover_label_or_rule_fails_markdown(tag):
    with pytest.raises(AssertionError):
        markdown_pass({"text": f"x <{tag}>y</{tag}>"}, "X", "", fxn_valid_tags=_valid_tags)


def test_a_license_may_hold_bold_text():
    struct = {"license": {"text": "x <b>y</b>"}}
    markdown_pass(struct, "X", "", fxn_valid_tags=_valid_tags)
    assert struct["license"]["text"] == "x **y**"


def test_schema():
    schema = get_schema("ritual.schema.json")
    assert schema["properties"]["game-obj"]["enum"] == ["Rituals"]
    assert "ritual" in schema["required"]
