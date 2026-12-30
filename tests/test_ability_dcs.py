"""Saves whose DC print gives as a rule (PFSRD2-Parser-i48u.7)."""

import ast
import copy
import inspect

import pytest

from pfsrd2.ability_dcs import (
    BREATHS,
    ability_dcs_pass,
    breath_dc_pass,
    dc_place_pass,
    level_dc_text,
)
from pfsrd2.creatures import _finish_creature
from pfsrd2.enrichment.change_extractor import name_filter
from pfsrd2.monster_template import _parse_monster_template

OFFENSE = "$.offense.offensive_actions"
AUTOMATIC = "$.defense.automatic_abilities"
FAMILY_RULE = "The save DC for all abilities uses the DC of the ghoul's level."


def _ability(name, text, **fields):
    return {
        "type": "stat_block_section",
        "subtype": "ability",
        "name": name,
        "text": text,
        **fields,
    }


def _grant(ability, target=OFFENSE):
    return {"operation": "add_items", "target": target, "item": ability}


def _family(*effects, section="", subtypes=()):
    change = {"text": "gains", "change_category": "abilities", "effects": list(effects)}
    return {
        "name": "Test",
        "sections": [{"text": "x", "sections": [{"text": section}]}],
        "monster_family": {"name": "Test", "changes": [change], "subtypes": list(subtypes)},
    }


def _run(struct):
    ability_dcs_pass(struct, "monster_family")
    return struct["monster_family"]["changes"]


def _save(save_type, text, **fields):
    save = {"type": "stat_block_section", "subtype": "save_dc", "save_type": save_type}
    return {**save, "text": text, **fields}


@pytest.mark.parametrize(
    "text, save_type, basic, operator",
    [
        (
            "It must succeed at a Fortitude save. This save uses the moderate DC for the wight creature's level.",
            "Fort",
            False,
            "moderate_spell_dc_for_level",
        ),
        (
            "A Will save (use a high DC for the vrykolakas's level from the Spell DC and Spell Attack Roll table).",
            "Will",
            False,
            "high_spell_dc_for_level",
        ),
        (
            "Each takes damage with a basic Reflex save based on a high DC of the graveknight's level.",
            "Ref",
            True,
            "high_spell_dc_for_level",
        ),
        (
            "Each attempts a Will save. The DC is the high DC for a creature of the rumored cryptid's level.",
            "Will",
            False,
            "high_spell_dc_for_level",
        ),
        (
            "Each must attempt a Will save. Use the moderate spell DC for the failed prophet’s level (GM Core 121).",
            "Will",
            False,
            "moderate_spell_dc_for_level",
        ),
        (
            "It explodes, with a basic Reflex save against a standard DC of the creature's level.",
            "Ref",
            True,
            "dc_for_level",
        ),
        (
            "Each takes damage (basic Fortitude save against the DC of the strigoi's level).",
            "Fort",
            True,
            "dc_for_level",
        ),
        (
            "It must attempt a Will save with a hard DC for its level.",
            "Will",
            False,
            "dc_for_level + 2",
        ),
        (
            "Saving Throw Fortitude DC is the standard DC for the werecreature's new level – 1. "
            "The creature must succeed at another Fortitude save each full moon.",
            "Fort",
            False,
            "dc_for_level - 1",
        ),
    ],
)
def test_a_printed_rule_gives_the_save_and_its_dc(text, save_type, basic, operator):
    ability = _ability("Howl", text)
    changes = _run(_family(_grant(ability)))
    (save,) = ability["saving_throw"]
    assert ability["text"] == text
    assert (save["save_type"], save.get("basic", False)) == (save_type, basic)
    assert save["text"] in text
    assert "dc" not in save
    assert changes[-1] == {
        "type": "stat_block_section",
        "subtype": "change",
        "text": save["text"],
        "change_category": "abilities",
        "effects": [
            {
                "operation": "fill",
                "target": f"{OFFENSE}[?(@.name=='Howl')].ability.saving_throw[*].dc",
                "value_from": f"$.creature_type.level | {operator}",
            }
        ],
    }


def test_a_save_the_ability_has_is_kept():
    rule = "using the high spell DC for the ghoul's level"
    save = _save("Will", f"Will ({rule})", modifiers=[{"name": rule}])
    ability = _ability("Forbidden Cravings", "A curse.", saving_throw=[copy.deepcopy(save)])
    changes = _run(_family(_grant(ability)))
    assert ability["saving_throw"] == [save]
    assert changes[-1]["effects"][0]["value_from"].endswith("| high_spell_dc_for_level")


@pytest.mark.parametrize(
    "text, section",
    [("A Will save with a hard DC for its level.", ""), ("A Will save.", FAMILY_RULE)],
)
@pytest.mark.parametrize("others", [["Fort"], ["Will", "Fort"], ["Will", "Flat Check"], ["basic"]])
def test_a_save_that_is_not_the_printed_one_fails(others, text, section):
    ability = _ability("Howl", text, saving_throw=[_save("Will", "Will")])
    _run(_family(_grant(copy.deepcopy(ability)), section=section))
    ability["saving_throw"] = [
        _save("Will", o, basic=True) if o == "basic" else _save(o, o) for o in others
    ]
    with pytest.raises(AssertionError, match="which save"):
        _run(_family(_grant(ability), section=section))


def test_a_flat_check_is_not_the_save():
    flat = _save("Flat Check", "DC 5 flat check", dc=5)
    text = "Attempt a Will save with a hard DC for its level."
    ability = _ability("Bane", text, saving_throw=[flat])
    changes = _run(_family(_grant(ability)))
    assert ability["saving_throw"] == [flat, _save("Will", text)]
    assert len(changes) == 2


