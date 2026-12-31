"""Ability enrichment pass for the creature parser pipeline.

Populates the enrichment DB with ability records and creature links.
When enriched data exists, merges it into the ability objects.
"""

import json
import re
import sqlite3
import sys
from typing import NamedTuple

from pfsrd2.ability_identity import ability_to_raw_json, compute_identity_hash
from pfsrd2.ability_placement import deterministic_ability_category
from pfsrd2.enrichment.level_scaling import extract_level_scaling
from pfsrd2.enrichment.regex_extractor import (
    ENRICHMENT_VERSION,
    dc_formula,
    dice_minus,
    extract_all,
    is_flat_check_dc,
    save_formula,
)
from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.enrichment import (
    NOTHING_EXTRACTED,
    add_review_reason,
    delete_other_usages,
    fetch_ability_by_hash,
    fetch_usage_enrichment,
    get_enrichment_db_connection,
    insert_ability_record,
    insert_creature_link,
    mark_stale,
    refresh_raw_json,
    update_enriched_json,
    upsert_usage_enrichment,
)
from pfsrd2.sql.monster_abilities import fetch_monster_abilities_by_name
from universal.universal import DEGREE_FIELDS

# Fields that enrichment can add to an ability object.
# These are the structured mechanics extracted from text.
ENRICHMENT_FIELDS = ("saving_throw", "damage", "area", "range", "frequency")

# Module-level flag: when False, skip inline regex enrichment.
# Set via --no-enrich CLI flag, passed through to parsers.
_inline_enrich = True


def set_inline_enrich(enabled):
    """Enable/disable inline regex enrichment during parser runs."""
    global _inline_enrich
    _inline_enrich = enabled


def llm_extractors():
    """{llm_type: (extractor, enriched field)} -- the ONE routing table.

    Shared by inline enrichment and bin/pf2_enrich_abilities. The CLI kept its
    own copy wired to the old free-text extractors after the inline path moved
    to constrained decoding, and the two silently diverged: Paint Bomb's
    "4d6 bludgeoning splash damage" kept its type inline and lost it in the
    batch run (PFSRD2-Parser-4pw0).

    Imported lazily: llm_extractor loads llm_config.toml at import, and a
    parser run with enrichment off must not need it.
    """
    from pfsrd2.enrichment.llm_extractor import (
        extract_area_regex,
        extract_damage_structured,
        extract_dc_llm,
        extract_frequency_llm,
    )

    extractor_fns = {
        # Constrained decoding (PFSRD2-Parser-4k8b). Validated against the
        # cached LLM values before wiring, with remaining differences
        # adjudicated against source text rather than against the cache
        # (numbers in the ticket). Damage applies a mechanical grounding
        # filter (_dice_in) because a schema constrains SHAPE, never truth.
        # frequency stays on the free-text path. Constrained decoding was
        # wired and measured over the real corpus and was worse: it read
        # DURATIONS as frequencies ("can survive on any Elemental Plane for
        # up to 48 hours" -> "48 hours"; "remain away from water for only
        # 12 hours" -> "12 hours"), truncated a compound constraint ("100
        # orts per day, to a maximum of 1,100 orts in 11 days" -> "11
        # days"), and abandoned the corpus's normalised wording ("5 times
        # per day" -> "five readings per day"). See PFSRD2-Parser-awee.
        "frequency": extract_frequency_llm,
        # dc stays on the free-text path too. Constrained decoding was wired
        # in #179 and measured worse over the full corpus: it invented save
        # types for "a basic save of a type indicated below".
        # It also looped without bound on Capsize. See PFSRD2-Parser-4pw0.
        "dc": extract_dc_llm,
        # Deterministic, no model. Against the cached areas it missed
        # nothing the model found, and it reads hyphenation the model
        # choked on ("30- foot cone", "15-foot-radius").
        "area": extract_area_regex,
        "damage": extract_damage_structured,
    }
    # Fields come from LLM_TYPE_FIELDS, so this dict cannot drift from the
    # one the CLI and rejection_reason use.
    return {
        llm_type: (extractor_fns[llm_type], field) for llm_type, field in LLM_TYPE_FIELDS.items()
    }


def _try_inline_enrich(curs, ability_id, raw_json):
    """Run regex + LLM extraction on a new/unenriched record and store the result.

    Called inline during parser enrichment passes so that enrichment
    is available on the same run, avoiding the parser→enrich→parser cycle.
    Returns the enriched_json string if enrichment was produced, else None.
    """
    enriched_json = extract_inline(curs, ability_id, raw_json)
    if enriched_json is not None:
        update_enriched_json(curs, ability_id, enriched_json, ENRICHMENT_VERSION, "inline")
    return enriched_json


