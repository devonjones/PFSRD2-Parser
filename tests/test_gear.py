"""pfsrd2.gear: a gear entry's printed name, links and modifiers -> the item fields (PFSRD2-Parser-ow0r).

The item records here are small stand-ins written to a temporary pfsrd2-data tree; each
test names the printed shape it pins (the 2026-12-25 contract comments on the bead).
"""

import collections
import contextlib
import io
import json
import os
import re
import runpy
import sys
import types
import uuid
from unittest import mock

import pytest
from jsonschema import Draft7Validator

from pfsrd2 import entry_ids as ei
from pfsrd2 import gear
from pfsrd2.gear import FIELDS, ITEM_DIRS, Item, Items, Resolver, bad_splits, old_page

# A choice record's options, as print gives them (PFSRD2-Parser-xr15)
_ENERGIES = "resistance against acid, cold, electricity, fire, or sonic"
FIRE = {"damage_type": "fire"}


def _item(
    name,
    game_obj,
    aonid,
    edition,
    category=None,
    variants=(),
    rune=None,
    ammo=None,
    price=None,
    ranged=False,
    subcategory=None,
    text=None,
):
    sb = {"item_category": category}
    if text:
        sb["text"] = text
    if subcategory:
        sb["item_subcategory"] = subcategory
    if variants:
        sb["variants"] = [{"name": n, "level": lvl} for n, lvl in variants]
    if rune:
        sb["rune"] = {"host": rune, "form": "fundamental", "slot": "x"}
    if price:
        sb["price"] = {"text": price}
    if ammo or ranged:
        links = [{"game-obj": "Weapons", "aonid": ammo, "name": "Arrows"}] if ammo else []
        sb["offense"] = {"weapon_modes": [{"subtype": "ranged", "ammunition": {"links": links}}]}
    return {
        "name": name,
        "game-obj": game_obj,
        "aonid": aonid,
        "game-id": f"{name}/{edition}".lower(),
        "edition": edition,
        "stat_block": sb,
    }


OATHBOW = _item("Oathbow", "Equipment", 631, "legacy", category="Weapons")
OATHBOW["stat_block"]["offense"] = {
    "base_weapon": {"links": [{"game-obj": "Weapons", "aonid": 74, "name": "Composite Longbow"}]}
}

TWIN_BOW = _item("Twin Bow", "Equipment", 632, "legacy", category="Weapons")
TWIN_BOW["stat_block"]["offense"] = {
    "base_weapon": {
        "links": [
            {"game-obj": "Weapons", "aonid": 74, "name": "Composite Longbow"},
            {"game-obj": "Weapons", "aonid": 73, "name": "Composite Shortbow"},
        ]
    }
}


DUSKWOOD_SHIELD = _item(
    "Duskwood Shield",
    "Equipment",
    718,
    "remastered",
    "Shields",
    subcategory="Precious Material Shields",
)
DUSKWOOD_SHIELD["stat_block"]["variants"] = [
    {
        "name": n,
        "level": 8,
        "material_use": {"hardness": h, "hit_points": hp, "break_threshold": bt},
    }
    for n, h, hp, bt in [
        ("Duskwood Buckler (Standard-Grade)", 3, 12, 6),
        ("Duskwood Shield (Standard-Grade)", 5, 20, 10),
        ("Duskwood Tower Shield (Standard-Grade)", 5, 20, 10),
    ]
]


PRECIOUS = "Precious Material Items"
ADAMANTINE_GRADES = [
    ("Adamantine Weapon (Standard-Grade)", 11),
    ("Adamantine Weapon (High-Grade)", 17),
]
ADAMANTINE_WEAPON = _item(
    "Adamantine Weapon",
    "Equipment",
    901,
    "legacy",
    "Weapons",
    ADAMANTINE_GRADES,
    subcategory=PRECIOUS,
)
ADAMANTINE_WEAPON_REMASTERED = _item(
    "Adamantine Weapon",
    "Equipment",
    902,
    "remastered",
    "Weapons",
    ADAMANTINE_GRADES,
    subcategory=PRECIOUS,
)
DRAGONHIDE_SHIELD = _item(
    "Dragonhide Shield",
    "Equipment",
    906,
    "legacy",
    "Shields",
    subcategory="Precious Material Shields",
)
DRAGONHIDE_SHIELD["stat_block"]["variants"] = [
    {
        "name": n,
        "level": 16,
        "material_use": {"hardness": h, "hit_points": hp, "break_threshold": bt},
    }
    for n, h, hp, bt in [
        ("Dragonhide Buckler (High-Grade)", 5, 20, 10),
        ("Dragonhide Shield (High-Grade)", 7, 28, 14),
    ]
]


def _holder(name, aonid, edition, variant, ranks, category="Consumables"):
    """A scroll or wand record: one variant per spell rank, as the records print them."""
    record = _item(name, "Equipment", aonid, edition, category)
    record["stat_block"]["variants"] = [
        {"name": variant.format(n=n, th=_th(n)), "level": 2 * n - 1, "spell_rank": n} for n in ranks
    ]
    return record


def _th(n):
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, f"{n}th")


SCROLL = _holder("Scroll", 40, "legacy", "{th}-Level Scroll", range(1, 11))
MAGIC_SCROLL = _holder("Magic Scroll", 2962, "remastered", "{th}-rank Scroll", range(1, 11))
MAGIC_WAND = _holder(
    "Magic Wand", 368, "legacy", "Magic Wand ({th}-Level Spell)", range(1, 10), "Wands"
)
MAGIC_WAND_REMASTERED = _holder(
    "Magic Wand", 3050, "remastered", "Magic Wand ({th}-rank Spell)", range(1, 10), "Wands"
)
THUNDERING_ECHOES = _holder(
    "Wand of Thundering Echoes", 1385, "legacy", "Wand of Thundering Echoes ({th}-Level)", (3, 4)
)


def _spell(name, aonid, edition, rank, kind="spell", alternates=(), game_obj="Spells"):
    """A spell or ritual record; alternates are (game-obj, aonid, its edition)."""
    body = {"name": name, "rank": rank}
    if game_obj == "Spells":
        body["spell_type"] = kind
    record = {
        "name": name,
        "game-obj": game_obj,
        "aonid": aonid,
        "game-id": f"{name}/{edition}/{aonid}".lower(),
        "edition": edition,
        ("spell" if game_obj == "Spells" else "ritual"): body,
    }
    alts = [
        {"alternate_type": e, "aonid": a, "game-obj": g, "type": "alternate_link"}
        for g, a, e in alternates
    ]
    if alts:  # one is printed bare, as the records do
        record["alternate_link"] = alts[0] if len(alts) == 1 else alts
    return record


SPELLS = [
    (
        "spells/crb/fireball.json",
        _spell("Fireball", 119, "legacy", 3, alternates=[("Spells", 1530, "remastered")]),
    ),
    (
        "spells/pc/fireball.json",
        _spell("Fireball", 1530, "remastered", 3, alternates=[("Spells", 119, "legacy")]),
    ),
    # renamed in the remaster, linked only from the remastered side
    ("spells/crb/magic_missile.json", _spell("Magic Missile", 180, "legacy", 1)),
    (
        "spells/pc/force_barrage.json",
        _spell("Force Barrage", 1536, "remastered", 1, alternates=[("Spells", 180, "legacy")]),
    ),
    # one remastered spell that folds two legacy ones
    (
        "spells/pc/fold.json",
        _spell(
            "Fold",
            1600,
            "remastered",
            2,
            alternates=[("Spells", 601, "legacy"), ("Spells", 602, "legacy")],
        ),
    ),
    ("spells/crb/fold_one.json", _spell("Fold One", 601, "legacy", 2)),
    ("spells/crb/fold_two.json", _spell("Fold Two", 602, "legacy", 2)),
    # a legacy spell with no remastered counterpart
    ("spells/crb/lonely.json", _spell("Lonely", 700, "legacy", 2)),
    # a legacy spell whose counterpart is a ritual
    (
        "spells/crb/wish.json",
        _spell("Wish", 377, "legacy", 10, alternates=[("Rituals", 30, "remastered")]),
    ),
    ("rituals/pc/wish.json", _spell("Wish", 30, "remastered", 10, game_obj="Rituals")),
    ("spells/crb/shield.json", _spell("Shield", 280, "legacy", 1, "cantrip")),
    ("spells/crb/lay_on_hands.json", _spell("Lay on Hands", 150, "legacy", 1, "focus")),
    (
        "rituals/crb/planar_binding.json",
        _spell("Planar Binding", 20, "legacy", 6, game_obj="Rituals"),
    ),
    ("spells/crb/sound_burst.json", _spell("Sound Burst", 292, "legacy", 2)),
    ("spells/apg/natures_enmity.json", _spell("Nature’s Enmity", 900, "legacy", 9)),
    ("spells/crb/spell_turning.json", _spell("Spell Turning", 910, "legacy", 7)),
    ("spells/som/spellwrack.json", _spell("Spellwrack", 911, "legacy", 6)),
    # two legacy spells of one name
    ("spells/a/twin.json", _spell("Twin", 801, "legacy", 1)),
    ("spells/b/twin.json", _spell("Twin", 802, "legacy", 1)),
]


def _specific(name, aonid, base, **kw):
    """A specific magic weapon: an Equipment record that prints only its base weapon."""
    rec = _item(name, "Equipment", aonid, "legacy", category="Weapons", **kw)
    offense = rec["stat_block"].setdefault("offense", {})
    offense["base_weapon"] = {"links": [{"game-obj": "Weapons", "aonid": base, "name": "x"}]}
    return rec


RECORDS = [
    (
        "weapons/crb/composite_longbow.json",
        _item("Composite Longbow", "Weapons", 74, "legacy", ammo=83),
    ),
    ("weapons/crb/arrows.json", _item("Arrows", "Weapons", 83, "legacy")),
    (
        "weapons/crb/composite_shortbow.json",
        _item("Composite Shortbow", "Weapons", 73, "legacy", ranged=True),
    ),
    ("weapons/crb/dart.json", _item("Dart", "Weapons", 4, "legacy")),
    ("weapons/crb/longsword.json", _item("Longsword", "Weapons", 5, "legacy")),
    ("weapons/gm/bola.json", _item("Bola", "Weapons", 433, "remastered")),
    ("weapons/pc/longsword.json", _item("Longsword", "Weapons", 386, "remastered")),
    ("weapons/crb/wakizashi.json", _item("Wakizashi", "Weapons", 6, "legacy")),
    ("armor/crb/breastplate.json", _item("Breastplate", "Armor", 10, "legacy")),
    ("shields/crb/steel_shield.json", _item("Steel Shield", "Shields", 19, "legacy")),
    (
        "equipment/crb/weapon_potency.json",
        _item(
            "Weapon Potency",
            "Equipment",
            281,
            "legacy",
            "Runes",
            [("Weapon Potency (+1)", 2), ("Weapon Potency (+2)", 10)],
            "weapon",
        ),
    ),
    (
        "equipment/gm/weapon_potency.json",
        _item(
            "Weapon Potency",
            "Equipment",
            2830,
            "remastered",
            "Runes",
            [("Weapon Potency (+1)", 2), ("Weapon Potency (+2)", 10)],
            "weapon",
        ),
    ),
    (
        "equipment/crb/striking.json",
        _item(
            "Striking",
            "Equipment",
            280,
            "legacy",
            "Runes",
            [("Striking", 4), ("Striking (Greater)", 12), ("Striking (Major)", 19)],
            "weapon",
        ),
    ),
    (
        "equipment/crb/armor_potency.json",
        _item(
            "Armor Potency",
            "Equipment",
            278,
            "legacy",
            "Runes",
            [("Armor Potency (+1)", 5)],
            "armor",
        ),
    ),
    (
        "equipment/crb/returning.json",
        _item("Returning", "Equipment", 302, "legacy", "Runes", rune="weapon"),
    ),
    (
        "equipment/crb/magic_weapon.json",
        _item(
            "Magic Weapon",
            "Equipment",
            380,
            "legacy",
            "Weapons",
            [("Magic Weapon (+2 Striking)", 10)],
        ),
    ),
    (
        "equipment/crb/staff_of_fire.json",
        _item(
            "Staff of Fire",
            "Equipment",
            356,
            "legacy",
            "Staves",
            [("Staff of Fire", 3), ("Staff of Fire (Greater)", 8), ("Staff of Fire (Major)", 12)],
        ),
    ),
    (
        "equipment/crb/flaming.json",
        _item(
            "Flaming", "Equipment", 295, "legacy", "Runes", [("Flaming (Greater)", 15)], "weapon"
        ),
    ),
    (
        "equipment/crb/lantern.json",
        _item(
            "Lantern",
            "Equipment",
            29,
            "legacy",
            "Adventuring Gear",
            [("Lantern (Hooded)", 0)],
            price="7 sp",
        ),
    ),
    (
        "equipment/crb/healing_potion.json",
        _item(
            "Healing Potion",
            "Equipment",
            186,
            "legacy",
            "Consumables",
            [("Healing Potion (Minor)", 1), ("Healing Potion (Lesser)", 3)],
        ),
    ),
    (
        "equipment/crb/religious_symbol.json",
        _item(
            "Religious Symbol",
            "Equipment",
            41,
            "legacy",
            "Adventuring Gear",
            [("Religious Symbol (Wooden)", 0), ("Religious Symbol (Silver)", 0)],
        ),
    ),
    ("equipment/crb/cold_iron.json", _item("Cold Iron", "Equipment", 500, "legacy", "Materials")),
    ("equipment/crb/scroll.json", SCROLL),
    ("equipment/gm/magic_scroll.json", MAGIC_SCROLL),
    ("equipment/crb/magic_wand.json", MAGIC_WAND),
    ("equipment/gm/magic_wand.json", MAGIC_WAND_REMASTERED),
    ("equipment/gb/wand_of_thundering_echoes.json", THUNDERING_ECHOES),
    *SPELLS,
    ("armor/crb/chain_mail.json", _item("Chain Mail", "Armor", 600, "legacy")),
    ("armor/pc/chain_mail.json", _item("Chain Mail", "Armor", 601, "remastered")),
    ("armor/crb/hide_armor.json", _item("Hide Armor", "Armor", 602, "legacy")),
    ("weapons/crb/sling.json", _item("Sling", "Weapons", 603, "legacy", ammo=604, ranged=True)),
    ("weapons/crb/sling_bullets.json", _item("Sling Bullets", "Weapons", 604, "legacy")),
    ("weapons/crb/crossbow.json", _item("Crossbow", "Weapons", 608, "legacy", ranged=True)),
    ("weapons/crb/bolts.json", _item("Bolts", "Weapons", 607, "legacy")),
    ("weapons/crb/bola.json", _item("Bola", "Weapons", 434, "legacy")),
    (
        "equipment/crb/handwraps.json",
        _item("Handwraps of Mighty Blows", "Equipment", 609, "legacy", "Worn Items"),
    ),
    ("equipment/crb/deck.json", _item("The Deck of Destiny", "Equipment", 610, "legacy")),
    ("equipment/crb/elixir.json", _item("Elixir of Life", "Equipment", 611, "legacy")),
    ("equipment/crb/torch.json", _item("Torch", "Equipment", 612, "legacy")),
    ("equipment/crb/jade_cat.json", _item("Jade Cat", "Equipment", 613, "legacy")),
    (
        "equipment/crb/manacles.json",
        _item(
            "Manacles",
            "Equipment",
            615,
            "legacy",
            variants=[("Manacles (Simple)", 0), ("Manacles (Average)", 3)],
        ),
    ),
    (
        "equipment/crb/energy_resistant.json",
        _item(
            "Energy-Resistant",
            "Equipment",
            616,
            "legacy",
            "Runes",
            [("Energy-Resistant", 8), ("Energy-Resistant (Greater)", 12)],
            "armor",
            text=_ENERGIES,
        ),
    ),
    (
        "equipment/crb/silver_weapon.json",
        _item("Silver Weapon", "Equipment", 617, "legacy", subcategory="Precious Material Items"),
    ),
    (
        "equipment/crb/ring.json",
        _item("Ring of Energy Resistance", "Equipment", 618, "legacy", text=_ENERGIES),
    ),
    ("weapons/crb/longbow.json", _item("Longbow", "Weapons", 620, "legacy", ranged=True)),
    ("weapons/crb/battle_axe.json", _item("Battle Axe", "Weapons", 622, "legacy")),
    ("equipment/crb/wand_of_widening.json", _item("Wand of Widening", "Equipment", 623, "legacy")),
    ("equipment/crb/toolkit.json", _item("Alchemist's Toolkit", "Equipment", 624, "legacy")),
    ("weapons/crb/blowgun.json", _item("Blowgun", "Weapons", 625, "legacy", ammo=626)),
    ("weapons/crb/blowgun_darts.json", _item("Blowgun Darts", "Weapons", 626, "legacy")),
    ("weapons/pc/arrows.json", _item("Arrows", "Weapons", 627, "remastered")),
    (
        "equipment/apg/explosive_ammunition.json",
        _item("Explosive Ammunition", "Equipment", 630, "legacy"),
    ),
    ("equipment/crb/oathbow.json", OATHBOW),
    ("equipment/crb/twin_bow.json", TWIN_BOW),
    ("weapons/gg/dueling_pistol.json", _item("Dueling Pistol", "Weapons", 633, "legacy", ammo=634)),
    (
        "weapons/gg/firearm_ammunition.json",
        _item("Firearm Ammunition (10 rounds)", "Weapons", 634, "legacy"),
    ),
    ("weapons/gg/arquebus.json", _item("Arquebus", "Weapons", 635, "legacy", ranged=True)),
    ("equipment/gg/redeemers_pistol.json", _specific("Redeemer's Pistol", 636, 633)),
    ("equipment/gg/hex_blaster.json", _specific("Hex Blaster", 637, 635)),
    ("equipment/crb/dart_bow.json", _specific("Dart Bow", 638, 74, ammo=626)),
    ("weapons/crb/hand_crossbow.json", _item("Hand Crossbow", "Weapons", 628, "legacy")),
    (
        "weapons/pc/repeating_hand_crossbow.json",
        _item("Repeating Hand Crossbow", "Weapons", 629, "remastered"),
    ),
    (
        "equipment/crb/bracers_of_armor.json",
        _item(
            "Bracers of Armor",
            "Equipment",
            621,
            "legacy",
            variants=[("Bracers of Armor I", 8), ("Bracers of Armor II", 14)],
        ),
    ),
    # PFSRD2-Parser-jnvc tables
    ("equipment/crb/sack.json", _item("Sack", "Equipment", 700, "legacy", price="1 cp")),
    (
        "equipment/crb/tool.json",
        _item(
            "Tool", "Equipment", 701, "legacy", variants=[("Tool (Long)", 0), ("Tool (Short)", 0)]
        ),
    ),
    (
        "equipment/pc/alchemists_toolkit.json",
        _item("Alchemist's Toolkit", "Equipment", 702, "remastered"),
    ),
    ("weapons/gm/war_razor.json", _item("War Razor", "Weapons", 703, "remastered")),
    (
        "equipment/crb/potion_of_resistance.json",
        _item(
            "Potion of Resistance",
            "Equipment",
            704,
            "legacy",
            variants=[
                ("Potion of Resistance (Lesser)", 6),
                ("Potion of Resistance (Moderate)", 10),
            ],
            text=_ENERGIES,
        ),
    ),
    (
        "equipment/crb/silver.json",
        _item("Silver", "Equipment", 705, "legacy", "Materials", [("Silver Chunk", 0)]),
    ),
    (
        "equipment/sm/fulcrum_lenses.json",
        _item("Fulcrum Lenses", "Equipment", 706, "legacy", variants=[("Emerald Fulcrum Lens", 9)]),
    ),
    ("armor/pc/mantis_shell.json", _item("Mantis Shell", "Armor", 707, "remastered")),
    (
        "equipment/pc/thieves_toolkit.json",
        _item(
            "Thieves' Toolkit",
            "Equipment",
            708,
            "remastered",
            variants=[("Thieves' Toolkit", 0), ("Thieves' Toolkit (Infiltrator)", 3)],
        ),
    ),
    (
        "equipment/gb/astrolabe.json",
        _item("Astrolabe", "Equipment", 709, "legacy", variants=[("Astrolabe (Standard)", 1)]),
    ),
    ("equipment/pc/astrolabe.json", _item("Astrolabe", "Equipment", 710, "remastered")),
    ("equipment/crb/dragonhide.json", _item("Dragonhide", "Equipment", 711, "legacy", "Materials")),
    (
        "equipment/crb/elven_chain.json",
        _item(
            "Elven Chain",
            "Equipment",
            712,
            "legacy",
            "Armor",
            [("Elven Chain (Standard-Grade)", 13)],
            subcategory="Precious Material Armor",
        ),
    ),
    ("equipment/crb/chain.json", _item("Chain", "Equipment", 713, "legacy")),
    ("equipment/crb/rod_of_wonder.json", _item("Rod of Wonder", "Equipment", 714, "legacy")),
    ("armor/crb/leather_armor.json", _item("Leather Armor", "Armor", 715, "legacy")),
    ("equipment/gm/duskwood_shield.json", DUSKWOOD_SHIELD),
    (
        "equipment/gm/reinforcing_rune.json",
        _item(
            "Reinforcing Rune",
            "Equipment",
            719,
            "remastered",
            "Runes",
            [("Reinforcing Rune (Minor)", 4), ("Reinforcing Rune (Supreme)", 19)],
            "shield",
        ),
    ),
    ("shields/pc/steel_shield.json", _item("Steel Shield", "Shields", 720, "remastered")),
    ("weapons/crb/scythe.json", _item("Scythe", "Weapons", 721, "legacy")),
    (
        "equipment/crb/corrosive.json",
        _item(
            "Corrosive",
            "Equipment",
            722,
            "legacy",
            "Runes",
            [("Corrosive (Greater)", 15)],
            "weapon",
        ),
    ),
    (
        "equipment/crb/thundering.json",
        _item(
            "Thundering",
            "Equipment",
            723,
            "legacy",
            "Runes",
            [("Thundering (Greater)", 15)],
            "weapon",
        ),
    ),
    ("equipment/crb/verdant_staff.json", _item("Verdant Staff", "Equipment", 724, "legacy")),
    # PFSRD2-Parser-jnvc fields: stand_in, differs, attached
    ("weapons/crb/mace.json", _item("Mace", "Weapons", 730, "legacy")),
    ("weapons/crb/pick.json", _item("Pick", "Weapons", 731, "legacy")),
    ("equipment/crb/crowbar.json", _item("Crowbar", "Equipment", 732, "legacy")),
    ("equipment/ap/harrow_deck.json", _item("Harrow Deck", "Equipment", 824, "legacy")),
    ("equipment/gb/basic_cane.json", _item("Basic Cane", "Equipment", 1343, "legacy")),
    ("weapons/crb/shield_spikes.json", _item("Shield Spikes", "Weapons", 733, "legacy")),
    ("weapons/crb/shield_boss.json", _item("Shield Boss", "Weapons", 734, "legacy")),
    ("shields/crb/wooden_shield.json", _item("Wooden Shield", "Shields", 735, "legacy")),
    ("equipment/ap/weeping_midnight.json", _item("Weeping Midnight", "Equipment", 736, "legacy")),
    (
        "equipment/crb/acid_flask.json",
        _item("Acid Flask", "Equipment", 737, "legacy", variants=[("Acid Flask (Lesser)", 1)]),
    ),
    ("weapons/crb/glaive.json", _item("Glaive", "Weapons", 738, "legacy")),
    ("weapons/crb/light_pick.json", _item("Light Pick", "Weapons", 739, "legacy")),
    ("weapons/crb/light_hammer.json", _item("Light Hammer", "Weapons", 740, "legacy")),
    ("weapons/crb/staff.json", _item("Staff", "Weapons", 741, "legacy")),
    (
        "equipment/crb/musical_instrument.json",
        _item("Musical Instrument", "Equipment", 742, "legacy"),
    ),
    ("weapons/crb/club.json", _item("Club", "Weapons", 743, "legacy")),
    ("equipment/crb/rope.json", _item("Rope", "Equipment", 717, "legacy", price="5 sp")),
    ("equipment/crb/hourglass.json", _item("Hourglass", "Equipment", 716, "legacy", price="3 gp")),
    # PFSRD2-Parser-jnvc round 1
    ("deities/crb/angazhan.json", _item("Angazhan (The Ravenous King)", "Deities", 900, "legacy")),
    (
        "equipment/ap/broken_tusk_pendant.json",
        _item("Broken Tusk Pendant", "Equipment", 744, "legacy"),
    ),
    ("weapons/crb/dagger.json", _item("Dagger", "Weapons", 745, "legacy", price="2 sp")),
    ("weapons/crb/shortbow.json", _item("Shortbow", "Weapons", 746, "legacy", ammo=83)),
    ("equipment/tv/bone.json", _item("Bone", "Equipment", 747, "remastered", "Materials")),
    (
        "equipment/crb/resilient.json",
        _item("Resilient", "Equipment", 748, "legacy", "Runes", [("Resilient", 8)], "armor"),
    ),
    (
        "equipment/crb/charm_of_resistance.json",
        _item("Charm of Resistance", "Equipment", 749, "legacy", text=_ENERGIES),
    ),
    ("weapons/gg/bayonet.json", _item("Bayonet", "Weapons", 750, "legacy")),
    ("equipment/pc/cane.json", _item("Cane", "Equipment", 751, "remastered")),
    # step 2, material (PFSRD2-Parser-ow0r): raw materials and their records per kind of item
    ("equipment/crb/adamantine.json", _item("Adamantine", "Equipment", 900, "legacy", "Materials")),
    ("equipment/crb/adamantine_weapon.json", ADAMANTINE_WEAPON),
    ("equipment/gm/adamantine_weapon.json", ADAMANTINE_WEAPON_REMASTERED),
    (
        "equipment/crb/adamantine_armor.json",
        _item(
            "Adamantine Armor",
            "Equipment",
            903,
            "legacy",
            "Armor",
            [("Adamantine Armor (Standard-Grade)", 12)],
            subcategory=PRECIOUS,
        ),
    ),
    (
        "equipment/crb/dragonhide_armor.json",
        _item(
            "Dragonhide Armor",
            "Equipment",
            905,
            "legacy",
            "Armor",
            [("Dragonhide Armor (High-Grade)", 16)],
            subcategory=PRECIOUS,
        ),
    ),
    ("equipment/crb/dragonhide_shield.json", DRAGONHIDE_SHIELD),
    (  # a shield is never given a material: this record is never its host
        "equipment/crb/adamantine_shield.json",
        _item(
            "Adamantine Shield",
            "Equipment",
            908,
            "legacy",
            "Shields",
            subcategory="Precious Material Shields",
        ),
    ),
    ("equipment/gm/stone.json", _item("Stone", "Equipment", 907, "remastered", "Materials")),
]


@pytest.fixture(scope="module")
def resolver(tmp_path_factory):
    data = tmp_path_factory.mktemp("data")
    for path, record in RECORDS:
        os.makedirs(data / os.path.dirname(path), exist_ok=True)
        (data / path).write_text(json.dumps(record))
    web = tmp_path_factory.mktemp("web")
    os.makedirs(web / "Weapons")
    (web / "Weapons" / "Weapons.aspx.ID_92.html").write_text(
        "<title>Bola - Weapons</title>Weapon 0 <b>Source</b> <a href='x'><i>GM pg. 120</i></a>"
        "<b>Price</b> 5 sp; "
    )
    (web / "Weapons" / "Weapons.aspx.ID_95.html").write_text(
        "<title>Dart - Weapons</title><b>Source</b> <a href='x'><i>Lost Book pg. 1</i></a>"
    )
    return Plain(Items(str(data)), str(web))


def _plain(obj):
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items() if k != "entry_type"}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj


class Plain(Resolver):
    """Results without entry_type, so the tests read as the rules; entry_type has its own."""

    def resolve(self, *args, **kwargs):
        fields, status, reason = super().resolve(*args, **kwargs)
        return _plain(fields), status, reason

    def typed(self, *args, **kwargs):
        return super().resolve(*args, **kwargs)


def link(name, game_obj, aonid):
    return {"alt": name, "name": name, "game-obj": game_obj, "aonid": aonid, "type": "link"}


def entry(name, *links, mods=()):
    e = {"name": name, "type": "stat_block_section", "subtype": "item"}
    if links:
        e["links"] = list(links)
    if mods:
        e["modifiers"] = [
            {"name": m, "type": "stat_block_section", "subtype": "modifier"} for m in mods
        ]
    return e


LONGBOW = link("composite longbow", "Weapons", 74)
STRIKING = link("striking", "Equipment", 280)


