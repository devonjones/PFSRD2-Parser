"""A nymph queen loses her ward's ability and gains a druid's spells (PFSRD2-Parser-i48u.10)."""

import json
import os
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from pfsrd2 import ability_enrichment, creatures, monster_family, nymphs
from pfsrd2.creatures import parse_creature
from pfsrd2.enrichment import llm_cache
from pfsrd2.monster_family import (
    _DRUID_SPELLS,
    _LOSES_WARD,
    _nymph_queen_pass,
    parse_monster_family,
)
from pfsrd2.nymphs import ward_abilities_pass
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
needs_site = pytest.mark.skipif(
    not _SITE.exists() or not os.path.exists(get_db_path("pfsrd2.db")),
    reason="needs pfsrd2-web beside the parser and the pfsrd2.db trait DB",
)


def _struct(name="Nymph", ward=_LOSES_WARD, spells=_DRUID_SPELLS):
    change = {"text": f"Nymph queens {ward} (such as a dryad's tree dependent ability)."}
    return {
        "monster_family": {"name": name, "changes": [change]},
        "sections": [{"name": "Nymph Queens", "sections": [{"text": f"A queen. {spells} More."}]}],
    }


def test_queen_loses_each_ward_ability_by_its_own_name():
    struct = _struct()
    _nymph_queen_pass(struct)
    change = struct["monster_family"]["changes"][0]
    effects = change["effects"]
    assert change["change_category"] == "abilities"
    assert {e["operation"] for e in effects} == {"remove_item"}
    assert [(e["name"], e["target"]) for e in effects] == [
        ("Tree Dependent", "$.defense.automatic_abilities"),
        ("Water Dependent", "$.defense.automatic_abilities"),
        ("Sunset Dependent", "$.defense.automatic_abilities"),
        ("Cavern Dependent", "$.defense.automatic_abilities"),
        ("Solstice Dependent", "$.defense.automatic_abilities"),
        ("Starlight Dependent", "$.defense.automatic_abilities"),
        ("Ocean Dependency", "$.interaction_abilities"),
    ]


def test_queen_gains_the_printed_druid_spells_as_an_ability():
    struct = _struct()
    _nymph_queen_pass(struct)
    change = struct["monster_family"]["changes"][-1]
    (effect,) = change["effects"]
    assert change["text"] == _DRUID_SPELLS
    assert change["change_category"] == "abilities"
    assert effect["target"] == "$.offense.offensive_actions"
    assert effect["item"]["name"] == "Primal Prepared Spells"
    assert effect["item"]["ability_category"] == "offensive"
    assert effect["item"]["text"] == "She gains primal prepared spells as a druid of her level."


@pytest.mark.parametrize(
    "struct",
    [
        _struct(ward="keep their wards"),
        _struct(spells="She casts spells."),
        _struct(name="Dryad"),
    ],
)
def test_other_wording_or_another_family_fails(struct):
    with pytest.raises(AssertionError, match="druid spell sentences"):
        _nymph_queen_pass(struct)


def test_a_ward_sentence_with_effects_already_fails():
    struct = _struct()
    struct["monster_family"]["changes"][0]["effects"] = [{}]
    with pytest.raises(AssertionError, match="already has effects"):
        _nymph_queen_pass(struct)


def test_another_family_is_left_alone():
    struct = _struct(name="Ghoul", ward="eat", spells="")
    del struct["sections"]  # some family pages have none
    before = repr(struct)
    _nymph_queen_pass(struct)
    assert repr(struct) == before


def _creature(name, category="automatic", types=("Fey", "Nymph")):
    lists = defaultdict(list)
    lists[category] = [{"subtype": "ability", "name": n} for n in ("Tied to the Land", name)]
    offensive = [{"offensive_action_type": "ability", "ability": a} for a in lists["offensive"]]
    stat_block = {
        "name": "Test",
        "creature_type": {"creature_types": list(types)},
        "defense": {
            "automatic_abilities": lists["automatic"],
            "reactive_abilities": lists["reactive"],
            "hitpoints": [{"automatic_abilities": lists["hp"]}],
        },
        "offense": {"offensive_actions": [{"offensive_action_type": "attack"}, *offensive]},
        "interaction_abilities": lists["interaction"],
        "statistics": {"languages": {"communication_abilities": lists["communication"]}},
        "senses": {"special_senses": lists["sense"]},
    }
    return {"stat_block": stat_block}


