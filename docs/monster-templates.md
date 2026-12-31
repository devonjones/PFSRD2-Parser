# Monster Templates

Monster templates are rule sets that modify existing creatures to create variants (elite, weak, undead, elemental, ancestry-adjusted NPCs, etc.). The parser extracts these into structured JSON with machine-readable effects that can drive programmatic template application.

## Architecture

The template data is designed for a two-stage workflow:

1. **Parser** (this code) extracts structured instructions from HTML
2. **Downstream service** reads those instructions and generates RFC 6902 JSON Patches via [wI2L/jsondiff](https://github.com/wI2L/jsondiff) (Go) or [fast-json-patch](https://github.com/nicedoc/fast-json-patch) (Node)

The parser never modifies creature JSON directly. It produces the *instructions* that tell downstream code what patches to build.

## JSON Structure

```
{
  "name": "Elite",
  "type": "monster_template",
  "aonid": 22,
  "game-obj": "MonsterTemplates",
  "game-id": "...",
  "sources": [...],
  "text": "Description text...",
  "monster_template": {
    "name": "Elite",
    "type": "stat_block_section",
    "subtype": "monster_template",
    "changes": [...],        // Array of change objects
    "abilities": [...],      // Abilities to add (optional)
    "adjustments": [...]     // Level-based value table (optional)
  },
  "edition": "remastered",
  "license": {...},
  "schema_version": 1.0
}
```

### Change Objects

Each `<li>` item from the template's adjustment list becomes a change object:

```json
{
  "type": "stat_block_section",
  "subtype": "change",
  "text": "Increase the creature's AC, attack modifiers, DCs...",
  "change_category": "combat_stats",
  "effects": [...]
}
```

**`change_category`** classifies what the change modifies:

| Category | Description |
|----------|-------------|
| `level` | Creature level adjustment |
| `combat_stats` | AC, saves, perception, skills, attack bonuses, DCs |
| `damage` | Strike and ability damage |
| `hit_points` | HP adjustments (often table-driven) |
| `traits` | Add/remove/replace creature traits |
| `immunities` | Add immunities |
| `weaknesses` | Add weaknesses (may be level-dependent) |
| `resistances` | Add resistances (may be level-dependent) |
| `languages` | Add languages |
| `senses` | Add darkvision, tremorsense, etc. |
| `speed` | Add or modify movement speeds |
| `skills` | Add or modify skills |
| `spells` | Add or replace spells |
| `strikes` | Add or modify Strikes |
| `abilities` | Add new abilities |
| `attributes` | Modify attribute modifiers |
| `size` | Change creature size |
| `gear` | Add or remove equipment |

### Effect Objects

Each effect is a single instruction for the patch generator:

```json
{
  "target": "$.defense.ac.value",
  "operation": "adjustment",
  "value": 2
}
```

**Fields:**

| Field | Required | Description |
|-------|----------|-------------|
| `target` | yes | JSONPath to the field(s) being modified |
| `operation` | yes | What to do (see operations table) |
| `value` | no | Literal value for the operation |
| `value_from` | no | JSONPath expression to compute the value |
| `conditional` | no | JSONPath predicate — skip if false, or a keyword (see Conditionals) |
| `item` | no | Object to add (for `add_item`/`add_strike`) |
| `source` | no | JSONPath to items to copy (for `add_items`) |
| `modifier` | no | Modifier object to append (for `add_modifier`) |
| `selection` | no | Selection descriptor (for `select`) |
| `minimum` | no | Lowest value the result can have |

**Operations:**

| Operation | Description |
|-----------|-------------|
| `adjustment` | Add `value` to the target's current numeric value |
| `add_item` | Append `item` to the target array |
| `add_items` | Append multiple items (from `source` path) |
| `add_modifier` | Append `modifier` to the target's modifiers array |
| `add_strike` | Derive a natural Strike from the creature's lowest melee Strike (see below) |
| `fill` | Set every match that has no value to `value_from` |
| `no_op` | Explicitly no mechanical effect (flavor-only change) |
| `replace` | Replace the target's value with `value` |
| `replace_one_die` | Change one damage die's type to `value` |
| `replace_highest_with` | Replace the highest speed with a new movement type |
| `remove_item` | Remove the item matching `name`, or every item in `names`, from the target array; an effect has one or the other |
| `remove_all_except` | Remove every item except those in `names` |
| `set_moral_axis` | Set the good/evil half of the alignment to `value` ("Evil"), keeping the lawful/chaotic half; `item` is the full alignment trait. Emitted only when the text says outright that the creature becomes evil, never for "usually becomes evil" |
| `set_reach` | Lower Strike reach (adjusts Reach trait values; never raises). Numeric `value` lowers existing Reach traits; `value: {"baseline": B, "notable": N}` additionally gives baseline melee strikes (no Reach trait) a copy of `item` — the canonical Reach trait — at B feet, while trait-bearing strikes drop to N |
| `size_increment` | Step the creature's size up/down by `value` categories |
| `select` | Requires human input (see Selection Framework) |

**`add_strike`** encodes the recurring "Add a jaws/beak/fangs Strike. It deals
damage equal to the creature's lowest melee Strike" rules text. The `item`
carries:

| Item field | Description |
|------------|-------------|
| `weapon` | Name of the new Strike (e.g. `"beak"`) |
| `damage_type` | Damage type of the derived Strike |
| `traits` | Optional Strike traits — strings or `{"name": ..., "value": ...}` objects (e.g. Versatile B) |
| `skip_if_weapons` | Optional list — skip the effect if the creature already has a matching Strike |

The consumer copies the lowest melee Strike's primary damage (dice and
modifier, not riders) and applies the listed traits.

