"""Dragon pages with nothing to swap: spellcasters and Change Shape (PFSRD2-Parser-d6lx)."""

import copy

import pytest

from pfsrd2.monster_family import _dragon_options_pass, _full_rituals, _full_spell_lists

_RULE = (
    "To make a dragon spellcaster, remove the dragon's Draconic Frenzy and Draconic Momentum "
    "abilities, and give them the spells outlined in their sidebar. You can swap out any number "
    "of these with other spells, provided you keep the same number of spells for each rank."
)
_ATTRIBUTES = (
    "You might also want to increase the dragon's Intelligence, Wisdom, or Charisma modifier "
    "by 1 or 2 to reflect their mastery of magic."
)
_SHAPE = "Though it's uncommon, some dragons can take humanoid forms."
_OFFENSE = "$.offense.offensive_actions"
_AGES = ("Young Sky Dragon", "Adult Sky Dragon", "Ancient Sky Dragon", "Sky Archdragon")


def _ritual(dc, *names, link=True):
    links = {"links": [{"name": "x", "game-obj": "Rituals", "aonid": 1}]} if link else {}
    block = {"name": "Rituals", "saving_throw": {"dc": dc}}
    if names:
        block["spell_list"] = [{"spells": [{"name": n, **links} for n in names]}]
    return block


def _age(i, rituals=None):
    ranks = [
        {"level": i + 1, "spells": [{"name": f"spell {i}", "links": []}]},
        {"level": i + 1, "cantrips": True, "spells": [{"name": "daze", "links": []}]},
    ]
    block = {"name": "Divine Prepared Spells", "saving_throw": {"dc": 20 + i}, "spell_list": ranks}
    if i:
        block["notes"] = [f"as {_AGES[i - 1].lower()}"]
    return {"name": _AGES[i], "spells": [block] + ([rituals] if rituals else [])}


def _page(aonid, ages=None, heading="Sky Dragon Spellcasters"):
    change_shape = {
        "name": "Change Shape",
        "ability_category": "offensive",
        "action_type": {"name": "One Action"},
    }
    return {
        "aonid": aonid,
        "sections": [
            {"name": heading, "text": "Sky dragon spellcasters tend to cast these."},
            {"text": "A section with no heading."},
            *([_age(i) for i in range(4)] if ages is None else ages),
            {
                "name": "Draconic Spellcasters",
                "text": f"{_RULE} {_ATTRIBUTES}",
                "sections": [
                    {"name": "Shape-Changing Dragons", "text": _SHAPE, "abilities": [change_shape]}
                ],
            },
        ],
        "monster_family": {"name": "Dragon, Sky"},
    }


def _selections(page):
    _dragon_options_pass(page)
    changes = page["monster_family"]["changes"]
    return [(c["text"], c["effects"][0]["selection"]) for c in changes]


def _done(option):
    return [
        (e["operation"], e["target"], e.get("name") or e["item"]["name"]) for e in option["effects"]
    ]


def test_a_page_with_no_swaps_offers_spellcasters_change_shape_and_an_attribute():
    (casters, shape, attributes) = _selections(_page(634))
    text, selection = casters
    assert text == f"{_RULE}\n\nSky dragon spellcasters tend to cast these."
    assert (selection["min"], selection["max"]) == (0, 1)
    assert selection["description"] == (
        "Make it a spellcaster, in place of Draconic Frenzy and Draconic Momentum"
    )
    assert [o["name"] for o in selection["options"]] == [f"Spellcaster: {a}" for a in _AGES]
    for option in selection["options"]:
        removed, added = _done(option)[:2], _done(option)[2:]
        assert removed == [
            ("remove_item", _OFFENSE, "Draconic Frenzy"),
            ("remove_item", _OFFENSE, "Draconic Momentum"),
        ]
        assert [(target, name) for _, target, name in added] == [
            (_OFFENSE, "Divine Prepared Spells")
        ]
    oldest = selection["options"][3]["effects"][2]["item"]["spells"]
    assert [r["level"] for r in oldest["spell_list"]] == [4, 3, 2, 1, 4]
    assert oldest["saving_throw"] == {"dc": 23}
    assert shape[0] == _SHAPE
    assert [o["name"] for o in shape[1]["options"]] == ["Change Shape"]
    assert attributes[0] == _ATTRIBUTES
    assert len(attributes[1]["options"]) == 6


@pytest.mark.parametrize("aonid", [642, 649, 650, 652, 657])
def test_a_coiling_dragon_gives_up_coiling_frenzy_and_the_pick_says_so(aonid):
    text, selection = _selections(_page(aonid))[0]
    assert "remove the dragon's Draconic Frenzy" in text, "the printed rule stays as it is"
    assert selection["description"] == (
        "Make it a spellcaster. This removes Coiling Frenzy (the book says Draconic Frenzy, "
        "which this dragon doesn't have) and Draconic Momentum."
    )
    for option in selection["options"]:
        assert [name for op, _, name in _done(option) if op == "remove_item"] == [
            "Coiling Frenzy",
            "Draconic Momentum",
        ]


