"""The picks of the families that print a list of abilities to give a member (PFSRD2-Parser-qgrz, -oomf)."""

import json
import re
from pathlib import Path

import pytest

from pfsrd2 import family_effects, family_picks, family_undead
from pfsrd2.ability_dcs import level_dc_text, save_fills
from pfsrd2.enrichment import change_extractor
from pfsrd2.enrichment.level_scaling import extract_level_scaling
from pfsrd2.family_picks import _PICKS, UNARMED, family_picks_pass
from tests.aon_data import aon_data
from tests.test_monster_family_grants_pipeline import (  # noqa: F401 (no_model is a fixture)
    needs_site,
    no_model,
    parse_edited_page,
)
from tests.test_monster_family_labels import _beheaded

_LEVEL = "$.creature_type.level"
_LEVEL_TERM = re.compile(r"\$\.creature_type\.level (>=|<=) (-?\d+)")


def _holds(conditional, level):
    terms = conditional.split(" && ") if conditional else []
    matches = [_LEVEL_TERM.fullmatch(t) for t in terms]
    assert all(matches), conditional
    return all(level >= int(m[2]) if m[1] == ">=" else level <= int(m[2]) for m in matches)


def _formulas(effects, level):
    """The damage these effects add for a creature of this level."""
    held = [e for e in effects if _holds(e["conditional"], level)]
    return [e["item"]["formula"] for e in held]


@pytest.fixture
def family(tmp_path, monkeypatch):
    def parse(aonid):
        return parse_edited_page(aonid, _beheaded, tmp_path, monkeypatch)

    return parse


def _selects(struct):
    """The effect of each pick, which the pass puts after the family's other changes."""
    changes = struct["monster_family"]["changes"][-len(_PICKS[struct["aonid"]]) :]
    return [c["effects"][0] for c in changes]


def _options(select):
    return {o["name"]: o["effects"] for o in select["selection"]["options"]}


@needs_site
@pytest.mark.parametrize("aonid", sorted(_PICKS))
def test_each_printed_ability_is_offered_and_none_is_picked(family, aonid):
    struct = family(aonid)
    for effect, pick in zip(_selects(struct), _PICKS[aonid], strict=True):
        select = effect["selection"]
        names = [o if isinstance(o, str) else o[0] for o in pick.offered]
        assert [o["name"] for o in select["options"]] == names
        assert not any("default" in o for o in select["options"])
        assert all(o.get("effects") or o.get("choose_deity") for o in select["options"])
        assert (select["min"], select["max"]) == (0, pick.most or len(names))
        assert select["description"] == pick.notes


@needs_site
def test_only_the_named_water_elementals_are_offered_vent_steam(family):
    (vent_steam,) = _selects(family(45))
    assert vent_steam["conditional"] == (
        "$.creature_type.traits[?(@.name=='Cold')] != null && "
        "$.creature_type.traits[?(@.name=='Water')] != null && "
        "$.offense.offensive_actions[?(@.name=='Freeze Shell')] == null"
    )


@needs_site
def test_only_the_greater_shadow_is_offered_inhabit(family):
    others, inhabit = _selects(family(89))
    assert "conditional" not in others
    assert "Divine Innate Spells" in inhabit["conditional"]


@needs_site
@pytest.mark.parametrize("aonid, name, gained", [(103, "Unkillable", 1), (220, "Giant", 2)])
def test_what_raises_the_level_comes_before_what_reads_it(family, aonid, name, gained):
    select = _selects(family(aonid))[0]
    first = select["selection"]["options"][0]
    assert first["name"] == name
    assert first["effects"][0] == {
        "target": "$.creature_type.level",
        "operation": "adjustment",
        "value": gained,
    }


@needs_site
@pytest.mark.parametrize("aonid", [103, 487])
def test_putrid_stench_has_one_of_two_dcs_and_unkillable_corrects_it(family, aonid):
    abilities, stench = _selects(family(aonid))
    assert stench["selection"]["max"] == 1
    columns = ("moderate", "high")
    for column, (add, fill) in zip(columns, _options(stench).values(), strict=True):
        assert [s["text"] for s in add["item"]["saving_throw"]] == [level_dc_text(column)]
        assert fill["value_from"] == f"$.creature_type.level | {column}_spell_dc_for_level"
    # Picked before Unkillable, it has the DC of the old level
    corrected = _options(abilities)["Unkillable"][-2:]
    for column, effect in zip(columns, corrected, strict=True):
        assert effect["operation"] == "replace"
        assert level_dc_text(column) in effect["target"]
        assert effect["value_from"] == f"$.creature_type.level | {column}_spell_dc_for_level"