def test_contract_example_runes_and_ammunition(resolver):
    e = entry("+1 striking composite longbow", STRIKING, LONGBOW, mods=["20 arrows"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert status == "resolved"
    assert fields == {
        "game_id": "composite longbow/legacy",
        "qty": 1,
        "runes": [
            {"game_id": "weapon potency/legacy", "grade": 2},
            {"game_id": "striking/legacy", "grade": 4},
        ],
        "ammunition": [{"name": "arrows", "qty": 20, "game_id": "arrows/legacy"}],
    }


def test_a_bare_number_is_qty_and_nothing_else_is(resolver):
    fields, _, _ = resolver.resolve(entry("dart", link("dart", "Weapons", 4), mods=["4"]), "legacy")
    assert fields["qty"] == 4
    shield = entry(
        "steel shield", link("steel shield", "Shields", 19), mods=["Hardness 5", "HP 20"]
    )
    assert resolver.resolve(shield, "legacy")[0] == {"game_id": "steel shield/legacy", "qty": 1}


def test_two_kinds_of_ammunition_are_two_entries(resolver):
    e = entry("composite longbow", LONGBOW, mods=["20 arrows and 5 signal arrows"])
    ammo = resolver.resolve(e, "legacy")[0]["ammunition"]
    assert ammo == [
        {"name": "arrows", "qty": 20, "game_id": "arrows/legacy"},
        {"name": "signal arrows", "qty": 5, "pending": "ammunition"},
    ]


def test_a_coated_share_resolves_the_weapon_and_goes_to_the_report(resolver):
    e = entry("composite longbow", LONGBOW, mods=["20 arrows, 2 of which are coated with venom"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert status == "resolved" and "ammunition" not in fields and reason.startswith("coated share")


def test_unlinked_plus_one_takes_the_creature_edition(resolver):
    e = entry("+1 longsword", link("longsword", "Weapons", 386))
    fields = resolver.resolve(e, "remastered")[0]
    assert fields["runes"] == [{"game_id": "weapon potency/remastered", "grade": 2}]
    assert fields["game_id"] == "longsword/remastered"


def test_a_legacy_link_with_no_counterpart_stays_on_a_remastered_creature(resolver):
    e = entry("longsword", link("longsword", "Weapons", 5))
    assert resolver.resolve(e, "remastered")[0]["game_id"] == "longsword/legacy"


def test_a_rune_without_variants_has_no_grade(resolver):
    e = entry("returning dart", link("dart", "Weapons", 4))
    assert resolver.resolve(e, "legacy")[0]["runes"] == [{"game_id": "returning/legacy"}]


def test_greater_striking_is_the_greater_variant(resolver):
    e = entry(
        "+2 greater striking longsword",
        link("greater striking", "Equipment", 280),
        link("longsword", "Weapons", 5),
    )
    runes = resolver.resolve(e, "legacy")[0]["runes"]
    assert runes == [
        {"game_id": "weapon potency/legacy", "grade": 10},
        {"game_id": "striking/legacy", "grade": 12},
    ]


def test_a_shorter_name_in_the_print_does_not_beat_the_link(resolver):
    # no legacy Repeating Hand Crossbow, so the name search stops at Hand Crossbow
    e = entry("repeating hand crossbow", link("repeating hand crossbow", "Weapons", 629))
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (fields["game_id"], status) == ("repeating hand crossbow/remastered", "resolved")


def test_bundle_runes_read_in_the_bundle_edition(resolver):
    e = entry(
        "+2 striking longsword",
        link("+2 striking", "Equipment", 380),
        link("longsword", "Weapons", 5),
    )
    runes = resolver.resolve(e, "remastered")[0]["runes"]
    assert [r["game_id"] for r in runes] == ["weapon potency/legacy", "striking/legacy"]


def test_the_magic_weapon_bundle_reads_as_runes(resolver):
    e = entry(
        "+2 striking longsword",
        link("+2 striking", "Equipment", 380),
        link("longsword", "Weapons", 5),
    )
    runes = resolver.resolve(e, "legacy")[0]["runes"]
    assert runes == [
        {"game_id": "weapon potency/legacy", "grade": 10},
        {"game_id": "striking/legacy", "grade": 4},
    ]


def test_armor_takes_armor_potency(resolver):
    e = entry("+1 breastplate", link("breastplate", "Armor", 10))
    assert resolver.resolve(e, "legacy")[0]["runes"] == [
        {"game_id": "armor potency/legacy", "grade": 5}
    ]


def test_a_plus_on_a_shield_is_not_a_rune(resolver):
    e = entry("+1 steel shield", link("steel shield", "Shields", 19))
    assert resolver.resolve(e, "legacy")[1:] == (
        "pending:link",
        "rune on an item with no rune host: Steel Shield",
    )


def test_a_staff_takes_weapon_runes_and_its_grade_from_a_modifier(resolver):
    e = entry(
        "+1 striking staff of fire",
        STRIKING,
        link("staff of fire", "Equipment", 356),
        mods=["greater"],
    )
    fields = resolver.resolve(e, "legacy")[0]
    assert fields["variant"] == "Staff of Fire (Greater)" and len(fields["runes"]) == 2


@pytest.mark.parametrize(
    "printed, staff, striking",
    [
        # Unshadowed Koride (PZO90174, "+3 major striking major staff of nature's vengeance")
        # prints "major" twice: one for the rune, one for the staff
        ("+2 major striking major staff of fire", "Staff of Fire (Major)", 19),
        # Imeckus Stroon prints it once; it goes to the staff (PM ruling, ow0r 2026-12-29)
        ("+1 major striking staff of fire", "Staff of Fire (Major)", 4),
    ],
)
def test_a_grade_word_goes_to_the_staff_once(resolver, printed, staff, striking):
    e = entry(printed, STRIKING, link("staff of fire", "Equipment", 356))
    fields = resolver.resolve(e, "legacy")[0]
    assert fields["variant"] == staff
    assert [r.get("grade") for r in fields["runes"] if r["game_id"] == "striking/legacy"] == [
        striking
    ]


def test_variant_from_the_name(resolver):
    e = entry("lesser healing potion", link("lesser healing potion", "Equipment", 186), mods=["2"])
    assert resolver.resolve(e, "legacy")[0] == {
        "game_id": "healing potion/legacy",
        "qty": 2,
        "variant": "Healing Potion (Lesser)",
    }


def test_variant_comes_before_material(resolver):
    e = entry("silver religious symbol", link("religious symbol", "Equipment", 41))
    assert resolver.resolve(e, "legacy")[0]["variant"] == "Religious Symbol (Silver)"


def test_no_grade_printed_is_the_item_without_a_variant(resolver):
    e = entry("religious symbol", link("religious symbol", "Equipment", 41))
    assert resolver.resolve(e, "legacy") == (
        {"game_id": "religious symbol/legacy", "qty": 1},
        "resolved",
        "",
    )


def test_no_grade_printed_on_a_rune_is_not_resolved(resolver):
    e = entry("flaming longsword", link("longsword", "Weapons", 5))
    assert resolver.resolve(e, "legacy")[1:] == ("pending:link", "remainder: flaming")


def test_no_grade_printed_on_a_priced_record_is_reported(resolver):
    e = entry("lantern", link("lantern", "Equipment", 29))
    assert resolver.resolve(e, "legacy") == (
        {"pending": "link"},
        "pending:link",
        "grade not printed, record has its own price: Lantern",
    )


def test_only_of_deity_may_follow_the_item(resolver):
    deity = link("Pharasma", "Deities", 1)
    ok = entry(
        "silver religious symbol of Pharasma", link("religious symbol", "Equipment", 41), deity
    )
    assert resolver.resolve(ok, "legacy")[1] == "resolved"
    other = entry(
        "religious symbol of Pharasma, defaced", link("religious symbol", "Equipment", 41), deity
    )
    assert resolver.resolve(other, "legacy")[1] == "pending:link"


def test_material_is_pending_and_carries_nothing_else(resolver):
    e = entry("cold iron wakizashi", link("wakizashi", "Weapons", 6))
    assert resolver.resolve(e, "legacy") == ({"pending": "material"}, "pending:material", "")


FIREBALL = link("fireball", "Spells", 119)


def _scroll(fields):
    return {k: fields.get(k) for k in ("game_id", "qty", "variant", "spell")}


def test_scroll_with_only_a_spell_link_takes_the_spells_lowest_rank(resolver):
    """PM, ow0r 2026-12-30: no rank printed is the spell's lowest; a legacy creature's
    scroll is Scroll."""
    fields, status, reason = resolver.resolve(entry("scroll of fireball", FIREBALL), "legacy")
    assert (status, reason) == ("resolved", "")
    assert fields == {
        "game_id": "scroll/legacy",
        "qty": 1,
        "variant": "3rd-Level Scroll",
        "spell": {"game_id": "fireball/legacy/119", "rank": 3},
    }


def test_a_spell_is_typed_spells(resolver):
    fields = resolver.typed(entry("scroll of fireball", FIREBALL), "legacy")[0]
    assert fields["entry_type"] == "equipment"
    assert fields["spell"] == {"game_id": "fireball/legacy/119", "entry_type": "spells", "rank": 3}


def test_a_remastered_creatures_scroll_is_magic_scroll(resolver):
    e = entry("scroll of fireball", link("fireball", "Spells", 1530))
    fields = resolver.resolve(e, "remastered")[0]
    assert (fields["game_id"], fields["variant"]) == ("magic scroll/remastered", "3rd-rank Scroll")


def test_a_wand_takes_magic_wand_of_its_edition(resolver):
    legacy = resolver.resolve(entry("wand of fireball", FIREBALL), "legacy")[0]
    assert _scroll(legacy) == {
        "game_id": "magic wand/legacy",
        "qty": 1,
        "variant": "Magic Wand (3rd-Level Spell)",
        "spell": {"game_id": "fireball/legacy/119", "rank": 3},
    }
    e = entry("wand of fireball", link("fireball", "Spells", 1530))
    assert resolver.resolve(e, "remastered")[0]["game_id"] == "magic wand/remastered"


@pytest.mark.parametrize(
    "name,mods,rank,qty",
    [
        ("wand of 5th-level fireball", (), 5, 1),  # in the name
        ("wand of 5th-rank fireball", (), 5, 1),
        ("wand of 5th level fireball", (), 5, 1),
        ("wand of fireball", ("5th",), 5, 1),
        ("wand of fireball", ("5th level",), 5, 1),
        ("wand of fireball", ("5th rank",), 5, 1),
        ("wand of fireball", ("5th  level",), 5, 1),
        ("wand of fireball", ("5th-rank", "×2"), 5, 2),
        ("wand of fireball", ("heightened to 5th level",), 5, 1),
        ("wand of fireball", ("5th-level spell",), 5, 1),
        ("wand of fireball", ("5th-rank spell",), 5, 1),
        ("3 wands of fireball", ("heightened to 5th level", "Trick DC 23"), 5, 3),
        ("wands of fireball", ("2",), 3, 2),  # a bare number is a count, not a rank
        ("wand of fireball", ("Trick DC 20",), 3, 1),
    ],
)
def test_each_printed_rank_form(resolver, name, mods, rank, qty):
    fields, status, reason = resolver.resolve(entry(name, FIREBALL, mods=mods), "legacy")
    assert (status, reason) == ("resolved", "")
    assert fields["spell"]["rank"] == rank and fields["qty"] == qty
    assert fields["variant"] == f"Magic Wand ({_th(rank)}-Level Spell)"


@pytest.mark.parametrize(
    "name,rank",
    [
        ("wand of 1st-level magic missile", 1),
        ("wand of 2nd-level magic missile", 2),  # printed so in live gear
        ("wand of 3rd-level magic missile", 3),
    ],
)
def test_each_ordinal_suffix_in_the_name(resolver, name, rank):
    e = entry(name, link("magic missile", "Spells", 180))
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, reason) == ("resolved", "")
    assert fields["spell"] == {"game_id": "magic missile/legacy/180", "rank": rank}


@pytest.mark.parametrize(
    "mod",
    [
        "level 5",
        "Level 5",
        "rank 5",
        "heightened 5th",
        "heightened 5",
        "heightened (5th)",
        "5th level, Trick DC 20",
        "5th-circle",
    ],
)
def test_a_rank_in_a_form_not_read_is_unresolved_not_the_lowest(resolver, mod):
    e = entry("wand of fireball", FIREBALL, mods=[mod])
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", f"spell rank text: {mod}")


@pytest.mark.parametrize(
    "extra,kind",
    [
        (STRIKING, "rune"),
        (link("+2 striking", "Equipment", 380), "bundle"),
        (link("cold iron", "Equipment", 500), "material"),
        (link("angazhan", "Deities", 900), "Deities"),
    ],
)
def test_a_link_beside_the_holder_and_spell_is_unresolved(resolver, extra, kind):
    e = entry("wand of fireball", FIREBALL, extra)
    fields, status, reason = resolver.resolve(e, "legacy")
    assert reason == f"links on a spell item: {kind}"
    # an item link is an item we can't name yet (521-Architect 2026-12-28)
    assert status == ("unresolved" if kind == "Deities" else "pending:link")


def test_the_counterparts_name_printed_with_a_link_to_the_old_spell(resolver):
    """A remastered creature's "scroll of force barrage" linked to Magic Missile (180)."""
    e = entry("scroll of force barrage", link("force barrage", "Spells", 180))
    fields, status, reason = resolver.resolve(e, "remastered")
    assert (status, fields["spell"]["rank"]) == ("resolved", 1)
    assert reason == "spell link moved: Spells 180 -> 1536"


def test_a_spell_and_a_ritual_link_are_two_spell_links(resolver):
    e = entry("scroll of fireball", FIREBALL, link("fireball", "Rituals", 20))
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "spell links: 2")


def test_a_link_in_the_creatures_edition_stays_whatever_its_alternate_says(resolver, monkeypatch):
    """Some live alternate_type labels are wrong (Spells 2421 -> 1418, both remastered)."""
    items = resolver.items
    key = ("Spells", 1530)
    monkeypatch.setitem(
        items.alternates,
        key,
        {"edition": "remastered", "alternate_link": {"game-obj": "Spells", "aonid": 1536}},
    )
    e = entry("scroll of fireball", link("fireball", "Spells", 1530))
    fields, status, reason = resolver.resolve(e, "remastered")
    assert (status, reason) == ("resolved", "")
    assert fields["spell"]["game_id"] == items.spells[key].game_id


def test_a_spell_link_whose_id_names_another_spell_is_unresolved(resolver):
    e = entry("scroll of fireball", link("fireball", "Spells", 292))
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "spell link names another spell: Sound Burst",
    )


def test_a_stand_in_whose_spell_does_not_read_is_not_read_as_x(resolver):
    """'wand of fireball (10th; functions as a club)' is no club."""
    # no Spells link: with one, _stand_in sends the entry straight to _read (PFSRD2-Parser-9v2h)
    e = entry("wand of fireball", mods=["10th", "functions as a club"])
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "holder rank: Magic Wand: no one variant for rank 10",
    )


@pytest.mark.parametrize(
    "name,links,mods,reason",
    [
        ("scroll of fireball", [FIREBALL], ["2nd"], "spell rank: Fireball: 2 under its rank 3"),
        ("scroll of fireball", [FIREBALL], ["level 5"], "spell rank text: level 5"),
        ("scroll of fireball", [FIREBALL], ["5th", "6th"], "spell ranks: 5, 6"),
        ("scroll of twin", [], [], "spell by name: twin: 2 records"),
        ("scroll of fireball", [link("fireball", "Spells", 999)], [], None),
        ("scroll of fireball", [FIREBALL, link("x", "Deities", 9)], [], None),
        ("scroll of fireball", [FIREBALL, link("fireball", "Spells", 1530)], [], None),
        ("scroll of fireball", [link("sound burst", "Spells", 119)], [], None),
        ("scroll of fireball", [link("fireball", "Spells", 292)], [], None),
        ("scroll of shield", [], [], "spell kind: Shield: cantrip"),
        ("scroll of fold", [], [], None),
        ("scroll of fold", [link("fold", "Spells", 1600)], [], None),
        ("scroll of planar binding", [], [], None),
        ("wand of wish", [], [], None),
        ("wand of fireball", [FIREBALL], ["10 sling bullets"], None),
    ],
)
def test_a_valued_scroll_whose_spell_does_not_read_keeps_its_reason(
    resolver, name, links, mods, reason
):
    """Each stop reading the spell is a SpellUnresolved: as a plain Unresolved it would read
    as valuables (and in a stand-in, as X)."""
    plain = resolver.resolve(entry(name, *links, mods=mods), "legacy")
    _, status, why = resolver.resolve(entry(f"{name} worth 10 gp", *links, mods=mods), "legacy")
    assert status == "unresolved" and why == plain[2] != ""
    if reason:
        assert why == reason


def test_a_moved_spell_link_keeps_the_modifiers_note(resolver):
    e = entry("scroll of fireball", link("fireball", "Spells", 1530), mods=["×2 with dust"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (fields["qty"], status) == (2, "resolved")
    assert reason == "not read: with dust; spell link moved: Spells 1530 -> 119"


def test_two_copies_of_one_spell_must_agree_on_their_alternate_link(tmp_path):
    a = dict(SPELLS)["spells/crb/fireball.json"]
    b = {**a, "alternate_link": {"alternate_type": "remastered", "aonid": 9, "game-obj": "Spells"}}
    data = _tree(tmp_path, [("spells/a/fireball.json", a), ("spells/b/fireball.json", b)])
    with pytest.raises(AssertionError, match="alternate_link differs"):
        Items(data)


def test_two_printed_ranks_are_unresolved(resolver):
    e = entry("wand of 4th-level fireball", FIREBALL, mods=["5th"])
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "spell ranks: 4, 5")


def test_a_rank_under_the_spells_own_is_unresolved(resolver):
    e = entry("scroll of fireball", FIREBALL, mods=["2nd"])
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "spell rank: Fireball: 2 under its rank 3",
    )


def test_a_rank_the_holder_has_no_variant_for_is_unresolved(resolver):
    """PM: never a near rank. A wand holds up to 9th."""
    e = entry("wand of fireball", FIREBALL, mods=["10th"])
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "holder rank: Magic Wand: no one variant for rank 10",
    )


@pytest.mark.parametrize(
    "name,spell,reason",
    [
        ("scroll of shield", link("shield", "Spells", 280), "spell kind: Shield: cantrip"),
        (
            "scroll of lay on hands",
            link("lay on hands", "Spells", 150),
            "spell kind: Lay on Hands: focus",
        ),
        (
            "scroll of planar binding",
            link("planar binding", "Rituals", 20),
            "spell kind: Planar Binding: ritual",
        ),
    ],
)
def test_a_cantrip_focus_spell_or_ritual_is_unresolved(resolver, name, spell, reason):
    assert resolver.resolve(entry(name, spell), "legacy") == ({}, "unresolved", reason)


def test_a_spell_with_no_link_is_found_by_its_exact_name_in_the_creatures_edition(resolver):
    assert resolver.resolve(entry("wand of fireball"), "legacy")[0]["spell"]["game_id"] == (
        "fireball/legacy/119"
    )
    assert resolver.resolve(entry("wand of fireball"), "remastered")[0]["spell"]["game_id"] == (
        "fireball/remastered/1530"
    )
    assert resolver.resolve(entry("wand of nothing at all"), "legacy") == (
        {},
        "unresolved",
        "spell by name: nothing at all: 0 records",
    )


def test_a_spell_link_of_the_other_edition_moves_to_its_counterpart(resolver):
    """PM, ow0r 2026-12-30: the counterpart in the creature's edition, either direction,
    renamed too; the link itself is left alone (w2ooe)."""
    e = entry("scroll of fireball", link("fireball", "Spells", 1530))
    fields, status, reason = resolver.resolve(e, "legacy")
    assert fields["spell"]["game_id"] == "fireball/legacy/119"
    assert reason == "spell link moved: Spells 1530 -> 119"
    assert e["links"][0]["aonid"] == 1530
    # named only by the remastered spell's alternate_link: Magic Missile -> Force Barrage
    e = entry("scroll of magic missile", link("magic missile", "Spells", 180))
    fields, _, reason = resolver.resolve(e, "remastered")
    assert fields["spell"] == {"game_id": "force barrage/remastered/1536", "rank": 1}
    assert fields["variant"] == "1st-rank Scroll"
    assert reason == "spell link moved: Spells 180 -> 1536"


def test_a_spell_with_no_counterpart_keeps_its_link(resolver):
    e = entry("scroll of lonely", link("lonely", "Spells", 700))
    fields, status, reason = resolver.resolve(e, "remastered")
    assert (fields["spell"]["game_id"], status, reason) == ("lonely/legacy/700", "resolved", "")


def test_a_spell_with_two_counterparts_is_unresolved(resolver):
    e = entry("scroll of fold", link("fold", "Spells", 1600))
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "spell counterparts: Spells 601, Spells 602",
    )


def test_a_spell_whose_counterpart_is_a_ritual_is_unresolved(resolver):
    e = entry("scroll of wish", link("wish", "Spells", 377))
    assert resolver.resolve(e, "remastered") == ({}, "unresolved", "spell kind: Wish: ritual")


def test_a_linked_holder_wins_over_the_creatures_edition(resolver):
    """PM: a linked holder wins (521-Architect's linked-material rule)."""
    e = entry("wand of fireball", link("wand", "Equipment", 3050), FIREBALL)
    fields = resolver.resolve(e, "legacy")[0]
    assert (fields["game_id"], fields["variant"]) == (
        "magic wand/remastered",
        "Magic Wand (3rd-rank Spell)",
    )
    e = entry("scrolls of fireball", link("scrolls", "Equipment", 40), mods=["2"])
    fields = resolver.resolve(e, "remastered")[0]
    assert (fields["game_id"], fields["qty"]) == ("scroll/legacy", 2)
    assert fields["spell"]["game_id"] == "fireball/remastered/1530"


def test_a_scroll_linked_to_a_wand_is_unresolved(resolver):
    e = entry("scroll of fireball", link("wand", "Equipment", 368), FIREBALL)
    assert resolver.resolve(e, "legacy") == (
        {"pending": "link"},
        "pending:link",
        "holder link: scroll linked to Magic Wand",
    )


def test_a_spell_link_must_name_the_printed_spell(resolver):
    e = entry("scroll of fireball", link("sound burst", "Spells", 292))
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "spell link text differs: sound burst",
    )


@pytest.mark.parametrize("text", ["scroll of fireball", "3 scrolls of fireball", "Fireball"])
def test_a_spell_link_may_cover_the_whole_printed_name(resolver, text):
    e = entry("3 scrolls of fireball", link(text, "Spells", 119))
    assert resolver.resolve(e, "legacy")[1:] == ("resolved", "")


def test_two_spell_links_are_unresolved(resolver):
    e = entry("scroll of fireball", FIREBALL, link("fireball", "Spells", 1530))
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "spell links: 2")


def test_a_wand_with_its_own_record_takes_its_rank_as_the_variant(resolver):
    """PM: a wand with a record of its own is that record, no spell field."""
    e = entry("wand of thundering echoes", link("wand", "Equipment", 1385), mods=["4th"])
    fields, status, reason = resolver.resolve(e, "remastered")
    assert (status, reason) == ("resolved", "")
    assert fields == {
        "game_id": "wand of thundering echoes/legacy",
        "qty": 1,
        "variant": "Wand of Thundering Echoes (4th-Level)",
    }


def test_a_wand_with_its_own_record_and_no_rank_has_no_variant(resolver):
    """PM: the lowest-rank ruling is for a plain wand's spell, not a special wand's version."""
    e = entry("wand of thundering echoes", link("wand", "Equipment", 1385))
    fields, status, reason = resolver.resolve(e, "remastered")
    assert (fields, status) == (
        {"game_id": "wand of thundering echoes/legacy", "qty": 1},
        "resolved",
    )


ECHOES_LINK = link("wand", "Equipment", 1385)
ECHOES_4TH = {
    "game_id": "wand of thundering echoes/legacy",
    "qty": 1,
    "variant": "Wand of Thundering Echoes (4th-Level)",
}


@pytest.mark.parametrize(
    "rank",
    [
        "4th-level sound burst",
        "4th-rank sound burst",
        "4th level",
        "4th-Level  Sound Burst",
        "4th-level nature’s enmity",
        "4th-level spell",
        "4th-level spell turning",
        "4th-rank spellwrack",
    ],
)
def test_an_own_record_wand_reads_its_rank_with_the_spell_name_after_it(resolver, rank):
    """st2i (PM 2026-12-30): "7th-level fireball" picks the 7th-level variant; no spell
    field."""
    e = entry("wand of thundering echoes", ECHOES_LINK, mods=[rank])
    assert resolver.resolve(e, "legacy") == (ECHOES_4TH, "resolved", "")


@pytest.mark.parametrize("mods", [["5th-level sound burst"], ["2nd"]])
def test_an_own_record_wand_with_no_variant_for_the_rank_is_unresolved(resolver, mods):
    """st2i: no game_id and a report row, never a near rank. The item link makes it
    pending "link"."""
    e = entry("wand of thundering echoes", ECHOES_LINK, mods=mods)
    rank = mods[0][0]
    reason = f"own record rank: Wand of Thundering Echoes: no one variant for rank {rank}"
    assert resolver.resolve(e, "legacy") == ({"pending": "link"}, "pending:link", reason)


def test_an_own_record_wand_with_two_ranks_is_unresolved(resolver):
    e = entry("wand of thundering echoes", ECHOES_LINK, mods=["3rd", "4th-level sound burst"])
    assert resolver.resolve(e, "legacy") == (
        {"pending": "link"},
        "pending:link",
        "spell ranks: 3, 4",
    )


@pytest.mark.parametrize(
    "mods, qty, note",
    [
        (["4th", "Trick DC 20"], 1, "modifier not read: Trick DC 20"),
        (["4th", "2"], 2, ""),
        (["4th", "×2", "sealed", "Trick DC 20"], 2, "modifier not read: sealed; Trick DC 20"),
        (["4th", "×2 with dust", "sealed"], 2, "not read: with dust; modifier not read: sealed"),
        (["4th", "2 charges"], 1, "modifier not read: 2 charges"),
        (["4th", "with 2"], 2, ""),
    ],
)
def test_an_own_record_wand_reports_a_modifier_it_does_not_read(resolver, mods, qty, note):
    """st2i: an unused modifier on a wand or scroll with its own record goes in the report."""
    e = entry("wand of thundering echoes", ECHOES_LINK, mods=mods)
    assert resolver.resolve(e, "legacy") == ({**ECHOES_4TH, "qty": qty}, "resolved", note)


@pytest.mark.parametrize(
    "mod",
    [
        "4th or 5th",
        "4th level and 3rd level",
        "4th-level sound burst ×2",
        "rank 4",
        "4th level or higher",
        "4th rank and below",
        "4th sealed",
        "4th-level sound burst or fireball",
        "4th turning",  # "spell" is put back only after "4th-level spell"
        "4th-level turning",
    ],
)
def test_an_own_record_wand_with_a_rank_it_cannot_read_is_unresolved(resolver, mod):
    """Only a spell name may follow the rank; a rank in another form is never a near one."""
    e = entry("wand of thundering echoes", ECHOES_LINK, mods=[mod])
    assert resolver.resolve(e, "legacy") == (
        {"pending": "link"},
        "pending:link",
        f"spell rank text: {mod}",
    )


@pytest.mark.parametrize("other", ["functions as a club", "worth 2 sp"])
@pytest.mark.parametrize(
    "rank, reason",
    [
        (
            ["5th-level sound burst"],
            "own record rank: Wand of Thundering Echoes: no one variant for rank 5",
        ),
        (["rank 4"], "spell rank text: rank 4"),
        (["3rd", "4th"], "spell ranks: 3, 4"),
    ],
)
def test_an_own_record_wands_bad_rank_is_never_read_as_something_else(
    resolver, other, rank, reason
):
    """A rank that does not read stays in the report: no stand-in, no valuables."""
    e = entry("wand of thundering echoes", ECHOES_LINK, mods=[*rank, other])
    assert resolver.resolve(e, "legacy") == ({"pending": "link"}, "pending:link", reason)


def test_an_own_record_wand_with_one_rank_printed_twice_reads_it(resolver):
    e = entry("wand of thundering echoes", ECHOES_LINK, mods=["4th", "4th-level sound burst"])
    assert resolver.resolve(e, "legacy") == (ECHOES_4TH, "resolved", "")


@pytest.mark.parametrize(
    "name, ranks, own",
    [
        ("Cyrusian Wand", {"Cyrusian Wand (5th-Level Spell)": 5}, True),
        ("Cyrusian Wand", {"Cyrusian Wand": None}, False),
        ("Wand of Fey Flames", {}, True),
        ("Magic Wand", {"Magic Wand (3rd-Level Spell)": 3}, False),
    ],
)
def test_an_own_spell_record_is_named_for_its_spell_or_has_spell_ranks(name, ranks, own):
    item = types.SimpleNamespace(name=name, spell_ranks=ranks)
    assert gear._own_spell_record(item) is own


def test_an_own_record_wand_with_two_variants_for_the_rank_is_unresolved(resolver, monkeypatch):
    wand = resolver.items.by_link[("Equipment", 1385)]
    monkeypatch.setitem(wand.spell_ranks, "Wand of Thundering Echoes (4th-Level, Again)", 4)
    e = entry("wand of thundering echoes", ECHOES_LINK, mods=["4th"])
    reason = "own record rank: Wand of Thundering Echoes: no one variant for rank 4"
    assert resolver.resolve(e, "legacy") == ({"pending": "link"}, "pending:link", reason)