def extract_inline(curs, ability_id, raw_json, force=False):
    """Regex, then the LLM for what regex missed; return enriched_json or None.

    Writes no enrichment row: only review flags on the shared record ability_id,
    and llm_cache when the LLM runs.
    force runs it even under --no-enrich (bin/pf2_enrich_abilities --usages).
    """
    if not (_inline_enrich or force):
        return None

    # Phase 1: Regex extraction
    result, missed = extract_all(raw_json)

    # Phase 2: LLM extraction for missed keywords (cached, so fast after first run)
    if missed:
        ability = json.loads(raw_json)
        name = ability.get("name", "")
        text = ability.get("text", "")
        effect = ability.get("effect", "")
        combined = f"{text} {effect}".strip()

        if result is None:
            result = dict(ability)

        extractors = llm_extractors()

        for keyword in missed:
            if keyword in extractors and combined:
                extractor_fn, field_name = extractors[keyword]
                if not result.get(field_name):
                    llm_result = extractor_fn(name, combined)
                    rejected = reject_if_ungrounded(
                        llm_result, combined, field_name, FlagTarget(curs, ability_id, name)
                    )
                    if not rejected and llm_result:
                        result[field_name] = llm_result

        if result == ability:  # the model added nothing: not an extraction
            result = None

    if result is None:
        return None
    return json.dumps(result, sort_keys=True, ensure_ascii=False)


# Dice first, so "4d6+2" is one token. Splitting it into 4, 6 and 2 and then
# looking for a bare 4 fails: in "4d6" the digit is followed by a word character,
# so there is no word boundary to match on, and every dice formula reads as
# ungrounded.
_A_NUMBER = re.compile(r"\d+d\d+(?:[+-]\d+)?|\d+")


# The one table: run_llm's --llm-type -> the enriched_json field it fills.
# There were three hand-written copies of this mapping (here, the extractor
# dict below, and bin/pf2_enrich_abilities), which matters because they are
# only equal by coincidence -- dc fills saving_throw, and the other three are
# spelled the same on both sides. Names only, so this costs no LLM imports.
LLM_TYPE_FIELDS = {
    "frequency": "frequency",
    "dc": "saving_throw",
    "area": "area",
    "damage": "damage",
}

# bin/pf2_enrich_abilities re-queues a flagged record by substring-matching its
# review_reason against the --llm-type. Because dc is not spelled the way its
# field is, a reason naming only the field is a reason nothing can re-queue:
# nine saving_throw rejections were parked permanently because "dc" does not
# occur in "saving_throw".
_LLM_TYPE_OF_FIELD = {field: llm_type for llm_type, field in LLM_TYPE_FIELDS.items()}


class FlagTarget(NamedTuple):
    """The record a rejection is recorded against.

    A NamedTuple rather than three loose arguments, because the docstring
    already argued they were one concept and the code did not agree -- and
    because the order is not self-evident: a mis-ordered plain tuple would have
    produced a silent no-op UPDATE before add_review_reason started raising.

    `cursor` is a sqlite3.Cursor. Annotated as such rather than `object`, which
    a type checker rejects the moment anything calls .execute() on it -- these
    are the only annotations in the codebase, so an unusable one is worse than
    none.
    """

    cursor: sqlite3.Cursor
    ability_id: int
    name: str


def rejection_supersedes(field_name):
    """What an ungrounded-number rejection replaces: the previous one for the
    SAME field.

    Per field, not per finding. A later rejection for `damage` supersedes the
    earlier `damage` one; a rejection for `dc` is a separate finding and must
    not retire it, or resolving one field silently de-queues the other.
    """
    return f"for {field_name} (--llm-type"


def rejection_reason(field_name, ungrounded):
    """Why a record was flagged, worded so run_llm can find it again."""
    llm_type = _LLM_TYPE_OF_FIELD.get(field_name, field_name)
    return (
        f"PFSRD2-Parser-l59s: LLM returned {ungrounded!r} for {field_name} "
        f"(--llm-type {llm_type}), absent from the ability text"
    )