### Conditionals

Conditionals are JSONPath predicates evaluated against the creature being modified. The patch generator should evaluate them and skip the effect if false.

```json
{"conditional": "$.creature_type.level <= 0", ...}
{"conditional": "default", ...}
{"conditional": "$.offense.speed.movement[?(@.movement_type=='land')].value > 20", ...}
{"conditional": "$.creature_type.level >= 8 && $.offense.speed.movement[?(@.movement_type=='fly')].value == null", ...}
```

`"default"` means "apply this effect if no other conditional in the same chain matched."

`"base_has_no_dc"` means "apply this effect only if the creature had no DCs before the template or family."

Conditional effects in the same change form a first-match chain **only when
they share both a target and an operation** (e.g. the rarity pair: Common→
Uncommon / Uncommon→Rare `replace` effects on `$.creature_type.rarity` —
evaluate in order, apply the first match, or fall through to `"default"`).
Effects with different targets or operations evaluate their conditionals
independently — a type-list removal and its badge-array mirror carry the same
conditional and both fire. Item-accumulating operations (`add_item`,
`add_items`, `remove_item`, `add_modifier`) on a shared target also all apply
rather than first-match. This matches the pfsrd2-data-api template engine's
implemented semantics (`isAccumulatingOp`).

Compound predicates join comparisons with `&&`. Comparing a filtered path
`== null` is a presence guard — true when no element matches the filter
(e.g. "add a fly Speed *unless the creature already has one*").

### Computed Values

Some effects derive their value from the creature's existing stats:

```json
{
  "target": "$.offense.speed.movement",
  "operation": "add_item",
  "item": {"type": "stat_block_section", "subtype": "speed",
           "name": "swim", "movement_type": "swim"},
  "value_from": "$.offense.speed.movement[?(@.movement_type=='land')].value / 2",
  "minimum": 15
}
```

The `value_from` field is a JSONPath expression with optional operators (`/ 2`, `| max`, `| min`, `| max / 2`, `| max - N`, `| max + N`). The `minimum` field sets a floor.

| Expression | Meaning |
|------------|---------|
| `$.skills[*].value \| max` | Highest skill modifier |
| `$.offense.speed.movement[*].value \| max` | Fastest speed |
| `$.offense.speed.movement[?(@.movement_type=='land')].value / 2` | Half land speed |
| `$.offense.speed.movement[*].value \| max / 2` | Half the fastest speed |
| `$.skills \| high_for_level` | High skill value from the building rules table |
| `$.creature_type.level \| dc_for_level` | Standard DC for the level; ` + 2` is the hard DC, ` - 1` is one less |
| `$.creature_type.level \| high_spell_dc_for_level` | High spell DC for the level; also `moderate_spell_dc_for_level` |
| `$.offense.offensive_actions[*].spells.saving_throw.dc \| max - 4` | The highest spell DC, less 4 |
| `$.defense.saves.will.value \| max + 10` | Will DC |

Speed divisions round down to the nearest 5-foot increment, per the halved-Speed
convention in the building rules.

### Numbers That Follow the Level

A number that print makes equal to the creature's level, half of it or twice it has the mark `level_value` on the added item, in place of `value`:

```json
{
  "target": "$.defense.hitpoints[*].resistances",
  "operation": "add_item",
  "item": {"type": "stat_block_section", "subtype": "resistance", "name": "fire",
           "level_value": {"times": 1, "minimum": 1}}
}
```

The number is `times` x level, rounded down, never below `minimum` (0 when absent). The creature keeps the mark beside its `value`, so Elite, Weak or any later level change moves the number. `value_from` reads the level once and stays. The effect has no `value`, `value_from` or `minimum` of its own; the schemas refuse them.