def test_an_own_record_wand_with_no_variants_and_a_rank_is_unresolved(resolver):
    """st2i: the record has no variant for the printed rank."""
    e = entry(
        "wand of widening",
        link("wand of widening", "Equipment", 623),
        mods=["2nd-level sound burst"],
    )
    reason = "own record rank: Wand of Widening: no one variant for rank 2"
    assert resolver.resolve(e, "legacy") == ({"pending": "link"}, "pending:link", reason)


def test_a_rank_on_an_item_that_is_no_wand_or_scroll_is_not_read_as_one(resolver):
    """Only an own-record wand or scroll reads a rank: a religious symbol keeps its old read."""
    e = entry(
        "religious symbol", link("religious symbol", "Equipment", 41), mods=["4th-level heal"]
    )
    assert resolver.resolve(e, "legacy") == (
        {"game_id": "religious symbol/legacy", "qty": 1},
        "resolved",
        "",
    )


def test_a_holder_printed_as_an_item_reads_no_rank(resolver):
    """ "magic wand (3rd-level fireball)" is not an own-record wand: no variant picked."""
    e = entry("magic wand", link("magic wand", "Equipment", 368), mods=["3rd-level fireball"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert "variant" not in fields


@pytest.mark.parametrize(
    "name,links,reason",
    [
        ("clan pistol", [link("clan pistol", "Feats", 3281)], "link to non-item: Feats"),
        ("hip flask of ale", [], "no link"),
    ],
)
def test_never_an_item_gets_no_marker(resolver, name, links, reason):
    assert resolver.resolve(entry(name, *links), "legacy") == ({}, "unresolved", reason)


@pytest.mark.parametrize(
    "name,links,reason",
    [
        ("+1 clan pistol or +1 longsword", [link("longsword", "Weapons", 5)], "alternatives"),
        (
            "2 lesser healing potions (2)",
            [link("healing potions", "Equipment", 186)],
            "two quantities",
        ),
        ("notched longsword", [link("longsword", "Weapons", 5)], "remainder: notched"),
        (
            "voidglass longsword",
            [link("longsword", "Weapons", 5)],
            "unpriced material: voidglass",
        ),
    ],
)
def test_an_item_link_we_cannot_settle_is_pending_link(resolver, name, links, reason):
    # unmarked means "never an item"; an item link says it is one (521-Architect 2026-12-28)
    assert resolver.resolve(entry(name, *links), "legacy") == (
        {"pending": "link"},
        "pending:link",
        reason,
    )


def test_a_listed_non_item_stays_unmarked(resolver, monkeypatch):
    monkeypatch.setattr(gear, "NOT_ITEMS", {"rusty longsword"})
    e = entry("rusty longsword", link("longsword", "Weapons", 5))
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "not an item")


def test_an_overridden_old_id_follows_its_page_to_the_file(resolver):
    e = entry("bola", link("bola", "Weapons", 92))
    assert resolver.resolve(e, "legacy")[0]["game_id"] == "bola/remastered"


def test_an_old_id_with_no_file_falls_back_to_one_record_of_its_name(resolver):
    e = entry("dart", link("dart", "Weapons", 95))
    assert resolver.resolve(e, "legacy")[0]["game_id"] == "dart/legacy"


def test_an_old_id_with_no_page_is_pending_link(resolver):
    e = entry("lost thing", link("lost thing", "Equipment", 3706))
    assert resolver.resolve(e, "legacy") == ({"pending": "link"}, "pending:link", "")


def test_old_page_reads_name_path_and_price(resolver):
    page = old_page(resolver.web_dir, "Weapons", 92)
    assert page == {"name": "Bola", "path": "weapons/gm/bola.json", "level": "0", "price": "5 sp"}


def test_corpus_entry_resolves_only_on_one_exact_name_and_edition(resolver):
    assert resolver.resolve(entry("Dart", mods=["3"]), "legacy", corpus=True)[0] == {
        "game_id": "dart/legacy",
        "qty": 3,
    }
    assert resolver.resolve(entry("Longsword"), "remastered", corpus=True)[0]["game_id"] == (
        "longsword/remastered"
    )
    assert resolver.resolve(entry("Dart"), "remastered", corpus=True)[1] == "pending:link"
    assert resolver.resolve(entry("rusty knife"), "legacy", corpus=True)[1] == "pending:link"


def test_runes_before_a_named_item_on_a_corpus_entry(resolver):
    fields = resolver.resolve(entry("+1 longsword"), "legacy", corpus=True)[0]
    assert fields["game_id"] == "longsword/legacy" and len(fields["runes"]) == 1


def test_aon_entry_without_link_takes_one_exact_name_or_stays_unmarked(resolver):
    assert resolver.resolve(entry("Dart", mods=["2"]), "legacy")[0] == {
        "game_id": "dart/legacy",
        "qty": 2,
    }
    assert resolver.resolve(entry("rusty knife"), "legacy") == ({}, "unresolved", "no link")


def test_only_a_rune_link_finds_the_item_by_name(resolver):
    fields, status, _ = resolver.resolve(entry("+1 striking longsword", STRIKING), "legacy")
    assert status == "resolved" and fields["game_id"] == "longsword/legacy"
    assert resolver.resolve(entry("+1 striking halberd", STRIKING), "legacy")[2] == "no base link"


def test_a_leading_number_is_qty(resolver):
    e = entry("2 lesser healing potions", link("lesser healing potions", "Equipment", 186))
    assert resolver.resolve(e, "legacy")[0] == {
        "game_id": "healing potion/legacy",
        "qty": 2,
        "variant": "Healing Potion (Lesser)",
    }


def test_a_number_in_a_second_bracket_is_qty(resolver):
    e = entry("healing potion (2)", link("healing potion", "Equipment", 186), mods=["lesser"])
    assert resolver.resolve(e, "legacy")[0]["qty"] == 2


def test_scrolls_with_a_number_are_that_many(resolver):
    e = entry("3 scrolls of fireball", link("fireball", "Spells", 119))
    assert resolver.resolve(e, "legacy")[0]["qty"] == 3


def test_unaccounted_text_is_reported_before_an_unprinted_grade(resolver):
    e = entry("keys to religious symbol", link("religious symbol", "Equipment", 41))
    assert resolver.resolve(e, "legacy")[2] == "remainder: keys to"


def test_a_number_split_at_its_comma_marks_both_halves():
    gear = [entry("+1 longsword"), entry("pouch worth 1"), entry("000 gp")]
    assert bad_splits(gear) == {1, 2}
    # With a "worth N" in the line any three-digit coin entry is suspect; coins are
    # never items, so flagging a whole "110 gp" too costs nothing.
    assert bad_splits(gear + [entry("110 gp")]) == {1, 2, 3}
    assert bad_splits([entry("+1 longsword"), entry("110 gp")]) == set()
    moved = [entry("000 gp"), entry("bejeweled belt worth 3"), entry("lantern")]
    assert bad_splits(moved) == {0, 1}
    assert bad_splits([entry("fan"), entry("000 gp"), entry("1")]) == {1, 2}
    # a number in a name that is not a half: real items stay out of it
    rope = [entry("belt worth 3"), entry("000 gp"), entry("100 feet of rope"), entry("200 arrows")]
    assert bad_splits(rope) == {0, 1}
    assert bad_splits([entry("gem 1"), entry("500 gp")]) == {0, 1}  # adjacent halves
    assert bad_splits([entry("jewelry worth 12"), entry("lantern"), entry("000 gp")]) == {0, 2}


def test_a_split_half_is_unresolved(resolver):
    assert resolver.resolve(entry("000 gp"), "legacy", split=True)[2] == "bad comma split"


def test_a_material_link_is_not_a_second_base(resolver):
    e = entry(
        "+1 standard-grade cold iron wakizashi",
        link("cold iron", "Equipment", 500),
        link("wakizashi", "Weapons", 6),
    )
    assert resolver.resolve(e, "legacy") == ({"pending": "material"}, "pending:material", "")


def test_a_number_in_the_link_text_too(resolver):
    e = entry("healing potion (2)", link("healing potion (2)", "Equipment", 186), mods=["lesser"])
    assert resolver.resolve(e, "legacy")[0]["qty"] == 2
    rope = entry("100 feet of dart", link("100 feet of dart", "Weapons", 4))
    assert resolver.resolve(rope, "legacy")[2] == "remainder: 100 feet of"  # not qty 100


SCRIPT = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_gear")
SCHEMA = os.path.join(os.path.dirname(__file__), "..", "pfsrd2", "schema", "creature.schema.json")


def _run(*argv, ok=True):
    # in-process: a child python would import pfsrd2 from the installed checkout
    out = io.StringIO()
    with (
        mock.patch.object(sys, "argv", [SCRIPT, *argv]),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(out),
        pytest.raises(SystemExit) as end,
    ):
        runpy.run_path(SCRIPT, run_name="__main__")
    assert (end.value.code == 0) == ok, out.getvalue()
    return out.getvalue()


@pytest.fixture
def tree(tmp_path, resolver):
    data = tmp_path / "data"
    for path, record in RECORDS:
        os.makedirs(data / os.path.dirname(path), exist_ok=True)
        (data / path).write_text(json.dumps(record))
    with open(SCHEMA) as fp:
        schema = json.load(fp)
    schema["properties"]["schema_version"]["enum"] = [1.4]
    (data / "creature.schema.1.4.json").write_text(json.dumps(schema))
    gear = [
        entry("+1 striking composite longbow", STRIKING, LONGBOW, mods=["20 arrows"]),
        entry("cold iron wakizashi", link("wakizashi", "Weapons", 6)),
        entry("hip flask of ale"),
    ]
    creature = {"name": "Archer", "game-id": "f" * 32, "edition": "legacy"}
    creature |= {"schema_version": 1.4, "stat_block": {"gear": gear}}
    os.makedirs(data / "monsters" / "b1")
    path = data / "monsters" / "b1" / "archer.json"
    path.write_text(ei.dump(creature))
    return data, path, resolver.web_dir


def test_write_sets_only_its_fields_and_a_rerun_changes_nothing(tree):
    data, path, web = tree
    # the stand-in creature isn't a whole record: validate the gear entries only
    schema = json.loads((data / "creature.schema.1.4.json").read_text())
    schema = {"$ref": "#/definitions/creature_gear", "definitions": schema["definitions"]}
    schema["definitions"]["creature_gear"] = {
        "properties": {"stat_block": {"properties": {"gear": {"$ref": "#/definitions/gear"}}}}
    }
    # the stand-ins' game-ids are readable names, not md5s
    text = json.dumps(schema).replace('"pattern": "^[0-9a-f]{32}$", ', "")
    (data / "creature.schema.1.4.json").write_text(text)
    before = json.loads(path.read_text())
    assert "1 records written" in _run("--write", str(data), web)
    after = json.loads(path.read_text())
    gear = after["stat_block"]["gear"]
    assert gear[0]["game_id"] == "composite longbow/legacy" and gear[0]["qty"] == 1
    assert gear[1] == {**before["stat_block"]["gear"][1], "pending": "material"}
    assert gear[2] == before["stat_block"]["gear"][2]
    for e in gear:
        for f in FIELDS:
            e.pop(f, None)
    assert after == before
    text = path.read_text()
    assert "0 records written" in _run("--write", str(data), web)
    assert path.read_text() == text
    # a stale field of its own is dropped on the next run
    stale = json.loads(text)
    stale["stat_block"]["gear"][2]["game_id"] = "e" * 32
    path.write_text(ei.dump(stale))
    assert "1 records written" in _run("--write", str(data), web)
    assert path.read_text() == text


def test_write_writes_nothing_when_a_record_fails_its_schema(tree):
    data, path, web = tree
    text = path.read_text()
    out = _run("--write", str(data), web, ok=False)  # the stand-in lacks required fields
    assert "nothing written" in out and path.read_text() == text


def test_report_writes_nothing(tree):
    data, path, web = tree
    text = path.read_text()
    out = _run("--report", str(data), web)
    assert "pending:material" in out and path.read_text() == text


def test_every_game_id_carries_its_entry_type(resolver):
    e = entry("+1 striking composite longbow", STRIKING, LONGBOW, mods=["20 arrows"])
    fields = resolver.typed(e, "legacy")[0]
    assert fields["entry_type"] == "weapons"
    assert {r["entry_type"] for r in fields["runes"]} == {"equipment"}
    assert fields["ammunition"][0]["entry_type"] == "weapons"


def test_a_wrong_link_takes_the_record_the_print_names(resolver):
    e = entry("+1 striking dart", STRIKING, link("longsword", "Weapons", 5))
    fields, status, _ = resolver.resolve(e, "legacy")
    assert status == "resolved" and fields["game_id"] == "dart/legacy"
    assert resolver.case[0] == "wrong link"


def test_link_text_with_extra_words_is_pending_link(resolver):
    e = entry("dartboard", link("dartboard", "Weapons", 4))
    assert resolver.resolve(e, "legacy")[1:] == ("pending:link", "link text differs: Dart")
    assert resolver.case[0] == "link text differs"


def test_a_grade_after_the_name(resolver):
    e = entry("healing potion lesser", link("healing potion lesser", "Equipment", 186))
    assert resolver.resolve(e, "legacy")[0]["variant"] == "Healing Potion (Lesser)"


def test_times_n_is_qty(resolver):
    e = entry("dart", link("dart", "Weapons", 4), mods=["×8"])
    assert resolver.resolve(e, "legacy")[0]["qty"] == 8


def test_a_scroll_linked_to_another_item_is_read_as_that_item(resolver):
    e = entry("scrolls of fireball", link("scrolls of fireball", "Equipment", 186))
    assert resolver.resolve(e, "legacy")[1:] == (
        "pending:link",
        "link text differs: Healing Potion",
    )


def test_a_deity_printed_without_a_link(resolver):
    e = entry("religious symbol of Gyronna", link("religious symbol of Gyronna", "Equipment", 41))
    assert resolver.resolve(e, "legacy")[1] == "resolved"
    worth = entry(
        "religious symbol of Bokrug worth 150 gp",
        link("religious symbol of Bokrug worth 150 gp", "Equipment", 41),
    )
    # a printed value is valuables, not the record's item (G1, PFSRD2-Parser-jnvc)
    assert resolver.resolve(worth, "legacy")[1:] == ("unresolved", "valuables")


def test_with_n_bolts_is_ammunition(resolver):
    e = entry("composite longbow with 20 arrows", LONGBOW)
    assert resolver.resolve(e, "legacy")[0]["ammunition"][0]["qty"] == 20


def test_a_joined_modifier_still_gives_qty(resolver):
    e = entry("dart", link("dart", "Weapons", 4), mods=["2; sleep"])
    assert resolver.resolve(e, "legacy")[0]["qty"] == 2


def test_a_kind_word_after_the_exact_name(resolver):
    assert resolver.resolve(entry("dart talisman", link("dart", "Weapons", 4)), "legacy")[1] == (
        "resolved"
    )
    # a kind word after other words is not the record: "dart poison" is no dart
    poison = entry("deadly dart poison", link("dart", "Weapons", 4))
    assert resolver.resolve(poison, "legacy")[1] == "pending:link"


def test_look_words_are_dropped_and_rules_words_are_not(resolver):
    battered = entry("battered wooden dart", link("dart", "Weapons", 4))
    assert resolver.resolve(battered, "legacy")[0]["game_id"] == "dart/legacy"
    # rules words are read as differs (PFSRD2-Parser-jnvc), never dropped
    for word, value in (("broken", "broken"), ("shoddy", "shoddy"), ("large", "large")):
        e = entry(f"{word} dart", link("dart", "Weapons", 4))
        assert resolver.resolve(e, "legacy")[0]["differs"] == [value], word
    e = entry("countless dart", link("dart", "Weapons", 4))
    assert resolver.resolve(e, "legacy")[1] == "pending:link"


def test_keys_are_not_the_item_they_open(resolver):
    e = entry("keys to manacles", link("dart", "Weapons", 4))
    assert resolver.resolve(e, "legacy")[:2] == ({}, "unresolved")


def test_a_rerun_keeps_stamped_entry_ids_and_drops_stale_ones(tree):
    data, path, web = tree
    schema = json.loads((data / "creature.schema.1.4.json").read_text())
    schema = {"$ref": "#/definitions/creature_gear", "definitions": schema["definitions"]}
    schema["definitions"]["creature_gear"] = {
        "properties": {"stat_block": {"properties": {"gear": {"$ref": "#/definitions/gear"}}}}
    }
    text = json.dumps(schema).replace('"pattern": "^[0-9a-f]{32}$", ', "")
    (data / "creature.schema.1.4.json").write_text(text)
    _run("--write", str(data), web)
    stamped = json.loads(path.read_text())  # as pf2_entry_ids --stamp leaves it
    bow, flask = stamped["stat_block"]["gear"][0], stamped["stat_block"]["gear"][2]
    bow["entry_id"] = bow["runes"][0]["entry_id"] = str(uuid.uuid4())
    bow["ammunition"][0]["entry_id"] = str(uuid.uuid4())
    flask["entry_id"] = str(uuid.uuid4())  # a stale id on an entry that names nothing
    path.write_text(ei.dump(stamped))
    _run("--write", str(data), web)
    after = json.loads(path.read_text())["stat_block"]["gear"]
    assert after[0]["entry_id"] == bow["entry_id"]
    assert after[0]["runes"][0]["entry_id"] == bow["runes"][0]["entry_id"]
    assert after[0]["ammunition"][0]["entry_id"] == bow["ammunition"][0]["entry_id"]
    assert "entry_id" not in after[2]
    text = path.read_text()
    assert "0 records written" in _run("--write", str(data), web) and path.read_text() == text


@pytest.mark.parametrize(
    "name,links,mods,reason",
    [
        (
            "+1 striking longsword",
            [link("weapon potency", "Equipment", 2830), STRIKING, link("longsword", "Weapons", 5)],
            (),
            "runes of two editions",
        ),
        (
            "longsword dart",
            [link("longsword", "Weapons", 5), link("dart", "Weapons", 4)],
            (),
            "base links: 2",
        ),
        (
            "healing potion",
            [link("healing potion", "Equipment", 186)],
            ("minor", "lesser"),
            "ambiguous grade: lesser, minor",
        ),
        (
            "+3 longsword",
            [link("longsword", "Weapons", 5)],
            (),
            "rune variant: Weapon Potency: Weapon Potency (+3)",
        ),
        (
            "longsword",
            [link("longsword", "Weapons", 5), link("fireball", "Spells", 1)],
            (),
            "spell link: not a scroll or wand of a spell",
        ),
        (
            "healing potion (lesser) (2)",
            [link("healing potion", "Equipment", 186)],
            (),
            "second bracket",
        ),
        ("dart", [link("dart", "Weapons", 4)], ("4", "6"), "two quantities"),
        ("dart", [link("dart", "Weapons", 4)], ("1", "6"), "two quantities"),
        ("3 darts", [link("dart", "Weapons", 4)], ("1",), "two quantities"),
        ("1 dart", [link("dart", "Weapons", 4)], ("6",), "two quantities"),
    ],
)
def test_what_the_resolver_will_not_guess(resolver, name, links, mods, reason):
    assert resolver.resolve(entry(name, *links, mods=mods), "legacy") == (
        {"pending": "link"},
        "pending:link",
        reason,
    )


def test_ammunition_we_have_no_record_for_is_pending_and_the_weapon_is_not(resolver):
    e = entry("composite longbow", LONGBOW, mods=["10 thasteron rounds"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert status == "resolved"
    assert fields["ammunition"] == [
        {"name": "thasteron rounds", "qty": 10, "pending": "ammunition"}
    ]


def test_a_ranged_weapon_whose_record_names_no_ammunition_still_takes_it(resolver):
    e = entry("composite shortbow", link("composite shortbow", "Weapons", 73), mods=["20 arrows"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, reason) == ("resolved", "")
    assert fields["ammunition"] == [{"name": "arrows", "qty": 20, "game_id": "arrows/legacy"}]


def test_a_count_that_is_not_ammunition_is_shown_as_printed(resolver):
    e = entry("composite longbow", LONGBOW, mods=["3 charges"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert status == "resolved" and "ammunition" not in fields
    assert reason == "not ammunition: 3 charges"
    sword = entry("longsword", link("longsword", "Weapons", 5), mods=["10 bolts"])
    fields, status, reason = resolver.resolve(sword, "legacy")
    assert status == "resolved" and "ammunition" not in fields
    assert reason == "ammunition on an item that takes none: 10 bolts"


def test_which_runes_an_item_takes():
    def host(game_obj, category):
        return gear.Item("x", _item("X", game_obj, 1, "legacy", category)).host

    assert host("Armor", None) == "armor" and host("Equipment", "Armor") == "armor"
    assert host("Equipment", "Staves") == "weapon" and host("Equipment", "Worn Items") is None


def test_grade_phrases_after_the_name_and_a_wands_spell_level():
    bracers = _item(
        "Bracers of Armor", "Equipment", 7, "legacy", variants=[("Bracers of Armor Type II", 11)]
    )
    grades = gear.Item("x", bracers).grades()
    assert grades["type ii"] == grades["ii"] == "Bracers of Armor Type II"
    wand = _item(
        "Magic Wand", "Equipment", 9, "legacy", variants=[("Magic Wand (7th-Level Spell)", 13)]
    )
    grades = gear.Item("x", wand).grades()
    assert grades["7th"] == grades["7th level"] == "Magic Wand (7th-Level Spell)"


def test_a_page_with_no_title_stops_the_run(tmp_path):
    os.makedirs(tmp_path / "Weapons")
    (tmp_path / "Weapons" / "Weapons.aspx.ID_1.html").write_text("<b>Source</b>")
    with pytest.raises(AssertionError, match="no title"):
        old_page(str(tmp_path), "Weapons", 1)


def test_items_read_from_a_path_with_glob_characters(tmp_path):
    data = tmp_path / "data [x]"
    os.makedirs(data / "weapons" / "crb")
    for sub in ("armor", "deities", "equipment", "rituals", "shields", "spells"):
        os.makedirs(data / sub)
    (data / "weapons" / "crb" / "dart.json").write_text(
        json.dumps(dict(RECORDS)["weapons/crb/dart.json"])
    )
    assert [i.name for i in Items(str(data)).by_link.values()] == ["Dart"]


GEAR_OK = {"name": "x", "game_id": "a" * 32, "entry_type": "weapons", "qty": 1}


@pytest.mark.parametrize(
    "item",
    [
        {"name": "x", "game_id": "a" * 32, "entry_type": "weapons", "qty": 1, "pending": "link"},
        {"name": "x", "pending": "link", "qty": 1},
        {"name": "x", "pending": "link", "runes": []},
        {"name": "x", "game_id": "a" * 32, "qty": 1},
        {"name": "x", "qty": 1},
        {
            "name": "x",
            "game_id": "a" * 32,
            "entry_type": "weapons",
            "qty": 1,
            "ammunition": [
                {
                    "name": "a",
                    "qty": 1,
                    "game_id": "b" * 32,
                    "entry_type": "weapons",
                    "pending": "ammunition",
                }
            ],
        },
        {
            "name": "x",
            "game_id": "a" * 32,
            "entry_type": "weapons",
            "qty": 1,
            "runes": [{"grade": 2}],
        },
        # every gear field needs game_id; game_id needs qty and entry_type; qty >= 1
        {"name": "x", "variant": "V"},
        {"name": "x", "ammunition": []},
        {"name": "x", "entry_id": "u"},
        {"name": "x", "entry_type": "weapons"},
        {"name": "x", "game_id": "a" * 32, "entry_type": "weapons"},
        {"name": "x", "game_id": "a" * 32, "entry_type": "weapons", "qty": 0},
        {"name": "x", "game_id": "not-an-id", "entry_type": "weapons", "qty": 1},
        {**GEAR_OK, "entry_type": "spells"},
        {"name": "x", "pending": "ammunition"},
        *[
            {**GEAR_OK, "runes": [rune]}
            for rune in (
                {"game_id": "b" * 32},
                {"entry_type": "weapons", "entry_id": "u"},
                {"game_id": "b" * 32, "entry_type": "weapons", "level": 2},
                {"game_id": "b" * 32, "entry_type": "spells"},
                {"game_id": "not-an-id", "entry_type": "equipment"},
            )
        ],
        *[
            {**GEAR_OK, "ammunition": [ammo]}
            for ammo in (
                {"name": "a"},
                {"name": "a", "qty": 0},
                {"name": "a", "qty": 1, "game_id": "b" * 32},
                {"name": "a", "qty": 1, "entry_id": "u"},
                {"name": "a", "qty": 1, "kind": "x"},
                {"name": "a", "qty": 1, "pending": "rune"},
                {"name": "a", "qty": 1, "game_id": "not-an-id", "entry_type": "weapons"},
                {"name": "a", "qty": 1, "game_id": "b" * 32, "entry_type": "spells"},
            )
        ],
    ],
)
def test_the_schema_refuses_partial_or_mixed_gear(item):
    with open(SCHEMA) as fp:
        definitions = json.load(fp)["definitions"]
    validator = Draft7Validator({"$ref": "#/definitions/item", "definitions": definitions})
    printed = {"type": "stat_block_section", "subtype": "item"}
    assert not list(validator.iter_errors({**printed, **GEAR_OK}))
    assert list(validator.iter_errors({**printed, **item}))


def test_write_refuses_a_record_not_in_the_parsers_format(tree):
    data, path, web = tree
    path.write_text(json.dumps(json.loads(path.read_text())))  # one line, not indent=2
    text = path.read_text()
    out = _run("--write", str(data), web, ok=False)
    assert "not in the parsers' format" in out and path.read_text() == text


def test_report_tsv_lists_what_is_not_resolved_and_all_lists_every_entry(tree, tmp_path):
    data, path, web = tree
    tsv, every = tmp_path / "gear.tsv", tmp_path / "all.tsv"
    _run("--report", str(data), web, "monsters", "--tsv", str(tsv), "--all", str(every))
    rows = [line.split("\t") for line in tsv.read_text().splitlines()]
    assert rows[0][-2:] == ["status", "reason"]
    assert [r[3] for r in rows[1:]] == ["cold iron wakizashi", "hip flask of ale"]
    rows = [line.split("\t") for line in every.read_text().splitlines()]
    assert len(rows) == 4
    assert rows[0][-6:] == ["link case", "differs", "attached", "material", "spell", "choices"]
    assert rows[1][7] == "Composite Longbow [composite longbow/legacy]"


def test_report_all_lists_an_entrys_material(tree, tmp_path):
    data, path, web = tree
    creature = json.loads(path.read_text())
    creature["stat_block"]["gear"] = [entry("standard-grade adamantine longsword")]
    path.write_text(ei.dump(creature))
    every = tmp_path / "all.tsv"
    _run("--report", str(data), web, "monsters", "--all", str(every))
    rows = [line.split("\t") for line in every.read_text().splitlines()]
    assert rows[1][-3] == "Adamantine Weapon [adamantine weapon/legacy] standard"


def test_report_all_lists_an_entrys_choices_and_a_runes(tree, tmp_path):
    data, path, web = tree
    creature = json.loads(path.read_text())
    gear_ = [entry("ring of fire resistance"), entry("greater cold-resistant breastplate", ARMOR)]
    creature["stat_block"]["gear"] = gear_
    path.write_text(ei.dump(creature))
    every = tmp_path / "all.tsv"
    _run("--report", str(data), web, "monsters", "--all", str(every))
    rows = [line.split("\t") for line in every.read_text().splitlines()]
    assert rows[1][-1] == "damage_type=fire"
    assert rows[2][10].endswith(" grade 12 damage_type=cold")


def test_report_all_lists_an_entrys_spell(tree, tmp_path):
    data, path, web = tree
    creature = json.loads(path.read_text())
    creature["stat_block"]["gear"] = [entry("wand of fireball", FIREBALL, mods=["5th"])]
    path.write_text(ei.dump(creature))
    every = tmp_path / "all.tsv"
    _run("--report", str(data), web, "monsters", "--all", str(every))
    rows = [line.split("\t") for line in every.read_text().splitlines()]
    assert rows[1][7] == "Magic Wand [magic wand/legacy]"
    assert rows[1][9] == "Magic Wand (5th-Level Spell)"
    assert rows[1][-2] == "Fireball (legacy) [fireball/legacy/119] rank 5"


ARMOR = link("breastplate", "Armor", 10)


@pytest.mark.parametrize(
    "name,links,mods,edition,expect",
    [
        # checked-in aliases, and the after-runes one only after runes
        ("chainmail", [], (), "legacy", {"game_id": "chain mail/legacy"}),
        ("battleaxes", [], (), "legacy", {"game_id": "battle axe/legacy"}),
        # a scroll or wand with a record of its own is that record, not a spell
        ("wand of widening", [], (), "legacy", {"game_id": "wand of widening/legacy"}),
        # a curly apostrophe in the print is the record's straight one
        ("alchemist\u2019s toolkit", [], (), "legacy", {"game_id": "alchemist's toolkit/legacy"}),
        ("+1 hide", [], (), "legacy", {"game_id": "hide armor/legacy"}),
        ("hide", [], (), "legacy", None),
        # a link to the other edition's record, printed by its alias: the link stands
        (
            "chainmail",
            [link("chainmail", "Armor", 600)],
            (),
            "remastered",
            {"game_id": "chain mail/legacy"},
        ),
        # the record's own name: "the", plural "s"/"es", "X(s) of Y"
        (
            "deck of destiny",
            [link("deck", "Equipment", 610)],
            (),
            "legacy",
            {"game_id": "the deck of destiny/legacy"},
        ),
        ("the deck of destiny", [], (), "legacy", {"game_id": "the deck of destiny/legacy"}),
        ("deck of destiny", [], (), "legacy", {"game_id": "the deck of destiny/legacy"}),
        # a grade after "type"
        (
            "bracers of armor type ii",
            [link("bracers of armor", "Equipment", 621)],
            (),
            "legacy",
            {"variant": "Bracers of Armor II"},
        ),
        # a longer record name around the link's own name wins over the link
        (
            "composite longbow",
            [link("longbow", "Weapons", 620)],
            (),
            "legacy",
            {"game_id": "composite longbow/legacy"},
        ),
        # a kind word after something before the name is not dropped
        (
            "cold iron dart poison",
            [link("silver", "Equipment", 617), link("dart", "Weapons", 4)],
            (),
            "legacy",
            "pending",
        ),
        ("torches", [link("torch", "Equipment", 612)], (), "legacy", {"game_id": "torch/legacy"}),
        (
            "elixirs of life",
            [link("elixir", "Equipment", 611)],
            (),
            "legacy",
            {"game_id": "elixir of life/legacy"},
        ),
        ("darts", [], (), "legacy", {"game_id": "dart/legacy"}),
        # a rune or material by name is not an item
        ("cold iron", [], (), "legacy", None),
        # kind words only with nothing before the name; keys only on manacles
        (
            "jade cat talisman",
            [link("jade cat", "Equipment", 613)],
            (),
            "legacy",
            {"game_id": "jade cat/legacy"},
        ),
        ("+1 jade cat talisman", [link("jade cat", "Equipment", 613)], (), "legacy", "pending"),
        (
            "simple manacles with keys",
            [link("manacles", "Equipment", 615)],
            (),
            "legacy",
            {"game_id": "manacles/legacy", "variant": "Manacles (Simple)"},
        ),
        (
            "ring of fire resistance",
            [link("ring", "Equipment", 618)],
            (),
            "legacy",
            {"game_id": "ring of energy resistance/legacy", "choices": {"damage_type": "fire"}},
        ),
        # runes: an energy written in, a host by name, the rune link's edition
        (
            "greater fire resistant breastplate",
            [ARMOR],
            (),
            "legacy",
            {
                "game_id": "breastplate/legacy",
                "runes": [{"game_id": "energy-resistant/legacy", "grade": 12, "choices": FIRE}],
            },
        ),
        (
            "greater fire-resistant breastplate",
            [ARMOR],
            (),
            "legacy",
            {"runes": [{"game_id": "energy-resistant/legacy", "grade": 12, "choices": FIRE}]},
        ),
        (
            "+1 handwraps of mighty blows",
            [link("handwraps", "Equipment", 609)],
            (),
            "legacy",
            {
                "game_id": "handwraps of mighty blows/legacy",
                "runes": [{"game_id": "weapon potency/legacy", "grade": 2}],
            },
        ),
        (
            "+1 striking longsword",
            [STRIKING, link("longsword", "Weapons", 386)],
            (),
            "remastered",
            {
                "game_id": "longsword/remastered",
                "runes": [
                    {"game_id": "weapon potency/legacy", "grade": 2},
                    {"game_id": "striking/legacy", "grade": 4},
                ],
            },
        ),
        (
            "staff of fire",
            [link("staff of fire", "Equipment", 356)],
            (),
            "legacy",
            {"game_id": "staff of fire/legacy", "variant": "Staff of Fire"},
        ),
        # ammunition: a checked-in word, an exact record name, both separators
        (
            "sling",
            [link("sling", "Weapons", 603)],
            ("10 sling bullets",),
            "legacy",
            {
                "game_id": "sling/legacy",
                "ammunition": [
                    {"name": "sling bullets", "qty": 10, "game_id": "sling bullets/legacy"}
                ],
            },
        ),
        (
            "crossbow",
            [link("crossbow", "Weapons", 608)],
            ("10 bolts",),
            "legacy",
            {
                "game_id": "crossbow/legacy",
                "ammunition": [{"name": "bolts", "qty": 10, "game_id": "bolts/legacy"}],
            },
        ),
        (
            "composite longbow",
            [LONGBOW],
            ("20 arrows, 5 signal arrows",),
            "legacy",
            {
                "game_id": "composite longbow/legacy",
                "ammunition": [
                    {"name": "arrows", "qty": 20, "game_id": "arrows/legacy"},
                    {"name": "signal arrows", "qty": 5, "pending": "ammunition"},
                ],
            },
        ),
        ("composite longbow", [LONGBOW], ("20 arrows and some bolts",), "legacy", "pending"),
        # a generic word the weapon's own ammunition link names, with no record of its own
        (
            "blowgun",
            [link("blowgun", "Weapons", 625)],
            ("10 darts",),
            "legacy",
            {"ammunition": [{"name": "darts", "qty": 10, "game_id": "blowgun darts/legacy"}]},
        ),
        # the weapon's own link stands over the same-named record in the creature's edition
        (
            "composite longbow",
            [LONGBOW],
            ("20 arrows",),
            "remastered",
            {"ammunition": [{"name": "arrows", "qty": 20, "game_id": "arrows/legacy"}]},
        ),
        # "with" before a count, and a count with words after it
        (
            "composite longbow",
            [LONGBOW],
            ("with 20 arrows",),
            "legacy",
            {"ammunition": [{"name": "arrows", "qty": 20, "game_id": "arrows/legacy"}]},
        ),
        ("dart", [link("dart", "Weapons", 4)], ("×5 with blightburn resin",), "legacy", {"qty": 5}),
        ("composite longbow", [LONGBOW], ("20 arrows", "10 arrows"), "legacy", "pending"),
        # "<weapon> with N <ammunition>" in the name
        (
            "crossbow with 10 bolts",
            [link("crossbow", "Weapons", 608)],
            (),
            "legacy",
            {"ammunition": [{"name": "bolts", "qty": 10, "game_id": "bolts/legacy"}]},
        ),
        (
            "blowgun with 10 darts",
            [link("blowgun", "Weapons", 625)],
            (),
            "legacy",
            {"ammunition": [{"name": "darts", "qty": 10, "game_id": "blowgun darts/legacy"}]},
        ),
        (
            "sling with 20 bullets",
            [link("sling", "Weapons", 603)],
            (),
            "legacy",
            {"ammunition": [{"name": "bullets", "qty": 20, "game_id": "sling bullets/legacy"}]},
        ),
        # a checked-in ammunition name with no generic word in it
        (
            "sling",
            [link("sling", "Weapons", 603)],
            ("3 explosive ammunition",),
            "legacy",
            {
                "ammunition": [
                    {
                        "name": "explosive ammunition",
                        "qty": 3,
                        "game_id": "explosive ammunition/legacy",
                    }
                ]
            },
        ),
        # the record's longest printed form wins: "the deck of destiny", not "deck of destiny"
        (
            "the deck of destiny",
            [link("the deck of destiny", "Equipment", 610)],
            (),
            "legacy",
            {"game_id": "the deck of destiny/legacy"},
        ),
        # a wand of a spell is Magic Wand, as a scroll is Scroll
        ("wand of fireball", [], (), "legacy", {"game_id": "magic wand/legacy"}),
        # "of <deity>" is dropped only after an item whose deity is the owner's choice
        ("torch of gyronna", [link("torch", "Equipment", 612)], (), "legacy", "pending"),
        # a checked-in ammunition name counts on an item that takes no ammunition
        (
            "dart",
            [link("dart", "Weapons", 4)],
            ("10 sling bullets",),
            "legacy",
            {
                "ammunition": [
                    {"name": "sling bullets", "qty": 10, "game_id": "sling bullets/legacy"}
                ]
            },
        ),
        # a generic word that is neither a record's name nor in the weapon's own ammunition
        (
            "composite longbow",
            [LONGBOW],
            ("20 darts, 10 rounds",),
            "legacy",
            {
                "ammunition": [
                    {"name": "darts", "qty": 20, "pending": "ammunition"},
                    {"name": "rounds", "qty": 10, "pending": "ammunition"},
                ]
            },
        ),
        # a generic word naming another record than the weapon's own ammunition
        (
            "composite longbow",
            [LONGBOW],
            ("5 bolts",),
            "legacy",
            {"ammunition": [{"name": "bolts", "qty": 5, "game_id": "bolts/legacy"}]},
        ),
        (
            "composite longbow",
            [LONGBOW],
            ("20 arrows, 2 of which are poisoned",),
            "legacy",
            {"game_id": "composite longbow/legacy"},
        ),
        # a precious-material link is not a second base link
        (
            "cold iron dart",
            [link("cold iron", "Equipment", 500), link("dart", "Weapons", 4)],
            (),
            "legacy",
            {"pending": "material"},
        ),
        # a leading number and a bare-number modifier
        ("2 darts", [link("dart", "Weapons", 4)], ("4",), "legacy", "pending"),
        # no armor potency record in this edition
        ("+1 chain mail", [link("chain mail", "Armor", 601)], (), "remastered", "pending"),
    ],
)
def test_printed_shapes(resolver, name, links, mods, edition, expect):
    fields, status, reason = resolver.resolve(entry(name, *links, mods=mods), edition)
    if expect is None:
        assert status == "unresolved", (fields, reason)
    elif expect == "pending":
        assert status == "pending:link", (fields, reason)
    else:
        assert {k: v for k, v in fields.items() if k in expect} == expect, (fields, status, reason)


def test_a_split_half_with_an_item_link_is_not_pending(resolver):
    e = entry("000 gp", link("dart", "Weapons", 4))
    assert resolver.resolve(e, "legacy", split=True) == ({}, "unresolved", "bad comma split")


def test_grade_words_before_the_name():
    potion = _item(
        "Healing Potion", "Equipment", 1, "legacy", variants=[("Lesser Healing Potion", 3)]
    )
    assert Item("x", potion).grades() == {"lesser": "Lesser Healing Potion"}


def _tree(tmp_path, records):
    for sub in ("armor", "deities", "equipment", "rituals", "shields", "spells", "weapons"):
        os.makedirs(tmp_path / sub, exist_ok=True)
    for path, record in records:
        os.makedirs(tmp_path / os.path.dirname(path), exist_ok=True)
        (tmp_path / path).write_text(json.dumps(record))
    return str(tmp_path)


def test_two_copies_of_one_aonid_must_agree(tmp_path):
    dart = _item("Dart", "Weapons", 4, "legacy")
    other = {**dart, "game-id": "another"}
    data = _tree(tmp_path, [("weapons/a/dart.json", dart), ("weapons/b/dart.json", other)])
    with pytest.raises(AssertionError, match="differs"):
        Items(data)


def test_two_records_of_one_name_name_neither(tmp_path):
    data = _tree(
        tmp_path,
        [
            ("weapons/a/dart.json", _item("Dart", "Weapons", 4, "legacy")),
            ("weapons/b/dart.json", {**_item("Dart", "Weapons", 5, "legacy"), "game-id": "d2"}),
        ],
    )
    assert Items(data).named("dart", "legacy") is None


def test_two_runes_printed_alike_stop_the_run(tmp_path):
    a = _item("Striking", "Equipment", 1, "legacy", "Runes", rune="weapon")
    b = {**_item("Striking", "Equipment", 2, "legacy", "Runes", rune="weapon"), "game-id": "s2"}
    data = _tree(tmp_path, [("equipment/a/s.json", a), ("equipment/b/s.json", b)])
    with pytest.raises(AssertionError, match="both print as 'striking'"):
        Resolver(Items(data))


def test_a_tree_with_no_deities_stops_the_run(tmp_path):
    for sub in ("armor", "equipment", "shields", "weapons"):
        os.makedirs(tmp_path / sub)
    with pytest.raises(AssertionError, match="deities"):
        Items(str(tmp_path))


def test_a_deity_printed_with_a_curly_apostrophe_is_a_deity(tmp_path):
    deity = _item("Il\u2019surrish (The Deep-Voiced)", "Deities", 901, "legacy")
    data = _tree(tmp_path, [("deities/a/il.json", deity)])
    assert Items(data).deities == {"il'surrish"}


def test_an_object_with_entry_type_and_no_game_id_is_not_a_link():
    assert ei._link({"entry_type": "weapons"}, "x") is None


def test_report_sections_on_both_sides(tree, tmp_path):
    data, path, web = tree
    gear_ = [
        entry("belt worth 3"),
        entry("000 gp"),
        entry("+1 striking dart", STRIKING, link("longsword", "Weapons", 5)),
        entry("bola", link("bola", "Weapons", 92)),
        entry("notched dart", link("dart", "Weapons", 4)),
        entry("composite longbow", LONGBOW, mods=["20 arrows, 2 of which are coated"]),
    ]
    corpus = {"name": "Book Archer", "game-id": "e" * 32, "edition": "legacy", "corpus": {}}
    corpus |= {"schema_version": 1.4, "stat_block": {"gear": gear_}}
    (path.parent / "book_archer.json").write_text(ei.dump(corpus))
    tsv, every = tmp_path / "gear.tsv", tmp_path / "all.tsv"
    out = _run("--report", str(data), web, "--tsv", str(tsv), "--all", str(every))
    assert "== corpus: 6 entries" in out and "== aon: 3 entries" in out
    for line in ("1  ammunition game_id", "1  unresolved no link", "2  unresolved bad comma split"):
        assert f"      {line}\n" in out, line
    assert (
        "wrong link | +1 striking dart | striking; longsword | Longsword -> Dart | resolved" in out
    )
    assert "Weapons 92: Bola L0 5 sp -> Bola" in out
    assert "      1  notched" in out  # the remainders
    rows = {r.split("\t")[3]: r.split("\t") for r in tsv.read_text().splitlines()[1:]}
    assert rows["composite longbow"][2] == "corpus" and rows["composite longbow"][7].startswith(
        "coated"
    )
    assert rows["notched dart"][6:] == ["pending:link", "remainder: notched"]
    every = {r.split("\t")[3]: r.split("\t") for r in every.read_text().splitlines()[1:]}
    bow = every["+1 striking composite longbow"]
    assert (
        bow[10]
        == "Weapon Potency [weapon potency/legacy] grade 2; Striking [striking/legacy] grade 4"
    )
    assert bow[11] == "20 arrows = Arrows [arrows/legacy]"
    assert bow[5] == "Equipment 280; Weapons 74"
    assert every["+1 striking dart"][13] == "wrong link: Longsword -> Dart"


def test_an_unknown_type_is_refused(tree):
    data, path, web = tree
    assert "invalid choice" in _run("--report", str(data), web, "hazards", ok=False)


def test_the_records_own_name_is_found_whole_and_without_the():
    deck = Item("x", _item("The Deck of Destiny", "Equipment", 610, "legacy"))
    assert Resolver._own_name(deck, "deck of destiny") == ("", "")
    dart = Item("x", _item("Dart", "Weapons", 4, "legacy"))
    assert Resolver._own_name(dart, "bigdart") is None


def test_a_coated_share_is_noted_not_ammunition(resolver):
    e = entry("composite longbow", LONGBOW, mods=["20 arrows, 2 of which are poisoned"])
    assert resolver.resolve(e, "legacy")[2] == "coated share: 20 arrows, 2 of which are poisoned"


def test_reprint_copies_of_one_record_still_name_it(tmp_path):
    dart = _item("Dart", "Weapons", 4, "legacy")
    data = _tree(tmp_path, [("weapons/a/dart.json", dart), ("weapons/b/dart.json", dart)])
    assert Items(data).named("dart", "legacy").path == "weapons/a/dart.json"


def test_two_records_of_one_name_resolve_neither_by_name_nor_by_old_link(tmp_path, resolver):
    data = _tree(
        tmp_path,
        [
            ("weapons/a/bola.json", _item("Bola", "Weapons", 400, "legacy")),
            ("weapons/b/bola.json", {**_item("Bola", "Weapons", 401, "legacy"), "game-id": "b2"}),
        ],
    )
    two = Resolver(Items(data), resolver.web_dir)
    assert two.resolve(entry("bola"), "legacy", corpus=True)[1] == "pending:link"
    assert two.resolve(entry("bola", link("bola", "Weapons", 92)), "legacy")[1] == "pending:link"


def test_records_are_read_from_a_path_with_glob_characters(tree, tmp_path):
    data, path, web = tree
    odd = tmp_path / "d[x]"
    os.rename(data, odd)
    assert "== aon: 3 entries" in _run("--report", str(odd), web)


def test_fields_are_the_gear_fields_the_schema_adds_but_entry_id():
    with open(SCHEMA) as fp:
        item = json.load(fp)["definitions"]["item"]
    printed = {"type", "subtype", "name", "links", "modifiers"}  # the item before gear
    assert set(FIELDS) == set(item["properties"]) - printed - {"entry_id"}


def test_a_grade_inside_a_longer_grade_is_not_ambiguous(tmp_path):
    variants = [("Elixir (Greater)", 10), ("Elixir (Greater True)", 18)]
    elixir = _item("Elixir", "Equipment", 1, "legacy", variants=variants)
    data = _tree(tmp_path, [("equipment/a/elixir.json", elixir)])
    e = entry("greater true elixir", link("elixir", "Equipment", 1))
    fields, status, reason = Resolver(Items(data)).resolve(e, "legacy")
    assert (status, fields.get("variant")) == ("resolved", "Elixir (Greater True)"), reason


def test_old_page_unescapes_the_title(tmp_path):
    os.makedirs(tmp_path / "Equipment")
    (tmp_path / "Equipment" / "Equipment.aspx.ID_7.html").write_text(
        "<title>Thieves&#39; Toolkit - Equipment</title>"
    )
    assert old_page(str(tmp_path), "Equipment", 7)["name"] == "Thieves' Toolkit"


def test_a_web_dir_that_is_not_there_is_refused(tree):
    data, path, web = tree
    assert "WEB_DIR is not a directory" in _run("--report", str(data), web + "-typo", ok=False)


def test_words_after_a_count_are_noted(resolver):
    e = entry("dart", link("dart", "Weapons", 4), mods=["×5 with blightburn resin"])
    assert resolver.resolve(e, "legacy")[2] == "not read: with blightburn resin"


def test_a_type_reads_only_its_own_tree(tree):
    data, path, web = tree
    assert "== aon: 3 entries" in _run("--report", str(data), web, "monsters")
    assert "== aon: 3 entries" not in _run("--report", str(data), web, "npcs")


def test_old_page_takes_the_first_source(tmp_path):
    os.makedirs(tmp_path / "Weapons")
    (tmp_path / "Weapons" / "Weapons.aspx.ID_7.html").write_text(
        "<title>Gaff - Weapons</title><b>Source</b> <a href='x'>GM pg. 1</a>"
        "<b>Source</b> <a href='y'>Lost Book pg. 2</a>"
    )
    assert old_page(str(tmp_path), "Weapons", 7)["path"] == "weapons/gm/gaff.json"


def test_a_specific_weapon_takes_its_base_weapons_ammunition(resolver):
    """mff6: a specific magic weapon prints only its base weapon, and no weapon modes."""
    e = entry("oathbow", link("oathbow", "Equipment", 631), mods=["20 arrows"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, reason) == ("resolved", "")
    assert [(a["qty"], a.get("game_id")) for a in fields["ammunition"]] == [(20, "arrows/legacy")]


def test_a_weapon_with_several_base_weapons_notes_a_printed_count(resolver):
    e = entry("twin bow", link("twin bow", "Equipment", 632), mods=["20 arrows"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, reason) == ("resolved", "ammunition on an item that takes none: 20 arrows")
    assert "ammunition" not in fields


@pytest.mark.parametrize(
    "name,aonid,printed,expected",
    [
        # the base's own ammunition record, not only the ranged flag
        ("redeemer's pistol", 636, "10 rounds", "firearm ammunition (10 rounds)/legacy"),
        # a ranged base that names no ammunition: pending, not "takes none"
        ("hex blaster", 637, "10 rounds", None),
        # the weapon's own modes win over its base weapon's
        ("dart bow", 638, "10 darts", "blowgun darts/legacy"),
    ],
)
def test_a_specific_weapon_reads_ammunition_through_its_base(
    resolver, name, aonid, printed, expected
):
    e = entry(name, link(name, "Equipment", aonid), mods=[printed])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, reason) == ("resolved", "")
    [ammo] = fields["ammunition"]
    assert ammo.get("game_id") == expected
    assert ammo.get("pending") == (None if expected else "ammunition")


def test_a_reprint_copy_of_a_specific_weapon_takes_its_base_weapon_too(tmp_path):
    bow = _item("Composite Longbow", "Weapons", 74, "legacy", ammo=83)
    oathbow = _specific("Oathbow", 631, 74)
    paths = ["equipment/a/oathbow.json", "equipment/b/oathbow.json"]
    data = _tree(tmp_path, [("weapons/a/bow.json", bow), *((p, oathbow) for p in paths)])
    items = Items(data)
    assert [items.by_path[p].ammo for p in paths] == [[("Weapons", 83)]] * 2


# --- PFSRD2-Parser-jnvc: the PM's readings of the pending "link" entries ---


def test_a_listed_non_item_is_unmarked_on_a_corpus_record_too(resolver):
    """A NOT_ITEMS entry is never pending, on a corpus record too."""
    assert resolver.resolve(entry("journal"), "legacy", corpus=True) == (
        {},
        "unresolved",
        "not an item",
    )


def test_valuables_are_never_an_item_even_with_an_item_link(resolver):
    """G1: "hourglass worth 10 gp" prints a value the record's 3 gp contradicts."""
    e = entry("hourglass worth 10 gp", link("hourglass", "Equipment", 716))
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "valuables")
    e = entry("hourglass", link("hourglass", "Equipment", 716), mods=["worth 10 gp"])
    assert resolver.resolve(e, "legacy")[1] == "unresolved"
    # print's value is the record's price: it is the item
    e = entry("hourglass worth 3 gp", link("hourglass", "Equipment", 716))
    assert resolver.resolve(e, "legacy")[0] == {"game_id": "hourglass/legacy", "qty": 1}


def test_a_rewrite_reads_the_print_as_the_pm_read_it(resolver):
    """'sack with 5 rocks': the rocks are not items, and get no piece of their own."""
    fields, status, _ = resolver.resolve(entry("sack with 5 rocks"), "legacy")
    assert (fields, status) == ({"game_id": "sack/legacy", "qty": 1}, "resolved")


def test_a_rewrite_never_answers_for_a_printed_stand_in(resolver):
    """'shovel (functions as pick)' is not the Tool the bare 'shovel' rewrites to (PM)."""
    assert resolver.resolve(entry("shovel"), "legacy")[0] == {
        "game_id": "tool/legacy",
        "qty": 1,
        "variant": "Tool (Long)",
    }
    fields = resolver.resolve(entry("shovel", mods=["functions as pick"]), "legacy")[0]
    assert fields == {"game_id": "pick/legacy", "qty": 1, "differs": ["stand_in"]}


def test_a_count_in_a_rewrite_is_the_qty(resolver):
    """'100 feet of erinys-hair rope' is two 50-foot ropes (Rope, qty 2)."""
    fields = resolver.resolve(entry("100 feet of erinys-hair rope"), "legacy")[0]
    assert fields.get("qty") == 2


def test_an_alias_takes_the_record_of_the_creatures_edition(resolver):
    """Alchemist's Tools were renamed Alchemist's Toolkit in the remaster."""
    assert resolver.resolve(entry("alchemical tools"), "remastered")[0] == {
        "game_id": "alchemist's toolkit/remastered",
        "qty": 1,
    }


def test_a_remastered_only_item_on_a_legacy_creature(resolver):
    """G5: war razor, printed on a legacy creature; only the remaster has a record."""
    assert resolver.resolve(entry("war razor"), "legacy")[0] == {
        "game_id": "war razor/remastered",
        "qty": 1,
    }
    assert resolver.resolve(entry("war razor"), "legacy")[1] == "resolved"
    # its own edition's record comes first: a remastered creature never looks to legacy
    # (Interrogator's "+1 war razor")
    assert resolver.resolve(entry("war razor"), "remastered")[:2] == (
        {"game_id": "war razor/remastered", "qty": 1},
        "resolved",
    )


def test_a_resistance_item_printed_with_its_energy(resolver):
    assert resolver.resolve(entry("lesser potion of fire resistance"), "legacy")[0] == {
        "game_id": "potion of resistance/legacy",
        "qty": 1,
        "variant": "Potion of Resistance (Lesser)",
        "choices": FIRE,
    }


def test_a_deity_printed_with_no_link(resolver):
    """'religious symbol of angazhan' on a corpus record: the deity is the owner's choice."""
    fields, status, _ = resolver.resolve(
        entry("silver religious symbol of Angazhan"), "legacy", corpus=True
    )
    assert (status, fields["variant"]) == ("resolved", "Religious Symbol (Silver)")


def test_a_chunk_of_raw_material(resolver):
    assert resolver.resolve(entry("chunk of silver"), "legacy")[0] == {
        "game_id": "silver/legacy",
        "qty": 1,
        "variant": "Silver Chunk",
    }


def test_the_printed_name_of_one_of_the_records_variants(resolver):
    e = entry("emerald fulcrum lens", link("emerald fulcrum lens", "Equipment", 706))
    assert resolver.resolve(e, "legacy")[0] == {
        "game_id": "fulcrum lenses/legacy",
        "qty": 1,
        "variant": "Emerald Fulcrum Lens",
    }


def test_the_grade_word_next_to_the_item_is_its_grade(resolver):
    """'+2 greater striking major staff of fire': greater is the rune's, major the staff's."""
    fields, status, _ = resolver.resolve(entry("+2 greater striking major staff of fire"), "legacy")
    assert status == "resolved"
    assert fields["variant"] == "Staff of Fire (Major)"
    assert fields["runes"] == [
        {"game_id": "weapon potency/legacy", "grade": 10},
        {"game_id": "striking/legacy", "grade": 12},
    ]


@pytest.mark.parametrize("grade", ["greater", "major"])
def test_the_grade_word_next_to_the_item_wins_only_among_prefix_words(resolver, grade):
    """A grade word printed in a modifier as well: two places name a grade, so we stop."""
    e = entry("+2 greater striking major staff of fire", mods=[grade])
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "ambiguous grade: greater, major")


def test_armor_printed_after_an_armor_records_name(resolver):
    e = entry("mantis shell armor", link("mantis shell", "Armor", 707))
    assert resolver.resolve(e, "remastered")[0] == {"game_id": "mantis shell/remastered", "qty": 1}


@pytest.mark.parametrize(
    "e",
    [
        entry("chain armor", link("chain", "Equipment", 713)),  # "armor" only after Armor
        # a variant's exact name, with a modifier still to read
        entry("emerald fulcrum lens", link("fulcrum lenses", "Equipment", 706), mods=["2 doses"]),
    ],
)
def test_words_after_a_name_that_are_not_read_leave_it_unresolved(resolver, e):
    assert resolver.resolve(e, "legacy")[1] == "pending:link"


def test_a_grade_the_record_lacks_gives_no_variant(resolver):
    """G2: 'sterling thieves' toolkit' is the toolkit, not its base variant."""
    assert resolver.resolve(entry("sterling thieves' toolkit"), "remastered")[0] == {
        "game_id": "thieves' toolkit/remastered",
        "qty": 1,
    }
    # where the record has the grade, it is still read
    assert resolver.resolve(entry("standard astrolabe"), "legacy")[0]["variant"] == (
        "Astrolabe (Standard)"
    )
    fields, status, _ = resolver.resolve(entry("standard astrolabe"), "remastered")
    assert (status, fields) == ("resolved", {"game_id": "astrolabe/remastered", "qty": 1})


def test_a_material_with_no_record_for_the_item_leaves_it_pending(resolver):
    """'+1 cold iron breastplate': no Cold Iron Armor record here, so no game_id and
    pending "material" (521-Architect, ow0r 2026-12-30)."""
    e = entry("+1 cold iron breastplate")
    assert resolver.resolve(e, "legacy") == ({"pending": "material"}, "pending:material", "")


def test_a_precious_material_item_is_its_own_record_with_its_grade(resolver):
    """'elven chain' is the Elven Chain record, not Chain: its grades are its variants, so
    it needs no material field (PM, jnvc 2026-12-29)."""
    e = entry("+1 standard-grade elven chain", link("chain", "Equipment", 713))
    fields, status, _ = resolver.resolve(e, "legacy")
    assert status == "resolved"
    assert (fields["game_id"], fields["variant"]) == (
        "elven chain/legacy",
        "Elven Chain (Standard-Grade)",
    )
    # a raw material printed alone is still no item
    assert resolver.resolve(entry("silver"), "legacy")[1] == "unresolved"


def test_a_shield_grade_from_its_printed_durability(resolver):
    """G4: Hardness 5, HP 20, BT 10 on a 'duskwood shield' is the standard-grade shield
    (the tower shield has the same numbers but is not what print names)."""
    e = entry("duskwood shield", mods=["Hardness 5", "HP 20", "BT 10"])
    assert resolver.resolve(e, "remastered")[0]["variant"] == "Duskwood Shield (Standard-Grade)"
    e = entry("duskwood shield", mods=["Hardness 6", "HP 20", "BT 10"])
    assert "variant" not in resolver.resolve(e, "remastered")[0]


def test_a_shield_that_prints_only_its_hardness_has_no_durability(resolver):
    assert gear._durability(["Hardness 5"]) is None
    e = entry("duskwood shield", mods=["Hardness 5"])
    assert "variant" not in resolver.resolve(e, "remastered")[0]


def test_a_precious_material_shield_takes_shield_runes():
    """A Shields-category Equipment record ("silver shield") hosts shield runes."""
    assert Item("x", _item("Silver Shield", "Equipment", 9, "legacy", "Shields")).host == "shield"


LENSES = link("fulcrum lenses", "Equipment", 706)


@pytest.mark.parametrize(
    "e",
    [
        entry("broken emerald fulcrum lens", LENSES),
        entry("emerald fulcrum lens", LENSES, mods=["broken"]),
        entry("emerald fulcrum lens", LENSES, mods=["Broken"]),
        entry("broken emerald fulcrum lens", LENSES, mods=["broken"]),  # said twice: once
        entry("broken chunk of silver"),
        entry("broken chunk of silver", mods=["broken"]),
    ],
)
def test_a_variant_name_or_a_chunk_keeps_broken(resolver, e):
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields["differs"]) == ("resolved", ["broken"])


def test_a_chunks_count_modifier_is_read(resolver):
    fields = resolver.resolve(entry("chunk of silver", mods=["2"]), "legacy")[0]
    assert (fields["variant"], fields["qty"]) == ("Silver Chunk", 2)


def test_a_count_on_a_variant_name_or_a_chunk(resolver):
    lens = entry("2 emerald fulcrum lens", link("fulcrum lenses", "Equipment", 706))
    assert resolver.resolve(lens, "legacy")[0]["qty"] == 2
    assert resolver.resolve(entry("2 chunk of silver"), "legacy")[0] == {
        "game_id": "silver/legacy",
        "qty": 2,
        "variant": "Silver Chunk",
    }


def test_a_shield_rune(resolver):
    fields = resolver.resolve(entry("supreme reinforcing steel shield"), "remastered")[0]
    assert fields["runes"] == [{"game_id": "reinforcing rune/remastered", "grade": 19}]


def test_runes_on_one_printed_entry_only(resolver):
    """Thiarvo's rod of wonder takes fundamental runes; the record is no rune host."""
    fields, status, _ = resolver.resolve(entry("+1 striking rod of wonder"), "legacy")
    assert status == "resolved" and len(fields["runes"]) == 2
    assert resolver.resolve(entry("+1 rod of wonder"), "legacy")[1] == "unresolved"


def test_lightning_resistant_is_the_energy_resistant_rune(resolver):
    fields = resolver.resolve(entry("+1 lightning-resistant leather armor"), "legacy")[0]
    assert fields["runes"][1] == {
        "game_id": "energy-resistant/legacy",
        "grade": 8,
        "choices": {"damage_type": "electricity"},  # the rune's own word
    }


def test_mantis_keepers_verdant_scythe_is_a_scythe(resolver):
    """PZO14002: "a special verdant weapon" grown from a seed. The scythe is the item and
    "verdant" its description, for this printed name only (PM, jnvc 2026-12-29)."""
    name = "+2 greater striking greater corrosive greater thundering verdant scythe"
    fields, status, _ = resolver.resolve(entry(name), "legacy")
    assert status == "resolved"
    assert fields["game_id"] == "scythe/legacy"
    assert [r["game_id"] for r in fields["runes"]] == [
        "weapon potency/legacy",
        "striking/legacy",
        "corrosive/legacy",
        "thundering/legacy",
    ]
    # "verdant" is not dropped anywhere else
    assert resolver.resolve(entry("verdant scythe"), "legacy")[1] == "unresolved"
    assert (
        resolver.resolve(entry("verdant staff"), "legacy")[0]["game_id"] == "verdant staff/legacy"
    )


# --- PFSRD2-Parser-jnvc fields: stand_in, differs, attached ---


def test_its_own_record_beats_what_it_works_as(resolver):
    """The exact printed name names a record: that record, no flag."""
    e = entry("crowbar", link("crowbar", "Equipment", 732), mods=["functions as a pick"])
    assert resolver.resolve(e, "legacy") == (
        {"game_id": "crowbar/legacy", "qty": 1},
        "resolved",
        "",
    )


def test_an_alias_or_description_word_does_not_beat_what_it_works_as(resolver):
    """Only the exact printed name or OWN_RECORDS comes first (PM, jnvc 2026-12-29)."""
    e = entry("lute", mods=["functions as a club"])  # ALIASES: lute -> Musical Instrument
    assert resolver.resolve(e, "legacy")[0]["game_id"] == "club/legacy"
    e = entry("battered crowbar", mods=["functions as a pick"])
    assert resolver.resolve(e, "legacy")[0] == {
        "game_id": "pick/legacy",
        "qty": 1,
        "differs": ["stand_in"],
    }


def test_own_records_by_ruling(resolver):
    """Harrow cards are the Harrow Deck, one deck of 53 cards; Teacher's cane is Basic Cane."""
    e = entry("harrow cards", mods=["53; function as darts"])
    assert resolver.resolve(e, "legacy")[0] == {"game_id": "harrow deck/legacy", "qty": 1}
    e = entry("cane", mods=["functions as staff"])
    assert resolver.resolve(e, "legacy")[0] == {"game_id": "basic cane/legacy", "qty": 1}


def test_a_stand_in_with_runes_printed_on_what_it_works_as(resolver):
    e = entry("lantern staff", mods=["as *+1 striking staff*"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert status == "resolved" and fields["differs"] == ["stand_in"]
    assert fields["game_id"] == "staff/legacy"
    assert [r["game_id"] for r in fields["runes"]] == ["weapon potency/legacy", "striking/legacy"]


def test_a_stand_in_with_runes_printed_on_its_own_name(resolver):
    """'+1 striking jambiya, functions as a dagger': print puts the runes on that piece."""
    e = entry("+1 striking jambiya", STRIKING, mods=["functions as a dart"])
    fields = resolver.resolve(e, "legacy")[0]
    assert fields["game_id"] == "dart/legacy" and len(fields["runes"]) == 2
    # a rune word that is no +N is part of the name: "shadow scissors"
    assert resolver._carried("striking scissors") == ""
    assert resolver._carried("broken striking scissors") == "broken"


def test_runes_printed_on_both_are_read_as_printed(resolver):
    """'+1 notched spoon (as +2 staff)': two potency runes for one item, unresolved, with
    why X was not read and what was printed."""
    e = entry("+1 notched spoon", mods=["as +2 staff"])
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "stand-in unresolved: +1 +2 staff: runes printed twice: +1 notched spoon",
    )


def test_runes_x_prints_again_are_read_once(resolver):
    """'+1 notched spoon (as +1 staff)', the shape of Puntzelken's spoon: X prints the
    stand-in's own +1 again, so X is read alone."""
    e = entry("+1 notched spoon", mods=["as +1 staff"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields["game_id"], fields["differs"]) == (
        "resolved",
        "staff/legacy",
        ["stand_in"],
    )
    assert fields["runes"] == [{"game_id": "weapon potency/legacy", "grade": 2}]
    # X printing only some of the stand-in's runes is not reading them again: the
    # striking rune would be lost, so the entry is not read
    e = entry("+1 striking notched spoon", mods=["as +1 staff"])
    assert resolver.resolve(e, "legacy")[1] == "unresolved"


def test_a_stand_in_with_a_caveat_and_a_count(resolver):
    e = entry("+1 striking cleaver", STRIKING, mods=["functions as mace without the orc trait"])
    assert resolver.resolve(e, "legacy")[0]["game_id"] == "mace/legacy"
    e = entry("spiked rings", mods=["2; as light hammer"])
    assert resolver.resolve(e, "legacy")[0] == {
        "game_id": "light hammer/legacy",
        "qty": 2,
        "differs": ["stand_in"],
    }
    e = entry("+1 striking shovel", mods=["same stats as a pick", "but with the versatile B trait"])
    assert resolver.resolve(e, "legacy")[0]["game_id"] == "pick/legacy"


def test_a_stand_in_by_ruling(resolver):
    """STAND_INS: print names X outside the entry (PZO15214's wooden stake pick)."""
    fields = resolver.resolve(entry("+1 wooden stake pick"), "legacy")[0]
    assert (fields["game_id"], fields["differs"]) == ("light pick/legacy", ["stand_in"])
    assert resolver.resolve(entry("monarch's glaive"), "legacy")[0] == {
        "game_id": "glaive/legacy",
        "qty": 1,
        "differs": ["stand_in"],
    }


def test_a_stand_in_that_does_not_resolve_is_read_as_printed(resolver):
    e = entry("oar", mods=["functions as a paddle"])
    assert resolver.resolve(e, "legacy")[1:] == (
        "unresolved",
        "stand-in unresolved: paddle: no link",
    )


def test_glued_ability_text_waits_for_its_fix(resolver):
    """Kragala's 'Light Blindness drumstick (2; as light hammer)': PFSRD2-Parser-9v2h."""
    e = entry(
        "Light Blindness drumstick",
        link("Light Blindness", "MonsterAbilities", 1),
        mods=["2; as light hammer"],
    )
    assert resolver.resolve(e, "legacy")[1] == "unresolved"


def test_a_listed_non_item_that_works_as_one(resolver, monkeypatch):
    """The Surgeon's bonesaw functions as a temple sword: the stand-in, though a bare bonesaw
    is never an item."""
    monkeypatch.setattr(gear, "NOT_ITEMS", {"bonesaw"})
    assert resolver.resolve(entry("bonesaw"), "legacy")[1:] == ("unresolved", "not an item")
    e = entry("bonesaw", mods=["functions as a mace"])
    assert resolver.resolve(e, "legacy")[0]["game_id"] == "mace/legacy"


@pytest.mark.parametrize(
    "name, mods, game_id, differs",
    [
        ("broken longsword", [], "longsword/legacy", ["broken"]),
        ("rusted breastplate", ["broken"], "breastplate/legacy", ["broken"]),
        ("shoddy breastplate", [], "breastplate/legacy", ["shoddy"]),
        ("Large longsword", [], "longsword/legacy", ["large"]),
        ("infused lesser acid flask", ["2"], "acid flask/legacy", ["temporary"]),
        ("broken shoddy breastplate", [], "breastplate/legacy", ["broken", "shoddy"]),
    ],
)
def test_how_the_printed_item_differs(resolver, name, mods, game_id, differs):
    fields, status, _ = resolver.resolve(entry(name, mods=mods), "legacy")
    assert status == "resolved"
    assert (fields["game_id"], fields["differs"]) == (game_id, differs)


def test_broken_printed_twice_is_one_differs(resolver):
    e = entry("broken longsword", mods=["broken"])
    assert resolver.resolve(e, "legacy")[0]["differs"] == ["broken"]
    # a print that is only the word is no item, and no error
    assert resolver.resolve(entry("broken"), "legacy") == ({}, "unresolved", "no link")


def test_a_capitalised_broken_modifier_is_broken(resolver):
    e = entry("longsword", link("longsword", "Weapons", 5), mods=["Broken"])
    assert resolver.resolve(e, "legacy")[0]["differs"] == ["broken"]


def test_broken_linked_to_the_condition(resolver):
    e = entry("broken longsword", link("broken", "Conditions", 2), link("longsword", "Weapons", 5))
    assert resolver.resolve(e, "legacy")[0]["differs"] == ["broken"]


@pytest.mark.parametrize("printed", ["longsword", "shoddy longsword"])
def test_a_condition_link_other_than_broken_is_kept(resolver, printed):
    """A Conditions link waits unless the print is broken: only a broken print drops its
    Conditions links (the word links to the Broken condition)."""
    e = entry(printed, link("frightened", "Conditions", 9), link("longsword", "Weapons", 5))
    assert resolver.resolve(e, "legacy") == (
        {"pending": "link"},
        "pending:link",
        "link to non-item: Conditions",
    )


def test_a_differs_word_on_no_record_gives_neither_field(resolver):
    """Arboreal Warden's 'large bark shield': no record, so no size either."""
    assert resolver.resolve(entry("large bark shield"), "legacy") == ({}, "unresolved", "no link")
    assert resolver.resolve(entry("infused reagents"), "legacy") == (
        {},
        "unresolved",
        "not an item",
    )


def test_an_attached_piece_takes_its_own_runes(resolver):
    e = entry(
        "wooden shield with +1 striking shield spikes",
        link("wooden shield", "Shields", 735),
        STRIKING,
        link("shield spikes", "Weapons", 733),
        mods=["Hardness 3", "HP 12", "BT 6"],
    )
    fields, status, _ = resolver.resolve(e, "legacy")
    assert status == "resolved" and "runes" not in fields
    assert fields["game_id"] == "wooden shield/legacy"
    piece = fields["attached"][0]
    assert (piece["name"], piece["game_id"]) == (
        "+1 striking shield spikes",
        "shield spikes/legacy",
    )
    assert [r["game_id"] for r in piece["runes"]] == ["weapon potency/legacy", "striking/legacy"]
    e = entry("steel shield with a shield boss")
    assert resolver.resolve(e, "legacy")[0]["attached"] == [
        {"name": "shield boss", "game_id": "shield boss/legacy", "qty": 1}
    ]


def test_an_attached_piece_we_cannot_name_is_pending_on_its_own(resolver):
    """'wayfinder with nexus aeon stone': the main item keeps its game_id."""
    fields, status, _ = resolver.resolve(entry("steel shield with gleaming aeon stone"), "legacy")
    assert status == "resolved" and fields["game_id"] == "steel shield/legacy"
    assert fields["attached"] == [{"name": "gleaming aeon stone", "pending": "link"}]


def test_attached_only_for_the_listed_pieces(resolver):
    """'sack with 5 rocks', 'chain mail with palace insignia': no attached piece (PM)."""
    for name in ("sack with 5 rocks", "chain mail with palace insignia"):
        fields = resolver.resolve(entry(name), "legacy")[0]
        assert "attached" not in fields, name
    # poison is attached to ammunition only
    poison = link("weeping midnight", "Equipment", 736)
    fields = resolver.resolve(entry("arrow with weeping midnight poison", poison), "legacy")[0]
    assert fields["attached"][0]["game_id"] == "weeping midnight/legacy"
    assert (
        "attached" not in resolver.resolve(entry("mace with weeping midnight poison"), "legacy")[0]
    )


def test_an_attached_piece_keeps_the_main_items_link_case(resolver):
    """Both links are wrong: the case reported is the main item's, not the piece's."""
    e = entry(
        "+1 striking dart with shield boss",
        STRIKING,
        link("longsword", "Weapons", 5),
        link("shield boss", "Weapons", 733),
    )
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields["attached"][0]["game_id"]) == ("resolved", "shield boss/legacy")
    assert [i.name for i in resolver.case[1:]] == ["Longsword", "Dart"]


def test_a_shield_pending_a_material_keeps_the_entry_pending(resolver):
    e = entry("cold iron steel shield with shield spikes")
    assert resolver.resolve(e, "remastered") == ({"pending": "material"}, "pending:material", "")


def test_an_unresolved_shield_falls_back_to_the_whole_print(resolver, monkeypatch):
    """The shield's own read is pending "link" on a corpus record: the whole print is read,
    and a listed non-item stays unmarked."""
    monkeypatch.setattr(gear, "NOT_ITEMS", {*gear.NOT_ITEMS, "bark shield with shield spikes"})
    e = entry("bark shield with shield spikes")
    assert resolver.resolve(e, "legacy", corpus=True) == ({}, "unresolved", "not an item")


def test_an_attached_entry_whose_main_item_is_unresolved_is_read_whole(resolver, monkeypatch):
    """'notched spoon' does not read: the whole print is read, and it is a listed non-item."""
    monkeypatch.setattr(gear, "NOT_ITEMS", {*gear.NOT_ITEMS, "notched spoon with shield spikes"})
    e = entry("notched spoon with shield spikes")
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "not an item")


def test_a_valued_stand_in_keeps_its_modifiers_links(resolver):
    """The value comes off the joined modifier; the link on it is still X's ('wrong link')."""
    e = entry("hunting stick", mods=["functions as a dagger; worth 2 sp"])
    e["modifiers"][0]["links"] = [link("dagger", "Weapons", 746)]
    assert resolver.resolve(e, "legacy")[0]["game_id"] == "dagger/legacy"
    assert resolver.case[0] == "wrong link"


def test_an_affixed_piece_is_attached(resolver):
    fields = resolver.resolve(entry("steel shield with shield boss affixed"), "remastered")[0]
    assert fields["attached"] == [{"name": "shield boss", "pending": "link"}]


def test_an_entry_whose_main_item_does_not_resolve_is_read_as_printed(resolver):
    e = entry("bark shield with shield spikes")
    assert resolver.resolve(e, "legacy")[1] == "unresolved"


def test_the_report_names_a_pieces_variant_runes_and_never_items():
    g = runpy.run_path(SCRIPT, run_name="pf2_gear")
    piece = {
        "name": "p",
        "game_id": "s",
        "variant": "Major",
        "runes": [{"game_id": "r", "grade": 2}],
    }
    assert g["attached_text"](piece, str.upper) == "p = S Major + R grade 2"
    counts = collections.Counter()
    g["count_pieces"](counts, "aon", {"attached": [piece, {"name": "q"}]})
    assert counts == {("aon", "attached", "game_id"): 1, ("aon", "attached", "pending:none"): 1}


def test_the_report_shows_every_choice_key():
    g = runpy.run_path(SCRIPT, run_name="pf2_gear")
    assert g["choices_text"]({"damage_type": "fire", "additive": "skeptical"}) == (
        "damage_type=fire; additive=skeptical"
    )


def test_a_rerun_keeps_a_materials_entry_id():
    """material carries the runes' id fields (521-Architect, ow0r 2026-12-30)."""
    g = runpy.run_path(SCRIPT, run_name="pf2_gear")
    material = {"game_id": "c" * 32, "entry_type": "equipment", "grade": "low"}
    entry_ = {"name": "x", "game_id": "a" * 32, "entry_type": "weapons", "qty": 1}
    piece = {"name": "spikes", "game_id": "b" * 32, "entry_type": "weapons", "qty": 1}
    entry_["material"] = {**material, "entry_id": "m"}
    entry_["attached"] = [{**piece, "material": {**material, "game_id": "d" * 32, "entry_id": "n"}}]
    ids = g["stamped_ids"](entry_)
    assert ids[("equipment", "c" * 32)] == "m" and ids[("equipment", "d" * 32)] == "n"
    fresh = {**entry_, "material": dict(material)}
    fresh["attached"] = [{**piece, "material": {**material, "game_id": "d" * 32}}]
    g["keep_ids"](fresh, ids)
    assert fresh["material"]["entry_id"] == "m"
    assert fresh["attached"][0]["material"]["entry_id"] == "n"
    named = {"b" * 32: "Spikes", "c" * 32: "Cold Iron Weapon"}.__getitem__
    assert g["material_text"](material, named) == "Cold Iron Weapon low"
    assert g["attached_text"]({**piece, "material": material}, named) == (
        "spikes = Spikes of Cold Iron Weapon low"
    )


def test_a_material_has_its_entry_type(resolver):
    fields = resolver.typed(entry("adamantine longsword"), "legacy")[0]
    assert fields["material"] == {"game_id": "adamantine weapon/legacy", "entry_type": "equipment"}


def test_a_rerun_keeps_an_attached_pieces_entry_id():
    g = runpy.run_path(SCRIPT, run_name="pf2_gear")
    piece = {"name": "shield boss", "game_id": "b" * 32, "entry_type": "weapons", "qty": 1}
    rune = {"game_id": "c" * 32, "entry_type": "equipment", "grade": 2}
    entry_ = {"name": "x", "game_id": "a" * 32, "entry_type": "shields", "qty": 1}
    entry_["attached"] = [{**piece, "runes": [rune], "entry_id": "p"}]
    entry_["attached"][0]["runes"][0]["entry_id"] = "r"
    ids = g["stamped_ids"](entry_)
    assert ids[("weapons", "b" * 32)] == "p" and ids[("equipment", "c" * 32)] == "r"
    fresh = {**entry_, "attached": [{**piece, "runes": [dict(rune)]}]}
    g["keep_ids"](fresh, ids)
    assert fresh["attached"][0]["entry_id"] == "p"
    assert fresh["attached"][0]["runes"][0]["entry_id"] == "r"


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "x", "differs": ["stand_in"]},
        {"name": "x", "pending": "link", "differs": ["stand_in"]},
        {**GEAR_OK, "differs": []},
        {**GEAR_OK, "differs": ["rusty"]},
        {**GEAR_OK, "differs": ["broken", "broken"]},
        {"name": "x", "pending": "link", "attached": [{"name": "boss"}]},
        {**GEAR_OK, "attached": [{"name": "boss", "pending": "link", "differs": ["broken"]}]},
        {**GEAR_OK, "attached": [{"name": "boss", "pending": "link", "game_id": "b" * 32}]},
        {**GEAR_OK, "attached": [{"name": "boss", "game_id": "b" * 32}]},
        {**GEAR_OK, "attached": [{"name": "boss", "pending": "ammunition"}]},
        {**GEAR_OK, "attached": [{"game_id": "b" * 32, "entry_type": "weapons", "qty": 1}]},
    ],
)
def test_the_schema_refuses_bad_differs_and_attached(bad):
    with open(SCHEMA) as fp:
        definitions = json.load(fp)["definitions"]
    validator = Draft7Validator({"$ref": "#/definitions/item", "definitions": definitions})
    printed = {"type": "stat_block_section", "subtype": "item"}
    good = {
        **GEAR_OK,
        "differs": ["stand_in", "broken"],
        "attached": [
            {"name": "boss", "game_id": "b" * 32, "entry_type": "weapons", "qty": 1},
            {"name": "stone", "pending": "link"},
        ],
    }
    assert not list(validator.iter_errors({**printed, **good}))
    assert list(validator.iter_errors({**printed, **bad}))


# --- PFSRD2-Parser-jnvc round 1 (#438) ---


def test_other_edition_with_no_record_in_either_fails_loudly(resolver, monkeypatch):
    """A stale OTHER_EDITION name stops the run, naming itself; it never recurses."""
    monkeypatch.setattr(gear, "OTHER_EDITION", {*gear.OTHER_EDITION, "zzz razor"})
    with pytest.raises(AssertionError, match="'zzz razor'"):
        resolver.resolve(entry("zzz razor"), "legacy")


def test_other_edition_does_not_beat_what_it_works_as(resolver):
    """The own-record read is strict: another edition's record is no own record."""
    e = entry("war razor", mods=["functions as a pick"])
    assert resolver.resolve(e, "legacy")[0] == {
        "game_id": "pick/legacy",
        "qty": 1,
        "differs": ["stand_in"],
    }


def test_a_records_own_name_keeps_its_differs_word(resolver):
    assert resolver.resolve(entry("broken tusk pendant"), "legacy")[0] == {
        "game_id": "broken tusk pendant/legacy",
        "qty": 1,
    }


@pytest.mark.parametrize(
    "name, mods, differs",
    [
        ("broken shovel", ["functions as a pick"], ["stand_in", "broken"]),
        ("large shovel", ["functions as a pick"], ["stand_in", "large"]),
        ("shovel", ["functions as a pick", "broken"], ["stand_in", "broken"]),
        ("shovel", ["Functions as the pick", "Broken"], ["stand_in", "broken"]),
    ],
)
def test_a_stand_in_keeps_how_it_was_printed(resolver, name, mods, differs):
    fields, status, _ = resolver.resolve(entry(name, mods=mods), "legacy")
    assert (status, fields["game_id"], fields["differs"]) == ("resolved", "pick/legacy", differs)


def test_a_stand_in_keeps_its_material(resolver):
    """'cold iron spoon (functions as a dagger)' waits: X does not print the material, so
    reading X would lose it."""
    e = entry("cold iron spoon", mods=["functions as a dagger"])
    assert resolver.resolve(e, "legacy") == ({"pending": "material"}, "pending:material", "")
    assert resolver._carried("+1 striking cold iron spoon") == "+1 striking"


@pytest.mark.parametrize(
    "name",
    [
        "low-grade cold iron spoon",
        "+1 striking standard-grade cold iron spoon",
        "rusty cold iron spoon",
        "battered cold iron spoon",
        "spoon of cold iron",
    ],
)
def test_a_stand_in_with_a_material_anywhere_waits_for_it(resolver, name):
    """A material after a description word or a grade, or after the item, still waits."""
    e = entry(name, mods=["functions as a dagger"])
    assert resolver.resolve(e, "legacy")[1] == "pending:material"


@pytest.mark.parametrize(
    "name, mods, game_id, differs",
    [
        ("monarch's glaive", ["broken"], "glaive/legacy", ["stand_in", "broken"]),  # STAND_INS
        ("cane", ["functions as staff", "broken"], "basic cane/legacy", ["broken"]),  # OWN_RECORDS
        ("cane", ["functions as staff", "Broken"], "basic cane/legacy", ["broken"]),
        ("monarch's glaive", ["Broken"], "glaive/legacy", ["stand_in", "broken"]),
    ],
)
def test_a_listed_stand_in_keeps_broken(resolver, name, mods, game_id, differs):
    fields, status, _ = resolver.resolve(entry(name, mods=mods), "legacy")
    assert (status, fields["game_id"], fields["differs"]) == ("resolved", game_id, differs)


def test_a_stand_in_on_a_corpus_record_is_read_as_x(resolver):
    """The own-record read of a corpus entry is pending "link": X is still read."""
    e = entry("hunting stick", mods=["functions as a shortbow"])
    fields, status, _ = resolver.resolve(e, "legacy", corpus=True)
    assert (status, fields["game_id"], fields["differs"]) == (
        "resolved",
        "shortbow/legacy",
        ["stand_in"],
    )


def test_a_stand_in_linked_to_the_broken_condition_is_still_read_as_x(resolver):
    e = entry("shovel", link("broken", "Conditions", 2), mods=["functions as a pick", "broken"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields["game_id"], fields["differs"]) == (
        "resolved",
        "pick/legacy",
        ["stand_in", "broken"],
    )


@pytest.mark.parametrize("corpus, status", [(False, "unresolved"), (True, "pending:link")])
def test_a_stand_in_whose_x_fails_leaves_no_link_case(resolver, corpus, status):
    """X's 'link text differs' is X's, not the entry's: it does not reach the bead's list."""
    e = entry("hunting stick", mods=["functions as a bow"])
    e["modifiers"][0]["links"] = [link("bow", "Weapons", 746)]
    assert resolver.resolve(e, "legacy", corpus=corpus)[1] == status
    assert resolver.case is None


def test_a_stand_in_whose_own_read_is_a_wand_is_the_wand(resolver):
    """'wand of fireball (functions as a club)': the wand, not a club."""
    e = entry("wand of fireball", mods=["functions as a club"])
    assert resolver.resolve(e, "legacy")[0]["game_id"] == "magic wand/legacy"


def test_a_broken_stand_in_keeps_its_runes(resolver):
    e = entry("+1 striking jambiya", mods=["broken", "functions as a dart"])
    assert resolver.resolve(e, "legacy") == (
        {
            "game_id": "dart/legacy",
            "qty": 1,
            "runes": [
                {"game_id": "weapon potency/legacy", "grade": 2},
                {"game_id": "striking/legacy", "grade": 4},
            ],
            "differs": ["stand_in", "broken"],
        },
        "resolved",
        "",
    )


def test_a_stand_in_carries_an_energy_resistant_rune(resolver):
    e = entry("+1 lightning-resistant jacket", mods=["functions as leather armor"])
    fields = resolver.resolve(e, "legacy")[0]
    assert fields["game_id"] == "leather armor/legacy"
    assert [r["game_id"] for r in fields["runes"]] == [
        "armor potency/legacy",
        "energy-resistant/legacy",
    ]
    assert fields["runes"][1]["choices"] == {"damage_type": "electricity"}


@pytest.mark.parametrize(
    "name, mods",
    [
        ("crowbar worth 10 gp", ["functions as a pick"]),
        ("hourglass", ["functions as a dagger", "worth 100 gp"]),
    ],
)
def test_a_stand_in_with_a_value_is_checked_against_it(resolver, name, mods):
    """G1 holds for a stand-in too: a value that is not the record's price is valuables."""
    assert resolver.resolve(entry(name, mods=mods), "legacy") == ({}, "unresolved", "valuables")


def test_x_takes_the_links_of_the_as_x_modifier_wherever_it_is(resolver):
    e = entry("hunting stick", mods=["broken", "functions as a bow"])
    e["modifiers"][1]["links"] = [link("bow", "Weapons", 746)]
    assert resolver.resolve(e, "legacy")[2] == (
        "stand-in unresolved: broken bow: link text differs: Shortbow"
    )


def test_a_stand_in_whose_x_waits_for_a_material_waits_too(resolver):
    e = entry("shovel", mods=["functions as a cold iron dagger"])
    assert resolver.resolve(e, "legacy") == ({"pending": "material"}, "pending:material", "")


@pytest.mark.parametrize(
    "name",
    [
        "rusty +1 striking spoon",
        "ceremonial broken spoon",
        "+1 rusty striking spoon",
        "+1 spoon greater flaming",  # a rune of two words, neither one a rune alone
    ],
)
def test_carried_words_after_one_that_is_not_leave_a_stand_in_unresolved(resolver, name):
    """X would lose the runes or "broken" that print puts after another word."""
    e = entry(name, mods=["functions as a dagger"])
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        f"stand-in words out of order: {name}",
    )


@pytest.mark.parametrize(
    "name, mods, game_id",
    [
        ("2 spoons", ["functions as a dart"], "dart/legacy"),
        ("cane", ["2", "functions as staff"], "basic cane/legacy"),  # OWN_RECORDS
    ],
)
def test_a_stand_in_keeps_its_printed_count(resolver, name, mods, game_id):
    fields = resolver.resolve(entry(name, mods=mods), "legacy")[0]
    assert (fields["game_id"], fields["qty"]) == (game_id, 2)


def test_a_stand_in_keeps_its_ammunition(resolver):
    e = entry("hunting stick", mods=["functions as a shortbow", "20 arrows"])
    fields = resolver.resolve(e, "legacy")[0]
    assert (fields["game_id"], fields["differs"]) == ("shortbow/legacy", ["stand_in"])
    assert fields["ammunition"] == [{"name": "arrows", "qty": 20, "game_id": "arrows/legacy"}]


def test_a_stand_in_reads_x_through_the_modifiers_link(resolver):
    """X is read with the link on its modifier: 'bow' against a Shortbow link."""
    e = entry("hunting stick", mods=["functions as a bow"])
    assert resolver.resolve(e, "legacy")[2] == "stand-in unresolved: bow: no link"
    e["modifiers"][0]["links"] = [link("bow", "Weapons", 746)]
    assert (
        resolver.resolve(e, "legacy")[2] == "stand-in unresolved: bow: link text differs: Shortbow"
    )


def test_an_own_record_keeps_its_ammunition(resolver, monkeypatch):
    monkeypatch.setattr(gear, "OWN_RECORDS", {("hunting stick", None): ("Weapons", 746, None)})
    e = entry("hunting stick", mods=["functions as a staff", "20 arrows"])
    fields = resolver.resolve(e, "legacy")[0]
    assert fields["ammunition"] == [{"name": "arrows", "qty": 20, "game_id": "arrows/legacy"}]


def test_a_listed_non_item_with_an_unresolved_stand_in_stays_unmarked(resolver, monkeypatch):
    monkeypatch.setattr(gear, "NOT_ITEMS", {"bonesaw"})
    e = entry("bonesaw", mods=["functions as a paddle"])
    assert resolver.resolve(e, "legacy", corpus=True) == ({}, "unresolved", "not an item")


def test_a_stand_in_whose_x_fails_is_read_as_printed(resolver):
    """X unresolved, the printed name resolves: the entry is that record, no stand_in."""
    e = entry("lute", mods=["functions as a paddle"])  # ALIASES: lute -> Musical Instrument
    assert resolver.resolve(e, "legacy")[0] == {"game_id": "musical instrument/legacy", "qty": 1}


def test_an_abandoned_read_leaves_no_link_case(resolver):
    e = entry("dart crowbar thing", link("longsword", "Weapons", 5), mods=["functions as a mace"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (fields["game_id"], status, reason, resolver.case) == (
        "mace/legacy",
        "resolved",
        "",
        None,
    )


def test_an_attached_pieces_pending_value_is_its_own(resolver):
    """The piece's material is the piece's; the shield's own read is untouched by it."""
    e = entry("steel shield with cold iron shield spikes")
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, reason, fields["game_id"]) == ("resolved", "", "steel shield/legacy")
    assert fields["attached"] == [{"name": "cold iron shield spikes", "pending": "material"}]


def test_an_attached_piece_that_is_never_an_item(resolver, monkeypatch):
    monkeypatch.setattr(gear, "NOT_ITEMS", {"gold talisman"})
    fields = resolver.resolve(entry("steel shield with gold talisman"), "legacy")[0]
    assert fields["attached"] == [{"name": "gold talisman"}]


@pytest.mark.parametrize("hp", ["HP 20", "hit points 20", "20 HP"])
def test_a_shield_grade_from_each_printed_hp_spelling(resolver, hp):
    e = entry("duskwood shield", mods=["Hardness 5", hp, "BT 10"])
    assert resolver.resolve(e, "remastered")[0]["variant"] == "Duskwood Shield (Standard-Grade)"


def test_a_chunk_of_what_is_no_material(resolver):
    assert resolver.resolve(entry("chunk of longsword"), "legacy") == (
        {},
        "unresolved",
        "chunk: longsword",
    )
    assert resolver.resolve(entry("chunk of cold iron"), "legacy", corpus=True)[1] == (
        "pending:link"
    )


def test_a_deity_choice_only_for_a_deity(resolver):
    """'religious symbol of solid gold' is no deity: the words are not dropped."""
    for name in ("religious symbol of solid gold", "religious text of forbidden lore"):
        assert resolver.resolve(entry(name), "legacy")[1] == "unresolved", name
    fields = resolver.resolve(entry("religious symbol of angazhan"), "legacy")[0]
    assert fields["game_id"] == "religious symbol/legacy"


HOURGLASS = link("hourglass", "Equipment", 716)


@pytest.mark.parametrize(
    "name, mods, links, corpus, expected",
    [
        # no coin: a value split at a comma, or none at all, is no price
        ("hourglass worth a fortune", [], [HOURGLASS], False, ({}, "unresolved", "valuables")),
        ("hourglass", ["worth 3"], [HOURGLASS], False, ({}, "unresolved", "valuables")),
        # a modifier that is only the value is the item's value
        ("hourglass", ["worth 3 gp"], [HOURGLASS], False, "hourglass/legacy"),
        ("Hourglass Worth 3 GP", [], [HOURGLASS], False, "hourglass/legacy"),
        ("hourglass worth 10 GP", [], [HOURGLASS], False, ({}, "unresolved", "valuables")),
        ("hourglass worth a total of 3 gp", [], [HOURGLASS], False, "hourglass/legacy"),
        ("hourglass", ["worth 3 gp each"], [HOURGLASS], False, "hourglass/legacy"),
        ("hourglass", ["worth 5 gp each"], [HOURGLASS], False, ({}, "unresolved", "valuables")),
        # a value modifier, then a count
        (
            "hourglass",
            ["worth 3 gp", "2"],
            [HOURGLASS],
            False,
            ({"game_id": "hourglass/legacy", "qty": 2}, "resolved", ""),
        ),
        # the other parts of a joined modifier are still read: "worth 3 gp; 2" is two
        (
            "hourglass",
            ["worth 3 gp; 2"],
            [HOURGLASS],
            False,
            ({"game_id": "hourglass/legacy", "qty": 2}, "resolved", ""),
        ),
        ("hourglass", ["worth 1,000 gp"], [HOURGLASS], False, ({}, "unresolved", "valuables")),
        # the name around the value is read, after it too
        ("worth 3 gp hourglass", [], [HOURGLASS], False, "hourglass/legacy"),
        # an attached print is checked against the value too (the main item's price)
        (
            "steel shield with a shield boss",
            ["worth 5 gp"],
            [],
            False,
            ({}, "unresolved", "valuables"),
        ),
        # a material under a real item stays pending
        ("cold iron dagger worth 100 gp", [], [], False, "pending:material"),
        # a value with no coin is no price, even under a pending material
        ("cold iron dagger worth 3", [], [], False, ({}, "unresolved", "valuables")),
        # no record: valuables, not pending "link", on a corpus record too
        ("jade statuette worth 50 gp", [], [], True, ({}, "unresolved", "valuables")),
        ("jade statuette worth 50 gp", [], [], False, ({}, "unresolved", "valuables")),
        ("mithral necklace worth 30 gp", [], [], True, ({}, "unresolved", "valuables")),
        # a worth inside another modifier belongs to something else
        ("sack", ["containing gems worth 50 gp"], [], False, "sack/legacy"),
        ("+1 longsword", ["pommel gem worth 50 gp"], [], False, "longsword/legacy"),
    ],
)
def test_a_printed_value(resolver, name, mods, links, corpus, expected):
    """G1 with the PM's 2026-12-30 ruling (PFSRD2-Parser-jnvc)."""
    fields, status, reason = resolver.resolve(entry(name, *links, mods=mods), "legacy", corpus)
    if isinstance(expected, tuple):
        assert (fields, status, reason) == expected
    elif expected.startswith("pending:"):
        assert status == expected
    else:
        assert (status, fields["game_id"]) == ("resolved", expected)


def test_a_strict_read_takes_no_alias_after_runes(resolver):
    """'+1 hide (as breastplate)': the own-record read must not find Hide Armor."""
    fields = resolver.resolve(entry("+1 hide", mods=["as breastplate"]), "legacy")[0]
    assert (fields["game_id"], fields["differs"]) == ("breastplate/legacy", ["stand_in"])


def test_a_renamed_item_on_the_legacy_side(resolver):
    """ALIASES with a tuple: the legacy record answers for a legacy creature."""
    assert resolver.resolve(entry("alchemical tools"), "legacy")[0] == {
        "game_id": "alchemist's toolkit/legacy",
        "qty": 1,
    }


def test_report_counts_differs_and_attached_apart_from_entries(tree, tmp_path):
    data, path, web = tree
    gear_ = [
        entry("broken longsword"),
        entry("steel shield with a shield boss"),
        entry("steel shield with gleaming aeon stone"),
    ]
    corpus = {"name": "Book Guard", "game-id": "d" * 32, "edition": "legacy", "corpus": {}}
    corpus |= {"schema_version": 1.4, "stat_block": {"gear": gear_}}
    (path.parent / "book_guard.json").write_text(ei.dump(corpus))
    every = tmp_path / "all.tsv"
    out = _run("--report", str(data), web, "--all", str(every))
    assert "== corpus: 3 entries" in out
    for line in ("1  differs broken", "1  attached game_id", "1  attached pending:link"):
        assert f"      {line}\n" in out, line
    rows = {r.split("\t")[3]: r.split("\t") for r in every.read_text().splitlines()[1:]}
    assert rows["broken longsword"][-5:] == ["broken", "", "", "", ""]
    assert rows["steel shield with a shield boss"][-4] == (
        "shield boss = Shield Boss [shield boss/legacy]"
    )
    assert rows["steel shield with gleaming aeon stone"][-4] == "gleaming aeon stone pending link"


def test_bone_armor_as_hide_armor_by_ruling(resolver):
    """Raptor Guard's '+1 resilient bone armor (as hide armor)': bone is description."""
    e = entry("+1 resilient bone armor", mods=["as hide armor"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields["game_id"], fields["differs"]) == (
        "resolved",
        "hide armor/legacy",
        ["stand_in"],
    )
    assert [r["game_id"] for r in fields["runes"]] == ["armor potency/legacy", "resilient/legacy"]
    # elsewhere bone is still a material
    e = entry("+1 resilient bone breastplate", mods=["as hide armor"])
    assert resolver.resolve(e, "legacy")[1] == "pending:material"


def test_a_wrong_link_on_a_never_item(resolver):
    """The Looksee Man's ring: AoN links 'Net' in 'Nethys'; print's bonded item is no item."""
    e = entry("ring with Nethys mask sigil", link("ring with Nethys mask sigil", "Equipment", 2738))
    e["modifiers"] = [{"name": "bonded item worth 4 gp"}]
    assert resolver.resolve(e, "legacy", corpus=True) == ({}, "unresolved", "not an item")


TRAITS = link("orc", "Traits", 3)


def test_x_takes_only_the_item_links_of_the_as_x_modifier(resolver):
    """'+1 striking cleaver (functions as a mace without the orc trait)': the orc link is a
    trait, not the item it works as."""
    e = entry("+1 striking cleaver", STRIKING, mods=["functions as mace without the orc trait"])
    e["modifiers"][0]["links"] = [TRAITS]
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (fields["game_id"], status) == ("mace/legacy", "resolved")


@pytest.mark.parametrize(
    "mod",
    [
        "counts as a club",
        "count as a club",
        "treat as a club",
        "treated as a club",
        "as a club with reach",
    ],
)
def test_each_way_print_says_what_it_works_as(resolver, mod):
    """Durable farm clothes, the +1 mayor's uniform, the +3 major striking kanabo."""
    assert resolver.resolve(entry("farm clothes", mods=[mod]), "legacy") == (
        {"game_id": "club/legacy", "qty": 1, "differs": ["stand_in"]},
        "resolved",
        "",
    )


def test_a_charm_printed_with_its_energy(resolver):
    fields = resolver.resolve(entry("charm of electricity resistance"), "legacy")[0]
    assert fields["game_id"] == "charm of resistance/legacy"
    assert fields["choices"] == {"damage_type": "electricity"}


@pytest.mark.parametrize(
    "name, piece",
    [
        ("crossbow with a bayonet", {"name": "bayonet", "game_id": "bayonet/legacy", "qty": 1}),
        ("steel shield with an aeon stone", {"name": "aeon stone", "pending": "link"}),
    ],
)
def test_a_bayonet_and_an_attached_piece_after_an(resolver, name, piece):
    fields, status, _ = resolver.resolve(entry(name), "legacy")
    assert status == "resolved" and fields["attached"] == [piece]


def test_an_own_record_by_ruling_is_for_its_edition_only(resolver):
    """Teacher's cane is Basic Cane on the legacy side only; the remastered Teacher's "cane
    (functions as staff)" is the remastered Cane."""
    e = entry("cane", mods=["functions as staff"])
    assert resolver.resolve(e, "remastered")[0] == {"game_id": "cane/remastered", "qty": 1}


def test_a_rune_variant_printed_with_rune_after_the_name():
    item = types.SimpleNamespace(name="Reinforcing Rune", variants=[("Reinforcing Rune", 4)])
    assert list(gear.Resolver._rune_phrases(item)) == [("reinforcing", "Reinforcing Rune")]


@pytest.mark.parametrize(
    "name, mods, reason",
    [
        (
            "steel shield with shield boss",
            ["functions as a wooden shield"],
            "stand-in with an attached piece: steel shield with shield boss",
        ),
        ("hunting stick", ["as a dagger; as a club"], "two stand-ins printed: hunting stick"),
        ("hunting stick", ["as a dagger", "as a club"], "two stand-ins printed: hunting stick"),
    ],
)
def test_a_stand_in_print_we_would_read_only_in_part_stops(resolver, name, mods, reason):
    """X would drop the attached piece, or one of two Xs: unresolved, never part of the print."""
    assert resolver.resolve(entry(name, mods=mods), "legacy") == ({}, "unresolved", reason)


def test_a_stand_in_with_a_piece_that_is_not_attachable_reads_as_x(resolver):
    """Apprentice's 'rugged clothes with tool belt (functions as padded armor)': a tool belt is
    no attached piece, so X is read."""
    e = entry("walking stick with tool belt", mods=["functions as a dagger"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields["game_id"]) == ("resolved", "dagger/legacy")


def test_an_attached_prints_modifiers_are_the_main_items(resolver):
    """'crossbow with a bayonet (2)': the count is the crossbow's."""
    fields, status, _ = resolver.resolve(entry("crossbow with a bayonet", mods=["2"]), "legacy")
    assert status == "resolved" and fields["qty"] == 2
    assert fields["attached"] == [{"name": "bayonet", "game_id": "bayonet/legacy", "qty": 1}]


def test_a_stand_in_carries_a_two_word_rune(resolver):
    """'+3 major striking kanabo (as a greatclub)' takes this path."""
    e = entry("+2 greater striking jambiya", mods=["functions as a dart"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields["game_id"]) == ("resolved", "dart/legacy")
    assert fields["runes"] == [
        {"game_id": "weapon potency/legacy", "grade": 10},
        {"game_id": "striking/legacy", "grade": 12},
    ]


def test_an_attachable_word_inside_a_longer_name_is_no_piece(resolver):
    fields = resolver.resolve(entry("steel shield with shield boss cover"), "legacy")[0]
    assert "attached" not in fields


def test_a_stand_in_reads_its_runes_through_the_entrys_own_rune_link(resolver):
    """'+1 striking jambiya (functions as a dagger)', the rune linked: the link names the
    rune, so a remastered creature keeps the legacy rune it links to."""
    e = entry("+1 striking jambiya", STRIKING, mods=["functions as a longsword"])
    assert resolver.resolve(e, "remastered") == (
        {
            "game_id": "longsword/remastered",
            "qty": 1,
            "runes": [
                {"game_id": "weapon potency/legacy", "grade": 2},
                {"game_id": "striking/legacy", "grade": 4},
            ],
            "differs": ["stand_in"],
        },
        "resolved",
        "",
    )


def test_a_deity_choice_is_not_read_off_a_linked_print(resolver):
    """'religious symbol of Kabriri' linked to a Gi: a base link keeps the deity in the name, so
    the entry waits on its link rather than taking the symbol by name."""
    e = entry("religious symbol of Angazhan", link("religious symbol of Angazhan", "Armor", 10))
    assert resolver.resolve(e, "legacy") == (
        {"pending": "link"},
        "pending:link",
        "link text differs: Breastplate",
    )


# --- step 2: material (PFSRD2-Parser-ow0r; 521-Architect and PM, 2026-12-30) ---

ADAMANTINE = link("adamantine", "Equipment", 901)


def _material(game_id, grade=None):
    return {"game_id": game_id, "grade": grade} if grade else {"game_id": game_id}


def test_a_material_is_its_record_for_that_kind_of_item(resolver):
    """'+1 adamantine longsword': the longsword, its rune, and Adamantine Weapon."""
    fields, status, _ = resolver.resolve(entry("+1 adamantine longsword"), "legacy")
    assert (status, fields["game_id"]) == ("resolved", "longsword/legacy")
    assert fields["material"] == _material("adamantine weapon/legacy")
    assert [r["game_id"] for r in fields["runes"]] == ["weapon potency/legacy"]
    # armor takes the material's armor record; a material alone before the item reads too
    fields = resolver.resolve(entry("adamantine breastplate"), "legacy")[0]
    assert fields["material"] == _material("adamantine armor/legacy")


def test_a_material_grade_is_read_only_where_printed(resolver):
    fields = resolver.resolve(entry("standard-grade adamantine longsword"), "legacy")[0]
    assert fields["material"] == _material("adamantine weapon/legacy", "standard")
    fields = resolver.resolve(entry("high-grade adamantine longsword"), "legacy")[0]
    assert fields["material"]["grade"] == "high"


def test_a_material_grade_its_record_lacks_is_unresolved(resolver):
    e = entry("low-grade adamantine longsword")
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "material grade: Adamantine Weapon (Low-Grade)",
    )


def test_a_grade_with_no_material_is_a_remainder(resolver):
    e = entry("standard-grade longsword")
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "remainder: standard-grade")


def test_the_material_takes_the_creatures_edition_without_a_link(resolver):
    fields = resolver.resolve(entry("adamantine longsword"), "remastered")[0]
    assert (fields["game_id"], fields["material"]) == (
        "longsword/remastered",
        _material("adamantine weapon/remastered"),
    )


def test_a_material_link_gives_the_materials_edition(resolver):
    """Demonbane Warrior, remastered, links the legacy Cold Iron Weapon: the link's
    record stands (521-Architect, ow0r 2026-12-30)."""
    e = entry("adamantine longsword", ADAMANTINE)
    fields = resolver.resolve(e, "remastered")[0]
    assert (fields["game_id"], fields["material"]) == (
        "longsword/remastered",
        _material("adamantine weapon/legacy"),
    )


def test_material_links_of_two_editions_are_unresolved(resolver):
    e = entry("adamantine longsword", ADAMANTINE, link("adamantine", "Equipment", 902))
    assert resolver.resolve(e, "legacy")[2] == "material links of two editions"


def test_a_material_link_to_another_material_waits_for_its_link(resolver):
    """Saviya's 'high-grade dawnsilver sawtooth saber' links Mithral Weapon: not read."""
    e = entry("dragonhide longsword", ADAMANTINE)
    assert resolver.resolve(e, "legacy") == (
        {"pending": "link"},
        "pending:link",
        "material link differs: dragonhide",
    )


def test_one_material_link_to_another_material_is_enough_to_wait(resolver):
    e = entry("adamantine longsword", ADAMANTINE, link("dragonhide", "Equipment", 711))
    assert resolver.resolve(e, "legacy")[1:] == (
        "pending:link",
        "material link differs: adamantine",
    )


def test_a_material_of_two_words_is_read_whole(tmp_path):
    """'+1 cold iron longsword': the longsword, its rune, and Cold Iron Weapon; neither
    'cold' nor 'iron' is left over. 'cold' and 'iron' are materials too here, as 'stone'
    is the tail of 'keep stone' in pfsrd2-data: the longest name is read, once."""
    weapon = _item("Cold Iron Weapon", "Equipment", 950, "legacy", "Weapons", subcategory=PRECIOUS)
    iron = _item("Iron", "Equipment", 951, "legacy", "Materials")
    cold = _item("Cold", "Equipment", 952, "legacy", "Materials")
    records = [
        ("equipment/crb/cold_iron_weapon.json", weapon),
        ("equipment/crb/iron.json", iron),
        ("equipment/crb/cold.json", cold),
    ]
    data = _tree(tmp_path / "data", [*RECORDS, *records])
    os.makedirs(tmp_path / "web")
    resolver = Plain(Items(data), str(tmp_path / "web"))
    fields, status, reason = resolver.resolve(entry("+1 cold iron longsword"), "legacy")
    assert (status, reason, fields["game_id"]) == ("resolved", "", "longsword/legacy")
    assert fields["material"] == _material("cold iron weapon/legacy")
    assert [r["game_id"] for r in fields["runes"]] == ["weapon potency/legacy"]
    # a material link names the printed material from its start: 'iron' linked to
    # Cold Iron is not read as cold iron, as 'silver' is not dawnsilver in pfsrd2-data
    e = entry("iron longsword", link("cold iron", "Equipment", 500))
    assert resolver.resolve(e, "legacy")[1:] == ("pending:link", "material link differs: iron")


def test_two_materials_are_unresolved(resolver):
    e = entry("adamantine dragonhide breastplate")
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "two materials: adamantine, dragonhide",
    )


def test_a_material_with_no_record_for_that_kind_is_pending(resolver):
    """Stone has a record, but none for a weapon: Arboreal Warden's 'stone longsword'
    waits (PM, ow0r 2026-12-30). So does a material on an item no material record
    fits, and one on a shield, which is never given a material."""
    for name, edition in (
        ("stone longsword", "remastered"),
        ("dragonhide longsword", "legacy"),
        ("adamantine torch", "legacy"),
        ("adamantine steel shield", "legacy"),
    ):
        e = entry(name)
        assert resolver.resolve(e, edition) == (
            {"pending": "material"},
            "pending:material",
            "",
        ), name


def test_a_dragons_colour_is_description_before_dragonhide(resolver):
    """Kargstaad's Giant's '+2 resilient white dragonhide breastplate': the colour stays
    in the printed name and the item resolves (PM, ow0r 2026-12-30)."""
    e = entry("+1 resilient white dragonhide breastplate")
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields["game_id"], fields["material"]) == (
        "resolved",
        "breastplate/legacy",
        _material("dragonhide armor/legacy"),
    )
    assert len(fields["runes"]) == 2 and e["name"] == "+1 resilient white dragonhide breastplate"
    # only right before dragonhide: anywhere else it is a remainder
    e = entry("white adamantine breastplate")
    assert resolver.resolve(e, "legacy")[2] == "remainder: white"


def test_a_material_on_an_attached_piece_is_the_pieces(resolver):
    e = entry("steel shield with adamantine shield spikes")
    fields = resolver.resolve(e, "legacy")[0]
    assert "material" not in fields
    assert fields["attached"][0]["material"] == _material("adamantine weapon/legacy")


def test_a_precious_shield_is_its_records_form_and_grade(resolver):
    """Mpondo's 'high-grade black dragonhide buckler' links Dragonhide Shield: that record
    and its buckler variant, no material field (521-Architect, ow0r 2026-12-30)."""
    shield = link("dragonhide shield", "Equipment", 906)
    mods = ["Hardness 5", "HP 20", "BT 10", "immune to acid"]
    for name in ("high-grade dragonhide buckler", "high-grade black dragonhide buckler"):
        fields, status, reason = resolver.resolve(entry(name, shield, mods=mods), "legacy")
        assert (status, reason) == ("resolved", ""), name
        assert fields == {
            "game_id": "dragonhide shield/legacy",
            "qty": 1,
            "variant": "Dragonhide Buckler (High-Grade)",
        }
    # durability other than the record's is noted for the report, the variant stands
    e = entry("high-grade dragonhide buckler", shield, mods=["Hardness 6", "HP 20", "BT 10"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert fields["variant"] == "Dragonhide Buckler (High-Grade)"
    assert reason == "durability (6, 20, 10) differs from the record's (5, 20, 10)"


def test_only_a_shield_record_is_read_by_its_form(resolver):
    """Only a precious-material shield is read by form and grade; a material's weapon
    record has the same shape of variant names but is no shield."""
    weapon = resolver.items.by_link[("Equipment", 901)]
    assert resolver._shield_form(weapon, "standard-grade adamantine weapon", []) is None
    assert resolver._shield_form(weapon, "adamantine weapon", []) is None
    shield = resolver.items.by_link[("Equipment", 906)]
    assert resolver._shield_form(shield, "high-grade dragonhide shield", []) == (
        "Dragonhide Shield (High-Grade)",
    )


def test_a_precious_shields_form_the_record_lacks_is_not_its_variant(resolver):
    """'high-grade dragonhide tower shield': no such variant, so no game_id."""
    shield = link("dragonhide shield", "Equipment", 906)
    e = entry("high-grade dragonhide tower shield", shield)
    assert resolver.resolve(e, "legacy")[1] != "resolved"


def test_a_stand_in_x_that_keeps_the_material_resolves(resolver):
    """Puntzelken's '+1 silver spoon (as +1 standard-grade silver staff)', in adamantine:
    X prints the spoon's material and runes, so X is read (PFSRD2-Parser-jnvc)."""
    e = entry("+1 adamantine spoon", mods=["as +1 standard-grade adamantine staff"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields["game_id"], fields["differs"]) == (
        "resolved",
        "staff/legacy",
        ["stand_in"],
    )
    assert fields["material"] == _material("adamantine weapon/legacy", "standard")
    # X without the material would lose it: the entry waits
    e = entry("+1 adamantine spoon", mods=["as +1 staff"])
    assert resolver.resolve(e, "legacy")[1] == "pending:material"


@pytest.mark.parametrize(
    "name,x",
    [
        ("+1 high-grade adamantine spoon", "as +1 adamantine staff"),
        ("high-grade adamantine spoon", "as standard-grade adamantine staff"),
    ],
)
def test_a_stand_in_whose_x_drops_or_changes_its_material_grade_waits(resolver, name, x):
    """X would lose the printed grade, or give another: the entry waits."""
    assert resolver.resolve(entry(name, mods=[x]), "legacy")[1] == "pending:material"


def test_words_after_the_material_are_read(resolver):
    """The rune printed after the material is kept, as in The Lonely Warrior's 'broken +1
    cold iron flaming bastard sword'."""
    fields, status, _ = resolver.resolve(entry("+1 adamantine striking longsword"), "legacy")
    assert status == "resolved" and fields["material"] == _material("adamantine weapon/legacy")
    assert [r["game_id"] for r in fields["runes"]] == ["weapon potency/legacy", "striking/legacy"]


def test_a_dragons_colour_goes_before_the_grade_and_material_are_read(resolver):
    """The colour is dropped first: the grade before it and a colour that is also a
    material ("silver") read as the dragonhide's."""
    fields = resolver.resolve(entry("high-grade black dragonhide breastplate"), "legacy")[0]
    assert fields["material"] == _material("dragonhide armor/legacy", "high")
    fields = resolver.resolve(entry("silver dragonhide breastplate"), "legacy")[0]
    assert fields["material"] == _material("dragonhide armor/legacy")


def test_a_precious_shield_takes_its_printed_count_modifiers_and_differs(resolver):
    shield = link("dragonhide shield", "Equipment", 906)
    e = entry("2 broken high-grade dragonhide buckler", shield, mods=["broken"])  # broken twice
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, reason) == ("resolved", "")
    assert fields == {
        "game_id": "dragonhide shield/legacy",
        "qty": 2,
        "variant": "Dragonhide Buckler (High-Grade)",
        "differs": ["broken"],
    }
    # a count in a modifier, as on any item
    e = entry("high-grade dragonhide buckler", shield, mods=["×3"])
    assert resolver.resolve(e, "legacy")[0]["qty"] == 3


def test_a_precious_shield_with_no_grade_is_its_linked_record(resolver):
    """521-Architect, ow0r 2026-12-30: no grade printed is the record the link names, its
    variant from the printed durability, else none. Kizidhar Shuyookh's 'duskwood shield'
    links the legacy Darkwood Shield: kept, though print names another material."""
    shield = link("dragonhide shield", "Equipment", 906)
    expect = {"game_id": "dragonhide shield/legacy", "qty": 1}
    assert resolver.resolve(entry("dragonhide shield", shield), "legacy") == (
        expect,
        "resolved",
        "",
    )
    e = entry("dragonhide shield", shield, mods=["Hardness 7", "HP 28", "BT 14"])
    assert resolver.resolve(e, "legacy")[0] == {
        **expect,
        "variant": "Dragonhide Shield (High-Grade)",
    }
    e = entry("adamantine buckler", shield, mods=["Hardness 5", "HP 20", "BT 10"])
    fields, status, _ = resolver.resolve(e, "legacy")
    assert (status, fields) == (
        "resolved",
        {**expect, "variant": "Dragonhide Buckler (High-Grade)"},
    )
    # durability that fits no grade of that form: the record, no variant, a note
    e = entry("dragonhide buckler", shield, mods=["Hardness 7", "HP 28", "BT 14"])
    assert resolver.resolve(e, "legacy") == (
        expect,
        "resolved",
        "durability (7, 28, 14) fits no one grade of the record",
    )


def test_a_precious_shield_record_without_durability_notes_nothing(resolver, monkeypatch):
    """The remastered Dragonhide Shield has no Hardness, HP or BT on any variant: a print
    with them and no grade fits nothing, and nothing is noted."""
    shield = resolver.items.by_link[("Equipment", 906)]
    for variant in list(shield.durability):
        monkeypatch.setitem(shield.durability, variant, (None, None, None))
    e = entry(
        "dragonhide buckler",
        link("dragonhide shield", "Equipment", 906),
        mods=["Hardness 5", "HP 20", "BT 10"],
    )
    assert resolver.resolve(e, "legacy") == (
        {"game_id": "dragonhide shield/legacy", "qty": 1},
        "resolved",
        "",
    )


def test_a_precious_shield_linked_twice_is_one_record(resolver):
    shield = link("dragonhide shield", "Equipment", 906)
    e = entry("high-grade dragonhide buckler", shield, dict(shield))
    assert resolver.resolve(e, "legacy")[1:] == ("resolved", "")


def test_two_grades_that_fit_the_printed_durability_give_no_variant(resolver, monkeypatch):
    """No grade printed and two grades of the form with the printed Hardness, HP and BT:
    which one print means is not ours to pick."""
    shield = resolver.items.by_link[("Equipment", 906)]
    monkeypatch.setitem(shield.durability, "Dragonhide Buckler (Standard-Grade)", (5, 20, 10))
    variants = [*shield.variants, ("Dragonhide Buckler (Standard-Grade)", 8)]
    monkeypatch.setattr(shield, "variants", variants)
    e = entry(
        "dragonhide buckler",
        link("dragonhide shield", "Equipment", 906),
        mods=["Hardness 5", "HP 20", "BT 10"],
    )
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, "variant" in fields) == ("resolved", False)
    assert reason == "durability (5, 20, 10) fits no one grade of the record"


def test_a_precious_shield_linked_in_both_editions_waits_for_its_link(tmp_path):
    """Which record print means is not ours to pick; a linked entry waits (as
    'material link differs' does)."""
    remastered = {**DRAGONHIDE_SHIELD, "aonid": 909, "edition": "remastered", "game-id": "d2"}
    data = _tree(
        tmp_path,
        [
            ("equipment/a/dragonhide_shield.json", DRAGONHIDE_SHIELD),
            ("equipment/b/dragonhide_shield.json", remastered),
        ],
    )
    links = [link("dragonhide shield", "Equipment", n) for n in (906, 909)]
    e = entry("high-grade dragonhide buckler", *links)
    assert Resolver(Items(data)).resolve(e, "legacy") == (
        {"pending": "link"},
        "pending:link",
        "precious shield links of two records",
    )


def test_a_precious_shield_variant_without_durability_notes_nothing(resolver, monkeypatch):
    """The remastered Dragonhide Shield's variants carry no Hardness, HP or BT."""
    shield = resolver.items.by_link[("Equipment", 906)]
    monkeypatch.setitem(shield.durability, "Dragonhide Buckler (High-Grade)", (None, None, None))
    e = entry(
        "high-grade dragonhide buckler",
        link("dragonhide shield", "Equipment", 906),
        mods=["Hardness 6", "HP 20", "BT 10"],
    )
    assert resolver.resolve(e, "legacy")[1:] == ("resolved", "")


def test_a_dragons_colour_is_dropped_only_right_before_dragonhide():
    for words in (["+1", "striking", "silver", "dagger"], ["holy", "symbol", "of", "gold"]):
        assert gear._drop_dragon_colour(words) == words
    assert gear._drop_dragon_colour(["dragonhide", "shield"]) == ["dragonhide", "shield"]
    assert gear._drop_dragon_colour(["silver", "dragonhide", "shield"]) == ["dragonhide", "shield"]


def test_two_material_records_for_one_kind_of_item_stop_the_run(tmp_path):
    """Two records that are the same material's host for one kind of item and edition
    stop the run: which one print means is not ours to pick. A record of that name that
    is no material is no host."""
    weapon = _item("Adamantine Weapon", "Equipment", 1, "legacy", "Weapons", subcategory=PRECIOUS)
    other = {**weapon, "aonid": 2, "game-id": "b2"}
    not_material = {**_item("Adamantine Weapon", "Equipment", 3, "legacy"), "game-id": "b3"}
    raw = _item("Adamantine", "Equipment", 4, "legacy", "Materials")
    data = _tree(
        tmp_path / "a",
        [
            ("equipment/a/w.json", weapon),
            ("equipment/a/x.json", not_material),
            ("equipment/a/m.json", raw),
        ],
    )
    assert Resolver(Items(data)).material_hosts.keys() == {("legacy", "adamantine", "weapon")}
    data = _tree(tmp_path / "b", [("equipment/a/w.json", weapon), ("equipment/a/o.json", other)])
    with pytest.raises(AssertionError, match="two records for"):
        Resolver(Items(data))


def test_a_bone_religious_symbol_is_the_symbol(resolver):
    """G1: bone is description on a religious symbol (PM, ow0r 2026-12-30)."""
    deity = link("Zevgavizeb", "Deities", 82)  # Xulgath Deepmouth's link
    for e in (entry("bone religious symbol"), entry("bone religious symbol of Zevgavizeb", deity)):
        name = e["name"]
        fields, status, _ = resolver.resolve(e, "legacy")
        assert (status, fields["game_id"]) == ("resolved", "religious symbol/legacy"), name
        assert "variant" not in fields and "material" not in fields


MATERIAL_OK = {"game_id": "c" * 32, "entry_type": "equipment", "grade": "standard"}
PIECE_OK = {"name": "spikes", "game_id": "b" * 32, "entry_type": "weapons", "qty": 1}


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "x", "material": MATERIAL_OK},  # material needs the item's game_id
        {"name": "x", "pending": "material", "material": MATERIAL_OK},
        {**GEAR_OK, "material": {"game_id": "c" * 32}},
        {**GEAR_OK, "material": {"entry_type": "equipment"}},
        {**GEAR_OK, "material": {**MATERIAL_OK, "grade": "standard-grade"}},
        {**GEAR_OK, "material": {**MATERIAL_OK, "grade": 2}},
        {**GEAR_OK, "material": {**MATERIAL_OK, "variant": "Cold Iron Weapon (Low-Grade)"}},
        {**GEAR_OK, "material": {**MATERIAL_OK, "entry_type": "spells"}},
        {**GEAR_OK, "material": [MATERIAL_OK]},
        {**GEAR_OK, "material": {}},
        {**GEAR_OK, "attached": [{"name": "spikes", "pending": "link", "material": MATERIAL_OK}]},
    ],
)
def test_the_schema_refuses_a_bad_material(bad):
    with open(SCHEMA) as fp:
        definitions = json.load(fp)["definitions"]
    validator = Draft7Validator({"$ref": "#/definitions/item", "definitions": definitions})
    printed = {"type": "stat_block_section", "subtype": "item"}
    material = {**MATERIAL_OK, "entry_id": str(uuid.uuid4())}
    good = {**GEAR_OK, "material": material, "attached": [{**PIECE_OK, "material": MATERIAL_OK}]}
    assert not list(validator.iter_errors({**printed, **good}))
    assert not list(
        validator.iter_errors(
            {**printed, **GEAR_OK, "material": {"game_id": "c" * 32, "entry_type": "equipment"}}
        )
    )
    assert list(validator.iter_errors({**printed, **bad}))


