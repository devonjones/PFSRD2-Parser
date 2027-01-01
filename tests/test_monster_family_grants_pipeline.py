"""Grant changes are attached after change enrichment, which never sees them.

The change store's regex categoriser makes garbage effects from these lines
("increasing to 10 at 9th level" as a resistance). A grant change that reached
change_enrichment_pass would be stored, enriched later, and have those effects
merged into it on the next parse (PFSRD2-Parser-s4r5).
"""

import json
import os
import re
import sqlite3
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from pfsrd2 import ability_enrichment, monster_family
from pfsrd2.enrichment import change_extractor
from pfsrd2.monster_family import parse_monster_family
from pfsrd2.schema import get_schema
from pfsrd2.sql import get_db_path
from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR, get_enrichment_db_connection

_SITE = next(
    (
        p / "pfsrd2-web" / "2e.aonprd.com"
        for p in Path(__file__).resolve().parents
        if (p / "pfsrd2-web").is_dir()
    ),
    Path("/nonexistent"),
)
_GHOST = _SITE / "MonsterFamilies" / "MonsterFamilies.aspx.ID_418.html"
needs_site = pytest.mark.skipif(
    not _GHOST.exists() or not os.path.exists(get_db_path("pfsrd2.db")),
    reason="needs pfsrd2-web beside the parser and the pfsrd2.db trait DB",
)


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    """The empty test store would send any ability the regexes miss to the model."""
    monkeypatch.setattr(ability_enrichment, "_inline_enrich", False)


@needs_site
def test_ghost_grants_reach_its_subtype_but_never_the_change_store(tmp_path, monkeypatch):
    store = str(tmp_path / "enrichment.db")
    monkeypatch.setenv(DB_PATH_ENV_VAR, store)
    get_enrichment_db_connection().close()
    options = SimpleNamespace(stdout=False, dryrun=False, skip_schema=False, output=str(tmp_path))
    parse_monster_family(str(_GHOST), options)

    (path,) = (tmp_path / "monster_families").rglob("ghost.json")
    family = json.loads(path.read_text())["monster_family"]
    grants = [
        c
        for st in family["subtypes"]
        for c in st.get("changes", [])
        if c["change_category"] != "abilities"
    ]
    assert [c["change_category"] for c in grants] == ["immunities", "resistances"]
    assert len(grants[0]["effects"]) == 7
    assert [e["item"]["value"] for e in grants[1]["effects"]] == [5, 10, 15]

    conn = sqlite3.connect(store)
    texts = [r[0] for r in conn.execute("SELECT raw_json FROM change_records")]
    conn.close()
    assert texts, "the store control: ghost's other changes should be stored"
    assert not [t for t in texts if "Immunities" in t or "Resistances" in t]


@needs_site
def test_ghost_family_changes_grant_its_abilities_and_immunities(tmp_path, monkeypatch, capsys):
    # 521Studios-g8mx: the engine applies only the family's changes
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    get_enrichment_db_connection().close()
    options = SimpleNamespace(stdout=False, dryrun=False, skip_schema=False, output=str(tmp_path))
    parse_monster_family(str(_GHOST), options)

    (path,) = (tmp_path / "monster_families").rglob("ghost.json")
    struct = json.loads(path.read_text())
    changes = struct["monster_family"]["changes"]
    granted = [e["item"] for c in changes for e in c.get("effects", []) if _adds_inline(e)]
    printed = dict(_abilities_by_section(struct["sections"]))["Ghost Abilities"]
    assert "Fly Speed" in [a["name"] for a in printed]
    assert granted == [a for a in printed if a["name"] != "Fly Speed"]
    assert [c.get("change_category") for c in changes].count("immunities") == 1
    assert "Ghost: not granted (choice list): Special Abilities" in capsys.readouterr().err


@needs_site
@pytest.mark.parametrize("aonid", [51, 418])
def test_a_ghosts_fly_speed_changes_the_speed(aonid, tmp_path, monkeypatch):
    changes = _family_page(aonid, tmp_path, monkeypatch)["monster_family"]["changes"]
    effects = [e for c in changes for e in c.get("effects", [])]
    assert "Fly Speed" not in [e["item"]["name"] for e in effects if _adds_inline(e)]
    assert [e["operation"] for e in effects if ".speed." in e["target"]] == [
        "replace_highest_with",
        "replace",
        "remove_all_except",
    ]


