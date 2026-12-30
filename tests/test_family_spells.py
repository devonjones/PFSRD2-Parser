"""The picks that swap spells: runelords, serpentfolk and other deities (PFSRD2-Parser-plug)."""

import json
import re
from pathlib import Path

import pytest

from pfsrd2 import family_spells
from pfsrd2.family_effects import OFFENSE
from pfsrd2.family_picks import family_picks_pass
from pfsrd2.family_spells import SPELL_NOT_OFFERED, SPELL_PICKS
from universal.utils import remove_empty_fields

_PREPARED = f"{OFFENSE}[?(@.name=='Divine Prepared Spells')].spells.spell_list"
_INNATE = f"{OFFENSE}[?(@.name=='Occult Innate Spells')].spells.spell_list"
_DATA = next(
    (p / "pfsrd2-data" for p in Path(__file__).resolve().parents if (p / "pfsrd2-data").is_dir()),
    Path("/nonexistent"),
)


@pytest.fixture(autouse=True)
def no_stores(monkeypatch, stub_trait_items):
    def item(name):
        return {"type": "trait", "name": name}

    monkeypatch.setattr(family_spells, "trait_item", item)


def _links(*names):
    return [
        {"type": "link", "name": n, "alt": n, "game-obj": "Spells", "aonid": 100 + i}
        for i, n in enumerate(names)
    ]


def _line(name, text):
    """A line of a printed spell list, with a link for each spell."""
    return {"name": name, "text": text, "links": _links(*dict.fromkeys(text.split("*")[1::2]))}


def _family(aonid, name, edition, *sections):
    made = [
        {"name": s, "text": t, "abilities": a, "links": links, "sections": []}
        for s, t, a, links in sections
    ]
    monster_family = {"name": name, "changes": []}
    page = {"aonid": aonid, "name": name, "edition": edition, "sections": made}
    return {**page, "monster_family": monster_family}


def _runelord_page():
    """Pathfinder #219 p. 90."""
    text = "A risen runelord's prepared spells depend upon their sinful legacy."
    page = _family(668, "Risen Runelord", "remastered", ("Risen Runelord Spells", text, [], []))
    page["sections"][0]["spells"] = [
        {"name": f"{sin} Spells", "spell_list": [{"level": 6, "spells": [{"name": sin.lower()}]}]}
        # Not in print's order: a sin is found by its name
        for sin in ("Envy", "Greed", "Gluttony", "Lust", "Pride", "Sloth", "Wrath")
    ]
    return page


def _serpentfolk_page():
    """Monster Core p. 302."""
    lines = {
        "6th": "*mislead*, *zealous conviction*",
        "5th": "*mind probe*",
        "4th": "*honeyed words*",
        "3rd": "*dream message*, *enthrall*, *mind reading*",
        "2nd": "*invisibility* (self only)",
        "1st": "*mindlink*, *phantom pain*. Aapoph serpentfolk lack innate spells.",
    }
    text = "Some serpentfolk might have entirely different innate spells. Examples include: 6th."
    abilities = [_line(rank, spells) for rank, spells in lines.items()]
    magic = ("Serpentfolk Magic", text, abilities, [])
    return _family(468, "Serpentfolk", "remastered", magic)


def _legacy_serpentfolk_page():
    """Bestiary 2 p. 236."""
    text = (
        "Some serpentfolk might have entirely different innate spells. These alternative spells "
        "are typically " + family_spells._LEGACY_SPELLS
    )
    links = _links(*family_spells._LEGACY_RANKS)
    return _family(151, "Serpentfolk", "legacy", ("Serpentfolk Magic", text, [], links))


def _deathless_page():
    """Book of the Dead p. 89."""
    adjustments = (
        "Included below are adjustments that can be quickly applied to the above stat blocks to "
        "modify them for other deities.\n\n**Alignment** match the acolyte's deity\n\n"
        "**Chastise Heretic and Denounce Heretic** apply to anyone who doesn't follow the "
        "acolyte's deity"
    )
    gorum = (
        "**Aura** field of bloodshed\n\n**Domain Spells** *athletic rush*, *enduring might* "
        "(hierophant only)\n\n**Spells** replace *goblin pox* with *true strike* and *false life* "
        "with *enlarge*\n\n**Weapon** greatsword (1d12 slashing, versatile P)"
    )
    aura = "**Field of Bloodshed** (abjuration, aura, divine) 20 feet (hierophant 40). All gain."
    lines = [{"name": name, "text": "", "links": []} for name in ("Aura", "Spells", "Weapon")]
    links = _links("athletic rush", "enduring might", "true strike", "enlarge")
    return _family(
        306,
        "Deathless Acolyte",
        "legacy",
        ("Deathless Deities", adjustments, lines, []),
        ("Example Deity: Gorum (CN)", gorum, lines, links),
        ("Alternate Aura", aura, [{"name": "Field of Bloodshed", "text": "All gain."}], []),
    )


