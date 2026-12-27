"""reconcile: the value rules, links and the record shape (the superrepo's
docs/source-layers.md, sections 2 and 3; pfsrd2-l6kg.1 items 11-14, 17, 18)."""

import collections
import copy
import json
import os
import runpy
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

import pfsrd2.reconcile as reconcile
from pfsrd2 import reconcile_books as books
from pfsrd2.reconcile import (
    NOISE,
    PATTERNS,
    aon_newer,
    aon_only_links,
    as_creature_text,
    family_unconverted,
    normalise,
    npc_type,
    recall_knowledge,
    reconcile_layers,
    reconcile_pair,
    rulings_from,
    sections_unconverted,
    source_marker,
    split_element,
)
from pfsrd2.reconcile_books import BadInput

FIXTURES = Path(__file__).parent / "fixtures"
CITATION = {"book": "PZO12015", "page": 30, "printing": "unknown"}


def _pair(**fields):
    """A minimal AoN record and its corpus twin; fields are (aon, corpus) values."""
    aon = {"type": "creature", "game-id": "g1", "aonid": 7, "name": "Wolf"}
    corpus = {"type": "creature", "game-id": "g1", "corpus": dict(CITATION), "name": "Wolf"}
    for key, (a, c) in fields.items():
        if a is not None:
            aon[key] = a
        if c is not None:
            corpus[key] = c
    return aon, corpus


_ROW_KEYS = {"game-id", "path", "aon", "corpus", "chosen", "rule", "ruling", "class"}


def _run(aon, corpus, **kw):
    record, rows, used, problems, dropped = reconcile_pair(aon, corpus, **kw)
    for r in rows:  # every row, whatever rule made it, has the report's shape
        assert r.keys() == _ROW_KEYS, r
    return record, {r["path"]: r for r in rows}, problems, dropped


def _ruling(path, aon, corpus, chosen, cls="real_difference", rid="r1"):
    return {
        ("g1", path): {
            "id": rid,
            "book": "PZO12015",
            "game-id": "g1",
            "path": path,
            "aon": aon,
            "corpus": corpus,
            "chosen": chosen,
            "class": cls,
        }
    }


def _cls(name):
    return lambda row: name


# --- the value rules, in order ---


def test_rule_1_a_ruling_decides():
    record, rows, problems, _ = _run(
        *_pair(text=("AoN", "print")), rulings=_ruling("text", "AoN", "print", "aon")
    )
    assert record["text"] == "AoN" and problems == []
    assert rows["text"]["rule"] == 1 and rows["text"]["ruling"] == "r1"


def test_rule_1_a_stale_ruling_is_a_problem():
    _, _, problems, _ = _run(
        *_pair(text=("AoN", "print, later")), rulings=_ruling("text", "AoN", "print", "aon")
    )
    assert [p for _, p in problems] == ["stale: a source value no longer equals the ruling's"]


_LONG_TEXT = "A long AoN text. " * 25


def test_rule_1_a_hashed_ruling_decides_a_long_value():
    stored = {"sha256": books._digest(_LONG_TEXT)}
    assert books.is_hashed(stored)
    record, rows, problems, _ = _run(
        *_pair(text=(_LONG_TEXT, "print")), rulings=_ruling("text", stored, "print", "aon")
    )
    assert problems == [] and record["text"] == _LONG_TEXT
    assert rows["text"]["rule"] == 1 and rows["text"]["aon"] == _LONG_TEXT


def test_rule_1_a_hashed_ruling_goes_stale_on_a_one_character_change():
    stored = {"sha256": books._digest(_LONG_TEXT)}
    _, rows, problems, _ = _run(
        *_pair(text=(_LONG_TEXT[:-2] + ".", "print")),
        rulings=_ruling("text", stored, "print", "aon"),
    )
    assert [p for _, p in problems] == ["stale: a source value no longer equals the ruling's"]


def test_rule_1_a_hash_for_a_value_that_fits_the_cap_is_a_problem():
    stored = {"sha256": books._digest(_LONG_TEXT)}
    _, _, problems, _ = _run(
        *_pair(text=("AoN", "print")), rulings=_ruling("text", stored, "print", "aon")
    )
    assert [p for _, p in problems] == [
        "stale: a source value no longer equals the ruling's",
        "aon value is hashed but fits the cap",
    ]


def test_rule_1_a_hashed_corpus_value_that_fits_the_cap_is_a_problem():
    stored = {"sha256": books._digest("print")}
    _, _, problems, _ = _run(
        *_pair(text=("AoN", "print")), rulings=_ruling("text", "AoN", stored, "aon")
    )
    assert [p for _, p in problems] == ["corpus value is hashed but fits the cap"]


def test_a_stale_hashed_text_ruling_leaves_its_parts_unknown():
    aon = {"name": "Gaze", "effect": "AoN effect."}
    text = "As bogey. " + _LONG_TEXT
    corpus = {"name": "Gaze", "text": text}
    stored = {"sha256": books._digest(text + "!")}
    _, rows, _, _ = _run(
        *_pair(ability=(aon, corpus)), rulings=_ruling("ability.text", None, stored, "aon")
    )
    assert rows["ability.effect"]["class"] == "unknown"
    stored = {"sha256": books._digest(text)}
    _, rows, _, _ = _run(
        *_pair(ability=(aon, corpus)), rulings=_ruling("ability.text", None, stored, "aon")
    )
    assert rows["ability.effect"]["class"] == "real_difference"


def test_rule_1_a_ruling_against_its_class_is_a_problem():
    _, _, problems, _ = _run(
        *_pair(text=("AoN", "print")),
        rulings=_ruling("text", "AoN", "print", "aon", cls="aon_error"),
    )
    assert [p for _, p in problems] == ["chooses aon against its class aon_error"]


@pytest.mark.parametrize("cls, chosen", [("converter_bug", "aon"), ("aon_error", "corpus")])
@pytest.mark.parametrize("absent", ["aon", "corpus"])
def test_rule_2_a_culprit_class_decides_even_with_the_chosen_side_absent(cls, chosen, absent):
    values = {"aon": "AoN", "corpus": "print"}
    values[absent] = None
    record, rows, _, _ = _run(*_pair(text=(values["aon"], values["corpus"])), patterns=(_cls(cls),))
    assert rows["text"]["rule"] == 2 and rows["text"]["chosen"] == chosen
    assert record.get("text") == values[chosen]


@pytest.mark.parametrize(
    "aon, corpus, kept", [("AoN", None, "AoN"), (None, "print", "print"), ([], [1], [1])]
)
def test_rule_3_the_side_with_content_wins(aon, corpus, kept):
    record, rows, _, _ = _run(*_pair(text=(aon, corpus)), aon_is_newer=False)
    assert rows["text"]["rule"] == 3 and record["text"] == kept


def test_rule_4_an_expansion_takes_aons_text():
    record, rows, _, _ = _run(*_pair(text=("The wolf howls.", "As kikimora.")))
    assert rows["text"]["rule"] == 4 and record["text"] == "The wolf howls."


def test_rule_4_skips_a_text_against_a_list():
    _, rows, _, _ = _run(*_pair(text=("The wolf howls.", ["As kikimora."])))
    assert rows["text"]["rule"] == 6


def test_rule_4_is_a_closed_list():
    _, rows, _, _ = _run(*_pair(text=("The wolf howls.", "As kikimora, but 10 HP.")))
    assert rows["text"]["rule"] == 6


@pytest.mark.parametrize("print_text", ["As wolf; it howls.", "As wolf", "As wolf, it howls."])
def test_rule_4_needs_one_clause_and_its_period(print_text):
    _, rows, _, _ = _run(*_pair(text=("The wolf howls.", print_text)))
    assert rows["text"]["rule"] == 6


def test_rule_3_comes_before_rule_4():
    record, rows, _, _ = _run(*_pair(text=("", "As wolf.")))
    assert rows["text"]["rule"] == 3 and record["text"] == "As wolf."


def test_rule_4_comes_before_rule_5():
    _, rows, _, _ = _run(*_pair(text=("The wolf howls.", "As wolf.")), aon_is_newer=True)
    assert rows["text"]["rule"] == 4


def test_an_alias_joined_pair_takes_aon_s_game_id():
    aon, corpus = _pair(text=("AoN", "print"))
    corpus["game-id"] = "c" * 32
    rul = _ruling("text", "AoN", "print", "aon")
    record, rows, _, _ = _run(aon, corpus, rulings=rul)
    assert record["game-id"] == "g1" and record["text"] == "AoN"
    assert rows["text"]["game-id"] == "g1" and rows["text"]["ruling"] == "r1"


def test_rule_4_matches_the_whole_print_text():
    _, rows, _, _ = _run(*_pair(text=("The wolf howls.", "As wolf. It also howls.")))
    assert rows["text"]["rule"] == 6


def test_a_ruling_stale_on_the_aon_side_is_a_problem():
    rul = _ruling("text", "old AoN", "print", "corpus")
    _, _, problems, _ = _run(*_pair(text=("AoN", "print")), rulings=rul)
    assert problems == [("r1", "stale: a source value no longer equals the ruling's")]


def test_rule_5_aon_wins_with_newer_errata():
    record, rows, _, _ = _run(*_pair(text=("AoN", "print")), aon_is_newer=True)
    assert rows["text"]["rule"] == 5 and record["text"] == "AoN"


def test_rule_6_otherwise_print_wins():
    record, rows, _, _ = _run(*_pair(text=("AoN", "print")))
    assert rows["text"] == {
        "game-id": "g1",
        "path": "text",
        "aon": "AoN",
        "corpus": "print",
        "chosen": "corpus",
        "rule": 6,
        "ruling": None,
        "class": "unknown",
    }
    assert record["text"] == "print"


def test_values_equal_after_normalisation_publish_aons_text_and_give_no_row():
    record, rows, _, _ = _run(*_pair(text=("Nymph's Beauty - 1", "Nymph\u2019s Beauty \u2013 1")))
    assert rows == {} and record["text"] == "Nymph's Beauty - 1"


@pytest.mark.parametrize(
    "form, newer",
    [
        ("AoN lists no errata", False),
        ("PDF last modified 2024-01-02 before AoN errata 2024-06-01", True),
        ("text check 2026-12-01: PDF before AoN errata 2024-06-01", True),
        ("PDF last modified 2024-07-02 after AoN errata 2024-06-01", False),
        (
            "PDF last modified 2024-07-02 after AoN errata 2024-06-01 (that errata is for the legacy book)",
            False,
        ),
    ],
)
def test_errata_forms(form, newer):
    assert aon_newer(form) is newer


@pytest.mark.parametrize(
    "form",
    [
        "unknown: no PDF date",
        "",
        "AoN lists no errata.",
        "PDF last modified 2024-1-02 before AoN errata 2024-06-01",
        "PDF last modified 24-01-02 before AoN errata 2024-06-01",
        "PDF last modified 2024-01-0x before AoN errata 2024-06-01",
        "PDF last modified 2024/01/02 before AoN errata 2024-06-01",
    ],
)
def test_an_unaccepted_errata_form_raises(form):
    with pytest.raises(ValueError):
        aon_newer(form)


# --- invariant: no AoN value lost without a report row ---


def _is_link(v):
    return isinstance(v, dict) and v.get("type") == "link"


def _leaves_and_links(value, leaves, links):
    """AoN leaves (NOISE keys skipped) and link pairs, found independently
    of reconcile.py's own walkers."""
    if _is_link(value):
        links.append(normalise([value.get("name"), [value.get("game-obj"), value.get("aonid")]]))
    elif isinstance(value, dict):
        for k, v in value.items():
            if k in NOISE and k != "links" and not _is_link(v):
                continue
            _leaves_and_links(v, leaves, links)
    elif isinstance(value, list):
        for v in value:
            _leaves_and_links(v, leaves, links)
    elif value is not None and value != "":
        leaves.append(normalise(value))
    return leaves, links


def lost_values(aon, record, rows, not_carried):
    """Every AoN leaf and link is in the record, inside a row's AoN value,
    or (links) reported as not carried. Returns what is in none of them."""
    a_leaves, a_links = _leaves_and_links(aon, [], [])
    r_leaves, r_links = _leaves_and_links(record, [], [])
    # links rows hold pairs; an aon-chosen row's value is already in the record
    texts = [r["aon"] for r in rows if not r["path"].endswith("links") and r.get("chosen") != "aon"]
    in_rows = collections.Counter(repr(v) for t in texts for v in _leaves_and_links(t, [], [])[0])
    kept = collections.Counter(map(repr, r_leaves))
    lost = []
    for v in a_leaves:
        for pool in (kept, in_rows):
            if pool[repr(v)]:
                pool[repr(v)] -= 1
                break
        else:
            lost.append(v)
    kept_links = collections.Counter(map(repr, r_links))
    told = collections.Counter(repr(normalise(n)) for n in not_carried)
    for pair in a_links:
        for pool in (kept_links, told):
            if pool[repr(pair)]:
                pool[repr(pair)] -= 1
                break
        else:
            lost.append(pair)
    return lost


def test_no_aon_value_is_lost_without_a_report_row():
    hp = [{"hp": 20, "abilities": [{"name": "Regen", "link": _link("regen", 3)}]}]
    src = {"name": "Feybound", "type": "source", "errata": _link("2.0", 216, "Sources")}
    effects_a = [{"level": 1, "text": "fear", "sources": [src]}]
    effects_c = [{"level": 1, "text": "fear!", "sources": [dict(src, errata=None)]}]
    aon, corpus = _pair(
        text=("AoN", "print"),
        hitpoints=(hp, hp),
        effects=(effects_a, effects_c),
        ability=(
            {"name": "G", "text": "AoN slowed", "links": [_link("slowed", 92), _link("x", 1)]},
            {"name": "G", "text": "print slowed", "links": []},
        ),
    )
    record, rows, _, problems, dropped = reconcile_pair(aon, corpus)
    assert problems == []
    assert lost_values(aon, record, rows, [link for _, link in dropped]) == []


def _errata_pair(a_err, c_err):
    src = {"name": "Feybound", "type": "source", "page": 3}
    a, c = dict(src), dict(src)
    if a_err:
        a["errata"] = a_err
    if c_err:
        c["errata"] = c_err
    return _pair(sources=([a], [c]))


def test_a_link_object_dropped_by_a_ruling_is_reported():
    aon, corpus = _errata_pair(_link("2.0", 216, "Sources"), None)
    path = "sources[Feybound].errata"
    rul = _ruling(path, {"name": "2.0", "type": "link"}, None, "corpus")
    record, rows, _, problems, dropped = reconcile_pair(aon, corpus, rulings=rul)
    assert problems == [] and rows[0]["ruling"] == "r1"
    assert "errata" not in record["sources"][0]
    assert dropped == [(path, ["2.0", ["Sources", 216]])]
    assert lost_values(aon, record, rows, [link for _, link in dropped]) == []


def test_differing_link_objects_are_compared_whole_not_merged():
    aon, corpus = _errata_pair(_link("2.0", 216, "Sources"), _link("2.1", 217, "Sources"))
    record, rows, _, _, dropped = reconcile_pair(aon, corpus)
    assert [r["path"] for r in rows] == ["sources[Feybound].errata"]
    assert record["sources"][0]["errata"] == _link("2.1", 217, "Sources")
    assert dropped == [("sources[Feybound].errata", ["2.0", ["Sources", 216]])]


def test_a_non_link_object_in_a_corpus_won_value_reports_no_link():
    aon = [{"level": 1, "text": "fear", "held": {"name": "n1", "type": "source"}}]
    corpus = [{"level": 1, "text": "fear!"}]
    _, rows, _, dropped = _run(*_pair(effects=(aon, corpus)))
    assert rows["effects"]["chosen"] == "corpus" and dropped == []


def test_a_link_against_a_plain_object_is_compared_whole():
    aon, corpus = _errata_pair(_link("2.0", 216, "Sources"), {"name": "2.1"})
    record, rows, _, _, dropped = reconcile_pair(aon, corpus)
    assert [r["path"] for r in rows] == ["sources[Feybound].errata"]
    assert record["sources"][0]["errata"] == {"name": "2.1"}
    assert dropped == [("sources[Feybound].errata", ["2.0", ["Sources", 216]])]


def test_a_plain_object_against_a_link_is_compared_whole():
    aon, corpus = _errata_pair({"name": "2.0"}, _link("2.1", 217, "Sources"))
    record, rows, _, _, dropped = reconcile_pair(aon, corpus)
    assert [r["path"] for r in rows] == ["sources[Feybound].errata"]
    assert record["sources"][0]["errata"] == _link("2.1", 217, "Sources")
    assert dropped == []


def test_a_not_carried_link_keeps_aon_s_spelling():
    aon = {"name": "G", "text": "AoN", "links": [_link("Nymph\u2019s Gaze", 9)]}
    _, _, _, dropped = _links_run(aon, {"name": "G", "text": "print", "links": []})
    assert dropped == [("ability.links", ["Nymph\u2019s Gaze", ["Conditions", 9]])]


def test_one_row_value_excuses_only_one_lost_copy():
    aon = {"a": "x", "b": "x"}
    assert lost_values(aon, {}, [{"path": "a", "aon": "x"}], []) == ["x"]


def test_an_aon_chosen_row_does_not_excuse_a_second_copy():
    row = {"path": "a", "aon": "x", "chosen": "aon"}
    assert lost_values({"a": "x", "b": "x"}, {"a": "x"}, [row], []) == ["x"]


def test_a_links_row_does_not_excuse_a_lost_leaf():
    aon = {"obj": "Conditions"}
    row = {"path": "ability.links", "aon": [["slowed", ["Conditions", 92]]]}
    assert lost_values(aon, {}, [row], []) == ["Conditions"]


def test_the_invariant_catches_a_silent_loss():
    aon, corpus = _pair(text=("AoN", "print"))
    record, rows, _, _, _ = reconcile_pair(aon, corpus)
    assert lost_values(aon, record, [], []) == ["AoN"]
    aon["ability"] = {"name": "G", "links": [_link("slowed", 92)]}
    assert lost_values(aon, {}, [], [])[-1] == ["slowed", ["Conditions", 92]]


# --- named elements ---


def _abilities(*names):
    return [{"name": n, "text": f"{n} text"} for n in names]


def test_elements_pair_by_name_and_occurrence_not_index():
    aon = _abilities("Melee", "Melee", "Bite")
    corpus = list(reversed(_abilities("Melee", "Melee", "Bite")))
    corpus[0]["text"] = "Bite, print"
    record, rows, _, _ = _run(*_pair(actions=(aon, corpus)))
    assert list(rows) == ["actions[Bite].text"]
    assert [a["name"] for a in record["actions"]] == ["Melee", "Melee", "Bite"]
    assert record["actions"][2]["text"] == "Bite, print"


def test_an_element_with_no_partner_is_a_one_sided_row_under_its_own_name():
    aon = _abilities("FFocus Gaze")
    corpus = _abilities("Focus Gaze")
    _, rows, _, _ = _run(*_pair(actions=(aon, corpus)))
    assert sorted(rows) == ["actions[FFocus Gaze]", "actions[Focus Gaze]"]


def test_a_corpus_only_element_keeps_its_place():
    record, _, _, _ = _run(*_pair(actions=(_abilities("A", "C"), _abilities("A", "B", "C"))))
    assert [a["name"] for a in record["actions"]] == ["A", "B", "C"]