def _parse_page(path, tmp_path, monkeypatch):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    get_enrichment_db_connection().close()
    options = SimpleNamespace(stdout=False, dryrun=False, skip_schema=False, output=str(tmp_path))
    parse_monster_family(str(path), options)
    (path,) = (tmp_path / "monster_families").rglob("*.json")
    return json.loads(path.read_text())


def _family_page(aonid, tmp_path, monkeypatch):
    return _parse_page(str(_GHOST).replace("ID_418", f"ID_{aonid}"), tmp_path, monkeypatch)


def _adds_inline(effect):
    return effect["operation"] == "add_items" and "item" in effect


def _abilities_by_section(sections):
    for section in sections:
        yield section["name"], section.get("abilities", [])
        yield from _abilities_by_section(section.get("sections", []))


@needs_site
@pytest.mark.parametrize(
    "aonid, granted, picked",
    [
        (624, [], ["Swarm Strider Abilities", "Swarms of Different Forms"]),
        (664, ["Blackfrost"], ["Blackfrost Dead Abilities"]),
        (333, ["Blackfrost"], ["Blackfrost Dead Abilities"]),
        (339, "Harrowkin Abilities", []),
    ],
)
def test_a_family_grants_each_ability_at_most_once(aonid, granted, picked, tmp_path, monkeypatch):
    struct = _family_page(aonid, tmp_path, monkeypatch)
    changes = struct["monster_family"]["changes"]
    effects = [e for c in changes for e in c.get("effects", [])]
    assert not [e for e in effects if "source" in e]
    assert not [c for c in changes if "abilities" in c]
    by_section = dict(_abilities_by_section(struct["sections"]))
    outright = [e["item"] for e in effects if _adds_inline(e)]
    if isinstance(granted, str):
        assert outright == by_section[granted]
    else:
        assert [a["name"] for a in outright] == granted
    inline = [
        e["item"]
        for s in effects
        if s["operation"] == "select"
        for o in s["selection"]["options"]
        for e in o["effects"]
        if _adds_inline(e)
    ]
    # after every pass, the option's ability is still the section's
    assert inline == [a for section in picked for a in by_section[section]]
    names = [a["name"] for a in outright + inline]
    assert len(set(names)) == len(names)
    assert not [a["name"] for a in inline if a["name"].endswith(":")]


def _resistance_at(changes, level):
    """What the engine gives: changes in order, each condition read as patched so far."""
    got = []
    for change in changes:
        if re.search(r"increase the creature's level by 2", change["text"], re.I):
            level += 2
        for effect in change.get("effects", []):
            if effect["target"].endswith(".resistances"):
                spans = re.findall(r"level (<=|>=) (\d+)", effect["conditional"])
                assert spans
                if all(level <= int(n) if op == "<=" else level >= int(n) for op, n in spans):
                    got.append(effect["item"]["value"])
    return got


_GROWING = "all damage 5. This resistance increases to 10 at 9th level and 15 at 16th level."
_GHOST_STEPS = [(6, [5]), (7, [10]), (13, [10]), (14, [15])]


def test_a_growing_resistance_reads_the_new_ghosts_level():
    grant = monster_family._grant_change({"name": "Resistances", "text": _GROWING})
    section = {"name": "Ghost Abilities", "_granted": True, "_grants": [grant]}
    level = {"text": "Increase the creature's level by 2.", "change_category": "level"}
    struct = {"name": "Ghost", "monster_family": {"changes": [level], "subtypes": [section]}}
    monster_family._attach_grant_changes(struct)
    monster_family._level_changes_last(struct)
    changes = struct["monster_family"]["changes"]
    assert [(n, _resistance_at(changes, n)) for n, _ in _GHOST_STEPS] == _GHOST_STEPS