@pytest.mark.parametrize("aonid", [640, 662])
def test_a_page_that_prints_no_spell_list_offers_change_shape_only(aonid):
    ((text, selection),) = _selections(_page(aonid, ages=[]))
    assert text == _SHAPE
    assert [o["name"] for o in selection["options"]] == ["Change Shape"]


def test_a_spell_list_on_a_page_listed_as_having_none_fails():
    with pytest.raises(AssertionError, match="now prints spell lists: .'Young Sky Dragon'"):
        _dragon_options_pass(_page(640, ages=[_age(0)]))


@pytest.mark.parametrize(
    "names", ["Draconic Frenzzy and Draconic Momentum", "Draconic Momentum and Draconic Frenzy"]
)
def test_a_rule_that_names_other_abilities_fails(names):
    page = _page(650)
    rules = page["sections"][-1]
    rules["text"] = rules["text"].replace("Draconic Frenzy and Draconic Momentum", names)
    with pytest.raises(AssertionError, match="new spellcaster wording"):
        _dragon_options_pass(page)


@pytest.mark.parametrize("aonid", [633, 646, 651, 654, 663])
def test_a_page_that_is_not_listed_offers_nothing(aonid):
    page = _page(aonid)
    _dragon_options_pass(page)
    assert "changes" not in page["monster_family"]


def test_a_sidebar_headed_with_another_dragons_name_fails():
    with pytest.raises(ValueError, match="not enough values"):
        _dragon_options_pass(_page(634, heading="Oath Dragon Spellcasters"))


def test_a_listed_page_that_lost_its_spell_lists_fails():
    with pytest.raises(AssertionError, match="spell lists for"):
        _dragon_options_pass(_page(634, ages=[]))


def test_rituals_come_with_the_spells_under_a_name_no_dragon_has():
    ages = [_age(0, _ritual(28, "consecrate")), _age(1), _age(2), _age(3, _ritual(44))]
    options = _selections(_page(650, ages))[0][1]["options"]
    for option, dc in zip(options, (28, 21, 22, 44), strict=True):
        spells, rituals = [e["item"] for e in option["effects"][2:]]
        assert spells["name"] == "Divine Prepared Spells"
        assert rituals["name"] == rituals["spells"]["name"] == "Spellcaster Rituals"
        assert rituals["offensive_action_type"] == "spells"
        assert rituals["spells"]["saving_throw"]["dc"] == dc
        assert [s["name"] for s in rituals["spells"]["spell_list"][0]["spells"]] == ["consecrate"]


def test_an_age_that_adds_to_a_rank_it_already_has_ends_with_one_list_for_it():
    """As Barrage and Forest archdragons at 9th, Stormcrown adults at 4th."""
    ages = [_age(i) for i in range(4)]
    more = {"level": 1, "spells": [{"name": "bless", "links": []}]}
    ages[1]["spells"][0]["spell_list"].insert(1, more)
    options = _selections(_page(634, ages))[0][1]["options"]
    lists = [o["effects"][2]["item"]["spells"]["spell_list"] for o in options]
    first = [[r for r in ranks if r["level"] == 1 and not r.get("cantrips")] for ranks in lists]
    names = [[[s["name"] for s in r["spells"]] for r in ranks] for ranks in first]
    assert names == [[["spell 0"]]] + [[["spell 0", "bless"]]] * 3


def test_barrage_archdragon_has_the_ancients_cantrips():
    """It prints none. That another age must print its own is tested with the Omen dragon."""
    ancient, oldest = _age(0), _age(1)
    oldest["name"] = "Barrage Archdragon"
    del oldest["spells"][0]["spell_list"][1]
    printed = copy.deepcopy([ancient, oldest])
    younger, own = _full_spell_lists([ancient, oldest]).values()
    ranks = own["spell_list"]
    assert [(r["level"], bool(r.get("cantrips"))) for r in ranks] == [
        (2, False),
        (1, False),
        (1, True),
    ]
    assert ranks[-1] is not younger["spell_list"][-1], "the two ages must not share a list"
    assert [ancient, oldest] == printed, "the printed sections must not change"


def _names(block):
    return [r["name"] for ranks in block["spell_list"] for r in ranks["spells"]]


