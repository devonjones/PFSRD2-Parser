"""Convert a corpus book's creature stat blocks to creature JSON (pfsrd2-48e).

Each block is rendered as AoN-shaped HTML (corpus_markdown) and run through the
unchanged creature pipeline, so the passes, schema and validation are shared.
The object carries a `corpus` citation in place of an aonid.
"""

import collections
import csv
import glob
import json
import os
import re
import tempfile
import traceback
from types import SimpleNamespace

from pfsrd2.corpus_markdown import statblock_html, statblocks
from pfsrd2.creatures import parse_creature
from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.traits import fetch_trait_by_name_preferring_edition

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


def spell_ranks(data_dir, web_dir):
    """(name, ritual) -> {edition: rank}, from the spells data and AoN ritual pages."""
    ranks = collections.defaultdict(dict)
    for f in glob.glob(os.path.join(data_dir, "spells", "*", "*.json")):
        with open(f) as fp:
            d = json.load(fp)
        ranks[(d["name"].lower(), False)][d["edition"]] = d["spell"]["rank"]
    for f in glob.glob(os.path.join(web_dir, "Rituals", "Rituals.aspx.ID_*")):
        with open(f) as fp:
            h = fp.read().replace("\n", "")
        edition = "legacy" if "Legacy Content" in h else "remastered"
        for m in re.finditer(r'<h1 class="title">(.*?)</h1>', h):
            title = re.sub(r"\s+", " ", re.sub("<[^>]+>", "|", m[1]))
            r = re.search(r"\|([^|]+)\|\s*\|?Ritual (\d+)", title)
            if r:
                ranks[(r[1].strip().lower(), True)][edition] = int(r[2])
    return ranks


def ledger_names(ledger, code, field):
    """Printed name -> (rule id, AoN name), from the book's standing rules on `field`."""
    names = {}
    for rule in ledger["standing_rules"]:
        if rule["book"] == code and rule["field"] == field:
            for printed, aon in rule["printed_to_aon"].items():
                names[printed] = (rule["id"], aon)
    return names


def load_ledger():
    path = os.path.join(os.path.dirname(__file__), "..", "overrides", "corpus_divergences.json")
    with open(path) as fp:
        return json.load(fp)


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def convert_book(code, corpus_dir, data_dir, web_dir, out_dir):
    """Write out_dir/<slug>.json per creature block.

    Returns ([(name, error)], Counter of printed-form rewrites and ledger rules).
    """
    meta = book_meta(code, corpus_dir, data_dir)
    edition = meta["edition"]
    curs = get_db_connection(get_db_path("pfsrd2.db")).cursor()
    ranks = spell_ranks(data_dir, web_dir)
    ledger = load_ledger()
    skills = ledger_names(ledger, code, "statistics.skills[].name")
    traits = ledger_names(ledger, code, "traits[].name")
    counts = collections.Counter()

    def trait_aonid(name):
        row = fetch_trait_by_name_preferring_edition(curs, name, edition)
        return row and json.loads(row["trait"])["aonid"]

    def spell_rank(name, ritual):
        r = ranks.get((name.lower(), ritual), {})
        return r.get(edition) or (next(iter(r.values())) if len(set(r.values())) == 1 else None)

    with open(os.path.join(corpus_dir, code, code + ".md")) as fp:
        md = fp.read()
    os.makedirs(out_dir, exist_ok=True)
    written, failures = set(), []
    options = SimpleNamespace(stdout=True, dryrun=True, skip_schema=False, subtype="creature")
    with tempfile.TemporaryDirectory() as tmp:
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
                            spell_rank,
                            skills,
                            counts,
                            traits,
                        )
                    )
                options.corpus = {"book": code, "page": int(page), "printing": meta["printing"]}
                options.stdout = False
                struct = parse_creature(html, options)
            except (
                Exception
            ) as e:  # noqa: BLE001 - every failure is reported, none is skipped silently
                failures.append((name, "".join(traceback.format_exception_only(e)).strip()))
                continue
            slug = _slug(struct["name"])
            assert slug not in written, f"{code}: two creatures named {struct['name']!r}"
            written.add(slug)
            with open(os.path.join(out_dir, slug + ".json"), "w") as fp:
                json.dump(struct, fp, indent=2, sort_keys=True)
                fp.write("\n")
    return failures, counts
