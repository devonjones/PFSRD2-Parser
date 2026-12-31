"""The Mana Wastes Mutant's abilities as picks (PFSRD2-Parser-isof)."""

import copy
import re

import pytest

from pfsrd2 import family_effects, family_mutant
from pfsrd2.enrichment import change_extractor
from pfsrd2.family_mutant import every_mutant_pass
from pfsrd2.family_picks import _PICKS, family_picks_pass
from universal.creatures import universal_handle_range

_ACTIONS = "$.offense.offensive_actions"
_AUTOMATIC = "$.defense.automatic_abilities"
_INTERACTION = "$.interaction_abilities"
_ENERGIES = ("acid", "cold", "electricity", "fire", "sonic")
_ALL_MUTANTS = (
    "All Mana Wastes mutants gain darkvision (replacing low-light vision if the creature had it), "
    "and the DC to Recall Knowledge about a mutant increases by 2."
)
_TWO_OR_THREE = (
    "They usually have one or two of the following abilities, or potentially three if the mutant "
    "is 9th level or higher."
)
_TABLE = "| 2 or lower | 2 |\n| 3–7 | 5 |\n| 8–14 | 10 |\n| 15+ | 15 |"
_BLAST = (
    "Choose an energy type; this ability gains that energy type as a trait. "
    "Choose whether the mutant creates a 60-foot line of energy or a 30-foot cone of energy when "
    "they activate this ability. The energy deals 1d6 damage per level with a basic Reflex save."
)
_AFFLICTING = (
    "The mutant must have a jaws, claw, sting, or other melee Strike to gain this ability. "
    "That Strike now inflicts a disease, poison, or similar affliction on a hit, with a Fortitude "
    "save to resist. You can simply say the strike inflicts an additional 1d6 poison damage + an "
    "additional 1d6 points per 4 mutant levels on a hit, with a basic Fortitude save."
)


_ADVICE = "turned into a mutant by increasing its level (generally by 1 or 2)."
_TENTACLE = (
    "Granting them a tentacle Strike (an agile unarmed attack that deals bludgeoning damage), and "
    "the Grab ability with that Strike. If they had any agile attacks, the damage dealt by their "
    "tentacle should be roughly the same as the damage dealt by those attacks. If they had only "
    "non-agile attacks, their tentacle should deal three-quarters that damage."
)
_HULK = (
    "Increase the mutant's size by one category. Decrease their AC by 1, increase their HP by 1/10 "
    "their normal maximum HP, and increase the reach of all their melee Strikes by 5 feet."
)
_MAW = (
    "They gain a maw Strike (an unarmed attack that does piercing damage roughly the same as the "
    "damage dealt by their most damaging melee attack), and they gain the Vengeful Bite reaction."
)
_GRAB_LINK = {"type": "link", "name": "Grab", "game-obj": "MonsterAbilities", "aonid": 18}


def _dice(**keys):
    return {
        "type": "stat_block_section",
        "subtype": "attack_damage",
        "formula": "1d6",
        **keys,
    }


def _modifier(name):
    return {"type": "stat_block_section", "subtype": "modifier", "name": name}


def _ability(name, text, **keys):
    ability = {"type": "stat_block_section", "subtype": "ability", "name": name, "text": text}
    return {**ability, "ability_type": "ability", **keys}


def _blast():
    primal = {"name": "primal", "type": "trait"}
    both = [{"text": "60-foot line"}, {"text": "30-foot cone"}]
    # Print's one entry for every energy: each option has its own instead
    return _ability("Energy Blast", _BLAST, area=both, traits=[primal], damage=[_dice()])