def test_a_split_degree_of_success_is_a_converter_bug():
    record, rows, _, _ = _run(
        *_pair(actions=(_abilities("Gaze"), _abilities("Gaze", "Critical Success"))),
        patterns=PATTERNS,
    )
    row = rows["actions[Critical Success]"]
    assert (row["class"], row["chosen"], row["rule"]) == ("converter_bug", "aon", 2)
    assert [a["name"] for a in record["actions"]] == ["Gaze"]


def test_a_repeated_name_is_labelled_by_occurrence():
    corpus = _abilities("Melee", "Melee")
    corpus[1]["text"] = "print"
    _, rows, _, _ = _run(*_pair(actions=(_abilities("Melee", "Melee"), corpus)))
    assert list(rows) == ["actions[Melee#2].text"]


@pytest.mark.parametrize(
    "name",
    [
        "Critical Success",
        "Success",
        "Failure",
        "Critical Failure",
        "Effect",
        "Requirement",
        "Requirements",
        "Stage 2",
        "Stage 12",
    ],
)
def test_split_element_classes_each_split_name(name):
    assert split_element({"aon": None, "corpus": {"name": name}}) == "converter_bug"


@pytest.mark.parametrize(
    "row",
    [
        {"aon": None, "corpus": {"name": "Bite"}},
        {"aon": None, "corpus": {"name": "Critical Success Bite"}},
        {"aon": None, "corpus": {"name": "Stage"}},
        {"aon": None, "corpus": {"name": "Stage two"}},
        {"aon": {"name": "Success"}, "corpus": {"name": "Success"}},
        {"aon": None, "corpus": "Success"},
        {"aon": None, "corpus": {}},
    ],
)
def test_split_element_leaves_other_rows_alone(row):
    assert split_element(row) is None


def test_normalise_reaches_into_lists_and_objects():
    value = ["\u201cx\u201d", {"k": ["a\u2212b"]}]
    assert normalise(value) == ['"x"', {"k": ["a-b"]}]


_NOISE_KEYS = [
    "aonid", "corpus", "game-id", "schema_version", "license", "links", "link", "alt",
    "game-obj", "edition", "universal_monster_ability", "href", "alternate_link", "image",
    "images", "blog_clearance",
]  # fmt: skip


@pytest.mark.parametrize("key", [k for k in _NOISE_KEYS if k != "links"])  # links: own rows
def test_a_noise_key_differing_inside_a_holder_gives_no_row(key):
    aon = {"name": "Gaze", "text": "x", key: "AoN's"}
    corpus = {"name": "Gaze", "text": "x", key: "print's"}
    _, rows, _, _ = _run(*_pair(ability=(aon, corpus)))
    assert rows == {}


def test_normalise_maps_every_listed_character():
    assert normalise("\u2018a\u2019 \u201cb\u201d c\u2013d e\u2212f") == "'a' \"b\" c-d e-f"


def test_links_merge_when_the_corpus_holder_has_no_links_key():
    aon = {"name": "G", "text": "AoN slowed", "links": [_link("slowed", 92)]}
    links, rows, _, dropped = _links_run(aon, {"name": "G", "text": "print slowed"})
    assert rows["ability.text"]["chosen"] == "corpus"
    assert links == [_link("slowed", 92)] and dropped == []


def test_corpus_links_publish_when_the_aon_holder_has_no_links_key():
    corpus = {"name": "G", "text": "print slowed", "links": [_link("slowed", 92)]}
    links, _, _, dropped = _links_run({"name": "G", "text": "AoN"}, corpus)
    assert links == [_link("slowed", 92)] and dropped == []


def test_links_merge_matches_an_aon_link_name_with_curly_quotes_and_capitals():
    aon = {"name": "G", "text": "AoN", "links": [_link("Nymph\u2019s Gaze", 9)]}
    links, _, _, dropped = _links_run(aon, {"name": "G", "text": "print nymph's gaze", "links": []})
    assert links == [_link("Nymph\u2019s Gaze", 9)] and dropped == []


def test_a_marked_spell_name_matches_a_curly_aon_name():
    aon = {"spells": [{"name": "nymph\u2019s tear", "level": 1}]}
    corpus = {"spells": [{"name": "nymph's tear LODM", "level": 1}]}
    _, rows, _, _ = _run(*_pair(x=(aon, corpus)), patterns=PATTERNS)
    assert rows["x.spells[nymph\u2019s tear].name"]["class"] == "converter_bug"


def test_a_rule_4_row_has_no_ruling_and_an_unknown_class():
    _, rows, _, _ = _run(*_pair(text=("The wolf howls.", "As wolf.")))
    row = rows["text"]
    assert (row["rule"], row["ruling"], row["class"]) == (4, None, "unknown")


@pytest.mark.parametrize(
    "field, aon, corpus",
    [
        ("actions", [{"text": "b"}], [{"name": "Bite", "text": "b"}]),
        ("spell_list", ["fire"], [{"level": 1, "spells": []}]),
        ("hitpoints", ["20"], [{"hp": 20}]),
    ],
)
def test_a_list_keyed_on_the_corpus_side_only_is_compared_whole(field, aon, corpus):
    _, rows, _, _ = _run(*_pair(**{field: (aon, corpus)}))
    assert list(rows) == [field]


@pytest.mark.parametrize(
    "a, c", [("Nymph\u2019s Gaze", "Nymph's Gaze"), ("Nymph's Gaze", "Nymph\u2019s Gaze")]
)
def test_links_differing_only_by_normalisation_give_no_row(a, c):
    aon = {"name": "G", "text": "x", "links": [_link(a, 9)]}
    corpus = {"name": "G", "text": "x", "links": [_link(c, 9)]}
    _, rows, _, _ = _links_run(aon, corpus)
    assert "ability.links" not in rows


@pytest.mark.parametrize(
    "a, c", [("Nymph\u2019s Gaze", "Nymph's Gaze"), ("Nymph's Gaze", "Nymph\u2019s Gaze")]
)
def test_a_link_kept_under_a_quote_variant_is_not_reported_dropped(a, c):
    aon = {"name": "G", "text": "AoN", "links": [_link(a, 9), _link("x", 1)]}
    corpus = {"name": "G", "text": "print", "links": [_link(c, 9)]}
    _, rows, _, dropped = _links_run(aon, corpus)
    assert rows["ability.links"]["chosen"] == "corpus"
    assert dropped == [("ability.links", ["x", ["Conditions", 1]])]


def test_links_merge_skips_an_aon_link_the_corpus_has_under_a_curly_name():
    aon = {"name": "G", "text": "AoN", "links": [_link("x", 1), _link("Nymph's Gaze", 9)]}
    corpus = {"name": "G", "text": "print nymph's gaze", "links": [_link("Nymph\u2019s Gaze", 9)]}
    links, _, _, _ = _links_run(aon, corpus)
    assert [link["name"] for link in links] == ["Nymph\u2019s Gaze"]


def test_print_only_elements_keep_their_place_around_paired_ones():
    aon = [{"name": "A", "text": "a"}, {"name": "B", "text": "b"}]
    corpus = [{"name": "P", "text": "p"}, *aon[:1], {"name": "Q", "text": "q"}, *aon[1:]]
    record, _, _, _ = _run(*_pair(actions=(aon, corpus)))
    assert [e["name"] for e in record["actions"]] == ["P", "A", "Q", "B"]


def test_a_merge_carries_aon_links_in_aon_order():
    aon = {"name": "G", "text": "AoN", "links": [_link("slowed", 1), _link("frightened", 2)]}
    corpus = {"name": "G", "text": "print frightened, slowed", "links": []}
    links, _, _, _ = _links_run(aon, corpus)
    assert links == [_link("slowed", 1), _link("frightened", 2)]


@pytest.mark.parametrize("ruled", ["text", "effect"])
def test_links_copy_the_first_corpus_chosen_text_row(ruled):
    aon = {"name": "G", "text": "AoN t", "effect": "AoN e", "links": [_link("x", 1)]}
    corpus = {"name": "G", "text": "print t", "effect": "print e", "links": []}
    rul = _ruling(f"ability.{ruled}", f"AoN {ruled[0]}", f"print {ruled[0]}", "corpus", "aon_error")
    _, rows, _, _ = _links_run(aon, corpus, rulings=rul)
    first = rows["ability.text"]
    assert (rows["ability.links"]["ruling"], rows["ability.links"]["class"]) == (
        first["ruling"],
        first["class"],
    )


def test_links_copy_the_first_text_row_when_none_chose_the_corpus():
    aon = {"name": "G", "text": "AoN t", "effect": "AoN e", "links": [_link("x", 1)]}
    corpus = {"name": "G", "text": "print t", "effect": "print e", "links": []}
    rul = _ruling("ability.effect", "AoN e", "print e", "aon", "converter_bug")
    _, rows, _, _ = _links_run(aon, corpus, rulings=rul, aon_is_newer=True)
    assert rows["ability.links"]["ruling"] is None and rows["ability.links"]["chosen"] == "aon"


def test_a_non_text_row_does_not_decide_a_holder_s_links():
    aon = {"name": "Gaze", "text": "x", "traits": ["a"], "links": [_link("slowed", 92)]}
    corpus = {"name": "Gaze", "text": "x", "traits": ["b"], "links": []}
    links, rows, _, _ = _links_run(aon, corpus)
    assert rows["ability.traits"]["chosen"] == "corpus"
    assert rows["ability.links"]["chosen"] == "aon" and links == [_link("slowed", 92)]


def test_noise_inside_an_object_inside_a_whole_value_gives_no_row():
    aon = [{"level": 1, "entry": {"text": "x", "aonid": 5}}]
    corpus = [{"level": 1, "entry": {"text": "x", "aonid": 6}}]
    _, rows, _, _ = _run(*_pair(effects=(aon, corpus)))
    assert rows == {}


def test_a_list_named_on_one_side_only_is_compared_whole():
    aon, corpus = [{"name": "Bite", "text": "b"}], [{"text": "b"}]
    _, rows, _, _ = _run(*_pair(actions=(aon, corpus)))
    assert list(rows) == ["actions"]


def test_a_list_with_a_non_object_element_is_compared_whole():
    aon, corpus = [{"name": "A", "text": "a"}, "x"], [{"name": "A", "text": "a"}, "y"]
    _, rows, _, _ = _run(*_pair(actions=(aon, corpus)))
    assert list(rows) == ["actions"]


def test_rule_4_needs_text_on_both_sides():
    _, rows, _, _ = _run(*_pair(text=({"x": 1}, "As wolf.")))
    assert rows["text"]["rule"] != 4


def test_top_level_links_get_a_links_row():
    aon, corpus = _pair(text=("slowed", "slowed"))
    aon["links"], corpus["links"] = [_link("slowed", 92)], [_link("slowed", 93)]
    _, rows, _, _ = _run(aon, corpus)
    assert "links" in rows


def test_reconciling_leaves_the_corpus_record_unchanged():
    aon = _gaze("AoN words slowed", [_link("slowed", 92)])
    corpus = _gaze("print words slowed dazed", [_link("dazed", 1)])
    pair = _pair(ability=(aon, corpus))
    before = json.loads(json.dumps(pair[1]))
    _run(*pair)
    assert pair[1] == before


def test_links_merge_does_not_join_two_fields_into_one_name():
    aon = {"name": "Gaze", "text": "AoN", "effect": "x", "links": [_link("slowed", 92)]}
    corpus = {"name": "Gaze", "text": "slow", "effect": "ed", "links": []}
    links, _, _, _ = _links_run(aon, corpus)
    assert links == []


def test_a_whole_value_differing_only_in_noise_gives_no_row():
    aon = [{"level": 1, "text": "fear", "aonid": 5, "links": [{"name": "fear"}]}]
    corpus = [{"level": 1, "text": "fear"}]
    record, rows, _, dropped = _run(*_pair(spells=(aon, corpus)))
    assert rows == {} and record["spells"] == aon and dropped == []


def _spells(text, *links):
    return [{"level": 1, "text": text, "links": list(links)}]


def test_a_whole_value_print_wins_reports_the_aon_links_it_drops():
    fear, sleep = _link("fear", 1, "Spells"), _link("sleep", 2, "Spells")
    aon = _spells("fear, sleep", fear, sleep)
    record, rows, _, dropped = _run(*_pair(spells=(aon, _spells("fear; sleep", sleep))))
    assert rows["spells"]["chosen"] == "corpus" and record["spells"] == _spells(
        "fear; sleep", sleep
    )
    assert dropped == [("spells", ["fear", ["Spells", 1]])]


@pytest.mark.parametrize(
    "holder",
    [
        {"name": "Lore", "type": "stat_block_section", "subtype": "skill", "value": 9},
        {"name": "fire", "type": "stat_block_section", "subtype": "immunity"},
        {"name": "Fey", "type": "stat_block_section", "subtype": "language"},
        {"name": "Monster Core", "type": "source", "page": 12},
        {"name": "Monster Core", "type": "source", "page": 12, "key": "errata"},
    ],
    ids=["skill", "immunity", "language", "source", "source-errata"],
)
def test_a_single_link_in_a_corpus_won_whole_value_is_reported(holder):
    holder = dict(holder)
    key = holder.pop("key", "link")
    aon = [{"level": 1, "text": "fear", "held": dict(holder, **{key: _link("x", 37, "Skills")})}]
    corpus = [{"level": 1, "text": "fear!", "held": dict(holder)}]
    _, rows, _, dropped = _run(*_pair(effects=(aon, corpus)))
    assert rows["effects"]["chosen"] == "corpus"
    assert dropped == [("effects", ["x", ["Skills", 37]])]


def test_links_nested_in_a_whole_value_are_reported_when_dropped():
    fear = _link("fear", 1, "Spells")
    aon = [{"level": 1, "entry": {"text": "fear", "links": [fear]}}]
    corpus = [{"level": 1, "entry": {"text": "fear!"}}]
    _, rows, _, dropped = _run(*_pair(effects=(aon, corpus)))
    assert rows["effects"]["chosen"] == "corpus"
    assert dropped == [("effects", ["fear", ["Spells", 1]])]


def test_an_aon_only_element_ruled_corpus_is_removed():
    rul = _ruling("actions[Bite]", {"name": "Bite", "text": "Bite text"}, None, "corpus")
    record, _, problems, _ = _run(
        *_pair(actions=(_abilities("Bite", "Claw"), _abilities("Claw"))), rulings=rul
    )
    assert problems == [] and [a["name"] for a in record["actions"]] == ["Claw"]


def test_a_whole_value_aon_wins_drops_no_aon_link():
    aon = _spells("fear", _link("fear", 1, "Spells"))
    rul = _ruling("spells", [{"level": 1, "text": "fear"}], [{"level": 1, "text": "fear!"}], "aon")
    record, _, problems, dropped = _run(*_pair(spells=(aon, _spells("fear!"))), rulings=rul)
    assert problems == [] and record["spells"] == aon and dropped == []


def test_only_the_same_type_pairs():
    aon, corpus = _pair()
    corpus["type"] = "hazard"
    with pytest.raises(ValueError, match="can't pair a creature with a hazard"):
        reconcile_pair(aon, corpus)


# --- spell lists and hit points ---


def _spell(name, **kw):
    return {"name": name, "count": 1, "links": [_link(name, 1, "Spells")], **kw}


def _block(level, *spells, **kw):
    return {"level": level, "level_text": f"{level}th", "spells": list(spells), **kw}


def _bare(block):
    return dict(block, spells=[dict(sp, links=[]) for sp in block["spells"]])


def test_spell_list_blocks_pair_by_level_and_kind_and_keep_an_aon_only_cantrips_block():
    aon = [_block(4, _spell("fly")), _block(4, _spell("light"), cantrips=True)]
    record, rows, _, dropped = _run(*_pair(spell_list=(aon, [_bare(_block(4, _spell("fly")))])))
    row = rows["spell_list[cantrips 4]"]
    assert (row["chosen"], row["rule"], row["corpus"]) == ("aon", 3, None)
    assert record["spell_list"] == aon and dropped == []
    assert rows["spell_list[4].spells[fly].links"]["chosen"] == "aon"


def test_a_corpus_only_spell_or_block_is_a_row_and_kept():
    aon = [_block(3, _spell("fear"))]
    corpus = [_block(3, _spell("fear"), _spell("sleep")), _block(1, _spell("bless"), constant=True)]
    record, rows, _, _ = _run(*_pair(spell_list=(aon, corpus)))
    assert rows["spell_list[3].spells[sleep]"]["chosen"] == "corpus"
    assert rows["spell_list[constant 1]"]["chosen"] == "corpus"
    assert [b["level"] for b in record["spell_list"]] == [3, 1]
    assert [sp["name"] for sp in record["spell_list"][0]["spells"]] == ["fear", "sleep"]


def test_spell_order_alone_is_no_difference_and_aons_order_is_published():
    aon = [_block(4, _spell("fly"), _spell("shatter")), _block(3, _spell("fear"))]
    corpus = [_block(3, _spell("fear")), _block(4, _spell("shatter"), _spell("fly"))]
    record, rows, _, _ = _run(*_pair(spell_list=(aon, corpus)))
    assert rows == {} and record["spell_list"] == aon


def test_a_spell_difference_is_a_row_on_that_spell():
    aon = [_block(3, _spell("fear", count_text="x2"))]
    corpus = [_block(3, _spell("fear", count_text="x2;"))]
    record, rows, _, dropped = _run(*_pair(spell_list=(aon, corpus)))
    assert list(rows) == ["spell_list[3].spells[fear].count_text"]
    assert record["spell_list"][0]["spells"][0]["links"] == [_link("fear", 1, "Spells")]
    assert dropped == []


def test_a_repeated_block_key_is_labelled_by_occurrence():
    aon = [_block(2, _spell("blur")), _block(2, _spell("fear"))]
    corpus = [_block(2, _spell("blur")), _block(2, _spell("sleep"))]
    _, rows, _, _ = _run(*_pair(spell_list=(aon, corpus)))
    assert sorted(rows) == ["spell_list[2#2].spells[fear]", "spell_list[2#2].spells[sleep]"]


@pytest.mark.parametrize("marker", ["PC2", "IM", "LODM", "RoE"])
def test_a_printed_source_marker_pairs_and_keeps_aons_name(marker):
    corpus = [_block(3, dict(_spell("agitate"), name=f"agitate {marker}"))]
    record, rows, _, _ = _run(
        *_pair(spell_list=([_block(3, _spell("agitate"))], corpus)), patterns=PATTERNS
    )
    [row] = rows.values()
    assert row["path"] == "spell_list[3].spells[agitate].name"
    assert (row["class"], row["chosen"], row["rule"]) == ("converter_bug", "aon", 2)
    assert record["spell_list"][0]["spells"][0]["name"] == "agitate"


@pytest.mark.parametrize("name", ["agitate XYZ", "agitated PC2"])
def test_a_marker_outside_the_list_or_another_name_does_not_pair(name):
    corpus = [_block(3, dict(_spell("x"), name=name))]
    _, rows, _, _ = _run(
        *_pair(spell_list=([_block(3, _spell("agitate"))], corpus)), patterns=PATTERNS
    )
    assert sorted(rows) == sorted(
        ["spell_list[3].spells[agitate]", f"spell_list[3].spells[{name}]"]
    )


