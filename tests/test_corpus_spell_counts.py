"""A corpus spell line keeps its spells' names, counts and ranks (xr8j, c6fo)."""

import collections
import re

import pytest

from pfsrd2.corpus_markdown import (
    _inline,
    _printed_to_aon,
    _split_spell_entries,
    join_wrapped,
    statblock_html,
)
from universal.spells import _parse_spell, parse_spell_block

_HEAD = "**Occult Spontaneous Spells** DC 22, attack +14; "


def _lists(line):
    """[(level, constant, cantrips, [(name, count_text)])] of a printed spell line."""
    body = _inline(_printed_to_aon(line, collections.Counter()))
    label, body = re.fullmatch(r"<b>(.*?)</b>(.*)", body).groups()
    section = parse_spell_block(label, body.strip())
    return [
        (
            spells["level"],
            "constant" in spells,
            "cantrips" in spells,
            [(s["name"], s.get("count_text")) for s in spells["spells"]],
        )
        for spells in section["spell_list"]
    ]


@pytest.mark.parametrize("count", ["3 slots", "1 slot", "2 Focus Points", "1 Focus Point"])
@pytest.mark.parametrize("rank", ["7th", "(7th)"])
def test_a_ranks_count_goes_to_its_first_spell(rank, count):
    # Curse Monger, PZO12007; the shape of AoN's Grigori
    line = f"{_HEAD}**{rank}** ({count}) *cursed metamorphosis*, *true target*; **6th** *fear*"
    assert _lists(line) == [
        (7, False, False, [("cursed metamorphosis", count), ("true target", None)]),
        (6, False, False, [("fear", None)]),
    ]


def test_a_ranks_count_joins_the_first_spells_own_note():
    line = f"{_HEAD}**7th** (2 slots) *illusory disguise* (self only), *scrying*"
    assert _lists(line) == [
        (7, False, False, [("illusory disguise", "2 slots; self only"), ("scrying", None)])
    ]


@pytest.mark.parametrize("printed", ["enthrall*, *heroism*", "enthrall, heroism*"])
def test_italics_that_open_inside_the_count(printed):
    assert _lists(f"{_HEAD}**3rd** (2 slots*) {printed}") == [
        (3, False, False, [("enthrall", "2 slots"), ("heroism", None)])
    ]


def test_a_count_on_a_later_spell_stays_there():
    # Halfling Lucky Draw, PZO12008
    line = f"{_HEAD}**4th** *confusion*, *force barrage* (2 slots); **3rd** *slow*"
    assert _lists(line)[0] == (
        4,
        False,
        False,
        [("confusion", None), ("force barrage", "2 slots")],
    )


def test_a_constant_rank_printed_outside_the_bold():
    # the first rank is Zelekhut's (PZO2104); the second is made up
    line = f"{_HEAD}**5th** *fear*; **Constant** (6th) *true seeing*; (2nd) *see invisibility*"
    assert _lists(line)[1:] == [
        (6, True, False, [("true seeing", None)]),
        (2, True, False, [("see invisibility", None)]),
    ]


@pytest.mark.parametrize(
    "printed, expected",
    [
        ("**(2nd)**", (2, False, False)),  # Morrigna, PZO12003
        ("**2nd**", (2, False, False)),
        ("**Cantrips (2nd)**", (2, False, True)),
        ("**Constant (2nd)**", (2, True, False)),
    ],
)
def test_a_comma_printed_before_a_rank_ends_the_list(printed, expected):
    lists = _lists(f"{_HEAD}**5th** *truespeech*, {printed} *fear*, *slow*")
    assert lists == [
        (5, False, False, [("truespeech", None)]),
        (*expected, [("fear", None), ("slow", None)]),
    ]


def test_a_constant_rank_printed_without_bold():
    assert _lists(f"{_HEAD}**5th** *fear*; Constant (6th) *true seeing*")[1:] == [
        (6, True, False, [("true seeing", None)])
    ]