@pytest.mark.parametrize(
    "rule, operator",
    [
        ("The save DC for all abilities uses the DC of the ghoul's level.", "dc_for_level"),
        (
            "The save DC for all abilities uses the high spell DC of the ghoul's level.",
            "high_spell_dc_for_level",
        ),
        (
            "The save DC for all abilities uses the moderate spell DC of the ghoul's level.",
            "moderate_spell_dc_for_level",
        ),
    ],
)
def test_the_family_sentence_covers_saves_without_their_own_rule(rule, operator):
    paralysis = _ability("Paralysis", "It must succeed at a Fortitude save or become paralyzed.")
    stench = _ability(
        "Stench",
        "Use the moderate spell DC for the ghoul's level.",
        universal_monster_ability={"text": "It must succeed at a Fortitude save."},
    )
    claws = _ability("Claws", "The ghoul gains a claw Strike.")
    changes = _run(
        _family(
            _grant(paralysis), _grant(stench, AUTOMATIC), _grant(claws), section=f"All. {rule} End."
        )
    )
    assert "saving_throw" not in claws
    assert [(c["text"], c["effects"][0]["value_from"]) for c in changes[1:]] == [
        (rule, f"$.creature_type.level | {operator}"),
        (stench["text"], "$.creature_type.level | moderate_spell_dc_for_level"),
    ]
    assert changes[2]["effects"][0]["target"] == (
        f"{AUTOMATIC}[?(@.name=='Stench')].saving_throw[*].dc"
    )
    assert stench["saving_throw"][0]["save_type"] == "Fort"


@pytest.mark.parametrize("name", ["Dominate", "Dominate Animal"])
def test_dominate_has_the_spells_save(name):
    ability = _ability(name, "The save DC uses a high DC for the nosferatu's level, and so on.")
    _run(_family(_grant(ability)))
    assert ability["saving_throw"][0]["save_type"] == "Will"


def test_a_spawns_own_save_to_break_free_is_not_the_abilitys():
    ability = _ability(
        "Create Spawn",
        "Strong-willed spawn can free themselves by succeeding at a Will saving throw against the "
        "vampire's Will DC.",
    )
    _run(_family(_grant(ability)))
    assert "saving_throw" not in ability


def test_a_printed_save_wins_over_the_spells():
    ability = _ability("Dominate", "A Fortitude save, high DC for its level.")
    _run(_family(_grant(ability)))
    assert ability["saving_throw"][0]["save_type"] == "Fort"


def test_a_template_names_its_abilities_in_the_change():
    text = "It must succeed at a Fortitude save against the standard DC for the creature's level."
    ability, other = _ability("Stench", text), _ability("Reek", text)
    names = ["Stench", "Reek"]
    add = {"operation": "add_items", "target": AUTOMATIC, "names": names, "source": "$.x"}
    change = {"text": "gains", "abilities": [ability, other], "effects": [add]}
    struct = {"name": "Test", "monster_template": {"name": "Test", "changes": [change]}}
    ability_dcs_pass(struct, "monster_template")
    assert ability["saving_throw"] == other["saving_throw"] == [_save("Fort", text)]
    _, fills = struct["monster_template"]["changes"]
    assert len(fills["effects"]) == 2


@pytest.mark.parametrize("column, fails", [("hard", False), ("high", True)])
def test_abilities_of_one_name_in_two_changes_need_the_same_dc(column, fails):
    def change(ability):
        add = {"operation": "add_items", "target": AUTOMATIC, "names": ["Stench"], "source": "$.x"}
        return {"text": "gains", "abilities": [ability], "effects": [add]}

    fort = _ability("Stench", "A Fortitude save with a hard DC for its level.")
    will = _ability("Stench", f"A Will save with a {column} DC for its level.")
    struct = _family()
    struct["monster_family"]["changes"] = [change(fort), change(will)]
    if fails:
        with pytest.raises(AssertionError, match="two DCs for one name"):
            _run(struct)
        return
    _run(struct)
    assert [a["saving_throw"][0]["save_type"] for a in (fort, will)] == ["Fort", "Will"]


def test_two_abilities_of_one_name_in_a_change_fail():
    struct = _family()
    struct["monster_family"]["changes"][0]["abilities"] = [_ability("X", "x"), _ability("X", "y")]
    with pytest.raises(AssertionError, match="two abilities of one name"):
        _run(struct)


def test_the_template_parser_fills_after_the_passes_that_place_abilities():
    # a full parse needs the enrichment DBs, which CI lacks; pin the wiring
    order = [
        "change_enrichment_pass",
        "reorder_changes_pass",
        "template_ability_enrichment_pass",
        "level_scaling_effects_pass",
        "ability_dcs_pass",
        "remove_empty_fields",
    ]
    assert [c for c in _calls(_parse_monster_template) if c in order] == order


def _calls(function):
    (fn,) = ast.parse(inspect.getsource(function)).body
    return [
        n.value.func.id
        for n in fn.body
        if isinstance(n, ast.Expr)
        and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Name)
    ]


@pytest.mark.parametrize("place", [0, 1])
@pytest.mark.parametrize("bundled", [False, True])
def test_a_picked_ability_carries_its_dc_in_the_option(bundled, place):
    """The engine applies a pick after every change, so a later change finds nothing."""
    text = "A basic Reflex save. The save DC is the high spell DC for the swarm strider's level."
    grant = _grant(_ability("Squirming Embrace", text))
    other = _grant(_ability("Fly", "It flies."))
    option = {"effects": [grant]} if bundled else grant
    options = [option, other] if place == 0 else [other, option]
    select = {"operation": "select", "target": OFFENSE, "selection": {"options": options}}
    changes = _run(_family(select))
    assert len(changes) == 1
    added, fill = options[place]["effects"]
    assert added is grant
    assert fill["operation"] == "fill"
    assert options[1 - place] is other
    assert grant["item"]["saving_throw"][0]["basic"] is True


