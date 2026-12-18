"""pfsrd2-7ar: reference-block classes, cross-checks and corpus-only names.

Blocks here are invented; the pilot books are checked by test_corpus_pilot.py.
"""

import collections

import pytest

from pfsrd2.corpus_creatures import (
    _in_book_base,
    base_mismatch,
    corpus_name,
    reference_class,
    reference_row,
    write_review,
)
from pfsrd2.corpus_markdown import _section_rules


def _ref(*kinds, level=3):
    return {
        "name": "Bog Lurker",
        "adjustments": [{"kind": k, "name": k.capitalize()} for k in kinds],
        "base": {"name": "Lurker", "game-id": "base"},
        "printed": {"level": level},
    }


def _base(level=2, perception=8):
    return {
        "base": {
            "stat_block": {
                "creature_type": {"level": level},
                "senses": {"perception": {"value": perception}},
            }
        }
    }


HEAD = ["BOG LURKER CREATURE 3", "*Pathfinder Bestiary* 99"]


def test_corpus_name_drops_the_encounter_count_then_takes_the_ledger_singular():
    names = {"Bog Lurkers": "Bog Lurker"}
    assert corpus_name("Bog Lurkers (3)", names) == "Bog Lurker"
    assert corpus_name("Orc Brutes (2 OR 4)", {}) == "Orc Brutes"
    assert corpus_name("Hallod", names) == "Hallod"


def test_only_restated_initiative_or_perception_keeps_a_block_plain():
    assert reference_class(HEAD + ["**Initiative** Perception +10"], _ref()) == "plain"
    assert reference_class(HEAD + ["**Perception** +10"], _ref("elite")) == "adjustment"


def test_any_other_printed_line_makes_a_delta():
    for extra in ("**Items** longsword", "**Unarmed** These fight with claws.", "**Speed** fly 20"):
        lines = HEAD + ["**Initiative** Perception +10", extra]
        assert reference_class(lines, _ref("elite")) == "delta", extra


def _seen(perception):
    return HEAD + [f"**Initiative** Perception {perception:+d}"]


def test_cross_check_applies_elite_and_weak_to_the_base():
    assert base_mismatch(_seen(10), _ref("elite", level=3), _base()) == ""
    assert base_mismatch(_seen(6), _ref("weak", level=1), _base()) == ""
    assert base_mismatch(_seen(8), _ref(level=2), _base()) == ""
    # elite printed, but the numbers are the base's: a mismatch, not an override
    assert base_mismatch(_seen(8), _ref("elite", level=2), _base()) == (
        "level 2 vs base 2+1; Perception +8 vs base +8"
    )


def test_perception_is_read_in_each_printed_form():
    for line in ("**Perception** +9; darkvision", "**Initiative:** Perception +9, darkvision"):
        assert base_mismatch(HEAD + [line], _ref(level=2), _base()) == (
            "Perception +9 vs base +8"
        ), line
    # initiative by another skill is not a Perception value
    assert base_mismatch(HEAD + ["**Initiative** Stealth +12"], _ref(level=2), _base()) == ""


def test_a_value_stated_for_the_encounter_only_is_marked_situational():
    lines = HEAD + ["**Initiative** Perception +6 (+8 while not distracted)"]
    reason = base_mismatch(lines, _ref(level=2), _base())
    assert reason.startswith("situational: encounter state; ")
    assert "Perception +6 vs base +8" in reason


def test_a_template_is_sent_to_review_not_guessed():
    lines = HEAD + ["**Perception** +10"]
    assert (
        base_mismatch(lines, _ref("template"), _base()) == "template adjustment: not cross-checked"
    )


def test_rows_go_to_review_for_a_delta_or_a_mismatch_only():
    counts = collections.Counter()
    plain = _seen(8)
    assert reference_row("PZO1", "5", plain, _ref(level=2), _base(), counts) is None
    delta = plain + ["**Items** fragment of a pendant"]
    row = reference_row("PZO1", "5", delta, _ref(level=2), _base(), counts)
    assert row["class"] == "delta" and row["base"] == "base"
    assert row["printed"] == "**Initiative** Perception +8 / **Items** fragment of a pendant"
    assert counts == {"reference-plain": 1, "reference-delta": 1}