def test_spell_names_pair_after_normalisation_and_a_marker():
    aon = [_block(5, _spell("nature's pathway"))]
    corpus = [_block(5, dict(_spell("nature's pathway"), name="nature\u2019s pathway PC2"))]
    record, rows, _, _ = _run(*_pair(spell_list=(aon, corpus)), patterns=PATTERNS)
    [row] = rows.values()
    assert row["path"] == "spell_list[5].spells[nature's pathway].name"
    assert row["class"] == "converter_bug" and len(record["spell_list"][0]["spells"]) == 1


def test_a_curly_quote_alone_pairs_with_no_row():
    corpus = [_block(5, dict(_spell("nature's pathway"), name="nature\u2019s pathway"))]
    _, rows, _, _ = _run(*_pair(spell_list=([_block(5, _spell("nature's pathway"))], corpus)))
    assert rows == {}


def test_markers_are_stripped_only_in_spell_lists():
    aon = _abilities("Bite")
    corpus = [{"name": "Bite PC2", "text": "Bite text"}]
    _, rows, _, _ = _run(*_pair(actions=(aon, corpus)), patterns=PATTERNS)
    assert sorted(rows) == ["actions[Bite PC2]", "actions[Bite]"]


@pytest.mark.parametrize(
    "path, aon, corpus",
    [
        ("actions[Bite].name", "Bite", "Bite PC2"),  # not a spell
        ("spell_list[1].spells[fear].name", "fear", "fear"),  # no difference
        ("spell_list[1].spells[x].name", "nymph\u2019s tear", "nymph's tear"),  # same once
        ("spell_list[1].spells[x].name", "nymph's tear", "nymph\u2019s tear"),  # normalised
        ("spell_list[1].spells[fear].name", "fear", "fear XYZ"),  # not a listed marker
        ("spell_list[1].spells[fear].name", "fear", "fears PC2"),  # another name
        ("spell_list[1].spells[fear].name", "fear", None),  # one-sided
        ("spell_list[1].spells[fear].count_text", "x2", "x2 PC2"),  # not the name
    ],
)
def test_source_marker_leaves_other_rows_alone(path, aon, corpus):
    assert source_marker({"path": path, "aon": aon, "corpus": corpus}) is None


@pytest.mark.parametrize("field", ["spell_list", "hitpoints"])
def test_a_keyed_list_on_one_side_only_is_one_row(field):
    record, rows, _, _ = _run(*_pair(**{field: ([{"level": 1, "hp": 3, "spells": []}], None)}))
    assert list(rows) == [field] and rows[field]["rule"] == 3


@pytest.mark.parametrize("field", ["spell_list", "hitpoints"])
def test_a_keyed_list_of_non_objects_is_compared_whole(field):
    _, rows, _, _ = _run(*_pair(**{field: (["a"], ["b"])}))
    assert list(rows) == [field]


def test_hitpoints_with_as_many_entries_pair_by_position():
    aon = [{"hp": 40, "subtype": "hitpoints"}, {"hp": 20, "subtype": "hitpoints"}]
    corpus = [{"hp": 40, "subtype": "hitpoints"}, {"hp": 25, "subtype": "hitpoints"}]
    record, rows, _, _ = _run(*_pair(hitpoints=(aon, corpus)))
    assert list(rows) == ["hitpoints[#2].hp"] and record["hitpoints"][1]["hp"] == 25


def test_hitpoints_with_different_counts_are_compared_whole():
    aon = [{"hp": 40}, {"hp": 20}]
    _, rows, _, _ = _run(*_pair(hitpoints=(aon, [{"hp": 40}])))
    assert list(rows) == ["hitpoints"]


# --- rulings ---


def _entry(**kw):
    base = {"id": "r1", "game-id": "g1", "path": "text", "chosen": "aon", "class": "aon_error"}
    base.update(book="PZO12015", aon="a", corpus="b")
    return {k: v for k, v in {**base, **kw}.items() if v is not None}


def test_rulings_from_keys_rulings_and_skips_evidence():
    evidence = {"id": "e1", "book": "PZO12015", "field": "hp", "evidence": "page 30"}
    assert rulings_from({"entries": [evidence, _entry()]}) == {("g1", "text"): _entry()}


def test_the_checked_in_ledger_loads():
    path = Path(__file__).parent / ".." / "overrides" / "corpus_divergences.json"
    assert books.ruling_size(rulings_from(json.loads(path.read_text()))) == {}


@pytest.mark.parametrize(
    "entries, why",
    [
        ([_entry(), _entry(id="r2")], "two rulings"),
        ([_entry(), _entry(path="name")], "used twice"),
        ([_entry(chosen="both")], "bad chosen or class"),
        ([_entry(**{"class": "typo"})], "bad chosen or class"),
        ([_entry(**{"game-id": None})], "missing"),
        ([_entry(path=None, chosen=None, **{"class": None})], "missing"),
        ([{k: v for k, v in _entry().items() if k != "aon"}], "missing \\['aon'\\]"),
        ([_entry(chosen=None, **{"class": None})], "ruling r1: missing \\['chosen', 'class'\\]"),
        (
            [{k: v for k, v in _entry().items() if k not in ("aon", "corpus")}],
            "ruling r1: missing \\['aon', 'corpus'\\]",
        ),
        ([{k: v for k, v in _entry().items() if k != "id"}], "missing \\['id'\\]"),
        ([dict(_entry(), id=None)], "is not a name"),
        ([dict(_entry(), id="")], "is not a name"),
        ([dict(_entry(), id=5)], "is not a name"),
        ([{k: v for k, v in _entry().items() if k != "corpus"}], "missing \\['corpus'\\]"),
        ([{k: v for k, v in _entry().items() if k != "book"}], "missing \\['book'\\]"),
        ([_entry(book="..")], "book, game-id or path is not a name"),
    ],
)
def test_rulings_from_refuses_a_malformed_ruling(entries, why):
    with pytest.raises(ValueError, match=why):
        rulings_from({"entries": entries})


@pytest.mark.parametrize("cls", ["converter_bug", "aon_error", "real_difference", "unknown"])
def test_rulings_from_takes_every_class(cls):
    assert rulings_from({"entries": [_entry(**{"class": cls})]})[("g1", "text")]["class"] == cls


# --- parts of a ruled shorthand text ---

_SHORTHAND = "As bogey. After devouring six souls, it transforms."


def _devour(aon_extra, corpus_extra, rulings):
    """Bugaboo's Devour Soul: print's shorthand text against AoN's parts and link."""
    aon = {"name": "Devour Soul", "effect": "The soul is destroyed.", "links": [_link("wish", 2)]}
    corpus = {"name": "Devour Soul", "text": _SHORTHAND, "links": []}
    aon.update(aon_extra)
    corpus.update(corpus_extra)
    return _run(*_pair(ability=(aon, corpus)), rulings=rulings)


def _text_ruling(corpus=_SHORTHAND, cls="real_difference", chosen="aon"):
    return _ruling("ability.text", None, corpus, chosen, cls=cls)


def test_a_part_aon_alone_writes_takes_the_ruled_text_s_class():
    record, rows, problems, _ = _devour(
        {"requirement": "It killed a creature."}, {}, _text_ruling()
    )
    assert problems == [] and "text" not in record["ability"]
    for part in ("ability.effect", "ability.requirement"):
        assert rows[part]["rule"] == 3 and rows[part]["chosen"] == "aon"
        assert rows[part]["class"] == "real_difference" and rows[part]["ruling"] is None
    # links rule 2: the holder's links follow the text row to AoN
    assert rows["ability.links"]["chosen"] == "aon"
    assert record["ability"]["links"] == [_link("wish", 2)]


def test_a_part_with_a_value_on_both_sides_stays_unknown():
    _, rows, _, _ = _devour({}, {"effect": "The soul is eaten."}, _text_ruling())
    assert rows["ability.effect"]["class"] == "unknown"
    assert rows["ability.text"]["class"] == "real_difference"


def test_a_stale_text_ruling_leaves_its_parts_unknown():
    _, rows, problems, _ = _devour({}, {}, _text_ruling(corpus="As bogey."))
    assert [p for _, p in problems] == ["stale: a source value no longer equals the ruling's"]
    assert rows["ability.effect"]["class"] == "unknown"


def test_a_text_ruled_aon_error_classes_no_part():
    _, rows, _, _ = _devour({}, {}, _text_ruling(cls="aon_error", chosen="corpus"))
    assert rows["ability.text"]["chosen"] == "corpus"
    assert rows["ability.effect"]["class"] == "unknown"


def test_an_unruled_text_classes_no_part():
    _, rows, _, _ = _devour({}, {}, None)
    assert rows["ability.text"]["class"] == "unknown"
    assert rows["ability.effect"]["class"] == "unknown"


def test_a_text_ruled_converter_bug_classes_its_parts():
    _, rows, _, _ = _devour({}, {}, _text_ruling(cls="converter_bug"))
    assert rows["ability.effect"]["class"] == "converter_bug"


def test_a_but_shorthand_text_classes_its_parts():
    but = "As spriggan bully, but 15 HP."
    _, rows, _, _ = _devour({}, {"text": but}, _text_ruling(corpus=but))
    assert rows["ability.effect"]["class"] == "real_difference"


def test_a_citation_text_classes_its_parts():
    cite = "See *Monster Core* 246."
    _, rows, _, _ = _devour({}, {"text": cite}, _text_ruling(corpus=cite))
    assert rows["ability.effect"]["class"] == "real_difference"


def test_a_text_ruled_to_keep_print_classes_no_part():
    _, rows, _, _ = _devour({}, {}, _text_ruling(chosen="corpus"))
    assert rows["ability.text"]["chosen"] == "corpus"
    assert rows["ability.effect"]["class"] == "unknown"


def test_a_text_that_writes_the_ability_out_classes_no_part():
    written = "The bugaboo devours the soul of a creature it killed."
    ruling = _ruling("ability.text", "AoN's wording.", written, "aon")
    _, rows, problems, _ = _devour({"text": "AoN's wording."}, {"text": written}, ruling)
    assert problems == [] and rows["ability.text"]["class"] == "real_difference"
    assert rows["ability.effect"]["class"] == "unknown"


@pytest.mark.parametrize(
    "written",
    [
        "As long as it hides, it bites.",
        "As the bogey moves, it bites.",
        "Assess. As bogey.",
        "As long as it hides.",
        "As a result.",
        "As bogey moves, it bites.",
        "As night’s chill falls, it bites.",
        "See also the bogey.",
    ],
)
def test_a_written_out_as_text_classes_no_part(written):
    ruling = _ruling("ability.text", "AoN's wording.", written, "aon")
    _, rows, problems, _ = _devour({"text": "AoN's wording."}, {"text": written}, ruling)
    assert problems == [] and rows["ability.text"]["class"] == "real_difference"
    assert rows["ability.effect"]["class"] == "unknown"


def test_aon_only_traits_and_action_under_shorthand_stay_unknown():
    traits = [{"name": "Occult", "type": "trait"}]
    action = {"name": "Reaction", "type": "action_type"}
    _, rows, _, _ = _devour({"traits": traits, "action_type": action}, {}, _text_ruling())
    assert rows["ability.effect"]["class"] == "real_difference"
    assert rows["ability.traits"]["class"] == "unknown"
    assert rows["ability.action_type"]["class"] == "unknown"


def test_a_print_only_part_and_an_aon_only_element_stay_unknown():
    _, rows, _, _ = _devour(
        {"saves": [{"name": "x", "text": "y"}]},
        {"trigger": "Print's trigger.", "saves": [{"name": "z", "text": "w"}]},
        _text_ruling(),
    )
    assert rows["ability.effect"]["class"] == "real_difference"
    assert rows["ability.trigger"]["class"] == "unknown"
    assert rows["ability.saves[x]"]["class"] == "unknown"


_QUEEN = "As summer hora queen."


def _change_shape(chosen):
    """Oceanid Queen's Change Shape: print's "As X." parsed by uma_usage."""
    aon = {
        "name": "Change Shape",
        "text": "A queen can transform.",
        "links": [_link("Change Shape", 55)],
    }
    corpus = {
        "name": "Change Shape",
        "text": _QUEEN,
        "as_creature": "summer hora queen",
        "unparsed_suffix": ".",
        "links": [],
    }
    ruling = _ruling("ability.text", aon["text"], _QUEEN, chosen)
    return _run(*_pair(ability=(aon, corpus)), rulings=ruling)


def test_fields_parsed_from_shorthand_go_with_a_text_that_took_aon_s():
    record, rows, problems, _ = _change_shape("aon")
    assert problems == []
    assert record["ability"]["text"] == "A queen can transform."
    assert "as_creature" not in record["ability"] and "unparsed_suffix" not in record["ability"]
    for part in ("ability.as_creature", "ability.unparsed_suffix", "ability.links"):
        assert rows[part]["chosen"] == "aon" and rows[part]["class"] == "real_difference"
    assert record["ability"]["links"] == [_link("Change Shape", 55)]


def test_fields_parsed_from_shorthand_stay_with_a_text_that_kept_print_s():
    record, rows, _, _ = _change_shape("corpus")
    assert record["ability"]["as_creature"] == "summer hora queen"
    assert record["ability"]["unparsed_suffix"] == "."
    assert rows["ability.as_creature"]["chosen"] == "corpus"


def test_fields_parsed_from_shorthand_stay_with_an_unknown_text():
    aon = {"name": "Change Shape", "text": "A queen can transform."}
    corpus = {"name": "Change Shape", "text": _QUEEN, "as_creature": "summer hora queen"}
    record, rows, _, _ = _run(*_pair(ability=(aon, corpus)))
    assert rows["ability.text"]["class"] == "unknown"
    assert record["ability"]["as_creature"] == "summer hora queen"


def test_fields_parsed_from_text_take_aon_s_values_when_aon_s_text_is_short_too():
    # Gaetane (Kingmaker): AoN prints the short form itself
    aon_text = "as wererat; human with fist +24 for 1d4+10 bludgeoning."
    aon = {
        "name": "Change Shape",
        "text": aon_text,
        "as_creature": "wererat",
        "forms": [{"form": "human", "details": "fist +24 for 1d4+10 bludgeoning"}],
        "unparsed_suffix": ".",
    }
    corpus = {
        "name": "Change Shape",
        "text": "As werebat.",
        "as_creature": "werebat",
        "unparsed_suffix": ".",
    }
    ruling = _ruling("ability.text", aon_text, "As werebat.", "aon")
    record, rows, problems, _ = _run(*_pair(ability=(aon, corpus)), rulings=ruling)
    assert problems == []
    assert record["ability"]["as_creature"] == "wererat"
    assert record["ability"]["forms"] == aon["forms"]
    assert record["ability"]["unparsed_suffix"] == "."
    for part in ("ability.as_creature", "ability.forms"):
        assert rows[part]["chosen"] == "aon" and rows[part]["class"] == "real_difference"


def test_every_field_parsed_from_the_text_follows_a_text_that_took_aon_s():
    aon = {"name": "Change Shape", "text": "A queen can transform."}
    corpus = {
        "name": "Change Shape",
        "text": _QUEEN,
        "as_creature": "summer hora queen",
        "forms": [{"form": "human", "details": "fist +2"}],
        "unparsed_prefix": "x",
        "unparsed_suffix": ".",
    }
    ruling = _ruling("ability.text", aon["text"], _QUEEN, "aon")
    record, rows, problems, _ = _run(*_pair(ability=(aon, corpus)), rulings=ruling)
    assert problems == []
    for field in ("as_creature", "forms", "unparsed_prefix", "unparsed_suffix"):
        assert field not in record["ability"]
    assert rows["ability.forms"]["chosen"] == "aon"


def test_fields_parsed_from_a_written_out_text_follow_it_too():
    # not shorthand: "As X; ..." takes AoN's text by ruling, and its fields with it
    text = "As wererat; human with fist +24."
    aon = {"name": "Change Shape", "text": "A wererat can transform."}
    corpus = {
        "name": "Change Shape",
        "text": text,
        "as_creature": "wererat",
        "unparsed_prefix": "x",
    }
    ruling = _ruling("ability.text", aon["text"], text, "aon")
    record, _, problems, _ = _run(*_pair(ability=(aon, corpus)), rulings=ruling)
    assert problems == []
    assert "as_creature" not in record["ability"] and "unparsed_prefix" not in record["ability"]


def test_fields_parsed_from_the_text_stay_with_a_stale_text_ruling():
    aon = {"name": "Change Shape", "text": "A queen can transform."}
    corpus = {"name": "Change Shape", "text": _QUEEN, "as_creature": "summer hora queen"}
    ruling = _ruling("ability.text", "An older AoN text.", _QUEEN, "aon")
    record, rows, problems, _ = _run(*_pair(ability=(aon, corpus)), rulings=ruling)
    assert any("stale" in why for _, why in problems)
    assert record["ability"]["as_creature"] == "summer hora queen"
    assert rows["ability.as_creature"]["chosen"] == "corpus"


def test_a_ruling_that_kept_print_s_parsed_field_is_reported_not_overridden():
    aon = {"name": "Change Shape", "text": "A queen can transform."}
    corpus = {"name": "Change Shape", "text": _QUEEN, "as_creature": "summer hora queen"}
    rulings = _ruling("ability.text", aon["text"], _QUEEN, "aon")
    rulings |= _ruling("ability.as_creature", None, "summer hora queen", "corpus", rid="r2")
    record, rows, problems, _ = _run(*_pair(ability=(aon, corpus)), rulings=rulings)
    assert [rid for rid, _ in problems] == ["r2"]
    assert record["ability"]["as_creature"] == "summer hora queen"
    assert rows["ability.as_creature"]["chosen"] == "corpus"


def test_a_pattern_that_kept_print_s_parsed_field_is_reported_under_the_game_id():
    aon = {"name": "Change Shape", "text": "A queen can transform."}
    corpus = {"name": "Change Shape", "text": _QUEEN, "as_creature": "summer hora queen"}
    pattern = lambda r: "aon_error" if r["path"] == "ability.as_creature" else None  # noqa: E731
    record, rows, problems, _ = _run(
        *_pair(ability=(aon, corpus)),
        rulings=_ruling("ability.text", aon["text"], _QUEEN, "aon"),
        patterns=[pattern],
    )
    assert [what for what, _ in problems] == ["g1"]
    assert record["ability"]["as_creature"] == "summer hora queen"


def test_a_ruling_that_gave_a_parsed_field_to_aon_keeps_its_class_and_is_not_reported():
    aon = {"name": "Change Shape", "text": "A queen can transform."}
    corpus = {"name": "Change Shape", "text": _QUEEN, "as_creature": "summer hora queen"}
    rulings = _ruling("ability.text", aon["text"], _QUEEN, "aon")
    rulings |= _ruling(
        "ability.as_creature", None, "summer hora queen", "aon", cls="converter_bug", rid="r2"
    )
    record, rows, problems, _ = _run(*_pair(ability=(aon, corpus)), rulings=rulings)
    assert problems == []
    assert "as_creature" not in record["ability"]
    assert rows["ability.as_creature"]["ruling"] == "r2"
    assert rows["ability.as_creature"]["class"] == "converter_bug"


