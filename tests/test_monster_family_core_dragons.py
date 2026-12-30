"""The Monster Core and Monster Core 2 dragons' printed options (PFSRD2-Parser-d6lx).

What each page's swaps give up, together or alone, and at which ages, and the
spellcasters whose lists are printed differently.
"""

import json

import pytest

from pfsrd2.family_effects import family_effects, same_count_pass
from pfsrd2.monster_family import (
    _AGE_LEVELS,
    _REPLACED,
    _SWAPS,
    _dragon_options_pass,
    _extract_section_abilities,
    _given_up,
    _remove_action,
)
from tests.test_monster_family_codex_dragons import _ATTRIBUTES, _RULE, _SHAPE

_OFFENSE = "$.offense.offensive_actions"
_REACTIVE = "$.defense.reactive_abilities"
_AUTOMATIC = "$.defense.automatic_abilities"
_BOTH = "In place of Draconic Frenzy and Draconic Momentum, or of one of them"
_KINDS = {
    396: "Adamantine",
    397: "Conspirator",
    398: "Diabolic",
    399: "Empyreal",
    400: "Fortune",
    401: "Horned",
    402: "Mirage",
    582: "Cinder",
    583: "Coral",
    584: "Despair",
    585: "Phase",
    586: "Requiem",
    587: "Resurrection",
    588: "Rune",
    589: "Whisper",
}


def _spells(kind, i, tradition="Divine Prepared Spells"):
    ages = [f"{a} {kind} Dragon" for a in ("Young", "Adult", "Ancient")] + [f"{kind} Archdragon"]
    ranks = [
        {"level": i + 1, "spells": [{"name": f"spell {i}", "links": []}]},
        {"level": i + 1, "cantrips": True, "spells": [{"name": "daze", "links": []}]},
    ]
    block = {"name": tradition, "saving_throw": {"dc": 20 + i}, "spell_list": ranks}
    if i:
        block["notes"] = [f"as {ages[i - 1].lower()}"]
    return {"name": ages[i], "spells": [block]}


def _rune_text(i, name):
    if i == 0:
        size = 30 if name == "Catalyzing Rune" else 10
        does = "burns" if name == "Catalyzing Rune" else "holds"
        return f"A {size}-foot burst, DC 34 basic Reflex save, {does} them."
    size = (60 if i == 2 else 40) if name == "Catalyzing Rune" else 10 * (i + 1)
    dc = f" and the DC is {41 if i == 1 else 46}" if name == "Catalyzing Rune" else ""
    return f"As adult rune dragon, but the area is a {size}-foot burst{dc}."


def _page(aonid, texts=None, sidebar="They cast these.", tradition="Divine Prepared Spells"):
    """The dragon's page, with each swap's printed rule and short texts for its abilities."""
    kind, sections = _KINDS[aonid], []
    for i, (heading, swaps) in enumerate(_SWAPS[aonid].items()):
        html = "" if aonid == 588 else "Some differ.<br><br>"
        for swap in swaps:
            html += "" if aonid == 588 else f"To make one, {swap.rule}<br><br>"
            for name in swap.gives:
                text = _rune_text(i, name) if aonid == 588 else (texts or {}).get(name, "It acts.")
                html += f"<b>{name}</b> {text}<br>"
        sections.append({"name": heading, "text": html})
    if aonid == 588:
        rule = "Many differ. Remove Entangling Rune and replace it with one of the following."
        sections.insert(0, {"name": "Alternate Abilities", "text": rule})
    ritual, trap = (
        {"type": "link", "name": name, "alt": name, "game-obj": "Rituals", "aonid": page_id}
        for name, page_id in (("create undead", 23), ("rune trap", 152))
    )
    shape = {"name": "Change Shape", "ability_category": "offensive", "text": "All of them."}
    struct = {
        "aonid": aonid,
        "sections": [
            *sections,
            {"name": f"{kind} Dragon Spellcasters", "text": sidebar, "links": [trap]},
            *(_spells(kind, i, tradition) for i in range(4)),
            {
                "name": "Draconic Spellcasters",
                "text": f"{_RULE} {_ATTRIBUTES}",
                "sections": [
                    {"name": "Shape-Changing Dragons", "text": _SHAPE, "abilities": [shape]}
                ],
            },
        ],
        "monster_family": {"name": f"Dragon, {kind}"},
    }
    _extract_section_abilities(struct)
    for section in struct["sections"]:
        for ability in section.get("abilities", []):
            ability["ability_category"] = "offensive"
            if aonid == 588:
                size, dc = ability["text"].split("-foot")[0].split()[-1], ability["text"]
                ability["links"] = [] if "As adult" in dc else [{"name": "burst"}]
                ability["area"] = [{"text": f"{size}-foot burst", "size": int(size)}]
                if "DC" in dc:
                    number = 34 if "34" in dc else 41 if "41" in dc else 46
                    ability["saving_throw"] = [{"text": f"DC {number}", "dc": number}]
        if section["name"] == "Necromancy":
            others = {"game-obj": "Spells"}, {"name": "call spirit"}
            section["links"] = [*({**ritual, **o, "aonid": 1} for o in others), ritual, {**ritual}]
    return struct