@needs_site
@pytest.mark.parametrize(
    "aonid, name, value_from",
    [
        (92, "Explosive Death", "moderate_spell_dc_for_level"),
        (472, "Explosive Death", "moderate_spell_dc_for_level"),
        (92, "Bone Storm", "dc_for_level + 2"),
        (92, "Frozen", "dc_for_level"),
        (103, "Disgusting Pustules", "moderate_spell_dc_for_level"),
        (103, "Plague-Ridden", "high_spell_dc_for_level"),
        (487, "Plague-Ridden", "high_spell_dc_for_level"),
        (220, "Whispering", "moderate_spell_dc_for_level"),
        (318, "Fetid Breath", "high_spell_dc_for_level"),
        (575, "Backfire", "dc_for_level"),
    ],
)
def test_a_printed_dc_rule_comes_with_its_option(family, aonid, name, value_from):
    effects = _options(_selects(family(aonid))[0])[name]
    fills = [e["value_from"] for e in effects if e["operation"] == "fill"]
    assert fills == [f"$.creature_type.level | {value_from}"]


@needs_site
def test_an_ability_without_a_printed_dc_gets_none(family):
    options = _options(_selects(family(220))[0])
    for name in ("Bleeding", "Fiendish"):
        (add,) = options[name]
        assert "saving_throw" not in add["item"]


@needs_site
def test_the_tar_zombie_is_offered_its_three_abilities_with_their_tar_rules(family):
    options = _options(_selects(family(303))[0])
    assert list(options) == ["Unkillable", "Feast", "Persistent Limbs"]
    assert "tar ooze that created it" in options["Feast"][0]["item"]["text"]
    assert "strand of tar" in options["Persistent Limbs"][0]["item"]["text"]


@needs_site
@pytest.mark.parametrize("aonid", [223, 575])
def test_a_malfunction_has_no_colon(family, aonid):
    struct = family(aonid)
    for name, effects in _options(_selects(struct)[0]).items():
        assert not name.endswith(":")
        assert effects[0]["item"]["name"] == name
        assert not effects[0]["item"]["text"].startswith(":")


@needs_site
def test_the_spit_keeps_its_printed_text(family):
    effects = _options(_selects(family(103))[0])["Spitting Zombie"]
    text = effects[0]
    assert "spend 1 action to cough up enough acid" in text["item"]["text"]
    assert effects[1]["item"]["attack"]["weapon"] == "spit"


def _part(subtype, **keys):
    return {"type": "stat_block_section", "subtype": subtype, **keys}


def _dice(formula, damage_type, **keys):
    return _part("attack_damage", formula=formula, damage_type=damage_type, **keys)


def _extra(target, item, conditional=""):
    return {"target": target, "operation": "add_item", "item": item, "conditional": conditional}


_ATTACKS = "$.offense.offensive_actions"


def test_the_spit_is_a_strike_with_the_zombies_highest_attack_bonus(no_stores):
    strike, *rest = family_picks._spitting_zombie("legacy")
    attack = _part(
        "attack",
        name="Ranged",
        attack_type="ranged",
        weapon="spit",
        action_type=_part("action_type", name="One Action"),
        bonus=_part("attack_bonus", bonuses=[0, -5, -10]),
        traits=[{**change_extractor.trait_item("Range"), "value": "30 feet"}],
        damage=[],
    )
    action = _part("offensive_action", name="Ranged", offensive_action_type="attack", attack=attack)
    assert strike == _extra(_ATTACKS, action, f"{_ATTACKS}[*].attack != null")
    spit = f"{_ATTACKS}[?(@.attack.weapon=='spit')].attack"
    highest = f"{_ATTACKS}[*].attack.bonus.bonuses[0] | max"
    assert rest[:3] == [
        {"target": f"{spit}.bonus.bonuses[{i}]", "operation": "replace", "value_from": value}
        for i, value in enumerate((highest, f"{highest} - 5", f"{highest} - 10"))
    ]
    first, second, *_ = rest[3:]
    assert first == _extra(f"{spit}.damage", _dice("1d6", "acid"), f"{_LEVEL} <= 2")
    assert second == _extra(
        f"{spit}.damage", _dice("1d12", "acid"), f"{_LEVEL} >= 3 && {_LEVEL} <= 5"
    )
    critical = [e for e in rest[3:] if "persistent" in e["item"]]
    notes = {"persistent": True, "notes": "on a critical hit"}
    assert critical[0] == _extra(
        f"{spit}.damage", _dice("1d4", "acid", **notes), f"{_LEVEL} >= 3 && {_LEVEL} <= 5"
    )
    assert _formulas(rest[3:], 2) == ["1d6"]
    assert _formulas(rest[3:], 3) == ["1d12", "1d4"]
    assert _formulas(rest[3:], 9) == ["3d12", "3d4"]