def _devotees_page():
    """Gamemastery Guide p. 212-213."""
    lines = {
        "3rd": "*bind undead*, *circle of protection*, *harm* (×3), *vampiric touch*",
        "2nd": "*dispel magic*, *false life*, *ghoulish cravings*",
        "1st": "*bane*, *fear*, *ray of enfeeblement*",
        "Cantrips": "*chill touch*, *detect magic*, *divine lance*, *guidance*, *shield*",
        "Cleric Domain Spell": "*undeath's blessing*",
    }
    swaps = (
        f"{family_spells._SWAPS} An example appears on the facing page. (An acolyte gains only the "
        "1st-level spells, domain spell, and cantrips, and has two 1st-level *heal* spells instead "
        "of three 3rd-level heal spells.) If you swap *harm* spells for heal, replace Healing "
        "Hands with the Selective Energy cleric feat."
    )
    example = [_line(rank, spells) for rank, spells in lines.items()]
    return _family(
        183,
        "Devotees",
        "legacy",
        ("Spell Swap Example", family_spells._NE_URGATHOA, example, []),
        ("Swapping Deities", swaps, [], []),
    )


def _devotee_page():
    """NPC Core p. 28-29."""
    lines = {
        "3rd": "*bind undead*, *chilling darkness*, *harm* (×5), *vampiric feast*",
        "2nd": "*blood vendetta*, *false vitality*, *spiritual armament*",
        "1st": "*enfeeble*, *fear*, *goblin pox*",
        "Cantrips": "*detect magic*, *divine lance*, *guidance*, *read aura*, *void warp*",
        "Cleric Domain Spell": "*touch of undeath*",
    }
    text = (
        "To make a priest of Urgathoa, you would make the following changes to the priest of "
        "Sarenrae, following the bullet points above.\n* Change the holy trait to unholy.\n* Add "
        "Intimidation +14 and remove Medicine +14.\n* Change their scimitar to a scythe. You can "
        "change the 1d6+7 damage to the equivalent 1d10+5 if you want to use the scythe's normal "
        "damage die.\n* Change the spells as follows, and replace healing hands with selective "
        "energy."
    )
    selective = {"name": "Selective Energy", "text": "Up to 5 creatures.", "links": []}
    example = [_line(rank, spells) for rank, spells in lines.items()]
    return _family(
        534,
        "Devotee",
        "remastered",
        ("Swapping Deities", "You can customize an acolyte.", [selective], []),
        ("Deity Swap Example", text, example, []),
    )


_PAGES = {
    668: _runelord_page,
    468: _serpentfolk_page,
    151: _legacy_serpentfolk_page,
    306: _deathless_page,
    183: _devotees_page,
    534: _devotee_page,
}


def _selects(page):
    family_picks_pass(page)
    return [c["effects"][0] for c in page["monster_family"]["changes"]]


def _option(aonid, position, name):
    options = _selects(_PAGES[aonid]())[position]["selection"]["options"]
    (option,) = [o for o in options if o["name"] == name]
    return option["effects"]


def _values(effects):
    """target -> value, for what is replaced."""
    replaced = [e for e in effects if e["operation"] == "replace"]
    values = {e["target"]: e["value"] for e in replaced}
    assert len(values) == len(replaced)
    return values


def _removed(effects):
    return {(e["target"], e["name"]) for e in effects if e["operation"] == "remove_item"}


def _added(effects):
    return [(e["target"], e["item"]) for e in effects if e["operation"].startswith("add_item")]


def _ranks(spell_list):
    """rank as printed -> {spell: how many}."""
    return {r["level_text"]: {s["name"]: s.get("count") for s in r["spells"]} for r in spell_list}


def test_the_spell_picks_are_for_six_families():
    assert set(SPELL_PICKS) == set(_PAGES)
    assert set(SPELL_NOT_OFFERED) == {468, 306, 183, 534}


@pytest.mark.parametrize("aonid", _PAGES)
def test_every_pick_is_optional_and_only_for_the_creatures_it_fits(aonid):
    for select in _selects(_PAGES[aonid]()):
        assert select["selection"]["min"] == 0
        assert select["conditional"]


def test_a_runelord_has_the_spells_of_one_sin():
    (select,) = _selects(_runelord_page())
    assert select["selection"]["max"] == 1
    names = [o["name"] for o in select["selection"]["options"]]
    assert names == ["Envy", "Gluttony", "Greed", "Lust", "Pride", "Sloth", "Wrath"]
    effects = _option(668, 0, "Lust")
    assert _removed(effects) == {(OFFENSE, "Arcane Prepared Spell List")}
    ((_, action),) = _added(effects)
    spells = action["spells"]
    assert spells == {
        "type": "stat_block_section",
        "subtype": "spells",
        "name": "Arcane Prepared Spells",
        "spell_tradition": "Arcane",
        "spell_type": "Prepared Spells",
        "saving_throw": {
            "type": "stat_block_section",
            "subtype": "save_dc",
            "text": "DC 30",
            "dc": 30,
        },
        "spell_attack": 22,
        "spell_list": [{"level": 6, "spells": [{"name": "lust"}]}],
    }


