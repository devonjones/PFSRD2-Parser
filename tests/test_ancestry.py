"""Tests for pfsrd2/ancestry.py. run takes the parts of a page to replace, and returns the
records it writes."""

import json
import re
from types import SimpleNamespace

import pytest
from jsonschema import Draft7Validator

from pfsrd2 import ancestry as ancestry_module
from pfsrd2.schema import get_schema
from universal.universal import walk

_INTRODUCTION = (
    '<a target="_blank" href="Images\\Ancestries\\Imp01.png"><img class="thumbnail" '
    'src="Images\\Ancestries\\Imp01.png"></a>'
    '<span class="traitrare"><a href="/Traits.aspx?ID=137">Rare</a></span>'
    '<span class="trait"><a href="/Traits.aspx?ID=91">Humanoid</a></span><br>'
    '<b>Source</b> <a href="Sources.aspx?ID=12"><i>Character Guide pg. 9</i></a>'
    ' <sup><a href="Sources.aspx?ID=12">2.0</a></sup><br>{note}'
    '<i>Imps are <a href="Traits.aspx?ID=1">small</a>.</i><br><br>They burn.<br><br>They <a href="Rules.aspx?ID=8">laugh</a>.<br>'
)
_LORE = {
    "You Might...": '<ul><li>Burn <a href="Spells.aspx?ID=2">things</a>.</li> <li>Laugh.</li></ul>',
    "Others Probably...": "<ul><li>Run.</li></ul>",
    "Society": "Imps gather.<br>",
}
_MECHANICS = {
    "Hit Points": "8<br>",
    "Size": "Medium<br>",
    "Speed": "25 feet<br>",
    "Attribute Boosts": "Dexterity<br>Charisma<br>Free<br>",
    "Attribute Flaw": "Wisdom<br>",
    "Languages": '<a href="Languages.aspx?ID=1">Common</a><br>'
    "Additional languages equal to your Intelligence modifier (if it's positive). Choose from "
    '<a href="Languages.aspx?ID=6">Goblin</a>, Tang, and any other languages to which you have '
    "access (such as the languages prevalent in your region).",
}
_EDICTS = "Imps pray.<br><b>Popular Edicts</b> burn<br>"
_BY_SIZE = (
    "Your ancestry Hit Points depend on the size you choose (see below): "
    "6 HP if you're Tiny or Small, 8 HP if you're Medium, or 10 HP if you're Large."
)
_ACTION = (
    '<div class="calledAction"><h3 class="title"><a href="Actions.aspx?ID=7">Sting</a>  '
    '<span class="action" title="Single Action">[one-action]</span> </h3>'
    '<span class="trait"><a href="/Traits.aspx?ID=126">Poison</a></span><br>'
    '<b>Source</b> <a href="Sources.aspx?ID=12"><i>Character Guide pg. 10</i></a><br>'
    "<b>Frequency</b> once per day<hr>You sting.{after}</div>"
)
_VENOM = (
    '<br><b>Imp Venom</b> (<a href="Traits.aspx?ID=126">poison</a>) <b>Saving Throw</b> Fortitude; '
    "<b>Maximum Duration</b> 6 rounds; <b>Stage 1</b> 1d4 poison damage (1 round)"
)


def _page(introduction, lore, mechanics, title, banner):
    def headed(sections):
        return "".join(
            f'<h2 class="title">{name}</h2>{text}' for name, text in sections.items() if text
        )

    return (
        '<html><body><div id="main"><span><h1><a href="Ancestries.aspx">Ancestries</a></h1></span>'
        f'<hr><span>{banner}<h1 class="title"><a href="PFS.aspx"><span style="float:left;">'
        '<img alt="PFS Limited" src="PFS.png"></span></a></h1></span>'
        f'<a href="Ancestries.aspx?ID=1">Imp</a>{introduction}{headed(lore)}'
        f'<h1 class="title">{title}</h1>{headed(mechanics)}</div></body></html>'
    )


