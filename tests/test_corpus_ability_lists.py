"""A creature ability's bullets are a list inside it, and a bold table reference
names no ability (PFSRD2-Parser-h1k2, PFSRD2-Parser-hkmg). The blocks are invented."""

import collections

import pytest
from bs4 import BeautifulSoup

from pfsrd2.corpus_markdown import _printed_to_aon, join_wrapped, statblock_html
from pfsrd2.creatures import process_offensive_action
from universal.universal import href_filter

_TRAITS = {"fire": 1, "arcane": 2, "concentrate": 3, "thrown": 4, "fire aura": 5}
_SHAPE = "**Change Shape** [one-action] The beast takes a shape."


def _html(*lines, kind="CREATURE", trait_names=None, unlinked=None):
    body = "\n".join([f"TEST BEAST {kind} 1", *lines])
    return statblock_html(
        body,
        "Book",
        9,
        10,
        "remastered",
        _TRAITS.get,
        trait_names=trait_names,
        unlinked_traits=unlinked,
    )


def _joined(*lines):
    return join_wrapped(["TEST BEAST CREATURE 1", *lines])[1:]


def _entry(html, name):
    """The text of the one hanging-indent entry that opens with `name`, links as the
    creature parser sees them."""
    entries = html.split('<span class="hanging-indent">')[1:]
    (entry,) = [e for e in entries if e.startswith(f"<b>{name}</b>")]
    text = entry.removeprefix(f"<b>{name}</b>").rsplit("</ul></span>", 1)[0] + "</ul>"
    soup = BeautifulSoup(text, "html.parser")
    href_filter(soup)
    return str(soup)


def test_bullets_are_one_list_inside_the_ability_above():
    html = _html(_SHAPE, "- **Bat** fly 30 feet", "- It is quiet.", "**Bite Back** It bites.")
    assert (
        " The beast takes a shape. <ul><li><b>Bat</b> fly 30 feet</li><li>It is quiet.</li></ul>"
        '</span><span class="hanging-indent"><b>Bite Back</b> It bites.</span>'
    ) in html


def test_each_ability_keeps_its_own_list():
    html = _html(_SHAPE, "- **Bat** flies", "**Roar** One of:", "- **Loud** It deafens.")
    assert html.count("<ul>") == html.count("</ul>") == 2
    assert "<li><b>Bat</b> flies</li></ul></span>" in html
    assert "One of: <ul><li><b>Loud</b> It deafens.</li></ul></span>" in html


def test_a_bullet_under_no_ability_and_a_hazards_bullet_stay_plain_lines():
    assert "<br>- <b>Bat</b> flies<br>" in _html("**Speed** 30 feet", "- **Bat** flies")
    assert "<ul>" not in _html("**Flood** It floods.", "- **Mud** It is mud.", kind="HAZARD")


def test_a_bullets_mark_printed_bold_is_dropped():
    html = _html(_SHAPE, "- **•** **Bat, Old** flies")
    assert "<ul><li><b>Bat, Old</b> flies</li></ul>" in html


def test_a_bold_mark_inside_a_line_stays():
    line = "a list - **•** goes on"
    assert _printed_to_aon(line, collections.Counter()) == line


@pytest.mark.parametrize("name", ["**Flame**", "*Flame*"])
@pytest.mark.parametrize("glyph", ["", " [one-action]"])
def test_a_list_items_traits_are_linked(name, glyph):
    html = _html(_SHAPE, f"- {name}{glyph} (arcane, fire) It burns.")
    assert (
        ' (<a href="Traits.aspx?ID=2">arcane</a>, <a href="Traits.aspx?ID=1">fire</a>) It' in html
    )


def test_a_list_items_trait_can_come_from_the_ledger():
    html = _html(
        _SHAPE,
        "- **Flame** (concentration) It burns.",
        trait_names={"concentration": ("rule", "concentrate")},
    )
    assert '(<a href="Traits.aspx?ID=3">concentrate</a>) It burns.' in html


@pytest.mark.parametrize("text", ["(goat mask)", "(goat; fire)", "()"])
def test_a_list_items_other_parentheses_stay_text(text):
    assert f"<li><b>Flame</b> {text}; it burns</li>" in _html(
        _SHAPE, f"- **Flame** {text}; it burns"
    )


def test_a_list_items_later_parentheses_stay_text():
    html = _html(_SHAPE, "- **Flame** It burns; **Boon** (fire) It glows.")
    assert "<li><b>Flame</b> It burns; <b>Boon</b> (fire) It glows.</li>" in html


def test_a_list_items_trait_can_carry_a_value():
    html = _html(_SHAPE, "- **Flame** (thrown 20 feet) It burns.")
    assert '(<a href="Traits.aspx?ID=4">thrown 20 feet</a>) It burns.' in html


def test_the_longest_trait_name_is_linked():
    html = _html(_SHAPE, "- **Flame** (fire aura 10 feet) It burns.")
    assert '(<a href="Traits.aspx?ID=5">fire aura 10 feet</a>) It burns.' in html


def test_a_creatures_strike_gets_the_penalty_column_and_a_hazards_does_not():
    strike = "**Melee** [one-action] jaws +9, **Damage** 1d6 fire"
    assert (
        'jaws +9 [<a href="Rules.aspx?ID=322">+4/-1</a>], <b>Damage</b> 1d6 fire</span>'
    ) in _html(strike)
    assert "jaws +9, <b>Damage</b> 1d6 fire<br>" in _html(strike, kind="TRAP HAZARD")


