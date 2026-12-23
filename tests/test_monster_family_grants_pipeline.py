"""Grant changes are attached after change enrichment, which never sees them.

The change store's regex categoriser makes garbage effects from these lines
("increasing to 10 at 9th level" as a resistance). A grant change that reached
change_enrichment_pass would be stored, enriched later, and have those effects
merged into it on the next parse (PFSRD2-Parser-s4r5).
"""

import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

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


@needs_site
def test_ghost_grants_reach_its_subtype_but_never_the_change_store(tmp_path, monkeypatch):
    from pfsrd2.monster_family import parse_monster_family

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
    assert "effects" not in grants[1]

    conn = sqlite3.connect(store)
    texts = [r[0] for r in conn.execute("SELECT raw_json FROM change_records")]
    conn.close()
    assert texts, "the store control: ghost's other changes should be stored"
    assert not [t for t in texts if "Immunities" in t or "Resistances" in t]


@needs_site
def test_ghost_family_changes_grant_its_abilities_and_immunities(tmp_path, monkeypatch, capsys):
    # 521Studios-g8mx: the engine applies only the family's changes
    from pfsrd2.monster_family import parse_monster_family

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    get_enrichment_db_connection().close()
    options = SimpleNamespace(stdout=False, dryrun=False, skip_schema=False, output=str(tmp_path))
    parse_monster_family(str(_GHOST), options)

    (path,) = (tmp_path / "monster_families").rglob("ghost.json")
    changes = json.loads(path.read_text())["monster_family"]["changes"]
    sources = [e["source"] for c in changes for e in c.get("effects", []) if "source" in e]
    assert sources == ["$.sections[?(@.name=='Ghost Abilities')].abilities"]
    assert [c.get("change_category") for c in changes].count("immunities") == 1
    assert "Ghost: not granted (choice list): Special Abilities" in capsys.readouterr().err
