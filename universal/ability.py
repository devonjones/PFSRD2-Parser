"""Unified ability parser for all content types.

Parses abilities from HTML into structured objects with action types,
traits, addon fields, result blocks, and affliction detection. Used by
creature, monster family, monster template, feat, and skill parsers.

Two entry points:
- parse_abilities_from_nodes(): for <br>-delimited node sequences
- parse_ability_from_html(): for single ability from HTML text
"""

import re

from bs4 import BeautifulSoup, NavigableString, Tag

from pfsrd2.action import extract_action_type
from pfsrd2.trait import extract_starting_traits
from universal.attack import parse_attack_damage
from universal.creatures import parse_save_dc, universal_handle_range, universal_handle_save_dc
from universal.universal import (
    DEGREE_FIELDS,
    RESULT_LABELS,
    build_object,
    extract_bold_fields,
    extract_degree_effects,
    extract_link,
    extract_result_blocks,
    get_links,
    test_key_is_value,
    walk,
)
from universal.utils import get_text, nodes_after, nodes_to_text, split_maintain_parens, trim_breaks

# Default set of bold-labeled fields recognized across all parsers.
# Parsers can pass a custom set to restrict or extend.
DEFAULT_ADDON_LABELS = {
    # Standard ability addons
    "Frequency",
    "Trigger",
    "Effect",
    "Duration",
    "Requirement",
    "Requirements",
    "Prerequisite",
    "Prerequisites",
    "Cost",
    # Feat-specific
    "Access",
    "Special",
    # Offensive ability fields
    "Range",
    "Damage",
    # Affliction fields
    "Saving Throw",
    "Onset",
    "Maximum Duration",
}

# The same set plus the degrees of success. A degree belongs to the ability
# that rolled the check, not beside it: an unrecognised bold starts a new
# ability, so without these every published "Success" becomes its own entry.
# Used by hazards, monster families and monster templates alike.
ADDON_LABELS_WITH_RESULTS = DEFAULT_ADDON_LABELS | set(RESULT_LABELS)

_STAGE_RE = re.compile(r"^Stage\s+\d+$", re.IGNORECASE)

# Without "Special": the books also print it as an entry of its own ("**Special** mount")
_NEVER_A_NAME = {label.lower() for label in ADDON_LABELS_WITH_RESULTS - {"Special"}}


def is_ability_label(name):
    """A label of the ability above it, never an ability's own name. Any case:
    some books print "Saving throw"."""
    return name.lower() in _NEVER_A_NAME or bool(_STAGE_RE.match(name))


_ABILITY_SUBTYPES = {"ability", "mythic_ability", "mythic_activation"}


def is_ability(obj):
    return isinstance(obj, dict) and obj.get("subtype") in _ABILITY_SUBTYPES


_OPENS_ON_LABEL_RE = re.compile(
    r"\W*(Effect|Trigger|Requirements?|Frequency|Cost|Saving Throw)(?:\*\*)?\s"
)


def label_in_text_pass(struct, page):
    """Fail on an ability whose text opens on a label, so its fields stayed in
    the text (PFSRD2-Parser-pc08, -dnzg).

    AoN printed the label without its bold, or a broken tag hid it. Fix the
    HTML: only the page tells a label from a word.
    """

    def _check(ability, _parent):
        label = _OPENS_ON_LABEL_RE.match(ability.get("text", ""))
        assert (
            not label
        ), f"{page}: {ability.get('name')!r} text opens on the label {label[1]}: {label.string!r}"

    walk(struct, is_ability, _check)


_STAT_HEADING_RE = re.compile(
    r"^(?:(?:Cantrips?|Constant)(?: \(?\d.*)?|\(?\d+(?:st|nd|rd|th)\)?(?: (?:rank|level))?"
    r"|Weakness(?:es)?|Resist(?:ances?)?|Immun(?:e|ity|ities))\W*$",
    re.IGNORECASE,
)


def stat_heading_pass(struct):
    """Fail on an ability named after a spell rank or a defense ("Cantrips (1st)",
    "Weakness"): its spells or values are missing from their own field."""

    def _check(ability, _parent):
        name = ability["name"]
        assert not _STAT_HEADING_RE.match(name), f"Ability named after a stat heading: {name}"

    walk(struct, test_key_is_value("subtype", "ability"), _check)


# Addon fields that signal an affliction when combined with Stage N
_AFFLICTION_FIELDS = {"saving_throw", "onset", "maximum_duration"}

