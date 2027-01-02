"""The vampires' stronger forms, and "usually evil" or "unholy" as a pick (PFSRD2-Parser-t1k6)."""

import copy

import pytest

from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.enrichment.change_extractor import becomes_evil_effect, trait_add_effects
from pfsrd2.enrichment.level_scaling import extract_level_scaling
from pfsrd2.family_forms import _FORMS, _MAY_BECOME, family_forms_pass
from pfsrd2.family_picks import _PICKS
from tests.test_family_picks import family  # noqa: F401 (a fixture)
from tests.test_monster_family_grants_pipeline import needs_site, no_model  # noqa: F401

_OFFENSE, _AUTOMATIC = CATEGORY_TARGETS["offensive"], CATEGORY_TARGETS["automatic"]
_RESISTANCES = "$.defense.hitpoints[*].resistances"
_MINIMUMS = {97: 5, 480: 5, 159: 9, 311: 10, 286: 13, 314: 13, 564: 13, 273: 14, 630: 14}
_REVULSION = "* **Revulsion** It fears mirrors.\n"

# Family -> the abilities it always gives, and its form's: name -> text
_PAGES = {
    97: (
        {"Drink Blood": "The victim is drained 1 and it regains HP."},
        {"Drink Blood": "As a typical vampire, but the victim is drained 2 instead of 1."},
    ),
    159: (
        {"Drink Blood": "The creature becomes drained 1."},
        {"Drink Blood": "As a typical vrykolakas, but the creature is drained 2 instead of 1."},
    ),
    273: (
        {"Divine Innate Spells": "It can cast haul three times per day."},
        {"Divine Innate Spells": "As nosferatu, but they can also cast fear twice per day."},
    ),
    286: (
        {
            "Jiang-shi Vulnerabilities": f"It has these.\n{_REVULSION}* **Bitter Epiphany** It weeps."
        },
        {"Dark Enlightenment": "They no longer have the Revulsion vulnerability."},
    ),
    311: (
        {"Drain Thoughts": "The victim is stupefied 1."},
        {"Drain Thoughts": "As a basic vetalarana, but the manipulator can alter the memory."},
    ),
    314: (
        {
            "Drink Essence": "It becomes drained 1 and stupefied 1.",
            "Levitation": "It can cast levitate at will.",
        },
        {
            "Drink Essence": "As a typical strigoi, but the victim is drained 2 and stupefied 2 "
            "instead of 1.",
            "Fly Speed": "Instead of being able to levitate, it gains a fly Speed.",
        },
    ),
}
_PAGES[564] = ({**_PAGES[314][0]}, {**_PAGES[314][1], "Dominate": "As true vampire."})
_PAGES[480], _PAGES[630] = _PAGES[97], _PAGES[273]


def _ability(name, text, key="text"):
    ability = {"type": "stat_block_section", "subtype": "ability", "name": name, key: text}
    # Its own category places it, so the test needs no store
    return {**ability, "ability_type": "ability", "ability_category": "offensive"}


def _struct(aonid):
    """A small family page: what it always gives, its stronger form, and "usually evil"."""
    form = _FORMS[aonid]
    own, stronger = _PAGES[aonid]
    grants = []
    for name, text in own.items():
        at = _AUTOMATIC if "Vulnerabilities" in name or "Spells" in name else _OFFENSE
        ability = _ability(name, text, "text" if at == _AUTOMATIC else "effect")
        if "Spells" in name:
            ability["frequency"] = "three times per day"
        grants.append({"operation": "add_items", "target": at, "item": ability})
    if form.resists:
        name, old, _new = form.resists
        item = {"name": name, "value": 5, "modifiers": [{"name": old}]}
        grants.append({"operation": "add_item", "target": _RESISTANCES, "item": item})
    printed = f"It is powerful. {form.printed}, it must be strong.".replace(".,", ".")
    if form.resists:
        printed += " <strong>Resistances</strong> It resists more."
    abilities = [_ability(name, text) for name, text in stronger.items()]
    changes = [{"text": "All gain these.", "effects": grants}]
    if aonid in _MAY_BECOME:
        becomes = f"- It gains the undead trait, and {_MAY_BECOME[aonid][1]}"
        effects = trait_add_effects("Undead") + trait_add_effects("Unholy")
        changes.append({"text": becomes, "effects": effects})
    return {
        "name": "Vampire",
        "aonid": aonid,
        "edition": "legacy",
        "sections": [{"name": form.section, "text": printed, "abilities": abilities}],
        "monster_family": {"name": "Vampire", "changes": changes},
    }


