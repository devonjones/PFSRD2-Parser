"""Additional Lore sidebars on monster family pages are lore, never abilities.

Dragon family pages bold "Arcane Dragons", "Divine Dragons", ... inside a
"Draconic Groupings" sidebar, and the GMG pages bold their tap lists and forests
(PFSRD2-Parser-tgks, -t4nh). Other sidebar kinds (Locations, Geb, Advice and
Rules) do hold real abilities and stay extracted.
"""

from bs4 import BeautifulSoup

from pfsrd2.monster_family import _content_filter, _extract_section_abilities

PAGE = """<div id="main"><span>nav</span><hr/><span><h1>Publicans</h1>
<h3 class="title"><img alt="Sidebar - Additional Lore"/> Tap List</h3>
<b>Ale</b>: Andoren beer.<br/><span><b>Wine</b>: Irrisen icewine.</span><br/>
<h3 class="title"><img alt="Sidebar - Locations"/> Haunted Halls</h3>
<b>Shadow Hop</b> The shade teleports.<br/>
<h3 class="title">Creating Dragons</h3>
<b>Breath</b> Fire.</span></div>"""


def _filtered():
    soup = BeautifulSoup(PAGE, "html.parser")
    _content_filter(soup)
    return soup


def test_lore_sidebar_labels_become_strong_at_any_depth():
    soup = _filtered()
    assert [s.get_text() for s in soup.find_all("strong")] == ["Ale", "Wine"]


def test_a_b_outside_lore_sidebars_is_left_for_ability_extraction():
    soup = _filtered()
    assert [b.get_text() for b in soup.find_all("b")] == ["Shadow Hop", "Breath"]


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