def _selects(page):
    """[(the levels it is offered at, description, {option: what it does})] of the swaps."""
    _dragon_options_pass(page)
    found = []
    for change in page["monster_family"]["changes"]:
        for effect in change["effects"]:
            selection = effect["selection"]
            assert (selection["min"], selection["max"]) == (0, 1)
            options = {o["name"]: [_done(e) for e in o["effects"]] for o in selection["options"]}
            found.append((effect.get("conditional"), selection["description"], options))
    return found


def _done(effect):
    if effect["operation"] == "remove_item":
        return f"-{effect['name']}", effect["target"]
    if effect["operation"] == "add_items":
        return f"+{effect['item']['name']}", effect["target"]
    return effect["operation"], effect["target"]


_FRENZY, _MOMENTUM = [(f"-Draconic {name}", _OFFENSE) for name in ("Frenzy", "Momentum")]


def _names(options):
    return [o.replace("Resurrection ", "").replace("Horned ", "") for o in options]


def test_every_listed_rule_says_what_it_replaces():
    ends = {"Change Shape": ()}  # the whisper dragon's own, beside the general one
    for aonid, sections in _SWAPS.items():
        for swap in (s for swaps in sections.values() for s in swaps):
            assert _given_up(swap.rule) or swap.gives[0] in ends, swap
            assert swap.ages == (0, 4) or aonid in _AGE_LEVELS, swap
            assert 0 <= swap.ages[0] < swap.ages[1] <= 4, swap
            assert isinstance(swap.gives, tuple) and not (swap.together and swap.any_one), swap
    named = {n for ss in _SWAPS.values() for s in ss.values() for w in s for n in _given_up(w.rule)}
    codex = {"Coiling Frenzy"}  # given up by the Draconic Codex spellcasters
    assert named | codex == set(_REPLACED), "_REPLACED lists an ability that no rule names"


def test_abilities_are_given_up_in_the_order_printed():
    rule = "replace Treasure Dive and capture spell with the following."
    assert _given_up(rule) == ("Treasure Dive", "Capture Spell")


def test_an_ability_in_no_known_list_cannot_be_given_up():
    with pytest.raises(KeyError, match="Draconic Fury"):
        _remove_action("Draconic Fury")


def test_a_swap_that_replaces_nothing_is_only_ever_change_shape(monkeypatch):
    (section,) = _SWAPS[589]
    swaps = [
        s._replace(gives=("Shape Change",)) if not _given_up(s.rule) else s
        for s in _SWAPS[589][section]
    ]
    monkeypatch.setitem(_SWAPS, 589, {section: tuple(swaps)})
    with pytest.raises(AssertionError, match="Shape Change replaces nothing"):
        _dragon_options_pass(_page(589))


def test_a_page_whose_rules_were_not_read_fails():
    page = _page(402)
    del page["sections"][0]["_leads"]
    with pytest.raises(KeyError, match="_leads"):
        _dragon_options_pass(page)


