"""Convert a corpus book's creature and hazard stat blocks to JSON (pfsrd2-48e, -2cm).

Each block is rendered as AoN-shaped HTML (corpus_markdown) and run through the
unchanged AoN parser for its kind (parse_creature, parse_hazard), so the passes,
schema and validation are shared. The object carries a `corpus` citation in
place of an aonid.
"""

import collections
import contextlib
import csv
import hashlib
import json
import os
import re
import sys
import tempfile
import traceback
from types import SimpleNamespace

from pfsrd2.corpus_markdown import (
    HEAD,
    copyright_entries,
    entry_headings,
    statblock_html,
    statblocks,
    subtiers,
    titlecase,
)
from pfsrd2.creatures import parse_creature
from pfsrd2.entry_ids import dump
from pfsrd2.hazard import parse_hazard
from pfsrd2.license import ogl_source_license
from pfsrd2.schema import validate_against_schema
from pfsrd2.source import game_id_pass_source
from pfsrd2.sql import get_db_connection, get_db_path
from pfsrd2.sql.traits import fetch_trait_page
from pfsrd2.templated_references import (
    REF_LINE,
    Index,
    assert_bases_used,
    base_line,
    build_reference,
    candidates,
    find_base,
    is_reference_block,
    ledger_reference_bases,
    load_index,
    load_records,
    parse_citations,
    parse_reference_block,
    plural_stems,
    printed_name,
    reference_lines,
    rule_base,
    split_cite_line,
)
from universal.files import char_replace, load_game_id_aliases
from universal.universal import game_id_pass, parse_number, register_source_name
from universal.utils import normalize_dashes

NOT_ON_AON = ("not on AoN", "not in pfsrd2-data sources")


def book_meta(code, corpus_dir, data_dir):
    """The book's source and printing, from the corpus printings.tsv.

    A book on AoN cites its AoN source record. A book not on AoN gets `record`,
    a source record built from the book (corpus_source), and `license_sections`,
    its printed section 15 entries for license_pass; its source link carries no
    aonid ("Sources.aspx?ID=" leaves game-obj only).
    """
    with open(os.path.join(corpus_dir, "printings.tsv")) as fp:
        (row,) = [r for r in csv.DictReader(fp, delimiter="\t") if r["code"] == code]
    if row["aon_source"] in NOT_ON_AON:
        record, sections = corpus_source(code, corpus_dir, row)
        return {
            "source": record["name"],
            "source_aonid": "",
            "edition": record["edition"],
            "printing": row["printing"],
            "slug": char_replace(record["name"]),
            "record": record,
            "license_sections": sections,
            # its record is OGL from its printed section 15 (corpus_source)
            "orc": False,
        }
    with open(os.path.join(data_dir, "sources", row["aon_source"] + ".json")) as fp:
        source = json.load(fp)
    return {
        "source": source["name"],
        "source_aonid": source["aonid"],
        "edition": row["book_edition"],
        "printing": row["printing"],
        "slug": row["aon_source"],
        "record": None,
        "license_sections": None,
        # Devon 2026-12-24 (qnmf), a narrow exception to e7b1: the printing's
        # own license wins when AoN carries a remastered printing as its legacy
        # record (Dark Archive Remastered prints the ORC; AoN's Dark Archive is
        # OGL).
        "orc": (row["book_edition"], row["aon_edition"]) == ("remastered", "legacy") or None,
    }


_ORC_NOTICE = re.compile(r"^#+ ORC Notice$", re.M)


def license_decisions():
    """overrides/corpus_licenses.json: books licensed ORC by a recorded decision (z66b)."""
    path = os.path.join(os.path.dirname(__file__), "..", "overrides", "corpus_licenses.json")
    with open(path) as fp:
        decisions = json.load(fp)
    for code, d in decisions.items():
        assert d.get("license") == "ORC" and all(
            d.get(k) for k in ("decided_by", "date", "evidence")
        ), f"{code}: corpus_licenses.json needs license ORC, decided_by, date and evidence"
    return decisions


def printed_orc(code, md, orc):
    """book_meta's orc, once the book prints the ORC Notice (qnmf) or a
    recorded decision licenses it ORC (z66b)."""
    if code in license_decisions():
        assert orc, (
            f"{code}: a license decision for a book that is not"
            " a remastered printing of a legacy AoN book"
        )
    elif orc:
        assert _ORC_NOTICE.search(md), (
            f"{code}: a remastered printing of a legacy AoN book, but its PDF prints no"
            " license (no ORC Notice heading): its license needs a decision, not a code fix"
        )
    return orc


def corpus_source(code, corpus_dir, row):
    """(source record, [section 15 entry]) for a book not on AoN.

    The title and the license entry are the book's own, from its printed
    section 15 (every entry after the OGL and SRD ones, as AoN's license
    sections carry the Core Rulebook line); date and edition are printings.tsv's.
    """
    assert row["release_date"], f"{code}: no release_date in printings.tsv"
    assert row["book_edition"] == "legacy", (
        f"{code}: built from its OGL section 15, but printings.tsv edition is"
        f" {row['book_edition']!r}"
    )
    with open(os.path.join(corpus_dir, code, code + ".md")) as fp:
        md = fp.read()
    # book_meta licenses its pages OGL (orc=False): an ORC book must not get here
    assert not _ORC_NOTICE.search(md), f"{code}: a book not on AoN that prints the ORC Notice"
    entries = copyright_entries(md, code)
    titles = [title for title, _ in entries]
    assert len(titles) > 2 and titles[0].startswith("Open Game License"), (code, titles)
    assert titles[1] == "System Reference Document", (code, titles)
    record = {
        "name": titles[-1],
        "type": "source",
        "game-obj": "Sources",
        "corpus": {"book": code, "printing": row["printing"]},
        "edition": "legacy",
        "release_date": row["release_date"],
        "schema_version": 1.1,
    }
    sections = [
        {"name": record["name"], "type": "section", "text": "<br/>".join(t for _, t in entries[2:])}
    ]
    game_id_pass_source(record)
    register_source_name(record["name"])
    record["license"] = ogl_source_license(record, sections)
    validate_against_schema(record, "source.schema.json")
    return record, sections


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


