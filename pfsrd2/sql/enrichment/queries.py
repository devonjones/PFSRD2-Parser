"""CRUD operations for the enrichment database."""

import json
from datetime import UTC, datetime


def _now():
    return datetime.now(UTC).isoformat()


# --- Ability record CRUD ---


def insert_ability_record(curs, name, identity_hash, raw_json):
    """Insert a new ability record. Returns the ability_id."""
    now = _now()
    sql = "\n".join(
        [
            "INSERT INTO ability_records",
            " (name, identity_hash, raw_json, created_at, updated_at)",
            " VALUES (?, ?, ?, ?, ?)",
        ]
    )
    curs.execute(sql, (name, identity_hash, raw_json, now, now))
    return curs.lastrowid


def fetch_ability_by_hash(curs, identity_hash):
    sql = "SELECT * FROM ability_records WHERE identity_hash = ?"
    curs.execute(sql, (identity_hash,))
    return curs.fetchone()


def fetch_ability_by_id(curs, ability_id):
    sql = "SELECT * FROM ability_records WHERE ability_id = ?"
    curs.execute(sql, (ability_id,))
    return curs.fetchone()


def fetch_abilities_by_name(curs, name):
    sql = "SELECT * FROM ability_records WHERE name = ?"
    curs.execute(sql, (name,))
    return curs.fetchall()


def fetch_unenriched(curs):
    """Fetch all ability records that haven't been enriched yet."""
    sql = "SELECT * FROM ability_records WHERE enrichment_version IS NULL"
    curs.execute(sql)
    return curs.fetchall()


def fetch_stale(curs):
    """Fetch all ability records marked as stale."""
    sql = "SELECT * FROM ability_records WHERE stale = 1"
    curs.execute(sql)
    return curs.fetchall()


def fetch_needing_enrichment(curs, current_version):
    """Fetch records that need (re-)enrichment.

    Returns unenriched records and records with enrichment_version
    below current_version, excluding human_verified records.
    """
    sql = "\n".join(
        [
            "SELECT * FROM ability_records",
            " WHERE human_verified = 0",
            " AND (enrichment_version IS NULL",
            "      OR enrichment_version < ?)",
        ]
    )
    curs.execute(sql, (current_version,))
    return curs.fetchall()


def update_enriched_json(curs, ability_id, enriched_json, enrichment_version, extraction_method):
    """Store enrichment results for an ability record."""
    sql = "\n".join(
        [
            "UPDATE ability_records",
            " SET enriched_json = ?,",
            "     enrichment_version = ?,",
            "     extraction_method = ?,",
            "     stale = 0,",
            "     updated_at = ?",
            " WHERE ability_id = ?",
        ]
    )
    curs.execute(sql, (enriched_json, enrichment_version, extraction_method, _now(), ability_id))


def mark_stale(curs, ability_id, new_raw_json):
    """Mark a record as stale and update its raw_json."""
    sql = "\n".join(
        [
            "UPDATE ability_records",
            " SET stale = 1,",
            "     raw_json = ?,",
            "     updated_at = ?",
            " WHERE ability_id = ?",
        ]
    )
    curs.execute(sql, (new_raw_json, _now(), ability_id))


def refresh_raw_json(curs, ability_id, new_raw_json):
    """Update raw_json WITHOUT marking stale.

    Used when the drift cannot invalidate enrichment (see
    ability_enrichment._reconcile_raw_drift): either only links/whitespace
    drifted, so existing enrichment remains valid, or the record has no
    enriched_json to invalidate. Marking stale here caused permanent
    oscillation when two sources (e.g. legacy + remastered family files)
    share a record but differ in link targets: each parse re-staled the
    record with its own bytes, disabling enrichment merge for both."""
    sql = "\n".join(
        [
            "UPDATE ability_records",
            " SET raw_json = ?,",
            "     updated_at = ?",
            " WHERE ability_id = ?",
        ]
    )
    curs.execute(sql, (new_raw_json, _now(), ability_id))