@pytest.mark.parametrize(
    "aonid, gains, loses",
    [
        (396, 5, ["Burrowing Pounce", "Draconic Frenzy", "Frightful Presence"]),
        (397, 4, ["Draconic Frenzy", "Retract Body", "Rushed Transformation"]),
        (582, 3, ["Draconic Frenzy", "Frightful Presence", "Stoke the Flames"]),
    ],
)
def test_any_one_for_any_one_is_a_select_for_each_side(aonid, gains, loses):
    gain, lose, caster, *_ = _selects(_page(aonid))
    (rule,) = _SWAPS[aonid]["Alternate Abilities"]
    assert list(gain[2]) == list(rule.gives), "a saved pick is a position: the printed order"
    assert (len(gain[2]), gain[1]) == (gains, "Choose the ability it gains.")
    assert all(done == [(f"+{name}", _OFFENSE)] for name, done in gain[2].items())
    lists = {"Frightful Presence": _AUTOMATIC, "Retract Body": _REACTIVE}
    assert lose[2] == {n: [(f"-{n}", lists.get(n, _OFFENSE))] for n in loses}
    assert list(lose[2]) == list(_given_up(rule.rule))
    assert "one, choose another" in lose[1]
    assert len(caster[2]) == 4


@pytest.mark.parametrize("aonid, pairs", [(396, 2), (397, 2), (582, 2), (401, 0)])
def test_only_the_two_sides_of_a_swap_share_a_count(aonid, pairs):
    page = _page(aonid)
    _dragon_options_pass(page)
    selections = [e["selection"] for e in family_effects(page) if "selection" in e]
    counts = [s.get("same_count") for s in selections]
    assert counts == ["abilities"] * pairs + [None] * (len(counts) - pairs)
    same_count_pass(page)


def test_a_horned_dragon_is_offered_what_its_age_may_take():
    page = _page(401)
    young, adult, ancient, *_ = _selects(page)
    assert [s[0] for s in (young, adult, ancient)] == [
        "$.creature_type.level <= 9",
        "$.creature_type.level >= 10 && $.creature_type.level <= 14",
        "$.creature_type.level >= 15",
    ]
    assert {s[1] for s in (young, adult, ancient)} == {_BOTH}
    assert _names(young[2]) == ["Invigorating Spores", "Spellcaster: Young Dragon"]
    assert _names(adult[2]) == [
        "Invigorating Spores",
        "Horn Projectile",
        "Spellcaster: Adult Dragon",
    ]
    assert _names(ancient[2]) == [
        "Invigorating Spores",
        "Horn Projectile",
        "Apex Dominance",
        "Invigorating Spores and Apex Dominance",
        "Horn Projectile and Apex Dominance",
        "Spellcaster: Ancient Dragon",
        "Spellcaster: Archdragon",
    ]
    change = page["monster_family"]["changes"][0]
    *swaps, caster = change["text"].split("\n\n")
    (rules,) = _SWAPS[401].values()
    assert [s.rule in text for s, text in zip(rules, swaps, strict=True)] == [True] * 3
    assert caster.startswith("To make a dragon spellcaster"), "every rule, in the printed order"
    effects = change["effects"]
    spores = [e["selection"]["options"][0]["effects"] for e in effects]
    assert spores[0] == spores[1] and spores[0] is not spores[1], "a later pass adds DCs in place"
    assert ancient[2]["Horn Projectile and Apex Dominance"] == [
        _FRENZY,
        ("+Horn Projectile", _OFFENSE),
        _MOMENTUM,
        ("+Apex Dominance", _OFFENSE),
    ]


def test_primal_tide_is_offered_from_ancient_on():
    selects = _selects(_page(583))
    assert [s[0] for s in selects if "Primal Tide" in s[2]] == ["$.creature_type.level >= 15"]
    assert [s[0] for s in selects if "Primal Tide" not in s[2]] == [None] * (len(selects) - 1)


def test_two_abilities_of_one_swap_come_together():
    options = _selects(_page(400))[1][2]
    assert options == {
        "Hidden Wealth and Shield of Fortune": [
            ("-Capture Spell", _REACTIVE),
            ("-Treasure Dive", _OFFENSE),
            ("+Hidden Wealth", _OFFENSE),
            ("+Shield of Fortune", _OFFENSE),
        ]
    }


def test_a_phase_dragon_loses_flicker_too():
    shoo, portal, *_ = _selects(_page(585))
    flicker = (
        "-flicker",
        f"{_OFFENSE}[?(@.name=='Arcane Innate Spells')].spells.spell_list[*].spells",
    )
    assert shoo[2]["Second Glance"] == [
        ("-Shoo!", _REACTIVE),
        flicker,
        ("+Second Glance", _OFFENSE),
    ]
    assert portal[2]["Dematerialize"][1] == flicker
    note = "This also removes flicker from its Arcane Innate Spells."
    assert shoo[1] == f"In place of Shoo! {note}"
    assert portal[1] == f"In place of Portal Strike. {note}"