def reject_if_ungrounded(llm_result, source, field, record: FlagTarget, mark: bool = True) -> bool:
    """True when the extractor invented a number, and the record is flagged.

    `record` is a FlagTarget -- the thing being flagged, as one value rather
    than three loose arguments in an order nobody can check. `mark` is False
    for a dry run, where nothing should be written.

    Shared by both LLM paths on purpose. This existed only on the inline path
    at first, which covered 6 of the 63 poisoned records in
    PFSRD2-Parser-l59s; the other 57 came through bin/pf2_enrich_abilities
    run_llm, an identical extractor loop with no check. A second hand-written
    copy is how that happened, so there is one copy.

    Rejected rather than asserted: an assert halts a 4500-file creature run on
    a model hiccup, and the correct output is simply "no value". stderr alone
    is not enough, because the result is cached -- the warning would print once
    ever and every later run would be silent. needs_review is durable and
    queryable, and add_review_reason accumulates so a second rejection does not
    de-queue the first.
    """
    curs, ability_id, name = record
    ungrounded = a_number_the_source_never_published(llm_result, source)
    if not ungrounded:
        return False
    sys.stderr.write(
        f"REJECTED ungrounded {field} for {name!r}: {ungrounded!r} does "
        f"not occur in the ability text. {llm_result!r}\n"
    )
    if mark:
        add_review_reason(
            curs,
            ability_id,
            rejection_reason(field, ungrounded),
            supersedes=rejection_supersedes(field),
        )
    return True


def a_number_the_source_never_published(llm_result, source):
    """The first number in an LLM answer that is absent from its own input.

    PFSRD2-Parser-l59s: extract_dc_llm returned "DC 30 basic Reflex" -- character
    for character its own few-shot example in DC_PROMPT -- for Repelling Blast,
    whose text says only "a basic Reflex save of the same DC". "DC 30" occurs
    nowhere on that source page. The value looked like ordinary game data and
    took a corpus sweep to find.

    The prompt already instructs the model not to extract a DC that references
    another creature's, so this is not a prompting problem and better wording
    will not close it. A model cannot invent a number that is already in the
    text it was handed, so requiring every number to appear there is a cheap,
    deterministic floor that needs no judgement.

    Deliberately checks digits only. Damage TYPES and save names are words the
    model may legitimately normalise ("negative" -> "void"); numbers are not.
    Returns the offending number, or None when everything is grounded.

    A small scalar is also grounded by its WORD form, because AoN writes small
    counts out: harrow_reader's Read the Harrow says "up to five readings per
    day" and the model answered "5 times per day", which the digits-only
    version rejected as fabricated and cost the published frequency. Measured
    over all 63 recorded rejections this is the ONLY false positive -- 53 are
    dice, 9 are scalars genuinely absent -- so the widening is narrow by
    construction: a fabricated 5 still fails unless the source says "five",
    which would mean 5 is published.
    """
    if not llm_result:
        return None
    # ensure_ascii=False, or a non-ASCII character escapes and its digits are
    # read as a number. An EN-DASH (U+2013, the character AoN uses in ranges
    # like "1\u20132") escapes to "\u2013" and yields the phantom "20132" --
    # an ASCII hyphen would not, which is why the failing example has to carry
    # the real character.
    # "4d6 + 2" in the source grounds "4d6+2" in the answer; a model normalising
    # spacing is not fabricating.
    source = re.sub(r"\s*([+-])\s*", r"\1", dice_minus(source))
    for number in _A_NUMBER.findall(json.dumps(llm_result, ensure_ascii=False)):
        # BOTH branches need the boundary. The dice branch used to be a bare
        # substring, so "1d6" was satisfied by a source containing only "11d6"
        # and bare "20" by "1d20" -- the guard accepted a fabricated number
        # because a longer one happened to contain it. The comment claimed dice
        # were "matched whole"; they were not.
        #
        # The class is [\dd], not \d: a bare "20" is otherwise grounded by
        # "1d20", where the preceding character is a letter.
        pattern = rf"(?<![\dd]){re.escape(number)}(?!\d)"
        if re.search(pattern, source):
            continue
        if _spelled_out(number, source):
            continue
        return number
    return None


