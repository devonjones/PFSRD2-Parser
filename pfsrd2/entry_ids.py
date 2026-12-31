"""Permanent entry ids for the published records (PFSRD2-Parser-vm96).

Design: 521-architect docs/architecture/entry-ids.md and the bead. The map,
entry_ids.json, holds one row per (type, game-id), where type is the record's
top-level directory. It is the truth; an entry-id in a record is a copy of it.
Parsers never see entry ids: bin/pf2_entry_ids works on the finished tree. The one
exception is the list of deities in family_casters.py that choose_deity leaves out.
"""

import collections
import contextlib
import fcntl
import glob
import json
import os
import uuid

from universal.files import load_game_id_aliases
from universal.universal import walk

MAP_FILE = "entry_ids.json"
ALIAS_FILE = "game_id_aliases.json"
# No game-id, and no stable key to give them one (521-Architect, 2026-12-25).
# blog_images_photos is gitignored, so only a working checkout has it.
NO_ENTRY_IDS = {"blog_images", "blog_images_photos", "license"}
# The production index gave the licence an id before the map existed. A row for it
# needs this one: a minted id would stop the index build (PFSRD2-Parser-c7kw).
LICENSE_ROW = {
    "type": "license",
    "game-id": "license/open_game_license_version_10a.json",
    "entry-id": "0ce762a0-52d1-4adc-b449-ae5398b662ad",
}
# The directory an embedded record's game-obj points to.
LINK_TYPES = {
    "Actions": "actions",
    "ArmorGroups": "armor_groups",
    "MonsterAbilities": "monster_abilities",
    "MonsterFamilies": "monster_families",
    "Traits": "traits",
    "WeaponGroups": "weapon_groups",
}
FIELDS = ("entry-id", "entry_id")

Record = collections.namedtuple("Record", "type path obj")


class EntryIdError(Exception):
    """One or more problems; nothing was written."""

    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("\n".join(self.problems))


def fail_on(problems):
    problems = list(problems)
    if problems:
        raise EntryIdError(problems)


def drop_entry_id(obj):
    """An object_hook for json.load: read a published record as its parser wrote it."""
    for field in FIELDS:
        obj.pop(field, None)
    return obj


def dump(obj):
    """A record as the parsers write it."""
    return json.dumps(obj, indent=2, sort_keys=True)


# --- The tree ---


def record_types(data_dir):
    return sorted(
        d
        for d in os.listdir(data_dir)
        if d not in NO_ENTRY_IDS
        and not d.startswith(".")
        and glob.glob(f"{glob.escape(data_dir)}/{d}/**/*.json", recursive=True)
    )


def read_records(data_dir, types):
    """Every record under the given top-level directories, in path order."""
    records = []
    for type_ in types:
        path = os.path.join(data_dir, type_)
        assert type_ not in NO_ENTRY_IDS and os.path.isdir(path), f"not a record directory: {path}"
        for f in sorted(glob.glob(f"{glob.escape(path)}/**/*.json", recursive=True)):
            with open(f) as fp:
                obj = json.load(fp)
            assert obj.get("game-id"), f"{f} has no game-id"
            records.append(Record(type_, f, obj))
    return records


def by_key(records):
    """{(type, game-id): record}. A reprint is one entry under several paths; the first stands."""
    keys = {}
    for r in records:
        keys.setdefault((r.type, r.obj["game-id"]), r)
    return keys


# --- The map ---


def is_live(row):
    return not row.get("retired") and "merged_into" not in row


def key_of(row):
    return row["type"], row["game-id"]


def dump_map(rows):
    """One row per line, sorted by entry id, so two branches' new rows seldom touch."""
    lines = [json.dumps(r, ensure_ascii=False) for r in sorted(rows, key=lambda r: r["entry-id"])]
    return "[\n" + ",\n".join(lines) + "\n]\n"


def map_problems(rows):
    """What a bad merge or a hand edit can leave behind."""
    problems = []
    for what, values in (
        ("entry id", [r["entry-id"] for r in rows]),
        ("key", [key_of(r) for r in rows]),
    ):
        repeated = [v for v, n in collections.Counter(values).items() if n > 1]
        problems += [f"{what} {v} has more than one row" for v in repeated]
    # The row merged into may be retired: the entry both became is gone.
    ends = {r["entry-id"] for r in rows if "merged_into" not in r}
    problems += [
        f"{r['entry-id']} is merged into {r['merged_into']}, which is no row or a merged one"
        for r in rows
        if "merged_into" in r and r["merged_into"] not in ends
    ]
    problems += [
        f"license row {r['game-id']} has entry id {r['entry-id']}. The only one allowed is"
        f" {LICENSE_ROW}, added by hand; widen this check for a second licence"
        for r in rows
        if r["type"] == "license" and not LICENSE_ROW.items() <= r.items()
    ]
    return problems


def parse_map(text):
    rows = json.loads(text)
    fail_on(map_problems(rows))
    return rows


def read_map(data_dir):
    """The rows, or None where the tree has no map: a scratch directory."""
    path = os.path.join(data_dir, MAP_FILE)
    if not os.path.exists(path):
        return None
    with open(path) as fp:
        return parse_map(fp.read())


