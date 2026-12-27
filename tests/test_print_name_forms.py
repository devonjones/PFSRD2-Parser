"""Names hold no markdown, and print's source markers don't reach them
(PFSRD2-Parser-wk2s): the corpus prints an unlinked spell in italics where
AoN links it, so the same name must come out the same from both."""

import collections

import pytest

from pfsrd2.corpus_markdown import (
    _PRINTED_LINE_STARTS,
    _link_strike_traits,
    _printed_to_aon,
    _rewrite,
    join_wrapped,
    statblock_html,
)
from pfsrd2.creatures import _communication_ability, _creature_handle_value, markdown_valid_set
from pfsrd2.reconcile import _unmarked
from pfsrd2.trait import extract_starting_traits
from universal.universal import PRINT_SOURCE_MARKERS, link_modifiers


def test_an_italic_spell_without_a_link_is_a_plain_name():
    assert _communication_ability("<i>speak with animals</i>", None)["name"] == "speak with animals"


def test_only_the_italics_leave_an_unlinked_name():
    # a stray bold is a parse fault for markdown validation to catch, not to hide
    name = _communication_ability("<i>speak with animals</i> <b>x</b>", None)["name"]
    assert name == "speak with animals <b>x</b>"


def test_a_linked_communication_ability_keeps_its_link():
    ability = _communication_ability(
        '<i><a game-obj="Spells" aonid="1680">speak with animals</a></i>', None
    )
    assert ability["name"] == "speak with animals"
    assert ability["links"][0]["aonid"] == 1680


def test_an_unlinked_italic_modifier_loses_only_its_asterisks():
    (ghost,) = link_modifiers([{"name": "except force, <i>ghost touch</i>, or positive"}])
    assert ghost == {"name": "except force, ghost touch, or positive"}


def test_a_book_title_modifier_keeps_its_ampersand():
    (title,) = link_modifiers([{"name": "<i>Pathfinder Lost Omens Gods &amp; Magic</i> 120"}])
    assert title == {"name": "Pathfinder Lost Omens Gods & Magic 120"}


def test_a_modifier_without_italics_is_untouched():
    (plain,) = link_modifiers([{"name": "Tom &amp; Jerry"}])
    assert plain == {"name": "Tom &amp; Jerry"}


def test_a_linked_modifier_keeps_its_link():
    (mod,) = link_modifiers(
        [{"name": 'as <i><a game-obj="Weapons" aonid="398">shortsword</a></i>'}]
    )
    assert mod["name"] == "as shortsword" and mod["links"][0]["aonid"] == 398


def test_a_two_type_versatile_is_one_trait_with_its_value():
    trait = {"name": "versatile P or S"}
    _creature_handle_value(trait)
    assert trait == {"name": "versatile", "value": "P or S"}


def test_a_source_marker_after_an_italic_name_is_dropped():
    counts = collections.Counter()
    line = "**Items** *cytillesh oil* PC2 (2), *snowball* LOWG"
    assert _printed_to_aon(line, counts) == "**Items** *cytillesh oil* (2), *snowball*"
    assert counts["source-marker"] == 2


def test_a_source_marker_after_a_plain_item_name_is_dropped():
    counts = collections.Counter()
    line = "**Items** cytillesh oil PC2 (2), lethargy poison PC2 (2), tethered PC2 harpoon"
    out = _printed_to_aon(line, counts)
    assert out == "**Items** cytillesh oil (2), lethargy poison (2), tethered harpoon"
    assert counts["item-source-marker"] == 3


def test_bold_inside_an_item_is_no_label():
    # PFSRD2-Parser-eorb
    counts = collections.Counter()
    line = "**Items** steel shield (**Hardness** 5, **HP** 20, **BT** 10), key (area **A2**), map at **C10**"
    out = _printed_to_aon(line, counts)
    assert out == "**Items** steel shield (Hardness 5, HP 20, BT 10), key (area A2), map at C10"
    assert counts["item-shield-stat"] == 3 and counts["item-map-area"] == 2


@pytest.mark.parametrize(
    "line",
    [
        "**Items** steel shield, **HP** 20",  # two printed lines joined
        "**Items** steel shield, **HP** 20 (30 with rage)",
        "**Items** club (**AC** 15)",
        "**Items** club **A10** The Hall",
        "**Items** key to area **A10b**",
        "**Items** key to area **A**",
        "**Items** key to area **AC15**",
        "**Items** hat **A10**",
        "**Items** club, **Greased Palms** Money talks.",
    ],
)
def test_any_other_bold_on_an_items_line_fails(line):
    with pytest.raises(AssertionError, match="bold inside Items"):
        _printed_to_aon(line, collections.Counter())


