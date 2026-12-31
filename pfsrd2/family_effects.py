"""The effects and selects that a monster family's changes are built from."""

import copy
from collections import defaultdict
from collections.abc import Callable
from typing import NamedTuple

from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.enrichment.change_extractor import name_filter
from pfsrd2.enrichment.level_scaling import level_conditional, level_runs
from universal.monster_ability import monster_ability_db_pass
from universal.universal import build_object, walk_sections

LEVEL = "$.creature_type.level"
OFFENSE = CATEGORY_TARGETS["offensive"]
HP = "$.defense.hitpoints[*]"
SPEEDS = "$.offense.speed.movement"
BEFORE_ELITE = "Pick this before Elite or Weak, because it brings print's numbers."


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


class Pick(NamedTuple):
    """One select. `text` is the page's own sentence, which must be on it."""

    text: str
    # The abilities, or (option name, ability, DC column) for a named variant, or what `option` takes
    offered: tuple
    notes: str = ""
    most: int | None = None  # None: as many as are offered
    conditional: str = ""
    # (struct, one of `offered`) -> the option, for a pick that builds its own
    option: Callable[[dict, str | tuple], dict] | None = None
    # A slug that this pick shares with the one other pick that must have as many picks
    same_count: str = ""


def by_level(effect, value):
    """effect(value(level)) for each span of levels with one value; none where that is None."""
    for low, high, result in level_runs(value):
        if result is not None:
            yield {**effect(result), "conditional": level_conditional(low, high)}


def damage(formula, damage_type, **more):
    return {
        "type": "stat_block_section",
        "subtype": "attack_damage",
        "formula": str(formula),
        "damage_type": damage_type,
        **more,
    }


def grab(**more):
    """The "plus Grab" of a Strike's damage."""
    return {"type": "stat_block_section", "subtype": "attack_damage", "effect": "Grab", **more}


def add_item(target, item, **more):
    return {"target": target, "operation": "add_item", "item": item, **more}


def strike_damage(strikes, damage_type, value, **more):
    """Extra damage on every Strike that `strikes`, a filter, leaves."""
    target = f"{OFFENSE}{strikes}.attack.damage"
    return list(by_level(lambda v: add_item(target, damage(v, damage_type, **more)), value))


def protection(subtype, name, value=None, **keys):
    if value is not None:
        keys["value"] = value
    category = {"immunity": "immunities", "weakness": "weaknesses", "resistance": "resistances"}
    return add_protection(
        build_object("stat_block_section", subtype, name, keys), category[subtype]
    )


def speed(movement_type, name, feet=None, **more):
    """An effect that adds a Speed. Without `feet`, `more` says where its value comes from."""
    keys = {"movement_type": movement_type, "value": feet, "unit": "feet"}
    if feet is None:
        del keys["value"]
    return add_item(SPEEDS, build_object("stat_block_section", "speed", name, keys), **more)


def loses(category, *names):
    return {"target": f"{HP}.{category}", "operation": "remove_item", "names": list(names)}


def adjust(target, value):
    return {"target": target, "operation": "adjustment", "value": value}


def larger():
    """One size up, in the traits too."""
    return {"target": "$.creature_type.size", "operation": "size_increment", "value": 1}


def fill(target, value):
    """Set what is not there yet."""
    return {"target": target, "operation": "fill", "value": value}


def replace(target, value, **more):
    return {"target": target, "operation": "replace", "value": value, **more}


def bare_ability(name, ability_type, **keys):
    keys = {"ability_type": ability_type, **keys}
    return build_object("stat_block_section", "ability", name, keys)


def universal_ability(name, ability_type, edition, **keys):
    """An ability that its page only names, with its universal rule."""
    ability = bare_ability(name, ability_type, **keys)
    holder = {"ability": ability}
    monster_ability_db_pass(holder, edition)
    # The family's own license covers it: the licenses are merged by now
    ability["universal_monster_ability"].pop("license", None)
    return ability


def same_count_pass(struct):
    """Check that each same_count slug is on two selects that allow as many picks as each other."""
    most = defaultdict(list)
    for effect in family_effects(struct):
        selection = effect.get("selection", {})
        if "same_count" in selection:
            most[selection["same_count"]].append(selection["max"])
    for slug, pair in most.items():
        assert (
            len(pair) == 2 and pair[0] == pair[1]
        ), f"{struct['name']}: same_count {slug!r} is not a pair with one max: {pair}"


def family_effects(struct):
    """Every effect of every change."""
    return [e for c in struct["monster_family"].get("changes", []) for e in c.get("effects", [])]


def line_effects(struct, line):
    """The effects of the one change that says `line`."""
    found = [c for c in struct["monster_family"]["changes"] if line in c["text"]]
    assert len(found) == 1, f"{struct['name']}: {len(found)} changes say {line!r}"
    return found[0].get("effects", [])


def own_abilities(struct):
    """name -> (target, ability) of what the family always gives."""
    return {
        e["item"]["name"]: (e["target"], e["item"])
        for e in family_effects(struct)
        if e["operation"] == "add_items" and "item" in e
    }


def one_own_ability(struct, name):
    """(target, ability) of what the family always gives, once, under this name."""
    found = [
        (e["target"], e["item"])
        for e in family_effects(struct)
        if e["operation"] == "add_items" and e.get("item", {}).get("name") == name
    ]
    assert len(found) == 1, f"{struct['name']}: gives {name!r} {len(found)} times"
    return found[0]


def reword_own(struct, name, field, old, new):
    """Replace a text of the family's own ability with one that says `new` for `old`."""
    target, ability = one_own_ability(struct, name)
    assert ability[field].count(old) == 1, f"{name}: not once {old!r} in {ability[field]!r}"
    holder = ".ability" if target == OFFENSE else ""
    path = f"{target}{name_filter(name)}{holder}.{field}"
    return replace(path, ability[field].replace(old, new))


def removes(target, name):
    return {"target": target, "operation": "remove_item", "name": name}


def page_abilities(struct, name):
    return [
        a
        for s in walk_sections(struct["sections"])
        for a in s.get("abilities", ())
        if a["name"] == name
    ]


def page_ability(struct, name):
    found = page_abilities(struct, name)
    assert len(found) == 1, f"{struct['name']}: {len(found)} abilities named {name!r}, not one"
    return found[0]


def assert_printed(struct, words):
    """Fail if the page no longer says what an option takes for granted."""
    page = " ".join(" ".join(s.get("text", "") for s in walk_sections(struct["sections"])).split())
    assert words in page, f"{struct['name']}: no longer says {words!r}"
