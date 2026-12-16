"""The most recent printing wins (PFSRD2-Parser-0o6y).

AoN marks an older printing with a source note, "There is a more recent version
of this ...", linking the newer page. The newer page is not always the higher
aonid (Vargouille 2477 links 2186), so the books' dates decide, not the ids.
"""

from datetime import date

from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.sources import fetch_source_by_name

MORE_RECENT = "more recent version"


def more_recent_link(sources):
    """The link a 'more recent version' note points at, or None."""
    links = [s["note"] for s in sources if MORE_RECENT in s.get("note", {}).get("alt", "")]
    targets = {(link["game-obj"], link["aonid"]) for link in links}
    assert len(targets) <= 1, f"More than one more recent version: {sorted(targets)}"
    return links[0] if links else None


def effective_date(curs, source_name):
    """A book's release date, or its errata date when that is later."""
    fetch_source_by_name(curs, source_name)
    row = curs.fetchone()
    assert row and row.get("release_date"), (
        f"No release date for source {source_name!r} in pfsrd2.db: run"
        " bin/pf2_source_load -o <pfsrd2-data> (bin/pf2_run_deps.sh does)"
    )
    dates = [row["release_date"], row.get("errata_date")]
    return max(date.fromisoformat(d) for d in dates if d)


def assert_printed_earlier(own_source, newer_source):
    """Fail unless the book AoN calls older is dated strictly earlier."""
    with get_db_connection(get_db_path("pfsrd2.db")) as conn:
        curs = conn.cursor()
        own = effective_date(curs, own_source)
        newer = effective_date(curs, newer_source)
    assert own < newer, (
        f"{own_source} ({own}) is not older than {newer_source} ({newer}),"
        " but AoN calls the latter the more recent version"
    )
