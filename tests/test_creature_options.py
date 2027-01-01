"""Printed creature options (PFSRD2-Parser-4xjv)."""

import copy
import types

import jsonschema
import pytest

import pfsrd2.creatures as creatures
from pfsrd2 import creature_options as co
from pfsrd2 import printed_strikes
from pfsrd2.creatures import _take_option_source, sidebar_abilities_pass
from pfsrd2.schema import get_schema

PUPPETS = ("puppets", "Manipulate Puppets")
REMOVE_PUPPETS = co.remove("Manipulate Puppets", co.OA)


def _ability(name, **kw):
    return {
        "type": "stat_block_section",
        "subtype": "ability",
        "name": name,
        "ability_type": "ability",
        **kw,
    }


def _oa(name, weapon=None):
    if weapon:
        return {
            "name": name,
            "subtype": "offensive_action",
            "offensive_action_type": "attack",
            "attack": {"weapon": weapon},
        }
    return {
        "name": name,
        "subtype": "offensive_action",
        "offensive_action_type": "ability",
        "ability": _ability(name),
    }


def _struct(sections, aonid=99999):
    stat_block = {
        "offense": {
            "offensive_actions": [_oa("Melee", "jaws"), _oa("Ranged", "spike"), _oa("Spike Volley")]
        },
        "defense": {
            "automatic_abilities": [_ability("Frightful Presence")],
            "hitpoints": [{"hp": 10}, {"hp": 5}],
        },
    }
    return {
        "name": "Test",
        "aonid": aonid,
        "game-obj": "Monsters",
        "stat_block": stat_block,
        "sections": sections,
    }


def _sidebar(name, abilities=(), text="Lead-in sentence.", **kw):
    return {
        "name": name,
        "type": "section",
        "subtype": "sidebar",
        "text": text,
        "abilities": list(abilities),
        **kw,
    }


def _option(*effects, **kw):
    return {"id": "opt", "name": "Box", "changes": [co.change("print", *effects)], **kw}


def _build(struct, *effects, **kw):
    return co.build_options(struct, [_option(*effects, **kw)])[0]


def test_a_sidebar_beats_a_plain_section_of_the_same_name():
    plain = {"name": "Box", "type": "section", "text": "plain"}
    side = _sidebar("Box")
    assert co.find_source([plain, {"name": "X", "sections": [side]}], "Box") is side


def test_a_plain_section_is_taken_when_no_sidebar_has_the_name():
    plain = {"name": "Box", "type": "section"}
    assert co.find_source([{"name": "X", "sections": [plain]}], "Box") is plain


@pytest.mark.parametrize("sections", [[], [_sidebar("Box"), _sidebar("Box")]])
def test_no_match_or_two_matches_fail(sections):
    with pytest.raises(AssertionError, match="sections match"):
        co.find_source(sections, "Box")


def test_names_are_stripped_before_matching():
    side = _sidebar(" Box")
    assert co.find_source([side], "Box") is side


def test_resolve_follows_a_filter_and_a_wildcard():
    sb = _struct([])["stat_block"]
    assert co.resolve(sb, "$.offense.offensive_actions[?(@.attack.weapon=='spike')].name") == [
        "Ranged"
    ]
    assert co.resolve(sb, "$.defense.hitpoints[*].hp") == [10, 5]
    assert co.resolve(sb, "$.defense.hitpoints[*].resistances") == []


def test_resolve_refuses_a_path_it_does_not_read():
    with pytest.raises(AssertionError, match="unsupported path"):
        co.resolve({}, "$.a[0]")


def test_add_copies_the_printed_ability_with_its_category():
    printed = _ability("Venom", text="t")
    opt = _build(_struct([_sidebar("Box", [printed])]), co.add("Venom", co.OA))
    item = opt["changes"][0]["effects"][0]["item"]
    assert item == {**printed, "ability_category": "offensive"} and item is not printed
    assert opt["text"] == "Lead-in sentence."


def test_add_of_an_unprinted_ability_fails():
    with pytest.raises(AssertionError, match="not printed"):
        _build(_struct([_sidebar("Box")]), co.add("Venom", co.OA))


def test_add_of_a_name_already_in_the_list_fails():
    struct = _struct([_sidebar("Box", [_ability("Frightful Presence")])])
    with pytest.raises(AssertionError, match="already in"):
        _build(struct, co.add("Frightful Presence", co.AUTO))


def test_add_after_removing_the_same_name_passes():
    struct = _struct([_sidebar("Box", [_ability("Frightful Presence")])])
    _build(struct, co.remove("Frightful Presence", co.AUTO), co.add("Frightful Presence", co.AUTO))


def test_remove_of_a_name_not_on_the_creature_fails():
    with pytest.raises(AssertionError, match="remove_item 'Rev Up'"):
        _build(_struct([_sidebar("Box")]), co.remove("Rev Up", co.OA))


def test_replace_of_a_target_that_finds_nothing_fails():
    with pytest.raises(AssertionError, match="finds nothing"):
        _build(
            _struct([_sidebar("Box")]),
            co.replace(f"{co.OA}[?(@.attack.weapon=='blade')].attack.damage", []),
        )


def test_add_item_creates_a_missing_list_but_needs_its_parent():
    opt = _build(_struct([_sidebar("Box")]), co.add_item(co.RES, {"name": "physical"}))
    assert opt["changes"][0]["effects"][0] == {
        "operation": "add_item",
        "target": co.RES,
        "item": {"name": "physical"},
    }
    with pytest.raises(AssertionError, match="finds nothing"):
        _build(_struct([_sidebar("Box")]), co.add_item("$.nothing.here", {}))


def test_a_strike_is_added_once_per_weapon():
    stinger = _oa("Melee", "stinger")
    opt = _build(_struct([_sidebar("Box", option_strikes=[stinger])]), co.strike("stinger"))
    assert opt["changes"][0]["effects"][0]["item"] == stinger
    jaws = _sidebar("Box", option_strikes=[_oa("Melee", "jaws")])
    with pytest.raises(AssertionError, match="already on the creature"):
        _build(_struct([jaws]), co.strike("jaws"))


def test_a_choice_sees_its_own_removals_only():
    struct = _struct([_sidebar("Box", [_ability("Frightful Presence"), _ability("Other")])])
    spec = co.select(
        "pick",
        1,
        1,
        [
            co.choice(
                "A", co.remove("Frightful Presence", co.AUTO), co.add("Frightful Presence", co.AUTO)
            ),
            co.choice("B", co.add("Frightful Presence", co.AUTO)),
        ],
    )
    with pytest.raises(AssertionError, match="already in"):
        _build(struct, spec)


def test_a_select_carries_its_ids_and_targets_its_first_effect():
    struct = _struct([_sidebar("Box", [_ability("Other")])])
    opt = _build(
        struct, co.select("pick", 1, 1, [co.choice("Other Thing", co.add("Other", co.AUTO))])
    )
    effect = opt["changes"][0]["effects"][0]
    assert effect["target"] == co.AUTO
    assert effect["selection"]["id"] == "pick"
    struct["stat_block"]["defense"]["automatic_abilities"] = [_ability("B")]
    first = co.choice("Drop B", co.remove("B", co.AUTO))
    second = co.choice("Add Other", co.add("Other", co.OA))
    mixed = _build(struct, co.select("pick", 1, 1, [first, second]))
    assert mixed["changes"][0]["effects"][0]["target"] == co.AUTO
    assert [c["id"] for c in effect["selection"]["options"]] == ["other-thing"]


@pytest.mark.parametrize(
    "options",
    [
        [{"id": "Bad Id", "changes": []}],
        [{"id": "a", "changes": []}, {"id": "a", "changes": []}],
        [
            {
                "id": "a",
                "changes": [
                    {
                        "effects": [
                            {
                                "operation": "select",
                                "selection": {"id": "s", "options": [{"id": "x"}, {"id": "x"}]},
                            }
                        ]
                    }
                ],
            }
        ],
    ],
)
def test_ids_must_be_slugs_unique_in_their_scope(options):
    with pytest.raises(AssertionError, match="id"):
        co._assert_ids(options)


def test_sidebars_name_the_sources_and_the_lead_ins_join():
    struct = _struct(
        [
            _sidebar("One", [_ability("A")], text="First."),
            _sidebar("Two", [_ability("B")], text="Second."),
        ]
    )
    opt = _build(struct, co.add("A", co.AUTO), co.add("B", co.AUTO), sidebars=["One", "Two"])
    assert opt["sidebars"] == ["One", "Two"] and opt["text"] == "First.\n\nSecond."


def test_the_lead_in_stops_at_the_first_bold():
    struct = _struct([_sidebar("Box", [_ability("A")], text="Pick one.  \n**A** does a thing.")])
    assert _build(struct, co.add("A", co.AUTO))["text"] == "Pick one."


def test_puppets_keep_the_intro_and_rebuild_the_damage():
    base = _oa("Manipulate Puppets")
    base["ability"].update(
        text="Intro.\n* **Old** gone.", damage=[{"formula": "2d6"}], ability_type="offensive"
    )
    struct = _struct(
        [
            _sidebar(
                "Box", [_ability("New", text="Hits for 1d10 spirit damage.", links=[{"name": "x"}])]
            )
        ]
    )
    struct["stat_block"]["offense"]["offensive_actions"].append(base)
    effect = _build(struct, REMOVE_PUPPETS, (*PUPPETS, ["New"]))["changes"][0]["effects"][1]
    item = effect["item"]
    assert item["text"] == (
        "Intro.\n* **New** Hits for 1d10 spirit damage. It Strikes with a +15 attack modifier."
    )
    assert [(d["formula"], d["damage_type"]) for d in item["damage"]] == [("1d10", "spirit")]
    assert item["links"] == [{"name": "x"}] and effect["target"] == co.OA


def test_a_page_with_abilities_the_table_does_not_decide_fails():
    with pytest.raises(AssertionError, match="doesn't decide them"):
        co.options_pass(_struct([_sidebar("Box", [_ability("A")])]))


@pytest.mark.parametrize("aonid", [1926, 652])
def test_not_an_option_and_deferred_pages_pass(aonid):
    struct = _struct([_sidebar("Box", [_ability("A")])], aonid=aonid)
    co.options_pass(struct)
    assert "options" not in struct


@pytest.mark.parametrize("game_obj", ["Monsters", "NPCs"])
def test_a_table_page_gets_options_and_loses_its_strike_stash(game_obj):
    struct = _struct([_sidebar("Greater Jacks", [_ability("Change Shape")])], aonid=5064)
    struct["game-obj"] = game_obj
    struct["sections"][0]["option_strikes"] = []
    co.options_pass(struct)
    assert [o["id"] for o in struct["options"]] == ["greater-jacks"]
    assert "option_strikes" not in struct["sections"][0]


def test_every_table_id_is_a_unique_slug():
    for table in co.TABLE.values():
        options = [
            {
                "id": o["id"],
                "changes": [
                    {
                        "effects": [
                            {
                                "operation": "select",
                                "selection": {"id": e[1], "options": [{"id": c[0]} for c in e[4]]},
                            }
                            for e in c["effects"]
                            if e[0] == "select"
                        ]
                    }
                    for c in o["changes"]
                ],
            }
            for o in table
        ]
        co._assert_ids(options)


def test_option_sections_cover_a_plain_source_and_its_children():
    child = {"name": "Vanishing Leap", "type": "section", "text": ""}
    jacks = {"name": "Greater Jacks", "type": "section", "text": "", "sections": [child]}
    struct = _struct([jacks], aonid=1739)
    assert list(co.option_sections(struct).values()) == [jacks, child]


def test_a_colon_label_is_an_ability_only_when_the_table_names_it():
    text = (
        "Pick one.<br/><b>Gentleman's Guise</b>: Some can disguise.<br/>"
        "<b>Dulled Blades</b>: Its blade Strike deals less damage.<br/>"
        "<b>Stuck in a Rut:</b> It repeats itself."
    )
    section = {"name": "Glitches", "text": text}
    _take_option_source(section, {"Dulled Blades", "Stuck in a Rut"}, {"Gentleman's Guise"})
    assert [(a["name"], a["text"]) for a in section["abilities"]] == [
        ("Dulled Blades", "Its blade Strike deals less damage."),
        ("Stuck in a Rut", "It repeats itself."),
    ]
    section = {"name": "Glitches", "text": text}
    with pytest.raises(AssertionError, match="Gentleman's Guise"):
        _take_option_source(section, {"Dulled Blades", "Stuck in a Rut"})


def test_printed_names_cover_added_abilities_choices_and_puppets():
    assert {"Dulled Blades", "Misaligned Gears", "Stuck in a Rut"} <= co.printed_names(815)
    assert {"Fiend Puppet", "Manipulate Puppets"} <= co.printed_names(3577)
    assert "Gentleman's Guise" not in co.printed_names(5064)


@pytest.mark.parametrize("traits, maps", [("reach 10 feet", [17, 12, 7]), ("agile", [17, 13, 9])])
def test_a_printed_strike_gains_the_multiple_attack_penalty(traits, maps):
    text = (
        'Pick.<br/> <b>\nMelee</b>\n <span class="action" title="Single Action">[one-action]</span>'
        f' stinger +17 (<a aonid="1" game-obj="Traits">{traits}</a>), <b>Damage</b> 1d8+8 piercing<br/>'
        '<b>Venom</b> (<a aonid="669" game-obj="Traits">poison</a>) <b>Saving Throw</b> DC 22 Fortitude'
    )
    section = {"name": "Tails", "text": text}
    _take_option_source(section, set())
    (stinger,) = section["option_strikes"]
    assert stinger["attack"]["weapon"] == "stinger"
    assert stinger["attack"]["bonus"]["bonuses"] == maps
    assert stinger["attack"]["bonus"]["link"]["aonid"] == 322
    assert [a["name"] for a in section["abilities"]] == ["Venom"]
    assert section["text"] == text


def _two(first, second):
    struct = _struct(
        [_sidebar("One", [_ability("A", text="x")]), _sidebar("Two", [_ability("A", text="y")])]
    )
    return co.build_options(
        struct,
        [
            {"id": "one", "name": "One", "changes": [co.change("p", *first)]},
            {"id": "two", "name": "Two", "changes": [co.change("p", *second)]},
        ],
    )


def test_one_ability_name_in_two_options_needs_one_text():
    with pytest.raises(AssertionError, match="print 'A' differently"):
        _two(
            [co.add("A", co.AUTO)],
            [co.select("s", 1, 1, [co.choice("Pick", co.add("A", co.AUTO))])],
        )


