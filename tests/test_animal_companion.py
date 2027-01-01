"""Tests for pfsrd2/animal_companion.py (PFSRD2-Parser-remx). run takes the lines of a page to
replace, and returns the record it writes."""

import json
import re
from hashlib import md5
from pathlib import Path
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from jsonschema.exceptions import ValidationError

from pfsrd2 import animal_companion as module
from pfsrd2 import lore as lore_module
from pfsrd2.schema import validate_against_schema
from universal.universal import href_filter

# pfsrd2-web is beside the parser, which a worktree is inside of
_SITE = next(
    (
        parent / "pfsrd2-web" / "2e.aonprd.com"
        for parent in Path(__file__).resolve().parents
        if (parent / "pfsrd2-web").is_dir()
    ),
    None,
)
needs_site = pytest.mark.skipif(_SITE is None, reason="needs pfsrd2-web beside the parser")

_ICON = "<span class='action' title='Single Action'>[one-action]</span>"
_SOURCE = '<b>Source</b> <a href="Sources.aspx?ID=216"><i>Player Core pg. {page}</i></a>'
_BANNER = '<div class="siderbarlook">There is a Legacy version <a href="AnimalCompanions.aspx?ID=22&NoRedirect=1">here</a>.</div>'
_DARKVISION = '<a href="MonsterAbilities.aspx?ID=12">darkvision</a>'
_SCENT = '<a href="MonsterAbilities.aspx?ID=33">scent</a>'
_LINES = {
    "text": "It is a scorpion.",
    "Size": "Small",
    "Melee": f"{_ICON}  stinger, <b>Damage</b> 1d6 piercing plus poison (see Special)",
    "Str": "+3, <b>Dex</b> +3, <b>Con</b> +1, <b>Int</b> -4, <b>Wis</b> +1, <b>Cha</b> +0",
    "Hit Points": "6",
    "Skill": '<u><a href="Skills.aspx?ID=15">Stealth</a></u> ',
    "Senses": _DARKVISION,
    "Speed": "30 feet",
    "Special": "The stinger deals 1d4 poison damage.",
    "Support Benefit": 'It makes them <a href="Conditions.aspx?ID=58">off-guard</a>.',
    "Advanced Maneuver": "Sting",
}
_MANEUVER = (
    f'<h3 class="title"><a href="Actions.aspx?ID=2283">Sting</a>  {_ICON} </h3>'
    '<span class="trait"><a href="/Traits.aspx?ID=73">Flourish</a></span><br />'
    + _SOURCE.format(page=211)
    + "<br /><b>Requirements</b> It holds a foe.<hr />It stings."
)
_TRAITS = '<span class="trait"><a href="/Traits.aspx?ID=531">Animal</a></span>'


_MENU = '<span><h2><a href="AnimalCompanions.aspx">Main List</a></h2></span><hr />'


def _page(title, body, banner="", menu=_MENU):
    return (
        '<html><body><div id="main"><span><h1><a href="Classes.aspx">Classes</a></h1><hr /></span>'
        f"{menu}<span></span>"
        f'<span>{banner}<h1 class="title"><a href="PFS.aspx"><img alt="PFS Standard" src="P.png">'
        f"</a>{title}</h1>{body}</span></div></body></html>"
    )


@pytest.fixture
def run(tmp_path, stub_database, monkeypatch):
    stub_database(lore_module)
    followed, seen = [], []

    def link_edition_pass(struct):
        followed.append(struct["name"])
        seen.append(json.dumps(struct))

    monkeypatch.setattr("universal.supersede.link_edition_pass", link_edition_pass)

    def _write(parse, name, html):
        path = tmp_path / name
        path.write_text(html)
        out = tmp_path / "out"
        options = SimpleNamespace(output=str(out), dryrun=False, stdout=False, skip_schema=False)
        parse(str(path), options)
        assert followed == [followed[0]]
        ((written),) = out.rglob("*.json")
        return written.relative_to(out).as_posix(), json.loads(written.read_text())

    def _run(maneuver=_MANEUVER, headings="", traits=_TRAITS, menu=_MENU, source=None, **lines):
        lines = {**_LINES, **{key.replace("_", " "): value for key, value in lines.items()}}
        body = "<br />".join(
            value if label == "text" else f"<b>{label}</b> {value}"
            for label, value in lines.items()
            if value
        )
        source = source or _SOURCE.format(page=210)
        body = f"{headings}{traits}<br />{source}<br />{body}{maneuver}"
        title = '<a href="AnimalCompanions.aspx?ID=78">Scorpion</a>'
        html = _page(title, body, _BANNER, menu)
        return _write(module.parse_animal_companion, "AnimalCompanions.aspx.ID_78", html)[1]

    _run.write = _write
    _run.seen = seen
    return _run


def test_the_edition_pass_sees_the_embedded_traits(run):
    # A trait's own links (Recall Knowledge 26 in a rarity trait such as Uncommon) follow the edition too (9glj)
    run()
    assert '"type": "trait"' in run.seen[0]


def _names(links):
    return [(link["game-obj"], link["aonid"], link["name"]) for link in links]


def test_a_page_becomes_a_valid_record(run):
    record = run()
    companion = record["animal_companion"]
    assert (record["game-obj"], record["aonid"], record["edition"]) == (
        "AnimalCompanions",
        78,
        "remastered",
    )
    assert record["alternate_link"]["aonid"] == 22
    assert record["pfs"]["availability"] == "Standard"
    assert [t["name"] for t in companion["traits"]] == ["Animal"]  # not the maneuver's
    assert (companion["text"], companion["sizes"]) == ("It is a scorpion.", ["Small"])
    assert [companion[k] for k in ("str", "dex", "con", "int", "wis", "cha")] == [3, 3, 1, -4, 1, 0]
    assert companion["hit_points"] == 6
    assert _names(s["link"] for s in companion["skills"]) == [("Skills", 15, "Stealth")]
    assert _names(s["link"] for s in companion["senses"]) == [
        ("MonsterAbilities", 12, "darkvision")
    ]
    assert companion["speed"]["movement"][0]["value"] == 30
    assert [s["text"] for s in companion["special"]] == ["The stinger deals 1d4 poison damage."]
    assert companion.keys().isdisjoint({"mount", "level", "spoilers", "automatic_abilities"})
    assert companion["support_benefit"]["text"] == "It makes them off-guard."
    assert _names(companion["support_benefit"]["links"]) == [("Conditions", 58, "off-guard")]


def test_a_remastered_page_takes_the_remastered_half_of_a_split_book(run):
    source = '<b>Source</b> <a href="Sources.aspx?ID=191"><i>Treasure Vault pg. 90</i></a>'
    maneuver = _MANEUVER.replace("ID=216", "ID=191").replace("Player Core", "Treasure Vault")
    record = run(maneuver, source=source)
    assert record["sources"][0]["name"] == "Treasure Vault (Remastered)"
    pre_id = f"Treasure Vault (Remastered): 90: {record['name']}"
    assert record["game-id"] == md5(pre_id.encode()).hexdigest()


