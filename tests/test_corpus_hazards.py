"""convert_book on HAZARD fences (pfsrd2-2cm): markdown -> schema-valid hazard JSON,
reference blocks resolved against the book's own hazards and pfsrd2-data.

The hazards are invented (no book prose in this repo).
"""

import json
import os

import pytest

from pfsrd2.corpus_markdown import statblock_html
from pfsrd2.sql import get_db_path


def _find_data():
    d = os.path.dirname(os.path.abspath(__file__))
    while d != os.path.dirname(d):
        if os.path.isdir(os.path.join(d, "pfsrd2-data", "sources")):
            return os.path.join(d, "pfsrd2-data")
        d = os.path.dirname(d)
    return ""


_DATA = _find_data()

_needs_data = pytest.mark.skipif(
    not (
        os.path.isdir(os.path.join(_DATA, "hazards")) and os.path.exists(get_db_path("pfsrd2.db"))
    ),
    reason="needs pfsrd2-data and pfsrd2.db",
)

_GRINDER = """```statblock
CLATTER GRINDER HAZARD 5
[COMPLEX] [MECHANICAL] [TRAP]
**Stealth** +12 (trained)
**Description** Gears in the walls grind toward the middle of the room.
---
**Disable** Thievery DC 22 (trained) to jam the gears
**AC** 22; **Fort** +14, **Ref** +8
**Hardness** 10; **HP** 40 (BT 20); **Immunities** critical hits, object immunities, precision damage
**Lurch** [reaction] **Trigger** A creature steps on the center tile. **Effect** The grinder rolls initiative.
---
**Routine** (1 action; auditory) The gears scream and make one gear Strike.
**Ranged** [one-action] gear +15, **Damage** 2d8+6 bludgeoning
```"""


def _book(md):
    return f"<!-- page pdf=11 printed=10 -->\n{_GRINDER}\n<!-- page pdf=13 printed=12 -->\n{md}"


_TSV = (
    "code\tbook_edition\tprinting\tprinting_evidence\tpdf_created\tpdf_modified\t"
    "source_file\taon_source\taon_edition\taon_errata\tedition_match\tpdf_vs_aon_errata\n"
    "PZO99999\tlegacy\tFirst printing\tx\tx\tx\tx\tbestiary\tlegacy\tx\tyes\tx\n"
    "PZO99998\tremastered\tFirst printing\tx\tx\tx\tx\tgm_core\tremastered\tx\tyes\tx\n"
)


def _convert(tmp_path, monkeypatch, md, code="PZO99999"):
    from pfsrd2.corpus_creatures import convert_book
    from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR

    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))  # never the real store
    corpus = tmp_path / "corpus"
    (corpus / code).mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    (corpus / code / f"{code}.md").write_text(md)
    out = tmp_path / "json"
    failures, counts, review = convert_book(code, str(corpus), _DATA, str(out), "HAZARD")
    assert failures == []
    return counts, review, out


def test_a_hazard_renders_as_aon_prints_one():
    html = statblock_html(_GRINDER.split("\n", 1)[1][:-4], "Bestiary", 4, 10, "legacy", _trait)
    assert "<span>Hazard 5</span>" in html
    assert "hanging-indent" not in html  # AoN sets a hazard's entries as plain runs
    assert "Rules.aspx?ID=322" not in html  # and prints no multiple attack penalty
    # the Routine's action count stays text; only what follows it is traits
    assert '<b>Routine</b> (1 action; <a href="Traits.aspx?ID=1">auditory</a>)' in html


def test_a_routine_with_only_an_action_count_has_no_traits():
    block = "TICKER HAZARD 1\n**Routine** (2 actions) It ticks."
    assert "<b>Routine</b> (2 actions) It ticks." in statblock_html(
        block, "Bestiary", 4, 10, "legacy", _trait
    )


def _trait(name):
    return {"auditory": 1, "complex": 2, "mechanical": 3, "trap": 4}.get(name.lower())


@_needs_data
def test_a_hazard_block_converts_to_a_valid_cited_hazard(tmp_path, monkeypatch):
    counts, review, out = _convert(tmp_path, monkeypatch, _book(""))

    assert review == [] and counts["full"] == 1
    (path,) = out.iterdir()
    struct = json.loads(path.read_text())  # convert_book validated it against hazard.schema
    assert struct["name"] == "Clatter Grinder" and struct["game-obj"] == "Hazards"
    assert struct["corpus"] == {"book": "PZO99999", "page": 10, "printing": "First printing"}
    assert "aonid" not in struct and len(struct["game-id"]) == 32
    assert struct["hazard"]["level"] == 5 and struct["hazard"]["hp"] == 40
    assert "1 action" in json.dumps(struct["hazard"])


@_needs_data
def test_an_in_book_reference_resolves_to_the_books_own_hazard(tmp_path, monkeypatch):
    md = "```statblock\nCLATTER GRINDERS (2) HAZARD 5\nPage 10\n**Stealth** +12 (trained)\n```"
    counts, review, out = _convert(tmp_path, monkeypatch, _book(md))

    assert review == [] and counts["hazard-reference-plain"] == 1
    assert [p.name for p in out.iterdir()] == ["clatter_grinder.json"]  # a reference emits nothing


@_needs_data
def test_a_reference_restating_another_stealth_goes_to_review(tmp_path, monkeypatch):
    md = "```statblock\nCLATTER GRINDER HAZARD 5\nPage 10\n**Stealth** +14 (expert)\n```"
    md = md.replace("+14 (expert)", "DC 30 (expert)")
    _, review, _ = _convert(tmp_path, monkeypatch, _book(md))

    (row,) = review
    assert row["class"] == "plain" and row["reason"].startswith("Stealth DC 30 vs base")


@_needs_data
def test_a_reference_with_a_printed_change_is_a_delta(tmp_path, monkeypatch):
    md = "```statblock\nCLATTER GRINDER HAZARD 5\nPage 10\n**HP** 60\n```"
    counts, review, _ = _convert(tmp_path, monkeypatch, _book(md))

    (row,) = review
    assert row["class"] == "delta" and row["printed"] == "**HP** 60" and row["base"]
    assert counts["hazard-reference-delta"] == 1


@_needs_data
def test_a_reference_to_no_hazard_at_that_page_is_unresolved(tmp_path, monkeypatch):
    md = "```statblock\nCLATTER GRINDER HAZARD 5\nPage 99\n```"
    _, review, _ = _convert(tmp_path, monkeypatch, _book(md))

    (row,) = review
    assert row["reason"].startswith("base unresolved: Page 99")


@_needs_data
def test_a_full_block_already_on_aon_in_other_casing_is_present(tmp_path, monkeypatch):
    # GM Core 106 is AoN's "Dance of Death"; the book prints the name in capitals
    md = "<!-- page pdf=107 printed=106 -->\n```statblock\nDANCE OF DEATH HAZARD 16\n**Stealth** +30\n```"
    counts, review, out = _convert(tmp_path, monkeypatch, md, "PZO99998")

    assert counts["full-present"] == 1 and review == [] and list(out.iterdir()) == []