def test_two_options_may_not_change_one_number():
    target = f"{co.OA}[?(@.attack.weapon=='jaws')].attack"
    with pytest.raises(AssertionError, match="both change"):
        co.build_options(
            _struct([_sidebar("One"), _sidebar("Two")]),
            [
                {"id": "one", "name": "One", "changes": [co.change("p", co.replace(target, []))]},
                {"id": "two", "name": "Two", "changes": [co.change("p", co.replace(target, []))]},
            ],
        )
    with pytest.raises(AssertionError, match="both apply Elite"):
        struct = _struct([_sidebar("One"), _sidebar("Two")])
        co.build_options(
            struct,
            [
                {"id": "one", "name": "One", "changes": [], "templates": [co.ELITE_LEGACY]},
                {"id": "two", "name": "Two", "changes": [], "templates": [co.ELITE_LEGACY]},
            ],
        )


def test_the_same_ability_twice_with_the_same_text_combines():
    struct = _struct(
        [_sidebar("One", [_ability("A", text="x")]), _sidebar("Two", [_ability("A", text="x")])]
    )
    co.build_options(
        struct,
        [
            {"id": "one", "name": "One", "changes": [co.change("p", co.add("A", co.AUTO))]},
            {"id": "two", "name": "Two", "changes": [co.change("p", co.add("A", co.AUTO))]},
        ],
    )


def test_reword_swaps_one_printed_phrase():
    struct = _struct([_sidebar("One")])
    struct["stat_block"]["interaction_abilities"] = [
        {"name": "Puppets", "text": "It has a smart puppet. AC 23."}
    ]
    (option,) = co.build_options(
        struct,
        [
            {
                "id": "one",
                "name": "One",
                "changes": [
                    co.change("p", co.reword("Puppets", co.IA, "a smart puppet", "a fiend puppet"))
                ],
            }
        ],
    )
    (effect,) = option["changes"][0]["effects"]
    assert effect == {
        "operation": "replace",
        "target": "$.interaction_abilities[?(@.name=='Puppets')].text",
        "value": "It has a fiend puppet. AC 23.",
    }
    with pytest.raises(AssertionError, match="not printed once"):
        co.build_options(
            struct,
            [
                {
                    "id": "one",
                    "name": "One",
                    "changes": [co.change("p", co.reword("Puppets", co.IA, "a swift puppet", "x"))],
                }
            ],
        )


def _puppet_struct(base_text, puppets):
    base = _oa("Manipulate Puppets")
    base["ability"]["text"] = base_text
    base["ability"]["damage"] = [{"formula": "2d6"}]
    struct = _struct([_sidebar("Box", puppets)])
    struct["stat_block"]["offense"]["offensive_actions"].append(base)
    return struct


def test_puppets_share_links_once_and_carry_their_category():
    link = {"name": "holy"}
    struct = _puppet_struct(
        "Intro.\n* **A** a.\n* **B** b.",
        [
            _ability("X", text="1d4 spirit damage.", links=[link]),
            _ability("Y", text="1d6 void damage.", links=[link]),
        ],
    )
    item = _build(struct, REMOVE_PUPPETS, (*PUPPETS, ["X", "Y"]))["changes"][0]["effects"][1][
        "item"
    ]
    assert item["ability_category"] == "offensive" and item["links"] == [link]


@pytest.mark.parametrize(
    "text, problem",
    [
        ("Intro.\n- **A** a.", "the base bullets aren't split"),
        ("Intro.\n* **A** a.\nAfterword.", "text after the bullets would be dropped"),
        ("Intro.\n* **A** a.\n* **B** b.", "two base puppets, one new"),
    ],
)
def test_puppets_fail_unless_the_new_set_replaces_the_bullets_one_for_one(text, problem):
    struct = _puppet_struct(text, [_ability("X", text="1d4 spirit damage.")])
    with pytest.raises(AssertionError, match="Intro"):
        _build(struct, REMOVE_PUPPETS, (*PUPPETS, ["X"]))


def test_puppets_fail_when_the_base_had_damage_and_the_new_set_has_none():
    struct = _puppet_struct("Intro.\n* **A** a.", [_ability("X", text="It hugs.")])
    with pytest.raises(AssertionError, match="no damage"):
        _build(struct, ("puppets", "Manipulate Puppets", ["X"]))


def test_the_lead_in_keeps_an_inline_bold():
    text = "Add one, with the **elite** adjustment.  \n**A** does a thing."
    struct = _struct([_sidebar("Box", [_ability("A")], text=text)])
    assert _build(struct, co.add("A", co.AUTO))["text"] == "Add one, with the **elite** adjustment."


@pytest.mark.parametrize(
    "spec, sections, match",
    [
        (
            co.add("A", co.AUTO),
            [_sidebar("Box", [_ability("A")], text="**A** only.")],
            "no lead-in",
        ),
        (co.strike("claw"), [_sidebar("Box")], "not printed"),
        (
            ("puppets", "Manipulate Puppets", ["A"]),
            [_sidebar("Box", [_ability("A")])],
            "0 on the creature",
        ),
        (co.reword("Nobody", co.IA, "a", "b"), [_sidebar("Box")], "0 in"),
        (("teleport", "A"), [_sidebar("Box")], "unknown option effect"),
    ],
)
def test_each_table_mistake_fails_the_parse(spec, sections, match):
    struct = _struct(sections)
    struct["stat_block"]["interaction_abilities"] = []
    with pytest.raises(AssertionError, match=match):
        _build(struct, spec)


def test_an_unprinted_puppet_fails():
    struct = _puppet_struct("Intro.\n* **A** a.", [])
    with pytest.raises(AssertionError, match="puppet 'X' not printed"):
        _build(struct, ("puppets", "Manipulate Puppets", ["X"]))


def test_build_options_enforces_ids():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    with pytest.raises(AssertionError, match="bad id"):
        co.build_options(struct, [_option(co.add("A", co.AUTO), id="Bad Id")])


@pytest.mark.parametrize("min_, max_", [(2, 1), (-1, 1), (1, 2)])
def test_a_select_must_be_satisfiable(min_, max_):
    struct = _struct([_sidebar("Box", [_ability("A")])])
    with pytest.raises(AssertionError, match="select 'pick'"):
        _build(struct, co.select("pick", min_, max_, [co.choice("A", co.add("A", co.AUTO))]))


def test_a_strike_may_replace_a_removed_one_with_the_same_weapon():
    struct = _struct([_sidebar("Box")])
    struct["sections"][0]["option_strikes"] = [_oa("Melee", "jaws")]
    effects = _build(struct, co.remove("Melee", co.OA), co.strike("jaws"))["changes"][0]["effects"]
    assert [e["operation"] for e in effects] == ["remove_item", "add_item"]


def test_an_added_name_already_in_another_list_fails():
    struct = _struct([_sidebar("Box", [_ability("Frightful Presence")])])
    with pytest.raises(AssertionError, match="already in"):
        _build(struct, co.add("Frightful Presence", co.OA))


def test_two_options_adding_the_same_item_fail():
    struct = _struct([_sidebar("One"), _sidebar("Two")])
    res = {"name": "physical", "value": 5}
    with pytest.raises(AssertionError, match="both change"):
        co.build_options(
            struct,
            [
                {"id": "one", "name": "One", "changes": [co.change("p", co.add_item(co.RES, res))]},
                {"id": "two", "name": "Two", "changes": [co.change("p", co.add_item(co.RES, res))]},
            ],
        )


def _nested(child_abilities, parent_abilities=()):
    child = {"name": "Child", "type": "section", "text": "x", "abilities": list(child_abilities)}
    return _struct([_sidebar("Box", parent_abilities, sections=[child])])


def test_an_option_finds_abilities_in_a_child_section():
    assert (
        _build(_nested([_ability("A")]), co.add("A", co.AUTO))["changes"][0]["effects"][0]["item"][
            "name"
        ]
        == "A"
    )


def test_a_name_printed_in_a_source_and_its_child_fails():
    with pytest.raises(AssertionError, match="printed twice"):
        _build(_nested([_ability("A")], [_ability("A")]), co.add("A", co.AUTO))


def test_a_strike_printed_twice_fails():
    struct = _struct([_sidebar("Box")])
    struct["sections"][0]["option_strikes"] = [_oa("Melee", "x"), _oa("Ranged", "x")]
    with pytest.raises(AssertionError, match="Strike 'x' printed twice"):
        _build(struct, co.strike("x"))


def test_an_undecided_nested_section_fails_and_nested_stashes_go():
    struct = _nested([_ability("A")])
    with pytest.raises(AssertionError, match="doesn't decide them"):
        co.options_pass(struct)
    struct = _nested([])
    struct["sections"][0]["sections"][0]["option_strikes"] = []
    co.options_pass(struct)
    assert "option_strikes" not in struct["sections"][0]["sections"][0]


def test_a_table_page_with_abilities_outside_its_options_fails():
    struct = _struct(
        [_sidebar("Greater Jacks", [_ability("Change Shape")]), _sidebar("Extra", [_ability("B")])],
        aonid=5064,
    )
    with pytest.raises(AssertionError, match=r"\['Extra'\]"):
        co.options_pass(struct)


def test_only_monsters_and_npcs_get_options():
    struct = _struct([_sidebar("Greater Jacks")], aonid=5064)
    struct["game-obj"] = "MonsterFamilies"
    co.options_pass(struct)
    assert "options" not in struct


def _structure(item, aonid=None):
    return co._structure(item, aonid)


def _options_schema():
    schema = get_schema("creature.schema.json")
    return {**schema["properties"]["options"], "definitions": schema["definitions"]}


def test_built_options_match_the_schema():
    options_schema = _options_schema()
    struct = _struct([_sidebar("Box", [_ability("A"), _ability("B")])])
    option = _build(
        struct,
        co.select(
            "pick", 1, 1, [co.choice("A", co.add("A", co.AUTO)), co.choice("B", co.add("B", co.OA))]
        ),
        sidebars=["Box"],
        templates=[co.ELITE_LEGACY],
    )
    jsonschema.validate([option], options_schema)
    for drop in ("sidebars", "templates"):
        bad = {**option, drop: [{"not": "a name"}]}
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate([bad], options_schema)
    option["changes"][0]["effects"][0]["selection"]["id"] = "Not A Slug"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate([option], options_schema)


def test_a_non_ability_bold_in_an_option_source_fails():
    section = {
        "name": "Box",
        "text": "Pick.<br/><b>Note</b> just prose here, then <b>More</b> prose.",
    }
    with pytest.raises(AssertionError):
        _take_option_source(section, {"Note", "More"})


def test_a_headless_affliction_in_an_option_source_takes_the_section_name():
    section = {
        "name": "Manticore Venom",
        "text": (
            "<b>Saving Throw</b> DC 24 Fortitude; <b>Maximum Duration</b> 6 rounds;"
            " <b>Stage 1</b> 1d6 poison damage (1 round)"
        ),
    }
    _take_option_source(section, set())
    assert [a["name"] for a in section["abilities"]] == ["Manticore Venom"]


def test_sidebar_abilities_pass_parses_a_tables_plain_source():
    glitches = {
        "name": "Spiral Centurion Glitches",
        "type": "section",
        "text": "Pick one.<br/><b>Dulled Blades</b>: Its blade Strike deals less.<br/>"
        "<b>Stuck in a Rut</b>: It repeats itself.",
    }
    struct = {
        "aonid": 815,
        "name": "Spiral Centurion",
        "sections": [{"name": "Spiral Centurion", "sections": [glitches]}],
    }
    sidebar_abilities_pass(struct)
    assert [a["name"] for a in glitches["abilities"]] == ["Dulled Blades", "Stuck in a Rut"]


def test_finish_creature_builds_options_after_the_passes_and_before_validation(monkeypatch):
    calls = []
    for name in creatures._finish_creature.__code__.co_names:
        fn = getattr(creatures, name, None)
        if (
            callable(fn)
            and not isinstance(fn, type)
            and name not in ("getattr", "creature_options")
        ):
            monkeypatch.setattr(creatures, name, lambda *a, _n=name, **k: calls.append(_n))
    monkeypatch.setattr(co, "options_pass", lambda s: calls.append("options_pass"))
    monkeypatch.setattr(co, "stash_family_sources", lambda s: calls.append("stash"))
    creatures._finish_creature(
        {"name": "T", "stat_block": {}, "sections": []}, types.SimpleNamespace(skip_schema=False)
    )
    # link_edition_pass last, so links in everything embedded follow the creature's edition
    assert calls[-5:] == [
        "options_pass",
        "license_consolidation_pass",
        "errata_from_book_pass",
        "link_edition_pass",
        "validate_against_schema",
    ]
    assert calls.index("stash") + 1 == calls.index("monster_family_db_pass")
    # Enrichment attaches ability rules too, so the drop comes after it, and before
    # the licences of the rules still attached are collected
    drop = calls.index("drop_legacy_sneak_attack_pass")
    assert calls.index("ability_enrichment_pass") < drop < calls.index("license_consolidation_pass")


def test_each_change_carries_its_category():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    (option,) = co.build_options(
        struct,
        [
            {
                "id": "opt",
                "name": "Box",
                "changes": [
                    co.change("p", co.add("A", co.AUTO)),
                    co.change("q", category="strikes"),
                ],
            }
        ],
    )
    assert [c["change_category"] for c in option["changes"]] == ["abilities", "strikes"]


def test_a_replace_publishes_its_value():
    target = f"{co.OA}[?(@.attack.weapon=='jaws')].attack"
    dulled = [{"formula": "1d6", "damage_type": "slashing"}]
    (effect,) = _build(_struct([_sidebar("Box")]), co.replace(target, dulled))["changes"][0][
        "effects"
    ]
    assert effect == {"operation": "replace", "target": target, "value": dulled}


def test_a_strike_link_add_map_leaves_unrewritten_fails(monkeypatch):
    monkeypatch.setattr(
        printed_strikes, "add_map", lambda line: line + '<a href="Rules.aspx?ID=9">x</a>'
    )
    section = {"name": "Tails", "text": "Pick.<br/><b>Melee</b> stinger +17, <b>Damage</b> 1d8"}
    with pytest.raises(AssertionError, match="was not rewritten"):
        _take_option_source(section, set())


def test_puppets_fail_when_a_damage_entry_is_lost():
    struct = _puppet_struct(
        "Intro.\n* **A** a.\n* **B** b.",
        [_ability("X", text="Deals 1d4 spirit damage."), _ability("Y", text="It takes 2d6 void.")],
    )
    with pytest.raises(AssertionError, match="2d6"):
        _build(struct, REMOVE_PUPPETS, (*PUPPETS, ["X", "Y"]))


