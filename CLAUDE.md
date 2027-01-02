# PFSRD2-Parser Developer Guide

## Issue Tracking

This project uses **beads** for issue tracking. The beads database is in this repo's `.beads/` directory.

Run `bd` commands from within the `PFSRD2-Parser/` directory (or any subdirectory).

## Project Mission

The goal of this project is to **express every aspect of the game system mechanics** available in the source HTML files through a **discrete, structured schema**.

### Structured Data Over Text Blocks

We aim to extract game mechanics into structured JSON fields, not leave them buried in opaque text blocks. This allows:

- **Integration** - Other tools can programmatically access game mechanics
- **Discoverability** - The schema documents the full extent of data exposed
- **Validation** - Structured data can be validated against schemas
- **Querying** - Mechanics can be searched and filtered programmatically

### Iterative Extraction

We don't need to extract everything at once. Some details may remain in text:

- **One-off abilities** - A unique monster ability might have mechanics in its description text
- **Edge cases** - Uncommon mechanics that appear rarely
- **Complex narrative** - Flavor text intertwined with minor mechanical details

**The goal is to progressively pull out mechanics over time through iteration.** Each improvement makes more mechanical data available in structured form.

### What This Looks Like

**Bad - Opaque text block:**
```json
{
  "description": "The creature can make a Strike as a reaction when an enemy moves adjacent to it. This Strike deals an extra 2d6 damage."
}
```

**Good - Structured mechanics:**
```json
{
  "trigger": "enemy_moves_adjacent",
  "action_type": "reaction",
  "action": "Strike",
  "damage_bonus": {
    "dice": "2d6",
    "type": "untyped"
  },
  "description": "The creature can make a Strike as a reaction when an enemy moves adjacent to it."
}
```

The structured version exposes the mechanical components so tools can:
- Identify all reaction abilities
- Calculate expected damage
- Understand trigger conditions
- Generate tooltips or UI elements

## Technical/Architecture Philosophy

This section documents the technical philosophy and architectural principles that guide this project's design decisions.

### Unix Philosophy & Influences

- Deeply influenced by "The Art of Unix Programming" - this shaped the fundamental approach
- Unix philosophy: small tools, text interfaces, composability, processes over threads
- Heavy terminal user, bash/zsh expert
- Right tool for the job - pragmatic over dogmatic

### Code & Complexity

**Inherent complexity vs. accidental complexity:**
- Obsessively avoid accidental complexity
- Code bases under **~10k LOC** are in the realm a single human mind can fully understand
- Keep team codebases below this threshold, interface between teams via documented contracts
- **Working code has more value than most people believe** - allergic to rewrites, prefer evolution
- "Prototype before polishing" - get it working, measure, then optimize
- **"The next right thing" approach:** Deploy working solution first, analyze/optimize after. Prevents analysis paralysis while preserving improvement path.

### Architecture Principles

**Service Design:**
- Strong microservices advocate - small, focused services
- Loathes monoliths but recognizes they can sometimes be the right tool
- **Text is superior default** for inter-service communication
- Binary protocols are optimizations - only use when protocol is proven bottleneck
- Documented interfaces and contracts between teams/services

**Scale Patterns:**
- **Isolation prevents cascading failures:** infrastructure, system, and service isolation
- **Pull > Push:** avoid overwhelming systems, create natural backpressure
- **Async > Sync:** transform to asynchronous as early as possible
- **Orders of magnitude thinking:** solutions that work at 1M/hour fail at 100M/hour
- **Swimlanes/pods/shards:** partition for known capacity and fault containment
- **No cross-DC synchronous dependencies** for critical path
- **Local caching, data replication:** minimize bit travel distance

**The Virtuous Cycle:**
- Scalability → Availability → Performance → Scalability
- Each improvement enables the others

### Technology Selection Principles

