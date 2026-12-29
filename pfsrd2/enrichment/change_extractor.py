"""Regex-based change enrichment extractor.

Applies categorization and effect building to raw change records
in the enrichment DB. This is the code that was formerly inline
in the monster_template parser pipeline.
"""

import itertools
import json
import re
import sys

from pfsrd2.ability_placement import CATEGORY_TARGETS, ability_target
from pfsrd2.change_extraction import CITES_TABLE
from pfsrd2.constants import DAMAGING_BREATHS
from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.enrichment import fetch_all_creature_types, get_enrichment_db_connection
from pfsrd2.sql.traits import (
    EXPECTED_TRAIT_SCHEMA_VERSION,
    fetch_trait_by_name_preferring_edition,
    strip_nested_metadata,
)
from universal.universal import build_object
from universal.utils import normalize_dashes, plain_text

ENRICHMENT_VERSION = 39

# HTML says "land Speed" but creature data uses "walk" for walking speed
_MOVEMENT_TYPE_NORMALIZE = {"land": "walk"}

# Cache of known creature types loaded from the enrichment DB.
# Populated lazily on first call; cleared by reset_creature_types_cache() for tests.
_CREATURE_TYPES_CACHE = None


def reset_creature_types_cache():
    """Drop the cached creature-type set and trait items. Used by tests and
    by long-running enrichment processes that want fresh DB state."""
    global _CREATURE_TYPES_CACHE
    _CREATURE_TYPES_CACHE = None
    _TRAIT_ITEM_CACHE.clear()


def _get_creature_types():
    """Return the lowercased set of known creature types from the enrichment DB.

    Lowercased to mirror the table's COLLATE NOCASE and to give case-insensitive
    membership testing in Python. Emits a warning to stderr if the table is
    empty — this means the seed script never ran or the DB was wiped, and
    trait routing will regress to badge-array-only for every name. Caller must
    run bin/pf2_seed_creature_types or a full creature parse to populate.
    """
    global _CREATURE_TYPES_CACHE
    if _CREATURE_TYPES_CACHE is not None:
        return _CREATURE_TYPES_CACHE
    conn = get_enrichment_db_connection()
    try:
        names = fetch_all_creature_types(conn.cursor())
    finally:
        conn.close()
    _CREATURE_TYPES_CACHE = frozenset(n.lower() for n in names)
    if not _CREATURE_TYPES_CACHE:
        sys.stderr.write(
            "WARNING: creature_types table is empty — template/family trait "
            "routing will send every name to $.creature_type.traits. "
            "Run bin/pf2_seed_creature_types or the creature parser to populate.\n"
        )
    return _CREATURE_TYPES_CACHE


_BADGE = "$.creature_type.traits"


def _trait_target(name):
    """Return the correct JSON path target for a trait name.

    Creature types (per the enrichment DB, populated by the creature parser)
    go to $.creature_type.creature_types. All other traits go to
    $.creature_type.traits — the displayed badge array, which is the only
    trait array that exists on creatures ($.traits appears on zero of 4,565
    creature files; effects targeting it are dead — caught by clause
    verification on the Dark Archive rarity-badge removals).
    Match is case-insensitive.
    """
    if name.lower() in _get_creature_types():
        return "$.creature_type.creature_types"
    return _BADGE


class ChangeReviewError(Exception):
    """Change text the extractor recognises but cannot encode safely. The
    record is marked needs_review instead of shipping a wrong effect.
    `kind` prefixes the review reason."""

    kind = "review"


class TraitLookupError(ChangeReviewError):
    """A badge-array add names a trait the traits DB does not know.

    Usually means upstream extraction produced a sentence fragment
    ("Revulsion", "Condition") rather than a real trait — the change is
    marked needs_review instead of shipping a display-crashing badge."""

    kind = "unknown_trait"


class UnmodelledChangeError(ChangeReviewError):
    """A recognised form the effect model cannot express."""

    kind = "unmodelled"


_TRAIT_ITEM_CACHE = {}

# Keys the creature schema's badge-trait definition accepts
# (additionalProperties: false).
_BADGE_TRAIT_KEYS = frozenset(
    {
        "alternate_link",
        "classes",
        "edition",
        "game-id",
        "game-obj",
        "links",
        "name",
        "sources",
        "text",
        "type",
        "value",
    }
)

_RARITY_TRAITS = frozenset({"common", "uncommon", "rare", "unique"})
_ALIGNMENT_TRAITS = frozenset({"good", "evil", "lawful", "chaotic"})


def trait_item(name):
    """Full canonical trait object for a trait add, badge array or attack.

    The badge array ($.creature_type.traits) holds full trait objects and
    the display layers call trait.classes.includes(...) unconditionally —
    a name-only badge crashes rendering. Mirrors the creature parser's
    _creature_handle_alignment: traits DB blob, aonid stripped, metadata
    normalized.
    """
    key = name.lower()
    if key in _TRAIT_ITEM_CACHE:
        return json.loads(_TRAIT_ITEM_CACHE[key])
    conn = get_db_connection(get_db_path("pfsrd2.db"))
    try:
        data = fetch_trait_by_name_preferring_edition(conn.cursor(), key)
    finally:
        conn.close()
    if not data:
        raise TraitLookupError(name)
    db_trait = json.loads(data["trait"])
    if "aonid" in db_trait:
        del db_trait["aonid"]
    strip_nested_metadata(db_trait, EXPECTED_TRAIT_SCHEMA_VERSION)
    # The blob is a full trait FILE (license block etc.); the badge-array
    # trait definition is additionalProperties:false, so keep only the
    # keys the creature schema's trait allows.
    db_trait = {k: v for k, v in db_trait.items() if k in _BADGE_TRAIT_KEYS}
    classes = db_trait.get("classes") or json.loads(data["classes"] or "[]")
    if not classes:
        # Parse-time badges get classes from HTML span styling, which the
        # traits table doesn't carry; rarity and alignment are the groups
        # enrichment adds today and their styling class is derivable.
        if key in _RARITY_TRAITS:
            classes = ["rarity"]
        elif key in _ALIGNMENT_TRAITS:
            classes = ["alignment"]
    db_trait["classes"] = classes
    _TRAIT_ITEM_CACHE[key] = json.dumps(db_trait)
    return json.loads(_TRAIT_ITEM_CACHE[key])


def _trait_effect(name, operation):
    """Effect dict for a trait add/remove at the right target and shape.

    Removes match by name everywhere. Adds to the badge array must carry
    the full canonical trait object (see trait_item)."""
    tgt = _trait_target(name)
    if operation == "add_item" and tgt == _BADGE:
        return {"target": tgt, "operation": "add_item", "item": trait_item(name)}
    return {"target": tgt, "operation": operation, "name": name}


def trait_add_effects(name):
    """The effects that give a creature a trait: its badge, and its type list if
    the trait is a creature type."""
    return canonicalize_trait_effects([_trait_effect(name, "add_item")])


def tradition_trait_effects(target):
    """Give the abilities at target the creature's own tradition trait, if it has one."""
    return [
        {
            "conditional": f"$.creature_type.traits{name_filter(name)} != null",
            "target": f"{target}.traits",
            "operation": "add_item",
            "item": trait_item(name),
        }
        for name in ("Arcane", "Divine", "Occult", "Primal")
    ]


def enrich_change(raw_json_str, source_name):
    """Enrich a single change record.

    Args:
        raw_json_str: JSON string of the raw change object
        source_name: The template/family name (for context)

    Returns:
        (enriched_json_str, extraction_method) or (None, None) if no enrichment possible
    """
    change = json.loads(raw_json_str)
    text = change.get("text", "")
    if not text.strip():
        return None, None

    # Adjustments table context (stored by population pass)
    adjustments = change.get("_adjustments")

    category = _categorize_change_text(text)
    if category == "unknown":
        return None, None

    enriched = {
        "change_category": category,
    }

    links = change.get("links")
    abilities = change.get("abilities")
    # TraitLookupError propagates to the caller (bin/pf2_enrich_changes),
    # which records the distinct unknown_trait review reason — a garbage
    # badge must never ship, and the triage reason must not be conflated
    # with unknown_category regex gaps.
    effects = _build_effects(text, category, source_name, adjustments, links, abilities=abilities)
    if effects:
        enriched["effects"] = effects

    return json.dumps(enriched, sort_keys=True, ensure_ascii=False), "regex"


def _categorize_change_text(text):
    """Auto-categorize a change based on its text content."""
    t = text.lower()
    if not t.strip():
        return "unknown"
    # Order matters — more specific patterns first
    # choice_bounds catches pools phrased without "following" — Primeval
    # Cryptid's "gain two abilities from the list below"
    if "following abilit" in t or "following optional abilit" in t or choice_bounds(text):
        return "abilities"
    if any(w in t for w in ["darkvision", "low-light vision", "scent", "tremorsense"]):
        return "senses"
    if "trait" in t and (
        "add the" in t
        or "replace the" in t
        or "gains the" in t
        or "gain the" in t
        or "and plant trait" in t
        or "loses the" in t
        or "rarity" in t
    ):
        return "traits"
    if "immunit" in t:
        return "immunities"
    if "weakness" in t:
        # "Increase its HP by the amount shown on the table. ...to compensate
        # for the creature's weakness to silver" is an HP change (werecreature);
        # the weakness itself is its own change.
        return "hit_points" if _TABLE_HP_LEAD.match(t) else "weaknesses"
    if "resistance" in t:
        return "resistances"
    if "language" in t:
        return "languages"
    # Check combat_stats before hit_points since some changes mention both
    if (
        (re.search(r"\bac\b", t) or "attack" in t or "saving throw" in t)
        and ("increase" in t or "decrease" in t)
        and ("hp" in t or "hit point" in t)
    ):
        return "combat_stats"
    if "hit point" in t or " hp " in t or "\u2019s hp" in t or "'s hp" in t or t.endswith("hp"):
        return "hit_points"
    if "speed" in t and (
        "fly" in t
        or "swim" in t
        or "burrow" in t
        or "climb" in t
        or "change" in t
        or "highest" in t
        or "gains" in t
        or "increase" in t
        or "decrease" in t
        or "reduce" in t
    ):
        return "speed"
    # \bac\b: substring matching routed "reACh" texts here, hiding their
    # real category (Primeval Cryptid's size increase).
    if (re.search(r"\bac\b", t) and ("increase" in t or "decrease" in t)) or (
        "attack modifier" in t and ("increase" in t or "decrease" in t)
    ):
        return "combat_stats"
    # spell stat adjustments are combat_stats, not the "spells" category
    # ("Increase spell DCs and spell attack rolls by 2" — previously only
    # reached combat_stats via the "ac"-in-"attack" substring accident)
    if re.search(r"spell (?:dcs?|attack)", t) and ("increase" in t or "decrease" in t):
        return "combat_stats"
    if "damage" in t and (
        "strike" in t or "change" in t or "physical" in t or "increase" in t or "decrease" in t
    ):
        return "damage"
    if "size" in t and (
        "change" in t
        or "reduce" in t
        or "increase" in t
        or "becomes" in t
        or "one size" in t
        or "smaller" in t
    ):
        return "size"
    if re.search(r"['\u2019]s level by \d", t) and ("increase" in t or "decrease" in t):
        # any possessive subject: creature's, spellcaster's, dragon's, ...
        return "level"
    if (
        "perception" in t or "saving throw" in t or "fortitude" in t or "reflex" in t or "will" in t
    ) and ("increase" in t or "decrease" in t):
        return "combat_stats"
    if "skill" in t or "deception" in t or "stealth" in t or "athletics" in t:
        return "skills"
    if "spell" in t or "innate" in t or "cantrip" in t:
        return "spells"
    if (
        "strike" in t
        or "claw" in t
        or "fist" in t
        or "jaws" in t
        or "fangs" in t
        or "unarmed" in t
        or "versatile" in t
        or "reach" in t
    ):
        return "strikes"
    if "attack" in t and ("increase" in t or "decrease" in t or "modifier" in t):
        return "combat_stats"
    if "intelligence" in t or "wisdom" in t or "charisma" in t or "strength" in t:
        return "attributes"
    if "item" in t and ("remove" in t or "add" in t):
        return "gear"
    if "ability" in t and ("add" in t or "gains" in t or "paralysis" in t):
        return "abilities"
    return "unknown"


