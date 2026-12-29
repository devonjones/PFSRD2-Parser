"""The effects and selects that a monster family's changes are built from."""

import copy

from pfsrd2.ability_placement import CATEGORY_TARGETS
from universal.universal import build_object


def add_ability(ability, target):
    # add_items, not add_item: it wraps an offensive ability
    return {"target": target, "operation": "add_items", "item": copy.deepcopy(ability)}


def add_spells(spells):
    # As a creature holds it: the engine makes a bare spell block an ability
    action = build_object(
        "stat_block_section",
        "offensive_action",
        spells["name"],
        {"offensive_action_type": "spells", "spells": spells},
    )
    return add_ability(action, CATEGORY_TARGETS["offensive"])


def select_change(
    text,
    options,
    description,
    *,
    target=CATEGORY_TARGETS["offensive"],
    category="abilities",
    bounds=(0, 1),
):
    return {
        "type": "stat_block_section",
        "subtype": "change",
        "text": text,
        "change_category": category,
        "effects": [build_select(target, options, description, bounds)],
    }


def build_select(target, options, description, bounds=(0, 1)):
    """No option is a default: with no answer, the engine must add nothing."""
    low, high = bounds
    return {
        "target": target,
        "operation": "select",
        "selection": {
            "type": "select",
            "min": low,
            "max": high,
            "options": options,
            "description": description,
        },
    }


def add_protection(item, category, span=""):
    effect = {
        "target": f"$.defense.hitpoints[*].{category}",
        "operation": "add_item",
        "item": item,
    }
    if span:
        effect["conditional"] = span
    return effect