def mark_human_verified(curs, ability_id, verified=True):
    sql = "\n".join(
        [
            "UPDATE ability_records",
            " SET human_verified = ?,",
            "     updated_at = ?",
            " WHERE ability_id = ?",
        ]
    )
    curs.execute(sql, (1 if verified else 0, _now(), ability_id))


def update_identity_hash(curs, ability_id, new_hash, new_raw_json):
    """Update the identity hash when the ability content changes."""
    sql = "\n".join(
        [
            "UPDATE ability_records",
            " SET identity_hash = ?,",
            "     raw_json = ?,",
            "     stale = 1,",
            "     updated_at = ?",
            " WHERE ability_id = ?",
        ]
    )
    curs.execute(sql, (new_hash, new_raw_json, _now(), ability_id))


# --- Creature link CRUD ---


def insert_creature_link(
    curs,
    ability_id,
    creature_game_id,
    creature_name,
    creature_level,
    creature_traits,
    source_name,
    ability_category,
):
    """Insert or update a creature link for an ability."""
    traits_json = json.dumps(creature_traits) if creature_traits else None
    sql = "\n".join(
        [
            "INSERT OR REPLACE INTO ability_creature_links",
            " (ability_id, creature_game_id, creature_name,",
            "  creature_level, creature_traits, source_name,",
            "  ability_category)",
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
        ]
    )
    curs.execute(
        sql,
        (
            ability_id,
            creature_game_id,
            creature_name,
            creature_level,
            traits_json,
            source_name,
            ability_category,
        ),
    )
    return curs.lastrowid


def fetch_creatures_for_ability(curs, ability_id):
    sql = "\n".join(
        [
            "SELECT * FROM ability_creature_links",
            " WHERE ability_id = ?",
        ]
    )
    curs.execute(sql, (ability_id,))
    return curs.fetchall()


def fetch_abilities_for_creature(curs, creature_game_id):
    sql = "\n".join(
        [
            "SELECT ar.* FROM ability_records ar",
            " JOIN ability_creature_links acl",
            "   ON ar.ability_id = acl.ability_id",
            " WHERE acl.creature_game_id = ?",
        ]
    )
    curs.execute(sql, (creature_game_id,))
    return curs.fetchall()


def count_ability_records(curs):
    """Return counts for reporting: total, enriched, stale, verified."""
    curs.execute("SELECT COUNT(*) FROM ability_records")
    total = curs.fetchone()["COUNT(*)"]
    curs.execute("SELECT COUNT(*) FROM ability_records" " WHERE enrichment_version IS NOT NULL")
    enriched = curs.fetchone()["COUNT(*)"]
    curs.execute("SELECT COUNT(*) FROM ability_records WHERE stale = 1")
    stale = curs.fetchone()["COUNT(*)"]
    curs.execute("SELECT COUNT(*) FROM ability_records WHERE human_verified = 1")
    verified = curs.fetchone()["COUNT(*)"]
    curs.execute("SELECT COUNT(*) FROM ability_records WHERE needs_review = 1")
    needs_review = curs.fetchone()["COUNT(*)"]
    return {
        "total": total,
        "enriched": enriched,
        "unenriched": total - enriched,
        "stale": stale,
        "verified": verified,
        "needs_review": needs_review,
    }


def mark_needs_review(curs, ability_id, reason):
    """Flag an ability as needing manual or LLM review."""
    sql = "\n".join(
        [
            "UPDATE ability_records",
            " SET needs_review = 1,",
            "     review_reason = ?,",
            "     updated_at = ?",
            " WHERE ability_id = ?",
        ]
    )
    curs.execute(sql, (reason, _now(), ability_id))


