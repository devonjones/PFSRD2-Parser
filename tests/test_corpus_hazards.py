"""convert_book on HAZARD fences (pfsrd2-2cm): markdown -> schema-valid hazard JSON,
reference blocks resolved against the book's own hazards and pfsrd2-data.

The hazards are invented (no book prose in this repo). The bases the references
cite (Core Rulebook 526 Quicksand, GM Core 106 Dance of Death) are pfsrd2-data's.
"""

import collections
import csv
import json
import os
import runpy
import sys

import pytest

import pfsrd2.corpus_creatures as cc
from pfsrd2.corpus_creatures import (
    _RESTATED_STEALTH,
    _stealth_mismatch,
    _without_own_output,
    block_labels,
    convert_book,
    corpus_game_ids,
    review_kind,
)
from pfsrd2.corpus_markdown import statblock_html, statblocks
from pfsrd2.sql import get_db_path
from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR
from pfsrd2.templated_references import Index
from tests.aon_data import aon_data

_DATA = aon_data()
_NO_LEDGER = {"standing_rules": [], "entries": []}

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

_LURKER = """```statblock
MIRE LURKER CREATURE 3
[N] [MEDIUM] [ANIMAL]
**Perception** +9; low-light vision
**Skills** Athletics +11, Stealth +8
**Str** +4, **Dex** +2, **Con** +3, **Int** –4, **Wis** +1, **Cha** –2
---
**AC** 18; **Fort** +10, **Ref** +7, **Will** +6
**HP** 45
---
**Speed** 25 feet, swim 25 feet
**Melee** [one-action] claw +12 (agile), **Damage** 1d8+6 slashing
```"""


def _book(md):
    return f"<!-- page pdf=11 printed=10 -->\n{_GRINDER}\n<!-- page pdf=13 printed=12 -->\n{md}"


def _ref(*lines):
    return "```statblock\n" + "\n".join(lines) + "\n```"


_TSV = (
    "code\tbook_edition\tprinting\tprinting_evidence\tpdf_created\tpdf_modified\t"
    "source_file\taon_source\taon_edition\taon_errata\tedition_match\tpdf_vs_aon_errata\n"
    "PZO99999\tlegacy\tFirst printing\tx\tx\tx\tx\tbestiary\tlegacy\tx\tyes\tx\n"
    "PZO99998\tremastered\tFirst printing\tx\tx\tx\tx\tgm_core\tremastered\tx\tyes\tx\n"
    "PZO99997\tremastered\tFirst printing\tx\tx\tx\tx\tdark_archive\tlegacy\tx\tNO\tx\n"
)


def _corpus(tmp_path, monkeypatch, md, code):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))  # never the real store
    corpus = tmp_path / "corpus"
    (corpus / code).mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_TSV)
    (corpus / code / f"{code}.md").write_text(md)
    return corpus


def _convert(
    tmp_path, monkeypatch, md, code="PZO99999", kind="HAZARD", failures_ok=False, layer=False
):
    corpus = _corpus(tmp_path, monkeypatch, md, code)
    out = tmp_path / "json"
    failures, counts, review = convert_book(code, str(corpus), _DATA, str(out), kind, layer=layer)
    if not failures_ok:
        assert failures == []
    return counts, review, out, failures


_LONG = (
    "Gears in the walls grind toward the middle of the room. They never stop."
    " The floor shakes. Dust falls from the ceiling."
)


def _described(text):
    return _GRINDER.replace("Gears in the walls grind toward the middle of the room.", text)


@_needs_data
@pytest.mark.parametrize(
    "text, layer, kept",
    [
        (_LONG, False, False),  # four sentences: left out of pfsrd2-data
        (_LONG, True, True),  # the corpus layer keeps it
        (_LONG.rsplit(" Dust", 1)[0], False, True),  # three sentences pass (PFS 1-01's crowds)
    ],
)
def test_a_long_book_only_description_is_left_out_and_printed(
    tmp_path, monkeypatch, capsys, text, layer, kept
):
    md = "<!-- page pdf=11 printed=10 -->\n" + _described(text) + "\n"
    counts, _, out, _ = _convert(tmp_path, monkeypatch, md, layer=layer)
    hazard = json.loads((out / "clatter_grinder.json").read_text())["hazard"]
    assert hazard["description"] == (text if kept else "")
    assert counts["description-left-out"] == (0 if kept else 1)
    assert ("left out Clatter Grinder" in capsys.readouterr().err) != kept
    assert hazard["disable"].startswith("Thievery DC 22")
    (lurch,) = hazard["abilities"]
    assert lurch["effect"] == "The grinder rolls initiative."