def test_each_sin_has_its_own_spells():
    (select,) = _selects(_runelord_page())
    for option in select["selection"]["options"]:
        ((_, action),) = _added(option["effects"])
        ((spell,),) = [rank["spells"] for rank in action["spells"]["spell_list"]]
        assert spell["name"] == option["name"].lower()


@pytest.mark.parametrize("sins", [[], ["Wrath Spells", "Despair Spells"], ["Wrath Spells"] * 2])
def test_a_runelord_page_with_other_sins_fails_loudly(sins):
    page = _runelord_page()
    blocks = page["sections"][0]["spells"]
    blocks[-1:] = [{**blocks[-1], "name": name} for name in sins]
    with pytest.raises(AssertionError, match="Risen Runelord: .'Envy Spells'"):
        family_picks_pass(page)


def test_a_serpentfolk_can_lose_its_innate_spells_before_it_gains_others():
    own, new = _selects(_serpentfolk_page())
    assert (own["selection"]["max"], new["selection"]["max"]) == (1, 10)
    ((target, value),) = _values(own["selection"]["options"][0]["effects"]).items()
    assert (target, value) == (_INNATE, [])


def test_an_effect_that_empties_a_list_is_published_with_its_empty_value():
    empties = {"operation": "replace", "target": _INNATE, "value": []}
    effects = [dict(empties), {"operation": "add_item", "target": _INNATE, "value": []}]
    effects += [{"operation": "replace", "target": _INNATE, "value": ""}]
    remove_empty_fields(effects)
    assert effects[0] == empties
    no_links = {"operation": "replace", "target": _INNATE, "links": []}
    remove_empty_fields(no_links)
    assert "links" not in no_links
    assert not any("value" in e for e in effects[1:])
    no_effect = {"name": "x", "value": []}
    remove_empty_fields(no_effect)
    assert no_effect == {"name": "x"}


@pytest.mark.parametrize(
    "aonid, spells",
    [
        (
            468,
            [
                "mislead (6th)",
                "zealous conviction (6th)",
                "mind probe (5th)",
                "honeyed words (4th)",
                "dream message (3rd)",
                "enthrall (3rd)",
                "mind reading (3rd)",
                "invisibility (2nd)",
                "mindlink (1st)",
                "phantom pain (1st)",
            ],
        ),
        (
            151,
            [
                "mislead (6th)",
                "zealous conviction (6th)",
                "mind probe (5th)",
                "glibness (4th)",
                "dream message (3rd)",
                "enthrall (3rd)",
                "mind reading (3rd)",
                "invisibility (2nd)",
                "mindlink (1st)",
                "phantom pain (1st)",
            ],
        ),
    ],
)
def test_the_innate_spells_offered_are_the_printed_ones(aonid, spells):
    _, new = _selects(_PAGES[aonid]())
    assert [o["name"] for o in new["selection"]["options"]] == spells


@pytest.mark.parametrize("aonid", [468, 151])
def test_an_innate_spell_makes_its_rank_only_where_that_is_missing(aonid):
    _, new = _selects(_PAGES[aonid]())
    for option in new["selection"]["options"]:
        spell, level = option["name"].removesuffix(")").split(" (")
        rank = f"{_INNATE}[?(@.level=={level[0]})]"
        make_rank, add = option["effects"]
        # Both engines ignore a conditional on add_items
        assert (make_rank["operation"], make_rank["target"]) == ("add_item", _INNATE)
        assert make_rank["conditional"] == f"{rank} == null"
        made = make_rank["item"]
        assert (made["level"], made["level_text"]) == (int(level[0]), level)
        assert (add["target"], add["item"]["name"]) == (f"{rank}.spells", spell)


@pytest.mark.parametrize("aonid, held", [(468, {"count_text": "self only"}), (151, {"count": 1})])
def test_only_monster_core_limits_invisibility_to_oneself(aonid, held):
    make_rank, add = _option(aonid, 1, "invisibility (2nd)")
    rank = f"{_INNATE}[?(@.level==2)]"
    assert make_rank["conditional"] == f"{rank} == null"
    assert (make_rank["target"], make_rank["item"]["spells"]) == (_INNATE, [])
    assert add["target"] == f"{rank}.spells"
    assert {k: v for k, v in add["item"].items() if k.startswith("count")} == held


