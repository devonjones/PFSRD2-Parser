"""Stitching "statblock continued" fences (pfsrd2-corpus docs/dialect.md rows 30-32)."""

import pytest

from pfsrd2.corpus_markdown import statblocks, subtiers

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


def test_a_blocks_subtier_comes_from_its_innermost_enclosing_heading_that_prints_one():
    md = (
        "# Encounter\n### Subtier 1–2\n"
        + _fence("RUNE HAZARD 0")
        + "### Subtier 3–4\n"
        + _fence("RUNE HAZARD 2")
        + "## Aftermath\n"
        + _fence("LOOSE STONE HAZARD 1")
        + "# Appendix 2: Subtier 3–4 Statistics\n### Encounter A4\n"
        + _fence("RUNE HAZARD 2")
    )
    assert subtiers(md) == ["Subtier 1–2", "Subtier 3–4", None, "Subtier 3–4"]


def test_a_page_running_head_does_not_end_an_appendix_subtier():
    md = (
        "# Unforgiving Fire\n# Appendix 1: Subtier 1–2 Statistics\n"
        + _fence("BANDIT DISCIPLES (2) CREATURE –1")
        + "# Unforgiving Fire\n"
        + _fence("BANDIT DISCIPLES (2) CREATURE –1")
    )
    assert subtiers(md) == ["Subtier 1–2", "Subtier 1–2"]


def test_the_innermost_heading_that_prints_a_subtier_wins():
    md = "# Appendix 1: Subtier 1–2 Statistics\n### Subtier 3–4\n" + _fence("RUNE HAZARD 2")
    assert subtiers(md) == ["Subtier 3–4"]


def test_a_subtier_label_is_the_same_whatever_dash_or_case_the_heading_prints():
    md = (
        "### subtier 1-2\n"
        + _fence("RUNE HAZARD 0")
        + "### SUBTIER 1–2\n"
        + _fence("RUNE HAZARD 0")
    )
    assert subtiers(md) == ["Subtier 1–2", "Subtier 1–2"]
