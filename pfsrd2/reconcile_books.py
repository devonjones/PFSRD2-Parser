"""Reconcile's input and book checks (the superrepo's docs/source-layers.md,
"Failure handling"; the detail is pfsrd2-l6kg.1).

A bad input (BadInput) means the run writes nothing. A failed book check
withholds that book's records; the other books are still written. Each check
here returns {book: [reason, ...]} for the books it fails.
"""

import collections
import json
import os
import re
import subprocess

from pfsrd2.corpus_aliases import NO_PAIR
from pfsrd2.corpus_creatures import NOT_ON_AON

# Where a book's checked-in report and record set live in the corpus layer.
CHECKED_IN = "reconcile"
REPORT, RECORD_SET = "report.json", "records.json"
UNMATCHED = "unmatched"

# The ruling value cap (section 4): longer print text goes to the PM first.
RULING_CAP = 333

# The book types B9 reads in pfsrd2-web, by layer directory.
WEB_TYPES = {"monsters": "Monsters", "npcs": "NPCs", "hazards": "Hazards"}


class BadInput(Exception):
    """An input the run can't trust: nothing is written."""


# --- input checks ---


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)


def check_checkout(repo):
    """A git checkout whose HEAD, after a fetch, contains origin/main."""
    if _git(repo, "rev-parse", "--is-inside-work-tree").returncode:
        raise BadInput(f"{repo}: not a git checkout")
    if _git(repo, "fetch", "-q", "origin").returncode:
        raise BadInput(f"{repo}: git fetch failed")
    if _git(repo, "merge-base", "--is-ancestor", "origin/main", "HEAD").returncode:
        raise BadInput(f"{repo}: HEAD does not contain origin/main")


def check_checked_in(corpus_dir):
    """The checked-in reports and record sets match HEAD."""
    done = _git(corpus_dir, "status", "--porcelain", "--", CHECKED_IN)
    if done.returncode or done.stdout.strip():
        raise BadInput(f"{corpus_dir}: {CHECKED_IN}/ differs from HEAD: {done.stdout.strip()}")


def check_printings(rows):
    """printings.tsv rows, each with the columns reconcile reads."""
    for row in rows:
        lack = [k for k in ("code", "aon_source", "pdf_vs_aon_errata") if row.get(k) is None]
        if lack or None in row:
            raise BadInput(f"printings.tsv row {row.get('code')!r}: missing {lack or 'columns'}")
    return {row["code"]: row for row in rows}


def check_aliases(aliases):
    """{alias: game-id}; an alias listed twice is a bad input."""
    out = {}
    for row in aliases:
        if row["alias"] in out:
            raise BadInput(f"game_id_aliases.json: alias {row['alias']} listed twice")
        out[row["alias"]] = row["game-id"]
    return out


def check_layer_record(side, rel, record):
    """A layer record carries only its own side's identity."""
    foreign = {"aon": ("corpus", "entry-id"), "corpus": ("aonid", "entry-id")}[side]
    found = [k for k in foreign if k in record]
    if found:
        raise BadInput(f"{side} layer {rel}: carries {', '.join(found)}")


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


def _differs(book, what, now, then, key=json.dumps):
    now_c, then_c = collections.Counter(map(key, now)), collections.Counter(map(key, then))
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


def ruling_size(rulings):
    """B4's backstop: a ruling value longer than the public ledger's cap."""
    return merge(
        *(
            _fail(r["book"], f"ruling {r['id']}: {side} value over {RULING_CAP} characters")
            for r in rulings.values()
            for side in ("aon", "corpus")
            if len(json.dumps(r[side], ensure_ascii=False)) > RULING_CAP
        )
    )


def source_names(aon_dir, rows):
    """{book: its AoN source's name}, through each row's aon_source, the
    AoN layer's sources/<aon_source>.json; a book whose file is missing (a
    sentinel or a misspelt aon_source) has none."""
    out = {}
    for code, row in rows.items():
        path = os.path.join(aon_dir, "sources", f"{row['aon_source']}.json")
        if row["aon_source"] not in NOT_ON_AON and os.path.exists(path):
            with open(path) as fp:
                out[code] = json.load(fp)["name"]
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


def _spell_levels(record, block_key):
    """{(spells holder name, spell name): {block key}} over a record."""
    out = collections.defaultdict(set)

    def visit(value):
        if isinstance(value, dict):
            for block in value.get("spell_list") or []:
                for spell in block.get("spells") or []:
                    out[(value.get("name"), spell.get("name"))].add(block_key(0, block)[0])
            for v in value.values():
                visit(v)
        elif isinstance(value, list):
            for v in value:
                visit(v)

    visit(record)
    return out


def two_levels(book, gid, record, aon, corpus, block_key):
    """B8: a spell the published record lists in two blocks of one spell list
    when neither source does (a merge artefact)."""
    pub, a, c = (_spell_levels(r, block_key) for r in (record, aon, corpus))
    bad = sorted(k for k, lv in pub.items() if len(lv) > 1 and len(a[k]) < 2 and len(c[k]) < 2)
    return merge(*(_fail(book, f"{gid}: {h!r} lists {s!r} at two levels") for h, s in bad))


_TITLE = re.compile(r"<title>\s*(.*?) - ", re.S)


def missing_pages(web_dir, layer_type, aonids):
    """{normalised page title: page id} for pfsrd2-web pages of one type
    that have no record in the AoN layer (a parse that failed)."""
    kind = WEB_TYPES[layer_type]
    root = os.path.join(web_dir, kind)
    if not os.path.isdir(root):
        raise BadInput(f"{root}: no pfsrd2-web pages")
    out = {}
    for name in os.listdir(root):
        m = re.fullmatch(rf"{kind}\.aspx\.ID_(\d+)\.html", name)
        if m and int(m.group(1)) not in aonids:
            with open(os.path.join(root, name), errors="replace") as fp:
                title = _TITLE.search(fp.read())
            if title:
                out[_page_key(title.group(1))] = int(m.group(1))
    return out


def _page_key(name):
    return name.replace("\u2019", "'").strip().lower()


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
