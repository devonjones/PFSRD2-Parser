"""A template's own "Add the listed ... abilities" sentence is a change (PFSRD2-Parser-1k7d).

The mythic role templates print their pool in the stat block itself, under
"Add the listed mythic abilities up to the creature's level." Without a change
record the engine adds the whole pool, and a change_override has no record
to attach its hand-encoded effects to.
"""

from pfsrd2.monster_template import _try_extract_changes

GRANT = (
    'Add the listed <a game-obj="Rules" aonid="3341">mythic abilities</a> '
    "up to the creature's level."
)
PROSE = "Mythic brutes are hardy foes."


def _mt(text):
    mt = {"type": "stat_block_section", "subtype": "monster_template", "text": text}
    _try_extract_changes(mt, mt)
    return mt


def test_the_grant_sentence_becomes_a_change_carrying_the_pool():
    mt = _mt(f"{GRANT}<br/><br/>{PROSE}<br/><b>Titanic Might</b> It ignores size limits.")
    (change,) = mt["changes"]
    assert change["text"] == "Add the listed mythic abilities up to the creature's level."
    assert [a["name"] for a in change["abilities"]] == ["Titanic Might"]
    assert [link["aonid"] for link in change["links"]] == [3341]
    assert "abilities" not in mt


def test_the_stat_block_keeps_its_prose_but_not_the_grant():
    mt = _mt(f"{GRANT}<br/><br/>{PROSE}<br/><b>Titanic Might</b> It ignores size limits.")
    assert PROSE in mt["text"]
    assert "listed" not in mt["text"]
    assert "<b>" not in mt["text"]


def test_a_pool_without_the_grant_stays_a_pool():
    # Twinned: abilities in the stat block with no grant sentence. The
    # engine applies a change-less template's pool itself.
    mt = _mt(f"{PROSE}<br/><b>Twin Bond</b> The twins share a bond.")
    assert "changes" not in mt
    assert [a["name"] for a in mt["abilities"]] == ["Twin Bond"]


def test_prose_before_the_grant_stays_in_the_stat_block():
    # The grant is matched from "Add", so unpunctuated prose ahead of it is
    # neither swallowed into the change text nor dropped from the stat block.
    mt = _mt(f"Lead-in prose {GRANT}<br/><b>Titanic Might</b> It ignores size limits.")
    assert mt["changes"][0]["text"].startswith("Add the listed")
    assert "Lead-in prose" in mt["text"]
