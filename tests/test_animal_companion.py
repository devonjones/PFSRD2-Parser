"""Tests for pfsrd2/animal_companion.py (PFSRD2-Parser-remx). run takes the lines of a page to
replace, and returns the record it writes."""

import json
import re
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from pfsrd2 import animal_companion as module
from pfsrd2 import lore as lore_module
from universal.universal import href_filter

_ICON = "<span class='action' title='Single Action'>[one-action]</span>"
_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=216"><i>Player Core pg. {page}</i></a>'
_BANNER = '<div class="siderbarlook">There is a Legacy version <a href="AnimalCompanions.aspx?ID=22&NoRedirect=1">here</a>.</div>'
_LINES = {
    "text": "It is a scorpion.",
    "Size": "Small",
    "Melee": f"{_ICON}  stinger, <b>Damage</b> 1d6 piercing plus poison (see Special)",
    "Str": "+3, <b>Dex</b> +3, <b>Con</b> +1, <b>Int</b> -4, <b>Wis</b> +1, <b>Cha</b> +0",
    "Hit Points": "6",
    "Skill": '<u><a href="Skills.aspx?ID=15">Stealth</a></u> ',
    "Senses": '<a href="MonsterAbilities.aspx?ID=12">darkvision</a>',
    "Speed": "30 feet",
    "Special": "The stinger deals 1d4 poison damage.",
    "Support Benefit": 'It makes them <a href="Conditions.aspx?ID=58">off-guard</a>.',
    "Advanced Maneuver": "Sting",
}
_MANEUVER = (
    f'<h3 class="title"><a href="Actions.aspx?ID=2283">Sting</a>  {_ICON} </h3>'
    '<span class="trait"><a href="/Traits.aspx?ID=73">Flourish</a></span><br />'
    + _SOURCE.format(page=211)
    + "<br /><b>Requirements</b> It holds a foe.<hr />It stings."
)
_TRAITS = '<span class="trait"><a href="/Traits.aspx?ID=531">Animal</a></span>'


def _page(title, body, banner=""):
    return (
        '<html><body><div id="main"><span><h1><a href="Classes.aspx">Classes</a></h1><hr /></span>'
        '<span><h2><a href="AnimalCompanions.aspx">Main List</a></h2></span><hr /><span></span>'
        f'<span>{banner}<h1 class="title"><a href="PFS.aspx"><img alt="PFS Standard" src="P.png">'
        f"</a>{title}</h1>{body}</span></div></body></html>"
    )


@pytest.fixture
def run(tmp_path, stub_database, monkeypatch):
    stub_database(lore_module)
    followed = []
    monkeypatch.setattr(module, "link_edition_pass", lambda struct: followed.append(struct["name"]))

    def _write(parse, name, html):
        path = tmp_path / name
        path.write_text(html)
        out = tmp_path / "out"
        options = SimpleNamespace(output=str(out), dryrun=False, stdout=False, skip_schema=False)
        parse(str(path), options)
        assert followed == [followed[0]]
        ((written),) = out.rglob("*.json")
        return written.relative_to(out).as_posix(), json.loads(written.read_text())

    def _run(maneuver=_MANEUVER, **lines):
        lines = {**_LINES, **{key.replace("_", " "): value for key, value in lines.items()}}
        body = "<br />".join(
            value if label == "text" else f"<b>{label}</b> {value}"
            for label, value in lines.items()
            if value
        )
        body = f"{_TRAITS}<br />{_SOURCE.format(page=210)}<br />{body}{maneuver}"
        title = '<a href="AnimalCompanions.aspx?ID=78">Scorpion</a>'
        html = _page(title, body, _BANNER)
        return _write(module.parse_animal_companion, "AnimalCompanions.aspx.ID_78", html)[1]

    _run.write = _write
    return _run


def _names(links):
    return [(link["game-obj"], link["aonid"], link["name"]) for link in links]


