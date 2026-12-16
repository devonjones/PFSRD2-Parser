"""A real creature parse publishes UMA usage fields, and the schema accepts them (e3hr)."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from pfsrd2 import ability_enrichment
from pfsrd2.ability_enrichment import _walk_abilities
from pfsrd2.creatures import parse_creature, process_offensive_action
from pfsrd2.enrichment import llm_cache
from pfsrd2.monster_family import parse_monster_family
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


def _parse(page, tmp_path, monkeypatch):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    monkeypatch.setenv(llm_cache.DB_PATH_ENV_VAR, str(tmp_path / "llm_cache.db"))
    monkeypatch.setattr(ability_enrichment, "_inline_enrich", False)  # never call a model
    get_enrichment_db_connection().close()
    options = SimpleNamespace(
        stdout=False, dryrun=False, skip_schema=False, output=str(tmp_path), subtype="creature"
    )
    parse_creature(str(_SITE / "Monsters" / f"Monsters.aspx.ID_{page}.html"), options)
    (path,) = (tmp_path / "monsters").rglob("*.json")
    return json.loads(path.read_text())


def _ability(creature, name):
    (ability,) = [a for _, a in _walk_abilities(creature) if a["name"] == name]
    return ability


@needs_site
def test_fuming_sludge_constrict(tmp_path, monkeypatch):
    ability = _ability(_parse(984, tmp_path, monkeypatch), "Constrict")
    assert ability["text"] == "1d8+6 bludgeoning plus 1d8 persistent fire, DC 24"
    assert [(d["formula"], d.get("persistent"), d.get("joiner")) for d in ability["damage"]] == [
        ("1d8+6", None, None),
        ("1d8", True, "plus"),
    ]
    assert ability["saving_throw"][0]["dc"] == 24


@needs_site
def test_megalania_swallow_whole(tmp_path, monkeypatch):
    ability = _ability(_parse(4468, tmp_path, monkeypatch), "Swallow Whole")
    assert ability["text"] == "Large, 2d10+7 bludgeoning, Rupture 16"
    assert ability["target_size"] == {"size": "Large", "or_smaller": False}
    assert ability["rupture"] == 16
    assert [t["name"] for t in ability["traits"]] == ["Attack"]


@needs_site
def test_aurochs_herd_trample_keeps_structured_damage_and_save_modifier(tmp_path, monkeypatch):
    ability = _ability(_parse(3761, tmp_path, monkeypatch), "Trample")
    assert [(d["formula"], d["damage_type"]) for d in ability["damage"]] == [
        ("3d6+6", "bludgeoning")
    ]
    assert ability["trample_strike"]["name"] == "hoof"
    (save,) = ability["saving_throw"]
    assert save["dc"] == 25
    assert [m["name"] for m in save["modifiers"]] == [
        "any creature that fails its save is knocked prone"
    ]
    assert "unparsed_suffix" not in ability


@needs_site
def test_chuul_constrict_is_restricted_to_its_claws(tmp_path, monkeypatch):
    ability = _ability(_parse(81, tmp_path, monkeypatch), "Constrict")
    (save,) = ability["saving_throw"]
    assert save["dc"] == 25
    assert "modifiers" not in save
    assert ability["restricted_to"] == {
        "body_part": "claws",
        "printed": " (grabbed by claws only)",
    }
    assert "unparsed_suffix" not in ability


def _offensive(name):
    section = {"type": "section", "name": name, "text": "1d8, DC 20", "sections": []}
    return process_offensive_action(section, aonid=0)


def _variants(aonid, name):
    text = "<b>Damage</b> 1d8+2 bludgeoning<br/>Axis <b>Damage</b> 1d8+2 slashing"
    section = {"type": "section", "name": name, "text": text, "sections": []}
    return process_offensive_action(section, aonid=aonid)


@pytest.mark.parametrize("aonid", [758, 4541])
def test_planar_incarnation_keeps_every_damage_in_its_text(aonid):
    ability = _variants(aonid, "Planar Incarnation")["ability"]
    assert ability["text"].count("Damage") == 2


@needs_site
@pytest.mark.parametrize("page", [758, 4541])
def test_planar_incarnation_parses_end_to_end(page, tmp_path, monkeypatch):
    ability = _ability(_parse(page, tmp_path, monkeypatch), "Planar Incarnation")
    assert ability["text"].count("Damage") > 1


@pytest.mark.parametrize("aonid, name", [(4541, "Other"), (1, "Planar Incarnation")])
def test_a_repeated_damage_outside_the_allow_list_fails(aonid, name):
    with pytest.raises(AssertionError, match="printed 2 times"):
        _variants(aonid, name)


def test_a_linked_ability_name_keeps_its_link():
    section = _offensive('<a aonid="57" game-obj="MonsterAbilities">Constrict</a>')
    assert section["name"] == "Constrict"
    assert section["ability"]["links"][0]["aonid"] == 57


def test_text_in_the_bold_beside_a_linked_name_fails():
    # Gogiteth and Vanyver printed their Constrict short form inside the bold.
    with pytest.raises(AssertionError, match="besides the linked name"):
        _offensive('<a aonid="57" game-obj="MonsterAbilities">Constrict</a> 3d6+12, DC 32')


@needs_site
def test_a_family_page_publishes_its_usage_fields(tmp_path, monkeypatch):
    """The chimera family's head sections print Constrict and Swallow Whole (z4oe)."""
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    monkeypatch.setenv(llm_cache.DB_PATH_ENV_VAR, str(tmp_path / "llm_cache.db"))
    monkeypatch.setattr(ability_enrichment, "_inline_enrich", False)  # never call a model
    get_enrichment_db_connection().close()
    options = SimpleNamespace(stdout=False, dryrun=False, skip_schema=False, output=str(tmp_path))
    parse_monster_family(
        str(_SITE / "MonsterFamilies" / "MonsterFamilies.aspx.ID_489.html"), options
    )
    (path,) = (tmp_path / "monster_families").rglob("chimera.json")
    usages = {}

    def collect(node):
        if isinstance(node, dict):
            if node.get("universal_monster_ability") and node["name"] in (
                "Constrict",
                "Swallow Whole",
            ):
                usages[node["name"]] = node
            for value in node.values():
                collect(value)
        elif isinstance(node, list):
            for value in node:
                collect(value)

    collect(json.loads(path.read_text()))
    assert usages["Constrict"]["saving_throw"][0]["dc"] == 24
    assert usages["Swallow Whole"]["target_size"]["size"] == "Large"
    assert usages["Swallow Whole"]["rupture"] == 24
