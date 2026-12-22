"""UMA usage short forms parse into fields that render back to the print (e3hr)."""

import jsonschema
import pytest

from pfsrd2 import uma_usage
from pfsrd2.schema import get_schema
from pfsrd2.uma_usage import family_uma_usage_pass, parse_usage, render_usage, uma_usage_pass

UMA = {"constrict": "Constrict", "greater constrict": "Greater Constrict"}


def _ability(text, uma="constrict", **extra):
    name = UMA.get(uma, uma.title())
    return {"name": name, "text": text, **extra}


def _parsed(text, uma="constrict", troop=False):
    ability = _ability(text, uma)
    parse_usage(ability, uma, troop)
    return ability


def _damage(ability):
    return [{k: v for k, v in d.items() if k not in ("type", "subtype")} for d in ability["damage"]]


@pytest.mark.parametrize(
    "uma,text",
    [
        ("constrict", "1d8+6 bludgeoning, DC 22"),
        ("constrict", "1d8+6, DC 22"),
        ("constrict", "1d8+9 bludgeoning"),
        ("constrict", "1d6 bludgeoning plus 1d6 acid, DC 21"),
        ("constrict", "1d8+6 bludgeoning plus 1d8 persistent fire, DC 24"),
        ("constrict", "Damage 1d8 bludgeoning, DC 18"),
        ("constrict", "5d10, DC 38. Before using Constrict, the ant can smash one creature."),
        ("constrict", "1d10+9 piercing, DC 26 (grabbed by jaws only)."),
        ("greater constrict", "15 bludgeoning, DC 45."),
        ("greater constrict", "tail only, 2d12+12 bludgeoning, DC 34"),
        ("swallow whole", "Huge, 3d8+10 bludgeoning, Rupture 27"),
        ("swallow whole", "medium, 3d8+10 bludgeoning, Rupture 30"),
        ("swallow whole", "Large, 2d10+8 bludgeoning damage plus 3d6 fire, Rupture 30"),
        ("swallow whole", "Huge, 4d10+10 bludgeoning and drained 2, Rupture 43. It has stomachs."),
        ("swallow whole", "Huge, no damage, Rupture 20"),
        ("swallow whole", "Large, 2d10+7 bludgeoning"),
        ("swallow whole", "; Huge, 3d12+10 bludgeoning, Rupture 36"),
        ("trample", "Huge or smaller, foot, DC 34"),
        (
            "trample",
            "Huge or smaller, hoof (3d6+6 bludgeoning damage; prone creatures take an additional"
            " 1d6 damage), DC 25 (any creature that fails its save is knocked prone)",
        ),
        ("trample", "Medium or smaller, 2d8+7 bludgeoning, DC 22; creatures are knocked prone"),
    ],
)
def test_every_short_form_renders_back_to_its_print(uma, text):
    ability = _parsed(text, uma)
    assert render_usage(ability) == text


def test_constrict_damage_and_dc_are_fields():
    ability = _parsed("1d6 bludgeoning plus 1d6 acid, DC 21")
    assert _damage(ability) == [
        {"formula": "1d6", "damage_type": "bludgeoning"},
        {"formula": "1d6", "damage_type": "acid", "joiner": "plus"},
    ]
    assert ability["saving_throw"][0]["dc"] == 21
    assert "unparsed_prefix" not in ability and "unparsed_suffix" not in ability


def test_untyped_persistent_and_worded_damage():
    assert _damage(_parsed("1d8+6, DC 22")) == [{"formula": "1d8+6"}]
    assert _damage(_parsed("1d8 persistent fire, DC 24"))[0] == {
        "formula": "1d8",
        "persistent": True,
        "damage_type": "fire",
    }
    ability = _parsed("Large, 2d10+8 bludgeoning damage plus 3d6 fire, Rupture 30", "swallow whole")
    assert _damage(ability)[0] == {
        "formula": "2d10+8",
        "damage_type": "bludgeoning",
        "damage_word": True,
    }