# A row of a random table names itself by its roll (PFSRD2-Parser-2lpx): a bare
# roll ("3", "1."), a roll and colon before the name ("1–2: Acid Rain"), or a
# range before the name ("1–2 Cobra Mode"). "2 Actions" is not a row.
_ROLL_RES = (
    re.compile(r"^(?P<roll>\d+)\.?$"),
    re.compile(r"^(?P<roll>\d+(?:–\d+)?): (?P<rest>[A-Z].*)$"),
    re.compile(r"^(?P<roll>\d+–\d+) (?P<rest>[A-Z].*)$"),
)


def _split_roll(ability):
    """Move a random-table row's roll out of its name into ability['roll'].

    A named row keeps the printed name after the roll; a row whose text starts
    with its one linked spell takes the spell's name (the link stays in links);
    any other row keeps the printed roll as its name.
    """
    m = next((m for r in _ROLL_RES if (m := r.match(ability["name"]))), None)
    if not m:
        return
    ability["roll"] = m["roll"]
    if m.groupdict().get("rest"):
        ability["name"] = m["rest"]
        return
    spells = [link for link in ability.get("links", []) if link["game-obj"] == "Spells"]
    if len(spells) == 1 and re.match(
        rf"<i>{re.escape(spells[0]['name'])}</i>", ability.get("text", "")
    ):
        ability["name"] = spells[0]["name"]


# Bold labels that should NOT be treated as ability names.
# These appear as <b> in sections but are structural labels, not abilities.
_NOT_ABILITY_NAMES = {
    "Related Groups",
    "Source",
}


def _assert_no_unextracted_frontmatter(ability):
    """Fail fast if ability text contains patterns that should have been extracted.

    Traits are always frontmatter — if text starts with parenthesized content
    that looks like traits, the HTML likely has broken trait links.
    Action icons should always be in <span class="action"> elements.

    IMPORTANT: These assertions are intentional strategic fragility. When they
    fire, the fix is in the HTML source (add missing <span> or trait <a> tags),
    NOT in this parser. Do not suppress, catch, or weaken these checks.
    """
    text = ability.get("text", "")
    if not text:
        return
    name = ability.get("name", "?")

    # Check for literal action text near the front (HTML bug: missing <span>).
    # Any [something] in roughly the first 30 chars is suspect.
    front = text[:30]
    match = re.search(r"\[[^\]]+\]", front)
    if match:
        assert False, (
            f"Ability '{name}' has literal action text '{match.group()}' — "
            f'HTML is missing <span class="action"> element'
        )

    # Check for unextracted traits at start of text.
    # Pattern: text starts with "(" and has ")" before any sentence content.
    # Skip if ability already has traits (extraction succeeded on a different pass).
    if not ability.get("traits") and text.lstrip().startswith("("):
        paren_end = text.find(")")
        if 0 < paren_end < 100:
            trait_text = text[text.index("(") + 1 : paren_end]
            # Only flag if it looks like trait names: multiple comma-separated
            # lowercase words. A single capitalized word like (Frailty) is a
            # parenthetical note, not traits.
            parts = [p.strip() for p in trait_text.split(",")]
            looks_like_traits = (
                len(parts) > 1
                and all(len(p.split()) <= 3 for p in parts)
                and all(p[0:1].islower() for p in parts if p)
            )
            if looks_like_traits:
                assert False, (
                    f"Ability '{name}' has unextracted traits '({trait_text})' "
                    f"at start of text — HTML likely has broken trait links"
                )


# --------------------------------------------------------------------------- #
# Entry point A: Parse node sequence
# --------------------------------------------------------------------------- #


def parse_abilities_from_nodes(
    nodes,
    ability_type="ability",
    addon_labels=None,
    fxn_is_addon=None,
    fxn_post_process=None,
    consumed=None,
):
    """Parse a <br>-delimited sequence of BS4 nodes into ability objects.

    Abilities are delimited by <br> tags. Each starts with <b>Name</b>
    (optionally inside <a>), followed by action spans, traits, and
    addon fields.

    Args:
        nodes: list of BS4 nodes (Tag, NavigableString)
        ability_type: default ability_type for produced abilities
        addon_labels: custom set of addon labels (uses DEFAULT_ADDON_LABELS if None)
        fxn_is_addon: optional function(name) -> bool to override addon detection
        fxn_post_process: optional function(ability) for per-ability post-processing
        consumed: optional set; filled with id() of every input node that was
            captured into an ability (name nodes, body nodes, delimiter <br>s).
            Callers that remove ability nodes from the source tree must only
            remove consumed nodes — _split_nodes silently skips nodes it
            cannot parse (plain links, lead-in lines) and removing those
            would destroy published text that lives nowhere else.

    Returns: list of ability dicts, or None if no abilities found.
    """
    labels = addon_labels if addon_labels is not None else DEFAULT_ADDON_LABELS

    # Phase 1: Split into raw entries
    raw_entries = _split_nodes(nodes, labels, consumed=consumed)
    if not raw_entries:
        return None

    # Phase 2: Merge addon fields into preceding ability
    merged = _merge_addons(raw_entries, labels, fxn_is_addon)

    # Phase 3: Build structured ability objects
    abilities = []
    for entry in merged:
        ability = _build_ability_from_entry(entry, ability_type, labels)
        if entry["addon_entries"] or entry is not merged[-1]:
            drop_separator(ability)
        if fxn_post_process:
            fxn_post_process(ability)
        abilities.append(ability)

    return abilities if abilities else None


