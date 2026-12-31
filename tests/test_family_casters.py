"""The ravener spellcaster and the divine warden's deity (PFSRD2-Parser-plug)."""

import copy
import json
import os
from pathlib import Path

import jsonschema
import pytest

from pfsrd2 import family_casters
from pfsrd2.family_casters import CASTER_PICKS
from pfsrd2.family_effects import OFFENSE
from pfsrd2.family_picks import family_picks_pass
from pfsrd2.schema import get_schema

_AUTOMATIC = "$.defense.automatic_abilities"
_TRAITS = "$.creature_type.traits"
_PREPARED = f"{OFFENSE}[?(@.spells.spell_type=='Prepared Spells')]"
_SPONTANEOUS = f"{OFFENSE}[?(@.spells.spell_type=='Spontaneous Spells')]"
_DESTRUCTION = f"{_AUTOMATIC}[?(@.name=='Divine Destruction')]"
_DC = f"{_DESTRUCTION}.saving_throw[*].dc | max"
_INNATE = f"{OFFENSE}[?(@.name=='Divine Warden Innate Spells')]"
_DOMAIN = f"{OFFENSE}[?(@.name=='Divine Warden Domain Spells')]"


@pytest.fixture(autouse=True)
def no_stores(monkeypatch, stub_trait_items):
    monkeypatch.setattr(family_casters, "trait_item", _trait)


def _trait(name):
    return {"type": "trait", "name": name}


def _links(*names):
    return [
        {"type": "link", "name": n, "alt": n, "game-obj": "Spells", "aonid": 100 + i}
        for i, n in enumerate(names)
    ]


def _family(aonid, edition, sections, gives, lines=()):
    """`gives`: (target, ability) of what every member has."""
    items = [{"target": t, "operation": "add_items", "item": a} for t, a in gives]
    changes = [{"text": "Its abilities", "effects": items}, *({"text": t} for t in lines)]
    return {
        "aonid": aonid,
        "name": f"Family {aonid}",
        "edition": edition,
        "sections": [
            {"name": n, "text": t, "abilities": [], "links": links, "sections": []}
            for n, t, links in sections
        ],
        "monster_family": {"changes": changes},
    }


_LISTS = {
    148: {
        "10th": ("wish",),
        "9th": ("power word kill", "telepathic demand", "weird"),
        "8th": ("disappearance", "maze", "mind blank"),
        "7th": ("contingency", "energy aegis", "spell turning"),
    },
    617: {
        "10th": ("manifestation",),
        "9th": ("massacre", "seize soul", "telepathic demand"),
        "8th": ("disappearance", "hidden mind", "quandary"),
        "7th": ("energy aegis", "execute", "spell riposte"),
    },
}


def _ravener(aonid):
    """Bestiary 2 p. 223 and Monster Core 2 p. 271."""
    edition, rank = {148: ("legacy", "level"), 617: ("remastered", "rank")}[aonid]
    ranks = _LISTS[aonid]
    listed = "\n".join(
        f"* **{text}** {', '.join(f'*{n}*' for n in names)}" for text, names in ranks.items()
    )
    text = (
        "Instead of gaining the vicious criticals ability, a ravener spellcaster gains new spells. "
        f"Either way, increase its cantrip {rank} by 1. For a typical ancient dragon, consider "
        f"the following spells to fill in the new slots.\n{listed}"
    )
    links = _links(*(n for names in ranks.values() for n in names))
    gives = [
        (OFFENSE, {"name": "Consume Soul"}),
        (OFFENSE, {"name": "Vicious Criticals"}),
    ]
    sections = [("Ravener Spellcasters", text, links), ("Ravener Treasure", "Gems.", [])]
    return _family(aonid, edition, sections, gives)


_ADVANCED = (
    "If the divine warden is at least 10th level, it also gains the advanced domain spells for its "
    "chosen domains, and its focus pool increases to 2 Focus Points."
)
_DOMAINS = (
    "The divine warden selects two of its patron deity's domains. The divine warden has a focus "
    "pool of 1 Focus Point."
)
_ALIGNMENT = "Its alignment changes to match that of its patron deity."
_SANCTIFIED = "gaining the holy or unholy traits as preferred by their deity."


