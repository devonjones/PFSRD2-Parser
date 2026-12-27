"""pfsrd2-7ar: reference-block classes, cross-checks and corpus-only names.

Blocks here are invented; the pilot books are checked by test_corpus_pilot.py.
"""

import collections
from types import SimpleNamespace

import pytest

from pfsrd2.corpus_creatures import (
    _aliased_ids,
    _in_book_base,
    base_mismatch,
    corpus_name,
    existing_match,
    ledger_unlinked_traits,
    reference_class,
    reference_row,
    review_kind,
    write_review,
)
from pfsrd2.corpus_markdown import (
    _link_ability_traits,
    _link_trait_list,
    _section_rules,
    statblock_html,
    titlecase,
)
from pfsrd2.creatures import _creature_trait_pre_process
from pfsrd2.trait import extract_starting_traits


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
        "level 2 vs 3 (base 2); Perception +8 vs base +8"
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


_RULED = (
    "**Perception** +5|**Str** +1|---|**AC** 15; **Fort** +5|**HP** 8|---"
    "|**Speed** 35 feet|**Melee** [one-action] jaws +8"
)


@pytest.mark.parametrize(
    "printed",
    [
        # above Str and HP (PZOPFS0106)
        "**Perception** +5|---|**Str** +1|**AC** 15; **Fort** +5|---|**HP** 8"
        "|**Speed** 35 feet|**Melee** [one-action] jaws +8",
        # above HP, for the rule at Speed (PZOPFS0104) or at AC (PZO90150)
        "**Perception** +5|**Str** +1|---|**AC** 15; **Fort** +5|---|**HP** 8"
        "|**Speed** 35 feet|**Melee** [one-action] jaws +8",
        "**Perception** +5|**Str** +1|**AC** 15; **Fort** +5|---|**HP** 8|---"
        "|**Speed** 35 feet|**Melee** [one-action] jaws +8",
        # above HP and Melee (PZOPF1001)
        "**Perception** +5|**Str** +1|**AC** 15; **Fort** +5|---|**HP** 8"
        "|**Speed** 35 feet|---|**Melee** [one-action] jaws +8",
        # above Str, for the rule at AC (PZOPFQ0006)
        "**Perception** +5|---|**Str** +1|**AC** 15; **Fort** +5|**HP** 8|---"
        "|**Speed** 35 feet|**Melee** [one-action] jaws +8",
    ],
)
def test_a_rule_printed_in_place_of_a_sections_is_dropped(printed):
    counts = collections.Counter()
    assert "|".join(_section_rules(printed.split("|"), counts)) == _RULED
    assert counts["section-rule-dropped"] == counts["section-rule-added"] > 0


@pytest.mark.parametrize(
    "printed, stays",
    [
        # the section's own rule is printed, so the other is one too many
        ("**Str** +1|---|**AC** 15|---|**HP** 8|---|**Speed** 35 feet", "---|**HP**"),
        ("---|**Str** +1|---|**AC** 15|**HP** 8|**Speed** 35 feet", "---|**Str**"),
        ("**AC** 15|**HP** 8|---|**Speed** 35 feet|---|**Melee** jaws", "---|**Melee**"),
        # Melee, but not straight after Speed
        ("**AC** 15|**HP** 8|**Speed** 35 feet|**Rend** x|---|**Melee** jaws", "---|**Melee**"),
        # only AC's rule is missing, and one above Melee can't stand for it
        ("**Str** +1|**AC** 15|---|**Speed** 35 feet|---|**Melee** jaws", "---|**Melee**"),
        # AC opens the lines, so it gets no rule
        ("**AC** 15|---|**HP** 8|---|**Speed** 35 feet", "**AC** 15|---|**HP** 8"),
        # any other place
        ("**Perception** +5|---|**Languages** Common|**AC** 15|**Speed** 35 feet", "---|**Lang"),
        ("**Str** +1|---|**Items** dagger|**AC** 15|**Speed** 35 feet", "---|**Items**"),
    ],
)
def test_a_rule_that_stands_for_no_missing_section_stays(printed, stays):
    counts = collections.Counter()
    ruled = "|".join(_section_rules(printed.split("|"), counts))
    assert stays in ruled and not ruled.startswith("---|**AC**")
    assert counts["section-rule-dropped"] == 0


@pytest.mark.parametrize(
    "usual, printed",
    [
        # a rule above Str, which would go below the attributes as an ability
        (
            "**Str** +1|**Coven** x|---|**AC** 15|**HP** 8",
            "---|**Str** +1|**Coven** x|**AC** 15|**HP** 8",
        ),
        # immunities after the saves, which go to the HP line
        (
            "**Str** +1|---|**AC** 15; **Will** +5; **Immunities** fire|**HP** 8",
            "**Str** +1|**AC** 15; **Will** +5; **Immunities** fire|---|**HP** 8",
        ),
    ],
)
def test_misplaced_rules_go_before_lines_are_moved(usual, printed):
    def convert(lines):
        block = f"MIRE LURKER CREATURE 3\n**Skills** Stealth +8|{lines}|---|**Speed** 25 feet"
        return statblock_html(block.replace("|", "\n"), "Book", 9, 10, "remastered", {}.get)

    assert convert(printed) == convert(usual)


def test_the_review_file_is_a_tsv_with_a_header(tmp_path):
    path = tmp_path / "review.tsv"
    row = dict.fromkeys(
        ["kind", "book", "page", "name", "class", "base", "adjustments", "reason", "printed"], "x"
    )
    write_review(path, [row])
    head, line = path.read_text().splitlines()
    assert head.split("\t")[:5] == ["kind", "book", "page", "name", "class"]
    assert line.count("\t") == head.count("\t")


