"""A full stat block that also prints its base (pfsrd2-7ar Q1, PM 2026-12-18):
"OTARI ILVASHTI CREATURE 9 / [traits] / --- / Male ghost adventurer
(*Pathfinder Bestiary* 166) / **Perception** +18". The block converts as its
own creature without the cite line, and a full-with-base review row keeps the
base as provenance.

The creatures are invented; the cited base (Bestiary 334 Wolf) is pfsrd2-data's.
"""

import json

from pfsrd2.corpus_creatures import KINDS, _without_base, review_kind
from pfsrd2.templated_references import Index, base_line, find_base, parse_citations
from tests.test_corpus_hazards import _GRINDER, _convert, _needs_data, _ref

_WOLF = "e8f380ba948bb720cdfe0852f541a522"  # pfsrd2-data monsters/bestiary/wolf.json


def _hound(cite, name="ASH HOUND", level=3):
    return _ref(
        f"{name} CREATURE {level}",
        "[N] [MEDIUM] [ANIMAL]",
        *(["---", cite] if cite else []),
        "**Perception** +9; low-light vision",
        "**Skills** Athletics +11, Stealth +8",
        "**Str** +4, **Dex** +2, **Con** +3, **Int** –4, **Wis** +1, **Cha** –2",
        "---",
        "**AC** 18; **Fort** +10, **Ref** +7, **Will** +6",
        "**HP** 45",
        "---",
        "**Speed** 35 feet",
        "**Melee** [one-action] jaws +12, **Damage** 1d8+6 piercing",
    )


def _page(printed, md):
    return f"<!-- page pdf={printed + 1} printed={printed} -->\n{md}"


def test_the_base_line_is_the_cite_between_the_traits_and_the_first_stat():
    lines = _hound("Variant wolf (*Pathfinder Bestiary* 334)").split("\n")[1:-1]
    assert lines[base_line(lines)] == "Variant wolf (*Pathfinder Bestiary* 334)"
    assert base_line(_hound(None).split("\n")[1:-1]) is None


def test_a_block_with_no_traits_line_is_a_restating_reference_not_a_base_line():
    lines = ["URUSHIL CREATURE 18", "Elite marilith (*Pathfinder Bestiary* 6, 81)", "**AC** 45"]
    assert base_line(lines) is None
    # a cite below some other first line is no base line either: only a traits line opens one
    assert base_line(["URUSHIL CREATURE 18", "Female demon", *lines[1:]]) is None


def test_the_base_line_and_the_rule_above_it_leave_the_body():
    # the parser drops stray text on a traits line, so only this sees a cite left behind
    lines = ["ASH HOUND CREATURE 3", "[N]", "---", "Variant wolf (Page 12)", "**Perception** +9"]
    body, base = _without_base(KINDS["CREATURE"], lines, "\n".join(lines), "Ash Hound")
    assert body == "ASH HOUND CREATURE 3\n[N]\n**Perception** +9"
    assert base["phrase"] == "Variant wolf" and base["citations"] == [(None, [12])]


def _rec(name, book, page):
    return {"name": name, "game-id": name, "sources": [{"name": book, "page": page}]}


def test_a_base_one_page_off_is_found_in_its_cited_book_not_inferred():
    wolf = _rec("Wolf", "Bestiary", 333)
    found, inferred = find_base(
        "Wolf", parse_citations("*Pathfinder Bestiary* 334"), "Book X", Index([wolf], [], [])
    )
    assert found == ("Bestiary", 334, wolf, []) and not inferred


def test_an_uncited_base_defaults_to_the_citing_book_not_inferred():
    wolf = _rec("Wolf", "Book X", 5)
    found, inferred = find_base("Wolf", [], "Book X", Index([wolf], [], []))
    assert found == ("Book X", None, wolf, []) and not inferred


def test_a_cite_after_the_first_stat_is_not_a_base_line():
    # an Items line citing a poison's book is gear, not what the creature was built from
    lines = ["ASH HOUND CREATURE 3", "[N]", "**Perception** +9", "*Pathfinder Bestiary* 51"]
    assert base_line(lines) is None


