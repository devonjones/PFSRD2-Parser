"""Additional Lore sidebars on monster family pages are lore, never abilities.

Dragon family pages bold "Arcane Dragons", "Divine Dragons", ... inside a
"Draconic Groupings" sidebar, and the GMG pages bold their tap lists and forests
(PFSRD2-Parser-tgks, -t4nh). Other sidebar kinds, such as Locations, can hold
real abilities and stay extracted.
"""

import pytest
from bs4 import BeautifulSoup

from pfsrd2.monster_family import _content_filter, _extract_section_abilities

PAGE = """<div id="main"><span>nav</span><hr/><span><h1>Publicans</h1>
<h3 class="title"><img alt="Sidebar - Additional Lore"/> Tap List</h3>
<b>Ale</b>: Andoren beer.<br/><span><b>Wine</b>: Irrisen icewine.</span><br/>
<h2 class="title">Haunted Halls</h2>
<b>Shadow Hop</b> The shade teleports.<br/>
<h3 class="title"><img alt="Sidebar - Locations"/> Lairs</h3>
<b>Breath</b> Fire.</span></div>"""


def _filtered():
    soup = BeautifulSoup(PAGE, "html.parser")
    _content_filter(soup)
    return soup


def test_lore_sidebar_labels_become_strong_at_any_depth():
    soup = _filtered()
    assert [s.get_text() for s in soup.find_all("strong")] == ["Ale", "Wine"]


@pytest.mark.parametrize("heading", ["h1", "h2", "h3"])
def test_any_heading_ends_a_lore_sidebar(heading):
    soup = BeautifulSoup(
        f"""<div id="main"><span>nav</span><hr/><span><h1>Publicans</h1>
<h3 class="title"><img alt="Sidebar - Additional Lore"/> Tap List</h3>
<b>Ale</b>: beer.<br/><{heading}>Next</{heading}><b>Bite</b> Jaws.</span></div>""",
        "html.parser",
    )
    _content_filter(soup)
    assert [b.get_text() for b in soup.find_all("b")] == ["Bite"]


def test_a_b_outside_lore_sidebars_is_left_for_ability_extraction():
    soup = _filtered()
    assert [b.get_text() for b in soup.find_all("b")] == ["Shadow Hop", "Breath"]


def test_a_sidebar_spoiler_warning_is_dropped():
    soup = BeautifulSoup(
        '<div id="main"><span>nav</span><hr/><span><h1>Fetch</h1>'
        '<h3 class="title"><img alt="Sidebar - Additional Lore"/> Freed Fetches</h3>'
        "<b>Warning - this sidebar contains spoilers for the Kingmaker adventure path.</b>"
        "<br/>If a fetch replaces its source, it can become a freed fetch.</span></div>",
        "html.parser",
    )
    _content_filter(soup)
    main = soup.find(id="main")
    h3 = main.find("h3", class_="title")
    assert h3.get_text(strip=True) == "Freed Fetches"
    after = "".join(str(s) for s in h3.next_siblings)
    assert "Warning" not in str(main)
    assert "<br/>" not in after
    assert "If a fetch replaces its source, it can become a freed fetch." in after


def test_only_b_tags_are_abilities_so_lore_labels_yield_none():
    struct = {
        "sections": [
            {
                "name": "Tap List",
                "text": "<strong>Ale</strong>: Andoren beer.",
                "sections": [{"name": "Inner", "text": "<b>Bite</b> Jaws.", "sections": []}],
            }
        ]
    }
    _extract_section_abilities(struct)
    lore = struct["sections"][0]
    assert "abilities" not in lore
    assert [a["name"] for a in lore["sections"][0]["abilities"]] == ["Bite"]


def test_a_sidebar_affliction_takes_its_section_name():
    """Caligni's Darkening Poison prints only its fields, from Saving Throw on (PFSRD2-Parser-fbqx)."""
    section = {
        "name": "Darkening Poison",
        "text": (
            "Many calignis keep several doses of darkening poison.<br/><br/>"
            "<b>Saving Throw</b> DC 16 Fortitude; <b>Maximum Duration</b> 6 rounds; "
            "<b>Stage 1</b> 1d6 poison (1 round); <b>Stage 2</b> 1d6 poison (1 round)"
        ),
        "sections": [],
    }
    _extract_section_abilities({"sections": [section]})
    [affliction] = section["abilities"]
    assert affliction["name"] == "Darkening Poison"
    assert affliction["ability_type"] == "affliction"


def test_a_saving_throw_that_is_not_an_affliction_fails():
    section = {
        "name": "Odd",
        "text": "x<br/><b>Saving Throw</b> The creature rolls twice.",
        "sections": [],
    }
    with pytest.raises(AssertionError):
        _extract_section_abilities({"sections": [section]})


def test_a_headless_affliction_needs_a_named_section():
    section = {
        "text": "<b>Saving Throw</b> DC 16 Fortitude; <b>Maximum Duration</b> 6 rounds; "
        "<b>Stage 1</b> 1d6 poison (1 round)"
    }
    with pytest.raises(AssertionError, match="unnamed section"):
        _extract_section_abilities({"sections": [section]})