def test_gorums_deathless_have_his_aura_spells_and_weapon():
    effects = _option(306, 0, "Gorum")
    values = _values(effects)
    assert values["$.creature_type.alignment"] == "Chaotic Neutral"
    aura = "$.defense.automatic_abilities[?(@.name=='Field of Undeath')]"
    assert values[f"{aura}.text"] == "All gain."
    # Nothing of the healing stays, and each creature keeps its own range
    assert values[f"{aura}.links"] == []
    assert f"{aura}.range" not in " ".join(values)
    swapped = {t.split("'")[-2]: v["name"] for t, v in values.items() if "].spells[?" in t}
    assert swapped == {
        "touch of undeath": "athletic rush",
        "malignant sustenance": "enduring might",
        "goblin pox": "true strike",
        "false life": "enlarge",
    }
    scythe = f"{OFFENSE}[?(@.attack.weapon=='scythe')].attack"
    assert values[f"{scythe}.damage[?(@.formula=='1d10+4')].formula"] == "1d12+4"
    assert values[f"{scythe}.damage[?(@.formula=='1d10+8')].formula"] == "1d12+8"
    assert {"name": "Versatile", "type": "trait", "value": "P"} in [i for _, i in _added(effects)]
    assert {n for t, n in _removed(effects) if t == f"{scythe}.traits"} == {"Deadly", "Trip"}


def _told(effect):
    """An effect in one line: "target = value", "target + item" or "target - name"."""
    target = effect["target"].replace(OFFENSE, "actions").replace(".spells.spell_list[*]", "")
    target = target.replace("$.defense.automatic_abilities", "auto")
    target = target.replace("$.defense.reactive_abilities", "reactive")
    target = re.sub(r"\[\?\(@\.[a-z.]+=='([^']*)'\)\]", r"[\1]", target)
    if effect["operation"] == "remove_item":
        return f"{target} - {effect['name']}"
    value = effect["value"] if effect["operation"] == "replace" else effect["item"]
    if isinstance(value, dict):
        link = value.get("link", value)
        words = [value.get("name"), value.get("value"), link.get("game-obj"), link.get("aonid")]
        value = " ".join(str(w) for w in words if w is not None)
    elif value and isinstance(value[0], dict):
        value = ", ".join(v.get("name") or v["level_text"] for v in value)
    return f"{target} {'=' if effect['operation'] == 'replace' else '+'} {value}"


# What print changes, in the order it is applied: a rename comes after what looks for the old name
_DEITY_SWAPS = {
    (
        306,
        0,
        "Gorum",
    ): """\
$.creature_type.alignment = Chaotic Neutral
$.creature_type.traits - Evil
$.creature_type.traits + Chaotic
auto[Field of Undeath].text = All gain.
auto[Field of Undeath].links = []
auto[Field of Undeath].traits - Necromancy
auto[Field of Undeath].traits + Abjuration
auto[Field of Undeath].name = Field of Bloodshed
actions[Divine Cleric Domain Spells].spells[touch of undeath] = athletic rush
actions[Divine Cleric Domain Spells].spells[malignant sustenance] = enduring might
actions[Divine Prepared Spells].spells[goblin pox] = true strike
actions[Divine Prepared Spells].spells[false life] = enlarge
actions[scythe].attack.traits - Deadly
actions[scythe].attack.traits - Trip
actions[scythe].attack.traits + Versatile P
actions[scythe].attack.damage[1d10+4].formula = 1d12+4
actions[scythe].attack.damage[1d10+8].formula = 1d12+8
actions[scythe].attack.weapon = greatsword
reactive[Denounce Heretic].links[Urgathoa] = Gorum Deities 7
reactive[Chastise Heretic].links[Urgathoa] = Gorum Deities 7
$.gear[religious symbol of Urgathoa].links[Urgathoa] = Gorum Deities 7
$.gear[religious symbol of Urgathoa].name = religious symbol of Gorum
$.gear[scythe].links[scythe] = greatsword Weapons 24
$.gear[scythe].name = greatsword
$.gear[+1 scythe].links[scythe] = greatsword Weapons 24
$.gear[+1 scythe].name = +1 greatsword""",
    (
        183,
        0,
        "Acolyte of Urgathoa",
    ): """\
$.creature_type.alignment = Neutral Evil
$.creature_type.traits + Evil
$.statistics.skills + Intimidation 7 Skills 7
actions[staff].attack.traits - Two-Hand
actions[staff].attack.traits + Deadly d10
actions[staff].attack.traits + Trip
actions[staff].attack.damage[1d4+1].damage_type = slashing
actions[staff].attack.weapon = scythe
actions[Divine Prepared Spells].spells.spell_list = 1st, (1st)
actions[Divine Cleric Domain Spells].spells = undeath's blessing
$.gear[religious symbol of Nethys].links[Nethys] = Urgathoa Deities 19
$.gear[religious symbol of Nethys].name = religious symbol of Urgathoa
$.gear[religious text of Nethys].name = religious text of Urgathoa
$.gear[staff].links[staff] = scythe Weapons 39
$.gear[staff].name = scythe""",
    (
        183,
        1,
        "Priest of Urgathoa",
    ): """\
$.creature_type.alignment = Neutral Evil
$.creature_type.traits + Evil
$.statistics.skills + Intimidation 14 Skills 7
actions - Ranged
actions[dagger].attack.bonus.bonuses = [13, 8, 3]
actions[dagger].attack.bonus.link = +8/+3 Rules 322
actions[dagger].attack.traits - Agile
actions[dagger].attack.traits - Versatile
actions[dagger].attack.traits + Deadly d10
actions[dagger].attack.traits + Trip
actions[dagger].attack.damage[1d6+5].damage_type = slashing
actions[dagger].attack.weapon = scythe
actions[Divine Prepared Spells].spells.spell_list = 3rd, 2nd, 1st, (3rd)
actions[Divine Cleric Domain Spells].spells = undeath's blessing
actions - Healing Hands
actions + Selective Energy
$.gear[religious symbol of Pharasma].links[Pharasma] = Urgathoa Deities 19
$.gear[religious symbol of Pharasma].name = religious symbol of Urgathoa
$.gear[+1 dagger].links[+1 dagger] = +1 scythe Weapons 39
$.gear[+1 dagger].name = +1 scythe""",
    (
        534,
        0,
        "Priest of Urgathoa",
    ): """\
$.creature_type.creature_types - Holy
$.creature_type.traits - Holy
$.creature_type.traits + Unholy Traits
$.statistics.skills - Medicine
$.statistics.skills + Intimidation 14 Skills 40
actions[scimitar].attack.traits - Forceful
actions[scimitar].attack.traits - Sweep
actions[scimitar].attack.traits + Deadly d10
actions[scimitar].attack.traits + Trip
actions[scimitar].attack.damage[1d6+8].formula = 1d10+5
actions[scimitar].attack.weapon = scythe
actions[Divine Prepared Spells].spells.spell_list = 3rd, 2nd, 1st, (3rd)
actions[Cleric Domain Spells].spells = touch of undeath
actions - Healing Hands
actions + Selective Energy
$.gear[religious symbol of Sarenrae].links[Sarenrae] = Urgathoa Deities 295
$.gear[religious symbol of Sarenrae].name = religious symbol of Urgathoa
$.gear[+1 scimitar].links[scimitar] = scythe Weapons 394
$.gear[+1 scimitar].name = +1 scythe""",
}