# AoN writes small counts as words. Only values it actually spells out are
# listed: a table reaching to "ninety-nine" would be inventing coverage for
# text that does not exist, and every entry widens the guard.
#
# Measured 2026-08-19 over 16,977 ability texts: this table lets 14.2% of them
# ground at least one scalar they previously could not. "1" alone accounts for
# 9.1% via one/once/a single, and "2" for 4.8% -- so a fabricated 1 IS accepted
# by a source saying "one creature". That is tolerable only because of where
# the real fabrications live: damage is dice-excluded, and every genuine
# ungrounded DC recorded under l59s was 20 or 30, which this table does not
# list. Adding twenty/thirty would flip 0 of those 9 today, but it removes the
# thing keeping them out -- do not add them without re-measuring.
_NUMBER_WORDS = {
    "1": ("one", "once", "a single"),
    "2": ("two", "twice"),
    "3": ("three", "thrice"),
    "4": ("four",),
    "5": ("five",),
    "6": ("six",),
    "7": ("seven",),
    "8": ("eight",),
    "9": ("nine",),
    "10": ("ten",),
    "11": ("eleven",),
    "12": ("twelve",),
}


def _spelled_out(number, source):
    """True when the source writes this scalar as a word.

    Dice are excluded by the TABLE, not by a test here: _NUMBER_WORDS is keyed
    on bare scalars only, so "1d6" looks up nothing. An explicit `if "d" in
    number` guard used to sit here and was measurably dead -- deleting it left
    the whole suite green -- and worse, it gave false comfort: if the tokenizer
    ever regressed to splitting "1d6" into "1" and "6" again, the guard would
    not fire on the pieces, and "one creature" would ground the "1".

    What actually protects dice is that _A_NUMBER emits a "d" only via its dice
    branch, so a scalar reaching this function never contains one. Keep it that
    way; a scalar key with a "d" in it would be a real hole.
    """
    return any(
        re.search(rf"\b{re.escape(word)}\b", source, re.I) for word in _NUMBER_WORDS.get(number, ())
    )


def _get_creature_metadata(struct):
    """Extract creature-level metadata for the link table."""
    sb = struct.get("stat_block", {})
    ct = sb.get("creature_type", {})
    trait_names = [t["name"] for t in ct.get("traits", []) if isinstance(t, dict) and "name" in t]
    sources = struct.get("sources", [])
    source_name = sources[0]["name"] if sources else None
    return {
        "creature_game_id": str(struct.get("aonid", "")),
        "creature_name": struct.get("name", ""),
        "creature_level": ct.get("level"),
        "creature_traits": trait_names,
        "source_name": source_name,
    }


def _walk_abilities(struct):
    """Yield (category, ability) tuples from a creature's stat block.

    Categories match the location in the creature schema:
    - "automatic": defense.automatic_abilities
    - "reactive": defense.reactive_abilities
    - "hp_automatic": defense.hitpoints[*].automatic_abilities
    - "interaction": stat_block.interaction_abilities
    - "communication": statistics.languages.communication_abilities
    - "offensive": offense.offensive_actions[*].ability
    - "special_sense": senses.special_senses
    """
    sb = struct.get("stat_block", {})
    defense = sb.get("defense", {})

    # defense.automatic_abilities
    for ability in defense.get("automatic_abilities", []):
        if ability.get("subtype") == "ability":
            yield "automatic", ability

    # defense.reactive_abilities
    for ability in defense.get("reactive_abilities", []):
        if ability.get("subtype") == "ability":
            yield "reactive", ability

    # defense.hitpoints[*].automatic_abilities
    for hp in defense.get("hitpoints", []):
        for ability in hp.get("automatic_abilities", []):
            if ability.get("subtype") == "ability":
                yield "hp_automatic", ability

    # stat_block.interaction_abilities
    for ability in sb.get("interaction_abilities", []):
        if ability.get("subtype") == "ability":
            yield "interaction", ability

    # statistics.languages.communication_abilities
    languages = sb.get("statistics", {}).get("languages", {})
    for ability in languages.get("communication_abilities", []):
        if ability.get("subtype") == "ability":
            yield "communication", ability

    # offense.offensive_actions[*].ability
    for oa in sb.get("offense", {}).get("offensive_actions", []):
        if oa.get("offensive_action_type") == "ability":
            ability = oa.get("ability")
            if ability:
                yield "offensive", ability

    # senses.special_senses
    for sense in sb.get("senses", {}).get("special_senses", []):
        if sense.get("subtype") == "ability":
            yield "special_sense", sense


def ability_slots(struct):
    """Yield (slot, category, ability); slot is "n:category", n counting every
    ability in _walk_abilities order. The one place a usage's slot is made:
    ability_usage and ability_usage_enrichment join on it."""
    for n, (category, ability) in enumerate(_walk_abilities(struct)):
        yield f"{n}:{category}", category, ability