def test_a_page_becomes_a_valid_record(run):
    record = run()
    companion = record["animal_companion"]
    assert (record["game-obj"], record["aonid"], record["edition"]) == (
        "AnimalCompanions",
        78,
        "remastered",
    )
    assert record["alternate_link"]["aonid"] == 22
    assert record["pfs"]["availability"] == "Standard"
    assert [t["name"] for t in companion["traits"]] == ["Animal"]  # not the maneuver's
    assert (companion["text"], companion["sizes"]) == ("It is a scorpion.", ["Small"])
    assert [companion[k] for k in ("str", "dex", "con", "int", "wis", "cha")] == [3, 3, 1, -4, 1, 0]
    assert companion["hit_points"] == 6
    assert _names(s["link"] for s in companion["skills"]) == [("Skills", 15, "Stealth")]
    assert _names(s["link"] for s in companion["senses"]) == [
        ("MonsterAbilities", 12, "darkvision")
    ]
    assert companion["speed"]["movement"][0]["value"] == 30
    assert [s["text"] for s in companion["special"]] == ["The stinger deals 1d4 poison damage."]
    assert "mount" not in companion
    assert companion["support_benefit"]["text"] == "It makes them off-guard."
    assert _names(companion["support_benefit"]["links"]) == [("Conditions", 58, "off-guard")]


def test_what_a_strike_adds_is_an_effect_with_its_note(run):
    (attack,) = run()["animal_companion"]["attacks"]
    assert "bonus" not in attack
    assert (attack["weapon"], attack["action_type"]["name"]) == ("stinger", "One Action")
    piercing, poison = attack["damage"]
    assert (piercing["formula"], piercing["damage_type"]) == ("1d6", "piercing")
    assert (poison["joiner"], poison["effect"], poison["notes"]) == (
        "plus",
        "poison",
        "see Special",
    )


def test_each_melee_line_is_an_attack_with_its_traits(run):
    traits = (
        '<a href="Traits.aspx?ID=170"><u>agile</u></a>, <a href="Traits.aspx?ID=179">finesse</a>'
    )
    claw = f"{_ICON}  claw ({traits}), <b>Damage</b> 1d4 slashing"
    jaws = f"{_ICON}  jaws, <b>Damage</b> 1d6 piercing"
    attacks = run(Melee=f"{jaws}<br /><b>Melee</b> {claw}")["animal_companion"]["attacks"]
    assert [(a["weapon"], [t["name"] for t in a.get("traits", [])]) for a in attacks] == [
        ("jaws", []),
        ("claw", ["agile", "finesse"]),
    ]


def test_the_maneuver_is_the_block_under_it(run):
    maneuver = run()["animal_companion"]["advanced_maneuver"]
    assert _names([maneuver["link"]]) == [("Actions", 2283, "Sting")]
    assert (maneuver["ability_type"], maneuver["action_type"]["name"]) == (
        "advanced_maneuver",
        "One Action",
    )
    assert [t["name"] for t in maneuver["traits"]] == ["Flourish"]
    assert (maneuver["requirement"], maneuver["text"]) == ("It holds a foe.", "It stings.")
    assert "sources" not in maneuver


def test_a_mount_is_a_field_and_not_a_special(run):
    companion = run(
        Special='<a href="Rules.aspx?ID=3417">mount</a>',
        Melee=f"{_ICON}  hoof, <b>Damage</b> 1d6 bludgeoning",
        Size="Medium or Large",
    )["animal_companion"]
    assert _names([companion["mount"]["link"]]) == [("Rules", 3417, "mount")]
    assert "special" not in companion
    assert companion["sizes"] == ["Medium", "Large"]


def test_a_range_beside_the_precision_of_a_sense(run):
    imprecise = '<a href="Rules.aspx?ID=408">imprecise</a>'
    scent = f'blood scent, <a href="MonsterAbilities.aspx?ID=33">scent</a> ({imprecise}, 60 feet)'
    blood, scent = run(Senses=scent, Speed="swim 40 feet")["animal_companion"]["senses"]
    assert blood["name"] == "blood scent"
    assert (scent["name"], scent["range"]["range"]) == ("scent", 60)
    assert [m["name"] for m in scent["modifiers"]] == ["imprecise"]


def test_access_is_read_with_its_links(run):
    access = 'You are in the <a href="DruidicOrders.aspx?ID=3">leaf order</a>.'
    companion = run(Access=access)["animal_companion"]
    assert companion["access"] == "You are in the leaf order."
    assert _names(companion["links"]) == [("DruidicOrders", 3, "leaf order")]


def test_the_description_keeps_its_paragraphs_and_links(run):
    fast = 'It has the <a href="Traits.aspx?ID=1">fast</a> trait.'
    companion = run(text=f"It is a scorpion.<br />{fast}")["animal_companion"]
    assert companion["text"] == "It is a scorpion.  \n  \nIt has the fast trait."
    assert _names(companion["links"]) == [("Traits", 1, "fast")]


