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
    "name",
    [
        "Spell Turning",
        "Ritual Obstruction",
        "Extend Spell",
        "Cantripsmith",
        "ant-haul",
        "Constantine",
        "3 wishes",
    ],
)
def test_a_name_that_only_looks_like_a_label_passes(name):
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


def _spells_by_rank(block):
    return [(x["level_text"], [s["name"] for s in x["spells"]]) for x in block["spell_list"]]


def test_a_comma_before_a_bold_rank_starts_a_new_list():
    # Monster Core 2 120 prints it so: Young Coral Dragon (MonsterFamilies 583)
    text = (
        "DC 26, attack +18; <b>\n4th</b> <i>hydraulic torrent</i>, <i>vapor form</i>, "
        "<b>\n3rd</b> <i>aqueous orb</i>, <i>slow</i>, <b>2nd</b> <i>mist</i>, <b>1st</b> <i>grease</i>"
    )
    assert _spells_by_rank(parse_spell_block("Primal Prepared Spells", text)) == [
        ("4th", ["hydraulic torrent", "vapor form"]),
        ("3rd", ["aqueous orb", "slow"]),
        ("2nd", ["mist"]),
        ("1st", ["grease"]),
    ]


def test_a_comma_between_the_attack_and_the_first_rank():
    # Draconic Codex 121: Young Crystal Dragon (MonsterFamilies 638)
    text = "DC 25, attack +17, <b>4th</b> <i>mountain resilience</i>, <i>shatter</i>; <b>3rd</b> x"
    block = parse_spell_block("Primal Prepared Spells", text)
    assert block["spell_attack"] == 17
    assert "notes" not in block
    assert _spells_by_rank(block) == [("4th", ["mountain resilience", "shatter"]), ("3rd", ["x"])]


def test_a_dc_bolded_with_the_heading_is_the_saving_throw():
    # Young Cinder Dragon (MonsterFamilies 582)
    text = " 29, attack +21; <b>4th</b> <i>fire shield</i>"
    block = parse_spell_block("Primal Prepared Spells DC", text)
    assert block["name"] == "Primal Prepared Spells"
    assert (block["saving_throw"]["dc"], block["saving_throw"]["text"]) == (29, "DC 29")
    assert "notes" not in block


def test_a_dash_after_the_heading_is_not_part_of_a_spell():
    # Risen Runelord (MonsterFamilies 668): "Envy Spells—6th dispelling globe"
    text = " — <b>6th</b> <i>dispelling globe</i>, <i>repulsion</i>"
    block = parse_spell_block("Envy Spells", text)
    assert _spells_by_rank(block) == [("6th", ["dispelling globe", "repulsion"])]


@pytest.mark.parametrize(
    "name",
    [
        "prying eye; 4th dimension door",
        "3rd slow",
        "— dominate",
        " — dominate",
        "– dominate",
        "-dominate",
        "Constant tongues",
        "web Constant tongues",
        "At Will charm",
        "At-Will charm",
        "29",
    ],
)
def test_a_list_label_in_a_spells_name_fails(name):
    with pytest.raises(AssertionError, match="A list label ran into a spell's name"):
        _parse_spell(f"<i>{name}</i>")


@pytest.mark.parametrize("note", ["29", "8th", "4th mountain resilience"])
def test_a_note_that_is_a_number_or_a_rank_fails(note):
    with pytest.raises(AssertionError, match="Not a note"):
        parse_spell_block("Rituals", f"DC 37, {note}; <b>5th</b> <i>resurrect</i>")


def test_a_variant_rank_in_parens_is_a_note():
    # Bosun (MonsterFamilies 196)
    block = parse_spell_block("Primal Prepared Spells", "DC 24; <b>(2nd, 1st for bosun)</b> mist")
    assert block["notes"] == ["(2nd, 1st for bosun)"]


def test_a_note_that_starts_with_a_number_is_kept():
    block = parse_spell_block("Primal Prepared Spells", "DC 24, 2 targets—willing; <b>2nd</b> mist")
    assert block["notes"] == ["2 targets—willing"]


@pytest.mark.parametrize("text", [" , attack +21; <b>4th</b> fly", "DC 29; <b>4th</b> fly"])
def test_a_dc_in_the_heading_needs_its_number(text):
    with pytest.raises(AssertionError, match="No number after Primal Spells DC"):
        parse_spell_block("Primal Spells DC", text)


@pytest.mark.parametrize(
    "text",
    [
        "<b>4th</b> <i>web</i> (x2) <b>3rd</b> <i>haste</i>",
        "<b>4th</b> <i>web</i>, <b>Constant (5th)</b> <i>tongues</i>",
    ],
)
def test_text_after_a_spells_parens_fails(text):
    # The comma rule is for a bold rank only: "Constant" after a comma is not one
    with pytest.raises(AssertionError, match="Text after a spell's parens|A list label ran"):
        parse_spell_block("Primal Prepared Spells", f"DC 20; {text}")