def test_a_pattern_that_gave_a_parsed_field_to_aon_keeps_its_class():
    aon = {"name": "Change Shape", "text": "A queen can transform."}
    corpus = {"name": "Change Shape", "text": _QUEEN, "as_creature": "summer hora queen"}

    def pattern(r):
        return "converter_bug" if r["path"] == "ability.as_creature" else None

    _, rows, problems, _ = _run(
        *_pair(ability=(aon, corpus)),
        rulings=_ruling("ability.text", aon["text"], _QUEEN, "aon"),
        patterns=[pattern],
    )
    assert problems == []
    assert rows["ability.as_creature"]["class"] == "converter_bug"


def test_a_print_only_trait_under_shorthand_is_not_parsed_from_the_text():
    traits = [{"name": "Primal", "type": "trait"}]
    _, rows, _, _ = _devour({}, {"traits": traits}, _text_ruling())
    assert rows["ability.traits"]["chosen"] == "corpus"
    assert rows["ability.traits"]["class"] == "unknown"


def test_a_part_in_a_nested_holder_takes_only_its_own_holder_s_text():
    aon = {"name": "Devour Soul", "effect": "AoN effect.", "inner": {"effect": "x"}}
    corpus = {"name": "Devour Soul", "text": _SHORTHAND, "inner": {"text": "y"}}
    _, rows, _, _ = _run(*_pair(ability=(aon, corpus)), rulings=_text_ruling())
    assert rows["ability.effect"]["class"] == "real_difference"
    assert rows["ability.inner.effect"]["class"] == "unknown"


# --- links ---


def _link(name, aonid, obj="Conditions"):
    return {"name": name, "alt": name, "aonid": aonid, "game-obj": obj, "type": "link"}


def _gaze(text, links):
    return {"name": "Gaze", "text": text, "links": links}


def _links_run(aon, corpus, **kw):
    record, rows, problems, dropped = _run(*_pair(ability=(aon, corpus)), **kw)
    return record["ability"].get("links"), rows, problems, dropped


def test_equal_links_give_no_row():
    links, rows, _, _ = _links_run(
        _gaze("slowed", [_link("slowed", 92)]), _gaze("slowed", [_link("slowed", 92)])
    )
    assert rows == {} and links == [_link("slowed", 92)]


def test_a_links_row_holds_both_full_lists_and_no_rule():
    _, rows, _, _ = _links_run(_gaze("x", [_link("slowed", 92)]), _gaze("x", []))
    row = rows["ability.links"]
    assert row["aon"] == [["slowed", ["Conditions", 92]]] and row["corpus"] == []
    assert row["rule"] is None


def test_links_only_on_the_corpus_side_give_a_row():
    corpus = {"name": "Gaze", "text": "slowed", "links": [_link("slowed", 92)]}
    _, rows, _, _ = _links_run({"name": "Gaze", "text": "slowed"}, corpus)
    row = rows["ability.links"]
    assert row["aon"] is None and row["corpus"] == [["slowed", ["Conditions", 92]]]


def test_links_merge_reads_only_the_holder_s_own_text():
    aon = {
        "name": "Gaze",
        "text": "AoN words",
        "links": [_link("slowed", 92)],
        "effect": {"text": "slowed"},
    }
    corpus = {"name": "Gaze", "text": "print words", "links": [], "effect": {"text": "slowed"}}
    links, _, _, dropped = _links_run(aon, corpus)
    assert links == [] and dropped == [("ability.links", ["slowed", ["Conditions", 92]])]


@pytest.mark.parametrize("side", ["aon", "corpus"])
def test_a_nested_object_on_one_side_only_is_one_row(side):
    extra = {"text": "only here", "links": []}
    values = (extra, None) if side == "aon" else (None, extra)
    record, rows, _, _ = _run(*_pair(extra=values))
    assert list(rows) == ["extra"] and rows["extra"]["rule"] == 3
    assert record["extra"] == extra


def test_an_empty_list_against_a_named_list_is_compared_whole():
    _, rows, _, _ = _run(*_pair(actions=([], [{"name": "Bite", "text": "b"}])))
    assert list(rows) == ["actions"]


def test_a_nameless_aon_link_is_not_carried_into_corpus_text():
    nameless = dict(_link("slowed", 92), name="")
    links, _, _, dropped = _links_run(_gaze("x", [nameless]), _gaze("slowed print", []))
    assert links == [] and dropped == [("ability.links", ["", ["Conditions", 92]])]


def test_links_ruling_wins_over_the_text_row_and_does_not_merge():
    rul = _ruling("ability.links", [["slowed", ["Conditions", 92]]], [], "corpus", rid="L")
    rul.update(_ruling("ability.text", "slowed AoN", "slowed print", "aon", rid="T"))
    links, rows, problems, _ = _links_run(
        _gaze("slowed AoN", [_link("slowed", 92)]), _gaze("slowed print", []), rulings=rul
    )
    assert problems == [] and links == []
    assert rows["ability.links"]["ruling"] == "L"
    assert rows["ability.links"]["class"] == "real_difference"


def test_links_copy_a_text_row_choosing_aon_and_publish_aons_list_alone():
    links, rows, _, _ = _links_run(
        _gaze("slowed, AoN", [_link("slowed", 92)]),
        _gaze("slowed, print", [_link("slowed", 92), _link("off-guard", 58)]),
        aon_is_newer=True,
    )
    assert rows["ability.links"]["chosen"] == "aon" and links == [_link("slowed", 92)]
    assert rows["ability.links"]["class"] == rows["ability.text"]["class"]


def test_links_merge_carries_an_aon_link_named_in_the_published_text():
    links, rows, _, dropped = _links_run(
        _gaze("It is slowed.", [_link("slowed", 92)]), _gaze("It is Slowed!", [])
    )
    assert rows["ability.links"]["chosen"] == "corpus" and links == [_link("slowed", 92)]
    assert dropped == []


def test_links_merge_does_not_carry_an_aon_link_not_in_the_text():
    links, _, _, dropped = _links_run(
        _gaze("It is held.", [_link("slowed", 92)]), _gaze("It is stuck.", [])
    )
    assert links == [] and dropped == [("ability.links", ["slowed", ["Conditions", 92]])]


def test_links_merge_keeps_the_corpus_target_for_a_shared_name():
    links, _, _, _ = _links_run(
        _gaze("slowed, AoN", [_link("slowed", 92)]),
        _gaze("slowed, print", [_link("slowed", 93)]),
    )
    assert links == [_link("slowed", 93)]


@pytest.mark.parametrize("cls, kept", [("aon_error", "corpus"), (None, "aon")])
def test_links_with_no_text_row_follow_an_aon_error_pattern_or_aon(cls, kept):
    aon, corpus = [_link("slowed", 92)], [_link("slowed", 93), _link("dazzled", 65)]
    links, rows, _, _ = _links_run(
        _gaze("slowed", aon),
        _gaze("slowed", corpus),
        patterns=(lambda row: cls if row["path"].endswith(".links") else None,),
    )
    assert links == {"aon": aon, "corpus": corpus}[kept]
    assert rows["ability.links"]["class"] == (cls or "unknown")
    assert rows["ability.links"]["chosen"] == kept and rows["ability.links"]["ruling"] is None


def test_one_links_array_over_several_text_fields_follows_any_corpus_choice():
    aon = {"name": "Gaze", "text": "A", "effect": "slowed", "links": [_link("slowed", 92)]}
    corpus = {"name": "Gaze", "text": "B", "effect": "slowed!", "links": []}
    rul = _ruling("ability.text", "A", "B", "aon", rid="T")
    links, rows, _, _ = _links_run(aon, corpus, rulings=rul)
    assert rows["ability.links"]["chosen"] == "corpus" and rows["ability.links"]["ruling"] is None
    assert links == [_link("slowed", 92)]  # carried: effect is print's, and names it


@pytest.mark.parametrize("corpus_first", [True, False])
def test_any_corpus_chosen_text_field_makes_the_links_corpus_s(corpus_first):
    aon = {"name": "Gaze", "text": "A", "effect": "E", "links": [_link("slowed", 92)]}
    corpus = {"name": "Gaze", "text": "B", "effect": "F", "links": []}
    aon_side = "effect" if corpus_first else "text"
    a, c = aon[aon_side], corpus[aon_side]
    rul = _ruling(f"ability.{aon_side}", a, c, "aon", rid="T")
    links, rows, _, dropped = _links_run(aon, corpus, rulings=rul)
    assert rows["ability.links"]["chosen"] == "corpus" and rows["ability.links"]["ruling"] is None
    assert links == [] and dropped == [("ability.links", ["slowed", ["Conditions", 92]])]


def test_corpus_links_absent_and_none_carried_leaves_no_links_key():
    record, rows, _, dropped = _run(
        *_pair(ability=(_gaze("slowed", [_link("slowed", 92)]), {"name": "Gaze", "text": "x"}))
    )
    assert "links" not in record["ability"] and rows["ability.links"]["chosen"] == "corpus"
    assert dropped == [("ability.links", ["slowed", ["Conditions", 92]])]


def test_links_differing_only_in_quotes_give_no_row():
    aon = _gaze("x", [_link("nymph\u2019s gaze", 9)])
    links, rows, _, _ = _links_run(aon, _gaze("x", [_link("nymph's gaze", 9)]))
    assert rows == {} and links == [_link("nymph\u2019s gaze", 9)]


def test_links_merge_matches_a_curly_published_text():
    aon = _gaze("x", [_link("nymph's gaze", 9)])
    links, _, _, dropped = _links_run(aon, _gaze("The Nymph\u2019s Gaze", []))
    assert links == [_link("nymph's gaze", 9)] and dropped == []


def test_a_corpus_only_text_field_decides_the_links():
    aon = {"name": "Gaze", "links": [_link("slowed", 92)]}
    corpus = {"name": "Gaze", "effect": "Targets are not slowed.", "links": []}
    links, rows, _, _ = _links_run(aon, corpus)
    assert rows["ability.effect"]["chosen"] == "corpus"
    assert rows["ability.links"]["chosen"] == "corpus" and links == [_link("slowed", 92)]


def test_an_aon_only_text_field_decides_the_links():
    aon = {"name": "Gaze", "effect": "Targets are slowed.", "links": [_link("slowed", 92)]}
    corpus = {"name": "Gaze", "links": []}
    rul = _ruling("ability.effect", "Targets are slowed.", None, "corpus", rid="T")
    links, rows, _, _ = _links_run(aon, corpus, rulings=rul)
    assert rows["ability.links"]["chosen"] == "corpus" and rows["ability.links"]["ruling"] == "T"
    assert links == []


def test_links_merge_matches_names_after_normalisation_and_case():
    aon = _gaze("Nymph\u2019s gaze", [_link("nymph's gaze", 9)])
    links, _, _, dropped = _links_run(aon, _gaze("Nymph's Gaze!", []))
    assert links == [_link("nymph's gaze", 9)] and dropped == []


def test_a_nested_holder_s_text_row_does_not_decide_this_holder_s_links():
    aon = {"name": "Gaze", "text": "same", "sub": {"text": "A"}, "links": [_link("slowed", 92)]}
    corpus = {"name": "Gaze", "text": "same", "sub": {"text": "B"}, "links": []}
    links, rows, _, _ = _links_run(aon, corpus)
    assert rows["ability.sub.text"]["chosen"] == "corpus"
    assert rows["ability.links"]["chosen"] == "aon" and links == [_link("slowed", 92)]


def test_links_merge_carries_a_repeated_aon_link_once():
    aon = _gaze("slowed", [_link("slowed", 92), _link("slowed", 92)])
    links, _, _, dropped = _links_run(aon, _gaze("slowed!", []))
    assert links == [_link("slowed", 92)]
    assert dropped == [("ability.links", ["slowed", ["Conditions", 92]])]


def test_a_noise_key_on_the_corpus_side_only_is_kept():
    alt = {"game-obj": "Monsters", "aonid": 9, "type": "alternate_link"}
    record, rows, _, _ = _run(*_pair(alternate_link=(None, alt)))
    assert rows == {} and record["alternate_link"] == alt


@pytest.mark.parametrize("blank", ["", " ", [], {}])
def test_a_blank_side_loses_by_rule_3(blank):
    record, rows, _, _ = _run(*_pair(text=("AoN", blank)))
    assert (rows["text"]["chosen"], rows["text"]["rule"]) == ("aon", 3) and record["text"] == "AoN"


def test_element_names_pair_after_normalisation():
    aon = _abilities("Nymph's Beauty")
    corpus = [{"name": "Nymph\u2019s Beauty", "text": "Nymph's Beauty text"}]
    record, rows, _, _ = _run(*_pair(actions=(aon, corpus)))
    assert rows == {} and record["actions"] == aon


def test_an_aon_link_whose_name_changes_is_a_new_links_row():
    base = _links_run(_gaze("x", [_link("slowed", 92)]), _gaze("x", []))[1]["ability.links"]
    moved = _links_run(_gaze("x", [_link("Slowed", 92)]), _gaze("x", []))[1]["ability.links"]
    assert base["aon"] != moved["aon"]  # the ratchet sees a different tuple


# --- the record ---


def test_a_pair_carries_both_ids_at_the_reconciled_version():
    record, _, _, _ = _run(*_pair())
    assert record["aonid"] == 7 and record["corpus"] == CITATION
    assert record["schema_version"] == 1.5 and record["game-id"] == "g1"


def test_a_hazard_pair_is_1_1():
    aon, corpus = _pair()
    aon["type"] = corpus["type"] = "hazard"
    assert _run(aon, corpus)[0]["schema_version"] == 1.1


def test_an_npc_pairs_with_the_corpus_creature_and_keeps_its_type():
    aon, corpus = _pair()
    aon["type"] = "npc"
    record, rows, _, _ = _run(aon, corpus, patterns=PATTERNS)
    row = rows["type"]
    assert (row["class"], row["chosen"], row["rule"]) == ("converter_bug", "aon", 2)
    assert record["type"] == "npc" and record["schema_version"] == 1.5


@pytest.mark.parametrize(
    "aon_type, corpus_type",
    [("creature", "npc"), ("npc", "hazard"), ("hazard", "npc"), ("hazard", "creature")],
)
def test_no_other_type_crosses(aon_type, corpus_type):
    aon, corpus = _pair()
    aon["type"], corpus["type"] = aon_type, corpus_type
    with pytest.raises(ValueError, match="can't pair"):
        reconcile_pair(aon, corpus)


@pytest.mark.parametrize(
    "row",
    [
        {"path": "type", "aon": "creature", "corpus": "npc"},
        {"path": "stat_block.type", "aon": "npc", "corpus": "creature"},
        {"path": "type", "aon": "npc", "corpus": "hazard"},
    ],
)
def test_npc_type_is_only_the_top_level_npc_written_as_creature(row):
    assert npc_type(row) is None


def test_only_creatures_and_hazards_pair():
    aon, corpus = _pair()
    aon["type"] = corpus["type"] = "spell"
    with pytest.raises(ValueError):
        reconcile_pair(aon, corpus)


# --- layers ---

_ERRATA = {"PZO12015": "AoN lists no errata"}


# the layers fixture's corpus-only record, explained
_PRINT_ONLY = {
    "id": "u1",
    "book": "PZO12015",
    "creature": "Print Only",
    "field": "identity.unmatched",
    "reason": "combined_block",
    "aon": None,
}


def _printings(errata, source="player_core"):
    return {
        code: {"code": code, "aon_source": source, "pdf_vs_aon_errata": form}
        for code, form in errata.items()
    }


def _layer(root, records):
    for rel, rec in records.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rec, indent=2, sort_keys=True))
    return root


def _fixture(name):
    return json.loads((FIXTURES / name).read_text())


def _corpus_twin(rec):
    twin = copy.deepcopy(rec)
    del twin["aonid"]
    twin["corpus"] = dict(CITATION)
    return twin


# AoN source records, as pfsrd2-data-aon holds them; printings.tsv names
# them by file (aon_source)
_SOURCE = {"game-id": "5" * 32, "name": "Player Core", "type": "source"}
_HAZARD_SOURCE = {
    "game-id": "6" * 32,
    "name": "Pathfinder #195: Heavy is the Crown",
    "type": "source",
}


@pytest.fixture
def layers(tmp_path):
    creature = _fixture("creature_phantasmal_minion.json")
    hazard = _fixture("hazard_cave_in.json")
    twin = _corpus_twin(creature)
    twin["stat_block"]["defense"]["hitpoints"][0]["hp"] += 1  # print differs
    lone = _corpus_twin(_fixture("creature_phantasmal_minion.json"))
    lone["game-id"], lone["name"] = "c" * 32, "Print Only"
    aon = _layer(
        tmp_path / "aon",
        {
            "monsters/one/minion.json": creature,
            "monsters/two/minion.json": creature,  # a reprint in two folders
            "hazards/one/cave-in.json": hazard,
            "sources/player_core.json": _SOURCE,
            "sources/heavy_is_the_crown.json": _HAZARD_SOURCE,
        },
    )
    corpus = _layer(
        tmp_path / "corpus",
        {"monsters/one/minion.json": twin, "monsters/one/print_only.json": lone},
    )
    return aon, corpus, creature


_HP = "stat_block.defense.hitpoints[#1].hp"


def _fixture_hp_ruling(aon, corpus, extra):
    """A ruling classing the layers fixture's printed hit-point difference,
    against the values the files hold now (none if they agree)."""
    rel = "monsters/one/minion.json"
    if not ((aon / rel).exists() and (corpus / rel).exists()):
        return []
    a, c = (json.loads((root / rel).read_text()) for root in (aon, corpus))
    hp_a, hp_c = (r["stat_block"]["defense"]["hitpoints"][0]["hp"] for r in (a, c))
    if hp_a == hp_c:
        return []
    if any(e.get("path") == _HP and e.get("game-id") == a["game-id"] for e in extra):
        return []
    [rul] = _ruling(_HP, hp_a, hp_c, "corpus").values()
    return [dict(rul, id="hp", **{"game-id": a["game-id"]})]


def _reconcile(
    layers, out, aliases=(), ledger=None, errata=None, check_in=True, classify=True, **kw
):
    """One run. The fixture's corpus-only record and hit-point row are
    explained in the ledger; check_in: first check in what a run over these
    layers reports, so the book checks see a reviewed book. classify=False
    leaves the hit-point row to rules 2-6."""
    aon, corpus, _ = layers
    extra = (ledger or {"entries": []})["entries"]
    kw = dict(
        printings=kw.pop("printings", None) or _printings(_ERRATA if errata is None else errata),
        ledger={
            "entries": [
                _PRINT_ONLY,
                *(_fixture_hp_ruling(aon, corpus, extra) if classify else []),
                *extra,
            ]
        },
        aliases=list(aliases),
        **kw,
    )
    if check_in:
        scratch = out.parent / f"{out.name}.first"
        reconcile_layers(str(aon), str(corpus), str(scratch), book_dir=str(scratch / "b"), **kw)
        shutil.rmtree(corpus / "reconcile", ignore_errors=True)
        if (scratch / "b").exists():
            shutil.copytree(scratch / "b", corpus / "reconcile")
    report = reconcile_layers(str(aon), str(corpus), str(out), **kw)
    assert all(r.keys() == _ROW_KEYS for r in report["rows"])
    files = {
        os.path.relpath(os.path.join(d, f), out): Path(d, f).read_bytes()
        for d, _, fs in os.walk(out)
        for f in fs
    }
    return report, files


