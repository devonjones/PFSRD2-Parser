# Enrichment Process Guide

How to add structured field extraction to a content type that currently has mechanics buried in text. This documents the pattern established by ability enrichment and is intended for future context windows extending this to other object types.

## When to Use Enrichment

Use this process when:
- A schema already defines structured fields (damage, DC, range, etc.) but the parser leaves them in `text`
- The text patterns are varied enough that a static parser can't reliably extract 100% of them
- You want to iteratively improve extraction without re-parsing everything
- Multiple objects share the same text (deduplication matters)

Don't use this process when:
- The data is consistently formatted with bold labels — just fix the parser directly
- There are fewer than ~50 objects to extract — manual fixes are faster

## Architecture Overview

```
Parser run → populates enrichment DB + inline regex enrichment → enriched JSON output
                    ↓ (for classification and LLM tiers)
Offline enrichment → classify → LLM tier → manual review
                    ↓
Next parser run → merges classification/LLM enrichment (regex already applied inline)
```

**Inline enrichment:** Parsers now run regex extraction inline when inserting new records or finding unenriched existing records. This means a single parser run produces regex-enriched output without a separate enrichment step. The offline `pf2_enrich_abilities` pipeline is still needed for classification (requires creature links from all parsers) and LLM extraction (too slow for inline). Use `--no-enrich` flag to skip inline enrichment during from-scratch rebuilds where classification should happen first.

**Live stores are opt-in:** a run that should write the enrichment DB and LLM cache under `~/.pfsrd2` must say so, e.g. `PFSRD2_LIVE_STORES=1 bin/pf2_run_creatures.sh` or `bin/pf2_enrich_abilities --live`. Without it, every script stops before opening them.

Two databases in `~/.pfsrd2/`:
- **`enrichment.db`** — Working state. Ability records, creature links, change records, categories, UMA flags. Can be blown away and rebuilt.
- **`llm_cache.db`** — Persistent LLM response cache. Keyed on `(prompt_hash, model)`. Survives rebuilds. Prompt template changes automatically invalidate stale entries.

Both have their own migration/table creation in `pfsrd2/sql/enrichment/` and `pfsrd2/enrichment/llm_cache.py` respectively.

## Step-by-Step Process

### 1. Identify What to Extract

Survey the data to understand the scope:

```python
# How many objects have the keyword in text?
sqlite3 ~/.pfsrd2/enrichment.db "
SELECT COUNT(*) FROM ability_records
WHERE json_extract(raw_json, '$.text') LIKE '%DC %';
"
```

Categorize what you see:
- **Clearly extractable** — consistent patterns like "DC 30 basic Reflex save"
- **Variable** — same concept but different phrasing
- **Contextual** — keyword present but not an extractable mechanic (false alarms)

### 2. Check the Schema

Before writing extraction code, verify the schema already has the fields you need. If not, add them:

```json
// creature.schema.json — already has these on ability:
"saving_throw": { ... },
"damage": { ... },
"area": { ... },
"range": { ... },
"frequency": { "type": "string" }
```

New definitions go in the schema's `definitions` section. Follow existing patterns exactly — see `docs/schema-guide.md`. Required fields should be optional initially (only `type`, `subtype`, `text` required) so objects with partial extraction still validate.

### 3. Build the Population Pass

The population pass runs during the main parser pipeline. It:
1. Walks all objects of the target type
2. Computes an identity hash for each
3. Inserts raw records + links into the enrichment DB
4. On subsequent runs, merges enriched data back into the objects

See `pfsrd2/ability_enrichment.py` for the reference implementation. Key design:

- **Identity hash** — built from the fields that define the object's content (name, text, traits, etc.). If any of these change, the hash changes and the old record is marked stale.
- **Merge, don't replace** — enriched fields are added alongside existing fields. Text is never modified.
- **Array fields use dedup merge** — `saving_throw`, `area`, `damage` merge by identity key to avoid duplicates when both parser and enrichment produce the same field.

Wire the pass into the parser pipeline after the object is fully structured but before markdown/validation:

```python
# In parse_creature():
monster_ability_db_pass(struct)
ability_enrichment_pass(struct)  # <-- here
license_pass(struct)
```