def ledger_creature_skill_names(ledger, code):
    """Creature -> {printed skill: (entry id, AoN skill)}: a misprint the ledger
    maps for that one creature, so the misprint is accepted nowhere else."""
    names = collections.defaultdict(dict)
    for e in ledger["entries"]:
        if e["book"] == code and e["field"] == "statistics.skills[].name" and e["aon"]:
            names[e["creature"]][e["printed"]] = (e["id"], e["aon"])
    return names


def ledger_misprints(ledger, code):
    """Creature -> [(entry id, printed line, line to read)]: a misprint, or cantrips
    with no rank, ruled on for that one creature and line and accepted nowhere else."""
    lines = collections.defaultdict(list)
    for e in ledger["entries"]:
        if e["book"] == code and e["field"] == "statblock.line":
            # else a line the book has fixed would still match, and be corrected twice
            assert not e["read_as"].startswith(e["printed"]), e["id"]
            lines[e["creature"]].append((e["id"], e["printed"], e["read_as"]))
    return lines


def _correct_misprints(body, misprints, counts):
    """The block with each ruled line corrected. `printed` is the line's opening,
    up to the misprint at least; one that is no longer there fails the block."""
    lines = body.split("\n")
    for entry, printed, read_as in misprints:
        found = [k for k, line in enumerate(lines) if line.startswith(printed)]
        assert len(found) == 1, f"{entry}: {len(found)} lines open {printed!r}"
        lines[found[0]] = read_as + lines[found[0]][len(printed) :]
        counts[entry] += 1
    return "\n".join(lines)


