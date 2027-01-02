"""convert_book end to end on a made-up block: markdown -> schema-valid creature JSON.

The block is invented (no book prose in this repo); it carries four printed
shapes and a continuation fence past a sidebar.
"""

import json
import os
import shutil
import sqlite3
from contextlib import closing

import pytest

from pfsrd2.corpus_aliases import is_miss, published
from pfsrd2.corpus_creatures import book_meta, convert_book, corpus_game_ids
from pfsrd2.entry_ids import dump
from pfsrd2.sql import get_db_path
from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR
from tests.aon_data import aon_data

_DATA = aon_data()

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

    failures, counts, review = convert_book("PZO99999", str(corpus), _DATA, str(out))

    assert failures == [] and review == []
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
    assert path.read_text() == dump(struct)  # as pf2_entry_ids rewrites it: no final newline
    text = json.dumps(struct)
    assert '"Athletics"' in text and '"value": 11' in text
    assert "swim" in text  # the continuation past the sidebar was stitched on
    (strike,) = [a for a in _walk(struct) if a.get("attack_type") == "melee"]
    # the glyph printed after the name was moved first, so the bonus parsed
    assert strike["action_type"]["name"] == "One Action"
    assert strike["bonus"]["bonuses"] == [12, 8, 4]
    assert strike["damage"][0]["formula"] == "1d8+6"


def test_a_trait_record_without_an_aon_page_converts(tmp_path, monkeypatch):
    # PFSRD2-Parser-hihsr: the remastered traits we wrote ourselves have no page
    store = tmp_path / "pfsrd2.db"
    shutil.copy(get_db_path("pfsrd2.db"), store)
    with closing(sqlite3.connect(store)) as conn:
        changed = conn.execute(
            "UPDATE traits SET trait = json_remove(trait, '$.aonid')"
            " WHERE name = 'Agile' COLLATE NOCASE AND edition = 'legacy'"
        )
        assert changed.rowcount == 1
        conn.commit()
    monkeypatch.setattr("pfsrd2.corpus_creatures.get_db_path", lambda name: str(store))

    failures, creatures = _convert_md(tmp_path, monkeypatch, "ours", _MD)

    assert failures == []
    (creature,) = creatures
    (strike,) = [a for a in _walk(json.loads(creature)) if a.get("attack_type") == "melee"]
    assert [t["name"] for t in strike["traits"]] == ["Agile"]


def _convert_md(tmp_path, monkeypatch, name, md):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))  # never the real store
    book = tmp_path / name / "PZO99999"
    book.mkdir(parents=True)
    (book.parent / "printings.tsv").write_text(_TSV)
    (book / "PZO99999.md").write_text(md)
    out = tmp_path / f"{name}_json"
    failures, _, _ = convert_book("PZO99999", str(book.parent), _DATA, str(out))
    return failures, [p.read_text() for p in out.iterdir()] if out.exists() else []


# an ability between the attributes and AC, as the hags of PZOPFS0106 have
_COVEN_MD = _MD.replace(
    "\n---\n**AC**", "\n**Mire Coven** It adds *grease* to its spells.\n---\n**AC**"
)


def _moved(md, rule_above):
    """md with its two rules above these labels instead of AC and Speed."""
    lines = [line for line in md.split("\n") if line != "---"]
    return "\n".join(
        f"---\n{line}" if line.startswith(tuple(f"**{x}**" for x in rule_above)) else line
        for line in lines
    )


@pytest.mark.parametrize("rule_above", [("Str", "HP"), ("HP", "Melee"), ("AC", "HP")])
@pytest.mark.parametrize("md", [_MD, _COVEN_MD], ids=["plain", "coven"])
def test_rules_printed_in_other_places_give_the_same_creature(
    tmp_path, monkeypatch, md, rule_above
):
    # PFSRD2-Parser-k9s1
    usual = _convert_md(tmp_path, monkeypatch, "usual", md)
    assert usual[0] == [] and len(usual[1]) == 1
    assert ("Mire Coven" in usual[1][0]) == (md != _MD)
    assert _convert_md(tmp_path, monkeypatch, "moved", _moved(md, rule_above)) == usual


def test_a_stray_rule_still_fails_the_block(tmp_path, monkeypatch):
    stray = _MD.replace("**Language** Common", "---\n**Language** Common")
    failures, written = _convert_md(tmp_path, monkeypatch, "stray", stray)
    assert [name for name, _ in failures] == ["MIRE LURKER"] and written == []
    assert "assert len(sections) == 3" in failures[0][1]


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
        failures, _, _ = convert_book("PZO99999", str(corpus), _DATA, str(tmp_path / "json"))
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


_SMALL = """<!-- page pdf={pdf} printed={page} -->
```statblock
FEN SKULKER CREATURE 1
[N] [SMALL] [ANIMAL]
**Perception** +6
**Str** +1, **Dex** +3, **Con** +1, **Int** –4, **Wis** +1, **Cha** –2
---
**AC** 16; **Fort** +5, **Ref** +8, **Will** +4
**HP** {hp}
---
**Speed** 25 feet
**Melee** [one-action] jaws +8, **Damage** 1d6+1 piercing
```
"""