def _build_choose_skill_selection(text):
    """'Choose an Intelligence-, Wisdom-, or Charisma-based skill... The
    creature gains the official bully ability for that skill.' — the skill
    is the GM's pick; surface a choose_skill selection the engine templates
    into the granted ability (Corrupt). Checked before category dispatch:
    these texts categorize as ability grants."""
    t = text.lower()
    m = re.search(r"choose an? [^.;]*?skill.+?gains the (\w[\w\s]*?) ability for that skill", t)
    if not m:
        return None
    ability = m.group(1).strip().title()
    return [
        {
            "target": "$.interaction_abilities",
            "operation": "select",
            "selection": {
                "type": "select",
                "action": "choose_skill",
                "min": 1,
                "max": 1,
                "description": text.strip(),
                "options": [
                    {
                        "name": ability,
                        "effects": [
                            {
                                "operation": "add_items",
                                "source": f"$.abilities{name_filter(ability)}",
                                "target": "$.interaction_abilities",
                            }
                        ],
                    }
                ],
            },
        }
    ]


def _build_effects(text, category, source_name, adjustments=None, links=None, abilities=None):
    """Build effects for a categorized change."""
    choose_skill = _build_choose_skill_selection(text)
    if choose_skill:
        return choose_skill
    if category == "abilities":
        return _build_ability_effects(abilities, text)
    elif category == "immunities":
        return _build_immunity_effects(text)
    elif category == "languages":
        return _build_language_effects(text)
    elif category == "traits":
        return [
            *_build_trait_effects(text, links),
            *_gained_language_effects(text),
            *_level_weakness_effects(text),
        ]
    elif category == "size":
        return _build_size_effects(text)
    elif category == "senses":
        return _build_sense_effects(text)
    elif category == "attributes":
        return _build_attribute_effects(text)
    elif category == "level":
        return _build_level_effects(text)
    elif category == "combat_stats":
        return _build_combat_stat_effects(text, source_name)
    elif category == "damage":
        return _build_damage_effects(text, source_name)
    elif category == "hit_points":
        return _build_hit_points_effects(text, adjustments)
    elif category == "speed":
        return _build_speed_effects(text)
    elif category == "skills":
        return _build_skill_effects(text)
    elif category == "spells":
        return _build_spell_effects(text)
    elif category == "strikes":
        return _build_strike_effects(text)
    elif category in ("weaknesses", "resistances"):
        return _build_defense_effects(text, category, adjustments)
    elif category == "gear":
        return [
            {
                "target": "$.statistics.gear",
                "operation": "select",
                "selection": {"type": "select", "action": "remove", "description": text},
            }
        ]
    return []


_ABILITIES_FALLBACK_TARGET = CATEGORY_TARGETS["automatic"]


def name_filter(name, field="name"):
    """JSONPath filter selecting the item whose `field` equals `name`."""
    escaped = name.replace("\\", "\\\\").replace("'", "\\'")
    return f"[?(@.{field}=='{escaped}')]"


# Choose-from pool phrasings -> (min, max) bounds; max None = pool size.
# Descriptions carry the verbatim rules text, so nuances like Mutant's
# "not including unusual bane" reach the person making the choice.
_WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}

_CHOICE_BOUNDS = (
    (
        re.compile(r"one or both of the following(?:\s+optional)?\s+abilit", re.I),
        lambda m: (0, 2),
    ),
    (
        re.compile(r"either have all \w+ the following abilit", re.I),
        lambda m: (2, None),
    ),
    (
        re.compile(r"gains? (one|two|three|four|five) abilit\w* from the list below", re.I),
        lambda m: (
            _WORD_NUMBERS[m.group(1).lower()],
            1 if _WORD_NUMBERS[m.group(1).lower()] == 1 else None,
        ),
    ),
)


# Section intros that unconditionally grant their abilities, vs choose-from
# pools, which the engine must never auto-apply. Modal wording ("may/can/might
# gain the following abilities") is a choice, not a grant, and stays pooled.
GRANTS_ABILITIES = re.compile(
    r"(?<!\bmay )(?<!\bcan )(?<!\bmight )(?<!\bmay also )(?<!\bcan also )(?<!\bmight also )"
    r"\bgains?\s+the\s+"
    r"(?:following\s+abilit|abilities\s+listed\s+below)",
    re.IGNORECASE,
)


def choice_bounds(text):
    """(min, max) for a choose-from ability pool intro, or None.

    THE single source of truth for choice detection: the parser's
    section-to-change conversion delegates here, so a section can only
    become a choice change if enrichment can bound it — a detector/bounds
    mismatch (a choice pool falling through to flat, auto-applied
    add_items) is impossible by construction. max None = pool size.
    """
    for pat, bounds in _CHOICE_BOUNDS:
        m = pat.search(text or "")
        if m:
            return bounds(m)
    return None


def _build_ability_effects(abilities, text=None):
    """Emit placement effects for a change's abilities.

    Granting changes get one add_items per ability, routed by category.
    Choose-from pools (see _CHOICE_BOUNDS) get a single select effect whose
    options are those same add_items — the engine surfaces selects as
    user-choice descriptors and never auto-applies them.

    Without parsed abilities we keep the legacy blanket target so callers
    that only have the raw text still get some placement.
    """
    if not abilities:
        return [
            {
                "target": _ABILITIES_FALLBACK_TARGET,
                "operation": "add_items",
                "source": "$.changes[*].abilities",
            }
        ]
    effects = []
    for ability in abilities:
        name = ability.get("name")
        assert name, f"Ability missing required 'name' field: {ability!r}"
        target = ability_target(ability)
        effects.append(
            {
                "target": target,
                "operation": "add_items",
                "source": f"$.changes[*].abilities{name_filter(name)}",
                "names": [name],
            }
        )
    bounds = choice_bounds(text)
    if bounds is None:
        return effects
    lo, hi = bounds
    return [
        {
            "target": _ABILITIES_FALLBACK_TARGET,
            "operation": "select",
            "selection": {
                "type": "select",
                "min": lo,
                "max": hi if hi is not None else len(effects),
                "options": effects,
                "description": (text or "").strip(),
            },
        }
    ]


def _extract_names_from_text(text, after_marker):
    """Extract comma-separated names from text after a marker phrase."""
    t = text.lower()
    idx = t.find(after_marker)
    if idx < 0:
        return []
    rest = text[idx + len(after_marker) :].strip()
    # If there's a colon (e.g., "weaknesses, with a value...: force, ghost touch"),
    # use everything after the colon as the actual name list
    if ":" in rest:
        rest = rest[rest.index(":") + 1 :].strip()
    if ". " in rest:
        rest = rest[: rest.index(". ")]
    rest = rest.rstrip(".")
    return [n.strip().strip("*") for n in rest.split(",") if n.strip()]


_ONE_IMMUNITY = re.compile(r"(?:- )?Add immunity to (\w+)\.")
# Phantom (255, 455)
_INCORPOREAL_DEFENSES = re.compile(
    r"\w+ gain immunity to ((?:[a-z]+, )*[a-z]+), and precision damage and resistance to all damage "
    r"\(except ([a-z, ]+; double resistance vs\. non-magical)\) from being incorporeal\."
)


def _build_immunity_effects(text):
    names = _extract_names_from_text(text, "immunities:")
    return [_immunity_effect(name) for name in names] or immunity_to_effects(text)


def immunity_to_effects(text):
    """Effects of a change that says "immunity to". New wording raises: a part of the
    list must not pass for all of it."""
    plain = plain_text(text)
    if "immunity to" not in plain.lower():
        return []
    if match := _ONE_IMMUNITY.fullmatch(plain):
        return [_immunity_effect(match[1])]
    match = _INCORPOREAL_DEFENSES.fullmatch(plain)
    if not match:
        raise UnmodelledChangeError(f"immunity to: {plain!r}")
    effects = [_immunity_effect(name) for name in [*match[1].split(", "), "precision"]]
    resistance = {
        "type": "stat_block_section",
        "subtype": "resistance",
        "name": "all damage",
        "modifiers": [
            {
                "type": "stat_block_section",
                "subtype": "modifier",
                "name": f"except {match[2]}",
            }
        ],
    }
    # The books print no amount for the family. The creature's level is Devon's
    # reading of the published phantoms, 2026-12-27.
    effects.append(
        {
            "target": "$.defense.hitpoints[*].resistances",
            "operation": "add_item",
            "item": resistance,
            "value_from": "$.creature_type.level",
            "minimum": 1,
        }
    )
    return effects


def _immunity_effect(name):
    return {
        "target": "$.defense.hitpoints[*].immunities",
        "operation": "add_item",
        "item": {"type": "stat_block_section", "subtype": "immunity", "name": name},
    }


def _language_effect(name):
    return {
        "target": "$.statistics.languages.languages",
        "operation": "add_item",
        "item": build_object("stat_block_section", "language", name),
    }


def _gained_language_effects(text):
    """The language in "They gain the undead trait and the Necril language"."""
    text = plain_text(text)
    if not re.search(r"\bgains?\b[^.]*\blanguage", text, re.IGNORECASE):
        return []
    # The whole change must read this way, so that nothing in it is dropped
    m = re.fullmatch(
        r"\W*They gain the \w+(?: and \w+)? traits?,? (?:and|as well as) the (\w+) language\W*",
        text,
    )
    assert m, f"new language wording {text!r}"
    return [_language_effect(m[1])]


# GM Core 119, "Resistances and Weaknesses": level: (maximum, minimum)
_WEAKNESS_TABLE = {
    -1: (1, 1),
    0: (3, 1),
    1: (3, 2),
    2: (5, 2),
    3: (6, 3),
    4: (7, 4),
    5: (8, 4),
    6: (9, 5),
    7: (10, 5),
    8: (11, 6),
    9: (12, 6),
    10: (13, 7),
    11: (14, 7),
    12: (15, 8),
    13: (16, 8),
    14: (17, 9),
    15: (18, 9),
    16: (19, 9),
    17: (19, 10),
    18: (20, 10),
    19: (21, 11),
    20: (22, 11),
    21: (23, 12),
    22: (24, 12),
    23: (25, 13),
    24: (26, 13),
}


