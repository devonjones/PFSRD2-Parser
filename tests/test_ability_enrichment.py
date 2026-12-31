"""Tests for the ability enrichment pass."""

import copy
import json

import pytest

from pfsrd2 import ability_enrichment as ae
from pfsrd2.ability_enrichment import (
    _get_creature_metadata,
    _merge_enrichment,
    _walk_abilities,
    ability_enrichment_pass,
)
from pfsrd2.ability_identity import (
    ability_to_raw_json,
    compute_identity_hash,
)
from pfsrd2.enrichment.regex_extractor import extract_damage
from pfsrd2.sql.enrichment import (
    count_ability_records,
    fetch_abilities_for_creature,
    fetch_ability_by_hash,
    fetch_creatures_for_ability,
    get_enrichment_db_connection,
    mark_stale,
    update_enriched_json,
)


def _make_ability(name, text="", traits=None, action_type=None, frequency=None, effect=None):
    ability = {
        "type": "stat_block_section",
        "subtype": "ability",
        "ability_type": "offensive",
        "name": name,
    }
    if text:
        ability["text"] = text
    if traits:
        ability["traits"] = [{"name": t, "type": "trait"} for t in traits]
    if action_type:
        ability["action_type"] = {
            "type": "stat_block_section",
            "subtype": "action_type",
            "name": action_type,
        }
    if frequency:
        ability["frequency"] = frequency
    if effect:
        ability["effect"] = effect
    return ability


def _make_special_sense(name):
    return {
        "type": "stat_block_section",
        "subtype": "ability",
        "ability_type": "special_sense",
        "name": name,
    }


def _make_creature(name, aonid, level, traits, source, abilities):
    """Build a minimal creature struct with abilities in various locations."""
    auto_abilities = []
    reactive_abilities = []
    hp_auto_abilities = []
    interaction_abilities = []
    communication_abilities = []
    offensive_actions = []
    special_senses = []

    for ab_type, ability in abilities:
        if ab_type == "automatic":
            auto_abilities.append(ability)
        elif ab_type == "reactive":
            reactive_abilities.append(ability)
        elif ab_type == "hp_automatic":
            hp_auto_abilities.append(ability)
        elif ab_type == "interaction":
            interaction_abilities.append(ability)
        elif ab_type == "communication":
            communication_abilities.append(ability)
        elif ab_type == "special_sense":
            special_senses.append(ability)
        elif ab_type == "offensive":
            offensive_actions.append(
                {
                    "name": ability["name"],
                    "type": "stat_block_section",
                    "subtype": "offensive_action",
                    "offensive_action_type": "ability",
                    "ability": ability,
                }
            )

    struct = {
        "name": name,
        "aonid": aonid,
        "game-id": f"gid-{aonid}",
        "sources": [{"name": source, "type": "source"}],
        "stat_block": {
            "creature_type": {
                "level": level,
                "traits": [{"name": t, "type": "trait"} for t in traits],
            },
            "defense": {
                "automatic_abilities": auto_abilities,
                "reactive_abilities": reactive_abilities,
                "hitpoints": (
                    [{"automatic_abilities": hp_auto_abilities}] if hp_auto_abilities else []
                ),
            },
            "senses": {
                "special_senses": special_senses,
            },
            "statistics": {
                "languages": {
                    "communication_abilities": communication_abilities,
                },
            },
            "interaction_abilities": interaction_abilities,
            "offense": {
                "offensive_actions": offensive_actions,
            },
        },
    }
    return struct


class TestGetCreatureMetadata:
    def test_extracts_metadata(self):
        struct = _make_creature("Adult Black Dragon", 128, 11, ["Dragon", "Acid"], "Bestiary", [])
        meta = _get_creature_metadata(struct)
        assert meta["creature_game_id"] == "128"
        assert meta["creature_name"] == "Adult Black Dragon"
        assert meta["creature_level"] == 11
        assert meta["creature_traits"] == ["Dragon", "Acid"]
        assert meta["source_name"] == "Bestiary"


