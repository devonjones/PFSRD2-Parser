"""Seed git-stored enrichment overrides into the enrichment DB.

The overrides/ directory is the durable, reviewed record of hand-verified
enrichments — enrichment content that regex extraction cannot produce
(conditional chains, level-banded values, add_strike/select encodings).
The enrichment DB is disposable working state, so these are seeded (idempotently)
as extraction_method='manual', human_verified=1 during the cold-start cycle:

    parse (stages raw records) -> pf2_enrich_changes -> pf2_seed_change_overrides
    -> re-parse (merges enrichment into output JSON)

A change override that matches no record is reported as a miss: the source
text changed (AoN errata or an HTML fix), so the override is stale and must
be re-reviewed — never silently skipped.
"""

import json
import os
import sys

from pfsrd2.ability_placement import (
    CATEGORY_TARGETS,
    NO_CATEGORY,
    deterministic_ability_category,
)
from pfsrd2.change_identity import compute_change_hash
from pfsrd2.enrichment.change_extractor import (
    ENRICHMENT_VERSION,
    ChangeReviewError,
    TraitLookupError,
    canonicalize_trait_effects,
)
from pfsrd2.enrichment.regex_extractor import ENRICHMENT_VERSION as ABILITY_ENRICHMENT_VERSION
from pfsrd2.sql.enrichment import (
    clear_change_needs_review,
    clear_needs_review,
    fetch_change_by_hash,
    mark_change_human_verified,
    mark_human_verified,
    update_ability_category,
    update_change_enriched_json,
    update_enriched_json,
)

OVERRIDES_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "overrides")


def load_overrides(filename, overrides_dir=None, key="overrides"):
    path = os.path.join(overrides_dir or OVERRIDES_DIR, filename)
    if not os.path.exists(path):
        # Both override files are committed and loaded by hardcoded name — a
        # missing file means a broken checkout or a typo'd name, and silently
        # returning [] would no-op the entire hand-verified seeding step.
        raise FileNotFoundError(f"Overrides file missing: {path}")
    with open(path, encoding="utf-8") as fp:
        doc = json.load(fp)
    if key == "overrides":
        # mandatory: a file without it is malformed, not empty
        return doc["overrides"]
    # secondary keys ("quarantines") are optional — absent means none defined
    return doc.get(key, [])


def _traits_db_empty():
    """True when the main pfsrd2.db has no traits (CI / fresh checkout)."""
    try:
        from universal.universal import get_db_connection, get_db_path

        conn = get_db_connection(get_db_path("pfsrd2.db"))
        try:
            curs = conn.cursor()
            curs.execute("SELECT COUNT(*) AS n FROM traits")
            row = curs.fetchone()
            n = row["n"] if isinstance(row, dict) else row[0]
            return not n
        finally:
            conn.close()
    except Exception:
        return True


def seed_change_overrides(curs, overrides):
    """Seed change enrichment overrides. Returns (seeded_count, misses)."""
    seeded = 0
    misses = []
    for ov in overrides:
        identity_hash = compute_change_hash(ov["source_name"], ov["source_type"], ov["change_text"])
        record = fetch_change_by_hash(curs, identity_hash)
        if record is None:
            misses.append(ov)
            continue
        enriched = dict(ov["enriched"])
        if enriched.get("effects"):
            # unknown trait names become misses, not a mid-seed crash
            # same trait canonicalization as the regex extractor: type-list
            # adds mirror into the badge array with canonical trait objects,
            # name-only badge adds get upgraded (see canonicalize_trait_effects)
            try:
                enriched["effects"] = canonicalize_trait_effects(enriched["effects"])
            except ChangeReviewError as exc:
                if isinstance(exc, TraitLookupError) and _traits_db_empty():
                    # No traits DB in this environment (CI subprocess, fresh
                    # checkout): seed the override verbatim — real pipeline
                    # runs have the DB and canonicalize.
                    sys.stderr.write(
                        f"WARNING: traits DB empty — seeding override verbatim "
                        f"(no badge canonicalization): {ov['change_text'][:60]!r}\n"
                    )
                else:
                    ov = dict(ov, change_text=f"{ov['change_text']} [{exc.kind}: {exc}]")
                    misses.append(ov)
                    continue
        enriched_json = json.dumps(enriched, sort_keys=True, ensure_ascii=False)
        update_change_enriched_json(
            curs, record["change_id"], enriched_json, ENRICHMENT_VERSION, "manual"
        )
        mark_change_human_verified(curs, record["change_id"])
        clear_change_needs_review(curs, record["change_id"])
        seeded += 1
    return seeded, misses


# The fields enrichment writes onto an ability (ability_enrichment.ENRICHMENT_FIELDS,
# not imported: that module imports the parser stack).
_ABILITY_FIELDS = {"saving_throw", "damage", "area", "range", "frequency"}