def _dc_key(save_dc):
    """Identity key for deduplicating save DCs."""
    return (save_dc.get("dc"), save_dc.get("save_type"))


def _normalize_to_list(value):
    """Normalize a value to a list."""
    if isinstance(value, list):
        return value
    return [value] if value else []


def _area_key(area):
    """Identity key for deduplicating areas."""
    return (area.get("size"), area.get("shape"), area.get("unit"))


def _damage_key(damage):
    """Identity key for deduplicating damage."""
    return (damage.get("formula"), damage.get("damage_type"), damage.get("persistent", False))


def _merge_list_field(ability, enriched, field, key_fn):
    """Merge a list field, deduplicating by key function.

    Handles both single object and array formats.
    Produces an array.
    """
    new = enriched.get(field)
    if not new:
        return

    existing = _normalize_to_list(ability.get(field))
    new = _normalize_to_list(new)

    existing_keys = {key_fn(item) for item in existing}
    for item in new:
        if key_fn(item) not in existing_keys:
            existing.append(item)
            existing_keys.add(key_fn(item))

    if existing:
        ability[field] = existing


def _raws_equivalent(raw_a, raw_b):
    """True when two raw serializations differ only in links or whitespace.

    The identity hash covers the enrichment-extraction inputs (name/text/
    effect/frequency/...) with whitespace normalization, but the raw also
    carries fields the hash excludes: links (edition-specific targets) AND
    parser-written mechanics (saving_throw, damage, stages, ...). Errata to
    a hash-excluded mechanics field must still stale the record — otherwise
    _merge_list_field appends the outdated enriched copy alongside the new
    parsed value forever. Only links/whitespace drift is merge-safe.
    """

    def canon(v):
        if isinstance(v, dict):
            # "links" (ability-level) and "link" (inside trait/action
            # objects) both carry edition-specific aonid targets.
            return {k: canon(x) for k, x in v.items() if k not in ("links", "link")}
        if isinstance(v, list):
            return [canon(x) for x in v]
        if isinstance(v, str):
            return " ".join(v.split())
        return v

    return canon(json.loads(raw_a)) == canon(json.loads(raw_b))


def _merge_enrichment(ability, enriched_json):
    """Merge enriched fields into the ability object in-place.

    For list-capable fields (saving_throw, area, damage), merges and
    deduplicates. For scalar fields, only adds if not already present.
    """
    enriched = json.loads(enriched_json)

    # List-capable fields get merge logic
    _merge_list_field(ability, enriched, "saving_throw", _dc_key)
    _merge_list_field(ability, enriched, "area", _area_key)
    _merge_list_field(ability, enriched, "damage", _damage_key)

    # Scalar fields: simple add-if-missing
    for field in ENRICHMENT_FIELDS:
        if field in ("saving_throw", "area", "damage"):
            continue
        if field in enriched and field not in ability:
            ability[field] = enriched[field]

    _mark_flat_checks(ability)
    _mark_formula_saves(ability)
    _annotate_level_scaling(ability)


def _mark_flat_checks(ability):
    """Give a flat check's DC its save_type, or templates would raise it (yu17).

    At merge time like level_scaling, so stored records, human-verified ones
    included, need no rewrite.
    """
    text = f"{ability.get('text', '')} {ability.get('effect', '')}"
    for save in _normalize_to_list(ability.get("saving_throw")):
        if "save_type" in save or "dc" not in save or not is_flat_check_dc(save["dc"], text):
            continue
        save["save_type"] = "Flat Check"
        formula = dc_formula(save["dc"], text)
        if formula:
            # As parse_save_dc: the text it was published with, not a DC nobody wrote
            del save["dc"]
            save["text"] = formula


def _mark_formula_saves(ability):
    """The First Faithful's Refocus Curse: its DC is "27 minus the Curse Countdown's
    current value", not 27 (kbd1). At merge time, as _mark_flat_checks."""
    text = f"{ability.get('text', '')} {ability.get('effect', '')}"
    for save in _normalize_to_list(ability.get("saving_throw")):
        found = "dc" in save and save_formula(save["dc"], text)
        if found and save.get("save_type") in (None, found[0]):
            del save["dc"]
            save["save_type"], save["text"] = found