def _sanctification():
    options = [
        {"name": n, "effects": [{"target": _TRAITS, "operation": "add_item", "item": _trait(n)}]}
        for n in ("Holy", "Unholy")
    ]
    return {
        "text": _SANCTIFIED,
        "effects": [
            {"target": _TRAITS, "operation": "select", "selection": {"options": options}},
        ],
    }


def _warden(aonid):
    """Bestiary 3 p. 72-73 and Monster Core 2 p. 114-115."""
    legacy = aonid == 279
    lance = "A divine warden gains *divine lance* as an innate cantrip."
    if legacy:
        lance = (
            "A divine warden whose patron deity has any alignment components gains *divine lance* "
            "as an innate cantrip. A divine warden with a neutral patron deity instead gains "
            "*daze* as an innate cantrip."
        )
    font = (
        "This damage is either positive or negative, determined by the patron deity's divine font."
    )
    weapon = (
        "A divine warden always wields its patron deity's favored weapon. If the weapon is ranged, "
        "it makes ammunition."
    )
    damage = {"formula": "1d6"} if legacy else {"formula": "1d6", "damage_type": "spirit"}
    gives = [
        (
            _AUTOMATIC,
            {
                "name": "Divine Destruction",
                "text": font if legacy else "It erupts.",
                "damage": [damage],
                "saving_throw": [{"save_type": "Ref"}],
            },
        ),
        (
            _AUTOMATIC,
            {
                "name": "Divine Innate Spells",
                "text": lance,
                "links": _links("divine lance", "daze"),
            },
        ),
        (OFFENSE, {"name": "Faithful Weapon", "text": weapon}),
    ]
    text = f"This deity is the divine warden's patron deity. {font} {lance} {_DOMAINS} {_ADVANCED}"
    edition = "legacy" if legacy else "remastered"
    lines = [_ALIGNMENT] if legacy else []
    struct = _family(aonid, edition, [("Creating a Divine Warden", text, [])], gives, lines)
    if not legacy:
        struct["monster_family"]["changes"].append(_sanctification())
    return struct


def _page(aonid):
    return _ravener(aonid) if aonid in _LISTS else _warden(aonid)


def _picked(struct):
    """[(select, {option: effects})] of the page's picks."""
    family_picks_pass(struct)
    changes = struct["monster_family"]["changes"][-len(CASTER_PICKS[struct["aonid"]]) :]
    selects = [c["effects"][0]["selection"] for c in changes]
    return [(s, {o["name"]: o.get("effects") for o in s["options"]}) for s in selects]


def _ability(struct, name):
    (effect,) = [
        e
        for c in struct["monster_family"]["changes"]
        for e in c.get("effects", [])
        if e.get("item", {}).get("name") == name
    ]
    return effect["item"]


@pytest.mark.parametrize("aonid", [148, 617])
def test_a_ravener_spellcaster_loses_vicious_criticals_and_raises_its_cantrips(aonid):
    ((select, options), _) = _picked(_ravener(aonid))
    effects = options["Ravener spellcaster"]
    assert (select["min"], select["max"]) == (0, 1)
    assert effects[:2] == [
        {
            "target": OFFENSE,
            "operation": "remove_item",
            "name": "Vicious Criticals",
            "conditional": f"{kind} != null",
        }
        for kind in (_PREPARED, _SPONTANEOUS)
    ]
    for kind, raised in ((_PREPARED, effects[2:20]), (_SPONTANEOUS, effects[20:])):
        cantrips = f"{kind}.spells.spell_list[?(@.level_text=='(%s)')]"
        # Highest first: a rank just raised is not raised again
        assert raised[:4] == [
            _replace(f"{cantrips % '9th'}.level", 10),
            _replace(f"{cantrips % '9th'}.level_text", "(10th)"),
            _replace(f"{cantrips % '8th'}.level", 9),
            _replace(f"{cantrips % '8th'}.level_text", "(9th)"),
        ]
        assert raised[-2:] == [
            _replace(f"{cantrips % '1st'}.level", 2),
            _replace(f"{cantrips % '1st'}.level_text", "(2nd)"),
        ]
        assert [e["value"] for e in raised[::2]] == [10, 9, 8, 7, 6, 5, 4, 3, 2]