def _page():
    """The family, as the picks find it. The texts are short, with the words the rules need."""
    steps = [{"min_level": 8, "formula": "2d6"}, {"min_level": 15, "formula": "3d6"}]
    acid = [_dice(damage_type="acid", level_scaling={"steps": steps})]
    resistance = _ability(
        "Energy Resistance", f"Gains resistance to a single type of energy damage.\n\n{_TABLE}"
    )
    feet = (
        "Either one of their existing Speeds increases by 20 feet or they gain a new Speed (such "
        "as fly or swim) of 15 feet."
    )
    faster = _ability("Increased Speed", feet)
    immune = (
        "The creature gains a +2 status bonus to saves against disease and poison. In rare cases, "
        "you might choose to grant immunity instead."
    )
    hunger = "Can detect the source of any magic within 30 feet as an imprecise sense."
    # As the page has it: a reaction has its trigger and effect in place of a text
    bite = _ability("Vengeful Bite", "", effect="The mutant makes a maw Strike.")
    del bite["text"]
    impossible_lands = [
        _ability("Caustic Pustules", "They take 1d6 acid damage (basic Reflex save).", damage=acid),
        _ability("Chameleon Skin", "The mutant can change their coloration."),
        _ability("Eldritch Attraction", "A creature must succeed at a Will save."),
        _blast(),
        resistance,
        _ability("Grasping Tentacle", _TENTACLE, links=[{"name": "agile"}, _GRAB_LINK]),
        _ability("Hulking Form", _HULK),
        _ability("Hungry Maw", _MAW),
        bite,
        faster,
        _ability("Magic Hunger", hunger, range=universal_handle_range("within 30 feet")),
        _ability("Mirror Thing", "The mutant takes on the appearance of a humanoid."),
        _ability("Revolting Appearance", "Must succeed at a Fortitude save or become sickened 2."),
        _ability("Sprouted Limb", "Grows an extra leg, increasing their Speed by 10 feet."),
        _ability("Too Many Eyes", "They gain all-around vision."),
    ]
    # Both books print these; the words around the rules differ
    twice = copy.deepcopy([resistance, _blast(), faster])
    for ability in twice:
        ability["text"] += " As the second book words it."
    quartz = [
        _ability("Afflicting Strike", _AFFLICTING, damage=[_dice(damage_type="poison")]),
        *twice,
        _ability("Inoculation", immune),
    ]
    books = [
        {"name": "Lost Omens Impossible Lands", "text": "", "abilities": impossible_lands},
        {"name": "Cradle Of Quartz", "text": _ADVICE, "abilities": quartz},
    ]
    text = f"{_ALL_MUTANTS} The creature gains the mutant trait. {_TWO_OR_THREE}"
    return {
        "name": "Mana Wastes Mutant",
        "aonid": 315,
        "edition": "legacy",
        "monster_family": {},
        "sections": [{"name": "Mana Wastes Mutant Abilities", "text": text, "sections": books}],
    }


@pytest.fixture
def options(monkeypatch, stub_trait_items):
    """{option: its effects}, without the databases that CI does not have."""

    def rule(holder, _edition):
        holder["ability"]["universal_monster_ability"] = {"name": "Rule", "license": {}}

    monkeypatch.setattr(family_effects, "monster_ability_db_pass", rule)
    monkeypatch.setattr(family_mutant, "trait_item", change_extractor.trait_item)
    struct = _page()
    family_picks_pass(struct)
    (change,) = struct["monster_family"]["changes"]
    select = change["effects"][0]["selection"]
    assert (select["min"], select["max"]) == (0, 3)
    return {o["name"]: o["effects"] for o in select["options"]}


def _holds(effect, level):
    terms = effect.get("conditional", "").split(" && ")
    found = [re.fullmatch(r"\$\.creature_type\.level (>=|<=) (-?\d+)", t) for t in terms if t]
    assert all(found), effect["conditional"]
    return all(level >= int(m[2]) if m[1] == ">=" else level <= int(m[2]) for m in found)


def _added(effects, name, target):
    (ability,) = [e["item"] for e in effects if e["operation"] == "add_items"]
    (where,) = [e["target"] for e in effects if e["operation"] == "add_items"]
    assert effects[0]["operation"] == "add_items"  # what targets the ability comes after it
    assert (ability["name"], where) == (name, target)
    return ability


def _high_dc(name, target):
    wrapped = ".ability" if target == _ACTIONS else ""
    return {
        "operation": "fill",
        "target": f"{target}[?(@.name=='{name}')]{wrapped}.saving_throw[*].dc",
        "value_from": "$.creature_type.level | high_spell_dc_for_level",
    }


def _final_formula(effects, level):
    (dice,) = [d for e in effects if e["operation"] == "add_items" for d in e["item"]["damage"]]
    held = [e["value"] for e in effects if e["operation"] == "replace" and _holds(e, level)]
    assert len(held) <= 1
    return held[0] if held else dice["formula"]


