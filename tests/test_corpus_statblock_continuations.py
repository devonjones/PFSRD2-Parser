"""Stitching "statblock continued" fences (pfsrd2-corpus docs/dialect.md rows 30-32)."""

import pytest

from pfsrd2.corpus_markdown import statblocks

_PAGE = "<!-- page pdf={pdf} printed={printed} -->\n"


def _fence(body, cont=""):
    return f"```statblock{cont}\n{body}\n```\n"


def test_an_unnamed_continuation_joins_the_most_recent_block_past_a_sidebar():
    md = (
        _PAGE.format(pdf=10, printed=9)
        + _fence("GOBLIN WAR CHANTER CREATURE 1\n**Perception** +5")
        + "> [!sidebar] GOBLIN SONGS\n> Goblins sing.\n"
        + "![](images/x.png)\n### Goblin Lore\nProse between.\n"
        + _PAGE.format(pdf=11, printed=10)
        + _fence("**Speed** 25 feet", " continued")
    )
    ((body, page),) = statblocks(md)
    assert body.endswith("**Perception** +5\n**Speed** 25 feet")
    assert page == "9"


def test_a_named_continuation_joins_its_owner_not_the_nearest_block():
    md = (
        _fence("HILL GIANT CREATURE 7\n**Perception** +13")
        + _fence("STONE GIANT CREATURE 8\n**Perception** +16")
        + "> [!sidebar] GIANT LORE\n> text\n"
        + _fence("**Speed** 35 feet", " continued HILL GIANT CREATURE 7")
    )
    (hill, _), (stone, _) = statblocks(md)
    assert hill.endswith("**Speed** 35 feet")
    assert "Speed" not in stone


def test_a_named_continuation_whose_owner_is_missing_fails():
    md = _fence("HILL GIANT CREATURE 7\n**Perception** +13") + _fence(
        "**Speed** 35 feet", " continued STONE GIANT CREATURE 8"
    )
    with pytest.raises(AssertionError, match="names no earlier block"):
        statblocks(md)
