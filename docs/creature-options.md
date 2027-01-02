# Creature options: choices a creature's own page prints

Checked against PFSRD2-Parser main `e0bc3358` on 2027-01-02. To see what has
changed since:

```bash
git log e0bc3358..origin/main -- pfsrd2/creature_options.py pfsrd2/creatures.py \
    tests/test_creature_options.py
```

If you change how this works, update this file and that line in the same PR. For
options that a monster family prints, see [family-options.md](family-options.md).
That file also covers the shared rule, the engines' limits, and how to try a parse
without touching live data.

## What it is for

A creature page can print its own choices, usually in a sidebar: "a greater jack
gains the following abilities", "replace its Strikes with…", three different
chimera heads. Devon's rule is that **every printed option is offered, and applies
as printed.**

The record offers them in a top-level `options` array, beside `sections`. Each
entry has:
- `type` and `subtype: "creature_option"`;
- `id`, `name`, and `text` (the printed lead-in);
- optionally `sidebars` and `templates`;
- `changes`: the same shape as a monster template, with targets relative to
  `stat_block`.

A `select` and each of its choices carry ids, and a choice may carry `templates`.
The schema is `creature.schema.json` (`options`, `creature_option`), version 1.4.
The apps read it by the contract in 521-architect's
`docs/architecture/monster-lab.md`, section 1.

On pfsrd2-data main 88f9ecb1, 46 files on 45 pages carry 69 options.

## How the parts fit together

Nothing is inferred. `pfsrd2/creature_options.py` holds `TABLE`, a hand-written,
checked-in entry for each page (by aonid) that prints options. Each entry is made of
small helpers:
- `add`, `strike`, `spells`, `remove`, `replace`, `reword`, `revised`, `add_item`;
- `adjust`, `speed`, `size_up`, `trait`;
- `select`, `choice`, `change`.

A page that prints something that looks like an option but isn't one is in
`NOT_AN_OPTION`, with the reason. Pages left for later are in `DEFERRED`: the large
variants, PFSRD2-Parser-coo2.

In `creatures.py`, the passes that matter run in this order:

1. `_content_filter` drops AoN's spoiler warning, which otherwise hid sidebar text
   (`drop_spoiler_warnings` in `universal/utils.py`, 8n3f).
2. `creature_options.stash_family_sources` keeps head blocks from the page's family
   copy for the one page that needs them (Greater Chimera), before
   `monster_family_db_pass` drops that copy.
3. `empty_sidebar_pass` fails on an empty sidebar.
4. `sidebar_spells_pass` takes printed spell lists out of sidebar text. The
   `spells()` helper reads them.
5. `sidebar_abilities_pass`:
   - an ordinary sidebar gets `abilities` if every bold block in it (colon labels
     aside) is an ability; otherwise it keeps only its text;
   - a section that `TABLE` names is taken as the option's source instead
     (`_take_option_source`): Strikes first, then abilities.
   `find_source` finds a sidebar by exact name at any depth, otherwise a plain
   section. It must find exactly one.
6. `options_pass` builds each option (`build_options`, a `_Builder` per option):
   - `_structure` reads damage, save, area and recharge from ability text by
     pattern, with no model call;
   - `_assert_ids` checks the ids;
   - `_assert_options_combine` checks that any two options apply in either order.
   A page with a section holding `abilities` that none of `TABLE`,
   `NOT_AN_OPTION` or `DEFERRED` decides fails the parse.

Only Monsters and NPCs pages with an aonid in `TABLE` get options.

## Adding an option

1. Read the page in print, not only on AoN.
2. Add the `TABLE` entry. **Its ids are published and permanent**: the apps save
   them. Never rename, reuse or reorder them.
3. Take the page out of `DEFERRED`, if it is there.
4. Add the ids to `PINNED_IDS` in `tests/test_creature_options.py`, and pin the
   printed numbers.