class TestWalkAbilities:
    def test_walks_all_ability_locations(self):
        auto = _make_ability("Frightful Presence")
        reactive = _make_ability("Attack of Opportunity")
        hp_auto = _make_ability("Negative Healing")
        interaction = _make_ability("Smoke Vision")
        communication = _make_ability("Telepathy")
        offensive = _make_ability("Breath Weapon", text="12d6 acid")
        darkvision = _make_special_sense("darkvision")

        struct = _make_creature(
            "Dragon",
            1,
            11,
            [],
            "Bestiary",
            [
                ("automatic", auto),
                ("reactive", reactive),
                ("hp_automatic", hp_auto),
                ("interaction", interaction),
                ("communication", communication),
                ("offensive", offensive),
                ("special_sense", darkvision),
            ],
        )
        results = list(_walk_abilities(struct))
        assert [(c, a["name"]) for c, a in results] == [
            ("automatic", "Frightful Presence"),
            ("reactive", "Attack of Opportunity"),
            ("hp_automatic", "Negative Healing"),
            ("interaction", "Smoke Vision"),
            ("communication", "Telepathy"),
            ("offensive", "Breath Weapon"),
            ("special_sense", "darkvision"),
        ]

    def test_walks_original_three_categories(self):
        """Backward compatibility — the original 3 categories still work."""
        auto = _make_ability("Frightful Presence")
        reactive = _make_ability("Attack of Opportunity")
        offensive = _make_ability("Breath Weapon", text="12d6 acid")

        struct = _make_creature(
            "Dragon",
            1,
            11,
            [],
            "Bestiary",
            [("automatic", auto), ("reactive", reactive), ("offensive", offensive)],
        )
        results = list(_walk_abilities(struct))
        categories = [c for c, _ in results]
        assert "automatic" in categories
        assert "reactive" in categories
        assert "offensive" in categories

    def test_skips_non_abilities(self):
        struct = {
            "stat_block": {
                "defense": {
                    "automatic_abilities": [
                        {"name": "Not Ability", "subtype": "something_else"},
                    ],
                },
                "offense": {
                    "offensive_actions": [
                        {
                            "name": "Melee",
                            "offensive_action_type": "attack",
                        },
                    ],
                },
            },
        }
        names = list(_walk_abilities(struct))
        assert names == []