def test_what_a_strike_adds_is_an_effect_with_its_note(run):
    (attack,) = run()["animal_companion"]["attacks"]
    assert "bonus" not in attack
    assert (attack["name"], attack["weapon"]) == ("Melee", "stinger")
    assert attack["action_type"]["name"] == "One Action"
    piercing, poison = attack["damage"]
    assert (piercing["formula"], piercing["damage_type"]) == ("1d6", "piercing")
    assert (poison["joiner"], poison["effect"], poison["notes"]) == (
        "plus",
        "poison",
        "see Special",
    )


def test_each_melee_line_is_an_attack_with_its_traits(run):
    traits = (
        '<a href="Traits.aspx?ID=170"><u>agile</u></a>, <a href="Traits.aspx?ID=179">finesse</a>'
    )
    claw = f"{_ICON}  claw ({traits}), <b>Damage</b> 1d4 slashing"
    jaws = f"{_ICON}  jaws, <b>Damage</b> 1d6 piercing"
    attacks = run(Melee=f"{jaws}<br /><b>Melee</b> {claw}")["animal_companion"]["attacks"]
    assert [(a["weapon"], [t["name"] for t in a.get("traits", [])]) for a in attacks] == [
        ("jaws", []),
        ("claw", ["agile", "finesse"]),
    ]


def test_a_strike_can_add_an_effect_without_a_note(run):
    grab = 'plus <a href="MonsterAbilities.aspx?ID=45">Grab</a>'
    (attack,) = run(Melee=f"{_ICON}  talon, <b>Damage</b> 1d8 slashing {grab}")["animal_companion"][
        "attacks"
    ]
    effect = attack["damage"][1]
    assert (effect["joiner"], effect["effect"], "notes" in effect) == ("plus", "Grab", False)
    assert _names(effect["links"]) == [("MonsterAbilities", 45, "Grab")]


def test_a_strike_can_add_two_effects(run):
    added = "plus Grab plus poison (see Special)"
    companion = run(Melee=f"{_ICON}  talon, <b>Damage</b> 1d8 slashing {added}")["animal_companion"]
    _, *effects = companion["attacks"][0]["damage"]
    assert [(e["joiner"], e["effect"], e.get("notes")) for e in effects] == [
        ("plus", "Grab", None),
        ("plus", "poison", "see Special"),
    ]


def test_the_strikes_own_damage_keeps_its_note(run):
    note = "doesn't apply the ghost's Strength modifier"
    (attack,) = run(Melee=f"{_ICON}  touch, <b>Damage</b> 1d8 negative ({note})")[
        "animal_companion"
    ]["attacks"]
    (damage,) = attack["damage"]
    assert (damage["damage_type"], damage["notes"]) == ("negative", note)


def test_a_distance_is_the_value_of_an_attacks_trait():
    companion = {"attacks": []}
    agile = '<a aonid="170" game-obj="Traits">agile</a>'
    reach = '<a aonid="684" game-obj="Traits">reach 10 feet</a>'
    thrown = '<a aonid="717" game-obj="Traits">thrown 20 feet</a>'
    module._read_melee(
        companion, f"{_ICON}  vine ({reach}, {agile}, {thrown}), <b>Damage</b> 1d8 slashing"
    )
    (attack,) = companion["attacks"]
    assert [(t["name"], t.get("value")) for t in attack["traits"]] == [
        ("reach", "10 feet"),
        ("agile", None),
        ("thrown", "20 feet"),
    ]


def test_the_maneuver_is_the_block_under_it(run):
    maneuver = run()["animal_companion"]["advanced_maneuver"]
    assert _names([maneuver["link"]]) == [("Actions", 2283, "Sting")]
    assert (maneuver["ability_type"], maneuver["action_type"]["name"]) == (
        "advanced_maneuver",
        "One Action",
    )
    assert [t["name"] for t in maneuver["traits"]] == ["Flourish"]
    assert (maneuver["requirement"], maneuver["text"]) == ("It holds a foe.", "It stings.")
    assert "sources" not in maneuver


def test_a_maneuver_can_have_a_trigger_and_degrees_of_success(run):
    fields = {
        "Trigger": "A foe moves.",
        "Critical Success": "Best.",
        "Success": "Good.",
        "Failure": "Bad.",
        "Critical Failure": "Worst.",
    }
    trigger, *degrees = (f"<b>{label}</b> {text}" for label, text in fields.items())
    maneuver = (
        _MANEUVER.replace("<hr />", f"<br />{trigger}<hr />") + "<br />" + "<br />".join(degrees)
    )
    maneuver = run(maneuver=maneuver)["animal_companion"]["advanced_maneuver"]
    read = {label: maneuver[label.lower().replace(" ", "_")] for label in fields}
    assert (read, maneuver["text"]) == (fields, "It stings.")


def test_the_headings_give_the_level_and_the_adventure(run):
    level = '<h2 class="title">Level 10</h2>'
    spoilers = (
        '<h2 class="title">This Animal Companion may contain spoilers from the Triumph of the '
        "Tusk Adventure Path</h2>"
    )
    legacy = '<h3 class="title">Legacy Content</h3>'
    record = run(headings=level + spoilers + legacy)
    companion = record["animal_companion"]
    assert (companion["level"], companion["spoilers"], record["edition"]) == (
        10,
        "Triumph of the Tusk Adventure Path",
        "legacy",
    )
    assert [t["name"] for t in companion["traits"]] == ["Animal"]


def test_the_text_can_follow_the_level_without_legacy_content(run):
    record = run(headings='<h2 class="title">Level 10</h2>')
    companion = record["animal_companion"]
    assert (companion["level"], companion["text"]) == (10, "It is a scorpion.")
    assert record["edition"] == "remastered"


def test_a_mount_is_a_field_and_not_a_special(run):
    companion = run(
        Special='<a href="Rules.aspx?ID=3417">mount</a>',
        Melee=f"{_ICON}  hoof, <b>Damage</b> 1d6 bludgeoning",
        Size="Medium or Large",
    )["animal_companion"]
    assert _names([companion["mount"]["link"]]) == [("Rules", 3417, "mount")]
    assert "special" not in companion
    assert companion["sizes"] == ["Medium", "Large"]


def test_a_mount_from_a_level_with_more_text(run):
    special = '<a href="Rules.aspx?ID=3417">mount</a> at 8th level; its fangs are poisonous'
    companion = run(Special=special)["animal_companion"]
    assert (companion["mount"]["level"], companion["mount"]["link"]["aonid"]) == (8, 3417)
    assert [s["text"] for s in companion["special"]] == ["its fangs are poisonous"]