def _convert(tmp_path, monkeypatch, name, second_hp=None, page=4, layer=False):
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = _SMALL.format(pdf=page + 1, page=page, hp=20).replace("FEN SKULKER", name)
    if second_hp is not None:
        md += _SMALL.format(pdf=31, page=30, hp=second_hp).replace("FEN SKULKER", name)
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    return convert_book("PZO99999", str(corpus), _DATA, str(out), layer=layer), out


def _convert_twice(tmp_path, monkeypatch, second_hp):
    return _convert(tmp_path, monkeypatch, "FEN SKULKER", second_hp)


def test_a_creature_printed_twice_alike_is_written_once(tmp_path, monkeypatch):
    (failures, counts, review), out = _convert_twice(tmp_path, monkeypatch, 20)
    assert failures == [] and review == []
    assert [p.name for p in out.iterdir()] == ["fen_skulker.json"]
    assert counts["full"] == 1


def test_an_in_book_cite_of_the_second_printing_finds_the_block(tmp_path, monkeypatch):
    # "SKULKER / Page 30" cites the second printing of a block written once
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = "".join(
        _SMALL.format(pdf=p + 1, page=p, hp=20).replace("FEN SKULKER", "SKULKER") for p in (4, 30)
    )
    md += "<!-- page pdf=41 printed=40 -->\n```statblock\nSKULKER CREATURE 1\nPage 30\n"
    md += "**Initiative** Perception +6\n**Items** a net\n```\n"
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, review = convert_book("PZO99999", str(corpus), _DATA, str(out))
    rec = json.loads((out / "skulker.json").read_text())
    assert failures == [] and [row["base"] for row in review] == [rec["game-id"]]


def test_an_in_book_cite_finds_a_block_named_for_its_subtier(tmp_path, monkeypatch):
    # nmx1b: "SKULKER / Page 30" cites the block written as "Skulker (Subtier 3–4)"
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    low = _SMALL.format(pdf=5, page=4, hp=20).replace("FEN SKULKER", "SKULKER")
    high = _SMALL.format(pdf=31, page=30, hp=20).replace(
        "FEN SKULKER CREATURE 1", "SKULKER CREATURE 3"
    )
    md = "### Subtier 1–2\n" + low + "### Subtier 3–4\n" + high
    md += "```statblock\nSKULKER CREATURE 3\nPage 30\n**Initiative** Perception +6\n**Items** a net\n```\n"
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, review = convert_book("PZO99999", str(corpus), _DATA, str(out))
    rec = json.loads((out / "skulker_subtier_3-4.json").read_text())
    assert rec["name"] == "Skulker (Subtier 3–4)"
    assert failures == [] and [row["base"] for row in review] == [rec["game-id"]]


def test_an_in_book_cite_by_a_short_name_finds_the_block(tmp_path, monkeypatch):
    # nmx1b: "THOUGHTMAW (3) / Page 85" cites the Xulgath Thoughtmaw block
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = _SMALL.format(pdf=31, page=30, hp=20)
    md += "```statblock\nSKULKERS (3) CREATURE 1\nPage 30\n**Initiative** Perception +6\n**Items** a net\n```\n"
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, review = convert_book("PZO99999", str(corpus), _DATA, str(out))
    rec = json.loads((out / "fen_skulker.json").read_text())
    assert failures == [] and [row["base"] for row in review] == [rec["game-id"]]


def test_a_creature_printed_twice_differently_fails_only_that_block(tmp_path, monkeypatch):
    # pfsrd2-qz6: the repeat fails, the first printing and the book's other
    # creatures (here printed after it) are still written
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = _SMALL.format(pdf=5, page=4, hp=20) + _SMALL.format(pdf=31, page=30, hp=21)
    md += _SMALL.format(pdf=41, page=40, hp=20).replace("FEN SKULKER", "MARSH SKULKER")
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    failures, _, _ = convert_book("PZO99999", str(corpus), _DATA, str(out))
    [(name, error)] = failures
    assert name == "FEN SKULKER"
    assert error == "'Fen Skulker' printed twice with different stat blocks: pages 4 and 30"
    assert sorted(p.name for p in out.iterdir()) == ["fen_skulker.json", "marsh_skulker.json"]
    assert (
        json.loads((out / "fen_skulker.json").read_text())["stat_block"]["defense"]["hitpoints"][0][
            "hp"
        ]
        == 20
    )


def test_only_an_agreeing_repeat_is_citable_by_its_own_page():
    from pfsrd2.corpus_creatures import _record_repeat

    first = {"name": "Fen Skulker", "sources": [{"name": "Bestiary", "page": 4}]}
    failures, book_recs = [], []
    _record_repeat(
        ({"hp": 20}, first), {"hp": 21}, "Fen Skulker", "FEN SKULKER", "30", failures, book_recs
    )
    assert book_recs == [] and len(failures) == 1
    _record_repeat(
        ({"hp": 20}, first), {"hp": 20}, "Fen Skulker", "FEN SKULKER", "30", failures, book_recs
    )
    assert book_recs == [{**first, "sources": [{"name": "Bestiary", "page": 30}]}]
    assert len(failures) == 1


def test_a_block_already_in_pfsrd2_data_is_not_parsed(tmp_path, monkeypatch):
    # Bestiary's Wolf, printed on its own page: the header gives AoN's game-id,
    # so the AoN record wins and the body (here not even a stat block) is never read
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = "<!-- page pdf=335 printed=334 -->\n```statblock\nWOLF CREATURE 1\nnot a stat block\n```\n"
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, review = convert_book("PZO99999", str(corpus), _DATA, str(out))
    assert failures == [] and review == [] and not out.exists()
    assert counts["full-present"] == 1 and counts["full"] == 0