def add_review_reason(curs, ability_id, reason, supersedes=None):
    """Flag for review, ACCUMULATING reasons rather than replacing them.

    mark_needs_review overwrites review_reason, which is right when a record is
    flagged once for one thing. It is wrong for the ungrounded-number guard,
    which runs per extractor type inside one pass: a record rejected for damage
    and then for dc kept only the dc reason, and bin/pf2_enrich_abilities
    selects records by substring-matching that reason against --llm-type. So
    the second rejection silently de-queued the first.

    Idempotent -- re-running a rejection does not grow the string.
    """
    curs.execute(
        "SELECT review_reason FROM ability_records WHERE ability_id = ?",
        (ability_id,),
    )
    # Every caller comes through get_enrichment_db_connection, which sets a
    # dict row_factory, so no tuple branch is written -- a KeyError is the
    # right answer if that ever stops being true.
    #
    # A missing row is NOT tolerated. `if row else None` made a wrong
    # ability_id a silent no-op UPDATE, which is the worst outcome for a
    # function whose whole job is to make a record findable again: the caller
    # believes it flagged something and nothing is flagged.
    row = curs.fetchone()
    if row is None:
        raise ValueError(f"no ability_record with ability_id={ability_id!r} to flag for review")
    existing = row["review_reason"] or ""

    # Clause-wise, and a clause REPLACES the one of its own kind rather than
    # sitting beside it.
    #
    # Two failures met here. A substring test treated a NARROWED reason as
    # already present -- "unextracted: dc(1)" is inside "unextracted: dc(1),
    # damage(2)" -- so a pass that resolved damage and re-flagged the remainder
    # was dropped and the stale wider reason stayed the queue key. Appending
    # instead fixed that and created the opposite: the obsolete clause was
    # never retired, so the record stayed queued for a type it no longer misses
    # and the string only ever grew. Both are the same mistake about what a
    # reason IS -- not a log of findings, but the current state of each kind of
    # finding.
    #
    # `supersedes` is a substring the caller declares: existing clauses
    # containing it are replaced by this one. The caller knows what its finding
    # obsoletes; nothing here can work it out from the string.
    #
    # Inferring the kind was tried and is too coarse either way. "Text before
    # the first colon" merges two rejections for DIFFERENT fields, silently
    # de-queueing one. Not merging at all leaves an obsolete clause queued
    # forever for a type the record no longer misses, and the string only
    # grows. Defaults to exact dedup, which merges nothing.
    marker = supersedes or reason
    clauses = [c for c in existing.split("; ") if c and marker not in c]
    clauses.append(reason)
    merged = "; ".join(clauses)
    curs.execute(
        "UPDATE ability_records"
        " SET needs_review = 1, review_reason = ?, updated_at = ?"
        " WHERE ability_id = ?",
        (merged, _now(), ability_id),
    )


def clear_needs_review(curs, ability_id):
    sql = "\n".join(
        [
            "UPDATE ability_records",
            " SET needs_review = 0,",
            "     review_reason = NULL,",
            "     updated_at = ?",
            " WHERE ability_id = ?",
        ]
    )
    curs.execute(sql, (_now(), ability_id))


def fetch_needs_review(curs):
    sql = "SELECT * FROM ability_records WHERE needs_review = 1"
    curs.execute(sql)
    return curs.fetchall()


# --- Change record CRUD (template/family rule enrichment) ---


def insert_change_record(curs, source_name, source_type, identity_hash, raw_json):
    """Insert a new change record. Returns the change_id."""
    now = _now()
    sql = "\n".join(
        [
            "INSERT INTO change_records",
            " (source_name, source_type, identity_hash, raw_json, created_at, updated_at)",
            " VALUES (?, ?, ?, ?, ?, ?)",
        ]
    )
    curs.execute(sql, (source_name, source_type, identity_hash, raw_json, now, now))
    return curs.lastrowid


def fetch_change_by_hash(curs, identity_hash):
    sql = "SELECT * FROM change_records WHERE identity_hash = ?"
    curs.execute(sql, (identity_hash,))
    return curs.fetchone()


def fetch_changes_for_source(curs, source_name, source_type):
    sql = "SELECT * FROM change_records WHERE source_name = ? AND source_type = ?"
    curs.execute(sql, (source_name, source_type))
    return curs.fetchall()


def fetch_changes_needing_enrichment(curs, current_version):
    """Fetch change records that need (re-)enrichment.

    Includes stale records (source text changed) regardless of version.
    """
    sql = "\n".join(
        [
            "SELECT * FROM change_records",
            " WHERE human_verified = 0",
            " AND (enrichment_version IS NULL",
            "      OR enrichment_version < ?",
            "      OR stale = 1)",
        ]
    )
    curs.execute(sql, (current_version,))
    return curs.fetchall()


