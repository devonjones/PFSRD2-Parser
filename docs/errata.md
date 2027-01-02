# Errata: bringing each book to its newest published text

Checked against PFSRD2-Parser main `064d41de` on 2027-01-02. To see what has
changed since:

```bash
git log 064d41de..origin/main -- pfsrd2/sql/sources.py pfsrd2/source.py \
    universal/supersede.py universal/universal.py
```

If you change how this works, update this file and that line in the same PR.

## What it is for

Paizo corrects its books after printing. Devon wants every book in our data at its
newest published errata, with the text itself corrected, or a list of what is
missing and why.

There are two separate things, and they can disagree:

- **The text** of each record.
- **The level**: a label on each source, such as `4.0` or `Spring 2026, 1st
  Printing`, in `sources[].errata`.

A label does not prove the text. Archives of Nethys (AoN) sometimes updates one
without the other, so judge a record by its words.

## How the level gets into a record

1. The book's own page (`Sources/Sources.aspx.ID_<n>.html` in pfsrd2-web) prints
   "Latest Errata", with a level and a date. `pfsrd2/source.py` reads them.
2. `bin/pf2_run_sources.sh` loads them into the `sources` table of `pfsrd2.db`.
   This is a **live write**.
3. `errata_from_book_pass` (`pfsrd2/sql/sources.py`) puts the book's level on every
   source in the record, including sources inside traits, abilities and variants.
   It replaces whatever was there.

It works this way because AoN stopped printing the mark on most record pages.

Where a page still prints a mark, the pass checks it against the store and stops
if they differ. **A page without a mark doesn't stop: it takes the store's level,
even an old one.** So the pages and the store must move together. After a level
changes in pfsrd2-web, don't parse that book until the store is loaded, and the
other way round. Nothing enforces this.

The pass also stops if a book is not in the store, or if the store has no levels.

## How the text gets corrected

No script does this. Each correction is an edit to the HTML in pfsrd2-web, on the
branch `modified`, followed by a normal parse.

1. Paizo's errata page (<https://paizo.com/pathfinder/faq>) is the list of
   corrections, grouped in rounds.
2. Compare each entry with our record, sentence by sentence.
3. If ours is old, correct the HTML to the errata's words.
4. When a book's whole round is in, change its level on the book's page and on
   every page that marks it.

## The rules

**Devon's decisions:**

- Every book goes to its newest errata, text included.
- When in doubt, the printed book wins over AoN.
- Check the errata whenever a book is built or rebuilt. Nothing does this yet (nw5i0).

**The PM's decisions:**

- The level comes from the book, not from the page.
- Paizo's own list is the main source. AoN is the cross-check.
- A legacy book's errata goes into the legacy record. A reprint in a newer book is
  another record.
- The errata for the legacy Dark Archive are left out. That is why round 13 has no
  results file.

**Always:** Paizo's errata text is private. Never commit or publish it, or quote it
in a ticket or PR beyond a few words.

## Where the results are

**Only on ares, in `~/pfsrd2-corpus-data/errata/`. It is in no git repo.**

| File | What it is |
|---|---|
| `faq.txt` | Paizo's whole page, saved 2026-12-24. It was the same on 2027-01-01. |
| `faq.json`, `errata-ggr.txt` | The same page as JSON, and its Guns & Gears (Remastered) part. Not needed. |
| `by-round/` | The same text, split into 49 rounds. |
| `results/NN.tsv` | Our result for every entry of round NN. **Final.** |
| `results/check.py` | Checks that every line of a round has a result, and that the evidence still fits pfsrd2-data. |

Each line of a results file has eight columns, separated by tabs: first line, last
line, page, entry, status, record path, evidence, note. The lines refer to the
file in `by-round/`. The evidence is a string that is in the record, or
`ABSENT:` and a string that is not. One `clarification` has `CONTRADICTS:` and the text
of ours that disagrees with Paizo's explanation.

| Status | Meaning |
|---|---|
| `in` | Our record already had the correction. |
| `add` | Our record lacked the correction. The evidence describes the record **before** it: the old text, or `ABSENT:` and the new text. |
| `norecord` | We have no such record, for example a rules chapter. |
| `clarification` | Paizo explains a rule and changes no text. |
| `superseded` | A later round changed the same text again. |
| `remark` | A heading or a comment. |
| `unsure` | The reader could not decide. No line has it now. |

## How to check

```bash
pytest tests/test_errata_from_book.py
cd ~/pfsrd2-corpus-data/errata/results
python3 check.py $(ls [0-9]*.tsv | sed 's/.tsv//')
```

`check.py` reads the main pfsrd2-data checkout. **Today it reports problems, and
most are expected.** The `add` corrections have been published since the results
were written, so their evidence no longer fits. On Data `88f9ecb1` it reports 164: 152 are
`add` lines. The other 12 are `in` lines whose evidence a later correction
changed, or whose file moved. Updating the results file is part of nw5i0.

## How far to trust it

- Claude agents compared every entry of every round with our record, one by one.
  `check.py` proves only that the evidence is in the file, not that the whole text matches.
- Rules chapters are not in our data, so their errata are `norecord`.
- Paizo's page gives no day for the Spring 2026 errata of Player Core 2. We used
  2/6/2026, the day of Player Core and GM Core.
- An AoN page can be at a newer level than its book's page, or the reverse.

## Traps

- **Treasure Vault has two editions and one AoN page.** `SPLIT_SOURCES` in
  `universal/universal.py` gives the remastered one its own name. The pass fails if
  a remastered record, or a remastered piece of any record, still has the old name.
- **A level can be words.** Then the source has no `version` number.
- The errata date also decides which of two printings is newer
  (`effective_date` in `universal/supersede.py`). A new date can change that answer.

## Tickets

Open: nw5i0 (check errata at every build), cys5 (held conditions, needs the level from
the book), w52z3 (general refresh from AoN).

Closed: xsuq took the level from the book, tflmd brought every book to its newest
errata except the legacy Dark Archive (see [The rules](#the-rules)), udmsu loaded that
into the live store. All are PFSRD2-Parser tickets.