@pytest.fixture
def run(tmp_path, monkeypatch):
    licensed = []

    def license_pass(struct, sources):
        licensed.extend(source["name"] for source in sources)
        struct["license"] = {"type": "section", "name": "License", "sections": []}

    def replace(trait, _):
        source = {"type": "source", "name": "Core", "page": 1, "link": _link("Core")}
        name = trait["name"]
        trait.clear()
        trait.update({"type": "trait", "name": name, "game-id": "x", "game-obj": "Traits"})
        trait.update(sources=[source], edition="legacy")

    def trait_db_pass(struct):
        walk(struct, lambda o: isinstance(o, dict) and o.get("subtype") == "trait", replace)

    monkeypatch.setattr(ancestry_module, "license_pass", license_pass)
    monkeypatch.setattr(ancestry_module, "trait_db_pass", trait_db_pass)

    def _run(
        introduction=None, title="Imp Mechanics", lore=None, note="", page=1, banner="", **mechanics
    ):
        text = _page(
            introduction or _INTRODUCTION.format(note=note),
            {**_LORE, **(lore or {})},
            {**_MECHANICS, **{name.replace("_", " "): html for name, html in mechanics.items()}},
            title,
            banner,
        )
        path = tmp_path / f"Ancestries.aspx.ID_{page}.html"
        path.write_text(text)
        options = SimpleNamespace(
            output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=False
        )
        ancestry_module.parse_ancestry(str(path), options)
        return [json.loads(p.read_text()) for p in (tmp_path / "out").rglob("*.json")]

    _run.licensed = licensed
    return _run


def _link(name):
    return {"type": "link", "name": name, "alt": name}


def _names(links):
    return [(link["game-obj"], link["aonid"], link["name"]) for link in links]


def test_a_page_becomes_a_valid_record(run, tmp_path):
    (record,) = run()
    assert (tmp_path / "out/ancestries/character_guide/imp.json").exists()
    ancestry = record.pop("ancestry")
    assert _names(ancestry.pop("links")) == [
        ("Traits", 1, "small"),
        ("Rules", 8, "laugh"),
        ("Spells", 2, "things"),
    ]
    assert [trait["name"] for trait in ancestry.pop("traits")] == ["Rare", "Humanoid"]
    languages = ancestry.pop("languages")
    assert _names(known["link"] for known in languages["granted"]) == [("Languages", 1, "Common")]
    choices = languages["additional"]["choices"]
    assert [(c["name"], c.get("link", {}).get("aonid")) for c in choices] == [
        ("Goblin", 6),
        ("Tang", None),
    ]
    assert languages["additional"]["base"] == 0
    assert "links" not in languages["additional"]
    assert ancestry == {
        "type": "stat_block_section",
        "subtype": "ancestry",
        "name": "Imp",
        "summary": "Imps are small.",
        "text": "They burn.  \n  \nThey laugh.",
        "images": [
            {"type": "image", "name": "Imp", "game-obj": "Ancestries", "image": "Imp01.png"}
        ],
        "you_might": ["Burn things.", "Laugh."],
        "others_probably": ["Run."],
        "sections": [{"type": "section", "name": "Society", "text": "Imps gather."}],
        "hit_points": 8,
        "sizes": ["Medium"],
        "speed": {
            "type": "stat_block_section",
            "subtype": "speeds",
            "movement": [
                {
                    "type": "stat_block_section",
                    "subtype": "speed",
                    "name": "25 feet",
                    "movement_type": "walk",
                    "value": 25,
                }
            ],
        },
        "attribute_boosts": {
            "type": "stat_block_section",
            "subtype": "ancestry_attribute_boosts",
            "attributes": ["Dexterity", "Charisma"],
            "free": 1,
        },
        "attribute_flaws": ["Wisdom"],
    }
    assert record["edition"] == "remastered"
    assert record["pfs"]["availability"] == "Limited"
    assert [(s["name"], s["page"]) for s in record["sources"]] == [("Character Guide", 9)]


def test_the_legacy_heading_sets_the_edition_and_is_not_published(run):
    start = _INTRODUCTION.format(note="")
    (record,) = run(introduction='<h3 class="title">Legacy Content</h3>' + start)
    assert record["edition"] == "legacy"
    assert record["ancestry"]["summary"] == "Imps are small."
    assert [s["name"] for s in record["ancestry"]["sections"]] == ["Society"]