def test_plain_ranks_with_slots_or_plain_spells():
    # Skeletal Mage and Dorobu, PZOPFS0106: half a name in italics, or none of it
    line = (
        f"{_HEAD}3rd (3 slots) *bind undead*, *chilling* darkness; "
        "2nd enlarge, heal (at will); 1st *fleet step*"
    )
    assert _lists(line) == [
        (3, False, False, [("bind undead", "3 slots"), ("chilling darkness", None)]),
        (2, False, False, [("enlarge", None), ("heal", "at will")]),
        (1, False, False, [("fleet step", None)]),
    ]


@pytest.mark.parametrize(
    "printed, spells",
    [
        ("enlarge", [("enlarge", None)]),
        ("heal (at will)", [("heal", "at will")]),
        ("dancer’s step, blur", [("dancer’s step", None), ("blur", None)]),
        ("anti-magic", [("anti-magic", None)]),
    ],
)
@pytest.mark.parametrize("last", [True, False])
def test_a_plain_rank_before_plain_spells(printed, spells, last):
    line = f"{_HEAD}**3rd** *fear*; 2nd {printed}" + ("" if last else "; 1st *bane*")
    assert _lists(line)[1:] == [(2, False, False, spells)] + (
        [] if last else [(1, False, False, [("bane", None)])]
    )


@pytest.mark.parametrize(
    "header, points, dc",
    [
        ("(1 Focus Point)", 1, None),  # Dorobu, PZOPFS0106
        ("(1 Focus Point) DC 23", 1, 23),  # Skeletal Mage, PZOPFS0106
        ("(2 Focus Points), DC 29", 2, 29),  # Raja-Krodha, PZO12003
        ("(1 Focus Point) DC 23, attack +15", 1, 23),
    ],
)
def test_focus_points_in_parentheses_after_the_label(header, points, dc):
    counts = collections.Counter()
    body = _inline(_printed_to_aon(f"**Order Spells** {header}; 3rd *wild morph*", counts))
    label, body = re.fullmatch(r"<b>(.*?)</b>(.*)", body).groups()
    section = parse_spell_block(label, body.strip())
    assert section["spell_type"] == "Druid Order Spells"
    assert section["focus_points"] == points
    assert section.get("saving_throw", {}).get("dc") == dc
    assert section.get("spell_attack") == (15 if "attack" in header else None)
    assert "notes" not in section
    assert [s["name"] for s in section["spell_list"][0]["spells"]] == ["wild morph"]
    assert counts["spell-focus-points-first"] == 1


@pytest.mark.parametrize("note", ["(self only; 2nd for its rider)", "(**Constant** (6th) only)"])
def test_a_rank_with_no_spell_after_it_stays_text(note):
    line = f"{_HEAD}**3rd** *fear* {note}, *slow*"
    assert _printed_to_aon(line, collections.Counter()) == line


def test_ranks_printed_without_bold():
    # PZOPFS0106
    line = f"{_HEAD}2nd *speak with animals* (at will); 1st *bane*; Cantrips (1st) *daze*"
    assert _lists(line) == [
        (2, False, False, [("speak with animals", "at will")]),
        (1, False, False, [("bane", None)]),
        (1, False, True, [("daze", None)]),
    ]


@pytest.mark.parametrize(
    "printed, count_text",
    [
        ("*Player Core 2* 256", None),
        ("*Core Rulebook 399*", None),
        ("Core Rulebook 401", None),
        ("*Advanced Player’s Guide* 214", None),
        ("at will; *Player Core* 370", "at will"),
        ("×3, *Player Core 2* 243", "×3"),
        ("*Player Core* 372, ×2", "×2"),
        ("at will; *Player Core* 372; ×2", "at will; ×2"),
        ("at will; *Player Core* 372, ×2", "at will, ×2"),
        ("*Lost Omens World Guide* 83; self only", "self only"),
        (
            "as *touch of obedience*, *Core Rulebook* 398, but with a range of 30 feet",
            "as touch of obedience, but with a range of 30 feet",
        ),
        ("to the Netherworld only; ×3", "to the Netherworld only; ×3"),
    ],
)
def test_a_spells_page_cite_is_not_a_count(printed, count_text):
    line = f"{_HEAD}**3rd** *lay on hands* ({printed}), *fear*"
    assert _lists(line) == [(3, False, False, [("lay on hands", count_text), ("fear", None)])]


