"""Spell headings, constant ranks and page cites in universal/spells.py (kgyn, ldvw, 20ol)."""

import pytest

from pfsrd2.schema import get_schema
from universal.spells import _parse_spell, is_spell_name, parse_spell_block


def _ranks(text):
    lists = parse_spell_block("Occult Innate Spells", text)["spell_list"]
    return [(x["level_text"], x.get("constant"), x.get("cantrips")) for x in lists]


def test_every_rank_after_constant_is_constant():
    # Green Hag (Monsters 255)
    text = (
        "DC 20, attack +14; <b>2nd</b> <i>invisibility</i> (at will); "
        "<b>Cantrips</b> <b>(2nd)</b> <i>message</i>; <b>Constant</b> <b>(5th)</b> <i>tongues</i>; "
        "<b>(2nd)</b> <i>water breathing</i>; <b>(1st)</b> <i>pass without trace</i>"
    )
    assert _ranks(text) == [
        ("2nd", None, None),
        ("(2nd)", None, True),
        ("(5th)", True, None),
        ("(2nd)", True, None),
        ("(1st)", True, None),
    ]


def test_constant_and_its_rank_in_one_bold():
    text = "DC 20; <b>Constant (5th)</b> <i>tongues</i>; <b>(2nd)</b> <i>water breathing</i>"
    assert _ranks(text) == [("(5th)", True, None), ("(2nd)", True, None)]


def test_a_variant_rank_after_constant_is_constant():
    text = (
        "DC 20; <b>Constant</b> <b>(5th)</b> <i>fly</i>; <b>(2nd, 1st for bosun)</b> <i>haste</i>"
    )
    assert _ranks(text) == [("(5th)", True, None), ("(2nd, 1st for bosun)", True, None)]


@pytest.mark.parametrize(
    "before",
    [
        "",  # Lickweed (Monsters 2381)
        "<b>2nd</b> <i>acid arrow</i>; ",
        "<b>Cantrips</b> <b>(2nd)</b> <i>shield</i>; ",
        "<b>Constant</b> <b>(5th)</b> <i>tongues</i>; <b>3rd</b> <i>haste</i>; ",
    ],
)
def test_a_rank_in_parens_with_no_constant_before_it_is_ordinary(before):
    assert _ranks(f"DC 21; {before}<b>(1st)</b> <i>heal</i>")[-1] == ("(1st)", None, None)


@pytest.mark.parametrize(
    "after", ["<b>4th</b> <i>fly</i>", "<b>Cantrips</b> <b>(4th)</b> <i>shield</i>"]
)
def test_a_rank_with_its_own_form_after_constant_is_not_constant(after):
    assert _ranks(f"DC 21; <b>Constant</b> <b>(5th)</b> <i>tongues</i>; {after}")[-1][1] is None


def _counts(note):
    spell = _parse_spell(f"<i>web</i> ({note})")
    assert spell["name"] == "web"
    return spell.get("count_text"), spell.get("count")


@pytest.mark.parametrize(
    "note",
    [
        "Player Core 2 255",  # Clockwork Mage (Monsters 4296)
        "Pathfinder Secrets of Magic 138",  # Ivarsa (NPCs 1832)
        "Guns & Gears 40",
        "Bestiary 12",
        "Pathfinder Adventure Path #153 67",  # Xulgath Deepmouth (PZO90155)
    ],
)
def test_a_page_cite_alone_leaves_one_plain_spell(note):
    assert _counts(note) == (None, 1)
    assert _counts(note) == (None, _parse_spell("<i>web</i>")["count"])


@pytest.mark.parametrize(
    "note, expected",
    [
        ("2 slots; Player Core 255", ("2 slots", None)),
        ("Player Core 255; at will", ("at will", None)),
        ("x2, Player Core 255", ("x2", 2)),
        (
            "as touch of obedience, Core Rulebook 398, but with a range of 30 feet",
            ("as touch of obedience, but with a range of 30 feet", None),
        ),
    ],
)
def test_a_note_beside_a_page_cite_stays(note, expected):
    assert _counts(note) == expected