# --------------------------------------------------------------------------- #
# Entry point B: Parse single ability from HTML
# --------------------------------------------------------------------------- #


def parse_ability_from_html(
    name,
    html_text,
    ability_type="ability",
    action_type=None,
    traits=None,
    link=None,
    addon_labels=None,
    break_results_on_any_bold=False,
    fxn_post_process=None,
    allow_repeated_labels=False,
):
    """Parse a single ability from its HTML text content.

    Extracts action type, traits, addon/bold fields, result blocks,
    and optionally detects affliction structure.

    Args:
        name: ability name (string)
        html_text: HTML description text (string)
        ability_type: classification (e.g., "interaction", "offensive")
        action_type: pre-extracted action_type object (optional)
        traits: pre-extracted traits list (optional)
        link: link on the ability name (optional)
        addon_labels: custom set of addon labels (uses DEFAULT_ADDON_LABELS if None)
        break_results_on_any_bold: feat-style result extraction
        fxn_post_process: optional function(ability) for post-processing
        allow_repeated_labels: passed to extract_bold_fields

    Returns: ability dict.
    """
    labels = addon_labels if addon_labels is not None else DEFAULT_ADDON_LABELS

    ability = build_object("stat_block_section", "ability", name)
    ability["ability_type"] = ability_type
    if link:
        ability["link"] = link
    if action_type:
        ability["action_type"] = action_type
    if traits:
        ability["traits"] = traits

    bs = BeautifulSoup(html_text, "html.parser")

    # Extract action type if not pre-supplied
    if not action_type:
        remaining_html = str(bs)
        remaining_html, extracted_action = extract_action_type(remaining_html)
        if extracted_action:
            ability["action_type"] = extracted_action
            bs = BeautifulSoup(remaining_html, "html.parser")

    # Extract span traits
    _extract_span_traits(bs, ability)

    # Extract parenthesized traits if not pre-supplied
    if not traits:
        text = str(bs)
        text, extracted_traits = extract_starting_traits(text)
        if extracted_traits:
            ability.setdefault("traits", []).extend(extracted_traits)
            bs = BeautifulSoup(text, "html.parser")

    # The glyph printed after the traits: "**Follow Trespasser** (move) [reaction]"
    # (PZOPFS0106 guardian statues)
    if "action_type" not in ability:
        remaining_html, extracted_action = extract_action_type(str(bs))
        if extracted_action:
            ability["action_type"] = extracted_action
            bs = BeautifulSoup(remaining_html, "html.parser")

    # Extract bold fields (addons)
    page_end = next((s for s in reversed(list(bs.strings)) if s.strip()), None)
    extract_bold_fields(
        ability,
        bs,
        labels,
        decompose=True,
        skip_list_items=True,
        allow_repeated_labels=allow_repeated_labels,
    )
    # Also extract Stage N fields
    _extract_stage_fields(ability, bs)

    # Extract result blocks
    extract_result_blocks(ability, bs, break_on_any_bold=break_results_on_any_bold)

    # The extractors take a label's value out of bs with it
    text_ends_page = any(s is page_end for s in bs.strings)

    # Extract and unwrap links from all field values (addons, results, stages)
    # Must run BEFORE _normalize_structured_fields so saving_throw/damage
    # strings are clean when parsed to objects
    _extract_links_from_addon_fields(ability)

    # Convert saving_throw and damage from strings to structured arrays
    _normalize_structured_fields(ability)

    # Extract links from remaining text
    links = get_links(bs, unwrap=True)
    if links:
        ability.setdefault("links", []).extend(links)

    # Set remaining text
    text = trim_breaks(str(bs))
    if text:
        _set_once(ability, "text", text, "text")

    _split_roll(ability)

    # Detect affliction
    _detect_affliction(ability)

    # Extract structured aura fields (range, damage, DC)
    _handle_aura(ability)

    if not text_ends_page:
        drop_separator(ability)

    # No extract_degree_effects call here: extract_result_blocks wrote the
    # degrees above and models them on the way out.

    # Strategic fragility: fail fast on unextracted frontmatter
    _assert_no_unextracted_frontmatter(ability)

    if fxn_post_process:
        fxn_post_process(ability)

    return ability