@pytest.mark.parametrize(
    "size, sizes",
    [("Tiny", ["Tiny"]), ("Small or Medium", ["Small", "Medium"]), ("Large", ["Large"])],
)
def test_a_companion_has_one_size_or_a_choice(run, size, sizes):
    assert run(Size=size)["animal_companion"]["sizes"] == sizes


def test_a_companion_without_a_special(run):
    assert "special" not in run(Special="")["animal_companion"]


def test_a_special_about_a_rider_is_no_mount(run):
    companion = run(Special="It helps you while you are mounted.")["animal_companion"]
    assert "mount" not in companion
    assert [s["text"] for s in companion["special"]] == ["It helps you while you are mounted."]


def test_a_special_keeps_its_links(run):
    grab = 'It can <a href="MonsterAbilities.aspx?ID=18">Grab</a>.'
    (special,) = run(Special=grab)["animal_companion"]["special"]
    assert (special["text"], _names(special["links"])) == (
        "It can Grab.",
        [("MonsterAbilities", 18, "Grab")],
    )


@pytest.mark.parametrize(
    "lines, message",
    [
        ({"Size": "Huge"}, "Unknown size"),
        ({"Melee": "stinger, <b>Damage</b> 1d6 piercing"}, "Unknown attack"),
        ({"Melee": f"{_ICON} stinger"}, "Unknown attack"),
        ({"Melee": f"{_ICON} fang (sharp), <b>Damage</b> 1d6 piercing"}, "traits not parsed"),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> 1d6 piercing plus poison"}, "Unknown damage"),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> 1d6 piercing and 1d4 fire"}, "Unknown damage"),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> 1d6 piercing and rot (see it)"}, "Unknown damage"),
        ({"Senses": '<a href="Rules.aspx?ID=1">darkvision</a> scent 30 feet'}, "Sense not parsed"),
        ({"Access": " "}, "Access is empty"),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> piercing 1d6"}, "Unknown damage"),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> 1d6"}, "Unknown damage"),
        ({"Hit_Points": "0"}, "Unknown Hit Points"),
        ({"Hit_Points": "-6"}, "Unknown Hit Points"),
        ({"Speed": "30 feet, 40 feet"}, "Two Speeds of one type"),
        ({"Special": "mindless, mount"}, "Unknown mount"),
        ({"Special": '<a href="Rules.aspx?ID=3417">Mount</a>'}, "Unknown mount"),
        ({"maneuver": f"{_MANEUVER}<h2>Rules</h2>More."}, "unread section Rules"),
        ({"Str": "+3, <b>Dex</b> +3"}, "Unknown attributes"),
        ({"Speed": "30 feet<br /><b>Speed</b> 40 feet"}, "printed twice"),
        ({"Speed": "30 feet<br /><b>Reach</b> 5 feet"}, "Unknown label: Reach"),
        ({"Speed": "30 feet<br />It is fast."}, "Text below the statistics"),
        ({"Advanced_Maneuver": "Bite"}, "Advanced Maneuver Bite, but Sting follows"),
        ({"maneuver": _MANEUVER.replace("Player Core", "Howl")}, "Sting is from"),
    ],
)
def test_an_unknown_line_fails(run, lines, message):
    with pytest.raises(AssertionError, match=message):
        run(**lines)


@pytest.mark.parametrize("label", sorted(_LINES.keys() - {"text", "Special"}))
def test_a_page_without_a_line_that_all_companions_have_fails(run, label):
    with pytest.raises(AssertionError, match=re.escape(f"No line for ['{label}']")):
        run(**{label: ""})


@pytest.mark.parametrize(
    "option, game_obj, kind",
    [
        ("Advanced", "AdvancedCompanions", "advanced"),
        ("Specialized", "SpecializedCompanions", "specialization"),
    ],
)
def test_an_option_takes_its_list_and_id_from_its_title(run, option, game_obj, kind):
    title = f'<a href="AnimalCompanions.aspx?ID=7&{option}=true">Nimble</a>'
    text = 'It gains:<ul><li><a href="Skills.aspx?ID=34">Acrobatics</a>.</li></ul><br />'
    html = _page(title, f"{_SOURCE.format(page=211)}<br />{text}")
    path, record = run.write(module.parse_companion_advancement, "A.aspx.ID_7.X_true", html)
    assert path == "companion_advancements/player_core/nimble.json"
    assert (record["game-obj"], record["aonid"]) == (game_obj, 7)
    advancement = record["companion_advancement"]
    assert (advancement["kind"], advancement["name"]) == (kind, "Nimble")
    assert advancement["text"].splitlines() == ["It gains:", "* Acrobatics."]
    assert _names(advancement["links"]) == [("Skills", 34, "Acrobatics")]