def ledger_unlinked_traits(ledger, code):
    """Printed trait with no PF2 trait -> ledger entry id (per-entry, as printed)."""
    return {
        e["printed"]: e["id"]
        for e in ledger["entries"]
        if e["book"] == code and e["field"] == "traits[].name" and e["aon"] is None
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
# Azata)" -> "Yamah", every parenthetical title in wave 0), except the
# subtier or encounter convert_book folds in. One-offs are ledger aliases instead.
_IDENTITY_RULES = [
    ("identity-straight-apostrophe", "’", "'"),
    ("identity-drop-parenthetical", r"\s*\((?!Subtier |Encounter )[^)]*\)", ""),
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


def block_probe(name, page, label, source, *, names, aliases):
    """A block's header-only record, as convert_book ids it: the printed name
    through the ledger's corpus names, its subtier label, then identity_pass.
    corpus_game_ids uses it too, so the alias gate ids a block exactly as the
    converter does (pfsrd2-ejt4)."""
    suffix = f" ({label})" if label else ""
    probe = {
        "name": corpus_name(titlecase(name), names) + suffix,
        "sources": [{"page": int(page), "name": source}],
    }
    identity_pass(probe, aliases, collections.Counter())
    return probe


def corpus_game_ids(code, corpus_dir, data_dir, ledger, records=None):
    """[(name, page, level, game-id, twin)] per creature block convert_book
    would id: not a reference block, a subtier block with no label, nor a
    printing the ledger passes over. twin is _present_twin's answer, as
    convert_book gets it: the AoN record the block prints, a str when the
    match fails, else None.

    Header-only: no parse, so it is cheap enough to rerun as a gate.
    `records`: pfsrd2-data's creature records, loaded from data_dir if None.
    """
    source = book_meta(code, corpus_dir, data_dir)["source"]
    if records is None:
        records = KINDS["CREATURE"].index(data_dir).all
    by_id, present = twin_index(_not_own_output(records, code))
    aliases = ledger_identity_aliases(ledger, code)
    names = ledger_corpus_names(ledger, code)
    with open(os.path.join(corpus_dir, code, code + ".md")) as fp:
        md = fp.read()
    blocks = statblocks(md)
    headings = entry_headings(md)
    folds = block_labels(md, blocks, "CREATURE", ledger, code)
    walk, stale = ruled_blocks(blocks, "CREATURE", ledger, code)
    assert not stale, stale
    out = []
    for k, _, head, ref in walk:
        if ref:
            continue
        page = blocks[k][1]
        label = folds.get(k, "")
        if label is None:
            continue
        probe = block_probe(head[1].strip(), page, label, source, names=names, aliases=aliases)
        key = _block_key(source, page, probe["name"])
        level = KINDS["CREATURE"].level
        twin = _present_twin(by_id, present, key, probe, headings[k], level, head)
        out.append((probe["name"], page, parse_number(head[3]), probe["game-id"], twin))
    return out


def load_ledger():
    path = os.path.join(os.path.dirname(__file__), "..", "overrides", "corpus_divergences.json")
    with open(path) as fp:
        return json.load(fp)


# An encounter count printed in a header ("ICY RATS (2)", "ORC BRUTES (2 OR 4)")
# is encounter data, not part of the creature's name.
_COUNT = re.compile(r"\s*\(\d+(?:(?:,|,? or) \d+)*\)$", re.I)


def ledger_corpus_names(ledger, code):
    """Printed name (count stripped) -> the creature's name, for a corpus-only
    record whose header is plural ("Mangy Wolves" -> "Mangy Wolf")."""
    return {
        e["printed"]: e["name"]
        for e in ledger["entries"]
        if e["book"] == code and e["field"] == "corpus.name"
    }


def ledger_printings(ledger, code):
    """Name -> its corpus.printing entry: the book's printings of the creature
    differ, and `page` is the one to use. `printings` pins the level and text of
    each ({page: _digest}), so a ruling holds only for what it saw. A page may
    list two digests while the corpus moves from one conversion to the next."""
    return {
        e["creature"]: e
        for e in ledger["entries"]
        if e["book"] == code and e["field"] == "corpus.printing"
    }


def ledger_encounters(ledger, code):
    """(name, page) -> the encounter that tells one creature from another the
    book prints under the same name, level and subtier (PZOPFQ0009 Prefect)."""
    return {
        (e["creature"], e["page"]): e["encounter"]
        for e in ledger["entries"]
        if e["book"] == code and e["field"] == "corpus.encounter"
    }


def corpus_name(printed, names):
    name = _COUNT.sub("", printed)
    return names.get(name, name)


# A reference block line that only restates initiative or Perception; any
# other line is a printed alteration of the base.
_RESTATED = re.compile(r"\*\*(Initiative|Perception)\b")
# "+5 (+7 while not distracted)": a value that holds only in this encounter
_SITUATIONAL = re.compile(r"\([+-]\d+ (?:while|when|if|against|vs\.?)\b", re.I)
_ADJUST_STEP = {"elite": 1, "weak": -1}


def _adjusted_level(level, kinds):
    # elite on level -1 or 0, and weak on level 1, move two levels
    for kind in kinds:
        if (kind, level) in (("elite", -1), ("elite", 0), ("weak", 1)):
            level += 2 * _ADJUST_STEP[kind]
        else:
            level += _ADJUST_STEP[kind]
    return level


def reference_class(lines, ref):
    """plain | adjustment | delta, for a reference block and its 5y3 record."""
    if any(not _RESTATED.match(line) for line in lines[2:]):
        return "delta"
    return "adjustment" if ref["adjustments"] else "plain"


def _level(rec):
    return rec["stat_block"]["creature_type"]["level"]


def _perception(rec):
    return rec["stat_block"]["senses"]["perception"]["value"]


# "**Perception** +10" or "**Initiative** Perception +10" (initiative rolled
# with Perception); initiative by any other skill is not a Perception value
_PRINTED_PERCEPTION = re.compile(r"\*\*(?:Initiative:?\*\* )?Perception:?(?:\*\*)? ([+-]\d+)")


def _printed_perception(lines):
    for line in lines[2:]:
        m = _PRINTED_PERCEPTION.match(line)
        if m:
            return int(m[1])
    return None


def base_mismatch(lines, ref, by_id):
    """Why this block needs review ("" if level/Perception agree with the
    base after elite/weak; a template is never cross-checked)."""
    kinds = [a["kind"] for a in ref["adjustments"]]
    if "template" in kinds:
        return "template adjustment: not cross-checked"
    base = by_id[ref["base"]["game-id"]]
    step = sum(_ADJUST_STEP[k] for k in kinds)
    level = ref["printed"]["level"]
    diffs = []
    expected = _adjusted_level(_level(base), kinds)
    if level != expected:
        diffs.append(f"level {level} vs {expected} (base {_level(base)})")
    perception = _printed_perception(lines)
    if perception is not None and perception != _perception(base) + 2 * step:
        diffs.append(f"Perception {perception:+d} vs base {_perception(base):+d}")
    if diffs and any(_SITUATIONAL.search(line) for line in lines[2:]):
        diffs.insert(0, "situational: encounter state")
    return "; ".join(diffs)


def _review(code, page, name, kind, reason, base="", adjustments="", printed=""):
    return {
        "book": code,
        "page": page,
        "name": name,
        "class": kind,
        "base": base,
        "adjustments": adjustments,
        "reason": reason,
        "printed": printed,
    }


def reference_row(code, page, lines, ref, by_id, counts):
    """The review row for one reference block, or None when it resolves.

    A reference block never becomes a creature here: plain and adjustment
    blocks point at their base; a delta block goes to review with every
    printed line (computing the variant is pfsrd2-rb0).
    """
    kind = reference_class(lines, ref)
    counts[f"reference-{kind}"] += 1
    adjustments = ", ".join(a["name"] for a in ref["adjustments"])
    if "game-id" not in ref["base"]:
        counts["reference-base-unresolved"] += 1
        reason = f"base unresolved: {lines[1]}"
    elif kind == "delta":
        reason = "printed alteration of the base"
    else:
        reason = base_mismatch(lines, ref, by_id)
        if not reason:
            return None
    return _review(
        code,
        page,
        ref["name"],
        kind,
        reason,
        ref["base"].get("game-id", ""),
        adjustments,
        " / ".join(lines[2:]),
    )


def _reference_ctx(meta, code, name, page, k, seen):
    key = (page, name)
    seen[key] = seen.get(key, 0) + 1
    return {
        "name": name,
        "book": code,
        "source": meta["source"],
        "edition": meta["edition"],
        "printing": meta["printing"],
        "page": int(page),
        "occurrence": seen[key],
        "location": f"statblock {k}",
    }


def _in_book_base(ref, raw, book_recs, names):
    """Resolve a self-cited reference ("Page 43") to this book's own full
    block of that name, when pfsrd2-data does not have it yet."""
    if "game-id" in ref["base"] or not any(label is None for label, _ in raw["citations"]):
        return
    want = corpus_name(titlecase(raw["descriptor"] or raw["name"]), names).lower()
    found = list({r["game-id"]: r for r in book_recs if r["name"].lower() == want}.values())
    if len(found) == 1:
        ref["base"] = {"name": found[0]["name"], "game-id": found[0]["game-id"]}
        # the whole printed name is the block's: words 5y3 peeled off the
        # unresolved name as a template were part of it
        ref["adjustments"] = []


def classify_book(code, md, meta, index, counts, book_recs, names, failures):
    """[(printed name, class, review row or None)] for every reference block.

    book_recs: this book's own converted creatures, for in-book references.
    A block that fails goes to `failures` as (name, traceback), like a full
    block: one bad reference never fails its book (pfsrd2-1cj).
    """
    own = Index(book_recs, [], [])
    by_id = {rec["game-id"]: rec for rec in [*index.all, *book_recs]}
    ruled_bases, used = ledger_reference_bases(load_ledger(), code), set()
    seen, out, failed_before = {}, [], len(failures)
    for k, (body, page) in enumerate(statblocks(md)):
        lines = reference_lines([line for line in body.split("\n") if line.strip()])
        if not is_reference_block(lines):
            continue
        name = lines[0]
        try:
            raw = parse_reference_block(lines)
            name = printed_name(raw["name"])
            ctx = _reference_ctx(meta, code, name, page, k, seen)
            rule_base(ctx, raw, ruled_bases, used)
            ref = build_reference(raw, "reference_block", ctx, index, own)
            _in_book_base(ref, raw, book_recs, names)
            row = reference_row(code, page, lines, ref, by_id, counts)
        except Exception as e:  # noqa: BLE001 - every failure is reported, none is skipped silently
            failures.append((name, _traceback(e)))
            continue
        out.append((name, reference_class(lines, ref), row))
    if len(failures) == failed_before:  # a failed block may be the ruled one: its own error stands
        assert_bases_used(code, ruled_bases, used)
    return out


def existing_match(struct, index, level=_level):
    """(rule, game-id) of a pfsrd2-data record with this block's name and
    level under another source, or None. Maybe a reprint or spelling drift, so
    review, never a duplicate (same game-id is caught from the header).
    """
    want = level(struct)
    for rec in index.all:
        if rec["name"].lower() == struct["name"].lower() and level(rec) == want:
            return "same name and level", rec["game-id"]
    return None


def _page_key(source, page, name):
    return source, page, name.lower()


def _block_key(source, page, name):
    """A block's twin key: its printed page and its AoN identity name."""
    return _page_key(source, int(page), identity_name(name, collections.Counter()))


def is_hazard_reference(lines):
    """A HAZARD fence that cites its hazard instead of printing it
    ("SPEAR LAUNCHER HAZARD 2" / "Page 24", "QUICKSAND HAZARD 3" /
    "*Pathfinder GM Core* 107"). Every printed hazard has a Description, so a
    cite line before one is not a reference."""
    lines = reference_lines(lines)
    return (
        len(lines) > 1
        and bool(REF_LINE.match(lines[1]))
        and not any(line.startswith(("**Description**", "**AC**")) for line in lines)
    )


# A reference line that restates the base's Stealth: "**Stealth** DC 20" (a
# simple hazard's DC) or "**Stealth** +12" / "**Initiative** +12" /
# "**Initiative** Stealth +20" (a complex hazard rolls Stealth for initiative,
# GM Core 107 Quicksand), with at most a parenthetical after it. Any other
# printed line, or anything more on the line, is a delta.
_RESTATED_STEALTH = re.compile(
    r"\*\*(?:Stealth\*\*|Initiative\*\*(?: Stealth)?) (?:(DC) (\d+)|([+–-]\d+))(?: \([^)]*\))?$"
)


def _stealth(form, n):
    """(text as printed, its DC): a Stealth DC is 10 + the modifier, so a book's
    "+21" and AoN's "DC 31" are one Stealth (Dark Archive's Constricting Hall)."""
    return (f"DC {n}", n) if form == "dc" else (f"{n:+d}", n + 10)


def _stealth_mismatch(lines, base):
    """The review reason for a restated Stealth that differs from the base's, or ""."""
    stealth = base["hazard"].get("stealth")
    for line in lines[2:]:
        m = _RESTATED_STEALTH.match(line)
        printed, dc = (
            _stealth("dc", int(m[2])) if m[1] else _stealth("value", int(m[3].replace("–", "-")))
        )
        if stealth is None:
            return f"Stealth {printed} vs base with no Stealth"
        if "dc" not in stealth and "value" not in stealth:
            return f"Stealth {printed} vs base {stealth['note']!r}"
        base_text, base_dc = _stealth(
            *(("dc", stealth["dc"]) if "dc" in stealth else ("value", stealth["value"]))
        )
        if dc != base_dc:
            return f"Stealth {printed} vs base {base_text}"
    return ""


def _hazards_at(cites, name, level, source, index):
    """(every hazard on the cited pages, those of this level and, if several, name)."""
    at_page = [rec for _, _, recs in candidates(cites, source, index) for rec in recs]
    base = [rec for rec in at_page if rec["hazard"]["level"] == level]
    if len(base) > 1:  # several hazards of that level on the cited page
        base = [rec for rec in base if rec["name"].lower() == name.lower()]
    return at_page, base


def hazard_reference_row(code, page, lines, source, index, counts):
    """The review row for a hazard reference block, or None when it resolves.

    The cited (book, page) must hold exactly one hazard of the printed level,
    the book's own cited pages tried first; an in-book page also finds this
    book's own new hazards (index includes them). A restated Stealth must
    match the base's; any other printed line is a delta. A reference never
    becomes a hazard here.
    """
    lines = reference_lines(lines)
    head = HEAD.match(lines[0])
    name, level = _COUNT.sub("", titlecase(head[1])), int(head[3].replace("–", "-"))
    cites = parse_citations(lines[1])
    # the book's own page first: "*Pathfinder Core Rulebook* 522 (see page
    # 12)" is the hazard this book prints on page 12, built from the CRB's.
    # It must print it by name: a lone hazard of that level is not enough there
    own = [c for c in cites if c[0] is None]
    at_page, base = _hazards_at(own, name, level, source, index)
    base = [rec for rec in base if rec["name"].lower() == name.lower()]
    if len(base) != 1:
        at_page, base = _hazards_at(cites, name, level, source, index)
    delta = any(not _RESTATED_STEALTH.match(line) for line in lines[2:])
    counts[f"hazard-reference-{'delta' if delta else 'plain'}"] += 1
    if len(base) != 1:
        counts["reference-base-unresolved"] += 1
        found = ", ".join(f"{r['name']} {r['hazard']['level']}" for r in at_page) or "nothing"
        reason = f"base unresolved: {lines[1]} (at that page: {found})"
        return _review(code, page, name, "reference", reason, printed=" / ".join(lines[2:]))
    reason = "printed alteration of the base" if delta else _stealth_mismatch(lines, base[0])
    if not reason:
        return None
    return _review(
        code,
        page,
        name,
        "delta" if delta else "plain",
        reason,
        base[0]["game-id"],
        printed=" / ".join(lines[2:]),
    )


def _creature_reference_rows(code, md, meta, index, counts, book_recs, names, refs, failures):
    rows = classify_book(code, md, meta, index, counts, book_recs, names, failures)
    return [row for _, _, row in rows if row]


def _hazard_reference_rows(code, md, meta, index, counts, book_recs, names, refs, failures):
    both = Index([*index.all, *book_recs], [], [])
    rows = []
    for page, lines in refs:
        try:
            rows.append(hazard_reference_row(code, page, lines, meta["source"], both, counts))
        except Exception as e:  # noqa: BLE001 - every failure is reported, none is skipped silently
            failures.append((lines[0], _traceback(e)))
    return [row for row in rows if row]


def _traceback(e):
    return "".join(traceback.format_exception(e)).strip()


# What differs by header kind: its parser, AoN page name, stat block key,
# pfsrd2-data index and reference blocks. Everything else in convert_book is
# shared (pfsrd2-2cm).
KINDS = {
    "CREATURE": SimpleNamespace(
        parse=parse_creature,
        page="Monsters",
        dir="monsters",
        stat="stat_block",
        level=lambda rec: rec["stat_block"]["creature_type"]["level"],
        index=load_index,
        is_reference=is_reference_block,
        reference_rows=_creature_reference_rows,
    ),
    "HAZARD": SimpleNamespace(
        parse=parse_hazard,
        page="Hazards",
        dir="hazards",
        stat="hazard",
        level=lambda rec: rec["hazard"]["level"],
        index=lambda data_dir: Index(load_records(data_dir, "hazards"), [], []),
        is_reference=is_hazard_reference,
        reference_rows=_hazard_reference_rows,
    ),
}


def kind_blocks(blocks, kind):
    """(index, non-blank lines, header match, is a reference) per block headed
    `kind`: the one walk under convert_book and corpus_game_ids, so the
    blocks they id cannot drift apart (3gjz)."""
    for k, (body, _) in enumerate(blocks):
        lines = [line for line in body.split("\n") if line.strip()]
        head = HEAD.match(lines[0])
        if head and head[2] == kind:
            yield k, lines, head, KINDS[kind].is_reference(lines)


def _cut_base(lines, cite):
    """The lines without the base line at `cite` and the rule printed above it."""
    keep = lines[: cite - 1] if lines[cite - 1] == "---" else lines[:cite]
    return keep + lines[cite + 1 :]


def _own_text(lines):
    """A block's text less its header and base line, which cite pages and counts."""
    cite = base_line(lines)
    return "\n".join((lines if cite is None else _cut_base(lines, cite))[1:])


def _digest(lines):
    text = f"{HEAD.match(lines[0])[3]}\n{_own_text(lines)}"  # the level is in the header
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _game_numbers(lines):
    text = normalize_dashes(_own_text(lines)).replace("\u2212", "-")  # and the minus sign
    return re.findall(r"[+-]?\d+", text)


def block_labels(md, blocks, kind, ledger, code):
    """Block index -> the label its name takes: its printed "Subtier X–Y" (None
    if no heading prints one), after its encounter if the ledger names one.

    A PFS scenario prints a hazard or creature once per subtier under one name
    and page, so without the subtier its levels would share a game-id. At one
    level, a version with other numbers than the first subtier's takes its
    subtier (PZOPFS0104 Ankle Trap), and the first keeps the plain name. A
    ledger printing settles a name whose numbers differ only by a misprint.
    """
    subtier = subtiers(md)
    names, settled = ledger_corpus_names(ledger, code), ledger_printings(ledger, code)
    names_at, levels, first, labels = {}, collections.defaultdict(set), {}, {}
    for k, lines, head, ref in kind_blocks(blocks, kind):
        if ref:
            continue
        name = names_at[k] = corpus_name(titlecase(head[1].strip()), names)
        levels[name].add(head[3])
        if subtier[k] and name not in settled:
            numbers = _game_numbers(lines)
            first_subtier, first_numbers = first.setdefault(name, (subtier[k], numbers))
            if subtier[k] != first_subtier and numbers != first_numbers:
                labels[k] = subtier[k]
    labels |= {k: subtier[k] for k, name in names_at.items() if len(levels[name]) > 1}
    encounters = ledger_encounters(ledger, code)
    for k, name in names_at.items():
        encounter = encounters.get((name, blocks[k][1]))
        if encounter and labels.get(k, "") is not None:
            labels[k] = ", ".join(filter(None, [encounter, labels.get(k)]))
    return labels


def ruled_blocks(blocks, kind, ledger, code):
    """(kind_blocks less the printings the ledger passes over, [(name, error)]
    per ledger printing or encounter that is not what the book prints)."""
    walk = list(kind_blocks(blocks, kind))
    if kind != "CREATURE":
        return walk, []
    names = ledger_corpus_names(ledger, code)
    at, digests = {}, collections.defaultdict(list)
    for k, lines, head, ref in walk:
        if not ref:
            at[k] = corpus_name(titlecase(head[1].strip()), names), blocks[k][1]
            digests[at[k]].append(_digest(lines))
    failures, others = [], set()
    for name, entry in ledger_printings(ledger, code).items():
        for page, pinned in entry["printings"].items():
            found = digests.get((name, page), [])
            ruled = pinned if isinstance(pinned, list) else [pinned]
            if len(found) != 1 or found[0] not in ruled:
                error = f"page {page} prints {found}, and the ruling was made on {ruled}"
                failures.append((name, f"{entry['id']}: {error}"))
            if page != entry["page"]:
                others.add((name, page))
    for name, page in ledger_encounters(ledger, code):
        if len(digests.get((name, page), [])) != 1:
            failures.append((name, f"page {page}: not one block for its ledger encounter"))
    return [block for block in walk if at.get(block[0]) not in others], failures


def _record_repeat(first_printing, stats, struct_name, name, page, failures, book_recs):
    """A block printed again on `page`. If it agrees with its first printing,
    an in-book reference may cite either page ("Page 30"); if not, it fails
    alone and the first printing stands."""
    first_stats, first = first_printing
    if first_stats != stats:
        pages = f"pages {first['sources'][0]['page']} and {page}"
        failures.append(
            (name, f"{struct_name!r} printed twice with different stat blocks: {pages}")
        )
        return
    book_recs.append({**first, "sources": [{**first["sources"][0], "page": int(page)}]})


def _not_own_output(records, code):
    return [rec for rec in records if "corpus" not in rec or rec["corpus"]["book"] != code]


def _without_own_output(index, code, own_source=None):
    """The index less this book's earlier corpus output, which a regen
    rewrites: left in, it would make every block "present" and skip it, or
    tie with its fresh copy (PFSRD2-Parser-1uuo). A book not on AoN brings
    its own_source, the record built from it, so it can cite itself (cuy3)."""
    keep = _not_own_output(index.all, code)
    templates = [rec for recs in index.templates.values() for rec in recs]
    sources = {**index.sources, **({own_source["name"]: own_source} if own_source else {})}
    return Index(keep, templates, sources.values())


def _aliased_ids(data_dir):
    """alias -> game-id. Any alias, whatever its reason, retires its id: a
    record written under one would be live and an alias at once, which the
    index build refuses (pfsrd2-2zvr). A missing file would turn that off."""
    path = os.path.join(data_dir, "game_id_aliases.json")
    assert os.path.exists(path), f"no {path}"
    return {a["alias"]: a["game-id"] for a in load_game_id_aliases(path)}


def _aliased_row(code, page, probe, aliased):
    """The review row for a block whose header id is an alias, else None."""
    target = aliased.get(probe["game-id"])
    if target is None:
        return None
    reason = f"aliased: {probe['game-id']} -> {target} in game_id_aliases.json"
    return _review(code, page, probe["name"], "full", reason, target)


def _book_slugs(recs):
    return collections.Counter(char_replace(rec["name"]) for rec in recs)


def _twin_file(rec, book_slugs):
    """A twin's file name in the corpus layer: its AoN record's name, plus the
    aonid where AoN has two records of that name in the book
    (summoning_rune_372, summoning_rune_373). Reconcile pairs by game-id, so
    the name need only be unique, not AoN's own."""
    slug = char_replace(rec["name"])
    return f"{slug}_{rec['aonid']}" if book_slugs[slug] > 1 else slug


# Devon 2027-01-01 (PFSRD2-Parser-qb69b): a short book-only description may be
# published; a longer one stays in the corpus layer. Three, not two: three of
# the public hazards print three (PFS 1-01's crowds, 1-06's Vengeful Spirits).
DESCRIPTION_SENTENCES = 3
_SENTENCE_END = re.compile(r"(?<=[.!?…])[\"'”’)*_]*\s+(?=\S)")


def sentences(text):
    return len(_SENTENCE_END.split(text.strip()))


def limit_description(struct, stat, code, counts):
    """Empty a description longer than DESCRIPTION_SENTENCES.

    Only for a record convert_book writes to pfsrd2-data, which AoN does not
    have (its twins are not written there), so the text is the book's alone.
    The schema requires the field, so it is left "", never dropped. Ability
    and rules text are other fields, never touched.
    """
    text = struct[stat].get("description")
    if text is None or sentences(text) <= DESCRIPTION_SENTENCES:
        return
    struct[stat]["description"] = ""
    counts["description-left-out"] += 1
    print(
        f"{code}: left out {struct['name']} ({struct['game-id']}) {stat}.description:"
        f" {sentences(text)} sentences, {len(text)} chars",
        file=sys.stderr,
    )


def convert_book(code, corpus_dir, data_dir, out_dir, kind="CREATURE", *, layer=False):
    """Write out_dir/<slug>.json per new block of this kind (KINDS).

    layer: out_dir is the corpus source layer and data_dir the AoN layer
    (the superrepo's docs/source-layers.md section 4), so the blocks -o skips
    are written too, for reconcile to compare: AoN twins (full-present,
    aliased) and same-name-and-level matches. Review rows are the ones -o
    gives: twins are kept apart from the book's other blocks, so in-book
    references resolve to the AoN record. Where a twin and another printing
    share a file name, the twin keeps it and the other gets its page (wolf_p30).

    Returns ([(name, error)], Counter of printed-form rewrites, ledger rules
    and block classes, [review rows]).
    """
    meta = book_meta(code, corpus_dir, data_dir)
    edition = meta["edition"]
    db = contextlib.closing(get_db_connection(get_db_path("pfsrd2.db")))
    curs = db.thing.cursor()
    ledger = load_ledger()
    skills = ledger_names(ledger, code, "statistics.skills[].name")
    traits = ledger_names(ledger, code, "traits[].name")
    unlinked = ledger_unlinked_skills(ledger, code)
    creature_skills = ledger_creature_skill_names(ledger, code)
    unlinked_traits = ledger_unlinked_traits(ledger, code)
    misprints = ledger_misprints(ledger, code) if kind == "CREATURE" else {}
    printed_names = set()
    aliases = ledger_identity_aliases(ledger, code)
    names = ledger_corpus_names(ledger, code)
    spec = KINDS[kind]
    full_index = spec.index(data_dir)
    # a block with an id this book already published is its own record, so
    # another book's same name and level never holds it back (6z25y)
    own_ids = {r["game-id"] for r in full_index.all if r.get("corpus", {}).get("book") == code}
    index = _without_own_output(full_index, code, meta["record"])
    by_id, present = twin_index(index.all)
    aliased = _aliased_ids(data_dir)
    # one count per record: a reprint can be loaded more than once
    in_book = {r["game-id"]: r for r in index.all if r["sources"][0]["name"] == meta["source"]}
    book_slugs = _book_slugs(in_book.values())
    counts = collections.Counter()

    def trait_aonid(name):
        return fetch_trait_page(curs, name, edition)

    with open(os.path.join(corpus_dir, code, code + ".md")) as fp:
        md = fp.read()
    review, book_recs = [], []
    written, twins, twin_files, plain_files, failures = {}, {}, {}, {}, []
    options = SimpleNamespace(
        stdout=False,
        dryrun=True,
        skip_schema=False,
        subtype="creature",
        license_sections=meta["license_sections"],
        orc=printed_orc(code, md, meta["orc"]),
    )
    refs, based = [], []
    blocks = statblocks(md)
    headings = entry_headings(md)
    folds = block_labels(md, blocks, kind, ledger, code)
    walk, stale = ruled_blocks(blocks, kind, ledger, code)
    failures += stale
    with db, tempfile.TemporaryDirectory() as tmp:
        for k, lines, head, ref in walk:
            body, page = blocks[k]
            if ref:
                refs.append((page, lines))  # resolved after this book's own blocks
                continue
            name = head[1].strip()
            label = folds.get(k, "")
            if label is None:
                reason = f"subtier unlabelled: {name!r} is printed at more than one level"
                review.append(
                    _review(code, page, corpus_name(titlecase(name), names), "full", reason)
                )
                continue
            suffix = f" ({label})" if label else ""
            # from the header alone: an AoN record wins, so outside layer
            # mode its corpus copy is not parsed (field differences are pfsrd2-5wt's)
            probe = block_probe(name, page, label, meta["source"], names=names, aliases=aliases)
            printed_names.add(probe["name"])
            key = _block_key(meta["source"], page, probe["name"])
            # the AoN record this block prints, if any: a twin, which layer
            # mode keeps apart from the book's own blocks
            twin = _present_twin(by_id, present, key, probe, headings[k], spec.level, head)
            if isinstance(twin, str):
                failures.append((name, twin))
                continue
            if twin:
                counts["full-present"] += 1
            elif row := _aliased_row(code, page, probe, aliased):
                review.append(row)
                twin = by_id.get(row["base"])
                if twin is None:
                    if layer:
                        failures.append((name, f"aliased to {row['base']}, not in the AoN layer"))
                    continue
            twinned = twin is not None
            if twinned and not layer:
                continue
            # aon_pass wants AoN's file name; the ID is a placeholder it drops.
            html = os.path.join(tmp, f"{spec.page}.aspx.ID_{k}.html")
            try:
                body = _correct_misprints(body, misprints.get(probe["name"], []), counts)
                lines = [line for line in body.split("\n") if line.strip()]
                body, base = _without_base(lines, body, _COUNT.sub("", titlecase(name)))
                with open(html, "w") as fp:
                    fp.write(
                        statblock_html(
                            body,
                            meta["source"],
                            meta["source_aonid"],
                            page,
                            edition,
                            trait_aonid,
                            {**skills, **creature_skills.get(probe["name"], {})},
                            counts,
                            traits,
                            unlinked,
                            unlinked_traits,
                        )
                    )
                options.corpus = {"book": code, "page": int(page), "printing": meta["printing"]}
                struct = spec.parse(html, options)
                struct["name"] = corpus_name(struct["name"], names) + suffix
                identity_pass(struct, aliases, counts)
            except (
                Exception
            ) as e:  # noqa: BLE001 - every failure is reported, none is skipped silently
                failures.append((name, _traceback(e)))
                continue
            slug = char_replace(struct["name"])
            # the same block may be printed again on another page (an
            # encounter and an appendix): one record, if the blocks agree. The
            # printed name counts the encounter's creatures ("SKELETON GUARDS (2)")
            stats = {k: v for k, v in struct[spec.stat].items() if k not in ("name", "sources")}
            seen, ident = (twins, twin["game-id"]) if twinned else (written, slug)
            if ident in seen:
                _record_repeat(
                    seen[ident],
                    stats,
                    struct["name"],
                    name,
                    page,
                    failures,
                    [] if twinned else book_recs,
                )
                continue
            seen[ident] = stats, struct
            if not twinned:
                counts["full"] += 1
                book_recs.append(struct)
                based.append((page, struct, base))
            match = (
                not twinned
                and struct["game-id"] not in own_ids
                and existing_match(struct, index, spec.level)
            )
            if match:
                review.append(_review(code, page, struct["name"], "full", match[0], match[1]))
                if not layer:
                    continue
            if twinned:
                slug = _twin_file(twin, book_slugs)
                held = twin_files.setdefault(slug, twin["game-id"])
                if held != twin["game-id"]:
                    failures.append((name, f"{slug}.json: twin of {held} and {twin['game-id']}"))
                    continue
                if slug in plain_files:  # a new block took the name first
                    path = os.path.join(out_dir, slug)
                    os.replace(path + ".json", f"{path}_p{plain_files.pop(slug)}.json")
            elif slug in twin_files:
                slug = f"{slug}_p{page}"
            else:
                plain_files[slug] = page
            if not layer:  # the corpus layer keeps every word
                limit_description(struct, spec.stat, code, counts)
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, slug + ".json"), "w") as fp:
                fp.write(dump(struct))
    failures += [
        (name, f"{entries[0][0]}: a ledger misprint of a creature this book does not print")
        for name, entries in misprints.items()
        if name not in printed_names
    ]
    both = Index([*index.all, *book_recs], [], [])
    review += [
        full_with_base_row(code, page, struct, base, meta["source"], both)
        for page, struct, base in based
        if base
    ]
    review += spec.reference_rows(code, md, meta, index, counts, book_recs, names, refs, failures)
    return failures, counts, review