def test_saved_picks_are_by_position_so_the_first_options_keep_their_places():
    shapes = ("60-foot line", "30-foot cone")
    names = [
        *("Caustic Pustules", "Chameleon Skin", "Eldritch Attraction"),
        *(f"Energy Blast ({e}, {s})" for e in _ENERGIES for s in shapes),
        *(f"Energy Resistance ({e})" for e in _ENERGIES),
        *(f"Increased Speed ({k})" for k in ("land", "burrow", "climb", "fly", "swim")),
        *("Magic Hunger", "Mirror Thing", "Revolting Appearance", "Sprouted Limb"),
        "Too Many Eyes",
        *(f"Afflicting Strike ({s})" for s in ("jaws", "claw", "sting", "another melee Strike")),
        *("Inoculation", "Inoculation (immunity)"),
        *("Grasping Tentacle", "Hulking Form", "Hungry Maw"),
    ]
    (pick,) = _PICKS[315]
    assert [label for label, _name, _choice in pick.offered][: len(names)] == names


@pytest.mark.parametrize(
    "name, target, save",
    [
        ("Caustic Pustules", _AUTOMATIC, ("Ref", True)),
        ("Eldritch Attraction", _AUTOMATIC, ("Will", False)),
        ("Revolting Appearance", _AUTOMATIC, ("Fort", False)),
    ],
)
def test_a_printed_save_gets_the_high_dc(options, name, target, save):
    (printed,) = _added(options[name], name, target)["saving_throw"]
    assert (printed["save_type"], printed.get("basic", False)) == save
    assert _high_dc(name, target) in options[name]


@pytest.mark.parametrize("level, formula", [(7, "1d6"), (8, "2d6"), (14, "2d6"), (15, "3d6")])
def test_the_pustules_deal_more_at_8th_and_15th_level(options, level, formula):
    assert _final_formula(options["Caustic Pustules"], level) == formula


@pytest.mark.parametrize(
    "name, target",
    [("Chameleon Skin", _INTERACTION), ("Mirror Thing", _ACTIONS)],
)
def test_an_ability_without_a_save_is_only_added(options, name, target):
    _added(options[name], name, target)
    assert len(options[name]) == 1


def test_a_blast_has_one_energy_one_area_a_dc_and_a_name_of_its_own(options):
    effects = options["Energy Blast (cold, 30-foot cone)"]
    blast = _added(effects, "Energy Blast (cold cone)", _ACTIONS)
    assert blast["area"] == [
        {
            "type": "stat_block_section",
            "subtype": "area",
            "shape": "cone",
            "size": 30,
            "unit": "feet",
            "text": "30-foot cone",
        }
    ]
    assert blast["text"] == _BLAST  # the first book's
    assert "damage" not in blast
    assert [t["name"] for t in blast["traits"]] == ["primal", "Cold"]
    (save,) = blast["saving_throw"]
    assert (save["save_type"], save["basic"]) == ("Ref", True)
    assert _high_dc("Energy Blast (cold cone)", _ACTIONS) in effects
    for level, formula in ((-1, "1d6"), (1, "1d6"), (2, "2d6"), (14, "14d6")):
        (dice,) = [e for e in effects if e["operation"] == "add_item" and _holds(e, level)]
        assert dice["target"] == f"{_ACTIONS}[?(@.name=='Energy Blast (cold cone)')].ability.damage"
        assert (dice["item"]["formula"], dice["item"]["damage_type"]) == (formula, "cold")
    names = [e[0]["item"]["name"] for o, e in options.items() if o.startswith("Energy Blast")]
    assert names[0] == "Energy Blast (acid line)"
    (line,) = options["Energy Blast (acid, 60-foot line)"][0]["item"]["area"]
    assert (line["shape"], line["size"], line["text"]) == ("line", 60, "60-foot line")
    assert len(set(names)) == len(names) == 10


@pytest.mark.parametrize(
    "level, value", [(-1, 2), (2, 2), (3, 5), (7, 5), (8, 10), (14, 10), (15, 15), (24, 15)]
)
def test_the_resistance_follows_the_printed_table(options, level, value):
    held = [e for e in options["Energy Resistance (sonic)"] if _holds(e, level)]
    assert [(e["target"], e["item"]["name"], e["item"]["value"]) for e in held] == [
        ("$.defense.hitpoints[*].resistances", "sonic", value)
    ]