class TestAbilityEnrichmentPass:
    @pytest.fixture
    def db(self):
        conn = get_enrichment_db_connection(db_path=":memory:")
        yield conn
        conn.close()

    def test_populates_db_on_first_run(self, db):
        breath = _make_ability(
            "Breath Weapon",
            text="12d6 acid damage",
            traits=["Acid", "Arcane"],
            action_type="Two Actions",
        )
        struct = _make_creature(
            "Adult Black Dragon", 128, 11, ["Dragon", "Acid"], "Bestiary", [("offensive", breath)]
        )

        ability_enrichment_pass(struct, conn=db)

        curs = db.cursor()
        counts = count_ability_records(curs)
        assert counts["total"] == 1
        # Inline enrichment now enriches on first run (regex extracts
        # "12d6 acid damage" → damage field)
        assert counts["unenriched"] == 0

        abilities = fetch_abilities_for_creature(curs, "128")
        assert len(abilities) == 1
        assert abilities[0]["name"] == "Breath Weapon"

    def test_deduplicates_shared_abilities(self, db):
        grab = _make_ability("Grab", text="The creature grabs.")

        struct1 = _make_creature("Goblin", 1, -1, ["Goblin"], "Bestiary", [("offensive", grab)])
        struct2 = _make_creature("Bugbear", 2, 2, ["Goblin"], "Bestiary", [("offensive", grab)])

        ability_enrichment_pass(struct1, conn=db)
        ability_enrichment_pass(struct2, conn=db)

        curs = db.cursor()
        counts = count_ability_records(curs)
        assert counts["total"] == 1

        identity_hash = compute_identity_hash(grab)
        record = fetch_ability_by_hash(curs, identity_hash)
        links = fetch_creatures_for_ability(curs, record["ability_id"])
        assert len(links) == 2
        creature_names = {l["creature_name"] for l in links}
        assert creature_names == {"Goblin", "Bugbear"}

    def test_different_text_creates_separate_records(self, db):
        breath_young = _make_ability("Breath Weapon", text="6d6 acid damage")
        breath_adult = _make_ability("Breath Weapon", text="12d6 acid damage")

        struct1 = _make_creature(
            "Young Dragon", 1, 5, [], "Bestiary", [("offensive", breath_young)]
        )
        struct2 = _make_creature(
            "Adult Dragon", 2, 11, [], "Bestiary", [("offensive", breath_adult)]
        )

        ability_enrichment_pass(struct1, conn=db)
        ability_enrichment_pass(struct2, conn=db)

        curs = db.cursor()
        counts = count_ability_records(curs)
        assert counts["total"] == 2

    def test_no_output_changes_on_first_run(self, db):
        """First run should not modify struct — just populates DB."""
        breath = _make_ability("Breath Weapon", text="12d6 acid")
        struct = _make_creature("Dragon", 1, 11, [], "Bestiary", [("offensive", breath)])

        before = json.dumps(struct, sort_keys=True)
        ability_enrichment_pass(struct, conn=db)
        after = json.dumps(struct, sort_keys=True)

        assert before == after

    def test_merges_enrichment_on_second_run(self, db):
        """Second run should merge enriched fields into ability."""
        breath = _make_ability(
            "Breath Weapon",
            text="12d6 acid damage in an 80-foot line (DC 30 basic Reflex save).",
        )
        struct = _make_creature("Dragon", 1, 11, [], "Bestiary", [("offensive", breath)])

        # First run: populate
        ability_enrichment_pass(struct, conn=db)

        # Simulate offline enrichment
        curs = db.cursor()
        identity_hash = compute_identity_hash(breath)
        record = fetch_ability_by_hash(curs, identity_hash)
        enriched = dict(breath)
        enriched["saving_throw"] = [
            {
                "type": "stat_block_section",
                "subtype": "save_dc",
                "text": "DC 30 basic Reflex save",
                "dc": 30,
                "save_type": "Ref",
                "basic": True,
            }
        ]
        enriched["area"] = {
            "type": "stat_block_section",
            "subtype": "area",
            "text": "80-foot line",
            "shape": "line",
            "size": 80,
            "unit": "feet",
        }
        update_enriched_json(
            curs, record["ability_id"], json.dumps(enriched, sort_keys=True), 1, "regex"
        )
        db.commit()

        # Second run: should merge enrichment into ability
        breath2 = _make_ability(
            "Breath Weapon",
            text="12d6 acid damage in an 80-foot line (DC 30 basic Reflex save).",
        )
        struct2 = _make_creature("Dragon", 1, 11, [], "Bestiary", [("offensive", breath2)])
        ability_enrichment_pass(struct2, conn=db)

        # Check ability got enriched
        oa = struct2["stat_block"]["offense"]["offensive_actions"][0]
        ab = oa["ability"]
        assert "saving_throw" in ab
        assert ab["saving_throw"][0]["dc"] == 30
        assert "area" in ab
        assert ab["area"][0]["shape"] == "line"
        # Text should be untouched
        assert ab["text"] == breath["text"]

    def test_does_not_overwrite_existing_fields(self, db):
        """Enrichment should not overwrite fields already on the ability."""
        breath = _make_ability(
            "Breath Weapon",
            text="12d6 acid damage",
            frequency="once per day",
        )
        struct = _make_creature("Dragon", 1, 11, [], "Bestiary", [("offensive", breath)])

        # Populate
        ability_enrichment_pass(struct, conn=db)

        # Enrich with a different frequency
        curs = db.cursor()
        identity_hash = compute_identity_hash(breath)
        record = fetch_ability_by_hash(curs, identity_hash)
        enriched = dict(breath)
        enriched["frequency"] = "1d4 rounds"  # different from original
        update_enriched_json(
            curs, record["ability_id"], json.dumps(enriched, sort_keys=True), 1, "regex"
        )
        db.commit()

        # Re-run
        breath2 = _make_ability(
            "Breath Weapon",
            text="12d6 acid damage",
            frequency="once per day",
        )
        struct2 = _make_creature("Dragon", 1, 11, [], "Bestiary", [("offensive", breath2)])
        ability_enrichment_pass(struct2, conn=db)

        oa = struct2["stat_block"]["offense"]["offensive_actions"][0]
        ab = oa["ability"]
        # Original frequency preserved
        assert ab["frequency"] == "once per day"

    def test_merges_additional_dcs(self, db):
        """Enrichment should add new DCs not already on the ability."""
        # Ability already has one DC from parser (single object)
        breath = _make_ability(
            "Chill Breath",
            text="7d6 cold damage (DC 36 basic Reflex save). Escape DC 36.",
        )
        # Simulate parser having already set saving_throw as single object
        breath["saving_throw"] = {
            "type": "stat_block_section",
            "subtype": "save_dc",
            "text": "DC 36 Reflex",
            "dc": 36,
            "save_type": "Ref",
        }
        struct = _make_creature("Frost Giant", 1, 14, [], "Bestiary", [("offensive", breath)])

        ability_enrichment_pass(struct, conn=db)

        # Enrich with two DCs — one matching parser's, one new
        curs = db.cursor()
        identity_hash = compute_identity_hash(breath)
        record = fetch_ability_by_hash(curs, identity_hash)
        enriched = dict(breath)
        enriched["saving_throw"] = [
            {
                "type": "stat_block_section",
                "subtype": "save_dc",
                "text": "DC 36 basic Reflex save",
                "dc": 36,
                "save_type": "Ref",
                "basic": True,
            },
            {
                "type": "stat_block_section",
                "subtype": "save_dc",
                "text": "DC 36",
                "dc": 36,
            },  # Escape DC, no save_type
        ]
        update_enriched_json(
            curs, record["ability_id"], json.dumps(enriched, sort_keys=True), 1, "regex"
        )
        db.commit()

        # Re-run with same ability
        breath2 = _make_ability(
            "Chill Breath",
            text="7d6 cold damage (DC 36 basic Reflex save). Escape DC 36.",
        )
        breath2["saving_throw"] = {
            "type": "stat_block_section",
            "subtype": "save_dc",
            "text": "DC 36 Reflex",
            "dc": 36,
            "save_type": "Ref",
        }
        struct2 = _make_creature("Frost Giant", 1, 14, [], "Bestiary", [("offensive", breath2)])
        ability_enrichment_pass(struct2, conn=db)

        oa = struct2["stat_block"]["offense"]["offensive_actions"][0]
        ab = oa["ability"]
        # Should now be a list with both DCs
        assert isinstance(ab["saving_throw"], list)
        assert len(ab["saving_throw"]) == 2
        dcs = {(s["dc"], s.get("save_type")) for s in ab["saving_throw"]}
        assert (36, "Ref") in dcs
        assert (36, None) in dcs  # Escape DC (bare, no save_type)

    def test_stale_enrichment_not_applied(self, db):
        """Stale enrichments should not be applied."""
        breath = _make_ability("Breath Weapon", text="12d6 acid damage")
        struct = _make_creature("Dragon", 1, 11, [], "Bestiary", [("offensive", breath)])

        ability_enrichment_pass(struct, conn=db)

        # Enrich then mark stale
        curs = db.cursor()
        identity_hash = compute_identity_hash(breath)
        record = fetch_ability_by_hash(curs, identity_hash)
        enriched = dict(breath)
        enriched["saving_throw"] = [{"dc": 30}]
        update_enriched_json(
            curs, record["ability_id"], json.dumps(enriched, sort_keys=True), 1, "regex"
        )
        from pfsrd2.sql.enrichment import mark_stale

        mark_stale(curs, record["ability_id"], record["raw_json"])
        db.commit()

        # Re-run — stale should not be applied
        breath2 = _make_ability("Breath Weapon", text="12d6 acid damage")
        struct2 = _make_creature("Dragon", 1, 11, [], "Bestiary", [("offensive", breath2)])
        ability_enrichment_pass(struct2, conn=db)

        oa = struct2["stat_block"]["offense"]["offensive_actions"][0]
        ab = oa["ability"]
        assert "saving_throw" not in ab


