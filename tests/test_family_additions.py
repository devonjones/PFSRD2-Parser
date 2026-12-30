"""The ghast, the walking vermin, the Broken Prophet, the werecreature's size and the harrowkin's suit (PFSRD2-Parser-plug)."""

import copy

import pytest

from pfsrd2 import family_effects
from pfsrd2.family_effects import OFFENSE
from pfsrd2.family_picks import family_picks_pass
from pfsrd2.family_undead import marked_immunities_pass

_AUTOMATIC = "$.defense.automatic_abilities"
_IMMUNITIES = "$.defense.hitpoints[*].immunities"
_SPEEDS = "$.offense.speed.movement"
_NOTES = f"{OFFENSE}[?(@.spells.spell_type != 'Rituals')].spells.notes"
_LEVEL_DC = "$.creature_type.level | dc_for_level"


@pytest.fixture(autouse=True)
def no_stores(monkeypatch, stub_trait_items):
    def rule(holder, edition):
        holder["ability"]["universal_monster_ability"] = {"edition": edition, "license": {}}

    monkeypatch.setattr(family_effects, "monster_ability_db_pass", rule)


def _ability(name, category="offensive", **keys):
    return {"name": name, "ability_category": category, **keys}


def _gives(target, *abilities):
    return [{"target": target, "operation": "add_items", "item": a} for a in abilities]


def _family(aonid, edition, sections, changes):
    return {
        "aonid": aonid,
        "name": f"Family {aonid}",
        "edition": edition,
        "sections": [{"name": n, "text": t, "abilities": a} for n, t, a in sections],
        "monster_family": {"changes": changes},
    }


def _picked(struct):
    """The last change's select, and {option: effects}."""
    family_picks_pass(struct)
    (effect,) = struct["monster_family"]["changes"][-1]["effects"]
    return effect, {o["name"]: o["effects"] for o in effect["selection"]["options"]}


def _ghoul():
    """Bestiary p. 168-169."""
    regains = "The ghoul devours a chunk and regains 1d6 Hit Points plus 1d6 for every 2 levels."
    paralysis = "Any living, non-elf creature hit by a ghoul's attack must succeed at a save."
    own = [
        _ability("Claws", text="A claw Strike that deals slashing damage plus paralysis."),
        _ability("Jaws", text="Slashing damage plus ghoul fever and paralysis."),
        _ability("Consume Flesh", effect=regains),
        _ability("Ghoul Fever", stages=[]),
        _ability("Paralysis", text=paralysis, saving_throw=[{"save_type": "Fort"}]),
    ]
    stench = "A creature entering the aura must succeed at a Fortitude save or become sickened 1."
    ghast = [
        {"name": "Stench", "text": stench},
        _ability("Claws and Jaws", text="As ghoul, but apply ghast fever instead of ghoul fever."),
        _ability("Consume Flesh", text="As ghoul, but it regains 1d6 additional Hit Points."),
        _ability("Ghast Fever", saving_throw=[{"save_type": "Fort"}], stages=[{"text": "3d8"}]),
        _ability("Paralysis", text="As ghoul, but elves are not immune."),
    ]
    ac = {"target": "$.defense.ac.value", "operation": "adjustment", "value": 1}
    more = {"target": f"{OFFENSE}[*].attack.damage", "operation": "add_item", "item": {"n": 1}}
    note = "damage +1 at will or +2 limited use (Ghoul)"
    note = {"target": _NOTES, "operation": "add_item", "item": note}
    stats = "- Increase its AC, attack bonuses, DCs, saving throws, and skill modifiers by 1."
    strikes = "- Increase its damage with Strikes and other offensive abilities by 1."
    changes = [
        {"text": "Increase the level by 1.", "effects": [{"target": "$.creature_type.level"}]},
        {"text": stats, "effects": [ac]},
        {"text": strikes, "effects": [more, note]},
        {"text": "All ghouls gain the following abilities.", "effects": _gives(OFFENSE, *own)},
        {"text": "It loses its life's abilities."},
    ]
    for change in changes:
        for effect in change.get("effects", []):
            effect.setdefault("operation", "adjustment")
    creating = "When creating a ghast, double these numerical adjustments. The rest is prose."
    sections = [("Creating Ghouls", creating, []), ("Ghast Abilities", "A ghast has all.", ghast)]
    return _family(52, "legacy", sections, changes)