def test_a_rider_is_an_effect_entry():
    ability = _parsed("Medium, 3d12+11 acid plus bog rot, Rupture 35", "swallow whole")
    assert _damage(ability)[1] == {"effect": "bog rot", "joiner": "plus"}


def test_swallow_whole_fields():
    ability = _parsed("Huge, 3d8+10 bludgeoning, Rupture 27", "swallow whole")
    assert ability["target_size"] == {"size": "Huge", "or_smaller": False}
    assert ability["rupture"] == 27


def test_a_lowercase_printed_size_is_kept_beside_the_canonical_one():
    ability = _parsed("medium, 3d8+10 bludgeoning, Rupture 30", "swallow whole")
    assert ability["target_size"] == {"size": "Medium", "or_smaller": False, "printed": "medium"}


def test_trample_strike_with_note():
    ability = _parsed("Huge or smaller, hoof (3d6+6 bludgeoning damage), DC 25", "trample")
    assert ability["target_size"] == {"size": "Huge", "or_smaller": True}
    assert ability["trample_strike"] == {"name": "hoof", "note": "3d6+6 bludgeoning damage"}
    assert _damage(ability) == [
        {"formula": "3d6+6", "damage_type": "bludgeoning", "damage_word": True}
    ]


@pytest.mark.parametrize("note", ["see below", "2 rounds"])
def test_a_strike_note_without_dice_adds_no_damage(note):
    ability = _parsed(f"Huge or smaller, foot ({note}), DC 34", "trample")
    assert ability["trample_strike"] == {"name": "foot", "note": note}
    assert "damage" not in ability


def test_a_trample_dc_parenthetical_is_a_save_modifier():
    ability = _parsed("Huge or smaller, foot, DC 34 (knocked prone on a failure)", "trample")
    assert [m["name"] for m in ability["saving_throw"][0]["modifiers"]] == [
        "knocked prone on a failure"
    ]
    assert "unparsed_suffix" not in ability


@pytest.mark.parametrize(
    "text,part",
    [
        ("1d8+9 bludgeoning, DC 25 (grabbed by claws only)", "claws"),  # Chuul
        ("1d12+7 bludgeoning, DC 25 (grabbed by claw only)", "claw"),  # Zombie Chuul
    ],
)
def test_a_grabbed_by_parenthetical_restricts_the_usage_not_the_save(text, part):
    """qstb: the restriction limits who is constricted; it renders back after the DC."""
    ability = _parsed(text)
    (save,) = ability["saving_throw"]
    assert (save["dc"], save["text"]) == (25, "DC 25")
    assert "modifiers" not in save
    assert ability["restricted_to"] == {"body_part": part, "printed": f" (grabbed by {part} only)"}
    assert render_usage(ability) == text
    assert "unparsed_suffix" not in ability


@pytest.mark.parametrize(
    "text,uma,part",
    [
        ("tail only, 2d12+12 bludgeoning, DC 34", "greater constrict", "tail"),
        ("jaws only, Huge, 3d12+10 bludgeoning, Rupture 37", "swallow whole", "jaws"),
        ("worm jaws only, Huge, 3d12+10 bludgeoning, Rupture 37", "swallow whole", "worm jaws"),
    ],
)
def test_a_leading_restriction_names_its_body_part(text, uma, part):
    """Grootslang prints both its restricted usages this way."""
    ability = _parsed(text, uma)
    assert ability["restricted_to"] == {"body_part": part, "printed": f"{part} only, "}
    assert "unparsed_prefix" not in ability
    assert render_usage(ability) == text


def test_two_restrictions_on_one_usage_fail():
    text = "tail only, Huge, 3d12 bludgeoning; the target must be grabbed by the beast's jaws"
    with pytest.raises(AssertionError, match="restricted_to"):
        _parsed(text, "swallow whole")


