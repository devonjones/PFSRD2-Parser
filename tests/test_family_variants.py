"""The chimera's heads and the sinspawn's sins as picks (PFSRD2-Parser-plug, -x8pk)."""

import copy
import json

import pytest
from bs4 import BeautifulSoup

from pfsrd2 import family_variants, printed_strikes
from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.corpus_markdown import add_map
from pfsrd2.creature_options import CHIMERA_HEADS
from pfsrd2.family_effects import OFFENSE
from pfsrd2.family_variants import family_variants_pass
from pfsrd2.monster_family import _extract_section_abilities
from pfsrd2.printed_strikes import creature_trait_value, take_strikes
from universal import universal

_AUTOMATIC = "$.defense.automatic_abilities"
_INTERACTION = "$.interaction_abilities"
_SKILLS = "$.statistics.skills"
_THREE_HEADED = f"{_AUTOMATIC}[?(@.name=='Three Headed')] != null"
_ONE = '<span class="action" title="Single Action">[one-action]</span>'


def _traits(*names):
    return ", ".join(f'<a game-obj="Traits" aonid="1">{n}</a>' for n in names)


def _strike(kind, weapon, bonus, traits, damage):
    listed = f" ({_traits(*traits)})" if traits else ""
    return f"<b>{kind}</b> {_ONE} {weapon} +{bonus}{listed}, <b>Damage</b> {damage}"


# Howl of the Wild p. 132-133: head -> (its Strike, [(ability, its text)])
_HEADS = {
    "Ankhrav Head": (
        ("Ranged", "acid spit", 20, ["range increment 30 feet"], "2d10+9 acid"),
        [("Spray Acid", "The chimera spews acid.")],
    ),
    "Hippogriff Head": (
        ("Melee", "hippogriff beak", 22, ["fatal d10"], "2d6+9 piercing"),
        [("Rend", "hippogriff beak")],
    ),
    "Rotting Animal Head": (
        ("Ranged", "virulent spit", 18, ["poison"], "3d8+4 poison plus chimeric rot"),
        [("Chimeric Rot", "When the chimera hits a creature with virulent spit.")],
    ),
    "Snake Head": (
        ("Melee", "snake fangs", 20, ["agile", "reach 10 feet"], "2d8+7 piercing plus Grab"),
        [("Constrict", "2d8 bludgeoning, DC 24")],
    ),
    "Snapping Turtle Head": (
        ("Melee", "snapping jaws", 20, [], "2d10+9 piercing"),
        [("Deep Breath", "The chimera can hold its breath for 1 hour.")],
    ),
    "Wolf Head": (
        ("Melee", "wolf jaws", 20, [], "2d8+9 piercing plus Knockdown"),
        [("Leader of the Pack", "The chimera's wolf jaws attacks deal 1d6 extra damage.")],
    ),
}
_INTRO = (
    "The chimera heads presented below can replace one or more of the heads in the chimera stat "
    "block presented in <i>Monster Core</i>. To do so, use the Strike entry listed in the "
    "replacement head instead of the one in the original stat block; if you replace the dragon "
    "head, you must remove the creature's Dragon Breath ability."
)

# Bestiary p. 296, Monster Core p. 310: sin -> (skill, its bonus, the Strike's weapon, traits, damage)
_SINS = {
    "Envyspawn": ("Deception", 7, "halberd", ["reach 10 feet", "versatile S"], "1d10+4 piercing"),
    "Gluttonyspawn": ("Survival", 10, "scythe", ["deadly d10", "trip"], "1d10+4 slashing"),
    "Greedspawn": (
        "Thievery",
        9,
        "glaive",
        ["deadly d8", "forceful", "reach 10 feet"],
        "1d8+4 slashing",
    ),
    "Lustspawn": ("Diplomacy", 7, "guisarme", ["reach 10 feet", "trip"], "1d10+4 slashing"),
    "Pridespawn": ("Intimidation", 7, "maul", ["shove"], "1d12+4 bludgeoning"),
    "Slothspawn": ("Society", 6, "longspear", ["reach 10 feet"], "1d8+4 piercing"),
    "Wrathspawn": ("Athletics", 12, "ranseur", ["disarm", "reach 10 feet"], "1d10+4 piercing"),
}
_EACH_SIN = "Each sin grants the sinspawn benefits."
_CONDITIONS = {"Gluttonyspawn": ("drained 1", "stupefied 2")}
_BITTEN = "Creatures that critically fail their saves are {} by an {}."