@pytest.mark.parametrize("energy", _ENERGIES)
@pytest.mark.parametrize("shape, size", [("line", 60), ("cone", 30)])
def test_each_blast_is_of_its_own_energy_and_shape(options, energy, shape, size):
    effects = options[f"Energy Blast ({energy}, {size}-foot {shape})"]
    blast = _added(effects, f"Energy Blast ({energy} {shape})", _ACTIONS)
    assert [(a["shape"], a["size"]) for a in blast["area"]] == [(shape, size)]
    assert blast["traits"][-1]["name"] == energy.capitalize()
    dice = [e for e in effects if e["operation"] == "add_item"]
    assert {(e["target"], e["item"]["damage_type"]) for e in dice} == {
        (f"{_ACTIONS}[?(@.name=='Energy Blast ({energy} {shape})')].ability.damage", energy)
    }


@pytest.mark.parametrize("energy", _ENERGIES)
def test_each_resistance_is_to_its_own_energy(options, energy):
    names = [e["item"]["name"] for e in options[f"Energy Resistance ({energy})"]]
    assert names == [energy] * 4


@pytest.mark.parametrize(
    "option, kind, name",
    [
        ("land", "walk", "15 feet"),
        *((k, k, f"{k} 15 feet") for k in ("burrow", "climb", "fly", "swim")),
    ],
)
def test_a_speed_rises_by_20_or_is_new_at_15(options, option, kind, name):
    text, faster, new = options[f"Increased Speed ({option})"]
    assert (text["item"]["name"], text["target"]) == ("Increased Speed", _ACTIONS)
    path = f"$.offense.speed.movement[?(@.movement_type=='{kind}')]"
    assert faster == {
        "target": f"{path}.value",
        "operation": "adjustment",
        "value": 20,
        "conditional": f"{path} != null",
    }
    # Second: a creature that has the Speed is by now too fast for it
    assert new["operation"] == "add_item"
    assert new["target"] == "$.offense.speed.movement"
    assert (new["item"]["name"], new["item"]["movement_type"], new["item"]["value"]) == (
        name,
        kind,
        15,
    )


def test_a_sprouted_limb_adds_10_feet_to_the_land_speed(options):
    text, faster = options["Sprouted Limb"]
    assert (text["item"]["name"], text["target"]) == ("Sprouted Limb", _ACTIONS)
    assert faster == {
        "target": "$.offense.speed.movement[?(@.movement_type=='walk')].value",
        "operation": "adjustment",
        "value": 10,
    }


def test_the_two_senses(options):
    target = "$.senses.special_senses"
    hunger = _added(options["Magic Hunger"], "Magic Hunger", target)
    assert hunger["modifiers"] == [_modifier("imprecise")]
    assert hunger["range"]["text"] == "30 feet"
    eyes = _added(options["Too Many Eyes"], "all-around vision", target)
    assert eyes["ability_type"] == "special_sense"


@pytest.mark.parametrize(
    "strike, weapons",
    [
        ("jaws", ["jaws", "jaw", "bite"]),
        ("claw", ["claw", "claws"]),
        ("sting", ["stinger", "sting"]),
    ],
)
def test_the_poison_goes_on_the_named_strike(options, strike, weapons):
    effects = options[f"Afflicting Strike ({strike})"]
    ability = _added(effects, "Afflicting Strike", _ACTIONS)
    assert (ability["text"], ability["ability_type"]) == (_AFFLICTING, "ability")
    assert "damage" not in ability
    (save,) = ability["saving_throw"]
    assert (save["save_type"], save["basic"]) == ("Fort", True)
    assert _high_dc("Afflicting Strike", _ACTIONS) in effects
    for level, formula in ((-1, "1d6"), (3, "1d6"), (4, "2d6"), (14, "4d6")):
        added = [e for e in effects if e["operation"] == "add_item" and _holds(e, level)]
        assert [(e["target"], e["item"]["formula"]) for e in added] == [
            (f"{_ACTIONS}[?(@.attack.weapon=='{w}')].attack.damage", formula) for w in weapons
        ]
        assert {(e["item"]["damage_type"], e["item"]["notes"]) for e in added} == {
            ("poison", "basic Fortitude")
        }


