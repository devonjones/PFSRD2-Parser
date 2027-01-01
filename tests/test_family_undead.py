"""The picks of the lich, the graveknight and the ghost (PFSRD2-Parser-oomf)."""

import re

import pytest
from jsonschema import Draft7Validator

from pfsrd2 import family_picks, family_undead, monster_family
from pfsrd2.enrichment import change_extractor
from pfsrd2.family_effects import family_effects
from pfsrd2.family_picks import _PICKS
from pfsrd2.family_undead import (
    ghost_fly_speed_pass,
    ghostly_hand_pass,
    limited_use_damage_pass,
    marked_immunities_pass,
)
from pfsrd2.schema import get_schema
from tests.test_family_picks import (  # noqa: F401 (family is a fixture)
    _formulas,
    _options,
    _selects,
    family,
)
from tests.test_monster_family_grants_pipeline import needs_site, no_model  # noqa: F401

_OFFENSE = "$.offense.offensive_actions"
_BLAST = f"{_OFFENSE}[?(@.name=='Devastating Blast')].ability"
_BETRAYED = "$.defense.automatic_abilities[?(@.name=='Betrayed Revivification')]"
_IMMUNITIES = "$.defense.hitpoints[?(@.hp>0)].immunities"
_ENERGIES = ("acid", "cold", "electricity", "fire")
_RUNES = {"Acid": "corrosive", "Cold": "frost", "Electricity": "shock", "Fire": "flaming"}


@pytest.fixture(autouse=True)
def stub_traits(monkeypatch, stub_trait_items):
    monkeypatch.setattr(family_undead, "trait_item", change_extractor.trait_item)


def _named(target, name, **more):
    return {"target": target, "operation": "remove_item", "name": name, **more}


def _graveknight(edition="legacy"):
    grants = {
        "Devastating Blast": _OFFENSE,
        "Ruinous Weapons": _OFFENSE,
        "Darkvision": "$.senses.special_senses",
        "Negative Healing": "$.defense.hitpoints[*].automatic_abilities",
    }
    effects = [
        {"target": target, "operation": "add_items", "item": {"name": name}}
        for name, target in grants.items()
    ]
    immunities = [
        {
            "target": "$.defense.hitpoints[*].immunities",
            "operation": "add_item",
            "item": {"name": name},
        }
        for name in ("poison", "unconscious")
    ]
    return {
        "name": "Graveknight",
        "aonid": 291 if edition == "legacy" else 423,
        "edition": edition,
        "monster_family": {"changes": [{"effects": effects}, {"effects": immunities}, {}]},
    }


@needs_site
@pytest.mark.parametrize(
    "aonid, bounds", [(68, (1, 1)), (438, (1, 1)), (291, (8, 8)), (423, (1, 1))]
)
def test_a_new_ability_and_the_one_it_replaces_are_two_picks(family, aonid, bounds):  # noqa: F811
    new, replaced, *_ = _selects(family(aonid))
    assert (new["selection"]["max"], replaced["selection"]["max"]) == bounds
    paired = [s["selection"].get("same_count") for s in _selects(family(aonid))]
    assert paired == ["abilities", "abilities"] + [None] * (len(paired) - 2)
    # The reader is told which pick is which
    assert re.match("(One|Each) of these takes the place of", new["selection"]["description"])
    assert re.match("The abilit(y|ies) that the new", replaced["selection"]["description"])
    for name, effects in _options(replaced).items():
        if name == "Immunities":
            continue
        first = effects[0]
        assert first["operation"] == "remove_item"
        assert first["name"] == name


def test_only_a_new_ability_and_the_one_it_replaces_share_a_count():
    paired = {i: [p.same_count for p in picks] for i, picks in family_undead.UNDEAD_PICKS.items()}
    assert {i for i, counts in paired.items() if any(counts)} == {68, 438, 291, 423}
    for counts in (paired[i] for i in (68, 438, 291, 423)):
        assert counts[:2] == ["abilities", "abilities"] and not any(counts[2:])


@needs_site
@pytest.mark.parametrize("aonid, pick, most", [(51, 0, 3), (418, 0, 3), (291, 2, 1), (423, 2, 1)])
def test_a_ghost_has_up_to_three_abilities_and_a_graveknight_one_energy(
    family, aonid, pick, most  # noqa: F811
):
    assert _selects(family(aonid))[pick]["selection"]["max"] == most