@pytest.mark.parametrize("aonid, position, name", _DEITY_SWAPS)
def test_a_swapped_deity_changes_all_that_print_names(aonid, position, name):
    effects = _option(aonid, position, name)
    told = [_told(e) for e in effects if not e["target"].endswith(".trigger")]
    assert told == _DEITY_SWAPS[aonid, position, name].split("\n")


def test_a_heretic_is_who_does_not_worship_gorum():
    triggers = {t: v for t, v in _values(_option(306, 0, "Gorum")).items() if "trigger" in t}
    assert triggers == {
        f"$.defense.reactive_abilities[?(@.name=='{ability}')].trigger": "A creature within 60 feet "
        f"who the deathless {creature} can see and who doesn't worship Gorum casts a divine spell"
        for ability, creature in (
            ("Denounce Heretic", "acolyte"),
            ("Chastise Heretic", "hierophant"),
        )
    }


def test_the_priest_of_pharasma_gains_the_core_rulebooks_selective_energy():
    effects = _added(_option(183, 1, "Priest of Urgathoa"))
    (ability,) = [item for target, item in effects if target == OFFENSE]
    assert ability["ability_type"] == "offensive"
    assert ability["text"] == (
        "When the priest casts a version of *harm* or *heal* that has an area, they can designate "
        "up to 2 creatures. Those creatures are not targeted by the spell."
    )
    harm, heal = ability["links"]
    assert harm["name"] == "harm"
    assert (heal["name"], heal["game-obj"], heal["aonid"]) == ("heal", "Spells", 148)


_ACTION = "$.offense.offensive_actions"
_DOMAIN = f"{_ACTION}[?(@.name=='Divine Cleric Domain Spells')].spells.spell_list[*].spells"
_HANDS = f"{_ACTION}[?(@.name=='Healing Hands')] != null"
_SERPENTFOLK = f"{_ACTION}[?(@.name=='Occult Innate Spells')] != null"


@pytest.mark.parametrize(
    "aonid, conditionals",
    [
        (668, [f"{_ACTION}[?(@.name=='Arcane Prepared Spell List')] != null"]),
        (468, [_SERPENTFOLK, _SERPENTFOLK]),
        (151, [_SERPENTFOLK, _SERPENTFOLK]),
        (306, ["$.defense.automatic_abilities[?(@.name=='Field of Undeath')] != null"]),
        (
            183,
            [
                "$.gear[?(@.name=='religious text of Nethys')] != null && "
                f"{_DOMAIN}[?(@.name=='cry of destruction')] != null",
                f"{_HANDS} && {_DOMAIN}[?(@.name=='death\\'s call')] != null",
            ],
        ),
        (534, [f"{_ACTION}[?(@.attack.weapon=='scimitar')] != null && {_HANDS}"]),
    ],
)
def test_each_pick_is_for_the_printed_creatures(aonid, conditionals):
    assert [s["conditional"] for s in _selects(_PAGES[aonid]())] == conditionals


