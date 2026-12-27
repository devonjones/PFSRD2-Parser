"""A dragon page's printed options become picks (521Studios-5sr2).

Omen dragon prints swaps ("replace Draconic Frenzy with the following"), spell
lists for spellcasters, and Change Shape. Each is the GM's choice, so each is a
select with no default.
"""

import ast
import inspect
import json
import re

import pytest
from bs4 import BeautifulSoup

from pfsrd2 import ability_enrichment
from pfsrd2.enrichment.overrides import load_overrides
from pfsrd2.monster_family import (
    _dragon_options_pass,
    _extract_section_abilities,
    _full_spell_lists,
    _link_spells,
    _parse_monster_family,
    _take_swaps,
)
from universal.spells import page_links

_OFFENSE = "$.offense.offensive_actions"
_INTRO = "Visions change a dragon. You can apply the following adjustments.<br><br>"
_WINGS = (
    "Some look ahead. To make an omen dragon with these abilities, replace the "
    "dragon\u2019s Prophetic Wings with the following. "
)
_FRENZY = "Some link fates. To make one, replace Draconic Frenzy with the following."
_FOREARMED = (
    "<b>Forewarned</b> The dragon chooses one of the following effects. "
    "<ul><li><b>Assured Fate</b> It gets 13.</li></ul>"
)
_LINK = '<b>Link Fates</b> (<a href="Traits.aspx?ID=566" game-obj="Traits" aonid="566">curse</a>) Two creatures are bound.'
_SECTION = f"{_INTRO}{_WINGS}<br><br>{_FOREARMED}{_FRENZY}<br><br>{_LINK}"
_RULES = (
    "Each dragon has a sidebar. To make a dragon spellcaster, remove the dragon's Draconic "
    "Frenzy and Draconic Momentum abilities, and give them the spells outlined in their "
    "sidebar. You can swap out any number of these with other spells, provided you keep the same "
    "number of spells for each rank. You might also want to increase the dragon's Intelligence, Wisdom, or Charisma "
    "modifier by 1 or 2 to reflect their mastery of magic."
)
_SHAPE = "Though it's uncommon, some dragons can take humanoid forms. They gain this:"


def _swaps(html):
    return _take_swaps(BeautifulSoup(html, "html.parser"))


def _rank(level, *names, cantrips=False):
    rank = {"level": level, "spells": [{"name": n, "links": []} for n in names]}
    return {**rank, "cantrips": True} if cantrips else rank


def _age(name, dc, *ranks, notes=()):
    block = {"name": "Occult Prepared Spells", "saving_throw": {"dc": dc}, "spell_list": [*ranks]}
    if notes:
        block["notes"] = list(notes)
    return {"name": name, "spells": [block]}


def _young():
    return _age("Young Omen Dragon", 25, _rank(3, "dream"), _rank(3, "daze", cantrips=True))


def _adult(note="As young omen dragon"):
    ranks = [_rank(5, "wave"), _rank(3, "locate"), _rank(5, "daze", cantrips=True)]
    return _age("Adult Omen Dragon", 30, *ranks, notes=[note])


def _older(name, dc, level, spell, younger):
    ranks = [_rank(level, spell), _rank(level, "daze", cantrips=True)]
    return _age(name, dc, *ranks, notes=[f"As {younger} omen dragon"])


def _ages():
    ancient = _older("Ancient Omen Dragon", 39, 7, "warp", "adult")
    return [_young(), _adult(), ancient, _older("Omen Archdragon", 44, 9, "foresight", "ancient")]


def _dragon(
    aonid=403, text=_SECTION, rules=_RULES, shape=_SHAPE, name="Alternate Abilities", ages=None
):
    change_shape = {"name": "Change Shape", "action_type": {"name": "One Action"}}
    shapes = {"name": "Shape-Changing Dragons", "text": shape, "abilities": [change_shape]}
    struct = {
        "aonid": aonid,
        "sections": [
            {"name": name, "text": text},
            *(_ages() if ages is None else ages),
            {"name": "Draconic Spellcasters", "text": rules, "sections": [shapes]},
        ],
        "monster_family": {"name": "Dragon, Omen"},
    }
    _extract_section_abilities(struct)
    categories = {"Forewarned": "interaction", "Link Fates": "offensive"}
    for ability in struct["sections"][0]["abilities"]:
        ability["ability_category"] = categories.get(ability["name"], "automatic")
    return struct