def twin_index(records):
    """(by_id, present) for _present_twin: records by game-id, and by (source,
    page, name) of every printing. The book prints names in capitals, so its
    casing is not evidence: same source, page and name in any case is AoN's
    record ("Dance of Death"). A reprint lists the newer book first
    (Witchwyrd: Monster Core 2, then PZO90149 p90)."""
    by_id = {rec["game-id"]: rec for rec in records}
    present = collections.defaultdict(dict)
    for rec in records:
        for src in rec["sources"]:
            present[_page_key(src["name"], src.get("page"), rec["name"])][rec["game-id"]] = rec
    return by_id, present


def _present_twin(by_id, present, key, probe, heading, level, head):
    """The AoN record a block prints, or None; a str says why the match fails.

    By the block's game-id, else by source, page and name. Also tried: the
    page of the entry's "# NAME" heading, when it names the block; then, for
    a printed count only ("ENFORCERS (2)"), the singular. The level must
    agree (a name can be printed at two levels), and more than one record is
    never picked from.
    """
    source, page, ident = key
    name = head[1].strip()
    bare = _COUNT.sub("", name)
    pages = [page]
    if heading and heading[0].lower() == bare.lower() and heading[1] and heading[1] != str(page):
        pages.append(int(heading[1]))
    if probe["game-id"] in by_id:
        found = {probe["game-id"]: by_id[probe["game-id"]]}
    else:
        found = {g: r for p in pages for g, r in present.get((source, p, ident), {}).items()}
    if not found and bare != name:
        found = {
            g: r
            for sing in _singulars(ident)
            for p in pages
            for g, r in present.get((source, p, sing), {}).items()
        }
    if not found:
        return None
    if len(found) > 1:
        return f"source, page and name match {len(found)} AoN records: {sorted(found)}"
    ((gid, rec),) = found.items()
    if level(rec) != parse_number(head[3]):
        return f"matches AoN {gid} ({rec['name']}) at level {level(rec)}, printed {head[3]}"
    return rec


