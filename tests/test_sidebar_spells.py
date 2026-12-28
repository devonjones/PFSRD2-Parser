"""Creature sidebar spell lists leave the text and become blocks (PFSRD2-Parser-dxep.1)."""

import json
from pathlib import Path

import jsonschema
import pytest
from bs4 import BeautifulSoup

import pfsrd2.creatures as creatures
from pfsrd2.creatures import sidebar_spells_pass
from universal.spells import split_owned_lists

SCHEMA = json.loads((Path(__file__).parents[1] / "pfsrd2/schema/creature.schema.json").read_text())
LIST = "<b>{} Prepared Spells</b> DC 25, attack +18; <b>3rd</b> <i>slow</i>"
ARCANE, DIVINE = LIST.format("Arcane"), LIST.format("Divine")


def _sidebar(text, sections=()):
    section = {"type": "section", "name": "Casters", "text": text, "sections": list(sections)}
    sidebar_spells_pass({"sections": [section]})
    return section


def test_each_owner_becomes_a_subsection_in_printed_order():
    # Adult Black Dragon (Monsters 128)
    section = _sidebar(
        f"They cast these.<br/><br/><b>Young Dragon</b><br/>{ARCANE}"
        f"<br/><br/><b>Adult Dragon</b><br/>{ARCANE.replace('; <b>3rd', '; As young dragon, plus <b>5th')}"
    )
    assert section["text"] == "They cast these."
    assert "spells" not in section
    young, adult = section["sections"]
    assert (young["name"], adult["name"]) == ("Young Dragon", "Adult Dragon")
    assert [b["name"] for b in young["spells"]] == ["Arcane Prepared Spells"]
    assert adult["spells"][0]["notes"] == ["As young dragon"]


def test_an_owner_with_a_colon_keeps_its_prose():
    # Living Rune (Monsters 1222)
    section = _sidebar(
        f"Runes vary.<br/><b>Divine</b>: Made by churches. <br/>{DIVINE}<br/><br/>"
        f"<b>Occult</b>: Made by unknown hands. <br/>{ARCANE}"
    )
    assert section["text"] == "Runes vary."
    assert [(s["name"], s["text"]) for s in section["sections"]] == [
        ("Divine", "Made by churches."),
        ("Occult", "Made by unknown hands."),
    ]


@pytest.mark.parametrize(
    "owner",
    [
        "<b>Young</b> <br/> ",
        "<b>Young</b><br/><br/>",
        "<b> Young </b><br/>",
        "<b>Young</b>: Made by <i>old</i> churches.<br/>",
    ],
)
def test_an_owner_is_found_whatever_is_printed_around_it(owner):
    section = _sidebar(
        f"x<br/>{owner}{DIVINE.replace('<b>Divine Prepared Spells', '<b> Divine Prepared Spells ')}"
    )
    [young] = section["sections"]
    assert young["name"] == "Young"
    assert [b["name"] for b in young["spells"]] == ["Divine Prepared Spells"]


@pytest.mark.parametrize("before", ["<b>Slurp</b> <i>x</i><br/>", "<b>Occult Spells</b><br/>"])
def test_a_label_that_heads_something_else_is_not_an_owner(before):
    section = _sidebar(before + DIVINE)
    assert section["sections"] == [] and section["spells"]
    assert section["text"] == before.removesuffix("<br/>")


def test_a_rank_that_ends_a_list_is_not_the_next_lists_owner():
    # Magma dragons (Monsters 631, PZO90148 p. 80)
    first = f"{ARCANE.replace('; <b>', '; As young dragon, plus <b>')}; <b>Cantrips (7th)</b>"
    section = _sidebar(f"{first}<br/><br/>{DIVINE}")
    assert section["sections"] == []
    arcane, divine = section["spells"]
    assert arcane["spell_list"][-1]["level_text"] == "(7th)"
    assert arcane["spell_list"][-1]["spells"] == []
    assert divine["name"] == "Divine Prepared Spells"


def test_a_list_in_a_subsection_is_taken():
    inner = {"type": "section", "name": "Inner", "text": DIVINE, "sections": []}
    section = _sidebar("Prose.", [inner])
    assert [b["name"] for b in section["sections"][0]["spells"]] == ["Divine Prepared Spells"]


def test_a_section_with_no_text_is_fine():
    section = {"type": "section", "name": "Empty", "sections": []}
    sidebar_spells_pass({"sections": [section]})
    assert "text" not in section


