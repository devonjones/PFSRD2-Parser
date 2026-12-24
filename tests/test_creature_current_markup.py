"""AoN's current monster markup reduces to the snapshot's (PFSRD2-Parser-qkqq)."""

import pytest
from bs4 import BeautifulSoup

import pfsrd2.creatures as creatures
from pfsrd2.creatures import _content_filter, _current_markup_filter, process_recall_knowledge

RK_LINK = {"type": "link", "name": "Recall Knowledge", "game-obj": "Rules", "aonid": 2638}


def _skill(name, aonid):
    return f'<u><a aonid="{aonid}" game-obj="Skills">{name}</a></u>'


def _stats(text):
    return [("Recall Knowledge", text, dict(RK_LINK), None), ("Perception", "+6", None, None)]


def _knowledge(text):
    sb = {"creature_type": {}}
    stats = _stats(text)
    process_recall_knowledge(sb, stats)
    assert [s[0] for s in stats] == ["Perception"]
    return sb["creature_type"]["knowledge"]


def test_one_type():
    (k,) = _knowledge(f"DC 20 • Humanoid ({_skill('Society', 47)})")
    assert (k["name"], k["dc"], k["link"]) == ("Humanoid", 20, RK_LINK)
    assert [(s["name"], s["link"]["aonid"]) for s in k["skills"]] == [("Society", 47)]


@pytest.mark.parametrize("rarity", ["Uncommon", "Rare", "Unique"])
def test_each_type_takes_the_dc_and_the_rarity_note_goes(rarity):
    text = (
        f"DC 33 (includes +5 from {rarity}) • Beast ({_skill('Arcana', 35)}, {_skill('Nature', 43)}),"
        f" Humanoid ({_skill('Society', 47)})"
    )
    beast, humanoid = _knowledge(text)
    assert (beast["name"], beast["dc"], humanoid["name"], humanoid["dc"]) == (
        "Beast",
        33,
        "Humanoid",
        33,
    )
    assert [s["name"] for s in beast["skills"]] == ["Arcana", "Nature"]
    assert beast["link"] is not humanoid["link"]


def test_a_stat_block_without_the_line_is_untouched():
    sb = {"creature_type": {}}
    stats = [("Perception", "+6", None, None)]
    process_recall_knowledge(sb, stats)
    assert len(stats) == 1 and sb == {"creature_type": {}}


@pytest.mark.parametrize(
    "text",
    [
        f"DC 20 (includes +2 from Common) • Fey ({_skill('Nature', 43)})",
        f"DC twenty • Fey ({_skill('Nature', 43)})",
        f"DC 20 • Fey {_skill('Nature', 43)}",
        "DC 20 • Fey (Nature)",
        f"DC 20 • Fey ({_skill('Nature', 43).replace('Skills', 'Rules')})",
    ],
)
def test_an_unknown_shape_fails(text):
    with pytest.raises(AssertionError):
        _knowledge(text)


@pytest.mark.parametrize("link, action", [(None, None), (dict(RK_LINK), "[one-action]")])
def test_a_line_without_its_link_or_with_an_action_fails(link, action):
    stats = [("Recall Knowledge", f"DC 20 • Fey ({_skill('Nature', 43)})", link, action)]
    with pytest.raises(AssertionError):
        process_recall_knowledge({"creature_type": {}}, stats)


CURRENT = (
    '<div id="main"><span><span class="monster-page"><span class="hide-on-print">'
    '<h1 class="title">Troll</h1>Big.</span>'
    '<h3 class="hide-on-print print-stat-block"><a>Print Stat Block</a></h3>'
    '<h1 class="title monster-statblock-name">Troll</h1>'
    "<b>HP</b> 350, <b>Regeneration</b> 40 (deactivated by fire)<hr>"
    '<span class="hanging-indent"><b>Regeneration</b> It heals.</span>'
    "It has <b>Regeneration</b> too."
    "<b>Rend</b> DC 25 Will save."
    '<div class="dos"><div class="dos-entry"><span class="dos-name">Success</span>Fine.</div>'
    '<div class="dos-entry"><span class="dos-name">Failure</span>Not fine.</div></div>'
    '<div class="creature-spellbook-wrapper"><a>Load Spell Descriptions</a></div>'
    '<div class="monster-family hide-on-print"><h2 class="title">All Monsters</h2></div>'
    "</span></span></div>"
)


def _filtered(html):
    soup = BeautifulSoup(html, "html.parser")
    _current_markup_filter(soup, soup.find(id="main"))
    return str(soup)


def test_current_markup_becomes_the_snapshots():
    assert _filtered(CURRENT) == (
        '<div id="main"><span><h1 class="title">Troll</h1>Big.'
        '<h1 class="title monster-statblock-name">Troll</h1>'
        "<b>HP</b> 350, regeneration 40 (deactivated by fire)<hr/>"
        '<span class="hanging-indent"><b>Regeneration</b> It heals.</span>'
        "It has <b>Regeneration</b> too."
        "<b>Rend</b> DC 25 Will save.<br/><b>Success</b> Fine.<br/><b>Failure</b> Not fine."
        '<h2 class="title">All Monsters</h2></span></div>'
    )


def test_a_snapshot_page_is_untouched():
    snapshot = CURRENT.replace(' class="monster-page"', "")
    assert _filtered(snapshot) == str(BeautifulSoup(snapshot, "html.parser"))


@pytest.mark.parametrize(
    "tag",
    [
        '<h3 class="print-stat-block">Reaction: Tail Lash</h3>',
        '<div class="creature-spellbook-wrapper">2nd fireball</div>',
    ],
)
def test_a_dropped_tag_with_content_fails(tag):
    with pytest.raises(AssertionError):
        _filtered(CURRENT.replace("Big.</span>", "Big.</span>" + tag))


def test_the_content_filter_runs_it():
    soup = BeautifulSoup(
        CURRENT.replace('<div id="main">', '<div id="main"><span>nav</span><hr/>'), "html.parser"
    )
    _content_filter(soup)
    assert not soup.select("span.monster-page, h3.print-stat-block, div.dos")


def test_the_stat_block_reads_the_line_before_perception(monkeypatch):
    class Reached(Exception):
        pass

    def senses(section):
        assert section[0] == "Perception"
        raise Reached

    for name in ("process_source", "process_grafts"):
        monkeypatch.setattr(creatures, name, lambda *args: None)
    monkeypatch.setattr(creatures, "process_senses", senses)
    sb = {"creature_type": {}}
    with pytest.raises(Reached):
        creatures.process_stat_block(sb, [_stats(f"DC 18 • Fey ({_skill('Nature', 43)})")], 1)
    assert sb["creature_type"]["knowledge"][0]["dc"] == 18
