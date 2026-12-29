"""Tests for pfsrd2/background.py."""

import re
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from jsonschema.exceptions import ValidationError

from pfsrd2 import background as background_module
from pfsrd2.background import (
    _split_trait_value,
    _training,
    background_struct_pass,
    find_background,
    parse_background,
    restructure_background_pass,
)
from universal.universal import edition_pass, mask_links


def _link(aonid, game_obj, name):
    return f'<a aonid="{aonid}" game-obj="{game_obj}">{name}</a>'


_SOURCE = f"<b>Source</b> {_link(1, 'Sources', '<i>Core Rulebook pg. 60</i>')}<br/>"
_BOOSTS = (
    "Choose two attribute boosts. One must be to <b>Intelligence</b> or <b>Wisdom</b>, "
    "and one is a free attribute boost."
)
_ARCANA = _link(2, "Skills", "Arcana")
_NATURE = _link(10, "Skills", "Nature")
_LORE = _link(8, "Skills", "Lore")
_ACADEMIA = _link(8, "Skills", "Academia Lore")
_LEGAL = _link(8, "Skills", "Legal Lore")
_FORAGER = _link(786, "Feats", "Forager")
_ASSURANCE = _link(756, "Feats", "Assurance")
_TRAINED = (
    f"You're trained in the {_ARCANA} skill, and the {_ACADEMIA} skill. "
    f"You gain the {_FORAGER} skill feat."
)
_FORTUNE = _link(76, "Traits", "fortune")
_FREE_ACTION = '<span class="action" title="Free Action" role="img">[free-action]</span>'


def _parse(
    benefits=_TRAINED, *, boosts=_BOOSTS, before="", header="", text="You studied.", icon=False
):
    """icon: the heading holds the PFS icon, so the title and the badge fall out of it."""
    title = _link(1, "Backgrounds", "Acolyte")
    text = f"{header}{_SOURCE}{before}{text}<br/><br/>{boosts}<br/><br/>{benefits}"
    details = {"type": "section", "sections": [], "name": title, "text": text}
    if icon:
        details["name"] = '<a href="PFS.aspx"></a>'
        details["text"] = title + text
        details["sections"] = [{"name": "Background", "type": "section", "sections": []}]
    else:
        details["subname"] = "Background"
    struct = restructure_background_pass([details])
    background_struct_pass(struct)
    return struct, find_background(struct)


def _brief(entries):
    """Each entry as its choices' names, then its note."""
    return [([choice["name"] for choice in e["choices"]], e.get("note")) for e in entries]


def _train(html):
    training = _training("Acolyte", html)
    return _brief(training["skills"]), _brief(training["feats"])


@pytest.mark.parametrize("icon", [True, False])
def test_title(icon):
    struct, background = _parse(icon=icon)
    assert struct["name"] == background["name"] == "Acolyte"
    assert background["text"] == "You studied."
    assert "subname" not in background and "sections" not in background


def test_an_unknown_badge_fails():
    details = {"type": "section", "sections": [], "name": "A", "subname": "Feat 1", "text": ""}
    with pytest.raises(AssertionError, match="Unknown title"):
        background_struct_pass(restructure_background_pass([details]))


def test_header():
    rare = f'<span class="traitrare">{_link(137, "Traits", "Rare")}</span><br/>'
    human = _link(6, "Ancestries", "Human")
    struct, background = _parse(
        header=f'<h3 class="title">Legacy Content</h3>{rare}',
        before=f"<b>Region</b>: High Seas<br/><b>Access</b>: Tian Xia origin<br/>"
        f"<b>Prerequisites</b> {human} ancestry<br/>",
    )
    assert edition_pass(struct["sections"][1:]) == "legacy"
    assert [trait["name"] for trait in background["traits"]] == ["Rare"]
    assert struct["sources"][0]["name"] == "Core Rulebook"
    assert background["region"] == "High Seas"
    assert background["access"] == "Tian Xia origin"
    assert background["prerequisite"] == "Human ancestry"
    assert background["links"][0]["name"] == "Human"
    assert background["options"] == []
    assert background["text"] == "You studied."


def test_links_in_the_description():
    _, background = _parse(text=f"You studied {_ARCANA}.")
    assert background["text"] == "You studied Arcana."
    assert [link["name"] for link in background["links"]] == ["Arcana"]


def test_find_background_passes_over_other_sections():
    background = {"subtype": "background"}
    assert find_background({"sections": [{"name": "Legacy Content"}, background]}) is background


def test_missing_source_fails(monkeypatch):
    monkeypatch.setattr(background_module, "extract_sources_from_bs", lambda bs: None)
    with pytest.raises(AssertionError, match="has no source"):
        _parse()