def _replace(target, value):
    return {"target": target, "operation": "replace", "value": value}


def test_a_ravener_is_offered_the_spells_of_its_page():
    names = [
        "wish (10th)",
        "power word kill (9th)",
        "telepathic demand (9th)",
        "weird (9th)",
        "disappearance (8th)",
        "maze (8th)",
        "mind blank (8th)",
        "contingency (7th)",
        "energy aegis (7th)",
        "spell turning (7th)",
    ]
    (_, (select, options)) = _picked(_ravener(148))
    assert list(options) == names
    assert (select["min"], select["max"]) == (0, 3)


def test_a_remastered_ravener_spell_names_its_traditions():
    (_, (select, options)) = _picked(_ravener(617))
    assert list(options) == [
        "manifestation (10th; arcane, divine, occult, primal)",
        "massacre (9th; arcane, divine, primal)",
        "seize soul (9th; divine, occult)",
        "telepathic demand (9th; arcane, divine, occult)",
        "disappearance (8th; arcane, occult)",
        "hidden mind (8th; arcane, occult)",
        "quandary (8th; arcane, occult)",
        "energy aegis (7th; arcane, divine, occult, primal)",
        "execute (7th; divine, primal)",
        "spell riposte (7th; arcane, divine, occult)",
    ]
    assert "the same tradition as the original dragon's" in select["description"]


def test_a_ravener_spell_goes_to_its_rank_which_is_made_if_missing():
    (_, (_, options)) = _picked(_ravener(148))
    spell = {
        "type": "stat_block_section",
        "subtype": "spell",
        "name": "maze",
        "count": 1,
        "links": [
            {"type": "link", "name": "maze", "alt": "maze", "game-obj": "Spells", "aonid": 105}
        ],
    }
    expected = []
    for kind in (_PREPARED, _SPONTANEOUS):
        spells = f"{kind}.spells.spell_list"
        rank = f"{spells}[?(@.level_text=='8th')]"
        expected += [
            {
                "target": spells,
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "spell_list",
                    "level": 8,
                    "level_text": "8th",
                    "spells": [],
                },
                "conditional": f"{kind} != null && {rank} == null",
            },
            {"target": f"{rank}.spells", "operation": "add_item", "item": spell},
        ]
    assert options["maze (8th)"] == expected


@pytest.mark.parametrize(
    "old, new",
    [
        ("*maze*", "*slow*"),  # another spell
        ("**9th** *power word kill*, ", "**9th** "),  # one less
        ("*maze*, ", "*maze* (cold only), "),  # a note that the pick would lose
        ("**8th**", "**6th**"),  # another rank
        ("\n* **8th**", "\n* *slow*\n* **8th**"),  # a line without a rank
        ("cantrip level by 1", "cantrip level by 2"),
    ],
)
def test_a_ravener_page_that_says_something_else_fails(old, new):
    struct = _ravener(148)
    section = struct["sections"][0]
    assert section["text"].count(old) == 1
    section["text"] = section["text"].replace(old, new)
    with pytest.raises(AssertionError):
        family_picks_pass(struct)


def _blocks(effects, block):
    """[(level condition, spells)] of the effects that add this block."""
    name = block.split("'")[1]
    return [
        (e["conditional"], e["item"]["spells"])
        for e in effects
        if e["operation"] == "add_item" and e["item"]["name"] == name
    ]


def _at(blocks, level):
    """The one block that a creature of this level gets."""
    found = [
        spells
        for conditional, spells in blocks
        if eval(conditional.replace("$.creature_type.level", str(level)).replace("&&", "and"))
    ]
    assert len(found) == 1
    return found[0]