def _annotate_level_scaling(ability):
    """Mark damage whose dice grow with level (PFSRD2-Parser-9vah).

    Read from the text at merge time rather than stored by re-enrichment:
    re-running regex enrichment would overwrite LLM-extracted fields.
    """
    text = dice_minus(f"{ability.get('text', '')} {ability.get('effect', '')}")
    for dmg in ability.get("damage", []):
        if "level_scaling" not in dmg:
            scaling = extract_level_scaling(text, dmg.get("formula"))
            if scaling:
                dmg["level_scaling"] = scaling
    # Shockwave's "(minimum 2d6 damage)" is also extracted as a damage line of
    # its own; the floor already lives in level_scaling, and a second entry
    # would apply as extra damage (14d6+2d6).
    floors = {
        dmg["level_scaling"]["minimum"]
        for dmg in ability.get("damage", [])
        if "minimum" in dmg.get("level_scaling", {})
    }
    if floors:
        ability["damage"] = [
            dmg for dmg in ability["damage"] if not _is_floor_echo(dmg, floors, text)
        ]


def _is_floor_echo(dmg, floors, text):
    """A typeless entry whose dice appear in the text only inside "(minimum …)"."""
    formula = dmg.get("formula")
    if "level_scaling" in dmg or "damage_type" in dmg or formula not in floors:
        return False
    outside = re.sub(r"\(minimum [^)]*\)", "", text)
    return not re.search(rf"\b{re.escape(formula)}\b", outside)


def _apply_uma_from_db(ability, main_curs, edition=None):
    """Wire up universal_monster_ability from the monster abilities DB.

    If the ability is flagged as a UMA in the enrichment DB but doesn't
    already have the universal_monster_ability object, look it up and attach it.
    """
    if "universal_monster_ability" in ability:
        return  # Already wired (e.g., from HTML link detection)

    results = fetch_monster_abilities_by_name(main_curs, ability["name"])
    if not results:
        return

    # Pick best match by edition
    data = results[0]
    if len(results) > 1 and edition:
        for r in results:
            ability_json = json.loads(r["monster_ability"])
            if ability_json.get("edition") == edition:
                data = r
                break

    db_ability = json.loads(data["monster_ability"])
    # Strip metadata that doesn't belong on a nested object
    for key in ("schema_version", "license"):
        db_ability.pop(key, None)
    # Strip trait templates
    if "traits" in db_ability:
        db_ability["traits"] = [
            t for t in db_ability["traits"] if t.get("type") != "trait_template"
        ]
        for trait in db_ability["traits"]:
            for key in ("schema_version",):
                trait.pop(key, None)

    ability["universal_monster_ability"] = db_ability


# Names that are result blocks or affliction stages, not standalone abilities.
# These should not receive ability_category even if they appear in the
# abilities array (parser bug — they should be nested in their parent).
_NOT_CATEGORIZABLE = {
    "Critical Success",
    "Success",
    "Failure",
    "Critical Failure",
}


def _is_stage_name(name):
    """Check if a name looks like an affliction stage (Stage 1, Stage 2, etc.)."""
    return bool(re.match(r"^Stage \d+$", name))


def _reconcile_raw_drift(curs, existing, raw_json):
    """Store a parse's raw on its existing record; return whether it is stale.

    Links/whitespace-only drift: identity AND mechanics unchanged, enrichment
    stays valid. Refresh without staling — two sources sharing a record
    (legacy + remastered family files with different link targets) otherwise
    re-stale it on every parse, permanently disabling the merge for both
    (ghost/skeleton/nosferatu lost frequency/range).

    Hash-excluded mechanics drift (e.g. errata to an addon-line saving throw
    DC): an enriched copy is genuinely outdated — stale it. A record with no
    enriched_json has nothing to invalidate, so it is only refreshed.
    """
    if existing["raw_json"] == raw_json:
        return existing["stale"]
    if existing["enriched_json"] is None or _raws_equivalent(existing["raw_json"], raw_json):
        refresh_raw_json(curs, existing["ability_id"], raw_json)
        return existing["stale"]
    mark_stale(curs, existing["ability_id"], raw_json)
    return True