def test_the_pass_runs_once_the_pages_copy_of_the_family_is_gone(monkeypatch):
    # The sky dragons' pages (Monsters 4170-4173) repeat family 650's lists
    class Reached(Exception):
        pass

    def stop(struct, **kwargs):
        raise Reached

    calls = []
    for name in [*(n for n in dir(creatures) if n.endswith("_pass")), "find_stat_block"]:
        monkeypatch.setattr(creatures, name, lambda *a, _name=name, **k: calls.append(_name))
    monkeypatch.setattr(creatures, "universal_trait_db_pass", stop)
    with pytest.raises(Reached):
        creatures._finish_creature({}, None)
    # sidebar abilities come after the spell lists have left the text (h3yf)
    # the empty-sidebar check comes after the family copy is dropped (8n3f)
    assert calls[-5:] == [
        "monster_family_db_pass",
        "empty_sidebar_pass",
        "sidebar_spells_pass",
        "sidebar_abilities_pass",
        "section_pass",
    ]


def test_an_ability_before_the_list_is_not_its_owner():
    # The Grandmother (Monsters 1740)
    before = "A mask.<br/><b>Gentle Facade</b> (aura) 60 feet.<br/>"
    after = "<hr/><b>Understudy</b> It casts."
    section = _sidebar(before + DIVINE + after)
    assert section["sections"] == []
    assert [b["name"] for b in section["spells"]] == ["Divine Prepared Spells"]
    assert section["text"] == before + after


def test_abilities_around_a_list_keep_their_order_and_one_gap():
    # The Hemoprophet (Monsters 1735)
    before = (
        "A witch.<br/><br/><b>Slurp</b> <b>Trigger</b> A creature bleeds; "
        "<b>Effect</b> She gains Blood Points equal to the damage dealt."
    )
    after = "<br/><br/><b>Prophecy in Red</b> She can't Cast a Spell without blood."
    section = _sidebar(f"{before}<br/><br/> {DIVINE}{after}")
    assert section["text"] == before + after
    assert [b["name"] for b in section["spells"]] == ["Divine Prepared Spells"]
    assert section["sections"] == []


@pytest.mark.parametrize(
    "label",
    [
        "<b>Slurp</b>: She drinks.<br/><br/>",
        "<b>Slurp</b>: She drinks.<hr/>",
        "<b>Slurp</b>: She drinks. <b>Effect</b> More.<br/>",
        "<b>Slurp</b> She drinks: a lot.<br/>",
        "<b>Slurp</b><br/>She drinks.<br/>",
    ],
)
def test_a_label_with_no_list_in_its_paragraph_is_not_an_owner(label):
    section = _sidebar(f"x<br/>{label}{DIVINE}")
    assert section["sections"] == []
    assert section["spells"] and "<b>Slurp</b>" in section["text"]


def _owners(html):
    return split_owned_lists(BeautifulSoup(html, "html.parser"))


def test_a_space_inside_a_headings_bold_does_not_hide_it():
    assert [name for name, _ in _owners("<b>Young</b><br/><b>Rituals </b> DC 25")] == ["Young"]
    assert _owners(f"<b>Rituals </b><br/>{ARCANE}") == []


@pytest.mark.parametrize(
    ("prose", "text"),
    [
        (": a.<br/>b.<br/>", " a.<br/>b.<br/>"),
        (": a.<br/><i>b</i><br/>", " a.<br/><i>b</i><br/>"),
        (" : a.<br/>", " a.<br/>"),
    ],
)
def test_an_owners_prose_may_hold_single_breaks(prose, text):
    [(name, soup)] = _owners(f"<b>Divine</b>{prose}{DIVINE}")
    assert (name, str(soup)) == ("Divine", text + DIVINE)


@pytest.mark.parametrize(
    "html",
    [
        f"{DIVINE}<br/><br/><b>Slurp</b>: She drinks.",
        f"<p><b>Young</b><br/>{ARCANE}</p>",
        *(
            f"<b>Slurp</b>: a<{tag}></{tag}>{ARCANE}"
            for tag in ("p", "div", "ul", "table", "h2", "h3")
        ),
    ],
)
def test_no_owner_without_a_list_of_its_own_beside_it(html):
    assert _owners(html) == []


@pytest.mark.parametrize("label", ["<b> </b>", "<b>Young:</b>"])
def test_an_owner_needs_a_plain_name(label):
    with pytest.raises(AssertionError, match="not an owner's name"):
        _sidebar(f"x<br/>{label}<br/>{ARCANE}")


@pytest.mark.parametrize(
    "prose", [", the weaker.<br/>", ": Weak.<br/><br/>More.<br/>", "<br/>They cast.<br/>"]
)
def test_two_lists_whose_owners_were_missed_fail(prose):
    with pytest.raises(AssertionError, match="owners missed"):
        _sidebar(f"x<br/><b>Young</b>{prose}{ARCANE}<br/><br/><b>Adult</b>{prose}{ARCANE}")