@pytest.mark.parametrize("operation", ["add_items", "remove_item"])
def test_every_ability_a_picked_option_grants_gets_its_dc(operation):
    text = "A Will save with a hard DC for its level."
    first = {**_grant(_ability("Moan", text)), "operation": operation}
    howl = _grant(_ability("Howl", text))
    option = {"effects": [first, howl]}
    select = {"operation": "select", "target": OFFENSE, "selection": {"options": [option]}}
    _run(_family(select))
    granted = [e["item"] for e in (first, howl) if e["operation"] == "add_items"]
    assert ("saving_throw" in first["item"]) == (operation == "add_items")
    assert all(a["saving_throw"][0]["save_type"] == "Will" for a in granted)
    fills = [e["target"] for e in option["effects"] if e["operation"] == "fill"]
    assert len(fills) == len(granted)
    assert all(a["name"] in target for a, target in zip(granted, fills, strict=True))


def test_the_sections_copy_gets_the_save_too():
    ability = _ability("Howl", "A Will save. The DC is the high DC for the creature's level.")
    struct = _family(_grant(ability))
    other = {**ability, "text": "A different Howl."}
    copies = [copy.deepcopy(a) for a in (ability, other, ability)]
    struct["sections"][0]["abilities"] = copies
    _run(struct)
    assert ability["saving_throw"][0]["save_type"] == "Will"
    assert copies == [ability, other, ability]


@pytest.mark.parametrize("depth", [1, 2])
def test_a_subtype_gets_its_own_fill(depth):
    text = "Attempt a Will save with a hard DC for its level."
    subtype = {"changes": [{"text": "x", "effects": [_grant(_ability("Bane", text))]}]}
    top = subtype if depth == 1 else {"subtypes": [subtype]}
    changes = _run(_family(subtypes=[top]))
    assert len(changes) == 1
    assert subtype["changes"][-1]["effects"][0]["operation"] == "fill"


@pytest.mark.parametrize(
    "text, error",
    [
        ("Attempt a Will save (use a DC based on the monster's level).", "cannot read"),
        ("Attempt a Will save. Its DCs are those of its level.", "cannot read"),
        ("A Will save for its level using the DCs by Level table.", "cannot read"),
        ("Attempt a Will save against a level-based DC.", "cannot read"),
        ("A Will save or a Reflex save with a hard DC for its level.", "which save"),
        ("A Fortitude or Will save with a hard DC for its level.", "which save"),
        ("A Fortitude, Reflex, or Will save, hard DC for its level.", "which save"),
        ("Fortitude and Will saves with a hard DC for its level.", "which save"),
        ("It uses a hard DC for its level.", "which save"),
        ("A Will save, high DC for its level or hard DC for its level.", "cannot read"),
        ("A Will save, high DC for its level or a DC 2 above its level.", "cannot read"),
        ("A Will save, a DC 2 above its level or high DC for its level.", "cannot read"),
        ("A Will save, standard DC for its level – 2.", "cannot read"),
        ("A Will save, standard DC for its level - 10.", "cannot read"),
        ("A Will save, standard DC for its level + 2.", "cannot read"),
        ("A Will save, standard DC for its level minus 1.", "cannot read"),
        ("A Will save, standard DC for its level plus 1.", "cannot read"),
        ("A Will save, standard DC for its level (-2).", "cannot read"),
        ("A Will save, standard DC for its level, minus 2.", "cannot read"),
        ("A Will save, standard DC for its level reduced by 2.", "cannot read"),
        ("A Will save, standard DC for its level - 1 (-2).", "cannot read"),
        ("A Will save, standard DC for its level − 1.", "cannot read"),
        ("A Will save, very hard DC for its level.", "cannot read"),
        ("A Will save, incredibly hard DC for its level.", "cannot read"),
        ("A Will save, high DC for its level – 1.", "high DC for its level – 1"),
        ("A Will save, hard DC for its level. Or a standard DC for its level.", "2 DC sentences"),
    ],
)
def test_wording_the_pass_cannot_read_fails(text, error):
    with pytest.raises(AssertionError, match=error):
        _run(_family(_grant(_ability("Howl", text))))


@pytest.mark.parametrize(
    "section, error",
    [
        (f"{FAMILY_RULE} {FAMILY_RULE.replace('the DC', 'the high spell DC')}", "2 DC sentences"),
        ("All of its abilities use a high DC for the ghoul's level.", "cannot read"),
        ("These abilities use a high DC for the ghoul's level.", "cannot read"),
        (FAMILY_RULE.replace("level.", "level – 2."), "cannot read"),
        (FAMILY_RULE.replace("the DC", "the hard spell DC"), "cannot read"),
        (FAMILY_RULE.replace("level.", "level or a hard DC for its level."), "cannot read"),
    ],
)
def test_a_family_sentence_the_pass_cannot_read_fails(section, error):
    with pytest.raises(AssertionError, match=error):
        _run(_family(section=section))


def test_the_family_sentence_gives_a_dc_to_a_save_with_no_wording_of_its_own():
    save = _save("Fort", "Fortitude")
    ability = _ability("Paralysis", "The target can't move.", saving_throw=[copy.deepcopy(save)])
    changes = _run(_family(_grant(ability), section=FAMILY_RULE))
    assert ability["saving_throw"] == [save]
    assert [c["text"] for c in changes[1:]] == [FAMILY_RULE]


@pytest.mark.parametrize("field", ["text", "effect", "failure"])
def test_the_family_sentence_covers_a_save_only_the_universal_rule_prints(field):
    rule = {field: "It must succeed at a Fortitude save."}
    ability = _ability("Stench", "", universal_monster_ability=rule)
    _run(_family(_grant(ability), section=FAMILY_RULE))
    assert ability["saving_throw"] == [_save("Fort", FAMILY_RULE)]


@pytest.mark.parametrize("universal", [None, "text", "effect"])
@pytest.mark.parametrize("text", ["Attempt a Fortitude check.", "Will negates.", "Roll Reflex."])
def test_a_save_in_words_the_pass_cannot_read_fails_under_the_family_sentence(text, universal):
    fields = {"universal_monster_ability": {universal: text}} if universal else {}
    ability = _ability("Howl", "It howls." if universal else text, **fields)
    assert len(_run(_family(_grant(copy.deepcopy(ability))))) == 1
    with pytest.raises(AssertionError, match="a save this pass cannot read"):
        _run(_family(_grant(ability), section=FAMILY_RULE))