def test_any_other_dc_parenthetical_stays_a_save_modifier():
    ability = _parsed("1d8+9 bludgeoning, DC 25 (knocked prone on a failure)")
    assert "restricted_to" not in ability
    assert [m["name"] for m in ability["saving_throw"][0]["modifiers"]] == [
        "knocked prone on a failure"
    ]


@pytest.mark.parametrize(
    "restricted_to,extra",
    [
        ({"body_part": "claws", "printed": "by its claws"}, {}),
        ({"body_part": "claws", "printed": " (grabbed by claws only)"}, {}),
    ],
)
def test_a_restriction_that_cannot_be_placed_fails_to_render(restricted_to, extra):
    ability = {"damage": [{"formula": "1d8", "damage_type": "bludgeoning"}]}
    ability.update(restricted_to=restricted_to, **extra)
    with pytest.raises(AssertionError):
        render_usage(ability)


def test_the_chimera_worm_jaws_clause_is_a_restriction():
    text = "Large, 3d10+8 bludgeoning, Rupture 24; the target must be grabbed by the greater chimera's worm jaws"
    ability = _parsed(text, "swallow whole")
    assert ability["restricted_to"]["body_part"] == "worm jaws"
    assert "unparsed_suffix" not in ability
    assert render_usage(ability) == text


def test_text_after_the_chimera_clause_stays_a_suffix():
    text = "Large, 3d10+8 bludgeoning, Rupture 24; the target must be grabbed by the chimera's jaws. It burns."
    ability = _parsed(text, "swallow whole")
    assert (
        ability["restricted_to"]["printed"] == "; the target must be grabbed by the chimera's jaws"
    )
    assert ability["unparsed_suffix"] == ". It burns."
    assert render_usage(ability) == text


def test_a_semicolon_before_the_dc_keeps_the_dc_and_the_print():
    # Clockwork Serpent prints its Constrict as "2d10+6 bludgeoning; DC 26;".
    ability = _parsed("2d10+6 bludgeoning; DC 26;")
    assert ability["saving_throw"][0]["dc"] == 26
    assert ability["dc_separator"] == ";"
    assert ability["unparsed_suffix"] == ";"
    assert "dc_separator" not in _parsed("2d10+6 bludgeoning, DC 26")


def test_a_page_citation_after_the_dc_is_not_a_save_modifier():
    ability = _parsed("2d12+12 bludgeoning, DC 40 (page 358). It drowns.")
    assert "modifiers" not in ability["saving_throw"][0]
    assert ability["unparsed_suffix"] == " (page 358). It drowns."


def test_troop_trample_prints_damage_in_place_of_the_strike():
    ability = _parsed("Medium or smaller, 2d8+7 bludgeoning, DC 22", "trample")
    assert "trample_strike" not in ability
    assert _damage(ability) == [{"formula": "2d8+7", "damage_type": "bludgeoning"}]


def test_residual_text_is_kept_on_both_sides():
    # Argorth prints its restriction as a sentence, which stays prose.
    text = "The argorth can only Constrict creatures grabbed by its tail. 2d8+6 bludgeoning, DC 25."
    ability = _parsed(text)
    assert (
        ability["unparsed_prefix"]
        == "The argorth can only Constrict creatures grabbed by its tail. "
    )
    assert ability["unparsed_suffix"] == "."
    assert "restricted_to" not in ability


def test_the_grammar_replaces_enrichment_guesses():
    ability = _ability("2d8 bludgeoning, DC 24", damage=[{"formula": "9d9"}], saving_throw=[{}])
    parse_usage(ability, "constrict")
    assert _damage(ability) == [{"formula": "2d8", "damage_type": "bludgeoning"}]
    assert ability["saving_throw"][0]["dc"] == 24


def test_a_guess_the_print_does_not_carry_is_dropped():
    constrict = _ability("1d8+9 bludgeoning", saving_throw=[{"dc": 30}])
    parse_usage(constrict, "constrict")
    assert "saving_throw" not in constrict
    trample = _ability("Huge or smaller, foot, DC 34", "trample", damage=[{"formula": "2d6"}])
    parse_usage(trample, "trample")
    assert "damage" not in trample