def test_the_other_edition_is_linked(run):
    banner = (
        'There is a Remastered version <a href="Ancestries.aspx?ID=59&amp;NoRedirect=1">here</a>.'
    )
    (record,) = run(banner=banner)
    assert record["alternate_link"] == {
        "type": "alternate_link",
        "alternate_type": "remastered",
        "game-obj": "Ancestries",
        "aonid": 59,
    }


def test_every_image_is_kept(run):
    second = _INTRODUCTION[: _INTRODUCTION.index("<span")].replace("Imp01", "Imp02")
    (record,) = run(introduction=second + _INTRODUCTION.format(note=""))
    images = record["ancestry"]["images"]
    assert [image["image"] for image in images] == ["Imp02.png", "Imp01.png"]


def test_the_schema_ties_free_boosts_to_the_attributes():
    schema = get_schema("ancestry.schema.json")
    schema = {
        **schema["definitions"]["ancestry_attribute_boosts"],
        "definitions": schema["definitions"],
    }
    boosts = {"type": "stat_block_section", "subtype": "ancestry_attribute_boosts"}
    known = {"attributes": ["Wisdom"]}
    twice = {"attributes": ["Wisdom", "Wisdom"]}
    valid = Draft7Validator(schema).is_valid
    assert valid({**boosts, "free": 2}) and valid({**boosts, "free": 1, **known})
    for wrong in ({"free": 1}, {"free": 2, **known}, {"free": 1, **twice}):
        assert not valid({**boosts, **wrong})


def test_the_schema_rejects_a_repeated_flaw_or_size(run):
    (record,) = run(Hit_Points=_BY_SIZE, Size="Tiny, Small, Medium, or Large")
    ancestry = record["ancestry"]
    valid = Draft7Validator(get_schema("ancestry.schema.json")).is_valid
    for names in (ancestry["attribute_flaws"], ancestry["hit_points_by_size"][0]["sizes"]):
        assert valid(record)
        names.append(names[0])
        assert not valid(record)
        names.pop()


def test_an_image_paizo_posted_says_where(run):
    introduction = _INTRODUCTION.format(note="").replace("Imp01.png", "Automaton02.png")
    (record,) = run(introduction=introduction)
    (image,) = record["ancestry"]["images"]
    assert image["blog_clearance"]["posts"]


def test_a_pfs_note_is_not_the_summary(run):
    note = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Ask first.<br><br>'
    (record,) = run(note=note)
    assert record["pfs"]["note"] == "Ask first."
    assert record["ancestry"]["summary"] == "Imps are small."


def test_an_introduction_that_opens_without_a_summary_fails(run):
    with pytest.raises(AssertionError, match="No summary"):
        run(note="Imps! ")


def test_popular_edicts_and_anathema_leave_the_section_they_are_printed_in(run):
    creed = (
        "Imps pray.<br><br><b>Popular Edicts</b> burn, laugh <br><b>Popular Anathema</b> sleep<br>"
    )
    (record,) = run(lore={"Beliefs": creed})
    ancestry = record["ancestry"]
    assert (ancestry["edicts"], ancestry["anathema"]) == ("burn, laugh", "sleep")
    assert ancestry["sections"][1]["text"] == "Imps pray."


def test_a_passage_from_another_book_names_it_and_the_license_covers_it(run):
    passage = (
        '<h3 class="title">Dens</h3><b>Source</b> <a href="Sources.aspx?ID=74">'
        "<i>Ancestry Guide pg. 30</i></a><br>Hot.<br><h3>Games</h3>Loud."
    )
    (record,) = run(lore={"Other Information": passage})
    other = record["ancestry"]["sections"][1]
    assert "text" not in other
    dens, games = other["sections"]
    assert (dens["name"], dens["text"]) == ("Dens", "Hot.")
    assert [(s["name"], s["page"]) for s in dens["sources"]] == [("Ancestry Guide", 30)]
    assert (games["name"], games["text"]) == ("Games", "Loud.")
    assert "sources" not in games
    # The books the traits were printed in come later, with their own entries
    assert run.licensed == ["Character Guide", "Ancestry Guide"]


