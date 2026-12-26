"""A spell list leaves the text it was printed in and becomes a block (PFSRD2-Parser-dxep.1)."""

import pytest
from bs4 import BeautifulSoup

import universal.spells as spells
from pfsrd2.monster_family import _extract_section_abilities
from pfsrd2.spell_slot import parse_spell_entries
from universal.spells import _parse_spell, check_lists_left_text, take_spell_blocks

SPELL = '<i><a href="Spells.aspx?ID=1" game-obj="Spells" aonid="1">{}</a></i>'
FIRE, FEAR, GEAS = (SPELL.format(n) for n in ("fireball", "fear", "geas"))
LIST = f"<b>Divine Prepared Spells</b> DC 28, attack +20; <b>3rd</b> {FIRE}; <b>1st</b> {FEAR}"


def _take(html, **kwargs):
    bs = BeautifulSoup(html, "html.parser")
    return take_spell_blocks(bs, **kwargs), str(bs)


def _section(text, name="Young", aonid=None):
    section = {"name": name, "text": text, "sections": []}
    _extract_section_abilities({"sections": [section]}, aonid)
    return section


def test_a_section_that_is_only_a_list_has_no_text_left():
    section = _section(LIST)
    assert "text" not in section
    [block] = section["spells"]
    assert block["name"] == "Divine Prepared Spells"
    assert [x["level"] for x in block["spell_list"]] == [3, 1]


def test_the_intro_stays_and_the_break_before_the_list_goes():
    assert _section(f"Some cast these.<br/><br/>{LIST}")["text"] == "Some cast these."


def test_an_ability_after_the_list_stays_in_the_text_and_is_an_ability():
    section = _section(f"{LIST}<br/><b>Bite</b> Jaws.")
    assert section["text"] == "<b>Bite</b> Jaws."
    assert [a["name"] for a in section["abilities"]] == ["Bite"]


@pytest.mark.parametrize(
    "after", ["<hr/><b>Understudy</b> It casts.", "<br/>It casts once.", "<p>It casts once.</p>"]
)
def test_prose_after_the_list_stays(after):
    # The Grandmother (Monsters 1740) prints a rule and an ability after its list
    [block], left = _take(LIST + after)
    assert left == after
    assert [s["name"] for x in block["spell_list"] for s in x["spells"]] == ["fireball", "fear"]


def test_prose_on_the_lists_own_line_fails():
    for prose in (". It casts once.", " (at will) It casts once."):
        with pytest.raises(AssertionError):
            _take(LIST + prose)


def test_a_list_goes_on_past_a_break_before_a_rank():
    [block], left = _take(
        f"<b>Divine Prepared Spells</b> DC 28; <b>3rd</b> {FIRE};<br/><b>1st</b> {FEAR}"
    )
    assert len(block["spell_list"]) == 2 and left == ""


def test_rituals_are_their_own_block_named_as_printed():
    # Sky Dragon (MonsterFamilies 650)
    (prepared, rituals), left = _take(f"{LIST}; <b>Rituals</b> DC 30; {GEAS}")
    assert left == ""
    assert prepared["saving_throw"]["dc"] == 28 and rituals["saving_throw"]["dc"] == 30
    assert rituals["name"] == rituals["spell_type"] == "Rituals"
    assert "spell_tradition" not in rituals
    [ritual_list] = rituals["spell_list"]
    assert not {"level", "level_text"} & set(ritual_list)
    assert [s["name"] for s in ritual_list["spells"]] == ["geas"]


@pytest.mark.parametrize(
    "name", ["Divine Prepared Spells", "Prepared Primal Spells", "Primal Rituals", "Envy Spells"]
)
def test_a_block_is_named_as_the_bold_text_prints_it(name):
    [block], _ = _take(f"<b>{name}</b> DC 28; <b>3rd</b> {FIRE}")
    assert block["name"] == name