def _enrich_abilities(abilities, conn, edition=None):
    """Core enrichment loop: insert/update records and merge enriched data.

    Works for any list of ability dicts regardless of source (creature,
    monster family, monster template).

    Merges:
    - enriched_json fields (saving_throw, damage, area, range, frequency)
    - ability_category from classification
    - universal_monster_ability from monster abilities DB (for UMAs)
    """
    curs = conn.cursor()

    # Lazily open main DB only if UMA lookup is needed
    main_conn = None
    main_curs = None

    try:
        for ability in abilities:
            if ability.get("subtype") != "ability":
                continue

            # Deterministic category from action type — no DB/LLM needed
            det_cat = deterministic_ability_category(ability)
            if det_cat:
                ability["ability_category"] = det_cat

            identity_hash = compute_identity_hash(ability)
            raw_json = ability_to_raw_json(ability)

            existing = fetch_ability_by_hash(curs, identity_hash)

            if existing is None:
                ability_id = insert_ability_record(curs, ability["name"], identity_hash, raw_json)
                # Inline enrich new records so enrichment is
                # available on this same parser run
                enriched = _try_inline_enrich(curs, ability_id, raw_json)
                if enriched:
                    _merge_enrichment(ability, enriched)
            else:
                ability_id = existing["ability_id"]
                now_stale = _reconcile_raw_drift(curs, existing, raw_json)

                # Apply enrichment
                if existing["enriched_json"] and not now_stale:
                    _merge_enrichment(ability, existing["enriched_json"])
                elif now_stale or not existing["enriched_json"]:
                    # Stale or unenriched — re-enrich inline
                    enriched = _try_inline_enrich(curs, ability_id, raw_json)
                    if enriched:
                        _merge_enrichment(ability, enriched)

                # Apply ability_category from DB (skip result blocks/stages,
                # and skip if already set deterministically above)
                name = ability.get("name", "")
                is_real_ability = name not in _NOT_CATEGORIZABLE and not _is_stage_name(name)
                if is_real_ability and "ability_category" not in ability:
                    if existing.get("ability_category"):
                        ability["ability_category"] = existing["ability_category"]

                # Wire up UMA from monster abilities DB
                if is_real_ability and existing.get("is_uma"):
                    if main_conn is None:
                        db_path = get_db_path("pfsrd2.db")
                        main_conn = get_db_connection(db_path)
                        main_curs = main_conn.cursor()
                    _apply_uma_from_db(ability, main_curs, edition=edition)
    finally:
        if main_conn is not None:
            main_conn.close()


def _record_enrichment(record, raw_json):
    """The shared record's enrichment, if it is valid for this raw: enriched,
    not stale, and differing from this raw only in links or whitespace."""
    if not record["enriched_json"] or record["stale"]:
        return None
    if not _raws_equivalent(record["raw_json"], raw_json):
        return None
    return record["enriched_json"], record["enrichment_version"], record["extraction_method"]


def _tried_unchanged(row, raw_json):
    """The row records an extraction that found nothing in this same text."""
    return (
        row is not None
        and row["extraction_method"] == NOTHING_EXTRACTED
        and _raws_equivalent(row["raw_json"], raw_json)
    )


def _usage_enrichment(curs, usage, record):
    """Return this creature's enriched_json for one ability, keeping its row.

    usage is (creature_game_id, slot, ability_id, name, raw_json). Numbers and
    staleness belong to the usage, so errata to one creature stales only that
    creature (PFSRD2-Parser-xr73). A usage whose raw is equivalent to the shared
    record's takes the record's enrichment; otherwise it keeps its own, or
    extracts from its own text. A slot now holding another ability never keeps
    the old numbers; the same ability with changed mechanics keeps them only as
    a stale, unapplied copy until it is re-extracted.
    """
    game_id, slot, ability_id, name, raw_json = usage

    def write(enriched, stale):
        upsert_usage_enrichment(curs, usage, enriched, stale)

    shared = _record_enrichment(record, raw_json)
    if shared:
        write(shared, False)
        return shared[0]
    row = fetch_usage_enrichment(curs, game_id, slot)
    prev = None
    if row is not None and row["name"] == name and row["enriched_json"]:
        prev = (row["enriched_json"], row["enrichment_version"], row["extraction_method"])
        if not row["stale"] and _raws_equivalent(row["raw_json"], raw_json):
            write(prev, False)
            return prev[0]
    if _tried_unchanged(row, raw_json):
        write((None, row["enrichment_version"], NOTHING_EXTRACTED), False)
        return None
    extracted = extract_inline(curs, ability_id, raw_json)
    if extracted is None:
        if prev is None and _inline_enrich:
            write((None, ENRICHMENT_VERSION, NOTHING_EXTRACTED), False)
        else:
            write(prev, prev is not None)
        return None
    if not record["enriched_json"] and _raws_equivalent(record["raw_json"], raw_json):
        # the record still feeds families, templates and later usages
        update_enriched_json(curs, ability_id, extracted, ENRICHMENT_VERSION, "inline")
    write((extracted, ENRICHMENT_VERSION, "inline"), False)
    return extracted