def test_named_entries_become_sections(run):
    places = (
        "<b>Imp Keep</b>: Old.<br>"
        + 'Imps live <a href="Rules.aspx?ID=3">here</a>.<br><b>Ash Hall</b>: A hall of <a href="Traits.aspx?ID=4">ash</a>.<br><b>Cinder</b>: A town.<br>'
    )
    peoples = (
        "Some peoples:<ul><li><b>Reds</b> live south.</li><li><b>Blues</b> live north.</li></ul>"
    )
    (record,) = run(lore={"Places": places, "Peoples": peoples})
    _, first, second = record["ancestry"]["sections"]
    assert first["text"] == "Imps live here."
    assert _names(first["links"]) == [("Rules", 3, "here")]
    assert _names(first["sections"][1]["links"]) == [("Traits", 4, "ash")]
    assert [(s["name"], s["text"]) for s in first["sections"]] == [
        ("Imp Keep", "Old."),
        ("Ash Hall", "A hall of ash."),
        ("Cinder", "A town."),
    ]
    assert [(s["name"], s["text"]) for s in second["sections"]] == [
        ("Reds", "Reds live south."),
        ("Blues", "Blues live north."),
    ]


def test_hit_points_and_size_the_player_chooses(run):
    (record,) = run(
        Hit_Points=_BY_SIZE,
        Size="Choose the size appropriate to your animal:<br>Tiny, Small, Medium, or Large<br>",
        Speed="Determined by your heritage<br>",
    )
    ancestry = record["ancestry"]
    assert [(h["sizes"], h["hit_points"]) for h in ancestry["hit_points_by_size"]] == [
        (["Tiny", "Small"], 6),
        (["Medium"], 8),
        (["Large"], 10),
    ]
    assert ancestry["sizes"] == ["Tiny", "Small", "Medium", "Large"]
    assert ancestry["size_note"] == "Choose the size appropriate to your animal"
    assert ancestry["speed_note"] == "Determined by your heritage"
    assert not {"hit_points", "speed"} & ancestry.keys()


@pytest.mark.parametrize("word", ["ability", "attribute"])
def test_a_second_speed_and_two_free_boosts(run, word):
    (record,) = run(
        Speed="20 feet<br>Swim 30 feet<br>",
        Size="Medium or Small<br>",
        Attribute_Boosts=f"Two free {word} boosts<br>",
        Attribute_Flaw=None,
    )
    ancestry = record["ancestry"]
    assert [(m["movement_type"], m["value"]) for m in ancestry["speed"]["movement"]] == [
        ("walk", 20),
        ("swim", 30),
    ]
    assert ancestry["sizes"] == ["Medium", "Small"]
    assert ancestry["attribute_boosts"]["free"] == 2
    assert "attributes" not in ancestry["attribute_boosts"]
    assert "attribute_flaws" not in ancestry


def test_an_extra_language_and_links_outside_the_list(run):
    more = _MECHANICS["Languages"].replace("equal to your", "equal to 1 + your")
    more += ' At the GM\'s discretion, you might speak <a href="Languages.aspx?ID=93">Jistka</a>.'
    (record,) = run(Languages=more)
    additional = record["ancestry"]["languages"]["additional"]
    assert additional["base"] == 1
    assert _names(additional["links"]) == [("Languages", 93, "Jistka")]


def test_each_granted_language_is_read(run):
    more = '<a href="Languages.aspx?ID=7">Orcish</a><br>' + _MECHANICS["Languages"]
    (record,) = run(Languages=more)
    granted = record["ancestry"]["languages"]["granted"]
    assert [language["name"] for language in granted] == ["Orcish", "Common"]
    assert _names(language["link"] for language in granted) == [
        ("Languages", 7, "Orcish"),
        ("Languages", 1, "Common"),
    ]


@pytest.mark.parametrize("last", [", and ", " and "])
def test_and_before_the_last_language_is_not_part_of_its_name(run, last):
    orc = f'</a>{last}<a href="Languages.aspx?ID=7">Orcish</a>, and'
    (record,) = run(Languages=_MECHANICS["Languages"].replace("</a>, Tang, and", orc))
    choices = record["ancestry"]["languages"]["additional"]["choices"]
    assert _names(c["link"] for c in choices) == [
        ("Languages", 6, "Goblin"),
        ("Languages", 7, "Orcish"),
    ]
    assert [c["name"] for c in choices] == ["Goblin", "Orcish"]


