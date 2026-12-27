"""Ability blocks printed in creature sidebars become the sidebar's abilities (PFSRD2-Parser-h3yf)."""

from bs4 import BeautifulSoup

from pfsrd2.change_extraction import extract_abilities_from_bs
from pfsrd2.creatures import _is_ability_block, markdown_valid_set, sidebar_abilities_pass

GLYPH = '<span class="action" title="Single Action">[one-action]</span>'
# Spring-heeled Jack (Monsters 5064), trimmed
JACKS = (
    "Adding the following ability is the fastest way to create a greater jack.<br/><br/>"
    "<b>Gentleman's Guise</b>: Some greater jacks can take on a magical disguise. <br/><br/>"
    f'<a game-obj="MonsterAbilities" aonid="55"><b>Change Shape</b></a> {GLYPH} '
    '(<a game-obj="Traits" aonid="561">concentrate</a>, <a game-obj="Traits" aonid="670">polymorph</a>, '
    '<a game-obj="Traits" aonid="676">primal</a>) The jack takes on the appearance of a Medium humanoid.'
)


def _sidebar(text, subtype="sidebar"):
    section = {
        "type": "section",
        "subtype": subtype,
        "name": "Greater Jacks",
        "text": text,
        "sections": [],
    }
    # A creature's sidebars sit under its stat block section, never at the top.
    sidebar_abilities_pass(
        {"sections": [{"type": "section", "name": "Jack", "sections": [section]}]}
    )
    return section


def test_the_ability_is_parsed_and_the_text_keeps_it():
    section = _sidebar(JACKS)
    (ability,) = section["abilities"]
    assert ability["name"] == "Change Shape"
    assert ability["link"]["aonid"] == 55
    assert ability["action_type"]["name"] == "One Action"
    assert [t["name"] for t in ability["traits"]] == ["concentrate", "polymorph", "primal"]
    assert ability["text"].startswith("The jack takes on")
    # the apps show a sidebar's text, not its abilities
    assert section["text"] == JACKS


def test_a_label_with_a_colon_stays_prose():
    section = _sidebar(JACKS)
    assert "Gentleman's Guise" not in [a["name"] for a in section["abilities"]]


def test_a_label_with_the_colon_inside_the_bold_stays_prose():
    # Swarms of Different Forms (Monsters 4573)
    section = _sidebar("<b>Bookworm:</b> These swarms eat paper.<br/><b>Wasp:</b> These sting.")
    assert "abilities" not in section


def test_the_lead_in_stays_out_of_the_ability():
    # Monster Hunter (NPCs 3516)
    lead = "You can replace Sudden Charge with one of the following."
    section = _sidebar(f"{lead}<br/><br/><b>Far Swing</b> {GLYPH} The hunter makes a Strike.")
    (ability,) = section["abilities"]
    assert lead not in ability["text"]


def test_only_sidebars_are_parsed():
    assert "abilities" not in _sidebar(JACKS, subtype="index")


def test_span_is_allowed_only_in_a_section_with_abilities():
    def allowed(section):
        validset = set()
        markdown_valid_set(section, "Nobody In Particular", "", validset)
        return "span" in validset

    assert allowed(_sidebar(JACKS))
    assert not allowed(_sidebar("<b>Spring horai</b> have resistance to cold."))
    # A plain section the option table names (1739's Greater Jacks entries, 4xjv)
    assert allowed({"type": "section", "name": "x", "abilities": [{}], "text": ""})
    assert not allowed({"type": "section", "name": "x", "text": ""})
    assert not allowed({"type": "stat_block_section", "name": "x", "abilities": [{}], "text": ""})


def test_a_sidebar_with_any_bold_that_is_no_ability_keeps_only_its_text():
    # Janni (Monsters 211): a spell list with no header; Bone Ship (Monsters 1082)
    assert "abilities" not in _sidebar("They gain these spells. <b>4th</b> <i>read omens</i>")
    assert "abilities" not in _sidebar(
        "<b>Space</b> 100 feet long<br/><b>Piloting Check</b> Sailing Lore (DC 40)"
    )
    # Treerazer (Monsters 3218): the lowercase lines sink the capitalised one
    assert "abilities" not in _sidebar(
        "<b>Edicts</b> corrupt plant life<br/><b>Divine Attribute</b> Strength or Wisdom"
    )


def test_a_textless_affliction_is_an_ability_block():
    # Manticore (Monsters 3093)
    section = _sidebar(
        '<b>Manticore Venom</b> (<a game-obj="Traits" aonid="126">poison</a>) '
        "<b>Saving Throw</b> DC 22 Fortitude; <b>Maximum Duration</b> 6 rounds; "
        "<b>Stage 1</b> 1d10 poison damage"
    )
    (ability,) = section["abilities"]
    assert (ability["name"], ability["ability_type"]) == ("Manticore Venom", "affliction")


def test_a_headless_affliction_takes_the_sidebar_name():
    section = _sidebar("<b>Saving Throw</b> DC 22 Fortitude; <b>Stage 1</b> 1d10 poison damage")
    (ability,) = section["abilities"]
    assert ability["name"] == "Greater Jacks"


def test_a_sidebar_with_no_bold_keeps_only_its_text():
    assert "abilities" not in _sidebar("Plain prose with no bold at all.")


def test_a_textless_bold_needs_an_ability_field():
    [bare] = extract_abilities_from_bs(
        BeautifulSoup('<b><a href="/Rules.aspx?ID=1">Ward</a></b>', "html.parser")
    )
    assert not _is_ability_block(bare)
    for html in (
        "<b>Ward</b> <b>Effect</b> It gains a ward.",
        "<b>Ward</b> <b>Requirements</b> It is warded.",
        "<b>Ward</b> <b>Success</b> It is warded.",
        "<b>Ward</b> <b>Frequency</b> once per day",
        f"<b>Ward</b> {GLYPH}",
        '<b>Ward</b> (<a game-obj="Traits" aonid="561">concentrate</a>)',
    ):
        [ability] = extract_abilities_from_bs(BeautifulSoup(html, "html.parser"))
        assert _is_ability_block(ability), html


def test_a_sidebar_with_no_text_is_left_alone():
    section = {"type": "section", "subtype": "sidebar", "name": "Art", "sections": []}
    sidebar_abilities_pass(
        {"sections": [{"type": "section", "name": "Jack", "sections": [section]}]}
    )
    assert "abilities" not in section