# --------------------------------------------------------------------------- #
# Internal: Node splitting
# --------------------------------------------------------------------------- #


_LEAD_IN_RE = re.compile(r"(?:the\s+)?following(?:\s+abilit\w+)?\s*[.:]?\s*$", re.IGNORECASE)


def _split_nodes(nodes, labels=None, consumed=None):
    """Split BS4 nodes into raw (name, link, text_nodes) tuples.

    Abilities are delimited by <br> tags. Each starts with <b>Name</b>
    or <a><b>Name</b></a>.

    When consumed is a set, the id() of every node captured into an entry
    (or the <br> that closed one) is added to it — the caller's contract
    for safely detaching ability nodes from the source tree.
    """
    labels = labels if labels is not None else DEFAULT_ADDON_LABELS

    def _consume(node):
        if consumed is not None:
            consumed.add(id(node))

    entries = []
    current = None  # (name, link, text_nodes)
    # Track whether a continuation may glue backward: only onto a REAL
    # ability entry (never an addon/affliction label, whose value would
    # silently absorb the prose), and never a lead-in line that introduces
    # the NEXT ability ("To make a dragon with this ability, replace X
    # with the following." belongs to the section, not the previous
    # ability — it already lives in the sections text).
    glue_blocked = False

    def _is_label(name):
        return name in labels or bool(_STAGE_RE.match(name)) or name in _NOT_ABILITY_NAMES

    for node in nodes:
        if isinstance(node, Tag) and node.name == "br":
            if current:
                entries.append(current)
                glue_blocked = _is_label(current[0])
                current = None
                _consume(node)
            continue

        if current is None and entries and not glue_blocked and _is_continuation(node):
            # A <br>-separated line that does NOT start a new <b>Name</b>
            # ability is a continuation paragraph of the previous one
            # (Experimental Cryptid's Power Surge: "...Energy Wave.<br><br>
            # This additional damage increases to 2d6 at 9th level...").
            # Dropping it loses published rules text.
            if _LEAD_IN_RE.search(nodes_to_text([node])):
                glue_blocked = True
                continue
            current = entries.pop()
            current[2].append(NavigableString(" "))
            current[2].append(node)
            _consume(node)
            continue

        if isinstance(node, Tag) and node.name == "a" and node.find("b"):
            b = node.find("b")
            name = get_text(b).strip()
            if name in _NOT_ABILITY_NAMES:
                if current:
                    current[2].append(node)
                    _consume(node)
                else:
                    # dropped label: its value line must not glue backward
                    glue_blocked = True
                continue
            if current:
                entries.append(current)
            _name, link_obj = extract_link(node)
            current = (name, link_obj, [])
            _consume(node)
            continue

        if isinstance(node, Tag) and node.name == "b":
            name = get_text(node).strip()
            if name in _NOT_ABILITY_NAMES:
                if current:
                    current[2].append(node)
                    _consume(node)
                else:
                    glue_blocked = True
                continue
            if current:
                entries.append(current)
            # Check for <b><a>Name</a></b> pattern (link inside bold)
            inner_a = node.find("a")
            if inner_a:
                _name, link_obj = extract_link(inner_a)
                current = (name, link_obj, [])
            else:
                current = (name, None, [])
            _consume(node)
            continue

        if current:
            current[2].append(node)
            _consume(node)

    if current:
        entries.append(current)
    return entries


def _is_continuation(node):
    """True for substantive non-ability-start content after a <br>."""
    if isinstance(node, Tag) and node.name in ("b", "a") and (node.name == "b" or node.find("b")):
        return False
    if isinstance(node, NavigableString):
        return bool(str(node).strip())
    if isinstance(node, Tag):
        return bool(get_text(node).strip())
    return False


def _merge_addons(entries, labels, fxn_is_addon=None):
    """Merge addon fields into preceding ability.

    Addon fields (Requirements, Effect, Trigger, etc.) and affliction
    fields (Saving Throw, Stage N, Onset) are attached to the preceding
    ability rather than treated as separate abilities.
    """
    merged = []
    for name, link, text_nodes in entries:
        name.lower().strip()
        is_addon = False

        if (
            fxn_is_addon
            and fxn_is_addon(name)
            or name.strip() in labels
            or _STAGE_RE.match(name.strip())
        ):
            is_addon = True

        if is_addon and merged:
            # Attach as addon to preceding ability
            merged[-1]["addon_entries"].append((name.strip(), text_nodes))
        else:
            merged.append(
                {
                    "name": name,
                    "link": link,
                    "text_nodes": text_nodes,
                    "addon_entries": [],
                }
            )
    return merged