@needs_site
def test_the_page_gives_what_the_picks_say(family):  # noqa: F811
    _, replaced, energy = _selects(family(291))
    assert list(_options(replaced))[-3:] == ["Darkvision", "Negative Healing", "Immunities"]
    assert list(_options(energy)) == ["Acid", "Cold", "Electricity", "Fire"]


@needs_site
def test_monster_core_lets_five_abilities_be_replaced(family):  # noqa: F811
    assert len(_options(_selects(family(423))[1])) == 5


@needs_site
@pytest.mark.parametrize(
    "aonid, operator", [(51, "dc_for_level + 2"), (418, "high_spell_dc_for_level")]
)
def test_a_ghosts_saves_have_the_printed_dc(family, aonid, operator):  # noqa: F811
    offered = {o[0]: o[2] for o in _PICKS[aonid][0].offered}
    for name, effects in _options(_selects(family(aonid))[0]).items():
        fills = [e["value_from"] for e in effects if e["operation"] == "fill"]
        assert fills == ([f"$.creature_type.level | {operator}"] if offered[name] else []), name


@needs_site
@pytest.mark.parametrize("aonid", [51, 418])
def test_a_ghost_ability_without_a_dc_names_no_save(family, aonid):  # noqa: F811
    options = _options(_selects(family(aonid))[0])
    for (_, name, column), option in zip(_PICKS[aonid][0].offered, options.values(), strict=True):
        text = str({k: v for k, v in option[0]["item"].items() if k != "links"})
        named = any(f"{save} save" in text for save in ("Fortitude", "Reflex", "Will"))
        assert named == bool(column), name


@needs_site
def test_a_dreamwalker_is_level_6_or_higher(family):  # noqa: F811
    others, dreamwalker = _selects(family(51))
    assert "conditional" not in others
    assert dreamwalker["conditional"] == "$.creature_type.level >= 6"
    assert list(_options(dreamwalker)) == ["Dreamwalker"]


@pytest.mark.parametrize("edition, aonid", [("legacy", 291), ("remastered", 423)])
@pytest.mark.parametrize("energy, rune", _RUNES.items())
def test_an_energy_type_goes_to_the_immunity_the_strikes_and_the_blast(
    edition, aonid, energy, rune
):
    option = family_undead._energy_option(_graveknight(edition), energy)
    kind = energy.lower()
    immunity, damage, trait, blast, blast_trait = option["effects"]
    assert immunity["target"] == "$.defense.hitpoints[*].immunities"
    assert (immunity["item"]["subtype"], immunity["item"]["name"]) == ("immunity", kind)
    assert immunity["item"]["link"]["aonid"] == aonid
    assert immunity["conditional"] == (
        f"{_BETRAYED} == null && $.defense.hitpoints[?(@.hp>0)].immunities_replaced == null"
    )
    ruinous = f"{_OFFENSE}[?(@.name=='Ruinous Weapons')] != null"
    assert (damage["target"], damage["conditional"]) == (f"{_OFFENSE}[*].attack.damage", ruinous)
    assert damage["item"]["formula"] == "1d6"
    assert (damage["item"]["damage_type"], damage["item"]["name"]) == (kind, rune)
    assert (trait["target"], trait["conditional"]) == (f"{_OFFENSE}[*].attack.traits", ruinous)
    assert trait["item"]["name"] == energy
    # A fill, so it does not replace the mental damage of Betrayed Revivification
    assert blast == {
        "target": f"{_BLAST}.damage[*].damage_type",
        "operation": "fill",
        "value": kind,
    }
    assert blast_trait["item"]["name"] == energy
    assert {k: v for k, v in blast_trait.items() if k != "item"} == {
        "target": f"{_BLAST}.traits",
        "operation": "add_item",
        "conditional": f"{_BETRAYED} == null",
    }


def test_replaced_ruinous_weapons_take_the_runes_with_them():
    first, *rest = family_undead._replaced_option(_graveknight(), "Ruinous Weapons")["effects"]
    assert (first["name"], first["target"]) == ("Ruinous Weapons", _OFFENSE)
    strikes = f"{_OFFENSE}[?(@.offensive_action_type=='attack')].attack.damage"
    expected = []
    for energy, rune in _RUNES.items():
        chosen = {"conditional": f"{strikes}[?(@.name=='{rune}')] != null"}
        # The trait goes first: its condition reads the damage
        expected += [
            _named(f"{_OFFENSE}[*].attack.traits", energy, **chosen),
            _named(f"{_OFFENSE}[*].attack.damage", rune, **chosen),
        ]
    assert rest == expected