@pytest.mark.parametrize("aonid", [306, 183, 534])
def test_a_renamed_thing_is_looked_for_no_more(aonid):
    """Every other effect finds the aura, the Strike and the gear by the old name."""
    for select in _selects(_PAGES[aonid]()):
        for option in select["selection"]["options"]:
            gone = []
            for effect in option["effects"]:
                assert not [g for g in gone if effect["target"].startswith(g)], effect["target"]
                for key in (".name", ".attack.weapon"):
                    if effect["operation"] == "replace" and effect["target"].endswith(key):
                        gone.append(effect["target"].removesuffix(key))
            assert gone


def test_an_acolyte_of_urgathoa_has_only_first_rank_spells():
    effects = _option(183, 0, "Acolyte of Urgathoa")
    values = _values(effects)
    assert values["$.creature_type.alignment"] == "Neutral Evil"
    assert _ranks(values[_PREPARED]) == {
        "1st": {"harm": 2, "bane": 1, "fear": 1, "ray of enfeeblement": 1},
        "(1st)": dict.fromkeys(
            ("chill touch", "detect magic", "divine lance", "guidance", "shield"), 1
        ),
    }
    assert [rank.get("cantrips") for rank in values[_PREPARED]] == [None, True]
    skill = dict(_added(effects))["$.statistics.skills"]
    assert (skill["name"], skill["value"]) == ("Intimidation", 7)
    staff = f"{OFFENSE}[?(@.attack.weapon=='staff')].attack"
    assert values[f"{staff}.damage[?(@.formula=='1d4+1')].damage_type"] == "slashing"
    assert (f"{staff}.traits", "Two-Hand") in _removed(effects)


@pytest.mark.parametrize(
    "aonid, position, name, trait",
    [
        (306, 0, "Gorum", "Chaotic"),
        (183, 0, "Acolyte of Urgathoa", "Evil"),
        (183, 1, "Priest of Urgathoa", "Evil"),
    ],
)
def test_an_alignment_is_a_badge_and_no_creature_type(aonid, position, name, trait):
    effects = _option(aonid, position, name)
    added = [(t, i["name"]) for t, i in _added(effects) if t.startswith("$.creature_type")]
    assert added == [("$.creature_type.traits", trait)]
    assert not [e for e in effects if "creature_types" in e["target"]]


@pytest.mark.parametrize(
    "aonid, position, third, others, domain, block",
    [
        (
            183,
            1,
            {"bind undead": 1, "circle of protection": 1, "harm": 3, "vampiric touch": 1},
            {
                "2nd": {"dispel magic", "false life", "ghoulish cravings"},
                "1st": {"bane", "fear", "ray of enfeeblement"},
                "(3rd)": {"chill touch", "detect magic", "divine lance", "guidance", "shield"},
            },
            "undeath's blessing",
            "Divine Cleric Domain Spells",
        ),
        (
            534,
            0,
            {"bind undead": 1, "chilling darkness": 1, "harm": 5, "vampiric feast": 1},
            {
                "2nd": {"blood vendetta", "false vitality", "spiritual armament"},
                "1st": {"enfeeble", "fear", "goblin pox"},
                "(3rd)": {"detect magic", "divine lance", "guidance", "read aura", "void warp"},
            },
            "touch of undeath",
            "Cleric Domain Spells",
        ),
    ],
)
def test_a_priest_of_urgathoa_has_the_printed_spells(aonid, position, third, others, domain, block):
    effects = _option(aonid, position, "Priest of Urgathoa")
    values = _values(effects)
    ranks = _ranks(values[_PREPARED])
    assert list(ranks) == ["3rd", "2nd", "1st", "(3rd)"]
    assert ranks == {"3rd": third, **{r: dict.fromkeys(names, 1) for r, names in others.items()}}
    assert [rank["level"] for rank in values[_PREPARED]] == [3, 2, 1, 3]
    (harm,) = [s for s in values[_PREPARED][0]["spells"] if s["name"] == "harm"]
    assert harm["count_text"] == f"×{third['harm']}"
    (spell,) = values[f"{OFFENSE}[?(@.name=='{block}')].spells.spell_list[*].spells"]
    assert spell["name"] == domain
    assert (OFFENSE, "Healing Hands") in _removed(effects)
    assert [i["name"] for t, i in _added(effects) if t == OFFENSE] == ["Selective Energy"]


