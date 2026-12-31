"""Tests for pfsrd2/ritual.py."""

import re
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from jsonschema.exceptions import ValidationError

from pfsrd2 import ritual as ritual_module
from pfsrd2.ritual import (
    _check,
    _primary_skills,
    _secondary_casters,
    find_ritual,
    restructure_ritual_pass,
    ritual_struct_pass,
)
from universal.universal import edition_pass
from universal.utils import dos_filter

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


def _parse(
    body=f"You act.<br/><br/>{_DEGREES}",
    *,
    source=_SOURCE,
    stats=_STATS,
    before="",
    after="",
    icon=False,
):
    """icon: the heading holds the PFS icon, so the name and the rank fall out of it."""
    text = f"{before}{source}{stats}<hr/>{body}{after}"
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


def test_a_page_with_no_title_text_fails():
    details = {"name": "", "sections": [], "text": f"{_SOURCE}{_STATS}<hr/>You act."}
    with pytest.raises(AssertionError, match="not its title"):
        ritual_struct_pass(restructure_ritual_pass([details]))


def test_minor_words_in_the_name_are_lowercase():
    details = {"name": "Band Of Heroes", "subname": "Ritual 3", "type": "section", "sections": []}
    details["text"] = f"{_SOURCE}{_STATS}<hr/>You act."
    struct = restructure_ritual_pass([details])
    ritual_struct_pass(struct)
    assert struct["name"] == "Band of Heroes"


@pytest.mark.parametrize("badge", ["Spell 2", "Ritual", "", "Ritual 2 (rare)"])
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
        ("2 to 12", None, None),
        ("3 or more", None, None),
        ("at least 1 (limited only by space)", None, None),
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


@pytest.mark.parametrize(
    "value, message",
    [
        (f"{_ARCANA} or Occultism (expert)", "A skill with no link"),
        (f"{_ARCANA} (expert) or Occultism (master)", "A skill with no link"),
        (f"{_ARCANA} (experts)", "Unknown proficiency"),
        (f"{_ARCANA} (expret) or {_OCCULTISM} (expert)", "Unknown proficiency"),
    ],
)
def test_a_skill_that_would_be_lost_or_misread_fails(value, message):
    with pytest.raises(AssertionError, match=message):
        _skills(value)


def test_primary_skill_link_and_whitespace():
    check = _check(f"{_ARCANA}\n  (expert)")
    assert check["text"] == "Arcana (expert)"
    assert _primary_skills(check)[0]["link"]["aonid"] == 2


@pytest.mark.parametrize("text", ["two", "2 or more of your religion", "2; must share", "up to"])
def test_unknown_secondary_casters_fail(text):
    with pytest.raises(AssertionError, match="Unknown secondary casters"):
        _secondary_casters(text)


@pytest.mark.parametrize(
    "stats, message",
    [
        (
            f"<b>Cast</b> 1 day; <b>Cost</b> oils;; <b>Primary Check</b> {_ARCANA}",
            "separator in cost",
        ),
        (f"<b>Cast</b> 1 day<br/><b>Primary Check</b> {_ARCANA};;", "separator in primary_check"),
        (f"{_STATS}; <b>Secondary Checks</b> {_OCCULTISM},", "separator in secondary_checks"),
        (f"{_STATS}<br/><b>Range</b> 10 ft.", "Unknown range"),
        (f"{_STATS}<br/>stray line", "unparsed stat block"),
    ],
)
def test_malformed_stat_fails(stats, message):
    with pytest.raises(AssertionError, match=message):
        _parse(stats=stats)


def test_range_without_a_number():
    _, ritual = _parse(stats=f"{_STATS}<br/><b>Range</b> planetary")
    assert ritual["range"]["text"] == "planetary"


_TABLE = "<table><tr><td>1</td></tr></table>"
_CURSE = _link(38, "Traits", "curse")
_STAGE = "<b>Stage 1</b> sick"