def test_puppets_fail_when_the_base_is_still_on_the_creature_or_has_links():
    struct = _puppet_struct("Intro.\n* **A** a.", [_ability("X", text="1d4 spirit damage.")])
    with pytest.raises(AssertionError, match="already in"):
        _build(struct, (*PUPPETS, ["X"]))
    struct["stat_block"]["offense"]["offensive_actions"][-1]["ability"]["links"] = [{"name": "y"}]
    with pytest.raises(AssertionError, match="base links"):
        _build(struct, REMOVE_PUPPETS, (*PUPPETS, ["X"]))


@pytest.mark.parametrize(
    "effects",
    [
        [co.add("A", co.AUTO), co.add("A", co.AUTO)],
        [co.add("A", co.AUTO), co.add("A", co.OA)],
        [co.strike("claw"), co.strike("claw")],
        [co.add_item(co.RES, {"name": "fire"}), co.add_item(co.RES, {"name": "fire"})],
    ],
)
def test_one_option_may_not_add_a_thing_twice(effects):
    struct = _struct([_sidebar("Box", [_ability("A")], option_strikes=[_oa("Melee", "claw")])])
    with pytest.raises(AssertionError, match="twice"):
        _build(struct, *effects)


def test_add_item_of_a_name_the_creature_has_fails_unless_removed():
    struct = _struct([_sidebar("Box")])
    struct["stat_block"]["defense"]["hitpoints"][0]["resistances"] = [{"name": "physical"}]
    with pytest.raises(AssertionError, match="already in"):
        _build(struct, co.add_item(co.RES, {"name": "physical", "value": 10}))
    _build(struct, co.remove("physical", co.RES), co.add_item(co.RES, {"name": "physical"}))


@pytest.mark.parametrize(
    "effects, match",
    [
        ([co.remove("Spike Volley", co.OA), co.remove("Spike Volley", co.OA)], "twice"),
        ([co.remove("Puppets", co.IA), co.reword("Puppets", co.IA, "smart", "x")], "removed"),
        ([co.reword("Twin", co.IA, "a", "b")], "2 in"),
        ([co.reword("Puppets", co.IA, "puppet", "x")], "not printed once"),
    ],
)
def test_remove_and_reword_mistakes_fail(effects, match):
    struct = _struct([_sidebar("Box")])
    struct["stat_block"]["interaction_abilities"] = [
        {"name": "Puppets", "text": "A smart puppet and a swift puppet."},
        {"name": "Twin", "text": "a"},
        {"name": "Twin", "text": "a"},
    ]
    with pytest.raises(AssertionError, match=match):
        _build(struct, *effects)


def test_a_repeated_select_id_fails():
    struct = _struct([_sidebar("Box", [_ability("A"), _ability("B")])])
    picks = [
        co.select("pick", 1, 1, [co.choice("A", co.add("A", co.AUTO))]),
        co.select("pick", 1, 1, [co.choice("B", co.add("B", co.AUTO))]),
    ]
    with pytest.raises(AssertionError, match="repeated id"):
        _build(struct, *picks)


def test_two_options_adding_different_things_to_one_list_combine():
    struct = _struct(
        [
            _sidebar("One", option_strikes=[_oa("Melee", "claw")]),
            _sidebar("Two", option_strikes=[_oa("Melee", "tail")]),
        ]
    )
    co.build_options(
        struct,
        [
            {
                "id": "one",
                "name": "One",
                "changes": [co.change("p", co.strike("claw"), co.add_item(co.RES, {"name": "a"}))],
            },
            {
                "id": "two",
                "name": "Two",
                "changes": [co.change("p", co.strike("tail"), co.add_item(co.RES, {"name": "b"}))],
            },
        ],
    )


def test_a_printed_ability_or_strike_no_option_uses_fails():
    sidebar = _sidebar("Box", [_ability("A"), _ability("New")], option_strikes=[_oa("M", "claw")])
    with pytest.raises(AssertionError, match=r"\('ability', 'New'\), \('strike', 'claw'\)"):
        _build(_struct([sidebar]), co.add("A", co.AUTO))


def test_a_select_remembers_what_its_choices_add():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    pick = co.select(
        "pick", 1, 1, [co.choice("X", co.add("A", co.AUTO)), co.choice("Y", co.add("A", co.AUTO))]
    )
    _build(struct, pick)
    with pytest.raises(AssertionError, match="twice"):
        _build(struct, pick, co.add("A", co.AUTO))
    both = co.select(
        "both", 1, 2, [co.choice("X", co.add("A", co.AUTO)), co.choice("Y", co.add("A", co.AUTO))]
    )
    with pytest.raises(AssertionError, match="two choices claim"):
        _build(struct, both)


def test_one_ability_is_reworded_once_per_option():
    struct = _struct([_sidebar("Box")])
    struct["stat_block"]["interaction_abilities"] = [{"name": "P", "text": "smart and swift"}]
    with pytest.raises(AssertionError, match="twice"):
        _build(struct, co.reword("P", co.IA, "smart", "x"), co.reword("P", co.IA, "swift", "y"))


def test_a_puppet_with_fields_the_rebuild_drops_fails():
    struct = _puppet_struct("Intro.\n* **A** a.", [_ability("X", text="1d4 void.", traits=[])])
    with pytest.raises(AssertionError, match="fields would be dropped"):
        _build(struct, REMOVE_PUPPETS, (*PUPPETS, ["X"]))


def test_puppets_count_repeated_dice(monkeypatch):
    struct = _puppet_struct(
        "Intro.\n* **A** a.\n* **B** b.",
        [_ability("X", text="Deals 1d4 void."), _ability("Y", text="Deals 1d4 fire.")],
    )
    monkeypatch.setattr(co, "extract_damage", lambda text: [{"formula": "1d4"}])
    with pytest.raises(AssertionError, match="1d4"):
        _build(struct, REMOVE_PUPPETS, (*PUPPETS, ["X", "Y"]))


def test_a_choice_named_for_a_printed_ability_uses_it():
    target = f"{co.OA}[?(@.attack.weapon=='jaws')].attack"
    struct = _struct([_sidebar("Box", [_ability("Dulled Jaws")])])
    _build(struct, co.select("pick", 1, 1, [co.choice("Dulled Jaws", co.replace(target, []))]))


def test_a_select_keeps_its_choices_apart():
    struct = _struct([_sidebar("Box", [_ability("A"), _ability("B"), _ability("C")])])
    x, y, z = (co.choice(n, co.add(n, co.AUTO)) for n in "ABC")
    _build(struct, co.add("C", co.AUTO), co.select("two", 1, 2, [x, y]))
    with pytest.raises(AssertionError, match="two choices claim"):
        _build(struct, co.select("two", 1, 2, [x, y, co.choice("A again", co.add("A", co.AUTO))]))
    struct = _struct([_sidebar("Box", [_ability("Frightful Presence"), _ability("C")])])
    fp = co.remove("Frightful Presence", co.AUTO)
    with pytest.raises(AssertionError, match="already in"):
        _build(
            struct,
            co.select("s", 1, 1, [co.choice("Drop", fp)]),
            co.add("Frightful Presence", co.AUTO),
        )
    for later in (fp, co.reword("Frightful Presence", co.AUTO, "x", "y")):
        with pytest.raises(AssertionError, match="twice|changed"):
            _build(struct, co.select("s", 1, 1, [co.choice("Drop", fp), z]), later)


def test_a_choice_must_change_something_and_its_name_alone_uses_nothing():
    struct = _struct([_sidebar("Box", [_ability("A"), _ability("B")])])
    with pytest.raises(AssertionError, match="changes nothing"):
        _build(struct, co.select("s", 1, 1, [co.choice("A")]), co.add("B", co.AUTO))
    with pytest.raises(AssertionError, match="no option uses"):
        _build(struct, co.select("s", 1, 1, [co.choice("A", co.add("B", co.AUTO))]))


def test_an_unused_ability_in_the_first_of_two_options_fails():
    struct = _struct(
        [_sidebar("One", [_ability("A"), _ability("X")]), _sidebar("Two", [_ability("B")])]
    )
    with pytest.raises(AssertionError, match="'X'"):
        co.build_options(
            struct,
            [
                {"id": "one", "name": "One", "changes": [co.change("p", co.add("A", co.AUTO))]},
                {"id": "two", "name": "Two", "changes": [co.change("p", co.add("B", co.AUTO))]},
            ],
        )


def test_sidebar_abilities_pass_skips_a_pages_prose_label():
    jacks = {
        "name": "Greater Jacks",
        "type": "section",
        "text": "<b>Gentleman's Guise</b>: He passes for a gentleman.<br/>"
        "<b>Change Shape</b> He takes another form.",
    }
    struct = {
        "aonid": 5064,
        "name": "Spring-Heeled Jack",
        "sections": [{"name": "Spring-Heeled Jack", "sections": [jacks]}],
    }
    sidebar_abilities_pass(struct)
    assert [a["name"] for a in jacks["abilities"]] == ["Change Shape"]


def test_a_replace_and_a_select_after_a_removal():
    struct = _struct([_sidebar("Box", [_ability("A"), _ability("B")])])
    struct["stat_block"]["defense"]["automatic_abilities"][0]["text"] = "x"
    fp = co.remove("Frightful Presence", co.AUTO)
    x, y = (co.choice(n, co.add(n, co.AUTO)) for n in "AB")
    _build(struct, fp, co.select("two", 1, 2, [x, y]))
    with pytest.raises(AssertionError, match="twice"):
        jaws = f"{co.OA}[?(@.attack.weapon=='jaws')].attack"
        _build(struct, co.replace(jaws, []), co.replace(jaws, []))
    reword = co.reword("Frightful Presence", co.AUTO, "x", "y")
    with pytest.raises(AssertionError, match="two choices claim"):
        _build(struct, co.select("two", 1, 2, [co.choice("Drop", fp), co.choice("Say", reword)]))


def test_printed_names_reads_inside_a_selects_choices(monkeypatch):
    pick = co.select("s", 1, 1, [co.choice("Pick", co.add("Inner", co.AUTO))])
    option = {"id": "o", "name": "O", "changes": [co.change("p", pick)]}
    monkeypatch.setitem(co.TABLE, -1, [option])
    assert co.printed_names(-1) == {"Pick", "Inner"}