def update_change_enriched_json(
    curs, change_id, enriched_json, enrichment_version, extraction_method
):
    """Store enrichment results for a change record."""
    sql = "\n".join(
        [
            "UPDATE change_records",
            " SET enriched_json = ?,",
            "     enrichment_version = ?,",
            "     extraction_method = ?,",
            "     stale = 0,",
            "     updated_at = ?",
            " WHERE change_id = ?",
        ]
    )
    curs.execute(sql, (enriched_json, enrichment_version, extraction_method, _now(), change_id))


def mark_change_stale(curs, change_id, new_raw_json):
    """Mark a change record as stale and update its raw_json."""
    sql = "\n".join(
        [
            "UPDATE change_records",
            " SET stale = 1,",
            "     raw_json = ?,",
            "     updated_at = ?",
            " WHERE change_id = ?",
        ]
    )
    curs.execute(sql, (new_raw_json, _now(), change_id))


def mark_change_human_verified(curs, change_id, verified=True):
    sql = "\n".join(
        [
            "UPDATE change_records",
            " SET human_verified = ?,",
            "     updated_at = ?",
            " WHERE change_id = ?",
        ]
    )
    curs.execute(sql, (1 if verified else 0, _now(), change_id))


def mark_change_needs_review(curs, change_id, reason):
    sql = "\n".join(
        [
            "UPDATE change_records",
            " SET needs_review = 1,",
            "     review_reason = ?,",
            "     updated_at = ?",
            " WHERE change_id = ?",
        ]
    )
    curs.execute(sql, (reason, _now(), change_id))


def clear_change_needs_review(curs, change_id):
    sql = "\n".join(
        [
            "UPDATE change_records",
            " SET needs_review = 0,",
            "     review_reason = NULL,",
            "     updated_at = ?",
            " WHERE change_id = ?",
        ]
    )
    curs.execute(sql, (_now(), change_id))


def count_change_records(curs):
    """Return counts for reporting."""
    curs.execute("SELECT COUNT(*) FROM change_records")
    total = curs.fetchone()["COUNT(*)"]
    curs.execute("SELECT COUNT(*) FROM change_records WHERE enrichment_version IS NOT NULL")
    enriched = curs.fetchone()["COUNT(*)"]
    curs.execute("SELECT COUNT(*) FROM change_records WHERE stale = 1")
    stale = curs.fetchone()["COUNT(*)"]
    curs.execute("SELECT COUNT(*) FROM change_records WHERE human_verified = 1")
    verified = curs.fetchone()["COUNT(*)"]
    curs.execute("SELECT COUNT(*) FROM change_records WHERE needs_review = 1")
    needs_review = curs.fetchone()["COUNT(*)"]
    return {
        "total": total,
        "enriched": enriched,
        "unenriched": total - enriched,
        "stale": stale,
        "verified": verified,
        "needs_review": needs_review,
    }


# --- Ability category and UMA classification ---


def update_ability_category(curs, ability_id, category):
    """Set the ability_category for an ability record."""
    now = _now()
    sql = "UPDATE ability_records SET ability_category = ?, updated_at = ? WHERE ability_id = ?"
    curs.execute(sql, (category, now, ability_id))


def update_is_uma(curs, ability_id, is_uma=True):
    """Mark an ability as a Universal Monster Ability."""
    now = _now()
    sql = "UPDATE ability_records SET is_uma = ?, updated_at = ? WHERE ability_id = ?"
    curs.execute(sql, (1 if is_uma else 0, now, ability_id))


def fetch_uncategorized_abilities(curs):
    """Fetch ability records that don't have an ability_category yet."""
    sql = "SELECT * FROM ability_records WHERE ability_category IS NULL ORDER BY name"
    curs.execute(sql)
    return curs.fetchall()


