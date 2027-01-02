# Family options: what a book lets you choose

Checked against PFSRD2-Parser main `11cedaa8` on 2027-01-02. To see what has
changed since:

```bash
git log 11cedaa8..origin/main -- pfsrd2/family_*.py pfsrd2/monster_family.py
```

If you change how this works, update this file and that line in the same PR. For
the rest of the family parser, see [monster-families.md](monster-families.md). For
options a creature's own page prints, see [creature-options.md](creature-options.md).

## What it is for

Many monster families print choices: "most zombies have one of these abilities",
a chimera's other heads, a lich's alternate powers. Devon's rule is that **every
printed option is offered, and applies as printed.**

The apps (Monster Lab and Encounter Builder) offer only what is in `monster_family.changes`. They ignore `subtypes`.
So an option that is only in `subtypes` is never offered. This work turns each one
into a **pick**: an effect with the operation `select`, whose options hold the effects.

## Where each kind is built

`_parse_monster_family` in `pfsrd2/monster_family.py` runs the passes in order. These
build the printed options. Earlier passes also make a few picks from the page's
creation rules.

| Pass | What it adds | Where |
|---|---|---|
| `_section_picks_pass` | Sections that are one whole pick | `_SECTION_PICKS` |
| `_dragon_options_pass` | Dragons' swaps and spellcasters | `monster_family.py` |
| `family_forms_pass` | Vampires' stronger forms; "usually evil" or "usually unholy" | `family_forms.py` |
| `family_picks_pass` | Most other picks | `_PICKS` in `family_picks.py`, which gathers the tables below |
| `family_variants_pass` | Chimera heads, sinspawn sins | `family_variants.py` |
| `same_count_pass` | Nothing: it checks paired picks. | `family_effects.py` |

The tables that `_PICKS` gathers, one file each: `family_undead.py` (lich,
graveknight, ghost), `family_replacements.py`, `family_spells.py`,
`family_additions.py`, `family_casters.py`, `family_queens.py`, `family_mutant.py`.

Shared helpers for building effects are in `family_effects.py`.

## The rules

**Devon's decisions:**

- Every printed option is offered and applies as printed.
- Nymph queens: print gives a range of levels and no numbers. The numbers rise by
  the creature-building tables, and all five steps, +6 to +10, stay offered.

**The PM's decisions:**

- Nothing is picked by default.
- Every pick has a description. It gives print's own limits, and says so where a
  value is our reading.
- A printed limit goes on the `select` only, not on each effect. Exceptions are
  marked in the code.
- "Becomes evil" is automatic. A hedged wording is a pick: "usually", "almost always"
  or "many become" evil or unholy. `_MAY_BECOME` in `family_forms.py` lists them.
- What the creature had itself stays. A swap takes away only what the family gave.

**Because saved picks are stored by position:**

- A new option goes at the end of its list, and a new pick after the others.
- Never move, remove or reorder what is published.
- Never nest one pick in another.

Each ruling is on its ticket, with the label `rules-ruling`.

## Adding an option

1. Read the page in the book, not only on AoN. If AoN leaves something out, fix
   the HTML first.
2. Add a `Pick` to the right table. Its `text` is a sentence from the page; the
   parser stops if the page no longer has it.
3. List what the page prints beside its options in `_NOT_OFFERED`. An ability that
   is in neither place stops the parser.
4. Try it on a real creature in both engines (see below), alone and with Elite. Include a
   creature that lacks what the option changes.
5. Parse all families before and after, each into its own folder, with the recipe
   below in a loop over `MonsterFamilies.aspx.ID_*`. Compare the two folders with
   `diff -rq`. Only yours should differ. This is a heavy job: take `ares.lock`.

## Code that is merged but not published

On Data `88f9ecb1` these families have picks in the code and none in the data.
The next full family parse would publish all of them, so **never commit a family
run without checking this list**.

| Families | Why they wait |
|---|---|
| 52, 97, 159, 273, 286, 311, 314, 419, 480, 564, 630 | Set 1 (5qq3b) |
| 100, 151, 161, 221, 339, 468, 484, 540, 563, 668 | Set 1 (5qq3b) |
| 91, 471, 489 | Set 2 (137kl) |
| 315 | A store step (isof) |
| 183, 306, 534 | **Held.** Publishing the sample deities now would fix positions that the free deity choice needs (ubpw) |

The same run also changes families that are published already: paired picks get
`same_count`, spell counts printed as "×2" become numbers, links move to the record's
own edition, and "+N to DCs" reaches more DCs. Ticket 137kl has that list.

Two families in the table change what users get today: 480 and 564 always add Unholy now, and
will offer it as a pick. The PM tells Devon before that goes out.

## How to check

```bash
pytest tests/test_family_*.py tests/test_monster_family_*.py
bin/pf2_check_ability_pools /path/to/pfsrd2-data/monster_families
```

The second command finds abilities that no effect uses. The engine would drop them
without a message.

Creatures embed their family, and they read it from `pfsrd2.db`. So after a family
changes, its row is loaded there and the creatures that carry it are parsed again.

**`bin/pf2_run_monster_families.sh` does that load itself, at the end of every run.**
It is a live write, which needs Devon's yes. Even a single
`bin/pf2_monster_family_parse` opens the live `enrichment.db` for writing, or stops if
`PFSRD2_LIVE_STORES=1` is not set.

### Trying something without touching live data

Copy the stores, and write the output to a folder of your own:

```bash
T=~/.cache/mytrial; mkdir -p $T/home/.pfsrd2 $T/data
for d in pfsrd2 enrichment llm_cache; do
  sqlite3 -readonly ~/.pfsrd2/$d.db ".backup $T/home/.pfsrd2/$d.db"
done
cp ~/.pfsrd2/*.json $T/home/.pfsrd2/
env HOME=$T/home PFSRD2_ENRICHMENT_DB=$T/home/.pfsrd2/enrichment.db \
  PFSRD2_LLM_CACHE_DB=$T/home/.pfsrd2/llm_cache.db PFSRD2_OLLAMA_URL=http://127.0.0.1:9 \
  /path/to/python bin/pf2_monster_family_parse -o $T/data /path/to/MonsterFamilies.aspx.ID_480.html
```

Give Python's full path, because a changed `HOME` hides pyenv. The Ollama address is a
dead one on purpose: a page that needs a model call fails instead of making it. Don't
use the `pf2_run_*.sh` scripts for this. Whatever `HOME` is, they write to the
pfsrd2-data folder beside their own checkout.

## What the engines can't do

Two engines apply our data to a creature: one in Go (pfsrd2-data-api) and one in
JavaScript (521-engine, used by the apps). Both must give the same result.

- A condition works on a whole pick, not on one option.
- They don't enforce `min`, or `same_count`.
- A path can't say "a weapon Strike" or "exactly one melee Strike".
- `increase_reach` is in our schema, but Monster Lab must confirm that it reads it
  before the first record uses it.

These were tested in December 2026. Ask pm-521-studios whether they still hold.

## Tickets

Open: 5qq3b and 137kl (the two data sets; t1k6, 1o5z, znpz and parts of et5b and
b3sf close with them), isof, ubpw, eqy0 (nosferatu thrall). d6lx is the audit that
started this. Options printed on a single creature's page are in
[creature-options.md](creature-options.md) (4xjv, now closed).

Closed: plug, qgrz, 7m5a. The first family done this way was the Omen dragon
(bd_521Studios-5sr2, in the 521 ticket store).