def seed_ability_field_overrides(curs, overrides):
    """Seed hand-verified enrichment FIELDS onto ability records.

    For one-offs the extractors cannot get right (PFSRD2-Parser-4pw0: Bola
    Hurl's "nonlethal bludgeoning", Ekriathe's Breath's chosen save). Keyed on
    name AND exact ability text, as change overrides key on their text: an AoN
    errata makes the entry a miss to re-review, never a silent apply to text
    nobody checked. Only the listed fields are replaced; a null removes one.
    Returns (seeded_count, misses).
    """
    seeded = 0
    misses = []
    for ov in overrides:
        fields = ov["enriched"]
        assert set(fields) <= _ABILITY_FIELDS, (
            f"Override {ov['name']!r} sets {sorted(set(fields) - _ABILITY_FIELDS)}, "
            f"which enrichment never writes. Allowed: {sorted(_ABILITY_FIELDS)}"
        )
        curs.execute(
            "SELECT ability_id, raw_json, enriched_json FROM ability_records"
            " WHERE LOWER(name) = LOWER(?) AND json_extract(raw_json, '$.text') = ?",
            (ov["name"], ov["text"]),
        )
        rows = curs.fetchall()
        if not rows:
            misses.append(ov)
            continue
        for row in rows:
            enriched = json.loads(row["enriched_json"] or row["raw_json"])
            for field, value in fields.items():
                # null: the ability has no such field, whatever the text implies
                if value is None:
                    enriched.pop(field, None)
                else:
                    enriched[field] = value
            update_enriched_json(
                curs,
                row["ability_id"],
                json.dumps(enriched, sort_keys=True, ensure_ascii=False),
                ABILITY_ENRICHMENT_VERSION,
                "manual",
            )
            mark_human_verified(curs, row["ability_id"])
            clear_needs_review(curs, row["ability_id"])
        seeded += 1
    return seeded, misses


def seed_change_quarantines(curs, quarantines):
    """Seed documented quarantines: rules text that is deliberately NOT
    machine-encoded (GM-judgment removals, spell-list encodings pending).

    Sets needs_review=1 with the override's distinct reason so the review
    queue shows an audited disposition instead of a raw unknown_category.
    Returns (seeded_count, misses).
    """
    seeded = 0
    misses = []
    for qv in quarantines:
        identity_hash = compute_change_hash(qv["source_name"], qv["source_type"], qv["change_text"])
        record = fetch_change_by_hash(curs, identity_hash)
        if record is None:
            misses.append(qv)
            continue
        curs.execute(
            "UPDATE change_records SET needs_review = 1, review_reason = ?" " WHERE change_id = ?",
            (f"quarantine: {qv['reason']}", record["change_id"]),
        )
        seeded += 1
    return seeded, misses


def seed_ability_overrides(curs, overrides):
    """Seed ability_category overrides (case-insensitive name).

    Name-keyed entries update every record sharing the name, so
    legacy/remastered editions get the same category. An entry with "text" is
    keyed on name AND exact text instead: generic names ("Speed", "Giant",
    "Resistances") recur across families with different meanings, and a
    name-only pin would leak onto all of them. AoN errata to that text makes
    the entry a miss to re-review.

    "ability_category": null pins NO category: the entry is a stat line, a lore
    sidebar or a price list, not an ability with a stat-block section.
    Returns (seeded_count, misses).
    """
    seeded = 0
    misses = []
    for ov in overrides:
        category = ov["ability_category"]
        assert category is None or category in CATEGORY_TARGETS, (
            f"Invalid ability category {category!r} for override {ov['name']!r}. "
            f"Must be null or one of: {sorted(CATEGORY_TARGETS)}"
        )
        sql = "SELECT ability_id, raw_json FROM ability_records WHERE LOWER(name) = LOWER(?)"
        params = [ov["name"]]
        if "text" in ov:
            # COALESCE: an ability whose body is all addon fields (Kiai!,
            # Afterimage: just an Effect) has no text key at all.
            sql += " AND COALESCE(json_extract(raw_json, '$.text'), '') = ?"
            params.append(ov["text"])
        curs.execute(sql, params)
        rows = curs.fetchall()
        # The action type decides first: run_classify's Step 0 and the output
        # merge both apply it over anything stored. A pin that disagrees would
        # be silently overwritten, so it is a miss to re-review instead.
        if not rows or any(
            deterministic_ability_category(json.loads(row["raw_json"])) not in (None, category)
            for row in rows
        ):
            misses.append(ov)
            continue
        for row in rows:
            update_ability_category(
                curs, row["ability_id"], NO_CATEGORY if category is None else category
            )
            mark_human_verified(curs, row["ability_id"])
        seeded += 1
    return seeded, misses