@pytest.mark.parametrize(
    "text, count",
    [
        ("It waits. It strikes.", 2),
        ("Does it wait? It strikes.", 2),
        ('It says "Stop!" Then it strikes.', 2),
        ("It says “Stop!” Then it strikes.", 2),
        ("It says ‘Stop!’ Then it strikes.", 2),
        ("It says 'Stop!' Then it strikes.", 2),
        ("It sings *come closer.* Then it strikes.", 2),
        ("It sings _come closer._ Then it strikes.", 2),
        ("It waits… Then it strikes.", 2),
        ("It waits (in the dark.)\n\nIt strikes.", 2),
        ("It deals 2.5 times the damage.", 1),
    ],
)
def test_sentences_ends_one_at_quotes_italics_and_ellipses(text, count):
    # a missed end undercounts, and so publishes text that should stay local
    assert cc.sentences(text) == count


@pytest.mark.parametrize("text, left_out", [(_LONG, True), (_LONG.rsplit(" Dust", 1)[0], False)])
def test_limit_description_empties_and_prints_only_a_long_one(capsys, text, left_out):
    # needs no pfsrd2-data, so CI runs it
    struct = {"name": "Clatter Grinder", "game-id": "abc", "hazard": {"description": text}}
    counts = collections.Counter()
    cc.limit_description(struct, "hazard", "PZO99999", counts)
    assert struct["hazard"]["description"] == ("" if left_out else text)
    assert counts == ({"description-left-out": 1} if left_out else {})
    assert capsys.readouterr().err == (
        "PZO99999: left out Clatter Grinder (abc) hazard.description:"
        f" 4 sentences, {len(_LONG)} chars\n"
        if left_out
        else ""
    )


def test_limit_description_passes_a_creature_which_has_none():
    struct = {"name": "Mire Lurker", "game-id": "abc", "stat_block": {}}
    cc.limit_description(struct, "stat_block", "PZO99999", collections.Counter())
    assert struct["stat_block"] == {}


@_needs_data
def test_two_printings_with_different_long_descriptions_still_fail(tmp_path, monkeypatch):
    # compared as printed: emptied first, they would read as alike
    md = (
        f"<!-- page pdf=11 printed=10 -->\n{_described(_LONG)}\n"
        f"<!-- page pdf=13 printed=12 -->\n{_described(_LONG + ' Then it stops.')}\n"
    )
    _, _, _, failures = _convert(tmp_path, monkeypatch, md, failures_ok=True)
    ((_, error),) = failures
    assert "printed twice with different stat blocks" in error


@_needs_data
def test_a_hazard_that_prints_no_description_still_fails(tmp_path, monkeypatch):
    # "" comes only from the limit: a block with no Description is not published
    md = (
        "<!-- page pdf=11 printed=10 -->\n"
        + _GRINDER.replace(
            "**Description** Gears in the walls grind toward the middle of the room.\n", ""
        )
        + "\n"
    )
    counts, _, out, failures = _convert(tmp_path, monkeypatch, md, failures_ok=True)
    ((name, error),) = failures
    assert name == "CLATTER GRINDER" and "description" in error
    assert not out.exists() and counts["description-left-out"] == 0


def _trait(name):
    return {"auditory": 1, "complex": 2, "mechanical": 3, "trap": 4}.get(name.lower())


def test_a_hazard_renders_as_aon_prints_one():
    html = statblock_html(_GRINDER.split("\n", 1)[1][:-4], "Bestiary", 4, 10, "legacy", _trait)
    assert "<span>Hazard 5</span>" in html
    assert "hanging-indent" not in html  # AoN sets a hazard's entries as plain runs
    assert "Rules.aspx?ID=322" not in html  # and prints no multiple attack penalty
    # the Routine's action count stays text; only what follows it is traits
    assert '<b>Routine</b> (1 action; <a href="Traits.aspx?ID=1">auditory</a>)' in html


@_needs_data
def test_a_hazard_reads_the_same_wherever_its_rules_are_printed(tmp_path, monkeypatch):
    # _section_rules moves a hazard's rules too; the hazard parser skips every rule
    two_lines = _GRINDER.replace("**Hardness** 10; **HP** 40", "**Hardness** 10\n**HP** 40")
    records = []
    for n, md in enumerate((two_lines, two_lines.replace("\n**HP**", "\n---\n**HP**"))):
        assert md.count("---") == 2 + n
        page = "<!-- page pdf=11 printed=10 -->\n"
        out = _convert(tmp_path / str(n), monkeypatch, page + md)[2]
        records.append([p.read_text() for p in out.rglob("*.json")])
    assert records[0] == records[1] and len(records[0]) == 1


def test_a_routine_with_only_an_action_count_has_no_traits():
    block = "TICKER HAZARD 1\n**Routine** (2 actions) It ticks."
    html = statblock_html(block, "Bestiary", 4, 10, "legacy", _trait)
    assert "<b>Routine</b> (2 actions) It ticks." in html


def test_a_routine_that_opens_with_no_action_count_fails():
    block = "TICKER HAZARD 1\n**Routine** (auditory) It ticks."
    with pytest.raises(AssertionError, match="no action count"):
        statblock_html(block, "Bestiary", 4, 10, "legacy", _trait)


