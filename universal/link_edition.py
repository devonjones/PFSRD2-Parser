"""Links follow the edition of the record they stand in."""

import sys
from contextlib import closing

from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.edition_entries import fetch_edition_entry
from pfsrd2.sql.edition_pairs import (
    BY_LINK_NAME,
    DIFFERENT_RULE,
    GENERAL_TWINS,
    MISSING_TARGETS,
    NOT_PAIRED,
    SUPERSEDED,
    TWIN_OWNERS,
)
from pfsrd2.sql.spells import fetch_spell_entry

_LINK_TYPES = {
    "Actions",
    "Conditions",
    "Domains",
    "Equipment",
    "Feats",
    "MonsterAbilities",
    "Rituals",
    "Skills",
    "Spells",
    "Traits",
    "Weapons",
}
NO_COUNTERPART = "no counterpart"


def link_edition_pass(struct, edition=None):
    """Point every link of _LINK_TYPES at its target's counterpart in the record's edition.

    AoN often links a remastered record's text to legacy pages (heal 148, not 1554), and the
    other way round. Renamed counterparts count too. A link to an item's or subsystem's twin of a
    general action goes to the general one (GENERAL_TWINS), except in a TWIN_OWNERS record, which
    keeps its links to every twin. A link to a page without a record, because a newer printing took
    its place, goes to the record that stands for it (SUPERSEDED). Only the aonid changes. The
    whole tree follows `edition` (default: the record's own), embedded records included.
    Returns (link, reason) for each link that keeps a target of the other edition or one
    with no record: no counterpart, a rule that differs, or a pinned missing target's class
    (pfsrd2/sql/edition_pairs.py).
    """
    edition = edition or struct["edition"]
    links = list(_edition_links(struct))
    if not links:
        return []
    for link in links:
        key = link["game-obj"], link["aonid"]
        link["aonid"] = SUPERSEDED.get(key, link["aonid"])
        general = GENERAL_TWINS.get(key)
        # .get: a record from the corpus has no aonid, and none of those is an owner
        if general and (struct["game-obj"], struct.get("aonid")) not in TWIN_OWNERS:
            link["aonid"] = general[edition]
    with closing(get_db_connection(get_db_path("pfsrd2.db"))) as conn:
        curs = conn.cursor()
        kept = [(link, _follow_edition(curs, link, edition)) for link in links]
    return [(link, reason) for link, reason in kept if reason]


def _edition_links(node):
    if isinstance(node, dict):
        if node.get("type") == "link" and node.get("game-obj") in _LINK_TYPES:
            yield node
        for key, value in node.items():
            if key != "alternate_link":  # names the other edition on purpose
                yield from _edition_links(value)
    elif isinstance(node, list):
        for value in node:
            yield from _edition_links(value)


def _follow_edition(curs, link, edition):
    """Move the link if it has to; the reason it keeps its target, or None."""
    key = game_obj, aonid = link["game-obj"], link["aonid"]
    if game_obj == "Spells":
        entry, loader = fetch_spell_entry(curs, aonid), "pf2_spell_load"
    else:
        entry, loader = fetch_edition_entry(curs, game_obj, aonid), "pf2_edition_entry_load"
    if not entry:
        assert key in MISSING_TARGETS, (
            f"{game_obj} {aonid} ({link['name']}) not in pfsrd2.db: run {loader},"
            " or pin it in edition_pairs.MISSING_TARGETS"
        )
        return MISSING_TARGETS[key]
    if entry["edition"] == edition:
        return None
    if key in BY_LINK_NAME:
        names = BY_LINK_NAME[key]
        name = link["name"].lower()
        assert name in names, f"{game_obj} {aonid}: link name {link['name']!r} not in {names}"
        link["aonid"] = names[name]
        return None
    if key in NOT_PAIRED:
        return DIFFERENT_RULE
    if entry["alternate_aonid"] is None:
        return NO_COUNTERPART
    link["aonid"] = entry["alternate_aonid"]
    return None


def alternate_link_pass(struct):
    """Name the record's counterpart in the other edition (PFSRD2-Parser-9glj.4), for types
    whose pages print none: the pair edition_entries holds (pfsrd2/sql/edition_pairs.py), so
    renames and NOT_PAIRED apply, and a remastered record that folds several has none.

    The table is loaded from pfsrd2-data after a run, so it takes two runs: a record new to
    AoN has no row yet and gets no link, with a warning to run the same script again after
    the load, and so does one whose row names a counterpart but is of the other edition (its
    edition changed since); a row with no counterpart stays silent, whatever its edition. An
    older record gets its link to a new counterpart only on that next run, with no
    warning (PFSRD2-Parser-6qlr)."""
    assert "alternate_link" not in struct, f"{struct['name']}: alternate_link already set"
    row = _entry(struct["game-obj"], struct["aonid"])
    if row is None:
        return _run_again(struct, "not in edition_entries")
    if row["alternate_aonid"] is None:
        return
    if row["edition"] != struct["edition"]:
        return _run_again(struct, f"{row['edition']} in edition_entries")
    other = _entry(struct["game-obj"], row["alternate_aonid"])
    assert (
        other
    ), f"{struct['game-obj']} {struct['aonid']}: alternate {row['alternate_aonid']} has no row"
    struct["alternate_link"] = {
        "type": "alternate_link",
        "game-obj": struct["game-obj"],
        "aonid": other["aonid"],
        "alternate_type": other["edition"],
    }


def _run_again(struct, why):
    sys.stderr.write(
        f"{struct['game-obj']} {struct['aonid']} ({struct['name']}): {why}, no alternate_link;"
        " run this script again after pf2_edition_entry_load\n"
    )


def _entry(game_obj, aonid):
    """The record's edition_entries row, or None."""
    with closing(get_db_connection(get_db_path("pfsrd2.db"))) as conn:
        return fetch_edition_entry(conn.cursor(), game_obj, aonid)