class TestDriftClassification:
    """Oscillation fix (PR #121): links/whitespace drift refreshes without
    staling; hash-excluded mechanics drift still stales."""

    def _struct(self, links):
        return {
            "name": "T",
            "monster_template": {},
            "sections": [],
            "abilities_holder": [
                {
                    "name": "Inhabit Object",
                    "subtype": "ability",
                    "type": "stat_block_section",
                    "text": "The ghost possesses an object within 20 feet.",
                    "action_type": {
                        "name": "One Action",
                        "subtype": "action_type",
                        "type": "stat_block_section",
                    },
                    "links": links,
                }
            ],
        }

    def test_links_drift_oscillation_does_not_stale(self, monkeypatch):
        from pfsrd2 import ability_enrichment as ae
        from pfsrd2.ability_identity import compute_identity_hash
        from pfsrd2.sql.enrichment import (
            fetch_ability_by_hash,
            get_enrichment_db_connection,
            update_enriched_json,
        )

        monkeypatch.setattr(ae, "_inline_enrich", False)
        conn = get_enrichment_db_connection(db_path=":memory:")
        try:
            curs = conn.cursor()
            ab_a = self._struct(
                [{"name": "x", "game-obj": "MonsterFamilies", "aonid": 4, "type": "link"}]
            )["abilities_holder"]
            ab_b = self._struct([{"name": "x", "game-obj": "Rituals", "aonid": 1, "type": "link"}])[
                "abilities_holder"
            ]
            # edition-specific trait link aonids: nested "link" (singular)
            # inside trait objects, not the ability-level "links" array
            # (legacy auditory=541, remastered=16 — the Screaming Skull case)
            for ab, aonid in ((ab_a, 541), (ab_b, 16)):
                ab[0]["traits"] = [
                    {
                        "name": "auditory",
                        "subtype": "trait",
                        "type": "stat_block_section",
                        "link": {
                            "name": "auditory",
                            "aonid": aonid,
                            "game-obj": "Traits",
                            "type": "link",
                        },
                    }
                ]
            h = compute_identity_hash(ab_a[0])

            ae._enrich_abilities(list(ab_a), conn)  # insert
            row = fetch_ability_by_hash(curs, h)
            update_enriched_json(curs, row["ability_id"], '{"frequency": "1d4 rounds"}', 2, "regex")

            # source B parses: links differ, identity same -> no stale, merge live
            b = list(ab_b)
            ae._enrich_abilities(b, conn)
            row = fetch_ability_by_hash(curs, h)
            assert row["stale"] == 0
            assert b[0].get("frequency") == "1d4 rounds"

            # source A parses again: still no stale (the old oscillation)
            a = list(ab_a)
            ae._enrich_abilities(a, conn)
            assert fetch_ability_by_hash(curs, h)["stale"] == 0
            assert a[0].get("frequency") == "1d4 rounds"
        finally:
            conn.close()

    def _errata(self):
        ab = self._struct([])["abilities_holder"]
        ab[0]["saving_throw"] = [
            {"dc": 26, "save_type": "Will", "subtype": "save_dc", "type": "stat_block_section"}
        ]
        return ab

    def test_mechanics_drift_on_unenriched_record_does_not_stale(self, monkeypatch):
        """PFSRD2-Parser-xr73: creatures sharing a never-enriched record with
        different mechanics flipped it stale on every parse. With no
        enriched_json there is nothing to invalidate: refresh the raw only."""
        monkeypatch.setattr(ae, "_inline_enrich", False)
        conn = get_enrichment_db_connection(db_path=":memory:")
        try:
            curs = conn.cursor()
            base = self._struct([])["abilities_holder"]
            h = compute_identity_hash(base[0])
            ae._enrich_abilities(list(base), conn)
            assert fetch_ability_by_hash(curs, h)["enriched_json"] is None

            errata = self._errata()
            ae._enrich_abilities(list(errata), conn)
            row = fetch_ability_by_hash(curs, h)
            assert row["stale"] == 0
            assert row["raw_json"] == ability_to_raw_json(errata[0])

            # and back again: the old oscillation, still no stale
            ae._enrich_abilities(list(self._struct([])["abilities_holder"]), conn)
            assert fetch_ability_by_hash(curs, h)["stale"] == 0
        finally:
            conn.close()

    def test_unenriched_record_keeps_existing_stale_flag(self, monkeypatch):
        """The guard only stops NEW staling; a flag already set is not cleared."""
        monkeypatch.setattr(ae, "_inline_enrich", False)
        conn = get_enrichment_db_connection(db_path=":memory:")
        try:
            curs = conn.cursor()
            base = self._struct([])["abilities_holder"]
            h = compute_identity_hash(base[0])
            ae._enrich_abilities(list(base), conn)
            row = fetch_ability_by_hash(curs, h)
            mark_stale(curs, row["ability_id"], row["raw_json"])

            ae._enrich_abilities(list(self._errata()), conn)
            assert fetch_ability_by_hash(curs, h)["stale"] == 1
        finally:
            conn.close()

    def test_creature_pass_unenriched_mechanics_drift_does_not_stale(self, monkeypatch):
        """On the creature path drift lands on each creature's own usage row;
        the shared record is neither restaled nor rewritten (xr73 stage 1)."""
        monkeypatch.setattr(ae, "_inline_enrich", False)
        conn = get_enrichment_db_connection(db_path=":memory:")
        try:
            a = _make_ability("Venom Spit", text="The creature spits venom.")
            ability_enrichment_pass(
                _make_creature("Snake", 1, 3, [], "Bestiary", [("offensive", a)]), conn=conn
            )
            b = _make_ability("Venom Spit", text="The creature spits venom.")
            b["saving_throw"] = [{"dc": 19, "save_type": "Fort"}]
            ability_enrichment_pass(
                _make_creature("Viper", 2, 5, [], "Bestiary", [("offensive", b)]), conn=conn
            )
            curs = conn.cursor()
            row = fetch_ability_by_hash(curs, compute_identity_hash(a))
            assert row["enriched_json"] is None
            assert row["stale"] == 0
            assert row["raw_json"] == ability_to_raw_json(a)
            curs.execute("SELECT raw_json, stale FROM ability_usage_enrichment ORDER BY raw_json")
            usages = curs.fetchall()
            assert sorted(u["raw_json"] for u in usages) == sorted(
                [ability_to_raw_json(a), ability_to_raw_json(b)]
            )
            assert all(u["stale"] == 0 for u in usages)
        finally:
            conn.close()

    def test_unenriched_drift_still_retries_inline_enrichment(self, monkeypatch):
        """Not staling must not starve the record: the parse path re-tries
        inline enrichment on any record without enriched_json."""
        calls = []
        monkeypatch.setattr(ae, "_try_inline_enrich", lambda curs, aid, raw: calls.append(aid))
        conn = get_enrichment_db_connection(db_path=":memory:")
        try:
            ae._enrich_abilities(list(self._struct([])["abilities_holder"]), conn)
            ae._enrich_abilities(list(self._errata()), conn)
            assert len(calls) == 2
            h = compute_identity_hash(self._errata()[0])
            assert fetch_ability_by_hash(conn.cursor(), h)["stale"] == 0
        finally:
            conn.close()

    def test_mechanics_drift_still_stales(self, monkeypatch):
        from pfsrd2 import ability_enrichment as ae
        from pfsrd2.ability_identity import compute_identity_hash
        from pfsrd2.sql.enrichment import (
            fetch_ability_by_hash,
            get_enrichment_db_connection,
            update_enriched_json,
        )

        monkeypatch.setattr(ae, "_inline_enrich", False)
        conn = get_enrichment_db_connection(db_path=":memory:")
        try:
            curs = conn.cursor()
            base = self._struct([])["abilities_holder"]
            h = compute_identity_hash(base[0])
            ae._enrich_abilities(list(base), conn)
            row = fetch_ability_by_hash(curs, h)
            update_enriched_json(
                curs, row["ability_id"], '{"saving_throw": [{"dc": 24}]}', 2, "regex"
            )

            # errata: hash-excluded mechanics field changes (addon-line DC)
            errata = self._struct([])["abilities_holder"]
            errata[0]["saving_throw"] = [
                {"dc": 26, "save_type": "Will", "subtype": "save_dc", "type": "stat_block_section"}
            ]
            e = list(errata)
            ae._enrich_abilities(e, conn)
            row = fetch_ability_by_hash(curs, h)
            assert row["stale"] == 1
            # stale gate: outdated DC 24 copy must NOT merge in
            dcs = [sd.get("dc") for sd in e[0].get("saving_throw", [])]
            assert 24 not in dcs
        finally:
            conn.close()