@_needs_data
def test_a_hazard_block_converts_to_a_valid_cited_hazard(tmp_path, monkeypatch):
    counts, review, out, _ = _convert(tmp_path, monkeypatch, _book(""))

    assert review == [] and counts["full"] == 1
    (path,) = out.iterdir()
    struct = json.loads(path.read_text())  # convert_book validated it against hazard.schema
    assert struct["name"] == "Clatter Grinder" and struct["game-obj"] == "Hazards"
    assert struct["corpus"] == {"book": "PZO99999", "page": 10, "printing": "First printing"}
    assert "aonid" not in struct and len(struct["game-id"]) == 32
    assert struct["hazard"]["level"] == 5 and struct["hazard"]["hp"] == 40
    assert "1 action" in json.dumps(struct["hazard"])


@_needs_data
def test_a_hazard_printed_twice_alike_is_one_record_and_unlike_fails(tmp_path, monkeypatch):
    _, _, out, _ = _convert(tmp_path, monkeypatch, _book(_GRINDER))
    assert [p.name for p in out.iterdir()] == ["clatter_grinder.json"]

    other = _GRINDER.replace("**HP** 40 (BT 20)", "**HP** 60 (BT 30)")
    _, _, out, failures = _convert(tmp_path / "b", monkeypatch, _book(other), failures_ok=True)
    assert [error for _, error in failures] == [
        "'Clatter Grinder' printed twice with different stat blocks: pages 10 and 12"
    ]
    struct = json.loads((out / "clatter_grinder.json").read_text())
    assert struct["hazard"]["hp"] == 40


@_needs_data
def test_a_hazard_named_like_one_in_another_book_goes_to_review(tmp_path, monkeypatch):
    # Core Rulebook and GM Core print a Spear Launcher at level 2
    md = _described(_LONG).replace("CLATTER GRINDER HAZARD 5", "SPEAR LAUNCHER HAZARD 2")
    counts, review, out, _ = _convert(
        tmp_path, monkeypatch, f"<!-- page pdf=11 printed=10 -->\n{md}"
    )

    (row,) = review
    assert row["reason"] == "same name and level" and row["base"]
    assert not out.exists()
    assert counts["description-left-out"] == 0  # not written, so nothing is left out


@_needs_data
def test_an_in_book_reference_resolves_to_the_books_own_hazard(tmp_path, monkeypatch):
    md = _ref("CLATTER GRINDERS (2) HAZARD 5", "Page 10", "**Stealth** +12 (trained)")
    counts, review, out, _ = _convert(tmp_path, monkeypatch, _book(md))

    assert review == [] and counts["hazard-reference-plain"] == 1
    assert [p.name for p in out.iterdir()] == ["clatter_grinder.json"]  # a reference emits nothing


@_needs_data
def test_a_reference_at_the_page_but_another_level_is_unresolved(tmp_path, monkeypatch):
    md = _ref("CLATTER GRINDER HAZARD 6", "Page 10")
    _, review, _, _ = _convert(tmp_path, monkeypatch, _book(md))

    (row,) = review
    assert row["reason"] == "base unresolved: Page 10 (at that page: Clatter Grinder 5)"


@_needs_data
def test_a_cited_page_with_two_hazards_of_the_level_resolves_by_name(tmp_path, monkeypatch):
    # Core Rulebook 526 prints Quicksand and Drowning Pit, both level 3; Quicksand
    # rolls Stealth +12 for initiative
    md = _ref(
        "QUICKSAND HAZARD 3", "*Pathfinder Core Rulebook* 526", "**Initiative** +12 (trained)"
    )
    counts, review, _, _ = _convert(tmp_path, monkeypatch, _book(md))

    assert review == [] and counts["hazard-reference-plain"] == 1


@pytest.mark.parametrize(
    "restated, reason",
    [
        ("**Initiative** +14 (trained)", "Stealth +14 vs base +12"),
        ("**Stealth** +10 (trained)", "Stealth +10 vs base +12"),
        ("**Initiative** Stealth +14 (expert)", "Stealth +14 vs base +12"),
        ("**Stealth** DC 21 (trained)", "Stealth DC 21 vs base +12"),
    ],
)
@_needs_data
def test_a_restated_stealth_that_differs_from_the_base_goes_to_review(
    tmp_path, monkeypatch, restated, reason
):
    md = _ref("QUICKSAND HAZARD 3", "*Pathfinder Core Rulebook* 526", restated)
    _, review, _, _ = _convert(tmp_path, monkeypatch, _book(md))

    (row,) = review
    assert row["class"] == "plain" and row["reason"] == reason


