"""The heads a chimera can be given and the sins a sinspawn is made with, as picks.

Each option does all its section prints, and nothing is picked by default. The
creature a pick is printed for is a condition of its select only, so that a
pick on another creature applies and is marked, not silently dropped.
"""

import copy
import re

from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.creature_options import CHIMERA_HEADS, chimera_head_statistics
from pfsrd2.enrichment.change_extractor import name_filter
from pfsrd2.family_effects import (
    BEFORE_ELITE,
    OFFENSE,
    add_ability,
    add_item,
    removes,
    replace,
    select_change,
)
from pfsrd2.family_forms import sentence_with
from pfsrd2.license import license_consolidation_pass
from pfsrd2.printed_strikes import creature_trait_value
from pfsrd2.sql.traits import trait_db_pass
from universal.universal import build_object, walk_sections
from universal.utils import plain_text

_AUTOMATIC = CATEGORY_TARGETS["automatic"]
_INTERACTION = CATEGORY_TARGETS["interaction"]
_CATEGORIES = {target: category for category, target in CATEGORY_TARGETS.items()}

_SKILLS = "$.statistics.skills"
_BITE = f"{OFFENSE}{name_filter('Sinful Bite')}.ability"

# Howl of the Wild p. 132, as creature_options.CHIMERA_HEADS: (head, Strike, [(ability, list)])
_HEADS = [
    ("Ankhrav Head", "acid spit", [("Spray Acid", OFFENSE)]),
    ("Hippogriff Head", "hippogriff beak", [("Rend", OFFENSE)]),
    ("Rotting Animal Head", "virulent spit", [("Chimeric Rot", OFFENSE)]),
    ("Snake Head", "snake fangs", [("Constrict", OFFENSE)]),
    ("Snapping Turtle Head", "snapping jaws", [("Deep Breath", _INTERACTION)]),
    ("Wolf Head", "wolf jaws", [("Leader of the Pack", OFFENSE)]),
]
# (head, Strike, the abilities that go with it). Monster Core p. 62; older chimeras have a
# Breath Weapon (Bestiary p. 63)
_REPLACED_HEADS = [
    ("Dragon Head", "dragon jaws", ["Draconic Bite", "Dragon Breath", "Breath Weapon"]),
    ("Lion Head", "lion jaws", []),
    ("Goat Head", "goat horns", []),
]
_REPLACE_HEADS = "can replace one or more of the heads in the chimera stat block"
_IN_PLACE_OF = "use the Strike entry listed in the replacement head instead of the one in"
# The greater chimera's is Three-Headed, and its heads are an option on its own record
_THREE_HEADED = f"{_AUTOMATIC}{name_filter('Three Headed')} != null"

# Family -> what Sinful Bite prints for a critical failure, and the list that holds Sin
_SINSPAWN = {
    91: (
        "Sickened 2 plus an additional penalty, determined by the sinspawn’s sin, while it "
        "remains sickened.",
        OFFENSE,
    ),
    471: (
        "The creature is sickened 2 and takes an additional effect determined by the sinspawn's "
        "sin.",
        _INTERACTION,
    ),
}
_SINS = "Each sin grants"
_ANY_WEAPON = "one weapon determined by its sin"
_CONDITION = re.compile(r"(?:clumsy|drained|enfeebled|stupefied) \d")


def family_variants_pass(struct):
    """Add the variants after the family's other changes, and to its subtypes."""
    printed = [
        (s["name"], s.pop("_strikes"))
        for s in walk_sections(struct.get("sections", []))
        if "_strikes" in s
    ]
    strikes = dict(printed)
    assert len(strikes) == len(printed), f"{struct['name']}: two sections have one name"
    aonid = struct["aonid"]
    known = aonid == 489 or aonid in _SINSPAWN
    assert known == bool(strikes), f"{struct['name']} ({aonid}): Strikes in {sorted(strikes)}"
    if not known:
        return
    trait_db_pass(
        {"edition": struct["edition"], "strikes": strikes},
        pre_process=lambda trait, _parent, _curs: creature_trait_value(trait),
    )
    sections = {s["name"]: s for s in walk_sections(struct["sections"])}
    changes = (_chimera if aonid == 489 else _sinspawn)(struct, sections, strikes)
    struct["monster_family"].setdefault("changes", []).extend(changes)
    # The traits come from the database with their own licenses
    license_consolidation_pass(struct)