@pytest.mark.parametrize(
    "text, attributes, restriction, free",
    [
        (_BOOSTS, ["Intelligence", "Wisdom"], None, 1),
        (
            "Choose two attribute boosts. One must be to <b>Strength or Dexterity</b>, "
            "and the other is a free attribute boost.",
            ["Strength", "Dexterity"],
            None,
            1,
        ),
        (
            "Choose two ability boosts. One must be <b>Charisma</b> and one is a free ability boost.",
            ["Charisma"],
            None,
            1,
        ),
        (
            "Choose one ability boost. It must be <b>Strength</b>, <b>Dexterity</b>, or "
            "<b>Constitution</b>.",
            ["Strength", "Dexterity", "Constitution"],
            None,
            0,
        ),
        (
            "You gain one ability boost. It must be to <b>Constitution</b>.",
            ["Constitution"],
            None,
            0,
        ),
        (
            "Choose two ability boosts. One boost must be to an ability specified in the Divine "
            "Ability entry for your deity, and one is a free ability boost.",
            None,
            "an ability specified in the Divine Ability entry for your deity",
            1,
        ),
        (
            "Choose two ability boosts. One must be to the ability score tied to your card's suit "
            "and one is a free ability boost.",
            None,
            "the ability score tied to your card's suit",
            1,
        ),
        (
            "Choose two ability boosts. One must be to your aligned or misaligned score, and one "
            "is a free ability boost.",
            None,
            "your aligned or misaligned score",
            1,
        ),
        (
            "Choose two attribute boosts. One must be to the attribute tied to your sign, and one "
            "is a free attribute boost.",
            None,
            "the attribute tied to your sign",
            1,
        ),
        (
            "Choose two ability boosts. One must be to an attribute specified in your deity's Divine "
            "Attribute and the other is a free attribute boost.",
            None,
            "an attribute specified in your deity's Divine Attribute",
            1,
        ),
        (
            "You gain two free attribute boosts. You choose one, and the GM chooses the other based "
            "on your past life.",
            None,
            None,
            2,
        ),
        (
            "You gain three free ability boosts. You choose two, and the GM chooses the third based "
            "on your history.",
            None,
            None,
            3,
        ),
        (
            "You gain two free attribute boosts; you choose one, and the GM chooses one to "
            "complement your rival.",
            None,
            None,
            2,
        ),
    ],
)
def test_attribute_boosts(text, attributes, restriction, free):
    _, background = _parse(boosts=text)
    boosts = background["attribute_boosts"]
    assert boosts["text"] == BeautifulSoup(text, "html.parser").get_text()
    assert (boosts.get("attributes"), boosts.get("restriction")) == (attributes, restriction)
    assert boosts["free"] == free
    assert background["text"] == "You studied."
    assert background["benefits"]["text"].startswith("You're trained")


@pytest.mark.parametrize("boosts", ["Choose three attribute boosts.", f"{_BOOSTS} {_BOOSTS}"])
def test_boosts_that_do_not_read_once_fail(boosts):
    with pytest.raises(AssertionError, match="attribute boost entries"):
        _parse(boosts=boosts)


def test_wrapped_lines_and_double_spaces_are_collapsed():
    boosts = _BOOSTS.replace("two attribute boosts", "two\nattribute  boosts")
    _, background = _parse(boosts=boosts, text="You\nstudied  hard.")
    assert background["text"] == "You studied hard."
    assert background["attribute_boosts"]["attributes"] == ["Intelligence", "Wisdom"]


def test_a_background_with_boosts_alone():
    _, background = _parse("")
    assert "benefits" not in background


def test_training_before_the_boosts():
    _, background = _parse(
        text="A feat of skill, and feats of living history. You become trained in two Lore skills "
        f"about a rival. If you choose troll, you gain the {_ASSURANCE} deviant feat."
    )
    training = background["benefits"]["training"]
    assert _brief(training["skills"])[0] == (["Lore"], "about a rival")
    assert training["skills"][0]["count"] == 2
    assert _brief(training["feats"]) == [(["Assurance"], None), (["Forager"], None)]
    assert training["feats"][0]["condition"] == "If you choose troll"


@pytest.mark.parametrize("end", ["!", "?", "?”"])
def test_a_description_that_ends_in_another_mark(end):
    _, background = _parse(text=f"Who knows{end}")
    assert background["benefits"]["training"] == _training("Acolyte", _TRAINED)


def test_training_without_benefits_fails():
    with pytest.raises(AssertionError, match="Acolyte: training but no benefits"):
        _parse(benefits="", text=f"You gain the {_FORAGER} skill feat.")


def test_benefits():
    _, background = _parse()
    benefits = background["benefits"]
    assert benefits["text"].startswith("You're trained in the Arcana skill")
    assert [link["name"] for link in benefits["links"]] == ["Arcana", "Academia Lore", "Forager"]
    skill = benefits["training"]["skills"][0]["choices"][0]
    assert (skill["name"], skill["link"]["aonid"]) == ("Arcana", 2)


@pytest.mark.parametrize(
    "text, skills",
    [
        (f"the {_ARCANA} skill, and the {_ACADEMIA} skill", [["Arcana"], ["Academia Lore"]]),
        (f"{_ARCANA} and {_ACADEMIA}", [["Arcana"], ["Academia Lore"]]),
        (
            f"one of your choice of the {_ARCANA} or {_NATURE} skills, and the {_ACADEMIA} skill",
            [["Arcana", "Nature"], ["Academia Lore"]],
        ),
        (
            f"your choice of either the {_ARCANA} or {_NATURE} skill, as well as the {_ACADEMIA} skill",
            [["Arcana", "Nature"], ["Academia Lore"]],
        ),
        (
            f"your choice of {_ARCANA}, {_NATURE}, or {_LEGAL}, and the {_ACADEMIA} skill",
            [["Arcana", "Nature", "Legal Lore"], ["Academia Lore"]],
        ),
        (
            f"the {_ARCANA} skill, plus either {_LEGAL} or {_ACADEMIA}",
            [["Arcana"], ["Legal Lore", "Academia Lore"]],
        ),
        (
            f"the {_ARCANA} skill, and the {_LEGAL} skill or Warfare Lore skill",
            [["Arcana"], ["Legal Lore", "Warfare Lore"]],
        ),
        (
            f"the {_ARCANA} skill, and the {_LEGAL} skill or Tapestry Lore or Textile Lore",
            [["Arcana"], ["Legal Lore", "Tapestry Lore", "Textile Lore"]],
        ),
        # Without an "or", a list is every skill in it, not a choice
        (
            f"the {_ARCANA} skill, {_LEGAL}, and {_ACADEMIA}",
            [["Arcana"], ["Legal Lore"], ["Academia Lore"]],
        ),
        (
            "the Axis Lore, Gladiatorial Lore, and Goka Lore skills",
            [["Axis Lore"], ["Gladiatorial Lore"], ["Goka Lore"]],
        ),
        (
            f"the {_link(8, 'Skills', 'Darklands, Desert, or Jungle Lore')} skill",
            [["Darklands Lore", "Desert Lore", "Jungle Lore"]],
        ),
    ],
)
def test_skills(text, skills):
    trained, feats = _train(f"You're trained in {text}.")
    assert trained == [(names, None) for names in skills]
    assert feats == []