def _changes(struct):
    _dragon_options_pass(struct)
    return struct["monster_family"]["changes"]


def _selection(change):
    (effect,) = change["effects"]
    assert effect["operation"] == "select"
    assert "default" not in json.dumps(effect)
    return effect["selection"]


def _shape(effect):
    return effect["operation"], effect["target"], effect.get("name") or effect["item"]["name"]


def test_a_swaps_lead_in_is_not_part_of_the_ability_before_it():
    swaps, abilities = _swaps(_SECTION)
    assert [(s["replaced"], s["ability"]) for s in swaps] == [
        ("Prophetic Wings", "Forewarned"),
        ("Draconic Frenzy", "Link Fates"),
    ]
    assert [s["text"] for s in swaps] == [_WINGS.strip(), _FRENZY]
    forewarned, link = abilities
    assert forewarned["text"].endswith("<b>Assured Fate</b> It gets 13.</li></ul>")
    assert "Some link fates" not in forewarned["text"]
    assert [t["name"] for t in link["traits"]] == ["curse"]


def test_a_straight_apostrophe_reads_the_same():
    swaps, _ = _swaps(_SECTION.replace("\u2019", "'"))
    assert swaps[0]["replaced"] == "Prophetic Wings"


def test_an_ability_keeps_its_own_later_paragraphs():
    _, (ability,) = _swaps(f"{_FRENZY}<br>{_LINK}<br><b>Special</b> Only once.")
    assert "Two creatures are bound." in json.dumps(ability)
    assert "Only once." in json.dumps(ability)


@pytest.mark.parametrize(
    "html, error",
    [
        # the ability it gives up can't be read
        (_SECTION.replace("Draconic Frenzy", "a Strike"), "does not say what it replaces"),
        (_SECTION.replace("Draconic Frenzy", "Draconic Frenzy and Roar"), "does not say what"),
        (_SECTION.replace("replace Draconic", "drop Draconic"), "does not say what it replaces"),
        (_SECTION.replace(_WINGS, ""), "does not say what it replaces"),
        # a swap with nothing to give, or a paragraph that belongs to neither side
        (_SECTION.replace(_LINK, ""), "no ability after"),
        (_SECTION.replace(_FRENZY, f"{_FRENZY}<br>Also this."), "not a swap"),
        (_SECTION.replace(_INTRO, f"{_FRENZY}<br>{_INTRO}"), "not a swap"),
        (_SECTION.replace(_FRENZY, f"A stray line.<br>{_FRENZY}"), "not a swap"),
        (_SECTION.replace(_FRENZY, f"{_FRENZY} Or not."), "does not say what it replaces"),
        (f"{_INTRO}Plain text.", "no ability after"),
        (_LINK, "no lead-in"),
        (_SECTION.replace(_WINGS, f"{_WINGS}<ul><li>x</li></ul>"), "a list outside an ability"),
        # one swap, two abilities: a choice between them has no rule here yet
        (f"{_SECTION}<br><b>Third</b> More.", "for one swap"),
    ],
)
def test_a_swap_it_cannot_read_fails_loudly(html, error):
    with pytest.raises(AssertionError, match=error):
        _swaps(html)


def test_each_printed_option_is_a_pick_of_none_or_one():
    changes = _changes(_dragon())
    selections = [_selection(c) for c in changes]
    assert [(s["min"], s["max"]) for s in selections] == [(0, 1)] * 4
    assert [(s["description"], [o["name"] for o in s["options"]]) for s in selections] == [
        ("In place of Prophetic Wings", ["Forewarned"]),
        (
            "In place of Draconic Frenzy",
            [
                "Link Fates",
                "Spellcaster: Young Omen Dragon",
                "Spellcaster: Adult Omen Dragon",
                "Spellcaster: Ancient Omen Dragon",
                "Spellcaster: Omen Archdragon",
            ],
        ),
        ("Though it's uncommon, some dragons can take humanoid forms.", ["Change Shape"]),
        (
            "For a spellcaster",
            [f"{a} +{n}" for a in ("Intelligence", "Wisdom", "Charisma") for n in (1, 2)],
        ),
    ]