def test_shield_stats_stay_bold_off_an_items_line():
    counts = collections.Counter()
    line = "**HP** 20 (**Hardness** 5)"
    assert _printed_to_aon(line, counts) == line
    assert counts["item-shield-stat"] == 0


@pytest.mark.parametrize(
    "line, out",
    [
        ("**Site Bound** 120 feet from area **F2**.", "**Site Bound** 120 feet from area F2."),
        (
            "**Rejuvenation** in area **D12**, healed (see areas **D12** and **D34**), or not",
            "**Rejuvenation** in area D12, healed (see areas D12 and D34), or not",
        ),
        ("**Trap** areas **A11**, **A12a**, and **B1**", "**Trap** areas A11, A12a, and B1"),
        ("**Trap** areas **A12**–**A15**", "**Trap** areas A12–A15"),
        ("**Trap** met at **C2** or **C4**", "**Trap** met at C2 or C4"),
        ("**Trap** areas **A1**, **A2**, or **A3**", "**Trap** areas A1, A2, or A3"),
        ("**Trap** areas **A1**-**A3**", "**Trap** areas A1-A3"),
        (
            "**Trap** a door leading to **C7**; **Effect** x",
            "**Trap** a door leading to C7; **Effect** x",
        ),
    ],
)
def test_a_map_area_in_running_text_loses_its_bold(line, out):
    # PFSRD2-Parser-mkeu
    assert _printed_to_aon(line, collections.Counter()) == out


@pytest.mark.parametrize(
    "line",
    [
        "**A10** The Hall",
        "**Trap** the **A10** lever",
        "**Trap** a hat **A10**",
        "**A1a** x",
        "**Trap** in areas **A1–A3** x",
        "**Trap** in areas **A1-3** x",
        "**Trap** in **area A1** x",
        "**Trap** in **Areas A1a** x",
        "**Trap** in area **A1.**",
        "**Trap** in area **A1,** x",
    ],
)
def test_a_map_area_that_no_area_names_fails(line):
    with pytest.raises(AssertionError, match="bold map area that no area names"):
        _printed_to_aon(line, collections.Counter())


@pytest.mark.parametrize("kind", ["CREATURE", "HAZARD"])
@pytest.mark.parametrize(
    "first, second",
    [
        ("**Quench** [reaction] fire damage in area", "**A1** ends."),
        ("**Rejuvenation** (see areas **D12** and", "**D34**), or not"),
        ("**Rejuvenation** (see areas **D12** or", "**D34**), or not"),
        ("**Trap** areas **A1**, **A2**, and", "**A3** x"),
        ("**Trap** areas **A1**,", "**A2**, and **A3** x"),
        ("**Trap** the doors of areas", "**A1** and **A2** close"),
        ("**Trap** met at", "**C2**; **Effect** x"),
        ("**Trap** a door leading to", "**C7**; **Effect** x"),
        ("**Items** club, key (see area", "**G10**), rope"),
    ],
)
def test_a_line_wrapped_before_a_map_area_is_joined(kind, first, second):
    head = f"TEST {kind} 1"
    assert join_wrapped([head, first, second]) == [head, f"{first} {second}"]


@pytest.mark.parametrize(
    "before",
    [
        "**Speed** 25 feet.",
        "**Items** club",
        "---",
        "a bracer and",
        "**Trap** walk to the door.",
        "**Trap** the **lever**, then left.",
    ],
)
def test_a_line_opening_on_a_map_area_that_no_area_names_fails(before):
    with pytest.raises(AssertionError, match="opens on a map area"):
        join_wrapped(["TEST CREATURE 1", before, "**A10** The Hall"])


def test_a_plain_name_s_marker_stays_off_an_items_line():
    counts = collections.Counter()
    for line in (
        "**Melee** fist DA",
        "**Languages** Common, PC2",
        "**Items** IMplement, TVs",
        "**Items** fine IMplement",  # a marker's letters starting a word: \b
        "**Items** rope, DA",  # a marker after no name: (?<=\w)
    ):
        assert _printed_to_aon(line, counts) == line
    assert counts["item-source-marker"] == 0


def test_a_name_ending_in_marker_letters_is_untouched():
    counts = collections.Counter()
    for line in (
        "**Items** *IM*plement",
        "**Languages** Common, PC2",
        "**Melee** fist DA",
        "**Melee** DA fist",
        "**Items** *snowball* LOWGx",
    ):
        assert _printed_to_aon(line, counts) == line
    assert counts["source-marker"] == 0