SPELL_OK = {"game_id": "e" * 32, "entry_type": "spells", "rank": 3}
SCROLL_OK = {**GEAR_OK, "entry_type": "equipment", "variant": "3rd-Level Scroll"}


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "x", "spell": SPELL_OK},  # spell needs the scroll's game_id
        {**GEAR_OK, "spell": SPELL_OK},  # and its variant for the rank
        {"name": "x", "pending": "spell", "spell": SPELL_OK},
        {**SCROLL_OK, "spell": {"game_id": "e" * 32, "entry_type": "spells"}},
        {**SCROLL_OK, "spell": {"entry_type": "spells", "rank": 3}},
        {**SCROLL_OK, "spell": {**SPELL_OK, "entry_type": "equipment"}},
        {**SCROLL_OK, "spell": {**SPELL_OK, "entry_type": "rituals"}},
        {**SCROLL_OK, "spell": {**SPELL_OK, "rank": 0}},
        {**SCROLL_OK, "spell": {**SPELL_OK, "rank": 11}},
        {**SCROLL_OK, "spell": {**SPELL_OK, "rank": "3rd"}},
        {**SCROLL_OK, "spell": {**SPELL_OK, "variant": "x"}},
        {**SCROLL_OK, "spell": [SPELL_OK]},
    ],
)
def test_the_schema_refuses_a_bad_spell(bad):
    with open(SCHEMA) as fp:
        definitions = json.load(fp)["definitions"]
    validator = Draft7Validator({"$ref": "#/definitions/item", "definitions": definitions})
    printed = {"type": "stat_block_section", "subtype": "item"}
    good = {**SCROLL_OK, "spell": {**SPELL_OK, "entry_id": str(uuid.uuid4())}}
    assert not list(validator.iter_errors({**printed, **good}))
    assert list(validator.iter_errors({**printed, **bad}))