def test_a_family_with_both_kinds_of_sentence_fails():
    struct, _ = _raised("Divine Warden", "If the creature")
    struct["sections"][0]["text"] = FAMILY_RULE
    with pytest.raises(AssertionError, match="2 DC rules for all abilities"):
        _run(struct)


@pytest.mark.parametrize("nested", [False, True])
def test_a_rule_under_failure_or_in_a_stage_counts(nested):
    text = "It tries a Will save with a high DC for its level."
    fields = {"stages": [{"name": "Stage 1", "text": text}]} if nested else {"failure": text}
    ability = _ability("Howl", "", **fields)
    _run(_family(_grant(ability)))
    assert ability["saving_throw"] == [_save("Will", text)]


def test_saving_throw_is_a_save_too():
    text = "A Reflex saving throw with a high DC for its level."
    ability = _ability("Howl", text)
    _run(_family(_grant(ability)))
    assert ability["saving_throw"] == [_save("Ref", text)]


@pytest.mark.parametrize(
    "end",
    [
        "",
        ";",
        ")",
        " (GM Core 121).",
        " and fall.",
        ", and fall.",
        " for it.",
        " on the table.",
        " from the table.",
        " or fall.",
    ],
)
def test_what_print_puts_after_a_rule_is_read(end):
    assert (
        len(_run(_family(_grant(_ability("A", f"A Will save, hard DC for its level{end}"))))) == 2
    )


def test_a_level_after_the_rule_that_is_not_a_dcs_is_no_second_rule():
    """Failed Prophet"""
    text = (
        "Each attempts a Reflex save. The save DC uses the high spell DC for the prophet's level"
        " and the unlimited use area damage for the prophet's level."
    )
    assert len(_run(_family(_grant(_ability("Doom", text))))) == 2


def test_all_and_abilities_in_two_clauses_are_no_family_rule():
    section = "All ghouls are hungry; one of the abilities has a high DC for its level."
    assert len(_run(_family(section=section))) == 1


def test_a_section_about_all_abilities_without_a_dc_is_no_rule():
    assert len(_run(_family(section="All of its abilities are magical."))) == 1


@pytest.mark.parametrize("which", ["any", "each", "every"])
def test_a_family_sentence_can_start_with_other_words(which):
    section = f"For {which} ability it uses a high DC for the ghoul's level."
    with pytest.raises(AssertionError, match="cannot read"):
        _run(_family(section=section))


def test_a_dc_only_the_universal_rule_gives_is_not_the_abilitys():
    rule = {"text": "Attempt a Will save with a hard DC for its level."}
    ability = _ability("Howl", "A shriek.", universal_monster_ability=rule)
    assert len(_run(_family(_grant(ability)))) == 1


@pytest.mark.parametrize("depth", [0, 1, 2])
def test_a_dc_by_level_in_a_change_fails(depth):
    struct = _family()
    part = {"changes": [{"text": "With no DCs, use the high DC for its level."}]}
    for _ in range(depth):
        part = {"subtypes": [part]}
    struct["monster_family"].update(part)
    with pytest.raises(AssertionError, match="in a change this pass cannot read"):
        _run(struct)


@pytest.mark.parametrize(
    "text, universal, section, fails",
    [
        ("A Will save, hard DC for its level.", "", "", True),
        ("A Will save.", "", FAMILY_RULE, True),
        ("x", "A Will save.", FAMILY_RULE, True),
        ("A Will save.", "", "", False),
        ("x", "", FAMILY_RULE, False),
    ],
)
@pytest.mark.parametrize("grant", ["source", "add_item", "picked add_item", "subtype add_item"])
def test_a_grant_the_pass_gives_no_dc_must_not_need_one(grant, text, universal, section, fails):
    bully = _ability("Bully", text, universal_monster_ability={"text": universal})
    add = {"operation": "add_item", "target": AUTOMATIC, "item": bully}
    if grant == "source":
        add = {"operation": "add_items", "target": AUTOMATIC, "source": "$.abilities[0]"}
    if grant == "picked add_item":
        add = {"operation": "select", "target": AUTOMATIC, "selection": {"options": [add]}}
    struct = _family(add, section=section)
    if grant == "source":
        struct["monster_family"]["abilities"] = [bully]
    if grant == "subtype add_item":
        change = struct["monster_family"]["changes"][0]
        struct["monster_family"]["subtypes"] = [{"changes": [{**change, "effects": [add]}]}]
        change["effects"] = []
    if not fails:
        assert len(_run(struct)) == 1
        return
    with pytest.raises(AssertionError, match="cannot place"):
        _run(struct)


def test_a_grant_that_names_no_ability_must_not_lose_the_dc_of_a_changes_ability():
    add = {"operation": "add_items", "target": AUTOMATIC, "source": "$.changes[*].abilities"}
    struct = _family(add)
    bully = _ability("Bully", "A Will save, hard DC for its level.")
    struct["monster_family"]["changes"][0]["abilities"] = [bully]
    with pytest.raises(AssertionError, match="cannot place"):
        _run(struct)


def test_the_abilitys_own_save_wins_over_the_universal_rules():
    rule = {"text": "Attempt a Fortitude save."}
    text = "A Will save with a hard DC for its level."
    ability = _ability("Howl", text, universal_monster_ability=rule)
    _run(_family(_grant(ability)))
    assert [s["save_type"] for s in ability["saving_throw"]] == ["Will"]


def test_a_links_text_is_not_a_second_sentence():
    link = {"name": "hard DC for its level"}
    ability = _ability("Howl", "A Will save with a hard DC for its level.", links=[link])
    assert len(_run(_family(_grant(ability)))) == 2


def test_only_a_subtype_may_grant_a_section():
    source = "$.sections[?(@.name=='S')].abilities"
    with pytest.raises(AssertionError, match="cannot read"):
        _run(_family({"operation": "add_items", "target": AUTOMATIC, "source": source}))