# Every published id, per page, as "option", "option/select" and
# "option/select/choice", with the name it stands for (None for a select).
# These ids are permanent: the Lab saves them.
PINNED_IDS = {
    5064: {
        "greater-jacks": "Greater Jacks",
    },
    1739: {
        "greater-jacks": "Greater Jacks",
        "greater-jacks/greater-jack-abilities": None,
        "greater-jacks/greater-jack-abilities/change-shape": "Change Shape",
        "greater-jacks/greater-jack-abilities/resonant-terror": "Resonant Terror",
        "greater-jacks/greater-jack-abilities/vanishing-leap": "Vanishing Leap",
        "greater-jack-ability": "Greater Jack ability (no elite adjustment)",
        "greater-jack-ability/greater-jack-ability": None,
        "greater-jack-ability/greater-jack-ability/change-shape": "Change Shape",
        "greater-jack-ability/greater-jack-ability/resonant-terror": "Resonant Terror",
        "greater-jack-ability/greater-jack-ability/vanishing-leap": "Vanishing Leap",
    },
    815: {
        "spiral-centurion-glitches": "Spiral Centurion Glitches",
        "spiral-centurion-glitches/glitch": None,
        "spiral-centurion-glitches/glitch/dulled-blades": "Dulled Blades",
        "spiral-centurion-glitches/glitch/misaligned-gears": "Misaligned Gears",
        "spiral-centurion-glitches/glitch/stuck-in-a-rut": "Stuck in a Rut",
    },
    4563: {
        "spiral-centurion-glitches": "Spiral Centurion Glitches",
        "spiral-centurion-glitches/glitch": None,
        "spiral-centurion-glitches/glitch/dulled-blades": "Dulled Blades",
        "spiral-centurion-glitches/glitch/misaligned-gears": "Misaligned Gears",
        "spiral-centurion-glitches/glitch/stuck-in-a-rut": "Stuck in a Rut",
    },
    3093: {
        "scorpion-tails": "Scorpion Tails",
    },
    3133: {
        "dragon-bones": "Dragon Bones",
    },
    533: {
        "saponaceous-tallow-ooze": "Saponaceous Tallow Ooze",
    },
    3397: {
        "tempest-cavalry": "Tempest Cavalry",
    },
    3516: {
        "how-to-hunt-a-monster": "How To Hunt A Monster",
        "how-to-hunt-a-monster/sudden-charge-replacement": None,
        "how-to-hunt-a-monster/sudden-charge-replacement/mighty-swing": "Mighty Swing",
        "how-to-hunt-a-monster/sudden-charge-replacement/far-swing": "Far Swing",
        "how-to-hunt-a-monster/sudden-charge-replacement/brutish-maneuvers": "Brutish Maneuvers",
        "how-to-hunt-a-monster/sudden-charge-replacement/big-game-hunter": "Big Game Hunter",
    },
    3293: {
        "skymetal-metamorphosis": "Skymetal Metamorphosis",
        "skymetal-metamorphosis/metamorphosis": None,
        "skymetal-metamorphosis/metamorphosis/adamantine": "Adamantine",
        "skymetal-metamorphosis/metamorphosis/abysium": "Abysium",
        "skymetal-metamorphosis/metamorphosis/djezet": "Djezet",
        "skymetal-metamorphosis/metamorphosis/inubrix": "Inubrix",
        "skymetal-metamorphosis/metamorphosis/noqual": "Noqual",
        "skymetal-metamorphosis/metamorphosis/orichalcum": "Orichalcum",
        "skymetal-metamorphosis/metamorphosis/siccatite": "Siccatite",
    },
    3577: {
        "alternative-puppets": "Alternative Puppets",
    },
    4026: {"ravages-of-revenge": "Ravages Of Revenge"},
    670: {"irnakurse-mockeries": "Irnakurse Mockeries"},
    1334: {"diatryma": "Diatryma"},
    2034: {"coven-skull-fairy": "Coven Skull Fairy"},
    2081: {"mutant-shimmernewts": "Mutant Shimmernewts"},
    584: {"winged-chupacabra": "Winged Chupacabra", "larger-chupacabra": "Larger Chupacabra"},
    2880: {"winged-chupacabra": "Winged Chupacabra", "larger-chupacabra": "Larger Chupacabra"},
    3604: {"shipboard-spells": "Shipboard Spells"},
    3600: {"shipboard-spells": "Shipboard Spells"},
    954: {"shipboard-spells": "Shipboard Spells"},
    953: {"shipboard-spells": "Shipboard Spells"},
    642: {"draugr-captain": "Draugr Captain"},
    4374: {"draugr-captain": "Draugr Captain"},
    3613: {"other-grim-champions": "Other Grim Champions"},
    429: {"red-dragon-blood": "Red Dragon Blood"},
    3257: {
        "greater-chimera-heads": "Greater Chimera Heads",
        "greater-chimera-heads/heads": None,
        "greater-chimera-heads/heads/adult-dragon-head": "Adult Dragon Head",
        "greater-chimera-heads/heads/cave-worm-head": "Cave Worm Head",
        "greater-chimera-heads/heads/emperor-cobra-head": "Emperor Cobra Head",
        "greater-chimera-heads/heads/phantasmal-beast-head": "Phantasmal Beast Head",
        "greater-chimera-heads/heads/screeching-roc-head": "Screeching Roc Head",
        "greater-chimera-heads/heads/witchwarg-head": "Witchwarg Head",
        "greater-chimera-heads/dragon-type": None,
        "greater-chimera-heads/dragon-type/acid": "Acid",
        "greater-chimera-heads/dragon-type/cold": "Cold",
        "greater-chimera-heads/dragon-type/electricity": "Electricity",
        "greater-chimera-heads/dragon-type/fire": "Fire",
        "greater-chimera-heads/dragon-type/force": "Force",
        "greater-chimera-heads/dragon-type/mental": "Mental",
        "greater-chimera-heads/dragon-type/sonic": "Sonic",
        "greater-chimera-heads/dragon-type/spirit": "Spirit",
    },
    3001: {
        "sanctified-roosts": "Sanctified Roosts",
        "sanctified-roosts/sanctification": None,
        "sanctified-roosts/sanctification/holy": "Holy",
        "sanctified-roosts/sanctification/unholy": "Unholy",
    },
    2795: {
        "alternate-diets": "Alternate Diets",
        "alternate-diets/diet": None,
        "alternate-diets/diet/life-energy": "Life Energy",
        "alternate-diets/diet/thought-energy": "Thought Energy",
    },
    3213: {
        "serpentstone-bulwark": "Serpentstone Bulwark",
    },
    2050: {
        "variant-arboreal-snags": "Variant Arboreal Snags",
        "variant-arboreal-snags/putrid-sap-swap": None,
        "variant-arboreal-snags/putrid-sap-swap/blood-roots": "Blood Roots",
        "variant-arboreal-snags/putrid-sap-swap/death-blossom": "Death Blossom",
    },
    264: {
        "soulbound-homunculi": "Soulbound Homunculi",
    },
    3056: {
        "soulbound-homunculi": "Soulbound Homunculi",
    },
    2639: {
        "the-radiant-host": "The Radiant Host",
    },
    1368: {
        "variant-sponges": "Variant Sponges",
        "variant-sponges/environment": None,
        "variant-sponges/environment/crypt": "Crypt",
        "variant-sponges/environment/fey-domain": "Fey Domain",
        "variant-sponges/environment/fiendish-temple": "Fiendish Temple",
        "variant-sponges/environment/toxic-lair": "Toxic Lair",
        "variant-sponges/environment/underwater": "Underwater",
    },
    1221: {
        "variant-living-graffiti": "Variant Living Graffiti",
        "variant-living-graffiti/medium": None,
        "variant-living-graffiti/medium/blood": "Blood",
        "variant-living-graffiti/medium/chalk": "Chalk",
        "variant-living-graffiti/medium/ink": "Ink",
    },
    1734: {
        "smolderstench": "Smolderstench",
        "death-throes": "Death Throes",
        "vent-flames": "Vent Flames",
        "burrowing-grasp": "Burrowing Grasp",
        "corpse-bomb": "Corpse Bomb",
        "false-synapses": "False Synapses",
        "flame-lash": "Flame Lash",
        "mycelial-tomb": "Mycelial Tomb",
        "swell": "Swell",
        "torrential-advance": "Torrential Advance",
    },
    1733: {
        "careless-block": "Careless Block",
        "careless-block/replaces": None,
        "careless-block/replaces/addictive-exhaustion": "Addictive Exhaustion",
        "careless-block/replaces/gauge-potential": "Gauge Potential",
        "careless-block/replaces/infectious-spores": "Infectious Spores",
        "careless-block/replaces/rear-back": "Rear Back",
        "careless-block/replaces/yank": "Yank",
        "careless-block/replaces/pinion": "Pinion",
        "careless-block/replaces/infect-scent": "Infect Scent",
        "rain-blows": "Rain Blows",
        "rain-blows/replaces": None,
        "rain-blows/replaces/addictive-exhaustion": "Addictive Exhaustion",
        "rain-blows/replaces/gauge-potential": "Gauge Potential",
        "rain-blows/replaces/infectious-spores": "Infectious Spores",
        "rain-blows/replaces/rear-back": "Rear Back",
        "rain-blows/replaces/yank": "Yank",
        "rain-blows/replaces/pinion": "Pinion",
        "rain-blows/replaces/infect-scent": "Infect Scent",
        "rapid-bombardment": "Rapid Bombardment",
        "rapid-bombardment/replaces": None,
        "rapid-bombardment/replaces/addictive-exhaustion": "Addictive Exhaustion",
        "rapid-bombardment/replaces/gauge-potential": "Gauge Potential",
        "rapid-bombardment/replaces/infectious-spores": "Infectious Spores",
        "rapid-bombardment/replaces/rear-back": "Rear Back",
        "rapid-bombardment/replaces/yank": "Yank",
        "rapid-bombardment/replaces/pinion": "Pinion",
        "rapid-bombardment/replaces/infect-scent": "Infect Scent",
        "smash-and-grab": "Smash and Grab",
        "smash-and-grab/replaces": None,
        "smash-and-grab/replaces/addictive-exhaustion": "Addictive Exhaustion",
        "smash-and-grab/replaces/gauge-potential": "Gauge Potential",
        "smash-and-grab/replaces/infectious-spores": "Infectious Spores",
        "smash-and-grab/replaces/rear-back": "Rear Back",
        "smash-and-grab/replaces/yank": "Yank",
        "smash-and-grab/replaces/pinion": "Pinion",
        "smash-and-grab/replaces/infect-scent": "Infect Scent",
    },
    1743: {
        "crocodile-tears": "Crocodile Tears",
        "crocodile-tears/replaces": None,
        "crocodile-tears/replaces/aquatic-ambush": "Aquatic Ambush",
        "crocodile-tears/replaces/swallow-whole": "Swallow Whole",
        "crocodile-tears/replaces/unnatural-vengeance": "Unnatural Vengeance",
        "crocodile-tears/replaces/voltaic-blow": "Voltaic Blow",
        "crocodile-tears/replaces/baleful-glare": "Baleful Glare",
        "crocodile-tears/replaces/negative-healing": "negative healing",
        "crocodile-tears/replaces/ferocity": "Ferocity",
        "crocodile-tears/replaces/territorial-rage": "Territorial Rage",
        "crocodile-tears/replaces/frozen-contemplation": "Frozen Contemplation",
        "befouling-odor": "Befouling Odor",
        "befouling-odor/replaces": None,
        "befouling-odor/replaces/aquatic-ambush": "Aquatic Ambush",
        "befouling-odor/replaces/swallow-whole": "Swallow Whole",
        "befouling-odor/replaces/unnatural-vengeance": "Unnatural Vengeance",
        "befouling-odor/replaces/voltaic-blow": "Voltaic Blow",
        "befouling-odor/replaces/baleful-glare": "Baleful Glare",
        "befouling-odor/replaces/negative-healing": "negative healing",
        "befouling-odor/replaces/ferocity": "Ferocity",
        "befouling-odor/replaces/territorial-rage": "Territorial Rage",
        "befouling-odor/replaces/frozen-contemplation": "Frozen Contemplation",
        "ichor-coating": "Ichor Coating",
        "ichor-coating/replaces": None,
        "ichor-coating/replaces/aquatic-ambush": "Aquatic Ambush",
        "ichor-coating/replaces/swallow-whole": "Swallow Whole",
        "ichor-coating/replaces/unnatural-vengeance": "Unnatural Vengeance",
        "ichor-coating/replaces/voltaic-blow": "Voltaic Blow",
        "ichor-coating/replaces/baleful-glare": "Baleful Glare",
        "ichor-coating/replaces/negative-healing": "negative healing",
        "ichor-coating/replaces/ferocity": "Ferocity",
        "ichor-coating/replaces/territorial-rage": "Territorial Rage",
        "ichor-coating/replaces/frozen-contemplation": "Frozen Contemplation",
        "crushing-weight": "Crushing Weight",
        "crushing-weight/replaces": None,
        "crushing-weight/replaces/aquatic-ambush": "Aquatic Ambush",
        "crushing-weight/replaces/swallow-whole": "Swallow Whole",
        "crushing-weight/replaces/unnatural-vengeance": "Unnatural Vengeance",
        "crushing-weight/replaces/voltaic-blow": "Voltaic Blow",
        "crushing-weight/replaces/baleful-glare": "Baleful Glare",
        "crushing-weight/replaces/negative-healing": "negative healing",
        "crushing-weight/replaces/ferocity": "Ferocity",
        "crushing-weight/replaces/territorial-rage": "Territorial Rage",
        "crushing-weight/replaces/frozen-contemplation": "Frozen Contemplation",
        "fallen-victim": "Fallen Victim",
        "fallen-victim/replaces": None,
        "fallen-victim/replaces/aquatic-ambush": "Aquatic Ambush",
        "fallen-victim/replaces/swallow-whole": "Swallow Whole",
        "fallen-victim/replaces/unnatural-vengeance": "Unnatural Vengeance",
        "fallen-victim/replaces/voltaic-blow": "Voltaic Blow",
        "fallen-victim/replaces/baleful-glare": "Baleful Glare",
        "fallen-victim/replaces/negative-healing": "negative healing",
        "fallen-victim/replaces/ferocity": "Ferocity",
        "fallen-victim/replaces/territorial-rage": "Territorial Rage",
        "fallen-victim/replaces/frozen-contemplation": "Frozen Contemplation",
        "ichor-trail": "Ichor Trail",
        "ichor-trail/replaces": None,
        "ichor-trail/replaces/aquatic-ambush": "Aquatic Ambush",
        "ichor-trail/replaces/swallow-whole": "Swallow Whole",
        "ichor-trail/replaces/unnatural-vengeance": "Unnatural Vengeance",
        "ichor-trail/replaces/voltaic-blow": "Voltaic Blow",
        "ichor-trail/replaces/baleful-glare": "Baleful Glare",
        "ichor-trail/replaces/negative-healing": "negative healing",
        "ichor-trail/replaces/ferocity": "Ferocity",
        "ichor-trail/replaces/territorial-rage": "Territorial Rage",
        "ichor-trail/replaces/frozen-contemplation": "Frozen Contemplation",
    },
    301: {
        "variant-minotaurs": "Variant Minotaurs",
        "variant-minotaurs/variant": None,
        "variant-minotaurs/variant/great-horned": "Great-Horned",
        "variant-minotaurs/variant/shaggy": "Shaggy",
    },
    414: {
        "dune-candle": "Dune Candle",
        "groetan-candle": "Groetan Candle",
        "will-o-the-deep": "Will-o'-the-Deep",
        "spellvoid": "Spellvoid",
    },
    3099: {
        "variant-minotaurs": "Variant Minotaurs",
        "variant-minotaurs/variant": None,
        "variant-minotaurs/variant/great-horned": "Great-Horned",
        "variant-minotaurs/variant/shaggy": "Shaggy",
    },
    2705: {
        "brood-variance": "Brood Variance",
        "brood-variance/brood": None,
        "brood-variance/brood/crimson-worm": "Crimson Worm",
        "brood-variance/brood/azure-worm": "Azure Worm",
        "brood-variance/brood/gray-worm": "Gray Worm",
        "brood-variance/brood/glacial-worm": "Glacial Worm",
    },
    2157: {
        "rotbomber-variants": "Rotbomber Variants",
        "rotbomber-variants/pustule-damage": None,
        "rotbomber-variants/pustule-damage/cold": "Cold (Frostbomber)",
        "rotbomber-variants/pustule-damage/fire": "Fire",
        "rotbomber-variants/pustule-damage/electricity": "Electricity",
        "rotbomber-variants/pustule-damage/sonic": "Sonic",
    },
    2683: {
        "out-of-season": "Out of Season",
        "out-of-season/regiment": None,
        "out-of-season/regiment/green-regiment": "Green Regiment",
        "out-of-season/regiment/rotten-regiment": "Rotten Regiment",
    },
}


def _id_paths(table):
    def _walk(effects, prefix):
        for e in effects:
            if e[0] == "select":
                path = f"{prefix}/{e[1]}"
                yield path, None
                for cid, name, inner, _templates in e[4]:
                    yield f"{path}/{cid}", name
                    yield from _walk(inner, f"{path}/{cid}")

    for o in table:
        yield o["id"], o["name"]
        for c in o["changes"]:
            yield from _walk(c["effects"], o["id"])


def test_published_ids_are_permanent():
    for aonid, pinned in PINNED_IDS.items():
        now = dict(_id_paths(co.TABLE.get(aonid, [])))
        lost = [i for i in pinned if i not in now]
        assert not lost, (
            f"{aonid}: published ids {lost} changed or went away. Ids are permanent (the Lab"
            " saves them): keep the id, e.g. choice(new_name, ..., id_='old-id')"
        )
        moved = {i: (pinned[i], now[i]) for i in pinned if now[i] != pinned[i]}
        assert not moved, (
            f"{aonid}: ids {moved} now stand for something else. An id keeps its meaning;"
            " if a printed name was only corrected, update its name here"
        )
    for aonid, table in co.TABLE.items():
        new = [i for i, _ in _id_paths(table) if i not in PINNED_IDS.get(aonid, {})]
        assert not new, f"{aonid}: new ids {new}: add them to PINNED_IDS; once published they stay"


def test_the_pin_walks_selects_nested_in_a_choice():
    inner = co.select("inner", 1, 1, [co.choice("B", co.add("B", co.AUTO))])
    table = [
        {
            "id": "o",
            "name": "O",
            "changes": [co.change("p", co.select("outer", 1, 1, [co.choice("A", inner)]))],
        }
    ]
    assert dict(_id_paths(table)) == {
        "o": "O",
        "o/outer": None,
        "o/outer/a": "A",
        "o/outer/a/inner": None,
        "o/outer/a/inner/b": "B",
    }


def test_a_choice_keeps_an_explicit_id_when_its_name_changes():
    assert co.choice("Dulled Blades")[0] == "dulled-blades"
    assert co.choice("Blunted Blades", id_="dulled-blades")[:2] == (
        "dulled-blades",
        "Blunted Blades",
    )