def _run(struct):
    """The effect of each pick the pass adds, and the effects of its one option."""
    before = len(struct["monster_family"]["changes"])
    family_forms_pass(struct)
    selects = [c["effects"][0] for c in struct["monster_family"]["changes"][before:]]
    assert all(len(s["selection"]["options"]) == 1 for s in selects)
    return [(s, s["selection"]["options"][0]["effects"]) for s in selects]


def _added(effects, name):
    (item,) = [e["item"] for e in effects if e.get("item", {}).get("name") == name]
    return item


def test_every_form_has_its_printed_level():
    assert {aonid: form.level for aonid, form in _FORMS.items()} == _MINIMUMS


@pytest.mark.parametrize("aonid", sorted(_PAGES))
def test_a_form_is_offered_from_its_level_and_not_picked(aonid):
    select, _effects = _run(_struct(aonid))[0]
    # The condition is read after the family's own level + 1
    assert select["conditional"] == f"$.creature_type.level >= {_MINIMUMS[aonid] + 1}"
    (option,) = select["selection"]["options"]
    assert option["name"] == _FORMS[aonid].option
    assert "default" not in option
    assert (select["selection"]["min"], select["selection"]["max"]) == (0, 1)
    assert f"level {_MINIMUMS[aonid]} or higher" in select["selection"]["description"]


@pytest.mark.parametrize("aonid", sorted(_PAGES))
def test_the_change_is_the_printed_sentence(aonid):
    struct = _struct(aonid)
    family_forms_pass(struct)
    text = struct["monster_family"]["changes"][-1 - (aonid in _MAY_BECOME)]["text"]
    assert _FORMS[aonid].printed in text
    assert "It is powerful" not in text


@pytest.mark.parametrize(
    ("aonid", "name", "key", "text"),
    [
        (97, "Drink Blood", "effect", "The victim is drained 2 and it regains HP."),
        (159, "Drink Blood", "effect", "The creature becomes drained 2."),
        (314, "Drink Essence", "effect", "It becomes drained 2 and stupefied 2."),
        (
            273,
            "Divine Innate Spells",
            "text",
            "It can cast haul three times per day. They can also cast fear twice per day.",
        ),
        (
            311,
            "Drain Thoughts",
            "effect",
            "The victim is stupefied 1. The manipulator can alter the memory.",
        ),
        (
            286,
            "Jiang-shi Vulnerabilities",
            "text",
            "It has these.\n* **Bitter Epiphany** It weeps.",
        ),
    ],
)
def test_a_changed_ability_replaces_the_typical_one_in_full(aonid, name, key, text):
    struct = _struct(aonid)
    (own,) = [
        e for e in struct["monster_family"]["changes"][0]["effects"] if e["item"]["name"] == name
    ]
    _select, effects = _run(struct)[0]
    ability = _added(effects, name)
    assert ability[key] == text
    assert "frequency" not in ability
    at = [i for i, e in enumerate(effects) if e.get("item") is ability][0]
    assert effects[at - 1]["operation"] == "remove_item"
    assert effects[at - 1]["name"] == name
    assert effects[at - 1]["target"] == effects[at]["target"] == own["target"]


def test_a_printed_sentence_with_a_semicolon_is_kept_whole():
    struct = _struct(311)
    section = struct["sections"][0]
    section["text"] = section["text"].replace("It is powerful.", "It is weak; instead,")
    family_forms_pass(struct)
    assert struct["monster_family"]["changes"][-2]["text"].startswith("It is weak; instead,")


