"""Reconcile's input and book checks (the superrepo's docs/source-layers.md,
"Failure handling"; the detail is pfsrd2-l6kg.1).

A bad input (BadInput) means the run writes nothing: the input checks
raise it. A failed book check withholds that book's records; the other books
are still written. Each book check returns {book: [reason, ...]} for the
books it fails.
"""

import collections
import hashlib
import html
import json
import os
import re
import subprocess

from pfsrd2.corpus_aliases import NO_PAIR
from pfsrd2.corpus_creatures import NOT_ON_AON
from universal.universal import walk

# Where a book's checked-in report and record set live in the corpus layer.
CHECKED_IN = "reconcile"
REPORT, RECORD_SET = "report.json", "records.json"
UNMATCHED = "unmatched"

# The ruling value cap (section 4): longer print text goes to the PM first.
RULING_CAP = 333

# Comparison only, a closed list: curly versus straight quotes; en-dash,
# minus and hyphen. B8 (through reconcile.normalise) and B9 both fold these.
NORM = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2212": "-"}
)

# The page types B9 reads in pfsrd2-web, by AoN layer directory.
WEB_TYPES = {"monsters": "Monsters", "npcs": "NPCs", "hazards": "Hazards"}

GIT_TIMEOUT = 300  # seconds; a fetch from a stalled remote is a bad input


# `git rev-parse --local-env-vars`: inherited from a hook or an alias, these
# would point git at another repo, index or config than -C names.
_GIT_LOCAL_ENV = frozenset(
    "GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_CONFIG GIT_CONFIG_PARAMETERS GIT_CONFIG_COUNT"  # noqa: SIM905
    " GIT_OBJECT_DIRECTORY GIT_DIR GIT_WORK_TREE GIT_IMPLICIT_WORK_TREE GIT_GRAFT_FILE"
    " GIT_INDEX_FILE GIT_NO_REPLACE_OBJECTS GIT_REPLACE_REF_BASE GIT_PREFIX"
    " GIT_SHALLOW_FILE GIT_COMMON_DIR".split()
)


class BadInput(ValueError):
    """An input the run can't trust: nothing is written."""


# --- input checks ---


def _git(repo, *args, why):
    """Run git in repo; a non-zero exit or a timeout raises BadInput(why),
    with git's own message."""
    env = {k: v for k, v in os.environ.items() if k not in _GIT_LOCAL_ENV}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        done = subprocess.run(
            ["git", "-C", repo, *args],
            capture_output=True,
            text=True,
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=GIT_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        raise BadInput(f"{repo}: {why}: no answer in {GIT_TIMEOUT}s") from exc
    if done.returncode:
        raise BadInput(f"{repo}: {why}: {done.stderr.strip()}")
    return done.stdout


def check_checkout(repo):
    """A git checkout, at its top level, whose HEAD after a fetch contains
    origin/main."""
    top = _git(repo, "rev-parse", "--show-toplevel", why="not a git checkout").strip()
    if os.path.realpath(top) != os.path.realpath(repo):
        raise BadInput(f"{repo}: not a git checkout (inside {top})")
    _git(repo, "fetch", "-q", "origin", why="git fetch failed")
    _git(
        repo,
        "merge-base",
        "--is-ancestor",
        "origin/main",
        "HEAD",
        why="HEAD does not contain origin/main",
    )


def check_checked_in(corpus_dir):
    """The checked-in reports and record sets match HEAD, untracked and
    ignored files included."""
    args = ("status", "--porcelain", "--untracked-files=all", "--ignored", "--", CHECKED_IN)
    changed = _git(corpus_dir, *args, why="git status failed").strip()
    if changed:
        raise BadInput(f"{corpus_dir}: {CHECKED_IN}/ differs from HEAD: {changed}")


def check_printings(rows):
    """{code: printings.tsv row}, each with the columns reconcile reads and
    no code listed twice."""
    out = {}
    for row in rows:
        lack = [k for k in ("code", "aon_source", "pdf_vs_aon_errata") if row.get(k) is None]
        if lack or None in row:
            raise BadInput(f"printings.tsv row {row.get('code')!r}: missing {lack or 'columns'}")
        if row["code"] in out:
            raise BadInput(f"printings.tsv: {row['code']} listed twice")
        out[row["code"]] = row
    return out


def _is_str(value):
    return isinstance(value, str) and bool(value)


def is_code(value):
    """A book code, safe as a directory name."""
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]+", value) is not None