def test_a_subtype_that_grants_a_section_is_left_alone():
    source = "$.sections[?(@.name=='S')].abilities"
    add = {"operation": "add_items", "target": AUTOMATIC, "source": source}
    ability = _ability("Howl", "A Will save, hard DC for its level.")
    subtype = {"changes": [{"text": "x", "effects": [add], "abilities": [ability]}]}
    before = copy.deepcopy(subtype)
    _run(_family(subtypes=[subtype]))
    assert subtype == before


def test_the_family_sentence_covers_subtypes():
    paralysis = _ability("Paralysis", "It must succeed at a Fortitude save.")
    subtype = {"changes": [{"text": "x", "effects": [_grant(paralysis)]}]}
    _run(_family(section=FAMILY_RULE, subtypes=[subtype]))
    assert subtype["changes"][-1]["text"] == FAMILY_RULE


def test_abilities_with_the_same_sentence_share_a_change():
    rule = "Use the high DC for its level."
    howl, bane = (_ability(n, f"Attempt a Will save. {rule}") for n in ("Howl", "Bane"))
    changes = _run(_family(_grant(howl), _grant(bane)))
    assert [c["text"] for c in changes[1:]] == [rule]
    assert [e["target"] for e in changes[1]["effects"]] == [
        f"{OFFENSE}[?(@.name=='{n}')].ability.saving_throw[*].dc" for n in ("Howl", "Bane")
    ]


@pytest.mark.parametrize("section", ["", FAMILY_RULE])
def test_an_ability_granted_twice_gets_one_save_and_a_fill_in_each_place(section):
    text = "A Fortitude save." if section else "A Fortitude save, hard DC for its level."
    ability = _ability("Stench", text)
    changes = _run(_family(_grant(ability), _grant(ability, AUTOMATIC), section=section))
    assert len(ability["saving_throw"]) == 1
    assert len(changes[1]["effects"]) == 2


def test_the_rule_can_be_in_the_effect_field_after_a_semicolon():
    ability = _ability("Howl", "", effect="Each attempts a Will save; use a high DC for its level.")
    _run(_family(_grant(ability)))
    assert ability["saving_throw"] == [_save("Will", "use a high DC for its level.")]


def test_a_hyphen_is_a_minus_too():
    ability = _ability("Curse", "A Will save, standard DC for its level - 1.")
    changes = _run(_family(_grant(ability)))
    assert changes[1]["effects"][0]["value_from"].endswith("| dc_for_level - 1")


@pytest.mark.parametrize("index", [0, -1])
def test_a_numeric_index_in_the_target_fails(index):
    ability = _ability("Bane", "A Will save, hard DC for its level.")
    grant = _grant(ability, f"$.offense.x[{index}].y")
    with pytest.raises(AssertionError, match="numeric index"):
        _run(_family(grant))


def test_a_number_where_print_gives_a_rule_fails():
    ability = _ability(
        "Howl", "Use a high DC for its level.", saving_throw=[_save("Will", "DC 44", dc=44)]
    )
    with pytest.raises(AssertionError, match="a rule, the save a number"):
        _run(_family(_grant(ability)))


def test_a_rule_dc_that_is_not_a_saves_is_left_alone():
    spells = _ability("Divine Innate Spells", "They use a high DC for their level.")
    flaw = _ability("Operational Flaw", "A Perception check against the hard DC of its level.")
    queen = _ability(
        "Tied to the Land",
        "Using her Spell DC with a counteract level equal to the highest-level spell.",
    )
    before = copy.deepcopy([spells, flaw, queen])
    changes = _run(_family(_grant(spells), _grant(flaw), _grant(queen)))
    assert [spells, flaw, queen] == before
    assert len(changes) == 1


NO_DCS = (
    "didn't have any listed DCs, use the moderate DC for a creature of its level "
    "for any new abilities that require a DC."
)


def _raised(name, start):
    burst = _ability("Divine Destruction", "Each creature must attempt a Will save.")
    struct = _family(_grant(burst, AUTOMATIC), _grant(_ability("Faith Bound", "It can't attack.")))
    struct["monster_family"]["name"] = name
    raise_dcs = {"text": f"- Increase DCs by 1. {start} {NO_DCS}", "effects": []}
    struct["monster_family"]["changes"].insert(0, raise_dcs)
    return struct, burst


def test_a_divine_warden_takes_the_moderate_dc_or_the_highest_the_creature_had():
    struct, burst = _raised("Divine Warden", "If the creature")
    changes = _run(struct)
    assert burst["saving_throw"] == [_save("Will", f"If the creature {NO_DCS}")]
    save = f"{AUTOMATIC}[?(@.name=='Divine Destruction')].saving_throw"
    highest = [
        "$.offense.offensive_actions[*].spells.saving_throw.dc | max",
        "$.defense.automatic_abilities[*].saving_throw[?(@.save_type != 'Flat Check')].dc | max",
        "$.defense.reactive_abilities[*].saving_throw[?(@.save_type != 'Flat Check')].dc | max",
        "$.offense.offensive_actions[*].ability.saving_throw[?(@.save_type != 'Flat Check')].dc | max",
        "$.interaction_abilities[*].saving_throw[?(@.save_type != 'Flat Check')].dc | max",
    ]
    moderate = {
        "value_from": "$.creature_type.level | moderate_spell_dc_for_level",
        "conditional": "base_has_no_dc",
    }
    assert changes[2]["effects"] == [
        *(
            {"operation": "fill", "target": f"{save}[*].dc", **value}
            for value in (moderate, *({"value_from": v} for v in highest))
        ),
        # Of two raise_to effects with one target the engine applies only the first
        *(
            {"operation": "raise_to", "target": f"{save}[?(@.dc > {n})].dc", "value_from": v}
            for n, v in enumerate(highest[1:])
        ),
    ]


def test_a_floodslain_ability_does_not_need_the_sentence():
    struct, burst = _raised("Floodslain Creature", "If the base creature")
    assert len(_run(struct)) == 2
    assert "saving_throw" not in burst