@pytest.fixture(autouse=True)
def no_trait_db(monkeypatch):
    def split_values(struct, pre_process):
        assert struct["edition"] == "remastered"

        def fill(trait, parent):
            pre_process(trait, parent, None)
            trait["license"] = {"sections": [{"name": "Trait"}]}

        universal.walk(struct, universal.test_key_is_value("subtype", "trait"), fill)

    monkeypatch.setattr(family_variants, "trait_db_pass", split_values)


def _family(aonid, name, text, sections, parent=""):
    """A family page as the parser holds it when the pass runs.

    One section, with the text of parent, holds the others. The real chimera page has two such sections.
    """
    struct = {"aonid": aonid, "name": name, "edition": "remastered", "text": text}
    struct["license"] = {"sections": [{"name": "Family"}]}
    inner = [{"name": n, "text": t, "sections": []} for n, t in sections.items()]
    struct["sections"] = [{"name": f"{name} Variants", "text": parent, "sections": inner}]
    _extract_section_abilities(struct)
    universal.link_pass(struct)
    subtypes = [{"name": n, "changes": [{"text": n, "effects": [_ability(n)]}]} for n in sections]
    struct["monster_family"] = {"subtypes": subtypes}
    return struct


def _ability(name):
    """The parser's own effect for a section: every ability is automatic."""
    items = [{"name": f"{name}'s"}]
    return {"operation": "add_items", "target": CATEGORY_TARGETS["automatic"], "items": items}


def _inner(struct):
    return struct["sections"][0]["sections"]


def _chimera_page():
    sections = {
        head: "<br/>".join([_strike(*strike), *(f"<b>{n}</b> {t}" for n, t in abilities)])
        for head, (strike, abilities) in _HEADS.items()
    }
    for head, weapon, abilities in CHIMERA_HEADS:
        printed = [f"<b>{name}</b> The greater chimera has it." for name, _ in abilities]
        strike = _strike("Melee", weapon, 27, [], "3d8+8 void")
        sections[head] = "<br/>".join([strike, *printed])
    return _family(489, "Chimera", _INTRO, sections)


def _conditions(sin):
    return _CONDITIONS.get(sin, ("clumsy 1", "enfeebled 1"))


def _sinspawn_page(aonid):
    def link(kind, name):
        """Only Monster Core's page has links."""
        return name if aonid == 91 else f'<a game-obj="{kind}" aonid="9">{name}</a>'

    def weak(sin):
        return " and ".join(link("Conditions", c) for c in _conditions(sin))

    sections = {
        # The Bestiary's headings are in capitals
        (sin.upper() if aonid == 91 else sin): (
            f"An {sin.lower()} has {link('Skills', skill)} +{bonus} and carries one. "
            + _strike("Melee", weapon, 10, traits, damage)
            + f"<br/><b>Sinful Bite</b> {_BITTEN.format(weak(sin), sin)}"
        )
        for sin, (skill, bonus, weapon, traits, damage) in _SINS.items()
    }
    return _family(aonid, "Sinspawn", "Sinspawn are born of sin.", sections, _EACH_SIN)


def _parsed(struct):
    family_variants_pass(struct)
    return struct


def _selects(struct):
    return [e for c in struct["monster_family"]["changes"] for e in c["effects"]]


def _options(select):
    return {o["name"]: o["effects"] for o in select["selection"]["options"]}


def _strike_line(item):
    """An added Strike, as print gives it."""
    assert (item["type"], item["subtype"]) == ("stat_block_section", "offensive_action")
    assert item["offensive_action_type"] == "attack"
    attack = item["attack"]
    assert attack["attack_type"] == item["name"].lower()
    traits = [" ".join(filter(None, (t["name"], t.get("value")))) for t in attack.get("traits", [])]
    damage = " plus ".join(
        d.get("effect") or f"{d['formula']} {d['damage_type']}" for d in attack["damage"]
    )
    return (item["name"], attack["weapon"], attack["bonus"]["bonuses"][0], traits, damage)