def _singulars(name):
    """Singular spellings of a plural last word ("Enforcers" -> "Enforcer")."""
    # ponytail: suffix rules only; irregular plurals ("Guardsmen") go to the ledger's corpus names
    head, _, last = name.rpartition(" ")
    return [f"{head} {w}".strip() for w in plural_stems(last)]


def _without_base(lines, body, name):
    """(the block's body without the base line it prints, that base or None).

    The base is provenance, not a stat (a review row keeps it); the rule
    printed above it goes with it. The line must be a citation: an italic
    line with no page ("*The air smells of ash.*") fails this block.
    """
    cite = base_line(lines)
    if cite is None:
        return body, None
    descriptor, cites = split_cite_line(lines[cite])
    base = {
        "line": lines[cite],
        "phrase": descriptor or name,
        "citations": parse_citations(cites),
    }
    return "\n".join(_cut_base(lines, cite)), base


def full_with_base_row(code, page, struct, base, source, index):
    """The review row for a full block that also prints its base ("Male ghost
    adventurer (*Pathfinder Bestiary* 166)"): the block is its own creature,
    and the base it was built from is kept as provenance (PM 2026-12-18), with
    the base's game-id when it resolves. An in-book cite ("Page 84") finds the
    book's own blocks, so `index` holds them, this one included: a base that
    resolves to the block itself is unresolved.
    """
    found, _ = find_base(base["phrase"], base["citations"], source, index)
    game_id = found[2]["game-id"] if found else ""
    reason = f"full block prints its base: {base['line']}"
    return _review(
        code,
        page,
        struct["name"],
        "full-with-base",
        reason,
        "" if game_id == struct["game-id"] else game_id,
    )


def review_kind(reason):
    """The run report's bucket for a review row's reason."""
    for prefix, kind in (
        ("base unresolved", "base unresolved"),
        ("printed alteration", "delta"),
        ("situational", "situational"),
        ("template", "template"),
        ("same name and level", "existing match"),
        ("Stealth ", "Stealth mismatch"),
        ("subtier unlabelled", "subtier unlabelled"),
        ("full block prints its base", "full with base"),
        ("aliased: ", "aliased"),
    ):
        if reason.startswith(prefix):
            return kind
    assert reason.startswith(("level ", "Perception ")), f"unknown review reason: {reason!r}"
    return "level/Perception mismatch"


def write_review(path, rows):
    with open(path, "w", newline="") as fp:
        writer = csv.DictWriter(
            fp,
            ["kind", "book", "page", "name", "class", "base", "adjustments", "reason", "printed"],
            delimiter="\t",
        )
        writer.writeheader()
        writer.writerows(rows)