@pytest.mark.parametrize(
    "aonid, pick, option, cantrip",
    [
        (279, 1, "divine lance", "divine lance"),
        (279, 1, "daze", "daze"),
        (279, 2, "Nethys", "daze"),
        (581, 0, "Pharasma", "divine lance"),
    ],
)
def test_a_warden_has_its_cantrip_at_half_its_level(aonid, pick, option, cantrip):
    effects = _picked(_warden(aonid))[pick][1][option]
    blocks = _blocks(effects, _INNATE)
    for level, rank, text in ((-1, 1, "(1st)"), (2, 1, "(1st)"), (5, 3, "(3rd)"), (6, 3, "(3rd)")):
        (listed,) = _at(blocks, level)["spell_list"]
        assert (listed["level"], listed["level_text"], listed["cantrips"]) == (rank, text, True)
        assert [s["name"] for s in listed["spells"]] == [cantrip]
    assert [_at(blocks, n)["spell_list"][0]["level"] for n in (16, 20, 25)] == [8, 10, 10]
    block = _at(blocks, 5)
    assert (block["spell_type"], block["spell_tradition"]) == ("Innate Spells", "Divine")
    assert block["saving_throw"] == {
        "type": "stat_block_section",
        "subtype": "save_dc",
        "text": "DC",
    }
    added = effects.index(next(e for e in effects if e.get("operation") == "add_item"))
    fills = [e for e in effects[added:] if e["target"].startswith(_INNATE)]
    dc = {"target": f"{_INNATE}.spells.saving_throw.dc", "operation": "fill", "value_from": _DC}
    attack = {
        "target": f"{_INNATE}.spells.spell_attack",
        "operation": "fill",
        "value_from": f"{_DC} - 8",
    }
    assert fills == ([dc, attack] if cantrip == "divine lance" else [dc])


@pytest.mark.parametrize("aonid, pick, option", [(279, 1, "daze"), (581, 0, "Pharasma")])
def test_a_wardens_cantrip_takes_the_place_of_the_rule_and_of_another_pick(aonid, pick, option):
    effects = _picked(_warden(aonid))[pick][1][option]
    first = next(i for i, e in enumerate(effects) if e.get("item", {}).get("spells"))
    rule = f"{_AUTOMATIC}[?(@.name=='Divine Innate Spells')]"
    assert effects[first - 2 : first] == [
        {
            "target": _AUTOMATIC,
            "operation": "remove_item",
            "name": "Divine Innate Spells",
            "conditional": f"{rule} != null",
        },
        {
            "target": OFFENSE,
            "operation": "remove_item",
            "name": "Divine Warden Innate Spells",
            "conditional": f"{_INNATE} != null",
        },
    ]


@pytest.mark.parametrize(
    "aonid, pick, option, basic, advanced",
    [
        (
            279,
            2,
            "Nethys",
            [("cry of destruction", 410), ("protector's sacrifice", 441)],
            [("destructive aura", 415), ("protector's sphere", 442)],
        ),
        (
            581,
            0,
            "Pharasma",
            [("death's call", 1792), ("healer's blessing", 1808)],
            [("eradicate undeath", 1793), ("rebuke death", 1809)],
        ),
    ],
)
def test_a_sample_deitys_domain_spells(aonid, pick, option, basic, advanced):
    effects = _picked(_warden(aonid))[pick][1][option]
    blocks = _blocks(effects, _DOMAIN)
    for level, rank, points, spells in (
        (5, 3, 1, basic),
        (9, 5, 1, basic),
        (10, 5, 2, basic + advanced),
        (21, 10, 2, basic + advanced),
    ):
        block = _at(blocks, level)
        (listed,) = block["spell_list"]
        assert (block["focus_points"], listed["level"]) == (points, rank)
        assert "cantrips" not in listed
        assert [(s["name"], s["links"][0]["aonid"]) for s in listed["spells"]] == spells
        assert {s["links"][0]["game-obj"] for s in listed["spells"]} == {"Spells"}
        assert (block["type"], block["subtype"]) == ("stat_block_section", "spells")
        assert block["spell_type"] == "Cleric Domain Spells"
    dc = {"target": f"{_DOMAIN}.spells.saving_throw.dc", "operation": "fill", "value_from": _DC}
    assert dc in effects


@pytest.mark.parametrize("pick, option", [(0, "Negative"), (2, "Nethys")])
def test_a_font_replaces_the_other(pick, option):
    effects = _picked(_warden(279))[pick][1][option]
    traits = f"{_DESTRUCTION}.traits"
    damage_type = f"{_DESTRUCTION}.damage[*].damage_type"
    of_font = [e for e in effects if e["target"] in (traits, damage_type)]
    assert of_font == [
        *(
            {
                "target": traits,
                "operation": "remove_item",
                "name": name,
                "conditional": f"{traits}[?(@.name=='{name}')] != null",
            }
            for name in ("Negative", "Positive")
        ),
        {"target": traits, "operation": "add_item", "item": _trait("Negative")},
        {"target": damage_type, "operation": "fill", "value": "negative"},
        {"target": damage_type, "operation": "replace", "value": "negative"},
    ]