def test_a_reword_and_a_replace_of_its_text_fail_in_either_order():
    struct = _struct([_sidebar("Box")])
    struct["stat_block"]["interaction_abilities"] = [{"name": "P", "text": "smart"}]
    rw = co.reword("P", co.IA, "smart", "x")
    rp = co.replace("$.interaction_abilities[?(@.name=='P')].text", "z")
    for effects in ([rw, rp], [rp, rw]):
        with pytest.raises(AssertionError, match="twice"):
            _build(struct, *effects)


def test_an_empty_explicit_choice_id_fails_the_slug_check():
    assert co.choice("Dulled Blades", id_="")[0] == ""
    with pytest.raises(AssertionError, match="bad id"):
        co._assert_ids(
            [
                {
                    "id": "o",
                    "changes": [
                        {
                            "effects": [
                                {
                                    "operation": "select",
                                    "selection": {"id": "s", "options": [{"id": ""}]},
                                }
                            ]
                        }
                    ],
                }
            ]
        )


def test_an_option_may_have_no_changes_only_with_templates():
    struct = _struct([_sidebar("Box")])
    spec = {"id": "opt", "name": "Box", "changes": [], "templates": [co.ELITE_LEGACY]}
    option = co.build_options(struct, [spec])[0]
    assert option["changes"] == [] and option["templates"] == [co.ELITE_LEGACY]
    with pytest.raises(AssertionError, match="changes nothing"):
        co.build_options(struct, [{"id": "opt", "name": "Box", "changes": []}])


def test_a_select_inside_a_choice_fails():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    inner = co.select("inner", 1, 1, [co.choice("A", co.add("A", co.AUTO))])
    with pytest.raises(AssertionError, match="nests a select"):
        _build(struct, co.select("outer", 1, 1, [co.choice("Outer", inner)]))


def test_a_select_carries_its_description():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    pick = [co.choice("A", co.add("A", co.AUTO))]
    with_d = _build(struct, co.select("pick", 1, 1, pick, description="Choose the ability."))
    assert with_d["changes"][0]["effects"][0]["selection"]["description"] == "Choose the ability."
    without = _build(struct, co.select("pick", 1, 1, pick))
    assert "description" not in without["changes"][0]["effects"][0]["selection"]


def test_a_choice_carries_its_templates_and_may_change_nothing_else():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    elite = co.choice("Crimson", templates=[co.ELITE_REMASTERED])
    option = _build(struct, co.select("worm", 1, 1, [co.choice("A", co.add("A", co.AUTO)), elite]))
    picks = option["changes"][0]["effects"][0]["selection"]["options"]
    assert "templates" not in picks[0]
    assert picks[1] == {
        "id": "crimson",
        "name": "Crimson",
        "effects": [],
        "templates": [co.ELITE_REMASTERED],
    }
    with pytest.raises(AssertionError, match="changes nothing"):
        _build(struct, co.select("worm", 1, 1, [co.choice("Empty")]))


def test_a_choice_template_counts_when_two_options_apply_it():
    struct = _struct([_sidebar("Box", [_ability("A"), _ability("B")])])
    first = {
        "id": "one",
        "name": "Box",
        "changes": [
            co.change(
                "p",
                co.select(
                    "s", 1, 1, [co.choice("A", co.add("A", co.AUTO), templates=[co.ELITE_LEGACY])]
                ),
            )
        ],
    }
    second = {
        "id": "two",
        "name": "Box",
        "changes": [co.change("p", co.add("B", co.OA))],
        "templates": [co.ELITE_LEGACY],
    }
    with pytest.raises(AssertionError, match="both apply Elite"):
        co.build_options(struct, [first, second])


def test_choice_templates_and_an_empty_changes_match_the_schema():
    options_schema = _options_schema()
    struct = _struct([_sidebar("Box", [_ability("A")])])
    option = _build(
        struct,
        co.select(
            "worm",
            1,
            1,
            [
                co.choice("A", co.add("A", co.AUTO)),
                co.choice("Crimson", templates=[co.ELITE_REMASTERED]),
            ],
            description="Choose the worm.",
        ),
    )
    jsonschema.validate([option], options_schema)
    bare = _struct([_sidebar("Box")])
    empty = co.build_options(
        bare, [{"id": "e", "name": "Box", "changes": [], "templates": [co.ELITE_LEGACY]}]
    )
    jsonschema.validate(empty, options_schema)


@pytest.mark.parametrize("edition", ["legacy", "remastered"])
def test_a_trait_is_added_as_the_trait_db_gives_it(monkeypatch, edition):
    seen = []

    def _fake(name, edition):
        seen.append((name, edition))
        return {"type": "trait", "name": "Mutant", "edition": edition}

    monkeypatch.setattr(co, "_db_trait", _fake)
    struct = _struct([_sidebar("Box")])
    struct["edition"] = edition
    struct["stat_block"]["creature_type"] = {"traits": [{"type": "trait", "name": "Rare"}]}
    effect = _build(struct, co.trait("mutant"))["changes"][0]["effects"][0]
    assert seen == [("mutant", edition)]
    assert effect == {
        "operation": "add_item",
        "target": co.TRAITS,
        "item": {"type": "trait", "name": "Mutant", "edition": edition},
    }
    struct["stat_block"]["creature_type"]["traits"].append({"type": "trait", "name": "Mutant"})
    with pytest.raises(AssertionError, match="already in"):
        _build(struct, co.trait("mutant"))


def test_speed_and_size_up_build_the_records_own_shapes():
    struct = _struct([_sidebar("Box")])
    struct["stat_block"]["offense"]["speed"] = {"movement": [{"name": "25 feet", "value": 25}]}
    struct["stat_block"]["creature_type"] = {"size": "Small"}
    effects = _build(struct, co.speed("fly", 50), co.size_up())["changes"][0]["effects"]
    assert effects[0]["item"] == {
        "type": "stat_block_section",
        "subtype": "speed",
        "movement_type": "fly",
        "name": "fly 50 feet",
        "value": 50,
    }
    assert effects[1] == {"operation": "size_increment", "target": co.SIZE, "value": 1}
    del struct["stat_block"]["creature_type"]
    with pytest.raises(AssertionError, match="size_increment target"):
        _build(struct, co.size_up())


def _spell_block(name="Primal Prepared Spells"):
    return {"type": "stat_block_section", "subtype": "spells", "name": name, "spell_list": []}


def test_a_printed_spell_list_is_added_as_an_offensive_action():
    struct = _struct([_sidebar("Box", spells=[_spell_block()])])
    effect = _build(struct, co.spells("Primal Prepared Spells"))["changes"][0]["effects"][0]
    assert effect["operation"] == "add_items" and effect["target"] == co.OA
    assert effect["item"]["offensive_action_type"] == "spells"
    assert effect["item"]["spells"] == _spell_block()
    with pytest.raises(AssertionError, match="not printed"):
        _build(struct, co.spells("Arcane Innate Spells"))
    with pytest.raises(AssertionError, match="no option uses"):
        co.build_options(
            struct, [{"id": "o", "name": "Box", "changes": [], "templates": [co.ELITE_LEGACY]}]
        )


def _gmg_shipboard():
    def sl(level, cantrips=False):
        out = {"level": level, "level_text": "x", "spells": []}
        if cantrips:
            out["cantrips"] = True
        return out

    return {
        **_spell_block(),
        "notes": ["spell attack (+10 bosun)", "(2nd, 1st for bosun)"],
        "saving_throw": {
            "dc": 24,
            "text": "DC 24 (DC 18 bosun)",
            "modifiers": [{"name": "DC 18 bosun"}],
        },
        "spell_attack": 16,
        "spell_list": [sl(2), sl(1), sl(2, True)],
    }


def test_the_gmg_block_splits_into_the_captains_and_the_bosuns():
    captain = co._shipboard_legacy("captain")(_gmg_shipboard())
    bosun = co._shipboard_legacy("bosun")(_gmg_shipboard())
    assert (captain["saving_throw"]["text"], captain["spell_attack"]) == ("DC 24", 16)
    assert (bosun["saving_throw"]["text"], bosun["spell_attack"]) == ("DC 18", 10)
    assert "modifiers" not in captain["saving_throw"] and "notes" not in captain
    assert [(s["level"], s.get("cantrips", False)) for s in captain["spell_list"]] == [
        (2, False),
        (1, False),
        (2, True),
    ]
    assert [s["level_text"] for s in captain["spell_list"]] == ["x", "x", "(2nd)"]
    assert [(s["level"], s["level_text"]) for s in bosun["spell_list"]] == [(1, "x"), (1, "(1st)")]


@pytest.mark.parametrize(
    "change",
    [
        lambda b: b["saving_throw"].update(text="DC 25"),
        lambda b: b.update(spell_attack=15),
        lambda b: b.update(notes=["spell attack (+10 bosun)"]),
        lambda b: b["spell_list"].pop(),
    ],
)
def test_a_gmg_block_not_as_printed_fails(change):
    block = _gmg_shipboard()
    change(block)
    with pytest.raises(AssertionError):
        co._shipboard_legacy("captain")(block)


def test_2683_sets_the_step_before_weak_so_the_finished_creature_reads_as_printed():
    # Print: 126 HP, thresholds 84 and 42, DC 25, all with Weak in them. Weak takes 20 HP
    # at this level and 2 from DCs (text and structured alike, in all three engine builds),
    # and has no threshold target.
    (option,) = co.TABLE[2683]
    assert option["templates"] == [co.WEAK_REMASTERED]
    hp_change, _ = option["changes"]
    assert ("replace", co.HP, 146) in hp_change["effects"]
    thresholds = [e for e in hp_change["effects"] if e[1] == co.THRESHOLDS][0][2]
    assert [(t["value"], t["segments"]) for t in thresholds] == [(84, 3), (42, 2)]
    rotten = co._ROTTEN_JUICE_SHOWER
    assert rotten["saving_throw"][0]["dc"] == 27 and "DC 27 Fortitude save" in rotten["text"]


def test_an_innate_spell_is_the_records_own_block_without_a_dc():
    effect = co._innate("Divine", "mist", 1606, 2, 3)
    assert effect[0] == "add_item" and effect[1] == co.OA
    item = effect[2]
    assert item["name"] == "Divine Innate Spells" and item["offensive_action_type"] == "spells"
    block = item["spells"]
    assert "saving_throw" not in block and block["spell_type"] == "Innate Spells"
    (listed,) = block["spell_list"]
    assert (listed["level"], listed["level_text"]) == (2, "2nd")
    (spell,) = listed["spells"]
    assert (spell["count"], spell["count_text"], spell["links"][0]["aonid"]) == (3, "x3", 1606)


def test_adjust_is_the_templates_adjustment_and_needs_its_number():
    struct = _struct([_sidebar("Box")])
    struct["stat_block"]["defense"]["ac"] = {"value": 25}
    (effect,) = _build(struct, co.adjust(co.AC, -2))["changes"][0]["effects"]
    assert effect == {"operation": "adjustment", "target": co.AC, "value": -2}
    with pytest.raises(AssertionError, match="twice"):
        _build(struct, co.adjust(co.AC, -2), co.adjust(co.AC, -1))
    del struct["stat_block"]["defense"]["ac"]
    with pytest.raises(AssertionError, match="adjustment target"):
        _build(struct, co.adjust(co.AC, -2))


def _chimera_page(parts):
    family = {
        "name": "Chimera",
        "sections": [{"name": "Greater Chimera Heads", "text": "x", "sections": parts}],
    }
    return _struct(
        [{"name": "Greater Chimera", "type": "section", "text": "three heads"}, family], aonid=3257
    )


def test_the_family_copy_heads_are_stashed_on_the_plain_section_as_blocks():
    struct = _chimera_page(
        [
            {"name": "<i>Wolf Head</i>", "text": " "},
            {"name": "Melee", "text": "wolf jaws +20, <b>Damage</b> 2d8"},
        ]
    )
    co.stash_family_sources(struct)
    (block,) = struct["sections"][0][co.FAMILY_BLOCKS]
    assert block == {
        "name": "Wolf Head",
        "text": "<b>Melee</b> wolf jaws +20, <b>Damage</b> 2d8",
        "sections": [],
    }
    assert co.family_blocks(struct) == [block]


@pytest.mark.parametrize(
    "parts, match",
    [
        ([], "Greater Chimera Heads"),
        ([{"name": "Wolf Head", "text": ""}], "Greater Chimera Heads"),
        ([{"name": "Wolf Head", "text": ""}, {"name": "Deep Breath", "text": "x"}], "Deep Breath"),
        ([{"name": "Wolf Head", "text": "prose"}, {"name": "Melee", "text": "x"}], "Wolf Head"),
        ([{"name": "Wolf Head", "sections": [{}]}, {"name": "Melee", "text": "x"}], "Wolf Head"),
        ([{"name": "Wolf Head"}, {"name": "Melee", "text": "x", "sections": [{}]}], "Melee"),
    ],
)
def test_a_family_copy_without_head_blocks_fails(parts, match):
    with pytest.raises(AssertionError, match=match):
        co.stash_family_sources(_chimera_page(parts))


def test_a_page_without_the_family_heading_fails():
    struct = _chimera_page([])
    struct["sections"].pop()
    with pytest.raises(AssertionError, match="family heading"):
        co.stash_family_sources(struct)


def test_a_page_outside_family_sources_is_left_alone():
    struct = _chimera_page([{"name": "Wolf Head", "text": " "}, {"name": "Melee", "text": "x"}])
    struct["aonid"] = 1
    before = copy.deepcopy(struct)
    co.stash_family_sources(struct)
    assert struct == before


def test_a_stash_left_on_a_section_fails_the_schema():
    schema = get_schema("creature.schema.json")
    section = {**schema["definitions"]["section"], "definitions": schema["definitions"]}
    ok = {"name": "Greater Chimera", "type": "section", "text": "x"}
    jsonschema.validate(ok, section)
    with pytest.raises(jsonschema.ValidationError, match=co.FAMILY_BLOCKS):
        jsonschema.validate({**ok, co.FAMILY_BLOCKS: []}, section)


def test_options_pass_drops_the_stash():
    struct = _struct([{"name": "Box", "type": "section", co.FAMILY_BLOCKS: []}], aonid=1926)
    co.options_pass(struct)
    assert co.FAMILY_BLOCKS not in struct["sections"][0]


def test_a_later_change_can_target_what_an_earlier_change_added():
    struct = _struct([_sidebar("Box", [_ability("Breath", text="Deals either fire or cold.")])])
    spec = _option(sidebars=["Box"])
    spec["changes"] = [
        co.change("one", co.add("Breath", co.OA)),
        co.change("two", co.reword("Breath", co.OA, "either fire or cold", "fire")),
    ]
    (option,) = co.build_options(struct, [spec])
    (reword,) = option["changes"][1]["effects"]
    # Added to offensive_actions, the engines wrap it: the text is the ability's.
    assert reword["target"] == "$.offense.offensive_actions[?(@.name=='Breath')].ability.text"
    assert reword["value"] == "Deals fire."
    assert "Breath" not in [a["name"] for a in struct["stat_block"]["offense"]["offensive_actions"]]
    spec["changes"] = spec["changes"][1:]
    with pytest.raises(AssertionError, match="reword 'Breath'"):
        co.build_options(struct, [spec])


