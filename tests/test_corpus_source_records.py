"""Source records for corpus books not on AoN (pfsrd2-7ar Q2/Q3).

The book is invented (no book prose in this repo): a copyright page printing
OGL section 15 the way the PFS scenarios do, and one hazard.
"""

import json
import os
import runpy
import sys

import jsonschema
import pytest

from pfsrd2 import corpus_creatures
from pfsrd2.corpus_creatures import book_meta, convert_book, printed_orc
from pfsrd2.corpus_markdown import copyright_entries
from pfsrd2.data import get_data
from pfsrd2.license import (
    POR_SECTION,
    get_ogl_license,
    license_consolidation_pass,
    license_pass,
)
from pfsrd2.schema import validate_against_schema
from pfsrd2.source import license_pass_source
from pfsrd2.sql import get_db_path
from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR
from pfsrd2.sql.sources import _set_errata
from tests.aon_data import aon_data

_DATA = aon_data()
_needs_data = pytest.mark.skipif(
    not (
        os.path.isdir(os.path.join(_DATA, "hazards")) and os.path.exists(get_db_path("pfsrd2.db"))
    ),
    reason="needs pfsrd2-data and pfsrd2.db",
)


@pytest.fixture(autouse=True)
def _license_store(request, tmp_path, monkeypatch):
    """A stub OGL store, so these tests run without ~/.pfsrd2 (CI). Tests
    that need the real data keep the real store."""
    if request.node.get_closest_marker("skipif"):
        return
    store = {
        "name": "OPEN GAME LICENSE Version 1.0a",
        "text": "ogl",
        "sections": [
            {"name": name, "type": "section", "text": "store"}
            for name in ("Core Rulebook", "Dark Archive", "Player Core")
        ],
    }
    path = tmp_path / "open_game_license_version_10a.json"
    path.write_text(json.dumps(store))
    monkeypatch.setattr("pfsrd2.license.get_db_path", lambda _name: str(path))
    monkeypatch.setattr("pfsrd2.license.book_is_orc", lambda _sources: False)


_TITLE = "Pathfinder Society Scenario #9–99: The Invented Vault"

_SECTION_15 = """15. COPYRIGHT NOTICE **Open Game License v 1.0a** © 2000, Wizards of the Coast, Inc.

**System Reference Document** © 2000, Wizards of the Coast, Inc.; Authors: Jonathan Tweet, Monte Cook, and Skip Williams, based on material by E. Gary Gygax and Dave Arneson.

**Pathfinder Core Rulebook (Second Edition)** © 2019, Paizo Inc.; Authors: Logan Bonner, Jason Bulmahn, Stephen Radney-MacFarland, and Mark Seifter.

**Pathfinder Society Scenario #9–99: The Invented Vault** © 2019, Paizo Inc.; Author:

Nobody Real.

**PAIZO INC**.

**Creative Directors** • Nobody © 2019, Paizo Inc., listed past the notice.
"""