@pytest.mark.parametrize(
    "note",
    [
        "related to one city you've visited often",
        "for the city you lived in (such as Absalom Lore or Magnimar Lore)",
        "associated with the deity you worship",
        "of your choice",
        "about a narrow category of creatures",
        "appropriate for the terrain",
        "specializing in one type of undead",
        "thematically associated with an ancestry",
        "with one of Geb's cities",
        "(or another similar Lore skill)",
    ],
)
def test_a_skill_with_a_note(note):
    skills, _ = _train(f"You’re also trained in the {_ARCANA} skill, and a {_LORE} skill {note}.")
    if note.startswith("("):
        note = note[1:-1]
    assert skills == [(["Arcana"], None), (["Lore"], note)]


@pytest.mark.parametrize("breadth", ["a broad", "an uncommonly broad"])
def test_a_skill_described_as_broad(breadth):
    skills, _ = _train(f"You are trained in the {_LEGAL} skill, {breadth} Lore skill about laws.")
    assert skills == [(["Legal Lore"], f"{breadth} Lore skill about laws")]


@pytest.mark.parametrize("gain", ["a bonus language", "resistance to fire"])
def test_a_benefit_after_the_skills_is_not_part_of_a_note(gain):
    skills, _ = _train(f"You're trained in a {_LORE} skill of your choice, and you gain {gain}.")
    assert skills == [(["Lore"], "of your choice")]


def test_a_note_keeps_its_links_text():
    school = '<a href="/Backgrounds.aspx">associated with your school</a>'
    skills, _ = _train(f"You're trained in the {_LEGAL} skill or a Lore skill {school}.")
    assert skills == [(["Legal Lore", "Lore"], "associated with your school")]


def test_a_skill_with_a_condition():
    html = "If you have the Flirt persona trait, you also become trained in the Sailing Lore skill."
    (skill,) = _training("Acolyte", html)["skills"]
    assert skill["condition"] == "If you have the Flirt persona trait"
    assert skill["choices"][0]["name"] == "Sailing Lore"
    assert not skill["choices"][0]["link"]


@pytest.mark.parametrize(
    "text, feats",
    [
        (f"You gain the {_FORAGER} skill feat.", [(["Forager"], None)]),
        (f"You gain the {_FORAGER} feat.", [(["Forager"], None)]),
        (f"You also gain the {_FORAGER} general feat.", [(["Forager"], None)]),
        (
            f"You gain the {_FORAGER} skill feat, and also gain the following reaction.",
            [(["Forager"], None)],
        ),
        (f"You gain the {_ASSURANCE} skill feat with {_ARCANA}.", [(["Assurance"], "with Arcana")]),
        (f"You gain the {_ASSURANCE} skill feat (comedy).", [(["Assurance"], "comedy")]),
        (f"You gain the {_ASSURANCE} skill feat; pick one.", [(["Assurance"], "pick one")]),
        (
            f"You gain your choice of either the {_FORAGER} or {_ASSURANCE} skill feats.",
            [(["Forager", "Assurance"], None)],
        ),
        (
            f"You gain either {_FORAGER} or {_ASSURANCE} as a skill feat.",
            [(["Forager", "Assurance"], None)],
        ),
        (
            f"You gain the {_FORAGER} skill feat, as well as the following reaction.",
            [(["Forager"], None)],
        ),
        (f"You gain the {_FORAGER} skill feat for forests.", [(["Forager"], "for forests")]),
        (
            f"You gain the {_FORAGER} skill feat in your chosen skill.",
            [(["Forager"], "in your chosen skill")],
        ),
        (
            f"You gain the {_FORAGER} skill feat related to a culture.",
            [(["Forager"], "related to a culture")],
        ),
        (
            f"You gain the {_FORAGER} skill feat, choosing a terrain.",
            [(["Forager"], "choosing a terrain")],
        ),
        (
            f"You gain the {_FORAGER} skill feat, but only by day.",
            [(["Forager"], "but only by day")],
        ),
        (f"You gain the {_FORAGER} skill feat—pick one.", [(["Forager"], "pick one")]),
        (
            f"You gain the {_FORAGER} skill feat, and you can choose a language.",
            [(["Forager"], None)],
        ),
    ],
)
def test_feats(text, feats):
    assert _train(text) == ([], feats)