def test_each_change_has_its_category():
    categories = [c["change_category"] for c in _changes(_dragon())]
    assert categories == ["abilities", "abilities", "abilities", "attributes"]


def test_each_change_prints_only_its_own_lead_in():
    wings, frenzy, shape, attributes = [c["text"] for c in _changes(_dragon())]
    assert wings == _WINGS.strip()
    caster = re.search(r"To make a dragon spellcaster.*?for each rank\.", _RULES)[0]
    assert frenzy == f"{_FRENZY}\n\n{caster}"
    assert attributes == _RULES[_RULES.index("You might also") :]
    assert shape == "Though it's uncommon, some dragons can take humanoid forms."


def test_an_option_takes_what_it_replaces_and_gives_the_whole_ability():
    struct = _dragon()
    wings, frenzy, shape, attributes = [_selection(c)["options"] for c in _changes(struct)]
    forewarned, link = struct["sections"][0]["abilities"]
    assert [_shape(e) for e in wings[0]["effects"]] == [
        ("remove_item", _OFFENSE, "Prophetic Wings"),
        ("add_items", "$.interaction_abilities", "Forewarned"),
    ]
    assert wings[0]["effects"][1]["item"] == forewarned
    assert [_shape(e) for e in frenzy[0]["effects"]] == [
        ("remove_item", _OFFENSE, "Draconic Frenzy"),
        ("add_items", _OFFENSE, "Link Fates"),
    ]
    assert frenzy[0]["effects"][1]["item"] == link
    for caster in frenzy[1:]:
        assert [_shape(e) for e in caster["effects"]] == [
            ("remove_item", _OFFENSE, "Draconic Frenzy"),
            ("remove_item", _OFFENSE, "Draconic Momentum"),
            ("add_items", _OFFENSE, "Occult Prepared Spells"),
        ]
        action = caster["effects"][2]["item"]
        assert action["subtype"] == "offensive_action"
        assert action["offensive_action_type"] == "spells"
    dcs = [c["effects"][2]["item"]["spells"]["saving_throw"]["dc"] for c in frenzy[1:]]
    assert dcs == [25, 30, 39, 44]
    assert [_shape(e) for e in shape[0]["effects"]] == [("add_items", _OFFENSE, "Change Shape")]
    assert [o["effects"] for o in attributes] == [
        [{"target": f"$.statistics.{a}", "operation": "adjustment", "value": n}]
        for a in ("int", "wis", "cha")
        for n in (1, 2)
    ]


def test_the_changes_join_the_familys_and_leave_no_private_field():
    struct = _dragon()
    struct["monster_family"]["changes"] = [{"text": "first"}]
    assert [c["text"] for c in _changes(struct)][0] == "first"
    assert "_swaps" not in json.dumps(struct)


@pytest.mark.parametrize("page", [{"aonid": 404}, {"name": "Other Abilities"}])
def test_only_a_listed_section_of_a_listed_page_has_its_swaps_read(page):
    struct = _dragon(**page)
    first = struct["sections"][0]
    assert "_swaps" not in first
    assert "Some link fates" in first["abilities"][0]["text"]


@pytest.mark.parametrize("sections", [True, False])
def test_a_page_that_is_not_listed_gets_no_picks(sections):
    struct = _dragon(aonid=404)
    if not sections:
        del struct["sections"]
    _dragon_options_pass(struct)
    assert "changes" not in struct["monster_family"]


@pytest.mark.parametrize("lose", [lambda s: s.pop("_swaps"), lambda s: s["_swaps"].clear()])
def test_a_swap_page_that_lost_its_swaps_fails(lose):
    struct = _dragon()
    struct["sections"].append({"name": "Omen Dragon Spellcasters", "text": "They cast these."})
    lose(struct["sections"][0])
    with pytest.raises(AssertionError, match="Alternate Abilities has no swaps"):
        _dragon_options_pass(struct)


