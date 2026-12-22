"""Printed shapes Feybound (PZO12015) puts on stat lines (pfsrd2-dlyf)."""

import collections

import pytest

from pfsrd2.corpus_markdown import _printed_to_aon, join_wrapped, statblock_html

_TRAITS = {"agile": 1, "magical": 2, "versatile": 3, "emotion": 4, "mental": 5}


def _html(body):
    return statblock_html(f"TEST CREATURE 1\n{body}", "Feybound", 9, 10, "remastered", _TRAITS.get)


def test_a_strike_wrapped_after_its_semicolon_joins_as_one_strike():
    lines = join_wrapped(["**Ranged** [one-action] mote +35 (agile);", "**Damage** 3d4+9 fire"])
    assert lines == ["**Ranged** [one-action] mote +35 (agile); **Damage** 3d4+9 fire"]
    assert "</a>), <b>Damage</b> 3d4+9 fire" in _html("\n".join(lines))


def test_a_strike_wrapped_with_no_punctuation_still_gets_a_comma():
    lines = join_wrapped(["**Melee** [one-action] fist +9 (agile)", "**Damage** 1d6 fire"])
    assert lines == ["**Melee** [one-action] fist +9 (agile), **Damage** 1d6 fire"]


def test_traits_after_an_action_range_are_linked():
    html = _html("**Heart’s Desire** [two-actions] or [three-actions] (emotion, mental) It wants.")
    assert '(<a href="Traits.aspx?ID=4">emotion</a>, <a href="Traits.aspx?ID=5">mental</a>)' in html


def test_a_versatile_pair_printed_as_a_list_is_one_trait():
    html = _html(
        "**Melee** [one-action] fetch weapon +41 (agile, versatile B, P), **Damage** 4d8 slashing"
    )
    assert '<a href="Traits.aspx?ID=3">versatile B or P</a>)' in html


def test_an_empty_skill_entry_fails_with_the_line():
    from pfsrd2.creatures import process_skills

    with pytest.raises(AssertionError, match="empty skill entry"):
        process_skills(("Skills", '<a game-obj="Skills" aonid="16">Stealth</a> +12, ', None, None))


@pytest.mark.parametrize(
    "printed, aon",
    [
        ("**Reactive Strike** [reaction] (page 211)", "**Reactive Strike** [reaction]"),
        ("all-around vision (page 210), low-light vision", "all-around vision, low-light vision"),
        ("(sweep; page 313), **Damage** 1d6", "(sweep), **Damage** 1d6"),
        ("starshine (as asterid, page 134) until", "starshine (as asterid) until"),
        ("*curse of verse* (page 40, DC 26)", "*curse of verse* (DC 26)"),
        ("the Evergrove (see page 189) in", "the Evergrove in"),
        # another book's page, in prose, is not an in-book cite
        ("described on page 139 of *Player Core*", "described on page 139 of *Player Core*"),
    ],
)
def test_an_in_book_page_cite_is_dropped_and_counted(printed, aon):
    counts = collections.Counter()
    assert _printed_to_aon(printed, counts) == aon
    assert counts["in-book-page-cite"] == (printed != aon)


@pytest.mark.parametrize(
    "printed, aon",
    [
        (
            "tremorsense (imprecise) within their entire bound home",
            "tremorsense (imprecise; within their entire bound home)",
        ),
        (
            "tremorsense (imprecise) within their entire bound area (home, granary, bath, and so on)",
            "tremorsense (imprecise; within their entire bound area [home, granary, bath, and so on])",
        ),
        (
            "tremorsense (imprecise) within their entire bound bath; darkvision",
            "tremorsense (imprecise; within their entire bound bath); darkvision",
        ),
    ],
)
def test_a_bound_printed_outside_the_sense_parens_moves_inside(printed, aon):
    counts = collections.Counter()
    assert _printed_to_aon(printed, counts) == aon
    assert counts["sense-bound-outside-parens"] == 1


def test_a_bound_sense_parses_as_aon_does():
    from universal.creatures import universal_handle_special_senses

    (sense,) = universal_handle_special_senses(
        [
            _printed_to_aon(
                "tremorsense (imprecise) within their entire bound home", collections.Counter()
            )
        ]
    )
    assert sense["name"] == "tremorsense"
    assert [m["name"] for m in sense["modifiers"]] == ["imprecise; within their entire bound home"]