def ability_enrichment_pass(struct, conn=None):
    """Populate the enrichment DB and apply each usage's enrichment to its ability.

    If conn is provided, uses it (caller manages lifecycle).
    Otherwise opens and closes its own connection.
    """
    meta = _get_creature_metadata(struct)
    owns_conn = conn is None
    if owns_conn:
        conn = get_enrichment_db_connection()
    edition = struct.get("edition")

    # Lazily open main DB only if UMA lookup is needed
    main_conn = None
    main_curs = None

    try:
        curs = conn.cursor()
        for slot, category, ability in ability_slots(struct):
            identity_hash = compute_identity_hash(ability)
            raw_json = ability_to_raw_json(ability)

            existing = fetch_ability_by_hash(curs, identity_hash)
            if existing is None:
                insert_ability_record(curs, ability["name"], identity_hash, raw_json)
                existing = fetch_ability_by_hash(curs, identity_hash)
            ability_id = existing["ability_id"]

            # game-id, not aonid: ability_usage keys on it, and NPC aonids collide with monsters
            usage = (struct["game-id"], slot, ability_id, ability["name"], raw_json)
            enriched = _usage_enrichment(curs, usage, existing)
            if enriched:
                _merge_enrichment(ability, enriched)

            # Wire up UMA from monster abilities DB
            if existing.get("is_uma"):
                if main_conn is None:
                    db_path = get_db_path("pfsrd2.db")
                    main_conn = get_db_connection(db_path)
                    main_curs = main_conn.cursor()
                _apply_uma_from_db(ability, main_curs, edition=edition)

            insert_creature_link(
                curs,
                ability_id,
                meta["creature_game_id"],
                meta["creature_name"],
                meta["creature_level"],
                meta["creature_traits"],
                meta["source_name"],
                category,
            )

        conn.commit()
    finally:
        if main_conn is not None:
            main_conn.close()
        if owns_conn:
            conn.close()


def prune_usages(struct, conn=None):
    """Drop this creature's usage rows for slots its stat block no longer has.

    Called by the creature parser only after the parse has validated and been
    written, never from ability_enrichment_pass: a parse that fails later must
    not delete enrichment, and struct must hold every ability of the creature.
    """
    slots = [slot for slot, _, _ in ability_slots(struct)]
    owns_conn = conn is None
    if owns_conn:
        conn = get_enrichment_db_connection()
    try:
        delete_other_usages(conn.cursor(), struct["game-id"], slots)
        conn.commit()
    finally:
        if owns_conn:
            conn.close()


def _walk_all_abilities(struct):
    """Walk all abilities in any struct type (family, template, creature).

    Yields ability dicts from changes[].abilities[] arrays found
    anywhere in the structure. Does NOT recurse into ability objects
    themselves — nested children like result blocks (Critical Success,
    Failure) and affliction stages are not standalone abilities.
    """
    if isinstance(struct, dict):
        # Direct abilities array on this object
        for ability in struct.get("abilities", []):
            if isinstance(ability, dict) and ability.get("subtype") == "ability":
                yield ability
                # Don't recurse into the ability — its children aren't
                # standalone abilities
        # Recurse into all dict/list values EXCEPT abilities (handled above)
        # and fields that are nested inside abilities
        for key, value in struct.items():
            if key in (
                "abilities",
                "stages",
                "universal_monster_ability",
                *DEGREE_FIELDS,
            ):
                continue
            yield from _walk_all_abilities(value)
    elif isinstance(struct, list):
        for item in struct:
            yield from _walk_all_abilities(item)


def template_ability_enrichment_pass(struct, conn=None):
    """Enrichment pass for monster family and monster template abilities.

    Same as ability_enrichment_pass but walks the template/family
    structure instead of creature stat blocks. No creature links are
    created — these abilities describe what to add to a creature, not
    a creature's own abilities.

    Merges ability_category, UMA data, and enriched fields.
    """
    edition = struct.get("edition")
    owns_conn = conn is None
    if owns_conn:
        conn = get_enrichment_db_connection()
    try:
        abilities = list(_walk_all_abilities(struct))
        _enrich_abilities(abilities, conn, edition=edition)
        conn.commit()
    finally:
        if owns_conn:
            conn.close()
