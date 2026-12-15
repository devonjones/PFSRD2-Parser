"""LLM-based extraction of structured mechanics from ability text.

Uses an Ollama instance with per-type prompts. Each extraction type has its own
prompt template optimized through iteration against known test cases.

Model, host and every prompt live in llm_config.toml beside this file. Prompts
are tuning rather than logic -- iterating on wording should not be a code
change -- and a diff of that file reads as "what we asked the model".

Ollama is NOT on localhost: it was moved off the parser box because running it
alongside a full corpus parse crashed the machine. Override the host with
PFSRD2_OLLAMA_URL.
"""

import json
import os
import re
import subprocess
import tomllib

from pfsrd2.enrichment.llm_cache import cache_get, cache_put, compute_prompt_hash
from pfsrd2.enrichment.regex_extractor import (
    _SHAPE_MAP,
    _resolve_damage_type,
    damage_text,
    drop_non_save_dcs,
    extract_damage,
)

_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "llm_config.toml")

with open(_CONFIG_PATH, "rb") as _fh:
    _CONFIG = tomllib.load(_fh)

# `or`, not a .get default: an exported-but-empty variable is unset, not a URL.
OLLAMA_URL = os.environ.get("PFSRD2_OLLAMA_URL") or _CONFIG["url"]

# The model is NOT overridable by environment on purpose. Every enriched record
# stores "llm:<model>" as its extraction_method; changing it from a shell
# variable would split the corpus across two models with nothing in the data
# saying which produced what. Change it in llm_config.toml, deliberately, and
# expect to re-enrich.
DEFAULT_MODEL = _CONFIG["model"]

# Request options (temperature and friends), passed through to ollama verbatim.
OPTIONS = _CONFIG.get("options", {})

# The system prompt. Unset, whatever the model's packaged chat template
# supplies is in force -- nuextract-tiny's build injects "You are a helpful
# assistant." and it leaked into extracted output.
SYSTEM = _CONFIG.get("system", "")

CRITIC = _CONFIG.get("critic", {})

PROMPTS = _CONFIG["prompts"]
SCHEMAS = _CONFIG["schemas"]
STRUCTURED_PROMPTS = _CONFIG["structured_prompts"]
FREQUENCY_PROMPT = PROMPTS["frequency"]
DAMAGE_PROMPT = PROMPTS["damage"]
AREA_PROMPT = PROMPTS["area"]
DC_PROMPT = PROMPTS["dc"]
CATEGORY_PROMPT = PROMPTS["category"]


def _options_key():
    """System prompt and options, rendered for the cache key.

    Both change the answer, so they belong in the key for the same reason the
    prompt and the schema do. Both empty renders to an empty string, so cache
    entries written before either existed still hit.
    """
    parts = []
    if SYSTEM:
        parts.append(SYSTEM)
    if OPTIONS:
        parts.append(json.dumps(OPTIONS, sort_keys=True))
    return ("\x00" + "\x00".join(parts)) if parts else ""


def _request(model, prompt, format=None):
    """The JSON body for an ollama /api/generate call."""
    body = {"model": model, "prompt": prompt, "stream": False}
    if SYSTEM:
        body["system"] = SYSTEM
    if OPTIONS:
        body["options"] = OPTIONS
    if format is not None:
        body["format"] = format
    return body