def test_a_listed_page_whose_section_was_renamed_fails():
    with pytest.raises(KeyError, match="Alternate Abilities"):
        _dragon_options_pass(_dragon(name="Other Abilities"))


def test_an_age_has_the_younger_ages_spells_too():
    sections = [_young(), _adult()]
    printed = json.dumps(sections)
    young, adult = _full_spell_lists(sections).values()
    assert [(r["level"], [s["name"] for s in r["spells"]]) for r in adult["spell_list"]] == [
        (5, ["wave"]),
        (3, ["dream", "locate"]),
        (5, ["daze"]),
    ]
    assert adult["saving_throw"] == {"dc": 30}
    assert "notes" not in adult
    assert young == _young()["spells"][0]
    assert json.dumps(sections) == printed, "the printed sections must not change"


def test_an_age_builds_on_the_age_it_names():
    third = _age(
        "Ancient Omen Dragon",
        39,
        _rank(7, "warp"),
        _rank(7, "daze", cantrips=True),
        notes=["As young omen dragon"],
    )
    ranks = _full_spell_lists([_young(), _adult(), third])["Ancient Omen Dragon"]["spell_list"]
    assert [r["level"] for r in ranks] == [7, 3, 7]
    assert [s["name"] for s in ranks[1]["spells"]] == ["dream"], "not the adult's"


def test_a_section_with_two_spell_blocks_fails():
    two = _young()
    two["spells"] *= 2
    with pytest.raises(ValueError):
        _full_spell_lists([two])


def test_an_age_that_prints_no_cantrips_keeps_the_younger_ones():
    adult = _adult()
    del adult["spells"][0]["spell_list"][2]
    ranks = _full_spell_lists([_young(), adult])["Adult Omen Dragon"]["spell_list"]
    assert ranks[-1] == _young()["spells"][0]["spell_list"][-1]
    assert [r["level"] for r in ranks] == [5, 3, 3]


def test_no_cantrips_at_either_age_fails():
    young, adult = _young(), _adult()
    for age in (young, adult):
        ranks = age["spells"][0]["spell_list"]
        ranks[:] = [r for r in ranks if not r.get("cantrips")]
    with pytest.raises(ValueError, match="not enough values"):
        _full_spell_lists([young, adult])


def test_two_abilities_of_one_name_fail():
    with pytest.raises(ValueError):
        _dragon_options_pass(_dragon(text=_SECTION.replace("Link Fates", "Forewarned")))


def test_space_between_breaks_is_not_a_paragraph():
    assert _swaps(_SECTION.replace("<br><br>", "<br> <br>"))[0] == _swaps(_SECTION)[0]


@pytest.mark.parametrize(
    "sections, error",
    [
        ([_adult()], "after"),
        ([_young(), _young() | {"name": "Adult"}], "after"),
        ([_young(), _adult("As old omen dragon")], "names none of"),
        ([_young(), _adult("Like young omen dragon")], "names none of"),
    ],
)
def test_a_spell_list_it_cannot_complete_fails_loudly(sections, error):
    with pytest.raises(AssertionError, match=error):
        _full_spell_lists(sections)


def test_a_spell_listed_twice_at_one_rank_fails():
    adult = _adult()
    adult["spells"][0]["spell_list"][1]["spells"] = [{"name": "dream", "links": []}]
    with pytest.raises(AssertionError, match="lists a spell twice"):
        _full_spell_lists([_young(), adult])


@pytest.mark.parametrize("extra", [{"constant": True}, {"slots": 2}])
def test_ranks_that_differ_in_more_than_spells_fail(extra):
    adult = _adult()
    adult["spells"][0]["spell_list"][1].update(extra)
    with pytest.raises(AssertionError, match="can't merge"):
        _full_spell_lists([_young(), adult])


def _link(name, aonid, game_obj="Spells"):
    return {"type": "link", "name": name, "alt": name, "game-obj": game_obj, "aonid": aonid}


