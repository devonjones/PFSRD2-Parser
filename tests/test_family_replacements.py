"""The bore worm's variants and the martial artist's moves (PFSRD2-Parser-plug), and same_count (-f793)."""

import copy
import json
from pathlib import Path

import pytest

from pfsrd2 import family_effects, family_replacements
from pfsrd2.family_effects import OFFENSE, same_count_pass
from pfsrd2.family_picks import family_picks_pass
from pfsrd2.family_replacements import REPLACEMENT_PICKS

_AUTOMATIC = "$.defense.automatic_abilities"
_REACTIVE = "$.defense.reactive_abilities"
_HP = "$.defense.hitpoints[*]"
_DATA = next(
    (p / "pfsrd2-data" for p in Path(__file__).resolve().parents if (p / "pfsrd2-data").is_dir()),
    Path("/nonexistent"),
)
_LINK = {"type": "link", "name": "Feint", "alt": "Feint", "game-obj": "Actions", "aonid": 2390}


@pytest.fixture(autouse=True)
def no_stores(monkeypatch, stub_trait_items):
    def rule(holder, edition):
        holder["ability"]["universal_monster_ability"] = {"edition": edition, "license": {}}

    monkeypatch.setattr(family_effects, "monster_ability_db_pass", rule)


def _ability(name, text="Printed.", category="offensive", **keys):
    return {"name": name, "text": text, "ability_category": category, "links": [], **keys}


def _family(aonid, name, edition, sections):
    sections = [{"name": s, "text": t, "abilities": a, "sections": []} for s, t, a in sections]
    monster_family = {"name": name, "changes": []}
    return {
        "aonid": aonid,
        "name": name,
        "edition": edition,
        "sections": sections,
        "monster_family": monster_family,
    }


def _worm_page():
    """Bestiary 3 p. 36."""
    counteracts = (
        "These worms avoid no magic. When a creature fails a save against Swarming Bites or "
        "Painful Bite, the worms also attempt a counteract check against a single spell affecting "
        "the creature (counteract level 3, counteract modifier +12)."
    )
    intro = "These qualities allow it to adapt rapidly to different environments, some extreme."
    substitutes = (
        "{0} worms are immune to {1} rather than to acid, and they substitute {1} for acid in all "
        "of their attacks and abilities."
    )
    necral = (
        "Necral worms have the undead trait and negative healing. They substitute negative damage "
        "for acid damage in all of their attacks and abilities, and they gain a weakness to "
        "positive damage in place of their weakness to water."
    )
    abilities = [
        _ability("Ice Worms", substitutes.format("Ice", "cold")),
        _ability("Lava Worms", substitutes.format("Lava", "fire")),
        _ability("Necral Worms", necral),
    ]
    abilities.append(_ability("Mage-Eater Worms", counteracts, "automatic", links=[_LINK]))
    struct = _family(221, "Bore Worm", "legacy", [("Variant Bore Worms", intro, abilities)])
    struct["sections"] = [{"name": "Habitat", "text": "", "sections": struct["sections"]}]
    return struct


_MOVE_TABLE = """For variety, use the following table to tweak an NPC's stats:

|  |  |  |
| --- | --- | --- |
| **NPC** | **Ability** | **Replace With** |
| Martial Student |  Fancy Footwork |  Hi-yah! |
| Tournament Combatant |  Work the Crowd  | Competitive Taunt |
| Mixed Martial Artist  | Any Stance Shift option  | Constant Feint Stance |
| Black Belt |  Blocking Counterattack  | Defensive Side Kick |
| Grandmaster |  One-Millimeter Punch | Blazing Gate |"""


def _martial_page():
    """NPC Core p. 75."""
    feint = (
        "This stance option replaces a different Stance Shift option (usually Secure Grapple "
        "Stance). +2 to attempts to Feint."
    )
    moves = [
        _ability("Blazing Gate"),
        _ability("Competitive Taunt"),
        _ability("Constant Feint Stance", feint, links=[_LINK]),
        _ability("Defensive Side Kick", category="reactive"),
        _ability("Kiai!"),
    ]
    dirty = [
        _ability("Concealed Spikes", category="reactive"),
        *(_ability(n) for n in ("Contraband Substance", "Illegal Bite", "Sand In Your Eye")),
    ]
    forbidden = [_ability(n) for n in ("Life Burn Aura", "Solar Surge", "Super Qi Blast")]
    sections = [
        (
            "Alternate Moves",
            _MOVE_TABLE,
            moves,
        ),
        (
            "Dirty Fighting",
            "You can give one of these dirty fighting tactics to any martial artist NPC.",
            dirty,
        ),
        (
            "Forbidden",
            "If the Forbidden Palm doesn't suit your grandmaster's style, swap it for one of the "
            "following moves—if you dare.",
            forbidden,
        ),
    ]
    return _family(540, "Martial Artist", "remastered", sections)