@pytest.mark.parametrize(
    "text",
    [
        f"You're trained in {_ARCANA} and gain the {_FORAGER} skill feat.",
        f"You're trained in the {_ARCANA} skill, and you gain the {_FORAGER} feat.",
        f"You gain the {_FORAGER} skill feat, and you're trained in the {_ARCANA} skill.",
        f"You're trained in the {_ARCANA} skill.<br/>You gain the {_FORAGER} skill feat.",
        f"Your motto is “High Above.” You're trained in {_ARCANA}. You gain the {_FORAGER} skill feat.",
    ],
)
def test_a_skill_and_a_feat_in_one_sentence(text):
    assert _train(text) == ([(["Arcana"], None)], [(["Forager"], None)])


@pytest.mark.parametrize(
    "text",
    [
        f"You gain a skill feat: {_FORAGER} if you chose {_NATURE} or {_ASSURANCE} if you chose Arcana.",
        f"If you choose Nature, you gain the {_FORAGER} skill feat. "
        f"If you chose {_ARCANA}, you gain the {_ASSURANCE} skill feat.",
        f"If you selected Nature, you gain the {_FORAGER} skill feat. "
        f"If you choose {_ARCANA}, you gain the {_ASSURANCE} skill feat.",
    ],
)
def test_feats_that_follow_the_chosen_skill(text):
    (feat,) = _training("Acolyte", text)["feats"]
    choices = [(choice["name"], choice["skill"]) for choice in feat["choices"]]
    assert choices == [("Forager", "Nature"), ("Assurance", "Arcana")]


def test_a_chosen_skills_feat_after_a_plain_feat_with_its_own_note():
    text = (
        f"You gain the {_FORAGER} skill feat. "
        f"If you choose Nature, you gain the {_ASSURANCE} skill feat (swamps)."
    )
    feats = _training("Acolyte", text)["feats"]
    assert _brief(feats) == [(["Forager"], None), (["Assurance"], None)]
    assert feats[1]["choices"][0]["note"] == "swamps"


@pytest.mark.parametrize(
    "text, skills",
    [
        (
            f"You're trained in the {_ARCANA} skill and an additional skill the GM picks.",
            [(["Arcana"], None), ([], "an additional skill the GM picks")],
        ),
        (
            f"You're trained in any one skill of your choice and any one {_LORE} skill of your choice.",
            [([], "any one skill of your choice"), (["Lore"], "of your choice")],
        ),
        (
            f"You're trained in your deity's associated skill. You gain a {_LORE} skill with a topic.",
            [([], "your deity's associated skill"), (["Lore"], "with a topic")],
        ),
        (
            f"You're trained in the {_ARCANA} skill and your choice of a specific religion {_LORE} "
            "skill (such as Iomedae Lore).",
            [
                (["Arcana"], None),
                (["Lore"], "a specific religion Lore skill (such as Iomedae Lore)"),
            ],
        ),
        (
            f"You're trained in either {_ARCANA} or {_NATURE}, depending on your trait, and the "
            f"{_LEGAL} skill.",
            [(["Arcana", "Nature"], "depending on your trait"), (["Legal Lore"], None)],
        ),
        (
            f"You're trained in the {_ARCANA} skill and one of the following {_LORE} skills, as fits "
            f"you: {_LEGAL}, Tea Lore, or {_link(3, 'MonsterFamilies', 'Demon')} Lore.",
            [(["Arcana"], None), (["Legal Lore", "Tea Lore", "Demon Lore"], "as fits you")],
        ),
        (
            f"You are trained in the {_ARCANA} skill and one of the following lore skills: {_LEGAL} or "
            "Tea Lore.",
            [(["Arcana"], None), (["Legal Lore", "Tea Lore"], None)],
        ),
        (
            f"You're trained in one skill you like, and the {_LEGAL} skill.",
            [([], "one skill you like"), (["Legal Lore"], None)],
        ),
        (
            f"You are trained in the corresponding {_LORE} skill: {_LEGAL} or Tea Lore.",
            [(["Legal Lore", "Tea Lore"], None)],
        ),
        (
            f"Decide with the GM; you're trained in a {_LORE} skill related to that event.",
            [(["Lore"], "related to that event")],
        ),
    ],
)
def test_open_and_listed_skills(text, skills):
    assert _train(text) == (skills, [])


@pytest.mark.parametrize(
    "text, names, count",
    [
        (f"You're trained in four of the following: {_LEGAL}, {_ACADEMIA}, or Tea Lore.", 3, 4),
        (f"You become trained in two {_LORE} skills, which you and your GM choose.", 1, 2),
        (f"You are trained in three {_LORE} skills of your choice.", 1, 3),
        (f"You are trained in a {_LORE} skill of your choice.", 1, None),
    ],
)
def test_several_skills_from_one_choice(text, names, count):
    (skill,) = _training("Acolyte", text)["skills"]
    assert (len(skill["choices"]), skill["count"]) == (names, count)


def test_a_lores_topic_is_not_linked_as_a_skill():
    text = (
        f"You're trained in one of the following: {_link(3, 'Deities', 'Abadar')} Lore or {_LEGAL}."
    )
    (skill,) = _training("Acolyte", text)["skills"]
    abadar, legal = skill["choices"]
    assert (abadar["name"], abadar["link"]) == ("Abadar Lore", None)
    assert legal["link"]["game-obj"] == "Skills"