@pytest.mark.parametrize("marker", PRINT_SOURCE_MARKERS)
def test_reconcile_pairs_on_every_marker(marker):
    assert _unmarked(f"time sense {marker}") == "time sense"


def test_reconcile_keeps_a_name_without_a_marker():
    assert _unmarked("drama") == "drama"


def test_a_strike_with_an_effect_and_no_damage_gets_its_traits_linked():
    line = "barbed net +14 (ranged trip, thrown 20 feet), <b>Effect</b> cruel net"
    assert _link_strike_traits(line, lambda t: f"[{t}]") == (
        "barbed net +14 ([ranged trip, thrown 20 feet]), <b>Effect</b> cruel net"
    )


def test_green_knight_may_hold_a_list():
    validset = set()
    markdown_valid_set({}, "Green Knight", "", validset)
    assert {"ul", "li"} <= validset


def test_a_strikes_plain_damage_label_is_bolded():
    # print sets it plain (Otyughs, PZOPFQ0010); traits link only before a bold one
    counts = collections.Counter()
    traits = "**Melee** [one-action] tentacle +14 (agile, reach 10 feet), Damage 1d6+6 bludgeoning"
    bare = "**Melee** [one-action] jaws +14, Damage 2d6+6 piercing plus filth fever"
    assert _printed_to_aon(traits, counts) == traits.replace(", Damage", ", **Damage**")
    assert _printed_to_aon(bare, counts) == bare.replace(", Damage", ", **Damage**")
    assert counts["strike-plain-damage"] == 2


@pytest.mark.parametrize("label", ["Melee", "Ranged"])
def test_plain_damage_is_bolded_on_either_strike(label):
    counts = collections.Counter()
    line = f"**{label}** [one-action] shortbow +9 (deadly 1d10), Damage 1d6 piercing"
    assert _printed_to_aon(line, counts) == line.replace(", Damage", ", **Damage**")
    assert counts["strike-plain-damage"] == 1


@pytest.mark.parametrize("label", ["Melee", "Ranged"])
@pytest.mark.parametrize(
    "action", ["one-action", "two-actions", "three-actions", "reaction", "free-action"]
)
def test_each_plain_strike_label_is_bolded(label, action):
    counts = collections.Counter()
    line = f"{label} [{action}] claw +9, **Damage** 1d6 slashing"
    assert _rewrite(line, _PRINTED_LINE_STARTS, counts) == f"**{label}** {line[len(label) + 1:]}"
    assert counts["strike-plain-label"] == 1


def test_plain_damage_outside_a_strike_is_untouched():
    counts = collections.Counter()
    line = "**Spit** [one-action] The ooze spits (acid), Damage 1d6 acid"
    assert _printed_to_aon(line, counts) == line
    assert counts["strike-plain-damage"] == 0


def test_a_plain_strike_label_starts_its_own_line():
    # Brainchild's "Ranged" is printed plain (PZO2107), so it joined the Melee above
    counts = collections.Counter()
    lines = [
        "**Melee** [one-action] illusory weapon +24 (illusion), **Damage** 4d6+10 mental",
        "Ranged [one-action] illusory weapon +24 (range 100 feet), **Damage** 4d6+6 mental",
        "Ranged attacks against it take a –2 penalty.",
    ]
    out = join_wrapped([_rewrite(line, _PRINTED_LINE_STARTS, counts) for line in lines])
    assert [line[:12] for line in out] == ["**Melee** [o", "**Ranged** ["]
    assert out[1].endswith("6 mental Ranged attacks against it take a –2 penalty.")
    assert counts["strike-plain-label"] == 1


def test_a_stat_block_puts_a_plain_strike_label_on_its_own_line():
    block = "\n".join(
        [
            "TEST BEAST CREATURE 1",
            "[UNCOMMON]",
            "**Melee** [one-action] claw +9, **Damage** 1d6 slashing",
            "Ranged [one-action] spit +9, **Damage** 1d6 acid",
        ]
    )
    html = statblock_html(block, "Test Book", 1, 5, "remastered", lambda name: None)
    assert '<span class="hanging-indent"><b>Ranged</b>' in html


def test_an_unclosed_trait_paren_fails():
    with pytest.raises(AssertionError, match="unclosed"):
        extract_starting_traits('(<a game-obj="Traits" aonid="1">precious (cold iron</a>')