def test_a_reword_whose_path_misses_its_text_fails(monkeypatch):
    struct = _struct([_sidebar("Box", [_ability("Breath", text="Deals either fire or cold.")])])
    spec = _option(sidebars=["Box"])
    spec["changes"] = [
        co.change("one", co.add("Breath", co.OA)),
        co.change("two", co.reword("Breath", co.OA, "either fire or cold", "fire")),
    ]
    real = co.resolve
    monkeypatch.setattr(
        co, "resolve", lambda root, path: [] if path.endswith(".ability.text") else real(root, path)
    )
    with pytest.raises(AssertionError, match="finds 0, not its text"):
        co.build_options(struct, [spec])


def test_an_option_ability_gets_its_save_and_damage_from_its_text():
    item = _structure(
        {
            "name": "Death Blossom",
            "text": "dealing 3d6 poison damage (DC 20 basic Fortitude save).",
        }
    )
    assert [(d["formula"], d["damage_type"]) for d in item["damage"]] == [("3d6", "poison")]
    assert [(s["dc"], s["save_type"]) for s in item["saving_throw"]] == [(20, "Fort")]


def test_an_option_ability_with_dice_the_extractor_misses_fails():
    with pytest.raises(AssertionError, match="dice"):
        _structure({"name": "Odd", "text": "It rolls 2d6 and keeps the higher."})


def test_a_universal_ability_short_form_uses_its_grammar():
    item = _structure(
        {
            "name": "Swallow Whole",
            "text": "Large, 3d10+8 bludgeoning, Rupture 24",
            "link": {"game-obj": "MonsterAbilities", "aonid": 77},
        }
    )
    assert item["rupture"] == 24 and item["damage"][0]["formula"] == "3d10+8"


def test_revised_replaces_the_ability_in_place_with_new_text_and_fields():
    struct = _struct([_sidebar("Box")])
    struct["stat_block"]["defense"]["automatic_abilities"] = [_ability("Smoke", text="Old. Lasts.")]
    revised = co.revised("Smoke", co.AUTO, "Old.", "New.", saving_throw=[{"dc": 29}])
    (effect,) = _build(struct, revised)["changes"][0]["effects"]
    assert effect["operation"] == "replace"
    assert effect["target"] == "$.defense.automatic_abilities[?(@.name=='Smoke')]"
    assert effect["value"]["text"] == "New. Lasts."
    assert effect["value"]["saving_throw"] == [{"dc": 29}]
    with pytest.raises(AssertionError, match="removed"):
        _build(struct, co.remove("Smoke", co.AUTO), revised)
    with pytest.raises(AssertionError, match="twice"):
        _build(struct, revised, co.reword("Smoke", co.AUTO, "Lasts", "Ends"))


def test_a_prose_label_that_names_a_choice_stays_prose():
    section = {"name": "Variants", "text": "<b>Crypt</b>: The sponge gains negative healing."}
    _take_option_source(section, printed={"Crypt"}, prose={"Crypt"})
    assert "abilities" not in section


def test_inky_substance_dice_are_the_strikes_not_its_own():
    text = "its splatter Strike deals 2d6+4 damage (in addition to splatter)"
    assert "damage" not in _structure({"name": "Inky Substance", "text": text}, 1221)
    assert _structure({"name": "Draconic Bite", "text": "deals an extra 4d6 damage"})["damage"]


def test_a_prose_label_not_printed_fails(monkeypatch):
    struct = _struct([_sidebar("Box", text="<b>Crypt</b>: gains negative healing.")], aonid=77777)
    monkeypatch.setitem(
        co.TABLE, 77777, [_option(co.add_item(co.WEAK, {"name": "x"}), sidebars=["Box"])]
    )
    monkeypatch.setitem(co.PROSE_LABELS, 77777, {"Crypt", "Toxic Lair"})
    with pytest.raises(AssertionError, match="Toxic Lair"):
        sidebar_abilities_pass(struct)


def test_a_prose_label_bolded_with_its_colon_is_found(monkeypatch):
    struct = _struct([_sidebar("Box", text="<b>Crypt:</b> gains negative healing.")], aonid=77777)
    monkeypatch.setitem(
        co.TABLE, 77777, [_option(co.add_item(co.WEAK, {"name": "x"}), sidebars=["Box"])]
    )
    monkeypatch.setitem(co.PROSE_LABELS, 77777, {"Crypt"})
    sidebar_abilities_pass(struct)


def test_an_option_ability_gets_its_area_and_recharge():
    item = _structure(
        {
            "name": "Spray",
            "text": "A 30-foot cone, 9d6 acid damage. The chimera can't use Spray again for 1d4 rounds.",
        }
    )
    assert item["frequency"] == "1d4 rounds"
    assert [(a["size"], a["shape"]) for a in item["area"]] == [(30, "cone")]


@pytest.mark.parametrize("aonid", [815, 4563])
def test_misaligned_gears_takes_its_damage_and_deals_none(aonid):
    text = "It loses Rev Up, and if it Strides more than once per round, it takes 1d10 damage."
    assert "damage" not in _structure({"name": "Misaligned Gears", "text": text}, aonid)


def test_a_recharge_wording_it_does_not_know_fails():
    with pytest.raises(AssertionError, match="recharge"):
        _structure({"name": "Breath", "text": "It can't use Breath again until it rests."})


def test_an_effect_field_is_read_like_text():
    item = _structure(
        {
            "name": "Death Throes",
            "trigger": "It dies",
            "effect": "Creatures take 3d8 fire damage (DC 24 basic Reflex save).",
        }
    )
    assert item["damage"][0]["formula"] == "3d8" and item["saving_throw"][0]["dc"] == 24


def test_a_dice_exception_keeps_its_save():
    text = "The spellvoid regains 2d8 Hit Points, and the target must attempt a DC 24 Will save."
    item = _structure({"name": "Feed on Magic", "effect": text}, 414)
    assert "damage" not in item and item["saving_throw"][0]["dc"] == 24


def test_a_trait_comes_from_the_trait_db_in_the_records_edition(monkeypatch):
    def _db(holder):
        (t,) = holder["traits"]
        t.update(edition="remastered", aonid=5)

    monkeypatch.setattr(co, "trait_db_pass", _db)
    assert co._db_trait("holy", "remastered")["aonid"] == 5
    with pytest.raises(AssertionError, match="no legacy row"):
        co._db_trait("holy", "legacy")


def test_an_added_ability_is_structured_from_its_text():
    printed = _ability("Burst", text="It deals 4d6 fire damage (DC 20 basic Reflex save).")
    opt = _build(_struct([_sidebar("Box", [printed])]), co.add("Burst", co.OA))
    item = opt["changes"][0]["effects"][0]["item"]
    assert item["damage"][0]["formula"] == "4d6" and item["saving_throw"][0]["dc"] == 20


def test_what_an_ability_already_has_is_kept():
    kept = {"damage": ["d"], "saving_throw": ["s"], "area": ["a"], "frequency": "f"}
    text = "A 30-foot cone deals 9d6 fire damage (DC 20 basic Reflex save)."
    item = _structure({"name": "P", "text": text, **kept})
    assert {k: item[k] for k in kept} == kept


def test_a_die_printed_twice_must_land_twice_unless_the_page_says_so():
    with pytest.raises(AssertionError, match="dice"):
        _structure({"name": "X", "text": "deals 2d6 fire damage and 2d6 splash damage"})
    wick = "takes 1d4 persistent fire damage; this increases the persistent fire damage by 1d4."
    assert len(_structure({"name": "Light the Living Wick", "text": wick}, 414)["damage"]) == 1
    with pytest.raises(AssertionError, match="dice"):
        _structure({"name": "Light the Living Wick", "text": wick}, 1)


def test_a_dice_exception_holds_only_on_its_own_page():
    item = _structure({"name": "Feed on Magic", "text": "deals 3d6 fire damage"}, 1)
    assert item["damage"][0]["formula"] == "3d6"


def test_a_recharge_is_read_with_cannot_and_an_unread_one_fails():
    text = "It deals 4d6 fire damage. It cannot use Breath again for 1d4 rounds."
    assert _structure({"name": "B", "text": text})["frequency"] == "1d4 rounds"
    wordings = [
        "It cannot use Breath again until it rests.",
        "It can again after 1d4 rounds.",
        "It recharges again in 1d4 rounds.",
        "Usable again for 1d4 rounds.",
        "Again in 1d4 rounds.",
        "It recharges after 1d4 rounds.",
        "It can't use Breath for the next 1d4 rounds.",
    ]
    for unread in wordings:
        with pytest.raises(AssertionError, match="recharge"):
            _structure({"name": "B", "text": unread})


def test_once_every_is_read_as_a_recharge():
    # Graveknight's print, and the same with the ability named.
    for text in (
        "The graveknight can use this ability once every 1d4 rounds.",
        "Seldeg can use Blast once every 1d4 rounds.",
    ):
        assert _structure({"name": "Blast", "text": text})["frequency"] == "1d4 rounds"
    with pytest.raises(AssertionError, match="recharge"):
        _structure({"name": "Blast", "text": "It can use Bolt once every 1d4 rounds."})


def test_a_two_digit_duration_is_not_a_die():
    assert "damage" not in _structure({"name": "B", "text": "It is stunned for 1d10 rounds."})


def test_a_universal_ability_reads_its_short_form_in_effect_and_prose_as_any_ability():
    link = {"game-obj": "MonsterAbilities"}
    swallow = {"name": "Swallow Whole", "effect": "Large, 3d10+8 bludgeoning, Rupture 24"}
    assert _structure({**swallow, "link": link})["rupture"] == 24
    prose = {"name": "Change Shape", "text": "It deals 3d6 fire damage (DC 20 basic Reflex save)."}
    item = _structure({**prose, "link": link})
    assert item["damage"][0]["formula"] == "3d6" and item["saving_throw"][0]["dc"] == 20


def test_the_spells_adapt_is_applied():
    struct = _struct([_sidebar("Box", spells=[_spell_block()])])
    spells = co.spells("Primal Prepared Spells", adapt=lambda b: {**b, "spell_attack": 7})
    item = _build(struct, spells)["changes"][0]["effects"][0]["item"]
    assert item["spells"]["spell_attack"] == 7


def test_a_spell_list_printed_twice_fails():
    struct = _struct([_sidebar("Box", spells=[_spell_block(), _spell_block()])])
    with pytest.raises(AssertionError, match="printed twice"):
        _build(struct, co.spells("Primal Prepared Spells"))


def test_grow_wraps_an_ability_but_not_a_spell_list():
    struct = _struct([_sidebar("Box", [_ability("A")], spells=[_spell_block()])])
    builder = co._Builder(struct, _option(sidebars=["Box"]))
    builder.grow(
        [builder.effect(co.add("A", co.OA)), builder.effect(co.spells(_spell_block()["name"]))]
    )
    a, s = builder.sb["offense"]["offensive_actions"][-2:]
    assert a["offensive_action_type"] == "ability" and a["ability"]["name"] == "A"
    assert s["offensive_action_type"] == "spells" and s["spells"] == _spell_block()


def test_grow_adds_an_ability_outside_offensive_actions_unwrapped():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    builder = co._Builder(struct, _option(sidebars=["Box"]))
    effect = builder.effect(co.add("A", co.AUTO))
    builder.grow([effect])
    assert builder.sb["defense"]["automatic_abilities"][-1] == effect["item"]


def test_a_templates_only_choice_may_come_first():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    elite = co.choice("Crimson", templates=[co.ELITE_REMASTERED])
    effect = _build(struct, co.select("w", 1, 1, [elite, co.choice("A", co.add("A", co.AUTO))]))
    assert effect["changes"][0]["effects"][0]["target"] == co.AUTO
    with pytest.raises(AssertionError, match="no choice has an effect"):
        _build(struct, co.select("w", 1, 1, [elite]))


def test_a_template_applies_once_within_an_option():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    elite = [co.ELITE_REMASTERED]
    pick = co.choice("A", co.add("A", co.AUTO), templates=elite)
    with pytest.raises(AssertionError, match="twice"):
        _build(struct, co.select("w", 1, 1, [pick]), templates=elite)
    other = co.choice("B", templates=elite)
    with pytest.raises(AssertionError, match="claim"):
        _build(struct, co.select("w", 1, 2, [pick, other]))


def test_a_later_change_can_target_what_a_select_added():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    struct["sections"][0]["option_strikes"] = [_oa("Melee", "horn")]
    spec = _option(sidebars=["Box"])
    horn = f"{co.OA}[?(@.attack.weapon=='horn')].attack.weapon"
    spec["changes"] = [
        co.change("one", co.select("h", 1, 1, [co.choice("Horn", co.strike("horn"))])),
        co.change("two", co.add("A", co.AUTO), co.replace(horn, "great horn")),
    ]
    (option,) = co.build_options(struct, [spec])
    assert option["changes"][1]["effects"][1]["target"] == horn


def test_revised_and_a_replace_inside_it_clash():
    struct = _struct([_sidebar("Box")])
    struct["stat_block"]["defense"]["automatic_abilities"] = [_ability("Smoke", text="Old.")]
    revised = co.revised("Smoke", co.AUTO, "Old.", "New.")
    inside = co.replace(f"{co.AUTO}[?(@.name=='Smoke')].text", "x")
    for first, second in [(revised, inside), (inside, revised)]:
        with pytest.raises(AssertionError, match="option changes"):
            _build(struct, first, second)
    with pytest.raises(AssertionError, match="not printed once"):
        _build(struct, co.revised("Smoke", co.AUTO, "Gone.", "New."))


def test_two_options_that_adjust_one_number_clash():
    hp = co.adjust(co.HP, 10)
    with pytest.raises(AssertionError, match="both change"):
        _two([co.add("A", co.AUTO), hp], [hp])


def test_a_strike_with_its_action_icon_against_the_bold_parses():
    icon = '<span class="action" title="Single Action">[one-action]</span>'
    text = f"<b>Melee</b>{icon}flare +12, <b>Damage</b> 2d6 fire<br/><b>Glow</b> It glows."
    section = {"name": "Candles", "text": text}
    _take_option_source(section, set())
    (flare,) = section["option_strikes"]
    assert flare["attack"]["weapon"] == "flare"
    assert flare["attack"]["action_type"]["name"] == "One Action"