def test_an_unsteady_mount_is_a_mount_and_a_named_special(run):
    unsteady = 'It has the <a href="Rules.aspx?ID=3417">mount</a> ability but tires.'
    companion = run(Unsteady_Mount=unsteady)["animal_companion"]
    assert companion["mount"].keys() == {"type", "subtype", "link"}
    special = [(s.get("name"), s["text"]) for s in companion["special"]]
    assert special == [
        (None, "The stinger deals 1d4 poison damage."),
        ("Unsteady Mount", "It has the mount ability but tires."),
    ]


_UNDEAD = '<span class="trait"><a href="/Traits.aspx?ID=160">Undead</a></span>'
_MINDLESS = '<span class="trait"><a href="/Traits.aspx?ID=108">Mindless</a></span>'


def _traits(companion):
    return [trait["name"] for trait in companion["traits"]]


def test_a_mindless_mount_has_no_skill(run):
    """The page of an undead companion has one menu, so the <hr> of its maneuver ends no second."""
    mindless = '<a href="Rules.aspx?ID=1690">mindless</a>'
    companion = run(
        traits=_MINDLESS + _UNDEAD,
        menu="",
        Skill="none (mindless)",
        Special=f'{mindless}, <a href="Rules.aspx?ID=150">mount</a>',
    )["animal_companion"]
    assert "skills" not in companion
    assert _traits(companion) == ["Mindless", "Undead"]
    assert [s["text"] for s in companion["special"]] == ["mindless"]
    assert companion["mount"]["link"]["aonid"] == 150
    assert companion["advanced_maneuver"]["text"] == "It stings."


def test_mindless_becomes_a_trait_when_only_the_skill_line_has_it(run):
    companion = run(
        traits=_UNDEAD,
        Skill='none (<a href="Traits.aspx?ID=108">mindless</a>)',
        Special="It has the undead trait. It's also mindless.",
        Hit_Points='4 (<a href="MonsterAbilities.aspx?ID=83">void healing</a>)',
    )["animal_companion"]
    assert _traits(companion) == ["Undead", "Mindless"]
    assert companion["hit_points"] == 4
    (healing,) = companion["automatic_abilities"]
    assert (healing["name"], healing["links"][0]["aonid"]) == ("void healing", 83)


@needs_site
@pytest.mark.parametrize("aonid", [38, 41, 43, 44, 45, 48, 49, 50, 51, 52, 120, 121])
def test_every_undead_companion_has_its_traits(run, aonid):
    """Print gives the rules all of them share in one place, so the records only name the trait."""
    name = f"AnimalCompanions.aspx.ID_{aonid}.Undead_true"
    html = (_SITE / "AnimalCompanions" / name).read_text()
    companion = run.write(module.parse_animal_companion, name, html)[1]["animal_companion"]
    mindless = aonid not in (38, 41, 120)  # Ghost, Vampiric Animal, Gray Bladeling
    assert "Undead" in _traits(companion)
    assert ("Mindless" in _traits(companion), "skills" not in companion) == (mindless, mindless)


def test_a_skill_with_a_limit_has_a_modifier(run):
    steal = '<a href="Actions.aspx?ID=68">Steal</a>'
    skill = f'<a href="Skills.aspx?ID=17">Thievery</a> ({steal} only)'
    (skill,) = run(Skill=skill)["animal_companion"]["skills"]
    (modifier,) = skill["modifiers"]
    assert (skill["name"], modifier["name"]) == ("Thievery", "Steal only")
    assert _names(modifier["links"]) == [("Actions", 68, "Steal")]


@pytest.mark.parametrize("skill", ["{} (only", "{0}, {0} (only)"])
def test_a_limit_that_is_not_one_skills_own_fails(run, skill):
    with pytest.raises((AssertionError, ValueError)):
        run(Skill=skill.format('<a href="Skills.aspx?ID=17">Thievery</a>'))


def _protections(companion):
    kinds = {"immunities": "immunity", "weaknesses": "weakness", "resistances": "resistance"}
    for kind, subtype in kinds.items():
        assert {p["subtype"] for p in companion.get(kind, [])} <= {subtype}
    return {
        kind: [(p["name"], p.get("value"), p.get("level_value")) for p in companion[kind]]
        for kind in kinds
        if kind in companion
    }


@pytest.mark.parametrize(
    "special, protections",
    [
        (
            "<i>Immunities</i> fire, <i>Weaknesses</i> cold and water (equal to the elemental's level)",
            {
                "immunities": [("fire", None, None)],
                "weaknesses": [("cold", None, {"times": 1}), ("water", None, {"times": 1})],
            },
        ),
        (
            "<i>Weaknesses</i> cold (equal to the elemental's level), <i>Resistances</i> fire 5",
            {
                "weaknesses": [("cold", None, {"times": 1})],
                "resistances": [("fire", 5, None)],
            },
        ),
        (
            "<i>Resistances</i> fire (equal to the elemental's level)",
            {"resistances": [("fire", None, {"times": 1})]},
        ),
        (
            'It has <a href="Rules.aspx?ID=2312">immunity</a> to disease, sleep, and poison. It bites.',
            {
                "immunities": [
                    ("disease", None, None),
                    ("sleep", None, None),
                    ("poison", None, None),
                ]
            },
        ),
    ],
)
def test_protections_are_read_and_the_special_stays(run, special, protections):
    companion = run(Special=special)["animal_companion"]
    assert _protections(companion) == protections
    assert not any("modifiers" in p for kind in protections for p in companion[kind])
    assert len(companion["special"]) == 1


_MOUNT = '<a href="Rules.aspx?ID=3417">mount</a>'
_SICKENED = '<a href="Conditions.aspx?ID=91">sickened</a>'
_VOID_HEALING = '<a href="MonsterAbilities.aspx?ID=83">void healing</a>'


@pytest.mark.parametrize(
    "special",
    [
        "It has immunity to {}.",
        "It bites. It has immunity to {}.",
        f"It lost the animal trait, granting it {_VOID_HEALING} and immunity to {{}}.",
    ],
)
def test_an_immunity_keeps_its_link(run, special):
    (immunity,) = run(Special=special.format(_SICKENED))["animal_companion"]["immunities"]
    assert _names([immunity["link"]]) == [("Conditions", 91, "sickened")]


def test_a_protection_beside_a_mount_is_read(run):
    companion = run(Special=f"{_MOUNT}; <i>Resistances</i> fire 5")["animal_companion"]
    assert _protections(companion) == {"resistances": [("fire", 5, None)]}
    assert companion["mount"]["link"]["aonid"] == 3417


def test_an_exception_to_a_resistance_stays_whole(run):
    special = "<i>Resistances</i> physical 5 (except silver and adamantine) and fire 5"
    physical, fire = run(Special=special)["animal_companion"]["resistances"]
    assert [m["name"] for m in physical["modifiers"]] == ["except silver and adamantine"]
    assert (physical["name"], physical["value"]) == ("physical", 5)
    assert (fire["name"], fire["value"]) == ("fire", 5)


