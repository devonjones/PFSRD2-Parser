"""The picks that swap spells: runelords, serpentfolk and other deities (PFSRD2-Parser-plug)."""

import json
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


def _links(*names, kind="Spells"):
    return [
        {"type": "link", "name": n, "alt": n, "game-obj": kind, "aonid": 100 + i}
        for i, n in enumerate(names)
    ]


def _line(name, text):
    """A line of a printed spell list, with a link for each spell."""
    return {"name": name, "text": text, "links": _links(*text.split("*")[1::2])}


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
        for sin in ("Envy", "Gluttony", "Greed", "Lust", "Pride", "Sloth", "Wrath")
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
    assert (spells["saving_throw"]["dc"], spells["spell_attack"]) == (30, 22)
    assert spells["spell_list"][0]["spells"] == [{"name": "lust"}]


def test_a_sin_the_page_no_longer_prints_fails_loudly():
    page = _runelord_page()
    page["sections"][0]["spells"].pop()
    with pytest.raises(ValueError):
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
    assert not any("value" in e for e in effects[1:])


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


@pytest.mark.parametrize("aonid, held", [(468, {"count_text": "self only"}), (151, {"count": 1})])
def test_only_monster_core_limits_invisibility_to_oneself(aonid, held):
    make_rank, add = _option(aonid, 1, "invisibility (2nd)")
    rank = f"{_INNATE}[?(@.level==2)]"
    # Made only where the creature has no such rank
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
    "aonid, position, third, domain, block",
    [
        (
            183,
            1,
            {"bind undead": 1, "circle of protection": 1, "harm": 3, "vampiric touch": 1},
            "undeath's blessing",
            "Divine Cleric Domain Spells",
        ),
        (
            534,
            0,
            {"bind undead": 1, "chilling darkness": 1, "harm": 5, "vampiric feast": 1},
            "touch of undeath",
            "Cleric Domain Spells",
        ),
    ],
)
def test_a_priest_of_urgathoa_has_the_printed_spells(aonid, position, third, domain, block):
    effects = _option(aonid, position, "Priest of Urgathoa")
    values = _values(effects)
    ranks = _ranks(values[_PREPARED])
    assert list(ranks) == ["3rd", "2nd", "1st", "(3rd)"]
    assert ranks["3rd"] == third
    assert [len(spells) for spells in ranks.values()] == [4, 3, 3, 5]
    (spell,) = values[f"{OFFENSE}[?(@.name=='{block}')].spells.spell_list[*].spells"]
    assert spell["name"] == domain
    assert (OFFENSE, "Healing Hands") in _removed(effects)
    assert [i["name"] for t, i in _added(effects) if t == OFFENSE] == ["Selective Energy"]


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
    ],
)
def test_a_line_that_is_no_spell_list_fails_loudly(aonid, name, text):
    page = _PAGES[aonid]()
    (line,) = [a for s in page["sections"] for a in s["abilities"] if a["name"] == name]
    line.update(_line(name, text))
    with pytest.raises(AssertionError, match=f"{name} is no list"):
        family_picks_pass(page)


def test_a_spell_that_monster_core_no_longer_lists_fails_loudly():
    page = _serpentfolk_page()
    page["sections"][0]["abilities"][2].update(_line("4th", "*glibness*"))
    with pytest.raises(ValueError):
        family_picks_pass(page)


def test_a_pick_that_brings_printed_numbers_goes_before_elite():
    for aonid in (306, 183, 534):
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
