"""The most recent printing wins (PFSRD2-Parser-0o6y).

AoN marks an older printing with a source note, "There is a more recent version
of this ...", linking the newer page. The newer page is not always the higher
aonid (Vargouille 2477 links 2186), so the books' dates decide, not the ids.
"""

import json
import os
import sys
from datetime import date

from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.sources import fetch_source_by_name
from universal.creatures import create_creature_filename, write_creature
from universal.files import char_replace, makedirs
from universal.link_edition import link_edition_pass

MORE_RECENT = "more recent version"


def parse_and_write(filename, options, fxn_struct, subdir=None, unique=False):
    """Parse a page with fxn_struct(filename, options) and write it unless it is superseded.

    subdir: the output folder, when it is not the game-obj, as when several game-objs share it.
    unique: fail when the file holds the record of another page."""
    basename = os.path.basename(filename)
    if not options.stdout:
        sys.stderr.write(f"{basename}\n")
    struct = fxn_struct(filename, options)
    newer = supersede_pass(struct, filename, lambda path: fxn_struct(path, options))
    if not newer:
        # After every pass of fxn_struct, so links in everything it embeds follow the edition too
        link_edition_pass(struct)
    folder = subdir or struct["game-obj"]
    write_unless_superseded(struct, options, basename, newer, folder, unique=unique)
    return struct


def supersede_pass(struct, filename, fxn_newer_struct):
    """The newer page's link when AoN calls this page an older printing, else None.

    A pair stands only if the link, the dates and the editions agree
    (PFSRD2-Parser-jdit). When both pages cite the same books, in any order,
    neither is a newer printing and AoN's link is the only signal, so no date is
    compared. Otherwise this page's first-cited book must be dated before the
    newer page's. Either way, a remastered page is never superseded by a legacy
    one. fxn_newer_struct(path) returns the newer page's struct, with its sources
    and edition, without running this pass on it.
    """
    newer = more_recent_link(struct["sources"])
    if not newer:
        return None
    other = fxn_newer_struct(newer_page_path(filename, newer))
    if cited_books(struct["sources"]) != cited_books(other["sources"]):
        assert_printed_earlier(struct["sources"][0]["name"], other["sources"][0]["name"])
    assert_edition_agrees(struct["edition"], other["edition"])
    return newer


def cited_books(sources):
    """The books a page cites, as a set: order and repeats carry no date."""
    return {source["name"] for source in sources}


def write_unless_superseded(struct, options, basename, newer, subdir, *, unique=False):
    """Write the page once per source; a superseded page writes nothing.

    A superseded page also removes the files it wrote on earlier runs: nothing
    rewrites them, so they would go stale. A file another page wrote at the
    same path (its game-obj or aonid differs) is the newer page's or an unrelated page's,
    and stays.
    """
    if options.dryrun:
        if options.stdout:
            print(json.dumps(struct, indent=2, sort_keys=True))
        return
    if newer:
        announce_superseded(basename, newer)
    for source in struct["sources"]:
        name = char_replace(source["name"])
        jsondir = os.path.abspath(f"{options.output}/{char_replace(subdir)}/{name}")
        path = create_creature_filename(jsondir, struct)
        if newer:
            _remove_own_output(path, struct)
            continue
        if keep_corpus_record(basename, path):
            continue
        if unique:
            _assert_no_other_output(path, struct)
        write_creature(makedirs(options.output, subdir, name), struct, name)


def keep_corpus_record(basename, path):
    """Whether path holds a record converted from a book, which an AoN page doesn't overwrite.

    A corpus record has no aonid and has a corpus field. It stays until reconcile merges the
    two (pfsrd2-l6kg.1). A record with neither field is nobody's, and stops the parse.
    A kept record is reported on stderr, and listed when the run names a list in
    PFSRD2_CORPUS_KEPT. write_source and write_affliction do not call this yet, so
    sources/, curses/ and diseases/ are unguarded (PFSRD2-Parser-pkvuc).
    """
    if not os.path.exists(path):
        return False
    with open(path) as fp:
        record = json.load(fp)
    if "aonid" in record:
        return False
    assert "corpus" in record, f"{path} has neither an aonid nor a corpus field"
    sys.stderr.write(f"{basename}: kept {path}, a corpus record (pfsrd2-l6kg.1)\n")
    kept = os.environ.get("PFSRD2_CORPUS_KEPT")
    if kept:
        with open(kept, "a") as fp:
            fp.write(f"{basename}\t{path}\n")
    return True


def _is_same_page(record, struct):
    """Whether a record is of struct's page: folders that share an output folder repeat aonids."""
    return all(record.get(key) == struct[key] for key in ("game-obj", "aonid"))


def _remove_own_output(path, struct):
    if not os.path.exists(path):
        return
    with open(path) as fp:
        if not _is_same_page(json.load(fp), struct):
            return
    os.remove(path)
    sys.stderr.write(f"{path}: removed, written by this page before it was superseded\n")


def _assert_no_other_output(path, struct):
    """Fail if path holds another page's record. Each page is parsed by a process of its own,
    so the file is what tells one page of a run about another."""
    if not os.path.exists(path):
        return
    with open(path) as fp:
        other = json.load(fp)
    assert _is_same_page(other, struct), (
        f"{path} holds {other.get('game-obj')} {other.get('aonid')},"
        f" not {struct['game-obj']} {struct['aonid']}; delete it if it is out of date"
    )


def announce_superseded(basename, newer):
    """Say on stderr which page a skipped write defers to."""
    sys.stderr.write(f"{basename}: superseded by {newer['game-obj']} {newer['aonid']}\n")


def newer_page_path(filename, newer):
    """The scraped page a 'more recent version' link names, next to filename's directory."""
    web_dir = os.path.dirname(os.path.dirname(os.path.abspath(filename)))
    obj = newer["game-obj"]
    stem = f"{web_dir}/{obj}/{obj}.aspx.ID_{newer['aonid']}"
    # Pages of a type that was never formatted have no extension; the rest end in .html.
    paths = [p for p in (f"{stem}.html", stem) if os.path.exists(p)]
    assert paths, f"The more recent version {stem}.html was not scraped"
    return paths[0]


def assert_edition_agrees(own_edition, newer_edition):
    """Fail if AoN calls a legacy page the more recent version of a remastered one."""
    assert not (
        own_edition == "remastered" and newer_edition == "legacy"
    ), "AoN calls a legacy page the more recent version of a remastered one"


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