def test_an_amount_the_parser_already_read_is_not_added_again():
    # Rezatha's Swallow Whole: the parsed entries have fields the reader's lack (mlki)
    text = "Large, 2d10+8 bludgeoning damage plus 3d6 fire, Rupture 30"
    parsed = [
        {"formula": "2d10+8", "damage_type": "bludgeoning", "damage_word": True},
        {"formula": "3d6", "damage_type": "fire", "joiner": "plus"},
    ]
    read = extract_damage(text)
    assert [d["formula"] for d in read] == ["2d10+8", "3d6"]
    ability = {"name": "Swallow Whole", "text": text, "damage": copy.deepcopy(parsed)}
    _merge_enrichment(ability, json.dumps({"damage": read}))
    assert ability["damage"] == parsed


def test_a_stored_flat_check_dc_gets_its_type_on_merge():
    """yu17: Elite and Weak leave only a DC marked Flat Check as printed."""
    ability = {
        "text": "The flat check to stop the bleeding starts at DC 20.",
        "effect": "The target must succeed at a DC 16 secret flat check, or DC 25.",
    }
    saves = [
        {"dc": 20},
        {"dc": 16},
        {"dc": 25},
        {"dc_text": "varies"},
        {"dc": 20, "save_type": "Will"},
    ]
    _merge_enrichment(ability, json.dumps({"saving_throw": saves}))
    assert [s.get("save_type") for s in ability["saving_throw"]] == [
        "Flat Check",
        "Flat Check",
        None,
        None,
        "Will",
    ]