def test_new_ranks_spells_and_skills_are_shaped_as_creatures_hold_them():
    effects = _option(183, 1, "Priest of Urgathoa")
    third, *_, cantrips = _values(effects)[_PREPARED]
    rank = {"type": "stat_block_section", "subtype": "spell_list", "level": 3}
    assert {k: v for k, v in third.items() if k != "spells"} == {**rank, "level_text": "3rd"}
    held = {k: v for k, v in cantrips.items() if k != "spells"}
    assert held == {**rank, "level_text": "(3rd)", "cantrips": True}
    link = {"type": "link", "name": "bind undead", "alt": "bind undead", "game-obj": "Spells"}
    assert third["spells"][0] == {
        "type": "stat_block_section",
        "subtype": "spell",
        "name": "bind undead",
        "links": [{**link, "aonid": 100}],
        "count": 1,
    }
    skill = dict(_added(effects))["$.statistics.skills"]
    assert skill == {
        "type": "stat_block_section",
        "subtype": "skill",
        "name": "Intimidation",
        "link": {
            "type": "link",
            "name": "Intimidation",
            "alt": "Intimidation",
            "game-obj": "Skills",
            "aonid": 7,
        },
        "value": 14,
    }


def test_the_priest_of_sarenrae_gains_the_pages_selective_energy():
    effects = _added(_option(534, 0, "Priest of Urgathoa"))
    (ability,) = [item for target, item in effects if target == OFFENSE]
    assert (ability["name"], ability["text"]) == ("Selective Energy", "Up to 5 creatures.")


def test_the_new_aura_has_its_own_links():
    page = _deathless_page()
    links = _links("bane")
    page["sections"][-1]["abilities"][0]["links"] = links
    (select,) = _selects(page)
    values = _values(select["selection"]["options"][0]["effects"])
    assert values["$.defense.automatic_abilities[?(@.name=='Field of Undeath')].links"] == links


def test_a_scythe_is_not_agile_as_the_dagger_was():
    effects = _option(183, 1, "Priest of Urgathoa")
    dagger = f"{OFFENSE}[?(@.attack.weapon=='dagger')].attack"
    values = _values(effects)
    assert values[f"{dagger}.bonus.bonuses"] == [13, 8, 3]
    assert values[f"{dagger}.bonus.link"]["name"] == "+8/+3"
    assert (f"{dagger}.traits", "Agile") in _removed(effects)
    # The thrown dagger goes before the other effects look for a dagger
    removes_thrown = {"target": OFFENSE, "operation": "remove_item", "name": "Ranged"}
    first = next(i for i, e in enumerate(effects) if e["target"].startswith(dagger))
    assert effects.index(removes_thrown) < first


def test_a_remastered_priest_changes_sanctification_and_skill():
    effects = _option(534, 0, "Priest of Urgathoa")
    # Creatures hold a sanctification twice: as a badge and as a creature type
    for held in ("traits", "creature_types"):
        assert (f"$.creature_type.{held}", "Holy") in _removed(effects)
    assert ("$.statistics.skills", "Medicine") in _removed(effects)
    added = {t: i["name"] for t, i in _added(effects) if t.startswith(("$.creature", "$.stat"))}
    assert added == {"$.creature_type.traits": "Unholy", "$.statistics.skills": "Intimidation"}
    values = _values(effects)
    scimitar = f"{OFFENSE}[?(@.attack.weapon=='scimitar')].attack"
    assert values[f"{scimitar}.damage[?(@.formula=='1d6+8')].formula"] == "1d10+5"


@pytest.mark.parametrize(
    "aonid, printed",
    [
        (468, "entirely different innate spells"),
        (151, "*glibness*"),
        (306, "match the acolyte's deity"),
        (306, "field of bloodshed"),
        (306, "(hierophant only)"),
        (306, "*goblin pox* with *true strike*"),
        (306, "(1d12 slashing, versatile P)"),
        (306, "20 feet (hierophant 40)"),
        (306, "(abjuration, aura, divine)"),
        (306, "who doesn't follow the acolyte's deity"),
        (183, "NE acolyte or priest"),
        (183, "+14 (or +7)"),
        (183, "two 1st-level *heal* spells"),
        (183, "replace Healing Hands"),
        (534, "holy trait to unholy"),
        (534, "remove Medicine +14"),
        (534, "1d10+5"),
        (534, "replace healing hands"),
    ],
)
def test_a_page_that_no_longer_says_it_fails_loudly(aonid, printed):
    page = _PAGES[aonid]()
    (section,) = [s for s in page["sections"] if printed in s["text"]]
    section["text"] = section["text"].replace(printed, "something else")
    with pytest.raises(AssertionError, match="no longer says"):
        family_picks_pass(page)


@pytest.mark.parametrize(
    "aonid, name, text",
    [
        (183, "3rd", "*bind undead*, *harm* x3"),
        (534, "Cantrips", "*detect magic* and *guidance*"),
        (468, "1st", "*mindlink*, *phantom pain*. Aapophs lack them."),
        (183, "1st", ""),
        (534, "2nd", ""),
    ],
)
def test_a_line_that_is_no_spell_list_fails_loudly(aonid, name, text):
    page = _PAGES[aonid]()
    (line,) = [a for s in page["sections"] for a in s["abilities"] if a["name"] == name]
    line.update(_line(name, text))
    with pytest.raises(AssertionError, match=f"{name} is no list"):
        family_picks_pass(page)