def test_what_the_family_gives_is_left_as_it_was():
    struct = _struct(286)
    before = copy.deepcopy(struct["monster_family"]["changes"][0])
    family_forms_pass(struct)
    assert struct["monster_family"]["changes"][0] == before


@pytest.mark.parametrize("aonid", [97, 286, 311, 314])
def test_only_the_exception_of_the_resistance_changes(aonid):
    name, old, new = _FORMS[aonid].resists
    _select, effects = _run(_struct(aonid))[0]
    assert effects[0] == {
        "operation": "replace",
        "target": f"{_RESISTANCES}[?(@.name=='{name}')].modifiers[?(@.name=='{old}')].name",
        "value": new,
    }


def test_the_progenitor_flies_instead_of_levitating():
    _select, effects = _run(_struct(314))[0]
    assert {"operation": "remove_item", "target": _OFFENSE, "name": "Levitation"} in effects
    (speed,) = [e for e in effects if e["target"] == "$.offense.speed.movement"]
    assert speed["item"]["movement_type"] == "fly"
    walk = "$.offense.speed.movement[?(@.movement_type=='walk')].value"
    assert speed["value_from"] == walk


def test_dominate_as_true_vampire_has_the_true_vampires_dc():
    _select, effects = _run(_struct(564))[0]
    assert [s["save_type"] for s in _added(effects, "Dominate")["saving_throw"]] == ["Will"]
    (fill,) = [e for e in effects if e["operation"] == "fill"]
    assert fill["value_from"] == "$.creature_type.level | high_spell_dc_for_level"


@pytest.mark.parametrize(
    ("aonid", "edit", "error"),
    [
        (97, ("at least level 5", "at least level 6"), "no longer says"),
        (97, ("Resistances", "Hardness"), "prints Resistances, or no longer does"),
        (159, ("It is powerful", "Resistances"), "prints Resistances, or no longer does"),
    ],
)
def test_other_wording_of_a_form_fails(aonid, edit, error):
    struct = _struct(aonid)
    section = struct["sections"][0]
    assert edit[0] in section["text"]
    section["text"] = section["text"].replace(*edit)
    with pytest.raises(AssertionError, match=error):
        family_forms_pass(struct)


@pytest.mark.parametrize(
    ("aonid", "text"),
    [
        (97, "As a typical vampire, but the victim is drained 3 instead of 1."),
        (273, "As a master, but they can also cast fear."),
        (314, "As a typical strigoi, but the victim is drained 2."),
    ],
)
def test_another_change_to_the_typical_ability_fails(aonid, text):
    struct = _struct(aonid)
    struct["sections"][0]["abilities"][0]["text"] = text
    with pytest.raises(AssertionError, match=r"Drink|Divine"):
        family_forms_pass(struct)


def test_a_typical_ability_without_the_value_fails():
    struct = _struct(97)
    struct["monster_family"]["changes"][0]["effects"][0]["item"]["effect"] = "It drinks."
    with pytest.raises(AssertionError, match="'drained 1' in"):
        family_forms_pass(struct)


def test_a_new_repeat_of_a_typical_ability_fails():
    struct = _struct(314)
    struct["sections"][0]["abilities"].append(_ability("Levitation", "As typical."))
    with pytest.raises(AssertionError, match="also has"):
        family_forms_pass(struct)


def test_another_resistance_fails():
    struct = _struct(97)
    item = struct["monster_family"]["changes"][0]["effects"][-1]["item"]
    item["modifiers"][0]["name"] = "except gold"
    with pytest.raises(AssertionError, match="except gold"):
        family_forms_pass(struct)


def test_the_sections_abilities_are_left_as_printed():
    struct = _struct(564)
    before = copy.deepcopy(struct["sections"])
    family_forms_pass(struct)
    assert struct["sections"] == before