def test_an_unresolved_base_goes_to_review_whatever_its_class():
    counts = collections.Counter()
    ref = _ref(level=2)
    ref["base"] = {"name": "Lurker"}
    row = reference_row("PZO1", "5", _seen(8), ref, _base(), counts)
    assert row["class"] == "plain" and row["base"] == ""
    assert row["reason"] == "base unresolved: *Pathfinder Bestiary* 99"
    assert counts["reference-base-unresolved"] == 1


def test_an_in_book_page_reference_takes_the_books_own_block_whole():
    raw = {"name": "BOG LURKERS", "descriptor": "", "citations": [(None, [43])]}
    ref = {"base": {"name": "Lurkers"}, "adjustments": [{"kind": "template", "name": "Bog"}]}
    own = [{"name": "Bog Lurker", "game-id": "own"}]
    _in_book_base(ref, raw, own, {"Bog Lurkers": "Bog Lurker"})
    assert ref["base"] == {"name": "Bog Lurker", "game-id": "own"}
    assert ref["adjustments"] == []


def test_a_citation_of_another_book_is_not_taken_from_this_one():
    raw = {"name": "BOG LURKER", "descriptor": "", "citations": [("Pathfinder Bestiary", [99])]}
    ref = {"base": {"name": "Bog Lurker"}, "adjustments": []}
    _in_book_base(ref, raw, [{"name": "Bog Lurker", "game-id": "own"}], {})
    assert "game-id" not in ref["base"]


def test_section_rules_are_added_before_ac_and_speed_only_when_missing():
    counts = collections.Counter()
    lines = ["**Perception** +5", "**AC** 15", "**HP** 8", "**Speed** 35 feet"]
    assert _section_rules(lines, counts) == [
        "**Perception** +5",
        "---",
        "**AC** 15",
        "**HP** 8",
        "---",
        "**Speed** 35 feet",
    ]
    assert counts["section-rule-added"] == 2
    ruled = ["**Perception** +5", "---", "**AC** 15", "---", "**Speed** 35 feet"]
    assert _section_rules(ruled, counts) == ruled and counts["section-rule-added"] == 2


def test_the_review_file_is_a_tsv_with_a_header(tmp_path):
    path = tmp_path / "review.tsv"
    row = dict.fromkeys(
        ["book", "page", "name", "class", "base", "adjustments", "reason", "printed"], "x"
    )
    write_review(path, [row])
    head, line = path.read_text().splitlines()
    assert head.split("\t")[3] == "class" and line.count("\t") == 7


def test_a_ledger_trait_is_written_name_only_and_any_other_unknown_fails():
    from pfsrd2.corpus_markdown import _link_trait_list

    counts = collections.Counter()
    known = {"agile": 170}.get
    out = _link_trait_list("agile, improvised", known, {}, counts, {"improvised": "entry"})
    assert out == '<a href="Traits.aspx?ID=170">agile</a>, <i data-unlinked>improvised</i>'
    assert counts["entry"] == 1
    with pytest.raises(AssertionError, match="unknown trait: 'shoddy'"):
        _link_trait_list("shoddy", known, {}, counts, {"improvised": "entry"})


def test_a_name_only_trait_skips_the_trait_db():
    from pfsrd2.creatures import _creature_trait_pre_process
    from pfsrd2.trait import extract_starting_traits

    text, traits = extract_starting_traits("(<i data-unlinked>improvised</i>) rest")
    assert text == "rest"
    assert traits == [
        {"type": "stat_block_section", "subtype": "trait", "name": "improvised", "unlinked": True}
    ]
    assert _creature_trait_pre_process(traits[0], None, None) is True
    assert "unlinked" not in traits[0]  # the in-flight mark never reaches the output