def test_a_positive_font():
    effects = _picked(_warden(279))[0][1]["Positive"]
    assert [e["name"] for e in effects[:2]] == ["Positive", "Negative"]
    assert effects[2]["item"] == _trait("Positive")
    assert [e["value"] for e in effects[3:]] == ["positive", "positive"]


def test_nethys_makes_the_warden_neutral():
    effects = _picked(_warden(279))[2][1]["Nethys"]
    assert effects[:6] == [
        {"target": "$.creature_type.alignment", "operation": "replace", "value": "Neutral"},
        *(
            {
                "target": _TRAITS,
                "operation": "remove_item",
                "name": name,
                "conditional": f"{_TRAITS}[?(@.name=='{name}')] != null",
            }
            for name in ("Lawful", "Chaotic", "Good", "Evil")
        ),
        {
            "target": _TRAITS,
            "operation": "add_item",
            "item": _trait("Neutral"),
            "conditional": f"{_TRAITS}[?(@.name=='Neutral')] == null",
        },
    ]


@pytest.mark.parametrize(
    "aonid, pick, option, weapon, weapon_id",
    [(279, 2, "Nethys", "staff", 12), (581, 0, "Pharasma", "dagger", 358)],
)
def test_a_sample_deitys_weapon(aonid, pick, option, weapon, weapon_id):
    effects = _picked(_warden(aonid))[pick][1][option]
    held = f"{OFFENSE}[?(@.name=='Faithful Weapon')].ability"
    link = {"type": "link", "name": weapon, "alt": weapon, "game-obj": "Weapons"}
    assert [e for e in effects if e["target"].startswith(held)] == [
        {
            "target": f"{held}.text",
            "operation": "replace",
            "value": "A divine warden always wields its patron deity's favored weapon, in this "
            f"case a {weapon}. If the weapon is ranged, it makes ammunition.",
        },
        {
            "target": f"{held}.links",
            "operation": "add_item",
            "item": {**link, "aonid": weapon_id},
        },
    ]
    assert not any("attack" in e.get("item", {}) for e in effects)


def test_pharasma_gives_mask_of_fate():
    effects = _picked(_warden(581))[0][1]["Pharasma"]
    (mask,) = [e["item"] for e in effects if e.get("item", {}).get("name") == "Mask of Fate"]
    assert mask["action_type"] == {
        "type": "stat_block_section",
        "subtype": "action_type",
        "name": "Two Actions",
    }
    assert mask["ability_type"] == "offensive"
    assert mask["traits"] == [_trait("Divine"), _trait("Misfortune")]
    assert mask["text"] == (
        "The divine warden of Pharasma peers at a single creature within 60 feet through the eyes "
        "of its mask to alter its destiny. The target must attempt a Will save."
    )
    assert (mask["range"]["range"], mask["range"]["text"]) == (60, "within 60 feet")
    save = {"type": "stat_block_section", "subtype": "save_dc", "save_type": "Will"}
    assert mask["saving_throw"] == [{**save, "text": "Will save"}]
    link = {"type": "link", "name": "Pharasma", "alt": "Pharasma", "game-obj": "Deities"}
    assert mask["links"] == [{**link, "aonid": 290}]
    assert mask["critical_success"] == "The target is unaffected."
    against = "a divine effect from a divine warden of Pharasma or worshipper of Pharasma"
    assert mask["success"] == (
        "The target takes a –1 status penalty to the next saving throw it attempts within the "
        f"next minute against {against}."
    )
    assert mask["failure"] == (
        "For the next saving throw the target attempts within the next minute against "
        f"{against}, it rolls twice and takes the worse result."
    )
    assert mask["critical_failure"] == (
        "As failure, but the misfortune effect applies to all applicable saving throws."
    )
    assert effects[-1] == {
        "target": f"{OFFENSE}[?(@.name=='Mask of Fate')].ability.saving_throw[*].dc",
        "operation": "fill",
        "value_from": _DC,
    }