def test_the_extra_damage_of_a_skeleton_is_of_its_printed_type():
    fire = family_picks._blaze("legacy")[3]
    assert fire == _extra(
        f"{_ATTACKS}[*].attack.damage", _dice("1", "fire", persistent=True), f"{_LEVEL} <= 3"
    )
    thorns = family_picks._skeleton_of_roses("legacy")[0]
    target = f"{_ATTACKS}[?(@.attack.weapon=='claw')].attack.damage"
    assert thorns == _extra(target, _dice("1", "piercing"), f"{_LEVEL} <= 5")
    storm = family_picks._bone_storm("legacy")[0]
    target = f"{_ATTACKS}[?(@.name=='Bone Storm')].ability.damage"
    assert storm == _extra(target, _dice("1d6", "slashing"), f"{_LEVEL} >= 2 && {_LEVEL} <= 3")


def test_the_beheadeds_strikes_also_grab():
    assert family_picks._entangling("legacy") == [
        {
            "target": f"{_ATTACKS}[*].attack.damage",
            "operation": "add_item",
            "item": _part("attack_damage", effect="Grab"),
        }
    ]


def test_nimble_dodge_is_worded_as_creatures_print_it():
    dodge = family_picks._nimble("legacy")[-1]["item"]
    assert dodge == _part(
        "ability",
        name="Nimble Dodge",
        ability_type="reactive",
        action_type=_part("action_type", name="Reaction"),
        trigger="A creature targets the skeleton with an attack and the skeleton can see the "
        "attacker.",
        requirement="The skeleton is not encumbered.",
        effect="The skeleton gains a +2 circumstance bonus to AC against the triggering attack.",
    )


def test_a_speed_a_resistance_and_a_modifier_are_whole_objects():
    (fly,) = family_picks._STATISTIC_EFFECTS["Crumbling Bones"]("legacy")
    assert fly == {
        "target": "$.offense.speed.movement",
        "operation": "add_item",
        "item": _part("speed", name="fly 20 feet", movement_type="fly", value=20, unit="feet"),
    }
    acid, ages = family_picks._lacquered("legacy")
    assert acid["item"] == _part("resistance", name="acid", value=5)
    assert ages["target"] == "$.defense.saves.modifiers"
    assert (ages["item"]["type"], ages["item"]["subtype"]) == ("stat_block_section", "modifier")


def test_an_aquatic_skeletons_ambush_costs_one_action(no_stores):
    ambush = family_picks._aquatic_bones("legacy")[-1]["item"]
    assert ambush["ability_type"] == "offensive"
    assert ambush["action_type"] == _part("action_type", name="One Action")


def test_unkillable_reads_the_new_level(no_stores):
    level, *rest = family_picks._unkillable("legacy")
    assert level == {"target": _LEVEL, "operation": "adjustment", "value": 1}
    stench = "$.defense.automatic_abilities[?(@.name=='Putrid Stench')].saving_throw"
    assert rest[-2:] == [
        {
            "target": f"{stench}[?(@.text=='{level_dc_text(column)}')].dc",
            "operation": "replace",
            "value_from": f"{_LEVEL} | {column}_spell_dc_for_level",
        }
        for column in ("moderate", "high")
    ]