@pytest.mark.parametrize(
    "name, target, given",
    [
        (
            "Darkvision",
            "$.senses.special_senses",
            "$.senses.special_senses[?(@.name=='Darkvision')]",
        ),
        ("Devastating Blast", _OFFENSE, _BLAST),
        (
            "Negative Healing",
            "$.defense.hitpoints[*].automatic_abilities",
            "$.defense.hitpoints[?(@.hp>0)].automatic_abilities[?(@.name=='Negative Healing')]",
        ),
    ],
)
def test_a_replaced_ability_goes_only_if_the_family_gave_it(name, target, given):
    option = family_undead._replaced_option(_graveknight(), name)
    # An ability in a creature's own record has no category
    conditional = f"{given}.ability_category != null"
    assert option["effects"] == [_named(target, name, conditional=conditional)]


@pytest.mark.parametrize(
    "holder, key",
    [
        ("senses", "special_senses"),
        ("hp", "automatic_abilities"),
        ("defense", "automatic_abilities"),
        ("offensive_action", "ability"),
    ],
)
def test_a_creatures_own_ability_cannot_have_a_category(holder, key):
    """_replaced_option's condition tells the family's abilities from the creature's own by it."""
    schema = get_schema("creature.schema.json")
    held = {"$ref": "#/definitions/" + holder, "definitions": schema["definitions"]}

    def errors(**more):
        ability = {
            "type": "stat_block_section",
            "subtype": "ability",
            "name": "Darkvision",
            "ability_type": "automatic",
            **more,
        }
        value = ability if key == "ability" else [ability]
        found = Draft7Validator(held).iter_errors({key: value})
        return [e.message for e in found if key in e.path]

    assert errors() == []
    (message,) = errors(ability_category="automatic")
    assert "'ability_category' was unexpected" in message


def test_a_graveknight_that_gives_other_immunities_fails():
    struct = _graveknight()
    del struct["monster_family"]["changes"][1]["effects"][1]
    with pytest.raises(AssertionError, match="gives the immunities"):
        family_undead._replaced_option(struct, "Immunities")


def test_an_immunity_with_a_link_already_fails():
    struct = _graveknight()
    struct["monster_family"]["changes"][1]["effects"][0]["item"]["link"] = {"aonid": 1}
    with pytest.raises(AssertionError, match="poison"):
        marked_immunities_pass(struct)


@needs_site
def test_a_parsed_graveknights_blast_has_the_limited_use_dice(family):  # noqa: F811
    added = [e for e in family_effects(family(423)) if e["target"] == f"{_BLAST}.damage"]
    assert _formulas(added, 10) == ["11d6"]


@needs_site
def test_a_parsed_graveknights_immunities_are_marked(family):  # noqa: F811
    effects = family_effects(family(291))
    immunities = [e["item"] for e in effects if e["target"] == "$.defense.hitpoints[*].immunities"]
    assert len(immunities) == 6
    assert {i["link"]["aonid"] for i in immunities} == {291}


@needs_site
@pytest.mark.parametrize("name", ["ghostly_hand_pass", "ghost_fly_speed_pass"])
def test_a_parsed_ghost_goes_through_its_passes(family, monkeypatch, name):  # noqa: F811
    seen = []
    monkeypatch.setattr(monster_family, name, lambda s: seen.append(s["aonid"]))
    family(51)
    assert seen == [51]


def test_replaced_immunities_leave_the_creatures_own():
    flag, *rest = family_undead._replaced_option(_graveknight(), "Immunities")["effects"]
    # The energy pick reads the flag: the creature may have every one of these itself
    assert flag == {
        "target": "$.defense.hitpoints[*].immunities_replaced",
        "operation": "fill",
        "value": True,
    }
    assert [(e["names"], e["conditional"]) for e in rest] == [
        ([name], f"{_IMMUNITIES}[?(@.name=='{name}')].link.aonid == 291")
        for name in ("poison", "unconscious", *_ENERGIES)
    ]


@pytest.mark.parametrize("edition, marked", [("legacy", {291}), ("remastered", set())])
def test_only_immunities_that_may_be_replaced_are_marked(edition, marked):
    struct = _graveknight(edition)
    marked_immunities_pass(struct)
    items = [e["item"] for e in struct["monster_family"]["changes"][1]["effects"]]
    links = [i["link"] for i in items if "link" in i]
    assert {link["aonid"] for link in links} == marked
    for link in links:
        assert link == {
            "type": "link",
            "name": "Graveknight",
            "alt": "Graveknight",
            "game-obj": "MonsterFamilies",
            "aonid": 291,
        }


