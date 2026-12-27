"""A family's HP column is applied by a printed step, except the strigoi's."""

import pytest

from pfsrd2.enrichment.change_extractor import applies_table_hp
from pfsrd2.monster_family import _FEWER_HP, _uncited_hp_column_pass

REASON = f"- The strigoi gains fast healing based on the table below. {_FEWER_HP}"


def _family(name, *texts, column="hp_decrease"):
    return {
        "name": name,
        "adjustments": [
            {"starting_level": "8-14", column: "-40", "fast_healing/resistance": "10"},
            {"starting_level": "15+", column: "-60", "fast_healing/resistance": "15"},
        ],
        "changes": [{"text": t, "effects": [{"target": "kept"}]} for t in texts],
    }


@pytest.mark.parametrize(
    "text",
    [
        "- Reduce HP by the amount listed on the table.",
        "<li>Reduce its HP by the amount listed on the table.</li>",
        "- Reduce the creature's HP by the amount listed on the table.",
        "- Reduce its Hit Points by the amount listed on the table (to a minimum of 2 HP per level).",
        "- Increase its Hit Points as shown on the table below.",
        "- They gain weakness to holy damage and more HP (see below).",
    ],
)
def test_a_printed_step_applies_the_column(text):
    assert applies_table_hp(text)
    mf = _family("Vampire", text)
    _uncited_hp_column_pass(mf)
    assert mf["changes"][0]["effects"] == [{"target": "kept"}]


@pytest.mark.parametrize(
    "text",
    [
        "- Increase its HP by 10.",
        "These abilities are why you reduce its Hit Points as the table shows.",
    ],
)
def test_other_wording_does_not_apply_the_column(text):
    assert not applies_table_hp(text)


def test_the_strigoi_loses_the_hp_of_its_column():
    mf = _family("Vampire, Strigoi", "- Increase AC by 1.", REASON)
    _uncited_hp_column_pass(mf)
    assert mf["changes"][0]["effects"] == [{"target": "kept"}]
    kept, *added = mf["changes"][1]["effects"]
    assert kept == {"target": "kept"}
    assert added == [
        {
            "conditional": "$.creature_type.level >= 8 && $.creature_type.level <= 14",
            "target": "$.defense.hitpoints[*].hp",
            "operation": "adjustment",
            "value": -40,
        },
        {
            "conditional": "$.creature_type.level >= 15",
            "target": "$.defense.hitpoints[*].hp",
            "operation": "adjustment",
            "value": -60,
        },
    ]


@pytest.mark.parametrize(
    "column", ["hp_decrease", "hp_increase", "hit_points", "hit_point_decrease"]
)
def test_another_family_with_an_uncited_column_fails(column):
    with pytest.raises(AssertionError, match="HP column without a step: True"):
        _uncited_hp_column_pass(_family("Vampire", REASON, column=column))


def test_a_strigoi_page_that_cites_its_column_fails():
    """A new step on the page would lower HP twice."""
    step = "- Reduce its HP by the amount listed on the table."
    with pytest.raises(AssertionError, match="HP column without a step: False"):
        _uncited_hp_column_pass(_family("Vampire, Strigoi", step, REASON))


@pytest.mark.parametrize("column", ["resistance", "hp_increase"])
def test_a_strigoi_page_without_the_decrease_column_fails(column):
    with pytest.raises(AssertionError, match="Vampire, Strigoi"):
        _uncited_hp_column_pass(_family("Vampire, Strigoi", REASON, column=column))


def test_a_strigoi_row_without_the_decrease_fails():
    mf = _family("Vampire, Strigoi", REASON)
    del mf["adjustments"][1]["hp_decrease"]
    with pytest.raises(AssertionError, match="no HP Decrease column"):
        _uncited_hp_column_pass(mf)


def test_a_strigoi_cell_that_is_no_number_fails():
    mf = _family("Vampire, Strigoi", REASON)
    mf["adjustments"][1]["hp_decrease"] = "—"
    with pytest.raises(AssertionError, match="unreadable HP Decrease cell"):
        _uncited_hp_column_pass(mf)


def test_a_reason_sentence_without_effects_gets_them():
    mf = _family("Vampire, Strigoi", REASON)
    del mf["changes"][0]["effects"]
    _uncited_hp_column_pass(mf)
    assert [e["value"] for e in mf["changes"][0]["effects"]] == [-40, -60]


@pytest.mark.parametrize("texts", [[], [REASON, REASON]])
def test_a_strigoi_page_needs_one_reason_sentence(texts):
    with pytest.raises(AssertionError, match=f"{len(texts)} sentences"):
        _uncited_hp_column_pass(_family("Vampire, Strigoi", *texts))


def test_a_family_without_an_hp_column_is_left_alone():
    _uncited_hp_column_pass({"name": "Ghoul"})
    mf = _family("Lich", "- Increase AC by 1.", column="resistance")
    _uncited_hp_column_pass(mf)
    assert mf["changes"][0]["effects"] == [{"target": "kept"}]
