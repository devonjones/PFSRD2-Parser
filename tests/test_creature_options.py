"""Printed creature options (PFSRD2-Parser-4xjv)."""

import pytest

from pfsrd2 import creature_options as co
from pfsrd2.creatures import _take_option_source, option_sections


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


def _struct(sections, aonid=99999, **sb):
    stat_block = {
        "offense": {
            "offensive_actions": [_oa("Melee", "jaws"), _oa("Ranged", "spike"), _oa("Spike Volley")]
        },
        "defense": {
            "automatic_abilities": [_ability("Frightful Presence")],
            "hitpoints": [{"hp": 10}, {"hp": 5}],
        },
    }
    stat_block.update(sb)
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


# find_source: monster-lab.md section 1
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


def test_names_match_before_they_are_stripped():
    side = _sidebar(" Box")
    assert co.find_source([side], "Box") is side


# resolve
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


# The builder's checks against the creature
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
        struct, co.select("pick", 1, 2, [co.choice("Other Thing", co.add("Other", co.AUTO))])
    )
    effect = opt["changes"][0]["effects"][0]
    assert effect["target"] == co.AUTO
    assert effect["selection"]["id"] == "pick"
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
    effect = _build(struct, ("puppets", "Manipulate Puppets", ["New"]))["changes"][0]["effects"][0]
    item = effect["item"]
    assert item["text"] == (
        "Intro.\n* **New** Hits for 1d10 spirit damage. It Strikes with a +15 attack modifier."
    )
    assert [(d["formula"], d["damage_type"]) for d in item["damage"]] == [("1d10", "spirit")]
    assert item["links"] == [{"name": "x"}] and effect["target"] == co.OA


# options_pass: undecided pages fail
def test_a_page_with_abilities_the_table_does_not_decide_fails():
    with pytest.raises(AssertionError, match="doesn't decide the page"):
        co.options_pass(_struct([_sidebar("Box", [_ability("A")])]))


@pytest.mark.parametrize("aonid", [1926, 2705])
def test_not_an_option_and_deferred_pages_pass(aonid):
    struct = _struct([_sidebar("Box", [_ability("A")])], aonid=aonid)
    co.options_pass(struct)
    assert "options" not in struct


def test_a_table_page_gets_options_and_loses_its_strike_stash():
    struct = _struct([_sidebar("Greater Jacks", [_ability("Change Shape")])], aonid=5064)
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
    assert list(option_sections(struct).values()) == [jacks, child]


# Extraction from a table page's sections
def test_a_colon_label_is_an_ability_only_when_the_table_names_it():
    text = (
        "Pick one.<br/><b>Gentleman's Guise</b>: Some can disguise.<br/>"
        "<b>Dulled Blades</b>: Its blade Strike deals less damage."
    )
    section = {"name": "Glitches", "text": text}
    _take_option_source(section, {"Dulled Blades"})
    assert [(a["name"], a["text"]) for a in section["abilities"]] == [
        ("Dulled Blades", "Its blade Strike deals less damage.")
    ]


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


# Two options on one creature must combine (521-Architect)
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
    with pytest.raises(AssertionError, match="print different text"):
        _two(
            [co.add("A", co.AUTO)],
            [co.select("s", 1, 1, [co.choice("Pick", co.add("A", co.AUTO))])],
        )


def test_two_options_may_not_change_one_number():
    target = f"{co.OA}[?(@.attack.weapon=='jaws')].attack"
    with pytest.raises(AssertionError, match="both change"):
        _two([co.replace(target, [])], [co.replace(target, [])])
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
