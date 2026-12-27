"""A spell list leaves the text it was printed in and becomes a block (PFSRD2-Parser-dxep.1)."""

from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

import pfsrd2.monster_family as monster_family
import universal.spells as spells
from pfsrd2.monster_family import _extract_section_abilities, _grant_section_change
from pfsrd2.spell_slot import parse_spell_entries
from universal.spells import (
    _parse_spell,
    check_lists_left_text,
    parse_spell_block,
    take_spell_blocks,
)

SPELL = '<i><a href="Spells.aspx?ID=1" game-obj="Spells" aonid="1">{}</a></i>'
FIRE, FEAR, GEAS = (SPELL.format(n) for n in ("fireball", "fear", "geas"))
LIST = f"<b>Divine Prepared Spells</b> DC 28, attack +20; <b>3rd</b> {FIRE}; <b>1st</b> {FEAR}"


def _take(html, **kwargs):
    bs = BeautifulSoup(html, "html.parser")
    return take_spell_blocks(bs, **kwargs), str(bs)


def _section(text, name="Young", aonid=None):
    section = {"name": name, "text": text, "sections": []}
    _extract_section_abilities({"sections": [section], "aonid": aonid})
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
    "after",
    ["<hr/><b>Understudy</b> It casts.", "<br/>It casts once."]
    + [f"<{tag}>It casts once.</{tag}>" for tag in ("p", "div", "ul", "table", "h2", "h3")],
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


BROKEN = f"<b>Divine Prepared Spells</b> DC 28; <b>3rd</b> {FIRE};<br/>"


@pytest.mark.parametrize("rank", ["1st", "(2nd)", "Cantrips (1st)", "Constant", "At Will"])
def test_a_list_goes_on_past_a_break_before_a_rank(rank):
    [block], left = _take(f"{BROKEN}<b>{rank}</b> {FEAR}")
    assert len(block["spell_list"]) == 2 and left == ""


@pytest.mark.parametrize(
    "rank",
    ["2nd", "<strong>2nd</strong>", "<b>Cantrip (3rd)</b>", "Constant", "<p>1st</p>", "(2nd)"],
)
def test_a_list_cut_short_at_a_misprinted_rank_fails(rank):
    with pytest.raises(AssertionError, match="the list goes on"):
        _take(f"{BROKEN}{rank} {FEAR}")


@pytest.mark.parametrize(
    "tail",
    [
        f",<br/>{FEAR}",
        f"<br/>{FEAR}",
        f"<br/>, {FEAR}",
        f"<br/>; {FEAR}",
        ",<br/>fear",
        "<br/><a>fear</a>",
        "<br/><u><a>fear</a></u>",
    ],
)
def test_a_list_cut_short_at_a_break_before_a_spell_fails(tail):
    with pytest.raises(AssertionError, match="the list goes on"):
        _take(f"<b>Divine Prepared Spells</b> DC 28; <b>3rd</b> {FIRE}{tail}")


def test_an_ability_that_opens_with_a_level_is_not_a_rank():
    [_], left = _take(f"{LIST}<br/>1st-level creatures flee.")
    assert left == "<br/>1st-level creatures flee."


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


def test_a_known_page_that_loses_its_lists_fails():
    with pytest.raises(AssertionError, match="drop the page"):
        _take("Prose.", no_ritual=True)


@pytest.mark.parametrize("word", ["As", "as"])
def test_a_note_keeps_its_as(word):
    [block], _ = _take(
        f"<b>Arcane Prepared Spells</b> DC 30; {word} young dragon, plus <b>5th</b> {FIRE}"
    )
    assert block["notes"] == [f"{word} young dragon"]


def test_only_the_known_section_may_print_a_ritual_dc_with_no_ritual():
    html = f"{LIST}; <b>Rituals</b> DC 44"
    assert len(_section(html, "Sky Archdragon", 650)["spells"]) == 2
    for name, aonid in (("Sky Archdragon", 229), ("Adult Sky Dragon", 650)):
        with pytest.raises(AssertionError):
            _section(html, name, aonid)
    with pytest.raises(AssertionError, match="_NO_RITUAL"):
        _section(LIST, "Sky Archdragon", 650)


@pytest.mark.parametrize(
    "html",
    [
        "<b>Divine Spells</b> The creature can cast spells it knows.",
        "<b>Primal Rituals</b> The creature knows rituals.",
        "<b>Primal Rituals</b> The creature knows rituals, DC 30 to learn.",
        "<b>Divine Spells</b> 1st: fear",
    ],
)
def test_prose_about_spells_is_not_a_list(html):
    assert _take(html) == ([], html)
    assert _section(html)["text"] == html


def test_rituals_with_a_tradition_are_a_block():
    [block], left = _take(f"<b>Primal Rituals</b> DC 30; {GEAS}")
    assert block["name"] == "Primal Rituals" and left == ""


