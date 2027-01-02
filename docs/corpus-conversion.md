# Corpus conversion: records from the books we own

Checked against PFSRD2-Parser main `1d08cb64` on 2027-01-02. To see what has
changed since:

```bash
git log 1d08cb64..origin/main -- pfsrd2/corpus_*.py pfsrd2/templated_references.py \
    pfsrd2/reconcile*.py overrides/corpus_divergences.json bin/pf2_corpus_* \
    bin/pf2_templated_references bin/pf2_reconcile
```

If you change how this works, update this file and that line in the same PR.

## What it is for

Archives of Nethys (AoN) doesn't have every creature or hazard, and for some it
has the wrong numbers. The corpus is our own copy of the books Devon owns,
converted from PDF to Markdown in a separate, private repo. This code turns the
stat blocks in it into records with the same schemas as the AoN parsers.

The records have two jobs:

- A creature or hazard that AoN lacks is published as a **corpus record**. It has
  no `aonid`, and it does have a `corpus` field (book, page, printing). Today
  pfsrd2-data holds 195 monsters and 56 hazards like that.
- Every block is also something to check AoN's record against. Devon, 2027-01-01:
  "when we make monsters from the corpus, the goal is to use them to cross check
  the finalized monster that ends up in pfsrd2-data."

The corpus Markdown and the PDFs never go into this repo or into pfsrd2-data.
Tests may use short fragments only.

## What goes in

| Input | What it holds |
|---|---|
| `~/pfsrd2-corpus-wave0-data/<CODE>/<CODE>.md` | A book, in the corpus dialect (`docs/dialect.md` in the corpus repo). `-c` changes the folder. |
| `~/pfsrd2-corpus-wave0-data/printings.tsv` | One row per book: AoN source, edition, printing, release date, errata level |
| A pfsrd2-data folder | AoN's records, sources and `game_id_aliases.json`. It is read, and it is also compared against. |
| `overrides/corpus_divergences.json` | **The ledger**: every ruling about a printed block (below) |
| `overrides/corpus_licenses.json` | Licence decisions for books that print none ([licences-and-credits.md](licences-and-credits.md)) |
| `~/.pfsrd2/pfsrd2.db`, enrichment and model-cache stores | Each block goes through the real parsers, so enrichment can call the model |

## How the parts fit together

`bin/pf2_corpus_creatures` calls `convert_book` (`pfsrd2/corpus_creatures.py`)
once per book, for the kinds CREATURE and HAZARD. It has two modes:

```bash
bin/pf2_corpus_creatures -o DATA_DIR --review review.tsv PZO90149
bin/pf2_corpus_creatures --layers AON_DIR CORPUS_DIR --review review.tsv PZO90149
```