@pytest.mark.parametrize("aonid, pick, option", [(279, 2, "Nethys"), (581, 0, "Pharasma")])
def test_a_sample_deity_says_what_it_leaves_out(aonid, pick, option):
    select, _ = _picked(_warden(aonid))[pick]
    assert "no Strike is added" in select["description"]
    assert "the highest of them, which is our reading" in select["description"]
    assert ("Mask of Fate's DC" in select["description"]) == (aonid == 581)
    assert ("wins over a divine font or cantrip" in select["description"]) == (aonid == 279)


@pytest.mark.parametrize(
    "aonid, sentence",
    [
        (279, "has any alignment components"),
        (279, "gains *daze*"),
        (279, "2 Focus Points."),
        (279, "selects two of"),
        (279, "pool of 1 Focus"),
        (581, "gains *divine lance*"),
        (581, "2 Focus Points."),
    ],
)
def test_a_warden_page_that_says_something_else_fails(aonid, sentence):
    struct = _warden(aonid)
    section = struct["sections"][0]
    assert sentence in section["text"]
    section["text"] = section["text"].replace(sentence, "something else")
    with pytest.raises(AssertionError):
        family_picks_pass(struct)


def test_a_warden_page_without_the_font_or_the_alignment_line_fails():
    struct = _warden(279)
    struct["sections"][0]["text"] = struct["sections"][0]["text"].replace(
        "either positive or negative", "negative"
    )
    with pytest.raises(AssertionError, match="no longer says"):
        family_picks_pass(struct)
    struct = _warden(279)
    struct["monster_family"]["changes"].pop()
    with pytest.raises(AssertionError, match="0 changes say"):
        family_picks_pass(struct)


def _another(aonid):
    """(the select, its last option's choose_deity) of the page's patron pick."""
    select, _ = _picked(_warden(aonid))[-1]
    option = select["options"][-1]
    assert set(option) == {"name", "choose_deity"}
    return select, option["choose_deity"]


_LEVEL_10 = {"level": 10, "focus_points": 2}
_NO_INNATE = [
    {
        "target": target,
        "operation": "remove_item",
        "name": name,
        "conditional": f"{target}[?(@.name=='{name}')] != null",
    }
    for target, name in (
        (_AUTOMATIC, "Divine Innate Spells"),
        (OFFENSE, "Divine Warden Innate Spells"),
    )
]


def _cantrip_link(name, aonid):
    return {"type": "link", "name": name, "alt": name, "game-obj": "Spells", "aonid": aonid}


@pytest.mark.parametrize("aonid, sample", [(279, "Nethys"), (581, "Pharasma")])
def test_another_deity_comes_after_the_sample_so_no_saved_pick_moves(aonid, sample):
    select, choose = _another(aonid)
    assert [o["name"] for o in select["options"]] == [sample, "Another deity"]
    assert (select["min"], select["max"]) == (0, 1)
    assert "Another deity is any other" in select["description"]
    edition = {279: "legacy", 581: "remastered"}[aonid]
    assert choose["from"] == {"type": "deity", "edition": edition}


@pytest.mark.parametrize("aonid", [279, 581])
def test_what_both_wardens_take_from_any_deity(aonid):
    _, choose = _another(aonid)
    parts = choose["parts"]
    assert parts["domains"] == {
        "count": 2,
        "name": "Divine Warden Domain Spells",
        "spell_type": "Cleric Domain Spells",
        "focus_points": 1,
        "advanced": _LEVEL_10,
        "dc": _DC,
    }
    assert parts["weapon"] == {
        "target": f"{OFFENSE}[?(@.name=='Faithful Weapon')].ability",
        "text": "A divine warden always wields its patron deity's favored weapon, in this case "
        "{weapon}. If the weapon is ranged, it makes ammunition.",
    }
    cantrip = {
        "effects": _NO_INNATE,
        "name": "Divine Warden Innate Spells",
        "spell_type": "Innate Spells",
        "spell": _cantrip_link("divine lance", 100),
        "dc": _DC,
        "attack": f"{_DC} - 8",
    }
    if aonid == 279:
        # c0 and c1 are the page's own changes, then font, cantrip and patron
        cantrip |= {"neutral": _cantrip_link("daze", 101), "replaces": ["c3/e0"]}
    assert parts["cantrip"] == cantrip