def _level_weakness_effects(text):
    """The weaknesses in "gains the wood trait, as well as weakness to fire and
    mental based on its level" (Woodblessed, 553).

    The book gives a range for each level, not a value. Halfway, rounded down, is
    Devon's reading, 2026-12-28: it gives the printed 7 of Ruzadoya's Chosen (7).
    Unaasi (11), a unique woodblessed, prints 8 where it gives 10. The table ends
    at level 24; higher levels keep its last value.
    """
    # level_scaling imports this module
    from pfsrd2.enrichment.level_scaling import MAX_LEVEL, level_conditional

    plain = plain_text(text)
    if not re.search(r"\bweakness(?:es)? to\b", plain, re.IGNORECASE):
        return []
    match = re.search(
        r"\btraits?, as well as weakness to (\w+) and (\w+) based on its level"
        r"(?: \(GM Core 119\))?\.$",
        plain,
    )
    if not match:
        raise UnmodelledChangeError(f"weakness to: {plain!r}")
    bands = [
        (value, [level for level, _ in rows])
        for value, rows in itertools.groupby(
            ((level, sum(ends) // 2) for level, ends in _WEAKNESS_TABLE.items()),
            key=lambda row: row[1],
        )
    ]
    bands[-1][1].append(MAX_LEVEL)
    return [
        {
            "conditional": level_conditional(levels[0], levels[-1]),
            "target": "$.defense.hitpoints[*].weaknesses",
            "operation": "add_item",
            "item": build_object("stat_block_section", "weakness", name, {"value": value}),
        }
        for name in match.groups()
        for value, levels in bands
    ]


def _build_language_effects(text):
    t = text.lower()
    effects = []
    m = re.search(r"add (?:the )?(.+?)(?:\s+language)", t)
    if m:
        lang_text = m.group(1)
        langs = re.split(r"\s+and\s+|,\s*", lang_text)
        effects = [_language_effect(name) for lang in langs if (name := lang.strip().title())]
    if not effects:
        m = re.search(r"add (\w+)\.", t)
        if m:
            cond = None
            if "if it has any languages" in t:
                cond = "$.statistics.languages.languages != null"
            eff = _language_effect(m.group(1).strip().title())
            if cond:
                eff["conditional"] = cond
            effects.append(eff)
    return effects


def _extract_trait_names_regex(t):
    """Extract single-word trait names from text using regex.

    Only extracts clean single-word names to avoid sentence fragments.
    Multi-word patterns like 'either the amphibious or aquatic' are
    handled by splitting on known connectors.
    """
    names = []
    # "add the X and Y traits" or "gains the X and Y traits"
    m = re.search(r"(?:add|gains?) the (.+?) traits?[,.\s]", t)
    if m:
        trait_text = m.group(1)
        # Split on connectors, then validate each word
        parts = re.split(r",\s*(?:and\s+)?|\s+and\s+|\s+or\s+", trait_text)
        for part in parts:
            # Extract only the last word (the actual trait name)
            # e.g. "optionally the mindless" → "mindless"
            # e.g. "either the amphibious" → "amphibious"
            words = part.strip().split()
            if words:
                candidate = words[-1].strip()
                # Skip noise words and multi-word fragments
                if candidate and candidate not in (
                    "the",
                    "and",
                    "or",
                    "trait",
                    "traits",
                    "optionally",
                    "either",
                    "usually",
                ):
                    names.append(candidate.title())
    return names


def _classify_optional_traits(text, trait_names):
    """Identify which traits are optional or part of a choice group.

    Returns (optional_set, choice_set) where each is a set of lowercased names.
    - optional: "optionally the mindless trait" → mindless is optional
    - choice: "either the amphibious or aquatic trait" → both are choices
    """
    t = text.lower()
    optional = set()
    choice = set()

    # "optionally, the X trait" or "optionally the X trait"
    for m in re.finditer(r"optional(?:ly)?[,]?\s+(?:the\s+)?(\w+)", t):
        candidate = m.group(1).title()
        if candidate.lower() in {n.lower() for n in trait_names}:
            optional.add(candidate.lower())

    # "either the X or Y trait"
    # NOTE: only handles exactly 2 choices. A 3-way "either X, Y, or Z"
    # pattern would need a more complex regex. No current templates use 3-way.
    m = re.search(r"either\s+(?:the\s+)?(\w+)\s+or\s+(\w+)", t)
    if m:
        for g in (m.group(1), m.group(2)):
            candidate = g.title()
            if candidate.lower() in {n.lower() for n in trait_names}:
                choice.add(candidate.lower())

    return optional, choice


_STRIKE_TRAIT_TARGET = "$.offense.offensive_actions[*].attack.traits"
_MELEE_ATTACK = "$.offense.offensive_actions[?(@.attack.attack_type=='melee')].attack"
_MELEE_TRAIT_TARGET = f"{_MELEE_ATTACK}.traits"


def _build_strike_trait_effects(text):
    """Effects for 'Strikes gain the X trait' sentences: the traits belong on
    the attacks, not the creature badge row (Phantom: 'Their Strikes gain the
    magical trait (and the finesse trait, for melee Strikes)'). A trait inside
    a parenthetical qualified 'for melee Strikes' only lands on melee attacks.
    """
    t = text.lower()
    melee_spans = [m.span() for m in re.finditer(r"\([^)]*for melee strikes?[^)]*\)", t)]

    def in_melee(pos):
        return any(a <= pos < b for a, b in melee_spans)

    effects = []
    # list items must be joined by explicit separators (", ", " and ",
    # ", and ") so the lazy repetition cannot swallow sentence words
    # ("the creature's strikes gain the magical")
    for m in re.finditer(r"the ((?:[a-z'-]+)(?:(?:, | and |, and )[a-z'-]+)*?) traits?\b", t):
        for name in re.split(r",| and ", m.group(1)):
            name = name.strip()
            if not name or name == "the":
                continue
            effects.append(
                {
                    "target": _MELEE_TRAIT_TARGET if in_melee(m.start()) else _STRIKE_TRAIT_TARGET,
                    "operation": "add_item",
                    "item": trait_item(name),
                }
            )
    return effects


_TRAIT_VERB = re.compile(r"\b(gains?|adds?|has|have|loses?|removes?)\b")


def _trait_mention(t, name):
    """The mention of `name` inside a "the X[, Y and Z] trait(s)" list, else
    its first mention. In "if the creature was an animal, it loses the animal
    trait" the first "animal" is the condition, not the trait being lost."""
    n = re.escape(name)
    return re.search(rf"\b{n}\b(?=(?:(?:, |,? and |,? or )[\w-]+)*\s+traits?\b)", t) or re.search(
        rf"\b{n}\b", t
    )


def _trait_operation(t, name):
    """add_item or remove_item from the verb nearest before the trait's
    mention (see _trait_mention). One verb for the whole change inverted mixed
    sentences: sporeborn "gains the fungus ... traits ... Remove any traits
    that represent its life" removed every trait it gains (PFSRD2-Parser-rx0c)."""
    m = _trait_mention(t, name)
    verbs = _TRAIT_VERB.findall(t[: m.start()] if m else t)
    if verbs and verbs[-1].startswith(("lose", "remove")):
        return "remove_item"
    return "add_item"


_IF_CLAUSE = re.compile(r"\s*-?\s*if (?:the (?:base )?creature|it) (?:was|is|has) ([^,.]*),")


def _trait_gate(t, name):
    """(is_gate_subject, conditional) for a trait inside an "If the creature
    was an X, ..." sentence. The trait named in the condition itself is the
    gate, not an effect ("If the creature has the aquatic trait, remove it").
    A trait after the comma is gated on the condition's trait being present.
    A condition that is not exactly one known trait raises, so the record is
    reviewed instead of shipping an ungated or mis-gated effect."""
    m = _trait_mention(t, name)
    if not m:
        return False, None
    start = t.rfind(". ", 0, m.start()) + 1 if ". " in t[: m.start()] else 0
    cm = _IF_CLAUSE.match(t, start)
    if not cm:
        return False, None
    if m.start() < cm.end():
        return True, None
    phrase = cm.group(1).strip()
    gate = re.sub(r" traits?$", "", re.sub(r"^(?:an?|the) ", "", phrase))
    if not re.fullmatch(r"[a-z-]+", gate) or gate == "not":
        raise UnmodelledChangeError(f"condition {phrase!r} is not one trait")
    gate = gate.title()
    tgt = _trait_target(gate)
    if tgt == _BADGE:
        trait_item(gate)  # TraitLookupError when it is no trait at all
    # creature_types holds strings; the badge array holds trait objects
    match = "@" if tgt.endswith("creature_types") else "@.name"
    return False, f"{tgt}[?({match}=='{gate}')] != null"


def _collect_trait_names(t, trait_links):
    """Trait names from Traits links first, then the regex, deduplicated."""
    names = []
    for name in [
        l.get("name", "").strip().title() for l in trait_links
    ] + _extract_trait_names_regex(t):
        if name and name.lower() not in {n.lower() for n in names}:
            names.append(name)
    # "Increase the creature's rarity to uncommon if it was common": rarity
    # words there are rarity steps, not traits to add or remove.
    if "rarity" in t:
        names = [n for n in names if n.lower() not in _RARITY_TRAITS]
    return names


def _build_trait_effects(text, links=None):
    effects = []
    t = text.lower()

    # Strike-subject grants route to attack traits, never the badge row.
    if re.search(r"\bstrikes? gains?\b", t):
        return _build_strike_trait_effects(text) + _moral_axis_effects(t)

    # Use links with game-obj="Traits" when available — these are authoritative
    # and avoid the sentence fragment problem (pfsrd2-bfy)
    all_links = links or []
    trait_links = [l for l in all_links if l.get("game-obj") == "Traits"]

    # Flag non-Traits links that look like they should be trait links
    # (e.g., "vampire" linking to MonsterFamilies instead of Traits)
    _NOISE_GAME_OBJS = {"Sources", "Languages", "Rules"}
    for link in all_links:
        game_obj = link.get("game-obj", "")
        if game_obj != "Traits" and game_obj not in _NOISE_GAME_OBJS:
            name = link.get("name", "")
            print(
                f"WARNING: trait change has non-Traits link: {name!r} "
                f"(game-obj={game_obj!r}) — possible HTML bug",
                file=sys.stderr,
            )

    m = re.search(r"replace the (\w+) trait with the (\w+) trait", t)
    if m:
        old_name = m.group(1).title()
        new_name = m.group(2).title()
        effects.append(
            {
                "target": _trait_target(old_name),
                "operation": "remove_item",
                "name": old_name,
            }
        )
        effects.append(_trait_effect(new_name, "add_item"))
        # "...and add the amphibious trait" tail (Athamaru) — every extra
        # trait added in the same sentence
        seen_tail = {new_name, old_name}
        for extra in re.findall(r"and adds? the (\w+) trait", t):
            name = extra.title()
            if name not in seen_tail:
                seen_tail.add(name)
                effects.append(_trait_effect(name, "add_item"))

    if not effects and ("add" in t or "gain" in t):
        # Collect all trait names from links + regex
        all_trait_names = _collect_trait_names(t, trait_links)

        # Classify each trait as mandatory, optional, or choice
        optional_traits, choice_traits = _classify_optional_traits(t, all_trait_names)

        for name in all_trait_names:
            nl = name.lower()
            tgt = _trait_target(name)
            if nl in choice_traits:
                continue  # Handled below as a select group
            elif nl in optional_traits:
                effects.append(
                    {
                        "target": tgt,
                        "operation": "select",
                        "selection": {
                            "type": "select",
                            "min": 0,
                            "max": 1,
                            "options": [_trait_effect(name, "add_item")],
                            "description": f"optionally add {name}",
                        },
                    }
                )
            else:
                is_gate, cond = _trait_gate(t, nl)
                if is_gate:
                    continue
                eff = _trait_effect(name, _trait_operation(t, nl))
                if cond:
                    eff["conditional"] = cond
                effects.append(eff)

        # Add choice group if any (e.g., "either amphibious or aquatic")
        if choice_traits:
            choice_names = [n for n in all_trait_names if n.lower() in choice_traits]
            # Use first choice name's target for the group
            group_tgt = _trait_target(choice_names[0])
            effects.append(
                {
                    "target": group_tgt,
                    "operation": "select",
                    "selection": {
                        "type": "select",
                        "min": 1,
                        "max": 1,
                        "options": [_trait_effect(n, "add_item") for n in choice_names],
                        "description": f"choose one of: {', '.join(choice_names)}",
                    },
                }
            )

    if not effects:
        m = re.search(r"add the (\w+) trait", t)
        if m:
            effects.append(_trait_effect(m.group(1).title(), "add_item"))

    m = re.search(r"(?:if .+?has the|remove the) (\w+) trait,?\s*remove", t)
    if m:
        tname = m.group(1).title()
        effects.append(
            {
                "target": _trait_target(tname),
                "operation": "remove_item",
                "name": tname,
                "conditional": f"{_trait_target(tname)}[?(@ == '{tname}')]",
            }
        )

    m = re.search(r"replace the (.+?) traits? with the$", t)
    if m and not effects:
        for trait in re.split(r"\s+and\s+|,\s*", m.group(1)):
            tname = trait.strip().title()
            effects.append(
                {
                    "target": _trait_target(tname),
                    "operation": "remove_item",
                    "name": tname,
                }
            )

    m = re.match(r"^-?\s*([\w\s,]+(?:\s+and\s+[\w\s]+)+)\s+traits?\.", t)
    if m and "replace" not in t and "add" not in t and not effects:
        for trait in re.split(r"\s+and\s+|,\s*", m.group(1)):
            tname = trait.strip().title()
            effects.append(
                {
                    "target": _trait_target(tname),
                    "operation": "add_item",
                    "name": tname,
                }
            )

    m = re.search(r"loses the (\w+) trait.+?gains the (\w+) trait", t)
    if m and not effects:
        old_name = m.group(1).title()
        new_name = m.group(2).title()
        effects.append(
            {
                "target": _trait_target(old_name),
                "operation": "remove_item",
                "name": old_name,
            }
        )
        effects.append(_trait_effect(new_name, "add_item"))

    effects = canonicalize_trait_effects(effects)
    if "rarity" in t and re.search(r"\b(?:increase|raise)", t):
        # first: the engine runs target+operation groups in first-seen
        # order, and the Uncommon->Rare swap must run before any badge add
        # group, or a Common creature steps twice
        effects = _raise_rarity() + effects
    return _gated_removals_last(effects) + _moral_axis_effects(t)


_BECOMES_EVIL = re.compile(
    r"\s*(?:<li>)?(?:it|a \w+) gains the \w+(?:, \w+)*(?:,? and \w+)? traits?,? and "
    r"(?:it )?(?P<hedge>usually |almost always )?becomes evil\."
)


def _moral_axis_effects(t):
    """The creature "becomes evil", said outright. "Usually becomes evil" and
    "almost always becomes evil" set nothing; other wordings go to review
    (PFSRD2-Parser-953g)."""
    sentences = re.findall(r"[^.]*\bbecomes (?:\w+ )?evil\b[^.]*\.?", t)
    if not sentences:
        return []
    m = _BECOMES_EVIL.fullmatch(sentences[0])
    if not m or len(sentences) > 1:
        raise UnmodelledChangeError(f"alignment change: {' '.join(sentences)}")
    return [] if m["hedge"] else [becomes_evil_effect()]


def becomes_evil_effect():
    """Sets the good or evil part of the alignment and keeps the lawful or chaotic part."""
    evil = trait_item("Evil")
    return {
        "operation": "set_moral_axis",
        "target": "$.creature_type.alignment",
        "value": evil["name"],
        "item": evil,
    }


_RARITY_ORDER = ("Uncommon", "Rare", "Unique")


def _badge_is(name, present=True):
    return f"{_BADGE}[?(@.name=='{name}')] {'!=' if present else '=='} null"


_NO_RARITY_BADGE = " && ".join(_badge_is(r, False) for r in _RARITY_ORDER)


def _set_rarity(rarity):
    """A creature becomes `rarity` unless it is already rarer. Creatures carry
    rarity twice: the $.creature_type.rarity string and a badge (none for
    Common), and the engine syncs neither, so both are written here. Engine
    conditionals compare numbers and nulls only, so every test is on badge
    presence, never on the rarity string."""
    rank = _RARITY_ORDER.index(rarity)
    effects = [
        {
            "operation": "replace",
            "target": f"{_BADGE}[?(@.name=='{lower}')]",
            "value": trait_item(rarity),
        }
        for lower in _RARITY_ORDER[:rank]
    ]
    effects.append(
        {
            "operation": "add_item",
            # no rarity badge at all: a lower one is swapped above and a
            # higher one stays, so this holds in whichever order the engine's
            # target+operation groups run
            "conditional": _NO_RARITY_BADGE,
            "target": _BADGE,
            "item": trait_item(rarity),
        }
    )
    effects.append(
        {
            "operation": "replace",
            "conditional": _badge_is(rarity),
            "target": "$.creature_type.rarity",
            "value": rarity,
        }
    )
    return effects


def _raise_rarity():
    """'Increase the creature's rarity to uncommon if it was common or rare if
    it was uncommon': Uncommon becomes Rare, Common becomes Uncommon, and Rare
    or Unique stay. The badge swap runs before the add so a creature steps
    once, and the string replaces key off the new badge."""
    return [
        {
            "operation": "replace",
            "target": f"{_BADGE}[?(@.name=='Uncommon')]",
            "value": trait_item("Rare"),
        },
        {
            "operation": "add_item",
            "conditional": _NO_RARITY_BADGE,
            "target": _BADGE,
            "item": trait_item("Uncommon"),
        },
        {
            "operation": "replace",
            "conditional": _badge_is("Rare"),
            "target": "$.creature_type.rarity",
            "value": "Rare",
        },
        {
            "operation": "replace",
            "conditional": _badge_is("Uncommon"),
            "target": "$.creature_type.rarity",
            "value": "Uncommon",
        },
    ]


def _rarity_effects(effects):
    """Expand a plain rarity-badge add into a full rarity change. Idempotent:
    an already expanded add carries _set_rarity's own conditional."""
    out = []
    for eff in effects:
        name = (eff.get("item") or {}).get("name", "")
        if eff["operation"] == "add_item" and eff["target"] == _BADGE and name in _RARITY_ORDER:
            if eff.get("conditional") == _NO_RARITY_BADGE:
                out.append(eff)
                continue
            if eff.get("conditional"):
                raise UnmodelledChangeError(f"conditional rarity add: {eff['conditional']}")
            out.extend(_set_rarity(name))
        else:
            out.append(eff)
    return out


def _gated_removals_last(effects):
    """The engine checks each conditional against the creature as already
    patched, in effect order. "If it was an animal, it loses the animal trait
    and gains the beast trait" must add Beast before the removal deletes the
    Animal its gate tests, and drop the Animal badge before the type."""
    gated = [e for e in effects if e["operation"] == "remove_item" and e.get("conditional")]
    # the badge removal before the type-list removal its gate reads
    gated.sort(key=lambda e: e["target"] != _BADGE)
    return [e for e in effects if e not in gated] + gated


def canonicalize_trait_effects(effects):
    """Shared trait-effect canonicalizer: mirror + badge objects.

    - Every remove_item on the type list gets a mirrored badge removal
      (delegates to _mirror_creature_type_removals).
    - Every add_item on the type list gets a mirrored badge ADD carrying the
      full canonical trait object (trait_item) — parsed creatures keep the
      two arrays in lockstep, and the badge row is what the display renders:
      without the mirror, Catfolk/Amphibious/Athamaru adds were invisible.
    - A badge-array add_item written with only a name (hand-written
      overrides) is upgraded to carry the canonical item.

    Applied by the regex extractor AND by override seeding, so both
    encoding channels produce identical shapes.
    """
    upgraded = []
    for eff in effects:
        if (
            eff.get("operation") == "add_item"
            and eff.get("target") == _BADGE
            and eff.get("name")
            and not eff.get("item")
        ):
            eff = dict(eff)
            eff["item"] = trait_item(eff.pop("name"))
        upgraded.append(eff)

    mirrored = []
    badge_adds = {
        (e.get("item") or {}).get("name", "").lower()
        for e in upgraded
        if e.get("operation") == "add_item" and e.get("target") == _BADGE
    }
    for eff in upgraded:
        mirrored.append(eff)
        if (
            eff.get("operation") == "add_item"
            and eff.get("target") == "$.creature_type.creature_types"
            and eff.get("name")
            and eff["name"].lower() not in badge_adds
        ):
            mirror = {
                "target": _BADGE,
                "operation": "add_item",
                "item": trait_item(eff["name"]),
            }
            if "conditional" in eff:
                mirror["conditional"] = eff["conditional"]
            mirrored.append(mirror)
            badge_adds.add(eff["name"].lower())
    return _rarity_effects(_mirror_creature_type_removals(mirrored))


def _mirror_creature_type_removals(effects):
    """Insert a $.creature_type.traits removal after each creature-type removal.

    Creature types appear in two arrays in the creature schema: the type list
    ($.creature_type.creature_types) and the displayed trait badges
    ($.creature_type.traits). A removal that only touches the type list leaves
    a stale badge on the rendered stat block, so every remove_item on the type
    list gets a mirrored remove_item on the badge array. A conditional removal
    carries the same conditional — parsed creatures keep the two arrays in
    lockstep, so both fire (or don't) under the same predicate. Additions
    are not mirrored here: badge-array adds carry full trait objects via
    _trait_effect, and type-list adds are handled downstream.
    """
    mirrored = []
    badge_removes = {
        str(e.get("name", "")).lower()
        for e in effects
        if e.get("operation") == "remove_item" and e.get("target") == _BADGE
    }
    for eff in effects:
        mirrored.append(eff)
        if (
            eff.get("operation") == "remove_item"
            and eff.get("target") == "$.creature_type.creature_types"
            and str(eff.get("name", "")).lower() not in badge_removes
        ):
            mirror = {
                "name": eff["name"],
                "operation": "remove_item",
                "target": _BADGE,
            }
            if "conditional" in eff:
                mirror["conditional"] = eff["conditional"]
            mirrored.append(mirror)
            badge_removes.add(str(eff.get("name", "")).lower())
    return mirrored


def _build_size_effects(text):
    t = text.lower()
    m = re.search(r"(?:change size to|reduce .+ size to|becomes?) (\w+)", t)
    if m:
        return [
            {"target": "$.creature_type.size", "operation": "replace", "value": m.group(1).title()}
        ]
    if "increase" in t and "size" in t and "one" in t:
        return [{"target": "$.creature_type.size", "operation": "size_increment", "value": 1}]
    return []


def _build_sense_effects(text):
    effects = []
    t = text.lower()
    if "tremorsense" in t:
        m = re.search(r"tremorsense (\d+) feet", t)
        if m:
            effects.append(
                {
                    "target": "$.senses.special_senses",
                    "operation": "add_item",
                    "item": {
                        "type": "stat_block_section",
                        "subtype": "special_sense",
                        "name": "tremorsense",
                        "range": {
                            "type": "stat_block_section",
                            "subtype": "range",
                            "text": f"{m.group(1)} feet",
                            "range": int(m.group(1)),
                            "unit": "feet",
                        },
                    },
                }
            )
    if "darkvision" in t:
        effects.append(
            {
                "target": "$.senses.special_senses",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "special_sense",
                    "name": "darkvision",
                },
            }
        )
    if "low-light vision" in t:
        effects.append(
            {
                "target": "$.senses.special_senses",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "special_sense",
                    "name": "low-light vision",
                },
            }
        )
    return effects


