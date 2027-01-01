"""Corpus game-id -> AoN game-id aliases for blocks whose ids differ (pfsrd2-api).

Each corpus block that misses its AoN record (is_miss) must be explained by an
"identity.unmatched" ledger entry (target aonid + reason); every such entry
must still be a miss. "aon_id_changed" entries (an AoN id that changed, old ->
new) are permanent: they are kept as found and never regenerated.
"""

import collections
import csv
import os

from pfsrd2.corpus_creatures import KINDS, NOT_ON_AON, corpus_game_ids, identity_name
from pfsrd2.templated_references import load_records

PERMANENT = "aon_id_changed"
# where convert_book writes every creature, also one AoN lists as an NPC
CORPUS_TYPE = KINDS["CREATURE"].dir
# identity.unmatched reasons with no AoN target: the corpus id is the only id
NO_PAIR = {"not_on_aon", "combined_block"}


def published(data_dir):
    """(aon, corpus_ids, aon_name_levels) over monsters and npcs: aon is aonid
    -> (type, game-id, name), the type being the directory; corpus_ids the ids
    of corpus-written records, which have no aonid: they are the book's, not
    AoN's (PFSRD2-Parser-3ry4); aon_name_levels the (name, level) of every AoN
    record."""
    aon, corpus_ids, aon_name_levels = {}, set(), set()
    records = [(t, rec) for t in ("monsters", "npcs") for rec in load_records(data_dir, t)]
    for type_, rec in records:
        if "corpus" in rec:
            corpus_ids.add(rec["game-id"])
            continue
        aon[rec["aonid"]] = (type_, rec["game-id"], rec["name"])
        aon_name_levels.add((rec["name"].lower(), rec["stat_block"]["creature_type"]["level"]))
    return aon, corpus_ids, aon_name_levels


def wave_books(corpus_dir):
    with open(os.path.join(corpus_dir, "printings.tsv")) as fp:
        rows = list(csv.DictReader(fp, delimiter="\t"))
    return [
        r["code"]
        for r in rows
        if r["aon_source"] not in NOT_ON_AON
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
    assert not stale, (
        f"identity.unmatched entries whose block is no longer a miss (is_miss),"
        f" remove them: {stale}"
    )
    out = []
    for key, entry in sorted(explained.items()):
        if entry["aon"] is None:
            continue
        type_, gid, name = aon[entry["aon"]]
        out.append(
            {
                "alias": misses[key],
                "game-id": gid,
                "type": type_,
                **({} if type_ == CORPUS_TYPE else {"old_type": CORPUS_TYPE}),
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


def is_miss(gid, name, level, entry, twin=None, *, ids, permanent, corpus_ids, aon_name_levels):
    """Does this block need an identity.unmatched entry (pfsrd2-ejt4)?

    Not if its id is AoN's or a permanent alias key. Not if it has an AoN
    twin (corpus_game_ids' twin, a record) and no entry: convert_book keeps
    AoN's record ("ENFORCERS (2)" is the Enforcer on its page). An entry
    still holds, so it is not stale: its alias is published (Shredskins,
    Boggard Scout). Not if it was published
    as a corpus record: convert_book wrote it only after finding no AoN record
    by id, page, or name and level (qz6). A NO_PAIR entry for one still
    holds, so it stays a miss. Not if it is a same-name, same-level reprint of
    an AoN record: convert_book reviews those, it does not alias them. A block
    with an entry is never a reprint: its entry says what it is.
    """
    if gid in ids or gid in permanent:
        return False
    if entry is None and isinstance(twin, dict):
        return False
    if gid in corpus_ids:
        return entry is not None and entry["reason"] in NO_PAIR
    probe = identity_name(name, collections.Counter()).lower()
    return entry is not None or (probe, level) not in aon_name_levels


def generate(corpus_dir, data_dir, ledger, existing):
    aon, corpus_ids, aon_name_levels = published(data_dir)
    records = KINDS["CREATURE"].index(data_dir).all
    sets = {
        "ids": {gid for _, gid, _ in aon.values()},
        "permanent": {a["alias"] for a in existing if a["reason"] == PERMANENT},
        "corpus_ids": corpus_ids,
        "aon_name_levels": aon_name_levels,
    }
    unmatched = [e for e in ledger["entries"] if e["field"] == "identity.unmatched"]
    entries = {(e["book"], e["creature"]): e for e in unmatched}
    misses = {}
    for code in wave_books(corpus_dir):
        try:
            book = corpus_game_ids(code, corpus_dir, data_dir, ledger, records)
        except Exception as e:  # still fail-fast, the checks span every book; name it (9qvq)
            raise RuntimeError(f"{code}: {type(e).__name__}: {e}") from e
        for name, _page, level, gid, twin in book:
            key = (code, name)
            if is_miss(gid, name, level, entries.get(key), twin, **sets):
                misses[key] = gid
    return merge(existing, corpus_aliases(misses, unmatched, aon))