@pytest.mark.parametrize(
    "label",
    [
        "Divine Innate Spells",
        "Occult Spells Known",
        "Divine Rituals",
        "Champion Focus Spell",
        "Witch Hexes",
    ],
)
def test_every_kind_of_spell_line_drops_its_page_cites(label):
    line = f"**{label}** DC 21; **2nd** *needle of vengeance* (*Player Core* 385)"
    assert _printed_to_aon(line, collections.Counter()).endswith("**2nd** *needle of vengeance*")


def test_a_count_and_a_page_cite_on_one_spell():
    # PZO90146
    line = f"{_HEAD}**4th** (2 Focus Points) *lay on hands* (*Pathfinder Core Rulebook* 387)"
    assert _lists(line) == [(4, False, False, [("lay on hands", "2 Focus Points")])]


@pytest.mark.parametrize(
    "line",
    [
        "**Bardic Lore** It knows *fear* (*Player Core* 330).",
        "**Quicken** (3 slots) *fear*",
        "**Surge** It casts; 1st *bane*",
    ],
)
def test_other_lines_keep_their_text(line):
    assert _printed_to_aon(line, collections.Counter()) == line


def test_a_class_dc_is_not_a_page_cite():
    line = "**Divine Spells** (Class DC 17); **1st** *bane*"
    assert _printed_to_aon(line, collections.Counter()) == line


@pytest.mark.parametrize(
    "html",
    [
        "(3 slots) <i>fear</i>",
        " <i> </i>",
        "| <i>mirror image</i>",
        "<i>fear</i> (at will) | <i>slow</i>",
    ],
)
def test_a_spell_without_a_real_name_fails(html):
    with pytest.raises(AssertionError, match="Not a spell name"):
        _parse_spell(html)


def test_a_hex_cantrips_entry_takes_its_class():
    # Kerrdremak, PZO9562
    line = "**Hex Cantrips** DC 17; **1st** *stoke the heart* (*Advanced Player’s Guide* 239)"
    assert _printed_to_aon(line, collections.Counter()).startswith("**Witch Hex Cantrips** DC 17")
    assert _lists(line) == [(1, False, False, [("stoke the heart", None)])]


@pytest.mark.parametrize(
    "label", ["Hex Cantrips (3rd)", "Hex Cantrip (3rd)", "Hex Cantrip** **(3rd)"]
)
def test_hex_cantrips_inside_witch_hexes_is_a_cantrip_rank(label):
    # Kepgeda, PZO90181; the singulars are PZO90167's
    line = (
        f"**Witch Hexes** 2 Focus Points, DC 22; **3rd** *phase familiar*; **{label}** *evil eye*"
    )
    assert _lists(line) == [
        (3, False, False, [("phase familiar", None)]),
        (3, False, True, [("evil eye", None)]),
    ]


def test_a_hex_cantrip_that_wraps_before_its_rank_is_a_cantrip_rank():
    # Juspix Rammel, PZO90167
    hexes = "**Witch Hexes** 3 Focus Points, DC 35; **7th** *cackle*, *life boost*; **Hex Cantrip**"
    (line,) = join_wrapped([hexes, "**(7th)** *clinging ice*"])
    assert _lists(line) == [
        (7, False, False, [("cackle", None), ("life boost", None)]),
        (7, False, True, [("clinging ice", None)]),
    ]


