import hashlib
import json
import re
import unicodedata


def normalize_text(text):
    """Normalize text for stable identity hashing.

    Strips whitespace, collapses runs of whitespace to single space,
    and applies NFC unicode normalization.
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFC", text)
    return " ".join(text.split())


def compute_identity_hash(ability):
    """Compute a deterministic identity hash for an ability object.

    The hash is built from the fields that define the ability's identity:
    name, text, effect, frequency, trigger, requirement, cost,
    action_type name, and sorted trait names.

    Returns a hex digest string.
    """
    parts = []

    # Core identity fields (order matters for hash stability)
    for field in ("name", "text", "effect", "frequency", "trigger", "requirement", "cost"):
        parts.append(normalize_text(ability.get(field, "")))

    # Action type name
    action_type = ability.get("action_type")
    if action_type and isinstance(action_type, dict):
        parts.append(normalize_text(action_type.get("name", "")))
    else:
        parts.append("")

    # Sorted trait names for order-independent matching
    traits = ability.get("traits", [])
    if traits:
        trait_names = sorted(
            normalize_text(t["name"]) for t in traits if isinstance(t, dict) and "name" in t
        )
        parts.append("|".join(trait_names))
    else:
        parts.append("")

    identity_string = "\x00".join(parts)
    return hashlib.sha256(identity_string.encode("utf-8")).hexdigest()


def ability_to_raw_json(ability):
    """Serialize an ability object to a stable JSON string for storage."""
    return json.dumps(ability, sort_keys=True, ensure_ascii=False)


# --- Same-name identity scoring (PFSRD2-Parser-xr73) ---------------------------
#
# Two abilities with the same name on different creatures are usually one ability
# with different numbers. These pure functions decide when they are not. They were
# measured on 120 hand-labelled pairs (tests/fixtures/xr73_identity_pairs.json):
# Jaccard on masked content words, a mechanics veto, then an LLM judge below the
# gate, gave 0 wrong merges. Damage types, numbers, strike body parts and the
# creature's own name are per-creature parameters, so they are masked out.

JACCARD_THRESHOLD = 0.29

_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_TAG = re.compile(r"<[^>]+>")
_DASH = re.compile(r"[‐-―−]")
_NUM = re.compile(r"\d+")
_ATTACKS = re.compile(
    r"\b(claws?|jaws|tail|horns?|fangs?|talons?|wings?|fists?|tongue|bite|tentacles?|hooves"
    r"|beak|stinger|pincers?|tusks?|antlers?|slam|foot|feet|hand)\b"
)
_DAMAGE_TYPES = re.compile(
    r"\b(acid|bludgeoning|cold|electricity|fire|force|mental|negative|void|vitality|positive"
    r"|piercing|poison|slashing|sonic|spirit|bleed|precision|lightning)\b"
)
_STOP = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "to",
        "and",
        "or",
        "in",
        "on",
        "at",
        "by",
        "for",
        "is",
        "are",
        "be",
        "its",
        "it",
        "his",
        "her",
        "their",
        "they",
        "them",
        "that",
        "this",
        "with",
        "as",
        "if",
        "into",
        "from",
        "can",
        "any",
        "each",
        "one",
        "all",
        "up",
        "than",
        "then",
        "when",
        "while",
        "has",
        "have",
        "not",
        "no",
        "only",
        "also",
        "<self>",
        "<c>",
        "#",
        "d",
    ]
)
# Words that occur in creature names but carry mechanics; never masked as family nouns.
_NOT_FAMILY = frozenset(
    [
        "strike",
        "strikes",
        "creature",
        "creatures",
        "damage",
        "speed",
        "range",
        "round",
        "rounds",
        "minute",
        "action",
        "reaction",
        "target",
        "save",
        "spell",
        "spells",
        "level",
        "light",
        "water",
        "fire",
        "cold",
        "acid",
        "poison",
        "sound",
        "voice",
        "shadow",
        "smoke",
        "stone",
        "metal",
        "magic",
        "blood",
        "soul",
        "body",
        "head",
        "ground",
        "space",
        "turn",
        "free",
        "ally",
        "allies",
        "enemy",
        "enemies",
        "hit",
        "attack",
        "attacks",
        "tail",
        "wing",
        "wings",
        "claw",
        "claws",
        "jaws",
        "horn",
        "horns",
        "fangs",
        "talon",
        "talons",
        "fist",
        "tongue",
        "bite",
        "aura",
        "within",
        "while",
        "until",
        "their",
        "them",
        "they",
        "this",
        "that",
        "with",
        "from",
        "into",
    ]
)
_TYPE_NOUNS = frozenset(
    [
        "dragon",
        "drake",
        "creature",
        "monster",
        "undead",
        "fiend",
        "demon",
        "devil",
        "troop",
        "swarm",
        "genie",
        "golem",
        "ooze",
        "beast",
        "hag",
        "nymph",
        "queen",
    ]
)
_SAVE = re.compile(r"\b(fortitude|reflex|will)\b")
_DICE = re.compile(r"\d+d\d+")
_SHAPES = re.compile(r"\b(cone|line|burst|emanation|aura)\b")


def family_words(creature_names):
    """Words to mask as family/type nouns ('the dragon', 'gold <self>'): every
    word of 4+ letters in any creature name, minus mechanic words, plus type nouns."""
    words = set()
    for name in creature_names:
        words.update(w for w in re.findall(r"[a-z'’-]+", name.lower()) if len(w) >= 4)
    return frozenset((words - _NOT_FAMILY) | _TYPE_NOUNS)


def ability_prose(ability):
    """The words of an ability that carry its meaning: text fields and stage text."""
    parts = [
        ability[f]
        for f in ("text", "effect", "trigger", "requirement")
        if isinstance(ability.get(f), str)
    ]
    if isinstance(ability.get("frequency"), str):
        parts.append(ability["frequency"])
    parts.extend(
        str(st.get("text", "")) for st in ability.get("stages") or [] if isinstance(st, dict)
    )
    return " | ".join(parts)


def strip_level_prefix(name):
    return re.sub(r"^(elite|weak)\s+", "", name, flags=re.I)


def normalise_prose(prose, creature_name, fam_words):
    """Mask everything per-creature: own name, numbers, strike body parts,
    damage types, family nouns. Equal output means the same variant."""
    t = _LINK.sub(r"\1", prose)
    t = _TAG.sub(" ", t)
    t = _DASH.sub("-", t).lower()
    names = {n.lower() for n in (creature_name, strip_level_prefix(creature_name)) if n}
    for n in sorted(names, key=len, reverse=True):
        t = re.sub(r"\b" + re.escape(n) + r"(?:'s|s)?\b", "<self>", t)
    t = _NUM.sub("#", t).replace("*", "")
    t = _ATTACKS.sub("<atk>", " ".join(t.split()))
    t = _DAMAGE_TYPES.sub("<dt>", t)
    # ponytail: strip(...'s) eats an 's' at either end (plural folding, crude:
    # 'swarm' -> 'warm', so swarm is never masked); kept byte-identical to the
    # measured experiment so recorded verdicts still match.
    return " ".join("<c>" if w.strip(".,;:()'’s") in fam_words else w for w in t.split())


# Riders and area shape are parameters (Devon, 2026-12-12): an on-fail rider, a
# persistent-damage add-on, an "if already affected" escalation, a lingering area a
# damage breath leaves behind (grease, magma, mist), and cone, line, burst or
# radius, never make two abilities different in kind.
_RIDER = re.compile(
    r"^(?:in addition, |at the (?:beginning|start|end) of [^,]*, )?(?:on a (?:critical )?fail"
    r"|if the (?:target|creature) (?:was|is) already"
    r"|(?:(?:a|an|each|any|the) )?(?:creature|target|those)s?\b[^.]*?\b"
    r"(?:fail|fails|failed|critically fails|takes? damage from)\b)"
)
_PERSISTENT = re.compile(r"\s+(?:and|plus)\s+\d+d\d+\s+persistent\s+\w+(?=\s+damage)")
_AREA = re.compile(
    r"\b(?:\d+-foot(?:-wide)?,?\s+(?:\d+-foot\s+)?)?(?:cone|line|burst|radius|emanation)s?\b"
)
_LINGER = re.compile(
    r"\b(?:persists?|lingers?|remains?)\b.*\b(?:area|ground|air|mist|steam|smoke|gas|cloud"
    r"|magma|dust|fumes|ice)\b|\b(?:area|ground|air|mist|steam|smoke|gas|cloud|magma|dust"
    r"|fumes|ice)\b.*\b(?:persists?|lingers?|remains?)\b|becomes slippery|is covered in"
)
_RECHARGE = re.compile(r"can.t use .* again|^\|")
_SENTENCE = re.compile(r"(?<=[.;])\s+")
# Two or more named options (bold-labelled lines: modes, heads, colours, a d4 table).
_MODE = re.compile(
    r"^[ \t]*(?:[*-][ \t]+)?\*\*(?!critical|success|failure|stage)[^*\n]+\*\*", re.M | re.I
)


def parameter_view(prose):
    """The prose with riders dropped and area shape masked, for deciding a pair:
    what is left is what can make two abilities different in kind. A lingering
    area counts as a rider only once the text has dealt damage; it runs until the
    recharge sentence."""
    kept, lingering = [], False
    for s in _SENTENCE.split(prose):
        low = s.strip().lower()
        if _RECHARGE.search(low):
            lingering = False
        elif lingering:
            continue
        elif _LINGER.search(low) and any(_DICE.search(k) for k in kept):
            lingering = True
            continue
        if not _RIDER.match(low):
            kept.append(s)
    view = _AREA.sub("area", _PERSISTENT.sub("", " ".join(kept)))
    return re.sub(r"\b([Aa]) area\b", r"\1n area", view)


def is_multi_mode(prose):
    """Two or more named options: different in kind from a single-effect text."""
    return len(_MODE.findall(prose)) >= 2


def content_words(normalised):
    return {w.strip(".,;:()|") for w in normalised.split()} - _STOP - {""}


def jaccard(a, b):
    return len(a & b) / len(a | b) if a | b else 1.0


def mechanics(ability, prose):
    """Mechanics that, when different, make two same-name abilities worth a judge
    call even when their wording overlaps: action type, save, damage shape.
    Damage type is deliberately absent: it is a per-creature parameter."""
    p = prose.lower()
    sv = ability.get("saving_throw")
    save = None
    if sv or re.search(r"\bdc \d+", p):
        m = _SAVE.search(json.dumps(sv).lower() if sv else p)
        save = m.group(1) if m else "yes"
    return {
        "act": (ability.get("action_type") or {}).get("name"),
        "save": save,
        "dmg": (bool(_DICE.search(p)), frozenset(_SHAPES.findall(p))),
    }


def mechanics_veto(a, b):
    """Names of the mechanics that differ between sides a and b."""
    ma, mb = mechanics(a["ab"], a["prose"]), mechanics(b["ab"], b["prose"])
    return [k for k in ma if ma[k] != mb[k]]


def is_short_form(prose):
    """Parameter-only stat-block text ('DC 34', '24 hours, DC 26, standby').
    Meaningless without its family text, so it never founds an identity (R3)."""
    return "." not in prose and len(re.findall(r"[A-Za-z]+", prose)) <= 6


def route(a, b, fam_words):
    """Decide a same-name pair: 'merge', 'judge' or 'needs_review'.

    Sides are dicts with 'creature', 'prose' and 'ab' (the ability object).
    Returns (decision, jaccard, vetoed mechanics)."""
    if is_short_form(a["prose"]) or is_short_form(b["prose"]):
        return "needs_review", None, []
    ca = content_words(normalise_prose(a["prose"], a["creature"], fam_words))
    cb = content_words(normalise_prose(b["prose"], b["creature"], fam_words))
    j = jaccard(ca, cb)
    veto = mechanics_veto(a, b)
    if j >= JACCARD_THRESHOLD and not veto:
        return "merge", j, veto
    return "judge", j, veto