def test_an_unlisted_choice_of_languages_has_no_choices(run):
    listed = r'<a href="Languages.aspx\?ID=6">Goblin</a>, Tang,'
    more = re.sub(listed, "the list of common languages", _MECHANICS["Languages"])
    (record,) = run(Languages=more)
    additional = record["ancestry"]["languages"]["additional"]
    assert "choices" not in additional
    assert "Choose from the list of common languages and any other" in additional["text"]


@pytest.mark.parametrize("name", ["Darkvision", "Low-Light Vision"])
def test_senses_and_abilities(run, name):
    (record,) = run(
        **{
            f'<a href="Rules.aspx?ID=415">{name}</a>': 'You <a href="Rules.aspx?ID=5">see</a> in darkness.'
        },
        Hooves='You have <a href="Traits.aspx?ID=4">hooves</a>.',
    )
    (sense,), (ability,) = record["ancestry"]["senses"], record["ancestry"]["abilities"]
    assert (sense["name"], sense["text"]) == (name, "You see in darkness.")
    assert sense["link"]["aonid"] == 415
    assert _names(sense["links"]) == [("Rules", 5, "see")]
    assert (ability["name"], ability["text"]) == ("Hooves", "You have hooves.")
    assert ability["ability_type"] == "ancestry"
    assert _names(ability["links"]) == [("Traits", 4, "hooves")]


def test_a_boxed_action_and_its_affliction_go_under_their_heading(run):
    box = _ACTION.format(after=_VENOM).replace("Character Guide pg. 10", "Ancestry Guide pg. 10")
    (record,) = run(Tail="You gain Sting." + box)
    assert run.licensed[:2] == ["Character Guide", "Ancestry Guide"]
    (tail,) = record["ancestry"]["abilities"]
    assert (tail["name"], tail["text"]) == ("Tail", "You gain Sting.")
    sting, venom = tail["abilities"]
    assert (sting["name"], sting["text"]) == ("Sting", "You sting.")
    assert (sting["ability_type"], sting["frequency"]) == ("called", "once per day")
    assert sting["action_type"]["name"] == "One Action"
    assert [source["page"] for source in sting["sources"]] == [10]
    assert (venom["name"], venom["ability_type"]) == ("Imp Venom", "affliction")
    assert venom["maximum_duration"] == "6 rounds"
    assert [stage["text"] for stage in venom["stages"]] == ["1d4 poison damage (1 round)"]


