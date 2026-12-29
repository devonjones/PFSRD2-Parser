"""The picks of the 14 families that print a list of abilities to give a member (PFSRD2-Parser-qgrz)."""

import json
import re
from pathlib import Path

import pytest

from pfsrd2 import family_picks
from pfsrd2.ability_dcs import level_dc_text, save_fills
from pfsrd2.enrichment.level_scaling import extract_level_scaling
from pfsrd2.family_picks import _PICKS, UNARMED, family_picks_pass
from tests.aon_data import aon_data
from tests.test_monster_family_grants_pipeline import (  # noqa: F401 (no_model is a fixture)
    needs_site,
    no_model,
    parse_edited_page,
)
from tests.test_monster_family_labels import _beheaded

_LEVEL_TERM = re.compile(r"\$\.creature_type\.level (>=|<=) (-?\d+)")


def _holds(conditional, level):
    terms = conditional.split(" && ") if conditional else []
    matches = [_LEVEL_TERM.fullmatch(t) for t in terms]
    assert all(matches), conditional
    return all(level >= int(m[2]) if m[1] == ">=" else level <= int(m[2]) for m in matches)


def _formulas(effects, level):
    """The damage these add_items effects add for a creature of this level."""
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
        assert all(o["effects"] for o in select["options"])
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
def test_the_spit_is_a_strike_with_the_highest_attack_bonus(family):
    effects = _options(_selects(family(103))[0])["Spitting Zombie"]
    text, strike, *rest = effects
    assert "spend 1 action to cough up enough acid" in text["item"]["text"]
    assert "damage" not in text["item"]
    attack = strike["item"]["attack"]
    assert (attack["attack_type"], attack["traits"][0]["value"]) == ("ranged", "30 feet")
    highest = "$.offense.offensive_actions[*].attack.bonus.bonuses[0] | max"
    assert [e["value_from"] for e in rest[:3]] == [highest, f"{highest} - 5", f"{highest} - 10"]
    assert _formulas(rest[3:], 2) == ["1d6"]
    assert _formulas(rest[3:], 3) == ["1d12", "1d4"]
    assert _formulas(rest[3:], 9) == ["3d12", "3d4"]
    critical = [e["item"] for e in rest[3:] if e["item"].get("persistent")]
    assert {d["notes"] for d in critical} == {"on a critical hit"}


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
    weakness = [e for e in effects if e.get("item", {}).get("name") == "critical hits"]
    held = {n: [e for e in weakness if _holds(e["conditional"], n)] for n in (0, 3, 4, 10)}
    assert {n: [e["item"]["value"] for e in es] for n, es in held.items()} == {
        0: [6],
        3: [6],
        4: [8],
        10: [20],
    }
    (resistance,) = [e for e in effects if e.get("item", {}).get("name") == "all damage"]
    assert resistance["minimum"] == 3


def _change(effect):
    """One statistic change, short: ("weaknesses", "add_item", "fire", 5)."""
    item = effect.get("item", {})
    what = item.get("name") or item.get("effect") or effect.get("names") or effect.get("name")
    value = effect.get("value", item.get("value"))
    added = effect["operation"] in ("add_item", "add_items", "remove_item")
    target = effect["target"].split(".")[-1] if added else effect["target"]
    return target, effect["operation"], what, value


@needs_site
@pytest.mark.parametrize(
    "aonid, name, changes",
    [
        (
            92,
            "Bloody",
            [("automatic_abilities", "add_item", "fast healing", None)],
        ),
        (
            472,
            "Frozen",
            [
                ("immunities", "add_item", "cold", None),
                ("weaknesses", "add_item", "fire", 5),
                ("resistances", "remove_item", ["fire"], None),
            ],
        ),
        (92, "Rotten", [("resistances", "remove_item", ["piercing", "slashing"], None)]),
        (
            92,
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
        (92, "Crumbling Bones", [("movement", "add_item", "fly 20 feet", 20)]),
        (
            92,
            "Aquatic Bones",
            [
                ("movement", "add_item", "swim 20 feet", 20),
                ("creature_types", "add_item", "Aquatic", None),
                ("traits", "add_item", "Aquatic", None),
                ("offensive_actions", "add_items", "Aquatic Ambush", None),
            ],
        ),
        (
            472,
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
        (103, "Unholy Speed", [("$.offense.speed.movement[*].value", "adjustment", None, 10)]),
        (220, "Entangling", [("damage", "add_item", "Grab", None)]),
        (
            574,
            "Giant",
            [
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
def test_an_option_changes_the_statistics_print_says(family, aonid, name, changes):
    effects = _options(_selects(family(aonid))[0])[name]
    own = [e for e in effects if e.get("item", {}).get("name") != name]
    own = [e for e in own if e["operation"] != "fill" and e["target"] != "$.creature_type.level"]
    assert [_change(e) for e in own] == changes


def test_a_blazing_skeleton_trades_its_cold_resistance_for_a_weakness():
    changes = [_change(e) for e in family_picks._blaze("legacy")][:3]
    assert changes == [
        ("immunities", "add_item", "fire", None),
        ("weaknesses", "add_item", "cold", 5),
        ("resistances", "remove_item", ["cold"], None),
    ]


@needs_site
def test_fast_healing_starts_at_level_1_and_keeps_no_license(family):
    healing = _options(_selects(family(92))[0])["Bloody"][1]
    assert healing["conditional"] == "$.creature_type.level >= 1"
    assert healing["value_from"] == "$.creature_type.level"
    assert "license" not in healing["item"]["universal_monster_ability"]


@needs_site
def test_the_beheaded_lifesense_is_a_sense_with_its_range(family):
    (add,) = _options(_selects(family(220))[0])["Lifesense"]
    assert add["target"] == "$.senses.special_senses"
    assert add["item"]["range"]["range"] == 60
    assert [m["name"] for m in add["item"]["modifiers"]] == ["imprecise"]


@needs_site
def test_a_plague_is_a_fortitude_save(family):
    plague = _options(_selects(family(487))[0])["Plague-Ridden"][0]["item"]
    assert [s["save_type"] for s in plague["saving_throw"]] == ["Fort"]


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


def test_a_family_without_picks_is_left_alone():
    struct = {"aonid": 418, "monster_family": {"name": "Ghost"}}
    family_picks_pass(struct)
    assert struct["monster_family"] == {"name": "Ghost"}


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