@pytest.mark.parametrize(
    "edition, aonid, saves", [("legacy", 291, []), ("remastered", 423, ["Will"])]
)
def test_a_betrayed_graveknight_is_mental(edition, aonid, saves):
    effects = family_undead.UNDEAD_EFFECTS["Betrayed Revivification"](edition)
    assert effects[0]["target"] == "$.defense.hitpoints[*].immunities"
    assert (effects[0]["item"]["subtype"], effects[0]["item"]["name"]) == ("immunity", "mental")
    assert {e["target"] for e in effects[1:5]} == {"$.defense.hitpoints[*].immunities"}
    # Only the immunity that the energy pick gave
    assert [(e["names"], e["conditional"]) for e in effects[1:5]] == [
        ([name], f"{_IMMUNITIES}[?(@.name=='{name}')].link.aonid == {aonid}") for name in _ENERGIES
    ]
    strikes = effects[5]
    assert strikes["target"] == f"{_OFFENSE}[*].attack.damage"
    assert (strikes["item"]["formula"], strikes["item"]["damage_type"]) == ("1d6", "mental")
    assert effects[6]["target"] == f"{_OFFENSE}[*].attack.traits"
    assert effects[6]["item"]["name"] == "Mental"
    typed = [e for e in effects if e["target"] == f"{_BLAST}.damage[*].damage_type"]
    assert [(e["operation"], e["value"]) for e in typed] == [
        ("fill", "mental"),
        ("replace", "mental"),
    ]
    traits = [e for e in effects if e["target"] == f"{_BLAST}.traits"]
    energies = ["Acid", "Cold", "Electricity", "Fire"]
    assert [(e.get("name"), e.get("conditional")) for e in traits] == [
        *((name, f"{_BLAST}.traits[?(@.name=='{name}')] != null") for name in energies),
        (None, None),
    ]
    assert traits[-1]["item"]["name"] == "Mental"
    save = {"target": f"{_BLAST}.saving_throw[*].save_type", "operation": "replace"}
    assert [e for e in effects if "saving_throw" in e["target"]] == [
        {**save, "value": value} for value in saves
    ]


def test_the_damage_of_a_betrayed_graveknight_goes_on_its_strikes(monkeypatch):
    monkeypatch.setattr(family_picks, "ability_target", lambda _: "$.defense.automatic_abilities")
    name = "Betrayed Revivification"
    ability = {"name": name, "text": "It was betrayed.", "damage": [{"formula": "1d6"}]}
    add, *_ = family_picks._option(_graveknight(), {name: ability}, name)["effects"]
    assert "damage" not in add["item"]


def test_a_creature_without_languages_can_have_a_grave_squire(monkeypatch):
    target = "$.statistics.languages.communication_abilities"
    monkeypatch.setattr(family_picks, "ability_target", lambda _: target)
    name = "Create Grave Squire"
    ability = {"name": name, "text": "It gifts a piece of its armor."}
    languages, add = family_picks._option(_graveknight(), {name: ability}, name)["effects"]
    assert languages == {
        "target": "$.statistics.languages",
        "operation": "fill",
        "value": {"type": "stat_block_section", "subtype": "languages"},
    }
    assert add["target"] == target


@pytest.mark.parametrize("edition", ["legacy", "remastered"])
@pytest.mark.parametrize(
    "name", ["Betrayed Revivification", "Dark Deliverance", "Cold Beyond Cold", "Unholy Touch"]
)
def test_an_option_has_the_effects_of_its_ability(monkeypatch, name, edition):
    monkeypatch.setattr(family_picks, "ability_target", lambda _: "$.defense.automatic_abilities")
    abilities = {name: {"name": name, "text": "It has a gift."}}
    add, *changes = family_picks._option(_graveknight(edition), abilities, name)["effects"]
    assert add["item"]["name"] == name
    assert changes == family_undead.UNDEAD_EFFECTS[name](edition)


@pytest.mark.parametrize("edition, against", [("legacy", "positive"), ("remastered", "vitality")])
def test_dark_deliverance_resists_as_much_as_the_level(edition, against):
    (resistance,) = family_undead.UNDEAD_EFFECTS["Dark Deliverance"](edition)
    assert resistance["target"] == "$.defense.hitpoints[*].resistances"
    assert (resistance["item"]["subtype"], resistance["item"]["name"]) == ("resistance", against)
    assert resistance["item"]["level_value"] == {"times": 1}