def test_a_list_items_traits_follow_an_action_range():
    html = _html(_SHAPE, "- **Flame** [one-action] to [three-actions] (fire) It burns.")
    assert '(<a href="Traits.aspx?ID=1">fire</a>) It burns.' in html


def test_a_list_items_trait_can_be_printed_and_unlinked():
    html = _html(_SHAPE, "- **Flame** (oddity) It burns.", unlinked={"oddity": "rule"})
    assert "(<i data-unlinked>oddity</i>) It burns." in html


@pytest.mark.parametrize("text", ["(arcane, fier)", "(goat mask, fire)", "(goat, oddity)"])
def test_an_unknown_word_among_a_list_items_traits_fails(text):
    with pytest.raises(AssertionError, match="unknown trait"):
        _html(_SHAPE, f"- **Flame** {text} It burns.", unlinked={"oddity": "rule"})


def test_a_list_is_part_of_the_abilitys_text():
    text = _entry(
        _html(
            "**Hard Bargain** [one-action] The target must attempt a DC 35 Will save.",
            "- **•** **Break Faith** It must attempt a DC 5 flat check before it acts.",
        ),
        "Hard Bargain",
    )
    section = process_offensive_action({"name": "Hard Bargain", "text": text, "sections": []}, None)
    assert section["ability"]["text"] == (
        "The target must attempt a DC 35 Will save. <ul><li><b>Break Faith</b> It must"
        " attempt a DC 5 flat check before it acts.</li></ul>"
    )


def test_mythic_power_reads_its_activations_from_the_list():
    text = _entry(
        _html(
            "**Mythic Power** 3 Mythic Points",
            "- *Recharge Spell* [one-action] (concentrate) **Cost** 1 Mythic Point;",
            "**Effect** It regains a spell.",
            "- *Mythic Skill* [free-action] **Cost** 1 Mythic Point; Athletics",
        ),
        "Mythic Power",
    )
    section = process_offensive_action({"name": "Mythic Power", "text": text, "sections": []}, None)
    first, second = section["mythic_ability"]["mythic_activations"]
    assert (first["name"], first["cost"], first["effect"]) == (
        "Recharge Spell",
        "1 Mythic Point",
        "It regains a spell.",
    )
    assert [t["name"] for t in first["traits"]] == ["concentrate"]
    assert second["name"] == "Mythic Skill"


@pytest.mark.parametrize(
    "line",
    [
        "**Melee** fangs +9 (finesse), **Damage** 1d6 piercing",  # Imp, PZOPF1002
        "**Boon** The beast bleeds.",  # Iruxi Masked Mummer, PZO12007
        "**Effect** It regains a spell.",
        "[one-action] fangs +9",
        "[two-actions] fangs +9",
        "[three-actions] fangs +9",
        "[free-action] fangs +9",
        "[reaction] fangs +9",
        "**Melee** [one-action] fangs +9",
        "**Ranged** (fire) spit +9",
    ],
)
def test_a_bullet_ending_on_a_semicolon_goes_on(line):
    bullet = "- **Spider** climb 25 feet;"
    assert _joined(_SHAPE, bullet, line) == [_SHAPE, f"{bullet} {line}"]


@pytest.mark.parametrize("line", ["- **Rat** scent", "---", "| 1 | 2 |", "[FIRE]"])
def test_a_line_of_its_own_ends_an_open_bullet(line):
    bullet = "- **Spider** climb 25 feet;"
    assert _joined(_SHAPE, bullet, line) == [_SHAPE, bullet, line]


def test_a_bullet_without_the_semicolon_is_closed():
    # the Imp's Raven ends "1 piercing", with no full stop, before Diabolic Healing
    lines = [
        _SHAPE,
        "- **Raven** beak +9, **Damage** 1 piercing",
        "**Heal** [one-action] It heals.",
    ]
    assert _joined(*lines) == lines


def test_a_bullet_with_a_semicolon_inside_it_is_closed():
    lines = [_SHAPE, "- **Raven** scent; beak +9", "**Heal** [one-action] It heals."]
    assert _joined(*lines) == lines


@pytest.mark.parametrize("line", ["**Roar** [one-action] It roars.", "**Roar** (fire) It roars."])
def test_an_ability_after_an_open_bullet_fails(line):
    with pytest.raises(AssertionError, match="an ability after an open bullet"):
        _joined(_SHAPE, "- **Bat** fly 30 feet;", line)


def test_a_hazards_bullet_never_takes_the_next_entry():
    lines = ["**Flood** It floods.", "- **Mud** slow;", "**Reset** It drains."]
    assert join_wrapped(["TEST TRAP HAZARD 1", *lines])[1:] == lines


def test_only_a_bullet_goes_on_past_a_semicolon():
    lines = ["**Snarl** It snarls;", "**Melee** fangs +9, **Damage** 1d6 piercing"]
    assert _joined(*lines) == lines


@pytest.mark.parametrize(
    "printed, want",
    [
        ("(see **Table 5: Nature of It** below)", "(see Table 5: Nature of It below)"),
        ("(see the table **Flaws and Fixes** below)", "(see the table Flaws and Fixes below)"),
        ("(see **Table 7** on page 20)", "(see Table 7 on page 20)"),
        ("they see **Table Manners** done", "they see **Table Manners** done"),
        ("(**Table Manners** apply)", "(**Table Manners** apply)"),
    ],
)
def test_a_bold_table_reference_is_plain_text(printed, want):
    line = "**Grasp** [reaction] **Effect** Hands reach out {}. They deal 4d6 damage."
    assert _printed_to_aon(line.format(printed), collections.Counter()) == (line.format(want))