@pytest.mark.parametrize(
    "heading",
    [
        "<i><b>Arcane Innate Spells</b></i>",
        "<strong>Arcane Innate Spells</strong>",
        "<b>Arcane Innate Spells:</b>",
        "<b>Primal Rituals</b>",
        "<b>Alchemist Formulas</b>",
        "<b>Witch Hexes</b>",
        "<b>Hex Cantrips</b>",
    ],
)
def test_a_list_under_an_unread_heading_fails(heading):
    with pytest.raises(AssertionError, match="a spell list with no block"):
        _section(f"<b>Bite</b> Jaws.<br/>{heading} 3rd {FEAR}")


@pytest.mark.parametrize(
    "html",
    [
        f"<b>Divine Spells DC</b> 29; 3rd {FEAR}",
        f"<b>Divine Rituals DC</b> 29; {GEAS}",
        f"<b>Divine Spells</b> DC varies; <strong>3rd</strong> {FEAR}",
        f"<b>Divine Spells</b> At Will {FEAR}",
        f"<b>Primal Rituals</b> DC varies; {GEAS}",
        f"<div><b>Divine Spells</b> DC 28; <b>3rd</b> {FEAR}</div>",
    ],
)
def test_a_list_with_an_unread_start_fails(html):
    with pytest.raises(AssertionError, match="a spell list with no block"):
        _section(html)


@pytest.mark.parametrize(
    "label", ["3rd", "<strong>3rd</strong>", "<i><b>3rd</b></i>", "<b>Cantrip (3rd)</b>"]
)
@pytest.mark.parametrize("header", [" DC 20; ", " ", " — ", " – ", " - ", ", ", "; ", ": "])
def test_a_list_with_a_misprinted_first_rank_fails(header, label):
    with pytest.raises(AssertionError, match="a spell list with no block"):
        _section(f"<b>Arcane Innate Spells</b>{header}{label} {FEAR}")


@pytest.mark.parametrize(
    "html",
    [
        f"<b>Arcane Prepared Spells</b> DC 30; <b>3rd</b><br/>{FEAR}",
        f"<b>Arcane Prepared Spells</b> DC 30; <b>3rd</b>; <b>2nd</b> {FEAR}",
        "<b>Rituals</b> DC 30; as young dragon",
    ],
)
def test_a_rank_with_no_spell_fails(html):
    with pytest.raises(AssertionError):
        _take(html)


def test_a_section_with_no_list_keeps_its_text_as_it_is():
    text = "<br/><b>Bite</b> Jaws.<br>"
    assert _section(text)["text"] == text


def test_the_page_id_is_set_before_the_lists_are_taken(monkeypatch):
    class Reached(Exception):
        pass

    def extract(struct):
        raise Reached(struct.get("aonid"))

    for name in (
        "parse_universal",
        "entity_pass",
        "handle_alternate_link",
        "_extract_image",
        "restructure_monster_family_pass",
        "monster_family_struct_pass",
        "_strip_empty_text",
        "source_pass",
        "_extract_creation_changes",
    ):
        monkeypatch.setattr(monster_family, name, lambda *_, **__: {})
    monkeypatch.setattr(monster_family, "_extract_section_abilities", extract)
    with pytest.raises(Reached, match="^196$"):
        monster_family._parse_monster_family(
            "MonsterFamilies.aspx.ID_196.html", SimpleNamespace(stdout=True)
        )


FULL = (
    f"<b>Divine Innate Spells</b> DC 28, spell attack varies, 2 Focus Points; "
    f"<b>Cantrips (3rd)</b> {FIRE}; <b>Constant (1st)</b> {FEAR} (at will)"
)


@pytest.mark.parametrize("field", ["focus_points", "spell_attack_text"])
def test_a_missing_header_field_fails(monkeypatch, field):
    _fails_without(monkeypatch, FULL, lambda block: block.pop(field))


@pytest.mark.parametrize("i, field", [(0, "cantrips"), (1, "constant")])
def test_a_missing_list_label_fails(monkeypatch, i, field):
    _fails_without(monkeypatch, FULL, lambda block: block["spell_list"][i].pop(field))


def test_a_missing_spell_note_fails(monkeypatch):
    _fails_without(
        monkeypatch, FULL, lambda block: block["spell_list"][1]["spells"][0].pop("count_text")
    )


def test_one_of_two_equal_notes_missing_fails(monkeypatch):
    html = f"<b>Divine Innate Spells</b> DC 28; <b>3rd</b> {FIRE} (x2), {FEAR} (x2)"
    _fails_without(
        monkeypatch, html, lambda block: block["spell_list"][0]["spells"][1].pop("count_text")
    )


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
    _fails_without(monkeypatch, LIST.replace("<b>3rd", "As young dragon, plus <b>3rd"), drop)