def fetch_majority_category_for_name(curs, name):
    """Get the most common category for an ability name from creature links.

    Case-insensitive name matching — creature parser may store names
    in different case than template/family parser.

    Returns (category, count, total) or None if no creature links exist.
    """
    sql = """
        SELECT acl.ability_category, COUNT(*) as cnt
        FROM ability_records ar
        JOIN ability_creature_links acl ON ar.ability_id = acl.ability_id
        WHERE LOWER(ar.name) = LOWER(?)
        GROUP BY acl.ability_category
        ORDER BY cnt DESC, acl.ability_category
    """
    curs.execute(sql, (name,))
    rows = curs.fetchall()
    if not rows:
        return None
    total = sum(r["cnt"] for r in rows)
    return rows[0]["ability_category"], rows[0]["cnt"], total


# --- Creature types ---


def upsert_creature_type(curs, name):
    """Insert a creature type name if not already present. Idempotent."""
    sql = "INSERT OR IGNORE INTO creature_types (name, created_at) VALUES (?, ?)"
    curs.execute(sql, (name, _now()))


def fetch_all_creature_types(curs):
    """Return the set of known creature type names."""
    curs.execute("SELECT name FROM creature_types")
    return {row["name"] for row in curs.fetchall()}


# --- Usage enrichment (PFSRD2-Parser-xr73) ---


def fetch_usage_enrichment(curs, creature_game_id, slot):
    curs.execute(
        "SELECT * FROM ability_usage_enrichment WHERE creature_game_id = ? AND slot = ?",
        (creature_game_id, slot),
    )
    return curs.fetchone()


def upsert_usage_enrichment(curs, usage, enriched, stale):
    """Write one usage's row whole; created_at survives a replace.

    usage is (creature_game_id, slot, ability_id, name, raw_json); enriched is
    (enriched_json, enrichment_version, extraction_method), or None.
    """
    now = _now()
    enriched_json, version, method = enriched or (None, None, None)
    curs.execute(
        "\n".join(
            [
                "INSERT INTO ability_usage_enrichment",
                " (creature_game_id, slot, ability_id, name, raw_json, enriched_json,",
                "  enrichment_version, extraction_method, stale, created_at, updated_at)",
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                " ON CONFLICT (creature_game_id, slot) DO UPDATE SET",
                "  ability_id = excluded.ability_id, name = excluded.name,",
                "  raw_json = excluded.raw_json, enriched_json = excluded.enriched_json,",
                "  enrichment_version = excluded.enrichment_version,",
                "  extraction_method = excluded.extraction_method,",
                "  stale = excluded.stale, updated_at = excluded.updated_at",
            ]
        ),
        (*usage, enriched_json, version, method, int(stale), now, now),
    )


def delete_other_usages(curs, creature_game_id, slots):
    """Drop a creature's rows for slots its stat block no longer has."""
    marks = ", ".join("?" * len(slots))
    curs.execute(
        "DELETE FROM ability_usage_enrichment WHERE creature_game_id = ?"
        f" AND slot NOT IN ({marks})",  # noqa: S608 (placeholders only)
        (creature_game_id, *slots),
    )


# extraction_method of a usage whose extraction ran and found nothing. Its
# enriched_json stays NULL; enrichment_version says which extractor tried it.
NOTHING_EXTRACTED = "nothing"


def mark_usage_tried(curs, creature_game_id, slot, raw_json, version):
    """Record that `version` found nothing in raw_json; return whether it did.

    Conditional, so a parse that enriched or rewrote the usage since it was
    queued is never overwritten with nothing.
    """
    curs.execute(
        "UPDATE ability_usage_enrichment SET enrichment_version = ?, extraction_method = ?,"
        " updated_at = ? WHERE creature_game_id = ? AND slot = ? AND enriched_json IS NULL"
        " AND raw_json = ?",
        (version, NOTHING_EXTRACTED, _now(), creature_game_id, slot, raw_json),
    )
    return curs.rowcount == 1


def fetch_usage_queue(curs, version):
    """Usages bin/pf2_enrich_abilities --usages works on: stale, or unenriched
    and not yet tried by extractor version `version`."""
    curs.execute(
        "SELECT * FROM ability_usage_enrichment WHERE stale = 1 OR (enriched_json IS NULL"
        "  AND (extraction_method IS NOT ? OR enrichment_version < ?))"
        " ORDER BY creature_game_id, slot",
        (NOTHING_EXTRACTED, version),
    )
    return curs.fetchall()