def _of(name, field):
    return f"{OFFENSE}[?(@.name=='{name}')].ability.{field}"


def test_a_ghast_doubles_the_adjustments_and_has_its_own_abilities():
    struct = _ghoul()
    changes = copy.deepcopy(struct["monster_family"]["changes"])
    ghast_abilities = {a["name"]: a for a in struct["sections"][1]["abilities"]}
    effect, options = _picked(struct)
    assert (effect["selection"]["min"], effect["selection"]["max"]) == (0, 1)

    effects = options["Ghast"]
    again = [changes[1]["effects"][0], changes[2]["effects"][0]]
    assert effects[:5] == [
        *again,
        {
            "target": _NOTES,
            "operation": "remove_item",
            "name": "damage +1 at will or +2 limited use (Ghoul)",
        },
        {
            "target": _NOTES,
            "operation": "add_item",
            "item": "damage +2 at will or +4 limited use (Ghast)",
        },
        {"target": "$.creature_type.level", "operation": "adjustment", "value": 1},
    ]
    stench, stench_dc, *rest = effects[5:]
    assert (stench["target"], stench["operation"]) == (_AUTOMATIC, "add_items")
    assert stench["item"]["text"] == ghast_abilities["Stench"]["text"]
    assert stench["item"]["ability_category"] == "automatic"
    assert [s["save_type"] for s in stench["item"]["saving_throw"]] == ["Fort"]
    assert stench_dc == {
        "target": f"{_AUTOMATIC}[?(@.name=='Stench')].saving_throw[*].dc",
        "operation": "fill",
        "value_from": _LEVEL_DC,
    }
    assert rest == [
        {
            "target": _of("Jaws", "text"),
            "operation": "replace",
            "value": "Slashing damage plus ghast fever and paralysis.",
        },
        {
            "target": _of("Consume Flesh", "effect"),
            "operation": "replace",
            "value": "The ghoul devours a chunk and regains 2d6 Hit Points plus 1d6 for every 2 "
            "levels.",
        },
        {"target": OFFENSE, "operation": "remove_item", "name": "Ghoul Fever"},
        {
            "target": OFFENSE,
            "operation": "add_items",
            "item": ghast_abilities["Ghast Fever"],
        },
        {
            "target": _of("Ghast Fever", "saving_throw[*].dc"),
            "operation": "fill",
            "value_from": _LEVEL_DC,
        },
        {
            "target": _of("Paralysis", "text"),
            "operation": "replace",
            "value": "Any living creature hit by a ghast's attack must succeed at a save.",
        },
        {
            "target": _of("Paralysis", "saving_throw[*].dc"),
            "operation": "replace",
            "value_from": _LEVEL_DC,
        },
    ]


def test_the_ghouls_own_changes_stay_as_they_are():
    struct = _ghoul()
    before = copy.deepcopy(struct["monster_family"]["changes"])
    sections = copy.deepcopy(struct["sections"])
    _, options = _picked(struct)
    assert struct["monster_family"]["changes"][:-1] == before
    assert struct["sections"] == sections
    options["Ghast"][0]["value"] = 7
    assert struct["monster_family"]["changes"][:-1] == before


def test_a_ghast_before_the_store_has_the_ghouls_adjustments():
    struct = _ghoul()
    for change in struct["monster_family"]["changes"][1:3]:
        del change["effects"]
    _, options = _picked(struct)
    assert options["Ghast"][0]["target"] == "$.creature_type.level"


@pytest.mark.parametrize("change", [1, 2])
def test_half_of_the_ghouls_adjustments_stops_the_ghast(change):
    struct = _ghoul()
    del struct["monster_family"]["changes"][change]["effects"]
    with pytest.raises(AssertionError, match="only some lines have effects"):
        family_picks_pass(struct)


@pytest.mark.parametrize("change", [1, 2])
def test_a_reworded_ghoul_adjustment_stops_the_ghast(change):
    struct = _ghoul()
    struct["monster_family"]["changes"][change]["text"] = "- Improve it."
    with pytest.raises(AssertionError, match="0 changes say 'Increase its"):
        family_picks_pass(struct)