def test_a_divine_warden_without_the_sentence_fails():
    struct, _ = _raised("Divine Warden", "If the creature")
    del struct["monster_family"]["changes"][0]
    with pytest.raises(AssertionError, match="0 sentences on a creature without DCs"):
        _run(struct)


def test_a_dc_that_was_no_save_and_has_one_now_fails():
    flaw = _ability("Operational Flaw", "A flaw.", saving_throw=[_save("Will", "Will")])
    with pytest.raises(AssertionError, match="has a save now"):
        _run(_family(_grant(flaw)))


def test_the_sentence_in_an_unknown_family_fails():
    struct, _ = _raised("Test", "If the creature")
    with pytest.raises(AssertionError, match="1 sentences on a creature without DCs"):
        _run(struct)


# ---- the order: the DC is the new level's, and the family's own +1 is not added to it

_MODERATE = {4: 18, 5: 19, 6: 21}  # spell DC table


def _apply(changes, level):
    """The three operations that decide the number, in the order of the changes."""
    dc = None
    for effect in (e for c in changes for e in c["effects"]):
        if effect["operation"] == "fill":
            dc = _MODERATE[level] if dc is None else dc
        elif effect["target"] == "$.creature_type.level":
            level += effect["value"]
        elif effect["target"].endswith("saving_throw[*].dc") and dc is not None:
            dc += effect["value"]
    return level, dc


def _adjust(target, category):
    effect = {"operation": "adjustment", "target": target, "value": 1}
    return {"text": "+1", "change_category": category, "effects": [effect]}


@pytest.mark.parametrize("level_first", [True, False], ids=["ghoul", "werecreature"])
def test_the_dc_is_the_tables_for_the_new_level(level_first):
    text = "Fortitude DC is the moderate spell DC for the werecreature's new level."
    struct = _family(_grant(_ability("Curse", text)))
    level = _adjust("$.creature_type.level", "level")
    dcs = _adjust(f"{OFFENSE}[*].ability.saving_throw[*].dc", "combat_stats")
    gains = struct["monster_family"]["changes"]
    gains[:] = [level, dcs, *gains] if level_first else [dcs, *gains, level]
    changes = _run(struct)
    assert changes[-1]["effects"][0]["operation"] == "fill"
    assert _apply(changes, 4) == (5, 19)


_SPELL_DC = "$.offense.offensive_actions[*].spells.saving_throw.dc | max"


@pytest.mark.parametrize(
    "text, save_type, basic, value_from",
    [
        ("A Fortitude save against the lich's spell DC – 4.", "Fort", False, f"{_SPELL_DC} - 4"),
        (
            "A Fortitude save against the lich's spell DC - 2 or worse.",
            "Fort",
            False,
            f"{_SPELL_DC} - 2",
        ),
        (
            "A basic Reflex save with a DC of the worm that walks’s spell DC – 2.",
            "Ref",
            True,
            f"{_SPELL_DC} - 2",
        ),
        ("A basic Reflex save against the woodblessed's spell DC.", "Ref", True, _SPELL_DC),
        ("A Will save against the lich's spell DC;", "Will", False, _SPELL_DC),
        ("A Will save against the lich's spell DC", "Will", False, _SPELL_DC),
        (
            "A Fortitude save against the lich's Reflex DC.",
            "Fort",
            False,
            "$.defense.saves.ref.value | max + 10",
        ),
        (
            "A Fortitude save against the floodslain's Will DC.",
            "Fort",
            False,
            "$.defense.saves.will.value | max + 10",
        ),
        (
            "A basic Reflex save against the floodslain's Fortitude DC.",
            "Ref",
            True,
            "$.defense.saves.fort.value | max + 10",
        ),
        (
            "A basic Will save (DC equal to the dragon’s Destiny Breath DC).",
            "Will",
            True,
            "$.offense.offensive_actions[?(@.name=='Destiny Breath')].ability.saving_throw[*].dc | max",
        ),
    ],
)
def test_a_dc_can_come_from_another_dc(text, save_type, basic, value_from):
    ability = _ability("Test", text)
    changes = _run(_family(_grant(ability)))
    save = {"basic": True} if basic else {}
    assert ability["saving_throw"] == [_save(save_type, text, **save)]
    assert changes[-1]["effects"] == [
        {
            "operation": "fill",
            "target": f"{OFFENSE}[?(@.name=='Test')].ability.saving_throw[*].dc",
            "value_from": value_from,
        }
    ]


def test_an_aura_that_names_no_save_still_gets_its_dc():
    text = "DC equal to the siabrae's spell DC – 4."
    ability = _ability("Miasma", text)
    grant = _grant(ability, AUTOMATIC)
    changes = _run(_family(grant, grant))
    save = _save("", text)
    del save["save_type"]
    assert ability["saving_throw"] == [save]
    assert changes[-1]["effects"][0]["value_from"] == f"{_SPELL_DC} - 4"


def test_an_aura_that_names_no_save_and_no_dc_the_pass_can_read_fails():
    ability = _ability("Miasma", "DC equal to the siabrae's class DC – 4.")
    with pytest.raises(AssertionError, match="cannot read"):
        _run(_family(_grant(ability, AUTOMATIC)))


def test_an_aura_that_names_a_save_now_fails():
    ability = _ability("Miasma", "A Fortitude save, DC equal to the siabrae's spell DC – 4.")
    with pytest.raises(AssertionError, match="which save"):
        _run(_family(_grant(ability, AUTOMATIC)))


@pytest.mark.parametrize("breath", ["Breath Weapon", "breath ability"])
def test_the_breath_is_looked_for_by_every_name_and_breath_weapon_first(breath):
    effect = f"A Fortitude save with the same DC as the ravener's {breath}."
    ability = _ability("Consume Soul", "", effect=effect)
    fills = _run(_family(_grant(ability)))[-1]["effects"]
    assert ability["saving_throw"] == [_save("Fort", effect)]
    assert len({f["target"] for f in fills}) == 1
    assert [f["value_from"] for f in fills] == [
        f"{OFFENSE}{name_filter(name)}.ability.saving_throw[*].dc | max" for name in BREATHS
    ]
    assert BREATHS[0] == "Breath Weapon"
    assert len(set(BREATHS)) == len(BREATHS)
    # The Manifestation of Dahak's two: the DC is Dragonstorm Breath's
    assert "Dragonstorm Breath" in BREATHS and "Focused Breath Weapon" not in BREATHS