def test_each_new_head_brings_its_strike_and_abilities_as_printed():
    heads, _ = _selects(_parsed(_chimera_page()))
    options = _options(heads)
    assert list(options) == list(_HEADS)
    for head, (strike, abilities) in _HEADS.items():
        add_strike, *others = options[head]
        assert (add_strike["operation"], add_strike["target"]) == ("add_item", OFFENSE)
        assert _strike_line(add_strike["item"]) == strike
        assert [
            (e["item"]["name"], e["item"].get("ability", e["item"])["text"]) for e in others
        ] == (abilities)


def test_an_agile_head_has_the_agile_attack_penalty():
    options = _options(_selects(_parsed(_chimera_page()))[0])
    assert options["Snake Head"][0]["item"]["attack"]["bonus"]["bonuses"] == [20, 16, 12]
    assert options["Wolf Head"][0]["item"]["attack"]["bonus"]["bonuses"] == [20, 15, 10]


def test_a_strikes_traits_are_split_into_name_and_value():
    options = _options(_selects(_parsed(_chimera_page()))[0])
    traits = options["Snake Head"][0]["item"]["attack"]["traits"]
    assert [(t["name"], t.get("value")) for t in traits] == [("agile", None), ("reach", "10 feet")]


def test_deep_breath_is_an_interaction_ability_and_the_others_are_offensive():
    struct = _chimera_page()
    for section in _inner(struct):
        for ability in section["abilities"]:
            ability["ability_category"] = "reactive"
    options = _options(_selects(_parsed(struct))[0])
    targets = {e["item"]["name"]: e["target"] for o in options.values() for e in o[1:]}
    assert targets.pop("Deep Breath") == _INTERACTION
    assert set(targets.values()) == {OFFENSE}
    # Whatever the page's own guess was, an ability's category is that of its list
    for subtype in struct["monster_family"]["subtypes"]:
        for effect in subtype["changes"][0]["effects"]:
            if effect["operation"] == "add_items":
                assert effect["target"] == CATEGORY_TARGETS[effect["item"]["ability_category"]]


def test_a_replaced_head_loses_its_own_strike_and_the_dragon_its_breath():
    _, replaced = _selects(_parsed(_chimera_page()))
    options = _options(replaced)
    assert list(options) == ["Dragon Head", "Lion Head", "Goat Head"]
    weapons = {"Dragon Head": "dragon jaws", "Lion Head": "lion jaws", "Goat Head": "goat horns"}
    for head, (rename, *others, remove) in options.items():
        assert rename["target"] == f"{OFFENSE}[?(@.attack.weapon=='{weapons[head]}')].name"
        assert (rename["operation"], remove["operation"]) == ("replace", "remove_item")
        assert remove["name"] == rename["value"] != "Melee"
        lost = ["Draconic Bite", "Dragon Breath", "Breath Weapon"] if head == "Dragon Head" else []
        assert [(e["operation"], e["name"]) for e in others] == [("remove_item", n) for n in lost]
        # Another head's breath stays: the ability goes only from a creature with this Strike
        strike = rename["target"].removesuffix(".name")
        for effect in others:
            has = f"{OFFENSE}[?(@.name=='{effect['name']}')] != null"
            assert effect["conditional"] == f"{strike} != null && {has}"


def test_each_pick_quotes_the_sentence_it_comes_from():
    struct = _parsed(_chimera_page())
    new, replaced = (c["text"] for c in struct["monster_family"]["changes"])
    assert new.startswith("The chimera heads presented below can replace one or more")
    # The whole sentence, its semicolon included
    assert replaced.startswith("To do so, use the Strike entry listed in the replacement head")
    assert replaced.endswith("you must remove the creature's Dragon Breath ability.")


def test_a_section_without_a_strike_is_left_alone():
    struct = _chimera_page()
    lore = {"name": "Lore", "text": "Chimeras are wild.", "sections": []}
    struct["sections"].append(copy.deepcopy(lore))
    assert _parsed(struct)["sections"][-1] == lore


