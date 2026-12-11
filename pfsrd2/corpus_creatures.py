"""Convert a corpus book's creature stat blocks to creature JSON (pfsrd2-48e).

Each block is rendered as AoN-shaped HTML (corpus_markdown) and run through the
unchanged creature pipeline, so the passes, schema and validation are shared.
The object carries a `corpus` citation in place of an aonid.
"""

import collections
import contextlib
import csv
import json
import os
import re
import tempfile
import traceback
from types import SimpleNamespace

from pfsrd2.corpus_markdown import HEAD, join_wrapped, statblock_html, statblocks, titlecase
from pfsrd2.creatures import parse_creature
from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.traits import fetch_trait_by_name_preferring_edition
from universal.universal import game_id_pass

_CREATURE = re.compile(r".+ CREATURE [–-]?\d+$")


def book_meta(code, corpus_dir, data_dir):
    """The book's AoN source and printing, from the corpus printings.tsv."""
    with open(os.path.join(corpus_dir, "printings.tsv")) as fp:
        (row,) = [r for r in csv.DictReader(fp, delimiter="\t") if r["code"] == code]
    assert row["aon_source"] != "not on AoN", f"{code}: no AoN source to cite"
    with open(os.path.join(data_dir, "sources", row["aon_source"] + ".json")) as fp:
        source = json.load(fp)
    return {
        "source": source["name"],
        "source_aonid": source["aonid"],
        "edition": row["book_edition"],
        "printing": row["printing"],
    }


def ledger_names(ledger, code, field):
    """Printed name -> (rule id, AoN name), from the book's standing rules on `field`."""
    names = {}
    for rule in ledger["standing_rules"]:
        if rule["book"] == code and rule["field"] == field:
            for printed, aon in rule["printed_to_aon"].items():
                names[printed] = (rule["id"], aon)
    return names


def ledger_unlinked_skills(ledger, code):
    """Printed skill name with no PF2 skill -> ledger entry id (per-entry, as printed)."""
    return {
        e["printed"]: e["id"]
        for e in ledger["entries"]
        if e["book"] == code and e["field"] == "statistics.skills[].name" and e["aon"] is None
    }


def ledger_identity_aliases(ledger, code):
    """Creature -> {"name"|"page": AoN value, "ids": [entry ids]}, for game-id only."""
    aliases = {}
    for e in ledger["entries"]:
        if e["book"] == code and e["field"] in ("identity.name", "identity.page"):
            alias = aliases.setdefault(e["creature"], {"ids": []})
            alias[e["field"].split(".")[1]] = e["aon"]
            alias["ids"].append(e["id"])
    return aliases


# Standing identity rules: AoN's names use the straight apostrophe (36 of 37
# names) and drop a block title's parenthetical ("Yamah (Spelldrinker
# Azata)" -> "Yamah", every parenthetical title in wave 0). One-offs are
# ledger aliases instead.
_IDENTITY_RULES = [
    ("identity-straight-apostrophe", "’", "'"),
    ("identity-drop-parenthetical", r"\s*\([^)]*\)", ""),
]


def identity_name(name, counts):
    for rule, pattern, repl in _IDENTITY_RULES:
        new = re.sub(pattern, repl, name)
        if new != name:
            counts[rule] += 1
            name = new
    return name


def identity_pass(struct, aliases, counts):
    """game-id from the creature's AoN identity, not its printed name/page.

    The record keeps its printed name and page; only the id follows the
    identity (standing rules, then any ledger alias), so a corpus record and
    the AoN record of a creature share it.
    """
    alias = aliases.get(struct["name"], {})
    source = dict(struct["sources"][0])
    if "page" in alias:
        source["page"] = int(alias["page"])
    name = alias.get("name") or identity_name(struct["name"], counts)
    probe = {"name": name, "sources": [source]}
    game_id_pass(probe)
    struct["game-id"] = probe["game-id"]
    for entry in alias.get("ids", []):
        counts[entry] += 1


def corpus_game_ids(code, corpus_dir, data_dir, ledger):
    """[(name, page, game-id)] per creature block, as convert_book ids it.

    Header-only: no parse, so it is cheap enough to rerun as a gate.
    """
    source = book_meta(code, corpus_dir, data_dir)["source"]
    aliases = ledger_identity_aliases(ledger, code)
    with open(os.path.join(corpus_dir, code, code + ".md")) as fp:
        md = fp.read()
    out = []
    for body, page in statblocks(md):
        head = HEAD.match(join_wrapped([line for line in body.split("\n") if line.strip()])[0])
        if not head:
            continue
        struct = {"name": titlecase(head[1]), "sources": [{"name": source, "page": int(page)}]}
        identity_pass(struct, aliases, collections.Counter())
        out.append((struct["name"], page, struct["game-id"]))
    return out


def load_ledger():
    path = os.path.join(os.path.dirname(__file__), "..", "overrides", "corpus_divergences.json")
    with open(path) as fp:
        return json.load(fp)


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def convert_book(code, corpus_dir, data_dir, out_dir):
    """Write out_dir/<slug>.json per creature block.

    Returns ([(name, error)], Counter of printed-form rewrites and ledger rules).
    """
    meta = book_meta(code, corpus_dir, data_dir)
    edition = meta["edition"]
    db = contextlib.closing(get_db_connection(get_db_path("pfsrd2.db")))
    curs = db.thing.cursor()
    ledger = load_ledger()
    skills = ledger_names(ledger, code, "statistics.skills[].name")
    traits = ledger_names(ledger, code, "traits[].name")
    unlinked = ledger_unlinked_skills(ledger, code)
    aliases = ledger_identity_aliases(ledger, code)
    counts = collections.Counter()

    def trait_aonid(name):
        row = fetch_trait_by_name_preferring_edition(curs, name, edition)
        return row and json.loads(row["trait"])["aonid"]

    with open(os.path.join(corpus_dir, code, code + ".md")) as fp:
        md = fp.read()
    os.makedirs(out_dir, exist_ok=True)
    written, failures = set(), []
    options = SimpleNamespace(stdout=False, dryrun=True, skip_schema=False, subtype="creature")
    with db, tempfile.TemporaryDirectory() as tmp:
        for k, (body, page) in enumerate(statblocks(md)):
            head = body.split("\n", 1)[0]
            if not _CREATURE.match(head):
                continue
            name = head.rsplit(" CREATURE", 1)[0].strip()
            # aon_pass wants AoN's file name; the ID is a placeholder it drops.
            html = os.path.join(tmp, f"Monsters.aspx.ID_{k}.html")
            try:
                with open(html, "w") as fp:
                    fp.write(
                        statblock_html(
                            body,
                            meta["source"],
                            meta["source_aonid"],
                            page,
                            edition,
                            trait_aonid,
                            skills,
                            counts,
                            traits,
                            unlinked,
                        )
                    )
                options.corpus = {"book": code, "page": int(page), "printing": meta["printing"]}
                struct = parse_creature(html, options)
                identity_pass(struct, aliases, counts)
            except (
                Exception
            ) as e:  # noqa: BLE001 - every failure is reported, none is skipped silently
                failures.append((name, "".join(traceback.format_exception(e)).strip()))
                continue
            slug = _slug(struct["name"])
            assert slug not in written, f"{code}: two creatures named {struct['name']!r}"
            written.add(slug)
            with open(os.path.join(out_dir, slug + ".json"), "w") as fp:
                json.dump(struct, fp, indent=2, sort_keys=True)
                fp.write("\n")
    return failures, counts