- **Scale-appropriate tooling:** Don't use enterprise-grade distributed systems for problems that don't require them
- **Complexity budget:** Complex tools cost learning curve, operational overhead, lock-in - only spend when problem demands it
- **Resist cargo culting:** Popular/trendy ≠ appropriate for your context
- **Deep organizational knowledge compounds:** Team expertise in existing tools is a strategic asset
- **80% fit with known tech > 100% fit with new dependency**
- Justify new dependencies against: learning curve, operational overhead, lock-in, team skill depth, ongoing maintenance burden
- **"Revolutionary" = repackaged patterns:** Vendor claims of breakthrough innovation usually just cross-domain transfer of existing patterns. Look for what they're actually borrowing from.

**Concurrency & Communication:**
- Prefer **processes over threads**
- Prefer **queues over locks**
- Async message passing over shared state

**Object Orientation:**
- Dislikes OOP in most cases
- Prefers **procedural with good interfaces at service level** - less prone to bloat
- Composition over inheritance when OOP is necessary

### Architectural Review Lens

When describing a system or reviewing architecture:
1. Identify coupling points and failure domains
2. Look for synchronous dependencies that could be async
3. Question if scale justifies complexity of proposed tools
4. Suggest isolation strategies to prevent cascade
5. Consider the 10k LOC boundary - should this be multiple services?
6. Check if working code exists that could evolve vs. rewrite

## Architecture Documentation

**Before modifying parsers or adding new content types, read the comprehensive architecture guide:**

→ **[docs/architecture.md](docs/architecture.md)** - Complete parser architecture and design patterns

This document covers:
- Multi-stage pipeline architecture
- Pass-based processing patterns
- HTML extraction techniques
- Structured data extraction strategies
- Database integration patterns
- Schema usage and validation
- Helper functions and utilities
- Error handling patterns
- Best practices and design principles

**For adding new content types specifically:**

→ **[docs/adding-new-parser.md](docs/adding-new-parser.md)** - Step-by-step guide for new parsers

Understanding these patterns is essential for:
- Implementing new parsers correctly
- Following established conventions
- Extracting mechanics into structured fields
- Maintaining consistency across the codebase

**Before creating or modifying schemas:**

→ **[docs/schema-guide.md](docs/schema-guide.md)** - Schema consistency and design guide

This document covers:
- Standard definitions that MUST be identical across all schemas
- Top-level property conventions
- Field ordering and naming patterns
- Schema validation workflow
- Common mistakes to avoid
- When to increment schema versions

**Critical:** Standard definitions (link, source, section, license, etc.) must be copied exactly from existing schemas. Never modify them.

## Running the Code

### Output Directory Handling

**You don't need to delete the data directory between runs.** The parsers overwrite existing JSON files automatically. This means:

```bash
# ❌ Not needed - wastes time
rm -rf ../../pfsrd2-data/shields
./pf2_run_equipment.sh shield

# ✅ Just run directly - files are overwritten
./pf2_run_equipment.sh shield
```

Exception: Only delete data directories when you need to ensure removed items are actually gone (e.g., testing deletion of deprecated content).

### Viewing Content on Archives of Nethys

To see how content renders on the actual website, you can construct URLs from file IDs:

**Pattern:** `https://2e.aonprd.com/<ContentType>.aspx?ID=<ID>&NoRedirect=1`

**Examples:**
- Armor ID 2: `https://2e.aonprd.com/Armor.aspx?ID=2&NoRedirect=1`
- Monster ID 123: `https://2e.aonprd.com/Monsters.aspx?ID=123&NoRedirect=1`
- Skill ID 5: `https://2e.aonprd.com/Skills.aspx?ID=5&NoRedirect=1`

The `&NoRedirect=1` parameter prevents redirects to remastered/legacy versions, showing the specific version you're parsing.

## Error Handling and Recovery

### Error Logging

As pipelines run, errors are recorded in `bin/errors.pf2.<type>.log` files. **ALWAYS check the correct log file after every parser run.** The naming is NOT always the plural of the content type:

| Script | Error Log |
|--------|-----------|
| `pf2_run_creatures.sh` | `errors.pf2.creatures.log` |
| `pf2_run_npcs.sh` | `errors.pf2.npc.log` |
| `pf2_run_monster_families.sh` | `errors.pf2.monster_family.log` |
| `pf2_run_monster_templates.sh` | `errors.pf2.monster_template.log` |
| `pf2_run_traits.sh` | `errors.pf2.trait.log` |
| `pf2_run_conditions.sh` | `errors.pf2.condition.log` |
| `pf2_run_skills.sh` | `errors.pf2.skill.log` |
| `pf2_run_equipment.sh <type>` | `errors.pf2.<type>.log` |
| `pf2_run_sources.sh` | `errors.pf2.source.log` |
| `pf2_run_monster_abilities.sh` | `errors.pf2.monster_abilities.log` |
| `pf2_run_feats.sh` | `errors.pf2.feat.log` |
| `pf2_run_spells.sh` | `errors.pf2.spell.log` |
| `pf2_run_domains.sh` | `errors.pf2.domain.log` |
| `pf2_run_actions.sh` | `errors.pf2.action.log` |
| `pf2_run_deities.sh` | `errors.pf2.deity.log` |
| `pf2_run_deity_categories.sh` | `errors.pf2.deity_category.log` |
| `pf2_run_rituals.sh` | `errors.pf2.ritual.log` |
| `pf2_run_ancestries.sh` | `errors.pf2.ancestry.log` |
| `pf2_run_heritages.sh` | `errors.pf2.heritage.log` |
| `pf2_run_animal_companions.sh` | `errors.pf2.animal_companion.log` |
| `pf2_run_companion_advancements.sh` | `errors.pf2.companion_advancement.log` |
| `pf2_run_classes.sh` | `errors.pf2.class.log` |
| `pf2_run_subclasses.sh` | `errors.pf2.subclass.log` |
| `pf2_run_archetypes.sh` | `errors.pf2.archetype.log` |
| `pf2_run_backgrounds.sh` | `errors.pf2.background.log` |
| `pf2_run_languages.sh` | `errors.pf2.language.log` |
| `pf2_run_planes.sh` | `errors.pf2.plane.log` |

**CRITICAL**: The script exit code is 0 even when files fail — errors are logged to the file, not signaled via exit code. You MUST check the log file to know if there were errors. A missing log file means zero errors.

### Zero Errors Policy

**The only acceptable state is 100% of files parsing clean.** There is no such thing as a "pre-existing" error that you can ignore. If a parser run produces errors, those errors must be fixed before committing — even if a prior change caused them. Every error means data loss for that file's content.

- If you find errors after your change: fix them, whether your change caused them or not.
- If an error requires an HTML fix: fix the HTML in pfsrd2-web.
- If an error requires a parser fix: fix the parser code.
- Never commit with known errors. Never dismiss errors as "pre-existing" or "not my problem."
- The error seed workflow exists for fast iteration, not for accepting partial success.

### Error Seed Iteration Workflow

**ALWAYS use this workflow when fixing parser errors.** It avoids re-running thousands of files on every iteration.

The runner scripts have a two-file error system:
- `errors.pf2.<type>.log` — **Output**: failures from the last run (written by the script)
- `errors.pf2.<type>` — **Input**: if this file exists, the script ONLY processes files listed in it

**Iteration steps:**

```bash
# 1. After a run produces errors, seed the error file from the log
mv bin/errors.pf2.creatures.log bin/errors.pf2.creatures

# 2. Run the parser — it now only processes the failing files
bin/pf2_run_creatures.sh

# 3. Check results
wc -l bin/errors.pf2.creatures.log  # How many still failing?

# 4. If still failing, fix code and repeat from step 2
#    (the .log from step 2 becomes the new seed)
mv bin/errors.pf2.creatures.log bin/errors.pf2.creatures
bin/pf2_run_creatures.sh

# 5. When all pass (no .log file produced), remove the seed and do a full run
rm bin/errors.pf2.creatures
bin/pf2_run_creatures.sh

# 6. If the full run is clean, you're done
```