def _query_ollama(prompt, model=None):
    """Send a prompt to the Ollama instance and return the response.

    Results are cached in ~/.pfsrd2/llm_cache.db keyed on (prompt_hash, model).
    If the prompt template changes, the hash changes and the LLM is re-queried.

    A failed request or an error body raises, as in _query_ollama_structured:
    callers read None as "the source has no value", so an outage returning
    None marked abilities done with nothing extracted (PFSRD2-Parser-xaex).
    """
    model = model or DEFAULT_MODEL
    prompt_hash = compute_prompt_hash(prompt + _options_key())

    # Check cache first
    cached = cache_get(prompt_hash, model)
    if cached is not None:
        return cached

    payload = json.dumps(_request(model, prompt))
    result = subprocess.run(
        ["curl", "-s", OLLAMA_URL, "-d", payload],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    body = json.loads(result.stdout)
    if "response" not in body:
        raise RuntimeError(f"ollama at {OLLAMA_URL}: {body.get('error', body)}")
    response_text = body["response"].strip()

    # Cache the result (even empty responses, to avoid re-querying)
    cache_put(prompt_hash, model, response_text)
    return response_text


def _query_ollama_structured(prompt, schema, model=None):
    """Query with constrained decoding: the model can only emit `schema`.

    Ollama takes a JSON Schema as "format" and constrains generation to it, so
    malformed output stops being a failure mode. That is worth more here than
    any model swap -- see PFSRD2-Parser-4k8b for the bench.

    Returns the parsed object. A failed request, an error body or unparseable
    output raises: callers read an empty answer as "the source has no value"
    and stamp the ability enriched, so an outage must stop the run instead.

    The schema is folded into the cache key. It is part of the request, so a
    changed schema has to re-query for the same reason a changed prompt does --
    otherwise an old answer, shaped by the old schema, is served for a question
    nobody asked.
    """
    model = model or DEFAULT_MODEL
    schema_json = json.dumps(schema, sort_keys=True)
    prompt_hash = compute_prompt_hash(prompt + "\x00" + schema_json + _options_key())

    cached = cache_get(prompt_hash, model)
    if cached is not None:
        return json.loads(cached)

    payload = json.dumps(_request(model, prompt, format=schema))
    result = subprocess.run(
        ["curl", "-s", OLLAMA_URL, "-d", payload],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    body = json.loads(result.stdout)
    if "response" not in body:
        raise RuntimeError(f"ollama at {OLLAMA_URL}: {body.get('error', body)}")
    response_text = body["response"].strip()
    parsed = json.loads(response_text)

    cache_put(prompt_hash, model, response_text)
    return parsed


def _structured(field, name, text, model):
    """Shared plumbing: render the prompt, query under the schema, return raw."""
    # Fail fast on missing config: returning None here reads as "the source has
    # no value", and inline enrichment stamps the ability current without it.
    schema = SCHEMAS[field]
    template = STRUCTURED_PROMPTS[field]
    assert schema and template, f"llm_config.toml: empty schema or prompt for {field!r}"
    return _query_ollama_structured(template.format(name=name, text=text), schema, model)


_DICE = re.compile(r"\b\d+d\d+\s*(?:[+-]\s*\d+)?")


def _dice_in(text):
    """Every dice formula the source text actually prints, whitespace removed.

    The parallel of _dcs_in, and it exists for the same reason. Constrained
    decoding makes fabrication *easier*, not harder: the schema pattern
    "^[0-9]+d[0-9]+([+-][0-9]+)?$" guarantees whatever the model emits LOOKS
    like dice, so a bare number anywhere near the text gets completed into a
    plausible formula. Measured against the corpus, the model turned
    "30-foot cone" into 30d6, "60-foot line" into 60d6, "3 rounds in total"
    into 3d12 and a "+2 circumstance bonus" into 2d6+6.

    Two prompt revisions tried to instruct this away and both made extraction
    worse overall (see llm_config.toml damage). A formula the source never
    printed is decidable without asking the model anything, so decide it here.
    """
    text = damage_text(text)
    return {
        m.group(0).replace(" ", "")
        for m in _DICE.finditer(text)
        if not _DURATION_AFTER.match(text, m.end())
        and not _NOT_DAMAGE_AFTER.match(text, m.end())
        and not _NOT_DAMAGE_BEFORE.search(text[max(0, m.start() - 80) : m.start()])
    }


# A die immediately followed by a unit of time is a duration or a recharge
# timer, never damage: "stunned for 1d4 rounds", "recharges in 1d6 minutes".
_DURATION_AFTER = re.compile(
    r"\s*(?:more\s+)?(?:rounds?|minutes?|hours?|days?|turns?|weeks?)\b", re.I
)

# Dice that are not damage, by the words around them (PFSRD2-Parser-4pw0). Each
# one reached the data as an untyped damage entry:
#   healing    Absorb the Bloom "healing 4d6 points", Wound Thief "restores 2d6 Hit Points"
#   temp HP    Wallow "gains 1d8 temporary Hit Points"
#   die size   Calculated Reload "damage die from 1d8 to 1d10",
#              Brutal Brawler "damage die with fist attacks to 1d6"
#   example    Power Dive "such as increasing falchion damage to 2d10+7"
#   reduction  Defend the Friends "Reduce the damage dealt ... by an amount equal to 1d10"
#   table      Alchemical Chambers "roll 1d6 and consult the following"
_NOT_DAMAGE_AFTER = re.compile(r"\s*(?:temporary\s+)?(?:Hit Points|HP)\b", re.I)
_NOT_DAMAGE_BEFORE = re.compile(
    # "die ... to/from" and not bare "die": Volcanic Hammer's "one extra weapon
    # die of damage and 2d6 persistent fire damage" is real damage.
    r"(?:\b(?:healing|heals?|regains?|restores?|roll)\s+$)|(?:\bdie\b[^.]{0,30}\b(?:to|from)\s+$)"
    r"|(?:\bsuch as\b[^.;]{0,40}\bto\s+$)|(?:\breduc\w*\b[^.;]{0,60}?\bby\s+(?:an amount equal to\s+)?$)",
    re.I,
)


def _dcs_in(text):
    """Every DC the source text actually prints."""
    found = set()
    for pattern in (r"\bDC\s+(\d+)", r"\bDC\b.{0,50}?\b(\d+)\b"):
        for m in re.finditer(pattern, text or "", re.I):
            found.add(int(m.group(1)))
    return found


_SAVE_WORDS = {
    "Fort": ("fortitude", "fort"),
    "Ref": ("reflex", "ref"),
    "Will": ("will",),
    "Flat Check": ("flat check", "flat"),
}


def _save_types_in(text):
    """Save types the source actually names."""
    low = (text or "").lower()
    return {
        code
        for code, words in _SAVE_WORDS.items()
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words)
    }


def _grounded_damage_type(damage_type, formula, text, printed, taken=()):
    """A damage type the source supports for this formula, or None.

    The parallel of _dice_in for the type. Left unchecked the model wrote "qi
    blast", "healing" and "falchion damage" here, which failed the creature
    schema (PFSRD2-Parser-4pw0). A schema enum was measured and was worse: it
    coerced those into wrong valid types ("unspecified" -> "unholy",
    "bludgeoning or slashing" -> "bludgeoning or positive"), silently.

    Rejecting the model's type must not lose a type the source prints: "falchion
    damage" sat beside "2d10+7 slashing". So a rejected or missing type falls
    back to `printed`, the types the regex extractor reads next to the same
    formula, in text order. A formula can be printed more than once ("2d6 fire
    ... 2d6 cold"), so take the first type not already `taken` for it.
    None only when the source itself gives none.
    """
    # "negative energy damage" -> "negative". Suffixes the vocabulary never
    # carries; "energy" alone is a type and is left intact.
    for suffix in (" damage", " energy"):
        if damage_type and damage_type.endswith(suffix):
            damage_type = damage_type[: -len(suffix)]
    resolved = _resolve_damage_type(damage_type) if damage_type else None
    if resolved and re.search(rf"\b{re.escape(resolved)}\b", (text or "").lower()):
        return resolved
    types = printed.get(formula, [])
    return next((t for t in types if t not in taken), types[0] if types else None)


def extract_dc_structured(name, text, model=None):
    """Save DCs via constrained decoding. Returns save_dc objects, or None.

    Not wired: dc runs on extract_dc_llm until PFSRD2-Parser-ny9h fixes this
    and re-measures it to zero losses.

    The schema does two things the free-text path could not. save_type is an
    enum, so the model picks from the four values that exist rather than
    writing "Fortitude" or "basic Reflex" into a lookup that silently dropped
    what it did not recognise. And dc is an integer, which removes the
    "DC 30" / "30" / "DC of 30" parsing spread.

    The grounding check stays: PFSRD2-Parser-l59s was a schema-valid DC that
    the source never published, and a constrained decoder emits those just as
    happily as a free-text one.
    """
    parsed = _structured("dc", name, text, model)
    if not parsed:
        return None

    # Only DCs the source actually prints. This is the check _parse_dc_response
    # does on the free-text path, and dropping it here reintroduced
    # PFSRD2-Parser-l59s immediately: given "a basic Reflex save of the same
    # DC", the free-text path correctly returns nothing while the constrained
    # one invented DC 13. A schema that REQUIRES an integer pushes the model to
    # produce one, so constrained decoding makes this failure more likely, not
    # less.
    published = _dcs_in(text)
    named = _save_types_in(text)

    seen, out = set(), []
    for entry in parsed.get("saves", []):
        dc = entry.get("dc")
        if dc is None or dc not in published:
            continue
        # A save type the text never names is invented, exactly like a DC it
        # never prints. The model reaches for one because a bare number looks
        # incomplete: "DC 22, 3d8 piercing, Escape DC 22" became DC 22 Ref, and
        # a skill check became all three saves at once. Dropping the type keeps
        # the DC, which is what the source actually said.
        save_type = entry.get("save_type")
        if save_type and save_type not in named:
            save_type = None
        key = (dc, save_type, bool(entry.get("basic")))
        if key in seen:
            continue
        seen.add(key)
        label = f"DC {dc}"
        if entry.get("basic"):
            label += " basic"
        if save_type:
            label += f" {save_type}"
        obj = {
            "type": "stat_block_section",
            "subtype": "save_dc",
            "dc": dc,
            "text": label,
        }
        if save_type:
            obj["save_type"] = save_type
        if entry.get("basic"):
            obj["basic"] = True
        out.append(obj)
    return drop_non_save_dcs(out, text) or None


# Shapes the area schema accepts. "radius" is how the source usually writes a
# burst, so it maps rather than being dropped.
_AREA_SHAPES = "burst|cone|cylinder|emanation|line|wall|radius"

# "20-foot burst", "15-foot-radius", "30- foot cone" -- the hyphen may carry
# spaces and the shape may be joined to it, both of which appear in the corpus.
_AREA_PAT = re.compile(
    # The hyphen is load-bearing, not cosmetic. Making it optional lets the
    # pattern read a RANGE as an area: "within 60 feet in a 20-foot burst"
    # matched 60 and then missed the real 20-foot burst entirely.
    rf"\b(\d+)\s*-\s*(foot|feet|mile|miles)\b[^.;)]{{0,24}}?" rf"\b({_AREA_SHAPES})s?\b",
    re.I,
)


def extract_area_regex(name, text, model=None):
    """Areas, deterministically. No model involved.

    An area in this corpus is always written as a measurement followed closely
    by a shape word, which is regular enough that a regex beats the model on
    every axis measured: against the cached areas it missed nothing the model
    found, and it reads hyphenation the model choked on ("30- foot cone",
    "100- foot line", "15-foot-radius").

    It also recovers the troop-degradation second area the model consistently
    drops: "when the troop is reduced to 2 segments, this area decreases to a
    5-foot burst" is a real alternative area, and the model returns only the
    primary one.

    Signature matches the LLM extractors (model is accepted and ignored) so
    this drops into _EXTRACTOR_FNS without a special case.
    """
    seen, out = set(), []
    for m in _AREA_PAT.finditer(text or ""):
        # shape normalises (radius IS a burst) but the text field keeps the
        # word the source used -- the published data says "600-foot radius"
        # with shape "burst", and rewriting that to "600-foot burst" would
        # churn every radius area in the corpus.
        written = m.group(3).lower()
        shape = "burst" if written == "radius" else written
        # miles are rare but real: a pale sovereign's demesne is a 5-mile
        # radius, and forcing that to feet would be a factor-5280 error.
        unit = "miles" if m.group(2).lower().startswith("mile") else "feet"
        key = (m.group(1), shape, unit)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "type": "stat_block_section",
                "subtype": "area",
                "shape": shape,
                "size": int(m.group(1)),
                "unit": unit,
                # Normalised rather than the raw span: the source writes
                # "30- foot cone" and "15-foot-radius", the published form is
                # "30-foot cone". Reconstructing keeps the field canonical.
                "text": f"{m.group(1)}-{'mile' if unit == 'miles' else 'foot'} {written}",
            }
        )
    return out or None


