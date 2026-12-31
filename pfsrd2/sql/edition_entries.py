"""The edition and other-edition counterpart of records that links name. Spells have a table of
their own (pfsrd2/sql/spells.py)."""

from pfsrd2.sql.edition_pairs import (
    BY_LINK_NAME,
    GENERAL_TWINS,
    MISSING_TARGETS,
    NOT_PAIRED,
    RENAMED,
    TWIN_OWNERS,
)
from pfsrd2.sql.spells import alternates

EDITION_FOLDERS = (
    "actions",
    "conditions",
    "domains",
    "equipment",
    "feats",
    "monster_abilities",
    "rituals",
    "skills",
    "traits",
    "weapons",
)
# These carry no alternate_link: they pair by name, renames included (edition_pairs.py).
_RENAMES = {obj: {old: new for old, new, _ in pairs} for obj, pairs in RENAMED.items()}


def create_edition_entries_table(curs):
    sql = """
CREATE TABLE edition_entries (
  game_obj TEXT NOT NULL,
  aonid INTEGER NOT NULL,
  edition TEXT NOT NULL CHECK (edition IN ('legacy', 'remastered')),
  alternate_aonid INTEGER,
  PRIMARY KEY (game_obj, aonid)
)
"""
    curs.execute(sql)


def fetch_edition_entry(curs, game_obj, aonid):
    curs.execute(
        "SELECT * FROM edition_entries WHERE game_obj = ? AND aonid = ?", [game_obj, aonid]
    )
    return curs.fetchone()


def _name_key(record):
    name = record["name"].lower()
    return _RENAMES[record["game-obj"]].get(name, name)


def _named_alternates(record, entries):
    """The aonids the record's own alternate_link names, of its own type."""
    named = {a["aonid"] for a in alternates(record) if a["game-obj"] == record["game-obj"]}
    missing = {a for a in named if (record["game-obj"], a) not in entries}
    # A reprint can replace the only legacy record there was (Hand Cannon 193, now 523)
    assert (
        record["edition"] == "remastered" or not missing
    ), f"{record['name']} ({record['aonid']}): alternate_link to no record: {sorted(missing)}"
    return named - missing


def _alternate_aonid(record, entries, by_name):
    """The one counterpart in the other edition; None if there is none or more than one."""
    game_obj = record["game-obj"]
    if game_obj in _RENAMES:
        named = {a for a in by_name[game_obj, _name_key(record)] if (game_obj, a) not in NOT_PAIRED}
    else:
        named = _named_alternates(record, entries)
    found = [a for a in named if entries[game_obj, a]["edition"] != record["edition"]]
    return found[0] if len(found) == 1 else None


def _check_pairs(entries):
    """The renamed names and the aonids of NOT_PAIRED, BY_LINK_NAME, GENERAL_TWINS and TWIN_OWNERS
    are loaded records of their type, a general action also of the edition it stands for, so a typo
    there can't pass as 'no counterpart' or leave a twin's link wrong; a pinned target has no
    record, so a pin outlives no fix. Types not in this load are not checked; BY_LINK_NAME's link
    names are link texts, not record names."""
    loaded = {obj for obj, _ in entries}
    names = {(obj, r["edition"], r["name"].lower()) for (obj, _), r in entries.items()}
    for obj, pairs in RENAMED.items():
        for old, new, _ in pairs if obj in loaded else ():
            assert (obj, "legacy", old) in names, f"{obj}: no legacy record named {old!r}"
            assert (obj, "remastered", new) in names, f"{obj}: no remastered record named {new!r}"
    for obj, aonid in [
        *NOT_PAIRED,
        *GENERAL_TWINS,
        *TWIN_OWNERS,
        *((o, a) for (o, k), v in BY_LINK_NAME.items() for a in (k, *v.values())),
    ]:
        assert obj not in loaded or (obj, aonid) in entries, f"{obj} {aonid}: no record"
    for (obj, _), general in GENERAL_TWINS.items():
        for edition, aonid in general.items() if obj in loaded else ():
            entry = entries.get((obj, aonid))
            assert entry and entry["edition"] == edition, f"{obj} {aonid}: no {edition} record"
    for key in MISSING_TARGETS:
        assert key not in entries, f"{key[0]} {key[1]} is loaded: remove its MISSING_TARGETS pin"


def load_edition_entries(curs, records):
    """Replace the table with one row per record. Several files can hold one aonid (a reprint
    writes every filename it owns); those copies must agree."""
    entries, by_name = {}, {}
    fields = ("name", "edition", "alternate_link")
    for record in records:
        assert "aonid" in record, f"{record['game-obj']} {record['name']}: no aonid"
        key = record["game-obj"], record["aonid"]
        first = entries.setdefault(key, record)
        assert all(first.get(f) == record.get(f) for f in fields), f"{key}: copies differ"
        if key[0] in _RENAMES:
            by_name.setdefault((key[0], _name_key(record)), set()).add(key[1])
    assert entries, "no records to load"
    _check_pairs(entries)
    curs.execute("DELETE FROM edition_entries")
    curs.executemany(
        "INSERT INTO edition_entries (game_obj, aonid, edition, alternate_aonid)"
        " VALUES (?, ?, ?, ?)",
        [(*key, r["edition"], _alternate_aonid(r, entries, by_name)) for key, r in entries.items()],
    )
    return len(entries)