@pytest.mark.parametrize("name", ["Ghast Fever", "Paralysis"])
def test_a_ghast_ability_without_its_save_stops_the_ghast(name):
    struct = _ghoul()
    own = [e["item"] for e in struct["monster_family"]["changes"][3]["effects"]]
    (ability,) = (
        a
        for a in [*struct["sections"][1]["abilities"], *own]
        if "saving_throw" in a and a["name"] == name
    )
    del ability["saving_throw"]
    with pytest.raises(AssertionError, match=f"Ghast: {name} has no save"):
        family_picks_pass(struct)


def test_a_ghast_ability_the_pick_does_not_know_stops_the_ghast():
    struct = _ghoul()
    struct["sections"][1]["abilities"].append(_ability("Swift Leap", text="It jumps."))
    with pytest.raises(AssertionError, match="Ghast: .*'Swift Leap'"):
        family_picks_pass(struct)


def test_a_second_section_of_ghast_abilities_stops_the_ghast():
    struct = _ghoul()
    struct["sections"].append(struct["sections"][1])
    with pytest.raises(ValueError, match="too many values"):
        family_picks_pass(struct)


@pytest.mark.parametrize("times", [0, 2])
def test_a_ghoul_without_exactly_one_note_on_its_spells_stops_the_ghast(times):
    struct = _ghoul()
    effects = struct["monster_family"]["changes"][2]["effects"]
    effects += [effects.pop()] * times
    with pytest.raises(AssertionError, match="the spells' notes are"):
        family_picks_pass(struct)


def test_a_renamed_ghoul_fever_stops_the_ghast():
    struct = _ghoul()
    own = [e["item"] for e in struct["monster_family"]["changes"][3]["effects"]]
    (fever,) = (a for a in own if a["name"] == "Ghoul Fever")
    fever["name"] = "Ghoul Plague"
    with pytest.raises(KeyError, match="Ghoul Fever"):
        family_picks_pass(struct)


def test_a_ghoul_adjustment_printed_twice_stops_the_ghast():
    struct = _ghoul()
    changes = struct["monster_family"]["changes"]
    changes.append(copy.deepcopy(changes[1]))
    with pytest.raises(AssertionError, match="2 changes say 'Increase its AC"):
        family_picks_pass(struct)


def test_words_to_replace_that_come_twice_stop_the_ghast():
    struct = _ghoul()
    own = [e["item"] for e in struct["monster_family"]["changes"][3]["effects"]]
    (jaws,) = (a for a in own if a["name"] == "Jaws")
    jaws["text"] += " The ghoul fever is a disease."
    with pytest.raises(AssertionError, match="Jaws: not once 'ghoul fever'"):
        family_picks_pass(struct)


def test_another_spell_note_stops_the_ghast():
    struct = _ghoul()
    struct["monster_family"]["changes"][2]["effects"][1]["item"] = "damage +3 at will"
    with pytest.raises(AssertionError, match="the spells' notes are"):
        family_picks_pass(struct)


@pytest.mark.parametrize("name", ["Claws and Jaws", "Consume Flesh", "Paralysis"])
def test_a_reworded_ghast_ability_stops_the_ghast(name):
    struct = _ghoul()
    (ability,) = (a for a in struct["sections"][1]["abilities"] if a["name"] == name)
    ability["text"] += " It also flies."
    with pytest.raises(AssertionError, match=f"Ghast {name}: "):
        family_picks_pass(struct)


def test_a_missing_ghast_ability_stops_the_ghast():
    struct = _ghoul()
    del struct["sections"][1]["abilities"][0]
    with pytest.raises(AssertionError, match="Ghast: "):
        family_picks_pass(struct)


def test_a_reworded_own_text_stops_the_pick():
    struct = _ghoul()
    struct["monster_family"]["changes"][3]["effects"][1]["item"]["text"] = "Slashing damage."
    with pytest.raises(AssertionError, match="Jaws: not once 'ghoul fever'"):
        family_picks_pass(struct)


_SQUIRMING = "It deals piercing damage. The DC is the worm that walks’s spell DC – 2."


