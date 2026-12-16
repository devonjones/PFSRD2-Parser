"""recall_knowledge_pass finds the Recall Knowledge block wherever the
description put it (PFSRD2-Parser-wjja). It trails the description, so after a
named subsection (Campaign Role, Gargoyle's Kapoacinth variant) it sits in that
subsection's text, and those creatures and NPCs shipped with no knowledge."""

import pytest

from pfsrd2.creatures import recall_knowledge_pass

RK = (
    '<b><u><a aonid="2638" game-obj="Rules">Recall Knowledge - Beast</a></u> '
    '(<u><a aonid="2" game-obj="Skills">Arcana</a></u>, '
    '<u><a aonid="10" game-obj="Skills">Nature</a></u>)</b>: DC 19<br/>'
    '<b><u><a aonid="2638" game-obj="Rules">Unspecific Lore</a></u></b>: DC 17<br/>'
    '<b><u><a aonid="2638" game-obj="Rules">Specific Lore</a></u></b>: DC 14'
)


def _creature(sections):
    return {"stat_block": {"creature_type": {}}, "sections": sections}


def _check(struct, section):
    (k,) = struct["stat_block"]["creature_type"]["knowledge"]
    assert k["name"] == "Beast"
    assert k["dc"] == 19
    assert [s["name"] for s in k["skills"]] == ["Arcana", "Nature"]
    assert section["text"] == "Swimming instead of Flying."


def test_top_level_section():
    section = {"name": "Gargoyle", "text": "Swimming instead of Flying.<br/>" + RK}
    struct = _creature([section])
    recall_knowledge_pass(struct)
    _check(struct, section)


@pytest.mark.parametrize("depth", [1, 2])
def test_trailing_subsection(depth):
    section = {"name": "Kapoacinth", "text": "Swimming instead of Flying.<br/>" + RK}
    tree = section
    for _ in range(depth):
        tree = {"name": "Gargoyle", "text": "Gargoyles are hunters.", "sections": [tree]}
    struct = _creature([tree])
    recall_knowledge_pass(struct)
    _check(struct, section)
    assert tree["text"] == "Gargoyles are hunters."


def test_a_subsection_holding_only_the_block():
    section = {"name": "Kapoacinth", "text": RK}
    struct = _creature([{"name": "Gargoyle", "text": "x", "sections": [section]}])
    recall_knowledge_pass(struct)
    assert struct["stat_block"]["creature_type"]["knowledge"][0]["dc"] == 19
    assert section["text"] == ""


def test_a_second_block_fails():
    struct = _creature(
        [
            {"name": "A", "text": "x<br/>" + RK},
            {"name": "B", "text": "y<br/>" + RK},
        ]
    )
    with pytest.raises(AssertionError, match="Recall Knowledge found twice"):
        recall_knowledge_pass(struct)