def test_a_spell_has_the_link_the_page_gives_it_elsewhere():
    ages = _ages()
    ages[0]["spells"][0]["spell_list"][1]["spells"][0]["links"] = [_link("daze", 1482)]
    # The page links two spells of this name: each keeps its own
    ages[2]["spells"][0]["spell_list"][0]["spells"][0]["links"] = [_link("warp", 1)]
    ages[3]["spells"][0]["spell_list"][0]["spells"] = [
        {"name": "warp", "links": [_link("warp", 2)]}
    ]
    options = _selection(_changes(_dragon(ages=ages))[1])["options"][1:]
    lists = [o["effects"][2]["item"]["spells"]["spell_list"] for o in options]
    assert [x[-1]["spells"] for x in lists] == [
        [{"name": "daze", "links": [_link("daze", 1482)]}]
    ] * 4
    warps = [s["links"][0]["aonid"] for r in lists[3] for s in r["spells"] if s["name"] == "warp"]
    assert warps == [2, 1]
    assert lists[0][0]["spells"][0]["links"] == [], "dream has no link on the page"


@pytest.mark.parametrize(
    "links, error",
    [
        ([_link("daze", 1), _link("daze", 2)], "more than one spell"),
        ([_link("daze", 1, "Feats")], "links to"),
    ],
)
def test_a_spell_name_with_no_single_target_fails(links, error):
    with pytest.raises(AssertionError, match=error):
        _link_spells(_young()["spells"][0], page_links({"links": links}))


def test_the_picks_and_the_dcs_come_after_the_passes_they_need():
    # a full parse needs the enrichment DBs, which CI lacks; pin the wiring
    (fn,) = ast.parse(inspect.getsource(_parse_monster_family)).body
    calls = [
        s.value.func.id
        for s in fn.body
        if isinstance(s, ast.Expr)
        and isinstance(s.value, ast.Call)
        and isinstance(s.value.func, ast.Name)
    ]
    order = [
        "_extract_section_abilities",
        "link_pass",
        "template_ability_enrichment_pass",
        "_section_picks_pass",
        "_dragon_options_pass",
        "_life_traits_pass",
        "_uncited_hp_column_pass",
        "_animal_senses_pass",
        "_tradition_trait_pass",
        "level_scaling_effects_pass",
        "ability_dcs_pass",
        "remove_empty_fields",
    ]
    assert [c for c in calls if c in order] == order


@pytest.mark.parametrize(
    "page, error",
    [
        ({"rules": _RULES.replace("remove the", "drop the")}, "new spellcaster wording"),
        ({"rules": _RULES.replace("each rank", "each day")}, "new spellcaster wording"),
        ({"rules": _RULES.replace("Wisdom", "Perception")}, "not attributes"),
        # an age whose sidebar is missing or unread
        ({"ages": []}, "spell lists for"),
        ({"ages": _ages()[:3]}, "spell lists for"),
        ({"rules": _RULES.replace("1 or 2", "up to 2")}, "new spellcaster attribute wording"),
        ({"shape": "Some dragons can take other forms."}, "Dragon, Omen"),
        # Spellcasters give up both, so neither select could hold them
        (
            {"text": _SECTION.replace("Prophetic Wings", "Draconic Momentum")},
            "have swaps, of a spellcaster's",
        ),
        ({"text": _SECTION.replace("Draconic Frenzy", "Hover")}, "have swaps, of a spell"),
        ({"text": _SECTION.replace("Prophetic Wings", "Draconic Frenzy")}, "two swaps for"),
    ],
)
def test_a_page_whose_options_changed_fails_loudly(page, error):
    with pytest.raises(AssertionError, match=error):
        _dragon_options_pass(_dragon(**page))


def test_an_unclassified_ability_fails(monkeypatch):
    monkeypatch.setattr(ability_enrichment, "_inline_enrich", True)
    struct = _dragon()
    del struct["sections"][0]["abilities"][0]["ability_category"]
    with pytest.raises(AssertionError, match="'Forewarned' has no category"):
        _dragon_options_pass(struct)


def test_the_category_pin_has_the_abilitys_own_text_only():
    (pin,) = [
        o
        for o in load_overrides("ability_overrides.json")
        if o["name"] == "Forewarned and Forearmed"
    ]
    assert pin["text"].endswith("used only for Challenge Fate.")
