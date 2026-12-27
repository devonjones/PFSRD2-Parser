"""Tests for pfsrd2/qa/spell_slots.py: every held spell resolves to a parsed spell."""

from pfsrd2.qa import spell_slots


def _check(monkeypatch, *held):
    spells = [{"name": "Warrior\u2019s Regret", "aonid": 1030}, {"name": "Fear", "aonid": 110}]
    monkeypatch.setattr(spell_slots, "load_json_dir", lambda _name: spells)
    block = {"holder": "staff", "entries": [{"rank": 1, "spells": list(held)}]}
    holder = {"name": "Staff", "stat_block": {"spell_slots": block}}
    return spell_slots.check_spells_resolve([holder], *spell_slots.load_spell_index())


def test_a_name_resolves_whatever_its_case_and_apostrophe(monkeypatch):
    held = [{"name": "warrior's regret", "aonid": 1030}, {"name": "warrior\u2019s regret"}]
    assert _check(monkeypatch, *held) == ([], 2)


def test_an_unknown_name_or_aonid_is_a_problem(monkeypatch):
    problems, checked = _check(monkeypatch, {"name": "feer"}, {"name": "fear", "aonid": 9})
    assert checked == 2
    assert ["no parsed spell named" in problems[0], "unknown aonid 9" in problems[1]] == [
        True,
        True,
    ]