# The model's ways of saying "nothing here". Without this they arrive as
# frequency VALUES: a test that had been skipped while ollama was unreachable
# caught "no constraint" being published for an ability whose only "per round"
# is a rate ("1 gallon per round").
_FREQ_NOTHING = frozenset(
    {
        "none",
        "no constraint",
        "no constraints",
        "no frequency",
        "no frequency constraint",
        "no frequency constraints",
        "n/a",
        "not applicable",
    }
)


def _critique(field, name, text, proposed):
    """Second opinion on an extraction. Returns a corrected list, or None.

    Off unless llm_config.toml enables it, and pointless without the grounding
    guard downstream: on the bench it both recovered real values and invented
    some. It is fabrication-neutral, not fabrication-free.

    The critic model must differ from the extractor. qwen2.5:7b reviewing its
    own output invented damage for an ability whose text contains no dice --
    handed an empty list it produced one rather than agree with nothing. A
    larger model left it empty and recovered a case nothing else did.
    """
    if not CRITIC.get("enabled") or field != "damage":
        return None
    schema, template = SCHEMAS[field], CRITIC["prompt"]
    assert schema and template, "llm_config.toml: critic enabled without a schema or prompt"
    prompt = template.format(name=name, text=text, proposed=json.dumps(sorted(set(proposed))))
    parsed = _query_ollama_structured(prompt, schema, CRITIC["model"])
    if not parsed:
        return None
    return [d.get("formula") for d in parsed.get("damage", []) if d.get("formula")]