def _selects(struct):
    family_picks_pass(struct)
    return [c["effects"][0] for c in struct["monster_family"]["changes"]]


def _options(select):
    return {o["name"]: o["effects"] for o in select["selection"]["options"]}


def _worm(name):
    (select,) = _selects(_worm_page())
    return _options(select)[name]


def _values(effects):
    return {e["target"]: e["value"] for e in effects if e["operation"] == "replace"}


def test_one_variant_and_none_by_default():
    (select,) = _selects(_worm_page())
    assert list(_options(select)) == ["Ice Worms", "Lava Worms", "Necral Worms", "Mage-Eater Worms"]
    assert (select["selection"]["min"], select["selection"]["max"]) == (0, 1)
    assert "conditional" not in select


@pytest.mark.parametrize("name", ["Ice Worms", "Lava Worms", "Necral Worms", "Mage-Eater Worms"])
def test_a_variant_the_page_no_longer_prints_fails_loudly(name):
    page = _worm_page()
    (variants,) = page["sections"][0]["sections"]
    variants["abilities"] = [a for a in variants["abilities"] if a["name"] != name]
    with pytest.raises(AssertionError, match=f"Bore Worm: 0 abilities named '{name}'"):
        family_picks_pass(page)


@pytest.mark.parametrize(
    "name, dealt",
    [("Ice Worms", "cold"), ("Lava Worms", "fire"), ("Necral Worms", "negative")],
)
def test_a_variant_deals_its_damage_in_place_of_acid(name, dealt):
    values = _values(_worm(name))
    acid = "damage[?(@.damage_type=='acid')].damage_type"
    for held in (f"{OFFENSE}[*].attack", f"{OFFENSE}[*].ability", f"{_AUTOMATIC}[*]"):
        assert values[f"{held}.{acid}"] == dealt
    texts = {t: v for t, v in values.items() if t.endswith(".text")}
    # Bestiary 3 p. 36-37: the abilities that deal acid damage, and how much
    printed = {
        f"{OFFENSE}[?(@.name=='Swarming Bites')].ability.text": "3d6",
        f"{OFFENSE}[?(@.name=='Corrosive Wake')].ability.text": "3d6",
        f"{_AUTOMATIC}[?(@.name=='Viviparous Birth')].text": "5d10",
    }
    assert texts.keys() == printed.keys()
    for target, formula in printed.items():
        assert f"takes {formula} {dealt} damage (DC 2" in texts[target]
        assert "acid damage" not in texts[target]


@pytest.mark.parametrize("name, immune", [("Ice Worms", "cold"), ("Lava Worms", "fire")])
def test_ice_and_lava_worms_are_immune_to_their_own_damage(name, immune):
    values = _values(_worm(name))
    assert values[f"{_HP}.immunities[?(@.name=='acid')].name"] == immune
    assert not [t for t in values if "weaknesses" in t]


def test_necral_worms_are_undead_and_weak_to_positive_and_stay_immune_to_acid():
    effects = _worm("Necral Worms")
    values = _values(effects)
    assert values[f"{_HP}.weaknesses[?(@.name=='water')].name"] == "positive"
    assert not [t for t in values if "immunities" in t]
    traits = [e for e in effects if e["target"].startswith("$.creature_type.")]
    assert {e["target"] for e in traits} == {
        "$.creature_type.creature_types",
        "$.creature_type.traits",
    }
    assert {e.get("name") or e["item"]["name"] for e in traits} == {"Undead"}
    (healing,) = (e for e in effects if e["target"] == f"{_HP}.automatic_abilities")
    assert (healing["operation"], healing["item"]["name"]) == ("add_item", "negative healing")
    assert healing["item"]["ability_type"] == "automatic"
    assert healing["item"]["universal_monster_ability"] == {"edition": "legacy"}


def test_a_mage_eater_has_only_the_rule_of_its_paragraph():
    (add,) = _worm("Mage-Eater Worms")
    assert (add["operation"], add["target"]) == ("add_items", OFFENSE)
    assert (add["item"]["name"], add["item"]["ability_category"]) == ("Mage-Eater", "offensive")
    assert add["item"]["links"] == [_LINK]
    assert add["item"]["text"].startswith("When a creature fails a save against Swarming Bites")
    assert add["item"]["text"].endswith("(counteract level 3, counteract modifier +12).")