def _worm():
    """Bestiary 2 p. 296."""
    text = """Other verminous types: other verminous variations are possible.

* **Cockroaches**: A worm that walks made of cockroaches gains a +1 bonus to AC and light blindness.
* **Leeches**: A worm that walks made of leeches gains a swim Speed of 25 feet, but its land Speed is 10 feet.
* **Spiders**: A worm that walks made of spiders gains a climb Speed equal to half its land Speed, and half the damage from its Squirming Embrace is poison damage."""
    embrace = _ability("Squirming Embrace", text=_SQUIRMING)
    changes = [{"text": "Abilities.", "effects": _gives(OFFENSE, embrace)}]
    return _family(161, "legacy", [("Other Walking Vermin", text, [])], changes)


def test_each_vermin_changes_only_what_print_says_of_it():
    effect, options = _picked(_worm())
    assert effect["selection"]["max"] == 1
    assert list(options) == ["Cockroaches", "Leeches", "Spiders"]

    ac, blindness = options["Cockroaches"]
    assert ac == {"target": "$.defense.ac.value", "operation": "adjustment", "value": 1}
    assert (blindness["target"], blindness["operation"]) == (_AUTOMATIC, "add_items")
    assert blindness["item"]["name"] == "Light Blindness"
    assert blindness["item"]["ability_type"] == "automatic"
    assert blindness["item"]["universal_monster_ability"] == {"edition": "legacy"}

    walk = f"{_SPEEDS}[?(@.movement_type=='walk')]"
    speed = {"type": "stat_block_section", "subtype": "speed", "unit": "feet"}
    assert options["Leeches"] == [
        {
            "target": _SPEEDS,
            "operation": "add_item",
            "item": {**speed, "name": "swim 25 feet", "movement_type": "swim", "value": 25},
            "conditional": f"{_SPEEDS}[?(@.movement_type=='swim')] == null",
        },
        {"target": f"{walk}.name", "operation": "replace", "value": "10 feet"},
        {"target": f"{walk}.value", "operation": "replace", "value": 10},
    ]
    assert options["Spiders"] == [
        {
            "target": _SPEEDS,
            "operation": "add_item",
            "item": {**speed, "name": "climb", "movement_type": "climb"},
            "conditional": f"{_SPEEDS}[?(@.movement_type=='climb')] == null",
            "value_from": f"{walk}.value | max / 2",
        },
        {
            "target": _of("Squirming Embrace", "text"),
            "operation": "replace",
            "value": f"{_SQUIRMING} Half the damage from its Squirming Embrace is poison damage.",
        },
    ]


@pytest.mark.parametrize("old", ["a +1 bonus to AC", "of 25 feet", "half the damage"])
def test_reworded_vermin_stop_the_pick(old):
    struct = _worm()
    section = struct["sections"][0]
    assert old in section["text"]
    section["text"] = section["text"].replace(old, "something else")
    with pytest.raises(AssertionError, match="no longer says"):
        family_picks_pass(struct)


def _prophet():
    """Shining Kingdoms p. 181."""
    text = (
        "Unlike the more commonplace failed prophets, this variety has void healing and isn’t "
        "immune to healing, vitality, or void."
    )
    names = ("bleed", "healing", "vitality", "void")
    given = [{"target": _IMMUNITIES, "operation": "add_item", "item": {"name": n}} for n in names]
    changes = [{"text": "**Immunities**", "effects": given}]
    return _family(563, "remastered", [("Broken Prophets", text, [])], changes)


def test_a_broken_prophet_loses_only_the_immunities_its_family_gave():
    struct = _prophet()
    marked_immunities_pass(struct)
    link = {
        "type": "link",
        "name": "Failed Prophet",
        "alt": "Failed Prophet",
        "game-obj": "MonsterFamilies",
        "aonid": 563,
    }
    given = [e["item"] for e in struct["monster_family"]["changes"][0]["effects"]]
    assert given == [
        {"name": "bleed"},
        *({"name": n, "link": link} for n in ("healing", "vitality", "void")),
    ]

    _, options = _picked(struct)
    *lost, healing = options["Broken Prophet"]
    assert lost == [
        {
            "target": _IMMUNITIES,
            "operation": "remove_item",
            "names": [name],
            "conditional": "$.defense.hitpoints[?(@.hp>0)].immunities"
            f"[?(@.name=='{name}')].link.aonid == 563",
        }
        for name in ("healing", "vitality", "void")
    ]
    assert healing["target"] == "$.defense.hitpoints[*].automatic_abilities"
    assert healing["operation"] == "add_item"
    assert healing["item"]["name"] == "void healing"
    assert healing["item"]["ability_type"] == "automatic"
    assert healing["item"]["universal_monster_ability"] == {"edition": "remastered"}


