"""Links follow the edition of the record they stand in."""

from contextlib import closing

from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.edition_entries import fetch_edition_entry
from pfsrd2.sql.spells import fetch_spell_entry

_LINK_TYPES = {"Conditions", "Domains", "Rituals", "Skills", "Spells", "Weapons"}


def link_edition_pass(struct, edition=None):
    """Point every link of _LINK_TYPES at its target's counterpart in the record's edition.

    AoN often links a remastered record's text to legacy pages (heal 148, not 1554), and the
    other way round. Renamed counterparts count too. Only the aonid changes. The whole tree
    follows `edition` (default: the record's own), embedded records included.
    Returns the links of the other edition that have no single counterpart; they keep
    their target.
    """
    edition = edition or struct["edition"]
    links = list(_edition_links(struct))
    if not links:
        return []
    with closing(get_db_connection(get_db_path("pfsrd2.db"))) as conn:
        curs = conn.cursor()
        return [link for link in links if not _follow_edition(curs, link, edition)]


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
    """Move the link if it has to; False if it should move and can't."""
    game_obj, aonid = link["game-obj"], link["aonid"]
    if game_obj == "Spells":
        entry, loader = fetch_spell_entry(curs, aonid), "pf2_spell_load"
    else:
        entry, loader = fetch_edition_entry(curs, game_obj, aonid), "pf2_edition_entry_load"
    assert entry, f"{game_obj} {aonid} ({link['name']}) not in pfsrd2.db: run {loader}"
    if entry["edition"] == edition:
        return True
    if entry["alternate_aonid"] is None:
        return False
    link["aonid"] = entry["alternate_aonid"]
    return True