@_needs_data
def test_a_full_block_with_a_base_converts_without_it_and_reviews_the_base(tmp_path, monkeypatch):
    md = _page(10, _hound("Variant wolf (*Pathfinder Bestiary* 334)"))
    counts, review, out, _ = _convert(tmp_path, monkeypatch, md, kind="CREATURE")

    rec = json.loads((out / "ash_hound.json").read_text())
    assert "Variant wolf" not in json.dumps(rec)
    assert counts["full"] == 1
    (row,) = review
    assert row["class"] == "full-with-base" and row["name"] == "Ash Hound"
    assert row["base"] == _WOLF
    assert row["reason"] == "full block prints its base: Variant wolf (*Pathfinder Bestiary* 334)"
    assert review_kind(row["reason"]) == "full with base"


@_needs_data
def test_an_in_book_base_resolves_to_the_books_own_block_printed_later(tmp_path, monkeypatch):
    md = _page(10, _hound("Page 12", "ASH HOUNDS (2)")) + "\n" + _page(12, _hound(None))
    _, review, out, _ = _convert(tmp_path, monkeypatch, md, kind="CREATURE")

    base = json.loads((out / "ash_hound.json").read_text())["game-id"]
    (row,) = [r for r in review if r["class"] == "full-with-base"]
    assert row["name"] == "Ash Hounds" and row["base"] == base


@_needs_data
def test_a_base_that_resolves_to_the_block_itself_is_unresolved(tmp_path, monkeypatch):
    # nothing at the cited page, so the search falls back to the citing book,
    # which holds this block's own record
    md = _page(10, _hound("*Pathfinder Bestiary* 999"))
    _, review, _, _ = _convert(tmp_path, monkeypatch, md, kind="CREATURE")

    (row,) = review
    assert row["class"] == "full-with-base" and row["base"] == ""


@_needs_data
def test_an_unresolved_base_is_still_reviewed_with_no_game_id(tmp_path, monkeypatch):
    md = _page(10, _hound("Male wolf lord (*Pathfinder Bestiary* 334)"))
    _, review, _, _ = _convert(tmp_path, monkeypatch, md, kind="CREATURE")

    (row,) = review
    assert row["class"] == "full-with-base" and row["base"] == ""


@_needs_data
def test_an_italic_line_that_is_no_citation_fails_its_block_only(tmp_path, monkeypatch):
    md = (
        _page(10, _hound("*The air smells of ash.*"))
        + "\n"
        + _page(12, _hound(None, "EMBER HOUND"))
    )
    _, review, out, failures = _convert(
        tmp_path, monkeypatch, md, kind="CREATURE", failures_ok=True
    )

    ((name, err),) = failures
    assert name == "ASH HOUND" and "citation with no page" in err
    assert [p.name for p in out.iterdir()] == ["ember_hound.json"] and review == []


@_needs_data
def test_a_base_line_printed_straight_after_the_traits_is_dropped(tmp_path, monkeypatch):
    lines = _hound("Variant wolf (*Pathfinder Bestiary* 334)").split("\n")
    del lines[3]  # the rule between the traits and the base line
    _, review, out, _ = _convert(
        tmp_path, monkeypatch, _page(10, "\n".join(lines)), kind="CREATURE"
    )

    assert (out / "ash_hound.json").exists()
    (row,) = review
    assert row["base"] == _WOLF


@_needs_data
def test_a_hazard_keeps_a_cite_after_its_traits_as_main_does(tmp_path, monkeypatch):
    # the full-with-base decision is for creatures; hazards are pfsrd2-i24's
    md = _GRINDER.replace("[TRAP]\n", "[TRAP]\n---\n*Pathfinder GM Core* 107\n")
    _, review, out, _ = _convert(tmp_path, monkeypatch, _page(10, md))

    assert "*Pathfinder GM Core* 107" in (out / "clatter_grinder.json").read_text()
    assert review == []
