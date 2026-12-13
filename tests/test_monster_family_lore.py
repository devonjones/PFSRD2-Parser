"""Additional Lore sidebars on monster family pages are lore, never abilities.

Dragon family pages bold "Arcane Dragons", "Divine Dragons", ... inside a
"Draconic Groupings" sidebar, and the GMG pages bold their tap lists and forests
(PFSRD2-Parser-tgks, -t4nh). Other sidebar kinds (Locations, Geb, Advice and
Rules) do hold real abilities and stay extracted.
"""

from bs4 import BeautifulSoup

from pfsrd2.monster_family import _content_filter, _extract_section_abilities

PAGE = """<div id="main"><span>nav</span><hr/>
<h3 class="title"><img alt="Sidebar - Additional Lore"/> Tap List</h3>
<b>Ale</b>: Andoren beer.<br/>
<h3 class="title"><img alt="Sidebar - Locations"/> Haunted Halls</h3>
<b>Shadow Hop</b> The shade teleports.<br/>
<h3 class="title">Creating Dragons</h3>
<b>Breath</b> Fire.</div>"""


def test_content_filter_records_only_additional_lore_titles():
    titles = set()
    _content_filter(BeautifulSoup(PAGE, "html.parser"), titles)
    assert titles == {"Tap List"}


def test_content_filter_without_a_set_still_filters():
    soup = BeautifulSoup(PAGE, "html.parser")
    _content_filter(soup)
    assert not soup.find("img")


def _sections():
    return {
        "sections": [
            {"name": "Tap List", "text": "<b>Ale</b>: Andoren beer.", "sections": []},
            {
                "name": "Haunted Halls",
                "text": "<b>Shadow Hop</b> The shade teleports.",
                "sections": [],
            },
        ]
    }


def test_a_lore_section_yields_no_abilities_and_keeps_its_text():
    struct = _sections()
    _extract_section_abilities(struct, skip={"Tap List"})
    lore, place = struct["sections"]
    assert "abilities" not in lore
    assert lore["text"] == "<b>Ale</b>: Andoren beer."
    assert [a["name"] for a in place["abilities"]] == ["Shadow Hop"]


def test_by_default_every_section_is_extracted():
    struct = _sections()
    _extract_section_abilities(struct)
    assert [s["abilities"][0]["name"] for s in struct["sections"]] == ["Ale", "Shadow Hop"]