_HAZARD = """```statblock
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

_MD = (
    f"<!-- page pdf=11 printed=10 -->\n{_HAZARD}\n<!-- page pdf=12 printed=11 -->\n{_LURKER}\n"
    f"<!-- page pdf=30 printed= -->\n{_SECTION_15}"
)


def _tsv(
    edition="legacy",
    release_date="2019-08-01",
    aon_source="not in pfsrd2-data sources",
    aon_edition="",
):
    return (
        "code\tbook_edition\tprinting\tprinting_evidence\tpdf_created\tpdf_modified\t"
        "source_file\taon_source\taon_edition\taon_errata\tedition_match\tpdf_vs_aon_errata\t"
        "release_date\trelease_date_evidence\n"
        f"PZOPFS9999\t{edition}\tunknown\tx\t\t\tx\t{aon_source}"
        f"\t{aon_edition}\t\t\t\t{release_date}\tx\n"
    )


def _corpus(tmp_path, md=_MD, **row):
    corpus = tmp_path / "corpus"
    (corpus / "PZOPFS9999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_tsv(**row))
    (corpus / "PZOPFS9999" / "PZOPFS9999.md").write_text(md)
    return str(corpus)


def test_section_15_entries_join_a_wrapped_credit_and_stop_at_the_staff_list():
    entries = copyright_entries(_SECTION_15, "PZOPFS9999")

    assert [title for title, _ in entries] == [
        "Open Game License v 1.0a",
        "System Reference Document",
        "Pathfinder Core Rulebook (Second Edition)",
        _TITLE,
    ]
    assert entries[-1][1] == f"<b>{_TITLE}</b> © 2019, Paizo Inc.; Author: Nobody Real."


def test_first_entry_on_its_own_line_under_the_notice():
    # print sets "15. COPYRIGHT NOTICE" on a line of its own (PFSRD2-Parser-lppt)
    md = _SECTION_15.replace("NOTICE **Open", "NOTICE\n\n**Open", 1)
    assert md != _SECTION_15
    assert copyright_entries(md, "PZOPFS9999") == copyright_entries(_SECTION_15, "PZOPFS9999")


def test_a_section_15_entry_broken_across_lines_reads_as_one_line():
    md = _SECTION_15.replace(
        "Paizo Inc.; Author:\n\nNobody Real.", "Paizo Inc.;\nAuthor:\n\nNobody  Real."
    )
    assert copyright_entries(md, "PZOPFS9999")[-1][1] == (
        f"<b>{_TITLE}</b> © 2019, Paizo Inc.; Author: Nobody Real."
    )


def test_section_15_entries_may_print_their_titles_unbolded():
    md = _SECTION_15.replace("**", "").replace("PAIZO INC.", "**PAIZO INC**.")  # as PZOPFQ0001
    assert copyright_entries(md, "PZOPFS9999")[-1] == (
        _TITLE,
        f"{_TITLE} © 2019, Paizo Inc.; Author: Nobody Real.",
    )


def test_a_section_15_title_may_touch_its_copyright_sign():
    md = _SECTION_15.replace("Vault** © 2019", "Vault**© 2019")
    assert copyright_entries(md, "PZOPFS9999")[-1][0] == _TITLE


@pytest.mark.parametrize(
    "end", ["> [!panel] > **PAIZO INC**", "This product is compliant with the Open Game License."]
)
def test_section_15_ends_at_a_staff_panel_or_the_compliance_line(end):
    md = _SECTION_15.replace("**PAIZO INC**.", end)
    assert copyright_entries(md, "PZOPFS9999")[-1][0] == _TITLE


def test_a_credit_ending_in_a_colon_stops_at_the_staff_list():
    md = _SECTION_15.replace("Author:\n\nNobody Real.", "Author:")
    assert copyright_entries(md, "PZOPFS9999")[-1][1].endswith("Author:")


def test_section_15_ending_at_an_unknown_paragraph_fails_naming_the_book():
    # stopping there would name the book after the Core Rulebook line
    md = _SECTION_15.replace(
        "**Pathfinder Society Scenario", "A stray line.\n\n**Pathfinder Society Scenario"
    )
    with pytest.raises(AssertionError, match="PZOPFS9999: section 15 ends at 'A stray line.'"):
        copyright_entries(md, "PZOPFS9999")


def test_a_book_without_one_section_15_notice_fails_naming_the_book():
    with pytest.raises(AssertionError, match="PZOPFS9999: 0 section 15 notices"):
        copyright_entries("no notice here", "PZOPFS9999")
    with pytest.raises(AssertionError, match="PZOPFS9999: 2 section 15 notices"):
        copyright_entries(_SECTION_15 + "\n" + _SECTION_15, "PZOPFS9999")


def test_a_section_15_without_the_srd_line_fails(tmp_path):
    md = _MD.replace("**System Reference Document**", "**Some Other Document**")
    with pytest.raises(AssertionError, match="PZOPFS9999"):
        book_meta("PZOPFS9999", _corpus(tmp_path, md), _DATA)


def test_a_section_15_not_opening_with_the_ogl_fails(tmp_path):
    md = _MD.replace("**Open Game License v 1.0a**", "**Some Other License**")
    with pytest.raises(AssertionError, match="PZOPFS9999"):
        book_meta("PZOPFS9999", _corpus(tmp_path, md), _DATA)


def test_a_book_not_on_aon_that_prints_the_orc_fails_and_is_not_made_ogl(tmp_path):
    md = _MD + "\n### ORC Notice\nThis product is licensed under the ORC License.\n"
    with pytest.raises(AssertionError, match="PZOPFS9999: a book not on AoN that prints the ORC"):
        book_meta("PZOPFS9999", _corpus(tmp_path, md, aon_source="not on AoN"), _DATA)


def test_a_book_marked_not_on_aon_gets_a_source_record_too(tmp_path):
    meta = book_meta("PZOPFS9999", _corpus(tmp_path, aon_source="not on AoN"), _DATA)
    assert meta["record"]["corpus"]["book"] == "PZOPFS9999"
    # its record is OGL, and its pages must not look the book up in the table
    assert meta["orc"] is False


def test_a_source_record_has_exactly_one_of_aonid_and_corpus(tmp_path):
    record = book_meta("PZOPFS9999", _corpus(tmp_path), _DATA)["record"]
    neither = {k: v for k, v in record.items() if k != "corpus"}
    for bad in ({**record, "aonid": 1}, neither):
        with pytest.raises(jsonschema.ValidationError):
            validate_against_schema(bad, "source.schema.json")


def test_a_book_not_on_aon_gets_a_source_record_from_its_copyright_page(tmp_path):
    meta = book_meta("PZOPFS9999", _corpus(tmp_path), _DATA)

    record = meta["record"]  # book_meta validated it against source.schema
    assert record["name"] == meta["source"] == _TITLE
    assert record["corpus"] == {"book": "PZOPFS9999", "printing": "unknown"}
    assert "aonid" not in record and meta["source_aonid"] == ""
    assert record["release_date"] == "2019-08-01" and record["edition"] == "legacy"
    assert meta["slug"] == "pathfinder_society_scenario_9-99_the_invented_vault"
    # the book's entries after the OGL and SRD ones, Core Rulebook line included
    (section,) = meta["license_sections"]
    assert section["name"] == _TITLE
    assert section["text"].startswith("<b>Pathfinder Core Rulebook (Second Edition)</b>")
    assert section["text"].endswith(
        f"<br/><b>{_TITLE}</b> © 2019, Paizo Inc.; Author: Nobody Real."
    )
    assert "Wizards" not in section["text"]
    assert record["license"]["sections"] == [section, POR_SECTION]  # as AoN's source records


_POR_TEXT = (
    "<b>Pathfinder Open Reference</b> © 2023 Masterwork Tools LLC,"
    " Authors: Devon Jones, Monica Jones."
)


@pytest.mark.parametrize("name, ogl", [("Core Rulebook", True), ("Player Core", False)])
def test_an_aon_source_record_is_attributed_to_us_only_under_the_ogl(name, ogl):
    struct = {"name": name, "edition": "remastered"}
    license_pass_source(struct)
    por = [s for s in struct["license"]["sections"] if s["name"] == "Pathfinder Open Reference"]
    if ogl:
        assert struct["license"]["name"] == "OPEN GAME LICENSE Version 1.0a"
        assert [s["text"] for s in por] == [_POR_TEXT]
    else:
        assert struct["license"]["name"] != "OPEN GAME LICENSE Version 1.0a" and por == []


def test_a_source_license_that_cannot_be_built_fails_the_source():
    with pytest.raises(KeyError):
        license_pass_source({"edition": "legacy"})  # no name to license


def test_a_book_not_on_aon_without_a_release_date_fails_naming_the_book(tmp_path):
    with pytest.raises(AssertionError, match="PZOPFS9999: no release_date in printings.tsv"):
        book_meta("PZOPFS9999", _corpus(tmp_path, release_date=""), _DATA)


def test_a_book_not_on_aon_of_unknown_edition_fails(tmp_path):
    with pytest.raises(AssertionError, match="PZOPFS9999: built from its OGL section 15"):
        book_meta("PZOPFS9999", _corpus(tmp_path, edition="unknown"), _DATA)


_ENTRY = {"name": _TITLE, "type": "section", "text": "printed"}


def test_the_ogl_takes_a_printed_entry_for_a_source_the_store_lacks():
    license = get_ogl_license([{"name": _TITLE}], [_ENTRY])
    assert license["sections"] == [_ENTRY]


def test_the_store_entry_wins_over_a_printed_one():
    printed = {**_ENTRY, "name": "Core Rulebook"}
    (section,) = get_ogl_license([{"name": "Core Rulebook"}], [printed])["sections"]
    assert section["text"] == "store"


@pytest.mark.parametrize("printed", [None, [_ENTRY]])
def test_a_source_without_an_entry_fails(printed):
    with pytest.raises(AssertionError, match=r"no credit for \['Nowhere'\]"):
        get_ogl_license([{"name": "Core Rulebook"}, {"name": "Nowhere"}], printed)


def test_license_pass_hands_a_printed_entry_to_the_ogl():
    struct = {"edition": "legacy", "sources": [{"name": _TITLE}]}
    license_pass(struct, fallback=[_ENTRY])
    assert struct["license"]["sections"] == [_ENTRY]


def test_a_printed_section_15_never_licenses_a_remastered_page():
    struct = {"edition": "remastered", "sources": [{"name": _TITLE}]}
    with pytest.raises(AssertionError, match="OGL only"):
        license_pass(struct, fallback=[_ENTRY], orc=True)


def test_a_remastered_license_keeps_nothing_added_to_an_earlier_one():
    # PFSRD2-Parser-kjcd: a corpus book parses every block in one process
    def page(**extra):
        struct = {"edition": "remastered", "sources": [{"name": "Core Rulebook"}], **extra}
        license_pass(struct, orc=True)
        license_consolidation_pass(struct)
        return [section["name"] for section in struct["license"]["sections"]]

    plain = page()
    assert page(trait={"license": {"sections": [{"name": "Bestiary"}]}}) == [*plain, "Bestiary"]
    assert page() == plain


def test_an_edit_to_a_license_never_reaches_the_printed_entry():
    # markdown_pass rewrites section text in place, and a book's blocks and its
    # source record all take the same printed entry
    printed = {**_ENTRY}
    (section,) = get_ogl_license([{"name": _TITLE}], [printed])["sections"]
    section["text"] = "edited"
    assert printed == _ENTRY


@pytest.fixture
def errata_pass(monkeypatch):
    """The real pass, over a store that has every AoN book and no level."""
    monkeypatch.setattr("pfsrd2.sql.sources._set_errata", _set_errata)
    levels = dict.fromkeys(get_data("source_names.json"))
    monkeypatch.setattr("pfsrd2.sql.sources._book_levels", lambda: levels)


@_needs_data
def test_a_hazard_from_a_book_not_on_aon_cites_its_source_record(
    tmp_path, monkeypatch, errata_pass
):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))  # never the real store
    out = tmp_path / "json"

    failures, _, review = convert_book("PZOPFS9999", _corpus(tmp_path), _DATA, str(out), "HAZARD")

    assert failures == [] and review == []
    (path,) = out.iterdir()
    struct = json.loads(path.read_text())  # convert_book validated it against hazard.schema
    (source,) = struct["sources"]
    assert source["name"] == _TITLE and source["page"] == 10
    assert source["link"]["game-obj"] == "Sources" and "aonid" not in source["link"]
    assert struct["corpus"]["book"] == "PZOPFS9999" and struct["edition"] == "legacy"
    assert _TITLE in [section["name"] for section in struct["license"]["sections"]]


@_needs_data
def test_a_creature_from_a_book_not_on_aon_is_licensed_by_its_section_15(
    tmp_path, monkeypatch, errata_pass
):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))  # never the real store
    out = tmp_path / "json"

    failures, _, _ = convert_book("PZOPFS9999", _corpus(tmp_path), _DATA, str(out), "CREATURE")

    assert failures == []
    (path,) = out.iterdir()
    struct = json.loads(path.read_text())
    assert struct["sources"][0]["name"] == _TITLE
    assert _TITLE in [section["name"] for section in struct["license"]["sections"]]


@_needs_data
def test_the_bin_script_writes_the_source_record_of_a_book_not_on_aon(tmp_path, monkeypatch):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))  # never the real store
    corpus = _corpus(tmp_path)
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_corpus_creatures")
    argv = ["pf2_corpus_creatures", "-o", str(tmp_path / "out"), "-c", corpus, "--data", _DATA]
    review = ["--review", str(tmp_path / "review.tsv")]
    monkeypatch.setattr(sys, "argv", [*argv, *review, "PZOPFS9999"])

    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")

    assert done.value.code == 0
    slug = "pathfinder_society_scenario_9-99_the_invented_vault"
    record = json.loads((tmp_path / "out" / "sources" / f"{slug}.json").read_text())
    assert record == book_meta("PZOPFS9999", corpus, _DATA)["record"]
    assert (tmp_path / "out" / "hazards" / slug / "clatter_grinder.json").exists()


_SELF_CITE = """```statblock
MIRE LURKERS (2) CREATURE 3
Page 11
**Initiative** Perception +9
```"""


@_needs_data
def test_a_book_not_on_aon_resolves_a_reference_that_cites_itself(tmp_path, monkeypatch):
    # pfsrd2-data has no source record for this book yet: its first conversion
    # must still cite itself (PFSRD2-Parser-cuy3)
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))  # never the real store
    md = _MD.replace(
        "<!-- page pdf=30", f"<!-- page pdf=13 printed=12 -->\n{_SELF_CITE}\n<!-- page pdf=30"
    )
    corpus = _corpus(tmp_path, md=md)

    failures, counts, _ = convert_book(
        "PZOPFS9999", corpus, _DATA, str(tmp_path / "json"), "CREATURE"
    )

    assert failures == [] and counts["reference-plain"] == 1  # resolved, not skipped


@pytest.mark.parametrize(
    "edition, aon_edition, orc",
    [
        ("remastered", "legacy", True),  # Dark Archive Remastered (qnmf)
        ("legacy", "legacy", None),
        ("remastered", "remastered", None),
        ("legacy", "remastered", None),
    ],
)
def test_only_a_remastered_printing_of_a_legacy_aon_book_overrides_its_license(
    tmp_path, edition, aon_edition, orc
):
    data = tmp_path / "data"
    (data / "sources").mkdir(parents=True)
    (data / "sources" / "invented.json").write_text('{"name": "Invented", "aonid": 1}')
    corpus = _corpus(tmp_path, edition=edition, aon_source="invented", aon_edition=aon_edition)
    assert book_meta("PZOPFS9999", corpus, str(data))["orc"] is orc


@pytest.mark.parametrize("orc", [True, False])
def test_an_orc_override_beats_the_sources_store(monkeypatch, orc):
    monkeypatch.setattr("pfsrd2.license.book_is_orc", lambda _sources: not orc)
    struct = {"edition": "remastered", "sources": [{"name": "Dark Archive"}]}
    license_pass(struct, orc=orc)
    assert (struct["license"]["license"] == "Open RPG Creative license") is orc


@pytest.mark.parametrize(
    "md, ok",
    [
        ("text\n### ORC Notice\nThis product is licensed under the ORC License.\n", True),
        ("text\n## ORC Notice\n", True),
        ("**ORC Notice** This product is licensed under the ORC License.\n", False),
        ("This book has no ORC Notice heading.\n", False),
        ("text\n### ORC Notice Ltd\n", False),
    ],
)
def test_only_a_printed_orc_notice_heading_licenses_a_book_orc(md, ok):
    # qnmf option B: the heading, not a mention of ORC anywhere in the book
    if ok:
        assert printed_orc("PZO99999", md, True) is True
    else:
        with pytest.raises(AssertionError, match="PZO99999: .* prints no license"):
            printed_orc("PZO99999", md, True)


def test_a_book_with_no_override_needs_no_notice():
    assert printed_orc("PZO99999", "no license here\n", None) is None


def test_a_recorded_decision_licenses_an_unprinted_book_orc():
    assert printed_orc("PZO12010", "no license here\n", True) is True


def test_a_decision_for_a_book_with_no_orc_override_fails():
    with pytest.raises(AssertionError, match="PZO12010: a license decision for a book"):
        printed_orc("PZO12010", "no license here\n", None)


_DECISION = {"license": "ORC", "decided_by": "Devon", "date": "2026-12-24", "evidence": "x"}


@pytest.mark.parametrize(
    "entry",
    [{**_DECISION, "license": "OGL"}]
    + [{k: v for k, v in _DECISION.items() if k != key} for key in _DECISION],
)
def test_a_malformed_decision_fails_at_load(entry, monkeypatch, tmp_path):
    for d in ("overrides", "pfsrd2"):
        (tmp_path / d).mkdir()
    (tmp_path / "overrides" / "corpus_licenses.json").write_text(json.dumps({"PZO99999": entry}))
    monkeypatch.setattr(
        corpus_creatures, "__file__", str(tmp_path / "pfsrd2" / "corpus_creatures.py")
    )
    with pytest.raises(AssertionError, match="PZO99999: corpus_licenses.json needs"):
        corpus_creatures.license_decisions()


@_needs_data
def test_the_bin_script_in_layer_mode_reads_the_aon_layer_and_writes_the_corpus_one(
    tmp_path, monkeypatch
):
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(tmp_path / "enrichment.db"))
    corpus = _corpus(tmp_path)
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_corpus_creatures")
    layer = tmp_path / "corpus-layer"
    argv = ["pf2_corpus_creatures", "--layers", _DATA, str(layer), "-c", corpus]
    review = ["--review", str(tmp_path / "review.tsv")]
    monkeypatch.setattr(sys, "argv", [*argv, *review, "PZOPFS9999"])

    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")

    assert done.value.code == 0
    slug = "pathfinder_society_scenario_9-99_the_invented_vault"
    assert (layer / "sources" / f"{slug}.json").exists()
    assert (layer / "hazards" / slug / "clatter_grinder.json").exists()


@pytest.mark.parametrize(
    "extra",
    [
        ["-o", "x", "--layers", "a", "b"],
        ["--layers", "a", "b", "--data=d"],
        [],
        ["--layers", "", "b"],
        ["--layers", "a", ""],
        ["--layers", "a", "./a/"],
    ],
)
def test_the_bin_script_takes_one_place_to_write(tmp_path, monkeypatch, extra):
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_corpus_creatures")
    review = ["--review", str(tmp_path / "review.tsv")]
    monkeypatch.setattr(sys, "argv", ["pf2_corpus_creatures", *extra, *review, "PZOPFS9999"])

    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")

    assert done.value.code == 2 and not (tmp_path / "review.tsv").exists()


@pytest.mark.parametrize(
    ("where", "data", "layer"),
    [(["-o", "out"], "/env/pfsrd2-data", False), (["--layers", "aon", "out"], "aon", True)],
)
def test_the_bin_script_passes_its_mode_and_data_dir_to_convert_book(
    tmp_path, monkeypatch, where, data, layer
):
    seen = []

    def fake_convert_book(code, corpus, data_dir, out, kind, *, layer):
        seen.append((data_dir, layer))
        return [], {}, []

    monkeypatch.setenv("PF2_DATA_DIR", "/env/pfsrd2-data")
    monkeypatch.setattr(corpus_creatures, "book_meta", lambda *_: {"slug": "x", "record": None})
    monkeypatch.setattr(corpus_creatures, "convert_book", fake_convert_book)
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_corpus_creatures")
    review = ["--review", str(tmp_path / "review.tsv")]
    monkeypatch.setattr(sys, "argv", ["pf2_corpus_creatures", *where, *review, "PZOPFS9999"])

    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")

    assert done.value.code == 0
    assert set(seen) == {(data, layer)}


def test_the_bin_script_refuses_an_empty_data_dir_over_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("PF2_DATA_DIR", "/env/pfsrd2-data")
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_corpus_creatures")
    argv = ["pf2_corpus_creatures", "-o", str(tmp_path), "--data", ""]
    monkeypatch.setattr(sys, "argv", [*argv, "--review", str(tmp_path / "r.tsv"), "PZOPFS9999"])

    with pytest.raises(AssertionError, match="set --data"):
        runpy.run_path(script, run_name="__main__")