**Why this matters:** A full creature run processes 4000+ files and takes minutes. The seed file lets you iterate on just the failing files in seconds.

**Tip:** You can also add `done` as the last line in the seed file to stop early — useful for testing on a subset:
```bash
head -5 bin/errors.pf2.creatures.log > bin/errors.pf2.creatures
echo "done" >> bin/errors.pf2.creatures
bin/pf2_run_creatures.sh  # Only processes first 5 files
```

## Exception Handling Philosophy

**Fail Fast: Exceptions Should Propagate**

We intentionally let exceptions bubble up immediately rather than catching them. This is because:

1. **Faster debugging** - Immediate failures are easier to diagnose than silent errors
2. **Error log accuracy** - Failed files get logged for targeted reprocessing
3. **Clean recovery** - The error file reprocessing feature works best with fast failures

### When to Catch Exceptions

**Only catch exceptions when:**

1. You know **exactly** what the problem is
2. You can handle it correctly for **100% of cases**
3. The exception represents expected behavior (not a bug)

### When NOT to Catch

**Do NOT catch exceptions for:**

- Parsing edge cases you're unsure about
- HTML structure variations that might indicate bugs
- Cases where you're guessing at the right behavior
- Anything that should be investigated manually

**Example - Bad:**
```python
try:
    parse_creature_stats(html)
except Exception:
    pass  # Silent failure - we don't know what went wrong
```

**Example - Good:**
```python
# Let it fail fast - the error log will capture it
parse_creature_stats(html)
```

**Example - Acceptable catch:**
```python
try:
    ability_score = int(stat_text.strip())
except ValueError:
    # This is a known case: some creatures have "-" for missing scores
    # We handle this 100% correctly by setting to None
    ability_score = None
```

## Development Workflow: Start Simple, Iterate

When implementing a new parser, follow this proven workflow:

### 1. Look at Existing Parsers First

**Before writing any code, examine similar parsers:**
- Adding armor parser? Look at how creatures handle stat blocks
- Need edition detection? Check how traits or creatures do it
- Extracting bonus values? See how creatures handle AC/saves
- Building structured objects? Find examples in creature.schema.json

**Why:** Consistency matters. Reusing patterns means:
- Less debugging (patterns are already proven)
- Easier maintenance (everything works the same way)
- Better integration (consumers understand the patterns)

**Example workflow:**
```bash
# Need to add edition field to armor?
grep -r "edition" pfsrd2/*.py
# Find: creatures.py uses edition_pass()
# Copy that pattern exactly
```

### 2. Start Simple, Let Data Teach You

**Phase 1 - Basic extraction:**
- Get the name
- Extract a few obvious fields
- Run on ALL files
- See what breaks

**Phase 2 - Discovery:**
- Errors reveal edge cases
- Missing data shows new fields
- Assertions catch unknowns

**Phase 3 - Refactor:**
- Break large functions into helpers
- Add structured objects for mechanics
- Update schema

**Don't try to be perfect on the first pass.** Run early, run often, let failures guide you.

### 3. The Pass-Based Pipeline

Every parser follows the same pipeline pattern. Order matters:

```python
def parse_armor(filename, options):
    # 1. Extract from HTML
    details = parse_armor_html(filename)

    # 2. Build initial structure
    struct = restructure_armor_pass(details)

    # 3. Extract mechanics and content
    aon_pass(struct, basename)
    section_pass(struct)

    # 4. Restructure for output format
    restructure_pass(struct, "stat_block", find_stat_block)

    # 5. Normalize data types
    normalize_numeric_fields_pass(struct)

    # 6. Add metadata
    game_id_pass(struct)
    license_pass(struct)

    # 7. Format text content
    markdown_pass(struct, struct["name"], '')

    # 8. Determine edition BEFORE cleanup
    edition = edition_pass(struct['sections'])
    struct['edition'] = edition

    # 9. Clean up (must be last!)
    remove_empty_sections_pass(struct)

    # 10. Validate
    validate_against_schema(struct, "armor.schema.json")
```