@pytest.mark.parametrize(
    "body, message",
    [
        (f"X.<br/>{_TABLE}", "A table with no heading"),
        ("X.<h2>T</h2><table><tr><td><i><b>1</b></i></td></tr></table>", "Bold text in a table"),
        ("X.<h2>T</h2>Y.", "unparsed: <h2>"),
        ("X.<h3>T</h3>Y.", "unparsed: <h3>"),
        ("X.<br/><b>Add</b><br/>a hill", "An item with no text: Add"),
        ("X.<br/><b>Add</b> <br/>a hill", "An item with no text: Add"),
        ("X.<br/><b>Additional Cost</b> a hill", "unparsed: <b>Additional Cost"),
        ("X.<br/><b>Success</b> One.<br/><b>Success</b> Two.", "'Success' is printed twice"),
        ("X.<br/><b>Success</b> One.<br/><b>Failure</b>", "'Failure' has no text"),
        (
            "X.<hr/><b>Heightened (6th)</b> <b>Success</b> A.<br/><b>Success</b> B.",
            "^Animate Object: 'Success' is printed twice",
        ),
        ("X.<ul><li>Beside <b>Key</b> Make a key.</li></ul>", "Text beside the item Key"),
        (f"X.<br/><b>Rot</b> ({_CURSE}) <b>Special</b> no; {_STAGE}", "unknown affliction label"),
        (f"X.<br/>Lost <b>Rot</b> ({_CURSE}) {_STAGE}", "has no traits"),
        (f"X.<br/><b>Rot</b> spreads; {_STAGE}", "has no traits"),
        (f"X.<br/><b>Rot</b> ({_link(1, 'Rules', 'curse')}) {_STAGE}", "Not a Traits link"),
        (f"X.<br/><b>Rot</b> ({_CURSE}, disease) {_STAGE}", "Text between the links"),
        (f"You curse. <b>Onset</b> 1 day; {_STAGE}", "text before the affliction"),
    ],
)
def test_unexpected_markup_in_the_body_fails(body, message):
    with pytest.raises(AssertionError, match=message):
        _parse(body)


def test_missing_source_or_rule_fails():
    with pytest.raises(AssertionError, match="has no source"):
        _parse(source="")
    details = {"name": "X", "subname": "Ritual 2", "sections": [], "text": f"{_SOURCE}{_STATS}"}
    with pytest.raises(AssertionError, match="has no rule after"):
        ritual_struct_pass(restructure_ritual_pass([details]))
    with pytest.raises(AssertionError, match="Expected one section, got 2"):
        restructure_ritual_pass([details, details])


@pytest.mark.parametrize(
    "section, message",
    [
        ({"name": "Lost", "text": "Rules."}, "unparsed section"),
        ({"name": "Ritual 2", "sections": [{"name": "Lost"}]}, "unparsed section"),
        ({"name": "Ritual 3"}, "no single rank"),
    ],
)
def test_a_section_beside_the_rank_fails(section, message):
    section = {"type": "section", "sections": [], **section}
    details = {"name": "X", "subname": "Ritual 2", "sections": [section], "text": _SOURCE}
    with pytest.raises(AssertionError, match=message):
        ritual_struct_pass(restructure_ritual_pass([details]))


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


@pytest.mark.parametrize("text", ["More text.", "Lost. <b>Heightened (6th)</b> More."])
def test_unknown_text_after_a_rule_fails(text):
    with pytest.raises(AssertionError, match="text after a rule"):
        _parse(after=f"<hr/>{text}")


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


def test_whitespace_around_labels():
    _, ritual = _parse(
        f"Pick.<h2> Costs\n</h2>{_TABLE}<ul>\n<li>\n<b> Key\n</b> A key.</li>\n</ul><br/><br/>\n"
        f"<b>Rot</b> ({_CURSE}) {_STAGES}<br/><br/><b>\nSuccess </b> Good."
    )
    assert [section["name"] for section in ritual["sections"]] == ["Costs", "Key"]
    assert (ritual["text"], ritual["success"]) == ("Pick.", "Good.")


def test_a_list_keeps_the_items_without_labels():
    _, ritual = _parse(f"Pick.<ul><li><b>Key</b> A key.</li><li>Nothing.</li></ul>{_DEGREES}")
    assert ritual["text"] == "Pick.<ul><li>Nothing.</li></ul>"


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


def test_choices_that_change_terrain():
    """Footholds and Foothills names its choices with verbs."""
    _, ritual = _parse(
        f"Pick.<br/><br/><b>Add</b> a hill<br/><b>Remove</b> a rock<br/>"
        f"<b>Roughen</b> a path<br/><b>Smooth</b> a slope{_DEGREES}"
    )
    assert [(s["name"], s["text"]) for s in ritual["sections"]] == [
        ("Add", "a hill"),
        ("Remove", "a rock"),
        ("Roughen", "a path"),
        ("Smooth", "a slope"),
    ]