def _problems(report):
    """[what, why] for each failed-book reason of a record, ruling or path
    (the record set and ratchet reasons that follow from them left out)."""
    reasons = [r for whys in report["failed"].values() for r in whys]
    split = [r.split(": ", 1) for r in reasons if ": " in r]
    return [p for p in split if p[0] not in ("record set", "report")]


def test_one_sided_records_pass_through_byte_for_byte(layers, tmp_path):
    aon, corpus, _ = layers
    report, files = _reconcile(layers, tmp_path / "out")
    assert _problems(report) == []
    assert files["hazards/one/cave-in.json"] == (aon / "hazards/one/cave-in.json").read_bytes()
    lone = files["monsters/one/print_only.json"]
    assert lone == (corpus / "monsters/one/print_only.json").read_bytes()
    assert json.loads(lone)["schema_version"] == 1.4


def test_a_pair_is_written_at_each_aon_path_and_validates(layers, tmp_path):
    report, files = _reconcile(layers, tmp_path / "out")
    one, two = (json.loads(files[f"monsters/{d}/minion.json"]) for d in ("one", "two"))
    assert one == two and one["schema_version"] == 1.5 and one["corpus"] == CITATION
    [row] = [r for r in report["rows"] if "hitpoints" in r["path"]]
    assert row["chosen"] == "corpus"


def test_reconcile_is_deterministic(layers, tmp_path):
    first = _reconcile(layers, tmp_path / "a")
    second = _reconcile(layers, tmp_path / "b")
    assert first == second


def test_a_corpus_id_pairs_through_an_alias(layers, tmp_path):
    aon, corpus, creature = layers
    twin = json.loads((corpus / "monsters/one/minion.json").read_text())
    twin["game-id"] = "d" * 32
    (corpus / "monsters/one/minion.json").write_text(json.dumps(twin))
    alias = {"alias": "d" * 32, "game-id": creature["game-id"]}
    report, files = _reconcile(layers, tmp_path / "out", aliases=[alias])
    assert json.loads(files["monsters/one/minion.json"])["game-id"] == creature["game-id"]
    assert json.loads(files["monsters/one/minion.json"])["schema_version"] == 1.5


def test_an_unused_ruling_is_a_problem(layers, tmp_path):
    ledger = {"entries": [dict(next(iter(_ruling("text", "a", "b", "aon").values())), id="spare")]}
    report, _ = _reconcile(layers, tmp_path / "out", ledger=ledger)
    assert _problems(report) == [["spare", "unused ruling"]]


def test_a_pair_from_a_book_with_an_unaccepted_errata_form_is_a_problem(layers, tmp_path):
    _, _, creature = layers
    report, _ = _reconcile(layers, tmp_path / "out", errata={"PZO12015": "unknown: no PDF date"})
    form = "pdf_vs_aon_errata form not accepted: 'unknown: no PDF date'"
    assert form in report["failed"]["PZO12015"]  # B5
    assert any(gid == creature["game-id"] and form in why for gid, why in _problems(report))
    assert not (tmp_path / "out" / "monsters" / "one" / "minion.json").exists()


def _edit(root, rel, change):
    rec = json.loads((root / rel).read_text())
    change(rec)
    (root / rel).write_text(json.dumps(rec))
    return rec


def _hp(rec, value):
    rec["stat_block"]["defense"]["hitpoints"][0]["hp"] = value


def test_a_pair_that_fails_its_schema_is_a_problem_and_keeps_its_rulings(layers, tmp_path):
    _, corpus, creature = layers
    [row] = [r for r in _reconcile(layers, tmp_path / "a")[0]["rows"] if "hitpoints" in r["path"]]
    row["corpus"] = "many"
    _edit(corpus, "monsters/one/minion.json", lambda r: _hp(r, "many"))
    ruling = _entry(
        **{
            "game-id": creature["game-id"],
            "path": row["path"],
            "chosen": "corpus",
            "class": "real_difference",
            "aon": row["aon"],
            "corpus": row["corpus"],
        }
    )
    report, files = _reconcile(layers, tmp_path / "b", ledger={"entries": [ruling]})
    [(gid, why)] = _problems(report)
    assert gid == creature["game-id"] and "fails its schema at stat_block/defense" in why
    assert "monsters/one/minion.json" not in files and report["rows"] == []


def test_a_pair_that_fails_its_schema_keeps_its_earlier_problems(layers, tmp_path):
    _, corpus, creature = layers
    [row] = [r for r in _reconcile(layers, tmp_path / "a")[0]["rows"] if "hitpoints" in r["path"]]
    _edit(corpus, "monsters/one/minion.json", lambda r: _hp(r, "many"))
    stale = _entry(
        **{
            "game-id": creature["game-id"],
            "path": row["path"],
            "chosen": "corpus",
            "class": "real_difference",
            "aon": row["aon"],
            "corpus": "old",
        }
    )
    report, _ = _reconcile(layers, tmp_path / "b", ledger={"entries": [stale]})
    [(rid, stale_why), (_, why)] = _problems(report)
    assert rid == "r1" and stale_why.startswith("stale") and "fails its schema" in why


def test_a_row_left_unknown_fails_its_book(layers, tmp_path):
    report, _ = _reconcile(layers, tmp_path / "out", classify=False)
    assert "1 rows left unknown" in report["failed"]["PZO12015"]


def test_a_game_id_s_paths_are_sorted_as_paths(tmp_path):
    for folder in ("a", "a-b"):
        (tmp_path / "monsters" / folder).mkdir(parents=True)
        record = {"game-id": "g", "name": "X", "sources": [{"name": "S"}]}
        (tmp_path / "monsters" / folder / "x.json").write_text(json.dumps(record))
    rels, _ = reconcile._records(str(tmp_path), "aon")
    assert rels["g"] == ["monsters/a-b/x.json", "monsters/a/x.json"]


def test_a_pair_that_fails_the_degree_check_keeps_its_earlier_problems(
    layers, tmp_path, monkeypatch
):
    _, _, creature = layers
    [row] = [r for r in _reconcile(layers, tmp_path / "a")[0]["rows"] if "hitpoints" in r["path"]]
    stale = _entry(
        **{
            "game-id": creature["game-id"],
            "path": row["path"],
            "chosen": "corpus",
            "class": "real_difference",
            "aon": row["aon"],
            "corpus": "old",
        }
    )

    def degree_gate(record, schema):
        raise AssertionError("Success has no\n   degree_effects")

    monkeypatch.setattr("pfsrd2.reconcile.validate_against_schema", degree_gate)
    report, files = _reconcile(layers, tmp_path / "out", ledger={"entries": [stale]})
    [(rid, stale_why), (_, why)] = _problems(report)
    assert rid == "r1" and stale_why.startswith("stale")
    assert "fails its degree check: Success has no degree_effects" in why
    assert "monsters/one/minion.json" not in files


def test_a_corpus_book_missing_from_printings_is_a_problem(layers, tmp_path):
    _, _, creature = layers
    ruling = _entry(**{"game-id": creature["game-id"], "path": "name"})
    report, files = _reconcile(
        layers,
        tmp_path / "out",
        errata={"PZO0000": "AoN lists no errata"},
        ledger={"entries": [ruling]},
    )
    [(_, why)] = _problems(report)  # and its ruling is not called unused
    assert why.startswith("minion.json: book 'PZO12015' is not in printings.tsv")
    assert "monsters/one/minion.json" not in files


def test_aon_errata_wiring_lets_aon_win(layers, tmp_path):
    newer = {"PZO12015": "PDF last modified 2020-01-01 before AoN errata 2021-01-01"}
    report, _ = _reconcile(layers, tmp_path / "out", errata=newer, classify=False)
    [row] = [r for r in report["rows"] if "hitpoints" in r["path"]]
    assert (row["chosen"], row["rule"]) == ("aon", 5)


def test_patterns_are_applied_to_layer_pairs(layers, tmp_path, monkeypatch):
    monkeypatch.setattr("pfsrd2.reconcile.PATTERNS", (lambda row: "aon_error",))
    report, _ = _reconcile(layers, tmp_path / "out", classify=False)
    [row] = [r for r in report["rows"] if "hitpoints" in r["path"]]
    assert (row["class"], row["chosen"], row["rule"]) == ("aon_error", "corpus", 2)


def test_a_layer_pair_reports_the_aon_links_it_does_not_carry(layers, tmp_path):
    _, corpus, creature = layers

    def reword(rec):
        ability = rec["stat_block"]["interaction_abilities"][0]
        ability["text"], ability["links"] = "Made of force.", []

    _edit(corpus, "monsters/one/minion.json", reword)
    report, _ = _reconcile(layers, tmp_path / "out")
    ability = creature["stat_block"]["interaction_abilities"][0]
    [attack] = ability["links"]
    assert report["links_not_carried"] == [
        {
            "game-id": creature["game-id"],
            "path": f"stat_block.interaction_abilities[{ability['name']}].links",
            "link": ["attack", [attack["game-obj"], attack["aonid"]]],
        }
    ]


def test_an_npc_pair_is_written_once_at_its_aon_path(tmp_path):
    npc = _fixture("creature_phantasmal_minion.json")
    npc["type"] = "npc"
    twin = _corpus_twin(_fixture("creature_phantasmal_minion.json"))
    aon = _layer(
        tmp_path / "aon", {"npcs/one/minion.json": npc, "sources/player_core.json": _SOURCE}
    )
    corpus = _layer(tmp_path / "corpus", {"monsters/one/minion.json": twin})
    report, files = _reconcile((aon, corpus, npc), tmp_path / "out")
    assert _problems(report) == [] and report["failed"] == {}
    assert sorted(files) == ["npcs/one/minion.json", "sources/player_core.json"]
    rec = json.loads(files["npcs/one/minion.json"])
    assert (rec["type"], rec["schema_version"]) == ("npc", 1.5)
    [row] = report["rows"]
    assert (row["path"], row["class"], row["chosen"]) == ("type", "converter_bug", "aon")


def test_differing_aon_copies_are_a_problem(layers, tmp_path):
    aon, _, creature = layers
    _edit(aon, "monsters/two/minion.json", lambda r: _hp(r, 5))
    report, files = _reconcile(layers, tmp_path / "out")
    [(gid, why)] = _problems(report)
    assert gid == creature["game-id"]
    both = [str(aon / "monsters/one/minion.json"), str(aon / "monsters/two/minion.json")]
    assert why == f"AoN copies differ: {both}"
    assert "monsters/one/minion.json" not in files


def test_a_third_aon_copy_that_differs_is_a_problem(layers, tmp_path):
    aon, _, creature = layers
    _layer(aon, {"monsters/wolf3/minion.json": creature})
    _edit(aon, "monsters/wolf3/minion.json", lambda r: _hp(r, 5))
    report, files = _reconcile(layers, tmp_path / "out")
    [(_, why)] = _problems(report)
    assert why.startswith("AoN copies differ:") and "monsters/wolf3/minion.json" in why
    assert not any(p.endswith("minion.json") and p.startswith("monsters/") for p in files)


def test_a_pair_is_written_at_every_aon_copy(layers, tmp_path):
    aon, _, _ = layers
    _layer(
        aon,
        {"monsters/wolf3/minion.json": json.loads((aon / "monsters/one/minion.json").read_text())},
    )
    report, files = _reconcile(layers, tmp_path / "out")
    assert _problems(report) == []
    copies = [f"monsters/{d}/minion.json" for d in ("one", "two", "wolf3")]
    assert all(c in files for c in copies) and len({files[c] for c in copies}) == 1


def test_a_path_written_twice_is_a_problem(layers, tmp_path):
    _, corpus, _ = layers
    lone = json.loads((corpus / "monsters/one/print_only.json").read_text())
    lone["game-id"] = "e" * 32
    _layer(corpus, {"hazards/one/cave-in.json": lone})
    report, _ = _reconcile(layers, tmp_path / "out")
    assert [why.split(":")[0] for _, why in _problems(report)] == ["written twice"]


@pytest.mark.parametrize("gid, pair_first", [("e" * 32, True), ("0" * 32, False)])
def test_a_one_sided_copy_onto_a_pair_s_path_names_the_pair(layers, tmp_path, gid, pair_first):
    _, corpus, _ = layers
    lone = json.loads((corpus / "monsters/one/print_only.json").read_text())
    lone["game-id"] = gid  # records are written in game-id order
    _layer(corpus, {"monsters/two/minion.json": lone})
    report, _ = _reconcile(layers, tmp_path / "out")
    [(_, why)] = _problems(report)
    copy = str(corpus / "monsters/two/minion.json")
    first, second = ("a pair", copy) if pair_first else (copy, "a pair")
    assert why == f"written twice: {first} and {second}"


def test_a_git_directory_in_a_layer_is_skipped(layers, tmp_path):
    aon, _, creature = layers
    _layer(aon, {".git/stray.json": dict(creature, name="Stray")})
    report, files = _reconcile(layers, tmp_path / "out")
    assert _problems(report) == [] and not any(".git" in f for f in files)


def test_a_schema_failure_at_the_top_says_so(layers, tmp_path):
    _, corpus, _ = layers
    _edit(corpus, "monsters/one/minion.json", lambda r: r.update(bogus="x"))
    report, _ = _reconcile(layers, tmp_path / "out")
    [(_, why)] = _problems(report)
    assert "fails its schema at (top): " in why


def _reversed_walk(monkeypatch):
    real = os.walk

    def walk(root, **kw):
        for d, dirs, files in real(root, **kw):
            dirs.reverse()
            yield d, dirs, files[::-1]

    monkeypatch.setattr("pfsrd2.reconcile.os.walk", walk)


def _other(creature, gid, name):
    other = dict(json.loads(json.dumps(creature)), name=name)
    other["game-id"] = gid
    twin = _corpus_twin(json.loads(json.dumps(other)))
    _hp(twin, 9)
    return other, twin


def test_problems_do_not_depend_on_directory_order(layers, tmp_path, monkeypatch):
    aon, corpus, creature = layers
    for n, gid in (("a", "d" * 32), ("b", "f" * 32)):
        other, twin = _other(creature, gid, f"Other {n}")
        _layer(aon, {f"monsters/{n}/other.json": other})
        _layer(corpus, {f"monsters/{n}/other.json": twin, f"monsters/{n}/again.json": twin})
    first, _ = _reconcile(layers, tmp_path / "o1")
    _reversed_walk(monkeypatch)
    second, _ = _reconcile(layers, tmp_path / "o2")
    assert first == second and len(_problems(first)) == 2


def test_rows_do_not_depend_on_directory_order(layers, tmp_path, monkeypatch):
    aon, corpus, creature = layers
    other, twin = _other(creature, "0" * 32, "Other")
    _layer(aon, {"monsters/zz/other.json": other})
    _layer(corpus, {"monsters/zz/other.json": twin})
    first, _ = _reconcile(layers, tmp_path / "o1")
    _reversed_walk(monkeypatch)
    second, _ = _reconcile(layers, tmp_path / "o2")
    assert first == second and len({r["game-id"] for r in first["rows"]}) == 2


def test_a_corpus_record_in_two_files_is_a_problem(layers, tmp_path):
    _, corpus, creature = layers
    twin = json.loads((corpus / "monsters/one/minion.json").read_text())
    _layer(corpus, {"monsters/one/minion_again.json": twin})
    report, _ = _reconcile(layers, tmp_path / "out")
    assert [p[0] for p in _problems(report)] == [creature["game-id"]]
    assert "corpus record in two files" in _problems(report)[0][1]


def test_two_corpus_records_pairing_with_one_aon_record_is_a_problem(layers, tmp_path):
    _, corpus, creature = layers
    twin = json.loads((corpus / "monsters/one/minion.json").read_text())
    twin["game-id"] = "f" * 32
    _layer(corpus, {"monsters/one/minion_alias.json": twin})
    alias = {"alias": "f" * 32, "game-id": creature["game-id"]}
    report, _ = _reconcile(layers, tmp_path / "out", aliases=[alias])
    [(gid, why)] = _problems(report)
    assert gid == creature["game-id"] and why.startswith("two corpus records pair with it")


def test_a_pair_s_rows_go_to_the_book_whose_file_was_reconciled(layers, tmp_path):
    """Two books' corpus records joined onto one AoN id, the corpus ids in the
    opposite order to their paths (PFSRD2-Parser-z2hj): the pair takes the
    first id's file, so its rows go to that file's book, PZO12016."""
    _, corpus, creature = layers
    other = json.loads((corpus / "monsters/one/minion.json").read_text())
    other["game-id"], other["corpus"] = "0" * 32, dict(CITATION, book="PZO12016")
    assert other["game-id"] < creature["game-id"]  # first by id, last by path
    _layer(corpus, {"monsters/zz/minion_alias.json": other})
    alias = {"alias": "0" * 32, "game-id": creature["game-id"]}
    rows = _printings(_ERRATA)
    rows["PZO12016"] = dict(rows["PZO12015"], code="PZO12016")  # same AoN source
    report, _ = _reconcile(
        layers, tmp_path / "out", aliases=[alias], printings=rows, classify=False
    )
    hp = [r for r in report["rows"] if r["path"] == _HP]
    assert [r["class"] for r in hp] == ["unknown"]
    assert "1 rows left unknown" in report["failed"]["PZO12016"]
    assert "1 rows left unknown" not in report["failed"].get("PZO12015", [])


def test_two_corpus_only_records_joined_by_an_alias_are_a_problem(layers, tmp_path):
    _, corpus, _ = layers
    lone = json.loads((corpus / "monsters/one/print_only.json").read_text())
    other = dict(lone, **{"game-id": "e" * 32})
    _layer(corpus, {"monsters/two/print_only.json": other})
    alias = {"alias": "e" * 32, "game-id": lone["game-id"]}  # an id AoN doesn't have
    report, _ = _reconcile(layers, tmp_path / "out", aliases=[alias])
    [(gid, why)] = _problems(report)
    assert gid == lone["game-id"] and why.startswith("two corpus records pair with it")


def _hp_ruling(creature, aon):
    return _entry(
        **{"game-id": creature["game-id"], "path": _HP},
        aon=aon,
        corpus=aon + 1,
        chosen="aon",
        **{"class": "real_difference"},
    )


def test_a_ruling_applies_to_a_published_layer_pair(layers, tmp_path):
    _, _, creature = layers
    hp = creature["stat_block"]["defense"]["hitpoints"][0]["hp"]
    report, files = _reconcile(
        layers, tmp_path / "out", ledger={"entries": [_hp_ruling(creature, hp)]}
    )
    assert _problems(report) == []
    [row] = [r for r in report["rows"] if r["path"] == _HP]
    assert (row["rule"], row["ruling"], row["chosen"]) == (1, "r1", "aon")
    assert row["class"] == "real_difference"
    rec = json.loads(files["monsters/one/minion.json"])
    assert rec["stat_block"]["defense"]["hitpoints"][0]["hp"] == hp