def test_a_picked_ability_carries_every_breath_fill():
    ability = _ability("Test", "A Will save with the same DC as the ravener's Breath Weapon.")
    option = {"name": "Test", "effects": [_grant(ability)]}
    select = {"operation": "select", "selection": {"options": [option]}}
    assert len(_run(_family(select))) == 1
    assert [e["operation"] for e in option["effects"]] == ["add_items"] + ["fill"] * len(BREATHS)


@pytest.mark.parametrize(
    "text, error",
    [
        ("A Will save against the lich's spell DC + 2.", "cannot read"),
        ("A Will save against the lich's spell DC minus 2.", "cannot read"),
        ("A Will save against the lich's class DC.", "cannot read"),
        ("A Will save against the lich’s class DC.", "cannot read"),
        ("A Will save against the lich's DC.", "cannot read"),
        ("A Will saving throw against the lich's class DC.", "cannot read"),
        ("Will Save against the lich's class DC.", "cannot read"),
        ("A Will save with a DC of 10 plus its Will modifier.", "cannot read"),
        ("A Will save using the lich's highest class or DC.", "cannot read"),
        ("A Will save against the worm that walks' DC.", "cannot read"),
        ("A Will save against the lich's spell-like DC.", "cannot read"),
        ("Will saves against the lich's class DC.", "cannot read"),
        ("A Will save. Such saves have DCs equal to the lich's.", "cannot read"),
        ("A Will save with the same DC as its aura.", "cannot read"),
        ("A Will save with a DC equal to the dragon's Fiery Roar.", "cannot read"),
        ("A Will save with a DC equal to the dragon's Perception DC.", "cannot read"),
        ("A Will save against the lich's spell DC or a hard DC for its level.", "a second DC"),
        ("A Will save against the lich's spell DC or the DC by its aura.", "a second DC"),
        ("A Will save against the lich's spell DC or 30.", "cannot read"),
        ("A Will save against the lich's spell DC or the lich's class DC.", "cannot read"),
        ("A save against the lich's spell DC.", "which save"),
        ("A Fortitude or Will save against the lich's spell DC.", "which save"),
        ("A Will save against the lich's spell DC. Or a hard DC for its level.", "2 DC sentences"),
        ("A Will save, hard DC for its level, or against the lich's class DC.", "cannot read"),
    ],
)
def test_a_dc_from_another_dc_the_pass_cannot_read_fails(text, error):
    with pytest.raises(AssertionError, match=error):
        _run(_family(_grant(_ability("Test", text))))


def test_a_grant_that_gets_no_fill_must_not_take_its_dc_from_another():
    ability = _ability("Test", "A Will save against the lich's spell DC.")
    effect = {"operation": "add_item", "target": OFFENSE, "item": ability}
    with pytest.raises(AssertionError, match="cannot place"):
        _run(_family(effect))


@pytest.mark.parametrize(
    "text",
    [
        "An Athletics check against the victim's Fortitude DC.",
        "Rolling against the jiang-shi's Perception DC.",
        "A curse that uses the Will save DC as the counteract DC.",
        "A Perception check against the strigoi's Reflex DC is enough.",
    ],
)
def test_a_check_against_a_dc_is_not_a_save(text):
    ability = _ability("Test", text)
    assert len(_run(_family(_grant(ability)))) == 1
    assert "saving_throw" not in ability


def test_the_creature_parser_checks_the_dcs_after_the_pass_that_finds_its_saves():
    order = ["ability_enrichment_pass", "breath_dc_pass", "dc_place_pass"]
    assert [c for c in _calls(_finish_creature) if c in order] == order


def test_a_save_with_no_type_fails():
    save = _save("", "")
    del save["save_type"]
    ability = _ability("Test", "Uses a hard DC for its level.", saving_throw=[save])
    with pytest.raises(AssertionError, match="not named"):
        _run(_family(_grant(ability)))


def _dragon(name, *abilities):
    actions = [
        {
            "offensive_action_type": "ability",
            "ability": _ability(
                name,
                "",
                saving_throw=[_save("Ref", "", **({"dc": dc} if dc else {})) for dc in dcs],
            ),
        }
        for dcs in abilities
    ]
    return {"name": "Dragon", "stat_block": {"offense": {"offensive_actions": actions}}}


@pytest.mark.parametrize(
    "name, abilities, fails",
    [
        ("Breath Weapon", [(44, 42)], False),
        ("Breath Weapon", [(42, 44)], True),
        ("Breath Weapon", [(42,), (44,)], True),
        ("Pyre Breath", [(42, 44)], True),
        ("Breath Weapon", [()], False),
        ("Breath Weapon", [(None,)], False),
        ("Breath Weapon", [(44, None)], False),
        ("Breath Weapon", [(None, 44)], True),
        ("Tail Lash", [(42, 44)], False),
    ],
)
def test_a_breath_whose_highest_dc_is_not_its_own_fails(name, abilities, fails):
    dragon = _dragon(name, *abilities)
    if not fails:
        return breath_dc_pass(dragon)
    with pytest.raises(AssertionError, match=name):
        breath_dc_pass(dragon)


@pytest.mark.parametrize(
    "first, second, fails",
    [((), (44,), True), ((None,), (44,), True), ((42,), (44,), False), ((), (), False)],
)
def test_a_breath_with_no_dc_may_not_leave_it_to_a_second_breath(first, second, fails):
    dragon = _dragon("Pyre Breath", second)
    actions = dragon["stat_block"]["offense"]["offensive_actions"]
    actions += _dragon("Breath Weapon", first)["stat_block"]["offense"]["offensive_actions"]
    if not fails:
        return breath_dc_pass(dragon)
    with pytest.raises(AssertionError, match="a second breath has"):
        breath_dc_pass(dragon)