def test_up_to_three_heads_and_none_by_default():
    for select in _selects(_parsed(_chimera_page())):
        assert (select["selection"]["min"], select["selection"]["max"]) == (0, 3)
        assert not any("default" in o for o in select["selection"]["options"])
        assert "head" in select["selection"]["description"]
        assert select["selection"]["same_count"] == "heads"


def test_the_limit_is_on_the_select_and_not_on_what_a_pick_does():
    """A pick outside its limit applies and is marked, so no effect may repeat the limit."""
    for select in _selects(_parsed(_chimera_page())):
        assert select["conditional"] == _THREE_HEADED
        effects = [e for o in _options(select).values() for e in o]
        assert not [e for e in effects if _THREE_HEADED in e.get("conditional", "")]


def test_the_subtypes_have_the_strike_and_the_statistics_of_a_greater_head():
    effects = _effects_of_subtypes(_parsed(_chimera_page()))
    assert list(effects) == [*_HEADS, *(head for head, _, _ in CHIMERA_HEADS)]
    for head, weapon, abilities in CHIMERA_HEADS:
        strike, *others = effects[head]
        assert strike["item"]["attack"]["weapon"] == weapon
        assert [(e["item"]["name"], e["target"]) for e in others[: len(abilities)]] == abilities
    resistance = effects["Phantasmal Beast Head"][-1]
    assert (resistance["item"]["name"], resistance["item"]["value"]) == ("all damage", 5)
    # Howl of the Wild p. 133
    assert [m["name"] for m in resistance["item"]["modifiers"]] == [
        "except force, spirit, and damage from Strikes with the ghost touch property rune"
    ]
    fly = "$.offense.speed.movement[?(@.movement_type=='fly')]"
    assert [(e["target"], e["value"]) for e in effects["Screeching Roc Head"][-2:]] == [
        (f"{fly}.value", 50),
        (f"{fly}.name", "fly 50 feet"),
    ]


@pytest.mark.parametrize("aonid, holds_sin", [(91, OFFENSE), (471, _INTERACTION)])
def test_each_sin_gives_its_skill_weapon_and_bite(aonid, holds_sin):
    (select,) = _selects(_parsed(_sinspawn_page(aonid)))
    assert (select["selection"]["min"], select["selection"]["max"]) == (0, 1)
    assert select["conditional"] == f"{holds_sin}[?(@.name=='Sin')] != null"
    options = _options(select)
    assert list(options) == list(_SINS)
    for sin, (skill, bonus, weapon, traits, damage) in _SINS.items():
        higher, new, strike, bite, *links, gear = options[sin]
        held = f"{_SKILLS}[?(@.name=='{skill}')]"
        assert (higher["target"], higher["operation"], higher["value"]) == (
            f"{held}.value",
            "replace",
            bonus,
        )
        assert new["conditional"] == f"{held} == null"
        assert (new["item"]["name"], new["item"]["value"]) == (skill, bonus)
        assert (new["item"]["type"], new["item"]["subtype"]) == ("stat_block_section", "skill")
        assert new["item"].get("link", {}).get("name") == (None if aonid == 91 else skill)
        assert _strike_line(strike["item"]) == ("Melee", weapon, 10, traits, damage)
        assert gear["target"] == "$.gear[?(@.name=='one weapon determined by its sin')].name"
        assert gear["value"] == weapon
        printed = [] if aonid == 91 else list(_conditions(sin))
        assert [link["item"]["name"] for link in links] == printed
        for link in links:
            assert link["target"] == f"{OFFENSE}[?(@.name=='Sinful Bite')].ability.links"
        assert [e for e in options[sin] if "conditional" in e] == [new]


@pytest.mark.parametrize(
    "aonid, printed",
    [
        (
            91,
            "Sickened 2 plus an additional penalty, determined by the sinspawn’s sin, while it "
            "remains sickened.",
        ),
        (
            471,
            "The creature is sickened 2 and takes an additional effect determined by the "
            "sinspawn's sin.",
        ),
    ],
)
def test_the_bite_keeps_its_printed_sentence_before_the_sins(aonid, printed):
    (select,) = _selects(_parsed(_sinspawn_page(aonid)))
    bite = _options(select)["Envyspawn"][3]
    assert bite["target"] == f"{OFFENSE}[?(@.name=='Sinful Bite')].ability.critical_failure"
    assert bite["value"] == f"{printed} {_BITTEN.format('clumsy 1 and enfeebled 1', 'Envyspawn')}"


