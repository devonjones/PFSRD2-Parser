"""Reactions go in defense.reactive_abilities, as the books' stat block anatomy
lists them: "free actions or reactions that are usually triggered when it's
not the creature's turn" (PFSRD2-Parser-m2bo). What the ability is decides its
place, not whether its glyph sits in the title or the description.
"""

import pytest

from pfsrd2.action import extract_action_type
from pfsrd2.creatures import process_defensive_ability

REACTION = '<span class="action" title="Reaction" role="img" aria-label="Reaction"></span>'
FREE = '<span class="action" title="Free Action" role="img" aria-label="Free Action"></span>'


def _place(name, description="", title_glyph=None, trigger=False):
    title_action = extract_action_type(title_glyph)[1] if title_glyph else None
    sections = [("Trigger", "An enemy moves.", None, None)] if trigger else []
    sb = {"defense": {}}
    process_defensive_ability((name, description, None, title_action), sections, sb)
    (place,) = sb["defense"]
    (ability,) = sb["defense"][place]
    return place, ability


@pytest.mark.parametrize(
    "description, title_glyph",
    [(REACTION, None), ("", REACTION)],
    ids=["glyph-in-description", "glyph-in-title"],
)
def test_a_reaction_is_reactive_wherever_its_glyph_sits(description, title_glyph):
    place, ability = _place("Attack of Opportunity", description, title_glyph)
    assert place == "reactive_abilities"
    assert ability["ability_type"] == "reactive"


def test_a_triggered_free_action_is_reactive():
    place, _ = _place("Master of Clouds", "", FREE, trigger=True)
    assert place == "reactive_abilities"


def test_an_untriggered_free_action_is_automatic():
    place, ability = _place("Shadow Escape", "", FREE)
    assert place == "automatic_abilities"
    assert ability["ability_type"] == "automatic"


def test_a_passive_ability_is_automatic():
    place, _ = _place("Ferocity", "It keeps fighting.")
    assert place == "automatic_abilities"


def test_a_triggered_one_action_ability_is_automatic():
    # Only reactions and free actions are reactive; a trigger alone is not enough.
    one = '<span class="action" title="Single Action" role="img" aria-label="Single Action"></span>'
    place, ability = _place("Shake It Off", "", one, trigger=True)
    assert ability["action_type"]["name"] == "One Action"
    assert "trigger" in ability
    assert place == "automatic_abilities"


def test_a_prerequisite_stays_on_its_reaction():
    # Pathfinder #154 prints "Mounted Defense [reaction] Prerequisite ...; Trigger ..."
    # (PFSRD2-Parser-pmkn). Unrecognised, "Prerequisite" split off as its own ability.
    title_action = extract_action_type(REACTION)[1]
    sections = [
        ("Prerequisite", "The herd-tender is mounted;", None, None),
        ("Trigger", "The herd-tender is targeted with an attack;", None, None),
        ("Effect", "The herd-tender gains a +2 circumstance bonus to AC.", None, None),
    ]
    sb = {"defense": {}}
    process_defensive_ability(("Mounted Defense", "", None, title_action), sections, sb)
    assert sections == []
    (ability,) = sb["defense"]["reactive_abilities"]
    assert ability["action_type"]["name"] == "Reaction"
    assert ability["prerequisite"] == "The herd-tender is mounted"
    assert ability["trigger"] == "The herd-tender is targeted with an attack"