def test_added_text_brings_its_links():
    struct = _struct(311)
    own = struct["monster_family"]["changes"][0]["effects"][0]["item"]
    own["links"] = [{"name": "stupefied"}]
    struct["sections"][0]["abilities"][0]["links"] = [{"name": "modify memory"}]
    _select, effects = _run(struct)[0]
    links = _added(effects, "Drain Thoughts")["links"]
    assert [link["name"] for link in links] == ["stupefied", "modify memory"]


def test_dice_that_grow_with_the_level_grow_in_the_option():
    text = "Creatures take 1d6 damage + 1d6 per 2 levels."
    dusk = _ability("Domain of Dusk", text)
    scaling = extract_level_scaling(text, "1d6")
    dusk["damage"] = [{"formula": "1d6", "level_scaling": scaling}]
    struct = _struct(314)
    struct["sections"][0]["abilities"].append(dusk)
    _select, effects = _run(struct)[0]
    grown = [e["value"] for e in effects if e["target"].endswith(".formula")]
    assert "8d6" in grown


def test_changes_without_effects_yet_are_no_error():
    struct = _struct(97)
    grants, usually = struct["monster_family"]["changes"]
    del grants["effects"][-1], usually["effects"]
    assert len(_run(struct)) == 2
    assert "effects" not in usually


def test_vulnerabilities_without_revulsion_fail():
    struct = _struct(286)
    item = struct["monster_family"]["changes"][0]["effects"][0]["item"]
    item["text"] = item["text"].replace(_REVULSION, "")
    with pytest.raises(AssertionError, match="No Revulsion"):
        family_forms_pass(struct)


def _becoming(aonid, where):
    """A page that says what its members may become, in its text or in a change."""
    text = f"A creature gains a trait, and {_MAY_BECOME[aonid][1]}"
    change = {"text": "Other.", "effects": trait_add_effects("Shadow")}
    struct = {
        "name": "Ghoul",
        "aonid": aonid,
        "sections": [{"name": "Creating"}],
        "monster_family": {"name": "Ghoul", "changes": [change]},
    }
    if where == "section":
        struct["sections"][0]["text"] = text
    else:
        effects = trait_add_effects("Undead") + trait_add_effects("Unholy")
        struct["monster_family"]["changes"].append({"text": f"- {text}", "effects": effects})
    if aonid in _FORMS:
        with_form = _struct(aonid)
        struct["sections"] += with_form["sections"]
        struct["monster_family"]["changes"].insert(0, with_form["monster_family"]["changes"][0])
    return struct, text


@pytest.mark.parametrize("where", ["section", "change"])
@pytest.mark.parametrize(
    "aonid", sorted(a for a, (what, _) in _MAY_BECOME.items() if what == "Evil")
)
def test_evil_is_a_pick_that_sets_only_the_moral_axis(aonid, where):
    struct, text = _becoming(aonid, where)
    select, effects = _run(struct)[-1]
    (effect,) = effects
    assert (effect["operation"], effect["value"]) == ("set_moral_axis", "Evil")
    assert effect["target"] == "$.creature_type.alignment"
    assert effect["item"]["name"] == "Evil"
    assert "conditional" not in select
    assert text in select["selection"]["description"]


@pytest.mark.parametrize(
    "aonid", sorted(a for a, (what, _) in _MAY_BECOME.items() if what == "Unholy")
)
def test_unholy_is_a_pick_and_no_longer_given_outright(aonid):
    struct, text = _becoming(aonid, "change")
    select, effects = _run(struct)[-1]
    assert effects == trait_add_effects("Unholy")
    changes = {c["text"]: c["effects"] for c in struct["monster_family"]["changes"][:-1]}
    assert changes[f"- {text}"] == trait_add_effects("Undead")
    assert changes["Other."] == trait_add_effects("Shadow")
    assert text in select["selection"]["description"]
    # The page's list dash is no part of the sentence
    assert struct["monster_family"]["changes"][-1]["text"] == text