def test_a_failed_prophet_before_the_store_has_its_immunities():
    struct = _prophet()
    del struct["monster_family"]["changes"][0]["effects"]
    marked_immunities_pass(struct)
    assert struct == _prophet() | {"monster_family": {"changes": [{"text": "**Immunities**"}]}}


def test_a_failed_prophet_without_one_of_the_marked_immunities_fails():
    struct = _prophet()
    struct["monster_family"]["changes"][0]["effects"].pop()
    with pytest.raises(AssertionError, match=r"does not give the immunities \['void'\]"):
        marked_immunities_pass(struct)


def test_a_failed_prophet_whose_change_gives_something_else_fails():
    struct = _prophet()
    for effect in struct["monster_family"]["changes"][0]["effects"]:
        effect["target"] = "$.defense.hitpoints[*].resistances"
    with pytest.raises(AssertionError, match="immunities .'healing', 'vitality', 'void'"):
        marked_immunities_pass(struct)


def test_a_failed_prophet_without_effects_whose_change_is_renamed_fails():
    struct = _prophet()
    struct["monster_family"]["changes"] = [{"text": "**Immune**"}]
    with pytest.raises(AssertionError, match="0 changes say"):
        marked_immunities_pass(struct)


def test_a_broken_prophet_that_print_rewords_stops_the_pick():
    struct = _prophet()
    text = struct["sections"][0]["text"]
    struct["sections"][0]["text"] = text.replace("vitality, or void", "or vitality")
    with pytest.raises(AssertionError, match="no longer says"):
        family_picks_pass(struct)


@pytest.mark.parametrize(("aonid", "edition"), [(100, "legacy"), (484, "remastered")])
def test_a_werecreature_of_a_larger_animal_is_a_size_larger(aonid, edition):
    says = (
        "- Increase its size by one category if the animal is a larger size than the base humanoid."
    )
    struct = _family(aonid, edition, [("Creating Werecreatures", "Steps.", [])], [{"text": says}])
    effect, options = _picked(struct)
    assert (effect["selection"]["min"], effect["selection"]["max"]) == (0, 1)
    size = {"target": "$.creature_type.size", "operation": "size_increment", "value": 1}
    assert options == {"Larger animal": [size]}


def _harrowkin():
    """Pathfinder #192 p. 82."""
    says = (
        "When the harrowkin attempts a saving throw connected to its suit—that is, Fortitude "
        "(Hammers or Shields), Reflex (Keys or Books), or Will (Stars or Crowns)—if they roll a "
        "success, they get a critical success instead."
    )
    suit = _ability("Defensive Suit", "automatic", text=says)
    text = "Each harrowkin is connected one specific harrow suit and has the following."
    changes = [{"text": "Harrowkin Abilities", "effects": _gives(_AUTOMATIC, suit)}]
    return _family(339, "legacy", [("Harrowkin Abilities", text, [])], changes)


def test_a_suit_is_named_and_sets_the_save():
    effect, options = _picked(_harrowkin())
    assert effect["selection"]["max"] == 1
    suit = "$.interaction_abilities[?(@.name=='Harrowkin Suit')]"
    saves = {
        "Hammers": "Fortitude",
        "Keys": "Reflex",
        "Shields": "Fortitude",
        "Books": "Reflex",
        "Stars": "Will",
        "Crowns": "Will",
    }
    assert options == {
        name: [
            {"target": f"{suit}.text", "operation": "replace", "value": name},
            {
                "target": "$.interaction_abilities",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "ability",
                    "name": "Harrowkin Suit",
                    "ability_type": "interaction",
                    "text": name,
                },
                "conditional": f"{suit} == null",
            },
            {
                "target": f"{_AUTOMATIC}[?(@.name=='Defensive Suit')].text",
                "operation": "replace",
                "value": f"When the harrowkin attempts a {save} saving throw, if they roll a "
                "success, they get a critical success instead.",
            },
        ]
        for name, save in saves.items()
    }
