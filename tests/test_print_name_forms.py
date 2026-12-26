"""Names hold no markdown, and print's source markers don't reach them
(PFSRD2-Parser-wk2s): the corpus prints an unlinked spell in italics where
AoN links it, so the same name must come out the same from both."""

import collections

from pfsrd2.corpus_markdown import (
    _PRINTED_LINE_STARTS,
    _link_strike_traits,
    _printed_to_aon,
    _rewrite,
    join_wrapped,
)
from pfsrd2.creatures import _communication_ability, _creature_handle_value, markdown_valid_set
from pfsrd2.reconcile import _unmarked
from universal.universal import link_modifiers


def test_an_italic_spell_without_a_link_is_a_plain_name():
    assert _communication_ability("<i>speak with animals</i>", None)["name"] == "speak with animals"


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


def test_a_name_ending_in_marker_letters_is_untouched():
    counts = collections.Counter()
    for line in ("**Items** *IM*plement", "**Languages** Common, PC2", "**Melee** fist DA"):
        assert _printed_to_aon(line, counts) == line
    assert counts["source-marker"] == 0


def test_reconcile_pairs_on_every_marker():
    assert _unmarked("snowball LOWG") == "snowball"
    assert _unmarked("time sense DA") == "time sense"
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