@_needs_data
def test_a_reference_restating_a_simple_hazards_dc_is_compared(tmp_path, monkeypatch):
    md = _ref("SPEAR LAUNCHER HAZARD 2", "*Pathfinder GM Core* 104", "**Stealth** DC 20 (trained)")
    _, review, _, _ = _convert(tmp_path, monkeypatch, _book(md), code="PZO99998")
    assert review == []

    # the same Stealth printed as a modifier: DC 20 is +10
    md10 = md.replace("DC 20", "+10")
    _, review, _, _ = _convert(tmp_path / "m", monkeypatch, _book(md10), code="PZO99998")
    assert review == []

    md = md.replace("DC 20", "DC 30")
    _, review, _, _ = _convert(tmp_path / "b", monkeypatch, _book(md), code="PZO99998")
    (row,) = review
    assert row["reason"] == "Stealth DC 30 vs base DC 20"


@_needs_data
def test_a_reference_with_a_printed_change_is_a_delta(tmp_path, monkeypatch):
    md = _ref("CLATTER GRINDER HAZARD 5", "Page 10", "**HP** 60")
    counts, review, _, _ = _convert(tmp_path, monkeypatch, _book(md))

    (row,) = review
    assert row["class"] == "delta" and row["printed"] == "**HP** 60" and row["base"]
    assert counts["hazard-reference-delta"] == 1


@_needs_data
def test_a_reference_to_no_hazard_at_that_page_is_unresolved(tmp_path, monkeypatch):
    _, review, _, _ = _convert(
        tmp_path, monkeypatch, _book(_ref("CLATTER GRINDER HAZARD 5", "Page 99"))
    )

    (row,) = review
    assert row["reason"].startswith("base unresolved: Page 99")


@_needs_data
def test_a_cite_line_before_a_full_body_is_not_a_reference(tmp_path, monkeypatch):
    md = _GRINDER.replace("[COMPLEX]", "*Pathfinder GM Core* 107\n[COMPLEX]")
    counts, review, _, failures = _convert(
        tmp_path, monkeypatch, f"<!-- page pdf=11 printed=10 -->\n{md}", failures_ok=True
    )

    # parsed as a full block, whose cite line the parser refuses; never resolved silently
    assert counts["hazard-reference-plain"] == counts["hazard-reference-delta"] == 0
    ((name, err),) = failures
    assert name == "CLATTER GRINDER" and "not a stat block header" in err


@_needs_data
def test_a_full_block_already_on_aon_in_other_casing_is_present(tmp_path, monkeypatch):
    # GM Core 106 is AoN's "Dance of Death"; the book prints the name in capitals
    md = "<!-- page pdf=107 printed=106 -->\n" + _ref("DANCE OF DEATH HAZARD 16", "**Stealth** +30")
    counts, review, out, _ = _convert(tmp_path, monkeypatch, md, "PZO99998")

    assert counts["full-present"] == 1 and review == [] and not out.exists()


@_needs_data
def test_layer_mode_writes_a_block_found_by_its_page_as_a_twin(tmp_path, monkeypatch):
    # GM Core 106 is AoN's "Dance of Death": only the page and name, case
    # ignored, find it, so it is a twin, not a new block
    block = _GRINDER.replace("CLATTER GRINDER HAZARD 5", "DANCE OF DEATH HAZARD 16")
    md = "<!-- page pdf=107 printed=106 -->\n" + block + "\n"
    counts, review, out, _ = _convert(tmp_path, monkeypatch, md, "PZO99998", layer=True)
    assert counts["full-present"] == 1 and counts["full"] == 0 and review == []
    assert [p.name for p in out.iterdir()] == ["dance_of_death.json"]


@_needs_data
def test_each_kind_converts_only_its_own_blocks(tmp_path, monkeypatch):
    md = f"<!-- page pdf=11 printed=10 -->\n{_GRINDER}\n{_LURKER}\n"

    _, _, out, _ = _convert(tmp_path, monkeypatch, md, kind="HAZARD")
    assert [p.name for p in out.iterdir()] == ["clatter_grinder.json"]
    _, _, out, _ = _convert(tmp_path / "c", monkeypatch, md, kind="CREATURE")
    assert [p.name for p in out.iterdir()] == ["mire_lurker.json"]

    corpus = tmp_path / "c" / "corpus"
    ids = corpus_game_ids("PZO99999", str(corpus), _DATA, {"standing_rules": [], "entries": []})
    assert [name for name, _, _, _ in ids] == ["Mire Lurker"]