def test_an_age_has_the_younger_ages_rituals_too():
    sections = [_age(0), _age(1, _ritual(33, "atone")), _age(2, _ritual(42, "commune")), _age(3)]
    printed = copy.deepcopy(sections)
    young, adult, ancient, oldest = _full_rituals(sections).values()
    assert young is None
    assert (_names(adult), adult["saving_throw"]["dc"]) == (["atone"], 33)
    assert (sorted(_names(ancient)), ancient["saving_throw"]["dc"]) == (["atone", "commune"], 42)
    # It prints no Rituals line, so its own spell DC counts, as for the Forest Archdragon
    assert oldest == ancient | {"saving_throw": {"dc": 23}}
    ours, theirs = oldest["spell_list"], ancient["spell_list"]
    assert ours is not theirs, "changing one age's list must not change another's"
    assert sections == printed, "the printed sections must not change"


def test_a_printed_ritual_dc_stays_on_either_side_of_the_spells():
    ages = [_age(0, _ritual(28, "atone")), _age(1, _ritual(42))]
    ages[1]["spells"].reverse()
    assert [r["saving_throw"]["dc"] for r in _full_rituals(ages).values()] == [28, 42]


def test_a_ritual_named_again_is_listed_once_with_its_link():
    again = _ritual(38, "commune", link=False)
    adult = _full_rituals([_age(0, _ritual(32, "commune")), _age(1, again)])[_AGES[1]]
    ((ritual,),) = [ranks["spells"] for ranks in adult["spell_list"]]
    assert ritual["links"]
    assert adult["saving_throw"]["dc"] == 38


def test_a_ritual_dc_with_no_ritual_yet_fails():
    with pytest.raises(AssertionError, match="a ritual DC and no ritual"):
        _full_rituals([_age(0, _ritual(28))])


def test_rituals_with_no_dc_fail():
    block = _ritual(28, "consecrate")
    del block["saving_throw"]
    with pytest.raises(AssertionError, match="rituals and no DC"):
        _full_rituals([_age(0, _ritual(28, "atone")), _age(1, block)])


def test_rituals_with_a_rank_fail():
    """The merged list has no ranks, so a printed one would be lost."""
    block = _ritual(28, "consecrate")
    block["spell_list"][0]["level"] = 2
    with pytest.raises(AssertionError, match="rituals with a rank"):
        _full_rituals([_age(0, block)])


def _varied_ages():
    """What the printed ages do differently, on one page.

    Three things have their own tests: rituals that stop, Barrage's missing cantrips
    and the archdragons that say "As adult".
    """
    young, adult, ancient, oldest = (_age(i) for i in range(4))
    # Rituals start late, are named again with no link, and can be a DC alone
    adult["spells"].append(_ritual(33, "commune"))
    ancient["spells"].append(_ritual(42, "commune", "atone", link=False))
    oldest["spells"].append(_ritual(44))
    # A rank the younger age has already, other cantrips, and cantrips not at the top rank
    adult["spells"][0]["spell_list"].append(
        {"level": 1, "spells": [{"name": "bless", "links": []}]}
    )
    cantrips = ancient["spells"][0]["spell_list"][1]
    cantrips.update(level=9, spells=[{"name": "sigil", "links": []}])
    # Underworld prints the words the other way round
    oldest["spells"][0]["name"] = "Prepared Arcane Spells"
    return [young, adult, ancient, oldest]


def test_ages_that_vary_in_every_printed_way_still_get_whole_lists():
    got = []
    for option in _selections(_page(650, _varied_ages()))[0][1]["options"]:
        spells, *rituals = [e["item"]["spells"] for e in option["effects"][2:]]
        ranks = [(r["level"], [s["name"] for s in r["spells"]]) for r in spells["spell_list"]]
        ritual = [(r["saving_throw"]["dc"], sorted(_names(r))) for r in rituals]
        got.append((spells["name"], spells["saving_throw"]["dc"], ranks, ritual))
    first, more = (1, ["spell 0"]), (1, ["spell 0", "bless"])
    second, third, fourth = (2, ["spell 1"]), (3, ["spell 2"]), (4, ["spell 3"])
    both = ["atone", "commune"]
    divine = "Divine Prepared Spells"
    assert got == [
        (divine, 20, [first, (1, ["daze"])], []),
        (divine, 21, [second, more, (2, ["daze"])], [(33, ["commune"])]),
        (divine, 22, [third, second, more, (9, ["sigil"])], [(42, both)]),
        ("Prepared Arcane Spells", 23, [fourth, third, second, more, (4, ["daze"])], [(44, both)]),
    ]


_LOSSES = {
    "its heading": lambda age: age.update(name="Sky Dragon"),
    "its spells": lambda age: age.pop("spells"),
    "its spell list": lambda age: age["spells"].pop(0),
    "its DC": lambda age: age["spells"][0].pop("saving_throw"),
    "its cantrips": lambda age: age["spells"][0]["spell_list"].pop(1),
    "the age it builds on": lambda age: age["spells"][0].pop("notes"),
    "its ritual DC": lambda age: age["spells"][1].pop("saving_throw"),
}