@pytest.mark.parametrize(
    "note, count",
    [
        ("x2", 2),
        ("at will", None),
        ("4 slots", None),
        ("4 slots; 1 already used to cast contingency", None),  # Nyrissa (Monsters 2197)
        ("Large only", None),
        ("see Reshape Reality", None),
        ("DC 25", None),
        ("Spell DC 30", None),
        ("Heightened 5", None),
        ("Unregistered Book 40", None),
        ("at will;", None),
        ("see page 40", None),
        ("Bestiary 2 creatures only", None),
    ],
)
def test_other_notes_are_unchanged(note, count):
    assert _counts(note) == (note, count)


def test_empty_parens_after_a_spell_fail():
    with pytest.raises(AssertionError, match="Empty parens"):
        _parse_spell("<i>web</i> ()")


@pytest.mark.parametrize(
    "name",
    [
        "take its courseRituals DC 33",  # Aliriel (Monsters 1962)
        "shieldRituals",  # Bloom Cultist (Monsters 2296)
        "tanglefootSorcerer Bloodline Spells",  # Zalavexus (Monsters 3349)
        "shieldWitch Hexes",
        "shieldAlchemical Formulas",
        "sigilHex Cantrips",  # Kerrdremak (NPCs 2166)
        "3 Focus Points",
        "DC 21",
        "attack +21",
        "1 Focus Point",
    ],
)
def test_a_heading_run_into_a_spell_name_fails(name):
    with pytest.raises(AssertionError, match="heading ran into"):
        _parse_spell(f"<i>{name}</i>")


@pytest.mark.parametrize("note", ["at will Cantrips", "at will Rituals DC 19; infernal pact"])
def test_a_heading_run_into_a_spells_note_fails(note):
    # Primal Warden of Zibik (Monsters 3720); Barbazu Devil, PZOPF1002
    with pytest.raises(AssertionError, match="heading ran into a spell's note"):
        _parse_spell(f"<i>speak with animals</i> ({note})")


@pytest.mark.parametrize("note", ["1 Focus Point", "DC 25", "at will; self only"])
def test_a_spells_own_note_passes(note):
    assert _parse_spell(f"<i>wild shape</i> ({note})")["count_text"] == note


@pytest.mark.parametrize(
    "name", ["Spell Turning", "Ritual Obstruction", "Extend Spell", "Cantripsmith"]
)
def test_a_spell_named_after_a_heading_word_passes(name):
    assert _parse_spell(f"<i>{name}</i>")["name"] == name


def test_witch_hex_cantrips_is_a_spell_entry():
    # Kerrdremak (NPCs 2166)
    assert is_spell_name("Witch Hex Cantrips")
    for schema in ("creature", "monster_family"):
        spells = get_schema(f"{schema}.schema.json")["definitions"]["spells"]
        assert "Witch Hex Cantrips" in spells["properties"]["spell_type"]["enum"]
    block = parse_spell_block("Witch Hex Cantrips", "DC 17; <b>1st</b> <i>stoke the heart</i>")
    assert block["spell_type"] == "Witch Hex Cantrips"
    assert "spell_tradition" not in block
    assert block["spell_list"][0]["spells"][0]["name"] == "stoke the heart"


def test_a_witchs_tradition_is_only_the_one_in_the_heading():
    # Minargul (Monsters 3336) is a divine witch; AoN prints "Witch Hexes"
    text = "DC 28; <b>4th</b> <i>cackle</i>"
    assert "spell_tradition" not in parse_spell_block("Witch Hexes", text)
    stated = parse_spell_block("Occult Witch Hexes", text)
    assert (stated["spell_tradition"], stated["spell_type"]) == ("Occult", "Witch Hexes")
    assert parse_spell_block("Wizard School Spells", text)["spell_tradition"] == "Arcane"