**Critical ordering:**
- `edition_pass()` before `remove_empty_sections_pass()` (needs section structure intact)
- `normalize_numeric_fields_pass()` after text extraction (converts strings to objects)
- Schema validation last (catches all issues)

### 4. Test Incrementally

```bash
# Single file (fast feedback)
./pf2_armor_parse -o $PF2_DATA_DIR $PF2_WEB_DIR/Armor/Armor.aspx.ID_10.html

# Full pipeline (find all edge cases)
./pf2_run_armor.sh

# Check results
cat errors.pf2.armor.log
```

**Iterate quickly:** single file → fix → single file → fix → full pipeline

## Function Design Philosophy

### Optimize for Brittleness, Not Defensiveness

**Bad - Defensive programming that silently ignores unknowns:**
```python
# Only extract fields we know about, ignore everything else
known_fields = {'Price': 'price', 'AC Bonus': 'ac_bonus'}
for label_text, field_name in known_fields.items():
    label_tag = bs.find('b', string=lambda s: s and s.strip() == label_text)
    if label_tag:
        value = extract_value(label_tag)
        if value:
            stats[field_name] = value
```

**Good - Fail fast when encountering unknowns:**
```python
# Extract ALL labels from HTML and fail if we don't recognize one
recognized_labels = {'Price', 'AC Bonus', 'Dex Cap', 'Source'}
for bold_tag in bs.find_all('b'):
    label = bold_tag.get_text().strip()
    assert label in recognized_labels, f"Unknown label: {label}"
    # ... extract the value
```

**Why:** If the HTML changes or new fields are added, we want to fail immediately rather than silently skipping data. This makes the parser brittle by design - it will break when something unexpected appears, forcing us to investigate and update the parser.

### Keep Functions Small and Focused

Functions should be:
- **Short** - Most functions should fit on one screen (< 50 lines)
- **Simple to describe** - If you need multiple "and" or "or" clauses to describe what a function does, it's probably doing too much
- **Single responsibility** - Each function handles one transformation or extraction task

**Exceptions:** Main parse functions (like `parse_armor()`) can be longer if they're just a clean list of pass function calls.

### Use Local Helper Functions Liberally

Use private functions (prefixed with `_`) to break down complex logic:

```python
def section_pass(struct):
    """Extract armor-specific fields from the stat block HTML."""
    sb = find_stat_block(struct)
    text = sb.get('text', '')
    if not text:
        return

    bs = BeautifulSoup(text, 'html.parser')

    _extract_traits(bs, sb)
    _extract_source(bs, struct)
    _extract_armor_stats(bs, sb)
    _remove_redundant_sections(bs)
    _extract_description(bs, struct)
    _cleanup_stat_block(sb)
```

Each `_handle_*` or `_extract_*` function is focused on one specific task and easy to understand in isolation.

**Example from creatures.py:**
```python
def creature_stat_block_pass(struct):
    def _handle_sections(sb, struct):
        # ... focused on moving sections

    def _handle_title_before_speed(sb):
        # ... focused on title handling

    def _strip_br(data):
        # ... focused on cleaning breaks

    # Main logic is clean and readable
    sb = find_stat_block(struct)
    _handle_title_before_speed(sb)
    # ... more calls to focused functions
```

### Use .strip() Liberally

**Always use `.strip()` after extracting text from HTML.** HTML often contains leading/trailing whitespace, newlines, and other invisible characters.

**Good:**
```python
trait_name = get_text(link).strip()
trait_link = link.get('href', '').strip()
label = bold_tag.get_text().strip()
source['name'] = source['name'].strip()
```