@_needs_data
def test_corpus_game_ids_ids_each_block_as_convert_book_writes_it(tmp_path, monkeypatch):
    # a ledger-renamed name printed once per subtier, under two printed forms
    # ("Bog Rats", "Bog Rat"): the alias gate must see the ids convert_book
    # writes, or a published record reads as a miss (pfsrd2-ejt4)
    ledger = {"standing_rules": [], "entries": []}
    ledger["entries"].append(
        {"id": "t-name", "book": "PZO99999", "field": "corpus.name"}
        | {"printed": "Bog Rats", "name": "Bog Rat"}
    )
    rename = {"id": "t-aon", "book": "PZO99999", "field": "identity.name"}
    ledger["entries"].append(rename | {"creature": "Bog Rat (Subtier 3–4)", "aon": "Fen Rat"})
    monkeypatch.setattr(cc, "load_ledger", lambda: ledger)
    low = "### Subtier 1–2\n" + _LURKER.replace("MIRE LURKER CREATURE 3", "BOG RATS (2) CREATURE 3")
    high = "### Subtier 3–4\n" + _LURKER.replace("MIRE LURKER CREATURE 3", "BOG RAT CREATURE 5")
    md = f"<!-- page pdf=11 printed=10 -->\n{low}\n<!-- page pdf=12 printed=11 -->\n{high}\n"
    _, _, out, _ = _convert(tmp_path, monkeypatch, md, kind="CREATURE")
    written = {json.loads(p.read_text())["game-id"] for p in out.iterdir()}
    ids = corpus_game_ids("PZO99999", str(tmp_path / "corpus"), _DATA, ledger)
    assert [name for name, _, _, _ in ids] == ["Bog Rat (Subtier 1–2)", "Bog Rat (Subtier 3–4)"]
    assert [page for _, page, _, _ in ids] == ["10", "11"]
    assert {gid for _, _, _, gid in ids} == written
    # the ledger's AoN identity reaches the id, not only the printed name
    bare = {"standing_rules": [], "entries": ledger["entries"][:1]}
    unaliased = corpus_game_ids("PZO99999", str(tmp_path / "corpus"), _DATA, bare)
    assert ids[0][3] == unaliased[0][3] and ids[1][3] != unaliased[1][3]


@_needs_data
def test_corpus_game_ids_skips_only_the_blocks_convert_book_never_ids(tmp_path, monkeypatch):
    cited = _LURKER.replace("MIRE LURKER CREATURE 3", "MIRE LURKER CREATURE 3\nPage 10")
    ref = _ref("BOG RAT CREATURE 1", "Page 10")  # resolved to its base, never id'd
    toads = [_LURKER.replace("MIRE LURKER CREATURE 3", f"FEN TOAD CREATURE {n}") for n in (2, 4)]
    md = "<!-- page pdf=11 printed=10 -->\n" + "\n".join([cited, ref, *toads]) + "\n"
    corpus = _corpus(tmp_path, monkeypatch, md, "PZO99999")
    ids = corpus_game_ids("PZO99999", str(corpus), _DATA, {"standing_rules": [], "entries": []})
    # a cite line under a full block's header is not a wrapped header; two
    # levels of one name with no subtier heading are reviewed, not id'd
    assert [name for name, _, _, _ in ids] == ["Mire Lurker"]


@_needs_data
def test_corpus_game_ids_reads_a_negative_level_from_the_header(tmp_path, monkeypatch):
    rat = _LURKER.replace("MIRE LURKER CREATURE 3", "BOG RAT CREATURE –1")
    corpus = _corpus(tmp_path, monkeypatch, f"<!-- page pdf=11 printed=10 -->\n{rat}\n", "PZO99999")
    ids = corpus_game_ids("PZO99999", str(corpus), _DATA, {"standing_rules": [], "entries": []})
    assert [(name, level) for name, _, level, _ in ids] == [("Bog Rat", -1)]


@_needs_data
def test_the_bin_script_writes_each_kind_to_its_own_dir_and_tags_review_rows(tmp_path, monkeypatch):
    delta = _ref("CLATTER GRINDER HAZARD 5", "Page 10", "**HP** 60")
    corpus = _corpus(tmp_path, monkeypatch, f"{_book(delta)}\n{_LURKER}\n", "PZO99999")
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_corpus_creatures")
    review = tmp_path / "review.tsv"
    argv = ["pf2_corpus_creatures", "-o", str(tmp_path / "out"), "-c", str(corpus)]
    monkeypatch.setattr(sys, "argv", [*argv, "--data", _DATA, "--review", str(review), "PZO99999"])

    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")

    assert done.value.code == 0
    assert (tmp_path / "out" / "hazards" / "bestiary" / "clatter_grinder.json").exists()
    assert (tmp_path / "out" / "monsters" / "bestiary" / "mire_lurker.json").exists()
    with review.open() as fp:
        (row,) = csv.DictReader(fp, delimiter="\t")
    assert row["kind"] == "hazard" and row["class"] == "delta"