def extract_damage_structured(name, text, model=None):
    """Damage via constrained decoding. Returns attack_damage objects, or None.

    De-duplicates. The model emitted the same formula four times for one
    ability, which is harmless in itself and must not reach the data.
    """
    parsed = _structured("damage", name, text, model)
    if not parsed:
        return None

    entries = parsed.get("damage", [])
    corrected = _critique("damage", name, text, [e.get("formula") for e in entries])
    if corrected is not None:
        # Keep the first pass's types where the critic kept the formula; it is
        # asked about dice, not about damage types, and rebuilding an entry from
        # a bare formula would throw those away.
        by_formula = {e.get("formula"): e for e in entries}
        entries = [by_formula.get(f, {"formula": f}) for f in corrected]

    # Only formulas the source actually prints. reject_if_ungrounded is
    # all-or-nothing per field, so without this one invented 30d6 discards the
    # real 9d6 alongside it and the ability ends up with no damage at all.
    published = _dice_in(text)
    printed = {}
    for d in extract_damage(text):
        printed.setdefault(d["formula"], []).append(d.get("damage_type"))

    seen, out = set(), []
    for entry in entries:
        formula = (entry.get("formula") or "").strip()
        if not formula or formula.replace(" ", "") not in published:
            continue
        damage_type = (entry.get("damage_type") or "").strip().lower() or None
        persistent = bool(entry.get("persistent"))
        # The model reliably writes "persistent bleed" into damage_type rather
        # than setting the boolean beside it. Both spellings mean the same
        # thing and only one of them matches what the rest of the pipeline
        # emits, so normalise rather than teach the prompt.
        if damage_type and damage_type.startswith("persistent "):
            damage_type = damage_type[len("persistent ") :].strip() or None
            persistent = True
        # Squirming Embrace's "1d8 plus an additional 1d8 for every 3 levels"
        # came back persistent. Not tied to the formula's position: Tearing
        # Clutch prints "persistent" a sentence before its 1d4.
        persistent = persistent and "persistent" in text.lower()
        taken = {t for f, t, _ in seen if f == formula}
        damage_type = _grounded_damage_type(damage_type, formula, text, printed, taken)
        key = (formula, damage_type, persistent)
        if key in seen:
            continue
        seen.add(key)
        obj = {
            "type": "stat_block_section",
            "subtype": "attack_damage",
            "formula": formula,
        }
        if damage_type:
            obj["damage_type"] = damage_type
        if persistent:
            obj["persistent"] = True
        out.append(obj)
    return out or None