def dig(value, *keys):
    """value[k1][k2]..., or None where a step is missing or the wrong type."""
    for k in keys:
        if isinstance(k, int):
            value = value[k] if isinstance(value, list) and len(value) > k else None
        else:
            value = value.get(k) if isinstance(value, dict) else None
    return value


def check_aliases(aliases):
    """{alias: game-id}; a row without both, or an alias listed twice, is a
    bad input."""
    out = {}
    for row in aliases if isinstance(aliases, list) else [aliases]:
        if not (
            isinstance(row, dict) and _is_str(row.get("alias")) and _is_str(row.get("game-id"))
        ):
            raise BadInput(f"game_id_aliases.json: not an alias row: {row!r:.80}")
        if row["alias"] in out:
            raise BadInput(f"game_id_aliases.json: alias {row['alias']} listed twice")
        out[row["alias"]] = row["game-id"]
    return out


def check_ledger(ledger):
    """The ledger's entries, each identity.unmatched one naming its book,
    creature and reason."""
    entries = ledger.get("entries") if isinstance(ledger, dict) else None
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise BadInput("ledger: no list of entries")
    for e in entries:
        if e.get("field") == "identity.unmatched":
            if not all(_is_str(e.get(k)) for k in ("book", "creature", "reason")):
                raise BadInput(f"ledger entry {e.get('id')!r}: needs book, creature and reason")
    return entries


def check_layer_record(side, rel, record):
    """A layer record carries only its own side's identity, and what book
    attribution and B9 read: a corpus record its corpus.book and name, an
    AoN record (but an AoN source record) its sources[0].name, and an AoN
    aonid, if any, is a number."""
    foreign = {"aon": ("corpus", "entry-id"), "corpus": ("aonid", "entry-id")}[side]
    found = [k for k in foreign if k in record]
    if found:
        raise BadInput(f"{side} layer {rel}: carries {', '.join(found)}")
    if not _is_str(record.get("game-id")):
        raise BadInput(f"{side} layer {rel}: game-id is not a name")
    if side == "corpus" and not (
        is_code(dig(record, "corpus", "book")) and _is_str(record.get("name"))
    ):
        raise BadInput(f"corpus layer {rel}: no corpus.book code or no name")
    if side == "aon" and record.get("type") != "source":
        if not _is_str(dig(record, "sources", 0, "name")):
            raise BadInput(f"aon layer {rel}: no sources[0].name")
    if side == "aon" and not isinstance(record.get("aonid", 0), int):
        raise BadInput(f"aon layer {rel}: aonid is not a number")


def check_checked_in_files(book, report, record_set):
    """A book's checked-in report is a list and its record set an object of
    names."""
    if report is not None and not isinstance(report, list):
        raise BadInput(f"{CHECKED_IN}/{book}/{REPORT}: not a list")
    if record_set is not None and not (
        isinstance(record_set, dict) and all(map(_is_str, record_set.values()))
    ):
        raise BadInput(f"{CHECKED_IN}/{book}/{RECORD_SET}: not an object of names")


# --- book checks ---


def _fail(book, why):
    return {book: [why]}


def merge(*results):
    out = collections.defaultdict(list)
    for result in results:
        for book, whys in result.items():
            out[book] += whys
    return dict(out)