@pytest.mark.parametrize(
    "creature",
    [
        _creature("Tree Dependent"),
        _creature("Ocean Dependency", "interaction"),
        _creature("Woodland Dependent", types=("Fey",)),
    ],
)
def test_known_wards_and_other_creatures_pass(creature):
    ward_abilities_pass(creature)


@pytest.mark.parametrize(
    "creature",
    [
        _creature("Glacier Dependent"),
        _creature("Glacier Dependency"),
        _creature("Glacier Dependence"),
        _creature("Tree Dependent", "interaction"),
        _creature("Glacier Dependent", "reactive"),
        _creature("Glacier Dependent", "offensive"),
        _creature("Glacier Dependent", "hp"),
        _creature("Glacier Dependent", "communication"),
        _creature("Glacier Dependent", "sense"),
    ],
)
def test_a_nymph_with_an_unlisted_ward_fails(creature):
    with pytest.raises(AssertionError, match="WARD_ABILITIES"):
        ward_abilities_pass(creature)


def test_a_creature_without_types_or_an_ability_without_a_name_fails():
    creature = _creature("Tree Dependent")
    del creature["stat_block"]["defense"]["automatic_abilities"][0]["name"]
    with pytest.raises(KeyError, match="name"):
        ward_abilities_pass(creature)
    creature["stat_block"]["creature_type"] = {}
    with pytest.raises(KeyError, match="creature_types"):
        ward_abilities_pass(creature)


def _steps_run(monkeypatch, module, function, *args):
    """The module's own functions that the function calls, each replaced by a stub."""
    calls = []
    for name in function.__code__.co_names:
        if callable(vars(module).get(name)):
            stub = lambda *a, _name=name, **k: calls.append(_name) or _STUB  # noqa: E731
            monkeypatch.setattr(module, name, stub)
    function(*args)
    return calls


_STUB = {"name": "Test", "monster_family": {}, "stat_block": {}}


def test_the_family_parse_runs_the_queen_pass(monkeypatch):
    options = SimpleNamespace(stdout=False, dryrun=True, skip_schema=True)
    calls = _steps_run(
        monkeypatch, monster_family, monster_family._parse_monster_family, "77", options
    )
    assert "_nymph_queen_pass" in calls


def test_the_creature_parse_runs_the_ward_check(monkeypatch):
    options = SimpleNamespace(skip_schema=True)
    calls = _steps_run(monkeypatch, creatures, creatures._finish_creature, dict(_STUB), options)
    assert "ward_abilities_pass" in calls


@pytest.fixture
def options(tmp_path, monkeypatch):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    monkeypatch.setenv(llm_cache.DB_PATH_ENV_VAR, str(tmp_path / "llm_cache.db"))
    monkeypatch.setattr(ability_enrichment, "_inline_enrich", False)  # never call a model
    get_enrichment_db_connection().close()
    return SimpleNamespace(
        stdout=False, dryrun=False, skip_schema=False, output=str(tmp_path), subtype="creature"
    )


@needs_site
@pytest.mark.parametrize("page", [77, 449])
def test_the_family_page_gets_both_changes(page, options, tmp_path):
    path = _SITE / "MonsterFamilies" / f"MonsterFamilies.aspx.ID_{page}.html"
    parse_monster_family(str(path), options)
    (written,) = (tmp_path / "monster_families").rglob("nymph.json")
    family = json.loads(written.read_text())["monster_family"]
    effects = [e for c in family["changes"] for e in c.get("effects", [])]
    removed = [e["name"] for e in effects if e["operation"] == "remove_item"]
    added = [e["item"]["name"] for e in effects if e["operation"] == "add_items"]
    assert set(nymphs.WARD_ABILITIES) <= set(removed)
    assert "Primal Prepared Spells" in added


@needs_site
def test_a_creature_page_is_checked(options, monkeypatch):
    monkeypatch.delitem(nymphs.WARD_ABILITIES, "Tree Dependent")
    with pytest.raises(AssertionError, match="add 'Tree Dependent'"):
        parse_creature(str(_SITE / "Monsters" / "Monsters.aspx.ID_3112.html"), options)