@contextlib.contextmanager
def locked(data_dir):
    """One pf2_entry_ids at a time per checkout."""
    fd = os.open(data_dir, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


# --- Aliases: where a changed game-id went ---


def alias_keys(alias):
    """(old key, new key). old_type is there only when the entry changed type."""
    old_type = alias.get("old_type", alias["type"])
    return (old_type, alias["alias"]), (alias["type"], alias["game-id"])


def read_aliases(data_dir):
    aliases = load_game_id_aliases(os.path.join(data_dir, ALIAS_FILE))
    fail_on(f"alias {a['alias']} ({a['name']}) has no type" for a in aliases if "type" not in a)
    return [alias_keys(a) for a in aliases]


def alias_problems(moves, live_keys):
    """Every alias must lead from an unused key to a live record in one step."""
    olds = collections.Counter(old for old, _ in moves)
    problems = [f"alias {old} has more than one row" for old, n in olds.items() if n > 1]
    for old, new in moves:
        if old in live_keys:
            problems.append(f"alias {old} is a live record")
        if new in olds:
            problems.append(f"alias {old} leads to {new}, which is itself an alias")
        elif new not in live_keys:
            problems.append(f"alias {old} leads to {new}, which has no record")
    return problems


# --- Minting ---


def _describe(record):
    obj = record.obj
    book = None if record.type == "sources" else obj["sources"][0]["name"]
    return {"type": record.type, "game-id": obj["game-id"], "name": obj["name"], "book": book}


def _move(rows, moves, records):
    """Rows follow their aliases, keeping their entry ids. A retired row's entry is back."""
    row_at = {key_of(r): r for r in rows}
    for old, new in moves:
        row = row_at.get(old)
        if row is None or "merged_into" in row:
            continue
        row.pop("retired", None)
        target = row_at.get(new)
        if target is None:
            row.update(_describe(records[new]))
            row_at[new] = row
            continue
        for r in rows:  # merges stay one step long
            if r is row or r.get("merged_into") == row["entry-id"]:
                r["merged_into"] = target["entry-id"]


def _retire(rows, records, retire):
    """Retired rows whose record came back are live again; rows named in `retire` stop being live."""
    for row in rows:
        if key_of(row) in records:
            row.pop("retired", None)
    by_id = {r["entry-id"]: r for r in rows}
    for id_ in retire:
        row = by_id.get(id_)
        if row is None or not is_live(row) or key_of(row) in records:
            raise EntryIdError(f"can't retire {id_}: not the live row of a lost record")
        row["retired"] = True


def coverage_problems(rows, records):
    """Live rows and records must match one to one, apart from records with no row."""
    problems = []
    for row in rows:
        if is_live(row) and key_of(row) not in records:
            problems.append(
                f"{row['type']} {row['name']} ({row['game-id']}) has a row but no record:"
                " add an alias for its new game-id, or --retire " + row["entry-id"]
            )
        elif not is_live(row) and key_of(row) in records:
            state = "merged row: settle it in the map" if "merged_into" in row else "retired row"
            problems.append(
                f"{row['type']} {row['name']} ({row['game-id']}) has a record but a {state}"
            )
    return problems


def update_map(rows, records, moves, retire, expect_new):
    """The map for these records: rows moved, retired and minted. `rows` is not changed."""
    rows = [dict(r) for r in rows]
    fail_on(alias_problems(moves, records))
    _move(rows, moves, records)
    _retire(rows, records, retire)
    fail_on(coverage_problems(rows, records))
    known = {key_of(r) for r in rows}
    new = [r for key, r in records.items() if key not in known]
    if len(new) != expect_new:
        listed = [f"  {r.type} {r.obj['name']} ({r.obj['game-id']})" for r in new]
        raise EntryIdError([f"expected {expect_new} new entries, found {len(new)}:"] + listed)
    rows += [{"entry-id": str(uuid.uuid4()), **_describe(r)} for r in new]
    fail_on(map_problems(rows))
    return rows


# --- Stamping ---


def _link(obj, where):
    """(key, field to write) of an object that embeds another record's game-id, else None."""
    if "entry_type" in obj and "game_id" in obj:  # equivalent_link, gear (PFSRD2-Parser-ow0r)
        return (obj["entry_type"], obj["game_id"]), "entry_id"
    if "game-id" not in obj and "game_id" not in obj:
        return None
    # A new kind of link has to be added here, not published without its entry id.
    if "game_id" in obj or obj.get("game-obj") not in LINK_TYPES:
        raise EntryIdError(
            f"{where}: a game-id in an object of unknown type:"
            f" type {obj.get('type')!r}, game-obj {obj.get('game-obj')!r}"
        )
    return (LINK_TYPES[obj["game-obj"]], obj["game-id"]), "entry-id"


def stamp(record, ids):
    """Leave the map's ids, and no others, in the record's object; return the keys it lacks."""
    todo = [((record.type, record.obj["game-id"]), "entry-id", record.obj)]

    def collect(node, _parent):
        drop_entry_id(node)
        if node is not record.obj and (link := _link(node, record.path)):
            todo.append((*link, node))

    walk(record.obj, lambda n: isinstance(n, dict), collect)
    missing = []
    for key, field, obj in todo:
        if key in ids:
            obj[field] = ids[key]
        else:
            missing.append(key)
    return missing


def stamp_all(records, rows):
    """Stamp every record; return (changed records, [(record, key the map lacks)])."""
    ids = {key_of(r): r["entry-id"] for r in rows if is_live(r)}
    changed, missing = [], []
    for record in records:
        before = dump(record.obj)
        missing += [(record, key) for key in stamp(record, ids)]
        if dump(record.obj) != before:
            changed.append(record)
    return changed, missing


def missing_problems(missing):
    return [f"{r.path}: no entry id for {type_} {gid}" for r, (type_, gid) in missing]


def write_records(records):
    for r in records:
        with open(r.path, "w") as fp:
            fp.write(dump(r.obj))


def write_map(data_dir, rows):
    path = os.path.join(data_dir, MAP_FILE)
    with open(path + ".tmp", "w") as fp:
        fp.write(dump_map(rows))
    os.replace(path + ".tmp", path)