**Why:** Prevents data quality issues like:
- Trailing spaces before punctuation (`"gauntlets ."`)
- Extra newlines in field values (`"\nSource"`)
- Inconsistent spacing causing comparison failures

**Rule of thumb:** If you're extracting text from HTML or getting an attribute value, immediately call `.strip()` on it.

## JSON Schemas: The Contract

The JSON schema files in `pfsrd2/schema/` are **documentation contracts** that define:

1. **What fields exist** - The complete structure of each data type
2. **What data is exposed** - All mechanical properties available for integration
3. **Field types and constraints** - Valid values, required vs optional fields
4. **How to consume the data** - Tools can parse schemas to understand the data

### Schema Philosophy

When adding new structured fields:

1. **Update the schema** - The schema should always reflect current output
2. **Document intent** - Use descriptions to explain what mechanics each field captures
3. **Think about consumers** - What would someone integrating this data need to know?

If you extract a new mechanical property from text into structured data, update the schema to reflect it. The schema is how we communicate "the full extent of data exposed" to integrators.

## Structured Data for Game Mechanics

### Bonus Objects: Supporting Pathfinder's Stacking Rules

Pathfinder 2e has specific bonus stacking rules: bonuses of the same type don't stack (only highest applies), but bonuses of different types do stack. To support this, we use structured bonus objects:

**Bad - Just a number:**
```json
{
  "ac_bonus": 4,
  "check_penalty": -2
}
```

**Good - Bonus objects with type information:**
```json
{
  "ac_bonus": {
    "type": "bonus",
    "subtype": "ac",
    "bonus_type": "armor",
    "bonus_value": 4
  },
  "check_penalty": {
    "type": "bonus",
    "subtype": "skill",
    "bonus_type": "armor",
    "bonus_value": -2
  }
}
```

**Why this matters:**
- Game logic can check `bonus_type` to determine stacking
- Multiple armor bonuses don't stack (same `bonus_type: "armor"`)
- Armor bonus + shield bonus DO stack (different `bonus_type`)
- Consistent structure across all bonus/penalty fields

**IMPORTANT - Choosing bonus_type:**

When implementing bonuses and penalties, **always check with the user about what `bonus_type` to use**. The correct bonus_type depends on game mechanics:

- **Armor**: `bonus_type: "armor"` for AC bonuses and penalties from wearing armor
- **Shields**: `bonus_type: "shield"` for AC bonuses and speed penalties from shields
- **Dexterity**: `bonus_type: "dexterity"` for dex cap on armor

Don't assume - different equipment types may use different bonus_type values even for similar-looking fields. For example:
- Armor speed penalty: `bonus_type: "armor"`
- Shield speed penalty: `bonus_type: "shield"`

**Common bonus patterns:**
```json
// AC bonuses
{"type": "bonus", "subtype": "ac", "bonus_type": "armor", "bonus_value": 4}
{"type": "bonus", "subtype": "ac", "bonus_type": "shield", "bonus_value": 2}
{"type": "bonus", "subtype": "ac", "bonus_type": "dexterity", "bonus_cap": 3}

// Speed penalties (negative values)
{"type": "bonus", "subtype": "speed", "bonus_type": "armor", "bonus_value": -5, "unit": "feet"}
{"type": "bonus", "subtype": "speed", "bonus_type": "shield", "bonus_value": -5, "unit": "feet"}

// Skill penalties
{"type": "bonus", "subtype": "skill", "bonus_type": "armor", "bonus_value": -2}
```

### Complex Field Structures

Some game mechanics need more than simple values:

**Bulk (handles special "L" value):**
```json
{
  "bulk": {
    "type": "stat_block_section",
    "subtype": "bulk",
    "value": 2,        // integer or null for "L"
    "display": "2"     // string representation
  }
}
```

**Speed penalties (with unit):**
```json
{
  "speed_penalty": {
    "type": "bonus",
    "subtype": "speed",
    "bonus_type": "armor",
    "bonus_value": -5,
    "unit": "feet"     // explicit unit for clarity
  }
}
```