# NPC Core p. 75, the table and the Forbidden Palm sentence: (select, new, its list, what it replaces)
_SWAPS = [
    (0, "Kiai!", OFFENSE, "Fancy Footwork"),
    (1, "Competitive Taunt", OFFENSE, "Work The Crowd"),
    (3, "Defensive Side Kick", _REACTIVE, "Blocking Counterattack"),
    (4, "Blazing Gate", OFFENSE, "One-Millimeter Punch"),
    (6, "Life Burn Aura", OFFENSE, "Forbidden Palm"),
    (6, "Solar Surge", OFFENSE, "Forbidden Palm"),
    (6, "Super Qi Blast", OFFENSE, "Forbidden Palm"),
]


@pytest.mark.parametrize("position, new, target, replaced", _SWAPS)
def test_a_move_takes_the_place_of_the_printed_one(position, new, target, replaced):
    select = _selects(_martial_page())[position]
    assert select["conditional"] == f"{target}[?(@.name=='{replaced}')] != null"
    add, remove = _options(select)[new]
    assert (add["operation"], add["target"], add["item"]["name"]) == ("add_items", target, new)
    assert remove == {"operation": "remove_item", "target": target, "name": replaced}
    assert (select["selection"]["min"], select["selection"]["max"]) == (0, 1)
    assert replaced in select["selection"]["description"]


@pytest.mark.parametrize(
    "replaced",
    [
        "Fancy Footwork",
        "Work the Crowd",
        "Any Stance Shift option",
        "Blocking Counterattack",
        "One-Millimeter Punch",
        "Forbidden Palm",
    ],
)
def test_a_page_that_replaces_another_move_fails_loudly(replaced):
    page = _martial_page()
    for section in page["sections"]:
        section["text"] = section["text"].replace(replaced, "Another Move")
    with pytest.raises(AssertionError, match=f"Martial Artist: no longer says .*{replaced}"):
        family_picks_pass(page)


@pytest.mark.parametrize(
    "name, printed",
    [
        ("Ice Worms", "substitute cold"),
        ("Lava Worms", "immune to fire"),
        ("Necral Worms", "weakness to positive"),
    ],
)
def test_a_variant_that_print_changes_fails_loudly(name, printed):
    page = _worm_page()
    (variants,) = page["sections"][0]["sections"]
    (ability,) = (a for a in variants["abilities"] if a["name"] == name)
    ability["text"] = ability["text"].replace(printed, "sonic")
    with pytest.raises(AssertionError, match=f"{name}: no longer says"):
        family_picks_pass(page)


def test_each_row_of_the_table_is_a_pick_of_its_own():
    selects = _selects(_martial_page())
    for position, npc in enumerate(
        (
            "Martial Student",
            "Tournament Combatant",
            "Mixed Martial Artist",
            "Black Belt",
            "Grandmaster",
        )
    ):
        assert selects[position]["selection"]["description"].startswith(f"For the {npc}: ")
    assert selects[0]["selection"]["description"] == (
        'For the Martial Student: Kiai! replaces Fancy Footwork. The table calls it "Hi-yah!".'
    )


def test_any_martial_artist_can_fight_dirty_with_one_tactic():
    dirty = _selects(_martial_page())[5]
    options = _options(dirty)
    assert list(options) == [
        "Concealed Spikes",
        "Contraband Substance",
        "Illegal Bite",
        "Sand In Your Eye",
    ]
    assert dirty["selection"]["max"] == 1 and "conditional" not in dirty
    assert all([e["operation"] for e in effects] == ["add_items"] for effects in options.values())


_STANCES = {
    "Secure Grapple Stance": "2d4+8",
    "Elbow Knockout Stance": "2d6+8",
    "Thrashing Barrage Stance": "2d8+8",
}


