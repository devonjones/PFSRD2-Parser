import glob
import json
import os
import re
import unicodedata

from universal.utils import normalize_dashes


def char_replace(instr):
    """A record's file or directory name. Every writer uses it, the corpus one
    too (PFSRD2-Parser-569z). A dash becomes "-" so a range keeps its break: "Subtier 1–2" is subtier_1-2, never 12.
    pfsrd2-automation's book_dir mirrors this for folder names: change both."""
    instr = normalize_dashes(instr)
    for char in {
        "(",
        ")",
        "[",
        "]",
        ",",
        "/",
        "'",
        "\u2018",
        "\u2019",
        ":",
        ";",
        "&",
        ".",
        "#",
        "!",
        "?",
    }:
        instr = instr.replace(char, "")
    instr = instr.strip()
    instr = instr.replace(" ", "_")
    instr = instr.lower()
    instr = "".join(
        c for c in unicodedata.normalize("NFD", instr) if unicodedata.category(c) != "Mn"
    )
    instr = re.sub(r"[^a-z0-9_\-]", "", instr)
    return instr


def sibling_page(filename, kind, aonid, suffix=".html"):
    """The path of another AoN page, found from one page's own path."""
    return os.path.join(os.path.dirname(filename), "..", kind, f"{kind}.aspx.ID_{aonid}{suffix}")


def makedirs(output, game_obj, source=None):
    if not source:
        game_obj_dir = os.path.abspath(output + "/" + char_replace(game_obj))
    else:
        game_obj_dir = os.path.abspath(
            output + "/" + char_replace(game_obj) + "/" + char_replace(source)
        )
    if not os.path.exists(game_obj_dir):
        os.makedirs(game_obj_dir)
    return game_obj_dir


def disambiguated_filename(jsondir, struct, label):
    """Path for an entry, disambiguated by aonid when two share a name.

    A book can publish two different entries under one name — Pathfinder #184
    has two "Glyph of Warding" hazards, and AoN lists 19 GM Core curses twice
    under separate aonids. Writing both to the same path silently loses one
    and leaves the second aonid resolving to nothing, so once a name collides
    EVERY entry sharing it takes its aonid, however many there are and in
    whatever order they are parsed.

    A collision is only a collision when the two entries are actually
    different. game-id is md5("source: page: name"), so two entries sharing
    one are the same publication listed twice — AoN does this for 19 GM Core
    curses — and the later write simply wins. game-id is meant to be unique,
    so keeping both would break the key consumers index on.

    Only ids are compared against what is already on disk. Comparing bodies
    would make any parser change fail the next run against its own stale
    output, and CLAUDE.md guarantees the data directory need not be cleared
    between runs.
    """
    stem = os.path.abspath(jsondir + "/" + char_replace(struct["name"]))
    base = stem + ".json"
    suffixed = f"{stem}_{struct['aonid']}.json"
    if not os.path.exists(base):
        # A sibling already claimed a suffix, so this name is known to collide.
        # _[0-9]* not _*: char_replace turns spaces into underscores, so a
        # bare _* also matches unrelated longer names ("glyph_of_warding" would
        # match "glyph_of_warding_trap"). 51 such pairs exist under monsters/.
        return suffixed if glob.glob(f"{stem}_[0-9]*.json") else base

    with open(base) as fp:
        try:
            existing = json.load(fp)
        except json.JSONDecodeError as e:
            raise ValueError(f"Existing {label} file {base} is not readable JSON") from e
    assert "aonid" in existing, f"Existing {label} file {base} has no aonid"
    if existing["aonid"] == struct["aonid"]:
        return base
    if existing.get("game-id") and existing["game-id"] == struct.get("game-id"):
        # Same source, page and name: one entry AoN lists twice. Take the
        # later one rather than shipping two documents under one game-id.
        return base
    # Move the squatter aside under its own aonid, then take a suffix too.
    moved = f"{stem}_{existing['aonid']}.json"
    if os.path.exists(moved):
        with open(moved) as fp:
            assert "aonid" in json.load(
                fp
            ), f"{base} would move onto {moved}, a corpus record (pfsrd2-l6kg.1)"
    os.rename(base, moved)
    return suffixed


def duplicate_game_ids(paths):
    """({game-id: identities} shared by more than one object, [paths with no game-id]).

    An object is its aonid, or its corpus citation, or, with neither, its path:
    a hand-made record (traits/custom) can have neither, and two such files
    under one game-id are still two objects. A reprint writes one object
    under two file names, which is designed and not a duplicate; two objects
    sharing a game-id is a parser bug (PFSRD2-Parser-odnx). After a full run
    a file with no game-id was not regenerated: a page that no longer exists.
    """
    seen, missing = {}, []
    for path in paths:
        with open(path) as fp:
            obj = json.load(fp)
        if "game-id" not in obj:
            missing.append(path)
            continue
        identity = obj.get("aonid") or (
            json.dumps(obj["corpus"], sort_keys=True) if "corpus" in obj else path
        )
        seen.setdefault(obj["game-id"], set()).add(identity)
    return {gid: ids for gid, ids in seen.items() if len(ids) > 1}, missing


def game_ids(paths):
    """The top-level game-ids of the JSON files at `paths`."""
    ids = set()
    for path in paths:
        with open(path) as fp:
            gid = json.load(fp).get("game-id")
        if gid:
            ids.add(gid)
    return ids


def vanished_game_ids(before, after, aliases):
    """Ids published before a run, gone after it, with no alias saying where they went.

    A game-id is stored by consumers (lets-roll, EB, pfsrd2-api), so one may
    only change if game_id_aliases.json records old -> new ("aon_id_changed").
    """
    return sorted(set(before) - set(after) - {a["alias"] for a in aliases})


def load_game_id_aliases(path):
    """The alias list at `path`; [] if the file doesn't exist yet."""
    if not os.path.exists(path):
        return []
    with open(path) as fp:
        return json.load(fp)