## Selection Framework

Some template changes require human decisions. These use `operation: "select"` with a `selection` descriptor that tells the UI what to present.

### Selection Types

**`select_one`** — Choose exactly one option.

```json
{
  "target": "$.offense.offensive_actions[*].attack.traits",
  "operation": "select",
  "selection": {
    "type": "select_one",
    "options": ["versatile P", "versatile S"],
    "description": "...original rules text..."
  }
}
```

Used for: Vampire resistance bypass material, Metal Strike versatile trait.

**`select_n`** — Choose any number of items from a set.

```json
{
  "target": "$.offense.offensive_actions[*].attack",
  "operation": "select",
  "selection": {
    "type": "select_n",
    "description": "Add drain life to any number of the creature's Strikes..."
  }
}
```

Used for: Wight drain life on Strikes, Ghoul paralysis on Strikes.

**`replace_n`** — Replace N existing items with alternatives from a constrained set.

```json
{
  "target": "$.offense.offensive_actions[*].spells.spell_list[*].spells",
  "operation": "select",
  "selection": {
    "type": "replace_n",
    "constraint": "fire",
    "description": "If the creature can cast spells, you can replace spells with fire spells..."
  }
}
```

Used for: All six elemental templates (Air, Earth, Fire, Metal, Water, Wood).

**`remove_n`** — Remove N items based on context.

```json
{
  "target": "$.statistics.gear",
  "operation": "select",
  "selection": {
    "type": "remove_n",
    "description": "Typically, you remove any combat items..."
  }
}
```

Used for: Retired template gear removal.

### Selection Fields

| Field | Description |
|-------|-------------|
| `type` | `select_one`, `select_n`, `replace_n`, or `remove_n` |
| `options` | Explicit list of choices (when known) |
| `constraint` | Named constraint for the choices (e.g., `"lore"`, `"bypass_material"`, element name) |
| `description` | Original rules text — display to the user |

### UI Integration

The downstream application should:

1. Walk the `effects` array for each change
2. For non-`select` operations, compute and apply the patch directly
3. For `select` operations, present the selection UI based on `selection.type`
4. After user input, generate the appropriate patches
5. Apply all patches to a copy of the creature JSON
6. The original + patch set enables showing a diff of what changed

## Abilities

Templates that add abilities have them pre-extracted as structured objects:

```json
{
  "type": "stat_block_section",
  "subtype": "ability",
  "name": "Ghostly Passage",
  "action_type": {
    "type": "stat_block_section",
    "subtype": "action_type",
    "name": "One Action"
  },
  "text": "The creature Flies and can pass through walls...",
  "links": [...]
}
```

Abilities appear in two locations:
- **On a change object** (`change.abilities`) — when the change says "Add the following abilities" and lists them inline
- **On the stat block** (`monster_template.abilities`) — when abilities appear outside the `<ul>` list

The `abilities` change category effect points to these:

```json
{
  "target": "$.defense.automatic_abilities",
  "operation": "add_items",
  "source": "$.monster_template.changes[*].abilities"
}
```

## Adjustments Tables

Level-dependent values (HP, weaknesses, resistances) are stored both as raw table data and as computed effects.

**Raw table (for display):**

```json
"adjustments": [
  {"type": "stat_block_section", "subtype": "adjustment",
   "starting_level": "1 or lower", "hp_increase": "10"},
  {"type": "stat_block_section", "subtype": "adjustment",
   "starting_level": "2-4", "hp_increase": "15"},
  ...
]
```

**Computed effects (for patching):**

```json
"effects": [
  {"conditional": "$.creature_type.level <= 1",
   "target": "$.defense.hitpoints[*].hp",
   "operation": "adjustment", "value": 10},
  {"conditional": "$.creature_type.level >= 2 && $.creature_type.level <= 4",
   "target": "$.defense.hitpoints[*].hp",
   "operation": "adjustment", "value": 15},
  ...
]
```

The adjustments table is preserved for UI display. The effects are the machine-readable version for patch generation.

## Template Coverage

All 55 templates parse with 0 errors. All 216 changes across all templates have structured effects (100% coverage). 12 changes use the selection framework for human decisions.

### Template Sources

| Source | Templates | IDs |
|--------|-----------|-----|
| Bestiary (legacy) | Elite, Weak | 1-2 |
| Book of the Dead | Undead, Ghost, Ghoul, Mummy, Shadow, Skeleton, Vampire, Wight, Zombie | 3-11 |
| Dark Archive | Experimental/Mutant/Primeval/Rumored Cryptid | 12-15 |
| Rage of Elements | Air, Earth, Fire, Metal, Water, Wood | 16-21 |
| Monster Core (remastered) | Elite, Weak | 22-23 |
| Howl of the Wild | Amphibious, Frostbound, Miniature, Sandbound, Twinned, Winged, Broodpiercer | 24-30 |
| War of Immortals | Mythic Ambusher/Brute/Caster/Striker | 31-34 |
| NPC Core | Role templates + 17 ancestry templates | 35-55 |