def test_a_resurrection_dragon_keeps_its_own_innate_spells():
    page = _page(587, tradition="Divine Innate Spells")
    main, servant, *_ = _selects(page)
    assert _names(main[2]) == [
        "Shred Souls",
        "Harmful Claw",
        "Shred Souls and Harmful Claw",
        "Spellcaster: Young Dragon",
        "Spellcaster: Adult Dragon",
        "Spellcaster: Ancient Dragon",
        "Spellcaster: Archdragon",
    ]
    young = main[2]["Spellcaster: Young Resurrection Dragon"]
    # the engine adds no second item of one name
    assert young == [_FRENZY, _MOMENTUM, ("+Spellcaster Divine Innate Spells", _OFFENSE)]
    assert 'the name starts with "Spellcaster"' in main[1]
    assert servant[2] == {
        "Deathless Servant": [
            ("-Risen Commander", _AUTOMATIC),
            ("+Deathless Servant", _OFFENSE),
            ("+Rituals", _OFFENSE),
        ]
    }
    note = "This also gives the create undead ritual, for which print has no DC."
    assert servant[1] == f"In place of Risen Commander. {note}"
    effects = page["monster_family"]["changes"][1]["effects"][0]["selection"]["options"][0]
    action = effects["effects"][2]["item"]
    assert (action["type"], action["subtype"]) == ("stat_block_section", "offensive_action")
    rituals = action["spells"]
    name = "create undead"
    link = {"type": "link", "name": name, "alt": name, "game-obj": "Rituals", "aonid": 23}
    spell = {"type": "stat_block_section", "subtype": "spell", "name": name, "links": [link]}
    spell_list = {"type": "stat_block_section", "subtype": "spell_list", "spells": [spell]}
    assert rituals == {
        "type": "stat_block_section",
        "subtype": "spells",
        "name": "Rituals",
        "spell_type": "Rituals",
        "spell_list": [spell_list],
    }, "and no DC"


def test_a_ritual_linked_to_two_pages_fails():
    page = _page(587, tradition="Divine Innate Spells")
    (necromancy,) = [s for s in page["sections"] if s["name"] == "Necromancy"]
    necromancy["links"][-1]["aonid"] = 24
    with pytest.raises(AssertionError, match="create undead"):
        _dragon_options_pass(page)


_KNOWS = "Rune dragon spellcasters know the rune trap ritual and can fulfill the role."


def test_a_rune_dragons_ability_is_given_in_full_at_each_age():
    page = _page(588, sidebar=_KNOWS)
    adult, ancient, arch, caster, *_ = _selects(page)
    rule = "Many differ. Remove Entangling Rune and replace it with one of the following."
    assert page["monster_family"]["changes"][0]["text"] == rule, "once, not once per age"
    assert [s[0] for s in (adult, ancient, arch)] == [
        "$.creature_type.level >= 12 && $.creature_type.level <= 16",
        "$.creature_type.level >= 17 && $.creature_type.level <= 20",
        "$.creature_type.level >= 21",
    ]
    assert all(list(s[2]) == ["Runic Jail", "Catalyzing Rune"] for s in (adult, ancient, arch))
    items = [
        option["effects"][1]["item"]
        for effect in page["monster_family"]["changes"][0]["effects"]
        for option in effect["selection"]["options"]
    ]
    assert all(item["links"] == [{"name": "burst"}] for item in items), "the adult's links"
    assert [item["text"] for item in items] == [
        "A 10-foot burst, DC 34 basic Reflex save, holds them.",
        "A 30-foot burst, DC 34 basic Reflex save, burns them.",
        "A 20-foot burst, DC 34 basic Reflex save, holds them.",
        "A 40-foot burst, DC 41 basic Reflex save, burns them.",
        "A 30-foot burst, DC 34 basic Reflex save, holds them.",
        "A 60-foot burst, DC 46 basic Reflex save, burns them.",
    ]
    assert caster[2]["Spellcaster: Young Rune Dragon"][-1] == ("+Spellcaster Rituals", _OFFENSE)
    casters = page["monster_family"]["changes"][1]["effects"][0]["selection"]["options"]
    rituals = [o["effects"][-1]["item"]["spells"] for o in casters]
    assert [r["saving_throw"]["dc"] for r in rituals] == [20, 21, 22, 23], "its own spells' DC"
    start = "Make it a spellcaster, in place of Draconic Frenzy and Draconic Momentum. "
    assert caster[1].startswith(start) and "our reading" in caster[1]