def test_a_ledger_trait_is_written_name_only_and_any_other_unknown_fails():
    counts = collections.Counter()
    known = {"agile": 170}.get
    out = _link_trait_list("agile, improvised", known, {}, counts, {"improvised": "entry"})
    assert out == '<a href="Traits.aspx?ID=170">agile</a>, <i data-unlinked>improvised</i>'
    assert counts["entry"] == 1
    with pytest.raises(AssertionError, match="unknown trait: 'shoddy'"):
        _link_trait_list("shoddy", known, {}, counts, {"improvised": "entry"})


def test_a_name_only_trait_skips_the_trait_db():
    text, traits = extract_starting_traits("(<i data-unlinked>improvised</i>) rest")
    assert text == "rest"
    assert traits == [
        {"type": "stat_block_section", "subtype": "trait", "name": "improvised", "unlinked": True}
    ]
    assert _creature_trait_pre_process(traits[0], None, None) is True
    assert "unlinked" not in traits[0]  # the in-flight mark never reaches the output


def test_review_kind_buckets_every_reason_the_converter_writes():
    assert review_kind("base unresolved: *Pathfinder Bestiary* 89") == "base unresolved"
    assert review_kind("printed alteration of the base") == "delta"
    assert review_kind("situational: encounter state; Perception +5 vs base +7") == "situational"
    assert review_kind("template adjustment: not cross-checked") == "template"
    assert review_kind("same name and level") == "existing match"
    assert review_kind("aliased: aaa -> bbb in game_id_aliases.json") == "aliased"
    assert review_kind("level 0 vs 1 (base -1)") == "level/Perception mismatch"
    assert review_kind("Perception +13 vs base +7") == "level/Perception mismatch"
    with pytest.raises(AssertionError, match="unknown review reason"):
        review_kind("something new")


def test_elite_on_level_0_or_weak_on_level_1_moves_two_levels():
    assert (
        base_mismatch(
            _seen(10),
            _ref("elite", level=2),
            _base(level=0, perception=8),
        )
        == ""
    )
    assert base_mismatch(_seen(6), _ref("weak", level=-1), _base(level=1, perception=8)) == ""
    assert base_mismatch(_seen(10), _ref("elite", level=1), _base(level=0, perception=8))


def test_an_in_book_reference_resolves_only_to_exactly_one_own_block():
    raw = {"name": "BOG LURKER", "descriptor": "", "citations": [(None, [43])]}
    for own in (
        [],
        [{"name": "Bog Lurker", "game-id": "a"}, {"name": "Bog Lurker", "game-id": "b"}],
    ):
        ref = {"base": {"name": "Bog Lurker"}, "adjustments": []}
        _in_book_base(ref, raw, own, {})
        assert "game-id" not in ref["base"]


def test_every_printed_encounter_count_form_is_dropped():
    # headers reach corpus_name titlecased: "ICY RATS (2 OR 4)" -> "Icy Rats (2 Or 4)"
    for printed in ("ICY RATS (2)", "ICY RATS (2 OR 4)", "ICY RATS (2, 3 OR 4)", "ICY RATS (2, 4)"):
        assert corpus_name(titlecase(printed), {}) == "Icy Rats"


def test_linked_and_name_only_traits_mix_in_one_list():
    text, traits = extract_starting_traits(
        '(<a game-obj="Traits" aonid="170">agile</a>, <i data-unlinked>improvised</i>) rest'
    )
    assert text == "rest"
    assert [t["name"] for t in traits] == ["agile", "improvised"]
    assert "link" in traits[0] and traits[1]["unlinked"] is True


def test_existing_match_needs_the_same_name_and_the_same_level():
    base = _base(level=2)["base"]
    index = SimpleNamespace(all=[base | {"name": "Lurker", "game-id": "g"}])
    rec = {"name": "lurker", "stat_block": {"creature_type": {"level": 2}}}
    assert existing_match(rec, index) == ("same name and level", "g")
    rec["stat_block"]["creature_type"]["level"] = 3
    assert existing_match(rec, index) is None
    other = {"name": "Bog Lurker", "stat_block": {"creature_type": {"level": 2}}}
    assert existing_match(other, index) is None


def test_only_a_ledger_trait_with_no_pf2_trait_is_name_only():
    entry = {"book": "PZO1", "field": "traits[].name"}
    ledger = {
        "entries": [
            entry | {"id": "a", "printed": "improvised", "aon": None},
            entry | {"id": "b", "printed": "agil", "aon": "agile"},
            entry | {"id": "c", "printed": "shoddy", "aon": None, "book": "PZO2"},
        ]
    }
    assert ledger_unlinked_traits(ledger, "PZO1") == {"improvised": "a"}


def test_site_bound_names_a_place_not_traits():
    def traits(text):
        raise AssertionError(f"linked as traits: {text!r}")

    line = "<b>Site Bound</b> (area <b>D18</b>)"
    assert _link_ability_traits(line, traits) == line
    linked = _link_ability_traits("<b>Frightful Moan</b> (auditory)", lambda t: f"[{t}]")
    assert linked == "<b>Frightful Moan</b> ([auditory])"


def test_the_alias_file_must_exist(tmp_path):
    # pfsrd2-2zvr: without it the alias skip would silently be off
    with pytest.raises(AssertionError, match="game_id_aliases.json"):
        _aliased_ids(str(tmp_path))
    (tmp_path / "game_id_aliases.json").write_text(
        '[{"alias": "a", "game-id": "b", "reason": "aon_id_changed"},'
        ' {"alias": "c", "game-id": "d", "reason": "reprint_override"}]'
    )
    assert _aliased_ids(str(tmp_path)) == {"a": "b", "c": "d"}  # every reason counts