def _floodslain(text, aonid=557):
    burn = {"name": "Hard to Burn", "text": text}
    own = {"operation": "add_items", "target": "$.defense.automatic_abilities", "item": burn}
    changes = [{"text": "traits"}, {"text": "abilities", "effects": [own]}]
    return {"name": "Floodslain", "aonid": aonid, "monster_family": {"changes": changes}}


HARD_TO_BURN = "The creature gains resistance to fire damage equal to its level (minimum 1)."


def test_hard_to_burn_gives_the_resistance_it_states():
    struct = _floodslain(HARD_TO_BURN)
    family_undead.hard_to_burn_pass(struct)
    ability, resistance = struct["monster_family"]["changes"][1]["effects"]
    assert ability["item"]["text"] == HARD_TO_BURN
    assert resistance == {
        "target": "$.defense.hitpoints[*].resistances",
        "operation": "add_item",
        "item": {
            "type": "stat_block_section",
            "subtype": "resistance",
            "name": "fire",
            "level_value": {"times": 1, "minimum": 1},
        },
    }


@needs_site
def test_a_parsed_floodslain_resists_fire(family):  # noqa: F811
    resistances = "$.defense.hitpoints[*].resistances"
    (fire,) = [e["item"] for e in family_effects(family(557)) if e["target"] == resistances]
    assert (fire["name"], fire["level_value"]) == ("fire", {"times": 1, "minimum": 1})


def test_hard_to_burn_is_the_floodslains_and_must_say_what_it_gives():
    other = _floodslain(HARD_TO_BURN, aonid=558)
    family_undead.hard_to_burn_pass(other)
    assert len(other["monster_family"]["changes"][1]["effects"]) == 1
    with pytest.raises(AssertionError):
        family_undead.hard_to_burn_pass(_floodslain("It gains resistance to fire 5."))


@pytest.mark.parametrize("name, dealt", [("Cold Beyond Cold", "cold"), ("Unholy Touch", "evil")])
def test_the_lichs_hand_deals_another_type(name, dealt):
    assert family_undead.UNDEAD_EFFECTS[name]("legacy") == [
        {
            "target": f"{_OFFENSE}[?(@.name=='Hand of the Lich')].ability.damage[*].damage_type",
            "operation": "replace",
            "value": dealt,
        }
    ]


def test_the_remastered_blast_has_the_limited_use_dice():
    struct = _graveknight("remastered")
    fill = {"operation": "fill"}
    text = "Creatures in the area take limited use area damage for a creature of its level."
    struct["monster_family"]["changes"] = [{"text": text, "effects": [fill]}]
    limited_use_damage_pass(struct)
    first, *dice = struct["monster_family"]["changes"][0]["effects"]
    assert first is fill
    assert {e["target"] for e in dice} == {f"{_BLAST}.damage"}
    assert all(e["item"].keys() == {"type", "subtype", "formula"} for e in dice)
    # GM Core p. 124; the sample graveknight is level 10
    table = {-1: "1d6", 0: "1d10", 1: "2d6", 10: "11d6", 24: "25d6"}
    assert {level: _formulas(dice, level) for level in table} == {k: [v] for k, v in table.items()}


def test_the_older_blast_keeps_its_own_dice():
    struct = _graveknight()
    before = str(struct)
    limited_use_damage_pass(struct)
    assert str(struct) == before


_PRINTED = "Increase the most appropriate melee attack modifier by 4 to become ghostly hand."


def _ghost(aonid=51, **selection):
    select = {
        "target": f"{_OFFENSE}[*].attack.bonus.bonuses",
        "operation": "select",
        "selection": {"type": "select", "description": _PRINTED, **selection},
    }
    effects = [{"operation": "adjustment"}, select]
    changes = [{"text": "Level."}, {"text": _PRINTED, "effects": effects}]
    return {"name": "Ghost", "aonid": aonid, "monster_family": {"changes": changes}}


@pytest.mark.parametrize("aonid, damage_type", [(51, "negative"), (418, "void")])
def test_the_ghostly_hand_fills_the_empty_pick_in_its_place(aonid, damage_type):
    struct = _ghost(aonid)
    ghostly_hand_pass(struct)
    first, pick = struct["monster_family"]["changes"][1]["effects"]
    assert first == {"operation": "adjustment"}
    assert pick["target"] == _OFFENSE
    selection = pick["selection"]
    assert (selection["min"], selection["max"]) == (0, 1)
    assert selection["description"].startswith(_PRINTED)
    (option,) = selection["options"]
    assert option["name"] == "Ghostly Hand"
    assert option["effects"][0]["item"]["damage_type"] == damage_type
    assert "default" not in option