def _build_attribute_effects(text):
    t = text.lower()
    m = re.search(r"(\w+) modifier is [–-]?(\d+) or lower.+?(?:increase|set) it to [–-]?(\d+)", t)
    if m:
        # Attribute modifiers live at $.statistics.{str,dex,con,int,wis,cha}
        # as plain numbers — $.creature_type.{attr}_modifier exists on no
        # creature, so effects targeting it could never fire (caught by
        # clause verification: Broodpiercer/cryptid Int floors were dead).
        word = m.group(1).lower()
        # (\w+) captures any word before "modifier" — validate the FULL
        # word before truncating, or "internal" maps to the valid-but-wrong
        # $.statistics.int. Fail fast on anything but the six stats.
        assert word in {
            "strength",
            "dexterity",
            "constitution",
            "intelligence",
            "wisdom",
            "charisma",
        }, f"attribute threshold clause names unknown stat {m.group(1)!r}: {text!r}"
        attr = word[:3]
        threshold = -int(m.group(2))
        new_val = -int(m.group(3))
        return [
            {
                "conditional": f"$.statistics.{attr} <= {threshold}",
                "target": f"$.statistics.{attr}",
                "operation": "replace",
                "value": new_val,
            }
        ]
    effects = []
    for m in re.finditer(r"(\w+) modifier of [+–-]?(\d+)", t):
        attr = m.group(1).lower()
        # This branch SCANS mixed prose, so non-attribute modifiers
        # ("Perception modifier of +10") are expected — skip them rather
        # than truncating into a bogus $.statistics.per (same failure
        # class as the threshold branch's dead path).
        if attr not in {
            "strength",
            "dexterity",
            "constitution",
            "intelligence",
            "wisdom",
            "charisma",
        }:
            continue
        prefix = t[max(0, m.start() - 3) : m.start() + len(m.group(0))]
        val = int(m.group(2))
        if "–" in prefix or "-" in prefix[: prefix.find(m.group(2))]:
            val = -val
        effects.append({"target": f"$.statistics.{attr[:3]}", "operation": "replace", "value": val})
    return effects