def test_for_another_strike_the_ability_has_the_poison(options):
    effects = options["Afflicting Strike (another melee Strike)"]
    ability = _added(effects, "Afflicting Strike", _ACTIONS)
    assert "damage" not in ability
    assert [(v["save_type"], v["basic"]) for v in ability["saving_throw"]] == [("Fort", True)]
    assert _high_dc("Afflicting Strike", _ACTIONS) in effects
    for level, formula in ((3, "1d6"), (4, "2d6")):
        (added,) = [e for e in effects if e["operation"] == "add_item" and _holds(e, level)]
        assert added["target"] == f"{_ACTIONS}[?(@.name=='Afflicting Strike')].ability.damage"
        assert (added["item"]["formula"], added["item"]["damage_type"]) == (formula, "poison")


def test_the_reader_is_told_to_choose_the_other_strike():
    (pick,) = _PICKS[315]
    assert "For another melee Strike, choose which one it is" in pick.notes


def test_inoculation_is_a_bonus_or_an_immunity(options):
    text, bonus = options["Inoculation"]
    assert (text["item"]["name"], text["target"]) == ("Inoculation", _AUTOMATIC)
    assert bonus["target"] == "$.defense.saves.modifiers"
    assert bonus["item"] == _modifier("+2 status to all saves vs. disease and poison")
    text, *immune = options["Inoculation (immunity)"]
    assert (text["item"]["name"], text["target"]) == ("Inoculation", _AUTOMATIC)
    assert [(e["target"].split(".")[-1], e["item"]["name"]) for e in immune] == [
        ("immunities", "disease"),
        ("immunities", "poison"),
    ]


def _strike(effect):
    assert (effect["operation"], effect["target"]) == ("add_strike", _ACTIONS)
    item = dict(effect["item"])
    return [t["name"] for t in item.pop("traits")], item


def test_the_tentacle_copies_an_agile_strike_and_grabs(options):
    (added,) = options["Grasping Tentacle"]
    assert _strike(added) == (
        ["Agile", "Unarmed"],
        {
            "weapon": "tentacle",
            "damage_type": "bludgeoning",
            "copy": "agile",
            "extra_damage": [
                {
                    "type": "stat_block_section",
                    "subtype": "attack_damage",
                    "effect": "Grab",
                    "links": [_GRAB_LINK],
                }
            ],
        },
    )


@pytest.mark.usefixtures("options")
def test_a_tentacle_without_its_link_to_grab_fails():
    struct = _page()
    (tentacle,) = [a for a in _section(struct, 0) if a["name"] == "Grasping Tentacle"]
    tentacle["links"].remove(_GRAB_LINK)
    with pytest.raises(AssertionError, match="Grasping Tentacle has 0 links to Grab"):
        family_picks_pass(struct)


def test_the_maw_copies_the_most_damaging_strike_and_brings_its_reaction(options):
    added, bite = options["Hungry Maw"]
    assert _strike(added) == (
        ["Unarmed"],
        {"weapon": "maw", "damage_type": "piercing", "copy": "highest"},
    )
    assert (bite["operation"], bite["target"]) == ("add_items", "$.defense.reactive_abilities")
    assert bite["item"]["name"] == "Vengeful Bite"
    assert bite["item"]["effect"] == "The mutant makes a maw Strike."


def test_a_hulk_is_larger_tougher_easier_to_hit_and_reaches_further(options):
    size, ac, hp, reach = options["Hulking Form"]
    assert size == {
        "target": "$.creature_type.size",
        "operation": "size_increment",
        "value": 1,
    }
    assert ac == {"target": "$.defense.ac.value", "operation": "adjustment", "value": -1}
    # Only the body's: heads and limbs with Hit Points of their own come after it
    assert hp == {
        "target": "$.defense.hitpoints[0].hp",
        "operation": "adjustment",
        "value_from": "$.defense.hitpoints[0].hp | max * 0.1",
    }
    assert reach.pop("item")["name"] == "Reach"
    assert reach == {
        "target": f"{_ACTIONS}[*].attack",
        "operation": "increase_reach",
        "value": 5,
    }


def test_the_reader_is_told_how_the_new_strikes_are_made():
    (pick,) = _PICKS[315]
    assert "(generally by 1 or 2)" in pick.notes
    assert (
        "Hungry Maw copies the most damaging melee Strike; Grasping Tentacle copies the most "
        "damaging agile one or, without one, deals three-quarters of the most damaging Strike's "
        "damage. Only a Strike's first damage entry counts and is copied. A creature without a "
        "melee Strike gets neither Strike, and one that has a maw or tentacle Strike keeps its own."
    ) in pick.notes
    assert "Not offered" not in pick.notes