def test_a_single_save_the_parser_wrote_gets_its_type_too():
    ability = {"text": "The flat check starts at DC 20.", "saving_throw": {"dc": 20}}
    _merge_enrichment(ability, "{}")
    assert ability["saving_throw"] == {"dc": 20, "save_type": "Flat Check"}


def test_a_flat_check_dc_given_as_a_formula_has_no_number():
    """Loreavor's Reconstruct Spell: 5 is a term of the DC, not the DC (yu17)."""
    formula = "DC equal to 5 + the level of the spell it is attempting to cast"
    ability = {
        "effect": f"the loreavor must succeed at a flat check with a {formula}; on a failure"
    }
    _merge_enrichment(ability, json.dumps({"saving_throw": [{"text": "DC 5", "dc": 5}]}))
    assert ability["saving_throw"] == [{"text": formula, "save_type": "Flat Check"}]


FIRST_FAITHFUL = (
    "the targeted PC must immediately attempt a Will save to resist the curse's effects. The "
    "DC of this save is equal to 27 minus the Curse Countdown's current value."
)


@pytest.mark.parametrize("field", ["text", "effect"])
@pytest.mark.parametrize("stored_type", [{}, {"save_type": "Will"}])
def test_a_save_dc_given_as_a_formula_has_no_number(field, stored_type):
    """The First Faithful's Refocus Curse: 27 is a term of the DC, not the DC (kbd1)."""
    ability = {field: FIRST_FAITHFUL}
    save = {"subtype": "save_dc", "text": "DC 27", "dc": 27, **stored_type}
    _merge_enrichment(ability, json.dumps({"saving_throw": [save]}))
    assert ability["saving_throw"] == [
        {
            "subtype": "save_dc",
            "text": "DC of this save is equal to 27 minus the Curse Countdown's current value",
            "save_type": "Will",
        }
    ]


def test_a_formula_leaves_the_other_saves_as_they_are():
    saves = [
        {"dc": 25, "text": "DC 25"},
        {"dc": 27, "text": "DC 27 Fortitude", "save_type": "Fort"},
        {"text": "varies"},
    ]
    ability = {"text": FIRST_FAITHFUL}
    _merge_enrichment(ability, json.dumps({"saving_throw": [*saves, {"dc": 27, "text": "DC 27"}]}))
    formula = "DC of this save is equal to 27 minus the Curse Countdown's current value"
    assert ability["saving_throw"] == [*saves, {"text": formula, "save_type": "Will"}]
