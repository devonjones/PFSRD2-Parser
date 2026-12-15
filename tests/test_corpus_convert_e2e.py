"""convert_book end to end on a made-up block: markdown -> schema-valid creature JSON.

The block is invented (no book prose in this repo); it carries four printed
shapes and a continuation fence past a sidebar.
"""

import json
import os

import pytest

from pfsrd2.sql import get_db_path


def _find_data():
    d = os.path.dirname(os.path.abspath(__file__))
    while d != os.path.dirname(d):
        if os.path.isdir(os.path.join(d, "pfsrd2-data", "sources")):
            return os.path.join(d, "pfsrd2-data")
        d = os.path.dirname(d)
    return ""


_DATA = _find_data()

pytestmark = pytest.mark.skipif(
    not (
        os.path.isdir(os.path.join(_DATA, "sources")) and os.path.exists(get_db_path("pfsrd2.db"))
    ),
    reason="needs pfsrd2-data and pfsrd2.db",
)

_MD = """<!-- page pdf=11 printed=10 -->
```statblock
MIRE LURKER CREATURE 3
[N] [MEDIUM] [ANIMAL]
**Perception** +9; low-light vision
**Language** Common
**Skills** Athletics + 11, Stealth +8
**Str** +4, **Dex** +2, **Con** +3, **Int** –4, **Wis** +1, **Cha** –2
---
**AC** 18; **Fort** +10, **Ref** +7, **Will** +6
**HP** 45
```

> [!sidebar] MIRE LORE
> Invented for this test.

<!-- page pdf=12 printed=11 -->
```statblock continued
---
**Speed** 25 feet, swim 25 feet
**Melee** claw [one-action] +12 (agile), **Damage** 1d8 +6 slashing
```
"""

_TSV = (
    "code\tbook_edition\tprinting\tprinting_evidence\tpdf_created\tpdf_modified\t"
    "source_file\taon_source\taon_edition\taon_errata\tedition_match\tpdf_vs_aon_errata\n"
    "PZO99999\tlegacy\tFirst printing\tx\tx\tx\tx\tbestiary\tlegacy\tx\tyes\tx\n"
)


def test_a_markdown_block_converts_to_a_valid_cited_creature(tmp_path, monkeypatch):
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))  # never the real store

    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    (corpus / "PZO99999" / "PZO99999.md").write_text(_MD)
    out = tmp_path / "json"

    failures, counts = convert_book("PZO99999", str(corpus), _DATA, str(out))

    assert failures == []
    for shape in (
        "language-singular",
        "sign-space-digits",
        "strike-glyph-after-name",
        "dice-space-modifier",
    ):
        assert counts[shape] == 1, shape
    (path,) = out.iterdir()
    struct = json.loads(path.read_text())  # convert_book validated it against the schema
    assert struct["name"] == "Mire Lurker"
    assert struct["corpus"]["book"] == "PZO99999" and struct["corpus"]["page"] == 10
    assert struct["sources"][0]["name"] == "Bestiary" and struct["sources"][0]["page"] == 10
    assert "aonid" not in struct and len(struct["game-id"]) == 32
    text = json.dumps(struct)
    assert '"Athletics"' in text and '"value": 11' in text
    assert "swim" in text  # the continuation past the sidebar was stitched on
    (strike,) = [a for a in _walk(struct) if a.get("attack_type") == "melee"]
    # the glyph printed after the name was moved first, so the bonus parsed
    assert strike["action_type"]["name"] == "One Action"
    assert strike["bonus"]["bonuses"] == [12, 8, 4]
    assert strike["damage"][0]["formula"] == "1d8+6"


def test_a_conversion_leaves_an_existing_store_untouched(tmp_path, monkeypatch):
    # PFSRD2-Parser-adc2: corpus runs wrote links and records into the live enrichment store.
    import contextlib
    import sqlite3

    import pfsrd2.creatures as creatures
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    store = tmp_path / "enrichment.db"
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(store))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    (corpus / "PZO99999" / "PZO99999.md").write_text(_MD)

    def convert():
        failures, _ = convert_book("PZO99999", str(corpus), _DATA, str(tmp_path / "json"))
        assert failures == []

    # Seed the store as a writing run would. A writing re-run then replaces the
    # link and usage rows without changing any row count, so compare a full dump.
    dry = creatures.enrichment_read_only
    monkeypatch.setattr(creatures, "enrichment_read_only", lambda flag: contextlib.nullcontext())
    convert()
    monkeypatch.setattr(creatures, "enrichment_read_only", dry)
    conn = sqlite3.connect(store)
    assert conn.execute("SELECT COUNT(*) FROM ability_creature_links").fetchone()[0] > 0
    before = list(conn.iterdump())
    conn.close()

    convert()

    conn = sqlite3.connect(store)
    assert list(conn.iterdump()) == before
    conn.close()


def _walk(node):
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for item in node:
            yield from _walk(item)