def test_fields_that_do_not_render_back_fail():
    with pytest.raises(AssertionError, match="renders"):
        _parsed("Huge or smaller, foot (), DC 34", "trample")


def test_empty_text_is_left_alone():
    ability = _ability("", damage=[{"formula": "1d4"}])
    parse_usage(ability, "constrict")
    assert ability["damage"] == [{"formula": "1d4"}]


def test_a_short_form_that_does_not_fit_fails():
    with pytest.raises(AssertionError, match="does not fit"):
        _parsed("3d8+10 bludgeoning, Rupture 27", "swallow whole")


def test_an_unrecognised_damage_piece_fails():
    with pytest.raises(AssertionError, match="unrecognised damage piece"):
        _parsed("4d10+bludgeoning, DC 44", "greater constrict")


def test_a_troop_prose_restatement_is_left_to_enrichment():
    text = (
        "The cavalry Strides up to double its Speed. Each creature takes 2d6+2 bludgeoning damage."
    )
    ability = _ability(text, "trample", damage=[{"formula": "2d6+2"}])
    parse_usage(ability, "trample", troop=True)
    assert ability["damage"] == [{"formula": "2d6+2"}]
    assert "target_size" not in ability


def test_a_troop_short_form_is_still_parsed():
    ability = _parsed("Huge or smaller, foot, DC 34", "trample", troop=True)
    assert ability["trample_strike"] == {"name": "foot"}


@pytest.mark.parametrize("text", ["Huge or smaller, foot DC 34", "Huge or smaller, foot DC 34."])
def test_a_troop_short_form_that_does_not_fit_still_fails(text):
    """A period does not make a short form prose (6966)."""
    with pytest.raises(AssertionError, match="does not fit"):
        _parsed(text, "trample", troop=True)


def test_aurochs_herd_renders_with_both_strike_and_note_damage():
    """The one allowed pairing: damage is the Strike note's own leading dice (6966)."""
    text = (
        "Huge or smaller, hoof (3d6+6 bludgeoning damage; prone creatures take an"
        " additional 1d6 damage), DC 25"
    )
    ability = _parsed(text, "trample")
    assert {"trample_strike", "damage"} <= ability.keys()
    assert render_usage(ability) == text


@pytest.mark.parametrize(
    "strike",
    [
        {"name": "foot"},
        {"name": "hoof", "note": "3d6+6 bludgeoning damage"},
        # Damage that is only part of the note's leading text still fails.
        {"name": "hoof", "note": "2d6 bludgeoning damage"},
    ],
)
def test_damage_beside_a_trample_strike_must_be_its_note(strike):
    """6966: render_usage prints the Strike, so other damage would be dropped."""
    ability = {
        "target_size": {"size": "Huge", "or_smaller": True},
        "trample_strike": strike,
        "damage": [{"formula": "2d6", "damage_type": "bludgeoning"}],
    }
    with pytest.raises(AssertionError):
        render_usage(ability)


ABILITY_SCHEMAS = ["creature", "affliction", "monster_family", "monster_template"]
DAMAGE_SCHEMAS = ABILITY_SCHEMAS + ["feat", "hazard", "monster_ability", "skill", "spell"]
RESTRICTED_TO_SCHEMAS = ABILITY_SCHEMAS + ["equipment", "hazard"]


def _validator(schema, definition):
    full = get_schema(f"{schema}.schema.json")
    return jsonschema.Draft7Validator(
        {**full["definitions"][definition], "definitions": full["definitions"]}
    )


def _published(text, uma):
    ability = _parsed(text, uma)
    ability.update(type="stat_block_section", subtype="ability", ability_type="offensive")
    return ability