@pytest.mark.parametrize("normal", ["Normal", "normal"])
def test_a_companion_without_senses(run, normal):
    assert "senses" not in run(Senses=normal)["animal_companion"]


@pytest.mark.parametrize(
    "old, new",
    [
        ("imprecise", "precise"),
        ("sense</a>", "feeling</a>"),
        ("with a range of", "beyond"),
        ("30 feet", "30 miles"),
        ("Motion Sense", "Echo"),
    ],
)
def test_a_sense_printed_as_an_ability_in_other_words_fails(run, old, new):
    imprecise = '<a href="Rules.aspx?ID=412">imprecise sense</a>'
    motion = f"<b>Motion Sense</b> This is an {imprecise} with a range of 30 feet."
    with pytest.raises(AssertionError):
        run(Senses=motion.replace(old, new))


def test_a_sense_without_a_link_can_be_precise(run):
    senses = run(Senses="echolocation (precise, 20 feet), blood scent")["animal_companion"][
        "senses"
    ]
    assert [(s["name"], [m["name"] for m in s.get("modifiers", [])]) for s in senses] == [
        ("echolocation", ["precise"]),
        ("blood scent", []),
    ]


def test_a_strike_can_deal_fire(run):
    (attack,) = run(Melee=f"{_ICON} fist, <b>Damage</b> 1d6 fire")["animal_companion"]["attacks"]
    assert [damage["damage_type"] for damage in attack["damage"]] == ["fire"]


def test_a_sense_printed_as_an_ability(run):
    imprecise = '<a href="Rules.aspx?ID=412">imprecise sense</a>'
    motion = f"<b>Motion Sense</b> It feels. This is an {imprecise} with a range of 30 feet."
    companion = run(Senses=motion)["animal_companion"]
    (sense,), (special, printed) = companion["senses"], companion["special"]
    assert (sense["name"], sense["range"]["range"]) == ("motion sense", 30)
    assert [m["name"] for m in sense["modifiers"]] == ["imprecise"]
    assert (special["name"], special["text"][:9]) == ("Motion Sense", "It feels.")
    assert printed["text"] == _LINES["Special"]


_CAT = '<u><a href="AnimalCompanions.aspx?ID=4">Cat</a></u>'
_UNIQUE = {
    "Base Animal Companion": _CAT,
    "Immunities": "fire; <b>Weaknesses</b> cold 5",
    "Flaming Attacks": '(<a href="Traits.aspx?ID=72">fire</a>) Its attacks burn.',
    "Fiery Pelt": '(<a href="Traits.aspx?ID=72">fire</a>) It burns.',
    "Burning Glow": "It sheds light.",
}


def _is_valid(record, without):
    companion = {k: v for k, v in record["animal_companion"].items() if k != without}
    try:
        validate_against_schema(
            {**record, "animal_companion": companion}, "animal_companion.schema.json"
        )
    except ValidationError:
        return False
    return True


def _unique_page(**changed):
    title = '<a href="AnimalCompanions.aspx?ID=1&Unique=true">Fiery Leopard</a>'
    lines = {**_UNIQUE, **{key.replace("_", " "): value for key, value in changed.items()}}
    body = "<br />".join(f"<b>{label}</b> {value}" for label, value in lines.items() if value)
    return _page(title, f"{_SOURCE.format(page=57)}<br />{body}")


def test_a_unique_companion_has_what_differs_from_its_base(run):
    html = _unique_page().replace("<b>Source", '<span class="trait">Unique</span><b>Source')
    path, record = run.write(module.parse_animal_companion, "A.aspx.ID_1.Unique_true", html)
    companion = record["animal_companion"]
    assert path.split("/")[0] == "animal_companions"
    assert (record["game-obj"], record["aonid"]) == ("UniqueCompanions", 1)
    assert record["type"] == "animal_companion"
    assert _names([companion["base_companion"]]) == [("AnimalCompanions", 4, "Cat")]
    assert _protections(companion) == {
        "immunities": [("fire", None, None)],
        "weaknesses": [("cold", 5, None)],
    }
    assert [(s["name"], s["text"], len(s.get("traits", []))) for s in companion["special"]] == [
        ("Flaming Attacks", "Its attacks burn.", 1),
        ("Fiery Pelt", "It burns.", 1),
        ("Burning Glow", "It sheds light.", 0),
    ]
    assert not _is_valid(record, "base_companion")
    assert not _is_valid(record, "special")


def test_a_record_without_a_statistic_is_not_valid(run):
    record = run()
    optional = {"skills", "senses", "special"}
    assert {k for k in record["animal_companion"] if _is_valid(record, k)} == optional


def test_a_unique_companion_without_a_line_fails(run):
    with pytest.raises(AssertionError, match="No line for .'Fiery Pelt'."):
        run.write(module.parse_animal_companion, "A.aspx.ID_1", _unique_page(Fiery_Pelt=""))


@pytest.mark.parametrize(
    "changed, error",
    [
        ({"Base_Animal_Companion": f"{_CAT}, {_CAT}"}, ValueError),
        ({"Base_Animal_Companion": "Cat"}, AssertionError),
        ({"Immunities": "fire"}, ValueError),
    ],
)
def test_a_unique_companion_with_a_line_in_another_form_fails(run, changed, error):
    with pytest.raises(error):
        run.write(module.parse_animal_companion, "A.aspx.ID_1", _unique_page(**changed))


def test_a_range_beside_the_precision_of_a_sense(run):
    imprecise = '<a href="Rules.aspx?ID=408">imprecise</a>'
    scent = f'blood scent, <a href="MonsterAbilities.aspx?ID=33">scent</a> ({imprecise}, 60 feet)'
    blood, scent = run(Senses=scent, Speed="swim 40 feet")["animal_companion"]["senses"]
    assert blood["name"] == "blood scent"
    assert (scent["name"], scent["range"]["range"]) == ("scent", 60)
    assert [m["name"] for m in scent["modifiers"]] == ["imprecise"]


def test_access_is_read_with_its_links(run):
    access = 'You are in the <a href="DruidicOrders.aspx?ID=3">leaf order</a>.'
    companion = run(Access=access)["animal_companion"]
    assert companion["access"] == "You are in the leaf order."
    assert _names(companion["links"]) == [("DruidicOrders", 3, "leaf order")]


def test_the_description_keeps_its_paragraphs_and_links(run):
    fast = 'It has the <a href="Traits.aspx?ID=1">fast</a> trait.'
    companion = run(text=f"It is a scorpion.<br />{fast}")["animal_companion"]
    assert companion["text"] == "It is a scorpion.  \n  \nIt has the fast trait."
    assert _names(companion["links"]) == [("Traits", 1, "fast")]