def test_a_stale_ruling_on_a_published_layer_pair_is_a_problem(layers, tmp_path):
    _, _, creature = layers
    hp = creature["stat_block"]["defense"]["hitpoints"][0]["hp"]
    stale = _hp_ruling(creature, hp - 1)
    report, _ = _reconcile(layers, tmp_path / "out", ledger={"entries": [stale]})
    assert ["r1", "stale: a source value no longer equals the ruling's"] in _problems(report)
    assert ["r1", "unused ruling"] not in _problems(report)


def test_the_report_gathers_rows_and_links_from_every_pair(layers, tmp_path):
    aon, corpus, creature = layers
    other = json.loads(json.dumps(creature))
    other["game-id"], other["name"] = "d" * 32, "Other Minion"
    twin = _corpus_twin(json.loads(json.dumps(other)))
    _layer(aon, {"monsters/three/other.json": other})
    _layer(corpus, {"monsters/three/other.json": twin})

    def reword(rec):
        ability = rec["stat_block"]["interaction_abilities"][0]
        ability["text"], ability["links"] = "Made of force.", []

    _edit(corpus, "monsters/one/minion.json", reword)
    _edit(corpus, "monsters/three/other.json", reword)
    report, _ = _reconcile(layers, tmp_path / "out")
    assert _problems(report) == []
    both = {creature["game-id"], "d" * 32}
    assert {r["game-id"] for r in report["rows"]} == both
    assert {d["game-id"] for d in report["links_not_carried"]} == both


def test_a_key_error_while_pairing_is_a_problem(layers, tmp_path, monkeypatch):
    _, _, creature = layers

    def broken(*_a, **_k):
        raise KeyError("stat_block")

    monkeypatch.setattr("pfsrd2.reconcile.reconcile_pair", broken)
    report, files = _reconcile(layers, tmp_path / "out")
    [(gid, why)] = _problems(report)
    assert gid == creature["game-id"] and "KeyError" in why
    assert "monsters/one/minion.json" not in files


def test_a_failed_pair_does_not_hide_another_record_s_unused_ruling(layers, tmp_path):
    _, _, creature = layers
    mine = _entry(**{"game-id": creature["game-id"], "path": "name"})
    other = _entry(id="r2", **{"game-id": "z" * 32, "path": "name"})
    report, _ = _reconcile(
        layers,
        tmp_path / "out",
        errata={"PZO0": "AoN lists no errata"},
        ledger={"entries": [mine, other]},
    )
    assert ["r2", "unused ruling"] in _problems(report)
    assert ["r1", "unused ruling"] not in _problems(report)


def test_a_one_sided_record_at_two_paths_is_copied_to_both(layers, tmp_path):
    aon, _, _ = layers
    _layer(
        aon,
        {"hazards/two/cave-in.json": json.loads((aon / "hazards/one/cave-in.json").read_text())},
    )
    report, files = _reconcile(layers, tmp_path / "out")
    assert _problems(report) == []
    for d in ("one", "two"):
        assert (
            files[f"hazards/{d}/cave-in.json"] == (aon / f"hazards/{d}/cave-in.json").read_bytes()
        )


def test_a_path_written_twice_is_written_once(layers, tmp_path):
    _, corpus, _ = layers
    lone = json.loads((corpus / "monsters/one/print_only.json").read_text())
    lone["game-id"] = "e" * 32
    _layer(corpus, {"hazards/one/cave-in.json": lone})
    _, files = _reconcile(layers, tmp_path / "out")
    assert json.loads(files["hazards/one/cave-in.json"])["game-id"] != "e" * 32


def test_only_json_files_are_layer_records(layers, tmp_path):
    aon, _, _ = layers
    (aon / "monsters" / "one" / "notes.txt").write_text("not a record")
    report, files = _reconcile(layers, tmp_path / "out")
    assert _problems(report) == [] and "monsters/one/notes.txt" not in files


def test_a_pair_file_is_sorted_two_space_json_without_a_final_newline(layers, tmp_path):
    _, files = _reconcile(layers, tmp_path / "out")
    raw = files["monsters/one/minion.json"].decode()
    assert raw == json.dumps(json.loads(raw), indent=2, sort_keys=True)


def test_a_record_file_holding_a_list_is_named(layers, tmp_path):
    _, corpus, _ = layers
    (corpus / "monsters/one/listed.json").write_text("[]")
    with pytest.raises(ValueError, match="listed.json: not a record: TypeError"):
        _reconcile(layers, tmp_path / "out")


def test_a_missing_layer_directory_raises(layers, tmp_path):
    aon, _, creature = layers
    with pytest.raises(ValueError, match="not a layer directory"):
        _reconcile((aon, tmp_path / "nowhere", creature), tmp_path / "out")


def test_an_unreadable_layer_directory_raises(layers, tmp_path):
    _, corpus, _ = layers
    locked = corpus / "monsters" / "one"
    locked.chmod(0o000)
    try:
        with pytest.raises(BadInput, match="unreadable"):
            _reconcile(layers, tmp_path / "out", check_in=False, classify=False)
    finally:
        locked.chmod(0o700)


def test_an_unreadable_record_file_is_named(layers, tmp_path):
    _, corpus, _ = layers
    (corpus / "monsters/one/broken.json").write_text("{")
    with pytest.raises(ValueError, match="broken.json: not a record"):
        _reconcile(layers, tmp_path / "out")


def _bin(monkeypatch, *args):
    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_reconcile")
    monkeypatch.setattr(sys, "argv", [script, *map(str, args)])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")
    return done.value.code


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _checkout(repo):
    """Make repo a git checkout of main with an origin that it is level with."""
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "layer")
    _git(repo.parent, "clone", "-q", "--bare", str(repo), f"{repo.name}.origin.git")
    _git(repo, "remote", "add", "origin", str(repo.parent / f"{repo.name}.origin.git"))
    _git(repo, "fetch", "-q", "origin")


@pytest.fixture
def bin_layers(layers, tmp_path):
    """The layers as reviewed git checkouts, plus the bin script's other
    inputs: (args before OUT, args after OUT)."""
    aon, corpus, _ = layers
    (aon / "game_id_aliases.json").write_text("[]")
    _reconcile(layers, tmp_path / "first")  # checks in the reviewed book
    for repo in (aon, corpus):
        _checkout(repo)
    tsv = tmp_path / "printings.tsv"
    tsv.write_text(
        "code\taon_source\tpdf_vs_aon_errata\nPZO12015\tplayer_core\tAoN lists no errata\n"
    )
    ledger = tmp_path / "ledger.json"
    entries = [_PRINT_ONLY, *_fixture_hp_ruling(aon, corpus, [])]
    ledger.write_text(json.dumps({"entries": entries}))
    after = ["--printings", tsv, "--report", tmp_path / "r.json", "--ledger", ledger]
    return [aon, corpus], [*after, "--book-reports", tmp_path / "books"]


def test_the_bin_script_reads_the_checked_in_ledger_by_default(bin_layers, tmp_path, monkeypatch):
    before, after = bin_layers
    after = after[:4] + after[6:]  # no --ledger
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 1  # an unruled hp row
    assert json.loads((tmp_path / "r.json").read_text())["rows"]


def test_the_bin_script_writes_the_tree_and_report(bin_layers, tmp_path, monkeypatch):
    before, after = bin_layers
    out = tmp_path / "out"
    assert _bin(monkeypatch, *before, out, *after) == 0
    raw = (tmp_path / "r.json").read_text()
    assert raw == json.dumps(json.loads(raw), indent=1, ensure_ascii=False) + "\n"
    assert json.loads(raw)["failed"] == {}
    assert (out / "monsters" / "two" / "minion.json").exists()
    assert (tmp_path / "books" / "PZO12015" / "records.json").exists()
    assert _bin(monkeypatch, *before, out, *after) == 2  # out is no longer empty


def test_the_bin_script_withholds_a_failed_book_and_names_it(
    bin_layers, tmp_path, monkeypatch, capsys
):
    before, after = bin_layers
    ledger = after[5]
    entries = json.loads(ledger.read_text())["entries"]
    ledger.write_text(json.dumps({"entries": entries[1:]}))  # Print Only unexplained
    out = tmp_path / "out"
    assert _bin(monkeypatch, *before, out, *after) == 1
    printed = capsys.readouterr()
    assert "FAILED\tPZO12015\t" in printed.out and "no identity.unmatched entry" in printed.out
    assert "WITHHELD\tmonsters/one/print_only.json" in printed.out.splitlines()
    assert not (out / "monsters" / "one" / "minion.json").exists()
    assert (out / "hazards" / "one" / "cave-in.json").exists()  # another book's record
    assert printed.err.split(" rows, ")[0].isdigit()
    assert "1 failed books, 3 withheld" in printed.err  # both minion copies, print_only


@pytest.mark.parametrize("flag", ["--printings", "--report", "--book-reports"])
def test_a_run_without_a_required_flag_is_a_usage_error(
    bin_layers, tmp_path, monkeypatch, capsys, flag
):
    before, after = bin_layers
    i = after.index(flag)
    after = after[:i] + after[i + 2 :]
    out = tmp_path / "out"
    assert _bin(monkeypatch, *before, out, *after) == 2  # PFSRD2-Parser-tb7e
    err = capsys.readouterr().err
    assert err.startswith("usage:") and f"required: {flag}" in err
    assert not out.exists()


def test_a_bad_input_writes_nothing_and_exits_2(bin_layers, tmp_path, monkeypatch, capsys):
    before, after = bin_layers
    (before[1] / "reconcile" / "PZO12015" / "records.json").write_text("{}")  # uncommitted
    out = tmp_path / "out"
    assert _bin(monkeypatch, *before, out, *after) == 2
    assert "BAD INPUT" in capsys.readouterr().out and not out.exists()


# --- books: withholding (l6kg.1 items 15-17) ---


def _two_books():
    rows = _printings(_ERRATA)
    rows["PZO12016"] = {
        "code": "PZO12016",
        "aon_source": "not in pfsrd2-data sources",
        "pdf_vs_aon_errata": "",
    }
    return rows


def _other_book_record(corpus):
    """A corpus-only record of a second book, PZO12016, explained."""
    other = json.loads((corpus / "monsters/one/print_only.json").read_text())
    other.update({"game-id": "f" * 32, "name": "Other Book"})
    other["corpus"] = dict(CITATION, book="PZO12016")
    _layer(corpus, {"monsters/two/other_book.json": other})
    return {**_PRINT_ONLY, "id": "u2", "book": "PZO12016", "creature": "Other Book"}


def test_a_failed_book_is_withheld_and_another_book_is_written(layers, tmp_path):
    _, corpus, _ = layers
    entry = _other_book_record(corpus)
    spare = dict(next(iter(_ruling("text", "a", "b", "aon").values())), id="spare")
    ledger = {"entries": [entry, spare]}
    report, files = _reconcile(layers, tmp_path / "out", ledger=ledger, printings=_two_books())
    assert (
        list(report["failed"]) == ["PZO12015"]
        and "spare: unused ruling" in report["failed"]["PZO12015"]
    )
    assert "monsters/two/other_book.json" in files
    assert not {"monsters/one/minion.json", "monsters/one/print_only.json"} & set(files)
    assert "monsters/one/print_only.json" in report["withheld"]


def test_a_vanished_corpus_twin_withholds_its_aon_record(layers, tmp_path):
    _, corpus, _ = layers
    printings = _printings(
        _ERRATA, source="not in pfsrd2-data sources"
    )  # AoN's source isn't the book's
    _reconcile(layers, tmp_path / "first", printings=printings)
    (corpus / "monsters/one/minion.json").unlink()
    report, files = _reconcile(layers, tmp_path / "out", printings=printings, check_in=False)
    assert any("record set: lost" in why for why in report["failed"]["PZO12015"])
    assert "monsters/one/minion.json" not in files and "monsters/two/minion.json" not in files


@pytest.mark.parametrize("failing, passing", [("PZO11195", "PZO11196"), ("PZO11196", "PZO11195")])
def test_an_aon_only_record_whose_source_maps_to_a_failed_book_is_withheld(
    layers, tmp_path, failing, passing
):
    aon, corpus, _ = layers
    # attribution reads sources[0]: the second source maps to the pair's book
    _edit(aon, "hazards/one/cave-in.json", lambda r: r["sources"].append({"name": "Player Core"}))
    rows = _printings(_ERRATA)
    for code in ("PZO11195", "PZO11196"):  # one AoN source, two printings rows
        rows[code] = {
            "code": code,
            "aon_source": "heavy_is_the_crown",
            "pdf_vs_aon_errata": "AoN lists no errata",
        }
    ruling = dict(next(iter(_ruling("text", "a", "b", "aon").values())), id="h", book=failing)
    report, files = _reconcile(
        layers, tmp_path / "out", printings=rows, ledger={"entries": [ruling]}
    )
    assert "h: unused ruling" in report["failed"][failing]  # a ruling makes the book reconciled
    assert "checked-in files or rulings, but no records" in report["failed"][failing]
    assert "hazards/one/cave-in.json" not in files and "monsters/one/minion.json" in files
    assert passing not in report["failed"]  # withheld for the failing book alone


def test_a_pair_s_book_is_its_corpus_book_not_a_book_sharing_its_aon_source(layers, tmp_path):
    rows = _printings(_ERRATA)
    rows["PZO12016"] = dict(rows["PZO12015"], code="PZO12016")  # same AoN source
    ruling = dict(next(iter(_ruling("text", "a", "b", "aon").values())), id="x", book="PZO12016")
    report, files = _reconcile(
        layers, tmp_path / "out", printings=rows, ledger={"entries": [ruling]}
    )
    assert list(report["failed"]) == ["PZO12016"]
    assert "monsters/one/minion.json" in files  # PZO12015's pair, though PZO12016 failed


def test_checked_in_files_for_a_book_with_no_records_fail_it(layers, tmp_path):
    _, corpus, _ = layers
    (corpus / "reconcile" / "PZO12099").mkdir(parents=True)
    rows = dict(
        _printings(_ERRATA), PZO12099=dict(_printings(_ERRATA)["PZO12015"], code="PZO12099")
    )
    report, _ = _reconcile(layers, tmp_path / "out", printings=rows, check_in=False)
    assert "checked-in files or rulings, but no records" in report["failed"]["PZO12099"]


def test_a_new_book_fails_until_its_files_are_checked_in_and_writes_them(layers, tmp_path):
    report, files = _reconcile(
        layers, tmp_path / "out", check_in=False, book_dir=str(tmp_path / "books")
    )
    whys = report["failed"]["PZO12015"]
    assert any("no checked-in record set" in w for w in whys)
    assert any("no checked-in report" in w for w in whys)
    assert not {"monsters/one/minion.json", "monsters/two/minion.json"} & set(files)
    record_set = json.loads((tmp_path / "books" / "PZO12015" / "records.json").read_text())
    assert record_set["c" * 32] == "unmatched" and len(record_set) == 2


def test_a_new_corpus_record_fails_the_ratcheted_record_set(layers, tmp_path):
    _, corpus, _ = layers
    _reconcile(layers, tmp_path / "first")
    lone = json.loads((corpus / "monsters/one/print_only.json").read_text())
    lone.update({"game-id": "9" * 32, "name": "Print Only"})
    _layer(corpus, {"monsters/one/print_only_2.json": lone})
    report, _ = _reconcile(layers, tmp_path / "out", check_in=False)
    assert any(w.startswith("record set: new") for w in report["failed"]["PZO12015"])


def test_a_pair_whose_file_names_differ_is_listed_and_written_at_aon_s_path(layers, tmp_path):
    aon, corpus, _ = layers
    hp = _fixture_hp_ruling(aon, corpus, [])  # read before the corpus file moves
    (corpus / "monsters/one/minion.json").rename(corpus / "monsters/one/phantasmal-minion.json")
    report, files = _reconcile(layers, tmp_path / "out", ledger={"entries": hp})
    assert report["renamed"] == [
        ["monsters/one/minion.json", "monsters/one/phantasmal-minion.json"]
    ]
    assert "monsters/one/phantasmal-minion.json" not in files
    assert json.loads(files["monsters/one/minion.json"])["schema_version"] == 1.5


def test_a_layer_record_carrying_an_entry_id_is_a_bad_input(layers, tmp_path):
    aon, _, _ = layers
    _edit(aon, "hazards/one/cave-in.json", lambda r: r.update({"entry-id": "x"}))
    with pytest.raises(BadInput, match="entry-id"):
        _reconcile(layers, tmp_path / "out", check_in=False)


def test_a_book_with_not_on_aon_entries_needs_pfsrd2_web(layers, tmp_path):
    entry = dict(_PRINT_ONLY, id="u9", reason="not_on_aon", creature="Elsewhere")
    with pytest.raises(BadInput, match="pfsrd2-web is needed"):
        _reconcile(layers, tmp_path / "out", ledger={"entries": [entry]}, check_in=False)


def test_a_not_on_aon_record_with_an_unparsed_page_fails_its_book(layers, tmp_path):
    web = tmp_path / "web" / "Monsters"
    web.mkdir(parents=True)
    (tmp_path / "web" / "NPCs").mkdir()
    page = "<title>Print Only - Monsters - Archives of Nethys</title>"
    (web / "Monsters.aspx.ID_9999.html").write_text(page)
    entry = dict(_PRINT_ONLY, id="u9", reason="not_on_aon")
    report, _ = _reconcile(
        layers, tmp_path / "out", ledger={"entries": [entry]}, web_dir=str(tmp_path / "web")
    )
    assert any("AoN page 9999 exists" in w for w in report["failed"]["PZO12015"])


# --- round 1: bad inputs and output paths through the bin script ---


def _not_a_checkout(side):
    def change(before, after, tmp_path):
        shutil.rmtree(before[side] / ".git")
        return after

    return change


def _write(path, text):
    def change(before, after, tmp_path):
        Path(path(before, after)).write_text(text)
        return after

    return change


def _unlink(index):
    def change(before, after, tmp_path):
        Path(after[index]).unlink()
        return after

    return change


def _corpus_without_book(before, after, tmp_path):
    _edit(before[1], "monsters/one/minion.json", lambda r: r.pop("corpus"))
    return after


def _untracked_checked_in(before, after, tmp_path):
    (before[1] / "reconcile" / "PZO12015" / "extra.json").write_text("{}")
    return after


def _book_reports_a_file(before, after, tmp_path):
    Path(after[-1]).write_text("a file")
    return after


def _report_in_a_missing_dir(before, after, tmp_path):
    return [tmp_path / "gone" / "r.json" if a == after[3] else a for a in after]


def _layer_edit(side, change_record):
    def change(before, after, tmp_path):
        _edit(before[side], "monsters/one/minion.json", change_record)
        return after

    return change