_NOT_THE_YOUNGEST = ("the age it builds on", "its ritual DC")


@pytest.mark.parametrize(
    ("lost", "age"),
    [(lost, age) for lost in _LOSSES for age in range(lost in _NOT_THE_YOUNGEST, 4)],
)
def test_an_age_that_lost_something_every_age_prints_fails(lost, age):
    ages = _varied_ages()
    _LOSSES[lost](ages[age])
    with pytest.raises((AssertionError, ValueError)):
        _dragon_options_pass(_page(650, ages))


_DOUBLES = {
    "spell list": lambda age: age["spells"].append(copy.deepcopy(age["spells"][0])),
    "list of cantrips": lambda age: age["spells"][0]["spell_list"].append(
        {"level": 1, "cantrips": True, "spells": [{"name": "light", "links": []}]}
    ),
}


@pytest.mark.parametrize("age", range(4))
@pytest.mark.parametrize("doubled", _DOUBLES)
def test_an_age_that_prints_one_thing_twice_fails(doubled, age):
    ages = _varied_ages()
    _DOUBLES[doubled](ages[age])
    with pytest.raises((AssertionError, ValueError)):
        _dragon_options_pass(_page(650, ages))


def test_two_sidebars_of_one_heading_fail():
    page = _page(650)
    page["sections"].append(dict(page["sections"][0]))
    with pytest.raises(ValueError, match="too many values"):
        _dragon_options_pass(page)


def test_a_ritual_block_keeps_every_rank_list_and_all_it_prints():
    block = _ritual(28, "consecrate") | {"spell_type": "Rituals"}
    block["spell_list"] += _ritual(28, "atone")["spell_list"]
    (young,) = _full_rituals([_age(0, block)]).values()
    assert _names(young) == ["consecrate", "atone"]
    assert young["spell_type"] == "Rituals"
    assert [ranks["subtype"] for ranks in young["spell_list"]] == ["spell_list"]


def _named(kind, aonid, note):
    """The page of another dragon, whose archdragon builds on the age the note names."""
    page = _page(aonid, heading=f"{kind} Dragon Spellcasters")
    page["monster_family"]["name"] = f"Dragon, {kind}"
    for age in page["sections"][2:6]:
        age["name"] = age["name"].replace("Sky", kind)
        (block,) = age["spells"]
        block["notes"] = [n.replace("sky", kind.lower()) for n in block.get("notes", [])]
    page["sections"][5]["spells"][0]["notes"] = [note]
    return page


_SAY_ADULT = [("Delight", 639), ("Time", 655), ("Wish", 661)]


@pytest.mark.parametrize(("kind", "aonid"), _SAY_ADULT)
def test_an_archdragon_that_says_adult_has_the_ancients_spells_and_the_pick_says_so(kind, aonid):
    page = _named(kind, aonid, f"As adult {kind.lower()} dragon")
    selection = _selections(page)[0][1]
    assert selection["description"] == (
        "Make it a spellcaster, in place of Draconic Frenzy and Draconic Momentum. "
        f"The {kind} Archdragon's spells include the ancient dragon's (the book says "
        f'"As adult {kind.lower()} dragon", which we read as a misprint for "ancient").'
    )
    spells = selection["options"][3]["effects"][2]["item"]["spells"]
    assert _names(spells) == ["spell 3", "spell 2", "spell 1", "spell 0", "daze"]
    assert (spells["saving_throw"]["dc"], spells["spell_list"][-1]["level"]) == (23, 4), "its own"
    printed = page["sections"][5]["spells"][0]["notes"]
    assert printed == [f"As adult {kind.lower()} dragon"], "the page text stays as printed"


@pytest.mark.parametrize(("kind", "aonid"), _SAY_ADULT)
def test_a_page_that_no_longer_says_adult_fails(kind, aonid):
    page = _named(kind, aonid, f"As ancient {kind.lower()} dragon")
    with pytest.raises(AssertionError, match=f"not Adult {kind} Dragon"):
        _dragon_options_pass(page)


def test_any_other_age_that_skips_one_fails():
    ages = [_age(i) for i in range(4)]
    ages[3]["spells"][0]["notes"] = ["As adult sky dragon"]
    with pytest.raises(AssertionError, match="not Ancient Sky Dragon"):
        _dragon_options_pass(_page(650, ages))
    ages = [_age(i) for i in range(4)]
    ages[2]["spells"][0]["notes"] = ["As young sky dragon"]
    with pytest.raises(AssertionError, match="not Adult Sky Dragon"):
        _dragon_options_pass(_page(650, ages))