def test_a_legacy_warden_takes_the_alignment_and_the_font():
    picked = _picked(_warden(279))
    parts = picked[-1][0]["options"][-1]["choose_deity"]["parts"]
    assert set(parts) == {"alignment", "font", "cantrip", "domains", "weapon"}
    words = ("Lawful", "Neutral", "Chaotic", "Good", "Evil")
    assert parts["alignment"] == {"traits": [_trait(w) for w in words]}
    fonts = picked[0][1]
    assert parts["font"] == {
        "replaces": ["c2/e0"],
        "effects": {"heal": fonts["Positive"], "harm": fonts["Negative"]},
    }


def test_a_remastered_warden_takes_the_sanctification():
    _, choose = _another(581)
    assert set(choose["parts"]) == {"sanctification", "cantrip", "domains", "weapon"}
    holy, unholy = _sanctification()["effects"][0]["selection"]["options"]
    assert choose["parts"]["sanctification"] == {
        "replaces": ["c1/e0"],
        "effects": {"holy": holy["effects"], "unholy": unholy["effects"]},
    }


@pytest.mark.parametrize("break_it", [lambda c: c.pop(), lambda c: c.append(_sanctification())])
def test_the_replaced_select_must_be_on_the_page_once(break_it):
    struct = _warden(581)
    break_it(struct["monster_family"]["changes"])
    with pytest.raises(AssertionError, match="selects say"):
        family_picks_pass(struct)


def test_a_third_sanctification_is_not_dropped():
    struct = _warden(581)
    select = struct["monster_family"]["changes"][-1]["effects"][0]["selection"]
    select["options"].append({"name": "Either", "effects": []})
    with pytest.raises(AssertionError, match="sanctified as"):
        family_picks_pass(struct)


def _validate(option):
    """The option as the records hold it, in a select."""
    schema = get_schema("monster_family.schema.json")
    effect = {"target": _AUTOMATIC, "operation": "select", "selection": {"options": [option]}}
    jsonschema.validate(
        effect, {**schema["definitions"]["effect"], "definitions": schema["definitions"]}
    )


@pytest.mark.parametrize("aonid", [279, 581])
def test_the_schema_takes_the_option_and_no_misspelled_part(aonid):
    _, choose = _another(aonid)
    _validate({"name": "Another deity", "choose_deity": choose})
    with pytest.raises(jsonschema.ValidationError):
        _validate({"name": "Another deity", "choose_deity": choose, "effects": []})
    parts = choose["parts"]
    for bad in (
        {**parts, "weapons": parts["weapon"]},
        {k: v for k, v in parts.items() if k != "domains"},
        {**parts, "weapon": {**parts["weapon"], "text": "a dagger"}},
        {**parts, "cantrip": {**parts["cantrip"], "replaces": ["c3"]}},
    ):
        with pytest.raises(jsonschema.ValidationError):
            _validate({"name": "Another deity", "choose_deity": {**choose, "parts": bad}})


@pytest.mark.parametrize("aonid", [279, 581])
def test_the_philosophies_of_both_editions_are_left_out(aonid):
    # The data test below says which they are, but it is skipped without pfsrd2-data
    left_out = _another(aonid)[1]["except"]
    assert len(left_out) == 13
    assert "9d4470ac-7283-4ada-ad1a-0c89cb8f4ef9" in left_out  # Atheism, legacy
    assert "61a71be0-54a9-48be-8429-3ef946bfa41c" in left_out  # Atheism, remastered


_DATA = next(
    (
        p / "pfsrd2-data"
        for p in Path(__file__).resolve().parents
        if (p / "pfsrd2-data" / "deities").is_dir()
    ),
    None,
)


def _records(kind):
    return [
        json.loads(p.read_text()) for p in sorted((_DATA / kind).rglob("*.json"), key=os.fspath)
    ]