def _checked_in_as(text):
    def change(before, after, tmp_path):
        (before[1] / "reconcile/PZO12015/records.json").write_text(text)
        _git(before[1], "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "edit")
        return after

    return change


def _checked_in_named(name):
    def change(before, after, tmp_path):
        (before[1] / "reconcile" / name).write_text("notes")
        _git(before[1], "add", "-A")
        _git(before[1], "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "notes")
        return after

    return change


def _ruling_with(key, value):
    def change(before, after, tmp_path):
        ledger = json.loads(Path(after[5]).read_text())
        [ruling] = [e for e in ledger["entries"] if "path" in e]
        ruling[key] = value
        Path(after[5]).write_text(json.dumps(ledger))
        return after

    return change


def _printings_with(row):
    def change(before, after, tmp_path):
        Path(after[1]).write_text(Path(after[1]).read_text() + row)  # a book not reconciled
        return after

    return change


def _printings_not_utf8(before, after, tmp_path):
    Path(after[1]).write_bytes(Path(after[1]).read_bytes() + b"\xff")
    return after


_OUTPUT_CASES = (_book_reports_a_file, _report_in_a_missing_dir)


@pytest.mark.parametrize(
    "change, says",
    [
        (_not_a_checkout(0), "not a git checkout"),
        (_not_a_checkout(1), "not a git checkout"),
        (_unlink(5), "ledger.json"),
        (_write(lambda b, a: a[5], "{"), "ledger.json: Expecting"),
        (
            _write(lambda b, a: b[0] / "game_id_aliases.json", "{"),
            "game_id_aliases.json: Expecting",
        ),
        (
            _write(lambda b, a: a[1], "code\taon_source\tpdf_vs_aon_errata\n" + "x" * 140000),
            "field",
        ),
        (_checked_in_named("README.md"), "not a book's directory"),
        (_write(lambda b, a: a[5], "{}"), "no list of entries"),
        (_unlink(1), "printings.tsv"),
        (_write(lambda b, a: b[0] / "game_id_aliases.json", '[{"alias": "a"}]'), "alias row"),
        (_corpus_without_book, "no corpus.book"),
        (_untracked_checked_in, "differs from HEAD"),
        (_book_reports_a_file, "books"),
        (_report_in_a_missing_dir, "r.json"),
        (_printings_not_utf8, "utf-8"),
        (_printings_with("PZO9\theavy_is_the_crwn\tAoN lists no errata\n"), "PZO9 'heavy_is"),
        (_printings_with("PZO9\t\tAoN lists no errata\n"), "PZO9 ''"),
        (_layer_edit(0, lambda r: r.update(aonid=["1"])), "aonid is not a number"),
        (_layer_edit(0, lambda r: r.update(aonid="1")), "aonid is not a number"),
        (_write(lambda b, a: b[1] / "monsters/one/nameless.json", "{}"), "not a record"),
        (_layer_edit(1, lambda r: r.update({"game-id": ["g"]})), "game-id is not a name"),
        (_layer_edit(1, lambda r: r.update(corpus="PZO12015")), "no corpus.book"),
        (_layer_edit(0, lambda r: r.update(sources=["Player Core"])), "no sources[0].name"),
        (_checked_in_as("{"), "reconcile/PZO12015"),
        (_checked_in_as("[]"), "not an object of names"),
        (_checked_in_as('{"a": ["x"]}'), "not an object of names"),
        (_ruling_with("book", None), "is not a name"),
        (_ruling_with("path", ["a"]), "is not a name"),
    ],
)
def test_a_bad_input_or_output_path_writes_nothing_and_exits_2(
    bin_layers, tmp_path, monkeypatch, capsys, change, says
):
    before, after = bin_layers
    after = change(before, after, tmp_path)
    out = tmp_path / "out"
    assert _bin(monkeypatch, *before, out, *after) == 2
    printed = capsys.readouterr().out
    assert printed.startswith("BAD INPUT\t") and says in printed and not out.exists()
    if change not in _OUTPUT_CASES:  # the output paths are only made once the inputs pass
        assert not (tmp_path / "r.json").exists() and not (tmp_path / "books").exists()


def _out_a_file(tmp_path):
    (tmp_path / "out").write_text("a file")
    return tmp_path / "out"


def _read_only(path):
    path.mkdir(parents=True)
    path.chmod(0o500)
    return path


@pytest.mark.parametrize(
    "out_of, says",
    [
        (_out_a_file, "out"),
        (lambda t: _read_only(t / "locked") / "out", "out: not writable"),
        (lambda t: _read_only(t / "out"), "out: not writable"),
        (lambda t: _read_only(t / "books") and t / "out", "books: not writable"),
        (lambda t: (t / "books").mkdir() or (t / "books").chmod(0o600) or t / "out", "books: not"),
    ],
)
def test_an_output_path_it_can_t_write_exits_2_and_leaves_out_dir_alone(
    bin_layers, tmp_path, monkeypatch, capsys, out_of, says
):
    before, after = bin_layers
    (tmp_path / "r.json").write_text("the last run's")
    out = out_of(tmp_path)
    try:
        assert _bin(monkeypatch, *before, out, *after) == 2
    finally:
        for locked in (tmp_path / "locked", tmp_path / "out", tmp_path / "books"):
            if locked.is_dir():
                locked.chmod(0o700)
    printed = capsys.readouterr().out
    assert printed.startswith("BAD INPUT\t") and says in printed
    assert (tmp_path / "r.json").read_text() == "the last run's"
    assert not out.is_dir() or not os.listdir(out)
    assert out.is_dir() or not out.exists() or out.read_text() == "a file"


def test_a_report_path_that_is_a_directory_exits_2(bin_layers, tmp_path, monkeypatch, capsys):
    before, after = bin_layers
    (tmp_path / "r.json").mkdir()
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 2
    assert "r.json: not writable" in capsys.readouterr().out and not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "flag, value, says",
    [
        ("--report", "nodir/../r.json", "not writable"),
        ("--report", "newdir/", "not writable"),
        ("--book-reports", "", "empty"),
        ("--book-reports", "dangling", "not writable"),
        ("--book-reports", "dangling/b", "not writable"),
        ("--book-reports", "afile/x/y", "not writable"),
        ("--report", "books", "also --book-reports"),
        ("--book-reports", "r.json", "also --book-reports"),
        ("--report", "out", "inside OUT_DIR"),
        ("--book-reports", "out/books", "inside OUT_DIR"),
    ],
)
def test_an_output_path_is_checked_as_given(
    bin_layers, tmp_path, monkeypatch, capsys, flag, value, says
):
    before, after = bin_layers
    monkeypatch.chdir(tmp_path)
    (tmp_path / "dangling").symlink_to(tmp_path / "gone")
    (tmp_path / "afile").write_text("")
    after[after.index(flag) + 1] = value
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 2
    assert says in capsys.readouterr().out and not (tmp_path / "out").exists()


def test_a_report_linked_into_out_dir_exits_2(bin_layers, tmp_path, monkeypatch, capsys):
    before, after = bin_layers
    (tmp_path / "out").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "out")
    after[after.index("--report") + 1] = str(tmp_path / "link/r.json")
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 2
    assert "inside OUT_DIR" in capsys.readouterr().out and not os.listdir(tmp_path / "out")


def test_a_report_in_out_dir_reached_through_a_link_exits_2(
    bin_layers, tmp_path, monkeypatch, capsys
):
    before, after = bin_layers
    (tmp_path / "real/out").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "real")
    after[after.index("--report") + 1] = str(tmp_path / "real/out/r.json")
    assert _bin(monkeypatch, *before, tmp_path / "link/out", *after) == 2
    assert "inside OUT_DIR" in capsys.readouterr().out and not os.listdir(tmp_path / "real/out")


def test_relative_output_paths_with_missing_parents_pass(bin_layers, tmp_path, monkeypatch):
    before, after = bin_layers
    monkeypatch.chdir(tmp_path)
    after[after.index("--report") + 1] = "r.json"
    after[after.index("--book-reports") + 1] = "a/b/books"
    assert _bin(monkeypatch, *before, "x/out", *after) == 0
    assert (tmp_path / "r.json").is_file() and (tmp_path / "a/b/books").is_dir()


def test_a_report_to_dev_null_passes(bin_layers, tmp_path, monkeypatch):
    before, after = bin_layers
    after = [os.devnull if a == tmp_path / "r.json" else a for a in after]
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 0


def test_a_run_into_an_existing_book_reports_dir_passes(bin_layers, tmp_path, monkeypatch):
    before, after = bin_layers
    (tmp_path / "books").mkdir()
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 0


def test_a_write_that_fails_part_way_exits_3(bin_layers, tmp_path, monkeypatch, capsys):
    def fails(run, out_dir, book_dir):
        Path(out_dir, "half.json").write_text("{")
        raise OSError("disk full")

    monkeypatch.setattr(reconcile, "write_layers", fails)
    before, after = bin_layers
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 3
    assert capsys.readouterr().out == "WRITE FAILED\tdisk full\n"


def test_a_failed_book_with_nothing_to_withhold_exits_1(bin_layers, tmp_path, monkeypatch, capsys):
    before, after = bin_layers
    ledger = json.loads(Path(after[5]).read_text())
    ledger["entries"].append(_spare("PZO12016"))
    Path(after[5]).write_text(json.dumps(ledger))
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 1
    assert "FAILED\tPZO12016\tspare: unused ruling" in capsys.readouterr().out
    assert json.loads((tmp_path / "r.json").read_text())["withheld"] == []


def test_the_bin_script_passes_web_to_b9(bin_layers, tmp_path, monkeypatch, capsys):
    before, after = bin_layers
    ledger = json.loads(Path(after[5]).read_text())
    ledger["entries"][0] = dict(ledger["entries"][0], reason="not_on_aon")
    Path(after[5]).write_text(json.dumps(ledger))
    web = tmp_path / "web" / "Monsters"
    web.mkdir(parents=True)
    (web.parent / "NPCs").mkdir()
    (web / "Monsters.aspx.ID_9999.html").write_text("<title>Print Only - Monsters</title>")
    assert _bin(monkeypatch, *before, tmp_path / "out", *after, "--web", web.parent) == 1
    assert "AoN page 9999 exists" in capsys.readouterr().out


def test_the_report_keeps_non_ascii_text(bin_layers, tmp_path, monkeypatch):
    before, after = bin_layers
    _corpus_only(before[1], "monsters/two/ze.json", "e" * 32, "PZO12015", "Z\u00e9")
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 1
    assert "'Z\u00e9'" in (tmp_path / "r.json").read_text(encoding="utf-8")


def test_the_bin_script_prints_every_reason_and_each_renamed_pair(
    bin_layers, tmp_path, monkeypatch, capsys
):
    before, after = bin_layers
    corpus = before[1]
    (corpus / "monsters/one/minion.json").rename(corpus / "monsters/one/phantasmal.json")
    ledger = after[5]
    entries = json.loads(ledger.read_text())["entries"]
    spare = dict(next(iter(_ruling("text", "a", "b", "aon").values())), id="spare")
    ledger.write_text(json.dumps({"entries": [*entries[1:], spare]}))  # two reasons
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 1
    printed = capsys.readouterr().out.splitlines()
    failed = [line for line in printed if line.startswith("FAILED\tPZO12015\t")]
    assert any("no identity.unmatched entry" in f for f in failed)
    assert "FAILED\tPZO12015\tspare: unused ruling" in failed
    renamed = "RENAMED\tmonsters/one/minion.json\tmonsters/one/phantasmal.json"
    assert renamed in printed


# --- round 1: each book check wired through a run ---


def _spare(book, rid="spare"):
    return dict(next(iter(_ruling("text", "a", "b", "aon").values())), id=rid, book=book)


def test_b8_fails_the_pair_s_book_through_a_run(layers, tmp_path, monkeypatch):
    seen = []

    def extra(book, gid, record, sides, key):
        seen.append((record["name"], [s["name"] for s in sides]))
        return {book: [f"{gid}: a spell twice"]}

    monkeypatch.setattr(books, "extra_spells", extra)
    report, files = _reconcile(layers, tmp_path / "out", check_in=False)
    assert any(r.endswith(": a spell twice") for r in report["failed"]["PZO12015"])
    assert "monsters/one/minion.json" not in files
    assert seen[-1] == ("Phantasmal Minion", ["Phantasmal Minion", "Phantasmal Minion"])


def test_b5_fails_a_paired_book_whose_aon_source_is_a_sentinel(layers, tmp_path):
    printings = _printings(_ERRATA, source="not in pfsrd2-data sources")
    report, files = _reconcile(layers, tmp_path / "out", printings=printings)
    assert (
        "aon_source 'not in pfsrd2-data sources' names no AoN source"
        in report["failed"]["PZO12015"]
    )
    assert "monsters/one/minion.json" not in files


def test_b4_fails_a_run_with_an_over_long_print_value(layers, tmp_path):
    long = dict(_spare("PZO12015"), corpus="x" * 400)
    report, _ = _reconcile(layers, tmp_path / "out", ledger={"entries": [long]})
    assert "ruling spare: corpus value over 333 characters" in report["failed"]["PZO12015"]


def test_a_ruling_problem_fails_the_ruling_s_book(layers, tmp_path):
    _, _, creature = layers
    [row] = [r for r in _reconcile(layers, tmp_path / "a")[0]["rows"] if "hitpoints" in r["path"]]
    [stale] = _ruling(row["path"], row["aon"], "old", "corpus").values()
    stale = dict(stale, book="PZO12016", **{"game-id": creature["game-id"]})
    report, _ = _reconcile(
        layers, tmp_path / "b", ledger={"entries": [stale]}, printings=_two_books()
    )
    assert any("stale" in r for r in report["failed"]["PZO12016"])
    assert not any("stale" in r for r in report["failed"].get("PZO12015", []))


def test_a_ruling_applied_to_another_book_s_record_fails_both(layers, tmp_path):
    aon, corpus, creature = layers
    [hp] = _fixture_hp_ruling(aon, corpus, [])
    ledger = {"entries": [dict(hp, book="PZO12016")]}
    report, files = _reconcile(
        layers, tmp_path / "out", ledger=ledger, classify=False, printings=_two_books()
    )
    why = f"ruling hp is for PZO12016, applied to PZO12015's {creature['game-id']}"
    assert why in report["failed"]["PZO12015"] and why in report["failed"]["PZO12016"]
    assert "monsters/one/minion.json" not in files


def test_a_pair_problem_of_an_aliased_corpus_id_fails_its_book(layers, tmp_path):
    _, corpus, creature = layers
    twin = _edit(corpus, "monsters/one/minion.json", lambda r: r.update({"game-id": "d" * 32}))
    _layer(corpus, {"monsters/two/minion.json": twin})
    alias = {"alias": "d" * 32, "game-id": creature["game-id"]}
    report, files = _reconcile(layers, tmp_path / "out", aliases=[alias])
    assert any("corpus record in two files" in r for r in report["failed"]["PZO12015"])
    assert "monsters/one/minion.json" not in files


def _corpus_only(corpus, rel, gid, book, name):
    lone = json.loads((corpus / "monsters/one/print_only.json").read_text())
    lone.update({"game-id": gid, "name": name})
    lone["corpus"] = dict(CITATION, book=book)
    _layer(corpus, {rel: lone})
    return {**_PRINT_ONLY, "id": f"u-{name}", "book": book, "creature": name}


def test_a_path_written_twice_fails_both_writers_books(layers, tmp_path):
    _, corpus, _ = layers
    entry = _corpus_only(corpus, "hazards/one/cave-in.json", "e" * 32, "PZO12016", "Clash")
    rows = dict(_two_books(), PZO11195=dict(_printings(_ERRATA)["PZO12015"], code="PZO11195"))
    rows["PZO11195"]["aon_source"] = "heavy_is_the_crown"
    report, files = _reconcile(
        layers, tmp_path / "out", ledger={"entries": [entry]}, printings=rows, check_in=False
    )
    for book in ("PZO11195", "PZO12016"):
        assert any("written twice" in r for r in report["failed"][book])
    assert "hazards/one/cave-in.json" not in files


def test_two_corpus_records_of_two_books_on_one_id_fail_both_and_are_both_listed(layers, tmp_path):
    _, corpus, creature = layers
    twin = json.loads((corpus / "monsters/one/minion.json").read_text())
    other = dict(twin, **{"game-id": "e" * 32}, corpus=dict(CITATION, book="PZO12016"))
    _layer(corpus, {"monsters/two/minion.json": other})
    alias = {"alias": "e" * 32, "game-id": creature["game-id"]}
    books_dir = tmp_path / "books"
    report, _ = _reconcile(
        layers,
        tmp_path / "out",
        aliases=[alias],
        printings=_two_books(),
        check_in=False,
        book_dir=str(books_dir),
    )
    for book, cid in (("PZO12015", creature["game-id"]), ("PZO12016", "e" * 32)):
        assert any("two corpus records pair with it" in r for r in report["failed"][book])
        record_set = json.loads((books_dir / book / "records.json").read_text())
        assert record_set[cid] == creature["game-id"]


def test_alias_joined_corpus_only_records_are_all_listed_withheld(layers, tmp_path):
    _, corpus, _ = layers
    for gid, rel in (("d" * 32, "monsters/a/1.json"), ("e" * 32, "monsters/b/1.json")):
        _corpus_only(corpus, rel, gid, "PZO12015", "Print Only")
    aliases = [{"alias": a * 32, "game-id": "9" * 32} for a in "de"]
    report, files = _reconcile(layers, tmp_path / "out", aliases=aliases, check_in=False)
    assert {"monsters/a/1.json", "monsters/b/1.json"} <= set(report["withheld"])


def test_every_file_of_a_corpus_record_in_two_files_is_listed_withheld(layers, tmp_path):
    _, corpus, _ = layers
    shutil.copy(corpus / "monsters/one/print_only.json", corpus / "monsters/one/again.json")
    report, files = _reconcile(layers, tmp_path / "out", check_in=False)
    assert {"monsters/one/again.json", "monsters/one/print_only.json"} <= set(report["withheld"])


def test_b9_reads_npc_pages_with_their_own_ids(layers, tmp_path):
    web = tmp_path / "web"
    for kind, aonid, name in (("NPCs", 2750, "Print Only"), ("Monsters", 9999, "Ghost")):
        (web / kind).mkdir(parents=True, exist_ok=True)
        page = f"<title>{name} - {kind} - Archives of Nethys</title>"
        (web / kind / f"{kind}.aspx.ID_{aonid}.html").write_text(page)
    (web / "Monsters" / "Monsters.aspx.ID_2750.html").write_text("<title>Minion - x</title>")
    entries = [
        dict(_PRINT_ONLY, id="u9", reason="not_on_aon"),
        dict(_PRINT_ONLY, id="u8", reason="not_on_aon", creature="Ghost"),
    ]
    report, _ = _reconcile(layers, tmp_path / "out", ledger={"entries": entries}, web_dir=str(web))
    whys = report["failed"]["PZO12015"]
    # NPCs page 2750 has no npcs/ record, though a monster has that aonid
    assert "'Print Only' is not_on_aon, but AoN page 2750 exists" in whys
    assert "'Ghost' is not_on_aon, but AoN page 9999 exists" in whys


@pytest.mark.parametrize(
    "checked_in, aliases",
    [("unmatched", [{"alias": "q" * 32, "game-id": "HAZARD"}]), ("HAZARD", [])],
)
def test_a_failed_book_withholds_its_checked_in_twins(layers, tmp_path, checked_in, aliases):
    aon, corpus, _ = layers
    hazard = json.loads((aon / "hazards/one/cave-in.json").read_text())["game-id"]
    _reconcile(layers, tmp_path / "a")  # checks in the reviewed book
    path = corpus / "reconcile" / "PZO12015" / "records.json"
    record_set = json.loads(path.read_text())
    record_set["q" * 32] = hazard if checked_in == "HAZARD" else checked_in
    path.write_text(json.dumps(record_set))
    aliases = [dict(a, **{"game-id": hazard}) for a in aliases]
    first = {"entries": [_spare("PZO10000")]}  # fails before PZO12015 does
    report, files = _reconcile(
        layers, tmp_path / "b", aliases=aliases, check_in=False, ledger=first
    )
    assert list(report["failed"]) == [
        "PZO10000",
        "PZO12015",
    ]  # PZO12015's set lists a record it lacks
    assert "hazards/one/cave-in.json" in report["withheld"]


