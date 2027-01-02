"""Templated-creature references in the corpus -> templated_creature_reference records.

pfsrd2-5y3. A reference is a printed pointer to a creature plus adjustments
("Elite Zombie Hill Giant (Bestiary 6, 340)"), not a creature. Three printed
shapes (wave 0 survey; APs/modules/Lost Omens are pfsrd2-4ua):

- reference_block: a statblock fence with a CREATURE header, no AC, and a
  citation line ("Elite fetchling scouts (*Pathfinder Monster Core 2* 6, 156)").
- use_statistics_prose: prose that points at a creature's statistics.
- encounter_line: Battlecry's "**Threat** ... **PC Troops** ..." lists.

Every record is grounded in printed text with its location; nothing is
inferred beyond what is printed. Anything unresolvable is kept and marked
unresolved, never dropped.
"""

import collections
import csv
import functools
import glob
import hashlib
import json
import os
import re
import sys
import traceback

from pfsrd2.corpus_markdown import statblocks, titlecase
from universal.universal import find_source_name_for_label, source_name_for_label
from universal.utils import error_line

TYPE = "templated_creature_reference"
_ADJUST = {"elite": "elite", "weak": "weak"}


def reference_game_id(book, page, name, occurrence):
    """The reference's id: stable inputs only, salted with the record type.

    The corpus location is not an input: anchors move on every corpus
    recommit. The printed page is the one input that can still move.
    """
    key = f"{TYPE}:{book}:{page}:{name}:{occurrence}"
    return hashlib.md5(key.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- citations


def parse_citations(text):
    """[(label or None, [pages])] from a printed citation run; None = this book.

    Italic spans are book labels; adjacent spans are one label ("*Pathfinder
    Monster* *Core*"); a page number printed inside the span is split off
    ("*Pathfinder Monster Core 349*"). "page N", "Pages N–M", "Pages N & M" and
    "see sidebar" cite the citing book itself. A "pages" not read as such a
    pair fails, and so does a pair followed by one more page, bare or after one
    joining word ("Pages 27 & 31 or 35").
    """
    text = re.sub(r"\*\s+\*", " ", text.replace(" ", " "))
    out = []
    pattern = (
        r"\*([^*]+)\*\s*([\d, –-]*)|\b[Pp]age (\d+)|(see sidebar)"
        r"|\b[Pp]ages (\d+) ?([–&]) ?(\d+)(?![ ,;&–-]*(?:[a-z]+ )?\d)"
    )
    pages_cited = len(re.findall(r"\bpages\b", text, re.I))
    for m in re.finditer(pattern, text):
        if m[1] is not None:
            label, run = _volume_outside(m[1].strip(), m[2])
            label, lead = _adjustments_page_inside(label)
            pages = lead + _pages(run)
            if not pages:
                label, _, tail = label.rpartition(" ")
                assert tail.isdigit(), f"citation with no page: {m[0]!r}"
                pages = [int(tail)]
            out.append((label, pages))
        elif m[3] is not None:
            out.append((None, [int(m[3])]))
        elif m[5] is not None:  # "Pages 92–93" (PZO90149), "Pages 27 & 31" (PZOPFS0103)
            first, last = int(m[5]), int(m[7])
            assert first < last, f"pages out of order: {m[0]!r}"
            out.append((None, list(range(first, last + 1)) if m[6] == "–" else [first, last]))
            pages_cited -= 1
        else:
            out.append((None, []))
    assert not pages_cited, f"unparsed pages cite: {text!r}"
    return out


def _volume_outside(label, run):
    """(label, page run) with a volume number printed after the italics moved
    back into the label: "*Pathfinder Bestiary* 2 249" is Bestiary 2 page 249
    (AV1 Dream Spiders), not Bestiary pages 2 and 249. Only a bare number
    followed by a space and another number, and only when the longer label is
    a registered book."""
    m = re.match(r"(\d+) +(\d.*)", run)
    if m and find_source_name_for_label(f"{label} {m[1]}") is not None:
        return f"{label} {m[1]}", m[2]
    return label, run


def _adjustments_page_inside(label):
    """(label, [6]) when the italics run over page 6, the elite and weak
    adjustments page: "*Pathfinder Bestiary 6*, 201" is Bestiary pages 6 and
    201 (pfsrd2-zts0). Only when the label with the 6 is no registered book
    and the label without it is; else (label, [])."""
    head, _, tail = label.rpartition(" ")
    if (
        tail == "6"
        and find_source_name_for_label(label) is None
        and find_source_name_for_label(head)
    ):
        return head, [6]
    return label, []


def _pages(run):
    return [int(p) for p in re.findall(r"\d+", run.split("–")[0] if "–" in run else run)]


# ---------------------------------------------------------------- names


def _words(name):
    """Lower-case words, curly apostrophes straightened."""
    return name.lower().replace("’", "'").split()


def plural_stems(word):
    """The singulars a plural word can stand for ("harpies" -> harpy, harpi, harpie)."""
    stems = [word[:-3] + "y"] if word.endswith("ies") else []
    stems += [word[:-2]] if word.endswith("es") else []
    stems += [word[:-1]] if word.endswith("s") else []
    # -us/-i and -ys/-yes: "Weak Violet Fungi" (Violet Fungus), "Erinyes"
    # (Erinys); AV1/AV2, pfsrd2-1yr
    stems += [word[:-1] + "us"] if word.endswith("i") else []
    stems += [word[:-3] + "ys"] if word.endswith("yes") else []
    return stems


def _same_word(printed, name):
    """A printed word matches a record's word, allowing the plural."""
    return printed == name or name in plural_stems(printed)


def _tail_match(words, cand):
    return len(cand) <= len(words) and all(
        _same_word(w, c) for w, c in zip(words[len(words) - len(cand) :], cand, strict=True)
    )


def _reordered(words, cand):
    """Same words, another order ("Owlbear Zombie" printed, AoN "Zombie Owlbear")."""
    return (
        len(words) == len(cand)
        and words != cand
        and all(any(_same_word(w, c) for c in cand) for w in words)
        and all(any(_same_word(w, c) for w in words) for c in cand)
    )


def split_base(printed, candidates):
    """(candidate, leading words) for the record `printed` names; (None, words) if none.

    `printed` is a printed creature phrase ("weak living wildfires"); the
    record's name must end it (plurals allowed), longest name winning
    ("ankhrav hive mother" over "ankhrav"), or be the whole phrase reordered.
    """
    words, shown = _words(printed), printed.split()
    best = None
    for cand in candidates:
        cw = _words(cand["name"])
        if _tail_match(words, cw) and (best is None or len(cw) > len(_words(best["name"]))):
            best = cand
    if best is not None:
        return best, shown[: len(shown) - len(_words(best["name"]))]
    for cand in candidates:
        if _reordered(words, _words(cand["name"])):
            return cand, []
    return None, shown


_JOINING = {
    "a",
    "an",
    "and",
    "at",
    "by",
    "for",
    "from",
    "in",
    "into",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}


def printed_name(text):
    """The name as printed, normalised only for spacing and capitals.

    A name printed in capitals (a stat block header) takes title case with
    joining words lower case ("FA AND KUEN" -> "Fa and Kuen"); any other name
    keeps its printed letters ("apprentice magician clique").
    """

    text = " ".join(text.replace("\u00a0", " ").split())
    if text != text.upper():
        return text
    words = titlecase(text).split()
    return " ".join([words[0]] + [w.lower() if w.lower() in _JOINING else w for w in words[1:]])


def parse_count(text):
    """(count, count_options) from a printed count: "3" -> (3, None);
    "6, 8, OR 12" -> (None, [6, 8, 12]); "2–4" -> (None, [2, 3, 4]).
    Any other shape fails."""
    if not text:
        return None, None
    if isinstance(text, int):
        return text, None
    text = text.strip()
    m = re.fullmatch(r"([0-9]+)\s*[–-]\s*([0-9]+)", text)
    if m:
        low, high = int(m[1]), int(m[2])
        assert low < high, f"unparsed count: {text!r}"
        return None, list(range(low, high + 1))
    m = re.fullmatch(r"([0-9]+(?:,\s*[0-9]+)*),?\s+(?:or|OR)\s+([0-9]+)|([0-9]+)", text)
    assert m, f"unparsed count: {text!r}"
    if m[3]:
        return int(m[3]), None
    return None, [int(n) for n in re.findall(r"[0-9]+", text)]


# ---------------------------------------------------------------- blocks

REF_LINE = re.compile(
    r"^(?!\*\*)(.*(\bpages? \d|(?<!\*)\*[^*]+\*(?!\*))|(?!\[).*\(see sidebar\)$)", re.I
)
_HEADER = re.compile(r"^(.+?)(?: \(([^)]*)\))? CREATURE ([–-]?\d+)$")


def reference_lines(lines):
    """A block's lines without the traits line some books print between a
    reference's header and its cite, nor the "---" our markdown can hold under
    it: "CROWD WITH TRASH HAZARD 2 / [COMPLEX] [MECHANICAL] / Page 32" reads as
    "CROWD WITH TRASH HAZARD 2 / Page 32". The cited base carries the traits.
    A cite printed at the end of the Initiative line under the traits is its own
    line: "**Initiative** Perception +9 (*Pathfinder Bestiary* 21, see page 12)"
    (PZOPFQ0001 Animated Statue)."""
    if len(lines) > 2 and lines[1].startswith("["):
        rest = lines[3:] if lines[2] == "---" else lines[2:]
        if rest and REF_LINE.match(rest[0]):
            return [lines[0], *rest]
        if rest and (m := _INITIATIVE_CITE.match(rest[0])):
            return [lines[0], m[2], m[1], *rest[1:]]
    return lines


_INITIATIVE_CITE = re.compile(r"^(\*\*Initiative\*\* [^(]*?) \((\*[^*]+\*[^()]*)\)$")


def is_reference_block(lines):
    lines = reference_lines(lines)
    return (
        bool(_HEADER.match(lines[0]))
        and not any(line.startswith("**AC**") for line in lines)
        and len(lines) > 1
        and bool(REF_LINE.match(lines[1]))
    )


_BARE_CITE = re.compile(r"^\s*\*[^*]+\*\s*\d[\d, –-]*\s*$")


def split_cite_line(line):
    """(descriptor, citation run) of a cite line: "Male ghost adventurer
    (*Pathfinder Bestiary* 166)" -> ("Male ghost adventurer", "*Pathfinder
    Bestiary* 166"); "*Pathfinder Bestiary* 340" has no descriptor, nor has
    "*Pathfinder Core Rulebook* 522 (see page 12)", whose parenthesis cites
    the book's own page."""
    # "Giant maggot *(Pathfinder Bestiary 2* 120)": the italics opened before
    # the parenthesis (AV1 Mudlicker Maggot); the label is inside it
    line = line.replace("*(", "(*")
    descriptor, _, cites = line.partition("(")
    if not cites or _BARE_CITE.match(descriptor):
        return "", line.strip()
    return descriptor.strip(), cites.rstrip(") ").strip()


def parse_reference_block(lines):
    """The printed parts of a reference block, unresolved."""
    head = _HEADER.match(lines[0])
    name, count, level = head[1], head[2], int(head[3].replace("–", "-"))
    descriptor, cites = split_cite_line(lines[1])
    return {
        "name": name,
        "count": count,
        "level": level,
        "descriptor": descriptor,
        "citations": parse_citations(cites.split(";")[0]),  # after ";" is a printed change
        "cited_label_text": cites,
        "printed": _printed_stats(lines[2:], level),
    }


def _printed_stats(lines, level):
    printed = {"level": level}
    for line in lines:
        m = re.match(r"\*\*Initiative\*\* \w+ ([+-]\d+)", line)
        if m:
            printed["initiative"] = int(m[1])
        m = re.match(r"\*\*Perception\*\* ([+-]\d+)", line)
        if m:
            printed["perception"] = int(m[1])
    return printed


def cited_book(label, citing_source):
    """Registered source name for a citation label; None means the citing book."""
    return citing_source if label is None else source_name_for_label(label)


# ---------------------------------------------------------------- resolution


class Index:
    """pfsrd2-data lookups: creatures by (source, page), templates and sources by name."""

    def __init__(self, creatures, templates, sources):
        self.all = list(creatures)
        self.by_page = {}
        self.by_book = {}
        for rec in creatures:
            for src in rec["sources"]:
                self.by_page.setdefault((src["name"], src.get("page")), []).append(rec)
                self.by_book.setdefault(src["name"], []).append(rec)
        self.templates = {}
        for rec in templates:
            self.templates.setdefault(rec["name"].lower(), []).append(rec)
        self.sources = {s["name"]: s for s in sources}

    def template(self, name, edition):
        recs = self.templates.get(name.lower(), [])
        recs = sorted(recs, key=lambda r: r["edition"] != edition)  # the reference's edition first
        return recs[0] if recs else None


def _link(rec):
    return {
        "type": "link",
        "name": rec["name"],
        "alt": rec["name"],
        "game-obj": rec["game-obj"],
        "aonid": rec["aonid"],
    }


def _resolved(obj, rec):
    if rec is None:
        obj["unresolved"] = True
    else:
        obj["game-id"] = rec["game-id"]
        if "aonid" in rec:
            obj["link"] = _link(rec)
    return obj


def candidates(citations, citing, index):
    """[(book, page, records)] for each cited page; a pageless self-citation
    (a sidebar) searches the whole citing book."""
    out = []
    for label, pages in citations:
        book = cited_book(label, citing)
        if not pages:
            out.append((book, None, index.by_book.get(book, [])))
        for page in pages:
            out.append((book, page, index.by_page.get((book, page), [])))
    return out


# words printed before a base that describe the NPC, not adjust it
# ("Male", "CN female human tiefling"); anything else unruled fails
_DESCRIPTION = {"male", "female", "nonbinary", "human", "tiefling", "nephilim"} | {
    a.lower() for a in ("LG", "NG", "CG", "LN", "N", "CN", "LE", "NE", "CE")
}
# words printed after a base that name the NPC's job, not another creature
# ("Female zebub quartermaster", Azvalvigander PZO90164; pfsrd2-1yr)
_ROLE_WORDS = {"quartermaster"}
# the nine alignments spelled out, and "true neutral" ("Chaotic neutral young
# red dragon", Kyrion PZO90150; PM 2026-12-18)
_SPELLED_ALIGNMENT = re.compile(
    r"\b(?:(?:lawful|chaotic|neutral) (?:good|evil)|(?:lawful|chaotic|true) neutral|neutral)\b"
)
_ALIGNED = "<alignment>"
# ancestries the Gamemastery Guide's "NPC Ancestry Adjustments" (204) apply to
# an NPC: printed adjustments, not description ("NG male half-elf hunter
# (*Pathfinder Gamemastery Guide* 204, 219)", Jiareff PZO90156; PM 2026-12-18)
_ANCESTRY = {"half-elf"}


def _undescribed(words, family):
    """The printed words that are not description: besides _DESCRIPTION, a
    spelled-out alignment, the base's own family ("Velstrac interlocutor",
    Ekimilixus PZO90159) and an "and" between two description words ("Female
    and male goblin warriors", Grunka and Pelmo PZO90157) describe the NPC."""
    text = _SPELLED_ALIGNMENT.sub(_ALIGNED, " ".join(words).lower())
    if family:  # a family can be several words ("Animated Object")
        text = re.sub(rf"\b{re.escape(family)}\b", _ALIGNED, text)
    words = text.split()
    desc = [w == _ALIGNED or w in _DESCRIPTION for w in words]
    return [
        w
        for k, w in enumerate(words)
        if not desc[k]
        and not (w == "and" and 0 < k < len(words) - 1 and desc[k - 1] and desc[k + 1])
    ]


def adjustments_for(words, ruled, edition, index, base=None):
    """Adjustments from the words printed before the base, innermost first.

    "elite"/"weak" and an NPC ancestry ("half-elf") are always adjustments. Other words are one template
    adjustment when `ruled` (the header names the variant, or the book cites
    its own rules for it: "Rumored ... (page 61, ...)"); otherwise they are
    description ("Male", "Female human nephilim") and not adjustments.
    `base` is the resolved base record, or None.
    """
    out, other = [], []
    for word in words:
        kind = _ADJUST.get(word.lower())
        if word.lower() == "variant":  # printed as an adjustment, with or without rules cited
            if other and ruled:
                out.append(_template(" ".join(other), edition, index))
            other = []
            out.append(_template("Variant", edition, index))
        elif kind:
            if other and ruled:
                out.append(_template(" ".join(other), edition, index))
            other = []
            out.append(
                _resolved(
                    {"kind": kind, "name": kind.capitalize(), "selections": []},
                    index.template(kind, edition),
                )
            )
        elif word.lower() in _ANCESTRY:
            out.append(_template(word, edition, index))
        elif re.search(
            r"['’]s$", word
        ):  # a possessive names an owner ("Verdure's Moonflower"), not a variant
            assert not other, f"possessive after variant words: {other + [word]}"
        else:
            other.append(word)
    if other and ruled:
        out.append(_template(" ".join(other), edition, index))
    elif other:  # unruled: must be description, never a silently dropped template
        unknown = _undescribed(other, _family(base))
        assert (
            not unknown
        ), f"unruled words before the base, neither description nor adjustment: {unknown}"
    return list(reversed(out))  # printed outermost-first; the schema wants innermost first


def _family(rec):
    """The record's creature family, lower case, or None."""
    if rec is None:
        return None
    family = rec["stat_block"]["creature_type"].get("family")
    return family["name"].lower() if family else None


def _template(name, edition, index):
    return _resolved(
        {"kind": "template", "name": name, "selections": []}, index.template(name, edition)
    )


def _source(book, page, index):
    src = index.sources.get(book)
    assert src, f"cited book {book!r} has no pfsrd2-data source (not on AoN?)"
    link = {"type": "link", "name": book, "alt": book, "game-obj": "Sources"}
    if "corpus" not in src:  # a corpus-built source has no aonid (cuy3)
        link["aonid"] = src["aonid"]
    return {"type": "source", "name": book, "page": page, "link": link}


def find_base(phrase, citations, source, index):
    """((book, page, record, leading words), inferred) for the base a printed
    phrase names under its citations, or (None, False).

    The cited pages first, each with the three pages after it (the phrase's
    tail, else a name inside it: `_inner_base`); then the cited books by name, because a book's
    page can differ from AoN's by one (Wihsaak: printed 276, AoN 275); then
    the citing book, the default for an uncited base (PM, 2026-12-11); last,
    a name unique anywhere (inferred).
    """
    cands = candidates(citations, source, index)
    for book, page, recs in cands:
        if page is not None:
            recs = _window(book, page, index)
        rec, lead = split_base(phrase, recs)
        if rec:
            if page is not None:
                _assert_no_tie(phrase, rec, recs, book, page)
            return (book, page, rec, lead), False
        if page is not None:
            rec, lead = _inner_base(phrase, recs, book, page)
            if rec:
                return (book, page, rec, lead), False
    tries = [(b, p, index.by_book.get(b, [])) for b, p, _ in cands if p is not None]
    tries.append((source, None, index.by_book.get(source, [])))
    for book, page, recs in tries:
        rec, lead = split_base(phrase, recs)
        if rec:
            return (book, page, rec, lead), False
    found = _unique_by_name(phrase, index)
    return found, found is not None


def _inner_base(phrase, recs, book, page):
    """(record, leading words) for a cited-page record whose whole name is
    printed inside the phrase, followed only by its family or a ruled role
    word: "Female evangelist velstrac" is Evangelist (family Velstrac),
    "Female zebub quartermaster" is Zebub (a role); AV1/AV2, pfsrd2-1yr. Any
    other trailing word may name another creature ("wolf lord" is not a Wolf),
    so it stays unresolved. Only on the cited pages; a tie fails. (None, None)
    if nothing matches."""
    words, shown = _words(phrase), phrase.split()
    found = {}
    for rec in recs:
        cw = _words(rec["name"])
        allowed = _ROLE_WORDS | set(_words(_family(rec) or ""))
        i = next(
            (
                i
                for i in range(len(words) - len(cw))  # stops short of the tail split_base tried
                if _tail_match(words[: i + len(cw)], cw)
                and allowed.issuperset(words[i + len(cw) :])
            ),
            None,
        )
        if i is not None:
            found.setdefault(len(cw), {})[rec["game-id"]] = (rec, shown[:i])
    if not found:
        return None, None
    best = found[max(found)]
    assert (
        len(best) == 1
    ), f"{phrase!r} names {[r['name'] for r, _ in best.values()]} equally near {book} {page}"
    return next(iter(best.values()))


def _window(book, page, index):
    """The records `book` prints from `page` to `page` + 3: a cite can name the
    family's first page and the variant follow it ("Male greater barghest
    (*Pathfinder Bestiary* 36)": Greater Barghest is on 37, Ralldar PZO90145;
    PM 2026-12-18). Never the whole book."""
    out = {}
    for p in range(page, page + 4):
        for rec in index.by_page.get((book, p), []):
            out.setdefault(rec["game-id"], rec)
    return list(out.values())


def _assert_no_tie(phrase, rec, recs, book, page):
    words, size = _words(phrase), len(_words(rec["name"]))
    tied = [
        r["name"]
        for r in recs
        if r is not rec and len(_words(r["name"])) == size and _tail_match(words, _words(r["name"]))
    ]
    assert not tied, f"{phrase!r} names {[rec['name'], *tied]} equally near {book} {page}"


# The label a block's name takes to tell its subtiers or encounters apart
# ("Prefect (Encounter A2, Subtier 3–4)", PZOPFQ0009); the page cited names it.
_BLOCK_LABEL = re.compile(r" \((?:Subtier|Encounter) [^)]*\)$")


def _in_book_block(ctx, citations, *indexes):
    """(book, page, record, []) for a reference that prints only a page of its
    own book ("RALTHISS CREATURE 2 / Page 29"): the book's block of that name
    on that page, which tells same-named blocks apart (PZOPFS0103's level
    2 and level 4 Ralthiss; PM 2026-12-18), looked up in every index at once
    so no index hides a block as good in another. None if there is none."""
    pages = [p for label, ps in citations if label is None for p in ps]
    want = _words(ctx["name"])
    found = {
        rec["game-id"]: (p, rec)
        for p in pages
        for index in indexes
        for rec in index.by_page.get((ctx["source"], p), [])
        for have in [_words(_BLOCK_LABEL.sub("", rec["name"]))]
        if len(have) >= len(want) and _tail_match(want, have[len(have) - len(want) :])
    }  # plurals allowed: "Fen Skulkers" is the Fen Skulker block; so is a short
    # name: "THOUGHTMAW (3) / Page 85" is the Xulgath Thoughtmaw block (PZO90156)
    found = list(found.values())
    if not found:
        return None
    exact = [f for f in found if len(_words(_BLOCK_LABEL.sub("", f[1]["name"]))) == len(want)]
    found = exact or found  # "SKULKER / Page 9" is the Skulker, not the Fen Skulker
    assert (
        len(found) == 1
    ), f"in-book base on page {pages}: {len(found)} blocks named {ctx['name']!r}"
    page, rec = found[0]
    return ctx["source"], page, rec, []


def base_line(lines):
    """Index of the base a full stat block prints before its stats, or None.

    "OTARI ILVASHTI CREATURE 9 / [UNIQUE] ... / --- / Male ghost adventurer
    (*Pathfinder Bestiary* 166) / **Perception** +18": the cite line between
    the traits and the first stat names what the creature was built from. It
    is not a stat (the parser would read it as the creature's type). A block
    with no traits line is a reference that restates stats ("URUSHIL CREATURE
    18 / Elite marilith (...) / **Initiative** ... / **AC** 45"), not this.
    """
    if len(lines) < 2 or not lines[1].startswith("["):
        return None
    for k, line in enumerate(lines[2:], 2):
        if line.startswith("**"):
            return None
        if line != "---" and REF_LINE.match(line):
            return k
    return None


def build_reference(raw, shape, ctx, index, own=None):
    """A schema record from a parsed reference and its citing context.

    ctx: name, book (PZO code), source (registered name of the citing book,
    for a book not on AoN its own record's), edition, printing, page, occurrence,
    location; ruled_base, if the ledger names the base for a printed name that
    names none (pfsrd2-1yr). own: an Index of the citing book's own new blocks,
    tried when `index` has no base for a "Page N" self-citation.
    """
    phrase = ctx.get("ruled_base") or raw["descriptor"] or ctx["name"]
    self_cited = any(label is None for label, _ in raw["citations"])
    found, inferred = find_base(phrase, raw["citations"], ctx["source"], index)
    if "ruled_base" in ctx:  # only the cited pages or books, never a fallback
        assert (
            found and found[1] is not None and not found[3]
        ), f"{ctx['name']!r}: ledgered base {ctx['ruled_base']!r} is not in a cited book"
    if not found and own is not None and not raw["descriptor"]:
        # the book's block may be on AoN under a longer name: "KHAROSTAN / Page
        # 88" is AoN's War Champion Kharostan (PZO90155)
        found = _in_book_block(ctx, raw["citations"], own, index)
    base_rec = None
    ruled = not raw["descriptor"] or self_cited
    if found:
        book, page, rec, lead = found
        # cite where the base record is; the printed citation is cited_label
        # (a print page can differ from AoN's, or cite the elite rules page)
        page = next(src["page"] for src in rec["sources"] if src["name"] == book)
        base = {"name": rec["name"], "edition": rec["edition"]}
        base_rec = rec
        _resolved(base, rec)
        if inferred:
            base["inferred"] = True
    else:
        lead, rest = _peel(phrase.split(), self_cited)
        book, pages = _first_citation(raw["citations"], ctx)
        assert rest, f"in-book base on page {pages} has no block named {ctx['name']!r}"
        page = pages[0] if pages else ctx["page"]
        base = {"name": printed_name(" ".join(rest))}
        _resolved(base, None)
    record = {
        "type": TYPE,
        "schema_version": 1.0,
        "name": ctx["name"],
        "game-id": reference_game_id(ctx["book"], ctx["page"], ctx["name"], ctx["occurrence"]),
        "base": base,
        "adjustments": adjustments_for(lead, ruled, ctx["edition"], index, base_rec),
        "cited_source": _source(
            book or ctx["source"], page if page is not None else ctx["page"], index
        ),
        "cited_label": raw["cited_label_text"],
        "printed": raw["printed"],
        "edition": ctx["edition"],
        "shape": shape,
        "corpus": {k: ctx[k] for k in ("book", "page", "printing", "occurrence", "location")},
    }
    count, options = parse_count(raw.get("count"))
    if count is not None:
        record["count"] = count
    if options:
        record["count_options"] = options
    return record


def _unique_by_name(phrase, index):
    """(book, None, record, lead) when exactly one record anywhere has the
    name, with only adjustment words before it; otherwise None (ambiguous or
    absent stays unresolved)."""
    matches = {}
    for rec in index.all:
        found, lead = split_base(phrase, [rec])
        if found and all(w.lower() in (*_ADJUST, "variant") for w in lead):
            matches[rec["game-id"]] = (rec, lead)
    if len(matches) != 1:
        return None
    ((rec, lead),) = matches.values()
    return rec["sources"][0]["name"], None, rec, lead


def _peel(words, self_cited):
    """(adjustment words, base words) when the base didn't resolve: leading
    elite/weak, and one self-cited variant word ("Variant"), come off."""
    lead = []
    while words and (words[0].lower() in (*_ADJUST, "variant") or (self_cited and not lead)):
        lead.append(words.pop(0))
    return lead, words


def _first_citation(citations, ctx):
    for label, pages in citations:
        return cited_book(label, ctx["source"]), pages
    return ctx["source"], []


# ---------------------------------------------------------------- driver


def load_records(data_dir, sub):
    """Every pfsrd2-data record under one type directory."""
    out = []
    for path in sorted(glob.glob(os.path.join(data_dir, sub, "**", "*.json"), recursive=True)):
        with open(path) as fp:
            out.append(json.load(fp))
    return out


def load_index(data_dir):
    load = functools.partial(load_records, data_dir)
    return Index(load("monsters") + load("npcs"), load("monster_templates"), load("sources"))


def ledger_reference_bases(ledger, code):
    """Printed reference name -> the base it names, for a reference whose cite
    page holds no record of its printed name ("MAJORDOMO CREATURE 4 /
    *Pathfinder Bestiary* 289" is the Shadow there; pfsrd2-1yr). The ruled name
    is then looked up on the cited pages like a printed one."""
    out = {}
    for e in ledger["entries"]:
        if e["book"] == code and e["field"] == "reference.base":
            assert (
                e["creature"] not in out
            ), f"{code}: two reference.base rulings for {e['creature']!r}"
            assert e[
                "aon"
            ], f"{code}: the reference.base ruling for {e['creature']!r} names no base"
            out[e["creature"]] = e["aon"]
    return out


def rule_base(ctx, raw, ruled_bases, used):
    """Put the ledgered base, if any, in ctx; a ruling never replaces a printed
    descriptor, whose template words it would drop."""
    if ctx["name"] not in ruled_bases:
        return
    used.add(ctx["name"])
    assert not raw[
        "descriptor"
    ], f"{ctx['name']!r}: ledgered base, but the block prints {raw['descriptor']!r}"
    ctx["ruled_base"] = ruled_bases[ctx["name"]]


def assert_ruled_books_known(ledger, codes):
    """A reference.base ruling under a book code the corpus does not list is a
    typo that would never be read, so never reported stale."""
    unknown = sorted(
        {e["book"] for e in ledger["entries"] if e["field"] == "reference.base"} - codes
    )
    assert not unknown, f"reference.base rulings for books not in printings.tsv: {unknown}"


def assert_bases_used(code, ruled_bases, used):
    stale = sorted(set(ruled_bases) - used)
    assert not stale, f"{code}: ledgered reference bases match no reference block: {stale}"


def book_blocks(code, md, ctx_base, index, seen=None, *, ruled_bases=None):
    """Records for every reference block in one book's markdown. ruled_bases:
    ledger_reference_bases for the book."""

    ruled_bases, used = ruled_bases or {}, set()
    seen, out = seen if seen is not None else {}, []
    for k, (body, page) in enumerate(statblocks(md)):
        lines = reference_lines([line for line in body.split("\n") if line.strip()])
        if not is_reference_block(lines):
            continue
        raw = parse_reference_block(lines)
        name = printed_name(raw["name"])
        key = (page, name)
        seen[key] = seen.get(key, 0) + 1
        ctx = dict(
            ctx_base, name=name, page=int(page), occurrence=seen[key], location=f"statblock {k}"
        )
        rule_base(ctx, raw, ruled_bases, used)
        out.append(build_reference(raw, "reference_block", ctx, index))
    assert_bases_used(code, ruled_bases, used)
    return out


# ---------------------------------------------------------------- prose

_PROSE_TRIGGER = re.compile(
    r"use[sd]? the stat(?:istic)?s (?:for|of)|as (?:the )?stat(?:istic)?s for"
    r"|apply the (?:elite|weak) adjustment"
    r"|\b(?:elite|weak) adjustments?\b.*\(\*|\(\*[^)]*\d[^)]*\).*\b(?:elite|weak) adjustments?\b",
    re.I,
)
_PAGE = re.compile(r"<!-- page pdf=\d+ printed=(\S+) -->")
_FENCE_SPAN = re.compile(r"```statblock.*?```", re.S)


def sentence_key(sentence):
    """Stable key for a prose sentence: survives anchor moves, not rewording."""
    norm = " ".join(sentence.replace(" ", " ").split())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


def prose_triggers(md):
    """[(printed page, line number, sentence)] for prose that may cite a
    creature's statistics. Statblock fences are not prose."""
    md = _FENCE_SPAN.sub(lambda m: "\n" * m[0].count("\n"), md)
    page, out = None, []
    for n, line in enumerate(md.split("\n"), 1):
        m = _PAGE.search(line)
        if m:
            page = m[1]
            continue
        text = line[2:] if line.startswith("> ") else line
        if text.startswith("**"):
            continue  # glossary/index entries and labelled rules, not prose
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text):
            if _PROSE_TRIGGER.search(sentence):
                out.append((page, n, sentence))
    return out


