"""Parser forms a printed book uses and AoN never does (pfsrd2-48e).

Each branch is reachable only from book-converted HTML: AoN always links a
skill, ranks a ritual or constant spell, leads an aura with its stats, and
prints Resistances before Weaknesses.
"""

from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from pfsrd2.creatures import _process_irw, process_skills
from pfsrd2.trait import trait_parse
from universal.ability import _handle_aura
from universal.spells import _parse_spell_list
from universal.universal import corpus_pass


def test_an_unlinked_skill_keeps_its_printed_name_and_value():
    line = '<a aonid="15" game-obj="Skills">Stealth</a> +12, <i data-unlinked>Sense Motive</i> +24'
    skills = process_skills(("Skills", line, None, None))
    assert [(s["name"], s["value"], "link" in s) for s in skills] == [
        ("Stealth", 12, True),
        ("Sense Motive", 24, False),
    ]


def test_a_linked_skill_is_unchanged():
    (skill,) = process_skills(
        ("Skills", '<a aonid="3" game-obj="Skills">Athletics</a> +19', None, None)
    )
    assert skill["link"]["aonid"] == 3


def test_an_alignment_trait_without_a_link_parses():
    span = BeautifulSoup('<span class="traitalignment" data-unlinked>CE</span>', "html.parser").span
    trait = trait_parse(span)
    assert trait["name"] == "Chaotic Evil"
    assert "link" not in trait


def test_a_ritual_list_without_a_rank_leaves_level_unset():
    section = {"name": "Divine Rituals"}
    spell_list = _parse_spell_list(section, "<i>geas</i>")
    assert "level" not in spell_list
    assert [s["name"] for s in spell_list["spells"]] == ["geas"]


def test_a_constant_spell_without_a_rank_leaves_level_unset():
    spell_list = _parse_spell_list(
        {"name": "Primal Innate Spells"}, "<b>Constant</b> <i>speak with plants</i>"
    )
    assert spell_list["constant"] is True
    assert "level" not in spell_list


def test_an_at_will_list_keeps_its_printed_label():
    spell_list = _parse_spell_list({"name": "Arcane Innate Spells"}, "<b>At Will</b> <i>charm</i>")
    assert spell_list["level_text"] == "At Will"
    assert "level" not in spell_list


def test_a_ranked_list_still_needs_a_parseable_rank():
    spell_list = _parse_spell_list({"name": "Divine Innate Spells"}, "<b>3rd</b> <i>paralyze</i>")
    assert spell_list["level"] == 3


def _aura(text):
    return {"name": "X", "text": text, "traits": [{"name": "aura"}]}


def test_a_cross_reference_aura_keeps_its_text():
    ability = _aura("As horned archon, but DC 23.")
    _handle_aura(ability)
    assert ability["text"] == "As horned archon, but DC 23."
    assert "range" not in ability


def test_a_prose_aura_keeps_its_text():
    text = "A kraken reshapes the weather within 2 miles of it. More."
    ability = _aura(text)
    _handle_aura(ability)
    assert ability["text"] == text
    assert "range" not in ability


def test_a_stats_aura_is_still_parsed():
    ability = _aura("30 feet. Enemies are frightened.")
    _handle_aura(ability)
    assert ability["range"]["range"] == 30
    assert ability["text"] == "Enemies are frightened."


def test_weaknesses_before_resistances_are_both_kept():
    defense = [
        ("Weaknesses", "cold iron 10", None, None),
        ("Resistances", "fire 5", None, None),
        ("AC", "22", None, None),
    ]
    hp = {}
    _process_irw(hp, defense)
    assert [w["name"] for w in hp["weaknesses"]] == ["cold iron"]
    assert [r["name"] for r in hp["resistances"]] == ["fire"]
    assert defense == [("AC", "22", None, None)]


def test_a_corpus_block_cites_the_book_instead_of_an_aonid():
    struct = {"aonid": 1}
    citation = {"book": "PZO2102", "page": 12, "printing": "c33"}
    corpus_pass(struct, SimpleNamespace(corpus=citation))
    assert struct == {"corpus": citation}


def test_an_aon_page_keeps_its_aonid():
    struct = {"aonid": 1}
    corpus_pass(struct, SimpleNamespace())
    assert struct == {"aonid": 1}


def test_an_aon_skill_that_lost_its_link_still_fails():
    with pytest.raises(AssertionError):
        process_skills(("Skills", "Sense Motive +24", None, None))


def test_an_aon_alignment_trait_that_lost_its_link_still_fails():
    span = BeautifulSoup('<span class="traitalignment">CE</span>', "html.parser").span
    with pytest.raises(AssertionError):
        trait_parse(span)


def test_a_ritual_list_without_a_rank_keeps_its_dc():
    section = {"name": "Divine Rituals"}
    spell_list = _parse_spell_list(section, "DC 32; <i>geas</i>")
    assert section["saving_throw"]["dc"] == 32
    assert [s["name"] for s in spell_list["spells"]] == ["geas"]


def test_a_defense_line_printed_twice_fails():
    defense = [("Resistances", "fire 5", None, None), ("Resistances", "cold 5", None, None)]
    with pytest.raises(AssertionError):
        _process_irw({}, defense)


@pytest.mark.parametrize(
    "text", ["An aura of dread rolls out from it.", "The air around it chills."]
)
def test_prose_auras_with_an_or_the_keep_their_text(text):
    ability = _aura(text)
    _handle_aura(ability)
    assert ability["text"] == text
    assert "range" not in ability


def test_a_plain_italic_skill_is_not_taken_for_unlinked():
    with pytest.raises(AssertionError):
        process_skills(("Skills", "<i>Sense Motive</i> +24", None, None))