def test_a_rerun_keeps_a_spells_entry_id():
    """spell carries the runes' id fields (521-Architect, ow0r 2026-12-30)."""
    g = runpy.run_path(SCRIPT, run_name="pf2_gear")
    entry_ = {**SCROLL_OK, "spell": {**SPELL_OK, "entry_id": "s"}}
    ids = g["stamped_ids"](entry_)
    assert ids[("spells", "e" * 32)] == "s"
    fresh = {**SCROLL_OK, "spell": dict(SPELL_OK)}
    g["keep_ids"](fresh, ids)
    assert fresh["spell"]["entry_id"] == "s"
    named = {"e" * 32: "Fireball (legacy)"}.__getitem__
    assert g["spell_text"](SPELL_OK, named) == "Fireball (legacy) rank 3"


def test_write_sets_a_spell_and_a_rerun_changes_nothing(tree):
    data, path, web = tree
    schema = json.loads((data / "creature.schema.1.4.json").read_text())
    schema = {"$ref": "#/definitions/creature_gear", "definitions": schema["definitions"]}
    schema["definitions"]["creature_gear"] = {
        "properties": {"stat_block": {"properties": {"gear": {"$ref": "#/definitions/gear"}}}}
    }
    text = json.dumps(schema).replace('"pattern": "^[0-9a-f]{32}$", ', "")
    (data / "creature.schema.1.4.json").write_text(text)
    creature = json.loads(path.read_text())
    creature["stat_block"]["gear"] = [entry("wand of fireball", FIREBALL, mods=["5th"])]
    path.write_text(ei.dump(creature))
    assert "1 records written" in _run("--write", str(data), web)
    gear_ = json.loads(path.read_text())["stat_block"]["gear"][0]
    assert gear_["spell"] == {"game_id": "fireball/legacy/119", "entry_type": "spells", "rank": 5}
    text = path.read_text()
    assert "0 records written" in _run("--write", str(data), web)
    assert path.read_text() == text