# --------------------------------------------------------------------------- #
# Internal: Build ability from merged entry
# --------------------------------------------------------------------------- #


def _build_ability_from_entry(entry, ability_type, labels):
    """Build a structured ability object from a merged entry."""
    ability = build_object("stat_block_section", "ability", entry["name"])
    ability["ability_type"] = ability_type

    if entry["link"]:
        ability["link"] = entry["link"]

    # Reconstruct HTML from text nodes for processing. Collapse runs of
    # spaces at continuation joins (AoN text nodes end with a space before
    # <br>, and the continuation splice inserts another).
    raw_html = "".join(str(n) for n in entry["text_nodes"]).strip()
    raw_html = re.sub(r" {2,}", " ", raw_html)

    if raw_html:
        # Extract traits — may appear before OR after the action span
        # e.g., "(divine, void) [free-action]" OR "[one-action] (arcane, transmutation)"
        remaining_html, traits = extract_starting_traits(raw_html.strip())
        if traits:
            ability["traits"] = traits

        # Extract action type from spans
        remaining_text, action = extract_action_type(remaining_html.strip())
        if action:
            ability["action_type"] = action

        # Try traits again after action extraction (handles action-before-traits)
        if not traits:
            remaining_text, traits = extract_starting_traits(remaining_text.strip())
            if traits:
                ability["traits"] = traits

        # Clean up leading semicolons left after trait extraction
        # e.g., "(divine, necromancy); When..." → "; When..." after trait removal
        remaining_text = remaining_text.strip()
        if remaining_text.startswith(";"):
            remaining_text = remaining_text[1:].strip()

        # Extract links from remaining text
        if remaining_text.strip():
            ab_bs = BeautifulSoup(remaining_text, "html.parser")
            links = get_links(ab_bs, unwrap=True)
            if links:
                ability.setdefault("links", []).extend(links)
            final_text = str(ab_bs).strip()
            if final_text:
                ability["text"] = final_text

    # Process addon entries
    for addon_name, addon_nodes in entry["addon_entries"]:
        _apply_addon(ability, addon_name, addon_nodes)

    _split_roll(ability)

    # Detect affliction
    _detect_affliction(ability)

    # Detect universal monster ability from link
    _detect_universal_monster_ability(ability)

    # Extract structured aura fields (range, damage, DC)
    _handle_aura(ability)

    # Degrees on this path arrive through _apply_addon, not
    # extract_result_blocks, so this is where they become final.
    extract_degree_effects(ability)

    # Strategic fragility: fail fast on unextracted frontmatter
    _assert_no_unextracted_frontmatter(ability)

    return ability


def _apply_addon(ability, addon_name, addon_nodes):
    """Apply an addon entry to an ability."""
    value_html = "".join(str(n) for n in addon_nodes).strip()
    if value_html.endswith(";"):
        value_html = value_html[:-1].strip()

    # Extract links from addon value
    ab_bs = BeautifulSoup(value_html, "html.parser")
    links = get_links(ab_bs, unwrap=True)
    if links:
        ability.setdefault("links", []).extend(links)
    value = str(ab_bs).strip()

    # Normalize key
    if _STAGE_RE.match(addon_name):
        # Stage N → add to stages array
        stage = {
            "type": "stat_block_section",
            "subtype": "affliction_stage",
            "name": addon_name,
        }
        # Deliberately NOT an assert, unlike the addon branch below: a
        # text-less stage still emits a non-empty dict, and every schema that
        # receives an affliction_stage lists `text` in its required set, so an
        # empty stage already fails loudly at validation. The addon branch had
        # no such backstop, which is why it needs its own guard.
        if value:
            stage["text"] = value
        ability.setdefault("stages", []).append(stage)
    elif addon_name == "Saving Throw":
        _set_once(ability, "saving_throw", value, addon_name)
        _set_saving_throw(ability, value)
    elif addon_name == "Damage":
        # Damage has no schema backstop, unlike Stage N and Saving Throw: an
        # empty value makes _parse_damage return [], _set_once writes it, and
        # remove_empty_fields deletes it before validation — the same "no
        # trace at all" outcome the else branch's assert exists to prevent,
        # five lines away. Measured cost of asserting: zero.
        assert value, (
            f"{ability.get('name')!r} publishes {addon_name!r} with no value. Either "
            "the label genuinely has none, or its value sits after a <br/> and the "
            "continuation was blocked. Both are source bugs — fix the HTML rather "
            "than letting the field vanish"
        )
        damage, dc = _split_damage_dc(value)
        _set_once(ability, "damage", _parse_damage(damage), addon_name)
        if dc:
            ability["damage_dc"] = dc
    else:
        key = addon_name.lower().replace(" ", "_")
        # Standard normalizations
        if key == "requirements":
            key = "requirement"
        elif key == "prerequisites":
            key = "prerequisite"
        # An empty published label is an HTML bug in the source, and dropping
        # it leaves no trace at all — not an empty field, not an error. Before
        # the degree labels joined this set an empty "Success" was at least a
        # visible (wrong) ability entry; silently it is nothing.
        assert value, (
            f"{ability.get('name')!r} publishes {addon_name!r} with no value. Either "
            "the label genuinely has none, or its value sits after a <br/> and the "
            "continuation was blocked. Both are source bugs — fix the HTML rather "
            "than letting the field vanish"
        )
        _set_once(ability, key, value, addon_name)