@pytest.mark.parametrize("line, fails", [("cold 5", False), (_GROWING, True)])
def test_level_steps_in_a_family_with_a_level_table_fail_loudly(line, fails):
    grant = monster_family._grant_change({"name": "Resistances", "text": line})
    section = {"name": "Ghost Abilities", "_granted": True, "_grants": [grant]}
    family = {"adjustments": [{"starting_level": "1-5"}], "changes": [], "subtypes": [section]}
    struct = {"name": "Ghost", "monster_family": family}
    with pytest.raises(AssertionError, match="level table") if fails else nullcontext():
        monster_family._attach_grant_changes(struct)
    assert (family["changes"] == [grant]) != fails


@needs_site
@pytest.mark.parametrize("aonid", [51, 418])
def test_each_ghost_pages_resistance_reads_the_new_ghosts_level(aonid, tmp_path, monkeypatch):
    changes = _family_page(aonid, tmp_path, monkeypatch)["monster_family"]["changes"]
    assert [(n, _resistance_at(changes, n)) for n, _ in _GHOST_STEPS] == _GHOST_STEPS


@needs_site
@pytest.mark.parametrize("aonid, cure", [(664, "cleanse affliction"), (333, "remove curse")])
def test_blackfrost_dead_bear_the_curse_of_their_own_book(aonid, cure, tmp_path, monkeypatch):
    changes = _family_page(aonid, tmp_path, monkeypatch)["monster_family"]["changes"]
    effects = [e for c in changes for e in c.get("effects", [])]
    (curse,) = [e["item"] for e in effects if _adds_inline(e)]
    assert f"*{cure}*" in curse["text"]
    assert [s["text"] for s in curse["stages"]] == [
        "4d6 cold damage (1 minute)",
        "weakness to cold 5 and drained 1 (1 day)",
        "weakness to cold 10 and drained 2 (1 day)",
    ]
    definitions = get_schema("monster_family.schema.json")["definitions"]
    jsonschema.validate(curse, {"$ref": "#/definitions/ability", "definitions": definitions})


@needs_site
def test_swarm_strider_protections_fit_the_printed_striders(tmp_path, monkeypatch):
    changes = _family_page(624, tmp_path, monkeypatch)["monster_family"]["changes"]
    effects = [e for c in changes for e in c.get("effects", []) if "conditional" in e]
    names = ["physical", "poison", "area damage", "splash damage"]
    # Worm Prophet is level 12, Thousand Thieves 16 (Monster Core 2)
    for span, value in ((">= 10 && $.creature_type.level <= 14", 10), (">= 15 && ", 15)):
        at = [e["item"] for e in effects if span in e["conditional"]]
        assert [(i["name"], i["value"]) for i in at] == [(n, value) for n in names]


@needs_site
@pytest.mark.parametrize("aonid", [333, 664])
def test_a_picked_abilitys_damage_grows_with_the_creature(aonid, tmp_path, monkeypatch):
    # only inline enrichment finds the damage; its regexes do, so stub the model
    monkeypatch.setattr(ability_enrichment, "_inline_enrich", True)
    no_answer = {
        llm_type: (lambda *_: None, field)
        for llm_type, field in ability_enrichment.LLM_TYPE_FIELDS.items()
    }
    monkeypatch.setattr(ability_enrichment, "llm_extractors", lambda: no_answer)
    mf = _family_page(aonid, tmp_path, monkeypatch)["monster_family"]
    for changes in (mf["changes"], mf["subtypes"][0]["changes"]):
        (select,) = [e for c in changes for e in c.get("effects", []) if "selection" in e]
        # a list: the family's and the subtype's options must not share effects,
        # or each would be scaled twice
        at_level_9 = [
            (o["name"], e["value"])
            for o in select["selection"]["options"]
            for e in o["effects"]
            if e.get("conditional") == "$.creature_type.level >= 9 && $.creature_type.level <= 9"
        ]
        assert at_level_9 == [("Mindburning Gaze", "9d4"), ("Shattering Death", "9d8")]