def test_a_table_with_a_heading_of_its_own_belongs_to_the_ability_above_it(run):
    table = (
        "<table><tr><td><b>Kind</b></td><td><b>Shape</b></td></tr>"
        "<tr><td>Red</td><td>Cone</td></tr></table>"
    )
    (record,) = run(Exemplar="Choose one.", **{"Table 1-1: Kinds": table})
    (ability,) = record["ancestry"]["abilities"]
    assert ability["text"].startswith("Choose one.  \n  \nTable 1-1: Kinds")
    assert "| Kind | Shape |\n| --- | --- |\n| Red | Cone |" in ability["text"]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"title": "Ogre Mechanics"}, "Ogre Mechanics"),
        ({"Hit_Points": "Eight"}, "Unknown hit points"),
        ({"Size": "Huge"}, "Unknown size"),
        ({"Speed": "25 feet<br>Slow"}, "Unknown speed"),
        ({"Attribute_Boosts": "Luck<br>Free"}, "Unknown boosts"),
        ({"Attribute_Boosts": "Free"}, "Unknown boosts"),
        ({"Attribute_Boosts": "Wisdom<br>Wisdom<br>Free"}, "Unknown boosts"),
        ({"Attribute_Flaw": "<br>"}, "Unknown flaw"),
        ({"Attribute_Flaws": "Wisdom"}, "Unknown: Attribute Flaws"),
        ({"Attribute_boost": "Wisdom"}, "Unknown: Attribute boost"),
        ({"Attribute_Boosts": "Dexterity<br>Wisdom"}, "Unknown boosts"),
        ({"Size": "Medium or Medium"}, "has non-unique elements"),
        ({"Speed": "25 feet<br>30 feet"}, "Two speeds of one type"),
        ({"Languages": "Imps speak. <br>" + _MECHANICS["Languages"]}, "Text between the links"),
        (
            {"Languages": _MECHANICS["Languages"].replace("</a><br>", "</a> too<br>")},
            "Text between",
        ),
        (
            {
                "Languages": _MECHANICS["Languages"].replace(
                    "Languages.aspx?ID=1", "Traits.aspx?ID=1"
                )
            },
            "Not a Languages link",
        ),
        *(
            ({"Languages": _MECHANICS["Languages"].replace(old, new)}, message)
            for old, new, message in (
                ("Goblin</a>", "Goblin</a> (spoken only)", "Text beside a language"),
                ("Tang", "the common languages", "Unknown language"),
            )
        ),
        ({"Speed": "25 feet<br>Walk 30 feet"}, "Two speeds of one type"),
        ({"Hit_Points": _BY_SIZE, "Size": "Tiny, Small, Medium, or Huge"}, "Unknown size"),
        ({"lore": {"You Might...": "Imps:<ul><li>Burn.</li></ul>"}}, "Text beside the list"),
        (
            {"lore": {"Legacy Content": '<h3 class="title">Old</h3>Text.'}},
            "Text under Legacy Content",
        ),
        (
            {"introduction": _INTRODUCTION.format(note="").replace("<i>Imps", "<u>Oh</u><i>Imps")},
            "No summary",
        ),
        ({"Hit_Points": _BY_SIZE, "Size": "Tiny, Small, or Medium"}, "Hit points for"),
        (
            {
                "Hit_Points": _BY_SIZE.replace(", or 10 HP if you're Large", ""),
                "Size": "Tiny, Small, Medium, or Large",
            },
            "Hit points for",
        ),
        ({"title": 'Imp Mechanics</h1>Imps have:<h1 class="title">More'}, "Expected the lore"),
        ({"title": "Imp Mechanics</h1>Imps have:<br>"}, "Text above the mechanics"),
        ({"introduction": '<i>Imps <a href="Traits.aspx?ID=1">.</a></i>'}, "Imp has no source"),
        ({"lore": {"Legacy Content": "Old."}}, "Text under Legacy Content"),
        ({"lore": {"Society": "<br>"}}, "Nothing under Society"),
        ({"lore": {"Society": _EDICTS, "Beliefs": _EDICTS}}, "Popular Edicts is printed twice"),
        (
            {"lore": {"You Might...": "<ul><li>Burn.</li></ul><h3>Or</h3>Laugh."}},
            "A heading inside",
        ),
        (
            {"lore": {"Society": 'Imps.<h2 class="title">You Might...</h2><ul><li>X</li></ul>'}},
            "Two You",
        ),
        ({'<a href="Traits.aspx?ID=1">A</a> <a href="Traits.aspx?ID=2">B</a>': "x"}, "Two links"),
        ({"Attribute_Flaw": "Luck"}, "Unknown flaw"),
        ({"Languages": "Any"}, "Unknown additional languages"),
        (
            {
                "Languages": _MECHANICS["Languages"].replace(
                    "Languages.aspx?ID=6", "Traits.aspx?ID=81"
                )
            },
            "Not a language",
        ),
        ({"Speed": None}, "is not valid under any of the given schemas"),
        ({"Speed": "<br>"}, "Unknown speed"),
        ({"Hit_Points": None}, "is not valid under any of the given schemas"),
        ({"lore": {"You Might...": "Burn things."}}, "Text beside the list"),
        ({"lore": {"Society": "Imps <b>Gather</b> often."}}, "Gather"),
        ({"Hooves": "You have <b>Reach</b> hooves."}, "Reach"),
        ({"Hooves": 'You have <h3 class="title">Reach</h3> hooves.'}, "A heading inside Hooves"),
    ],
)
def test_a_page_that_reads_no_known_way_fails(run, change, message):
    with pytest.raises(Exception, match=re.escape(message)):
        run(**change)


def test_a_statistic_printed_twice_fails(run):
    with pytest.raises(AssertionError, match="Two Size headings"):
        run(Size='Small<br><h2 class="title">Size</h2>Medium')


def test_a_heritages_lore_page_writes_nothing_until_it_has_statistics(run, capsys):
    assert run(page=22, title="Lore") == []
    assert "ID_22.html: skipped" in capsys.readouterr().err
    with pytest.raises(AssertionError, match="has statistics now"):
        run(page=22)