@pytest.mark.parametrize(
    "size, sizes",
    [
        ("Huge", ["Huge"]),
        ("Tiny", ["Tiny"]),
        ("Small or Medium", ["Small", "Medium"]),
        ("Large", ["Large"]),
    ],
)
def test_a_companion_has_one_size_or_a_choice(run, size, sizes):
    assert run(Size=size)["animal_companion"]["sizes"] == sizes


def test_a_companion_without_a_special(run):
    assert "special" not in run(Special="")["animal_companion"]


@pytest.mark.parametrize("text", ["It helps you while you are mounted.", "You can dismount."])
def test_a_special_about_a_rider_is_no_mount(run, text):
    companion = run(Special=text)["animal_companion"]
    assert "mount" not in companion
    assert [s["text"] for s in companion["special"]] == [text]


def test_mindless_inside_a_sentence_stays_there(run):
    special = 'It is <a href="Rules.aspx?ID=1690">mindless</a>, and slow.'
    companion = run(traits=_TRAITS + _MINDLESS, Special=special)["animal_companion"]
    assert [s["text"] for s in companion["special"]] == ["It is mindless, and slow."]


def test_mindless_beside_a_skill_keeps_the_skill(run):
    skill = '<a href="Skills.aspx?ID=15">Stealth</a> (mindless)'
    (stealth,) = run(traits=_TRAITS + _MINDLESS, Skill=skill)["animal_companion"]["skills"]
    assert (stealth["name"], stealth["modifiers"][0]["name"]) == ("Stealth", "mindless")


def test_a_companion_can_have_two_skills(run):
    skills = '<a href="Skills.aspx?ID=15">Stealth</a>, <a href="Skills.aspx?ID=17">Thievery</a>'
    found = run(Skill=skills)["animal_companion"]["skills"]
    assert [(skill["name"], "modifiers" in skill) for skill in found] == [
        ("Stealth", False),
        ("Thievery", False),
    ]


@pytest.mark.parametrize("second", [_MANEUVER, '<h1 class="title">Snake</h1>It bites.'])
def test_a_second_maneuver_or_title_fails(run, second):
    with pytest.raises(ValueError):
        run(maneuver=_MANEUVER + second)


@pytest.mark.parametrize(
    "line",
    [
        {"text": "It is <b>big</b> now."},
        {"Unsteady_Mount": f"It has the {_MOUNT} ability but <b>often</b> tires."},
        {
            "Senses": '<a href="MonsterAbilities.aspx?ID=12">darkvision</a>, <b>Motion Sense</b> This'
            ' is an <a href="Rules.aspx?ID=412">imprecise sense</a> with a range of 30 feet.'
        },
    ],
)
def test_a_label_inside_a_line_fails(run, line):
    with pytest.raises((AssertionError, ValueError)):
        run(**line)


def test_a_size_can_be_a_choice(run):
    assert run(Size="Tiny or Small")["animal_companion"]["sizes"] == ["Tiny", "Small"]


def test_a_special_keeps_its_links(run):
    grab = 'It can <a href="MonsterAbilities.aspx?ID=18">Grab</a>.'
    (special,) = run(Special=grab)["animal_companion"]["special"]
    assert (special["text"], _names(special["links"])) == (
        "It can Grab.",
        [("MonsterAbilities", 18, "Grab")],
    )


_UNSTEADY = f"It has the {_MOUNT} ability but tires."


