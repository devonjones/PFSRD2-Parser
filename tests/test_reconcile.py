"""reconcile: the value rules, links and the record shape (the superrepo's
docs/source-layers.md, sections 2 and 3; pfsrd2-l6kg.1 items 11-14, 17, 18)."""

import copy
import json
import os
from pathlib import Path

import pytest

from pfsrd2.reconcile import aon_newer, reconcile_layers, reconcile_pair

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


def _run(aon, corpus, **kw):
    record, rows, used, problems, dropped = reconcile_pair(aon, corpus, **kw)
    return record, {r["path"]: r for r in rows}, problems, dropped


def _ruling(path, aon, corpus, chosen, cls="real_difference", rid="r1"):
    return {
        ("g1", path): {
            "id": rid,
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


def test_rule_4_is_a_closed_list():
    _, rows, _, _ = _run(*_pair(text=("The wolf howls.", "As kikimora, but 10 HP.")))
    assert rows["text"]["rule"] == 6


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


@pytest.mark.parametrize("form", ["unknown: no PDF date", "", "AoN lists no errata."])
def test_an_unaccepted_errata_form_raises(form):
    with pytest.raises(ValueError):
        aon_newer(form)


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
    from pfsrd2.reconcile import PATTERNS

    record, rows, _, _ = _run(
        *_pair(actions=(_abilities("Gaze"), _abilities("Gaze", "Critical Success"))),
        patterns=PATTERNS,
    )
    row = rows["actions[Critical Success]"]
    assert (row["class"], row["chosen"], row["rule"]) == ("converter_bug", "aon", 2)
    assert [a["name"] for a in record["actions"]] == ["Gaze"]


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


def test_links_ruling_wins_over_the_text_row_and_does_not_merge():
    rul = _ruling("ability.links", [["slowed", ["Conditions", 92]]], [], "corpus", rid="L")
    rul.update(_ruling("ability.text", "slowed AoN", "slowed print", "aon", rid="T"))
    links, rows, problems, _ = _links_run(
        _gaze("slowed AoN", [_link("slowed", 92)]), _gaze("slowed print", []), rulings=rul
    )
    assert problems == [] and links == []
    assert rows["ability.links"]["ruling"] == "L"


def test_links_copy_a_text_row_choosing_aon_and_publish_aons_list_alone():
    links, rows, _, _ = _links_run(
        _gaze("slowed, AoN", [_link("slowed", 92)]),
        _gaze("slowed, print", [_link("slowed", 92), _link("off-guard", 58)]),
        aon_is_newer=True,
    )
    assert rows["ability.links"]["chosen"] == "aon" and links == [_link("slowed", 92)]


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


def test_one_links_array_over_several_text_fields_follows_any_corpus_choice():
    aon = {"name": "Gaze", "text": "A", "effect": "slowed", "links": [_link("slowed", 92)]}
    corpus = {"name": "Gaze", "text": "B", "effect": "slowed!", "links": []}
    rul = _ruling("ability.text", "A", "B", "aon", rid="T")
    links, rows, _, _ = _links_run(aon, corpus, rulings=rul)
    assert rows["ability.links"]["chosen"] == "corpus" and rows["ability.links"]["ruling"] is None
    assert links == [_link("slowed", 92)]  # carried: effect is print's, and names it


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


def test_only_creatures_and_hazards_pair():
    aon, corpus = _pair()
    aon["type"] = corpus["type"] = "spell"
    with pytest.raises(ValueError):
        reconcile_pair(aon, corpus)


# --- layers ---

_ERRATA = {"PZO12015": "AoN lists no errata"}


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
        },
    )
    corpus = _layer(
        tmp_path / "corpus",
        {"monsters/one/minion.json": twin, "monsters/one/print_only.json": lone},
    )
    return aon, corpus, creature


def _reconcile(layers, out, aliases=(), ledger=None):
    aon, corpus, _ = layers
    report = reconcile_layers(
        str(aon), str(corpus), str(out), _ERRATA, ledger or {"entries": []}, list(aliases)
    )
    files = {
        os.path.relpath(os.path.join(d, f), out): open(os.path.join(d, f), "rb").read()
        for d, _, fs in os.walk(out)
        for f in fs
    }
    return report, files


def test_one_sided_records_pass_through_byte_for_byte(layers, tmp_path):
    aon, corpus, _ = layers
    report, files = _reconcile(layers, tmp_path / "out")
    assert report["problems"] == []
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
    assert report["problems"] == [["spare", "unused ruling"]]


def test_a_pair_from_a_book_with_an_unaccepted_errata_form_is_a_problem(layers, tmp_path):
    aon, corpus, creature = layers
    report = reconcile_layers(
        str(aon),
        str(corpus),
        str(tmp_path / "out"),
        {"PZO12015": "unknown: no PDF date"},
        {"entries": []},
        [],
    )
    [(gid, why)] = report["problems"]
    assert gid == creature["game-id"] and "pdf_vs_aon_errata form not accepted" in why
    assert not (tmp_path / "out" / "monsters" / "one" / "minion.json").exists()


def _bin(tmp_path, monkeypatch, *args):
    import runpy
    import sys

    script = os.path.join(os.path.dirname(__file__), "..", "bin", "pf2_reconcile")
    monkeypatch.setattr(sys, "argv", [script, *map(str, args)])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(script, run_name="__main__")
    return done.value.code


def test_the_bin_script_writes_the_tree_and_report(layers, tmp_path, monkeypatch, capsys):
    aon, corpus, _ = layers
    (aon / "game_id_aliases.json").write_text("[]")
    tsv = tmp_path / "printings.tsv"
    tsv.write_text("code\tpdf_vs_aon_errata\nPZO12015\tAoN lists no errata\n")
    ledger = tmp_path / "ledger.json"
    ledger.write_text('{"entries": []}')
    report = tmp_path / "report.json"
    out = tmp_path / "out"
    args = (aon, corpus, out, "--printings", tsv, "--report", report, "--ledger", ledger)
    assert _bin(tmp_path, monkeypatch, *args) == 0
    assert json.loads(report.read_text())["problems"] == []
    assert (out / "monsters" / "two" / "minion.json").exists()
    assert _bin(tmp_path, monkeypatch, *args) == 2  # out is no longer empty
    ledger.write_text(json.dumps({"entries": [next(iter(_ruling("x", 1, 2, "aon").values()))]}))
    assert _bin(tmp_path, monkeypatch, aon, corpus, tmp_path / "o2", *args[3:]) == 1
    assert "PROBLEM\tr1\tunused ruling" in capsys.readouterr().out