@pytest.mark.parametrize("heading, present", [("WOLF", 1), ("JACKAL", 0)])
def test_a_block_a_page_after_its_entry_heading_is_aons(tmp_path, monkeypatch, heading, present):
    # AoN cites the page of the entry's heading; the block can start a page later
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    # an earlier entry, whose heading must not stand in for this one's
    md = (
        "<!-- page pdf=11 printed=10 -->\n# FEN SKULKER\n"
        "```statblock\nFEN SKULKER CREATURE 1\nnot a stat block\n```\n"
        f"<!-- page pdf=335 printed=334 -->\n# {heading}\n\nprose\n"
        "<!-- page pdf=336 printed=335 -->\n```statblock\nWOLF CREATURE 1\nnot a stat block\n```\n"
    )
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    failures, counts, _ = convert_book("PZO99999", str(corpus), _DATA, str(tmp_path / "json"))
    assert counts["full-present"] == present and len(failures) == 2 - present


def test_convert_book_keys_a_block_by_its_identity_name(tmp_path, monkeypatch):
    # printed with a curly apostrophe, a page after its heading, so only the
    # key finds AoN's D'ziriak (Bestiary 2 p104), not the game-id
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV.replace("\tbestiary\t", "\tbestiary_2\t"))
    md = (
        "<!-- page pdf=105 printed=104 -->\n# D’ZIRIAK\n"
        "<!-- page pdf=106 printed=105 -->\n"
        "```statblock\nD’ZIRIAK CREATURE 3\nnot a stat block\n```\n"
    )
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    failures, counts, _ = convert_book("PZO99999", str(corpus), _DATA, str(tmp_path / "json"))
    assert failures == [] and counts["full-present"] == 1


def test_aons_record_at_another_level_fails_the_block(tmp_path, monkeypatch):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = "<!-- page pdf=335 printed=334 -->\n```statblock\nWOLF CREATURE 2\nnot a stat block\n```\n"
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    failures, counts, _ = convert_book("PZO99999", str(corpus), _DATA, str(tmp_path / "json"))
    ((name, error),) = failures
    assert name == "WOLF" and "at level 1, printed 2" in error and counts["full-present"] == 0


_FEN = """<!-- page pdf={pdf} printed={page} -->
```statblock
FEN SKULKERS (2) CREATURE 1
[N] [SMALL] [ANIMAL]
**Perception** +6
**Str** +1, **Dex** +3, **Con** +1, **Int** –4, **Wis** +1, **Cha** –2
---
**AC** 16; **Fort** +5, **Ref** +8, **Will** +4
**HP** 20
---
**Speed** 25 feet
**Melee** [one-action] jaws +8 (improvised), **Damage** 1d6+1 piercing
```
"""

_FEN_REF = """<!-- page pdf=41 printed=40 -->
```statblock
FEN SKULKERS (3) CREATURE 1
Page 4
**Initiative** Perception +6
**Items** a stolen lantern
```

```statblock
FEN SKULKER CREATURE 1
Page 30
**Initiative** Perception +6
```
"""


def test_a_corpus_only_book_end_to_end(tmp_path, monkeypatch):
    # plural header + ledger singular, a ledger name-only trait, the same block
    # printed twice, and in-book references to it: a delta (to review) and a
    # plain one (cross-checked against the book's own block: no row)
    import pfsrd2.corpus_creatures as cc
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    ledger = cc.load_ledger()
    ledger["entries"] += [
        {"id": "t-name", "book": "PZO99999", "field": "corpus.name"}
        | {"printed": "Fen Skulkers", "name": "Fen Skulker"},
        {"id": "t-trait", "book": "PZO99999", "field": "traits[].name"}
        | {"printed": "improvised", "aon": None},
    ]
    monkeypatch.setattr(cc, "load_ledger", lambda: ledger)
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = _FEN.format(pdf=5, page=4) + _FEN.format(pdf=31, page=30) + _FEN_REF
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, review = cc.convert_book("PZO99999", str(corpus), _DATA, str(out))
    assert failures == []
    rec = json.loads((out / "fen_skulker.json").read_text())
    assert [p.name for p in out.iterdir()] == ["fen_skulker.json"]
    assert rec["name"] == "Fen Skulker"
    melee = rec["stat_block"]["offense"]["offensive_actions"][0]["attack"]
    assert melee["traits"] == [
        {"type": "stat_block_section", "subtype": "trait", "name": "improvised"}
    ]
    assert counts["t-name"] == 0 and counts["t-trait"] == 2 and counts["full"] == 1
    [row] = review
    assert row["class"] == "delta" and row["base"] == rec["game-id"]
    assert row["printed"] == "**Initiative** Perception +6 / **Items** a stolen lantern"
    assert counts["reference-plain"] == 1 and counts["reference-delta"] == 1