def _effects_of_subtypes(struct):
    subtypes = struct["monster_family"]["subtypes"]
    return {s["name"]: s["changes"][0]["effects"] for s in subtypes}


def test_a_subtype_does_what_its_option_does():
    struct = _parsed(_sinspawn_page(91))
    options = _options(_selects(struct)[0])
    subtypes = _effects_of_subtypes(struct)
    assert {name.capitalize(): effects for name, effects in subtypes.items()} == options
    struct = _parsed(_chimera_page())
    options = _options(_selects(struct)[0])
    subtypes = _effects_of_subtypes(struct)
    assert {head: subtypes[head] for head in _HEADS} == options
    # Later passes edit an effect in place, so the two may not share one
    assert subtypes["Wolf Head"][0]["item"] is not options["Wolf Head"][0]["item"]


def test_the_familys_other_changes_stay_before_the_picks():
    struct = _sinspawn_page(471)
    other = {"text": "Printed.", "effects": []}
    struct["monster_family"]["changes"] = [other]
    first, pick = _parsed(struct)["monster_family"]["changes"]
    assert first == other and pick["text"] == _EACH_SIN


def test_no_strike_is_left_in_a_section():
    for struct in (_chimera_page(), _sinspawn_page(471)):
        assert [s for s in _inner(struct) if "_strikes" in s]
        _parsed(struct)
        assert not [s for s in _inner(struct) if "_strikes" in s]
        assert not [
            a for s in _inner(struct) for a in s.get("abilities", []) if a["name"] == "Melee"
        ]


def test_a_family_page_without_sections_is_left_alone():
    struct = {"aonid": 1, "name": "Aeon", "monster_family": {"subtypes": []}}
    assert _parsed(copy.deepcopy(struct)) == struct


def test_a_strike_on_another_familys_page_fails_loudly():
    page = {"Claws": _strike("Melee", "claw", 9, [], "1d6 slashing")}
    with pytest.raises(AssertionError, match="Strikes in"):
        _parsed(_family(52, "Ghoul", "", page))


def test_a_head_that_prints_another_strike_or_ability_fails_loudly():
    struct = _chimera_page()
    _inner(struct)[0]["abilities"][0]["name"] = "Acid Spray"
    with pytest.raises(AssertionError, match="Ankhrav Head"):
        _parsed(struct)
    struct = _chimera_page()
    abilities = _inner(struct)[0]["abilities"]
    abilities.append({**abilities[0], "name": "Burrowing Bite"})
    with pytest.raises(AssertionError, match="Ankhrav Head"):
        _parsed(struct)
    struct = _chimera_page()
    _inner(struct)[1]["_strikes"][0]["attack"]["weapon"] = "beak"
    with pytest.raises(AssertionError, match="Hippogriff Head"):
        _parsed(struct)


@pytest.mark.parametrize("page", [_chimera_page, lambda: _sinspawn_page(471)])
def test_a_section_with_two_strikes_fails_loudly(page):
    struct = page()
    _inner(struct)[0]["_strikes"] *= 2
    with pytest.raises(ValueError, match="too many values"):
        _parsed(struct)


def test_a_sin_with_two_skills_fails_loudly():
    struct = _sinspawn_page(91)
    _inner(struct)[0]["text"] += " An envyspawn has Stealth +7 and hides."
    with pytest.raises(ValueError, match="too many values"):
        _parsed(struct)


def test_creature_trait_value_splits_a_printed_value():
    trait = {"name": "reach 10 feet"}
    creature_trait_value(trait)
    assert trait == {"name": "reach", "value": "10 feet"}


def test_a_chimera_head_that_no_list_names_fails_loudly():
    struct = _chimera_page()
    owl = copy.deepcopy(_inner(struct)[0])
    _inner(struct).append({**owl, "name": "Owl Head"})
    with pytest.raises(AssertionError, match="Owl Head"):
        _parsed(struct)


def _without(name):
    def edit(struct):
        _inner(struct)[:] = [s for s in _inner(struct) if s["name"] != name]

    return edit


