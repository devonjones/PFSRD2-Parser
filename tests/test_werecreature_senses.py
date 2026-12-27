"""A werecreature gains the printed senses sentence (PFSRD2-Parser-i48u.12)."""

import pytest

from pfsrd2.monster_family import _ANIMAL_SENSES, _animal_senses_pass


def _family(*texts, name="Werecreature"):
    return {
        "name": name,
        "changes": [{"text": t, "change_category": "senses"} for t in texts],
    }


SENTENCE = f"**Senses** {_ANIMAL_SENSES}"


def test_the_sentence_lands_among_the_senses():
    mf = _family("- Increase AC by 1.", SENTENCE)
    _animal_senses_pass(mf)
    other, senses = mf["changes"]
    assert "effects" not in other
    assert senses["effects"] == [
        {
            "target": "$.senses.special_senses",
            "operation": "add_items",
            "item": {
                "type": "stat_block_section",
                "subtype": "ability",
                "name": "Senses",
                "ability_type": "ability",
                "ability_category": "special_sense",
                "text": "The werecreature gains all the senses of the animal.",
            },
        }
    ]


@pytest.mark.parametrize(
    "mf, count",
    [
        (_family("**Senses** The werecreature gains some senses of the animal."), 0),
        (_family(), 0),
        (_family(SENTENCE, SENTENCE), 2),
        (_family(SENTENCE, name="Ghoul"), 1),
    ],
)
def test_new_wording_or_another_family_fails(mf, count):
    with pytest.raises(AssertionError, match=f"{mf['name']}: {count} animal senses"):
        _animal_senses_pass(mf)


def test_a_sentence_that_already_has_effects_fails():
    mf = _family(SENTENCE)
    mf["changes"][0]["effects"] = [{"operation": "no_op"}]
    with pytest.raises(AssertionError, match="already has effects"):
        _animal_senses_pass(mf)


def test_another_family_is_left_alone():
    mf = _family("- Increase AC by 1.", name="Ghoul")
    _animal_senses_pass(mf)
    assert "effects" not in mf["changes"][0]
    _animal_senses_pass({"name": "Dragon"})