def test_hex_cantrips_with_no_rank_inside_witch_hexes_fail():
    with pytest.raises(AssertionError, match="Failed to parse spells"):
        _lists("**Witch Hexes** DC 35; **7th** *cackle*; **Hex Cantrip** *clinging ice*")


@pytest.mark.parametrize("label", ["Hex Cantrip (7th)", "Hex Cantrips** **(7th)"])
def test_a_line_opening_on_a_hex_cantrip_rank_joins_its_hexes(label):
    hexes = "**Witch Hexes** 3 Focus Points, DC 35; **7th** *cackle*;"
    (line,) = join_wrapped([hexes, f"**{label}** *clinging ice*"])
    assert _split_spell_entries(line) == [line]
    assert _lists(line) == [
        (7, False, False, [("cackle", None)]),
        (7, False, True, [("clinging ice", None)]),
    ]


def test_a_hex_cantrips_entry_stays_off_the_entry_above_it():
    # Kerrdremak, PZO9562
    lines = [
        "**Divine Prepared Spells** DC 17; **1st** *fear*",
        "**Hex Cantrips** DC 17; **1st** *x*",
    ]
    assert join_wrapped(lines) == lines


def test_a_hex_cantrip_rank_in_no_spell_list_fails():
    with pytest.raises(AssertionError, match="a hex rank in no spell list"):
        join_wrapped(["**Speed** 25 feet", "**Hex Cantrips** **(7th)** *clinging ice*"])


def test_a_spell_entry_on_the_line_of_another_is_its_own():
    # Barbazu Devil, PZOPF1002
    innate = "**Divine Innate Spells** DC 19; **4th** *dimension door* (at will)"
    rituals = "**Rituals** DC 19; *infernal pact*"
    assert _split_spell_entries(f"{innate} {rituals}") == [innate, rituals]
    ability = f"**Pact** The devil gains {rituals}"
    assert _split_spell_entries(ability) == [ability]
    block = f"BARBAZU CREATURE 5\n**Speed** 35 feet\n{innate} {rituals}"
    page = statblock_html(block, "Lionlodge", 1, 5, "legacy", lambda name: None)
    assert '(at will)</span><span class="hanging-indent"><b>Rituals</b> DC 19' in page


@pytest.mark.parametrize(
    "printed, count, count_text",
    [
        ("x2", 2, "x2"),
        ("\u00d72", 2, "\u00d72"),  # AoN's usual sign (PFSRD2-Parser-b3sf)
        ("\u00d73; self only", 3, "\u00d73; self only"),
        ("self only, \u00d72", 2, "self only, \u00d72"),
        ("\u00d72, self only", 2, "\u00d72, self only"),
    ],
)
def test_a_count_reads_x_and_the_times_sign(printed, count, count_text):
    spell = _parse_spell(f'<a href="Spells.aspx?ID=1"><i>fly</i></a> ({printed})')
    assert (spell["count"], spell["count_text"]) == (count, count_text)


@pytest.mark.parametrize("printed", ["x", "\u00d7", "\u00d7; self only"])
def test_a_bare_count_sign_fails_naming_the_spell(printed):
    with pytest.raises(AssertionError, match="Failed to parse spell: .*fly"):
        _parse_spell(f"<i>fly</i> ({printed})")


@pytest.mark.parametrize("printed", ["x2, x3", "\u00d72; \u00d73"])
def test_two_counts_on_one_spell_fail(printed):
    with pytest.raises(AssertionError, match="Failed to parse spell: .*fly"):
        _parse_spell(f"<i>fly</i> ({printed})")


@pytest.mark.parametrize("printed", ["\u00d76 overwhelming presence", "x3 blink"])
def test_words_after_a_count_fail(printed):
    # A spell that lost its comma to the count's bracket (PFSRD2-Parser-qku7)
    with pytest.raises(AssertionError, match="Words after a spell count: .*fly"):
        _parse_spell(f"<i>fly</i> ({printed})")