@pytest.mark.parametrize("schema", ABILITY_SCHEMAS)
def test_every_new_ability_field_is_accepted_by_the_schema(schema):
    validator = _validator(schema, "ability")
    swallow = _published(
        "tail only, medium, 2d10+8 bludgeoning damage plus 3d6 fire, Rupture 30.", "swallow whole"
    )
    trample = _published("Huge or smaller, foot (claws), DC 34", "trample")
    constrict = _published("2d10+6 bludgeoning; DC 26;", "constrict")
    assert {"restricted_to", "unparsed_suffix", "target_size", "rupture"} <= swallow.keys()
    assert swallow["target_size"]["printed"] == "medium"
    prefixed = _published("; Huge, 3d12+10 bludgeoning, Rupture 36", "swallow whole")
    assert prefixed["unparsed_prefix"] == "; "
    validator.validate(swallow)
    validator.validate(prefixed)
    validator.validate(trample)
    validator.validate(constrict)


@pytest.mark.parametrize("schema", DAMAGE_SCHEMAS)
def test_joiner_and_damage_word_are_accepted_by_every_attack_damage_copy(schema):
    first, second = _parsed("2d10+8 bludgeoning damage plus 3d6 fire", "constrict")["damage"]
    assert first["damage_word"] and second["joiner"] == "plus"
    _validator(schema, "attack_damage").validate(first)
    _validator(schema, "attack_damage").validate(second)


def _creature(abilities, traits=()):
    return {
        "stat_block": {"creature_type": {"traits": [{"name": t} for t in traits]}},
        "abilities": abilities,
    }


def _walk(struct):
    for ability in struct["abilities"]:
        yield "offensive", ability


def test_the_pass_parses_only_umas_with_a_grammar():
    swallow = _ability("Huge, 3d8+10 bludgeoning, Rupture 27", "swallow whole")
    swallow["universal_monster_ability"] = {"name": "Swallow Whole"}
    grab = {"name": "Grab", "text": "anything", "universal_monster_ability": {"name": "Grab"}}
    own = {"name": "Constrict", "text": "not a UMA usage"}
    uma_usage_pass(_creature([swallow, grab, own]), _walk)
    assert swallow["rupture"] == 27
    assert grab == {
        "name": "Grab",
        "text": "anything",
        "universal_monster_ability": {"name": "Grab"},
    }
    assert own == {"name": "Constrict", "text": "not a UMA usage"}


def test_the_pass_reads_the_troop_trait():
    text = "The cavalry Strides up to double its Speed."
    trample = _ability(text, "trample", universal_monster_ability={"name": "Trample"})
    uma_usage_pass(_creature([trample], traits=["Gargantuan", "Troop"]), _walk)
    assert "target_size" not in trample
    with pytest.raises(AssertionError, match="does not fit"):
        uma_usage_pass(_creature([dict(trample)]), _walk)


CHANGE_SHAPE_SHORT_FORMS = [
    "Human with fist +10 for 1d4+2 bludgeoning, or Small rat with Speed 30 feet, climb 10 feet.",
    "Human with fist +18 for 1d4+5 bludgeoning, or Small rat with Speed 30 feet, climb Speed 10 feet",
    "Giant bat with fangs +15 for 1d8+9 piercing (page 358).",
    "Medium human with fist +11 for 1d4+6 bludgeoning, or Large moose with antler and hoof +11"
    " for 1d8+6 bludgeoning.",
    "Medium human with fist +14 for 1d4+7 bludgeoning, or Large shark with jaws +14 for 1d12+7"
    " piercing, no land Speed, and swim Speed 40 feet. The wereshark has the aquatic trait.",
    "as wererat; human with fist +24 for 1d4+10 bludgeoning, or Small rat with Speed 30 feet.",
    "As vampire.",
    "DC 29",
    "Human with a, or Small rat with b, or wolf with c.",
]


@pytest.mark.parametrize("text", CHANGE_SHAPE_SHORT_FORMS)
def test_every_change_shape_short_form_renders_back(text):
    assert render_usage(_parsed(text, "change shape")) == text


