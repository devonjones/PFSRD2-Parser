import glob
import json
import os

from pfsrd2.entry_ids import drop_entry_id
from pfsrd2.sql.edition_pairs import MISSING_TARGETS


def create_spells_table(curs):
    # Only what an edition pass on spell links needs (PFSRD2-Parser-dzgy).
    sql = """
CREATE TABLE spells (
  aonid INTEGER PRIMARY KEY,
  edition TEXT NOT NULL CHECK (edition IN ('legacy', 'remastered')),
  alternate_aonid INTEGER
)
"""
    curs.execute(sql)


def truncate_spells(curs):
    curs.execute("DELETE FROM spells")


def insert_spell(curs, aonid, edition, alternate_aonid):
    sql = """
INSERT INTO spells
 (aonid, edition, alternate_aonid)
 VALUES
 (?, ?, ?)
"""
    curs.execute(sql, [aonid, edition, alternate_aonid])


def fetch_spell_by_aonid(curs, aonid):
    curs.execute("SELECT * FROM spells WHERE aonid = ?", [aonid])
    return curs.fetchone()


def fetch_spell_entry(curs, aonid):
    """fetch_spell_by_aonid, but a remastered spell's alternate_aonid is the one legacy spell
    that names it, or None if none or several do."""
    spell = fetch_spell_by_aonid(curs, aonid)
    if spell and spell["edition"] == "remastered":
        curs.execute(
            "SELECT aonid FROM spells WHERE edition = 'legacy' AND alternate_aonid = ?", [aonid]
        )
        folded = [row["aonid"] for row in curs.fetchall()]
        spell["alternate_aonid"] = folded[0] if len(folded) == 1 else None
    return spell


def alternates(spell):
    """A record's alternate_link as a list (one is printed bare)."""
    alts = spell.get("alternate_link") or []
    return [alts] if isinstance(alts, dict) else alts


def alternate_keys(record):
    """The (game-obj, aonid) keys a record's alternate_link names."""
    return {(a["game-obj"], a["aonid"]) for a in alternates(record)}


def counterparts(spells, key, edition):
    """The (game-obj, aonid) keys of the record's counterparts in that edition, sorted.

    spells: {(game-obj, aonid): record} of spells and rituals, or of gear items
    (gear.Resolver), where only edition and alternate_link are read. Both directions
    count: the records the record's own alternate_link names, and every record whose
    alternate_link names it (a renamed spell is its alternate too). A counterpart may be a
    ritual (legacy wish). It goes by each record's own edition, not the alternate_type
    label, which is sometimes wrong (Spells 2421 -> 1418, both remastered). The record's
    own link to a record not in spells stops the run.
    """
    found = alternate_keys(spells[key])
    found |= {k for k, s in spells.items() if key in alternate_keys(s)}
    missing = found - spells.keys()
    assert not missing, f"{key}: alternate_link to no record: {sorted(missing)}"
    return sorted(k for k in found - {key} if spells[k]["edition"] == edition)


def spell_row(spell):
    """(aonid, edition, alternate_aonid) for one spell record.

    alternate_aonid is the first Spells alternate of the other edition. A legacy
    wish also has a Rituals alternate; it is not a spell, so it is skipped.
    """
    alts = alternates(spell)
    edition = spell["edition"]
    other = [
        a["aonid"] for a in alts if a["game-obj"] == "Spells" and a["alternate_type"] != edition
    ]
    # A remastered spell may fold several legacy ones (light: 171 and 58), so
    # only a legacy spell must have at most one counterpart.
    assert (
        edition != "legacy" or len(other) <= 1
    ), f"{spell['name']} ({spell['aonid']}): several remastered spells {other}"
    return spell["aonid"], edition, (other[0] if other else None)


def load_spells(curs, spells):
    """Replace the spells table with one row per aonid.

    A reprint writes the newest object to every filename it owns, so one aonid
    can appear in several files: those copies must agree.
    """
    rows = {}
    for spell in spells:
        row = spell_row(spell)
        assert rows.setdefault(row[0], row) == row, f"aonid {row[0]}: {rows[row[0]]} != {row}"
    assert rows, "no spells to load"
    for obj, aonid in MISSING_TARGETS:
        assert (
            obj != "Spells" or aonid not in rows
        ), f"Spells {aonid} is loaded: remove its MISSING_TARGETS pin"
    for aonid, edition, alt in rows.values():
        # The pass follows only legacy -> remastered, so that hop must land.
        assert (
            edition != "legacy" or alt is None or rows.get(alt, (0, ""))[1] == "remastered"
        ), f"legacy spell {aonid}: alternate {alt} is not a loaded remastered spell"
    truncate_spells(curs)
    for row in rows.values():
        insert_spell(curs, *row)
    return len(rows)


def read_spell_files(data_dir):
    path = os.path.join(data_dir, "spells")
    assert os.path.isdir(path), f"JSON Directory doesn't exist: {path}"
    for f in sorted(glob.glob(os.path.join(path, "**", "*.json"), recursive=True)):
        with open(f) as fp:
            yield json.load(fp, object_hook=drop_entry_id)