def test_a_remastered_block_is_not_licensed_for_an_earlier_blocks_trait(tmp_path, monkeypatch):
    # PFSRD2-Parser-kjcd: Shapechanger is only in the Kingmaker Adventure Path,
    # so its block credits that book; the next block has no such trait
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    tsv = _TSV.replace("\tlegacy\t", "\tremastered\t").replace("bestiary", "monster_core")
    (corpus / "printings.tsv").write_text(tsv)
    block = _SMALL.replace("[N] ", "")
    first = block.format(pdf=5, page=4, hp=20).replace("[ANIMAL]", "[SHAPECHANGER]")
    second = block.format(pdf=31, page=30, hp=20).replace("FEN SKULKER", "MIRE LURKER")
    (corpus / "PZO99999" / "PZO99999.md").write_text(first + second)
    out = tmp_path / "json"

    failures, _, _ = convert_book("PZO99999", str(corpus), _DATA, str(out))

    def books(name):
        sections = json.loads((out / name).read_text())["license"]["sections"]
        return [s["name"] for s in sections]

    assert failures == []
    assert "Kingmaker Adventure Path" in books("fen_skulker.json")
    assert "Kingmaker Adventure Path" not in books("mire_lurker.json")


def test_a_new_block_named_like_an_existing_creature_goes_to_review(tmp_path, monkeypatch):
    # Bestiary's Wolf is level 1 on page 334; this one is on page 4, so its
    # game-id is new, but name and level match: review, never a second Wolf
    (failures, counts, review), out = _convert(tmp_path, monkeypatch, "WOLF")
    assert failures == [] and not out.exists()
    [row] = review
    assert row["class"] == "full" and row["reason"] == "same name and level" and row["base"]


def test_a_block_whose_corpus_id_is_an_alias_writes_no_record(tmp_path, monkeypatch):
    # pfsrd2-2zvr: an id that is live and an alias at once breaks the index
    # build. The skip is from the header, so a block that would fail to parse
    # still gets the row (the trait is unknown)
    import pfsrd2.corpus_creatures as cc
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    (corpus / "PZO99999" / "PZO99999.md").write_text(_MD)
    cc.convert_book("PZO99999", str(corpus), _DATA, str(tmp_path / "first"))
    corpus_id = json.loads((tmp_path / "first" / "mire_lurker.json").read_text())["game-id"]
    target = "f" * 32
    aliases_path = os.path.join(_DATA, "game_id_aliases.json")

    def aliases(path):
        assert path == aliases_path
        return [{"alias": corpus_id, "game-id": target}]

    monkeypatch.setattr(cc, "load_game_id_aliases", aliases)
    (corpus / "PZO99999" / "PZO99999.md").write_text(_MD.replace("[ANIMAL]", "[ANIMAL] [PAGE 231]"))

    out = tmp_path / "json"
    failures, _, review = cc.convert_book("PZO99999", str(corpus), _DATA, str(out))

    assert failures == [] and not out.exists()
    assert [(r["name"], r["base"], cc.review_kind(r["reason"])) for r in review] == [
        ("Mire Lurker", target, "aliased")
    ]


def test_a_creature_scoped_skill_misprint_links_for_that_creature_only(tmp_path, monkeypatch):
    # pfsrd2-dlyf: Sangoi's "Intimidate" (PZO12015), as a made-up pair
    import pfsrd2.corpus_creatures as cc
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    ledger = cc.load_ledger()
    ledger["entries"].append(
        {"id": "t-misprint", "book": "PZO99999", "creature": "Fen Skulker"}
        | {"field": "statistics.skills[].name", "printed": "Intimidate", "aon": "Intimidation"}
    )
    # and a book-wide rule, which still applies alongside the creature's entry
    ledger["standing_rules"].append(
        {"id": "t-book", "book": "PZO99999", "field": "statistics.skills[].name"}
        | {"printed_to_aon": {"Sneak": "Stealth"}}
    )
    monkeypatch.setattr(cc, "load_ledger", lambda: ledger)
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    block = _SMALL.replace(
        "**Perception** +6\n", "**Perception** +6\n**Skills** Intimidate +5, Sneak +4\n"
    )
    md = block.format(pdf=5, page=4, hp=20) + block.format(pdf=31, page=30, hp=20).replace(
        "FEN SKULKER", "BOG SKULKER"
    )
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, review = cc.convert_book("PZO99999", str(corpus), _DATA, str(out))
    assert [name for name, _ in failures] == ["BOG SKULKER"]
    assert "unknown skill: 'Intimidate'" in failures[0][1]
    rec = json.loads((out / "fen_skulker.json").read_text())
    intimidate, sneak = rec["stat_block"]["statistics"]["skills"]
    assert intimidate["name"] == "Intimidate" and intimidate["link"]["aonid"] == 7
    assert sneak["name"] == "Sneak" and sneak["link"]["aonid"] == 15  # Stealth
    assert counts["t-misprint"] == 1


def test_a_remastered_printing_of_a_legacy_aon_book_is_licensed_orc(tmp_path, monkeypatch):
    # qnmf: Dark Archive Remastered prints the ORC; AoN's Dark Archive record is OGL
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    row = "PZO99999\tremastered\tFirst printing\tx\tx\tx\tx\tdark_archive\tlegacy\tx\tNO\tx\n"
    (corpus / "printings.tsv").write_text(_TSV.splitlines(keepends=True)[0] + row)
    (corpus / "PZO99999" / "PZO99999.md").write_text(_MD + "\n### ORC Notice\n")
    out = tmp_path / "json"

    failures, _, _ = convert_book("PZO99999", str(corpus), _DATA, str(out))

    assert failures == []
    (path,) = out.iterdir()
    struct = json.loads(path.read_text())
    assert struct["sources"][0]["name"] == "Dark Archive"
    assert struct["license"]["license"] == "Open RPG Creative license"