def _fails_without(monkeypatch, html, drop):
    parse = spells.parse_spell_block

    def lossy(*args, **kwargs):
        block = parse(*args, **kwargs)
        drop(block)
        return block

    _take(html)
    monkeypatch.setattr(spells, "parse_spell_block", lossy)
    with pytest.raises(AssertionError, match="not in the block"):
        _take(html)


def test_a_link_in_the_heading_fails():
    with pytest.raises(AssertionError, match="a link is not in the block"):
        _take(f"<b><a>Divine Spells</a></b> DC 28; <b>3rd</b> {FEAR}")


def test_a_bold_with_an_attribute_is_a_heading():
    assert _section(LIST.replace("<b>", '<b class="x">'))["spells"]


BOSUN = LIST.replace("DC 28", "DC 24 (DC 18 bosun)")


def test_the_bosuns_list_stays_in_the_text_too():
    section = _section(BOSUN, "Shipboard Spells", 196)
    assert section["text"] == BOSUN and section["spells"]


@pytest.mark.parametrize(
    "text, name",
    [(LIST, "Shipboard Spells"), (BOSUN, "Renamed"), ("No list now.", "Shipboard Spells")],
)
def test_the_bosun_exception_fails_once_the_page_changes(text, name):
    with pytest.raises(AssertionError, match="_LIST_STAYS"):
        _section(text, name, 196)


def test_a_list_still_in_its_own_or_a_parents_text_fails():
    block = {"name": "Divine Prepared Spells"}
    heading = "<b>Divine Prepared Spells</b> are its best."
    child = {"name": "Young", "text": "Prose.", "spells": [block]}
    check_lists_left_text([{"name": "Top", "text": "Prose.", "sections": [child]}])
    with pytest.raises(AssertionError, match="still in the text"):
        check_lists_left_text([{"name": "Top", "text": heading, "sections": [child]}])
    with pytest.raises(AssertionError, match="still in the text"):
        check_lists_left_text([{**child, "text": heading}])
    with pytest.raises(AssertionError, match="still in the text"):
        check_lists_left_text([{**child, "text": "<b>Divine Prepared Spells DC</b> are its best."}])


def test_only_the_named_section_may_keep_its_list():
    kept = {
        "name": "Shipboard Spells",
        "text": LIST,
        "spells": [{"name": "Divine Prepared Spells"}],
    }
    stays = {"Shipboard Spells"}
    check_lists_left_text([{"name": "Top", "text": "Prose.", "sections": [kept]}], stays)
    with pytest.raises(AssertionError):
        check_lists_left_text([kept, {**kept, "name": "Other"}], stays)


def test_a_familys_own_text_is_checked_for_a_childs_list():
    child = {"name": "Young", "text": LIST}
    top = {
        "name": "Top",
        "text": "<b>Divine Prepared Spells</b> are below.",
        "sections": [child],
    }
    with pytest.raises(AssertionError, match="still in the text"):
        _extract_section_abilities({"sections": [top]})


def test_a_section_left_with_no_text_grants_nothing():
    changes = [{"text": "Change."}]
    assert not _grant_section_change("Ghost", {"name": "Young"}, {"changes": [{}]}, changes, True)
    assert changes == [{"text": "Change."}]


@pytest.mark.parametrize(
    "html",
    [
        "<i>shield</i><b>Constant</b>",
        "<i>web</i> x2) <i>haste</i>",
        "<i>web</i> (x2",
        "<i>web)</i> (x2",
    ],
)
def test_a_glued_label_or_stray_paren_is_not_a_spell(html):
    with pytest.raises(AssertionError):
        _parse_spell(html)


def test_constantine_is_a_name():
    assert _parse_spell("<i>Constantine's shield</i>")["name"] == "Constantine's shield"


def test_a_number_with_the_s_of_cantrips_fails():
    assert parse_spell_entries("<li><b>1st</b> fear</li>", {})
    for bad in ("<li><b>1s</b> fear</li>", "<li>1s fear</li>"):
        with pytest.raises(AssertionError, match="Not a rank"):
            parse_spell_entries(f"<li><b>1st</b> bane</li>{bad}", {})


def test_a_rituals_heading_keeps_its_tradition_out_of_the_type():
    [block], _ = _take(f"<b>Primal Rituals</b> DC 30; <b>1st</b> {GEAS}")
    assert block["spell_type"] == "Rituals"


def test_a_list_still_in_a_grandparents_text_fails():
    child = {"name": "Young", "text": "Prose.", "spells": [{"name": "Divine Prepared Spells"}]}
    mid = {"name": "Mid", "text": "Prose.", "sections": [child]}
    top = {"name": "Top", "text": "<b> Divine Prepared Spells </b> are its best."}
    with pytest.raises(AssertionError, match="still in the text"):
        check_lists_left_text([{**top, "sections": [mid]}])