@pytest.mark.parametrize(
    "lines, message",
    [
        ({"Size": "Gargantuan"}, "Unknown size"),
        ({"Melee": "stinger, <b>Damage</b> 1d6 piercing"}, "Unknown attack"),
        ({"Melee": f"{_ICON} stinger"}, "Unknown attack"),
        ({"Melee": f"{_ICON} fang (sharp), <b>Damage</b> 1d6 piercing"}, "traits not parsed"),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> 1d6 piercing and 1d4 fire"}, "Unknown damage"),
        (
            {"Melee": f"{_ICON} fang, <b>Damage</b> 1d6 piercing and poison (see it)"},
            "Unknown damage",
        ),
        ({"Senses": f"{_DARKVISION} scent 30 feet, scent"}, "Sense not parsed"),
        ({"Senses": f"{_DARKVISION}, {_SCENT} (imprecise, 30)"}, "Unknown words beside"),
        ({"Senses": f"{_DARKVISION}, {_DARKVISION} scent 30 feet"}, "Sense not parsed"),
        ({"Senses": f"{_SCENT} (30, imprecise)"}, "Unknown words beside"),
        ({"Senses": f"{_SCENT} (imprecise, within 30)"}, "Unknown words beside"),
        ({"Senses": f"{_DARKVISION}, normal"}, "Sense not parsed"),
        ({"Senses": f"{_SCENT} (in water)"}, "Unknown words beside"),
        ({"Senses": "blood scent; echolocation"}, "Sense not parsed"),
        ({"Senses": "blood scent or echolocation"}, "Sense not parsed"),
        ({"Senses": "darkvision in water"}, "Sense not parsed"),
        ({"Senses": f"no senses, {_SCENT}"}, "Sense not parsed"),
        ({"Senses": "scent (imprecise, 30 feet, only in water)"}, "Bad special sense range"),
        ({"Access": " "}, "Access is empty"),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> piercing 1d6"}, "Unknown damage"),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> 1d6"}, "Unknown damage"),
        ({"Hit_Points": "0"}, "Unknown Hit Points"),
        ({"Hit_Points": "-6"}, "Unknown Hit Points"),
        ({"Speed": "30 feet, 40 feet"}, "Two Speeds of one type"),
        ({"Special": "mindless, mount"}, "Unknown mount"),
        ({"Special": "It is mindless."}, "No trait mindless"),
        ({"Special": "It has the undead trait."}, "No trait undead"),
        ({"Special": "It is undead.", "Unsteady_Mount": _UNSTEADY}, "No trait undead"),
        ({"Unsteady_Mount": f"{_UNSTEADY} It is undead."}, "No trait undead"),
        ({"Special": "Undead since its death, it is slow."}, "No trait undead"),
        ({"Special": "It resists fire. It is immune to it."}, "Unknown immunity"),
        ({"Special": "<i>Immunities</i> fire, <i>Immunities</i> cold"}, "Immunities twice"),
        ({"Special": "It has immunity to fire. It has immunity to cold."}, "Immunities twice"),
        ({"Special": "It has immunity to fire. It has weakness to cold."}, "Unknown immunity"),
        ({"Special": "<i>Immunities</i> fire. It can burrow 10 feet."}, "Unknown immunity: fire"),
        ({"Special": "<i>Resistances</i> fire 5; it can swim"}, "Unknown resistance: it can"),
        ({"Special": "<i>Immunities</i> fire, and it can swim"}, "Unknown immunity: it can"),
        ({"Special": "<i>Immunities</i> fire: always"}, "Unknown immunity: fire: always"),
        ({"Special": "<i>Immunities</i> fire: always, cold"}, "Unknown immunity: fire: always"),
        ({"Special": f"It has immunity to {_SICKENED} in water."}, "Unknown immunity: sickened in"),
        ({"Special": f"It has no immunity to {_SICKENED}."}, "Unknown immunity"),
        ({"Special": f"Your rider has immunity to {_SICKENED}."}, "Unknown immunity"),
        ({"Special": f"In water, it has immunity to {_SICKENED}."}, "Unknown immunity"),
        ({"Special": f"It lost a trait, granting it immunity to {_SICKENED}."}, "Unknown immunity"),
        (
            {"Special": f"It rages, granting it {_VOID_HEALING} and immunity to {_SICKENED}."},
            "Unknown immunity",
        ),
        ({"Special": "While raging, <i>Resistances</i> fire 5"}, "Unknown words beside"),
        ({"Special": "It is tough. Resistance 5 to cold."}, "Unknown immunity"),
        ({"Special": "It is resistant to cold."}, "Unknown immunity"),
        ({"Special": "<i>Resistances</i> fire"}, "0 amounts for resistance fire"),
        ({"Special": "<i>Resistances</i> fire and cold 5"}, "0 amounts for resistance fire"),
        ({"Special": "<i>Weaknesses</i> cold 5, water"}, "0 amounts for weakness water"),
        ({"Special": "<i>Immunities</i> fire 5"}, "1 amounts for immunity fire"),
        (
            {"Special": "<i>Resistances</i> fire 5 and cold (equal to the elemental's level)"},
            "2 amounts for resistance fire",
        ),
        (
            {"Special": "<i>Immunities</i> fire (equal to the elemental's level)"},
            "1 amounts for immunity fire",
        ),
        (
            {"Special": "<i>Weaknesses</i> cold (equal to the elemental's level) and water"},
            "Unknown level",
        ),
        (
            {"Special": "<i>Weaknesses</i> cold (equal to half the elemental's level)"},
            "Unknown level",
        ),
        ({"Senses": 'Normal, <a href="Rules.aspx?ID=1">darkvision</a>'}, "Sense not parsed"),
        (
            {"Special": "<i>Weaknesses</i> cold (equal to the elemental's speed)"},
            "Unknown level",
        ),
        ({"Special": f"{_MOUNT} at 8th tier"}, "Unknown mount"),
        ({"Special": f"{_MOUNT} until 8th level"}, "Unknown mount"),
        ({"Special": f'<a href="Rules.aspx?ID=1">slow</a>, {_MOUNT}'}, "Unknown mount"),
        ({"Special": f"{_MOUNT} while raging"}, "Unknown mount"),
        ({"Special": f"It is a {_MOUNT}"}, "Unknown mount"),
        ({"Size": "Small or so"}, "Unknown size"),
        ({"Size": "Small not Large"}, "Unknown size"),
        ({"Melee": f"{_ICON} fang, <b>Reach</b> 1d6 piercing"}, "Unknown attack"),
        ({"headings": "<h2>Tier 3</h2>"}, "unread section Tier 3"),
        ({"Melee": f"{_ICON} 2 fangs, <b>Damage</b> 1d6 piercing"}, "Unknown attack"),
        (
            {"Melee": f"{_ICON} fang, <b>Damage</b> 1d6 piercing plus poison (a) (b)"},
            "Unknown damage",
        ),
        (
            {"Melee": f"{_ICON} fang, <b>Damage</b> 1d6 piercing plus Grab or Knockdown"},
            "Unknown damage",
        ),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> 1d6 piercing plus Grab."}, "Unknown damage"),
        ({"Melee": f"{_ICON} fang, <b>Damage</b> 1d6 piercing or 1d6 slashing"}, "Unknown damage"),
        ({"Str": f"{_LINES['Str']} (+4 at night)"}, "Unknown attributes"),
        ({"headings": "<h2>Level 3</h2><h2>Level 5</h2>"}, "level twice: Level 5"),
        ({"headings": "<h2>Level 3 or so</h2>"}, "unread section Level 3 or so"),
        (
            {"headings": "<h2>No, This Animal Companion may contain spoilers from the Howl</h2>"},
            "unread section No, This",
        ),
        ({"Hit_Points": "6 (4 squares)"}, "Unknown Hit Points"),
        ({"Hit_Points": "6 (4 segments)"}, "Unknown Hit Points"),
        ({"Hit_Points": "6 ([body])"}, "Unknown Hit Points"),
        ({"Hit_Points": "6 (plus 6 per level)"}, "Unknown Hit Points"),
        ({"Hit_Points": "6 (void healing) (rejuvenation)"}, "Unknown Hit Points"),
        ({"Skill": "none (mindless)"}, "No trait mindless"),
        ({"Skill": 'none (<a href="Rules.aspx?ID=1690">mindless</a>)'}, "No trait mindless"),
        ({"Skill": "none"}, "Text between the links"),
        ({"Senses": "<b>Motion Sense</b> It senses vibration."}, "Sense not parsed"),
        ({"Hit_Points": "6 or 8"}, "Unknown Hit Points"),
        ({"Special": '<a href="Rules.aspx?ID=3417">Mount</a>'}, "Unknown mount"),
        ({"maneuver": f"{_MANEUVER}<h2>Rules</h2>More."}, "unread section Rules"),
        ({"Str": "+3, <b>Dex</b> +3"}, "Unknown attributes"),
        ({"Speed": "30 feet<br /><b>Speed</b> 40 feet"}, "printed twice"),
        ({"Speed": "30 feet<br /><b>Reach</b> 5 feet"}, "Unknown label: Reach"),
        ({"Speed": "30 feet<br />It is fast."}, "Text below the statistics"),
        ({"Advanced_Maneuver": "Bite"}, "Advanced Maneuver Bite, but Sting follows"),
        ({"maneuver": _MANEUVER.replace("Player Core", "Howl")}, "Sting is from"),
    ],
)
def test_an_unknown_line_fails(run, lines, message):
    with pytest.raises(AssertionError, match=message):
        run(**lines)


def test_a_second_mount_line_fails(run):
    mount = '<a href="Rules.aspx?ID=3417">mount</a>'
    with pytest.raises(AssertionError, match="mount twice"):
        run(Special=mount, Unsteady_Mount=f"It has the {mount} ability but tires.")


@pytest.mark.parametrize(
    "text",
    [
        "It tires.",
        f"It has the {_MOUNT} ability and tires.",
        f"It lacks the {_MOUNT} ability but tires.",
        'It has the <a href="Rules.aspx?ID=1">flight</a> ability but tires.',
    ],
)
def test_an_unsteady_mount_in_other_words_fails(run, text):
    with pytest.raises(ValueError):
        run(Unsteady_Mount=text)