def _set_once(ability, key, value, addon_name):
    """Assign an addon field, refusing to overwrite one already set.

    A label may appear once per ability. A repeat means the second value
    silently replaces the first and a published sentence exists nowhere in the
    output — which is how confounding_betrayal shipped without Unmask's first
    Critical Success. Saving Throw and Damage go through here too: they are
    the same bare assignment, and Saving Throw is on the affliction path.
    """
    assert key not in ability, (
        f"{ability.get('name')!r} publishes {addon_name!r} twice; the second "
        f"value would overwrite {ability[key]!r}"
    )
    ability[key] = value


# Fields that may contain HTML with <a> tags from bold-field or result-block extraction
_HTML_VALUE_FIELDS = {
    "frequency",
    "trigger",
    "effect",
    "duration",
    "requirement",
    "prerequisite",
    "cost",
    *DEGREE_FIELDS,
    "range",
    "damage",
    "saving_throw",
    "onset",
    "maximum_duration",
    "special",
    "access",
}


def drop_separator(ability):
    """Drop the ";" that parted an ability's text from the label or entry after it.

    "This curse affects only humanoids; Saving Throw DC 15 Fortitude": once the
    save is a field of its own, the ";" ends the text. Call it only where
    something did follow. A ";" that ends the page's text is an HTML typo, and
    stays visible.
    """
    text = ability.get("text", "").rstrip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
        if text:
            ability["text"] = text
        else:
            del ability["text"]


def _extract_links_from_addon_fields(ability):
    """Extract and unwrap links from addon/result/stage field values.

    Bold-field, result-block, and stage extraction store raw HTML including
    <a> tags. This extracts them to the ability's links array and unwraps
    the tags, leaving clean text in the field values.
    """
    for key in list(ability.keys()):
        if key not in _HTML_VALUE_FIELDS:
            continue
        value = ability[key]
        if not isinstance(value, str) or "<a" not in value:
            continue
        ab_bs = BeautifulSoup(value, "html.parser")
        links = get_links(ab_bs, unwrap=True)
        if links:
            ability.setdefault("links", []).extend(links)
        ability[key] = str(ab_bs).strip()

    # Also handle stages array — each stage has a "text" field
    for stage in ability.get("stages", []):
        text = stage.get("text", "")
        if "<a" not in text:
            continue
        ab_bs = BeautifulSoup(text, "html.parser")
        links = get_links(ab_bs, unwrap=True)
        if links:
            ability.setdefault("links", []).extend(links)
        stage["text"] = str(ab_bs).strip()


def _normalize_structured_fields(ability):
    """Convert saving_throw, damage, and range from strings to structured objects.

    extract_bold_fields produces strings, but the schema requires
    structured objects for these fields.
    """
    if "saving_throw" in ability and isinstance(ability["saving_throw"], str):
        # Links already stripped by _extract_links_from_addon_fields
        _set_saving_throw(ability, ability["saving_throw"])
    if "damage" in ability and isinstance(ability["damage"], str):
        damage, dc = _split_damage_dc(ability["damage"])
        ability["damage"] = _parse_damage(damage)
        if dc:
            ability["damage_dc"] = dc
    if "range" in ability and isinstance(ability["range"], str):
        range_obj = universal_handle_range(ability["range"])
        if range_obj:
            ability["range"] = range_obj
        else:
            assert False, (
                f"Ability '{ability.get('name', '?')}' has unparseable "
                f"range string: {ability['range']}"
            )


# A curse prints its rule after the save: "DC 18 Fortitude save. On each full
# moon, ..." (Wererat). Rabies has only the full stop (Chimpanzee Visitant).
_SAVE_THEN_RULE_RE = re.compile(
    r"^(?P<save>DC \d+ (?:Fortitude|Reflex|Will)(?: save)?)[.;](?:\s+(?P<rule>[A-Z].*))?$",
    re.DOTALL,
)

# "As larval ofalth, but DC 26." (Ofalth): the rest of the ability is printed there.
_SAVE_BY_REFERENCE_RE = re.compile(r"^(?P<ref>As [^,.;]+), but (?P<save>DC \d+)\.?$")