def test_a_broken_scroll_keeps_differs(resolver):
    fields = resolver.resolve(entry("broken scroll of fireball", FIREBALL), "legacy")[0]
    assert (fields["variant"], fields["differs"]) == ("3rd-Level Scroll", ["broken"])
    e = entry("broken scroll of fireball", FIREBALL, mods=["broken"])
    assert resolver.resolve(e, "legacy")[0]["differs"] == ["broken"]  # once, not twice


def test_a_spell_name_of_two_records_is_unresolved(resolver):
    assert resolver.resolve(entry("wand of twin"), "legacy") == (
        {},
        "unresolved",
        "spell by name: twin: 2 records",
    )


def test_a_spell_link_with_no_record_is_unresolved(resolver):
    e = entry("scroll of fireball", link("fireball", "Spells", 99999))
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "spell link: no record for ('Spells', 99999)",
    )


def test_a_ritual_link_on_another_item_is_unresolved(resolver):
    e = entry("longsword", link("longsword", "Weapons", 5), link("wish", "Rituals", 30))
    assert resolver.resolve(e, "legacy")[1:] == (
        "pending:link",
        "spell link: not a scroll or wand of a spell",
    )


def test_a_holder_with_two_variants_for_the_rank_is_unresolved(resolver, monkeypatch):
    wand = resolver.items.by_link[("Equipment", 368)]
    monkeypatch.setitem(wand.spell_ranks, "Magic Wand (3rd-Level Spell, Again)", 3)
    assert resolver.resolve(entry("wand of fireball", FIREBALL), "legacy") == (
        {},
        "unresolved",
        "holder rank: Magic Wand: no one variant for rank 3",
    )