def _build_level_effects(text):
    t = text.lower()
    m = re.search(r"(increase|decrease) (?:the |its )?[a-z]+['\u2019]s level by (\d+)", t)
    if m:
        direction = 1 if m.group(1) == "increase" else -1
        value = int(m.group(2)) * direction
        return [{"target": "$.creature_type.level", "operation": "adjustment", "value": value}]
    return []


def _build_combat_stat_effects(text, source_name=""):
    t = text.lower()
    effects = []
    # clause-bounded: crossing a clause boundary paired Herexen's
    # "increase ... die" with the "by 2" of its decrease clause
    m = re.search(r"(increase|decrease)[^.;]*?by (\d+)", t)
    if not m:
        _fail_on_a_level(t)
        return []
    direction = 1 if m.group(1) == "increase" else -1
    val = int(m.group(2)) * direction
    # "spell attack roll/modifier" and "spell DCs" are spell-scoped: they
    # must not fan out to melee attack bonuses or non-spell ability DCs
    # (Lich: "Increase spell DCs and spell attack roll by 2"). Strip the
    # spell-scoped phrases, then let the generic gates run on the rest.
    spell_attack = re.search(r"spell attack(?: rolls?| modifiers?| bonus(?:es)?)?", t)
    spell_dc = re.search(r"spell dcs?", t)
    t_generic = re.sub(r"spell attack(?: rolls?| modifiers?| bonus(?:es)?)?", "", t)
    t_generic = re.sub(r"spell dcs?", "", t_generic)
    if spell_attack:
        effects.append(
            {
                "target": "$.offense.offensive_actions[*].spells.spell_attack",
                "operation": "adjustment",
                "value": val,
            }
        )
    if spell_dc:
        effects.append(
            {
                "target": "$.offense.offensive_actions[*].spells.saving_throw.dc",
                "operation": "adjustment",
                "value": val,
            }
        )
    # \bac\b: substring matching would fire on "attACk"
    if re.search(r"\bac\b", t_generic):
        effects.append({"target": "$.defense.ac.value", "operation": "adjustment", "value": val})
    if "attack" in t_generic:
        effects.append(
            {
                "target": "$.offense.offensive_actions[*].attack.bonus.bonuses",
                "operation": "adjustment",
                "value": val,
            }
        )
        if not spell_attack:
            effects.append(
                {
                    "target": "$.offense.offensive_actions[*].spells.spell_attack",
                    "operation": "adjustment",
                    "value": val,
                }
            )
    if re.search(r"\bdcs?\b", t_generic):
        if not spell_dc:
            effects.append(
                {
                    "target": "$.offense.offensive_actions[*].spells.saving_throw.dc",
                    "operation": "adjustment",
                    "value": val,
                }
            )
        effects.append(
            {
                "target": "$.defense.automatic_abilities[*].saving_throw[*].dc",
                "operation": "adjustment",
                "value": val,
            }
        )
        effects.append(
            {
                "target": "$.defense.reactive_abilities[*].saving_throw[*].dc",
                "operation": "adjustment",
                "value": val,
            }
        )
        effects.append(
            {
                "target": "$.offense.offensive_actions[*].ability.saving_throw[*].dc",
                "operation": "adjustment",
                "value": val,
            }
        )
    # Ghost prints "Increase AC, saves, Perception, DCs ..." (521Studios-i5k4)
    if re.search(r"saving throw|\bsaves\b", t_generic):
        for save in ("fort", "ref", "will"):
            effects.append(
                {"target": f"$.defense.saves.{save}.value", "operation": "adjustment", "value": val}
            )
    if "perception" in t_generic:
        effects.append(
            {"target": "$.senses.perception.value", "operation": "adjustment", "value": val}
        )
    if not effects:
        for save_name in ("will", "fort", "ref"):
            # word-bounded: "ref" substring-matched "reflection" (vampire
            # Sunlight), minting a bogus Reflex adjustment
            if re.search(rf"\b{save_name}\b", t_generic):
                effects.append(
                    {
                        "target": f"$.defense.saves.{save_name}.value",
                        "operation": "adjustment",
                        "value": val,
                    }
                )
    if "skill" in t_generic:
        effects.append(
            {"target": "$.statistics.skills[*].value", "operation": "adjustment", "value": val}
        )
    effects.extend(_combat_stat_riders(t, source_name))
    effects.extend(_most_appropriate_attack_select(text))
    return _listed_level_effects(t, m.start(), val) + effects


def _fail_on_a_level(text):
    """Raise if the text names a level, other than to refer to it ("a creature of its level")."""
    rest = re.sub(r"(?:\b(?:(?:for|of|times|based on) (?:its|their)|per|each)|×) level\b", "", text)
    if re.search(r"\blevels?\b", rest):
        raise UnmodelledChangeError(f"level in a combat change: {text!r}")


def _listed_level_effects(t, start, value):
    """The level in "increase its level, ac, attack modifiers, ... by 1" (Woodblessed).

    Goes first: what follows reads the new level.
    """
    raised = re.compile(r"(?:in|de)crease (?:its|their|the \w+['\u2019]s) level,").match(t, start)
    _fail_on_a_level(t[:start] + t[raised.end() :] if raised else t)
    if not raised:
        return []
    return [{"target": "$.creature_type.level", "operation": "adjustment", "value": value}]


# Graveknight: "Increase its attack rolls, ... and skills by 1, its HP by 5,
# and its Strike damage by 1." The lead "by N" covers only the list before
# it; each rider clause carries its own amount (521Studios-1pf6). Its sign
# comes from the nearest verb before it ("increase AC by 1 and decrease its
# maximum HP by 5"). The amount must end its clause, which refuses "by 1d6",
# "by 10%" or "by 5 per level".
_RIDER_AMOUNT = r" by (\d+)(?=[,.;](?!\d)|\s+and\b|\s*$)"
_HP_RIDER = re.compile(r"\b(?:hp|hit points)" + _RIDER_AMOUNT)
_STRIKE_DAMAGE_RIDER = re.compile(r"\bstrike damage" + _RIDER_AMOUNT)
_SIGN_VERB = re.compile(r"\b(increase|raise|decrease|reduce|lower)")


def _rider_value(t, m):
    verbs = _SIGN_VERB.findall(t[: m.start()])
    assert verbs, f"rider without a sign verb: {t!r}"
    sign = 1 if verbs[-1] in ("increase", "raise") else -1
    return int(m.group(1)) * sign


def _combat_stat_riders(t, source_name):
    effects = []
    m = _HP_RIDER.search(t)
    if m:
        effects.append(
            {
                "target": "$.defense.hitpoints[*].hp",
                "operation": "adjustment",
                "value": _rider_value(t, m),
            }
        )
    m = _STRIKE_DAMAGE_RIDER.search(t)
    if m:
        # Strikes only, so no ability.damage twin (unlike "damage of its
        # Strikes and other offensive abilities")
        effects.append(
            {
                "conditional": "default",
                "target": "$.offense.offensive_actions[*].attack.damage",
                "operation": "add_item",
                "item": _damage_adjustment_item(_rider_value(t, m), notes=source_name or None),
            }
        )
    return effects