def test_every_statistic_change_belongs_to_an_offered_ability():
    offered = {
        o if isinstance(o, str) else o[1] for ps in _PICKS.values() for p in ps for o in p.offered
    }
    assert set(family_picks._STATISTIC_EFFECTS) <= offered


def test_strike_damage_follows_the_level():
    fire = [e for e in family_picks._blaze("legacy") if e["target"].endswith("attack.damage")]
    assert [_formulas(fire, level) for level in (-1, 3, 4, 13, 25)] == [
        ["1"],
        ["1"],
        ["2"],
        ["6"],
        ["12"],
    ]
    thorns = family_picks._skeleton_of_roses("legacy")
    claw = [e for e in thorns if "'claw'" in e["target"]]
    assert [_formulas(claw, level) for level in (-1, 5, 6, 13)] == [["1"], ["1"], ["2"], ["4"]]


def test_a_bone_storm_deals_no_damage_at_level_1_or_lower():
    storm = family_picks._bone_storm("legacy")
    assert [_formulas(storm, level) for level in (-1, 1, 2, 3, 11)] == [
        [],
        [],
        ["1d6"],
        ["1d6"],
        ["5d6"],
    ]


def test_unkillable_has_its_printed_minimums():
    effects = family_picks._unkillable("legacy")
    (weakness,) = [e for e in effects if e.get("item", {}).get("name") == "critical hits"]
    assert weakness["target"] == "$.defense.hitpoints[*].weaknesses"
    assert weakness["item"]["level_value"] == {"times": 2, "minimum": 6}
    assert "conditional" not in weakness
    assert effects[1]["target"] == "$.defense.hitpoints[*].weaknesses"
    assert (effects[1]["operation"], effects[1]["names"]) == ("remove_item", ["slashing"])
    (resistance,) = [e for e in effects if e.get("item", {}).get("name") == "all damage"]
    assert resistance["item"]["level_value"] == {"times": 1, "minimum": 3}


def _change(effect):
    """One statistic change, short: ("weaknesses", "add_item", "fire", 5)."""
    item = effect.get("item", {})
    what = item.get("name") or item.get("effect") or effect.get("names") or effect.get("name")
    value = effect.get("value", item.get("value"))
    added = effect["operation"] in ("add_item", "add_items", "remove_item")
    target = effect["target"].split(".")[-1] if added else effect["target"]
    return target, effect["operation"], what, value


@pytest.fixture
def no_stores(monkeypatch, stub_trait_items):
    """The universal rules and the traits, without the databases that CI does not have."""

    def rule(holder, _edition):
        holder["ability"]["universal_monster_ability"] = {"name": "Rule", "license": {}}

    monkeypatch.setattr(family_effects, "monster_ability_db_pass", rule)
    for module in (family_picks, family_undead):
        monkeypatch.setattr(module, "trait_item", change_extractor.trait_item)
    monkeypatch.setattr(family_picks, "ability_target", lambda _: "$.interaction_abilities")


@pytest.mark.parametrize(
    "name, changes",
    [
        (
            "Bloody",
            [("automatic_abilities", "add_item", "fast healing", None)],
        ),
        (
            "Frozen",
            [
                ("immunities", "add_item", "cold", None),
                ("weaknesses", "add_item", "fire", 5),
                ("resistances", "remove_item", ["fire"], None),
            ],
        ),
        ("Rotten", [("resistances", "remove_item", ["piercing", "slashing"], None)]),
        (
            "Lacquered",
            [
                ("resistances", "add_item", "acid", 5),
                (
                    "modifiers",
                    "add_item",
                    "+2 status bonus vs. effects that age or erode the target",
                    None,
                ),
            ],
        ),
        ("Crumbling Bones", [("movement", "add_item", "fly 20 feet", 20)]),
        (
            "Aquatic Bones",
            [
                ("movement", "add_item", "swim 20 feet", 20),
                ("creature_types", "add_item", "Aquatic", None),
                ("traits", "add_item", "Aquatic", None),
                ("offensive_actions", "add_items", "Aquatic Ambush", None),
            ],
        ),
        (
            "Nimble",
            [
                (
                    "$.offense.speed.movement[?(@.movement_type=='walk')].value",
                    "adjustment",
                    None,
                    10,
                ),
                ("movement", "add_item", "climb 20 feet", 20),
                ("reactive_abilities", "add_items", "Nimble Dodge", None),
            ],
        ),
        ("Unholy Speed", [("$.offense.speed.movement[*].value", "adjustment", None, 10)]),
        ("Entangling", [("damage", "add_item", "Grab", None)]),
        (
            "Giant",
            [
                ("$.creature_type.level", "adjustment", None, 2),
                ("$.creature_type.size", "replace", None, "Medium"),
                (
                    "traits",
                    "remove_item",
                    ["Tiny", "Small", "Large", "Huge", "Gargantuan"],
                    None,
                ),
                ("traits", "add_item", "Medium", None),
            ],
        ),
    ],
)
def test_an_option_changes_the_statistics_print_says(no_stores, name, changes):
    effects = family_picks._STATISTIC_EFFECTS[name]("legacy")
    for item in [e["item"] for e in effects if e["target"].endswith("reactive_abilities")]:
        assert item["ability_type"] == "reactive"
    assert [_change(e) for e in effects] == changes