@needs_site
def test_a_granted_abilitys_damage_grows_with_the_creature(tmp_path, monkeypatch):
    monkeypatch.setattr(ability_enrichment, "_inline_enrich", True)
    no_answer = {
        llm_type: (lambda *_: None, field)
        for llm_type, field in ability_enrichment.LLM_TYPE_FIELDS.items()
    }
    monkeypatch.setattr(ability_enrichment, "llm_extractors", lambda: no_answer)
    # the empty test store has classified nothing
    monkeypatch.setattr(monster_family, "_grant_target", lambda *_: "$.defense.automatic_abilities")
    changes = _family_page(581, tmp_path, monkeypatch)["monster_family"]["changes"]
    (grant,) = [
        c
        for c in changes
        if c.get("change_category") == "abilities"
        and any(e["operation"] not in ("fill", "raise_to", "select") for e in c["effects"])
    ]
    # the empty store gives the family's level increase no effect, so nothing shifts
    at_level_3 = [
        e["value"]
        for e in grant["effects"]
        if e.get("conditional") == "$.creature_type.level >= 3 && $.creature_type.level <= 3"
    ]
    assert at_level_3 == ["3d6"]


@needs_site
def test_read_the_cards_keeps_its_suits(tmp_path, monkeypatch):
    struct = _family_page(339, tmp_path, monkeypatch)
    abilities = dict(_abilities_by_section(struct["sections"]))["Harrowkin Abilities"]
    (cards,) = [a for a in abilities if a["name"] == "Read the Cards"]
    for suit in ("Hammers", "Keys", "Shields", "Books", "Stars", "Crown"):
        assert f"* **{suit}** The harrowkin" in cards["effect"]
    # The suits are one pick at the end, and no change of their own
    _own, picks = struct["monster_family"]["changes"]
    assert [e["operation"] for e in picks["effects"]] == ["select"]


@needs_site
def test_divine_warden_picks_a_holy_or_unholy_trait(tmp_path, monkeypatch):
    # the real store's creature types include both; the empty test store has none
    monkeypatch.setattr(change_extractor, "_CREATURE_TYPES_CACHE", {"holy", "unholy"})
    changes = _family_page(581, tmp_path, monkeypatch)["monster_family"]["changes"]
    selects = [e for c in changes for e in c.get("effects", []) if e.get("operation") == "select"]
    (select,) = [e for e in selects if e["target"] == "$.creature_type.traits"]
    options = select["selection"]["options"]
    assert [o["name"] for o in options] == ["Holy", "Unholy"]
    for option in options:
        type_list, badge = option["effects"]
        assert type_list["target"] == "$.creature_type.creature_types"
        assert badge["target"] == "$.creature_type.traits"
        assert {e["operation"] for e in option["effects"]} == {"add_item"}
        assert badge["item"]["name"] == option["name"]


@needs_site
def test_a_vampires_lists_stay_in_their_abilities(tmp_path, monkeypatch):
    # PFSRD2-Parser-0vms: the bat's Speed was a change of every vampire
    page = _family_page(480, tmp_path, monkeypatch)
    changes = page["monster_family"]["changes"]
    items = ("Compulsions", "Revulsion", "Stake", "Sunlight", "Bat")
    assert not [c["text"] for c in changes if any(f"**{i}**" in c["text"] for i in items)]
    granted = [e["item"] for c in changes for e in c.get("effects", []) if "item" in e]
    (weak,) = [a for a in granted if a["name"] == "Vampire Vulnerabilities"]
    assert all(f"**{i}**" in weak["text"] for i in items[:4])
    (true,) = [s for s in page["sections"] if s["name"] == "True Vampire Abilities"]
    (shape,) = [a for a in true["abilities"] if a["name"] == "Change Shape"]
    assert "**Bat**" in shape["text"]


def parse_edited_page(aonid, edit, tmp_path, monkeypatch):
    """The record of a family page's copy, after edit(html)."""
    page = _GHOST.with_name(_GHOST.name.replace("ID_418", f"ID_{aonid}"))
    copy = tmp_path / page.name
    copy.write_text(edit(page.read_text(encoding="utf-8")), encoding="utf-8")
    return _parse_page(copy, tmp_path, monkeypatch)


@needs_site
def test_a_renamed_harrowkin_section_fails_loudly(tmp_path, monkeypatch):
    def rename(html):
        printed = "Harrowkin Abilities</h"
        assert printed in html
        return html.replace(printed, "Harrowkin Powers</h")

    with pytest.raises(AssertionError, match="no abilities in a section named"):
        parse_edited_page(339, rename, tmp_path, monkeypatch)