def test_the_ghostly_hand_is_4_above_the_best_melee_strike():
    add, bonus, attack, weapon = family_undead._ghostly_hand("void")
    assert (add["target"], add["operation"]) == (_OFFENSE, "add_strike")
    assert add["item"]["damage_type"] == "void"
    assert [t["name"] for t in add["item"]["traits"]] == ["Agile", "Finesse", "Magical"]
    assert add["item"]["skip_if_weapons"] == ["ghostly hand"]
    # Its own name until the last effect: a hand the creature had already is left alone
    assert add["item"]["weapon"] != "ghostly hand"
    strike = f"{_OFFENSE}[?(@.attack.weapon=='{add['item']['weapon']}')].attack"
    assert weapon == {
        "target": f"{strike}.weapon",
        "operation": "replace",
        "value": "ghostly hand",
    }
    assert (bonus["target"], bonus["operation"]) == (f"{strike}.bonus", "replace")
    assert bonus["value"] == {
        "type": "stat_block_section",
        "subtype": "attack_bonus",
        "bonuses": [0, -4, -8],
    }
    melee = f"{_OFFENSE}[?(@.attack.attack_type=='melee')].attack.bonus.bonuses[*] | max"
    # The family has given 2 of the 4 already
    assert attack == {
        "target": f"{strike}.bonus.bonuses",
        "operation": "adjustment",
        "value_from": f"{melee} + 2",
    }


def test_a_hand_with_options_fails():
    with pytest.raises(AssertionError, match="has options now"):
        ghostly_hand_pass(_ghost(options=[{"name": "Claw"}]))


def test_a_ghost_whose_change_has_no_effects_yet_is_left_alone():
    struct = _ghost()
    del struct["monster_family"]["changes"][1]["effects"]
    ghostly_hand_pass(struct)
    assert "effects" not in struct["monster_family"]["changes"][1]


def test_a_family_without_a_hand_is_left_alone():
    struct = {**_ghost(), "aonid": 419}
    before = str(struct)
    ghostly_hand_pass(struct)
    assert str(struct) == before


def _ghost_abilities(aonid, text="equal to its Speed"):
    fly = {"operation": "add_items", "item": {"name": "Fly Speed", "text": text}}
    hand = {"operation": "add_items", "item": {"name": "Ghostly Hand"}}
    changes = [{"text": "Level."}, {"text": "Gain.", "effects": [fly, hand]}]
    return {"name": "Ghost", "aonid": aonid, "monster_family": {"changes": changes}}


@pytest.mark.parametrize("aonid", [51, 418])
def test_a_ghosts_fly_speed_replaces_its_speeds(aonid):
    struct = _ghost_abilities(aonid)
    ghost_fly_speed_pass(struct)
    change, raise_own, others, hand = struct["monster_family"]["changes"][1]["effects"]
    speeds = "$.offense.speed.movement"
    fly = f"{speeds}[?(@.movement_type=='fly')]"
    assert change == {
        "target": speeds,
        "operation": "replace_highest_with",
        "movement_type": "fly",
        "item": {"type": "stat_block_section", "subtype": "speed", "movement_type": "fly"},
        # Without it, a flier with a faster land Speed gets a second fly Speed
        "conditional": f"{fly} == null",
    }
    assert raise_own == {
        "target": f"{fly}.value",
        "operation": "replace",
        "value_from": f"{speeds}[*].value | max",
    }
    # Last: the effect before it reads the other Speeds
    assert others == {
        "target": speeds,
        "operation": "remove_all_except",
        "movement_type": "fly",
    }
    assert hand["item"]["name"] == "Ghostly Hand"


def test_a_fly_speed_in_other_words_fails():
    with pytest.raises(AssertionError, match="half its Speed"):
        ghost_fly_speed_pass(_ghost_abilities(51, "half its Speed"))


def test_a_ghost_without_one_fly_speed_fails():
    with pytest.raises(AssertionError, match="0 Fly Speed abilities"):
        ghost_fly_speed_pass(_ghost())
    twice = _ghost_abilities(51)
    twice["monster_family"]["changes"] *= 2
    with pytest.raises(AssertionError, match="2 Fly Speed abilities"):
        ghost_fly_speed_pass(twice)


def test_another_familys_fly_speed_is_left_alone():
    struct = _ghost_abilities(419)
    before = str(struct)
    ghost_fly_speed_pass(struct)
    assert str(struct) == before