@pytest.mark.parametrize("becomes, aonid", [("Unholy", 438), ("Evil", 51)])
def test_a_change_that_still_gives_it_outright_fails(becomes, aonid):
    struct, _text = _becoming(aonid, "section")
    outright = [becomes_evil_effect()] if becomes == "Evil" else trait_add_effects(becomes)
    struct["monster_family"]["changes"].append({"text": "It becomes so.", "effects": outright})
    with pytest.raises(AssertionError, match=f"also becomes {becomes} without the pick"):
        family_forms_pass(struct)


def _at_an_older_errata_level(effects):
    """The effects as stored before their trait's book moved to another errata level."""
    stored = copy.deepcopy(effects)
    for item in (e["item"] for e in stored if "item" in e):
        item["sources"] = [{"type": "source", "name": "Player Core", "errata": {"name": "0.1"}}]
    assert stored != effects
    return stored


def test_a_stored_trait_at_another_errata_level_is_still_the_picks():
    struct, text = _becoming(438, "change")
    change = struct["monster_family"]["changes"][-1]
    change["effects"] = _at_an_older_errata_level(change["effects"])
    undead = _at_an_older_errata_level(trait_add_effects("Undead"))
    _select, effects = _run(struct)[-1]
    assert effects == trait_add_effects("Unholy")
    assert change["effects"] == undead


@pytest.mark.parametrize("becomes, aonid", [("Unholy", 438), ("Evil", 51)])
def test_a_stored_trait_given_outright_fails_at_any_errata_level(becomes, aonid):
    struct, _text = _becoming(aonid, "section")
    outright = [becomes_evil_effect()] if becomes == "Evil" else trait_add_effects(becomes)
    stored = _at_an_older_errata_level(outright)
    struct["monster_family"]["changes"].append({"text": "It becomes so.", "effects": stored})
    with pytest.raises(AssertionError, match=f"also becomes {becomes} without the pick"):
        family_forms_pass(struct)


@pytest.mark.parametrize("other", [{"operation": "remove_item"}, {"target": "$.other.traits"}])
def test_another_effect_on_the_picked_trait_stays(other):
    struct, _text = _becoming(438, "change")
    change = struct["monster_family"]["changes"][-1]
    stays = {**trait_add_effects("Unholy")[0], **other}
    change["effects"].append(stays)
    _run(struct)
    assert change["effects"] == [*trait_add_effects("Undead"), stays]


def test_a_stored_evil_is_taken_over_by_the_pick():
    struct, text = _becoming(51, "section")
    struct["sections"][0].pop("text")
    undead = trait_add_effects("Undead")
    stored = _at_an_older_errata_level([becomes_evil_effect()])
    change = {"text": text, "effects": [*undead, *stored]}
    struct["monster_family"]["changes"].append(change)
    _select, effects = _run(struct)[-1]
    assert effects == [becomes_evil_effect()]
    assert change["effects"] == undead


def test_a_page_that_no_longer_says_usually_fails():
    struct, _text = _becoming(419, "section")
    struct["sections"][0]["text"] = "It becomes unholy."
    with pytest.raises(AssertionError, match="no longer says"):
        family_forms_pass(struct)


def test_any_other_family_is_left_alone():
    struct = {"name": "Lich", "aonid": 68, "sections": [], "monster_family": {"name": "Lich"}}
    before = copy.deepcopy(struct)
    family_forms_pass(struct)
    assert struct == before


@needs_site
@pytest.mark.parametrize("aonid", sorted({*_FORMS, *_MAY_BECOME}))
def test_the_real_page_offers_its_picks_last(family, aonid):  # noqa: F811
    changes = family(aonid)["monster_family"]["changes"]
    # Those of family_picks come after
    changes = changes[: len(changes) - len(_PICKS.get(aonid, ()))]
    wanted = [_FORMS[aonid].option] if aonid in _FORMS else []
    wanted += [_MAY_BECOME[aonid][0]] if aonid in _MAY_BECOME else []
    offered = [c["effects"][0]["selection"]["options"] for c in changes[-len(wanted) :]]
    assert [[o["name"] for o in options] for options in offered] == [[w] for w in wanted]