def test_a_remastered_printing_of_a_legacy_aon_book_that_prints_no_license_fails(
    tmp_path, monkeypatch
):
    # qnmf: Guns & Gears Remastered's PDF has no license page; ORC is not guessed
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    row = "PZO99999\tremastered\tFirst printing\tx\tx\tx\tx\tdark_archive\tlegacy\tx\tNO\tx\n"
    (corpus / "printings.tsv").write_text(_TSV.splitlines(keepends=True)[0] + row)
    (corpus / "PZO99999" / "PZO99999.md").write_text(
        _MD + "\nThis product is licensed under the ORC License.\n"
    )

    with pytest.raises(AssertionError, match="PZO99999: .* prints no license"):
        convert_book("PZO99999", str(corpus), _DATA, str(tmp_path / "json"))


def _with_records(monkeypatch, *extra):
    """The creature index with extra records in it, as if pfsrd2-data held them."""
    import pfsrd2.corpus_creatures as cc
    from pfsrd2.templated_references import Index

    real = cc.KINDS["CREATURE"].index

    def index(data_dir):
        idx = real(data_dir)
        templates = [t for ts in idx.templates.values() for t in ts]
        return Index([*idx.all, *extra], templates, idx.sources.values())

    monkeypatch.setattr(cc.KINDS["CREATURE"], "index", index)


def _other_book(rec):
    """rec as another book prints it: same name and level, its own source and id."""
    src = {**rec["sources"][0], "name": "Pathfinder Invented Bounty", "page": 9}
    return {
        **rec,
        "game-id": "f" * 32,
        "sources": [src],
        "corpus": {**rec["corpus"], "book": "PZO88888", "page": 9},
    }


def test_a_book_rewrites_its_own_record_whatever_another_book_prints(tmp_path, monkeypatch):
    # 6z25y: PFS 1-06 and Bounty 8 each print a Skeleton Guards of one level,
    # both published; each block was held as a match of the other book's
    # record, so neither file was ever rewritten
    (failures, _, _), first = _convert(tmp_path / "a", monkeypatch, "FEN SKULKER")
    own = json.loads((first / "fen_skulker.json").read_text())
    _with_records(monkeypatch, own, _other_book(own))
    (failures, _, review), out = _convert(tmp_path / "b", monkeypatch, "FEN SKULKER")
    assert failures == [] and review == []
    assert json.loads((out / "fen_skulker.json").read_text())["game-id"] == own["game-id"]


def test_a_new_block_named_like_another_books_record_still_goes_to_review(tmp_path, monkeypatch):
    (failures, _, _), first = _convert(tmp_path / "a", monkeypatch, "FEN SKULKER")
    own = json.loads((first / "fen_skulker.json").read_text())
    # the book has published another record, so the skip must be per block
    published = {**own, "name": "Bog Lurker", "game-id": "e" * 32}
    _with_records(monkeypatch, published, _other_book(own))
    (failures, _, review), out = _convert(tmp_path / "b", monkeypatch, "FEN SKULKER")
    assert failures == [] and not out.exists()
    [row] = review
    assert row["reason"] == "same name and level" and row["base"] == "f" * 32


def test_layer_mode_writes_a_block_already_in_pfsrd2_data(tmp_path, monkeypatch):
    # Bestiary's Wolf on its own page 334: AoN's game-id from the header
    (failures, counts, review), out = _convert(tmp_path, monkeypatch, "WOLF", page=334, layer=True)
    assert failures == [] and counts["full-present"] == 1
    assert review == []  # its own AoN twin is not a same-name-and-level match
    assert [p.name for p in out.iterdir()] == ["wolf.json"]


def test_layer_mode_writes_a_same_name_and_level_block_and_keeps_its_row(tmp_path, monkeypatch):
    (failures, _, review), out = _convert(tmp_path, monkeypatch, "WOLF", layer=True)
    assert failures == [] and [p.name for p in out.iterdir()] == ["wolf.json"]
    [row] = review
    assert row["reason"] == "same name and level"


def _aliased_run(tmp_path, monkeypatch, target, md="", before=""):
    """Convert before + _MD + md in layer mode with Mire Lurker's corpus id aliased to target."""
    import pfsrd2.corpus_creatures as cc
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    (corpus / "PZO99999" / "PZO99999.md").write_text(before + _MD + md)
    cc.convert_book("PZO99999", str(corpus), _DATA, str(tmp_path / "first"))
    corpus_id = json.loads((tmp_path / "first" / "mire_lurker.json").read_text())["game-id"]
    monkeypatch.setattr(
        cc, "load_game_id_aliases", lambda _path: [{"alias": corpus_id, "game-id": target}]
    )
    out = tmp_path / "json"
    out.mkdir()
    return cc.convert_book("PZO99999", str(corpus), _DATA, str(out), layer=True), out


def _aon_id(path):
    with open(os.path.join(_DATA, path)) as fp:
        return json.load(fp)["game-id"]