def test_change_shape_forms_are_fields():
    ability = _parsed(
        "Human with fist +10 for 1d4+2 bludgeoning, or Small rat with Speed 30 feet, climb 10 feet"
        " (page 358).",
        "change shape",
    )
    assert ability["forms"] == [
        {"form": "Human", "details": "fist +10 for 1d4+2 bludgeoning"},
        {"form": "rat", "size": "Small", "details": "Speed 30 feet, climb 10 feet"},
    ]
    assert ability["unparsed_suffix"] == " (page 358)."


def test_every_size_is_a_size_not_part_of_the_form():
    ability = _parsed(
        "Tiny bat with x, or Huge wolf with y, or Gargantuan bear with z.", "change shape"
    )
    assert [(f["size"], f["form"]) for f in ability["forms"]] == [
        ("Tiny", "bat"),
        ("Huge", "wolf"),
        ("Gargantuan", "bear"),
    ]


def test_change_shape_borrowed_from_another_creature():
    assert _parsed("As kitsune.", "change shape")["as_creature"] == "kitsune"
    ability = _parsed("as wererat; human with fist for 1d4 bludgeoning.", "change shape")
    assert ability["as_creature"] == "wererat"
    assert ability["forms"] == [{"form": "human", "details": "fist for 1d4 bludgeoning"}]


def test_change_shape_borrowed_from_a_creature_of_several_words():
    # Oceanid Queen, Asterid Queen (PZO12015, pfsrd2-dlyf.1)
    assert _parsed("As summer hora queen.", "change shape")["as_creature"] == "summer hora queen"
    ability = _parsed("as summer hora queen; human with fist for 1d4 bludgeoning.", "change shape")
    assert ability["as_creature"] == "summer hora queen"
    assert ability["forms"] == [{"form": "human", "details": "fist for 1d4 bludgeoning"}]


@pytest.mark.parametrize(
    "text",
    [
        "As a free action.",
        "As human or wolf.",
        "As human form.",
        "As described in its stat block.",
        "As described above.",
        "As noted above.",
        "As asterid queen.",
    ],
)
def test_change_shape_prose_after_as_is_not_a_creature(text):
    with pytest.raises(AssertionError, match="does not fit the change shape grammar"):
        _parsed(text, "change shape")


def test_change_shape_dc_alone():
    assert _parsed("DC 36", "change shape")["saving_throw"][0]["dc"] == 36


@pytest.mark.parametrize(
    "text",
    [
        "The dragon takes on the appearance of any Small or Medium humanoid, with no change.",
        "The night hag can appear with any face.",
    ],
)
def test_change_shape_prose_is_left_as_text(text):
    ability = _ability(text, "change shape", damage=[{"formula": "1d4"}])
    parse_usage(ability, "change shape")
    assert ability == {"name": "Change Shape", "text": text, "damage": [{"formula": "1d4"}]}


@pytest.mark.parametrize(
    "text",
    [
        "; human with fist +24 for 1d4+10 bludgeoning, or Small rat with Speed 30 feet.",
        "primal Human with fist for 1d6+4 bludgeoning or Medium giant bat with Speed 15 feet.",
        "As vampire, DC 20",
        "As vampire (page 3).",
        "Human with fist +10 for 1d4; DC 20",
        "Human with fist, or",
        "Human with fist,",
        "Human with fist +10 for 1d4, DC 20.",
        "As vampire. It also flies.",
        "DC 20, extra",
        "Human wth fist +10 for 1d4+2 bludgeoning, or Small rat with Speed 30 feet.",
        # Four words before "with": too long for a form name, too short for prose.
        "Big dire wolf beast with jaws.",
    ],
)
def test_a_change_shape_short_form_that_does_not_fit_fails(text):
    with pytest.raises(AssertionError, match="does not fit"):
        _parsed(text, "change shape")


@pytest.mark.parametrize("schema", ABILITY_SCHEMAS)
def test_change_shape_fields_are_accepted_by_the_schema(schema):
    validator = _validator(schema, "ability")
    validator.validate(_published("as wererat; Small rat with Speed 30 feet.", "change shape"))
    validator.validate(_published("As vampire.", "change shape"))