@pytest.mark.parametrize(
    "text, feats",
    [
        (
            f"You gain the {_FORAGER} feat and the {_ASSURANCE} feat for {_LEGAL}.",
            [(["Forager"], None), (["Assurance"], "for Legal Lore")],
        ),
        (
            f"You gain the {_FORAGER} and {_ASSURANCE} skill feats.",
            [(["Forager"], None), (["Assurance"], None)],
        ),
        (f"You gain dark sight, and the {_FORAGER} skill feat.", [(["Forager"], None)]),
        (f"You gain the {_FORAGER} (underbrush) skill feat.", [(["Forager"], "underbrush")]),
        (f"You gain the {_FORAGER} skill feat and can influence nobles.", [(["Forager"], None)]),
        (f"You gain the {_FORAGER} skill feat, can see far.", [(["Forager"], None)]),
        (f"You gain the {_FORAGER} skill feat and have studied.", [(["Forager"], None)]),
        (f"You gain the {_FORAGER} skill feat, and your ally is happy.", [(["Forager"], None)]),
        (f"You gain the {_FORAGER} skill feat, and a +1 bonus to saves.", [(["Forager"], None)]),
        (
            f"You gain the {_FORAGER} skill feat, and gain the following action.",
            [(["Forager"], None)],
        ),
        (
            f"You take a penalty, but gain the {_FORAGER} human ancestry feat, even if you are an elf.",
            [(["Forager"], "even if you are an elf")],
        ),
        (
            f"You gain one skill feat of your choice between the {_FORAGER} or {_ASSURANCE} skill feat.",
            [(["Forager", "Assurance"], None)],
        ),
        (
            f"You gain {_FORAGER} and gain one Athletics skill feat of your choice.",
            [(["Forager"], None), ([], "one Athletics skill feat of your choice")],
        ),
        (
            f"You gain the {_FORAGER} skill feat. If you later gain the {_ASSURANCE} skill feat you "
            f"know nobles. You can gain the {_ASSURANCE} skill feat later.",
            [(["Forager"], None)],
        ),
    ],
)
def test_feats_in_longer_sentences(text, feats):
    assert _train(text) == ([], feats)


@pytest.mark.parametrize(
    "text",
    [
        f"You gain the {_FORAGER} skill feat and are trained in the {_ARCANA} skill.",
        f"You gain the {_FORAGER} skill feat, are trained in the {_ARCANA} skill, and gain the "
        "following free action.",
        f"You're trained in {_ARCANA}, and you gain {_FORAGER}.",
    ],
)
def test_a_feat_and_a_skill_in_one_sentence(text):
    assert _train(text) == ([(["Arcana"], None)], [(["Forager"], None)])


def test_a_choice_of_feats_where_only_the_second_has_a_note():
    text = f"You gain the {_FORAGER} skill feat or the {_ASSURANCE} skill feat for {_ARCANA}."
    (feat,) = _training("Acolyte", text)["feats"]
    choices = [(choice["name"], choice.get("note")) for choice in feat["choices"]]
    assert choices == [("Forager", None), ("Assurance", "for Arcana")]


@pytest.mark.parametrize("condition", ["For the former", "So long as you are alone"])
def test_a_condition_covers_everything_its_sentence_grants(condition):
    training = _training(
        "Acolyte",
        f"{condition}, you're trained in the {_ARCANA} skill, and you gain the {_FORAGER} skill feat. "
        f"You gain the {_ASSURANCE} skill feat.",
    )
    entries = training["skills"] + training["feats"]
    assert [entry["condition"] for entry in entries] == [condition, condition, None]


@pytest.mark.parametrize(
    "text",
    [
        f"You're trained in the {_ARCANA} skill, {_NATURE}.x",
        f"You gain training in the {_ARCANA} skill.",
        f"You gain a skill feat: {_FORAGER} if you ask or {_ASSURANCE} if you chose Arcana.",
        f"You're trained in a {_LORE} skill for your town You gain the {_FORAGER} skill feat.",
        f"Your {_FORAGER} is good.",
        "You gain the Toughness general feat.",
        "You pick two general feats.",
        "You pick a general feat.",
        "You gain the Tea Lore skill.",
        f"You gain a {_ARCANA} skill chosen from your heritage.",
        f"You also gain {_LEGAL}.",
        "You gain a skill feat of your choice.",
        f"You're trained in the {_ARCANA} skill, and the {_LEGAL} skill you picked.",
        f"You can gain fame and you're trained in the {_ARCANA} skill",
        f"You're trained in the {_ARCANA} skill, the {_NATURE} skill, and the {_LEGAL} or {_ACADEMIA} skill.",
        f"You can gain fame, and you gain the {_FORAGER} feat you like best.",
        f"You're trained in the {_ARCANA} skill. You gain the Toughness general feat.",
    ],
)
def test_training_of_unknown_wording_fails(text):
    with pytest.raises(AssertionError, match="Acolyte: unread training"):
        _training("Acolyte", text)


def test_a_condition_covers_a_grant_after_something_else():
    training = _training("Acolyte", f"If you win, you know nobles, and you gain {_FORAGER}.")
    assert training["feats"][0]["condition"] == "If you win"


@pytest.mark.parametrize(
    "words", ["you can see", "you know and have seen", "you hunt and gain from"]
)
def test_a_note_is_not_cut_where_a_joined_grant_could_start(words):
    text = f"You're trained in a {_LORE} skill for a creature {words}."
    assert _train(text) == ([(["Lore"], f"for a creature {words}")], [])