### 4. Build the Regex Extractor

Start with conservative regex patterns. The goal is to catch the easy 70-80% without false positives.

Structure: `pfsrd2/enrichment/regex_extractor.py`

Each extraction type gets:
- A pattern or set of patterns
- An extraction function that returns structured objects or empty list
- A keyword detector for flagging (detects the keyword is present even if extraction fails)

```python
def extract_save_dc(text):
    """Returns a list of save_dc objects."""
    ...

def extract_area(text):
    """Returns a list of area objects."""
    ...
```

The top-level `extract_all()` runs all extractors and returns:
- The enriched object (or None if nothing extracted)
- A dict of missed keywords `{keyword: (detected_count, extracted_count)}`

### 5. Build False Alarm Filters

Many keyword detections are false alarms — "damage" in "resistance to damage", "DC" in "creature's Fortitude DC". Build patterns that suppress these:

```python
_FALSE_ALARM_PATTERNS = {
    "damage": [
        re.compile(r"resistance \d+ to .{0,30}damage", re.I),
        re.compile(r"(?:bonus|penalty) to (?:attack and )?damage", re.I),
        ...
    ],
}
```

The keyword count minus false alarm count determines whether to flag for review. Iterate on these — sample flagged records, classify them, add patterns for the clear false alarms.

### 6. Run the Regex Enrichment

```bash
# First time: populate DB (run the parser)
PFSRD2-Parser/bin/pf2_run_creatures.sh

# Back up the loaded DB for fast iteration
cp ~/.pfsrd2/enrichment.db ~/.pfsrd2/enrichment.db.loaded

# Run regex enrichment
bin/pf2_enrich_abilities --force-version

# Check stats
bin/pf2_enrich_abilities --stats

# Iterate: restore backup, tweak regex, re-enrich
cp ~/.pfsrd2/enrichment.db.loaded ~/.pfsrd2/enrichment.db
bin/pf2_enrich_abilities --force-version
```

### 7. Analyze Flagged Records

After regex enrichment, examine what's flagged:

```bash
# By type
sqlite3 ~/.pfsrd2/enrichment.db "
SELECT review_reason, COUNT(*) FROM ability_records
WHERE needs_review = 1
GROUP BY review_reason ORDER BY COUNT(*) DESC;
"

# Sample a category
sqlite3 ~/.pfsrd2/enrichment.db "
SELECT name, json_extract(raw_json, '$.text')
FROM ability_records
WHERE review_reason = 'unextracted: damage(1)'
ORDER BY RANDOM() LIMIT 20;
"
```

For each category, decide:
- **More regex patterns** — if there's a consistent pattern the regex missed
- **HTML fix** — if the issue is inconsistent formatting in the source HTML (e.g., "15-foot-radius emanation" should be "15-foot emanation")
- **False alarm filter** — if the keyword appears in a non-extractable context
- **LLM tier** — if the pattern is too variable for regex

### 8. Fix HTML Where Appropriate

When the issue is inconsistent HTML formatting rather than a parser limitation, fix the HTML in `pfsrd2-web/`. This is the project's core philosophy — HTML bugs get fixed in HTML, not worked around in code.

Example: "15-foot-radius emanation" → "15-foot emanation" across 15 creature files.

After fixing HTML:
1. Delete the enrichment DB
2. Re-run the parser (repopulates DB with corrected text)
3. Re-run enrichment

### 9. Build LLM Prompts

For patterns too variable for regex, build per-type LLM prompts. The prompt structure that works:

1. **State the task clearly** — "You are extracting X from Pathfinder 2E ability text"
2. **List specific patterns to look for** — bullet list of patterns
3. **List what NOT to extract** — important for reducing false positives
4. **Give examples** — 3-4 input/output examples including a "none" case
5. **Specify output format** — semicolon-separated list, or "none"

```python
FREQUENCY_PROMPT = """You are extracting frequency constraints from Pathfinder 2E ability text.

Scan the ENTIRE text carefully. Look for ALL instances of:
- "once per X"
- "X times per Y"
- "can't ... again for X"

Return every frequency constraint found as a semicolon-separated list.

Ability: {name}
Text: {text}

Frequency constraints found:"""
```

