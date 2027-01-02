# Blog art: which AoN images may be shown

Checked against PFSRD2-Parser main `77278f77` on 2027-01-02. To see what has
changed since:

```bash
git log 77278f77..origin/main -- bin/pf2_blog_* bin/pf2_image_clearance \
    pfsrd2/blog_*.py pfsrd2/image_clearance.py pfsrd2/data/blog_* pfsrd2/data/image_clearance.json
git log 77278f77..origin/main -G 'uncleared_image|image_clearance_pass|only_cleared_images|IMAGE_FOLDERS' \
    -- pfsrd2 universal
```

If you change how this work is done, update this file and that line in the same PR.

## What it is for

Paizo's Community Use Policy lets a free fan project show art that Paizo has
published on its blog. Our images come from Archives of Nethys (AoN), and most
have never been on the blog. This work finds the ones that have, and marks them
in the data with a `blog_clearance` field that lists the posts.

`pfsrd2-data` is public, so its records name only the cleared images (Devon,
2027-01-02). For any other image the whole entry is removed, its file name
included. That also covers AoN's sidebar icons: the sidebar keeps its
`sidebar_type`, `sidebar_heading` and text. A record without an image therefore
doesn't mean that AoN has none.

The work is finished for every post we have crawled. You need the rest of this
file to add newer posts, or to change a rule.

## How the parts fit together

| Step | Command | Reads | Writes |
|---|---|---|---|
| 1. List all posts (optional) | `pf2_blog_list` | paizo.com | a JSON list you name |
| 2. Save the post bodies | `pf2_blog_crawl` | paizo.com | `pfsrd2-web/paizo.com/blog/<slug>.json`, `state.json` |
| 3. Download the images | `pf2_blog_images` | step 2 | `pfsrd2-data/blog_images/`: each image and its `.json` sidecar |
| 4. Find our art in them | `pf2_blog_match` | step 3, `pfsrd2-web/2e.aonprd.com/Images/` | a JSON Lines file you name |
| 5. Check by eye | none | step 4 | `pfsrd2/data/blog_match_verdicts.json`, by hand |
| 6. Build the cleared list | `pf2_image_clearance` | steps 3 and 5, `Images/` | `pfsrd2/data/image_clearance.json`, cleared files in `pfsrd2-data/images/` |
| 7. Mark the data | the normal parsers | step 6 | `blog_clearance` on each cleared image; the others are removed |

- A **sidecar** is the JSON file beside a blog image. It holds the image's
  sha256, its URL and the post it came from.
- An **original** is an AoN image, named `FOLDER/NAME` after its place in `Images/`.
- A **verdict** is one blog image paired with one original, checked by a person.

## The rules

These are Devon's decisions. Take a new kind of case to Devon; don't settle it yourself.

- **Any recognisable part counts.** A crop on the blog clears the whole piece.
  This is Devon's reading; the policy does not mention crops.
- **It must be the same painting.** An artist sometimes reuses part of one
  painting in another. That does not clear the second one (`same_art: false`).
- **The kind of blog image matters.** `COUNTED` and `NOT_COUNTED` in
  `pfsrd2/image_clearance.py` are the full list. Art shown for its own sake
  counts: alone, one to three figures on a background, or a lineup on white.
  Photos, products, covers, banners with four or more figures, screenshots,
  partner ads, game cards, book pages and concept sheets do not.
- **Flat promotional art with a product logo is `product`**, even when no box is shown.
- **A weak match clears nothing**, even if it looks right.
- **This work never deletes files from `pfsrd2-data/images/`.**
- **Crawling:** public pages only, one request every 10 seconds (what Paizo's
  robots.txt asks for), never keep full HTML, and don't use archive.org.
  `pf2_blog_list` uses the delivery key paizo.com ships in its own JS bundle
  (Devon approved, 2026-12-11), read at run time and never written or printed.

## Where the results are

**Final, in this repo (`pfsrd2/data/`):**

- `blog_match_verdicts.json`: every verdict. **This is the source of truth**;
  nothing can rebuild it except checking the pictures again.
- `image_clearance.json`: the cleared originals and their posts. Built from the
  verdicts, so never edit it.
- `blog_book_pages.json`: which book page prints a blog image. It clears nothing.
  The format is described in `tests/test_blog_book_pages.py`.

**Only on ares, not in git:**

- The blog image files. `pfsrd2-data` tracks only the sidecars. Each sidecar has
  the image's URL, but no script downloads a file whose sidecar exists.