@pytest.mark.parametrize("label", sorted(_LINES.keys() - {"text", "Special"}))
def test_a_page_without_a_line_that_all_companions_have_fails(run, label):
    with pytest.raises(AssertionError, match=re.escape(f"No line for ['{label}']")):
        run(**{label: ""})


@pytest.mark.parametrize(
    "option, game_obj, kind",
    [
        ("Advanced", "AdvancedCompanions", "advanced"),
        ("Specialized", "SpecializedCompanions", "specialization"),
    ],
)
def test_an_option_takes_its_list_and_id_from_its_title(run, option, game_obj, kind):
    title = f'<a href="AnimalCompanions.aspx?ID=7&{option}=true">Nimble</a>'
    text = 'It gains:<ul><li><a href="Skills.aspx?ID=34">Acrobatics</a>.</li></ul><br />'
    html = _page(title, f"{_SOURCE.format(page=211)}<br />{text}")
    path, record = run.write(module.parse_companion_advancement, "A.aspx.ID_7.X_true", html)
    assert path == "companion_advancements/player_core/nimble.json"
    assert (record["game-obj"], record["aonid"]) == (game_obj, 7)
    advancement = record["companion_advancement"]
    assert (advancement["kind"], advancement["name"]) == (kind, "Nimble")
    assert advancement["text"].splitlines() == ["It gains:", "* Acrobatics."]
    assert _names(advancement["links"]) == [("Skills", 34, "Acrobatics")]


def _option(run, body, name="Shade", option="Specialized", banner="", traits=""):
    title = f'<a href="AnimalCompanions.aspx?ID=9&{option}=true">{name}</a>'
    html = _page(title, f"{traits}<br />{_SOURCE.format(page=211)}<br />{body}", banner)
    return run.write(module.parse_companion_advancement, "A.aspx.ID_9", html)[1]


@pytest.mark.parametrize(
    "option, game_obj",
    [("Advanced", "AdvancedCompanions"), ("Specialized", "SpecializedCompanions")],
)
def test_an_options_other_version_is_an_option(run, option, game_obj):
    """?ID=2 alone is a companion, so the link must name the option's own list."""
    href = f"AnimalCompanions.aspx?ID=2&{option}=true&NoRedirect=1"
    banner = f'<div class="siderbarlook">There is a Legacy version <a href="{href}">here</a>.</div>'
    link = _option(run, "Dark.", option=option, banner=banner)["alternate_link"]
    assert (link["game-obj"], link["aonid"], link["alternate_type"]) == (game_obj, 2, "legacy")


def test_an_option_cannot_name_a_companion_as_its_other_version(run):
    with pytest.raises(ValidationError, match="AnimalCompanions"):
        _option(run, "Dark.", banner=_BANNER)


def test_an_option_can_have_traits_and_access(run):
    access = '<b>Access</b> <a href="Archetypes.aspx?ID=101">Shadowcaster</a><br />'
    option = _option(run, f"{access}Dark.<br />More.", traits=_UNDEAD)["companion_advancement"]
    assert _traits(option) == ["Undead"]
    assert option["access"] == "Shadowcaster"
    assert option["text"].split() == ["Dark.", "More."]
    assert _names(option["links"]) == [("Archetypes", 101, "Shadowcaster")]


def test_access_below_the_text_of_an_option_fails(run):
    with pytest.raises(AssertionError, match="Shade: a label"):
        _option(run, "Dark.<br /><b>Access</b> Shadowcaster<br />More.")


@pytest.mark.parametrize("genie", ["djinni", "efreeti", "marid", "shaitan"])
def test_an_option_for_one_kind_of_genie_touched_companion(run, genie):
    limit = f"This specialization can only be selected by {genie}-touched companions."
    option = _option(run, f"It commonly swims. {limit}")["companion_advancement"]
    requirement = option["companion_requirement"]
    assert (requirement["text"], requirement["choice"]) == (limit, genie)
    assert _names([requirement["link"]]) == [("AdvancedCompanions", 4, "Genie-Touched")]
    assert option["text"] == f"It commonly swims. {limit}"


def test_an_option_for_megafauna_companions(run):
    limit = "If you take a feat, a megafauna companion instead can choose to become a savage one."
    option = _option(run, f"It is big. {limit} It grows.", "Indomitable", "Advanced")
    requirement = option["companion_advancement"]["companion_requirement"]
    assert requirement["text"] == limit
    assert requirement.keys() == {"type", "subtype", "text"}


@pytest.mark.parametrize(
    "kinds",
    [
        ["snakes"],
        ["others"],
        ["Only"],
        ["void"],
        ["efreet"],
        ["marid", "snakes"],
        ["marid", "djinni"],
        ["megafauna", "megafauna"],
    ],
)
def test_an_unknown_or_a_second_limit_fails(run, kinds):
    limits = {
        "snakes": "It can only be selected by snakes.",
        "others": "It can be selected only by snakes.",
        "Only": "Only marid-touched companions can select it.",
        "megafauna": "By a feat, a megafauna companion instead can choose to become a savage one.",
    }
    text = " ".join(
        limits.get(kind, f"It can only be selected by {kind}-touched companions.") for kind in kinds
    )
    with pytest.raises(AssertionError, match="Unknown limit"):
        _option(run, f"{text} It grows.")


_GENIES = (
    "The genies and their elemental traits are as follows: "
    'djinni (<a href="Traits.aspx?ID=6">air</a>), efreeti (fire), marid (water), or shaitan (earth). '
    "It deals 3 additional damage; this damage is fire damage for an efreet-touched companion or of "
    "the same type as the unarmed attack for the others. It gains resistance 5 to damage of a type "
    "depending on the genie: acid for djinni, fire for efreeti or marid, and electricity for shaitan. "
    "If the companion is djinni-touched or efreeti-touched, increase its proficiency rank in "
    "Acrobatics to expert; if it is marid-touched or shaitan-touched, increase its proficiency rank "
    "in Athletics to expert."
)


@pytest.mark.parametrize(
    "second",
    [
        "Other elemental traits are as follows: jann (air).",
        "It gains resistance 5 to damage depending on the genie: cold for jann.",
        "In water, this damage is cold damage for an efreet-touched companion.",
        "If it is djinni-touched or jann-touched, increase its proficiency rank in Stealth to expert.",
    ],
)
def test_a_second_sentence_of_one_kind_about_genies_fails(run, second):
    with pytest.raises((AssertionError, ValueError)):
        _option(run, f"{_GENIES} {second}", "Genie-Touched", "Advanced")