**Iterate the prompt against known test cases.** Write validation tests that run against the local LLM:

```python
@skip_no_ollama
class TestFrequencyLLM:
    def test_breath_weapon_recharge(self):
        result = extract_frequency_llm("Breath Weapon", "...")
        assert "1d4 rounds" in result
```

The LLM response parser should:
- Filter "none" and noise phrases
- Validate extracted values against the original text (prevents hallucination)
- Deduplicate

### 10. Run LLM Enrichment

```bash
# All at once (preferred — LLM calls are cached so subsequent runs are fast):
bin/pf2_enrich_abilities --all

# Or per type if needed:
bin/pf2_enrich_abilities --llm frequency
bin/pf2_enrich_abilities --llm area
bin/pf2_enrich_abilities --llm dc
bin/pf2_enrich_abilities --llm damage
```

The LLM tier clears the `needs_review` flag for each type it processes (whether it extracts something or confirms there's nothing to extract).

### 11. Apply Enrichments

**Regex enrichment is applied inline** — the parser's enrichment pass calls `extract_all()` when inserting new records or finding unenriched existing records. No separate step needed for regex-extractable fields.

For **classification and LLM enrichment**, re-run the parser to merge that data into JSON output:

```bash
PFSRD2-Parser/bin/pf2_run_creatures.sh
```

The enrichment pass checks the DB for each object's identity hash. If enriched data exists and isn't stale, it merges the structured fields into the object. New records are regex-enriched inline.

Use `--no-enrich` to skip inline enrichment (e.g., during from-scratch rebuilds where you want classification to run first).

### 12. Review the Output

```bash
# Check data diff
cd pfsrd2-data && git diff --stat

# Spot-check specific files
git diff monsters/bestiary/adult_black_dragon.json

# Verify only expected changes
# - New structured fields added alongside text: correct
# - Text unchanged: correct
# - Files with no enrichable content unchanged: correct
```

## Key Design Decisions

### Identity Hashing

The identity hash determines whether two objects are "the same" for deduplication. Include fields that define the object's mechanical identity:
- `name`, `text`, `effect`, `frequency`, `trigger`, `requirement`, `cost`
- `action_type.name`
- Sorted trait names

Exclude fields that don't affect mechanics: `links`, `sources`, `universal_monster_ability`.

### Merge vs Replace

Enrichment **merges** — it adds new fields but never overwrites existing ones. For array fields (`saving_throw`, `area`, `damage`), it deduplicates by identity key:
- Save DCs: `(dc_value, save_type)`
- Areas: `(size, shape, unit)`
- Damage: `(formula, damage_type, persistent)`

### Enrichment Versioning

The `enrichment_version` on each record tracks which version of the extraction code produced it. When you make significant changes to extractors, bump the version. The `--force-version` flag re-processes records below the current version (skips human-verified).

### Stale Detection

When the parser re-runs and an object's text has changed (identity hash differs), the old enrichment record is marked `stale`. Stale enrichments are not applied. The inline enrichment automatically creates and enriches a new record with the updated content, so the next merge applies the fresh enrichment. The offline enrichment process (`--all`) also re-extracts stale records.

## Ability Classification

Every ability in the enrichment DB gets an `ability_category` that identifies where it belongs in a creature stat block. This is essential for template/family abilities — when a template says "add Darkvision", the consumer needs to know it goes in `special_senses`, not `automatic_abilities`.

### Classification Tiers (run in order)

1. **Deterministic (action type)** — Reactions → `reactive`, 1/2/3 actions → `offensive`, Free Action + trigger → `reactive`. No DB or LLM needed.
2. **Creature links** — Each creature ability has a definitive category from its stat block position. Direct copy.
3. **Name lookup** — Template/family abilities without creature links are matched by name (case-insensitive) against creature data. Majority vote.
4. **UMA detection** — Name match against `monster_abilities` table in pfsrd2.db. Also assigns category from creature data.
5. **LLM** — Remaining abilities classified using Ollama with a stat block structure prompt. Cached in `llm_cache.db`.

Valid categories: `offensive`, `automatic`, `reactive`, `interaction`, `special_sense`, `hp_automatic`, `communication`

### UMA Detection

Universal Monster Abilities are detected mechanistically — name match against the `monster_abilities` table in `pfsrd2.db`. When detected:
- `is_uma` flag set on the enrichment record
- `universal_monster_ability` object wired from the DB during parser merge
- Applied to ALL abilities (creature, template, family) — creatures that have abilities like "Grab" without HTML links to MonsterAbilities.aspx get the full UMA object from enrichment

### Creature special_senses

Special senses (darkvision, tremorsense, etc.) are abilities with `subtype: "ability"` and `ability_type: "special_sense"`. They participate in enrichment like any other ability — getting UMA objects, category classification, etc.

### Ability Enrichment CLI

```bash
bin/pf2_enrich_abilities --all            # Run everything (preferred)
bin/pf2_enrich_abilities --uma            # UMA detection only
bin/pf2_enrich_abilities --classify       # Deterministic + creature data + name lookup
bin/pf2_enrich_abilities --llm-classify   # LLM classification only
bin/pf2_enrich_abilities                  # Regex + stale re-enrichment
bin/pf2_enrich_abilities --llm damage     # Single LLM type
bin/pf2_enrich_abilities --stats          # Enrichment counts
bin/pf2_enrich_abilities --classify-stats # Category breakdown
```

The `--all` flag runs: UMA → classify → LLM classify → regex (including stale) → LLM frequency/dc/area/damage. All LLM calls are cached in `~/.pfsrd2/llm_cache.db`.

**Stale records**: When a parser run produces abilities with the same identity hash but different `raw_json` (e.g., trait metadata changed), the record is marked stale. The regex pass automatically re-enriches stale records. LLM calls hit cache so re-enrichment is fast.

### What doesn't get ability_category

- **Creature abilities** — not added to JSON output (redundant with stat block position), but stored in the enrichment DB's `ability_creature_links` table for use in classifying template/family abilities
- **Result blocks** (Critical Success/Failure) — not standalone abilities
- **Affliction stages** (Stage 1, Stage 2) — nested sub-entries
- **Spell noise** (~900 records) — spell levels and list items parsed as abilities (PFSRD2-Parser-udk4)

## Change Enrichment (Template/Family Rules)

Template and monster family construction rules use the same enrichment architecture, extended for rule extraction. The base parser extracts raw change text from `<li>` elements; all categorization and effect building happens offline.

### Architecture

```
Parser run → identifies construction sections, extracts raw <li> text
                    ↓
Population pass → stores raw changes + adjustments + links in enrichment DB
                    ↓
Offline enrichment → regex categorization + effect building
                    ↓
Next parser run → merges enriched change_category + effects into JSON output
```

### Effect Types

Effects use JSONPath-style targets and operations:

| Operation | Description |
|-----------|-------------|
| `adjustment` | Add/subtract from a numeric value |
| `replace` | Replace a value entirely |
| `add_item` | Append an item to an array |
| `remove_item` | Remove a named item from an array |
| `remove_all_except` | Remove all items from array except the named `movement_type` |
| `add_items` | Append items: all of them at a `source` path, or one inline `item` (what a family grants, or a pick offers) |
| `add_modifier` | *(deprecated — use `add_item` with `attack_damage`)* |
| `no_op` | Explicit no-change (e.g., "Do not modify the ghost's Hit Points") |
| `replace_one_die` | Change one damage die to a new type |
| `replace_highest_with` | Replace highest speed with a new type (includes `item` template) |
| `set_moral_axis` | Set the good/evil half of the alignment to `value`; `item` is the full alignment trait |
| `set_reach` | Set melee reach to a specific value |
| `size_increment` | Increase size by N categories |
| `select` | Human/tool choice required (see below) |

### Unified Select

All choice/selection operations use a single `select` type with `min`/`max` cardinality:

```json
{
    "operation": "select",
    "target": "$.creature_type.creature_types",
    "selection": {
        "type": "select",
        "min": 0,
        "max": 1,
        "options": [
            {
                "target": "$.creature_type.creature_types",
                "operation": "add_item",
                "name": "Mindless"
            }
        ],
        "description": "optionally add Mindless"
    }
}
```

**Cardinality patterns:**

| Pattern | min | max | Example |
|---------|-----|-----|---------|
| Required choice of one | 1 | 1 | "either amphibious or aquatic trait" |
| Optional | 0 | 1 | "optionally, the mindless trait" |
| Choose any number | 0 | *(omit)* | "any number of the creature's Strikes" |
| Required, unbounded | 1 | *(omit)* | "add drain life to at least one Strike" |

**Pairs:** `same_count` on a `selection` is a slug. The two selects of a record that share it must
have the same number of picks, as when one adds a chimera's new heads and the other says which heads
they replace. The parser fails on a slug that is not on exactly two selects, or whose two selects
have a different `max`. The engines don't enforce it: uneven picks still apply.

**Options are full objects**, not strings. Each option is either:
- A complete effect object (with `target`, `operation`, `name`) for the consumer to apply directly
- A complete data object (with `type`, `subtype`, `name`) to insert at the target

This means consumers never need to construct objects — they pick from the options array and apply as-is.

**Optional `action` field** for select operations that modify existing items:
- `"action": "replace"` — selected items are replaced
- `"action": "remove"` — selected items are removed

### Effect Fields

Each effect object can have these fields:

| Field | Description |
|-------|-------------|
| `target` | JSONPath to the field being modified |
| `operation` | The operation to perform (see table above) |
| `value` | Scalar value for `adjustment`, `replace` |
| `item` | Object to add for `add_item`, or template for `replace_highest_with` |
| `name` | Name for `add_item`/`remove_item` when adding to a name-based array |
| `conditional` | JSONPath condition that must be true for the effect to apply |
| `minimum` | Floor value for adjustments (e.g., "increase by 10 or to 40, whichever is higher") |
| `value_from` | Computed value source (e.g., `"$.skills[*].value \| max"`) |
| `item.level_value` | A number equal to the level, half of it or twice it, that follows later level changes (see `monster-templates.md`) |
| `movement_type` | Speed type for speed operations |
| `selection` | Choice specification for `select` operations |
| `source` | Source path for `add_items` (bulk copy from template); a family's grants and picks have an inline `item` instead |

**Conditionals** use JSONPath expressions against the creature being modified:

```json
{"conditional": "$.creature_type.level >= 4 && $.creature_type.level <= 8"}
{"conditional": "$.offense.speed.movement[?(@.movement_type=='walk')].value > 20"}
{"conditional": "default"}
```

The special value `"default"` means "apply unless a more specific conditional matched."

### Damage Adjustments

Flat damage modifiers use `attack_damage` objects (not modifier objects):

```json
{
    "target": "$.offense.offensive_actions[*].attack.damage",
    "operation": "add_item",
    "item": {
        "type": "stat_block_section",
        "subtype": "attack_damage",
        "formula": "+2",
        "notes": "Elite"
    }
}
```

The `notes` field carries the template/family name. Dice formulas like `"2d6"` work in `formula` as well. The `damage_type` field is included when the text specifies one (e.g., `"damage_type": "negative"`).

### Damage Type Changes

When a template changes Strike damage types (e.g., "physical Strikes changes to negative damage, and those Strikes are magical"), two effects are produced:

```json
[
    {
        "target": "$.offense.offensive_actions[*].attack.damage[*].damage_type",
        "operation": "replace",
        "value": "negative"
    },
    {
        "target": "$.offense.offensive_actions[*].attack.traits",
        "operation": "add_item",
        "item": {"type": "stat_block_section", "subtype": "trait", "name": "magical"}
    }
]
```

The `magical` trait is added only when the text explicitly says "Strikes are magical" (regex: `r"strikes? are magical"`).

### Speed Changes

The `replace_highest_with` operation includes an `item` template so the consumer knows what to create:

```json
{
    "target": "$.offense.speed.movement",
    "operation": "replace_highest_with",
    "movement_type": "fly",
    "item": {"type": "stat_block_section", "subtype": "speed", "movement_type": "fly"}
}
```

When combined with "Remove all other Speeds", a `remove_all_except` effect follows:

```json
{
    "target": "$.offense.speed.movement",
    "operation": "remove_all_except",
    "movement_type": "fly"
}
```

### Link-Based Trait Extraction

Trait effects use `game-obj: "Traits"` links from the raw HTML as the authoritative source, supplemented by regex for traits whose links point to wrong game-obj (e.g., "vampire" linking to MonsterFamilies instead of Traits). Non-Traits links in trait changes produce stderr warnings as potential HTML bugs.

### Adjustment Table Column Selection

When building level-conditional effects from adjustment tables, the enrichment extractor prefers domain-specific columns:
- HP effects: prefer columns with "hp" in the name
- Resistance effects: prefer columns with "resist" in the name
- Weakness effects: prefer columns with "weak" in the name

This avoids picking the wrong column when tables have multiple value columns (e.g., `hp_decrease` + `resistance/feed_hp`).

### Ability Placement via Enrichment DB

When templates or families add abilities (e.g., "Add the following abilities: Darkvision, Negative Healing, Ghostly Passage"), the enrichment pipeline determines where each ability belongs in the creature schema by looking up its `ability_category` in the ability enrichment DB.

The ability enrichment DB tracks 7 categories from creature/NPC parsing:

| Category | Schema Path | Examples |
|----------|-------------|---------|
| `automatic` | `$.defense.automatic_abilities` | Frightful Presence, All-Around Vision |
| `reactive` | `$.defense.reactive_abilities` | Attack of Opportunity, Shield Block |
| `hp_automatic` | `$.defense.hitpoints[*].automatic_abilities` | Negative Healing, Fast Healing, Coffin Restoration |
| `interaction` | `$.stat_block.interaction_abilities` | Smoke Vision, Children of the Night |
| `communication` | `$.statistics.languages.communication_abilities` | Telepathy, Tongues |
| `offensive` | `$.offense.offensive_actions` | Breath Weapon, Constrict, Drink Blood |
| `special_sense` | `$.senses.special_senses` | darkvision, tremorsense, low-light vision |

**How it works:**

1. The change enrichment extractor (`enrichment/change_extractor.py`) detects `category == "abilities"`
2. It calls `_build_ability_placement_effects()` which uses `ability_placement.py`
3. For each ability name in the change, `lookup_ability_categories()` queries the ability enrichment DB (case-insensitive) for the most common category across all creatures
4. Abilities are grouped by target path, producing separate `add_items` effects per target

**Example output** (Ghost template):
```json
{
    "change_category": "abilities",
    "effects": [
        {
            "target": "$.senses.special_senses",
            "operation": "add_items",
            "source": "$.changes[*].abilities",
            "names": ["Darkvision"]
        },
        {
            "target": "$.defense.hitpoints[*].automatic_abilities",
            "operation": "add_items",
            "source": "$.changes[*].abilities",
            "names": ["Negative Healing"]
        },
        {
            "target": "$.defense.automatic_abilities",
            "operation": "add_items",
            "source": "$.changes[*].abilities",
            "names": ["Ghostly Passage"]
        }
    ]
}
```

The `names` field on each effect tells the consumer which abilities from the change's `abilities` array to place at that target. Abilities not found in the DB default to `$.defense.automatic_abilities`.

**Pipeline order matters:**
1. Run creature + NPC parsers first (populates ability enrichment DB with categories)
2. Run change enrichment (`bin/pf2_enrich_changes`) — this does the lookups
3. Run template + family parsers (merges enriched effects into JSON output)

**Addon fields recognized by `_build_ability_placement_effects`:**

Template/family abilities with addon names (Requirements, Trigger, Effect, etc.) are filtered out of the ability list — they're sub-fields of the preceding ability, not standalone abilities.

### CLI

```bash
bin/pf2_enrich_changes                # Enrich unenriched records
bin/pf2_enrich_changes --force        # Re-enrich all (except human-verified)
bin/pf2_enrich_changes --stats        # Show enrichment statistics
bin/pf2_enrich_changes --unknown      # Show records that couldn't be categorized
bin/pf2_enrich_changes --sample 5     # Show sample enriched records
```

### Hand-Verified Overrides (git-stored)

Rules text that regex cannot faithfully encode (conditional level chains,
level-banded resistances, optional `select` grants, `add_strike` derivations)
is enriched by hand and stored in git — `overrides/change_overrides.json` and
`overrides/ability_overrides.json`. `bin/pf2_seed_change_overrides` seeds them
into the DB as `extraction_method='manual'`, `human_verified=1`, which every
re-enrichment query excludes (including `--force`). Seeding is idempotent and
loud on misses: if a change's source text drifts (errata, HTML fix), the
identity hash stops matching and the seeder exits nonzero so the entry gets
re-reviewed. Run it after `pf2_enrich_changes`, before the final parser pass.
See `docs/monster-templates.md` → "Hand-Verified Overrides".

## Files Reference

### Ability Enrichment

| File | Purpose |
|------|---------|
| `pfsrd2/ability_enrichment.py` | Population pass + merge logic |
| `pfsrd2/ability_identity.py` | Identity hashing |
| `pfsrd2/enrichment/regex_extractor.py` | Regex extraction + false alarm filters |
| `pfsrd2/enrichment/llm_extractor.py` | LLM prompts + response parsers (mechanics + category classification) |
| `pfsrd2/enrichment/llm_cache.py` | Persistent LLM response cache (`~/.pfsrd2/llm_cache.db`) |
| `bin/pf2_enrich_abilities` | Offline enrichment CLI (regex, LLM, classify, UMA) |
| `bin/pf2_ability_review` | Inspection/review CLI |
| `docs/ability-enrichment.md` | Design doc for the ability enrichment system |

### Change Enrichment (Template/Family Rules)

| File | Purpose |
|------|---------|
| `pfsrd2/change_enrichment.py` | Population pass + merge logic |
| `pfsrd2/change_identity.py` | Identity hashing for change objects |
| `pfsrd2/change_extraction.py` | HTML extraction (parse_change, adjustments) |
| `pfsrd2/enrichment/change_extractor.py` | Regex categorization + effect building |
| `pfsrd2/ability_placement.py` | Ability category lookup for placement routing |
| `bin/pf2_enrich_changes` | Offline enrichment CLI |

### Unified Ability Parser

| File | Purpose |
|------|---------|
| `universal/ability.py` | Unified ability parser (action types, traits, addons, afflictions) |

### Shared Infrastructure

| File | Purpose |
|------|---------|
| `pfsrd2/sql/enrichment/__init__.py` | DB connection + migration chain |
| `pfsrd2/sql/enrichment/tables.py` | Table/index DDL |
| `pfsrd2/sql/enrichment/queries.py` | CRUD operations |

## Extending to New Object Types

To enrich a new object type (e.g., spell effects, hazard mechanics):

1. **Add tables** — new migration in `pfsrd2/sql/enrichment/__init__.py` for object-specific tables (or reuse existing if the schema fits)
2. **Add identity hash** — determine which fields define the object's identity
3. **Add population pass** — walk the objects in the parser pipeline, insert into DB
4. **Add extractors** — regex patterns in `enrichment/`, LLM prompts in `llm_extractor.py`
5. **Add CLI support** — new script in `bin/` or extend existing
6. **Add tests** — identity hash stability, DB CRUD, extraction patterns, LLM validation
7. **Run the full pipeline** — populate → enrich → apply → verify

The enrichment DB is designed to be shared across object types. The migration chain and connection management host tables for both ability and change enrichment.

## Full Rebuild Order

When rebuilding from scratch (see also `rebuild-enrichment` skill in `.claude/skills/`):

1. **Phase 1**: Run all parsers (populates enrichment DB)
   - Creatures, NPCs, families, templates — can run in parallel (WAL mode + busy timeout)
2. **Phase 2**: Enrich abilities: `bin/pf2_enrich_abilities --all`
3. **Phase 3**: Re-run families + templates (merges enriched abilities into change data)
4. **Phase 4**: Enrich changes: `bin/pf2_enrich_changes`
5. **Phase 5**: Seed hand-verified overrides: `bin/pf2_seed_change_overrides` (must exit 0 — a nonzero exit means stale overrides that need re-review)
6. **Phase 6**: Re-run all parsers (final merge of all enrichment into JSON)
7. **Phase 7**: Verify (check error logs, enrichment stats, diff review)

**Order matters**: abilities must be enriched before changes (changes contain abilities), and overrides seed after regex enrichment so `manual` rows are never re-derived. Three parser runs for families/templates, two for creatures/NPCs.