def _chimera(struct, sections, strikes):
    heads = {}
    for head, weapon, abilities in (*_HEADS, *CHIMERA_HEADS):
        (strike,) = strikes[head]
        assert strike["attack"]["weapon"] == weapon, f"{head}: {strike['attack']['weapon']}"
        printed = {a["name"]: a for a in sections[head]["abilities"]}
        assert set(printed) == {name for name, _ in abilities}, f"{head}: {sorted(printed)}"
        heads[head] = [add_item(OFFENSE, strike)]
        for name, target in abilities:
            # The page's own category is a guess for an ability that no creature has
            ability = {**printed[name], "ability_category": _CATEGORIES[target]}
            heads[head].append(add_ability(ability, target))
        heads[head] += _as_effects(chimera_head_statistics(head))
    assert heads.keys() == strikes.keys(), sorted(heads.keys() ^ strikes.keys())
    _set_subtypes(struct, heads)
    offered = [{"name": head, "effects": heads[head]} for head, _, _ in _HEADS]
    replaced = []
    for head, weapon, abilities in _REPLACED_HEADS:
        replaced.append({"name": head, "effects": _removes_head(weapon, abilities)})
    return [
        _change(
            _sentence(struct, _REPLACE_HEADS),
            offered,
            "New heads for a chimera, up to three. For each one, also choose the head it "
            "replaces. A new head takes the old one's place in Three-Headed Strike, whose text "
            f"still names the dragon jaws, lion jaws and goat horns. {BEFORE_ELITE}",
            _THREE_HEADED,
            same_count="heads",
            most=len(_REPLACED_HEADS),
        ),
        _change(
            _sentence(struct, _IN_PLACE_OF),
            replaced,
            "The heads that the new ones replace: choose as many as you add. The dragon head "
            "takes its breath and Draconic Bite with it.",
            _THREE_HEADED,
            same_count="heads",
        ),
    ]


def _as_effects(specs):
    """creature_options writes an effect as a tuple."""
    build = {"add_item": add_item, "replace": replace}
    return [build[operation](target, value) for operation, target, value in specs]


def _removes_head(weapon, abilities):
    """remove_item goes by name, and every Strike is named Melee or Ranged: rename it first.

    The abilities go before the Strike, and only with it: Akuzhail's Breath Weapon
    is its snake head's.
    """
    gone = f"replaced {weapon}"
    strike = f"{OFFENSE}{name_filter(weapon, 'attack.weapon')}"
    lost = [
        {
            **removes(OFFENSE, name),
            "conditional": f"{strike} != null && {OFFENSE}{name_filter(name)} != null",
        }
        for name in abilities
    ]
    return [replace(f"{strike}.name", gone), *lost, removes(OFFENSE, gone)]


def _sinspawn(struct, sections, strikes):
    printed_failure, holds_sin = _SINSPAWN[struct["aonid"]]
    is_sinspawn = f"{holds_sin}{name_filter('Sin')} != null"
    linked = struct["aonid"] != 91  # The Bestiary's page links no skill and no condition
    sins = {}
    for name, (strike,) in strikes.items():
        section = sections[name]
        (bite,) = section["abilities"]
        assert bite["name"] == "Sinful Bite", f"{name}: {bite['name']}"
        links = bite.get("links", [])
        given = _CONDITION.findall(bite["text"]) if linked else []
        assert [link["name"] for link in links] == given, f"{name}: Sinful Bite links {links}"
        sins[name] = [
            *_skill(section, linked),
            add_item(OFFENSE, strike),
            replace(f"{_BITE}.critical_failure", f"{printed_failure} {bite['text']}"),
            *(add_item(f"{_BITE}.links", link) for link in links),
            replace(f"$.gear{name_filter(_ANY_WEAPON)}.name", strike["attack"]["weapon"]),
        ]
    assert len(sins) == 7, f"{struct['name']}: {sorted(sins)}"
    _set_subtypes(struct, sins)
    # The Bestiary's headings are in capitals
    options = [{"name": name.capitalize(), "effects": effects} for name, effects in sins.items()]
    return [
        _change(
            _sentence(struct, _SINS),
            options,
            "The sinspawn's sin gives it a skill, a weapon and an additional effect of Sinful "
            f"Bite. {BEFORE_ELITE}",
            is_sinspawn,
            most=1,
        )
    ]


def _skill(section, linked):
    """ "An envyspawn has Deception +7": print's number, whether or not it has the skill."""
    (found,) = re.findall(r"spawn has (\w+) \+(\d+) and ", section["text"])
    name, value = found[0], int(found[1])
    keys = {"value": value}
    if linked:
        (keys["link"],) = (link for link in section.get("links", []) if link["name"] == name)
    held = f"{_SKILLS}{name_filter(name)}"
    skill = build_object("stat_block_section", "skill", name, keys)
    return [
        replace(f"{held}.value", value),
        add_item(_SKILLS, skill, conditional=f"{held} == null"),
    ]


def _set_subtypes(struct, effects):
    """The page's subtypes, which had every ability in automatic_abilities and no Strike."""
    subtypes = {s["name"]: s for s in struct["monster_family"]["subtypes"]}
    assert subtypes.keys() == effects.keys(), sorted(subtypes.keys() ^ effects.keys())
    for name, subtype in subtypes.items():
        (change,) = subtype["changes"]
        # A spell list would have its own target, and is not in the new effects
        assert {e["target"] for e in change["effects"]} <= {_AUTOMATIC}, f"{name}: other effects"
        change["effects"] = copy.deepcopy(effects[name])


def _change(text, options, description, conditional, *, most=None, same_count=None):
    change = select_change(text, options, description, bounds=(0, most or len(options)))
    change["effects"][0]["conditional"] = conditional
    if same_count:
        change["effects"][0]["selection"]["same_count"] = same_count
    return change


def _sentence(struct, words):
    texts = [s.get("text", "") for s in (struct, *struct["sections"])]
    return sentence_with(words, map(plain_text, texts), struct["name"])