@_needs_data
def test_the_bin_script_names_the_kind_of_a_failed_block(tmp_path, monkeypatch, capsys):
    broken = _GRINDER.replace("(1 action; auditory)", "(auditory)")
    corpus = _corpus(
        tmp_path, monkeypatch, f"<!-- page pdf=11 printed=10 -->\n{broken}", "PZO99999"
    )
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_corpus_creatures")
    argv = ["pf2_corpus_creatures", "-o", str(tmp_path / "out"), "-c", str(corpus)]
    review = ["--review", str(tmp_path / "review.tsv")]
    monkeypatch.setattr(sys, "argv", [*argv, "--data", _DATA, *review, "PZO99999"])

    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")

    assert done.value.code == 1
    assert "PZO99999\thazard\tCLATTER GRINDER\t" in capsys.readouterr().out


def _base(stealth):
    return {"hazard": {"stealth": stealth} if stealth else {}}


@pytest.mark.parametrize(
    "line, stealth, reason",
    [
        ("**Stealth** DC 20", None, "Stealth DC 20 vs base with no Stealth"),
        ("**Stealth** –2", {"value": -2}, ""),  # a negative printed with an en dash
        ("**Stealth** –2", {"value": 2}, "Stealth -2 vs base +2"),
        ("**Stealth** +21 (expert)", {"dc": 31}, ""),
        (
            "**Stealth** +21",
            {"note": "uses X's initiative"},
            'Stealth +21 vs base "uses X\'s initiative"',
        ),
    ],
)
def test_a_restated_stealth_is_compared_with_the_base_as_a_dc(line, stealth, reason):
    assert _stealth_mismatch(["X HAZARD 1", "Page 1", line], _base(stealth)) == reason


@pytest.mark.parametrize(
    "line",
    ["**Stealth** DC 20; **Disable** Thievery DC 99", "**Stealth** DC 20 to notice the wire"],
)
def test_a_stealth_line_carrying_more_than_a_parenthetical_is_not_a_restatement(line):
    assert not _RESTATED_STEALTH.match(line)


def test_a_stealth_review_reason_has_its_own_report_bucket():
    assert review_kind("Stealth +14 vs base +12") == "Stealth mismatch"
    assert review_kind("Stealth DC 30 vs base with no Stealth") == "Stealth mismatch"


def _rune(level, dc):
    return _ref(
        f"PHOENIX RUNES (2) HAZARD {level}",
        "[MAGICAL] [TRAP]",
        f"**Stealth** DC {dc} (trained)",
        "**Description** A glyph flares when stepped on.",
        "---",
        f"**Disable** Thievery DC {dc} (trained) to scratch out the glyph",
    )


@_needs_data
def test_a_hazard_printed_once_per_subtier_is_one_record_per_subtier(tmp_path, monkeypatch):
    # Phoenix Runes (PZOPFQ0002): each subtier's copy in the encounter, then
    # again in that subtier's statistics appendix on later pages
    md = (
        "<!-- page pdf=13 printed=12 -->\n### Subtier 1–2\n"
        + _rune(0, 15)
        + "\n### Subtier 3–4\n"
        + _rune(2, 18)
        + "\n<!-- page pdf=21 printed=20 -->\n# Appendix 1: Subtier 1–2 Statistics\n"
        + "### Encounter A4\n"
        + _rune(0, 15)
        + "\n<!-- page pdf=23 printed=22 -->\n# Appendix 2: Subtier 3–4 Statistics\n"
        + "### Encounter A4\n"
        + _rune(2, 18)
    )
    counts, review, out, _ = _convert(tmp_path, monkeypatch, md)

    records = [json.loads(p.read_text()) for p in sorted(out.iterdir())]
    assert review == [] and len(records) == 2
    assert [r["name"] for r in records] == [
        "Phoenix Runes (Subtier 1–2)",
        "Phoenix Runes (Subtier 3–4)",
    ]
    assert len({r["game-id"] for r in records}) == 2
    assert {r["sources"][0]["page"] for r in records} == {12}  # the encounter, not the appendix


@_needs_data
def test_a_hazard_printed_at_two_levels_without_a_subtier_heading_goes_to_review(
    tmp_path, monkeypatch
):
    counts, review, out, _ = _convert(tmp_path, monkeypatch, _book(_rune(0, 15) + _rune(2, 18)))

    assert [p.name for p in out.iterdir()] == ["clatter_grinder.json"]
    assert [(r["name"], review_kind(r["reason"])) for r in review] == [
        ("Phoenix Runes", "subtier unlabelled"),
        ("Phoenix Runes", "subtier unlabelled"),
    ]


def test_only_blocks_of_the_kind_being_converted_decide_a_subtier_fold():
    creature = "**Perception** +5\n**AC** 15; **Fort** +5, **Ref** +5, **Will** +5\n**HP** 20"
    md = (
        "### Subtier 1–2\n"
        + _ref("GUARDIAN CREATURE 1", creature)
        + "\n### Subtier 3–4\n"
        + _ref("GUARDIAN HAZARD 3", "**Stealth** DC 20")
        + "\n"
    )
    blocks = statblocks(md)
    assert block_labels(md, blocks, "CREATURE", _NO_LEDGER, "X") == {}
    md += "### Subtier 5–6\n" + _ref("GUARDIAN CREATURE 5", creature) + "\n"
    blocks = statblocks(md)
    assert block_labels(md, blocks, "CREATURE", _NO_LEDGER, "X") == {
        0: "Subtier 1–2",
        2: "Subtier 5–6",
    }