def test_a_list_with_text_and_no_items_is_kept():
    _, ritual = _parse(f"You act.<ul>Loose text</ul>{_DEGREES}")
    assert ritual["text"] == "You act.<ul>Loose text</ul>"


def test_links():
    fly = _link(1, "Spells", "fly")
    _, ritual = _parse(
        f"See {_link(2, 'Spells', 'web')}."
        f"<br/><br/><b>Rot</b> ({_CURSE}) like {_link(3, 'Spells', 'harm')}; {_STAGE}"
        f"<br/><br/><b>Success</b> Cast {fly}.",
        stats=f"<b>Cast</b> 1 day; <b>Cost</b> a {_link(4, 'Equipment', 'gem')}<br/>"
        f"<b>Primary Check</b> {_ARCANA}",
    )
    assert ritual["text"] == "See web."
    assert [link["name"] for link in ritual["links"]] == ["gem", "web", "fly"]
    assert [link["name"] for link in ritual["affliction"]["links"]] == ["harm"]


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


def test_affliction_with_two_traits():
    disease = _link(578, "Traits", "disease")
    _, ritual = _parse(
        f"X.<br/><br/><b>Rot</b> ({_CURSE}, {disease}) {_STAGES}<br/><br/>{_DEGREES}"
    )
    assert [t["name"] for t in ritual["affliction"]["traits"]] == ["Curse", "Disease"]