def book_prose(code, md, ctx_base, ledger, index, seen=None):
    """Records for the prose references in one book.

    Every trigger sentence must be classified in the ledger (overrides/
    templated_reference_prose.json): either not a reference, with a reason,
    or the printed parts of each reference it makes. An unclassified
    sentence fails, so a new or reworded one is read by a person, not guessed.
    """
    entries = {(e["book"], e["sentence"]): e for e in ledger if e["book"] == code}
    seen, out, used = seen if seen is not None else {}, [], set()
    for page, line, sentence in prose_triggers(md):
        key = (code, sentence_key(sentence))
        assert key in entries, (
            f"{code} printed {page} line {line}: unclassified prose sentence"
            f" {key[1]}: add it to overrides/templated_reference_prose.json"
        )
        used.add(key)
        for ref in entries[key].get("refs", []):
            ref = dict(ref, name=printed_name(ref["name"]))
            raw = {
                "descriptor": ref["phrase"],
                "citations": parse_citations(ref.get("citations", "")),
                "cited_label_text": ref.get("citations", ""),
                "printed": dict(ref.get("printed", {})),
                "count": str(ref["count"]) if ref.get("count") else None,
            }
            seen[(page, ref["name"])] = seen.get((page, ref["name"]), 0) + 1
            ctx = dict(
                ctx_base,
                name=ref["name"],
                page=int(page),
                location=f"line {line}",
                occurrence=seen[(page, ref["name"])],
            )
            out.append(build_reference(raw, "use_statistics_prose", ctx, index))
    stale = sorted(k[1] for k in set(entries) - used)
    assert not stale, f"{code}: ledger sentences no longer in the book: {stale}"
    return out