def _most_appropriate_attack_select(text):
    """Ghost: "Increase the most appropriate melee attack modifier by 4 to become
    ghostly hand ..., and increase all other attack modifiers by 2." Every
    attack gets the 2; which one gets the rest is the user's choice.
    """
    chosen = re.search(r"[^.]*\bmost appropriate melee attack\b[^.]*\.", text, re.IGNORECASE)
    if not chosen:
        return []
    return [
        {
            "target": "$.offense.offensive_actions[*].attack.bonus.bonuses",
            "operation": "select",
            "selection": {"type": "select", "description": chosen[0].strip()},
        }
    ]


# Every spell block but rituals, which are not offensive abilities
_SPELL_NOTES_TARGET = (
    "$.offense.offensive_actions[?(@.spells.spell_type != 'Rituals')].spells.notes"
)


def _build_damage_amount_effects(base, limited, text, source_name):
    """Effects for "increase damage by N", and by M instead for abilities of limited use."""
    effects = []
    direction = 1 if base.group(1) == "increase" else -1
    base_val = int(base.group(2)) * direction
    base_item = _damage_adjustment_item(base_val, notes=source_name or None)
    effects.append(
        {
            "conditional": "default",
            "target": "$.offense.offensive_actions[*].attack.damage",
            "operation": "add_item",
            "item": base_item,
        }
    )
    effects.append(
        {
            "conditional": "$.offense.offensive_actions[*].ability.damage != null && $.offense.offensive_actions[*].ability.frequency == null",
            "target": "$.offense.offensive_actions[*].ability.damage",
            "operation": "add_item",
            "item": base_item,
        }
    )
    assert limited or not re.search(
        r"\binstead\b", text, re.I
    ), f"{source_name}: new wording {text!r}"
    if limited:
        limited_val = int(limited.group(1)) * direction
        limited_notes = f"{source_name}, limited use" if source_name else "limited use"
        limited_item = _damage_adjustment_item(limited_val, notes=limited_notes)
        effects.append(
            {
                "conditional": "$.offense.offensive_actions[*].ability.damage != null && $.offense.offensive_actions[*].ability.frequency != null",
                "target": "$.offense.offensive_actions[*].ability.damage",
                "operation": "add_item",
                "item": limited_item,
            }
        )
        # One note for the whole block, cantrips and slots alike. pfsrd2-display
        # puts it in a comma-separated line, so the amounts are joined by "or", and
        # sums a leading number when a template is applied twice, so "damage" is first.
        spell_note = f"damage {base_val:+d} at will or {limited_val:+d} limited use"
        if source_name:
            spell_note += f" ({source_name})"
        effects.append(
            {
                "target": _SPELL_NOTES_TARGET,
                "operation": "add_item",
                "item": spell_note,
            }
        )
    return effects


def _build_damage_effects(text, source_name=""):
    t = text.lower()
    effects = []

    # "Increase/Decrease damage of Strikes by N"
    # clause-bounded: Herexen's "increase the damage die by one step; ...
    # decrease the herexen's attack bonus ... by 2" paired across clauses
    base = re.search(
        r"(increase|decrease) (?:the creature['’]s |the |its )?damage[^.;]*?by (\d+)\b(?! instead)",
        t,
    )
    limited = re.search(
        r"(?:increase|decrease) (?:the|that ability['’]s) damage by (\d+) instead", t
    )
    assert base or not limited, f"{source_name}: new wording {text!r}"
    if base:
        return _build_damage_amount_effects(base, limited, text, source_name)

    if "any number" in t and "strikes" in t:
        return [
            {
                "target": "$.offense.offensive_actions[*].attack",
                "operation": "select",
                "selection": {"type": "select", "description": text},
            }
        ]

    m = re.search(r"damage.+?changes? to (\w+) damage", t)
    if m:
        effects = [
            {
                "target": "$.offense.offensive_actions[*].attack.damage[*].damage_type",
                "operation": "replace",
                "value": m.group(1),
            },
        ]
        # "those Strikes are magical" — add magical trait to attacks
        if re.search(r"strikes? are magical", t):
            effects.append(
                {
                    "target": _STRIKE_TRAIT_TARGET,
                    "operation": "add_item",
                    "item": trait_item("magical"),
                }
            )
        return effects

    m = re.search(r"(?:add|gains?) a (\w[\w\s]*?) (?:ranged |melee )?strike", t)
    if m:
        return [
            {
                "target": "$.offense.offensive_actions",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "offensive_action",
                    "name": m.group(1).strip().title(),
                },
                "value_from": "$.offense.offensive_actions[*].attack.damage | min",
            }
        ]

    # "Reduce the damage of Strikes by N"
    m = re.search(r"reduce the damage.+?strikes? by (\d+)", t)
    if m:
        return [
            {
                "target": "$.offense.offensive_actions[*].attack.damage",
                "operation": "add_item",
                "item": _damage_adjustment_item(-int(m.group(1)), notes=source_name or None),
            }
        ]

    extra = _extra_damage_effects(t, source_name)
    if extra:
        return extra

    # "change one die to fire damage"
    m = re.search(r"change one die to (\w+) damage", t)
    if m:
        effects.append(
            {
                "target": "$.offense.offensive_actions[*].attack.damage",
                "operation": "replace_one_die",
                "value": m.group(1),
            }
        )

    # "add 1 fire damage to its strikes"
    m = re.search(r"add (\d+) (\w+) damage to its strikes", t)
    if m:
        effects.append(
            {
                "conditional": "$.offense.offensive_actions[*].attack.damage[0].formula | dice_count <= 1",
                "target": "$.offense.offensive_actions[*].attack.damage",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "attack_damage",
                    "formula": m.group(1),
                    "damage_type": m.group(2),
                },
            }
        )

    return effects


_EXTRA_DAMAGE = re.compile(
    r"(?:(?P<melee>melee strikes)|damaging breath (?:weapon|abilities))"
    r" deals? an additional (?P<dice>\d+d\d+)"
    r" (?P<persistent>persistent )?(?!persistent)(?P<type>\w+) damage"
)


def _extra_damage_effects(t, source_name):
    """The ravener's: "melee strikes deal an additional 2d6 void damage, and their
    damaging breath abilities deal an additional 4d6 void damage"."""
    t = plain_text(t)
    if not re.search(r"deals? an additional", t):
        return []
    # What is left of the text must be only the words that join the two clauses
    rest = _EXTRA_DAMAGE.sub("", t)
    assert re.fullmatch(
        r"\W*the \w+'s\W*(?:and their\W*)?", rest
    ), f"{source_name}: new wording {t!r}"
    effects = []
    for m in _EXTRA_DAMAGE.finditer(t):
        item = {
            "type": "stat_block_section",
            "subtype": "attack_damage",
            "formula": m["dice"],
            "damage_type": m["type"],
        }
        if m["persistent"]:
            item["persistent"] = True
        if source_name:
            item["notes"] = source_name
        if m["melee"]:
            effects.append(
                {"target": f"{_MELEE_ATTACK}.damage", "operation": "add_item", "item": item}
            )
            continue
        # We read "Breath Weapon" (Bestiary 2) as every breath too, like "breath abilities"
        for name in DAMAGING_BREATHS:
            target = f"$.offense.offensive_actions{name_filter(name)}.ability.damage"
            effects.append(
                {
                    # add_item would make the list on a breath that deals no damage
                    "conditional": f"{target} != null",
                    "target": target,
                    "operation": "add_item",
                    "item": dict(item),
                }
            )
    return effects


def _damage_adjustment_item(value, damage_type=None, notes=None):
    """Build an attack_damage item for a flat damage adjustment."""
    item = {
        "type": "stat_block_section",
        "subtype": "attack_damage",
        "formula": f"{value:+d}" if value != 0 else "0",
    }
    if damage_type:
        item["damage_type"] = damage_type
    if notes:
        item["notes"] = notes
    return item


def _normalize_movement_type(mt):
    """Normalize movement type from HTML text to data model value."""
    return _MOVEMENT_TYPE_NORMALIZE.get(mt, mt)


def _build_speed_effects(text):
    t = text.lower()
    effects = []

    # "Add a swim Speed of 25 feet"
    # "Add a swim Speed of 25 feet"
    m = re.search(r"add a (\w+) speed (?:of |equal to )?(\d+) feet", t)
    if m:
        move_type = _normalize_movement_type(m.group(1))
        return [
            {
                "target": "$.offense.speed.movement",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "speed",
                    "name": f"{move_type} {m.group(2)} feet",
                    "movement_type": move_type,
                    "value": int(m.group(2)),
                },
            }
        ]

    # "Change Speed to 20 feet if higher" / "Optionally change Speed to 30
    # feet if lower" — an "Optionally" grant surfaces as a min-0 selection
    # instead of auto-applying (Elf).
    m = re.search(r"change speed to (\d+) feet", t)
    if m:
        cond = None
        if "if higher" in t:
            cond = f"$.offense.speed.movement[?(@.movement_type=='walk')].value > {m.group(1)}"
        elif "if lower" in t:
            cond = f"$.offense.speed.movement[?(@.movement_type=='walk')].value < {m.group(1)}"
        eff = {
            "target": "$.offense.speed.movement[?(@.movement_type=='walk')].value",
            "operation": "replace",
            "value": int(m.group(1)),
        }
        if cond:
            eff["conditional"] = cond
        if "optionally" in t:
            sel = {
                "target": "$.offense.speed.movement[?(@.movement_type=='walk')].value",
                "operation": "select",
                "selection": {
                    "type": "select",
                    "min": 0,
                    "max": 1,
                    "description": text.strip(),
                    "options": [
                        {
                            "name": f"Speed {m.group(1)} feet",
                            "effects": [eff],
                        }
                    ],
                },
            }
            if cond:
                sel["conditional"] = cond
            effects.append(sel)
            return effects
        effects.append(eff)
        return effects

    # "Add a fly Speed equal to its highest Speed"
    if re.search(r"speed equ\s*al to", t):
        m2 = re.search(r"(\w+) speed equ?\s*a?\s*l to", t)
        if m2:
            move_type = _normalize_movement_type(m2.group(1))
            if "half" in t:
                m3 = re.search(r"half its (\w+) speed", t)
                source_type = _normalize_movement_type(m3.group(1)) if m3 else "walk"
                eff = {
                    "target": "$.offense.speed.movement",
                    "operation": "add_item",
                    "item": {
                        "type": "stat_block_section",
                        "subtype": "speed",
                        "name": move_type,
                        "movement_type": move_type,
                    },
                    "value_from": f"$.offense.speed.movement[?(@.movement_type=='{source_type}')].value / 2",
                }
                if "minimum" in t:
                    m4 = re.search(r"minimum (\d+) feet", t)
                    if m4:
                        eff["minimum"] = int(m4.group(1))
            elif "highest" in t or "fastest" in t:
                eff = {
                    "target": "$.offense.speed.movement",
                    "operation": "add_item",
                    "item": {
                        "type": "stat_block_section",
                        "subtype": "speed",
                        "name": move_type,
                        "movement_type": move_type,
                    },
                    "value_from": "$.offense.speed.movement[*].value | max",
                }
            else:
                eff = {
                    "target": "$.offense.speed.movement",
                    "operation": "add_item",
                    "item": {
                        "type": "stat_block_section",
                        "subtype": "speed",
                        "name": move_type,
                        "movement_type": move_type,
                    },
                }
            if "doesn't have" in t or "doesn\u2019t have" in t:
                eff["conditional"] = (
                    f"$.offense.speed.movement[?(@.movement_type=='{move_type}')] == null"
                )
            effects.append(eff)
            return effects

    # "change its highest Speed to a fly Speed"
    if "change" in t and "fly speed" in t:
        effects = [
            {
                "target": "$.offense.speed.movement",
                "operation": "replace_highest_with",
                "movement_type": "fly",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "speed",
                    "movement_type": "fly",
                },
            }
        ]
        # "Remove all other Speeds"
        if "remove" in t and "other" in t:
            effects.append(
                {
                    "target": "$.offense.speed.movement",
                    "operation": "remove_all_except",
                    "movement_type": "fly",
                }
            )
        return effects

    # "Increase Speed by 10 feet or to 40 feet"
    m = re.search(r"increase speed by (\d+) feet or to (\d+) feet", t)
    if m:
        return [
            {
                "target": "$.offense.speed.movement[?(@.movement_type=='walk')].value",
                "operation": "adjustment",
                "value": int(m.group(1)),
                "minimum": int(m.group(2)),
            }
        ]

    # "Reduce the creature's Speed by N feet"
    m = re.search(r"reduce.+?speed by (\d+) feet", t)
    if m:
        eff = {
            "target": "$.offense.speed.movement[?(@.movement_type=='walk')].value",
            "operation": "adjustment",
            "value": -int(m.group(1)),
        }
        if "minimum" in t:
            m2 = re.search(r"minimum (?:of )?(\d+) feet", t)
            if m2:
                eff["minimum"] = int(m2.group(1))
        return [eff]

    # Level-conditional speed
    m = re.search(r"(\d+)\w* level or higher.+?(\w+) speed of (\d+) feet", t)
    if m:
        move_type = _normalize_movement_type(m.group(2))
        return [
            {
                "conditional": f"$.creature_type.level >= {m.group(1)}",
                "target": "$.offense.speed.movement",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "speed",
                    "name": f"{move_type} {m.group(3)} feet",
                    "movement_type": move_type,
                    "value": int(m.group(3)),
                },
            }
        ]

    return effects