5. Read the finished stat block for base text that still relies on something the
   option removed (the PM's "leftover check").
6. Apply every choice in the engines, alone and with Elite and Weak, and every pair
   of options in both orders, in the Go engine (pfsrd2-data-api), the JS engine
   (521-engine) and on staging. The only harness that runs all three is scratch on
   ares: `~/.cache/pnrr/eng/chain.mjs`.
7. Ship the data in its own Data PR. pfsrd2-data's copy of the schema changes only
   with the data set that needs it.

## The rules

**Devon's decisions:**

- Every printed option is offered, and applies as printed.
- Spring-heeled Jack (legacy, 1739) has two options (2026-12-27).
- Greater Chimera (3257) has three different heads (2026-12-27).
- Harvest Regiment (2683): the rotten Juice Shower's DC 25 is the final number
  after Weak (2026-12-28).

**521-Architect's contract** (relayed by the PM):

- `options` is top level.
- Ids are slugs, published, never changed or reused.
- `remove_item` targets a list, never a filter path.
- Exclusive versions are choices in one option.
- Any two options must combine in either order.
- A choice may carry templates.
- Sources are found by name, and the `sidebars` field says where they came from.

**The PM's decisions:**

- A checked-in table, and a parse that fails on an undecided page (2026-12-27).
- No nested selects. `changes: []` appears only with templates, and is always
  written.
- Harvest Regiment's 126 HP and thresholds 84/42 are final numbers, and the option
  carries 146. This is the PM's reading, not Devon's (comment of 2026-12-28 16:09 on
  pnrr). PR #399's body says otherwise and is wrong.
- The per-page print readings are on pnrr, labelled `rules-ruling`.

## How to check

```bash
pytest tests/test_creature_options.py tests/test_sidebar_abilities.py
git -C ../pfsrd2-data grep -l '"subtype": "creature_option"' origin/main -- monsters npcs
```

To try a parse, follow "Trying something without touching live data" in
[family-options.md](family-options.md), then use `bin/pf2_creature_parse`.

## Traps

- **`bin/pf2_run_creatures.sh` writes to pfsrd2-data beside the repo and to the live
  stores.**
- The undecided-page check only sees sections that ended up with `abilities`. A
  sidebar that kept only its text, because it is all text or holds other bold
  blocks such as a spell rank, is invisible to it.
- A filter path in `remove_item` would remove nothing, silently. That is why the
  contract forbids it.
- The engines skip an added ability or Strike whose name is already there. The
  builder fails instead.
- An offensive action wraps its ability, so its text is at `.ability.text`.
- Elite and Weak change a limited-use ability's damage by 4, so an option whose
  recharge wasn't read fails the parse.
- The engines apply an option's changes first, then its templates. Harvest
  Regiment's option carries numbers from before Weak (146 HP, DC 27).
- `CHIMERA_HEADS` is also used by `family_variants.py`, so changing it changes
  family data.
- Changing an ability's text makes a new enrichment record, and can drop its
  `ability_category` (fpj3).

## Known faults

- Nothing in the contract says that Spring-heeled Jack's two options are
  alternatives. Monster Lab tested taking both, and it does no harm.
- 4529 (a printed swap), 2805 and 3811 were never checked against the family and
  template options that might already offer them (txcdx).
- Juvenile Cave Worm (2705) and the four bosun and ship captain records were published
  for staging only. No record shows that the staging checks happened (rrfyo).

## Tickets

Open:
- coo2: large variants.
- x8pk: chimera family heads.
- scna: Rotbomber's damage shape.
- hq3m: junk notes in the shipboard spell lists.
- wvuu: the family parser keeps the spoiler warning.
- txcdx, rrfyo.
- Small clean-ups in `creature_options.py`: p4kf, 359q, 12pm, 4pls, ighs, and cijv /
  r99r (one Speed problem filed twice).

Closed: h3yf (sidebar add-on abilities), 4xjv (the first set, Data #104), 8n3f
(spoiler warnings, Data #109), pnrr (the second set, Data #116 and #118). All are
PFSRD2-Parser tickets.