@pytest.mark.skipif(_DATA is None, reason="needs pfsrd2-data beside the parser")
def test_every_published_deity_can_be_taken_or_is_an_exception():
    """The engine refuses the family for a domain link that finds no entry, or two."""
    nothing, domains = {}, {}
    for record in _records("domains"):
        domains.setdefault(record["aonid"], set()).add(record["entry-id"])
    deities = _records("deities")
    assert deities and domains
    for record in deities:
        benefits = record["deity"].get("devotee_benefits", {})
        has = [bool(benefits.get(k)) for k in ("domains", "divine_font", "favored_weapon")]
        assert all(has) or not any(has), f"{record['name']} ({record['aonid']}): {has}"
        if not any(has):
            nothing[record["entry-id"]] = record["name"]
        for link in benefits.get("domains", []):
            found = domains.get(link["aonid"], set())
            assert len(found) == 1, f"{record['name']}: domain {link['name']} finds {len(found)}"
    assert nothing == family_casters._NOTHING_TO_TAKE
    for aonid in (279, 581):
        assert set(_another(aonid)[1]["except"]) == set(nothing)


def _no_save(struct):
    del _ability(struct, "Divine Destruction")["saving_throw"]


def _two_saves(struct):
    _ability(struct, "Divine Destruction")["saving_throw"] *= 2


@pytest.mark.parametrize("aonid", [279, 581])
@pytest.mark.parametrize("break_it", [_no_save, _two_saves])
def test_divine_destruction_must_have_one_save(aonid, break_it):
    struct = _warden(aonid)
    break_it(struct)
    with pytest.raises(AssertionError, match="Divine Destruction's save"):
        family_picks_pass(struct)


@pytest.mark.parametrize("damage", [[], [{}, {}], [{"damage_type": "spirit"}]])
def test_a_font_needs_one_damage_without_a_type(damage):
    struct = _warden(279)
    _ability(struct, "Divine Destruction")["damage"] = damage
    with pytest.raises(AssertionError):
        family_picks_pass(struct)


def test_a_store_that_does_not_know_the_damage_yet_does_not_stop_the_page():
    struct = _warden(279)
    del _ability(struct, "Divine Destruction")["damage"]
    assert "Positive" in _picked(struct)[0][1]


def test_each_warden_pick_takes_one_option():
    assert [select["max"] for select, _ in _picked(_warden(279))] == [1, 1, 1]


@pytest.mark.parametrize(
    "aonid, name",
    [
        (148, "Vicious Criticals"),
        (617, "Vicious Criticals"),
        *(
            (aonid, name)
            for aonid in (279, 581)
            for name in ("Divine Destruction", "Divine Innate Spells", "Faithful Weapon")
        ),
    ],
)
@pytest.mark.parametrize("times", [0, 2])
def test_an_ability_that_a_pick_changes_must_be_given_once(aonid, name, times):
    struct = _page(aonid)
    effects = struct["monster_family"]["changes"][0]["effects"]
    (at,) = [i for i, e in enumerate(effects) if e["item"]["name"] == name]
    effects[at : at + 1] = [copy.deepcopy(effects[at]) for _ in range(times)]
    with pytest.raises(AssertionError, match=f"gives '{name}' {times} times"):
        family_picks_pass(struct)


_RAVENERS = (
    "Darkvision",
    "Soulsense",
    "Cowering Fear",
    "Soul Ward",
    "Consume Soul",
    "Discorporate",
    "Vicious Criticals",
)
_WARDENS = (
    "Divine Destruction",
    "Divine Innate Spells",
    "Divine Domain Spells",
    "Faith Bound",
    "Faithful Weapon",
    "Instrument of Faith",
)


@pytest.mark.parametrize(
    "aonid, names",
    [
        (148, (*_RAVENERS, "Negative Healing", "Ravenous Breath")),
        (617, (*_RAVENERS, "Void Healing", "Void Breath")),
        (279, _WARDENS),
        (581, _WARDENS),
    ],
)
def test_what_every_member_has_is_known_and_a_new_ability_is_not(aonid, names):
    struct = _page(aonid)
    abilities = struct["sections"][0]["abilities"]
    abilities += [{"name": name} for name in names]
    _picked(copy.deepcopy(struct))
    abilities.append({"name": "Soul Storm"})
    with pytest.raises(AssertionError, match="no pick offers: .'Soul Storm'"):
        family_picks_pass(struct)