def test_layer_mode_writes_an_aliased_block_as_its_aon_record_and_keeps_its_row(
    tmp_path, monkeypatch
):
    from pfsrd2.corpus_creatures import review_kind

    target = _aon_id("monsters/monster_core/wolf.json")
    (failures, _, review), out = _aliased_run(tmp_path, monkeypatch, target)
    assert failures == [] and [p.name for p in out.iterdir()] == ["wolf.json"]
    assert [review_kind(r["reason"]) for r in review] == ["aliased"]


def test_layer_mode_fails_an_alias_to_a_record_the_aon_layer_lacks(tmp_path, monkeypatch):
    (failures, _, _), out = _aliased_run(tmp_path, monkeypatch, "f" * 32)
    [(_, err)] = failures
    assert err == f"aliased to {'f' * 32}, not in the AoN layer"
    assert list(out.iterdir()) == []


def test_layer_mode_fails_two_aon_records_on_one_file_name(tmp_path, monkeypatch):
    # Monster Core's Wolf, by alias, and Bestiary's, on its own page: both wolf.json
    target = _aon_id("monsters/monster_core/wolf.json")
    (failures, _, _), out = _aliased_run(tmp_path, monkeypatch, target, _wolf(334))
    [(_, err)] = failures
    assert err.startswith("wolf.json: twin of ")
    assert json.loads((out / "wolf.json").read_text())["name"] == "Mire Lurker"  # the first stands


@pytest.mark.parametrize("wolf_first", [False, True])
def test_layer_mode_keeps_a_new_block_on_a_twins_file_name(tmp_path, monkeypatch, wolf_first):
    # Mire Lurker, aliased to Monster Core's Wolf, takes wolf.json; a level 5
    # Wolf, which AoN lacks and -o writes as wolf.json, keeps its page
    target = _aon_id("monsters/monster_core/wolf.json")
    wolf = {"before" if wolf_first else "md": _wolf(30, level=5)}
    (failures, _, _), out = _aliased_run(tmp_path, monkeypatch, target, **wolf)
    assert failures == []
    names = {f.name: json.loads(f.read_text())["name"] for f in out.iterdir()}
    assert names == {"wolf.json": "Mire Lurker", "wolf_p30.json": "Wolf"}


def test_a_reprint_loaded_twice_gets_no_aonid_suffix():
    import collections

    from pfsrd2.corpus_creatures import _twin_file

    wolf = {"name": "Wolf", "aonid": 1, "game-id": "a"}
    assert _twin_file(wolf, collections.Counter({"wolf": 1})) == "wolf"
    assert _twin_file(wolf, collections.Counter({"wolf": 2})) == "wolf_1"


def test_a_punctuated_twin_pair_is_counted_and_named_by_one_rule():
    from pfsrd2.corpus_creatures import _book_slugs, _twin_file

    wards = [{"name": "Pharaoh's Ward", "aonid": n} for n in (1, 2)]
    counts = _book_slugs(wards)
    assert counts == {"pharaohs_ward": 2}
    assert [_twin_file(w, counts) for w in wards] == ["pharaohs_ward_1", "pharaohs_ward_2"]


_WOLF_REFS = {
    "in-book": "WOLF CREATURE 1\nPage 334",
    "cited": "OLD FANG CREATURE 1\nWolf (*Pathfinder Bestiary* 334)",
}


@pytest.mark.parametrize("ref", sorted(_WOLF_REFS))
def test_layer_mode_resolves_a_reference_to_the_aon_record_not_its_twin(tmp_path, monkeypatch, ref):
    # Bestiary's Wolf has Perception +7; the book's twin and its reference print +6
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = _SMALL.format(pdf=335, page=334, hp=20).replace("FEN SKULKER", "WOLF")
    md += "<!-- page pdf=341 printed=340 -->\n```statblock\n" + _WOLF_REFS[ref]
    md += "\n**Initiative** Perception +6\n```\n"
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    rows = {}
    for layer in (False, True):
        out = tmp_path / f"json-{layer}"
        failures, _, rows[layer] = convert_book(
            "PZO99999", str(corpus), _DATA, str(out), layer=layer
        )
        assert failures == []
    assert rows[True] == rows[False]
    assert any("Perception" in r["reason"] for r in rows[True])


def _wolf(page, hp=20, base="", level=1):
    block = _SMALL.format(pdf=page + 1, page=page, hp=hp).replace("FEN SKULKER", "WOLF")
    block = block.replace("WOLF CREATURE 1", f"WOLF CREATURE {level}")
    return block.replace("[N] [SMALL] [ANIMAL]\n", f"[N] [SMALL] [ANIMAL]\n{base}")


_REF_334 = (
    "<!-- page pdf=341 printed=340 -->\n```statblock\nWOLF CREATURE 1\nPage 334\n"
    "**Initiative** Perception +6\n```\n"
)
_TWIN_BOOKS = {
    "twin, then a plain printing alike": _wolf(334) + _wolf(30),
    "twin, then a plain printing unalike": _wolf(334) + _wolf(30, hp=25),
    "plain printing, then the twin": _wolf(30) + _wolf(334),
    "twin with a base line": _wolf(334, base="Wolf (*Pathfinder Bestiary* 334)\n"),
    "twin printed twice, then a reference": _wolf(334) + _wolf(334) + _REF_334,
}