def test_every_mutant_sees_in_the_dark_and_is_harder_to_know(options):
    struct = _page()
    struct["monster_family"]["changes"] = [{"text": "The creature gains the mutant trait."}]
    every_mutant_pass(struct)
    trait, change = struct["monster_family"]["changes"]
    assert trait == {"text": "The creature gains the mutant trait."}
    dim, dark, knowledge = change.pop("effects")
    assert change == {
        "type": "stat_block_section",
        "subtype": "change",
        "text": _ALL_MUTANTS,
        "change_category": "senses",
    }
    senses = "$.senses.special_senses"
    assert dim == {"target": senses, "operation": "remove_item", "name": "low-light vision"}
    assert (dark["target"], dark["item"]["name"]) == (senses, "darkvision")
    assert dark["item"]["ability_type"] == "special_sense"
    assert dark["conditional"] == f"{senses}[?(@.name=='greater darkvision')] == null"
    assert knowledge == {
        "target": "$.creature_type.knowledge[*].dc",
        "operation": "adjustment",
        "value": 2,
    }


def test_another_family_is_left_alone():
    struct = {"aonid": 1, "monster_family": {}, "sections": []}
    every_mutant_pass(struct)
    assert struct["monster_family"] == {}


def _section(struct, number):
    return struct["sections"][0]["sections"][number]["abilities"]


def test_a_page_without_the_rule_for_every_mutant_fails():
    struct = _page()
    struct["sections"][0]["text"] = _TWO_OR_THREE
    with pytest.raises(AssertionError, match="no longer says 'All Mana Wastes"):
        every_mutant_pass(struct)


def test_a_page_without_the_level_advice_fails():
    struct = _page()
    struct["sections"][0]["sections"][1]["text"] = ""
    with pytest.raises(AssertionError, match="no longer says 'by increasing its level"):
        every_mutant_pass(struct)


@pytest.mark.parametrize(
    "book, name, words",
    [
        (0, "Energy Blast", "gains that energy type as a trait"),
        (0, "Energy Blast", "60-foot line of energy or a 30-foot cone of energy"),
        (0, "Energy Blast", "1d6 damage per level"),
        # the second book's copy too
        (1, "Energy Blast", "1d6 damage per level"),
        (0, "Energy Resistance", "a single type of energy damage"),
        *((0, "Energy Resistance", row) for row in _TABLE.split("\n")),
        (0, "Grasping Tentacle", "an agile unarmed attack that deals bludgeoning damage"),
        (0, "Grasping Tentacle", "the Grab ability with that Strike"),
        (0, "Grasping Tentacle", "roughly the same"),
        (0, "Grasping Tentacle", "three-quarters"),
        (0, "Hulking Form", "size by one category"),
        (0, "Hulking Form", "AC by 1"),
        (0, "Hulking Form", "HP by 1/10 their normal maximum HP"),
        (0, "Hulking Form", "melee Strikes by 5 feet"),
        (0, "Hungry Maw", "piercing damage"),
        (0, "Hungry Maw", "most damaging melee attack"),
        (0, "Hungry Maw", "the Vengeful Bite reaction"),
        (0, "Increased Speed", "by 20 feet"),
        (1, "Increased Speed", "of 15 feet"),
        (0, "Magic Hunger", "within 30 feet"),
        (0, "Sprouted Limb", "by 10 feet"),
        (0, "Too Many Eyes", "all-around vision"),
        (1, "Afflicting Strike", "jaws, claw, sting, or other melee Strike"),
        (1, "Afflicting Strike", "additional 1d6 poison damage"),
        (1, "Inoculation", "+2 status bonus"),
        (1, "Inoculation", "grant immunity"),
    ],
)
@pytest.mark.usefixtures("options")
def test_an_ability_that_no_longer_prints_its_rule_fails(book, name, words):
    struct = _page()
    (ability,) = [a for a in _section(struct, book) if a["name"] == name]
    assert words in ability["text"]
    ability["text"] = ability["text"].replace(words, "")
    with pytest.raises(AssertionError, match=f"{name} no longer says"):
        family_picks_pass(struct)


def test_an_ability_that_is_gone_from_the_page_fails(options):
    struct = _page()
    del _section(struct, 0)[1]
    with pytest.raises(AssertionError, match="has no Chameleon Skin"):
        family_picks_pass(struct)