def test_a_breath_outside_the_offensive_actions_fails():
    """The fill reads only the offensive actions."""
    dragon = _dragon("Pyre Breath", (44,))
    breath = {**_ability("Breath Weapon", ""), "subtype": "ability"}
    dragon["stat_block"]["defense"] = {"reactive_abilities": [breath]}
    with pytest.raises(AssertionError, match="Breath Weapon is reactive"):
        breath_dc_pass(dragon)


def _with_dc(*path, save_type="Will"):
    """A creature with one save at `path`, where None is a list."""
    obj = [{"dc": 20, "save_type": save_type}]
    if path[-1] == "spells":
        (obj,) = obj
    obj = {"saving_throw": obj}
    for key in reversed(path):
        obj = [obj] if key is None else {key: obj}
    return {"name": "Test", "stat_block": obj}


@pytest.mark.parametrize(
    "path",
    [
        ("offense", "offensive_actions", None, "spells"),
        ("offense", "offensive_actions", None, "ability"),
        ("defense", "automatic_abilities", None),
        ("defense", "reactive_abilities", None),
        ("interaction_abilities", None),
        # not a DC that a change to the creature's DCs raises
        ("creature_type", "family"),
    ],
)
def test_a_dc_where_the_rules_for_dcs_read_passes(path):
    dc_place_pass(_with_dc(*path))


@pytest.mark.parametrize(
    "path",
    [
        ("defense", "hitpoints", None, "automatic_abilities", None),
        ("statistics", "languages", "communication_abilities", None),
        ("senses", "special_senses", None),
    ],
)
def test_a_dc_that_no_rule_for_dcs_reads_fails(path):
    with pytest.raises(AssertionError, match=rf"Test: a DC in a place .*{path[-2]}"):
        dc_place_pass(_with_dc(*path))
    dc_place_pass(_with_dc(*path, save_type="Flat Check"))


@pytest.mark.parametrize("basic", [{}, {"basic": True}])
def test_a_save_that_is_not_named_fails(basic):
    save = {"type": "stat_block_section", "subtype": "save_dc", "text": "", **basic}
    ability = _ability("Test", "It uses a hard DC for its level.", saving_throw=[save])
    with pytest.raises(AssertionError, match="a save that is not named"):
        _run(_family(_grant(ability)))


def test_a_breath_with_no_save_passes():
    """The Iron Golem's gives its poison's save, not its own."""
    dragon = _dragon("Breath Weapon", ())
    del dragon["stat_block"]["offense"]["offensive_actions"][0]["ability"]["saving_throw"]
    breath_dc_pass(dragon)


def test_a_breath_with_no_dc_may_not_leave_it_to_a_third_breath():
    dragon = _dragon("Breath Weapon", ())
    actions = dragon["stat_block"]["offense"]["offensive_actions"]
    for name, dcs in zip(BREATHS[1:3], [(), (44,)], strict=True):
        actions += _dragon(name, dcs)["stat_block"]["offense"]["offensive_actions"]
    with pytest.raises(AssertionError, match="a second breath has"):
        breath_dc_pass(dragon)


@pytest.mark.parametrize(
    "text, save_type, basic, source",
    [
        (
            "Each must attempt a Will save with a DC equal to the dragon's Frightful Presence.",
            "Will",
            False,
            f"{AUTOMATIC}[?(@.name=='Frightful Presence')].saving_throw[*].dc | max",
        ),
        (
            "It attempts a Will save with a DC equal to the DC of the dragon's Captivating Display.",
            "Will",
            False,
            f"{OFFENSE}[?(@.name=='Captivating Display')].ability.saving_throw[*].dc | max",
        ),
        (
            "Each takes slashing damage equal to the dragon's Avalanche Breath (with a basic "
            "Reflex save of the same DC).",
            "Ref",
            True,
            f"{OFFENSE}[?(@.name=='Avalanche Breath')].ability.saving_throw[*].dc | max",
        ),
        *(
            (
                f"It takes damage equal to the dragon's Avalanche Breath (with a basic {save} "
                "save of the same DC).",
                short,
                True,
                f"{OFFENSE}[?(@.name=='Avalanche Breath')].ability.saving_throw[*].dc | max",
            )
            for save, short in (("Fortitude", "Fort"), ("Will", "Will"))
        ),
    ],
)
def test_a_dc_named_by_the_dragons_own_ability(text, save_type, basic, source):
    ability = _ability("Repelling Blast", text)
    fills = _run(_family(_grant(ability)))[-1]["effects"]
    assert [f["value_from"] for f in fills] == [source]
    (save,) = ability["saving_throw"]
    assert (save["save_type"], save.get("basic", False)) == (save_type, basic)


def test_damage_equal_to_a_breath_gives_no_dc_unless_the_save_has_the_same():
    text = "It takes slashing damage equal to the dragon's Avalanche Breath and falls."
    ability = _ability("Repelling Blast", text)
    assert len(_run(_family(_grant(ability)))) == 1
    assert "saving_throw" not in ability


def test_an_escape_dc_is_not_a_save():
    text = "It is grabbed, with an Escape DC equal to the DC of the dragon's Hydraulic Breath."
    ability = _ability("Grasping Waves", text)
    assert len(_run(_family(_grant(ability)))) == 1
    assert "saving_throw" not in ability


def test_the_text_of_a_dc_names_the_spell_dc_table_only_for_its_columns():
    texts = [level_dc_text(c) for c in ("high", "moderate", "standard", "hard")]
    assert texts == [
        "high spell DC for its level",
        "moderate spell DC for its level",
        "standard DC for its level",
        "hard DC for its level",
    ]


@pytest.mark.parametrize("column", ["hihg", None])
def test_an_unknown_dc_fails(column):
    with pytest.raises(AssertionError, match="no such DC"):
        level_dc_text(column)