@pytest.mark.parametrize(
    "old, new",
    [
        ("efreet-touched", "ifrit-touched"),
        ("Acrobatics to expert", "Acrobatics to master"),
        ("resistance 5 to", "resistance 10 to"),
        ("gains resistance", "loses resistance"),
        ("depending on the genie:", "in all:"),
        ("companion is djinni", "companion isn't djinni"),
        ("djinni-touched or", "djinni-touched and"),
        (
            "increase its proficiency rank in Acrobatics",
            "reduce its proficiency rank in Acrobatics",
        ),
        ("this damage is", "its other damage is"),
        ("efreet-touched companion", "efreet-touched rider"),
    ],
)
def test_genies_in_other_words_fail(run, old, new):
    genies = _GENIES.replace(old, new)
    with pytest.raises(ValueError):
        _option(run, genies, "Genie-Touched", "Advanced")


def test_the_kinds_of_genie_are_choices(run):
    option = _option(run, _GENIES, "Genie-Touched", "Advanced")["companion_advancement"]
    choices = [
        (
            choice["name"],
            _traits(choice)[0].lower(),
            _protections(choice),
            [(s["name"], s["proficiency"]) for s in choice["skills"]],
            choice.get("damage_type"),
        )
        for choice in option["choices"]
    ]
    assert choices == [
        ("djinni", "air", {"resistances": [("acid", 5, None)]}, [("Acrobatics", "expert")], None),
        (
            "efreeti",
            "fire",
            {"resistances": [("fire", 5, None)]},
            [("Acrobatics", "expert")],
            "fire",
        ),
        ("marid", "water", {"resistances": [("fire", 5, None)]}, [("Athletics", "expert")], None),
        (
            "shaitan",
            "earth",
            {"resistances": [("electricity", 5, None)]},
            [("Athletics", "expert")],
            None,
        ),
    ]


@pytest.mark.parametrize(
    "old, new",
    [
        ("acid for djinni", "acid for djinni, cold for jann"),
        ("marid (water), or shaitan (earth)", "marid (water)"),
        (", or shaitan (earth)", ""),
        ("), efreeti (fire)", "), not efreeti (fire)"),
        ("acid for djinni", "cold and acid for djinni"),
        ("acid for djinni", "cold for djinni, acid for djinni"),
        ("electricity for shaitan", "electricity for shaitan in water"),
        ("marid (water)", "marid (water) in the sea"),
    ],
)
def test_other_kinds_of_genie_fail(run, old, new):
    genies = _GENIES.replace(old, new)
    if old.startswith("marid (water), or"):  # out of both lists
        genies = genies.replace(", and electricity for shaitan", "")
    with pytest.raises(AssertionError, match="Unknown genies"):
        _option(run, genies, "Genie-Touched", "Advanced")


@pytest.mark.parametrize("parse", ["parse_animal_companion", "parse_companion_advancement"])
def test_a_file_of_another_page_is_not_overwritten(tmp_path, monkeypatch, parse):
    struct = {"name": "Snake", "game-obj": "AnimalCompanions", "edition": "legacy"}
    struct["sources"] = [{"name": "Book"}]
    options = SimpleNamespace(output=str(tmp_path), dryrun=False, stdout=False)
    for aonid in (7, 80):
        page = lambda filename, options, aonid=aonid: {**struct, "aonid": aonid}  # noqa: E731
        monkeypatch.setattr(module, "_companion_struct", page)
        monkeypatch.setattr(module, "_advancement_struct", page)
        if aonid == 7:
            getattr(module, parse)("page", options)
    with pytest.raises(AssertionError, match="holds AnimalCompanions 7, not AnimalCompanions 80"):
        getattr(module, parse)("page", options)


def test_a_page_without_a_source_fails(run):
    title = '<a href="AnimalCompanions.aspx?ID=9&Specialized=true">Shade</a>'
    with pytest.raises(AssertionError, match="Shade has no source"):
        run.write(module.parse_companion_advancement, "A.aspx.ID_9", _page(title, "Dark."))


@pytest.mark.parametrize(
    "below, fails",
    [
        ("", False),
        ("<h2>Rules</h2>", True),
        ("<h3>Rules</h3>More.", True),
        ("<h2>Legacy Content</h2>More.", True),
    ],
)
def test_only_legacy_content_may_split_a_page(run, below, fails):
    title = '<a href="AnimalCompanions.aspx?ID=9&Specialized=true">Shade</a>'
    body = f"<h2>Legacy Content</h2>{_SOURCE.format(page=211)}<br />Dark.{below}"
    page = (module.parse_companion_advancement, "A.aspx.ID_9", _page(title, body))
    if fails:
        with pytest.raises(AssertionError, match="unread section"):
            run.write(*page)
    else:
        record = run.write(*page)[1]
        assert (record["edition"], record["companion_advancement"]["text"]) == ("legacy", "Dark.")


def test_an_option_with_a_label_fails(run):
    title = '<a href="AnimalCompanions.aspx?ID=9&Specialized=true">Shade</a>'
    html = _page(title, f"{_SOURCE.format(page=211)}<br /><b>Requirements</b> Night.<br />Dark.")
    with pytest.raises(AssertionError, match="Shade: a label, <b>Requirements</b>"):
        run.write(module.parse_companion_advancement, "A.aspx.ID_9", html)


def test_each_parser_refuses_the_other_lists_pages(run):
    title = '<a href="AnimalCompanions.aspx?ID=7&Advanced=true">Nimble</a>'
    with pytest.raises(AssertionError, match="is a page of AdvancedCompanions"):
        run.write(module.parse_animal_companion, "A.aspx.ID_7", _page(title, "Text."))


@pytest.mark.parametrize(
    "href, attributes",
    [
        ("AnimalCompanions.aspx?ID=7", {"game-obj": "AnimalCompanions", "aonid": "7"}),
        (
            "AnimalCompanions.aspx?Advanced=true&ID=7",
            {"game-obj": "AdvancedCompanions", "aonid": "7"},
        ),
        (
            "/AnimalCompanions.aspx?ID=7&Specialized=true",
            {"game-obj": "SpecializedCompanions", "aonid": "7"},
        ),
        (
            "AnimalCompanions.aspx?ID=1&Unique=true",
            {"game-obj": "UniqueCompanions", "aonid": "1"},
        ),
        (
            "AnimalCompanions.aspx?ID=7&Undead=true",
            {"game-obj": "AnimalCompanions", "aonid": "7"},
        ),
        ("AnimalCompanions.aspx?Advanced=true", {"href": "AnimalCompanions.aspx?Advanced=true"}),
        ("Feats.aspx?Advanced=true&ID=7", {"href": "Feats.aspx?Advanced=true&ID=7"}),
        ("Feats.aspx?ID=7&Advanced=true", {"game-obj": "Feats", "aonid": "7", "advanced": "true"}),
        ("Feats.aspx?ID=7&Undead=true", {"game-obj": "Feats", "aonid": "7", "undead": "true"}),
    ],
)
def test_links_to_the_lists_get_a_type_of_their_own(href, attributes):
    soup = BeautifulSoup("<a>Nimble</a>", "html.parser")
    soup.a["href"] = href
    href_filter(soup)
    assert soup.a.attrs == attributes
