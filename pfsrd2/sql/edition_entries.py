"""The edition and other-edition counterpart of records that links name. Spells have a table of
their own (pfsrd2/sql/spells.py)."""

from pfsrd2.sql.spells import alternates

EDITION_FOLDERS = ("conditions", "domains", "rituals", "skills", "weapons")
# Conditions carry no alternate_link. They pair by name, and this one was renamed.
_RENAMED_CONDITIONS = {"flat-footed": "off-guard"}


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


def _condition_key(record):
    name = record["name"].lower()
    return _RENAMED_CONDITIONS.get(name, name)


def _named_alternates(record, entries):
    """The aonids the record's own alternate_link names, of its own type."""
    named = {a["aonid"] for a in alternates(record) if a["game-obj"] == record["game-obj"]}
    missing = {a for a in named if (record["game-obj"], a) not in entries}
    # A reprint can replace the only legacy record there was (Hand Cannon 193, now 523)
    assert (
        record["edition"] == "remastered" or not missing
    ), f"{record['name']} ({record['aonid']}): alternate_link to no record: {sorted(missing)}"
    return named - missing


def _alternate_aonid(record, entries, conditions):
    """The one counterpart in the other edition; None if there is none or more than one."""
    game_obj = record["game-obj"]
    if game_obj == "Conditions":
        named = conditions[_condition_key(record)]
    else:
        named = _named_alternates(record, entries)
    found = [a for a in named if entries[game_obj, a]["edition"] != record["edition"]]
    return found[0] if len(found) == 1 else None


def load_edition_entries(curs, records):
    """Replace the table with one row per record. Several files can hold one aonid (a reprint
    writes every filename it owns); those copies must agree."""
    entries, conditions = {}, {}
    fields = ("name", "edition", "alternate_link")
    for record in records:
        key = record["game-obj"], record["aonid"]
        first = entries.setdefault(key, record)
        assert all(first.get(f) == record.get(f) for f in fields), f"{key}: copies differ"
        if key[0] == "Conditions":
            conditions.setdefault(_condition_key(record), set()).add(key[1])
    assert entries, "no records to load"
    curs.execute("DELETE FROM edition_entries")
    curs.executemany(
        "INSERT INTO edition_entries (game_obj, aonid, edition, alternate_aonid)"
        " VALUES (?, ?, ?, ?)",
        [
            (*key, r["edition"], _alternate_aonid(r, entries, conditions))
            for key, r in entries.items()
        ],
    )
    return len(entries)
