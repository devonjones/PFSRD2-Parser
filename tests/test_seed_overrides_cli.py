"""Subprocess tests for the pf2_seed_change_overrides CLI exit-code contract.

The exit code is the enforcement mechanism that keeps stale overrides from
being silently skipped in the cold-start cycle (docs/enrichment-process.md
Phase 5 requires exit 0). These tests drive the real CLI against a temp DB
via the PFSRD2_ENRICHMENT_DB env var so the developer's ~/.pfsrd2 is never
touched.
"""

import json
import os
import subprocess
import sys

from pfsrd2.change_identity import compute_change_hash
from pfsrd2.enrichment.overrides import load_overrides
from pfsrd2.sql.enrichment import (
    get_enrichment_db_connection,
    insert_ability_record,
    insert_change_record,
)

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")
CLI = os.path.join(REPO_ROOT, "bin", "pf2_seed_change_overrides")


def _run_cli(db_path):
    # A real run in a scratch HOME: it may create its own pfsrd2.db there, never in ~/.pfsrd2.
    env = dict(os.environ, PFSRD2_ENRICHMENT_DB=str(db_path), HOME=str(db_path.parent))
    env.pop("PYTEST_CURRENT_TEST", None)
    return subprocess.run(
        [sys.executable, CLI],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _populate_records(db_path, change_overrides, ability_overrides, field_overrides=()):
    """Insert a matching raw record for each override so seeding can hit."""
    env_backup = os.environ.get("PFSRD2_ENRICHMENT_DB")
    os.environ["PFSRD2_ENRICHMENT_DB"] = str(db_path)
    try:
        conn = get_enrichment_db_connection()
        try:
            curs = conn.cursor()
            seen_hashes = set()
            for ov in change_overrides:
                identity_hash = compute_change_hash(
                    ov["source_name"], ov["source_type"], ov["change_text"]
                )
                # overrides and quarantines may share a record (effect-less
                # override + quarantine reason on the same rules text)
                if identity_hash in seen_hashes:
                    continue
                seen_hashes.add(identity_hash)
                insert_change_record(
                    curs,
                    ov["source_name"],
                    ov["source_type"],
                    identity_hash,
                    json.dumps({"text": ov["change_text"]}),
                )
            for i, ov in enumerate(ability_overrides):
                # Text-keyed pins share names and match on the exact text.
                raw = {"name": ov["name"]}
                if ov.get("text"):
                    raw["text"] = ov["text"]
                insert_ability_record(curs, ov["name"], f"hash-{i}", json.dumps(raw))
            for i, ov in enumerate(field_overrides):
                # Field overrides match on name AND exact text; names repeat.
                raw = json.dumps({"name": ov["name"], "text": ov["text"]})
                insert_ability_record(curs, ov["name"], f"fields-{i}", raw)
            conn.commit()
        finally:
            conn.close()
    finally:
        if env_backup is None:
            del os.environ["PFSRD2_ENRICHMENT_DB"]
        else:
            os.environ["PFSRD2_ENRICHMENT_DB"] = env_backup


class TestDBPathEnvOverride:
    def test_env_var_set_overrides_path(self, monkeypatch, tmp_path):
        from pfsrd2.sql import enrichment

        override = str(tmp_path / "other.db")
        monkeypatch.setenv(enrichment.DB_PATH_ENV_VAR, override)
        assert enrichment._get_db_path() == override

    def test_env_var_unset_uses_default(self, monkeypatch):
        from pfsrd2.sql import enrichment

        monkeypatch.delenv(enrichment.DB_PATH_ENV_VAR, raising=False)
        monkeypatch.delenv("PYTEST_CURRENT_TEST")  # resolve as outside pytest; opens nothing
        monkeypatch.setenv(enrichment.LIVE_STORES_ENV_VAR, "1")
        assert enrichment._get_db_path().endswith(os.path.join(".pfsrd2", enrichment.DB_NAME))

    def test_env_var_empty_string_behaves_as_unset(self, monkeypatch):
        # Pin the truthiness check: an empty override must not redirect the
        # DB to the current directory.
        from pfsrd2.sql import enrichment

        monkeypatch.setenv(enrichment.DB_PATH_ENV_VAR, "")
        monkeypatch.delenv("PYTEST_CURRENT_TEST")  # resolve as outside pytest; opens nothing
        monkeypatch.setenv(enrichment.LIVE_STORES_ENV_VAR, "1")
        assert enrichment._get_db_path().endswith(os.path.join(".pfsrd2", enrichment.DB_NAME))

    def test_override_announces_on_stderr(self, monkeypatch, tmp_path, capsys):
        # A leaked/typo'd override silently creating a fresh empty DB is the
        # failure mode — the redirect must be visible.
        from pfsrd2.sql import enrichment

        monkeypatch.setenv(enrichment.DB_PATH_ENV_VAR, str(tmp_path / "o.db"))
        enrichment._get_db_path()
        assert enrichment.DB_PATH_ENV_VAR in capsys.readouterr().err


class TestSeedCLIExitCodes:
    def test_stale_overrides_exit_nonzero(self, tmp_path):
        # Fresh migrated DB with no change records: every committed change
        # override misses, and abilities miss too — the CLI must exit 1 and
        # name the stale entries on stderr.
        db_path = tmp_path / "enrichment.db"
        result = _run_cli(db_path)
        assert result.returncode == 1, result.stdout + result.stderr
        assert "stale overrides" in result.stderr
        # Every change override AND quarantine should be listed as a miss.
        expected = len(load_overrides("change_overrides.json")) + len(
            load_overrides("change_overrides.json", key="quarantines")
        )
        assert expected == result.stderr.count("  change: ")

    def test_a_stale_field_override_alone_exits_nonzero(self, tmp_path):
        # Every other override matches; only the field overrides' text is gone.
        # Leech is also a category override, so staging that one stages its text.
        db_path = tmp_path / "enrichment.db"
        abilities = load_overrides("ability_overrides.json")
        _populate_records(
            db_path,
            load_overrides("change_overrides.json")
            + load_overrides("change_overrides.json", key="quarantines"),
            abilities,
        )
        staged = {(ov["name"], ov.get("text")) for ov in abilities}
        fields = load_overrides("ability_overrides.json", key="fields")
        stale = [ov["name"] for ov in fields if (ov["name"], ov["text"]) not in staged]
        assert stale
        result = _run_cli(db_path)
        assert result.returncode == 1, result.stdout + result.stderr
        missed = [ln for ln in result.stderr.splitlines() if ln.startswith("  ability: ")]
        assert missed == [f"  ability: {name!r}" for name in stale]

    def test_clean_seed_exits_zero(self, tmp_path):
        # With a matching record staged for every committed override, the CLI
        # seeds cleanly and exits 0.
        db_path = tmp_path / "enrichment.db"
        change_overrides = load_overrides("change_overrides.json")
        quarantines = load_overrides("change_overrides.json", key="quarantines")
        ability_overrides = load_overrides("ability_overrides.json")
        field_overrides = load_overrides("ability_overrides.json", key="fields")
        _populate_records(
            db_path, change_overrides + quarantines, ability_overrides, field_overrides
        )

        result = _run_cli(db_path)
        assert result.returncode == 0, result.stdout + result.stderr
        assert (
            f"Change overrides seeded: {len(change_overrides)}/{len(change_overrides)}"
            in result.stdout
        )

        # Idempotency at the CLI level: a second run is still clean.
        result2 = _run_cli(db_path)
        assert result2.returncode == 0, result2.stdout + result2.stderr
