"""pfsrd2.gear: a gear entry's printed name, links and modifiers -> the item fields (PFSRD2-Parser-ow0r).

The item records here are small stand-ins written to a temporary pfsrd2-data tree; each
test names the printed shape it pins (the 2026-12-25 contract comments on the bead).
"""

import contextlib
import io
import json
import os
import runpy
import sys
import uuid
from unittest import mock

import pytest

from pfsrd2 import entry_ids as ei
from pfsrd2 import gear
from pfsrd2.gear import Items, Resolver, bad_splits, old_page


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
):
    sb = {"item_category": category}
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
            [("Striking", 4), ("Striking (Greater)", 12)],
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
            [("Staff of Fire", 3), ("Staff of Fire (Greater)", 8)],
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
    ("equipment/crb/scroll.json", _item("Scroll", "Equipment", 40, "legacy", "Consumables")),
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
        "<title>Bola - Weapons</title><b>Source</b> <a href='x'><i>GM pg. 120</i></a>"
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


def test_a_legacy_link_on_a_remastered_creature_is_not_swapped(resolver):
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
    # Limit 1: only the item itself. Flaming has only graded variants here.
    e = entry("flaming longsword", link("longsword", "Weapons", 5))
    assert resolver.resolve(e, "legacy")[1:] == ("pending:link", "remainder: flaming")


def test_no_grade_printed_on_a_priced_record_is_reported(resolver):
    # Limit 2: a record with a price of its own and variants is a thing in itself.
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


def test_scroll_with_only_a_spell_link_is_pending_spell(resolver):
    e = entry("scroll of fireball", link("fireball", "Spells", 119))
    assert resolver.resolve(e, "legacy")[1] == "pending:spell"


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
        ("rusty longsword", [link("longsword", "Weapons", 5)], "remainder: rusty"),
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
    assert resolver.resolve(e, "legacy") == ({}, "unresolved", "remainder: rusty")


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
    assert page == {"name": "Bola", "path": "weapons/gm/bola.json", "level": None, "price": "5 sp"}


def test_corpus_entry_resolves_only_on_one_exact_name_and_edition(resolver):
    assert resolver.resolve(entry("Dart", mods=["3"]), "legacy", corpus=True)[0] == {
        "game_id": "dart/legacy",
        "qty": 3,
    }
    assert resolver.resolve(entry("Longsword"), "remastered", corpus=True)[0]["game_id"] == (
        "longsword/remastered"
    )
    assert resolver.resolve(entry("Bola"), "legacy", corpus=True)[1] == "pending:link"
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
    assert resolver.resolve(entry("+1 striking glaive", STRIKING), "legacy")[2] == "no base link"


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


def test_scrolls_with_a_number_are_pending_spell(resolver):
    e = entry("3 scrolls of fireball", link("fireball", "Spells", 119))
    assert resolver.resolve(e, "legacy")[1] == "pending:spell"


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
    gear_fields = ("game_id", "entry_type", "qty", "variant", "runes", "ammunition", "pending")
    for e in gear:
        for f in gear_fields:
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


def test_a_grade_after_the_name(resolver):
    e = entry("healing potion lesser", link("healing potion lesser", "Equipment", 186))
    assert resolver.resolve(e, "legacy")[0]["variant"] == "Healing Potion (Lesser)"


def test_times_n_is_qty(resolver):
    e = entry("dart", link("dart", "Weapons", 4), mods=["×8"])
    assert resolver.resolve(e, "legacy")[0]["qty"] == 8


def test_a_scroll_linked_to_the_scroll_record_is_pending_spell(resolver):
    e = entry("scrolls of fireball", link("scrolls of fireball", "Equipment", 186))
    assert resolver.resolve(e, "legacy")[1] == "pending:spell"


def test_a_deity_printed_without_a_link(resolver):
    e = entry("religious symbol of Gyronna", link("religious symbol of Gyronna", "Equipment", 41))
    assert resolver.resolve(e, "legacy")[1] == "resolved"
    worth = entry(
        "religious symbol of Bokrug worth 150 gp",
        link("religious symbol of Bokrug worth 150 gp", "Equipment", 41),
    )
    assert resolver.resolve(worth, "legacy")[1] == "pending:link"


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
    arrow = entry("arrow with dart poison", link("dart", "Weapons", 4))
    assert resolver.resolve(arrow, "legacy")[1] == "pending:link"


def test_look_words_are_dropped_and_rules_words_are_not(resolver):
    battered = entry("battered wooden dart", link("dart", "Weapons", 4))
    assert resolver.resolve(battered, "legacy")[0]["game_id"] == "dart/legacy"
    for word in ("broken", "shoddy", "large", "countless"):
        e = entry(f"{word} dart", link("dart", "Weapons", 4))
        assert resolver.resolve(e, "legacy")[1] == "pending:link", word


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
    flask["entry_id"] = str(uuid.uuid4())  # a stale id on an entry that names nothing
    path.write_text(ei.dump(stamped))
    _run("--write", str(data), web)
    after = json.loads(path.read_text())["stat_block"]["gear"]
    assert after[0]["entry_id"] == bow["entry_id"]
    assert after[0]["runes"][0]["entry_id"] == bow["runes"][0]["entry_id"]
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
    assert fields["ammunition"] == [{"name": "arrows", "qty": 20, "pending": "ammunition"}]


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
    for sub in ("armor", "equipment", "shields"):
        os.makedirs(data / sub)
    (data / "weapons" / "crb" / "dart.json").write_text(
        json.dumps(dict(RECORDS)["weapons/crb/dart.json"])
    )
    assert [i.name for i in Items(str(data)).by_link.values()] == ["Dart"]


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
    ],
)
def test_the_schema_refuses_partial_or_mixed_gear(item):
    from jsonschema import Draft7Validator

    with open(SCHEMA) as fp:
        definitions = json.load(fp)["definitions"]
    validator = Draft7Validator({"$ref": "#/definitions/item", "definitions": definitions})
    printed = {"type": "stat_block_section", "subtype": "item"}
    ok = {"name": "x", "game_id": "a" * 32, "entry_type": "weapons", "qty": 1}
    assert not list(validator.iter_errors({**printed, **ok}))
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
    assert len(rows) == 4 and rows[0][-1] == "link case"
    assert rows[1][7] == "Composite Longbow [composite longbow/legacy]"