def test_affliction_without_a_name_takes_the_rituals():
    _, ritual = _parse(
        "Drink.<br/><br/>\n<b>Saving Throw</b> DC 43 Fortitude; <b>Maximum Duration</b> 5 days; "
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


def _parse_page(
    tmp_path, monkeypatch, *, heightened="More.", alternates=(101,), traits=True, skip_schema=False
):
    """Run every pass on a whole page. traits: whether the database knows the trait."""

    def add_traits(struct):
        """The database replaces each trait's link with the trait's own record."""
        if not traits:
            return
        (trait,) = struct["ritual"]["affliction"]["traits"]
        link, source = trait.pop("link"), struct["sources"][0]
        del trait["subtype"]
        trait.update({"type": "trait", "game-obj": link["game-obj"], "game-id": "1"})
        trait.update({"sources": [source], "edition": "legacy"})
        trait["license"] = {"name": "OGL", "sections": [{"name": "Trait book"}]}

    def confirm_edition(struct):
        struct["edition"] += " (confirmed)" if skip_schema else ""

    monkeypatch.setattr(ritual_module, "set_edition_from_db_pass", confirm_edition)
    monkeypatch.setattr(ritual_module, "trait_db_pass", add_traits)
    monkeypatch.setattr("pfsrd2.license.book_is_orc", lambda _sources: False)
    monkeypatch.setattr(
        "pfsrd2.license.get_ogl_license",
        lambda sources, _: {"name": "OGL", "sections": [{"name": s["name"]} for s in sources]},
    )
    body = (
        f'<h3 class="title">Legacy Content</h3>{_SOURCE}<b>Cast</b> 1 day; <b>Cost</b> <u>oils</u>; '
        f"<b>Secondary Casters</b> 2, must share your religion<br/><b>Primary Check</b> {_ARCANA} "
        f"(expert); <b>Secondary Checks</b> {_OCCULTISM}<br/><b>Area</b> 10-foot burst; "
        "<b>Range</b> touch; <b>Target(s)</b> 1 creature<br/><b>Duration</b> 1 year<hr/>"
        f"You act.<h2>Costs</h2>{_TABLE}<br/><br/><b>Rot</b> ({_CURSE}) <b>Level</b> 8; "
        f"<b>Saving Throw</b> DC 24 Fortitude; {_STAGES}<br/><br/>{_DEGREES}"
        f"<hr/><b>Heightened (6th)</b> {heightened}<br/><b>Heightened (+1)</b> Still more."
    )
    body = re.sub(r'aonid="(\d+)" game-obj="(\w+)"', r'href="\2.aspx?ID=\1"', body)
    links = " and ".join(f'<a href="Rituals.aspx?ID={n}&NoRedirect=1">here</a>' for n in alternates)
    there = "are Remastered versions" if len(alternates) > 1 else "is a Remastered version"
    page = tmp_path / "Rituals.aspx.ID_1.html"
    page.write_text(
        '<html><body><div id="main"><a href="Rituals.aspx">Rituals</a><hr>'
        f'<div class="siderbarlook">There {there} {links}.</div>\n'
        '<h1 class="title"><a href="PFS.aspx"><span style="float:left;">'
        '<img alt="PFS Standard"></span></a>'
        '<a href="Rituals.aspx?ID=1">Animate Object</a>'
        f'<span style="margin-left:auto; margin-right:0">Ritual 2</span></h1>{body}</div></body></html>'
    )
    return ritual_module._ritual_struct(str(page), SimpleNamespace(skip_schema=skip_schema))


def test_the_pipeline_output_validates(tmp_path, monkeypatch):
    struct = _parse_page(tmp_path, monkeypatch)
    ritual = struct["ritual"]
    assert (struct["name"], struct["edition"], struct["schema_version"]) == (
        "Animate Object",
        "legacy",
        1.0,
    )
    assert struct["alternate_link"]["aonid"] == 101
    assert ritual["cost"] == "oils"
    assert struct["license"]["sections"][-1]["name"] == "Trait book"
    assert [skill["name"] for skill in ritual["primary_check"]["skills"]] == ["Arcana"]


def test_the_schema_rejects_an_unknown_trait_unless_skipped(tmp_path, monkeypatch):
    with pytest.raises(ValidationError):
        _parse_page(tmp_path, monkeypatch, traits=False)
    struct = _parse_page(tmp_path, monkeypatch, traits=False, skip_schema=True)
    assert "schema_version" not in struct
    assert struct["edition"] == "legacy (confirmed)"


def test_a_label_left_anywhere_in_a_page_fails(tmp_path, monkeypatch):
    with pytest.raises(AssertionError, match="Special"):
        _parse_page(tmp_path, monkeypatch, heightened="More. <b>Special</b> Beware.")


def test_a_page_with_two_alternates(tmp_path, monkeypatch):
    struct = _parse_page(tmp_path, monkeypatch, alternates=(101, 102))
    assert [link["aonid"] for link in struct["alternate_link"]] == [101, 102]


# Curse of True Form (Rituals 280, Feybound): AoN's current div.dos form of the degrees.
_DOS = (
    "You can Dismiss this ritual."
    '<div class="dos">'
    '<div class="dos-entry"><span class="dos-name">\nCritical Success</span>\nThe target transforms'
    " fully into the animal.</div>"
    '<div class="dos-entry"><span class="dos-name">\nSuccess</span>\nAs critical success, but the'
    " target returns to its original form at the end of the duration.</div>"
    '<div class="dos-entry"><span class="dos-name">\nFailure</span>\nThe target partially'
    " transforms.</div>"
    '<div class="dos-entry"><span class="dos-name">\nCritical Failure</span>\nThe ritual reflects'
    " back on you, transforming you into an appropriate creature for 1 week.</div>"
    "</div>"
)


def test_aons_div_dos_degrees_read_like_the_bold_form():
    """parse_ritual's dos_filter rewrites div.dos to the <b> form the degrees are read from."""
    soup = BeautifulSoup(f'<div id="main">{_DOS}</div>', "html.parser")
    dos_filter(soup)
    _, ritual = _parse(soup.find(id="main").decode_contents())
    assert ritual["text"] == "You can Dismiss this ritual."
    assert [ritual[k] for k in ("critical_success", "success", "failure", "critical_failure")] == [
        "The target transforms fully into the animal.",
        "As critical success, but the target returns to its original form at the end of the"
        " duration.",
        "The target partially transforms.",
        "The ritual reflects back on you, transforming you into an appropriate creature for 1 week.",
    ]


def test_the_ritual_parse_runs_dos_filter(monkeypatch):
    """Without it, a page in AoN's current form stops on its <span> (PFSRD2-Parser-zbwx)."""
    seen = {}

    def stop(filename, **kwargs):
        seen.update(kwargs)
        raise RuntimeError("stop")

    monkeypatch.setattr(ritual_module, "parse_universal", stop)
    with pytest.raises(RuntimeError, match="stop"):
        ritual_module._ritual_struct("Rituals.aspx.ID_280.html", SimpleNamespace())
    assert dos_filter in seen["pre_filters"]
