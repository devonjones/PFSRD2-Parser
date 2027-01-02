# Licences and credits: which licence a record has, and whom it credits

Checked against PFSRD2-Parser main `11cedaa8` on 2027-01-02. To see what has
changed since:

```bash
git log 11cedaa8..origin/main -- pfsrd2/license.py pfsrd2/source.py \
    overrides/*licenses.json overrides/orc_credits.json pfsrd2/data/additional_ogl.json
```

If you change how this works, update this file and that line in the same PR.

## What it is for

Every record we publish should have a `license` field: the OGL or the ORC notice, with a
credit for each book the record comes from. Both licences require those credits,
so a wrong licence or a missing credit is a legal fault, not a display fault.

Archives of Nethys (AoN) can't tell us the licence. It marks pages by rules
edition, and some remastered books print the OGL. So we keep our own table, with
evidence for each book.

## How the parts fit together

| Part | What it holds |
|---|---|
| `overrides/source_licenses.json` | OGL or ORC for each AoN source, and the evidence |
| `overrides/corpus_licenses.json` | Books converted from PDF that print no licence and that Devon decided are ORC |
| `pfsrd2-web/2e.aonprd.com/Licenses.aspx.html` | AoN's list of credits. Most credits come from here. |
| `pfsrd2/data/additional_ogl.json` | OGL credits AoN lacks |
| `overrides/orc_credits.json` | ORC credits AoN lacks |
| `~/.pfsrd2/open_game_license_version_10a.json` | The **licence store**: the built file that every parser reads |

It runs in this order:

1. `bin/pf2_run_licenses.sh` reads AoN's page, adds our own line and
   `additional_ogl.json`, and writes `pfsrd2-data/license/`. It then **copies that
   file over the live licence store**.
2. `license_pass` gives a record its licence. The record's **first** source
   decides between OGL and ORC (`book_is_orc`). All its sources are credited.
3. Traits and abilities taken from our database bring their own `license`.
   `license_consolidation_pass` removes those and adds their credits to the record's.

`orc_credits.json` is read directly in step 2, so it needs no store load. A change
to `additional_ogl.json` does nothing until step 1 has run.

If the store and `orc_credits.json` both have a book, the store wins. If AoN's page
and `additional_ogl.json` both have it, step 1 fails: remove ours.

## The rules

**Devon's decisions:**

- Where nothing printed proves a licence, Devon decides it. Those entries have
  `"kind": "decision"`, with `decided_by` and `date`. Ask again only with new evidence.
- The credit for the blog post "Foolish Housekeeping and Other Articles" is
  Devon's. Every other ORC credit is copied from print.
- Older OGL text stays in remastered records where no remastered book prints the
  rule, and is to be marked as OGL. The marking is not built yet (1j4ph).

**The PM's decisions:**

- The licence follows what the book prints, not its edition.
- Credits are copied word for word from the book, or from an official Paizo page.
  A few sources, such as blog posts, print none. We composed those credits, and
  their `evidence` says so.

**In the code:**

- If a record's **first** source is missing from the table, the parse stops. Nothing is
  guessed from the edition. A later source is not looked up in the table; if it has no
  credit, this commit only prints a warning.
- `evidence` stays in this repo. It is never written to the published file.
- "Masterwork Tools" is the source of text we wrote ourselves. It is not a book
  and is not in the table.

## Adding a book

These steps are for a book that AoN has. A converted book that is not on AoN has no
Sources page and isn't in the table: the corpus import (`pfsrd2/corpus_creatures.py`)
treats it as OGL and reads its printed credits.

1. Find the page in the book that prints the licence. Look for "Open Game License"
   or "ORC Notice" in the converted copy, `~/pfsrd2-corpus-data/full/<code>/`.
2. Add the source to `source_licenses.json`. `kind` is `print`, `pdf`, `paizo_page`
   or `decision`.
3. Check whether AoN's page has the credit, under exactly our source name. If not,
   copy it from print into `additional_ogl.json` or `orc_credits.json`, with `evidence`.
   Include every line the book prints, third-party ones too.
4. Load the licence store now, unless the credit is in `orc_credits.json`. That is a
   live write: ask the PM, who asks Devon. Without it, the next step gives the book's
   record no credit, and on this commit it only prints a warning.
5. Parse the book's page with `bin/pf2_source_parse -o <data folder> <Sources page>`, so
   that pfsrd2-data has its source record. `bin/pf2_run_sources.sh` does this for all
   books, but it also loads the live store.
6. Rebuild the list of source names from that data. See "The source list" below.
7. Load the book into `pfsrd2.db` with `bin/pf2_source_load -o <data folder>`, another
   live write. Until then, every page that cites the book stops with "is not a book in
   pfsrd2.db".

## The source list

`pfsrd2/data/source_names.json` lists every source name we accept. A record's
`game-id` is made from that name, so an unknown spelling must fail. Build the
list; never edit it:

```bash
bin/pf2_build_source_registry /path/to/pfsrd2-data
```

It must be rebuilt whenever a source is added to pfsrd2-data. CI can't catch a
missed one, because `test_the_registry_matches_pfsrd2_data_sources` is skipped
without a data checkout.

## How to check

```bash
pytest tests/test_license_from_book.py tests/test_orc_credits.py \
    tests/test_additional_ogl.py tests/test_source_registry.py tests/test_corpus_source_records.py
```

After a data run, compare licences before and after. Only the records you meant
to change should differ. Also check for a `license` whose credit list is empty.
Two records have that on purpose, because the text is ours:
`traits/custom/magical_tradition.json` and `magical_tradition_remastered.json`.

## Known faults

- **A missing credit only prints a warning.** On this commit a record can be
  published without its book's credit. PR #495 makes it an error.
- **Credits are lost when an ORC record takes in an ORC piece from another book.**
  `license_consolidation_pass` merges top-level sections by name. Both notices call
  theirs "Attribution", so the second one is dropped (rego).
- **Mixed records don't carry the second licence's text**, only its credits (rego, 1j4ph).
- **Item variants can name the wrong edition of Treasure Vault** (7pcqm).
- **Guns & Gears is one source on AoN but two books**, 2021 (OGL) and 2025 (ORC) (yvvc).
- Some entries of `traits/custom` have no licence (frvh).

## Traps

- `pf2_run_licenses.sh` and `pf2_run_sources.sh` write to the live stores. So does
  `pf2_run_deps.sh`, which also deletes `pfsrd2.db` first. To try something, see
  "Trying something without touching live data" in [family-options.md](family-options.md).
- A book can change licence between printings. Check which printing we hold.
- `license_pass(orc=...)` skips the table. It exists for a remastered printing that
  AoN files under the legacy source, and for corpus books.

## Tickets

Open: mckg (credits required, PR #495), udmsu (publishing 30 more credits), 2q5jh (two
names missing from the source list), 1j4ph (mark each piece's licence), rego,
7pcqm, yvvc, axy6u, frvh, 32xq (the ORC notice's wording is not the final one).
Each ticket has its own state.

Closed: vzq2 made the table, t4hn dealt with older OGL text in remastered records.
p30f (ORC credits) looks done but is still open. All are PFSRD2-Parser tickets.
