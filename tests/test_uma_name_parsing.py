"""Stat-line abilities keep the bare UMA name, so the UMA lookup by name finds
them (PFSRD2-Parser-xr73): parameters go to range/value, never into the name."""

import pytest

from pfsrd2.creatures import _split_hp_specials, process_hp, process_languages
from universal.utils import is_one_paren_group, parens_balanced, parse_section_value

# anchors as the parser sees them, after href_filter
A = '<a aonid="{}" game-obj="MonsterAbilities">{}</a>'


def _names(hp):
    return [(a["name"], a.get("value")) for a in hp["automatic_abilities"]]


def test_hp_healing_in_parens_then_regeneration():
    # Necrohulk Flailer (2364): the text both starts with ( and ends with )
    text = f" 295 ({A.format(42, 'negative healing')}), regeneration 15 (deactivated by acid); "
    hp = process_hp(("HP", text, None, None), "hitpoints")
    assert hp["hp"] == 295
    names = _names(hp)
    assert names[0] == ("negative healing", None)
    assert names[1] == ("regeneration", 15)
    assert hp["automatic_abilities"][1]["modifiers"][0]["name"] == "deactivated by acid"


def test_hp_segments_then_regeneration():
    text = " 270 (4 segments), regeneration 30 (deactivated by fire); "
    hp = process_hp(("HP", text, None, None), "hitpoints")
    assert hp["segments"] == 4
    assert _names(hp) == [("regeneration", 30)]


def test_hp_single_wrapped_group_still_unwraps():
    hp = process_hp(("HP", f" 30 ({A.format(83, 'void healing')})", None, None), "hitpoints")
    assert _names(hp) == [("void healing", None)]


def test_hp_wrapped_group_with_nested_parens():
    # Zinogyvaz (2129): the one wrapping group holds a nested (as vampire)
    text = (
        f" 240 (coffin restoration (as vampire), {A.format(15, 'fast healing 20')}, "
        f"{A.format(42, 'negative healing')});"
    )
    hp = process_hp(("HP", text, None, None), "hitpoints")
    assert _names(hp) == [
        ("coffin restoration", None),
        ("fast healing", 20),
        ("negative healing", None),
    ]
    assert hp["automatic_abilities"][0]["modifiers"][0]["name"] == "as vampire"


def test_is_one_paren_group():
    assert is_one_paren_group("(a (b), c)")
    assert not is_one_paren_group("(a), b (c)")
    assert not is_one_paren_group("a (b)")
    assert not is_one_paren_group("(a")
    assert not is_one_paren_group("(a)b")


def test_split_hp_specials_fails_on_an_empty_part():
    with pytest.raises(AssertionError):
        _split_hp_specials("regeneration 5,, fast healing 2")
    with pytest.raises(AssertionError):
        _split_hp_specials("(void healing, )")
    assert _split_hp_specials("") == []


def test_parse_section_value_strips_the_name():
    assert parse_section_value({"name": "regeneration absolute  25"}, "name") == {
        "name": "regeneration absolute",
        "value": 25,
    }


def _comm(text):
    return process_languages(("Languages", text, None, None))["communication_abilities"]


def test_linked_telepathy_keeps_its_range():
    (ab,) = _comm(f"Common; {A.format(79, 'telepathy')} 100 feet")
    assert ab["name"] == "telepathy"
    assert (ab["range"]["range"], ab["range"]["unit"]) == (100, "feet")
    assert ab["links"][0]["aonid"] == 79


def test_telepathy_leading_the_language_list_is_a_communication_ability():
    # Brainchild (4286): no spoken language, so no ";" before the telepathy
    langs = process_languages(
        ("Languages", f"{A.format(79, 'telepathy')} 100 feet, universal language", None, None)
    )
    assert [l["name"] for l in langs["languages"]] == ["universal language"]
    (ab,) = langs["communication_abilities"]
    assert ab["name"] == "telepathy"
    assert (ab["range"]["range"], ab["range"]["unit"]) == (100, "feet")
    # Moonflower (730): the range sits inside the anchor, a modifier follows
    (ab,) = _comm(f"{A.format(37, 'telepathy 1 mile')} (other moonflowers only)")
    assert (ab["name"], ab["range"]["range"], ab["range"]["unit"]) == ("telepathy", 1, "miles")
    assert ab["modifiers"][0]["name"] == "other moonflowers only"


def test_communication_abilities_keep_source_order():
    # Dramofir (1138) has both a leading telepathy and a ";" ability
    text = f"{A.format(79, 'telepathy')} 100 feet; {A.format(85, 'tongues')}"
    langs = process_languages(("Languages", text, None, None))
    assert [a["name"] for a in langs["communication_abilities"]] == ["telepathy", "tongues"]


def test_unlinked_telepathy_range_leaves_the_name():
    (ab,) = _comm("Common; telepathy 300 ft.")
    assert ab["name"] == "telepathy"
    assert (ab["range"]["range"], ab["range"]["unit"]) == (300, "feet")
    (ab,) = _comm("Common; telepathy 1 mile")
    assert (ab["name"], ab["range"]["unit"]) == ("telepathy", "miles")


def test_communication_without_range_is_unchanged():
    (ab,) = _comm(f"Common; {A.format(79, 'telepathy')} (touch)")
    assert ab["name"] == "telepathy" and "range" not in ab
    assert ab["modifiers"][0]["name"] == "touch"


@pytest.mark.parametrize(
    "text",
    [
        # Okoa / Rukh (NPCs 3888, 3889): a doubled ) used to become an ability named ")"
        "(coffin restoration, fast healing 10, void healing))",
        "(void healing, rejuvenation",
        "regeneration 5) (deactivated by fire",
    ],
)
def test_split_hp_specials_fails_on_unbalanced_parens(text):
    with pytest.raises(AssertionError, match="unbalanced parens in HP text"):
        _split_hp_specials(text)


@pytest.mark.parametrize(
    "text,ok",
    [
        ("(a (b), c)", True),
        ("regeneration 5 (deactivated by fire)", True),
        ("", True),
        ("(a))", False),
        ("(a", False),
        (")(", False),
    ],
)
def test_parens_balanced(text, ok):
    assert parens_balanced(text) is ok