def test_a_family_head_reaches_the_option_and_its_text_goes(monkeypatch):
    icon = '<span class="action" title="Single Action">[one-action]</span>'
    parts = [
        {"name": "<i>Wolf Head</i>", "text": " "},
        {
            "name": "Melee",
            "text": f"{icon} wolf jaws +20, <b>Damage</b> 2d8+10 piercing<br/>"
            "<b>Howl</b> The head howls.",
        },
    ]
    family = {"name": "Kin", "sections": [{"name": "Kin Heads", "text": "x", "sections": parts}]}
    struct = _struct([{"name": "Kin Beast", "type": "section", "text": "heads"}, family], 77777)
    monkeypatch.setitem(co.FAMILY_SOURCES, 77777, ("Kin Beast", "Kin Heads"))
    spec = _option(co.strike("wolf jaws"), co.add("Howl", co.OA), sidebars=["Kin Beast"])
    monkeypatch.setitem(co.TABLE, 77777, [spec])
    co.stash_family_sources(struct)
    sidebar_abilities_pass(struct)
    assert all("text" not in b for b in co.family_blocks(struct))
    strike, howl = co.build_options(struct, [spec])[0]["changes"][0]["effects"]
    assert strike["item"]["attack"]["weapon"] == "wolf jaws" and howl["item"]["name"] == "Howl"


def test_the_chimera_heads_carry_their_head_effects():
    _, _, phantasmal, _ = co._chimera_head("Phantasmal Beast Head", "jaws", [])
    assert [e[1] for e in phantasmal[1:]] == [co.RES]
    assert phantasmal[1][2]["name"] == "all damage" and phantasmal[1][2]["value"] == 5
    _, _, roc, _ = co._chimera_head("Screeching Roc Head", "beak", [])
    fly = f"{co.SPEEDS}[?(@.movement_type=='fly')]"
    assert [e[1:] for e in roc[1:]] == [(f"{fly}.value", 50), (f"{fly}.name", "fly 50 feet")]


def test_a_dragon_type_sets_its_energy_on_the_jaws_and_breath():
    _, _, effects, _ = co._dragon_type("fire")
    jaws = f"{co.OA}[?(@.attack.weapon=='dragon jaws')].attack"
    assert effects[0] == (
        "replace",
        f"{jaws}.damage[?(@.damage_type=='energy')].damage_type",
        "fire",
    )
    assert [e[2][0]["damage_type"] for e in effects[2:]] == ["fire", "fire"]


def test_soulbound_drops_the_master_link_and_sanctified_marks_the_strikes():
    (change,) = co._soulbound("x")["changes"]
    assert ("remove", "Master Link", co.IA) in change["effects"]
    _, _, effects, _ = co._sanctified("holy")
    assert [e[2] for e in effects] == [
        co.TRAITS,
        f"{co._strike_path('jaws')}.traits",
        f"{co._strike_path('claw')}.traits",
    ]


def test_once_per_round_in_prose_is_not_a_frequency():
    text = "if it Strides more than once per round, it takes 1d10 damage."
    assert "frequency" not in _structure({"name": "Misaligned Gears", "text": text}, 815)


def test_a_universal_name_without_its_link_is_read_as_any_ability():
    text = "Large, 3d10+8 bludgeoning, Rupture 24"
    with pytest.raises(AssertionError, match="dice"):
        _structure({"name": "Swallow Whole", "text": text})


def test_a_family_heading_printed_twice_fails_and_a_ranged_block_is_kept():
    struct = _chimera_page([{"name": "Wolf Head"}, {"name": "Ranged", "text": "spit +12"}])
    co.stash_family_sources(struct)
    assert [b["text"] for b in co.family_blocks(struct)] == ["<b>Ranged</b> spit +12"]
    twice = _chimera_page([])
    twice["sections"].append({"name": "Greater Chimera Heads", "sections": []})
    with pytest.raises(AssertionError, match="2 sections match"):
        co.stash_family_sources(twice)


def test_the_builder_reads_dice_exceptions_on_its_own_page():
    gears = _ability("Misaligned Gears", text="it takes 1d10 damage.")

    def item(aonid):
        opt = _build(
            _struct([_sidebar("Box", [gears])], aonid=aonid), co.add(gears["name"], co.AUTO)
        )
        return opt["changes"][0]["effects"][0]["item"]

    assert "damage" not in item(815) and item(99999)["damage"][0]["formula"] == "1d10"


def test_a_recharge_without_again_is_read():
    text = "It deals 4d6 fire damage. It can't use Breath for 1d4 rounds."
    assert _structure({"name": "Breath", "text": text})["frequency"] == "1d4 rounds"
    with pytest.raises(AssertionError, match="recharge"):
        _structure({"name": "Breath", "text": "It can't use Breath for 1d4 hours."})


@pytest.mark.parametrize(
    "text",
    [
        "It deals 4d6 fire damage, and the target can't use reactions for 1d4 rounds.",
        "It deals 4d6 fire damage. The target can't speak for 1d4 rounds.",
        "It deals 4d6 fire damage. It must wait 1d4 rounds before doing so again.",
    ],
)
def test_a_condition_on_the_target_or_a_wait_is_not_read_as_a_recharge(text):
    with pytest.raises(AssertionError, match="recharge"):
        _structure({"name": "Breath", "text": text})


def test_paths_overlap_only_at_a_field_boundary():
    path = "$.a[?(@.name=='X')]"
    assert co._nested(path, path + ".text") and co._nested("$.a", "$.a[?(@.name=='X')]")
    assert not co._nested("$.ab", "$.abc") and not co._nested("$.a", "$.ab.c")


def test_two_options_that_grow_it_or_change_one_ability_twice_clash():
    with pytest.raises(AssertionError, match="both change"):
        struct = _struct([_sidebar("One"), _sidebar("Two")])
        struct["stat_block"]["creature_type"] = {"size": "Small"}
        co.build_options(
            struct,
            [
                {"id": "one", "name": "One", "changes": [co.change("p", co.size_up())]},
                {"id": "two", "name": "Two", "changes": [co.change("p", co.size_up())]},
            ],
        )
    struct = _struct([_sidebar("One"), _sidebar("Two")])
    struct["stat_block"]["defense"]["automatic_abilities"] = [_ability("Smoke", text="Old.")]
    revised = co.revised("Smoke", co.AUTO, "Old.", "New.")
    inside = co.replace(f"{co.AUTO}[?(@.name=='Smoke')].text", "x")
    for first, second in [(revised, inside), (inside, revised)]:
        with pytest.raises(AssertionError, match="inside"):
            co.build_options(
                struct,
                [
                    {"id": "one", "name": "One", "changes": [co.change("p", first)]},
                    {"id": "two", "name": "Two", "changes": [co.change("p", second)]},
                ],
            )


def test_two_options_that_add_one_spell_list_must_print_it_alike():
    other = {**_spell_block(), "spell_list": [{"level": 1}]}
    struct = _struct([_sidebar("One", spells=[_spell_block()]), _sidebar("Two", spells=[other])])
    name = _spell_block()["name"]
    with pytest.raises(AssertionError, match="differently"):
        co.build_options(
            struct,
            [
                {"id": "one", "name": "One", "changes": [co.change("p", co.spells(name))]},
                {"id": "two", "name": "Two", "changes": [co.change("p", co.spells(name))]},
            ],
        )


def test_a_spell_list_added_twice_or_already_there_fails():
    struct = _struct([_sidebar("Box", spells=[_spell_block()])])
    name = _spell_block()["name"]
    with pytest.raises(AssertionError, match="twice"):
        _build(struct, co.spells(name), co.spells(name))
    struct["stat_block"]["offense"]["offensive_actions"].append(_oa(name))
    with pytest.raises(AssertionError, match="already in"):
        _build(struct, co.spells(name))


@pytest.mark.parametrize("unit", ["rounds", "minutes", "hours", "days", "round"])
def test_a_duration_in_any_unit_is_not_a_die(unit):
    assert "damage" not in _structure({"name": "B", "text": f"It is stunned for 1d10 {unit}."})


def test_a_duration_with_a_modifier_is_not_a_die():
    assert "damage" not in _structure({"name": "B", "text": "It is stunned for 1d4+1 rounds."})


def test_a_recharge_with_a_curly_apostrophe_is_read():
    text = "It deals 4d6 fire damage. It can’t use Breath for 1d4 rounds."
    assert _structure({"name": "Breath", "text": text})["frequency"] == "1d4 rounds"


def _choices(choices):
    return {name: (effects, templates) for _, name, effects, templates in choices}


def test_the_rotbomber_energies_swap_the_negative_trait():
    pustule = f"{co.OA}[?(@.attack.weapon=='necrotic pustule')].attack"
    for effects, _ in _choices(co._rotbomber_energies()).values():
        assert ("remove", "Negative", f"{pustule}.traits") in effects


def test_the_brood_variance_prints_each_worm():
    worms = _choices(co._brood_variance())
    assert worms["Crimson Worm"][1] == [co.ELITE_LEGACY]
    assert worms["Gray Worm"][0][0] == ("add_item", co.HP_AUTO, co._NEGATIVE_HEALING)


def test_the_sponge_variants_and_graffiti_media_carry_print_s_numbers():
    sponges = _choices(co._sponge_variants())
    slither = f"{co.OA}[?(@.name=='Swarming Slither')].ability.damage"
    fiendish = [e for e in sponges["Fiendish Temple"][0] if e[:2] == ("replace", slither)]
    assert [d["formula"] for d in fiendish[0][2]] == ["2d10", "1d6"]
    assert ("replace", co.HP, 60) in _choices(co._graffiti_media())["Ink"][0]


def test_the_melfesh_and_alternate_abilities_remove_what_they_replace():
    smolder = co._melfesh(*co._MELFESH[0])["changes"][0]["effects"]
    assert smolder[0] == ("remove", "Terrorspores", co.AUTO)
    block = co._alternate(co._KUWORSYS, "Rain Blows", co.OA)["changes"][0]["effects"]
    choices = block[-1][4]
    assert [c[2] for c in choices] == [[("remove", n, t)] for n, t in co._KUWORSYS_BASE]


def test_the_variant_minotaurs_diets_and_chupacabra_jaws_are_as_printed():
    (change,) = co._variant_minotaurs()["changes"]
    variants = _choices(change["effects"][0][4])
    assert ("remove", "Powerful Charge", co.OA) in variants["Shaggy"][0]
    assert ("remove", "Hunted Fear", co.OA) in variants["Great-Horned"][0]
    _, _, (diet,), _ = co._diet("Life Energy", "negative")
    assert diet[0] == "replace" and diet[2] == "negative"
    assert co._CHUPACABRA_JAWS[0]["formula"] == "2d6+3"


def test_the_templates_point_at_aon_s_elite_and_weak():
    ids = [t["aonid"] for t in (co.ELITE_LEGACY, co.WEAK_LEGACY, co.ELITE_REMASTERED)]
    assert ids + [co.WEAK_REMASTERED["aonid"]] == [1, 2, 22, 23]
    assert co.WEAK_LEGACY["name"] == co.WEAK_REMASTERED["name"] == "Weak"


def test_two_picks_that_change_one_ability_and_a_field_inside_it_clash():
    struct = _struct([_sidebar("Box")])
    struct["stat_block"]["defense"]["automatic_abilities"] = [_ability("Smoke", text="Old.")]
    revised = co.choice("Revised", co.revised("Smoke", co.AUTO, "Old.", "New."))
    inside = co.choice("Inside", co.replace(f"{co.AUTO}[?(@.name=='Smoke')].text", "x"))
    for picks in ([revised, inside], [inside, revised]):
        with pytest.raises(AssertionError, match="two choices claim"):
            _build(struct, co.select("s", 1, 2, picks))
        # One pick of the two: they are alternatives, and its own option does not clash.
        co.build_options(struct, [_option(co.select("s", 1, 1, picks), sidebars=["Box"])])


def test_two_options_that_add_one_effect_ability_must_print_it_alike():
    struct = _struct([_sidebar("One", [_ability("T", effect="Prone.")])])
    struct["sections"].append(_sidebar("Two", [_ability("T", effect="Blinded.")]))
    with pytest.raises(AssertionError, match="differently"):
        co.build_options(
            struct,
            [
                {"id": "one", "name": "One", "changes": [co.change("p", co.add("T", co.AUTO))]},
                {"id": "two", "name": "Two", "changes": [co.change("p", co.add("T", co.AUTO))]},
            ],
        )


def test_two_options_that_add_one_trigger_ability_must_print_it_alike():
    struct = _struct([_sidebar("One", [_ability("T", trigger="It is hit.")])])
    struct["sections"].append(_sidebar("Two", [_ability("T", trigger="It dies.")]))
    with pytest.raises(AssertionError, match="differently"):
        co.build_options(
            struct,
            [
                {"id": "one", "name": "One", "changes": [co.change("p", co.add("T", co.AUTO))]},
                {"id": "two", "name": "Two", "changes": [co.change("p", co.add("T", co.AUTO))]},
            ],
        )


@pytest.mark.parametrize("aonid, dc, attack", [(954, 24, 16), (953, 18, 10)])
def test_each_shipboard_page_takes_its_own_npc_s_numbers(aonid, dc, attack):
    (option,) = co.TABLE[aonid]
    (spec,) = [e for c in option["changes"] for e in c["effects"] if e[0] == "spells"]
    block = spec[3](_gmg_shipboard())
    assert (block["saving_throw"]["dc"], block["spell_attack"]) == (dc, attack)


def test_one_option_cannot_remove_what_another_changes():
    struct = _struct([_sidebar("One"), _sidebar("Two")])
    struct["stat_block"]["defense"]["automatic_abilities"] = [_ability("Smoke", text="Smoke.")]
    smoke = f"{co.AUTO}[?(@.name=='Smoke')]"
    others = [
        co.replace(f"{smoke}.text", "x"),
        co.reword("Smoke", co.AUTO, "Smoke.", "Fog."),
        co.revised("Smoke", co.AUTO, "Smoke.", "Fog."),
    ]
    for other in others:
        pair = [co.change("p", co.remove("Smoke", co.AUTO)), co.change("p", other)]
        for first, second in (pair, pair[::-1]):
            options = [
                {"id": "one", "name": "One", "changes": [first]},
                {"id": "two", "name": "Two", "changes": [second]},
            ]
            with pytest.raises(AssertionError, match="Smoke"):
                co.build_options(struct, options)
    both = [co.change("p", co.remove("Smoke", co.AUTO))]
    co.build_options(
        struct,
        [
            {"id": "one", "name": "One", "changes": both},
            {"id": "two", "name": "Two", "changes": both},
        ],
    )


