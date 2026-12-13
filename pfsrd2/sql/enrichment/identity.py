"""Ability identity tables (PFSRD2-Parser-xr73): identity, variant, usage, merge_log.

Deliberately NOT in the enrichment DB's auto-migration chain: every parser
connection runs that chain, and these tables are created only by
bin/pf2_build_identities after its backup + integrity_check gate. The tables
are a derived index: replace_identity_tables rebuilds all four in one
transaction, so a rerun yields the same rows and nothing else references them yet.
It drops and recreates them rather than emptying them, so a DDL change (a new
merge_log verdict) reaches a store built by an older version.
"""

import json

# Every verdict identity_builder writes to merge_log; the CHECK is built from it.
MERGE_LOG_VERDICTS = ("merge", "split", "queued", "review", "blocked")

_DDL = (
    """CREATE TABLE IF NOT EXISTS ability_identity (
        identity_id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        is_uma INTEGER NOT NULL DEFAULT 0,
        uma_game_id TEXT,
        canonical_variant_id INTEGER NOT NULL,
        canonical_source TEXT NOT NULL CHECK (canonical_source IN ('family', 'uma', 'instance'))
    )""",
    """CREATE TABLE IF NOT EXISTS ability_variant (
        variant_id INTEGER PRIMARY KEY,
        identity_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        norm_key TEXT NOT NULL,
        prose TEXT NOT NULL,
        editions TEXT NOT NULL,
        source_kind TEXT NOT NULL CHECK (source_kind IN ('creature', 'family')),
        source_ref TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS ability_usage (
        usage_id INTEGER PRIMARY KEY,
        variant_id INTEGER NOT NULL,
        creature_game_id TEXT NOT NULL,
        creature_name TEXT NOT NULL,
        aonid INTEGER,
        edition TEXT,
        level INTEGER,
        slot TEXT NOT NULL,
        source_kind TEXT NOT NULL DEFAULT 'aon',
        needs_review INTEGER NOT NULL DEFAULT 0,
        raw_json TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS merge_log (
        merge_id INTEGER PRIMARY KEY,
        variant_a INTEGER NOT NULL,
        variant_b INTEGER,
        score REAL,
        method TEXT NOT NULL CHECK (method IN ('auto', 'llm', 'family', 'human')),
        model TEXT,
        reason TEXT,
        verdict TEXT NOT NULL CHECK (verdict IN ({", ".join(f"'{v}'" for v in MERGE_LOG_VERDICTS)}))
    )""",
    "CREATE INDEX IF NOT EXISTS ability_variant_identity ON ability_variant (identity_id)",
    "CREATE INDEX IF NOT EXISTS ability_usage_variant ON ability_usage (variant_id)",
    "CREATE INDEX IF NOT EXISTS ability_usage_creature ON ability_usage (creature_game_id)",
    "CREATE INDEX IF NOT EXISTS ability_identity_name ON ability_identity (name)",
)
TABLES = ("ability_identity", "ability_variant", "ability_usage", "merge_log")


def create_identity_tables(curs):
    for sql in _DDL:
        curs.execute(sql)


def replace_identity_tables(conn, plan):
    """Replace all four tables' rows with `plan` (from identity_builder.build), atomically."""
    with conn:
        curs = conn.cursor()
        # sqlite3 opens no implicit transaction before DDL: without this BEGIN the
        # DROPs autocommit and a failed insert loses the old tables.
        curs.execute("BEGIN")
        for t in TABLES:
            curs.execute(f"DROP TABLE IF EXISTS {t}")  # noqa: S608 (fixed table names)
        create_identity_tables(curs)
        curs.executemany(
            "INSERT INTO ability_identity VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    i["id"],
                    i["name"],
                    int(i["is_uma"]),
                    i["uma_game_id"],
                    i["canonical_variant_id"],
                    i["canonical_source"],
                )
                for i in plan["identities"]
            ],
        )
        curs.executemany(
            "INSERT INTO ability_variant VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    v["id"],
                    v["identity_id"],
                    v["name"],
                    v["norm_key"],
                    v["prose"],
                    json.dumps(sorted(v["editions"])),
                    v["source_kind"],
                    v["source_ref"],
                )
                for v in plan["variants"]
            ],
        )
        curs.executemany(
            "INSERT INTO ability_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'aon', ?, ?)",
            [
                (
                    u["id"],
                    u["variant_id"],
                    u["creature_game_id"],
                    u["creature"],
                    u["aonid"],
                    u["edition"],
                    u["level"],
                    u["slot"],
                    int(u["needs_review"]),
                    json.dumps(u["ab"], sort_keys=True, ensure_ascii=False),
                )
                for u in plan["usages"]
            ],
        )
        curs.executemany(
            "INSERT INTO merge_log VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (n, m["a"], m["b"], m["score"], m["method"], m["model"], m["reason"], m["verdict"])
                for n, m in enumerate(plan["merge_log"], 1)
            ],
        )