def test_an_ability_beside_a_table_is_read_and_one_inside_it_is_not():
    [bite] = _section("<b>Bite</b> Jaws.<table><tr><td>x</td></tr></table>")["abilities"]
    assert bite["name"] == "Bite"
    assert "abilities" not in _section("<table><tr><td><b>Bite</b> Jaws.</td></tr></table>")


def test_a_section_with_no_text_is_left_alone():
    section = {"name": "Young", "sections": []}
    _extract_section_abilities({"sections": [section]})
    assert section == {"name": "Young", "sections": []}


def test_a_bold_that_is_no_spell_heading_is_no_block():
    blocks, left = _take(f"<b>Innate Magic</b> It gains <b>1st</b> {FEAR}")
    assert blocks == [] and left.startswith("<b>Innate Magic</b> It gains <b>1st</b> <i>")


def test_two_lists_on_one_line_are_two_blocks():
    devotion = f"<b> Devotion Spells </b> DC 27, 1 Focus Point; <b> 3rd </b> {GEAS}"
    [first, second], left = _take(f"{LIST}; {devotion}")
    assert (first["name"], second["name"]) == ("Divine Prepared Spells", "Devotion Spells")
    assert second["focus_points"] == 1 and left == ""


def test_a_list_goes_on_past_a_break_before_a_spaced_rank():
    [block], left = _take(f"{BROKEN}<b> 1st </b> {FEAR}")
    assert len(block["spell_list"]) == 2 and left == ""


@pytest.mark.parametrize(
    "header, note",
    [
        ("attack +16 (+10 bosun)", "spell attack (+10 bosun)"),
        ("<i>only at night</i>", "only at night"),
        ("(only at night)", "only at night"),
        ("only at night (or dusk)", "only at night (or dusk)"),
    ],
)
def test_what_a_header_prints_besides_its_numbers_is_a_note(header, note):
    [block], _ = _take(f"<b>Divine Spells</b> DC 24, {header}; <b>3rd</b> {FEAR}")
    assert block["notes"] == [note]


@pytest.mark.parametrize("note", ["see the Focus rules", "see the focus rules"])
def test_a_number_label_in_a_header_note_fails(note):
    with pytest.raises(AssertionError, match="should not be in spell notes"):
        _take(f"<b>Divine Spells</b> DC 24, {note}; <b>3rd</b> {FEAR}")


@pytest.mark.parametrize("note", ["plus", "same as before, plus"])
def test_a_lost_plus_fails(monkeypatch, note):
    html = f"<b>Divine Spells</b> DC 24, {note}; <b>3rd</b> {FEAR}"
    _fails_without(monkeypatch, html, lambda block: block["notes"].remove("plus"))


def test_cantrips_with_no_rank_fail():
    with pytest.raises(AssertionError, match="Cantrips level not found"):
        _take(f"<b>Divine Spells</b> DC 24; <b>Cantrips</b> {FEAR}")


def test_a_list_ends_at_a_spaced_rituals_heading():
    blocks, left = _take(f"{LIST}; <b>Rituals </b> DC 30; {GEAS}")
    assert [b["name"] for b in blocks] == ["Divine Prepared Spells", "Rituals"] and left == ""


@pytest.mark.parametrize("gap", ["<br/>", "<br/> ", "<br/>\n"])
def test_a_break_between_ranks_is_not_in_the_next_name(gap):
    bs = BeautifulSoup(
        f"<b>Divine Innate Spells</b> DC 20; <b>1st</b> <i>bless</i>;{gap}<b>2nd</b> <i>heal</i>",
        "html.parser",
    )
    [block] = take_spell_blocks(bs)
    assert [s["name"] for r in block["spell_list"] for s in r["spells"]] == ["bless", "heal"]


RAISED = "DC 33; {}<b>6th</b> <i>slow</i>; <b>Cantrips (7th)</b>"


def test_cantrips_raised_from_another_list_may_print_no_spell():
    # Magma dragons (PZO90148 p. 80)
    text = RAISED.format("As young magma dragon, plus ")
    block = parse_spell_block("Primal Prepared Spells", text)
    assert block["notes"] == ["As young magma dragon"]
    slow, cantrips = block["spell_list"]
    assert cantrips["cantrips"] and cantrips["level"] == 7 and cantrips["spells"] == []


@pytest.mark.parametrize(
    "text",
    [
        "DC 20; <b>1st</b>",
        "DC 20; <b>1st</b> <i>fear</i>; <b>2nd</b>",
        RAISED.format(""),
        RAISED.format("As young magma dragon, plus ").replace("Cantrips (7th)", "5th"),
    ],
)
def test_a_creatures_own_block_fails_on_a_rank_with_no_spell(text):
    with pytest.raises(AssertionError, match="no spell"):
        parse_spell_block("Divine Innate Spells", text)