def _set_saving_throw(ability, text):
    """Set saving_throw from its label's text; a rule printed after the save goes to
    effect, and a reference to another creature's ability to text."""
    text = trim_breaks(text)
    if m := _SAVE_THEN_RULE_RE.match(text):
        text = m["save"]
        if rule := m["rule"]:
            leaked = [k for k in _AFFLICTION_ADDON_KEYWORDS if k in rule]
            assert not leaked, f"{ability.get('name')!r}: {leaked} not extracted from {rule!r}"
            _set_once(ability, "effect", rule, "Effect")
    elif m := _SAVE_BY_REFERENCE_RE.match(text):
        text = m["save"]
        _set_once(ability, "text", m["ref"], "text")
    ability["saving_throw"] = [parse_save_dc(text)]


# A Damage label may end in the usage's DC ("1d10+6 piercing, DC 25", Pagulin's
# Constrict, j7n7). Any other DC in the value would land in the damage.
_DAMAGE_DC_RE = re.compile(r"^(?P<damage>.+), (?P<dc>DC \d+)$")


def _place_damage_dc(ability):
    """A Damage label's DC is the damage's save, not an affliction's; it is
    placed only after _detect_affliction has read saving_throw."""
    dc = ability.pop("damage_dc", None)
    if dc:
        assert "saving_throw" not in ability, ability
        ability["saving_throw"] = [parse_save_dc(dc)]


def _split_damage_dc(value):
    m = _DAMAGE_DC_RE.match(value)
    damage, dc = (m["damage"], m["dc"]) if m else (value, None)
    assert "DC" not in damage, f"a Damage label holds a DC this parser cannot place: {value!r}"
    return damage, dc


def _parse_damage(text):
    """Damage on an ability, parsed the same way a Strike's damage is.

    The empty guard is load-bearing: parse_attack_damage("") returns a junk
    entry rather than nothing.
    """
    if not text:
        return []
    return parse_attack_damage(text)


# --------------------------------------------------------------------------- #
# Internal: Span trait extraction
# --------------------------------------------------------------------------- #


def _extract_span_traits(bs, ability):
    """Extract traits from <span class="trait*"> elements."""
    traits = []
    for span in list(bs.find_all("span")):
        classes = span.get("class", [])
        if any("trait" in c for c in classes):
            a = span.find("a")
            if a:
                name, trait_link = extract_link(a)
                trait = build_object("stat_block_section", "trait", name.strip())
                if trait_link:
                    trait["link"] = trait_link
                # Split valued traits like "Additive 1" → name + value
                m = re.match(r"^(.+?)\s+(\d+)$", trait["name"])
                if m:
                    trait["name"] = m.group(1).strip()
                    trait["value"] = m.group(2)
                traits.append(trait)
            span.decompose()
    # Also remove letter-spacing separator spans
    for span in list(bs.find_all("span", style=lambda s: s and "letter-spacing" in s)):
        span.decompose()
    if traits:
        ability.setdefault("traits", []).extend(traits)


# --------------------------------------------------------------------------- #
# Internal: Stage field extraction (for parse_ability_from_html path)
# --------------------------------------------------------------------------- #


def _extract_stage_fields(ability, bs):
    """Extract Stage N bold fields from BeautifulSoup.

    extract_bold_fields doesn't handle Stage N (regex pattern, not in label set).
    This function handles them separately.
    """
    for bold in list(bs.find_all("b")):
        label = get_text(bold).strip()
        if not _STAGE_RE.match(label):
            continue
        nodes_to_remove = nodes_after(bold)
        value = "".join(str(n) for n in nodes_to_remove).strip()
        value = re.sub(r"<br/?>[\s]*$", "", value)
        if value.endswith(";"):
            value = value[:-1].strip()

        stage = {
            "type": "stat_block_section",
            "subtype": "affliction_stage",
            "name": label,
        }
        if value:
            stage["text"] = value
        ability.setdefault("stages", []).append(stage)

        # Remove extracted nodes
        for n in nodes_to_remove:
            n.extract()
        bold.decompose()


# --------------------------------------------------------------------------- #
# Internal: Affliction detection
# --------------------------------------------------------------------------- #


_AFFLICTION_ADDON_KEYWORDS = {
    "Saving Throw",
    "Stage",
    "Onset",
    "Maximum Duration",
    "Effect",
}