**Trait links (minimal structure):**
```json
{
  "traits": [
    {
      "name": "Comfort",
      "link": "/Traits.aspx?ID=203"
    }
  ]
}
```

### The 'sections' Key Requirement

Many universal passes (like `edition_pass()`) recursively walk section trees. This requires all sections to have a `sections` key, even if empty:

**Will break edition_pass:**
```python
{
  'type': 'section',
  'name': 'Description',
  'text': 'Some text'
  # Missing 'sections' key!
}
```

**Works correctly:**
```python
{
  'type': 'section',
  'name': 'Description',
  'text': 'Some text',
  'sections': []  # Even if empty!
}
```

**Why:** Universal functions like `edition_pass()` do:
```python
for detail in details:
    result = edition_pass(detail['sections'])  # Assumes key exists
```

**Rule:** When creating section objects, always include `'sections': []`

### Edition Detection Pattern

The `edition_pass()` function determines legacy vs remastered:

```python
def edition_pass(details):
    for detail in details:
        if detail['name'] == "Legacy Content":
            return "legacy"
        result = edition_pass(detail['sections'])
        if result == "legacy":
            return result
    return "remastered"
```

**To use it:**
1. Extract any "Legacy Content" section from HTML
2. Call `edition_pass(struct['sections'])` BEFORE `remove_empty_sections_pass()`
3. Set `struct['edition']` with result
4. Now cleanup passes can remove the empty Legacy Content section

**Example:**
```python
# 1. During extraction, create Legacy Content marker if h3 found
if h3_legacy_content:
    struct['sections'].append({
        'type': 'section',
        'name': 'Legacy Content',
        'sections': []
    })

# 2. Later in pipeline, determine edition
edition = edition_pass(struct['sections'])
struct['edition'] = edition

# 3. Finally cleanup (removes empty Legacy Content section)
remove_empty_sections_pass(struct)
```

## Data Versioning for Consumers

**IMPORTANT:** If you're consuming the JSON output data, you should understand the versioning strategy.

### Published schemas: the copy_schema.sh trap

`bin/copy_schema.sh <type>` overwrites the published file for whatever version
the schema currently declares. For an addition that is what you want — a
consumer reading the old version is unharmed by a key it does not look at, so a
single optional field can be published in place with no rev.

For a breaking change it is exactly what you must NOT do. Bump `schema_version`
in the schema AND in the parser FIRST, so publishing writes a new file and
leaves the old contract intact. Nothing warns you if you get this backwards;
the old file is simply gone.

A bump alone doesn't protect the old file when the `schema_version` enum
lists more than one version (creature 1.4 and 1.5, hazard 1.0 and 1.1). The
script then writes one file per listed version, each generated from the
current schema body, so the older published file is rewritten too. Gate a
change meant only for the new version on `schema_version` inside the schema
(as the aonid/corpus `if`/`then` is), or it reaches the old file as well. A
version in the script's `UNPUBLISHED` list is held back and not written.

See "What is a Breaking Change?" below for which is which, and
`docs/schema-guide.md` for the worked example.

### Schema Version Branches

The **pfsrd2-data** repository (JSON output) uses git branches for schema versioning:

**`main` branch:**
- Active development
- Schema may change (including breaking changes)
- ❌ **Do NOT use in production**

**`schema-vX.Y` branches:**
- Stable schema versions
- Created before breaking changes
- ✅ **Use these in production**

### What is a Breaking Change?

**Breaking changes (require new branch):**
- Removing fields
- Renaming fields
- Changing field types
- Changing field semantics

**Non-breaking changes (stay on main):**
- Adding new fields (consumers can ignore them)

## Database Integration

JSON files are the source of truth. The SQLite database (`pfsrd2/sql/`, loaded by `bin/pf2_*_load`) is only for enrichment lookups during parsing and development queries; a new table gets a new `create_db_v_N()` in `pfsrd2/sql/__init__.py`.