def test_a_wand_with_two_holder_links_is_read_as_an_item(resolver):
    e = entry("wand of fireball", link("wand", "Equipment", 368), link("wand", "Equipment", 3050))
    assert resolver.resolve(e, "legacy")[1:] == ("pending:link", "base links: 2")


def test_a_rank_in_capitals_reads(resolver):
    e = entry("wand of fireball", FIREBALL, mods=["5TH"])
    assert resolver.resolve(e, "legacy")[0]["spell"]["rank"] == 5


def test_a_scroll_printed_with_a_value_is_valuables_unless_the_price_is_the_records(resolver):
    """G1: the holder record (Scroll) has no price of its own, so a value is valuables."""
    e = entry("scroll of fireball worth 30 gp", FIREBALL)
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "valuables")


def test_two_copies_of_one_spell_must_agree(tmp_path):
    a = dict(SPELLS)["spells/crb/fireball.json"]
    b = {**a, "game-id": "another"}
    data = _tree(tmp_path, [("spells/a/fireball.json", a), ("spells/b/fireball.json", b)])
    with pytest.raises(AssertionError, match="differs from its other copy"):
        Items(data)


def test_a_stand_in_working_as_a_wand_with_modifiers_is_unresolved(resolver):
    """X is read without the modifiers, so "5th" would be lost: a stop, not rank 3."""
    e = entry("ornate rod", mods=["functions as a wand of fireball", "5th"])
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "stand-in as a scroll or wand, with modifiers: ornate rod",
    )
    # a printed value keeps the reason, not valuables
    e = entry("ornate rod worth 5 gp", mods=["functions as a wand of fireball", "5th"])
    assert resolver.resolve(e, "legacy")[1:] == (
        "unresolved",
        "stand-in as a scroll or wand, with modifiers: ornate rod",
    )
    for x in ("a broken wand of fireball", "2 wands of fireball", "a shoddy wand of fireball"):
        e = entry("ornate rod", mods=[f"functions as {x}", "5th"])
        assert resolver.resolve(e, "legacy")[1] == "unresolved", x
    e = entry("ornate rod", mods=["functions as a wand of fireball"])
    assert resolver.resolve(e, "legacy")[0]["variant"] == "Magic Wand (3rd-Level Spell)"


def test_a_stand_in_whose_x_spell_does_not_read_keeps_the_reason(resolver, monkeypatch):
    """X's spell stop is kept: not read as printed, not as valuables."""
    why = "stand-in unresolved: wand of nothing: spell by name: nothing: 0 records"
    e = entry("ornate rod", mods=["functions as a wand of nothing"])
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", why)
    e = entry("ornate rod worth 5 gp", mods=["functions as a wand of nothing"])
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", why)
    monkeypatch.setattr(resolver, "_read_as_printed", lambda *a: pytest.fail("read as printed"))
    e = entry("ornate rod", mods=["functions as a wand of nothing"])
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", why)


def test_ammunition_on_a_scroll_is_unresolved(resolver):
    e = entry("wand of fireball", FIREBALL, mods=["10 sling bullets"])
    assert resolver.resolve(e, "legacy") == (
        {},
        "unresolved",
        "ammunition on a spell item: 10 sling bullets",
    )


def test_a_scroll_linked_to_a_wand_working_as_x_is_not_read_as_x(resolver):
    """The holder-link stop is a SpellUnresolved, so a stand-in does not swallow it."""
    wand = link("wand", "Equipment", 368)
    plain = resolver.resolve(entry("scroll of fireball", wand), "legacy")
    e = entry("scroll of fireball", wand, mods=["functions as a club"])
    assert resolver.resolve(e, "legacy") == plain
    assert plain[1:] == ("pending:link", "holder link: scroll linked to Magic Wand")


def test_a_spell_alternate_link_to_no_record_stops_the_load(tmp_path):
    """A mistyped link only the other record holds would lose a counterpart silently."""
    x = _spell("X", 9998, "remastered", 1, alternates=[("Spells", 9999, "legacy")])
    with pytest.raises(
        AssertionError, match=r"alternate_link to no record: \[\('Spells', 9999\)\]"
    ):
        Items(_tree(tmp_path, [("spells/pc/x.json", x)]))


def test_a_spell_record_with_no_rank_stops_the_run(resolver, monkeypatch):
    spells = resolver.items.spells
    key = ("Spells", 119)
    monkeypatch.setitem(spells, key, spells[key]._replace(rank=None))
    with pytest.raises(AssertionError, match=r"Fireball \(119\): no rank"):
        resolver.resolve(entry("scroll of fireball", FIREBALL), "legacy")


def test_no_holder_record_for_the_edition_stops_the_run(resolver, monkeypatch):
    monkeypatch.setattr(resolver.items, "named", lambda *a: None)
    with pytest.raises(AssertionError, match="no Scroll record for legacy"):
        resolver.resolve(entry("scroll of fireball", FIREBALL), "legacy")


# --- the creature's edition (521-Architect and PM, ow0r 2026-12-31) ---


def _pair(name, game_obj, legacy, remastered, *, renamed=None, lv=(), rv=(), **kw):
    """A legacy record and its remastered counterpart, each linking the other."""
    old = _item(name, game_obj, legacy, "legacy", variants=lv, **kw)
    new = _item(renamed or name, game_obj, remastered, "remastered", variants=rv, **kw)
    old["alternate_link"] = {"aonid": remastered, "game-obj": game_obj, "type": "alternate_link"}
    new["alternate_link"] = {"aonid": legacy, "game-obj": game_obj, "type": "alternate_link"}
    return old, new


def _edition(tmp_path, records, pages=()):
    """A Resolver over just these records (path from the aonid) and these old Weapons pages."""
    data = _tree(
        tmp_path / "data",
        [(f"{ITEM_DIRS[r['game-obj']]}/b/{r['aonid']}.json", r) for r in records],
    )
    for aonid, name in pages:
        os.makedirs(tmp_path / "web" / "Weapons", exist_ok=True)
        page = tmp_path / "web" / "Weapons" / f"Weapons.aspx.ID_{aonid}.html"
        page.write_text(f"<title>{name} - Weapons</title>")
    return Resolver(Items(data), str(tmp_path / "web"))


def _gid(record):
    return {"game_id": record["game-id"], "entry_type": ITEM_DIRS[record["game-obj"]]}


def _grades(base, levels):
    return [(f"{base} ({g})", lvl) for g, lvl in levels]


# The records of the nine cases 521-Architect named, as (legacy, remastered) pairs; the
# variants linked and read are the parametrized rows below.
_STRIKE = [("+1", 2), ("+1 striking", 4), ("+2 striking", 10)]
NAMED = {
    "handwraps": _pair(
        "Handwraps of Mighty Blows",
        "Equipment",
        441,
        3086,
        lv=_grades("Handwraps of Mighty Blows", [("+1", 2), ("+1 Striking", 4)]),
        rv=_grades("Handwraps of Mighty Blows", _STRIKE),
    ),
    "wand": _pair(
        "Magic Wand",
        "Equipment",
        368,
        3050,
        lv=[("Magic Wand (1st-Level Spell)", 3), ("Magic Wand (2nd-Level Spell)", 5)],
        rv=[("Magic Wand (1st-rank Spell)", 3), ("Magic Wand (2nd-rank Spell)", 5)],
    ),
    "healer": _pair(
        "Healer's Tools",
        "Equipment",
        25,
        2727,
        renamed="Healer's Toolkit",
        lv=[("Healer's Tools", 0), ("Healer's Tools (Expanded)", 3)],
        rv=[("Healer's Toolkit", 0), ("Healer's Toolkit (Expanded)", 3)],
    ),
    "repair": _pair(
        "Repair Kit",
        "Equipment",
        43,
        2747,
        renamed="Repair Toolkit",
        lv=[("Repair Kit", 0), ("Repair Kit (Superb)", 3)],
        rv=[("Repair Toolkit", 0), ("Repair Toolkit (Superb)", 3)],
    ),
    "artisan": _pair(
        "Artisan's Tools",
        "Equipment",
        3,
        2703,
        renamed="Artisan's Toolkit",
        lv=[("Artisan's Tools", 0), ("Artisan's Tools (Sterling)", 3)],
        rv=[("Artisan's Toolkit", 0), ("Artisan's Toolkit (Sterling)", 3)],
    ),
    "darkwood": _pair(
        "Darkwood Shield",
        "Equipment",
        312,
        2815,
        renamed="Duskwood Shield",
        category="Shields",
        lv=[(f"Darkwood {f} (Standard-Grade)", 8) for f in ("Buckler", "Shield", "Tower Shield")],
        rv=[(f"Duskwood {f} (Standard-Grade)", 8) for f in ("Buckler", "Shield", "Tower Shield")],
    ),
}


@pytest.mark.parametrize(
    "case, linked, read",
    [
        (
            "handwraps",
            "Handwraps of Mighty Blows (+1 Striking)",
            "Handwraps of Mighty Blows (+1 striking)",
        ),
        ("wand", "Magic Wand (2nd-Level Spell)", "Magic Wand (2nd-rank Spell)"),
        ("healer", "Healer's Tools", "Healer's Toolkit"),
        ("healer", "Healer's Tools (Expanded)", "Healer's Toolkit (Expanded)"),
        ("repair", "Repair Kit", "Repair Toolkit"),
        ("artisan", "Artisan's Tools", "Artisan's Toolkit"),
        ("darkwood", "Darkwood Shield (Standard-Grade)", "Duskwood Shield (Standard-Grade)"),
        ("darkwood", "Darkwood Buckler (Standard-Grade)", "Duskwood Buckler (Standard-Grade)"),
    ],
)
def test_a_variant_is_read_again_on_the_counterpart(tmp_path, case, linked, read):
    old, new = NAMED[case]
    r = _edition(tmp_path, [old, new])
    fields = {**_gid(old), "qty": 1, "variant": linked}
    assert r._in_edition(fields, "remastered") == {**_gid(new), "qty": 1, "variant": read}
    assert r._in_edition({**_gid(new), "qty": 1, "variant": read}, "legacy") == fields


def test_a_variant_that_does_not_read_once_keeps_the_linked_record_and_its_variant(tmp_path):
    old, new = _pair("Lamp", "Equipment", 1, 2, lv=[("Lamp (Bright)", 5)], rv=[("Lamp (Dim)", 6)])
    fields = {**_gid(old), "qty": 1, "variant": "Lamp (Bright)"}
    assert _edition(tmp_path, [old, new])._in_edition(fields, "remastered") == fields


def test_several_at_the_level_and_no_form_match_keep_the_linked_record(tmp_path):
    old, new = _pair(
        "Rod", "Equipment", 1, 2, lv=[("Rod (Iron)", 5)], rv=[("Rod (Oak)", 5), ("Rod (Ash)", 5)]
    )
    fields = {**_gid(old), "qty": 1, "variant": "Rod (Iron)"}
    assert _edition(tmp_path, [old, new])._in_edition(fields, "remastered") == fields


def test_several_at_the_level_on_the_counterpart_take_the_one_with_the_same_form(tmp_path):
    old, new = _pair(
        "Rod", "Equipment", 1, 2, lv=[("Rod (Iron)", 5)], rv=[("Rod (Oak)", 5), ("Rod (Iron)", 5)]
    )
    fields = {**_gid(old), "qty": 1, "variant": "Rod (Iron)"}
    got = _edition(tmp_path, [old, new])._in_edition(fields, "remastered")
    assert got == {**_gid(new), "qty": 1, "variant": "Rod (Iron)"}


def test_several_at_the_level_on_the_linked_record_need_a_form_match(tmp_path):
    old, new = _pair(
        "Stone",
        "Equipment",
        1,
        2,
        lv=[("Stone (Orange Prism)", 5), ("Stone (Amber Sphere)", 5)],
        rv=[("Stone (Peering)", 5)],
    )
    fields = {**_gid(old), "qty": 1, "variant": "Stone (Orange Prism)"}
    assert _edition(tmp_path, [old, new])._in_edition(fields, "remastered") == fields


def test_several_at_the_level_with_the_same_form_keep_the_linked_record(tmp_path):
    old, new = _pair(
        "Rod", "Equipment", 1, 2, lv=[("Rod (Iron)", 5)], rv=[("Rod (Iron)", 5), ("Rod (Iron)", 5)]
    )
    fields = {**_gid(old), "qty": 1, "variant": "Rod (Iron)"}
    assert _edition(tmp_path, [old, new])._in_edition(fields, "remastered") == fields


def test_runes_and_material_move_when_the_item_variant_does_not_read(tmp_path):
    old, new = _pair("Lamp", "Equipment", 1, 2, lv=[("Lamp (Bright)", 5)], rv=[("Lamp (Dim)", 6)])
    rune_l, rune_r = _pair(
        "Striking", "Equipment", 3, 4, lv=[("Striking", 4)], rv=[("Striking", 4)]
    )
    grade = [("Silver Item (Low-Grade)", 2)]
    silver_l, silver_r = _pair("Silver Item", "Equipment", 5, 6, lv=grade, rv=grade)
    r = _edition(tmp_path, [old, new, rune_l, rune_r, silver_l, silver_r])
    fields = {**_gid(old), "qty": 1, "variant": "Lamp (Bright)"}
    got = r._in_edition(
        {
            **fields,
            "runes": [{**_gid(rune_l), "grade": 4}],
            "material": {**_gid(silver_l), "grade": "low"},
        },
        "remastered",
    )
    assert got == {
        **fields,
        "runes": [{**_gid(rune_r), "grade": 4}],
        "material": {**_gid(silver_r), "grade": "low"},
    }


def test_a_material_grade_the_counterpart_lacks_stops_the_run(tmp_path):
    old, new = _pair(
        "Cold Iron Weapon", "Equipment", 16, 17, lv=[("Cold Iron Weapon (Low-Grade)", 2)]
    )
    bow = _item("Shortbow", "Weapons", 10, "remastered")
    r = _edition(tmp_path, [old, new, bow])
    with pytest.raises(AssertionError, match=r"no Cold Iron Weapon \(Low-Grade\)"):
        r._in_edition(
            {**_gid(bow), "qty": 1, "material": {**_gid(old), "grade": "low"}}, "remastered"
        )


def test_a_counterpart_with_variants_where_the_linked_one_had_none_gets_no_variant(tmp_path):
    """Potency Crystal: as any item printed without its grade."""
    old, new = _pair(
        "Potency Crystal",
        "Equipment",
        231,
        2989,
        rv=[("Potency Crystal", 1), ("Potency Crystal (Greater)", 9)],
    )
    r = _edition(tmp_path, [old, new])
    assert r._in_edition({**_gid(old), "qty": 1}, "remastered") == {**_gid(new), "qty": 1}


def test_no_counterpart_keeps_the_linked_record(tmp_path):
    fan = _item("Fighting Fan", "Weapons", 7, "legacy")
    r = _edition(tmp_path, [fan])
    assert r._in_edition({**_gid(fan), "qty": 1}, "remastered") == {**_gid(fan), "qty": 1}


