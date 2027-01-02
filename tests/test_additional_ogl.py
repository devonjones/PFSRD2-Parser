"""pfsrd2/data/additional_ogl.json: OGL credits that AoN's Licenses page lacks (mckg)."""

import json
import re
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


PRINTED = {
    "PZOPFB0010": "Pathfinder Bounty #10: Hillcross Roundup",
    "PZOPFB0011": "Pathfinder Bounty #11: Forged Facade",
    "PZOPFB0001": "Pathfinder Bounty #1: The Whitefang Wyrm",
    "PZOPFB0002": "Pathfinder Bounty #2: Blood of the Beautiful",
    "PZOPFB0004": "Pathfinder Bounty #4: Cat’s Cradle",
    "PZOPFB0006": "Pathfinder Bounty #6: The Road from Otari",
    "PZOPFB0009": "Pathfinder Bounty #9: Fishing in Anthusis",
    "PZOPF1002": "Pathfinder One-Shot: Dinner at Lionlodge",
    "PZOPF1001": "Pathfinder One-Shot: Sundered Waves",
    "PZOPFB0005": "Pathfinder Society Bounty #5: Witch’s Winter Holiday",
    "PZOPFB0007": "Pathfinder Society Bounty #7: Cleanup Duty",
    "PZOPFB0008": "Pathfinder Society Bounty #8: The Tireless Path",
    "PZOPFQ0010": "Pathfinder Society Quest #10: The Broken Scales",
    "PZOPFQ0011": "Pathfinder Society Quest #11: A Parchment Tree",
    "PZOPFQ0012": "Pathfinder Society Quest #12: Putrid Seeds",
    "PZOPFQ0013": "Pathfinder Society Quest #13: Falcon’s Descent",
    "PZOPFQ0003": "Pathfinder Society Quest #3: Grehunde’s Gorget",
    "PZOPFQ0004": "Pathfinder Society Quest #4: Port Peril Pub Crawl",
    "PZOPFQ0005": "Pathfinder Society Quest #5: The Dragon Who Stole Evoking Day",
    "PZOPFQ0006": "Pathfinder Society Quest #6: Archaeology in Aspenthar",
    "PZOPFQ0007": "Pathfinder Society Quest #7: A Curious Claim",
    "PZOPFQ0008": "Pathfinder Society Quest #8: Shadows of the Black Sovereign",
    "PZOPFQ0009": "Pathfinder Society Quest #9: Wayfinder Origins",
    "PZOPFS0102": "Pathfinder Society Scenario #1-02: The Mosquito Witch",
    "PZOPFQ0001": "Pathfinder Society Scenario #1A: The Sandstone Secret",
    "PZOPFS0100": "Pathfinder Society Scenario #1–00: Origin of the Open Road",
    "PZOPFS0101": "Pathfinder Society Scenario #1–01: The Absalom Initiation",
    "PZOPFS0104": "Pathfinder Society Scenario #1–04: Bandits of Immenwood",
    "PZOPFS0105": "Pathfinder Society Scenario #1–05: Trailblazer’s Bounty",
    "PZOPFS0106": "Pathfinder Society Scenario #1–06: Lost on the Spirit Road",
}
_TOME = (
    " from the Tome of Horrors Complete</b> © 2011, Necromancer Games, Inc., published and"
    " distributed by Frog God Games; Author: Scott Greene, based on original material by "
)
_BLINDHEIM = f"<b>Blindheim{_TOME}Roger Musson."
THIRD_PARTY = {
    "PZOPFB0006": [_BLINDHEIM],
    "PZOPFB0007": [_BLINDHEIM],
    "PZOPFB0008": [_BLINDHEIM],
    "PZOPFQ0013": [f"<b>Vegepygmy{_TOME}Gary Gygax."],
    "PZOPFS0102": [f"<b>Mite{_TOME}Ian Livingstone and Mark Barnes."],
}


@pytest.mark.parametrize("code", PRINTED)
def test_a_printed_credit_has_every_line_of_its_book(code):
    name = PRINTED[code]
    *others, core, own = ENTRIES[name]["text"].split("<br/>")
    assert others == THIRD_PARTY.get(code, [])
    assert core == (
        "<b>Pathfinder Core Rulebook (Second Edition)</b> © 2019, Paizo Inc.; Authors:"
        " Logan Bonner, Jason Bulmahn, Stephen Radney-MacFarland, and Mark Seifter."
    )
    assert re.fullmatch(rf"<b>{re.escape(name)}</b> ?© 20\d\d, Paizo Inc\.; .+\.", own)
    assert code in ENTRIES[name]["evidence"]
    assert not lic.source_is_orc(name)


@pytest.mark.skipif(_SITE is None, reason="needs pfsrd2-web beside the parser")
def test_every_source_has_a_credit(tmp_path):
    """The licence table's sources are on AoN's Licenses page or in our two credit files."""
    options = SimpleNamespace(stdout=True, dryrun=False, output=str(tmp_path))
    lic.parse_license(str(_SITE / "Licenses.aspx.html"), options)
    (written,) = tmp_path.glob("license/*.json")
    credited = {s["name"] for s in json.loads(written.read_text())["sections"]}
    table = lic.source_licenses()
    assert {n for n, e in table.items() if e["license"] == "OGL"} <= credited
    orc = credited | {c["name"] for c in lic.load_orc_credits()}
    assert {n for n, e in table.items() if e["license"] == "ORC"} <= orc