# ---------------------------------------------------------------- encounter lines

_THREAT = re.compile(r"^\*\*Threat\*\* (\w+) \(\d+ XP\)")
_ENTRY = re.compile(r"^(?:(\d+) )?(.+?)(?: ([A-Z][A-Z0-9]+))? \(\d+ XP(?: each)?\)$")


def parse_threat_line(line):
    """[(count, name, tag)] from a Battlecry "**Threat** ..." line.

    Sections are "**PC Troops**", "**Enemy Commanders**", "**Enemy Troops**";
    entries are "[count] name [book tag] (N XP [each])". Untagged entries are
    the citing book's own. An entry that doesn't fit fails, not guessed.
    """
    line = re.sub(r"[\u00a0\u2009\u200a\u202f]", " ", line)  # print spacing, not separators
    assert _THREAT.match(line), f"not a threat line: {line[:60]!r}"
    out = []
    for section in re.split(r"\*\*[^*]+\*\*", line)[2:]:
        for entry in re.split(r",\s*", section.strip(" ;")):
            m = _ENTRY.match(entry.strip())
            assert m, f"unparsed encounter entry: {entry!r}"
            out.append((int(m[1]) if m[1] else None, m[2], m[3]))
    return out


def book_encounters(code, md, ctx_base, index, seen=None):

    seen, out, page = seen if seen is not None else {}, [], None
    for n, line in enumerate(md.split("\n"), 1):
        m = _PAGE.search(line)
        if m:
            page = m[1]
        if not line.startswith("**Threat**"):
            continue
        for count, name, tag in parse_threat_line(line):
            name = printed_name(name)
            seen[(page, name)] = seen.get((page, name), 0) + 1
            raw = {
                "descriptor": name,
                "citations": [(tag, [])] if tag else [],
                "cited_label_text": tag or "",
                "printed": {},
                "count": count,
            }
            ctx = dict(
                ctx_base,
                name=name,
                page=int(page),
                location=f"line {n}",
                occurrence=seen[(page, name)],
            )
            out.append(build_reference(raw, "encounter_line", ctx, index))
    return out