def pairing(unpaired, unmatched):
    """B1: a corpus record with no AoN twin needs an identity.unmatched entry
    with no pair. unpaired: [(book, name, game-id)]."""
    known = {(e["book"], e["creature"]) for e in unmatched if e["reason"] in NO_PAIR}
    return merge(
        *(
            _fail(book, f"{gid} {name!r}: no AoN twin and no identity.unmatched entry")
            for book, name, gid in unpaired
            if (book, name) not in known
        )
    )


def _differs(book, what, now, then):
    now_c, then_c = (
        collections.Counter(json.dumps(v, sort_keys=True) for v in x) for x in (now, then)
    )
    new, lost = sorted((now_c - then_c).elements()), sorted((then_c - now_c).elements())
    whys = [f"{what}: new {v}" for v in new] + [f"{what}: lost {v}" for v in lost]
    return {book: whys} if whys else {}


def record_set(book, now, checked):
    """B2: this run's record set equals the checked-in one."""
    if checked is None:
        return _fail(book, "no checked-in record set: review and check in this run's")
    return _differs(book, "record set", sorted(now.items()), sorted(checked.items()))


def ratchet(book, now, checked):
    """B3: this run's report tuples equal the checked-in report, both ways."""
    if checked is None:
        return _fail(book, "no checked-in report: review and check in this run's")
    return _differs(book, "report", now, checked)


def report_tuples(rows):
    keys = ("game-id", "path", "aon", "corpus", "chosen", "class")
    return sorted(([r[k] for k in keys] for r in rows), key=json.dumps)


def value_size(value):
    """A value's length as the ledger writes it, in characters."""
    return len(json.dumps(value, ensure_ascii=False))