def _detect_affliction(ability):
    """Detect if an ability is an affliction and set ability_type.

    An ability is an affliction if it has a saving_throw field OR
    at least one stage. When detected, ability_type is set to "affliction".
    A Damage label's DC is placed in saving_throw only after that check.

    IMPORTANT: Also asserts that structural keywords didn't leak into the
    text field. If they did, a bold field wasn't extracted properly.
    """
    has_saving_throw = "saving_throw" in ability
    has_stages = bool(ability.get("stages"))
    _place_damage_dc(ability)

    if has_saving_throw or has_stages:
        ability["ability_type"] = "affliction"
        # Assert no structural keywords leaked into text
        text = ability.get("text", "")
        if text:
            for keyword in _AFFLICTION_ADDON_KEYWORDS:
                assert keyword not in text, (
                    f"Affliction '{ability.get('name', '?')}' has "
                    f"unextracted '{keyword}' in text: {text[:100]}"
                )


def _detect_universal_monster_ability(ability):
    """Detect if an ability is a universal monster ability from its link.

    If the ability name links to MonsterAbilities.aspx, it's a universal
    monster ability. Set the universal_monster_ability field with the
    link data so consumers can look it up.
    """
    link = ability.get("link")
    if not link:
        return
    if link.get("game-obj") == "MonsterAbilities":
        ability["universal_monster_ability"] = {
            "name": ability["name"],
            "type": "ability",
            "ability_type": "universal_monster_ability",
            "game-obj": "MonsterAbilities",
            "game-id": link.get("game-id", ""),
            "aonid": link.get("aonid"),
        }


# --------------------------------------------------------------------------- #
# Internal: Aura parsing
# --------------------------------------------------------------------------- #


def _handle_aura(ability):
    """Extract structured aura fields (range, damage, DC) from ability text.

    Auras are abilities with an "aura" trait. The first sentence of the text
    contains the aura's stats: range, damage, and/or saving throw DC. This
    function extracts those into structured fields and removes the stats
    sentence from the text.

    IMPORTANT: This uses strategic fragility — if an aura trait is present
    and the first sentence looks like stats but doesn't parse, it asserts.
    The fix is in the HTML or the parser, NOT in suppressing the assertion.
    """
    if "traits" not in ability or "text" not in ability:
        return

    has_aura = any(t.get("name", "").lower() == "aura" for t in ability["traits"])
    if not has_aura:
        return

    text = ability["text"]
    parts = text.split(".")
    first_sentence = parts[0]

    # Only process if the first sentence has aura-like stats
    if not _is_aura_stats(first_sentence):
        return
    # A book can print an aura with no stats line: prose ("A kraken reshapes
    # the weather within 2 miles of it") or a cross-reference ("As horned
    # archon, but DC 23"). AoN always leads with stats. Keep the text as printed.
    if re.match(r"(As|A|An|The) ", first_sentence.strip()):
        return

    # Clean leading/trailing semicolons
    stats_text = first_sentence.strip()
    if stats_text.startswith(";"):
        stats_text = stats_text[1:].strip()
    if stats_text.endswith(";"):
        stats_text = stats_text[:-1].strip()

    # Normalize number commas (e.g., "1,000,000 feet" → "1000000 feet") before splitting
    while re.search(r"(\d),(\d{3})", stats_text):
        stats_text = re.sub(r"(\d),(\d{3})", r"\1\2", stats_text)

    # Split by comma (respecting parentheses) and parse each part.
    # IMPORTANT: These assertions are intentional strategic fragility.
    # When they fire, fix the HTML to put range/DC in comma-separated
    # format at the start of the aura text. Do NOT weaken these checks.
    stat_parts = split_maintain_parens(stats_text, ",")
    for part in stat_parts:
        part = part.strip()
        if not part:
            continue
        if "DC" in part:
            save = universal_handle_save_dc(part)
            assert save, f"Malformed aura DC: {ability['text']}"
            ability.setdefault("saving_throw", []).append(save)
        elif "feet" in part or "miles" in part or "mile" in part:
            range_obj = universal_handle_range(part)
            assert range_obj, f"Malformed aura range: {ability['text']}"
            assert "range" not in ability, f"Duplicate range in aura: {ability}"
            ability["range"] = range_obj
        elif "damage" in part or re.match(r"\d+d\d+", part):
            ability["damage"] = _parse_damage(part)
        else:
            assert False, (
                f"Unrecognized aura stat part '{part}' in ability "
                f"'{ability.get('name', '?')}': {ability['text']}"
            )

    # Remove the stats sentence from text, keep the rest
    parts.pop(0)
    remaining = ".".join(parts).strip()
    if remaining:
        ability["text"] = remaining
    else:
        del ability["text"]


def _is_aura_stats(text):
    """Check if text looks like aura stats (range, damage, DC, dice formula)."""
    if "damage" in text or "DC" in text or "feet" in text or "miles" in text or "mile" in text:
        return True
    return bool(re.search(r"\d+d\d+", text))
