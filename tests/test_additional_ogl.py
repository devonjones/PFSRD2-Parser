"""pfsrd2/data/additional_ogl.json: OGL credits that AoN's Licenses page lacks (mckg)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

import pfsrd2.license as lic
from pfsrd2.data import get_data

# pfsrd2-web sits beside the parser checkout (or above a worktree of it)
_SITE = next(
    (
        p / "pfsrd2-web" / "2e.aonprd.com"
        for p in Path(__file__).resolve().parents
        if (p / "pfsrd2-web").is_dir()
    ),
    None,
)
ENTRIES = {e["name"]: e for e in get_data("additional_ogl.json")}


def _added():
    ogl = {"sections": [{"name": "Core Rulebook", "type": "section", "text": "x"}]}
    lic.additional_sections_pass(ogl)
    return ogl["sections"]


def test_the_licence_file_gets_every_credit_without_its_evidence():
    first, *added = _added()
    assert first["name"] == "Core Rulebook"
    assert [s["name"] for s in added] == list(ENTRIES)
    for section in added:
        entry = {k: v for k, v in ENTRIES[section["name"]].items() if k != "evidence"}
        assert section == entry


def test_a_credit_the_page_already_has_is_an_error():
    ogl = {"sections": [{"name": "Tomorrow's Feast"}]}
    with pytest.raises(AssertionError, match="Section 8 conflict: Tomorrow's Feast"):
        lic.additional_sections_pass(ogl)


@pytest.mark.parametrize(
    "name, line",
    [
        ("GM's Toolkit: Secret Keeper's Mask", "© 2021, Paizo Inc.; Author: Ron Lundeen."),
        ("PFS Character Options", "© 2020, Paizo Inc.; Author: Tonya Woldridge."),
        (
            "Pathfinder Society Year 4 Rule Updates",
            "© 2022, Paizo Inc.; Authors: Mike Kimmel, Alex Speidel.",
        ),
    ],
)
def test_the_blog_credits(name, line):
    assert ENTRIES[name]["text"] == f"<b><i>Pathfinder Blog</i></b> {line}"
    assert ENTRIES[name]["evidence"]
    assert not lic.source_is_orc(name)


def test_tomorrows_feast_has_the_words_dark_archive_prints():
    """Its section 15 as printed (PZO2111), without markup."""
    entry = ENTRIES["Tomorrow's Feast"]
    words = BeautifulSoup(entry["text"], "html.parser").get_text().split()
    printed = (
        "Pathfinder Core Rulebook (Second Edition) © 2019, Paizo Inc.; Authors: Logan Bonner,"
        " Jason Bulmahn, Stephen Radney-MacFarland, and Mark Seifter. Pathfinder Dark Archive"
        " © 2022, Paizo Inc.; Authors: Rigby Bendele, Logan Bonner, James Case, Dan Cascone, "
        "Jessica Catalan, Banana Chan, Kay Hashimoto, Sen H.H.S., Patrick Hurley, Joshua Kim,"
        " Avi Kool, Daniel Kwan, Kendra Leigh Speedling, Luis Loza, Ron Lundeen, Liane "
        "Merciel, Jacob W. Michaels, Andrew Mullen, Quinn Murphy, K. Tessa Newton, Mikhail "
        "Rekun, Patrick Renie, Solomon St. John, Michael Sayre, Mark Seifter, Shay Snow, Alex"
        " Speidel, Geoffrey Suthers, Ruvaid Virk, Jabari Weathers, and Isis Wozniakowska."
    )
    assert words == printed.split()
    assert entry["evidence"]
    assert not lic.source_is_orc("Tomorrow's Feast")


def test_organized_play_has_both_guides_credits():
    """The guide's legal page lists the guides of 2019 and 2020; not its Starfinder line."""
    entry = ENTRIES["Organized Play Foundation"]
    guide_authors = "Authors: John Compton, Michael Sayre, Tonya Woldridge, and Linda Zayas-Palmer."
    assert entry["text"].split("<br/> ") == [
        "<b><i>Pathfinder Core Rulebook (Second Edition)</i></b> © 2019, Paizo Inc.; Authors:"
        " Logan Bonner, Jason Bulmahn, Stephen Radney-MacFarland, and Mark Seifter.",
        "<b><i>Pathfinder Society Guide to Play (Second Edition)</i></b> © 2019, Paizo Inc.; "
        + guide_authors,
        "<b><i>Pathfinder Society (Second Edition) Guide to Organized Play</i></b> © 2020,"
        " Paizo Inc.; " + guide_authors,
    ]
    assert entry["evidence"]
    assert not lic.source_is_orc("Organized Play Foundation")


def test_the_beginner_box_credits_its_seven_writers():
    """The box prints no licence notice; Devon decided the credit (mckg)."""
    entry = ENTRIES["Pathfinder Beginner Box: Game Master's Guide"]
    assert entry["text"] == (
        "<b><i>Pathfinder Beginner Box: Game Master's Guide</i></b> © 2020, Paizo Inc.;"
        " Authors: Logan Bonner, Jason Bulmahn, Lyz Liddell, and Mark Seifter;"
        " Additional Writing: James Jacobs, Ron Lundeen, and Stephen Radney-MacFarland."
    )
    assert entry["evidence"]
    assert not lic.source_is_orc("Pathfinder Beginner Box: Game Master's Guide")


PRINTED = [e for e in ENTRIES.values() if "printed section 15 (PZO" in e.get("evidence", "")[:40]]


@pytest.mark.parametrize("entry", PRINTED, ids=lambda e: e["name"])
def test_a_printed_credit_ends_with_the_core_rulebook_and_its_own_book(entry):
    *_, core, own = entry["text"].split("<br/>")
    assert core.startswith("<b>Pathfinder Core Rulebook (Second Edition)</b> © 2019, Paizo Inc.;")
    assert own.startswith(f"<b>{entry['name']}</b>")
    assert not lic.source_is_orc(entry["name"])


@pytest.mark.skipif(_SITE is None, reason="needs pfsrd2-web beside the parser")
def test_every_ogl_source_has_a_credit(tmp_path):
    """AoN's Licenses page and additional_ogl.json together cover the licence table."""
    options = SimpleNamespace(stdout=True, dryrun=False, output=str(tmp_path))
    lic.parse_license(str(_SITE / "Licenses.aspx.html"), options)
    (written,) = tmp_path.glob("license/*.json")
    credited = {s["name"] for s in json.loads(written.read_text())["sections"]}
    table = lic.source_licenses()
    assert {n for n, e in table.items() if e["license"] == "OGL"} <= credited
    orc = credited | {c["name"] for c in lic.load_orc_credits()}
    assert {n for n, e in table.items() if e["license"] == "ORC"} <= orc