@pytest.mark.parametrize("book", sorted(_TWIN_BOOKS))
def test_layer_mode_gives_the_rows_and_failures_dash_o_does(tmp_path, monkeypatch, book):
    # Bestiary's Wolf is on page 334: a printing there is its AoN twin
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    (corpus / "PZO99999" / "PZO99999.md").write_text(_TWIN_BOOKS[book])
    runs = {}
    for layer in (False, True):
        out = tmp_path / f"json-{layer}"
        failures, _, review = convert_book("PZO99999", str(corpus), _DATA, str(out), layer=layer)
        runs[layer] = [n for n, _ in failures], review
    assert runs[True] == runs[False]
    wolf = json.loads((tmp_path / "json-True" / "wolf.json").read_text())
    assert wolf["sources"][0]["page"] == 334  # the twin, whichever printing came first


def test_layer_mode_fails_a_twin_printed_twice_unalike(tmp_path, monkeypatch):
    # -o never parses the twin; layer mode does, and its two printings disagree
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    (corpus / "PZO99999" / "PZO99999.md").write_text(_wolf(334) + _wolf(334, hp=25))
    failures = {}
    for layer in (False, True):
        out = str(tmp_path / f"json-{layer}")
        failures[layer] = convert_book("PZO99999", str(corpus), _DATA, out, layer=layer)[0]
    assert failures[False] == []
    [(_, err)] = failures[True]
    assert "printed twice with different stat blocks" in err