def _family_usage(name, text):
    return {
        "type": "stat_block_section",
        "subtype": "ability",
        "name": name,
        "text": text,
        "universal_monster_ability": {"name": name},
    }


def test_family_usages_parse_in_sections_and_subtype_changes():
    """Chimera (MonsterFamilies 489) prints usages under a head's section (z4oe)."""
    constrict = _family_usage("Constrict", "2d8 bludgeoning, DC 24")
    swallow = _family_usage(
        "Swallow Whole",
        "Large, 3d10+8 bludgeoning, Rupture 24; the target must be grabbed by the worm jaws",
    )
    family = {
        "sections": [{"name": "Snake Head", "abilities": [constrict], "sections": []}],
        "monster_family": {"subtypes": [{"changes": [{"abilities": [swallow]}]}]},
    }
    family_uma_usage_pass(family)
    assert _damage(constrict) == [{"formula": "2d8", "damage_type": "bludgeoning"}]
    assert constrict["saving_throw"][0]["dc"] == 24
    assert swallow["target_size"] == {"size": "Large", "or_smaller": False}
    assert swallow["rupture"] == 24


def test_a_family_change_shape_in_prose_is_left_alone():
    prose = "The hag can take the appearance of any Medium humanoid."
    ability = _family_usage("Change Shape", prose)
    family_uma_usage_pass({"sections": [{"abilities": [ability], "sections": []}]})
    assert ability["text"] == prose and "forms" not in ability


def test_a_family_is_never_a_troop(monkeypatch):
    calls = []
    monkeypatch.setattr(uma_usage, "parse_usage", lambda a, name, troop, field: calls.append(troop))
    ability = _family_usage("Constrict", "2d8 bludgeoning, DC 24")
    family_uma_usage_pass({"sections": [{"abilities": [ability], "sections": []}]})
    assert calls == [False]


def test_a_usage_after_requirements_parses_its_effect():
    """Clockwork Fabricator's Constrict prints its short form as the Effect (j7n7)."""
    ability = {
        "name": "Constrict",
        "requirement": "The clockwork fabricator has a creature grappled or restrained",
        "effect": "2d4+4 bludgeoning, DC 21",
        "universal_monster_ability": {"name": "Constrict"},
        "subtype": "ability",
        "type": "stat_block_section",
    }
    family_uma_usage_pass({"sections": [{"abilities": [ability], "sections": []}]})
    assert _damage(ability) == [{"formula": "2d4+4", "damage_type": "bludgeoning"}]
    assert ability["saving_throw"][0]["dc"] == 21
    assert ability["effect"] == "2d4+4 bludgeoning, DC 21"


def test_text_wins_over_effect():
    ability = _family_usage("Constrict", "2d8 bludgeoning, DC 24")
    ability["effect"] = "not a short form"
    family_uma_usage_pass({"sections": [{"abilities": [ability], "sections": []}]})
    assert ability["saving_throw"][0]["dc"] == 24


def test_a_change_shape_effect_in_prose_is_left_alone():
    prose = "A vidileth takes on the appearance of a humanoid of Large, Medium, or Small size."
    ability = _family_usage("Change Shape", "")
    del ability["text"]
    ability["effect"] = prose
    family_uma_usage_pass({"sections": [{"abilities": [ability], "sections": []}]})
    assert ability["effect"] == prose and "forms" not in ability


@pytest.mark.parametrize("schema", RESTRICTED_TO_SCHEMAS)
def test_restricted_to_is_accepted_by_every_ability_schema(schema):
    """qstb added restricted_to to all six ability definitions, not only the four above."""
    properties = get_schema(f"{schema}.schema.json")["definitions"]["ability"]["properties"]
    restricted_to = _parsed("1d8+9 bludgeoning, DC 25 (grabbed by claws only)")["restricted_to"]
    jsonschema.Draft7Validator(properties["restricted_to"]).validate(restricted_to)