def test_a_name_printed_with_different_counts_per_subtier_is_one_name_to_fold():
    creature = "**Perception** +5\n**AC** 15; **Fort** +5, **Ref** +5, **Will** +5\n**HP** 20"
    md = (
        "### Subtier 1–2\n"
        + _ref("BANDIT DISCIPLES (2) CREATURE –1", creature)
        + "\n### Subtier 3–4\n"
        + _ref("BANDIT DISCIPLES (3) CREATURE 2", creature)
        + "\n"
    )
    assert block_labels(md, statblocks(md), "CREATURE", _NO_LEDGER, "X") == {
        0: "Subtier 1–2",
        1: "Subtier 3–4",
    }


@_needs_data
def test_a_regen_overwrites_its_own_output_but_not_an_aon_record(tmp_path, monkeypatch):
    # PFSRD2-Parser-1uuo: corpus output committed to pfsrd2-data is not "present"
    data = tmp_path / "data"
    (data / "hazards" / "book").mkdir(parents=True)
    (data / "sources").symlink_to(os.path.join(_DATA, "sources"))
    (data / "game_id_aliases.json").write_text("[]")  # convert_book asserts it exists
    corpus = _corpus(tmp_path, monkeypatch, _book(""), "PZO99999")
    first = tmp_path / "first"
    convert_book("PZO99999", str(corpus), str(data), str(first), "HAZARD")
    (written,) = first.iterdir()
    rec = json.loads(written.read_text())
    committed = data / "hazards" / "book" / written.name

    committed.write_text(json.dumps(rec))
    failures, counts, _ = convert_book(
        "PZO99999", str(corpus), str(data), str(tmp_path / "again"), "HAZARD"
    )
    assert failures == [] and [p.name for p in (tmp_path / "again").iterdir()] == [written.name]

    del rec["corpus"]  # now it reads as AoN's record, which wins
    committed.write_text(json.dumps(rec))
    failures, counts, _ = convert_book(
        "PZO99999", str(corpus), str(data), str(tmp_path / "aon"), "HAZARD"
    )
    assert failures == [] and counts["full-present"] == 1
    assert not (tmp_path / "aon").exists() or not list((tmp_path / "aon").iterdir())


def test_only_this_books_corpus_output_leaves_the_index():
    def rec(name, **extra):
        return {"name": name, "sources": [{"name": "Bestiary", "page": 1}], **extra}

    aon, mine, theirs = (
        rec("Aon"),
        rec("Mine", corpus={"book": "PZO1"}),
        rec("Theirs", corpus={"book": "PZO2"}),
    )
    template = {"name": "Elite", "edition": "legacy"}
    source = {"name": "Bestiary"}
    index = _without_own_output(Index([aon, mine, theirs], [template], [source]), "PZO1")
    assert [r["name"] for r in index.all] == ["Aon", "Theirs"]  # another book's record still counts
    assert index.templates == {"elite": [template]} and index.sources == {"Bestiary": source}
    assert [r["name"] for r in index.by_page[("Bestiary", 1)]] == ["Aon", "Theirs"]


def test_a_book_not_on_aon_brings_its_own_source_into_the_index():
    earlier = {"name": "PFS 9-99", "corpus": {"book": "PZO1"}, "release_date": "old"}
    fresh = {"name": "PFS 9-99", "corpus": {"book": "PZO1"}, "release_date": "new"}
    aon = {"name": "Bestiary", "aonid": 1}
    index = _without_own_output(Index([], [], [aon, earlier]), "PZO1", fresh)
    assert index.sources == {"Bestiary": aon, "PFS 9-99": fresh}  # the fresh copy wins (cuy3)


def test_a_corpus_record_without_its_book_fails():
    bad = {"name": "Bad", "sources": [{"name": "Bestiary", "page": 1}], "corpus": {}}
    with pytest.raises(KeyError, match="book"):
        _without_own_output(Index([bad], [], []), "PZO1")


@_needs_data
def test_the_bin_script_lists_a_failing_book_and_converts_the_others(tmp_path, monkeypatch, capsys):
    corpus = _corpus(tmp_path, monkeypatch, _book(_LURKER), "PZO99999")
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_corpus_creatures")
    argv = ["pf2_corpus_creatures", "-o", str(tmp_path / "out"), "-c", str(corpus)]
    review = ["--review", str(tmp_path / "review.tsv")]
    # PZO00000 has no printings.tsv row, so its book_meta fails (9qvq)
    monkeypatch.setattr(sys, "argv", [*argv, "--data", _DATA, *review, "PZO00000", "PZO99999"])

    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")

    assert done.value.code == 1
    assert "PZO00000\tbook\tBOOK FAIL\tValueError" in capsys.readouterr().out
    assert (tmp_path / "out" / "monsters" / "bestiary" / "mire_lurker.json").exists()