- `-o` is today's publishing path. It writes only the blocks AoN doesn't have.
- `--layers` writes every full block into the corpus layer, twins included, for
  `pf2_reconcile` to compare (the superrepo's `docs/source-layers.md`).

For each book, in order:

1. **The book.** `book_meta` reads the book's `printings.tsv` row. For a book on
   AoN, records cite `sources/<aon source>.json`. For a book AoN lacks,
   `corpus_source` builds a source record from the book's printed licence section.
2. **The blocks.** `corpus_markdown.statblocks` reads each `statblock` fence, and
   joins a "continued" fence to the block it belongs to. The header is
   `NAME CREATURE|HAZARD <level>`. Other fence types are not converted.
3. **Labels and printings.** `block_labels` adds a PFS subtier or a ledger
   encounter label. `ruled_blocks` applies `corpus.printing` rulings for a
   creature the book prints twice. Reference blocks, which cite a base creature
   instead of printing one, are set aside for step 8.
4. **The twin check, from the header alone.** `block_probe` builds the block's name
   and game-id. If the data folder already has that creature (a **twin**), the block
   is skipped in `-o` mode and written in `--layers` mode. The data folder means
   AoN's records plus other books' corpus records; only this book's own earlier
   output is left out. `_present_twin` tries, in order:
   - the game-id;
   - source, page and name, in any case. Every source of a record is a key, not only
     the first. Besides the block's own page, the page of the entry's `# NAME`
     heading counts, if the heading names the block;
   - for a header with a printed count ("ENFORCERS (2)"), the same with the singular.
     The suffix rules are `plural_stems`, shared with `templated_references`; an
     irregular plural needs a `corpus.name` entry.

   The printed level must be the record's. Another level, or more than one record
   found, fails the block, in `--layers` mode too.

   A block with no twin, whose game-id is an alias in `game_id_aliases.json`,
   goes to review instead. `--layers` also writes it, as the alias target's twin.
5. **The parse.** The block is turned into AoN-shaped HTML, then parsed by the same
   `parse_creature` / `parse_hazard` the AoN pages use:
   - `_correct_misprints` applies `statblock.line` entries;
   - `_without_base` cuts a printed base line and keeps it for review;
   - `statblock_html` does the printed forms (`_PRINTED_FORMS`, `_PRINTED_SHAPES`,
     `_PAGE_CITES`, spell and item forms, trait and skill links).

   Then `identity_pass` sets the game-id from the creature's AoN identity.
6. **Repeats.** A block printed twice (an encounter and an appendix) is one record
   if the stats agree. If they don't, the block fails.
7. **Elsewhere in the data.** `existing_match` looks for a record with the same
   name and level, in any source: AoN's, or another book's corpus record. A match
   goes to review and, in `-o` mode, is not written. The book's own earlier output
   is left out of the index (`_without_own_output`), and a block whose game-id this
   book already published is never held back (`own_ids`).
8. **The write and the review.** Each record is written to
   `<out>/<monsters|hazards>/<book slug>/<name>.json`, with the file name made by
   `char_replace`. NPCs go under `monsters/` too. Reference blocks become review
   rows (`templated_references`): one that agrees with its base is silent, and one
   with changes, a mismatch or an unresolved base goes to the review TSV. **No
   adjusted stats are computed.**

A block that fails is reported with its name and the last line of its error, and
the book goes on. A failure for the whole book, such as a book that can't be read
or a book-level check like an unused `reference.base`, is a BOOK FAIL, printed with
its traceback. Either way the exit code is 1.

These run separately:

- `bin/pf2_templated_references CORPUS [DATA]` writes
  `templated_references/wave0.jsonl` (reference blocks, plus prose references
  classified in `overrides/templated_reference_prose.json`).
- `bin/pf2_corpus_game_id_aliases CORPUS [DATA]` rewrites `game_id_aliases.json`
  (`corpus_aliases.generate`). That is **the alias gate**, described below.
- `bin/pf2_reconcile` merges an AoN layer and a corpus layer into one record per
  creature (`pfsrd2/reconcile.py`, `reconcile_books.py`). It has not been run for a
  real book yet (pfsrd2-l6kg.6).

There is no `pf2_run_corpus.sh`. Corpus records have reached pfsrd2-data through
Data PRs built in scratch.

## The ledger: `overrides/corpus_divergences.json`

`standing_rules` applies to a whole book: printed names mapped to AoN's for skills
and traits, and one rule for spell lists printed without ranks. Each item in
`entries` has an `id`, `book`, `creature`, `field`, `evidence`, and the `encoding`
that says what to do. Most kinds also keep the `printed` text.
The kinds that matter most:

| `field` | What it does |
|---|---|
| `identity.page`, `identity.name` | Changes only the input to the game-id, so the record shares AoN's id. The printed name and page stay. |
| `identity.unmatched` | A block whose game-id isn't AoN's, with a reason (`not_on_aon`, `aon_title`, `reprint_override`, `combined_block`). The alias gate reads these. |
| `corpus.name` | The singular name for a plural header ("MANGY WOLVES") |
| `corpus.printing` | Which printing wins when a book prints a creature twice differently. It pins a digest of each printing, so a change to the corpus fails the book until someone rules again. |
| `corpus.encounter` | A label that tells apart blocks with the same name, level and subtier |
| `statblock.line` | One misprinted line, read as corrected, for that creature only |
| `statistics.skills[].name`, `traits[].name` | A printed skill or trait with no AoN page, kept unlinked. For skills, also a misprint for one creature. |
| `reference.base` | Which base a reference block means |
| Entries with a `path` and `class` | Reconcile rulings (Feybound only): `real_difference`, `aon_error` or `converter_bug`. A value over 333 characters is stored as a sha256. |

For some kinds, an entry the book no longer needs is an error: a `statblock.line`
misprint that is gone or already fixed, an unused `reference.base`, a stale
`corpus.printing` or `corpus.encounter` ruling, an `identity.unmatched` creature
that is no longer a miss (below), and a stale reconcile ruling. An unused `identity.page`,
`identity.name`, `corpus.name`, skill or trait entry is not caught.

## The alias gate

When a corpus block's game-id isn't AoN's, something published may have moved, so
`game_id_aliases.json` has to say where. `corpus_aliases.generate` reads the
headers of every wave book that is on AoN (`corpus_game_ids`). A block is a **miss**
(`is_miss`) when its id is neither AoN's nor a permanent alias, and:
- for a published corpus record, only if its entry says `not_on_aon` or
  `combined_block`;
- for any other block, if it has an entry, or if no AoN record has its name and
  level. A same-name, same-level reprint with no entry is reviewed, not aliased.

The gate uses the same twin match as `convert_book`. A block with a twin and no entry
is not a miss. A twin doesn't cancel an entry: under the rules above, a block with one
is still a miss (Shredskins, Boggard Scout).

Every miss needs an `identity.unmatched` entry, and every entry must still be a miss. Rows with
reason `aon_id_changed` are permanent: they are never regenerated, only kept.

Run it on a copy of the data folder, because it rewrites the file in place.

## The rules

**Devon's decisions:**

- Same schemas as the AoN records; the code lives in this repo (2026-12-17).
- A module creature printed as a base plus a weak, elite or template line is the
  base plus an adjustment, not a new creature. A printed Items line replaces
  weapons only. A printed trait line replaces the base's traits. Deltas stack
  (2026-12-17). These rulings are recorded on pfsrd2-7ar but not built (pfsrd2-rb0).
- "When in doubt, we want to be accurate with the book ahead of AoN" (2026-12-22).
  The newest printing wins.
- Infer a spell list's class from its name only when that is unambiguous (2026-12-22).
- Duplicates may be removed from pfsrd2-data, never from pfsrd2-data-corpus (2027-01-01).
- Long book-only descriptions stay local, and short ones may be published
  (2027-01-01, PFSRD2-Parser-qb69b, PR #496 open).

**The PM's decisions:**

- An existing game-id means AoN wins. Same name and level in another book goes to
  review. Anything else is written, under `monsters/`, with the singular name
  (2026-12-18).
- A delta block never resolves silently (2026-12-18).
- Printing and misprint rulings are per creature, never a general loosening of the
  parser (2026-12-27).
- The corpus Markdown keeps what the book prints. A corrected misprint goes in the
  ledger with the printed text. A hand fix to the corpus is only for changes that
  keep the words (2027-01-01).
- No value is invented: Ulthadar prints no attack bonus, so its block fails rather
  than getting one (2027-01-01).
- The twin match in step 4 (2027-01-01).

## How to check

```bash
pytest tests/test_corpus_*.py tests/test_templated_references.py \
    tests/test_templated_reference_schema.py tests/test_game_id_aliases.py \
    tests/test_reconcile.py tests/test_reconcile_books.py tests/test_reconciled_schema_versions.py
```

Run them capped, as in `.reviewers/README.md` rule 4.

For a change to the converter, convert the affected books before and after, into
two scratch folders, and compare them with `diff -rq`. Use copies of the stores
(`PFSRD2_ENRICHMENT_DB`, `PFSRD2_LLM_CACHE_DB`) and a blocked or capped model. Only
the blocks you meant to change may differ. Also compare the failures, block by block.

## Traps

- **Pass a clean copy of pfsrd2-data.** The data folder is compared against, so
  another lane's uncommitted regen changes what counts as a twin.
- `-o` doesn't set the folder compared against. Pass `--data`, or `$PF2_DATA_DIR`
  is used.
- Model-cache keys follow the text. A punctuation change in the converter, such as
  an en dash, causes new model calls.
- The books print names in capitals, so the case of a name is no evidence.
- A block that starts to convert becomes a new public record at the next regen into
  pfsrd2-data. The PM held all of those until qb69b is on main.
- Plain `grep` in Claude Code sessions skips nested repos. Use `/usr/bin/grep`.

## Known faults

- **16 blocks of the 44 published books still fail.** They are
  waiting for the PR that carries out the PM's print rulings (PFSRD2-Parser-vw049) or
  for corpus hand fixes.
- **23 published corpus records duplicate an AoN record** (counted plurals). The
  converter no longer rewrites them. Removing them, with alias rows, needs Devon's yes
  (PFSRD2-Parser-mj1xj).
- An AoN name with a parenthesis or a curly apostrophe doesn't match by source,
  page and name, so unless the game-id matches, the block isn't seen as a twin (55vhf).
- Three PZO12009 blocks match an AoN record at another level, so they fail (hyrg6).
- The alias generator has no layer mode (tc2p).
- `convert_book` is too complex (u1jlj, spsy: the same job).
- Corpus spell entries have no links.

## Tickets

Open:
- qb69b: PR #496.
- vw049: carry out the print rulings.
- m4ie0: the Data PR for newly converting blocks.
- mj1xj: the 23 duplicates.
- rnjpz: other records that double another.
- 55vhf, hyrg6, jwt7u, tc2p, u1jlj, spsy, uc7j.
- The superrepo's pfsrd2-rb0, pfsrd2-l6kg.6 (first reconcile) and pfsrd2-l6kg.7
  (the merge step under the 2027-01-02 repo plan).

Those without a prefix are PFSRD2-Parser tickets. The plan to split pfsrd2-data
into an AoN repo and a public repo written by the merge step is in the comments
on pfsrd2-l6kg.