# --- Per-type prompt templates ---


# --- Extraction functions ---


def _clean_llm_response(response):
    """Clean up LLM response, filtering noise and normalizing format."""
    if not response:
        return None
    lower = response.lower()
    # Filter obvious non-answers. The exact-match set is shared with the
    # structured path so the two cannot disagree about what "nothing" looks
    # like -- this list had "no constraints" and the model said "no
    # constraint", so the singular sailed through and was published as a
    # frequency value.
    if lower.strip() in _FREQ_NOTHING:
        return None
    if any(
        phrase in lower
        for phrase in [
            "no frequency",
            "no instances",
            "none found",
            "not found",
            "no constraint",
            "there are no",
        ]
    ):
        return None

    # A newline separates values as often as "; " does: Prophetic Wings came
    # back "once per hour  \nonce per week", which read as ONE value matched
    # nothing in the text and lost both.
    parts = [p.strip() for p in re.split(r"[;\n]", response) if p.strip()]
    cleaned = []
    for part in parts:
        p = part.lower().strip()
        if p == "none":
            continue
        if p.startswith("frequency constraints"):
            continue
        cleaned.append(part.strip())

    return cleaned if cleaned else None


# What makes a phrase a frequency rather than a duration or a rate's tail.
_FREQ_SHAPE = re.compile(r"\b(?:per|once|twice|thrice|times|every)\b", re.IGNORECASE)
# A bare span ("1d4 rounds") is a frequency only as a recharge: "can't use X
# again for 1d4 rounds", "can't be reactivated for 1 hour". Anywhere else it is
# a duration ("can survive ... for up to 48 hours").
_FREQ_SPAN = re.compile(r"^\S+ (?:rounds?|minutes?|hours?|days?)$", re.IGNORECASE)
# The gap may not cross another "for": "again for 1d4 rounds and survives for
# 48 hours" grounds only the first span.
_RECHARGE_LEAD = r"(?:\bagain|\bcan['\u2019]t|\bcannot)\b(?:(?!\bfor\b)[^.;]){0,80}\bfor "