def test_layer_mode_names_a_reprint_loaded_twice_once(tmp_path, monkeypatch):
    # Bestiary 2's Cornugon (p76) is loaded twice, also from Pathfinder #149's folder
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99995").mkdir(parents=True)
    tsv = _TSV + "PZO99995\tlegacy\tFirst printing\tx\tx\tx\tx\tbestiary_2\tlegacy\tx\tyes\tx\n"
    (corpus / "printings.tsv").write_text(tsv)
    md = _SMALL.format(pdf=77, page=76, hp=20).replace(
        "FEN SKULKER CREATURE 1", "CORNUGON CREATURE 16"
    )
    (corpus / "PZO99995" / "PZO99995.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, _ = convert_book("PZO99995", str(corpus), _DATA, str(out), layer=True)
    assert failures == [] and counts["full-present"] == 1
    assert [p.name for p in out.iterdir()] == ["cornugon.json"]


@pytest.mark.parametrize("layer", [False, True])
def test_a_counted_plural_twin_is_written_only_to_the_corpus_layer(tmp_path, monkeypatch, layer):
    # Bestiary's Goblin Warrior (p180), printed as an encounter's "GOBLIN WARRIORS (2)":
    # AoN's twin, so pfsrd2-data gets nothing, but the corpus layer keeps the book's copy
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = _SMALL.format(pdf=181, page=180, hp=20).replace(
        "FEN SKULKER CREATURE 1", "GOBLIN WARRIORS (2) CREATURE –1"
    )
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, _ = convert_book("PZO99999", str(corpus), _DATA, str(out), layer=layer)
    assert failures == [] and counts["full-present"] == 1
    assert (sorted(p.name for p in out.iterdir()) if out.exists() else []) == (
        ["goblin_warrior.json"] if layer else []
    )


@pytest.mark.parametrize(
    "header, miss",
    [
        ("GOBLIN WARRIORS (2) CREATURE –1", False),  # AoN's Goblin Warrior, p180
        ("GOBLIN WARRIORS (2) CREATURE 3", True),  # the level disagrees
        ("GOBLIN WRANGLERS (2) CREATURE –1", True),  # no such record on the page
    ],
)
def test_the_alias_gate_finds_a_counted_plurals_twin_as_convert_book_does(tmp_path, header, miss):
    # is_miss gets corpus_game_ids' twin, so a counted plural convert_book
    # leaves to AoN needs no identity.unmatched entry (nmx1b)
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = _SMALL.format(pdf=181, page=180, hp=20).replace("FEN SKULKER CREATURE 1", header)
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    ledger = {"standing_rules": [], "entries": []}
    ((name, _, level, gid, twin),) = corpus_game_ids("PZO99999", str(corpus), _DATA, ledger)
    aon, corpus_ids, aon_name_levels = published(_DATA)
    sets = {"ids": {g for _, g, _ in aon.values()}, "permanent": set()}
    sets |= {"corpus_ids": corpus_ids, "aon_name_levels": aon_name_levels}
    assert is_miss(gid, name, level, None, twin, **sets) is miss


@pytest.mark.parametrize("own, twinned", [(True, False), (False, True)])
def test_the_alias_gate_never_twins_a_block_with_its_own_books_output(tmp_path, own, twinned):
    # a regen rewrites the book's own corpus records, so they are not AoN's
    # twins, as in convert_book (_without_own_output)
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = _SMALL.format(pdf=181, page=180, hp=20).replace(
        "FEN SKULKER CREATURE 1", "GOBLIN WRANGLERS (2) CREATURE –1"
    )
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    source = book_meta("PZO99999", str(corpus), _DATA)["source"]
    rec = {"game-id": "w", "name": "Goblin Wrangler", "sources": [{"name": source, "page": 180}]}
    rec |= {"stat_block": {"creature_type": {"level": -1}}}
    rec |= {"corpus": {"book": "PZO99999"}} if own else {}
    ledger = {"standing_rules": [], "entries": []}
    ((*_, twin),) = corpus_game_ids("PZO99999", str(corpus), _DATA, ledger, [rec])
    assert (twin is rec) is twinned and (twin is None) is not twinned


def test_the_alias_gate_uses_each_blocks_own_entry_heading(tmp_path):
    # the second block's heading is a page ahead of it, where AoN cites it
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    block = _SMALL.format(pdf=182, page=181, hp=20).replace("FEN SKULKER", "GOBLIN WRANGLER")
    md = (
        "<!-- page pdf=11 printed=10 -->\n# FEN SKULKER\n"
        + _SMALL.format(pdf=12, page=11, hp=20)
        + "\n<!-- page pdf=181 printed=180 -->\n# GOBLIN WRANGLER\n"
        + block
    )
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    source = book_meta("PZO99999", str(corpus), _DATA)["source"]
    rec = {"game-id": "w", "name": "Goblin Wrangler", "sources": [{"name": source, "page": 180}]}
    rec |= {"stat_block": {"creature_type": {"level": 1}}}
    ledger = {"standing_rules": [], "entries": []}
    ids = corpus_game_ids("PZO99999", str(corpus), _DATA, ledger, [rec])
    assert [twin for *_, twin in ids] == [None, rec]


@pytest.mark.parametrize(
    "header", ["GOBLIN’S WRANGLERS (2) CREATURE –1", "GOBLIN'S WRANGLERS (2) CREATURE –1"]
)
def test_the_alias_gate_keys_a_block_by_its_identity_name(tmp_path, header):
    # the key's name goes through identity_name as in convert_book, so a
    # printed curly apostrophe finds AoN's straight one
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    md = _SMALL.format(pdf=181, page=180, hp=20).replace("FEN SKULKER CREATURE 1", header)
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    source = book_meta("PZO99999", str(corpus), _DATA)["source"]
    rec = {"game-id": "w", "name": "Goblin's Wrangler", "sources": [{"name": source, "page": 180}]}
    rec |= {"stat_block": {"creature_type": {"level": -1}}}
    ledger = {"standing_rules": [], "entries": []}
    ((*_, twin),) = corpus_game_ids("PZO99999", str(corpus), _DATA, ledger, [rec])
    assert twin is rec


def _convert_with_misprint(tmp_path, monkeypatch, md, creature, kind="CREATURE"):
    """convert_book on `md` with one ledger misprint of `creature`, "Stealth+8"."""
    import pfsrd2.corpus_creatures as corpus_creatures
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    ledger = corpus_creatures.load_ledger()
    ledger["entries"].append(
        {
            "id": "made-up-misprint",
            "book": "PZO99999",
            "creature": creature,
            "field": "statblock.line",
            "printed": "**Skills** Athletics + 11, Stealth+8",
            "read_as": "**Skills** Athletics + 11, Stealth +8",
        }
    )
    monkeypatch.setattr(corpus_creatures, "load_ledger", lambda: ledger)
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = tmp_path / "corpus"
    (corpus / "PZO99999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    (corpus / "PZO99999" / "PZO99999.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, _ = corpus_creatures.convert_book(
        "PZO99999", str(corpus), _DATA, str(out), kind=kind
    )
    return failures, counts, out


_MISPRINTED = _MD.replace("Stealth +8", "Stealth+8")


@pytest.mark.parametrize("base", ["", "---\nVariant wolf (*Pathfinder Bestiary* 334)\n"])
def test_a_ruled_misprint_converts_as_corrected(tmp_path, monkeypatch, base):
    # a printed base line rebuilds the block's body: the correction must survive it
    traits = "[N] [MEDIUM] [ANIMAL]\n"
    md = _MISPRINTED.replace(traits, traits + base)
    failures, counts, out = _convert_with_misprint(tmp_path, monkeypatch, md, "Mire Lurker")
    assert failures == [] and counts["made-up-misprint"] == 1
    skills = json.loads((out / "mire_lurker.json").read_text())["stat_block"]["statistics"]
    assert [(s["name"], s["value"]) for s in skills["skills"]] == [
        ("Athletics", 11),
        ("Stealth", 8),
    ]


def test_a_misprint_fixed_in_the_book_fails_its_block(tmp_path, monkeypatch):
    failures, _, _ = _convert_with_misprint(tmp_path, monkeypatch, _MD, "Mire Lurker")
    ((name, error),) = failures
    assert name == "MIRE LURKER" and "made-up-misprint: 0 lines" in error


def test_a_misprint_of_a_creature_not_in_the_book_fails(tmp_path, monkeypatch):
    failures, _, _ = _convert_with_misprint(tmp_path, monkeypatch, _MD, "Bog Lurker")
    ((name, error),) = failures
    assert name == "Bog Lurker" and "made-up-misprint" in error


def test_a_misprint_of_a_creature_aon_has_is_not_missing(tmp_path, monkeypatch):
    # Bestiary's Wolf (page 334) is AoN's, so its block is not parsed here
    failures, counts, _ = _convert_with_misprint(tmp_path, monkeypatch, _wolf(334), "Wolf")
    assert failures == [] and counts["full-present"] == 1


def test_a_hazard_run_leaves_a_creatures_misprint_alone(tmp_path, monkeypatch):
    failures, counts, _ = _convert_with_misprint(
        tmp_path, monkeypatch, _MISPRINTED, "Mire Lurker", kind="HAZARD"
    )
    assert failures == [] and counts["made-up-misprint"] == 0