## Repository Layout and File Access

`PFSRD2-Parser/`, `pfsrd2-data/` and `pfsrd2-web/` are sibling repos under `/home/devon/MasterworkTools/pfsrd2/` (paths in `bin/dir.conf`). All three are the normal working set: read and edit any of them without asking.

## Iterative Improvement Process

When you identify mechanical data trapped in text blocks:

1. **Survey the scope** - How common is this pattern? Is it in 1 file or 100?
2. **Design the structure** - What fields would expose this mechanic clearly?
3. **Update the parser** - Extract the mechanic into structured fields
4. **Update the schema** - Document the new fields
5. **Verify output** - Check that mechanics are correctly extracted

### Identifying Extraction Opportunities

Look for patterns like:
- **Action types** - "as a reaction", "as a free action", "three actions"
- **Conditions** - "frightened 1", "stunned", "off-guard until end of turn"
- **Damage** - "2d6 fire damage", "1d8 persistent bleed"
- **Triggers** - "when an enemy moves adjacent", "at the start of its turn"
- **Durations** - "for 1 minute", "until the end of its next turn"
- **Requirements** - "must be wielding a shield", "only against flat-footed targets"
- **Frequency** - "once per day", "once per round"

If you see these appearing as text in multiple files, consider extracting them.

### One-Off vs. Systemic

- **One-off** - Single monster has unique ability with embedded mechanics → okay to leave as text for now
- **Systemic** - Pattern appears across many files → extract into structured fields

The iterative approach means we chip away at this over time, progressively exposing more mechanics.

## Key Principles

### Development Philosophy
1. **Look at existing parsers first** - Copy proven patterns before inventing new ones
2. **Start simple, iterate** - Run early, let failures guide you, refactor when patterns emerge
3. **Optimize for brittleness** - Fail fast on unknowns rather than silently ignoring them
4. **Small focused functions** - Break complexity into `_helper_functions()` with single responsibilities

### Data Structure
5. **Structured over opaque** - Extract mechanics into discrete fields, not text blocks
6. **Bonus objects for stacking** - Use structured bonus objects with `bonus_type` for game mechanics
7. **Always include 'sections'** - Section objects need `'sections': []` for recursive passes
8. **Edition before cleanup** - Call `edition_pass()` before `remove_empty_sections_pass()`

### Code Quality
9. **Use .strip() liberally** - Always strip text after extracting from HTML
10. **Pass-based architecture** - Main parse function is a clean list of passes
11. **Order matters** - Normalization after extraction, edition before cleanup, validation last

### PR Review Feedback
Before running a review loop, read "Running a review round" in `.reviewers/README.md`.

12. **Evaluate each suggestion on its merits** - Don't blanket-dismiss reviewer feedback as "out of scope." Every PR should leave the codebase better off.
13. **Tests are never out of scope** - Unit tests for changed code are part of the PR, not a follow-up ticket.
14. **Quick wins over tickets** - If a reviewer suggestion can be addressed with a small, focused change (redundant imports, extracting a helper, fixing a bug), do it now. Only create follow-up tickets for changes that would genuinely expand the PR's scope into a different concern.
15. **Be skeptical, not dismissive** - Evaluate whether a suggestion actually improves the code. Skip suggestions that are pedantic, platform-inappropriate, or add unnecessary complexity. But when a suggestion is valid, act on it.

### Operations
12. **Run from anywhere** - Scripts resolve their own paths via BASH_SOURCE
13. **dir.conf auto-sourced** - Scripts load configuration automatically
14. **Test incrementally** - Single file → full pipeline → check errors
15. **Error log reprocessing** - Use the `.log` rename trick for targeted reruns

### Integration
16. **Schema as contract** - Keep schemas updated to document exposed data
17. **Database for enrichment** - JSON is source of truth, database is for lookups/queries
18. **Iterate progressively** - Don't need to extract everything at once