def _normalise_for_grounding(s):
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def grounded_frequencies(parts, text):
    """Keep only the frequencies the ability text itself prints.

    Filter, don't instruct: the prompt already says what a frequency is, and the
    model still answered rates and durations with one. "1 damage per hour"
    wakes the frequency detector, and the model replied with the nearby
    duration ("survive ... for up to 48 hours" -> "48 hours", "remain away
    from water for only 12 hours" -> "12 hours") or a truncated compound
    limit ("100 orts per day, to a maximum of 1,100 orts in 11 days" ->
    "11 days"). A value survives only if it appears verbatim in the text
    AND reads as a frequency: it says per/once/times/every, or it is the span
    of a recharge ("again for 1d4 rounds", "can't be reactivated for 1 hour").
    """
    source = _normalise_for_grounding(text)
    kept = []
    for part in parts:
        value = _normalise_for_grounding(part)
        if not value or value not in source:
            continue
        if _FREQ_SHAPE.search(value) or (
            _FREQ_SPAN.match(value) and re.search(_RECHARGE_LEAD + re.escape(value), source)
        ):
            kept.append(part)
    return kept


def extract_frequency_llm(name, text, model=None):
    """Extract frequency constraints using LLM.

    Returns a semicolon-separated string of frequencies, or None.
    """
    prompt = FREQUENCY_PROMPT.format(name=name, text=text)
    response = _query_ollama(prompt, model)
    parts = grounded_frequencies(_clean_llm_response(response) or [], text)
    if not parts:
        return None
    return "; ".join(parts)


def _parse_area_response(parts):
    """Parse area response parts into structured area objects."""
    areas = []
    seen = set()
    pattern = re.compile(r"(\d+)[- ](?:foot|mile)\s+(\w+)", re.I)
    for part in parts:
        m = pattern.search(part)
        if m:
            size = int(m.group(1))
            raw_shape = m.group(2).lower()
            shape = _SHAPE_MAP.get(raw_shape)
            if not shape:
                continue
            unit = "miles" if "mile" in part.lower() else "feet"
            key = (size, shape, unit)
            if key in seen:
                continue
            seen.add(key)
            areas.append(
                {
                    "type": "stat_block_section",
                    "subtype": "area",
                    "text": part.strip(),
                    "shape": shape,
                    "size": size,
                    "unit": unit,
                }
            )
    return areas if areas else None