def _build_hit_points_effects(text, adjustments=None):
    """Build HP effects using the adjustments table."""
    t = text.lower()
    if not adjustments:
        return []
    sign = -1 if "decrease" in t or "reduce" in t else 1
    return hp_effects_from_adjustments(adjustments, sign)


def hp_effects_from_adjustments(adjustments, sign):
    """Convert adjustments table rows into HP effects with conditionals."""
    effects = []
    for adj in adjustments:
        level_text = _adjustment_level(adj)
        skip_keys = {"type", "subtype", "starting_level", "level"}
        # Prefer HP-specific columns over others (e.g., resistances)
        hp_keys = [k for k in adj if k not in skip_keys and "hp" in k.lower()]
        value_key = hp_keys if hp_keys else [k for k in adj if k not in skip_keys]
        if not value_key:
            continue
        raw_value = normalize_dashes(adj[value_key[0]])
        try:
            value = int(raw_value)
        except ValueError:
            print(f"WARNING: non-numeric HP adjustment value: {raw_value!r}", file=sys.stderr)
            continue
        # Ensure sign matches template direction
        if sign < 0 and value > 0:
            value = -value
        elif sign > 0 and value < 0:
            value = abs(value)
        conditional = _level_text_to_conditional(level_text)
        effects.append(
            {
                "conditional": conditional,
                "target": "$.defense.hitpoints[*].hp",
                "operation": "adjustment",
                "value": value,
            }
        )
    return effects


_TABLE_HP_LEAD = re.compile(
    r"(?:<li>|\W)*(?:increase|reduce|decrease) (?:its|their|the creature's) (?:hp|hit points)\b.*\btable\b"
)
# "...and more HP (see below)" (ravener) — an HP change riding on a defense one.
_TABLE_HP_CLAUSE = re.compile(r"\bmore hp\b|(?:increase|reduce|decrease)\w* (?:its |their )?hp\b")


def applies_table_hp(text):
    """Whether a printed step changes HP by the table.

    "These abilities are the reason the vampire has fewer HP" explains a step;
    it is not one.
    """
    t = text.lower()
    return bool(CITES_TABLE.search(t) and (_TABLE_HP_LEAD.match(t) or _TABLE_HP_CLAUSE.search(t)))


_RESISTANCE_CLAUSE = re.compile(
    r"resistance to (all )?(\w+) damage"
    r"(?:\s*\(except ([^)]+)\)|\s+except (?:from )?([^,.(]+?)(?=\s*\(|,|\.|$))?"
)
_WEAKNESS_CLAUSE = re.compile(r"weakness to (cold iron|\w+)( damage)?(?: and (\w+) damage)?")


def _build_defense_effects(text, category, adjustments):
    if category == "weaknesses":
        effects = _build_weakness_effects(text, adjustments)
    else:
        effects = _build_resistance_effects(text, adjustments)
    if adjustments and CITES_TABLE.search(text) and not _any_item_value(effects):
        return _build_table_defense_effects(text, adjustments)
    return effects


def _any_item_value(effects):
    return any("value" in (e.get("item") or {}) for e in effects)


def _build_table_defense_effects(text, adjustments):
    """Defense changes valued 'as indicated in the table' (vampire family).

    One sentence can grant fast healing, resistances and weaknesses that all
    read one table column, sometimes alongside an HP change (ravener). Each
    granted item becomes one add_item per table row, gated on starting level.
    """
    t = text.lower()
    effects = []
    for hint, target, item in _table_defense_items(t):
        for adj in adjustments:
            effects.append(
                {
                    "conditional": _level_text_to_conditional(_adjustment_level(adj)),
                    "target": target,
                    "operation": "add_item",
                    "item": dict(item, value=_table_value(adj, hint)),
                }
            )
    if _TABLE_HP_CLAUSE.search(t):
        sign = -1 if "reduce" in t or "decrease" in t else 1
        effects.extend(hp_effects_from_adjustments(adjustments, sign))
    assert effects, f"table-citing change produced no effects: {text!r}"
    return effects


def _table_defense_items(t):
    """(column hint, target, item) for each stat a lowercased sentence grants."""
    items = []
    if "fast healing" in t:
        item = {
            "type": "stat_block_section",
            "subtype": "ability",
            "name": "Fast Healing",
            "ability_type": "automatic",
        }
        items.append(("fast", "$.defense.hitpoints[*].automatic_abilities", item))
    for m in _RESISTANCE_CLAUSE.finditer(t):
        item = {
            "type": "stat_block_section",
            "subtype": "resistance",
            "name": f"{m.group(1) or ''}{m.group(2)}",
        }
        bypass = m.group(3) or m.group(4)
        if bypass:
            item["modifiers"] = [
                {
                    "type": "stat_block_section",
                    "subtype": "modifier",
                    "name": f"except {bypass.strip()}",
                }
            ]
        items.append(("resist", "$.defense.hitpoints[*].resistances", item))
    for m in _WEAKNESS_CLAUSE.finditer(t):
        # Creature stat blocks name "area damage" / "splash damage" in full
        # but plain energy weaknesses bare ("holy"), so keep "damage" only
        # when the clause pairs two damage kinds.
        suffix = " damage" if m.group(3) else ""
        for name in (m.group(1), m.group(3)):
            if name:
                item = {
                    "type": "stat_block_section",
                    "subtype": "weakness",
                    "name": f"{name}{suffix}",
                }
                items.append(("weak", "$.defense.hitpoints[*].weaknesses", item))
    return items


def _adjustment_level(adj):
    level = adj.get("starting_level", adj.get("level"))
    assert level, f"table row without a level: {adj}"
    return level


def _table_value(adj, hint):
    """The row's value for a fast healing/resistance/weakness item.

    Prefer a column naming the stat (Ravener's 'Weakness'); otherwise the one
    non-level, non-HP column (vampire's 'Fast Healing/Resistance').
    """
    skip = {"type", "subtype", "starting_level", "level"}
    keys = [k for k in adj if k not in skip and "hp" not in k]
    named = [k for k in keys if hint in k]
    key = (named or keys)[0]
    return abs(int(normalize_dashes(adj[key])))


def _level_text_to_conditional(text):
    """Convert table level text like '2-4' or '20+' to a jsonpath conditional."""
    # Normalize en-dash/em-dash to ASCII hyphen for range detection
    text = normalize_dashes(text.strip())
    if "or lower" in text or "or less" in text:
        num = re.search(r"(\d+)", text)
        if num:
            return f"$.creature_type.level <= {num.group(1)}"
    if "or higher" in text or "or greater" in text or "or more" in text:
        num = re.search(r"(\d+)", text)
        if num:
            return f"$.creature_type.level >= {num.group(1)}"
    if text.endswith("+"):
        num = text.rstrip("+").strip()
        return f"$.creature_type.level >= {num}"
    if "-" in text and not text.startswith("-"):
        parts = text.split("-")
        return f"$.creature_type.level >= {parts[0].strip()} && $.creature_type.level <= {parts[1].strip()}"
    # Single number
    num = re.search(r"(\d+)", text)
    if num:
        return f"$.creature_type.level == {num.group(1)}"
    return text


def _build_skill_effects(text):
    t = text.lower()
    effects = []

    m = re.search(r"add (\w[\w\s]*?) with a modifier equal to.+?highest skill", t)
    if m:
        return [
            {
                "target": "$.statistics.skills",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "skill",
                    "name": m.group(1).strip().title(),
                },
                "value_from": "$.statistics.skills[*].value | max",
            }
        ]

    m = re.search(r"add (.+?) with a modifier", t)
    if m:
        skill_text = m.group(1)
        skills = re.split(r",\s*(?:and\s+)?|\s+and\s+", skill_text)
        for skill in skills:
            effects.append(
                {
                    "target": "$.statistics.skills",
                    "operation": "add_item",
                    "item": {
                        "type": "stat_block_section",
                        "subtype": "skill",
                        "name": skill.strip().title(),
                    },
                    "value_from": "$.statistics.skills[*].value | max",
                }
            )
        return effects

    m = re.search(r"reduce.+?(\w+).+?modifier by (\d+)", t)
    if m and m.group(1).lower() not in ("its", "the", "a", "an", "each", "all"):
        effects.append(
            {
                "target": f"$.statistics.skills[?(@.name=='{m.group(1).title()}')].value",
                "operation": "adjustment",
                "value": -int(m.group(2)),
            }
        )

    m = re.search(r"(?:increase|set) the creature.s (\w+) modifier to.+?high skill", t)
    if m and not effects:
        # "unless it was already higher": add_item carries raise-only dedup
        # semantics (raise an existing lower value, keep a higher one, add
        # if absent) — a bare replace would REDUCE an already-higher skill.
        effects.append(
            {
                "target": "$.statistics.skills",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "skill",
                    "name": m.group(1).title(),
                },
                "value_from": "$.statistics.skills | high_for_level",
            }
        )

    m = re.search(r"give the creature a ([\w\s]+?) modifier.+?equal to.+?high skill value", t)
    if m and not effects:
        skill_text = m.group(1).strip()
        skills = re.split(r"\s+and\s+", skill_text)
        for skill in skills:
            effects.append(
                {
                    "target": "$.statistics.skills",
                    "operation": "add_item",
                    "item": {
                        "type": "stat_block_section",
                        "subtype": "skill",
                        "name": skill.strip().title(),
                    },
                    "value_from": "$.statistics.skills | high_for_level",
                }
            )

    m = re.search(r"gains the (\w[\w\s]*?) skill", t)
    if m and not effects:
        effects.append(
            {
                "target": "$.statistics.skills",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "skill",
                    "name": m.group(1).strip().title(),
                },
            }
        )

    if "choose" in t and not effects:
        effects.append(
            {
                "target": "$.statistics.skills",
                "operation": "select",
                "selection": {"type": "select", "min": 1, "max": 1, "description": text},
            }
        )

    if "lore skill relevant" in t and not effects:
        effects.append(
            {
                "target": "$.statistics.skills",
                "operation": "select",
                "selection": {
                    "type": "select",
                    "min": 1,
                    "max": 1,
                    "constraint": "lore",
                    "description": text,
                },
            }
        )

    return effects