def test_a_new_book_without_rulings_fails_until_reviewed(layers, tmp_path):
    _, corpus, _ = layers
    _reconcile(layers, tmp_path / "a")  # PZO12015 is reviewed
    entry = _other_book_record(corpus)
    report, files = _reconcile(
        layers,
        tmp_path / "b",
        ledger={"entries": [entry]},
        printings=_two_books(),
        check_in=False,
    )
    assert list(report["failed"]) == ["PZO12016"]
    assert (
        "no checked-in record set: review and check in this run's" in report["failed"]["PZO12016"]
    )
    assert "monsters/two/other_book.json" not in files


def test_the_report_and_book_files_are_in_a_fixed_order(layers, tmp_path):
    _, corpus, _ = layers
    entry = _other_book_record(corpus)
    _corpus_only(corpus, "monsters/two/zz.json", "0" * 32, "PZO12016", "Zz")
    second = dict(_spare("PZO12016", "spare2"), **{"game-id": "g2"})
    ledger = {"entries": [entry, _spare("PZO12015"), second]}
    books_dir = tmp_path / "books"
    report, _ = _reconcile(
        layers,
        tmp_path / "out",
        ledger=ledger,
        printings=_two_books(),
        check_in=False,
        book_dir=str(books_dir),
    )
    assert list(report["failed"]) == ["PZO12015", "PZO12016"]
    assert report["withheld"] == sorted(set(report["withheld"])) and len(report["withheld"]) > 2
    record_set = (books_dir / "PZO12016" / "records.json").read_text()
    assert list(json.loads(record_set)) == ["0" * 32, "f" * 32]
    assert record_set == json.dumps(json.loads(record_set), indent=1, ensure_ascii=False)
    tuples = json.loads((books_dir / "PZO12015" / "report.json").read_text())
    assert tuples == sorted(tuples, key=json.dumps)


# --- round 2: output order ---


def test_a_written_record_set_is_in_corpus_id_order(layers, tmp_path):
    aon, corpus, _ = layers
    _reconcile(layers, tmp_path / "first")
    kw = {"printings": _printings(_ERRATA), "ledger": {"entries": [_PRINT_ONLY]}, "aliases": []}
    run = reconcile.plan_layers(str(aon), str(corpus), **kw)
    [(book, rs)] = run.record_sets.items()
    run.record_sets[book] = dict(sorted({**rs, "\u00e9": "x"}.items(), reverse=True))
    assert len(rs) > 1
    run.rows = collections.defaultdict(list, {"Z": [{"of": "Z"}], "A": [{"of": "A"}]})
    report = reconcile.write_layers(run, str(tmp_path / "out"), str(tmp_path / "b"))
    raw = (tmp_path / "b" / book / "records.json").read_text(encoding="utf-8")
    assert list(json.loads(raw)) == sorted([*rs, "\u00e9"]) and '"\u00e9"' in raw
    assert report["rows"] == [{"of": "A"}, {"of": "Z"}]


class _BackwardsSet(set):
    def __iter__(self):
        return iter(sorted(set.__iter__(self), reverse=True))


def test_rulings_applied_to_another_book_s_record_fail_in_id_order(layers, tmp_path, monkeypatch):
    def one(gid, *args):
        return None, [], _BackwardsSet({"r1", "r2"}), [], [], ({}, {})

    monkeypatch.setattr(reconcile, "_reconcile_one", one)
    ledger = {"entries": [_spare("PZO12016", "r1"), dict(_spare("PZO12016", "r2"), path="p2")]}
    report, _ = _reconcile(
        layers, tmp_path / "out", ledger=ledger, check_in=False, printings=_two_books()
    )
    applied = [w.split()[1] for w in report["failed"]["PZO12015"] if "applied to" in w]
    assert applied == ["r1", "r2"]


@pytest.mark.parametrize(
    "rels",
    [
        ("monsters/one/aa.json", "monsters/one/bb.json"),
        ("monsters/aa/x.json", "monsters/bb/x.json"),
    ],
)
def test_a_game_id_in_two_files_is_summarised_from_the_first_in_path_order(
    layers, tmp_path, monkeypatch, rels
):
    _, corpus, _ = layers
    for rel, name in zip(rels, ("Aa", "Bb"), strict=True):
        _corpus_only(corpus, rel, "e" * 32, "PZO12015", name)
    walk = os.walk

    def backwards(root, **kw):
        for dirpath, dirs, files in walk(root, **kw):
            dirs.sort(reverse=True)
            files.sort(reverse=True)
            yield dirpath, dirs, files

    monkeypatch.setattr(reconcile.os, "walk", backwards)
    report, _ = _reconcile(layers, tmp_path / "out", check_in=False)
    twin = [w for w in report["failed"]["PZO12015"] if "no AoN twin" in w]
    assert twin == [f"{'e' * 32} 'Aa': no AoN twin and no identity.unmatched entry"]


def test_b9_reads_only_the_page_types_of_the_book_s_own_records(monkeypatch):
    read = []
    monkeypatch.setattr(books, "missing_pages", lambda web, kind, ids: read.append(kind) or {})
    run = types.SimpleNamespace(
        unmatched=[{"book": b, "reason": "not_on_aon", "creature": "X"} for b in "HM"],
        corpus_meta={"h": {"type": "hazards", "book": "H"}, "m": {"type": "monsters", "book": "M"}},
        aon_meta={},
    )
    for book in "HM":
        reconcile._Run.pages(run, book, "web")
    assert read == ["hazards", "monsters", "npcs"]


def test_a_corpus_record_in_two_books_files_fails_both_books(layers, tmp_path):
    _, corpus, _ = layers
    _corpus_only(corpus, "monsters/two/aa.json", "e" * 32, "PZO12015", "Aa")
    _corpus_only(corpus, "monsters/two/bb.json", "e" * 32, "PZO12016", "Bb")
    report, files = _reconcile(layers, tmp_path / "out", check_in=False, printings=_two_books())
    two = f"{'e' * 32}: corpus record in two files"
    assert all(
        any(w.startswith(two) for w in report["failed"][b]) for b in ("PZO12015", "PZO12016")
    )
    assert "monsters/two/bb.json" not in files


# --- round 3 ---


@pytest.mark.parametrize(
    "key, value",
    [
        ("book", ""),
        ("book", "../x"),
        ("game-id", ["g"]),
        ("game-id", ""),
        ("path", []),
        ("path", ""),
    ],
)
def test_a_ruling_whose_book_game_id_or_path_is_not_a_name_is_a_bad_input(key, value):
    with pytest.raises(BadInput, match="is not a name"):
        rulings_from({"entries": [dict(_spare("PZO12015"), **{key: value})]})


def test_b9_passes_a_not_on_aon_name_whose_page_is_parsed(layers, tmp_path):
    _, _, creature = layers
    web = tmp_path / "web"
    for kind in ("Monsters", "NPCs"):
        (web / kind).mkdir(parents=True)
    page = web / "Monsters" / f"Monsters.aspx.ID_{creature['aonid']}.html"
    page.write_text(f"<title>{creature['name']} - Monsters</title>")
    entry = dict(_PRINT_ONLY, id="u9", reason="not_on_aon", creature=creature["name"])
    report, _ = _reconcile(layers, tmp_path / "out", ledger={"entries": [entry]}, web_dir=str(web))
    assert not any("AoN page" in w for w in report["failed"].get("PZO12015", []))


def test_an_unreadable_record_file_is_a_bad_input(layers, tmp_path):
    _, corpus, _ = layers
    locked = corpus / "monsters/one/print_only.json"
    locked.chmod(0)
    try:
        with pytest.raises(BadInput, match="print_only.json: not a record"):
            _reconcile(layers, tmp_path / "out", check_in=False)
    finally:
        locked.chmod(0o600)


def test_an_unreadable_checked_in_file_is_a_bad_input(layers, tmp_path):
    _, corpus, _ = layers
    _reconcile(layers, tmp_path / "a")  # checks in the reviewed book
    locked = corpus / "reconcile/PZO12015/records.json"
    locked.chmod(0)
    try:
        with pytest.raises(BadInput, match="reconcile/PZO12015"):
            _reconcile(layers, tmp_path / "b", check_in=False)
    finally:
        locked.chmod(0o600)


def test_a_pair_s_file_name_alone_decides_renamed(layers, tmp_path):
    _, corpus, _ = layers
    (corpus / "monsters/three").mkdir()
    (corpus / "monsters/one/minion.json").rename(corpus / "monsters/three/minion.json")
    report, _ = _reconcile(layers, tmp_path / "out")
    assert report["renamed"] == []


def test_a_failed_pair_is_not_listed_renamed(layers, tmp_path):
    _, corpus, _ = layers
    (corpus / "monsters/one/minion.json").rename(corpus / "monsters/one/phantasmal.json")
    printings = _printings(_ERRATA, source="player_core")
    printings["PZO1"] = printings.pop("PZO12015")  # the pair's book is not in printings.tsv
    report, _ = _reconcile(layers, tmp_path / "out", check_in=False, printings=printings)
    assert any("is not in printings.tsv" in w for w in report["failed"]["PZO12015"])
    assert report["renamed"] == []


def _under_a_file(tmp_path):
    (tmp_path / "f").write_text("")
    return tmp_path / "out", tmp_path / "f" / "books"


@pytest.mark.parametrize(
    "paths_of",
    [
        lambda t: (_out_a_file(t), t / "books"),
        lambda t: (
            (t / "out").mkdir() or (t / "out" / "x").write_text("") or t / "out",
            t / "books",
        ),
        lambda t: (_read_only(t / "locked") / "out", t / "books"),
        _under_a_file,
        lambda t: (_under_a_file(t)[1], t / "books"),
    ],
)
def test_an_output_path_it_can_t_write_leaves_no_report_or_book_reports(
    bin_layers, tmp_path, monkeypatch, paths_of
):
    before, after = bin_layers
    out, book_reports = paths_of(tmp_path)
    try:
        assert _bin(monkeypatch, *before, out, *after[:-1], book_reports) == 2
    finally:
        if (tmp_path / "locked").is_dir():
            (tmp_path / "locked").chmod(0o700)
    assert not (tmp_path / "r.json").exists() and not book_reports.exists()
    assert not out.is_dir() or out.name != "out" or os.listdir(out) in ([], ["x"])


def test_the_bin_script_needs_book_reports(bin_layers, tmp_path, monkeypatch, capsys):
    before, after = bin_layers
    assert _bin(monkeypatch, *before, tmp_path / "out", *after[:-2]) == 2
    assert "--book-reports" in capsys.readouterr().err


def test_a_passing_run_replaces_the_last_report(bin_layers, tmp_path, monkeypatch):
    before, after = bin_layers
    (tmp_path / "r.json").write_text('{"the last run": 1}')
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 0
    assert json.loads((tmp_path / "r.json").read_text())["failed"] == {}


def test_the_bin_script_names_every_failed_book_in_order(bin_layers, tmp_path, monkeypatch, capsys):
    before, after = bin_layers
    ledger = json.loads(Path(after[5]).read_text())
    ledger["entries"] += [_spare("PZO10002", "s2"), dict(_spare("PZO10001", "s1"), path="p1")]
    Path(after[5]).write_text(json.dumps(ledger))
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 1
    failed = [
        line.split("\t")[1]
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("FAILED")
    ]
    assert sorted(set(failed)) == ["PZO10001", "PZO10002"] and failed == sorted(failed)


def test_a_name_the_report_can_t_encode_is_a_failed_write(
    bin_layers, tmp_path, monkeypatch, capsys
):
    before, after = bin_layers
    _edit(before[1], "monsters/one/minion.json", lambda r: r.update(name="Odd\ud800"))  # a row
    assert _bin(monkeypatch, *before, tmp_path / "out", *after) == 3
    assert capsys.readouterr().out.startswith("WRITE FAILED\t")


# --- the Feybound patterns: "As X.", AoN-only links, knowledge, family, sections ---


@pytest.mark.parametrize("corpus", ["As bogey.", "As asterid.", "As summer hora queen."])
def test_as_creature_text_classes_a_whole_as_x_text_against_aon_s_text(corpus):
    row = {"path": "ability.text", "aon": "The bogey springs out.", "corpus": corpus}
    assert as_creature_text(row) == "real_difference"


@pytest.mark.parametrize(
    "row",
    [
        {"path": "ability.text", "aon": "The bogey springs.", "corpus": "As bogey, but DC 29."},
        {"path": "ability.text", "aon": "The bogey springs.", "corpus": "As bogey. It bites."},
        {"path": "ability.text", "aon": "The bogey springs.", "corpus": "It acts as bogey."},
        {"path": "ability.text", "aon": "The bogey springs.", "corpus": "As long as it hides."},
        {"path": "ability.text", "aon": "The bogey springs.", "corpus": "As bogey but DC 29."},
        {"path": "ability.text", "aon": "The bogey springs.", "corpus": "As bogey, DC 29."},
        {"path": "ability.text", "aon": "The bogey springs.", "corpus": "As the bogey moves."},
        {
            "path": "ability.text",
            "aon": "The dragon breathes.",
            "corpus": "As young forest dragon except 40 temporary Hit Points.",
        },
        {"path": "ability.text", "aon": "The bogey springs.", "corpus": "As bogey with DC 29."},
        {"path": "ability.text", "aon": None, "corpus": "As bogey."},
        {"path": "ability.text", "aon": "  ", "corpus": "As bogey."},
        {"path": "ability.effect", "aon": "The bogey springs.", "corpus": "As bogey."},
        {"path": "ability.context", "aon": "The bogey springs.", "corpus": "As bogey."},
    ],
)
def test_as_creature_text_leaves_other_rows_alone(row):
    assert as_creature_text(row) is None


def test_the_feybound_patterns_are_registered():
    new = (as_creature_text, aon_only_links, recall_knowledge, family_unconverted)
    assert all(pat in PATTERNS for pat in (*new, sections_unconverted))


def test_an_as_x_text_takes_aon_and_its_aon_only_parts_follow():
    aon = {"name": "Surprise Attack", "text": "The bogey springs out.", "effect": "Off-guard."}
    corpus = {"name": "Surprise Attack", "text": "As bogey."}
    _, rows, _, _ = _run(*_pair(ability=(aon, corpus)), patterns=PATTERNS)
    text = rows["ability.text"]
    assert (text["class"], text["chosen"], text["rule"]) == ("real_difference", "aon", 4)
    assert rows["ability.effect"]["class"] == "real_difference"


def test_an_as_x_text_where_aon_has_no_text_stays_unknown():
    _, rows, _, _ = _run(
        *_pair(ability=({"name": "D", "effect": "E."}, {"name": "D", "text": "As bogey."})),
        patterns=PATTERNS,
    )
    assert rows["ability.text"]["class"] == "unknown"
    assert rows["ability.effect"]["class"] == "unknown"


@pytest.mark.parametrize("corpus", [None, []])
def test_aon_only_links_classes_links_the_corpus_lacks(corpus):
    row = {"path": "ability.links", "aon": [["slowed", ["Conditions", 92]]], "corpus": corpus}
    assert aon_only_links(row) == "real_difference"


@pytest.mark.parametrize(
    "row",
    [
        {"path": "ability.links", "aon": [["a", ["C", 1]]], "corpus": [["b", ["C", 2]]]},
        {"path": "ability.links", "aon": [], "corpus": None},
        {"path": "ability.links", "aon": None, "corpus": [["b", ["C", 2]]]},
        {"path": "ability.linked", "aon": [["a", ["C", 1]]], "corpus": None},
        {"path": "ability.text", "aon": "a", "corpus": None},
    ],
)
def test_aon_only_links_leaves_other_rows_alone(row):
    assert aon_only_links(row) is None


def test_aon_only_links_with_an_agreeing_text_take_the_pattern():
    links, rows, _, _ = _links_run(
        _gaze("slowed", [_link("slowed", 92)]), _gaze("slowed", []), patterns=PATTERNS
    )
    assert rows["ability.links"]["class"] == "real_difference"
    assert rows["ability.links"]["chosen"] == "aon" and links == [_link("slowed", 92)]


def test_aon_only_links_with_a_text_row_follow_the_text_not_the_pattern():
    _, rows, _, _ = _links_run(
        _gaze("It is slowed.", [_link("slowed", 92)]), _gaze("It is stuck.", []), patterns=PATTERNS
    )
    assert rows["ability.text"]["class"] == "unknown"
    assert rows["ability.links"]["class"] == "unknown"


def test_links_on_both_sides_that_differ_stay_unknown():
    _, rows, _, _ = _links_run(
        _gaze("slowed", [_link("slowed", 92)]),
        _gaze("slowed", [_link("slowed", 93)]),
        patterns=PATTERNS,
    )
    assert rows["ability.links"]["class"] == "unknown"


_KNOW = [{"dc": 16, "name": "Fey", "subtype": "knowledge", "type": "stat_block_section"}]
_FAM = {"name": "Sprite", "subtype": "creature_type", "type": "stat_block_section"}
_SEC = [{"name": "Kaztili", "text": "Lore.", "type": "section"}]


@pytest.mark.parametrize(
    "pattern, path, aon, cls",
    [
        (recall_knowledge, "stat_block.creature_type.knowledge", _KNOW, "real_difference"),
        (family_unconverted, "stat_block.creature_type.family", _FAM, "converter_bug"),
        (sections_unconverted, "sections", _SEC, "converter_bug"),
    ],
)
@pytest.mark.parametrize("corpus", [None, []])
def test_aon_only_knowledge_family_and_sections_are_classed(pattern, path, aon, cls, corpus):
    assert pattern({"path": path, "aon": aon, "corpus": corpus}) == cls
    assert pattern({"path": path, "aon": aon, "corpus": aon}) is None
    assert pattern({"path": path, "aon": None, "corpus": corpus}) is None
    assert pattern({"path": "x." + path, "aon": aon, "corpus": corpus}) is None
    assert pattern({"path": path + "s", "aon": aon, "corpus": corpus}) is None


def test_an_unconverted_family_keeps_aon_s_by_rule_2():
    aon, corpus = _pair(stat_block=({"creature_type": {"family": _FAM}}, {"creature_type": {}}))
    record, rows, _, _ = _run(aon, corpus, patterns=PATTERNS)
    row = rows["stat_block.creature_type.family"]
    assert (row["class"], row["chosen"], row["rule"]) == ("converter_bug", "aon", 2)
    assert record["stat_block"]["creature_type"]["family"] == _FAM


def test_sections_the_corpus_has_some_of_pair_element_by_element():
    aon, corpus = _pair(sections=(_SEC + [{"name": "B", "text": "x", "type": "section"}], _SEC))
    _, rows, _, _ = _run(aon, corpus, patterns=PATTERNS)
    assert "sections" not in rows and rows["sections[B]"]["class"] == "unknown"