def _digest(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def is_hashed(stored):
    """A ruling value written as {"sha256": ...}: the stand-in for a value
    over the cap, so no long book or AoN text goes into the public ledger."""
    return isinstance(stored, dict) and "sha256" in stored


def _well_formed(stored):
    return stored.keys() == {"sha256"} and bool(re.fullmatch("[0-9a-f]{64}", str(stored["sha256"])))


def ruled_value(value):
    """What a ruling stores for a row's value: the value, or its hash when it
    is over the cap."""
    return {"sha256": _digest(value)} if value_size(value) > RULING_CAP else value


def ruling_value_matches(stored, value):
    """Whether a ruling's stored value is a row's value, exactly: equal, or
    the sha256 of its canonical JSON."""
    if is_hashed(stored):
        return _well_formed(stored) and stored["sha256"] == _digest(value)
    return stored == value


def needless_hash(stored, value):
    """A hash standing for a value that fits under the cap (the value itself
    belongs in the ledger); checked once the row is known."""
    return is_hashed(stored) and value_size(value) <= RULING_CAP


def ruling_size(rulings):
    """B4's backstop: a ruling value longer than the public ledger's cap, or
    a malformed hash in its place."""

    def why(side, stored):
        if is_hashed(stored):
            return None if _well_formed(stored) else f"{side} value is a malformed sha256"
        if value_size(stored) > RULING_CAP:
            return f"{side} value over {RULING_CAP} characters"
        return None

    return merge(
        *(
            _fail(r["book"], f"ruling {r['id']}: {why(side, r[side])}")
            for r in rulings.values()
            for side in ("aon", "corpus")
            if why(side, r[side])
        )
    )


def source_names(aon_dir, rows):
    """{book: its AoN source's name}, through each row's aon_source, the
    AoN layer's sources/<aon_source>.json; a sentinel row has none. Any other
    aon_source with no such file is a bad input: the run can't tell which
    AoN-only records are that book's."""
    out, bad = {}, []
    for code, row in rows.items():
        path = os.path.join(aon_dir, "sources", f"{row['aon_source']}.json")
        if row["aon_source"] in NOT_ON_AON:
            continue
        if not os.path.isfile(path):
            bad.append(f"{code} {row['aon_source']!r}")
        else:
            with open(path) as fp:
                try:
                    out[code] = dig(json.load(fp), "name")
                except ValueError as exc:
                    raise BadInput(f"{path}: {exc}") from exc
            if not _is_str(out[code]):
                raise BadInput(f"{path}: no name")
    if bad:
        raise BadInput(f"printings.tsv: aon_source names no AoN source: {', '.join(bad)}")
    return out


def printings(book, row, has_pair, source_name, accepted):
    """B5: a reconciled book's printings.tsv row. source_name: its AoN
    source's name, or None. accepted: errata -> bool, raising ValueError on
    a form outside the closed list."""
    if row is None:
        return _fail(book, "no printings.tsv row")
    if not has_pair:
        return {}
    if source_name is None:
        return _fail(book, f"aon_source {row['aon_source']!r} names no AoN source")
    try:
        accepted(row["pdf_vs_aon_errata"])
    except ValueError as exc:
        return _fail(book, str(exc))
    return {}


def unknown_rows(book, rows):
    """B6: no row left unknown."""
    n = sum(r["class"] == "unknown" for r in rows)
    return _fail(book, f"{n} rows left unknown") if n else {}


def _spells(record, block_key):
    """{block_key(holder, block): [spell name, ...]} over a record, one entry
    per spell in a block, repeats kept."""
    out = collections.defaultdict(list)

    def add(holder, _parent):
        for block in holder["spell_list"]:
            out[block_key(holder, block)] += [s.get("name") for s in block.get("spells") or []]

    walk(record, lambda v: isinstance(v, dict) and v.get("spell_list"), add)
    return out


def extra_spells(book, gid, record, sides, block_key):
    """B8: one spell published twice because the sides write it differently
    (renamed, at another level, constant on one side only). A spell block,
    or the record as a whole, with more spells than the larger of its two
    sources fails; a ruling settles a record where each side lacks a
    different spell."""
    pub, a, c = (_spells(r, block_key) for r in (record, *sides))
    whys = [
        f"{gid}: {key[0]!r} {key[1:]} has {len(names)} spells, its sources"
        f" {len(a.get(key, ()))} and {len(c.get(key, ()))}"
        for key, names in sorted(pub.items(), key=repr)
        if len(names) > max(len(a.get(key, ())), len(c.get(key, ())))
    ]
    totals = [sum(map(len, d.values())) for d in (pub, a, c)]
    if totals[0] > max(totals[1:]):
        whys.append(f"{gid}: {totals[0]} spells published, its sources {totals[1]} and {totals[2]}")
    return {book: whys} if whys else {}


_TITLE = re.compile(r"<title>\s*([^<]*?) - ")


def missing_pages(web_dir, layer_type, aonids):
    """{normalised page title: page id} for pfsrd2-web pages of one type
    that have no record in the AoN layer (a parse that failed)."""
    if layer_type not in WEB_TYPES:
        raise BadInput(f"B9 reads no pfsrd2-web pages for {layer_type}/ records")
    kind = WEB_TYPES[layer_type]
    root = os.path.join(web_dir, kind)
    if not os.path.isdir(root):
        raise BadInput(f"{root}: no pfsrd2-web pages")
    out = {}
    for name in os.listdir(root):
        m = re.fullmatch(rf"{kind}\.aspx\.ID_(\d+)\.html", name)
        if m and int(m.group(1)) not in aonids:
            path = os.path.join(root, name)
            with open(path, errors="replace") as fp:
                title = _TITLE.search(fp.read())
            if not title:
                raise BadInput(f"{path}: no '<title>Name - ' to read")
            out[_page_key(html.unescape(title.group(1)))] = int(m.group(1))
    return out


def _page_key(name):
    return name.translate(NORM).strip().lower()


def not_on_aon(book, entries, pages):
    """B9: a not_on_aon entry for a name AoN has a page for, unparsed."""
    return merge(
        *(
            _fail(book, f"{e['creature']!r} is not_on_aon, but AoN page {pages[k]} exists")
            for e in entries
            for k in [_page_key(e["creature"])]
            if k in pages
        )
    )