def test_a_blazing_skeleton_trades_its_cold_resistance_for_a_weakness():
    changes = [_change(e) for e in family_picks._blaze("legacy")][:3]
    assert changes == [
        ("immunities", "add_item", "fire", None),
        ("weaknesses", "add_item", "cold", 5),
        ("resistances", "remove_item", ["cold"], None),
    ]


def test_fast_healing_follows_the_level_and_keeps_no_license(no_stores):
    (healing,) = family_picks._bloody("legacy")
    assert healing["item"]["ability_type"] == "automatic"
    assert healing["target"] == "$.defense.hitpoints[*].automatic_abilities"
    assert healing["item"]["level_value"] == {"times": 1}
    assert not {"conditional", "value_from"} & healing.keys()
    assert "license" not in healing["item"]["universal_monster_ability"]


def test_a_plague_is_a_fortitude_save():
    plague = {"name": "Plague-Ridden", "text": "It carries zombie rot."}
    save_fills(plague, "$.defense.automatic_abilities", "high")
    assert [s["save_type"] for s in plague["saving_throw"]] == ["Fort"]


def _option(aonid, name, text, **keys):
    struct = {"name": "Family", "aonid": aonid, "edition": "legacy"}
    ability = {"name": name, "text": text, **keys}
    return family_picks._option(struct, {name: ability}, name)["effects"]


def test_the_damage_of_an_option_grows_with_the_level(no_stores):
    scaling = {"per_levels": 1, "increment": "1d6", "start_level": 1, "additive": True}
    damage = {"formula": "1d6", "damage_type": "poison", "level_scaling": scaling}
    add, *replaced = _option(318, "Reek", "It smells.", damage=[damage])
    assert add["operation"] == "add_items"
    at_3 = [e["value"] for e in replaced if _holds(e["conditional"], 3)]
    assert at_3 == ["4d6"]


@pytest.mark.parametrize("aonid, name", [(92, "Bone Storm"), (103, "Spitting Zombie")])
def test_damage_that_is_added_by_level_is_not_added_twice(no_stores, aonid, name):
    damage = {"formula": "1d6", "damage_type": "slashing"}
    add, *_ = _option(aonid, name, "It spins.", damage=[damage])
    assert "damage" not in add["item"]


def test_every_statistic_change_comes_with_its_option(no_stores):
    for name, changes in family_picks._STATISTIC_EFFECTS.items():
        effects = _option(0, name, "It has a gift.")
        assert [e for e in changes("legacy") if e not in effects] == [], name


def test_the_lifesense_option_adds_a_sense(no_stores):
    text = "The beheaded has imprecise lifesense out to 60 feet."
    (add,) = _option(220, "Lifesense", text, universal_monster_ability={"name": "Rule"})
    assert add["target"] == "$.senses.special_senses"
    assert add["item"]["name"] == "lifesense"


def test_the_level_is_raised_before_the_ability_is_added(no_stores):
    for aonid, name in ((103, "Unkillable"), (220, "Giant")):
        effects = _option(aonid, name, "It is hard to kill.")
        assert [e["target"] == _LEVEL for e in effects] == [True] + [False] * (len(effects) - 1)
        assert effects[1]["item"]["name"] == name