def _rename_bite(struct):
    _inner(struct)[0]["abilities"][0]["name"] = "Bite"


def _drop_subtype(struct):
    struct["monster_family"]["subtypes"].pop()


def _unlink_skills(struct):
    _inner(struct)[0]["links"] = []


def _unlink_bite(struct):
    _inner(struct)[0]["abilities"][0]["links"].pop()


def _give_spells(struct):
    spells = {"operation": "add_items", "target": OFFENSE, "items": [{"name": "Arcane Spells"}]}
    struct["monster_family"]["subtypes"][0]["changes"][0]["effects"].append(spells)


def _repeat_section(struct):
    _inner(struct).append(copy.deepcopy(_inner(struct)[0]))


def _drop_strikes(struct):
    for section in _inner(struct):
        section.pop("_strikes", None)


def _drop_intro(struct):
    struct["sections"][0]["text"] = ""


@pytest.mark.parametrize(
    "edit, message",
    [
        (_without("Envyspawn"), "Sinspawn: "),
        (_rename_bite, "Envyspawn: Bite"),
        (_drop_subtype, "Wrathspawn"),
        (_unlink_bite, "Envyspawn: Sinful Bite links"),
        (_give_spells, "Envyspawn: other effects"),
        (_drop_intro, "no longer says 'Each sin grants'"),
        (_repeat_section, "two sections have one name"),
        (_drop_strikes, "Strikes in"),
    ],
)
def test_a_changed_sinspawn_page_fails_loudly(edit, message):
    struct = _sinspawn_page(471)
    edit(struct)
    with pytest.raises(AssertionError, match=message):
        _parsed(struct)


def test_a_monster_core_skill_without_its_link_fails_loudly():
    struct = _sinspawn_page(471)
    _unlink_skills(struct)
    with pytest.raises(ValueError, match="not enough values"):
        _parsed(struct)


def test_the_traits_licenses_go_to_the_familys_license():
    for struct in (_parsed(_chimera_page()), _parsed(_sinspawn_page(91))):
        assert [s["name"] for s in struct.pop("license")["sections"]] == ["Family", "Trait"]
        assert '"license"' not in json.dumps(struct)


def test_the_descriptions_say_what_a_pick_cannot_do():
    new, _ = _selects(_parsed(_chimera_page()))
    (sin,) = _selects(_parsed(_sinspawn_page(91)))
    assert "takes the old one's place in Three-Headed Strike" in new["selection"]["description"]
    for select in (new, sin):
        assert "before Elite or Weak" in select["selection"]["description"]


def test_a_strikes_line_is_taken_out_and_the_abilities_after_it_stay():
    page = f"{_strike('Melee', 'claw', 9, [], '1d6 slashing')}<br/><b>Rend</b> claw"
    bs = BeautifulSoup(page, "html.parser")
    (strike,) = take_strikes(bs)
    assert strike["attack"]["weapon"] == "claw"
    assert bs.get_text() == "Rend claw"


def test_every_strike_of_a_section_is_taken():
    claw = _strike("Melee", "claw", 9, [], "1d6 slashing")
    spit = _strike("Ranged", "spit", 7, [], "1d6 acid")
    strikes = take_strikes(BeautifulSoup(f"{claw}<br/>{spit}", "html.parser"))
    assert [_strike_line(s)[:3] for s in strikes] == [("Melee", "claw", 9), ("Ranged", "spit", 7)]


def test_only_the_icon_after_the_strikes_label_is_spaced(monkeypatch):
    lines = []
    monkeypatch.setattr(
        printed_strikes, "add_map", lambda line: lines.append(line) or add_map(line)
    )
    page = f"<b>Melee</b>{_ONE}claw +9, <b>Damage</b>{_ONE}1d6 slashing"
    take_strikes(BeautifulSoup(page, "html.parser"))
    assert lines == [f"<b>Melee</b> {_ONE} claw +9, <b>Damage</b>{_ONE}1d6 slashing"]


@pytest.mark.parametrize("name", ["versatile", "reload", "precious", "attached", "modular"])
def test_creature_trait_value_splits_a_known_prefix(name):
    trait = {"name": f"{name} silver"}
    creature_trait_value(trait)
    assert trait == {"name": name, "value": "silver"}