def test_the_bin_script_keeps_a_partly_failed_books_rows_and_goes_on(tmp_path, monkeypatch, capsys):
    record = {"game-obj": "Sources", "name": "Battlecry!"}
    meta = {"slug": "battlecry", "record": record}
    row = {"book": "PZO99999", "page": 3, "name": "Mire Lurker", "reason": "base unresolved"}

    def convert_book(code, corpus, data, out, kind, layer=False):
        if code == "PZO99999" and kind == "HAZARD":
            raise ValueError("hazard\nparse")
        return [], {}, [{**row, "book": code}]

    monkeypatch.setattr(cc, "book_meta", lambda code, corpus, data: meta)
    monkeypatch.setattr(cc, "convert_book", convert_book)
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_corpus_creatures")
    review = tmp_path / "review.tsv"
    argv = ["pf2_corpus_creatures", "-o", str(tmp_path), "--data", "unused", "--review"]
    monkeypatch.setattr(sys, "argv", [*argv, str(review), "PZO99999", "PZO99998"])

    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")

    assert done.value.code == 1
    out, err = capsys.readouterr()
    assert "PZO99999\tbook\tBOOK FAIL\tValueError: hazard parse\n" in out
    assert "Traceback" in err
    kept = [(r["book"], r["kind"]) for r in csv.DictReader(review.open(), delimiter="\t")]
    assert kept == [("PZO99999", "creature"), ("PZO99998", "creature"), ("PZO99998", "hazard")]
    (source,) = (tmp_path / "sources").iterdir()
    assert json.loads(source.read_text()) == record


@_needs_data
def test_a_remastered_printing_of_a_legacy_aon_book_licenses_its_hazards_orc(tmp_path, monkeypatch):
    # qnmf: Dark Archive Remastered prints the ORC Notice; AoN's Dark Archive is OGL
    md = f"<!-- page pdf=11 printed=10 -->\n{_GRINDER}\n\n## ORC Notice\n"
    _, _, out, _ = _convert(tmp_path, monkeypatch, md, code="PZO99997")
    (path,) = out.iterdir()
    struct = json.loads(path.read_text())
    assert struct["sources"][0]["name"] == "Dark Archive"
    assert struct["license"]["license"] == "Open RPG Creative license"


@_needs_data
def test_layer_mode_gives_a_twinned_hazards_reference_the_rows_dash_o_does(tmp_path, monkeypatch):
    # Bestiary's Web Lurker Noose (page 325) and an in-book "Page 325" reference to it
    full = _GRINDER.replace("CLATTER GRINDER HAZARD 5", "WEB LURKER NOOSE HAZARD 2")
    md = f"<!-- page pdf=326 printed=325 -->\n{full}\n<!-- page pdf=331 printed=330 -->\n"
    md += _ref("WEB LURKER NOOSE HAZARD 2", "Page 325")
    corpus = _corpus(tmp_path, monkeypatch, md, "PZO99999")
    rows = {}
    for layer in (False, True):
        out = tmp_path / f"json-{layer}"
        failures, _, review = convert_book(
            "PZO99999", str(corpus), _DATA, str(out), "HAZARD", layer=layer
        )
        assert failures == []
        rows[layer] = review
    assert rows[True] == rows[False]
    assert [p.name for p in (tmp_path / "json-True").iterdir()] == ["web_lurker_noose.json"]


@_needs_data
def test_layer_mode_writes_two_aon_hazards_of_one_name_under_aons_file_names(tmp_path, monkeypatch):
    # Pathfinder #157 has two AoN "Summoning Rune" hazards, pages 50 and 51
    tsv = _TSV + (
        "PZO99996\tlegacy\tFirst printing\tx\tx\tx\tx\t"
        "pathfinder_157_devil_at_the_dreaming_palace\tlegacy\tx\tyes\tx\n"
    )
    rune = _GRINDER.replace("CLATTER GRINDER HAZARD 5", "SUMMONING RUNE HAZARD 5")
    md = "".join(f"<!-- page pdf={p + 1} printed={p} -->\n{rune}\n" for p in (50, 51))
    corpus = _corpus(tmp_path, monkeypatch, md, "PZO99996")
    (corpus / "printings.tsv").write_text(tsv)
    out = tmp_path / "json"
    failures, _, _ = convert_book("PZO99996", str(corpus), _DATA, str(out), "HAZARD", layer=True)
    assert failures == []
    files = sorted(p.name for p in out.iterdir())
    assert files == ["summoning_rune_372.json", "summoning_rune_373.json"]
    pages = [json.loads((out / f).read_text())["sources"][0]["page"] for f in files]
    assert pages == [50, 51]
