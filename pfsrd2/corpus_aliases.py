"""Corpus game-id -> AoN game-id aliases for blocks whose ids differ (pfsrd2-api).

Each corpus block that misses its AoN record must be explained by an
"identity.unmatched" ledger entry (target aonid + reason); every such entry
must still be a miss. "aon_id_changed" entries (an AoN id that changed, old ->
new) are permanent: they are kept as found and never regenerated.
"""

import csv
import glob
import json
import os

from pfsrd2.corpus_creatures import NOT_ON_AON, corpus_game_ids

PERMANENT = "aon_id_changed"


def aon_records(data_dir):
    """aonid -> (game-id, name), over monsters and npcs. A corpus-written
    record has no aonid: it is the book's, not AoN's (PFSRD2-Parser-3ry4)."""
    out = {}
    for sub in ("monsters", "npcs"):
        for path in glob.glob(os.path.join(data_dir, sub, "**", "*.json"), recursive=True):
            with open(path) as fp:
                rec = json.load(fp)
            if "corpus" not in rec:
                out[rec["aonid"]] = (rec["game-id"], rec["name"])
    return out


def wave_books(corpus_dir):
    with open(os.path.join(corpus_dir, "printings.tsv")) as fp:
        rows = list(csv.DictReader(fp, delimiter="\t"))
    return [
        r["code"]
        for r in rows
        if r["aon_source"] not in NOT_ON_AON  # both sentinels (9qvq)
        and os.path.exists(os.path.join(corpus_dir, r["code"], r["code"] + ".md"))
    ]


def corpus_aliases(misses, unmatched, aon):
    """misses: {(book, name): corpus id}; unmatched: ledger entries -> alias entries."""
    explained = {(e["book"], e["creature"]): e for e in unmatched}
    unexplained = sorted(set(misses) - set(explained))
    assert not unexplained, (
        f"corpus blocks whose game-id matches no AoN record, with no identity.unmatched"
        f" ledger entry: {unexplained}"
    )
    stale = sorted(set(explained) - set(misses))
    assert not stale, f"identity.unmatched entries that now match AoN, remove them: {stale}"
    out = []
    for key, entry in sorted(explained.items()):
        if entry["aon"] is None:
            continue  # not on AoN: the corpus id is the only id
        gid, name = aon[entry["aon"]]
        out.append(
            {
                "alias": misses[key],
                "game-id": gid,
                "name": name,
                "book": key[0],
                "reason": entry["reason"],
                "note": entry["evidence"],
            }
        )
    return out


def merge(existing, generated):
    """Keep every permanent entry as found; replace the rest with `generated`."""
    kept = [a for a in existing if a["reason"] == PERMANENT]
    return kept + generated


def generate(corpus_dir, data_dir, ledger, existing):
    aon = aon_records(data_dir)
    ids = {gid for gid, _ in aon.values()}
    misses = {}
    for code in wave_books(corpus_dir):
        try:
            book = corpus_game_ids(code, corpus_dir, data_dir, ledger)
        except Exception as e:  # still fail-fast, the checks span every book; name it (9qvq)
            raise RuntimeError(f"{code}: {type(e).__name__}: {e}") from e
        for name, _page, gid in book:
            if gid not in ids:
                misses[(code, name)] = gid
    unmatched = [e for e in ledger["entries"] if e["field"] == "identity.unmatched"]
    return merge(existing, corpus_aliases(misses, unmatched, aon))