def test_the_tar_rules_go_on_the_tar_zombies_abilities_only(no_stores):
    text = "It eats."
    assert _option(303, "Feast", text)[0]["item"]["text"].startswith("It eats. The tar zombie")
    limbs = _option(303, "Persistent Limbs", text)[0]["item"]["text"]
    assert limbs.startswith("It eats. The persistent limb is attached to the tar zombie")
    assert _option(103, "Feast", text)[0]["item"]["text"] == text


def test_a_reprinted_dc_goes_to_the_older_page(no_stores):
    text = "Creatures nearby must succeed at a Fortitude save."
    fills = [
        e["value_from"]
        for aonid, name in (
            (92, "Explosive Death"),
            (103, "Disgusting Pustules"),
            (103, "Plague-Ridden"),
        )
        for e in _option(aonid, name, text)
        if e["operation"] == "fill"
    ]
    assert [f.split(" | ")[1].split("_")[0] for f in fills] == ["moderate", "moderate", "high"]


def test_the_lifesense_is_a_sense_with_its_range():
    text = "The beheaded has imprecise lifesense out to 60 feet."
    add = family_picks._lifesense({"text": text, "universal_monster_ability": {"name": "Rule"}})
    assert add["target"] == "$.senses.special_senses"
    assert add["item"] == _part(
        "ability",
        name="lifesense",
        ability_type="special_sense",
        modifiers=[_part("modifier", name="imprecise")],
        range=_part("range", range=60, text="60 feet", unit="feet"),
        universal_monster_ability={"name": "Rule"},
    )


def test_the_lifesense_must_be_the_printed_one():
    with pytest.raises(AssertionError, match="30 feet"):
        family_picks._lifesense({"text": "The beheaded has lifesense out to 30 feet."})


def test_every_unarmed_strike_of_a_skeleton_gets_the_thorns():
    """Skeleton of Roses names its Strikes: a new one must be put in one of the two lists."""
    if not aon_data():
        pytest.skip("needs pfsrd2-data")
    held = {"club", "glaive", "lance", "longsword", "mountain sword", "scimitar", "spear"}
    skeletons = 0
    for path in Path(aon_data()).glob("monsters/*/*.json"):
        block = json.loads(path.read_text())["stat_block"]
        families = block["creature_type"].get("family") or []
        families = families if isinstance(families, list) else [families]
        if not {92, 472} & {f.get("aonid") for f in families if isinstance(f, dict)}:
            continue
        skeletons += 1
        attacks = [a["attack"] for a in block["offense"]["offensive_actions"] if "attack" in a]
        melee = {a["weapon"] for a in attacks if a["attack_type"] == "melee"}
        assert melee <= held | set(UNARMED), f"{path.stem}: {melee - held - set(UNARMED)}"
    assert skeletons


def _page(**changes):
    ability = {"type": "stat_block_section", "subtype": "ability", "name": "Unflappable"}
    section = {
        "name": "Bleachlings",
        "text": "You can add the following ability to any gnome stat block to represent one.",
        "abilities": [{**ability, "text": "They get a failure instead."}],
        **changes,
    }
    return {
        "name": "Gnome",
        "aonid": 421,
        "edition": "remastered",
        "sections": [section],
        "monster_family": {"name": "Gnome"},
    }


@pytest.fixture
def no_store(monkeypatch):
    monkeypatch.setattr(family_picks, "ability_target", lambda _: "$.interaction_abilities")


def test_each_variant_of_an_ability_is_an_option_of_its_own(no_store, monkeypatch):
    variants = (("Once", "Unflappable", None), ("Twice", "Unflappable", None))
    monkeypatch.setitem(_PICKS, 421, (_PICKS[421][0]._replace(offered=variants),))
    struct = _page()
    family_picks_pass(struct)
    (effect,) = struct["monster_family"]["changes"][0]["effects"]
    assert list(_options(effect)) == ["Once", "Twice"]
    assert (effect["selection"]["min"], effect["selection"]["max"]) == (0, 2)
    assert "conditional" not in effect
    assert "same_count" not in effect["selection"]