def _holds(tree, needle):
    if tree == needle:
        return True
    items = tree.values() if isinstance(tree, dict) else tree
    return isinstance(tree, (dict, list, tuple)) and any(_holds(t, needle) for t in items)


# Print's numbers, each as its own effect: a TABLE row typed wrong loses it.
@pytest.mark.parametrize(
    "aonid, needle",
    [
        (3613, co.adjust(co.AC, -2)),
        (429, co.add_item(co.RES, co._named("resistance", "fire", 5))),
        (584, co.speed("fly", 50)),
        (2880, co.speed("fly", 50)),
        (584, co._damage("2d6+3", "piercing")),
        (4374, co._innate("Divine", "mist", 1606, 2, 3)),
        (2639, co.universal_handle_save_dc("DC 29 Reflex")),
        (4026, co.WEAK_REMASTERED),
        (4026, co.add_item(co.WEAK, co._named("weakness", "bludgeoning", 10))),
        *[(2157, f"{e} damage") for e in ("cold", "fire", "electricity", "sonic")],
        (2705, co.add_item(co.IMM, co._named("immunity", "fire"))),
        (2705, co.ELITE_LEGACY),
        (2705, "swim 40 feet"),
        (2705, co.add_item(co.WEAK, co._named("weakness", "positive", 5))),
        (2705, co.add_item(co.IMM, co._named("immunity", "cold"))),
        (1368, co.add_item(co.WEAK, co._named("weakness", "cold iron", 5))),
        (1368, co.add_item(co.WEAK, co._named("weakness", "good", 5))),
        (1368, [co._damage("2d10", "acid"), co._damage("1d6", "evil")]),
        (1368, [co._damage("1d10", "acid"), co._damage("1d10", "poison")]),
        (1368, co.speed("swim", 20)),
        (301, co.remove("Hunted Fear", co.OA)),
        (301, "Strike's damage is increased to 2d8+10." + co._IMPALE),
        (3099, co.remove("Hunted Fear", co.OA)),
        (3213, co._damage("2d10+13", "bludgeoning")),
        (3213, co._damage("2d6+11", "bludgeoning")),
        (1734, co.speed("burrow", 15)),
        (1733, co.replace(co._SLING_RELOAD, "0")),
        (2795, "mental"),
        (2795, "negative"),
        (3257, co._damage("12d6", "fire")),
        (3257, co._damage("4d6", "fire")),
        *[(1368, e) for e in co._speed_to("climb", 30, "climb 30 feet")],
        *[(1368, e) for e in co._speed_to("walk", 30, "30 feet")],
        (1221, co._damage("2d6+4", "bludgeoning")),
        (1221, co.replace(co.HP, 60)),
        (1221, co.add_item(co.WEAK, co._named("weakness", "water", 5))),
        (642, co._innate("Divine", "obscuring mist", 210, 2, 3)),
        (414, co.speed("swim", 50)),
        (815, co._damage("2d10+5", "bludgeoning")),
        (4563, co._damage("2d10+5", "bludgeoning")),
    ],
)
def test_each_page_s_printed_numbers_are_in_its_options(aonid, needle):
    assert _holds(co.TABLE[aonid], needle)


# Every trait, removal and addition each page's options make, by name: a row dropped from
# TABLE loses one. The builder checks each name against the page when it parses.
_PRINTED_CHANGES = {
    264: [
        "remove Master Link",
        "remove can’t speak any language",
        "remove master link",
        "trait soulbound",
    ],
    301: ["add_item Shaggy", "remove Hunted Fear", "remove Powerful Charge"],
    414: [
        "add Feed on Magic",
        "add Heat Mirage",
        "add Light the Living Wick",
        "add Show the Looming Moon",
        "add_item Aquatic Ambush",
        "add_item swim 50 feet",
        "remove Electricity",
        "remove Feed on Fear",
        "remove Feed on Fear",
        "remove Go Dark",
        "remove Melee",
        "trait amphibious",
        "trait cold",
    ],
    429: ["add_item fire"],
    533: ["add Soapy Effluence"],
    584: ["add_item fly 50 feet"],
    642: ["add_item Divine Innate Spells"],
    815: ["add Misaligned Gears", "add Stuck in a Rut", "remove Rev Up"],
    953: ["remove Pike and Strike", "spells Primal Prepared Spells"],
    954: ["remove Dual Disarm", "spells Primal Prepared Spells"],
    1221: ["add Absorb Blood", "add Cone of Chalk", "add Inky Substance", "add_item water"],
    1368: [
        "add_item cold iron",
        "add_item good",
        "add_item negative healing",
        "add_item swim 20 feet",
    ],
    1733: [
        "add Careless Block",
        "add Rain Blows",
        "add Rapid Bombardment",
        "add Smash and Grab",
        "remove Addictive Exhaustion",
        "remove Addictive Exhaustion",
        "remove Addictive Exhaustion",
        "remove Addictive Exhaustion",
        "remove Gauge Potential",
        "remove Gauge Potential",
        "remove Gauge Potential",
        "remove Gauge Potential",
        "remove Infect Scent",
        "remove Infect Scent",
        "remove Infect Scent",
        "remove Infect Scent",
        "remove Infectious Spores",
        "remove Infectious Spores",
        "remove Infectious Spores",
        "remove Infectious Spores",
        "remove Pinion",
        "remove Pinion",
        "remove Pinion",
        "remove Pinion",
        "remove Rear Back",
        "remove Rear Back",
        "remove Rear Back",
        "remove Rear Back",
        "remove Yank",
        "remove Yank",
        "remove Yank",
        "remove Yank",
    ],
    1734: [
        "add Burrowing Grasp",
        "add Corpse Bomb",
        "add Death Throes",
        "add False Synapses",
        "add Flame Lash",
        "add Mycelial Tomb",
        "add Smolderstench",
        "add Swell",
        "add Torrential Advance",
        "add Vent Flames",
        "add_item burrow 15 feet",
        "remove Envelop",
        "remove Envelop",
        "remove Envelop",
        "remove Ranged",
        "remove Reactive Growth",
        "remove Reactive Growth",
        "remove Spore Cloud",
        "remove Spore Cloud",
        "remove Spore Cloud",
        "remove Spore Cloud",
        "remove Sporesight",
        "remove Terrorspores",
        "remove Terrorspores",
        "remove fly 30 feet",
        "remove sporesight",
    ],
    1739: [
        "add Change Shape",
        "add Change Shape",
        "add Resonant Terror",
        "add Resonant Terror",
        "add Vanishing Leap",
        "add Vanishing Leap",
        "remove Frightful Presence",
        "remove Frightful Presence",
    ],
    1743: [
        "add Befouling Odor",
        "add Crocodile Tears",
        "add Crushing Weight",
        "add Fallen Victim",
        "add Ichor Coating",
        "add Ichor Trail",
        "remove Aquatic Ambush",
        "remove Aquatic Ambush",
        "remove Aquatic Ambush",
        "remove Aquatic Ambush",
        "remove Aquatic Ambush",
        "remove Aquatic Ambush",
        "remove Baleful Glare",
        "remove Baleful Glare",
        "remove Baleful Glare",
        "remove Baleful Glare",
        "remove Baleful Glare",
        "remove Baleful Glare",
        "remove Ferocity",
        "remove Ferocity",
        "remove Ferocity",
        "remove Ferocity",
        "remove Ferocity",
        "remove Ferocity",
        "remove Frozen Contemplation",
        "remove Frozen Contemplation",
        "remove Frozen Contemplation",
        "remove Frozen Contemplation",
        "remove Frozen Contemplation",
        "remove Frozen Contemplation",
        "remove Swallow Whole",
        "remove Swallow Whole",
        "remove Swallow Whole",
        "remove Swallow Whole",
        "remove Swallow Whole",
        "remove Swallow Whole",
        "remove Territorial Rage",
        "remove Territorial Rage",
        "remove Territorial Rage",
        "remove Territorial Rage",
        "remove Territorial Rage",
        "remove Territorial Rage",
        "remove Unnatural Vengeance",
        "remove Unnatural Vengeance",
        "remove Unnatural Vengeance",
        "remove Unnatural Vengeance",
        "remove Unnatural Vengeance",
        "remove Unnatural Vengeance",
        "remove Voltaic Blow",
        "remove Voltaic Blow",
        "remove Voltaic Blow",
        "remove Voltaic Blow",
        "remove Voltaic Blow",
        "remove Voltaic Blow",
        "remove negative healing",
        "remove negative healing",
        "remove negative healing",
        "remove negative healing",
        "remove negative healing",
        "remove negative healing",
    ],
    2050: ["add Blood Roots", "add Death Blossom", "remove Putrid Sap", "remove Putrid Sap"],
    2081: ["trait mutant"],
    2157: [
        "remove Negative",
        "remove Negative",
        "remove Negative",
        "remove Negative",
        "trait cold",
        "trait electricity",
        "trait fire",
        "trait sonic",
    ],
    2683: ["add_item Juice Shower", "remove Juice Shower", "remove Juice Shower", "remove fire"],
    2705: ["add_item cold", "add_item fire", "add_item negative healing", "add_item positive"],
    2880: ["add_item fly 50 feet"],
    3001: [
        "trait holy",
        "trait holy",
        "trait holy",
        "trait unholy",
        "trait unholy",
        "trait unholy",
    ],
    3056: [
        "remove Master Link",
        "remove can't speak any language",
        "remove master link",
        "remove spirit",
        "trait soulbound",
    ],
    3093: ["add Manticore Venom", "remove Ranged", "remove Spike Volley"],
    3099: ["add_item Shaggy", "remove Hunted Fear", "remove Powerful Charge"],
    3133: ["add Energy Blast"],
    3213: ["add Serpentstone Breath", "remove Binding Stone", "remove Inexorable March"],
    3257: [
        "add Chimeric Venom",
        "add Draconic Bite",
        "add Dragon Breath",
        "add Ear-splitting Screech",
        "add Freezing Breath",
        "add Incorporeal Features",
        "add Powerful Wings",
        "add Swallow Whole",
        "add_item all damage",
    ],
    3293: [
        "add Abysium",
        "add Adamantine",
        "add Djezet",
        "add Inubrix",
        "add Noqual",
        "add Orichalcum",
        "add Siccatite",
        "add_item physical",
        "remove Skymetal Metamorphosis",
    ],
    3397: ["add Mounted Troop"],
    3516: [
        "add Big Game Hunter",
        "add Brutish Maneuvers",
        "add Far Swing",
        "add Mighty Swing",
        "remove Sudden Charge",
        "remove Sudden Charge",
        "remove Sudden Charge",
        "remove Sudden Charge",
    ],
    3577: ["remove Manipulate Puppets"],
    3600: ["remove Pike and Strike", "spells Primal Prepared Spells"],
    3604: ["remove Dual Disarm", "spells Primal Prepared Spells"],
    3613: ["add_item Defensive Advance", "add_item steel shield", "remove Axe Swipe"],
    4026: ["add_item bludgeoning"],
    4374: ["add_item Divine Innate Spells"],
    4563: ["add Misaligned Gears", "add Stuck in a Rut", "remove Rev Up"],
    5064: ["add Change Shape"],
}


def _named_changes(tree):
    if isinstance(tree, tuple) and tree and tree[0] in ("trait", "remove", "add", "spells"):
        return [f"{tree[0]} {tree[1]}"]
    if isinstance(tree, tuple) and tree and tree[0] == "add_item":
        return [f"add_item {tree[2]['name']}"]
    items = tree.values() if isinstance(tree, dict) else tree
    if not isinstance(tree, (dict, list, tuple)):
        return []
    return [n for t in items for n in _named_changes(t)]


@pytest.mark.parametrize("aonid", sorted(co.TABLE))
def test_each_page_s_named_changes_are_in_its_options(aonid):
    assert sorted(_named_changes(co.TABLE[aonid])) == _PRINTED_CHANGES.get(aonid, [])


def test_a_removed_element_s_field_cannot_be_replaced_too():
    smoke = f"{co.AUTO}[?(@.name=='Smoke')].text"
    struct = _struct([_sidebar("Box", [_ability("A")])])
    struct["stat_block"]["defense"]["automatic_abilities"] = [_ability("Smoke", text="Smoke.")]
    pair = (co.remove("Smoke", co.AUTO), co.replace(smoke, "x"))
    for effects in (pair, pair[::-1]):
        with pytest.raises(AssertionError, match="changes"):
            _build(struct, *effects)
    picks = [co.choice("R", co.remove("Smoke", co.AUTO)), co.choice("P", co.replace(smoke, "x"))]
    with pytest.raises(AssertionError, match="two choices"):
        _build(struct, co.select("s", 2, 2, picks))


def test_the_shipboard_split_names_one_of_its_two_npcs_and_leaves_print_alone():
    with pytest.raises(AssertionError, match="Captain"):
        co._shipboard_legacy("Captain")
    struct = _struct([_sidebar("Box", spells=[_gmg_shipboard()])])
    _build(struct, co.spells(co._SHIPBOARD, adapt=co._shipboard_legacy("bosun")))
    assert struct["sections"][0]["spells"][0] == _gmg_shipboard()


def test_a_later_change_can_target_any_choice_a_select_added():
    struct = _struct([_sidebar("Box", [_ability("A")])])
    struct["sections"][0]["option_strikes"] = [_oa("Melee", "horn"), _oa("Melee", "tusk")]
    tusk = f"{co.OA}[?(@.attack.weapon=='tusk')].attack.weapon"
    picks = [co.choice("Horn", co.strike("horn")), co.choice("Tusk", co.strike("tusk"))]
    spec = _option(sidebars=["Box"])
    spec["changes"] = [
        co.change("one", co.select("h", 1, 1, picks)),
        co.change("two", co.add("A", co.AUTO), co.replace(tusk, "great tusk")),
    ]
    (option,) = co.build_options(struct, [spec])
    assert option["changes"][1]["effects"][1]["target"] == tusk


def test_text_and_effect_are_both_read():
    item = _structure(
        {"name": "B", "text": "It deals 2d6 fire damage.", "effect": "DC 20 basic Reflex."}
    )
    assert item["damage"][0]["formula"] == "2d6" and item["saving_throw"][0]["dc"] == 20


@pytest.mark.parametrize(
    "after", ["It also takes 2d6 fire damage.", "Escape DC 20.", "It can do so again."]
)
def test_print_after_a_short_form_may_not_hold_a_die_a_dc_or_again(after):
    link = {"game-obj": "MonsterAbilities"}
    text = f"Large, 3d10+8 bludgeoning, Rupture 24. {after}"
    with pytest.raises(AssertionError, match="swallow whole"):
        _structure({"name": "Swallow Whole", "text": text, "link": link})