def test_a_condition_on_a_feat_alone():
    (feat,) = _training("Acolyte", f"If you win, you gain the {_FORAGER} feat.")["feats"]
    assert feat["condition"] == "If you win"


def test_a_bonus_to_lore_checks_is_not_training():
    assert _training("Acolyte", f"You gain a +1 bonus to {_LEGAL} checks.") is None


def test_a_feat_named_with_an_or_is_one_choice():
    text = f"You gain the {_link(5, 'Feats', 'Liberty or Death')} feat."
    assert _train(text) == ([], [(["Liberty or Death"], None)])


def test_the_default_mark_in_text_with_no_links_fails():
    with pytest.raises(AssertionError, match=r"already has a \*"):
        mask_links(BeautifulSoup("5* rating", "html.parser"))


def test_a_choice_after_a_comma_stays_in_its_sentence():
    text = f"You're trained in the {_ARCANA} skill, and your choice of {_LEGAL} or {_ACADEMIA}."
    assert _train(text) == ([(["Arcana"], None), (["Legal Lore", "Academia Lore"], None)], [])


@pytest.mark.parametrize(
    "text, message",
    [
        (f"You're trained in the {_FORAGER} skill.", "Forager is no skill"),
        (f"If you chose Nature, you gain the {_ARCANA} skill feat.", "Arcana is no feat"),
        (f"You gain a skill feat: {_ARCANA} if you chose Nature.", "Arcana is no feat"),
    ],
)
def test_a_choice_that_links_to_something_else_fails(text, message):
    with pytest.raises(AssertionError, match=message):
        _training("Acolyte", text)


def test_a_mark_already_in_the_text_fails():
    with pytest.raises(AssertionError, match="already has a {1}"):
        _training("Acolyte", f"You gain {_FORAGER} or {_ASSURANCE}. See {{1}}.")


def test_a_chosen_feat_after_an_open_one_is_an_entry_of_its_own():
    text = f"You gain one Lore skill feat you qualify for. If you chose Arcana, you gain the {_ASSURANCE} skill feat."
    assert _train(text)[1] == [([], "one Lore skill feat you qualify for"), (["Assurance"], None)]


def test_a_gain_that_links_to_no_feat_is_not_a_feat():
    assert _training("Acolyte", f"You gain {_link(3, 'Spells', 'light')}.") is None


def test_text_that_grants_no_training():
    _, background = _parse("You can breathe underwater.")
    assert "training" not in background["benefits"]


_FIELDS = "<b>Frequency</b> once per day; <b>Trigger</b> You fail; <b>Effect</b> You succeed."


def test_abilities():
    _, background = _parse(
        f"{_TRAINED}<br/><br/><b>Bend Fate</b> {_FREE_ACTION} ({_FORTUNE}) {_FIELDS}"
        "<br/><br/>For a day, you must not fail.<br/><br/>"
        "<b>Host Spirit</b> <b>Requirements</b> You see a spirit; <b>Effect</b> It helps."
    )
    fate, spirit = background["abilities"]
    assert (fate["name"], fate["action_type"]["name"]) == ("Bend Fate", "Free Action")
    assert [trait["name"] for trait in fate["traits"]] == ["fortune"]
    assert (fate["frequency"], fate["trigger"]) == ("once per day", "You fail")
    assert fate["effect"] == "You succeed.<br/><br/>For a day, you must not fail."
    assert (spirit["name"], spirit["requirement"]) == ("Host Spirit", "You see a spirit")
    assert spirit["effect"] == "It helps."
    assert background["benefits"]["text"].endswith("skill feat.")
    assert background["options"] == []


def test_an_ability_with_only_an_effect():
    _, background = _parse(f"<b>Bend Fate</b> {_FREE_ACTION} <b>Effect</b> You succeed.")
    assert [ability["effect"] for ability in background["abilities"]] == ["You succeed."]


def test_the_separator_after_the_traits_is_dropped():
    _, background = _parse(f"<br/><b>Bend Fate</b> {_FREE_ACTION} ({_FORTUNE}); {_FIELDS}")
    assert "text" not in background["abilities"][0]


@pytest.mark.parametrize("stray", [".", ";;"])
def test_stray_punctuation_in_an_ability_fails(stray):
    with pytest.raises(AssertionError, match="stray '[.;]'"):
        _parse(f"<br/><b>Bend Fate</b> {_FREE_ACTION} ({_FORTUNE}){stray} {_FIELDS}")


def _called(fields="<b>Trigger</b> You fail"):
    action = _link(2936, "Actions", "Name Drop")
    return (
        f'<div class="calledAction"><h3 class="title">{action} {_FREE_ACTION}</h3>'
        f'<span class="trait">{_FORTUNE}</span><br/>{_SOURCE}{fields}'
        f"<hr/>Roll {_ARCANA} again.<br/><b>Success</b> You {_NATURE}.</div>"
    )


def test_a_called_action():
    _, background = _parse(_TRAINED + _called(f"<b>Trigger</b> You fail {_LEGAL}"))
    (action,) = background["abilities"]
    assert (action["name"], action["link"]["aonid"]) == ("Name Drop", 2936)
    assert action["action_type"]["name"] == "Free Action"
    assert [trait["name"] for trait in action["traits"]] == ["fortune"]
    assert action["sources"][0]["name"] == "Core Rulebook"
    assert (action["trigger"], action["text"]) == ("You fail Legal Lore", "Roll Arcana again.")
    assert action["success"] == "You Nature."
    assert {link["name"] for link in action["links"]} == {"Legal Lore", "Arcana", "Nature"}
    assert "traits" not in background