- `pfsrd2-web/paizo.com/blog/`: the post bodies. Losing them means crawling again.
- `~/.cache/blog-images/store/`: the download store for step 3. Its `state.json`
  also lists the image links that are dead.
- `~/.cache/blog-match/`: the matcher's raw output and the helper scripts below.

**In `~/.cache/blog-match/`:**

| File | Status |
|---|---|
| `matches.jsonl`, `mirrored.jsonl` | Raw matcher output, unflipped and flipped. Evidence behind the verdicts. |
| `venv/` | Python with OpenCV. Still needed. |
| `fullsize.py`, `sheet.py`, `precision.py`, `zoom.py`, `zoomm.py` | Draw pictures for the eye check. Needed for a rerun, and in no repo. |
| `final/cleared-147.tsv` | Readable copy of the cleared list. |
| `cleared.json`, `*verdicts.json`, `precision/`, `pattern/`, `tuning/` | **Old.** `cleared.json` is from before the rule on kinds and lists too many originals. |
| `code/`, `merged/`, `mirror/` | Old copies of this repo that some scripts import. Don't edit them. |
| everything else | One-off scripts, logs and pictures. |

## Before you run anything

- **Ask the PM first.** Crawling and matching are long jobs on a shared machine.
- **Python.** The usual `pfsrd2` environment has no OpenCV, so use
  `~/.cache/blog-match/venv`. To rebuild it, make a new venv and install the
  packages that `.github/workflows/lint.yml` lists, plus `pillow` for the
  eye-check scripts.
- **Paths.** `bin/dir.conf` sets `PF2_DATA_DIR` and `PF2_WEB_DIR`. Source the one
  in the main checkout. In a worktree it points at folders that don't exist.
- **Don't try `--help`** on `pf2_blog_list` or `pf2_blog_images`. They take it as
  the output name and start work. Read the top of the script instead.
- **Memory and the lock.** Matching needs `ares.lock`, a memory cap, four workers
  at most and one thread per worker. With 14 workers it used about 17 GB and
  other sessions' jobs were killed. Crawling and downloading are light and
  don't need the lock.

The commands below assume this setup. `pf2_image_clearance` writes into the
checkout it is run from, so work in a worktree:

```bash
source ~/MasterworkTools/pfsrd2/PFSRD2-Parser/bin/dir.conf
cd /path/to/your/worktree
PY=~/.cache/blog-match/venv/bin/python
OUT=~/.cache/blog-rerun; mkdir -p "$OUT"
```

## Adding new posts

### 1. Find the new posts

```bash
$PY bin/pf2_blog_list "$OUT/posts.json"
```

This prints how many posts per year we have not crawled, and saves every post's
slug. We have no record that it was ever run, so older posts may be missing too.
Ask the PM before running it.

**No script passes these slugs to the crawler.** The crawler takes its slugs from
the sidecars, plus any `<slug>.html` in `pfsrd2-web/paizo.com/blog/`. To add a
post, create an empty `<slug>.html` there. The crawler deletes it once the post is
saved. This comes from reading the code; nobody has done it for a new post.

### 2. Crawl, then download

```bash
$PY bin/pf2_blog_crawl
$PY bin/pf2_blog_images ~/.cache/blog-images/store
```

Both can be stopped and rerun: finished items are skipped and failures are tried
again. Both exit 1 if anything failed. Some always will, because those posts and
images are gone from Paizo's site. Check that the failures are old ones. An
`unparsed` post means the page format changed or the post is odd.

One known failure is the post with an empty slug. Three sidecars have no slug;
their images are fine and are matched like the rest.

### 3. Match

```bash
flock ~/.cache/ares.lock systemd-run --user --scope -q \
  -p MemoryMax=6G -p MemorySwapMax=0 -p CPUQuota=400% \
  env OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  $PY bin/pf2_blog_match "$OUT/matches.jsonl" 4 150
```

`150` is how many images to do in this run. Exit code 3 means some are left, so
run it again. Short runs let other jobs have the lock.

A new output file starts from nothing and matches **every** blog image, which
takes hours. The old `matches.jsonl` can't be continued, because it was made
before the matcher looked at flipped images; the script refuses it. To match only
new images, first fill the new output file with one line per image already done,
using the sha256 values in `mirrored.jsonl`:

```json
{"sha256": "...", "both_ways": true, "matches": []}
```

The script skips those. This also comes from reading the code and is untested.
Don't do it if there are new AoN originals: old blog images must be matched
against those too.

### 4. Check every match by eye