def _parse_dc_response(parts, original_text):
    """Parse DC response parts into structured save_dc objects.

    Validates extracted DCs against the original text to prevent
    hallucinations (e.g., model extracting "60" from "60-foot").
    """
    saves = []
    seen = set()
    save_type_map = {
        "fortitude": "Fort",
        "fort": "Fort",
        "reflex": "Ref",
        "ref": "Ref",
        "will": "Will",
        "flat check": "Flat Check",
        "flat": "Flat Check",
    }

    # An empty set rejects everything.
    valid_dcs = _dcs_in(original_text)

    for part in parts:
        m = re.search(r"DC\s+(\d+)", part, re.I)
        if not m:
            continue
        dc_val = int(m.group(1))

        if dc_val not in valid_dcs:
            continue

        lower = part.lower()
        is_basic = "basic" in lower
        save_type = None
        for name_str, mapped in save_type_map.items():
            if name_str in lower:
                save_type = mapped
                break
        key = (dc_val, save_type)
        if key in seen:
            continue
        seen.add(key)
        result = {
            "type": "stat_block_section",
            "subtype": "save_dc",
            "text": part.strip(),
            "dc": dc_val,
        }
        if save_type:
            result["save_type"] = save_type
        if is_basic:
            result["basic"] = True
        saves.append(result)
    return drop_non_save_dcs(saves, original_text) or None


def _parse_damage_response(parts):
    """Parse damage response parts into structured attack_damage objects."""
    damages = []
    seen = set()
    for part in parts:
        m = re.search(r"(\d+d\d+(?:\s*[+\-]\s*\d+)?)", part)
        if not m:
            continue
        formula = m.group(1).replace(" ", "")
        lower = part.lower()
        is_persistent = "persistent" in lower
        # Try to find damage type after the formula
        remaining = part[m.end() :].strip().lower()
        # Remove "persistent" to find the type
        remaining = remaining.replace("persistent", "").strip()
        damage_type = None
        for word in remaining.split():
            dt = _resolve_damage_type(word)
            if dt:
                damage_type = dt
                break
        key = (formula, damage_type, is_persistent)
        if key in seen:
            continue
        seen.add(key)
        dmg = {
            "type": "stat_block_section",
            "subtype": "attack_damage",
            "formula": formula,
        }
        if damage_type:
            dmg["damage_type"] = damage_type
        if is_persistent:
            dmg["persistent"] = True
        damages.append(dmg)
    return damages if damages else None


def extract_damage_llm(name, text, model=None):
    """Extract damage dice using LLM.

    Returns a list of attack_damage objects, or None.
    """
    prompt = DAMAGE_PROMPT.format(name=name, text=text)
    response = _query_ollama(prompt, model)
    parts = _clean_llm_response(response)
    if not parts:
        return None
    return _parse_damage_response(parts)


def extract_dc_llm(name, text, model=None):
    """Extract save DCs using LLM.

    Returns a list of save_dc objects, or None.
    """
    prompt = DC_PROMPT.format(name=name, text=text)
    response = _query_ollama(prompt, model)
    parts = _clean_llm_response(response)
    if not parts:
        return None
    return _parse_dc_response(parts, original_text=text)


def extract_area_llm(name, text, model=None):
    """Extract areas of effect using LLM.

    Returns a list of area objects, or None.
    """
    prompt = AREA_PROMPT.format(name=name, text=text)
    response = _query_ollama(prompt, model)
    parts = _clean_llm_response(response)
    if not parts:
        return None
    return _parse_area_response(parts)


# --- Ability category classification ---

# Valid categories matching creature stat block sections
VALID_CATEGORIES = {
    "offensive",
    "automatic",
    "reactive",
    "interaction",
    "special_sense",
    "hp_automatic",
    "communication",
}


def classify_ability_category_llm(name, text, action="", traits="", model=None):
    """Classify an ability into a creature stat block category using LLM.

    Returns one of the VALID_CATEGORIES strings, or None if classification fails.
    """
    prompt = CATEGORY_PROMPT.format(
        name=name,
        text=text[:500],  # Truncate long text
        action=action or "none",
        traits=traits or "none",
    )
    response = _query_ollama(prompt, model)
    if not response:
        return None

    # Clean and validate
    category = response.strip().lower().replace(" ", "_")
    # Handle common LLM variations
    if category in ("sense", "senses", "perception"):
        category = "special_sense"
    if category in ("defense", "defensive", "passive"):
        category = "automatic"
    if category in ("offense", "attack", "proactive"):
        category = "offensive"
    if category in ("reaction",):
        category = "reactive"
    if category in ("hp", "hitpoints", "hit_points", "healing"):
        category = "hp_automatic"

    if category in VALID_CATEGORIES:
        return category
    return None
