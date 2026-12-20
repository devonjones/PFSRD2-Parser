"""Source records for corpus books not on AoN (pfsrd2-7ar Q2/Q3).

The book is invented (no book prose in this repo): a copyright page printing
OGL section 15 the way the PFS scenarios do, and one hazard.
"""

import json
import os

import pytest

from pfsrd2.corpus_creatures import book_meta, convert_book
from pfsrd2.corpus_markdown import copyright_entries
from pfsrd2.license import get_ogl_license, license_pass
from pfsrd2.sql import get_db_path
from pfsrd2.sql.enrichment import DB_PATH_ENV_VAR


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

_MD = f"<!-- page pdf=11 printed=10 -->\n{_HAZARD}\n<!-- page pdf=30 printed= -->\n{_SECTION_15}"


def _tsv(edition="legacy", release_date="2019-08-01"):
    return (
        "code\tbook_edition\tprinting\tprinting_evidence\tpdf_created\tpdf_modified\t"
        "source_file\taon_source\taon_edition\taon_errata\tedition_match\tpdf_vs_aon_errata\t"
        "release_date\trelease_date_evidence\n"
        f"PZOPFS9999\t{edition}\tunknown\tx\t\t\tx\tnot in pfsrd2-data sources"
        f"\t\t\t\t\t{release_date}\tx\n"
    )


def _corpus(tmp_path, **row):
    corpus = tmp_path / "corpus"
    (corpus / "PZOPFS9999").mkdir(parents=True)
    (corpus / "printings.tsv").write_text(_tsv(**row))
    (corpus / "PZOPFS9999" / "PZOPFS9999.md").write_text(_MD)
    return str(corpus)


def test_section_15_entries_join_a_wrapped_credit_and_stop_at_the_staff_list():
    entries = copyright_entries(_SECTION_15)

    assert [title for title, _ in entries] == [
        "Open Game License v 1.0a",
        "System Reference Document",
        "Pathfinder Core Rulebook (Second Edition)",
        _TITLE,
    ]
    assert entries[-1][1] == f"<b>{_TITLE}</b> © 2019, Paizo Inc.; Author: Nobody Real."


def test_section_15_entries_may_print_their_titles_unbolded():
    md = _SECTION_15.replace("**", "").replace("PAIZO INC.", "PAIZO INC")
    assert copyright_entries(md)[-1] == (
        _TITLE,
        f"{_TITLE} © 2019, Paizo Inc.; Author: Nobody Real.",
    )


def test_a_book_not_on_aon_gets_a_source_record_from_its_copyright_page(tmp_path):
    meta = book_meta("PZOPFS9999", _corpus(tmp_path), _DATA)

    record = meta["record"]  # book_meta validated it against source.schema
    assert record["name"] == meta["source"] == _TITLE
    assert record["corpus"] == {"book": "PZOPFS9999", "printing": "unknown"}
    assert "aonid" not in record and meta["source_aonid"] == ""
    assert record["release_date"] == "2019-08-01" and record["edition"] == "legacy"
    assert meta["slug"] == "pathfinder_society_scenario_999_the_invented_vault"
    # the book's entries after the OGL and SRD ones, Core Rulebook line included
    (section,) = meta["license_sections"]
    assert section["name"] == _TITLE
    assert section["text"].startswith("<b>Pathfinder Core Rulebook (Second Edition)</b>")
    assert "Wizards" not in section["text"]
    assert record["license"]["sections"] == [section]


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
    store = get_ogl_license([{"name": "Core Rulebook"}])["sections"]
    printed = {**_ENTRY, "name": "Core Rulebook"}
    assert get_ogl_license([{"name": "Core Rulebook"}], [printed])["sections"] == store


def test_a_source_neither_has_fails_only_when_a_book_prints_its_own():
    with pytest.raises(AssertionError, match="no section 15 entry for \\['Nowhere'\\]"):
        get_ogl_license([{"name": "Nowhere"}], [_ENTRY])
    assert get_ogl_license([{"name": "Nowhere"}])["sections"] == []  # AoN: unchanged


def test_license_pass_hands_a_printed_entry_to_the_ogl():
    struct = {"edition": "legacy", "sources": [{"name": _TITLE}]}
    license_pass(struct, fallback=[_ENTRY])
    assert struct["license"]["sections"] == [_ENTRY]


def test_a_printed_section_15_never_licenses_a_remastered_page():
    struct = {"edition": "remastered", "sources": [{"name": _TITLE}]}
    with pytest.raises(AssertionError, match="OGL only"):
        license_pass(struct, fallback=[_ENTRY])


@_needs_data
def test_a_hazard_from_a_book_not_on_aon_cites_its_source_record(tmp_path, monkeypatch):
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