@pytest.mark.parametrize("parse", ["parse_animal_companion", "parse_companion_advancement"])
def test_a_file_of_another_page_is_not_overwritten(tmp_path, monkeypatch, parse):
    struct = {"name": "Snake", "game-obj": "AnimalCompanions", "sources": [{"name": "Book"}]}
    options = SimpleNamespace(output=str(tmp_path), dryrun=False, stdout=False)
    for aonid in (7, 80):
        page = lambda filename, options, aonid=aonid: {**struct, "aonid": aonid}  # noqa: E731
        monkeypatch.setattr(module, "_companion_struct", page)
        monkeypatch.setattr(module, "_advancement_struct", page)
        if aonid == 7:
            getattr(module, parse)("page", options)
    with pytest.raises(AssertionError, match="holds AnimalCompanions 7, not AnimalCompanions 80"):
        getattr(module, parse)("page", options)


def test_a_page_without_a_source_fails(run):
    title = '<a href="AnimalCompanions.aspx?ID=9&Specialized=true">Shade</a>'
    with pytest.raises(AssertionError, match="Shade has no source"):
        run.write(module.parse_companion_advancement, "A.aspx.ID_9", _page(title, "Dark."))


@pytest.mark.parametrize(
    "below, fails",
    [
        ("", False),
        ("<h2>Rules</h2>", True),
        ("<h3>Rules</h3>More.", True),
        ("<h2>Legacy Content</h2>More.", True),
    ],
)
def test_only_legacy_content_may_split_a_page(run, below, fails):
    title = '<a href="AnimalCompanions.aspx?ID=9&Specialized=true">Shade</a>'
    body = f"<h2>Legacy Content</h2>{_SOURCE.format(page=211)}<br />Dark.{below}"
    page = (module.parse_companion_advancement, "A.aspx.ID_9", _page(title, body))
    if fails:
        with pytest.raises(AssertionError, match="unread section"):
            run.write(*page)
    else:
        record = run.write(*page)[1]
        assert (record["edition"], record["companion_advancement"]["text"]) == ("legacy", "Dark.")


def test_an_option_with_a_label_fails(run):
    title = '<a href="AnimalCompanions.aspx?ID=9&Specialized=true">Shade</a>'
    html = _page(title, f"{_SOURCE.format(page=211)}<br /><b>Requirements</b> Night.<br />Dark.")
    with pytest.raises(AssertionError, match="Shade: a label, <b>Requirements</b>"):
        run.write(module.parse_companion_advancement, "A.aspx.ID_9", html)


def test_each_parser_refuses_the_other_lists_pages(run):
    title = '<a href="AnimalCompanions.aspx?ID=7&Advanced=true">Nimble</a>'
    with pytest.raises(AssertionError, match="is a page of AdvancedCompanions"):
        run.write(module.parse_animal_companion, "A.aspx.ID_7", _page(title, "Text."))


@pytest.mark.parametrize(
    "href, attributes",
    [
        ("AnimalCompanions.aspx?ID=7", {"game-obj": "AnimalCompanions", "aonid": "7"}),
        (
            "AnimalCompanions.aspx?Advanced=true&ID=7",
            {"game-obj": "AdvancedCompanions", "aonid": "7"},
        ),
        (
            "/AnimalCompanions.aspx?ID=7&Specialized=true",
            {"game-obj": "SpecializedCompanions", "aonid": "7"},
        ),
        ("AnimalCompanions.aspx?Advanced=true", {"href": "AnimalCompanions.aspx?Advanced=true"}),
        ("Feats.aspx?Advanced=true&ID=7", {"href": "Feats.aspx?Advanced=true&ID=7"}),
        ("Feats.aspx?ID=7&Advanced=true", {"game-obj": "Feats", "aonid": "7", "advanced": "true"}),
    ],
)
def test_links_to_the_lists_get_a_type_of_their_own(href, attributes):
    soup = BeautifulSoup("<a>Nimble</a>", "html.parser")
    soup.a["href"] = href
    href_filter(soup)
    assert soup.a.attrs == attributes