Look at every match with 20 or more `inliers`, and answer two questions: is it
the same painting, and what kind of blog image is it? Use the helper scripts to
put the pictures side by side. Copy and adapt them first. They read the old match
files by name, `sheet.py` and `precision.py` each show only part of the images,
and all but `zoomm.py` convert the coordinates of `matches.jsonl`. New output
needs no converting: its coordinates are already in full-size pixels.

Look at doubtful pairs at full size. A small sheet made one right match look wrong.

Then add a record to `blog_match_verdicts.json` for each match, right or wrong:

```json
{"sha256": "...", "original": "Monsters/X.webp", "match": "plain", "inliers": 57, "same_art": true, "kind": "alone"}
```

`match` is `plain` or `mirrored`. A few records say `book`: they were found
through a picture from the book.

### 5. Build the list and mark the data

```bash
$PY bin/pf2_image_clearance
```

This also copies newly cleared files into `pfsrd2-data/images/`. Open a PR here
for the two JSON files. After it merges, rerun the parsers that call
`image_clearance_pass`. In `pfsrd2-data`, the only changes should be new image
entries with `blog_clearance`, new posts on entries that had it, and the copied
images. Leave that change uncommitted and report it to the PM.

`IMAGE_FOLDERS` in `pfsrd2/constants.py` says which folders each parser looks in.
Cleared art in a folder no parser lists, such as `Archetypes`, marks nothing yet.

**In the code** (`universal/universal.py`): `image_clearance_pass` marks the
cleared images, then calls `remove_uncleared_images`, which removes the others and
any list this leaves empty. That function also works on a record that is already
published: it goes by the `blog_clearance` in the record and changes nothing else.
A new parser whose records can hold an image must call the pass after everything that
can add one. If it doesn't, `validate_against_schema` stops the parse at the first
uncleared image, unless the run skips the schema.

## How matching works, and how far to trust it

The matcher (`pfsrd2/blog_match.py`) finds small distinctive points in both
images, then looks for one scale, rotation and shift that lines them up. The
points that line up are the **inliers**. This finds crops and art inside a larger
picture, which comparing whole images does not. Each blog image is tried as it is
and flipped, because the blog does flip art.

**Why 20.** We chose it on the blog images whose sha256 starts with 0 to 3. All 80
matches at 20 or more were right. Of 13 below 20, 8 were right. We then checked
it on the other images: 219 of 220 were right. A stricter rule that also looked
at the share of points agreeing lost right matches and removed no wrong ones.

The score says only that the pixels agree. It can't tell a photo of a poster from
the art itself, so the eye check is always needed.

**Traps we met:**

- `Classes/Iconic_Mios.png` scored 23 on a different painting with the same
  lantern. `Monsters/Sedacthy_Scout.webp` scored 33 on a picture of the Marauder,
  whose head and shoulder the artist reused. Both are recorded as `same_art: false`.
- In tests against book pictures, product photos often matched on the Pathfinder
  logo alone. Site logos and icons are therefore not among the originals.
- Logos and symmetric figures match their own mirror image. The matcher keeps
  only the stronger of the two.
- AoN sometimes has one picture under two names, such as `Giant_FireGiant.png` and
  `Fire_Giant.webp`. Both match, and both are right.
- Two folders can hold different art with the same file name. The data stores only
  the file name, so `_assert_no_namesake` stops the build if that could clear the
  wrong one.

**What can be missed.** Small, thin item art has few points to match. We searched
for the weakest originals in other ways and found none (PFSRD2-Parser-m12e), but a
small, rotated or partly hidden copy could still be missed. That leaves an image
uncleared; it never clears a wrong one.

## Already tried: don't repeat

- **Matching through book pictures**, to catch art that AoN shows only in part. It
  found two more originals, and neither is a kind that counts. The extracted book
  pictures were deleted.
- **Sorting blog images by file data.** Camera data, file names and descriptions
  say too little to tell art from photos.
- **Comparing small thumbnails of whole images.** It missed crops and even some
  uncropped pairs.
- **Filling the sidecars' `subject` field.** Nothing reads it, so it stays empty.

Artist credit is not recorded. It appears only in captions, as free text.

## Tickets

Open: PFSRD2-Parser-1z5i (small crawler fixes, only if we crawl again) and
PFSRD2-Parser-hnky (on hold). Each has its own handoff.

Closed, with the history: ncr7 (crawl and download), t2ix (matcher), i0nj (flipped
art), 2dul (threshold and rules), tioq (clearance), bxxn and tc4y (book pictures),
m12e (art with few points). All are PFSRD2-Parser tickets.