@pytest.mark.parametrize("fields", ["Loose text.", "<b>Success</b> You live."])
def test_a_called_action_that_prints_a_value_twice_fails(fields):
    with pytest.raises(AssertionError, match="Name Drop: two values"):
        _parse(_TRAINED + _called(fields))


@pytest.mark.parametrize(
    "printed, changed, message",
    [
        ("<hr/>", "<br/>", "no rule"),
        ("</h3>", " Extra</h3>", "heading"),
        ('class="action"', 'class="acton"', "heading"),
    ],
)
def test_a_malformed_called_action_fails(printed, changed, message):
    with pytest.raises(AssertionError, match=f"Name Drop: {message}"):
        _parse(_TRAINED + _called().replace(printed, changed))


def test_a_called_action_without_a_source_fails():
    with pytest.raises(AssertionError, match="Name Drop has no source"):
        _parse(_TRAINED + _called().replace(_SOURCE, ""))


def test_options_in_a_list():
    _, background = _parse(
        f"{_TRAINED} Pick one. <ul><li><b>Keen</b> You {_ARCANA}.</li><li><b>Tough</b> You<br/>live.</li></ul>"
    )
    options = [(option["name"], option["text"]) for option in background["options"]]
    assert options == [("Keen", "You Arcana."), ("Tough", "You<br/>live.")]
    assert background["options"][0]["links"][0]["name"] == "Arcana"
    assert background["benefits"]["text"].endswith("Pick one.")


def test_options_on_their_own_lines():
    _, background = _parse(
        f"{_TRAINED} Pick one:<br/><b>Air</b> gust<br/><b>The Ox (Strength):</b> haul; at will<br/>"
        "<b>Fire</b>: burn<br/><br/>You can cast it."
    )
    options = [(option["name"], option["text"]) for option in background["options"]]
    assert options == [("Air", "gust"), ("The Ox (Strength)", "haul; at will"), ("Fire", "burn")]
    assert background["benefits"]["text"].endswith("Pick one:<br/><br/>You can cast it.")


@pytest.mark.parametrize(
    "benefits, message",
    [
        ("Then <b>Note</b> beware.", "unknown label in the text: Note"),
        ("Then<br/>see <b>Note</b> beware.", "unknown label in the text: Note"),
        ("Then<br/><b>Note</b><br/>beware.", "item with no text: Note"),
        ("Then<br/><b>Note</b> Your <b>Strength</b> grows.", "option before Strength is cut short"),
        ("Then<br/><b>Note</b>: <br/>beware.", "item with no text: Note"),
        ("<ul><li>Also <b>Note</b> beware.</li></ul>", "beside the item Note"),
    ],
)
def test_unexpected_labels_fail(benefits, message):
    with pytest.raises(AssertionError, match=message):
        _parse(benefits)


def test_a_list_keeps_the_items_without_labels():
    keen = f"<li><b>Keen</b> {_TRAINED}</li>"
    _, background = _parse(f"Pick:<ul>{keen}<li><b>Odd</b> You see.</li><li>This</li></ul>")
    assert background["benefits"]["text"] == "Pick:<ul><li>This</li></ul>"
    keen, odd = background["options"]
    assert _brief(keen["training"]["skills"]) == [(["Arcana"], None), (["Academia Lore"], None)]
    assert odd["training"] is None


def test_a_lone_option_fails():
    with pytest.raises(AssertionError, match="mistyped label.*Acess"):
        _parse("Pick:<br/><b>Acess</b> Guild members<br/>")


def test_two_sections_fail():
    with pytest.raises(AssertionError, match="Expected one section, got 2"):
        restructure_background_pass([{}, {}])


def test_closing_fields():
    _, background = _parse(
        f"{_TRAINED}<br/><b>Connection:</b> Ria, a {_link(1, 'Monsters', 'gnome')}<br/>"
        "<b>Reputation Points:</b> +1<br/><b>Special</b> You can swim."
    )
    assert background["connection"] == "Ria, a gnome"
    assert background["reputation_points"] == "+1"
    assert background["special"] == "You can swim."
    assert background["links"][0]["name"] == "gnome"
    assert background["benefits"]["text"].endswith("skill feat.")


@pytest.mark.parametrize(
    "benefits, message",
    [
        ("<b>Special</b> One.<br/><b>Special</b> Two.", "printed 2 times"),
        ("<b>Special</b><br/>One.", "has no value"),
    ],
)
def test_malformed_closing_fields_fail(benefits, message):
    with pytest.raises(AssertionError, match=message):
        _parse(benefits)


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Legacy - Age of Ashes", {"name": "Legacy", "value": "Age of Ashes"}),
        ("Rare", {"name": "Rare"}),
    ],
)
def test_trait_values(name, expected):
    trait = {"name": name}
    assert not _split_trait_value(trait, None, None)
    assert trait == expected