def generate(corpus_dir, data_dir, ledger, divergences, book_meta):
    """(records, summary) for every corpus book. ledger: the prose ledger;
    divergences: overrides/corpus_divergences.json; book_meta: corpus_creatures'
    (passed in, as that module imports this one). A book that fails is listed
    in summary["failed_books"] as [code, error] and the rest still run: fail the
    book, not the corpus (PFSRD2-Parser-9qvq)."""

    index = load_index(data_dir)
    records, failed, metas = [], [], {}
    with open(os.path.join(corpus_dir, "printings.tsv")) as fp:
        books = list(csv.DictReader(fp, delimiter="\t"))
    assert_ruled_books_known(divergences, {row["code"] for row in books})
    for row in books:
        code = row["code"]
        path = os.path.join(corpus_dir, code, code + ".md")
        if not os.path.exists(path):
            continue
        try:
            meta = book_meta(code, corpus_dir, data_dir)
        except Exception as e:  # noqa: BLE001 - listed in failed_books; the CLI exits nonzero
            _book_failed(failed, code, e)
            continue
        metas[code] = (path, meta)
        if meta["record"]:  # every book can cite one not on AoN, whatever the order
            index.sources[meta["record"]["name"]] = meta["record"]
    for code, (path, meta) in metas.items():
        try:
            records += _book_references(code, path, meta, ledger, divergences, index)
        except Exception as e:  # noqa: BLE001 - listed in failed_books; the CLI exits nonzero
            _book_failed(failed, code, e)
    ids = [r["game-id"] for r in records]
    assert len(ids) == len(set(ids)), "two references share a game-id"
    summary = {
        "records": len(records),
        "by_shape": dict(collections.Counter(r["shape"] for r in records)),
        "base_unresolved": sum("unresolved" in r["base"] for r in records),
        "adjustments_unresolved": sum("unresolved" in a for r in records for a in r["adjustments"]),
        "failed_books": failed,
    }
    return records, summary


def _book_failed(failed, code, e):
    print(f"{code}: book failed", file=sys.stderr)
    traceback.print_exc()
    failed.append([code, error_line(e)[:300]])


def _book_references(code, path, meta, ledger, divergences, index):
    ctx = {
        "book": code,
        "source": meta["source"],
        "edition": meta["edition"],
        "printing": meta["printing"],
    }
    with open(path) as fp:
        md = fp.read()
    seen = {}  # occurrence counts are per page and name, across shapes
    out = book_blocks(
        code, md, ctx, index, seen, ruled_bases=ledger_reference_bases(divergences, code)
    )
    out += book_prose(code, md, ctx, ledger, index, seen)
    return out + book_encounters(code, md, ctx, index, seen)


def assert_not_creature_keys(records, aliases):
    """A reference id is never a creature key (pfsrd2-api): never in the alias file."""
    ids = {r["game-id"] for r in records}
    clash = sorted(ids & ({a["alias"] for a in aliases} | {a["game-id"] for a in aliases}))
    assert not clash, f"reference game-ids in game_id_aliases.json: {clash}"