def test_a_picks_slug_is_on_its_selection(no_store, monkeypatch):
    monkeypatch.setitem(_PICKS, 421, (_PICKS[421][0]._replace(same_count="tricks"),))
    struct = _page()
    family_picks_pass(struct)
    (effect,) = struct["monster_family"]["changes"][0]["effects"]
    assert effect["selection"]["same_count"] == "tricks"


def test_a_pick_goes_after_the_changes_a_family_has(no_store):
    struct = _page()
    struct["monster_family"]["changes"] = [{"text": "Printed first."}]
    family_picks_pass(struct)
    first, pick = struct["monster_family"]["changes"]
    assert first == {"text": "Printed first."}
    assert list(_options(pick["effects"][0])) == ["Unflappable"]


@pytest.mark.parametrize(
    "changes, problem",
    [
        ({"text": "Bleachlings are rare."}, "no longer says"),
        ({"abilities": []}, "has no Unflappable"),
        ({"abilities": [{"name": "Unflappable"}, {"name": "Pallid"}]}, "no pick offers.*Pallid"),
        ({"abilities": [{"name": "Unflappable"}] * 2}, "one name twice"),
    ],
)
def test_a_page_that_no_longer_fits_its_pick_fails(no_store, changes, problem):
    with pytest.raises(AssertionError, match=problem):
        family_picks_pass(_page(**changes))


def test_a_pick_has_its_limit_and_its_condition(no_store, monkeypatch):
    pick = _PICKS[421][0]._replace(most=1, conditional="$.creature_type.level >= 1")
    pick = pick._replace(offered=("Unflappable", ("Unflappable (twice)", "Unflappable", None)))
    monkeypatch.setitem(_PICKS, 421, (pick,))
    struct = _page()
    family_picks_pass(struct)
    (change,) = struct["monster_family"]["changes"]
    (effect,) = change["effects"]
    assert effect["selection"]["max"] == 1
    assert effect["conditional"] == "$.creature_type.level >= 1"


def test_the_visitants_spells_are_an_option(monkeypatch):
    spells = {"name": "Divine Innate Spells", "spell_list": []}
    pick = _PICKS[119][0]._replace(offered=("Visitant Spells",))
    monkeypatch.setitem(_PICKS, 119, (pick,))
    sections = [{"name": "Visitant Spells", "text": pick.text, "spells": [spells]}]
    struct = {**_page(), "aonid": 119, "sections": sections}
    family_picks_pass(struct)
    (add,) = _options(struct["monster_family"]["changes"][0]["effects"][0])["Visitant Spells"]
    assert add["target"] == _ATTACKS
    assert add["item"]["spells"] == spells


def test_an_ability_that_every_member_has_is_not_offered(no_store, monkeypatch):
    monkeypatch.setitem(family_picks._NOT_OFFERED, 421, {"Pallid"})
    names = ("Unflappable", "Pallid")
    struct = _page(abilities=[{"name": n, "text": "They do."} for n in names])
    family_picks_pass(struct)
    assert list(_options(struct["monster_family"]["changes"][0]["effects"][0])) == ["Unflappable"]


def test_a_family_without_picks_is_left_alone():
    struct = {"aonid": 419, "monster_family": {"name": "Ghast"}}
    family_picks_pass(struct)
    assert struct["monster_family"] == {"name": "Ghast"}


def test_a_named_column_needs_one_save_without_a_dc():
    ability = {"name": "Reek", "text": "It must attempt a Fortitude save."}
    (fill,) = save_fills(ability, "$.defense.automatic_abilities", "high")
    assert fill["value_from"] == "$.creature_type.level | high_spell_dc_for_level"
    assert ability["saving_throw"][0]["save_type"] == "Fort"
    with pytest.raises(AssertionError, match="has a save already"):
        save_fills(ability, "$.defense.automatic_abilities", "high")
    with pytest.raises(AssertionError, match="which save"):
        save_fills({"name": "Reek", "text": "It smells."}, "$.x", "high")


def test_damage_for_each_level_scales():
    text = "The cloud deals 1d6 poison damage plus 1d6 poison damage for each level of the virulak."
    scaling = extract_level_scaling(text, "1d6")
    assert (scaling["per_levels"], scaling["additive"]) == (1, True)
    assert extract_level_scaling("1d6 damage plus 1d6 for each level of the spell.", "1d6") is None