@pytest.mark.parametrize("replaced", _STANCES)
def test_the_feint_stance_takes_the_place_of_one_stance(replaced):
    select = _selects(_martial_page())[2]
    shift = f"{OFFENSE}[?(@.name=='Stance Shift')].ability"
    assert select["conditional"] == f"{shift} != null"
    assert select["selection"]["max"] == 1
    assert list(_options(select)) == [f"Replace {stance}" for stance in _STANCES]
    text, dealt, link = _options(select)[f"Replace {replaced}"]
    assert (text["target"], dealt["target"]) == (f"{shift}.text", f"{shift}.damage")
    kept = {stance: formula for stance, formula in _STANCES.items() if stance != replaced}
    intro, *lines = text["value"].split("\n")
    assert intro.startswith("The mixed martial artist enters a stance of their choice")
    assert lines[-1] == "* **Constant Feint Stance** +2 to attempts to Feint."
    assert {line.split("**")[1] for line in lines[:-1]} == kept.keys()
    for stance, formula in kept.items():
        assert any(stance in line and f"{formula} bludgeoning" in line for line in lines)
    assert {d["formula"] for d in dealt["value"]} == set(kept.values())
    assert {d["damage_type"] for d in dealt["value"]} == {"bludgeoning"}
    assert (link["operation"], link["target"], link["item"]) == (
        "add_item",
        f"{shift}.links",
        _LINK,
    )


def test_a_feint_stance_that_prints_another_rule_fails_loudly():
    struct = _martial_page()
    struct["sections"][0]["abilities"][2]["text"] = "+2 to attempts to Feint."
    with pytest.raises(AssertionError, match="Constant Feint Stance"):
        family_picks_pass(struct)


def test_a_repeated_move_fails_loudly():
    struct = _martial_page()
    abilities = struct["sections"][0]["abilities"]
    abilities.append(copy.deepcopy(abilities[0]))
    with pytest.raises(AssertionError, match="one name twice"):
        family_picks_pass(struct)


def test_a_pick_that_brings_printed_numbers_goes_before_elite():
    selects = _selects(_worm_page()) + _selects(_martial_page())
    told = [
        i for i, s in enumerate(selects) if "before Elite or Weak" in s["selection"]["description"]
    ]
    # The worms, the stance, Blazing Gate and the forbidden moves: a text or DC of print's
    assert told == [0, 3, 5, 7]


def _printed(path, name):
    """The text and damage of a creature's own ability."""
    creature = json.loads((_DATA / path).read_text())["stat_block"]
    held = [a["ability"] for a in creature["offense"]["offensive_actions"] if "ability" in a]
    held += creature["defense"].get("automatic_abilities", [])
    (ability,) = (a for a in held if a["name"] == name)
    return ability


_needs_data = pytest.mark.skipif(not _DATA.is_dir(), reason="needs pfsrd2-data beside the parser")


@_needs_data
@pytest.mark.parametrize(
    "creature, name",
    [
        ("bore_worm_swarm", "Swarming Bites"),
        ("empress_bore_worm", "Corrosive Wake"),
        ("empress_bore_worm", "Viviparous Birth"),
    ],
)
def test_a_worms_new_text_is_its_own_but_for_the_damage_type(creature, name):
    (text,) = (t for k, t in family_replacements._ACID_TEXTS.items() if f"'{name}'" in k)
    assert text.format("acid") == _printed(f"monsters/bestiary_3/{creature}.json", name)["text"]


@_needs_data
def test_the_stances_kept_are_the_creatures_own():
    shift = _printed("npcs/npc_core/mixed_martial_artist.json", "Stance Shift")
    lines = [f"* **{n}** {line}" for n, (line, _) in family_replacements._STANCES.items()]
    assert "\n".join([family_replacements._ENTERS_A_STANCE, *lines]) == shift["text"]
    dealt = [formula for _, formula in family_replacements._STANCES.values()]
    assert dealt == [d["formula"] for d in shift["damage"]]


def _paired(*slugs, most=3, last=3):
    selections = [{"max": most, **({"same_count": slug} if slug else {})} for slug in slugs]
    selections[-1]["max"] = last
    effects = [{"selection": selection} for selection in selections]
    changes = [{"effects": [effect]} for effect in effects] + [{"text": "No effects"}]
    return {"name": "Lich", "monster_family": {"changes": changes}}


def test_a_same_count_slug_is_on_two_selects():
    same_count_pass(_paired("heads", None, "heads"))
    same_count_pass({"name": "Aeon", "monster_family": {}})


@pytest.mark.parametrize("slugs", [("heads",), ("heads", "heads", "heads"), ("heads", "head")])
def test_a_same_count_slug_that_is_not_on_two_selects_fails_loudly(slugs):
    with pytest.raises(AssertionError, match="Lich: same_count 'heads' is not a pair"):
        same_count_pass(_paired(*slugs))


def test_two_selects_of_a_same_count_slug_with_different_limits_fail_loudly():
    with pytest.raises(AssertionError, match=r"is not a pair with one max: \[8, 7\]"):
        same_count_pass(_paired("abilities", "abilities", most=8, last=7))


def test_the_replacements_are_for_two_families():
    assert set(REPLACEMENT_PICKS) == {221, 540}