def _parse_page(tmp_path, monkeypatch, *, extra="", traits=True, skip_schema=False):
    """Run every pass on a whole page. traits: whether the database knows the traits."""

    def add_traits(struct, pre_process):
        """The database replaces each trait's link with the trait's own record."""
        if not traits:
            return
        background = struct["background"]
        for trait in background["traits"] + background["abilities"][0]["traits"]:
            pre_process(trait, None, None)
            for key in ("link", "links", "subtype"):
                trait.pop(key, None)
            trait.update({"type": "trait", "game-obj": "Traits", "game-id": "1"})
            trait.update({"sources": [struct["sources"][0]], "edition": "legacy"})
            trait["license"] = {"name": "OGL", "sections": [{"name": "Trait book"}]}

    def confirm_edition(struct):
        struct["edition"] += " (confirmed)" if skip_schema else ""

    monkeypatch.setattr(background_module, "set_edition_from_db_pass", confirm_edition)
    monkeypatch.setattr(background_module, "trait_db_pass", add_traits)
    monkeypatch.setattr("pfsrd2.license.book_is_orc", lambda _sources: False)
    monkeypatch.setattr(
        "pfsrd2.license.get_ogl_license",
        lambda sources, _: {"name": "OGL", "sections": [{"name": s["name"]} for s in sources]},
    )
    benefits = (
        f"You're trained in your choice of either the {_ARCANA} or <u>{_NATURE}</u> skill, as well "
        f"as a {_LORE} skill for your town. You gain a skill feat: {_FORAGER} if you chose Arcana "
        f"or {_ASSURANCE} if you chose Nature. If you have the Flirt persona trait, you also "
        f"become trained in the {_LEGAL} skill.<br/><b>Air</b>: gust<br/>"
        f"<b>Earth</b>: You're trained in two {_LORE} skills and an additional skill you like.<br/>"
        f"<b>Connection:</b> Ria<br/><br/><b>Bend Fate</b> {_FREE_ACTION} ({_FORTUNE}) {_FIELDS}{extra}"
    )
    legacy = f'<span class="traitrare">{_link(270, "Traits", "Legacy - Age of Ashes")}</span><br/>'
    body = (
        f'<h3 class="title">Legacy Content</h3>{legacy}{_SOURCE}<u><a href="PFS.aspx"><b><i>PFS Note'
        f"</i></b></a></u> Only once.<br/><br/><b>Region</b> High Seas<br/>You <i>studied</i>.<br/><br/>"
        f"{_BOOSTS}<br/><br/>{benefits}"
    )
    body = re.sub(r'aonid="(\d+)" game-obj="(\w+)"', r'href="\2.aspx?ID=\1"', body)
    page = tmp_path / "Backgrounds.aspx.ID_1.html"
    page.write_text(
        '<html><body><div id="main"><a href="Backgrounds.aspx">Backgrounds</a><hr>'
        '<div class="siderbarlook">There is a Remastered version '
        '<a href="Backgrounds.aspx?ID=101&NoRedirect=1">here</a>.</div>\n'
        '<h1 class="title"><a href="PFS.aspx"><span style="float:left;">'
        '<img alt="PFS Limited"></span></a><a href="Backgrounds.aspx?ID=1">Acolyte</a>'
        f'<span style="margin-left:auto; margin-right:0">Background</span></h1>{body}</div></body></html>'
    )
    return background_module._background_struct(str(page), SimpleNamespace(skip_schema=skip_schema))


def test_the_pipeline_output_validates(tmp_path, monkeypatch):
    struct = _parse_page(tmp_path, monkeypatch)
    background = struct["background"]
    assert (struct["name"], struct["edition"], struct["schema_version"]) == (
        "Acolyte",
        "legacy",
        1.0,
    )
    assert (struct["game-obj"], struct["aonid"]) == ("Backgrounds", 1)
    assert struct["game-id"]
    assert struct["alternate_link"]["aonid"] == 101
    assert (struct["pfs"]["availability"], struct["pfs"]["note"]) == ("Limited", "Only once.")
    assert struct["license"]["sections"][-1]["name"] == "Trait book"
    assert [trait["value"] for trait in background["traits"]] == ["Age of Ashes"]
    assert background["text"] == "You *studied*."
    assert "either the Arcana or Nature skill" in background["benefits"]["text"]
    assert "access" not in background
    air, earth = background["options"]
    assert "training" not in air
    lore, other = earth["training"]["skills"]
    assert (lore["count"], other["note"]) == (2, "an additional skill you like")
    assert "choices" not in other
    feat = background["benefits"]["training"]["feats"][0]
    assert [choice["skill"] for choice in feat["choices"]] == ["Arcana", "Nature"]


def test_a_label_left_anywhere_in_a_page_fails(tmp_path, monkeypatch):
    with pytest.raises(AssertionError, match="Note"):
        _parse_page(tmp_path, monkeypatch, extra=" <b>Note</b> Beware.")


def test_parse_background_returns_the_struct(monkeypatch):
    options = SimpleNamespace(skip_schema=False, stdout=False, dryrun=True)
    monkeypatch.setattr(background_module, "_background_struct", lambda *_: {"name": "Acolyte"})
    monkeypatch.setattr(
        background_module, "parse_and_write", lambda name, opts, fxn: fxn(name, opts)
    )
    assert parse_background("Backgrounds.aspx.ID_1.html", options) == {"name": "Acolyte"}


def test_the_schema_rejects_an_unknown_trait_unless_skipped(tmp_path, monkeypatch):
    with pytest.raises(ValidationError):
        _parse_page(tmp_path, monkeypatch, traits=False)
    struct = _parse_page(tmp_path, monkeypatch, traits=False, skip_schema=True)
    assert "schema_version" not in struct
    assert struct["edition"] == "legacy (confirmed)"