### JSONPath Targets

Effects reference the creature schema. Common targets:

| Target | Description |
|--------|-------------|
| `$.creature_type.level` | Creature level |
| `$.creature_type.size` | Size category |
| `$.creature_type.rarity` | Rarity (Common/Uncommon/Rare/Unique) |
| `$.creature_type.creature_types` | Trait list |
| `$.defense.ac.value` | Armor Class |
| `$.defense.saves.fort.value` | Fortitude save |
| `$.defense.saves.ref.value` | Reflex save |
| `$.defense.saves.will.value` | Will save |
| `$.defense.saves.modifiers` | Bonuses to all saves |
| `$.defense.hitpoints[*].hp` | Hit Points |
| `$.defense.hitpoints[*].immunities` | Immunities array |
| `$.defense.hitpoints[*].weaknesses` | Weaknesses array |
| `$.defense.hitpoints[*].resistances` | Resistances array |
| `$.senses.perception.value` | Perception modifier |
| `$.skills[*].value` | All skill modifiers |
| `$.offense.offensive_actions[*].attack.bonus.bonuses` | Attack bonuses |
| `$.offense.offensive_actions[*].attack.damage` | Strike damage |
| `$.offense.offensive_actions[*].spells.saving_throw.dc` | Spell DCs |
| `$.offense.speed.movement` | Speed array |
| `$.languages.languages` | Languages array |
| `$.statistics.gear` | Gear array |

## Running the Parser

```bash
# Parse all templates
PFSRD2-Parser/bin/pf2_run_monster_templates.sh

# Parse a single template
source PFSRD2-Parser/bin/dir.conf
PFSRD2-Parser/bin/pf2_monster_template_parse -o $PF2_DATA_DIR \
  $PF2_WEB_DIR/MonsterTemplates/MonsterTemplates.aspx.ID_22.html

# Dry run with stdout
PFSRD2-Parser/bin/pf2_monster_template_parse -d --stdout \
  $PF2_WEB_DIR/MonsterTemplates/MonsterTemplates.aspx.ID_22.html
```

Output goes to `pfsrd2-data/monster_templates/<source_name>/`.

### Full Enrichment Cycle

Change effects come from the enrichment DB, so a cold start (or any run after
extractor changes) is a two-pass cycle with an override seed in between:

```bash
PFSRD2-Parser/bin/pf2_run_monster_templates.sh   # 1. stage raw change records
PFSRD2-Parser/bin/pf2_enrich_changes             # 2. regex categorize + build effects
PFSRD2-Parser/bin/pf2_seed_change_overrides      # 3. seed hand-verified overrides
PFSRD2-Parser/bin/pf2_run_monster_templates.sh   # 4. merge effects into output JSON
```

## Hand-Verified Overrides

Some rules text encodes mechanics no regex should be contorted to produce —
conditional level chains ("if the creature is level –1 or 0, instead increase
by 2"), level-banded resistance values, optional `select` grants, size-trait
object replacement. These live in git as `overrides/change_overrides.json`
(change enrichments) and `overrides/ability_overrides.json` (ability_category
corrections), keyed by `(source_name, source_type, change_text)` and ability
name respectively.

`bin/pf2_seed_change_overrides` seeds them into the enrichment DB as
`extraction_method='manual'`, `human_verified=1` — which excludes them from
every re-enrichment pass, including `pf2_enrich_changes --force`. Seeding is
idempotent; the enrichment DB stays disposable.

**Staleness is loud by design**: the identity hash covers the change's source
text, so when AoN errata (or an HTML fix) alters the prose, the override stops
matching and the seeder exits nonzero listing the stale entries. Re-review the
rules text, update the entry, re-seed. Never silently skip a miss.

## Downstream Patch Generation (Planned)

The intended workflow for applying a template to a creature:

```
1. Load creature JSON (e.g., goblin_warrior.json)
2. Load template JSON (e.g., elite.json)
3. For each change in template.monster_template.changes:
   a. Evaluate conditionals against creature
   b. For select operations, collect user choices
   c. Compute values (value_from expressions, table lookups)
   d. Build RFC 6902 patch operations
4. Apply patches to a copy of the creature JSON
5. Output: original creature + patch array + modified creature
```

The patch array enables:
- Showing a highlighted diff of what changed
- Reverting specific changes
- Stacking multiple templates (apply patches in sequence)
- Auditing what a template actually did to a specific creature