def test_a_ritual_dc_with_no_ritual_fails_unless_the_page_is_known_for_it():
    html = f"{LIST}; <b>Rituals</b> DC 44"
    with pytest.raises(AssertionError):
        _take(html)
    (_, rituals), left = _take(html, no_ritual=True)
    assert rituals["saving_throw"]["dc"] == 44 and "spell_list" not in rituals
    assert left == ""


def test_a_known_page_that_gains_its_ritual_fails():
    with pytest.raises(AssertionError):
        _take(f"{LIST}; <b>Rituals</b> DC 44; {GEAS}", no_ritual=True)


@pytest.mark.parametrize("word", ["As", "as"])
def test_a_note_keeps_its_as(word):
    [block], _ = _take(
        f"<b>Arcane Prepared Spells</b> DC 30; {word} young dragon, plus <b>5th</b> {FIRE}"
    )
    assert block["notes"] == [f"{word} young dragon"]


def test_prose_about_spells_is_not_a_list():
    html = "<b>Divine Spells</b> The creature can cast spells it knows."
    assert _take(html) == ([], html)


def _drop_last_spell(block):
    block["spell_list"][-1]["spells"].pop()


def _drop_a_link(block):
    block["spell_list"][0]["spells"][0]["links"] = []


def _drop_the_attack(block):
    del block["spell_attack"]


def _drop_the_dc(block):
    del block["saving_throw"]


def _drop_the_notes(block):
    del block["notes"]


@pytest.mark.parametrize(
    "drop", [_drop_last_spell, _drop_a_link, _drop_the_attack, _drop_the_dc, _drop_the_notes]
)
def test_anything_missing_from_the_block_fails(monkeypatch, drop):
    parse = spells.parse_spell_block

    def lossy(*args, **kwargs):
        block = parse(*args, **kwargs)
        drop(block)
        return block

    html = LIST.replace("<b>3rd", "As young dragon, plus <b>3rd")
    _take(html)
    monkeypatch.setattr(spells, "parse_spell_block", lossy)
    with pytest.raises(AssertionError, match="not in the block"):
        _take(html)


BOSUN = LIST.replace("DC 28", "DC 24 (DC 18 bosun)")


def test_the_bosuns_list_stays_in_the_text_too():
    section = _section(BOSUN, "Shipboard Spells", 196)
    assert section["text"] == BOSUN and section["spells"]


@pytest.mark.parametrize("text, name", [(LIST, "Shipboard Spells"), (BOSUN, "Renamed")])
def test_the_bosun_exception_fails_once_the_page_changes(text, name):
    with pytest.raises(AssertionError, match="_LIST_STAYS"):
        _section(text, name, 196)


def test_a_list_still_in_its_own_or_a_parents_text_fails():
    block = {"name": "Divine Prepared Spells"}
    child = {"name": "Young", "text": "Prose.", "spells": [block]}
    check_lists_left_text([{"name": "Top", "text": "Prose.", "sections": [child]}])
    with pytest.raises(AssertionError, match="still in the text"):
        check_lists_left_text([{"name": "Top", "text": LIST, "sections": [child]}])
    with pytest.raises(AssertionError, match="still in the text"):
        check_lists_left_text([{**child, "text": LIST}])


@pytest.mark.parametrize(
    "html",
    ["<i>shield</i><b>Constant</b>", "<i>web</i> x2) <i>haste</i>", "<i>web</i> (x2"],
)
def test_a_glued_label_or_stray_paren_is_not_a_spell(html):
    with pytest.raises(AssertionError):
        _parse_spell(html)


def test_constantine_is_a_name():
    assert _parse_spell("<i>Constantine's shield</i>")["name"] == "Constantine's shield"


def test_a_number_with_the_s_of_cantrips_fails():
    assert parse_spell_entries("* **1st** fear")
    with pytest.raises(AssertionError, match="Not a rank"):
        parse_spell_entries("* **1s** fear")