def test_an_owner_with_a_second_owners_list_fails():
    with pytest.raises(AssertionError, match="owners missed"):
        _sidebar(f"x<br/><b>Young</b><br/>{ARCANE}<br/><br/>The adult.<br/>{ARCANE}")


@pytest.mark.parametrize(
    "html",
    [
        f"<i><b>Slurp</b></i> x<br/><b>Young</b><br/>{ARCANE}",
        f"x<br/><b>Young</b><br/>{ARCANE}<br/><br/>y <i><b>Slurp</b></i>",
    ],
)
def test_a_label_inside_another_tag_beside_an_owner_fails(html):
    with pytest.raises(AssertionError, match="a label"):
        _sidebar(html)


def test_every_section_and_subsection_is_read():
    def section(sections=()):
        return {"type": "section", "name": "S", "text": ARCANE, "sections": list(sections)}

    struct = {"sections": [section(), section([section(), section()])]}
    sidebar_spells_pass(struct)
    first, last = struct["sections"]
    assert all(s["spells"] and s["text"] == "" for s in [first, last, *last["sections"]])


def test_an_owners_text_keeps_one_gap_where_its_list_was():
    section = _sidebar(f"x<br/><b>Young</b>: Before.<br/>{ARCANE}<br/><br/>After.")
    [young] = section["sections"]
    assert young["text"] == "Before.<br/><br/>After."


def test_owners_come_before_the_subsections_already_there():
    inner = {"type": "section", "name": "Inner", "text": "Prose.", "sections": []}
    section = _sidebar(f"x<br/><b>Young</b><br/>{ARCANE}", [inner])
    assert [s["name"] for s in section["sections"]] == ["Young", "Inner"]


@pytest.mark.parametrize(
    "text",
    [
        f"<b>Trigger</b> A thing.<br/><b>Young</b><br/>{ARCANE}",
        f"<b>Young</b><br/>{ARCANE}<br/><b>Bite</b> Jaws.",
        f"{DIVINE}<br/><b>Young</b><br/>{ARCANE}",
    ],
)
def test_a_label_that_is_no_owner_beside_an_owner_fails(text):
    with pytest.raises(AssertionError, match="label"):
        _sidebar(text)


@pytest.mark.parametrize(
    "text",
    [
        "<b>Divine Innate Spells</b> DC 37; Constant (8th) <i>haste</i>",  # Taljjae (Monsters 1740)
        "<b>Primal Innate Spells</b> 4th <i>darkness</i>; 3rd <i>slow</i>",  # Kasesh (Monsters 2409)
        "<b>Primal Rituals</b> (5th) <i>commune</i>",
        "<b>Witch Hexes</b> Cantrips <i>evil eye</i>",
        "<ul><li><b>Divine Innate Spells</b> DC 20; <b>1st</b> <i>fear</i></li></ul>",
    ],
)
def test_a_list_whose_ranks_are_not_bold_fails(text):
    with pytest.raises(AssertionError, match="a spell list with no block"):
        _sidebar(text)


@pytest.mark.parametrize(
    "text",
    [
        "<b>Divine Innate Spells</b> The nosferatu can cast 4th-rank spells.",
        "<b>Additional Spells</b> <i>phantom pain</i>",  # Brainchild
        "<b>Cleric Spells</b> 1st: <i>magic missile</i>, 3rd: <i>haste</i>",  # Lorthact
        "<b>Arcane Spells</b> 4th-rank spells are the strongest it casts.",
        "<b>Trigger</b> DC 20 or more.",
    ],
)
def test_a_heading_followed_by_prose_or_a_deity_list_is_fine(text):
    assert _sidebar(text)["text"] == text


def test_a_sidebar_with_no_list_is_untouched():
    text = "<b>Divine Spells</b> They cast spells.<br/>"
    assert _sidebar(text)["text"] == text


def test_additional_is_in_the_name_and_not_the_type():
    # Aspect's Agony (Monsters 3748)
    text = "<b>Additional Divine Innate Spells</b> <b>8th</b> <i>slow</i>"
    [block] = _sidebar(text)["spells"]
    assert block["name"] == "Additional Divine Innate Spells"
    assert (block["spell_tradition"], block["spell_type"]) == ("Divine", "Innate Spells")


def test_the_schema_allows_spells_on_a_section():
    section = _sidebar(f"x<br/><b>Young</b><br/>{ARCANE}")
    schema = {"definitions": SCHEMA["definitions"], "$ref": "#/definitions/section"}
    jsonschema.validate(section, schema)
    spells = SCHEMA["definitions"]["section"]["properties"]["spells"]
    assert spells["items"] == {"$ref": "#/definitions/spells"}