@pytest.mark.parametrize("note", ["x3", "3", "×3, at will"])
def test_a_note_that_is_no_known_one_fails_loudly(note):
    page = _devotees_page()
    page["sections"][0]["abilities"][0].update(_line("3rd", f"*harm* ({note})"))
    with pytest.raises(AssertionError, match="harm: unknown note"):
        family_picks_pass(page)


def test_a_spell_line_printed_twice_fails_loudly():
    page = _devotees_page()
    page["sections"][0]["abilities"].append(_line("3rd", "*fear*"))
    with pytest.raises(AssertionError, match="Devotees: 2 abilities named '3rd'"):
        family_picks_pass(page)


@pytest.mark.parametrize(
    "aonid, option, name",
    [
        (668, family_spells._sin, "Envy"),
        (151, family_spells._innate, ("glibness (4th)", "glibness", 4)),
        (306, family_spells._gorum, "Gorum"),
    ],
)
def test_a_section_printed_twice_fails_loudly(aonid, option, name):
    page = _PAGES[aonid]()
    option(page, name)
    page["sections"] += [{**section, "abilities": []} for section in page["sections"]]
    with pytest.raises(ValueError, match="too many values"):
        option(page, name)


_TWO_DOMAIN = ("Cleric Domain Spell", "*undeath's blessing*, *bane*")
_TWO_HARM = ("3rd", "*harm*, *harm* (×3)")


@pytest.mark.parametrize(
    "aonid, option, printed",
    [
        (183, family_spells._acolyte, _TWO_DOMAIN),
        (183, family_spells._acolyte, _TWO_HARM),
        (183, family_spells._priest, _TWO_DOMAIN),
        (183, family_spells._priest, _TWO_HARM),
        (534, family_spells._sarenrae, _TWO_DOMAIN),
    ],
)
def test_two_spells_where_a_pick_takes_one_fail_loudly(aonid, option, printed):
    page = _PAGES[aonid]()
    option(page, "Urgathoa")
    (line,) = [a for s in page["sections"] for a in s["abilities"] if a["name"] == printed[0]]
    line.update(_line(*printed))
    with pytest.raises(ValueError, match="too many values"):
        option(page, "Urgathoa")


@pytest.mark.parametrize(
    "text", ["*glibness*", "*honeyed words*, *synesthesia*", "*honeyed words*, *honeyed words*"]
)
def test_other_spells_than_those_offered_fail_loudly(text):
    page = _serpentfolk_page()
    page["sections"][0]["abilities"][2].update(_line("4th", text))
    with pytest.raises(AssertionError, match="Serpentfolk: 4th is"):
        family_picks_pass(page)


@pytest.mark.parametrize("ids, fails", [((), True), ((1, 2), True), ((1, 1), False)])
def test_a_spell_has_one_link(ids, fails):
    links = [{"name": "bane", "aonid": aonid} for aonid in ids]
    if fails:
        with pytest.raises(ValueError):
            family_spells.spell_item("bane", links)
    else:
        assert family_spells.spell_item("bane", links)["links"] == links[:1]


def test_a_pick_that_brings_printed_numbers_goes_before_elite():
    for aonid in (668, 306, 183, 534):
        for select in _selects(_PAGES[aonid]()):
            assert "before Elite or Weak" in select["selection"]["description"]


@pytest.mark.skipif(not _DATA.is_dir(), reason="needs pfsrd2-data beside the parser")
@pytest.mark.parametrize(
    "path, weapon, formula, bonuses",
    [
        ("monsters/book_of_the_dead/deathless_acolyte_of_urgathoa", "scythe", "1d10+4", None),
        ("monsters/book_of_the_dead/deathless_hierophant_of_urgathoa", "scythe", "1d10+8", None),
        ("npcs/gamemastery_guide/acolyte_of_nethys", "staff", "1d4+1", None),
        ("npcs/gamemastery_guide/priest_of_pharasma", "dagger", "1d6+5", [13, 9, 5]),
        ("npcs/npc_core/priest_of_sarenrae", "scimitar", "1d6+8", None),
    ],
)
def test_the_creatures_still_print_the_numbers_that_the_picks_look_for(
    path, weapon, formula, bonuses
):
    creature = json.loads((_DATA / f"{path}.json").read_text())["stat_block"]
    strikes = [a["attack"] for a in creature["offense"]["offensive_actions"] if "attack" in a]
    strike = next(s for s in strikes if s["weapon"] == weapon)
    assert [d["formula"] for d in strike["damage"]] == [formula]
    if bonuses:
        assert strike["bonus"]["bonuses"] == bonuses