def test_runes_material_ammunition_and_attached_pieces_move_too(tmp_path):
    bow_l, bow_r = _pair("Shortbow", "Weapons", 10, 11)
    arrows_l, arrows_r = _pair("Arrows", "Weapons", 12, 13)
    strike = _grades("Striking", [("Greater", 12)]) + [("Striking", 4)]
    striking_l, striking_r = _pair(
        "Striking", "Equipment", 14, 15, lv=strike, rv=strike, rune="weapon"
    )
    iron_l, iron_r = _pair(
        "Cold Iron Weapon",
        "Equipment",
        16,
        17,
        lv=[("Cold Iron Weapon (Low-Grade)", 2)],
        rv=[("Cold Iron Weapon (Low-Grade)", 2)],
    )
    spikes_l, spikes_r = _pair("Shield Spikes", "Weapons", 18, 19)
    r = _edition(
        tmp_path,
        [
            bow_l,
            bow_r,
            arrows_l,
            arrows_r,
            striking_l,
            striking_r,
            iron_l,
            iron_r,
            spikes_l,
            spikes_r,
        ],
    )

    def fields(bow, striking, iron, arrows, spikes):
        return {
            **_gid(bow),
            "qty": 1,
            "runes": [{**_gid(striking), "grade": 4}],
            "material": {**_gid(iron), "grade": "low"},
            "ammunition": [
                {"name": "arrows", "qty": 20, **_gid(arrows)},
                {"name": "x", "qty": 1, "pending": "ammunition"},
            ],
            "attached": [
                {"name": "shield spikes", **_gid(spikes), "runes": [{**_gid(striking), "grade": 4}]}
            ],
        }

    legacy = fields(bow_l, striking_l, iron_l, arrows_l, spikes_l)
    remastered = fields(bow_r, striking_r, iron_r, arrows_r, spikes_r)
    assert r._in_edition(legacy, "remastered") == remastered
    assert r._in_edition(remastered, "legacy") == legacy
    assert r._in_edition(legacy, "legacy") == legacy


def test_a_rune_printed_without_a_grade_moves_with_none(tmp_path):
    old, new = _pair("Shadow", "Equipment", 14, 15, rune="armor")
    vest = _item("Vest", "Armor", 30, "remastered")
    r = _edition(tmp_path, [old, new, vest])
    got = r._in_edition({**_gid(vest), "qty": 1, "runes": [_gid(old)]}, "remastered")
    assert got == {**_gid(vest), "qty": 1, "runes": [_gid(new)]}


def test_a_rune_grade_the_counterpart_lacks_stops_the_run(tmp_path):
    old, new = _pair(
        "Striking", "Equipment", 14, 15, lv=[("Striking", 4)], rv=[("Striking", 5)], rune="weapon"
    )
    r = _edition(tmp_path, [old, new])
    with pytest.raises(AssertionError, match="no variant at level 4"):
        r._in_edition({**_gid(new), "qty": 1, "runes": [{**_gid(old), "grade": 4}]}, "remastered")


def test_two_counterparts_stop_the_run(tmp_path):
    old, new = _pair("Necklace", "Equipment", 449, 3000)
    other = _item("Eruption", "Equipment", 3020, "remastered")
    other["alternate_link"] = {"aonid": 449, "game-obj": "Equipment", "type": "alternate_link"}
    r = _edition(tmp_path, [old, new, other])
    with pytest.raises(AssertionError, match="2 counterparts in remastered"):
        r._in_edition({**_gid(old), "qty": 1}, "remastered")


def test_a_counterpart_that_does_not_link_back_stops_the_run(tmp_path):
    old = _item("Necklace", "Equipment", 449, "legacy")
    other = _item("Eruption", "Equipment", 3020, "remastered")
    other["alternate_link"] = {"aonid": 449, "game-obj": "Equipment", "type": "alternate_link"}
    r = _edition(tmp_path, [old, other])
    with pytest.raises(AssertionError, match="linked one way only"):
        r._in_edition({**_gid(old), "qty": 1}, "remastered")


def test_a_record_whose_counterpart_does_not_link_back_stops_the_run(tmp_path):
    old = _item("Necklace", "Equipment", 449, "legacy")
    old["alternate_link"] = {"aonid": 3020, "game-obj": "Equipment", "type": "alternate_link"}
    other = _item("Eruption", "Equipment", 3020, "remastered")
    r = _edition(tmp_path, [old, other])
    with pytest.raises(AssertionError, match="linked one way only"):
        r._in_edition({**_gid(old), "qty": 1}, "remastered")


def test_reprint_copies_whose_alternate_links_differ_stop_the_run(tmp_path):
    one = _item("Lamp", "Equipment", 1, "legacy")
    two = {**one, "alternate_link": {"aonid": 2, "game-obj": "Equipment", "type": "alternate_link"}}
    data = _tree(
        tmp_path / "data", [("equipment/a/lamp.json", one), ("equipment/b/lamp.json", two)]
    )
    with pytest.raises(AssertionError, match="alternate_link differs"):
        Items(data)


def test_a_record_in_the_creatures_edition_stays_whatever_it_links(tmp_path):
    """An alternate_link within one edition (as Spells 2421 -> 1418) is not a counterpart."""
    one, two = _pair("Lamp", "Equipment", 1, 2)
    one["edition"] = "remastered"
    one["game-id"] = "lamp-one/remastered"
    r = _edition(tmp_path, [one, two])
    assert r._in_edition({**_gid(one), "qty": 1}, "remastered") == {**_gid(one), "qty": 1}


def test_a_game_id_on_two_types_moves_by_its_entry_type(tmp_path):
    """Griffon Cane is a Weapons page and an Equipment page with one game-id."""
    old, new = _pair("Cane", "Weapons", 228, 229)
    twin = _item("Cane", "Equipment", 1345, "legacy")
    assert twin["game-id"] == old["game-id"]
    r = _edition(tmp_path, [old, new, twin])
    assert r._in_edition({**_gid(old), "qty": 1}, "remastered") == {**_gid(new), "qty": 1}
    assert r._in_edition({**_gid(twin), "qty": 1}, "remastered") == {**_gid(twin), "qty": 1}


def test_two_records_of_one_type_and_game_id_stop_the_run(tmp_path):
    one = _item("Cane", "Weapons", 228, "legacy")
    two = _item("Cane", "Weapons", 300, "legacy")
    with pytest.raises(AssertionError, match="one weapons game_id"):
        _edition(tmp_path, [one, two])


def test_a_counterpart_of_another_type_stops_the_run(tmp_path):
    old, new = _pair("Club", "Weapons", 20, 21)
    new["game-obj"] = "Equipment"
    old["alternate_link"]["game-obj"] = "Equipment"
    new["alternate_link"]["game-obj"] = "Weapons"
    r = _edition(tmp_path, [old, new])
    with pytest.raises(AssertionError, match="another type"):
        r._in_edition({**_gid(old), "qty": 1}, "remastered")


def test_a_link_to_an_id_a_reprint_replaced_names_that_record(tmp_path):
    """Repeating Heavy Crossbow: its legacy page now holds it, so it has no counterpart."""
    bow = _item("Repeating Heavy Crossbow", "Weapons", 4001, "remastered")
    bow["alternate_link"] = {"aonid": 178, "game-obj": "Weapons", "type": "alternate_link"}
    r = _edition(tmp_path, [bow], pages=[(178, "Repeating Heavy Crossbow")])
    assert r._in_edition({**_gid(bow), "qty": 1}, "legacy") == {**_gid(bow), "qty": 1}
    assert r.superseded == {}  # not a gear link: not in the report


def test_an_alternate_link_to_no_record_or_page_stops_the_load(tmp_path):
    bow = _item("Bow", "Weapons", 4001, "remastered")
    bow["alternate_link"] = {"aonid": 178, "game-obj": "Weapons", "type": "alternate_link"}
    with pytest.raises(AssertionError, match=r"alternate_link to no record: \('Weapons', 178\)"):
        _edition(tmp_path, [bow])


def test_resolve_names_the_record_in_the_creatures_edition(tmp_path):
    old, new = _pair("Longsword", "Weapons", 5, 386)
    r = _edition(tmp_path, [old, new])
    fields, status, _ = r.resolve(entry("longsword", link("longsword", "Weapons", 5)), "remastered")
    assert (status, fields) == ("resolved", {**_gid(new), "qty": 1})


# --- the choice print makes for an item whose rules leave one open (PFSRD2-Parser-xr15) ---

_MUTAGEN = _item(
    "Energy Mutagen",
    "Equipment",
    1,
    "legacy",
    variants=[("Energy Mutagen (Moderate)", 3)],
    text="attuned to your choice of one of four energy types: acid, cold, electricity, or fire",
)
_COCKTAIL = _item(
    "Fury Cocktail",
    "Equipment",
    2,
    "remastered",
    variants=[("Fury Cocktail (Moderate)", 6)],
    text="\n* **Skeptical** A splash of bitters gives the drink a more complex flavor",
)


def _resolver_of(tmp_path, *records):
    records = [(f"equipment/a/{i}.json", r) for i, r in enumerate(records)]
    return Resolver(Items(_tree(tmp_path, records)))


@pytest.mark.parametrize(
    "name, edition, variant, choices",
    [
        (
            "moderate acid energy mutagen",
            "legacy",
            "Energy Mutagen (Moderate)",
            {"damage_type": "acid"},
        ),
        (
            "moderate skeptical fury cocktail laced with azarpal poison",
            "remastered",
            "Fury Cocktail (Moderate)",
            {"additive": "skeptical"},
        ),
    ],
)
def test_a_choice_printed_before_the_items_name(tmp_path, name, edition, variant, choices):
    fields, status, reason = _resolver_of(tmp_path, _MUTAGEN, _COCKTAIL).resolve(
        entry(name), edition
    )
    assert (status, fields.get("variant"), fields.get("choices")) == (
        "resolved",
        variant,
        choices,
    ), reason


def test_no_choice_is_printed_on_the_plain_item(tmp_path):
    fields, status, reason = _resolver_of(tmp_path, _COCKTAIL).resolve(
        entry("moderate fury cocktail"), "remastered"
    )
    assert (status, "choices" in fields) == ("resolved", False), reason


def test_a_resistance_items_energy_printed_as_its_modifier(resolver):
    e = entry("moderate potion of resistance", mods=["fire"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, fields["variant"], fields["choices"], reason) == (
        "resolved",
        "Potion of Resistance (Moderate)",
        FIRE,
        "",
    )


@pytest.mark.parametrize(
    "mods", [["fire", "cold"], ["fire; 2"]], ids=["two energies", "not one word"]
)
def test_a_resistance_items_modifier_that_is_not_one_energy_stops_the_parse(resolver, mods):
    e = entry("moderate potion of resistance", mods=mods)
    with pytest.raises(AssertionError, match="are not one energy"):
        resolver.resolve(e, "legacy")


def test_a_cocktails_word_must_be_one_of_its_additives(tmp_path):
    with pytest.raises(AssertionError, match="'the' is none of its options"):
        _resolver_of(tmp_path, _COCKTAIL).resolve(entry("the fury cocktail"), "remastered")


@pytest.mark.parametrize("text", ["firearm or cold", "wildfire or cold"])
def test_an_energy_must_be_named_as_a_word_in_the_records_rules(tmp_path, text):
    ring = _item("Ring of Energy Resistance", "Equipment", 1, "legacy", text=text)
    with pytest.raises(AssertionError, match="'fire' is none of its options"):
        _resolver_of(tmp_path, ring).resolve(entry("ring of fire resistance"), "legacy")


def test_a_choice_on_an_entry_without_a_game_id_is_left_for_its_full_read(resolver):
    assert resolver._choices({"name": "x", "_choice": "fire"}) == {"name": "x"}


@pytest.mark.parametrize("grade", ["lesser", "moderate", "greater"])
def test_a_cocktails_grade_is_not_its_additive(grade):
    assert gear.ITEM_CHOICES[2].fullmatch(f"{grade} fury cocktail") is None


def test_a_stand_ins_energy_rune_after_its_name_is_out_of_order(resolver):
    e = entry("+1 jacket lightning-resistant", mods=["functions as leather armor"])
    assert resolver.resolve(e, "legacy")[1:] == (
        "unresolved",
        "stand-in words out of order: +1 jacket lightning-resistant",
    )


def test_a_remainder_shows_the_energy_as_printed(resolver):
    e = entry("notched +1 fire-resistant leather armor")
    assert resolver.resolve(e, "legacy")[2] == "remainder: notched +1 fire-resistant"


def test_the_report_names_an_attached_pieces_choice():
    g = runpy.run_path(SCRIPT, run_name="pf2_gear")
    piece = {"name": "p", "game_id": "s", "choices": FIRE}
    assert g["attached_text"](piece, str.upper) == "p = S damage_type=fire"


def test_a_printed_choice_that_is_none_of_the_records_options_stops_the_parse(tmp_path):
    ring = _item("Ring of Energy Resistance", "Equipment", 1, "legacy", text="acid or cold")
    with pytest.raises(AssertionError, match="'fire' is none of its options"):
        _resolver_of(tmp_path, ring).resolve(entry("ring of fire resistance"), "legacy")


def test_a_choice_on_a_record_that_takes_none_stops_the_parse(resolver):
    ref = {"game_id": "manacles/legacy", "entry_type": "equipment", "_choice": "fire"}
    with pytest.raises(AssertionError, match="a choice 'fire' printed on a record that takes none"):
        resolver._choices(ref)


def test_an_attached_pieces_choice_is_checked_and_kept(resolver):
    piece = {"name": "ring", "game_id": "ring of energy resistance/legacy"}
    piece |= {"entry_type": "equipment", "qty": 1, "_choice": "fire"}
    fields = resolver._choices({**GEAR_OK, "attached": [piece]})
    assert fields["attached"][0]["choices"] == FIRE and "_choice" not in fields["attached"][0]


RUNE_OK = {"game_id": "c" * 32, "entry_type": "equipment"}


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "x", "choices": FIRE},  # choices needs the item's game_id
        {"name": "x", "pending": "link", "choices": FIRE},
        {**GEAR_OK, "choices": {}},
        {**GEAR_OK, "choices": {"energy": "fire"}},  # the keys are a closed list
        {**GEAR_OK, "choices": {"damage_type": ""}},
        {**GEAR_OK, "choices": {"damage_type": "x" * 101}},
        {**GEAR_OK, "choices": {"damage_type": []}},
        {**GEAR_OK, "choices": {"damage_type": ["fire"] * 21}},
        {**GEAR_OK, "choices": {"damage_type": ["fire", ""]}},
        {**GEAR_OK, "choices": {"damage_type": ["x" * 101]}},
        {**GEAR_OK, "choices": {"damage_type": [3]}},
        {**GEAR_OK, "choices": {"additive": ""}},
        {**GEAR_OK, "choices": {"creature_trait": ""}},
        {**GEAR_OK, "choices": {"damage_type": 3}},
        {**GEAR_OK, "choices": ["fire"]},
        {**GEAR_OK, "runes": [{**RUNE_OK, "choices": {"energy": "fire"}}]},
        {**GEAR_OK, "attached": [{"name": "ring", "pending": "link", "choices": FIRE}]},
        {**GEAR_OK, "attached": [{**PIECE_OK, "choices": {"energy": "fire"}}]},
    ],
)
def test_the_schema_refuses_bad_choices(bad):
    with open(SCHEMA) as fp:
        definitions = json.load(fp)["definitions"]
    validator = Draft7Validator({"$ref": "#/definitions/item", "definitions": definitions})
    printed = {"type": "stat_block_section", "subtype": "item"}
    good = {**GEAR_OK, "choices": {"damage_type": ["fire", "cold"], "additive": "skeptical"}}
    good |= {"runes": [{**RUNE_OK, "choices": {"damage_type": "cold"}}]}
    good |= {"attached": [{**PIECE_OK, "choices": {"creature_trait": "undead"}}]}
    assert not list(validator.iter_errors({**printed, **good}))
    assert list(validator.iter_errors({**printed, **bad}))


def test_a_stand_ins_carried_energy_rune_is_printed_as_it_was(resolver):
    assert resolver._carried("+1 fire-resistant jacket") == "+1 fire-resistant"
    e = entry("+1 fire-resistant jacket", mods=["functions as zzz armor"])
    assert resolver.resolve(e, "legacy")[2] == (
        "stand-in unresolved: +1 fire-resistant zzz armor: no link"
    )


POTIONS = link("potions of resistance", "Equipment", 704)


@pytest.mark.parametrize(
    "name, mods",
    [
        ("2 moderate potions of resistance", ["fire"]),
        ("2 moderate potions of fire resistance", []),
        ("moderate potion of resistance", ["fire", "2"]),
    ],
    ids=["plural with modifier", "plural with name", "other modifiers kept"],
)
def test_a_resistance_potions_energy_keeps_its_count(resolver, name, mods):
    fields, status, reason = resolver.resolve(entry(name, POTIONS, mods=mods), "legacy")
    assert (status, fields["choices"], fields["qty"]) == ("resolved", FIRE, 2), reason


def test_a_plural_resistance_items_modifiers_are_checked(resolver):
    e = entry("moderate potions of resistance", POTIONS, mods=["fire", "cold"])
    with pytest.raises(AssertionError, match="are not one energy"):
        resolver.resolve(e, "legacy")


@pytest.mark.parametrize(
    "name, mods, choice",
    [
        ("ring of energy resistance", ["acid"], "acid"),
        ("charm of resistance", ["fire", "broken"], "fire"),
    ],
)
def test_each_resistance_item_reads_its_energy_modifier(resolver, name, mods, choice):
    fields, status, reason = resolver.resolve(entry(name, mods=mods), "legacy")
    assert (status, fields["choices"]) == ("resolved", {"damage_type": choice}), reason


def test_cold_iron_on_a_resistance_item_is_not_the_energy_cold(resolver):
    fields, status, reason = resolver.resolve(
        entry("charm of resistance", mods=["cold iron"]), "legacy"
    )
    assert (status, "choices" in fields) == ("resolved", False), reason
    assert gear.ENERGY_WORD.search("cold iron") is None and gear.ENERGY_WORD.search("cold")


@pytest.mark.parametrize(
    "name, choices",
    [
        ("infused fury cocktail", None),
        ("infused skeptical fury cocktail", {"additive": "skeptical"}),
    ],
)
def test_infused_is_not_a_cocktails_additive(tmp_path, name, choices):
    fields, status, reason = _resolver_of(tmp_path, _COCKTAIL).resolve(entry(name), "remastered")
    assert (status, fields.get("choices")) == ("resolved", choices), reason


@pytest.mark.parametrize(
    "text",
    ["\nMix **Skeptical** in", "\n* **Skepticals** A splash", "\nMix * **Skeptical** in"],
    ids=["not a list item", "longer label", "not at a line's start"],
)
def test_an_additive_must_be_a_list_items_whole_label(tmp_path, text):
    cocktail = _item(
        "Fury Cocktail",
        "Equipment",
        2,
        "remastered",
        variants=[("Fury Cocktail (Moderate)", 6)],
        text=text,
    )
    with pytest.raises(AssertionError, match="'skeptical' is none of its options"):
        _resolver_of(tmp_path, cocktail).resolve(entry("skeptical fury cocktail"), "remastered")


RINGS = link("rings of energy resistance", "Equipment", 618)
CHARMS = link("charms of resistance", "Equipment", 749)


@pytest.mark.parametrize(
    "name, links",
    [
        ("2 rings of energy resistance", [RINGS]),
        ("2 charms of resistance", [CHARMS]),
        ("2 charms of fire resistance", [link("charms of fire resistance", "Equipment", 749)]),
    ],
)
def test_plural_rings_and_charms_read_their_energy(resolver, name, links):
    mods = [] if "fire" in name else ["fire"]
    fields, status, reason = resolver.resolve(entry(name, *links, mods=mods), "legacy")
    assert (status, fields["choices"], fields["qty"]) == ("resolved", FIRE, 2), reason


@pytest.mark.parametrize("energy", ["acid", "cold", "electricity", "fire", "sonic"])
def test_each_energy_printed_in_a_resistance_items_name(resolver, energy):
    fields, status, reason = resolver.resolve(entry(f"ring of {energy} resistance"), "legacy")
    assert (status, fields["choices"]) == ("resolved", {"damage_type": energy}), reason


@pytest.mark.parametrize("energy", ["acid", "cold", "electricity", "fire"])
def test_each_energy_printed_in_a_mutagens_name(tmp_path, energy):
    resolver = _resolver_of(tmp_path, _MUTAGEN)
    fields, status, reason = resolver.resolve(entry(f"moderate {energy} energy mutagen"), "legacy")
    assert (status, fields["choices"]) == ("resolved", {"damage_type": energy}), reason


@pytest.mark.parametrize(
    "mod, energy",
    [(e, e) for e in ("acid", "cold", "electricity", "fire", "sonic")]
    + [("lightning", "electricity")],
)
def test_each_energy_printed_as_a_resistance_items_modifier(resolver, mod, energy):
    e = entry("moderate potion of resistance", mods=[mod])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, fields["choices"]) == ("resolved", {"damage_type": energy}), reason


@pytest.mark.parametrize(
    "printed, energy",
    [(e, e) for e in ("acid", "cold", "electricity", "fire", "sonic")]
    + [("lightning", "electricity")],
)
@pytest.mark.parametrize("sep", ["-", " "])
def test_each_energy_printed_on_an_energy_resistant_rune(resolver, printed, energy, sep):
    e = entry(f"+1 {printed}{sep}resistant leather armor")
    fields, status, reason = resolver.resolve(e, "legacy")
    assert status == "resolved", reason
    assert fields["runes"][1]["choices"] == {"damage_type": energy}


def test_a_modifier_naming_another_energy_than_the_name_stops_the_parse(resolver):
    with pytest.raises(AssertionError, match=r"modifiers name \['cold'\], not fire"):
        resolver.resolve(entry("ring of fire resistance", mods=["cold"]), "legacy")


@pytest.mark.parametrize("mod", ["fire", "Fire"])
def test_a_modifier_naming_the_names_energy_still_reads(resolver, mod):
    fields, status, reason = resolver.resolve(
        entry("ring of fire resistance", mods=[mod]), "legacy"
    )
    assert (status, fields["choices"]) == ("resolved", FIRE), reason


@pytest.mark.parametrize(
    "name, mods, named, word",
    [
        ("ring of fire resistance", ["Cold"], ["cold"], "fire"),
        ("ring of fire resistance", ["fire or cold"], ["cold", "fire"], "fire"),
        ("ring of fire resistance", ["broken", "cold"], ["cold"], "fire"),
        ("ring of fire resistance", ["lightning"], ["electricity"], "fire"),
        ("moderate acid energy mutagen", ["cold"], ["cold"], "acid"),
    ],
    ids=["capitalised", "two in one modifier", "second modifier", "lightning", "mutagen"],
)
def test_every_energy_in_every_modifier_must_be_the_names(resolver, name, mods, named, word):
    with pytest.raises(AssertionError, match=re.escape(f"modifiers name {named}, not {word}")):
        resolver.resolve(entry(name, mods=mods), "legacy")


def test_lightning_as_a_modifier_is_the_names_electricity(resolver):
    fields, status, reason = resolver.resolve(
        entry("ring of electricity resistance", mods=["lightning"]), "legacy"
    )
    assert (status, fields["choices"]) == ("resolved", {"damage_type": "electricity"}), reason


def test_a_fury_cocktails_modifiers_are_not_checked_for_an_energy(tmp_path):
    fields, status, reason = _resolver_of(tmp_path, _COCKTAIL).resolve(
        entry("skeptical fury cocktail", mods=["cold"]), "remastered"
    )
    assert (status, fields["choices"]) == ("resolved", {"additive": "skeptical"}), reason


def test_a_choice_moves_with_its_item_to_the_creatures_edition(tmp_path):
    rings = _pair("Ring of Energy Resistance", "Equipment", 618, 2618, text=_ENERGIES)
    e = entry("ring of fire resistance", link("ring of fire resistance", "Equipment", 618))
    fields, status, reason = _edition(tmp_path, rings).resolve(e, "remastered")
    assert (status, fields["game_id"], fields["choices"]) == (
        "resolved",
        "ring of energy resistance/remastered",
        FIRE,
    ), reason


def test_a_choice_is_checked_on_the_record_in_the_creatures_edition(tmp_path):
    old, _ = _pair("Ring of Energy Resistance", "Equipment", 618, 2618, text=_ENERGIES)
    _, new = _pair(
        "Ring of Energy Resistance", "Equipment", 618, 2618, text="resistance against acid"
    )
    e = entry("ring of fire resistance", link("ring of fire resistance", "Equipment", 618))
    with pytest.raises(AssertionError, match="'fire' is none of its options"):
        _edition(tmp_path, (old, new)).resolve(e, "remastered")


def test_a_stand_in_keeps_its_choice(resolver):
    e = entry("trinket", mods=["functions as a ring of fire resistance"])
    fields, status, reason = resolver.resolve(e, "legacy")
    assert (status, fields["game_id"], fields["choices"]) == (
        "resolved",
        "ring of energy resistance/legacy",
        FIRE,
    ), reason


def test_an_attached_piece_keeps_its_choice(resolver, monkeypatch):
    monkeypatch.setattr(gear, "ATTACHABLE", re.compile(r"(?:resistance)$"))
    fields, status, reason = resolver.resolve(
        entry("steel shield with ring of fire resistance"), "legacy"
    )
    assert status == "resolved", reason
    assert fields["attached"][0]["choices"] == FIRE


def test_a_capitalised_modifier_is_a_resistance_items_energy(resolver):
    fields, status, reason = resolver.resolve(
        entry("moderate potion of resistance", mods=["Fire"]), "legacy"
    )
    assert (status, fields["choices"]) == ("resolved", FIRE), reason


# Each \b, ^ and $ in the xr15 patterns: a near miss is not the item or its energy
@pytest.mark.parametrize(
    "name, reason",
    [
        ("+1 wildfire resistant leather armor", "remainder: wildfire resistant"),
        ("+1 fire-resistantly leather armor", "remainder: fire-resistantly"),
    ],
)
def test_an_energy_resistant_rune_is_whole_words(resolver, name, reason):
    assert resolver.resolve(entry(name), "legacy")[1:] == ("unresolved", reason)


@pytest.mark.parametrize("mod", ["wildfire", "acidic"])
def test_a_modifier_with_an_energy_inside_a_word_is_no_energy(resolver, mod):
    fields, status, reason = resolver.resolve(
        entry("moderate potion of resistance", mods=[mod]), "legacy"
    )
    assert (status, "choices" in fields) == ("resolved", False), reason


def test_a_modifier_with_cold_before_a_word_that_is_not_iron_is_cold(resolver):
    with pytest.raises(AssertionError, match=r"\['cold ironclad'\] are not one energy"):
        resolver.resolve(entry("moderate potion of resistance", mods=["cold ironclad"]), "legacy")


def test_a_mutagens_energy_is_a_whole_word(tmp_path):
    resolver = _resolver_of(tmp_path, _MUTAGEN)
    e = entry("moderate antacid energy mutagen")
    assert resolver.resolve(e, "legacy")[1:] == ("unresolved", "remainder: antacid")


def test_a_cocktails_grade_is_a_whole_word(tmp_path):
    resolver = _resolver_of(tmp_path, _COCKTAIL)
    with pytest.raises(AssertionError, match="'greaterskeptical' is none of its options"):
        resolver.resolve(entry("greaterskeptical fury cocktail"), "remastered")


def test_fury_cocktails_plural_reads_its_additive(tmp_path):
    e = entry("2 skeptical fury cocktails")
    fields, status, reason = _resolver_of(tmp_path, _COCKTAIL).resolve(e, "remastered")
    assert (status, fields["choices"]) == ("resolved", {"additive": "skeptical"}), reason


_EARRINGS = [
    _item("Earring of Resistance", "Equipment", 901, "legacy"),
    _item("Earring of Energy Resistance", "Equipment", 902, "legacy"),
    _item("Ring of Energy Resistance Band", "Equipment", 903, "legacy"),
]


@pytest.mark.parametrize(
    "name, mods, game_id",
    [
        ("earring of resistance", [], "earring of resistance/legacy"),
        ("earring of energy resistance", ["fire"], "earring of energy resistance/legacy"),
    ],
)
def test_a_word_ending_in_ring_is_not_a_resistance_item(tmp_path, name, mods, game_id):
    fields, status, reason = _resolver_of(tmp_path, *_EARRINGS).resolve(
        entry(name, mods=mods), "legacy"
    )
    assert (status, fields["game_id"], "choices" in fields) == ("resolved", game_id, False), reason


@pytest.mark.parametrize("name", ["earring of fire resistance", "ring of resistance band"])
def test_a_near_miss_of_a_resistance_items_name_is_not_read_as_one(tmp_path, name):
    assert _resolver_of(tmp_path, *_EARRINGS).resolve(entry(name), "legacy")[1:] == (
        "unresolved",
        "no link",
    )