def test_a_rune_sidebar_that_no_longer_names_the_ritual_fails():
    with pytest.raises(AssertionError, match="no longer says"):
        _dragon_options_pass(_page(588))


def test_a_rune_ability_with_another_change_fails():
    page = _page(588, sidebar=_KNOWS)
    (jail, _) = page["sections"][2]["abilities"]
    jail["text"] = jail["text"].replace("burst", "burst and it burns")
    with pytest.raises(AssertionError, match="burns"):
        _dragon_options_pass(page)


@pytest.mark.parametrize("text", ["A 10-foot burst, not a 10-foot burst.", "A burst."])
def test_a_rune_ability_whose_area_is_not_printed_once_fails(text):
    page = _page(588, sidebar=_KNOWS)
    (jail, _) = page["sections"][1]["abilities"]
    jail["text"] = text
    with pytest.raises(AssertionError, match="'10-foot burst' in"):
        _dragon_options_pass(page)


def test_a_rune_page_with_another_ability_or_rule_fails():
    page = _page(588, sidebar=_KNOWS)
    page["sections"][1]["abilities"].append({"name": "Third Rune", "text": "It acts."})
    with pytest.raises(AssertionError, match="Third Rune"):
        _dragon_options_pass(page)
    page = _page(588, sidebar=_KNOWS)
    page["sections"][0]["text"] = "Remove Entangling Rune."
    with pytest.raises(AssertionError, match="no longer says"):
        _dragon_options_pass(page)


def test_a_whisper_dragon_has_its_own_change_shape_beside_the_general_one():
    page = _page(589, texts={"Change Shape": "Its own."})
    *_, shape, _ = _selects(page)
    (own,) = [s for ss in _SWAPS[589].values() for s in ss if not _given_up(s.rule)]
    text = page["monster_family"]["changes"][-2]["text"]
    assert text.startswith("Though it's uncommon") and text.endswith(own.rule), text
    assert text.count("\n\n") == 1
    assert list(shape[2]) == ["Change Shape", "Change Shape: Whisper Dragon"]
    assert shape[1].startswith("Though it's uncommon")
    assert shape[1].endswith(". Whisper dragons have their own version.")


def test_a_paragraph_below_reshape_terrain_is_part_of_it():
    more = "On its turn, the archdragon can Sustain this effect as a free action."
    page = _page(402, texts={"Reshape Terrain": f"It moves.<br>{more}"})
    assert more in json.dumps(page["sections"][0]["abilities"][-1])
    assert len(page["sections"][0]["abilities"]) == 3


def _despair(*first_list):
    page = _page(584)
    young = page["sections"][2]["spells"][0]
    first = {"level": 4, "level_text": "(4th)", "cantrips": True}
    young["spell_list"][1].update(level=6, level_text="(6th)")
    young["spell_list"].insert(
        1, first | {"spells": [{"name": n, "links": []} for n in first_list]}
    )
    return page, young


def test_a_young_despair_dragons_cantrips_are_the_second_list_at_the_first_ones_rank():
    page, young = _despair("detect scrying")
    printed = json.dumps(young)
    selects = _selects(page)
    (main,) = [s for s in selects if "Lights Out" in s[2]]
    assert "two lists of cantrips" in main[1]
    options = page["monster_family"]["changes"][1]["effects"][0]["selection"]["options"]
    spells = options[3]["effects"][2]["item"]["spells"]["spell_list"]
    assert [(r["level"], r.get("level_text"), r["spells"][0]["name"]) for r in spells] == [
        (1, None, "spell 0"),
        (4, "(4th)", "daze"),
    ]
    assert json.dumps(young) == printed, "the page stays as printed"


@pytest.mark.parametrize("first_list", [["daze"], ["detect scrying", "daze"]])
def test_a_young_despair_dragon_whose_first_list_is_another_fails(first_list):
    page, _ = _despair(*first_list)
    with pytest.raises(AssertionError, match="daze"):
        _dragon_options_pass(page)