def _build_spell_effects(text):
    t = text.lower()
    m = re.search(r"add \*?(\w[\w\s]*?)\*? as an innate (\w+) spell", t)
    if m:
        return [
            {
                "target": "$.offense.offensive_actions",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "offensive_action",
                    "name": m.group(1).strip().title(),
                    "offensive_action_type": "spells",
                },
            }
        ]
    if "swap" in t:
        return [
            {
                "target": "$.offense.offensive_actions[*].spells",
                "operation": "select",
                "selection": {"type": "select", "action": "replace", "description": text},
            }
        ]
    m = re.search(r"replace spells with (\w+) spells", t)
    if m:
        return [
            {
                "target": "$.offense.offensive_actions[*].spells.spell_list[*].spells",
                "operation": "select",
                "selection": {
                    "type": "select",
                    "action": "replace",
                    "constraint": m.group(1).strip(),
                    "description": text,
                },
            }
        ]
    return []


def _build_strike_effects(text):
    t = text.lower()

    m = re.search(r"replace.+?(\w+) attacks? with (\w+) attacks?", t)
    if m:
        old_weapon = m.group(1)
        new_weapon = m.group(2)
        # Effects apply sequentially and filters resolve live: the weapon
        # replace invalidates the =='{old}' filter, so every sibling that
        # filters on the old weapon must run first (the damage effect below
        # already filters on the NEW weapon for the same reason). Caught by
        # clause verification: Lizardfolk's name replace never fired.
        effects = [
            {
                "target": f"$.offense.offensive_actions[?(@.attack.weapon=='{old_weapon}')].attack.name",
                "operation": "replace",
                "value": new_weapon.title(),
            },
            {
                "target": f"$.offense.offensive_actions[?(@.attack.weapon=='{old_weapon}')].attack.weapon",
                "operation": "replace",
                "value": new_weapon,
            },
        ]
        m2 = re.search(r"deal (\w+) damage instead of (\w+)", t)
        if m2:
            effects.append(
                {
                    "target": f"$.offense.offensive_actions[?(@.attack.weapon=='{new_weapon}')].attack.damage[*].damage_type",
                    "operation": "replace",
                    "value": m2.group(1),
                }
            )
        return effects

    m = re.search(r"reduce the reach.+?to (\d+) feet", t)
    if m:
        return [
            {
                "target": "$.offense.offensive_actions[?(@.attack.attack_type=='melee')].attack",
                "operation": "set_reach",
                "value": int(m.group(1)),
            }
        ]

    if "paralysis" in t or "drain life" in t:
        return [
            {
                "target": "$.offense.offensive_actions[*].attack",
                "operation": "select",
                "selection": {"type": "select", "description": text},
            }
        ]

    if "ability" in t:
        return [
            {
                "target": "$.offense.offensive_actions",
                "operation": "add_item",
                "item": {"type": "stat_block_section", "subtype": "offensive_action"},
                "source": "$.changes[*].abilities",
            }
        ]

    if "versatile" in t:
        return [
            {
                "target": "$.offense.offensive_actions[*].attack.traits",
                "operation": "select",
                "selection": {
                    "type": "select",
                    "min": 1,
                    "max": 1,
                    "options": [
                        {"type": "stat_block_section", "subtype": "trait", "name": "versatile P"},
                        {"type": "stat_block_section", "subtype": "trait", "name": "versatile S"},
                    ],
                    "description": text,
                },
            }
        ]

    return []


def _build_weakness_effects(text, adjustments=None):
    t = text.lower()
    names = _extract_names_from_text(text, "weaknesses")
    if not names:
        m = re.search(r"weakness to (\w[\w\s]*?)[\.,]", t)
        if m:
            names = [m.group(1).strip()]
    m = re.search(r"weakness to (\w+) damage", t)
    if m and not names:
        names = [m.group(1).strip()]

    effects = []
    # Level-based values from adjustments table
    if ("value based on" in t or "depending on" in t or "value dependent" in t) and adjustments:
        for name in names:
            for adj in adjustments:
                level_text = adj.get("level", adj.get("starting_level", ""))
                skip_keys = {"type", "subtype", "level", "starting_level"}
                # Prefer weakness-specific columns
                weak_keys = [k for k in adj if k not in skip_keys and "weak" in k.lower()]
                val_key = weak_keys if weak_keys else [k for k in adj if k not in skip_keys]
                if val_key:
                    raw_val = normalize_dashes(adj[val_key[0]])
                    try:
                        val = abs(int(raw_val))  # Weakness values are always positive
                    except ValueError:
                        print(
                            f"WARNING: non-numeric weakness value: {raw_val!r}",
                            file=sys.stderr,
                        )
                        continue
                    effects.append(
                        {
                            "conditional": _level_text_to_conditional(level_text),
                            "target": "$.defense.hitpoints[*].weaknesses",
                            "operation": "add_item",
                            "item": {
                                "type": "stat_block_section",
                                "subtype": "weakness",
                                "name": name,
                                "value": val,
                            },
                        }
                    )
    else:
        for name in names:
            effects.append(
                {
                    "target": "$.defense.hitpoints[*].weaknesses",
                    "operation": "add_item",
                    "item": {"type": "stat_block_section", "subtype": "weakness", "name": name},
                }
            )
    return effects


_LOST_RESISTANCE = re.compile(r"\bloses its resistance to \w+ damage")


def _build_resistance_effects(text, adjustments=None):
    # "the strigoi loses its resistance to physical damage" takes one away (oz44)
    text = _LOST_RESISTANCE.sub("", text)
    t = text.lower()
    effects = []

    m = re.search(r"resistance to ([\w\s]+?)(?:,|\.|depending|with)", t)
    if m:
        # Clean up name — "physical damage" → "physical"
        name = m.group(1).strip()
        name = re.sub(r"\s+damage$", "", name)
        if ("depending on" in t or "based on" in t) and adjustments:
            for adj in adjustments:
                level_text = adj.get("level", adj.get("starting_level", ""))
                skip_keys = {"type", "subtype", "level", "starting_level"}
                # Prefer resistance-specific columns
                res_keys = [k for k in adj if k not in skip_keys and "resist" in k.lower()]
                val_key = res_keys if res_keys else [k for k in adj if k not in skip_keys]
                if val_key:
                    raw_val = normalize_dashes(adj[val_key[0]])
                    try:
                        val = abs(int(raw_val))  # Resistance values are always positive
                    except ValueError:
                        print(
                            f"WARNING: non-numeric resistance value: {raw_val!r}",
                            file=sys.stderr,
                        )
                        continue
                    effects.append(
                        {
                            "conditional": _level_text_to_conditional(level_text),
                            "target": "$.defense.hitpoints[*].resistances",
                            "operation": "add_item",
                            "item": {
                                "type": "stat_block_section",
                                "subtype": "resistance",
                                "name": name,
                                "value": val,
                            },
                        }
                    )
        else:
            effects.append(
                {
                    "target": "$.defense.hitpoints[*].resistances",
                    "operation": "add_item",
                    "item": {"type": "stat_block_section", "subtype": "resistance", "name": name},
                }
            )

    names = _extract_names_from_text(text, "resistances")
    if names and not effects:
        for res_name in names:
            effects.append(
                {
                    "target": "$.defense.hitpoints[*].resistances",
                    "operation": "add_item",
                    "item": {
                        "type": "stat_block_section",
                        "subtype": "resistance",
                        "name": res_name,
                    },
                }
            )

    m = re.search(
        r"resistance to (?:all )?physical damage (?:\()?except (?:from )?(\w[\w\s]*?)[\),]", t
    )
    if m and not effects:
        bypass = m.group(1).strip()
        effects.append(
            {
                "target": "$.defense.hitpoints[*].resistances",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "resistance",
                    "name": "physical",
                    "modifiers": [
                        {
                            "type": "stat_block_section",
                            "subtype": "modifier",
                            "name": f"except {bypass}",
                        }
                    ],
                },
            }
        )

    if "fast healing" in t and not effects:
        effects.append(
            {
                "target": "$.defense.hitpoints[*].automatic_abilities",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "ability",
                    "name": "Fast Healing",
                    "ability_type": "automatic",
                },
            }
        )

    # "Choose one type of material that bypasses this resistance"
    # The bypass material is a modifier on the resistance object
    m_choose = re.search(r"choose one type of material.+?bypasses", t)
    if m_choose:
        # Extract material options from text like "cold iron (vetalarana), silver (moroi), or wood (jiang-shi)"
        options = re.findall(r"(\w[\w\s]*?)\s*\(", t[m_choose.end() :])
        # Clean up: strip leading "or ", "and "
        options = [re.sub(r"^(?:or|and)\s+", "", o.strip()) for o in options]
        options = [o for o in options if o]
        effects.append(
            {
                "target": "$.defense.hitpoints[*].resistances[?(@.name=='physical')]",
                "operation": "select",
                "selection": {
                    "type": "select",
                    "min": 1,
                    "max": 1,
                    "options": [
                        {
                            "type": "stat_block_section",
                            "subtype": "modifier",
                            "name": f"except {o.strip()}",
                        }
                        for o in options
                        if o.strip()
                    ],
                    "description": "bypass material",
                },
            }
        )

    if "choose" in t and not effects:
        effects.append(
            {
                "target": "$.defense.hitpoints[*].resistances",
                "operation": "add_item",
                "item": {"type": "stat_block_section", "subtype": "resistance", "name": "physical"},
            }
        )
        effects.append(
            {
                "target": "$.defense.hitpoints[*].resistances[?(@.name=='physical')]",
                "operation": "select",
                "selection": {
                    "type": "select",
                    "min": 1,
                    "max": 1,
                    "constraint": "bypass_material",
                    "description": text,
                },
            }
        )

    return effects
