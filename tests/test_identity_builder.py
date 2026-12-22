"""Identity builder (PFSRD2-Parser-xr73): rules R1-R12, the tables and the CLI."""

import ast
import collections
import gzip
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import sys

import pytest

import pfsrd2.identity_builder as ib
from pfsrd2.ability_identity import ability_prose, family_words, route
from pfsrd2.data import get_data
from pfsrd2.identity_builder import (
    JUDGE_VERDICTS,
    VERDICTS_FILE,
    build,
    compact_verdicts,
    load_corpus,
    load_verdicts,
    norm_hash,
)
from pfsrd2.sql.enrichment.identity import MERGE_LOG_VERDICTS, TABLES, replace_identity_tables

FAM = frozenset({"dragon", "graveknight", "clockwork"})


def usage(creature, name, text, aonid, edition="remastered", family=None, **ab):
    ab = {"name": name, "type": "stat_block_section", "subtype": "ability", "text": text, **ab}
    return {
        "creature": creature,
        "creature_game_id": f"gid-{creature}",
        "aonid": aonid,
        "edition": edition,
        "level": 5,
        "family_aonid": family,
        "slot": "0:automatic",
        "name": name.lower(),
        "ab": ab,
        "prose": ability_prose(ab),
    }


def family(name, aonid, abilities, edition="remastered", alternate=None):
    return {
        aonid: {
            "name": name,
            "edition": edition,
            "alternate_aonid": alternate,
            "abilities": {
                n.lower(): {"name": n, "subtype": "ability", "text": t}
                for n, t in abilities.items()
            },
        }
    }


def identity_of(plan, creature, name):
    vid = next(
        u["variant_id"] for u in plan["usages"] if u["creature"] == creature and u["name"] == name
    )
    iid = next(v["identity_id"] for v in plan["variants"] if v["id"] == vid)
    return next(i for i in plan["identities"] if i["id"] == iid)


def canonical_prose(plan, ident):
    return next(v["prose"] for v in plan["variants"] if v["id"] == ident["canonical_variant_id"])


WIND_UP = "For a clockwork to act, it must be wound with a unique key by another creature."


class TestCanonicalRules:
    def test_r5_r3_short_form_joins_its_family_and_takes_family_text(self):
        fams = family("Clockwork", 10, {"Wind-Up": WIND_UP})
        us = [usage("Clockwork Mage", "Wind-Up", "24 hours, DC 26, standby", 1, family=10)]
        plan = build(us, fams, FAM, {})
        ident = identity_of(plan, "Clockwork Mage", "wind-up")
        assert ident["canonical_source"] == "family"
        assert canonical_prose(plan, ident) == WIND_UP
        assert not plan["usages"][0]["needs_review"]

    def test_r1_legacy_and_remastered_family_copies_are_one_identity_remastered_wins(self):
        # the legacy copy has the HIGHER id: edition, not id, must decide
        fams = {
            **family("Graveknight", 500, {"Rejuvenation": "Legacy text."}, "legacy", 423),
            **family("Graveknight", 423, {"Rejuvenation": "Remastered text."}, "remastered", 500),
        }
        us = [
            usage("Korog", "Rejuvenation", "", 5, "legacy", family=500),
            usage("Graveknight Warmaster", "Rejuvenation", "", 6, family=423),
        ]
        plan = build(us, fams, FAM, {})
        a = identity_of(plan, "Korog", "rejuvenation")
        assert a == identity_of(plan, "Graveknight Warmaster", "rejuvenation")
        assert canonical_prose(plan, a) == "Remastered text."

    def test_r1_between_two_remastered_family_copies_the_newer_wins(self):
        fams = {
            **family("Graveknight", 423, {"Rejuvenation": "Older text."}, alternate=500),
            **family("Graveknight", 500, {"Rejuvenation": "Newer text."}, alternate=423),
        }
        plan = build([usage("Korog", "Rejuvenation", "", 5, family=423)], fams, FAM, {})
        assert canonical_prose(plan, identity_of(plan, "Korog", "rejuvenation")) == "Newer text."

    def test_one_wording_in_two_families_keeps_the_families_apart(self):
        # a lich and a ghost both list Rejuvenation with no text of their own
        fams = {
            **family("Lich", 10, {"Rejuvenation": "The phylactery rebuilds the lich."}),
            **family("Ghost", 20, {"Rejuvenation": "The ghost returns to its haunt."}),
        }
        us = [
            usage("Lich", "Rejuvenation", "", 1, family=10),
            usage("Ghost", "Rejuvenation", "", 2, family=20),
        ]
        plan = build(us, fams, FAM, {})
        assert identity_of(plan, "Lich", "rejuvenation") != identity_of(
            plan, "Ghost", "rejuvenation"
        )

    def test_r3_short_form_without_family_needs_review(self):
        plan = build([usage("Lich", "Siphon Life", "DC 34", 1)], {}, FAM, {})
        assert plan["usages"][0]["needs_review"]
        assert plan["counts"]["needs_review"] == 1

    def test_r4_newest_remastered_instance_is_canonical(self):
        us = [
            usage(
                "Hodag", "Trackless", "The DCs of checks to Track a hodag are increased by 10.", 900
            ),
            usage(
                "Kaava",
                "Trackless",
                "The DCs of checks to Track a kaava are increased by 10 now.",
                50,
            ),
            usage(
                "Old",
                "Trackless",
                "The DCs of checks to Track an old are increased by 10 again.",
                999,
                "legacy",
            ),
        ]
        plan = build(us, {}, FAM, {})
        ident = identity_of(plan, "Hodag", "trackless")
        assert (
            ident
            == identity_of(plan, "Old", "trackless")
            == identity_of(plan, "Kaava", "trackless")
        )
        assert ident["canonical_source"] == "instance"
        assert "hodag" in canonical_prose(plan, ident)  # remastered beats the higher legacy id


GAZE = "The hag gazes upon a creature, afflicting it with doom, with a result depending on its Will save."
DEMORALIZE = "The griffon turns its head to stare down the triggering creature and attempts to Demoralize it."


def test_r1_links_family_copies_even_with_no_creature_using_them():
    fams = {
        **family("Graveknight", 500, {"Rejuvenation": "Legacy words."}, "legacy", 423),
        **family("Graveknight", 423, {"Rejuvenation": "New words."}, "remastered", 500),
    }
    plan = build([], fams, FAM, {})
    assert len({v["identity_id"] for v in plan["variants"]}) == 1


TRACKLESS = "The DCs of checks to Track the creature are increased by 10."


def test_real_text_still_merges_across_families_that_do_not_define_it():
    # Draconic Frenzy: dragons of two families, neither family lists the ability
    fams = {**family("Arcane Dragons", 10, {"Other": "x."}), **family("Primal Dragons", 20, {})}
    frenzy = "The dragon makes two Claw Strikes and one Wing Strike in any order."
    us = [
        usage("A", "Draconic Frenzy", frenzy, 1, family=10),
        usage("B", "Draconic Frenzy", frenzy + " Truly.", 2, family=20),
    ]
    plan = build(us, fams, FAM, {})
    assert identity_of(plan, "A", "draconic frenzy") == identity_of(plan, "B", "draconic frenzy")
    assert plan["counts"]["auto_merge"] == 2


CLAW = "If the creature had hands, it gains a claw Strike that deals slashing damage and is agile."
VULN = "The creature has weakness to cold iron equal to half its level."


def test_r7_two_families_with_close_text_share_one_identity_and_their_creatures_follow():
    fams = {
        **family("Ghoul", 10, {"Claws": CLAW}),
        **family("Vampire", 20, {"Claws": CLAW + " Truly."}),
    }
    us = [usage("Ghast", "Claws", "", 1, family=10), usage("Moroi", "Claws", "", 2, family=20)]
    plan = build(us, fams, FAM, {})
    assert identity_of(plan, "Ghast", "claws") == identity_of(plan, "Moroi", "claws")
    assert plan["counts"]["family_auto_merge"] == 1


def test_r7_scores_one_copy_per_family_after_r1():
    fams = {
        **family("Graveknight", 500, {"Claws": CLAW}, "legacy", 423),
        **family("Graveknight", 423, {"Claws": CLAW}, "remastered", 500),
        **family("Ghoul", 10, {"Claws": CLAW}),
    }
    plan = build([], fams, FAM, {})
    assert plan["counts"]["family_auto_merge"] == 1
    assert len({v["identity_id"] for v in plan["variants"]}) == 1


def test_r7_unrelated_family_text_waits_for_a_verdict_and_follows_it():
    fams = {
        **family("Lich", 10, {"Rejuvenation": "The phylactery rebuilds the lich."}),
        **family("Ghost", 20, {"Rejuvenation": "The ghost returns to its haunt."}),
    }
    plan = build([], fams, FAM, {})
    assert plan["counts"]["family_queued"] == 2  # each family asks; one verdict answers both
    key = ("rejuvenation", frozenset(norm_hash(v["norm_key"]) for v in plan["variants"]))
    for verdict, asked, n in (("merge", 1, 1), ("split", 2, 2)):
        plan = build([], fams, FAM, {key: (verdict, "r", "m")})
        assert plan["counts"][f"family_llm_{verdict}"] == asked
        assert len({v["identity_id"] for v in plan["variants"]}) == n


def test_r7_scores_one_copy_per_family_even_when_nothing_merges():
    fams = {
        **family("Graveknight", 500, {"Claws": CLAW}, "legacy", 423),
        **family("Graveknight", 423, {"Claws": CLAW}, "remastered", 500),
        **family("Lich", 10, {"Claws": "The phylactery rebuilds the lich overnight."}),
    }
    assert build([], fams, FAM, {})["counts"]["family_queued"] == 2


def test_r7_scores_the_remastered_copy_of_a_family():
    # legacy Graveknight text matches the Ghoul; the remastered text does not
    fams = {
        **family("Graveknight", 500, {"Claws": CLAW}, "legacy", 423),
        **family("Graveknight", 423, {"Claws": "Its gauntlets burn."}, "remastered", 500),
        **family("Ghoul", 900, {"Claws": CLAW}),  # scored after the Graveknight
    }
    counts = build([], fams, FAM, {})["counts"]
    assert (counts["family_queued"], counts["family_auto_merge"]) == (1, 1)


def test_r7_scores_the_newer_of_two_remastered_copies():
    # the older copy's text matches the Ghoul; the newer one's does not
    fams = {
        **family("Graveknight", 423, {"Claws": CLAW}, alternate=500),
        **family("Graveknight", 500, {"Claws": "Its gauntlets burn."}, alternate=423),
        **family("Ghoul", 900, {"Claws": CLAW}),
    }
    counts = build([], fams, FAM, {})["counts"]
    assert (counts["family_queued"], counts["family_auto_merge"]) == (1, 1)


def test_r7_does_not_score_a_short_family_form():
    fams = {
        **family("Ghoul", 10, {"Claws": "1d6 slashing"}),
        **family("Vampire", 20, {"Claws": "1d8"}),
    }
    assert not any(k.startswith("family_") for k in build([], fams, FAM, {})["counts"])


@pytest.mark.parametrize("name", sorted(ib.NOT_FAMILY_ABILITIES))
def test_r7_does_not_score_family_lore(name):
    fams = {**family("Ghoul", 10, {name: VULN}), **family("Vampire", 20, {name: VULN})}
    plan = build([], fams, FAM, {})
    assert not any(k.startswith("family_") for k in plan["counts"])
    assert len({v["identity_id"] for v in plan["variants"]}) == 2


def test_r7_exclusion_leaves_a_creature_ability_of_the_same_name_scored():
    us = [usage("A", "Weaknesses", VULN, 1), usage("B", "Weaknesses", VULN + " Always.", 2)]
    plan = build(us, {}, FAM, {})
    assert identity_of(plan, "A", "weaknesses") == identity_of(plan, "B", "weaknesses")


TWIN_A = "Alpha beta gamma delta epsilon zeta eta theta."
TWIN_B = "Alpha beta gamma delta iota kappa lambda mu."


def test_r9_joins_clusters_that_never_met_as_nearest_neighbours():
    # each text's nearest is its own twin, so only the identity pass compares A with B
    us = [
        usage("A1", "Odd", TWIN_A, 1),
        usage("A2", "Odd", TWIN_A + " Always.", 2),
        usage("B1", "Odd", TWIN_B, 3),
        usage("B2", "Odd", TWIN_B + " Always.", 4),
    ]
    plan = build(us, {}, FAM, {})
    assert plan["counts"]["cluster_auto_merge"] == 1
    assert len({identity_of(plan, c, "odd")["id"] for c in ("A1", "A2", "B1", "B2")}) == 1


def test_r9_leaves_an_excluded_family_entry_out_of_the_identity_pass():
    # G joins the excluded family entry (R5); A and its twin meet only each other first
    fams = family("Ghoul", 10, {"Arcane Dragons": VULN})
    us = [
        usage("G", "Arcane Dragons", VULN + " Always.", 1, family=10),
        usage("A", "Arcane Dragons", VULN + " Always, ever.", 2),
        usage("A2", "Arcane Dragons", VULN + " Always, ever, ever.", 3),
    ]
    plan = build(us, fams, FAM, {})
    assert not any(k.startswith("cluster_") for k in plan["counts"])  # not even queued
    assert identity_of(plan, "G", "arcane dragons") != identity_of(plan, "A", "arcane dragons")


CHAIN = {
    "A": "Alpha beta gamma delta epsilon zeta.",
    "B": "Alpha beta gamma delta iota kappa.",
    "C": "Alpha beta gamma iota kappa lambda.",
}


def _chain_plan(verdicts):
    us = [usage(c, "Odd", t, n) for n, (c, t) in enumerate(CHAIN.items())]
    return build(us, {}, FAM, verdicts)


def test_r8_without_a_split_a_chain_joins_both_ends():
    plan = _chain_plan({})
    assert len({identity_of(plan, c, "odd")["id"] for c in CHAIN}) == 1
    assert "blocked" not in plan["counts"]


def test_r8_a_split_verdict_blocks_the_chain_and_the_middle_goes_to_its_nearer_side():
    norm = {v["prose"]: v["norm_key"] for v in _chain_plan({})["variants"]}
    pair = frozenset(norm_hash(norm[CHAIN[c]]) for c in "AC")
    plan = _chain_plan({("odd", pair): ("split", "different", "m")})
    ident = {c: identity_of(plan, c, "odd")["id"] for c in CHAIN}
    assert ident["B"] == ident["C"] != ident["A"]  # B-C (0.71) outranks A-B (0.5)
    assert plan["counts"]["blocked"] >= 1
    assert "blocked" in {m["verdict"] for m in plan["merge_log"]}


def test_r8_a_pair_already_kept_apart_is_not_queued_for_the_judge():
    texts = {
        "X": "Alpha beta gamma delta epsilon zeta.",
        "Y": "Alpha beta gamma delta epsilon zeta. Always.",
        "Z": "Omega psi chi phi upsilon tau.",
    }
    us = [usage(c, "Odd", t, n) for n, (c, t) in enumerate(texts.items(), 1)]
    norm = {v["prose"]: v["norm_key"] for v in build(us, {}, FAM, {})["variants"]}
    pair = frozenset(norm_hash(norm[texts[c]]) for c in "XZ")
    plan = build(us, {}, FAM, {("odd", pair): ("split", "different", "m")})
    # R9 compares Y (the newest text of X+Y) with Z: no verdict, but X-Z already answers it
    assert plan["counts"]["cluster_kept_apart"] == 1
    assert "cluster_queued" not in plan["counts"]
    assert identity_of(plan, "X", "odd") == identity_of(plan, "Y", "odd")
    assert identity_of(plan, "Z", "odd") != identity_of(plan, "X", "odd")


BREATH = (
    "The beast breathes fire in a 30-foot cone that deals 6d6 fire damage (DC 20 basic Reflex"
    " save). It can't use Breath Weapon again for 1d4 rounds."
)
BREATH_LINE = (
    "The beast breathes fire in a 60-foot line that deals 6d6 fire damage (DC 20 basic Reflex"
    " save). A creature that fails its save is also blinded for 1 round and dazzled until it"
    " spends an action to wipe the soot from its eyes. It can't use Breath Weapon again for"
    " 1d4 rounds."
)


def test_r10_shape_and_rider_differences_do_not_send_a_pair_to_the_judge():
    a, b = usage("A", "Dragon Breath", BREATH, 1), usage("B", "Dragon Breath", BREATH_LINE, 2)
    assert route(a, b, FAM)[0] == "judge"  # on the raw text, the shape vetoes a merge
    plan = build([a, b], {}, FAM, {})
    assert identity_of(plan, "A", "dragon breath") == identity_of(plan, "B", "dragon breath")
    assert "queued" not in plan["counts"]


def test_r10_a_text_that_is_all_rider_is_routed_on_its_own_words():
    texts = {
        "A": "A creature that fails its save is slowed 1 for 1 round by the clinging mud.",
        "B": "A creature that fails its save is pushed 10 feet away by the howling gale.",
    }
    us = [usage(c, "Rider", t, n) for n, (c, t) in enumerate(texts.items(), 1)]
    pair = frozenset(norm_hash(v["norm_key"]) for v in build(us, {}, FAM, {})["variants"])
    plan = build(us, {}, FAM, {("rider", pair): ("merge", "same", "m")})
    assert identity_of(plan, "A", "rider") == identity_of(plan, "B", "rider")
    assert {m["score"] for m in plan["merge_log"]} != {None}


SCARHORN = (
    "Scarhorn breathes a spray of acid that deals 15d6 acid damage in an 80-foot line (DC 34"
    " basic Reflex save). She can't use Breath Weapon again for 1d4 rounds. | 1d4 rounds"
)
STEAM_MEPHIT = (
    "The steam mephit spits a cloud of steam in a 15-foot cone that deals 2d6 fire damage to"
    " each creature within the area (DC 17 basic Reflex save). The steam mephit can't use"
    " Breath Weapon again for 1d4 rounds. | 1d4 rounds"
)
BRIMORAK = (
    "The brimorak spits their boiling blood in a 20-foot line that deals 6d6 fire damage (DC 21"
    " basic Reflex save). The brimorak can't use their Breath Weapon again for 1d4 rounds. The"
    " ground within this area becomes slippery, with the effects of a *grease* spell targeting"
    " an area until it's cleaned up or the brimorak is able to use their Breath Weapon again,"
    " whichever comes first. | 1d4 rounds"
)
MENGKARE = (
    "The gold dragon breathes in one of two ways. The dragon can't use Breath Weapon again for"
    " 1d4 rounds.\n* **Flame** (arcane, evocation, fire); The dragon breathes a blast of flame"
    " in a 80-foot cone that deals 24d6 fire damage (DC 46 basic Reflex save).\n* **Weakening"
    " Gas** (arcane, necromancy); The dragon breathes a blast of weakening gas. Each creature"
    " within a 80-foot cone must succeed at a DC 46 Fortitude save or become enfeebled 4 for 1"
    " minute (or enfeebled 5 on a critical failure). | 1d4 rounds"
)


def _breaths(*texts):
    return [usage(c, "Dragon Breath", t, n) for n, (c, t) in enumerate(texts, 1)]


def test_r10_a_lingering_area_after_a_damage_breath_is_a_rider():
    us = _breaths(("Brimorak", BRIMORAK), ("Steam Mephit", STEAM_MEPHIT))
    plan = build(us, {}, FAM, {})
    assert identity_of(plan, "Brimorak", "dragon breath") == identity_of(
        plan, "Steam Mephit", "dragon breath"
    )
    assert "queued" not in plan["counts"]


def test_r11_a_two_mode_breath_never_joins_a_single_effect_one():
    us = _breaths(("Mengkare", MENGKARE), ("Scarhorn", SCARHORN), ("Steam Mephit", STEAM_MEPHIT))
    hashes = {v["prose"]: norm_hash(v["norm_key"]) for v in build(us, {}, FAM, {})["variants"]}
    merge = ("merge", "same", "m")  # even a judge merge does not join them
    verdicts = {
        ("dragon breath", frozenset((hashes[MENGKARE], hashes[t]))): merge
        for t in (SCARHORN, STEAM_MEPHIT)
    }
    plan = build(us, {}, FAM, verdicts)
    gold = identity_of(plan, "Mengkare", "dragon breath")
    assert gold != identity_of(plan, "Scarhorn", "dragon breath")
    assert gold != identity_of(plan, "Steam Mephit", "dragon breath")
    assert plan["counts"]["kind_apart"] >= 1
    assert "queued" not in plan["counts"] and "cluster_queued" not in plan["counts"]


@pytest.mark.parametrize("scarhorn_first", [False, True])
def test_r11_holds_through_a_family_link(scarhorn_first):
    # R5 forces a creature onto its family's two-mode text; a single-effect text that
    # matches the creature must still not join that identity, whether its merge is
    # proposed before the family link (and refused when applied) or after it
    fams = family("Dragon, Gold", 10, {"Dragon Breath": MENGKARE})
    us = [
        usage("Gold Dragon", "Dragon Breath", SCARHORN, 1, family=10),
        usage("Scarhorn", "Dragon Breath", SCARHORN + " Always.", 2),
    ]
    plan = build(us[::-1] if scarhorn_first else us, fams, FAM, {})
    assert identity_of(plan, "Gold Dragon", "dragon breath") != identity_of(
        plan, "Scarhorn", "dragon breath"
    )


def test_r11_a_two_mode_text_keeps_its_kind_after_a_family_link():
    # the family text is single-effect, so the identity's kind must be carried over
    # from the creature's two-mode text when R5 joins them
    fams = family("Dragon, Gold", 10, {"Dragon Breath": SCARHORN + " Always."})
    us = [
        usage("Gold Dragon", "Dragon Breath", MENGKARE, 1, family=10),
        usage("Scarhorn", "Dragon Breath", SCARHORN, 2),
    ]
    plan = build(us, fams, FAM, {})
    assert identity_of(plan, "Gold Dragon", "dragon breath") != identity_of(
        plan, "Scarhorn", "dragon breath"
    )


def test_r11_a_short_form_carries_no_kind():
    # 'DC 46' joins its family's two-mode identity; another two-mode text still joins it
    fams = family("Dragon, Gold", 10, {"Dragon Breath": MENGKARE})
    us = [
        usage("Gold Dragon", "Dragon Breath", "DC 46", 1, family=10),
        usage("Mengkare", "Dragon Breath", MENGKARE, 2),
    ]
    plan = build(us, fams, FAM, {})
    assert identity_of(plan, "Gold Dragon", "dragon breath") == identity_of(
        plan, "Mengkare", "dragon breath"
    )


def _bw(creature, text, aonid, edition="legacy", **kw):
    return usage(creature, "Breath Weapon", text, aonid, edition=edition, **kw)


def test_r13_every_breath_weapon_is_one_identity_despite_a_split_and_r11():
    us = [_bw("Mengkare", MENGKARE, 1), _bw("Scarhorn", SCARHORN, 2), _bw("Brimorak", BRIMORAK, 3)]
    hashes = {v["prose"]: norm_hash(v["norm_key"]) for v in build(us, {}, FAM, {})["variants"]}
    split = {
        ("breath weapon", frozenset((hashes[SCARHORN], hashes[BRIMORAK]))): ("split", "r", "m")
    }
    plan = build(us, {}, FAM, split)
    assert (
        len(
            {
                identity_of(plan, c, "breath weapon")["id"]
                for c in ("Mengkare", "Scarhorn", "Brimorak")
            }
        )
        == 1
    )
    assert "queued" not in plan["counts"] and "cluster_queued" not in plan["counts"]
    # pairs inside one identity are not "kept apart" by R11
    assert "kind_apart" not in plan["counts"] and "cluster_kind_apart" not in plan["counts"]


def test_r13_joins_across_editions():
    plan = build([_bw("Old", SCARHORN, 1), _bw("New", MENGKARE, 2, "remastered")], {}, FAM, {})
    assert identity_of(plan, "Old", "breath weapon") == identity_of(plan, "New", "breath weapon")


def test_r13_a_family_breath_weapon_joins_the_one_identity():
    fams = family("Dragon, Gold", 10, {"Breath Weapon": MENGKARE}, edition="legacy")
    plan = build([_bw("Scarhorn", SCARHORN, 2)], fams, FAM, {})
    ident = identity_of(plan, "Scarhorn", "breath weapon")
    assert {v["source_kind"] for v in plan["variants"] if v["identity_id"] == ident["id"]} == {
        "creature",
        "family",
    }


def test_r13_never_joins_two_umas():
    us = [
        _bw("Scarhorn", SCARHORN, 1),
        _bw("Brimorak", BRIMORAK, 2, universal_monster_ability={"game-id": "uma-legacy"}),
        _bw("Mengkare", MENGKARE, 3, universal_monster_ability={"game-id": "uma-remastered"}),
    ]
    plan = build(us, {}, FAM, {})
    assert identity_of(plan, "Brimorak", "breath weapon")["uma_game_id"] == "uma-legacy"
    assert identity_of(plan, "Mengkare", "breath weapon")["uma_game_id"] == "uma-remastered"


def test_a_usage_naming_a_missing_family_fails_loudly():
    with pytest.raises(KeyError):
        build([usage("A", "Trackless", TRACKLESS, 1, family=99)], {}, FAM, {})


def test_a_dangling_alternate_link_fails_loudly():
    with pytest.raises(KeyError):
        build([], family("Graveknight", 500, {"Rejuvenation": "t."}, alternate=423), FAM, {})


def test_close_wording_auto_merges_without_a_verdict():
    us = [usage("A", "Trackless", TRACKLESS, 1), usage("B", "Trackless", TRACKLESS + " Always.", 2)]
    plan = build(us, {}, FAM, {})
    assert identity_of(plan, "A", "trackless") == identity_of(plan, "B", "trackless")
    assert plan["counts"]["auto_merge"] == 2
    assert {m["method"] for m in plan["merge_log"]} == {"auto"}
    ids = {v["id"] for v in plan["variants"]}
    assert all({m["a"], m["b"]} == ids for m in plan["merge_log"])


def test_a_short_form_is_never_scored_and_joins_the_single_full_text():
    plan = build(
        [usage("A", "Trackless", TRACKLESS, 1), usage("B", "Trackless", "DC 34", 2)], {}, FAM, {}
    )
    assert [(m["verdict"], m["score"]) for m in plan["merge_log"]] == [("merge", None)]
    assert identity_of(plan, "A", "trackless") == identity_of(plan, "B", "trackless")


def test_tied_nearest_prefers_the_candidate_with_a_verdict():
    # B and C have the same content words, so they tie as A's nearest; only (A, C)
    # was judged. Sorted by key B comes first, so ignoring verdicts would queue A.
    us = [
        usage("A", "Odd", "Alpha beta gamma delta epsilon zeta.", 1),
        usage("B", "Odd", "Alpha omega psi chi phi upsilon.", 2),
        usage("C", "Odd", "Upsilon phi chi psi omega alpha.", 3),
    ]
    by_prose = {v["prose"]: v["norm_key"] for v in build(us, {}, FAM, {})["variants"]}
    norm = {u["creature"]: by_prose[u["prose"]] for u in us}
    assert norm["B"] < norm["C"]
    verdicts = {("odd", frozenset(map(norm_hash, (norm["A"], norm["C"])))): ("merge", "same", "m")}
    plan = build(us, {}, FAM, verdicts)
    assert identity_of(plan, "A", "odd") == identity_of(plan, "C", "odd")
    assert "queued" not in plan["counts"] and plan["counts"]["llm_merge"] == 1


class TestJudgedPairs:
    def _plan(self, verdicts):
        us = [
            usage("Sea Hag", "Dread Gaze", GAZE, 1),
            usage("Griffon", "Dread Gaze", DEMORALIZE, 2),
        ]
        return build(us, {}, FAM, verdicts)

    def _key(self, plan):
        return ("dread gaze", frozenset(norm_hash(v["norm_key"]) for v in plan["variants"]))

    def test_unjudged_pair_is_queued_and_left_apart(self):
        plan = self._plan({})
        assert plan["counts"]["queued"] == 2
        assert identity_of(plan, "Sea Hag", "dread gaze") != identity_of(
            plan, "Griffon", "dread gaze"
        )

    def test_split_verdict_keeps_two_identities_and_logs_reason(self):
        key = self._key(self._plan({}))
        plan = self._plan({key: ("split", "gaze curse vs Demoralize", "claude-sonnet-5-5")})
        assert identity_of(plan, "Sea Hag", "dread gaze") != identity_of(
            plan, "Griffon", "dread gaze"
        )
        assert {m["reason"] for m in plan["merge_log"]} == {"gaze curse vs Demoralize"}

    def test_merge_verdict_joins_them(self):
        key = self._key(self._plan({}))
        plan = self._plan({key: ("merge", "same", "claude-sonnet-5-5")})
        assert identity_of(plan, "Sea Hag", "dread gaze") == identity_of(
            plan, "Griffon", "dread gaze"
        )


class TestNameOnly:
    def test_joins_the_names_single_identity(self):
        us = [
            usage("A", "Smoke Vision", "Smoke doesn't impair the creature's vision.", 1),
            usage("B", "Smoke Vision", "", 2),
        ]
        plan = build(us, {}, FAM, {})
        assert identity_of(plan, "A", "smoke vision") == identity_of(plan, "B", "smoke vision")
        assert not any(u["needs_review"] for u in plan["usages"])
        assert plan["counts"]["name_only_joined"] == 1

    def test_stands_alone_when_the_name_has_no_text_anywhere(self):
        plan = build([usage("A", "Tongues", "", 1), usage("B", "Tongues", "", 2)], {}, FAM, {})
        assert len(plan["identities"]) == 1 and not any(u["needs_review"] for u in plan["usages"])

    def test_review_when_the_name_has_several_identities(self):
        us = [
            usage("Sea Hag", "Dread Gaze", GAZE, 1),
            usage("Griffon", "Dread Gaze", DEMORALIZE, 2),
            usage("C", "Dread Gaze", "", 3),
        ]
        plan = build(us, {}, FAM, {})
        assert next(u for u in plan["usages"] if u["creature"] == "C")["needs_review"]

    def test_several_identities_break_the_tie_by_the_creatures_family(self):
        # Giant Tsetse Fly's empty Blood Scent: shark and mandragora texts are two
        # identities; the fly's own family holds the shark one.
        fams = {**family("Flies", 136, {}), **family("Sharks", 90, {})}
        us = [
            usage("Shark", "Dread Gaze", GAZE, 1, family=90),
            usage("Fly", "Dread Gaze", DEMORALIZE, 2, family=136),
            usage("Fly Swarm", "Dread Gaze", "", 3, family=136),
            usage("Lone", "Dread Gaze", "", 4),
        ]
        plan = build(us, fams, FAM, {})
        assert identity_of(plan, "Fly Swarm", "dread gaze") == identity_of(
            plan, "Fly", "dread gaze"
        )
        assert not next(u for u in plan["usages"] if u["creature"] == "Fly Swarm")["needs_review"]
        assert next(u for u in plan["usages"] if u["creature"] == "Lone")["needs_review"]

    def test_a_short_form_its_family_does_not_define_takes_the_tiebreak(self):
        fams = {**family("Flies", 136, {})}
        us = [
            usage("Hag", "Dread Gaze", GAZE, 1),
            usage("Fly", "Dread Gaze", DEMORALIZE, 2, family=136),
            usage("Fly Swarm", "Dread Gaze", "DC 20", 3, family=136),
        ]
        plan = build(us, fams, FAM, {})
        assert identity_of(plan, "Fly Swarm", "dread gaze") == identity_of(
            plan, "Fly", "dread gaze"
        )
        assert plan["counts"]["short_joined"] == 1

    def test_a_short_form_alone_never_founds_the_names_identity(self):
        us = [usage("A", "Curse", "DC 17 Fortitude", 1), usage("B", "Curse", "", 2)]
        plan = build(us, {}, FAM, {})
        assert identity_of(plan, "A", "curse") != identity_of(plan, "B", "curse")
        assert {u["creature"]: u["needs_review"] for u in plan["usages"]} == {"A": True, "B": False}

    def test_the_creatures_own_full_text_breaks_the_tie_before_its_family(self):
        # Mandragora's empty sense-line Blood Scent joins its own full text, even
        # though its family holds the other identity.
        fams = {**family("Sharks", 90, {})}
        us = [
            usage("Shark", "Dread Gaze", GAZE, 1, family=90),
            usage("Mandragora", "Dread Gaze", DEMORALIZE, 2, family=90),
            usage("Mandragora", "Dread Gaze", "", 3, family=90),
        ]
        plan = build(us, fams, FAM, {})
        own = [u for u in plan["usages"] if u["creature"] == "Mandragora"]
        assert len({u["variant_id"] for u in own}) == 2
        ident = {v["id"]: v["identity_id"] for v in plan["variants"]}
        assert len({ident[u["variant_id"]] for u in own}) == 1
        assert not any(u["needs_review"] for u in plan["usages"])

    def test_one_shared_empty_text_splits_where_its_creatures_own_texts_differ(self):
        us = [
            usage("Hag", "Dread Gaze", GAZE, 1),
            usage("Hag", "Dread Gaze", "", 2),
            usage("Griffon", "Dread Gaze", DEMORALIZE, 3),
            usage("Griffon", "Dread Gaze", "", 4),
            usage("Lone", "Dread Gaze", "", 5),
        ]
        plan = build(us, {}, FAM, {})
        ident = {v["id"]: v["identity_id"] for v in plan["variants"]}
        by = collections.defaultdict(set)
        for u in plan["usages"]:
            by[u["creature"]].add(ident[u["variant_id"]])
        assert len(by["Hag"]) == len(by["Griffon"]) == 1 and by["Hag"] != by["Griffon"]
        assert {u["creature"] for u in plan["usages"] if u["needs_review"]} == {"Lone"}
        assert plan["counts"]["name_only_joined"] == 2 and plan["counts"]["needs_review"] == 1

    def test_a_usage_with_no_family_never_matches_by_family(self):
        # Only the Hag identity holds a family-less usage; "no family" is not a family.
        fams = {**family("Griffons", 20, {})}
        us = [
            usage("Hag", "Dread Gaze", GAZE, 1),
            usage("Griffon", "Dread Gaze", DEMORALIZE, 2, family=20),
            usage("Lone", "Dread Gaze", "", 3),
        ]
        plan = build(us, fams, FAM, {})
        assert next(u for u in plan["usages"] if u["creature"] == "Lone")["needs_review"]

    def test_split_parts_keep_their_own_editions_and_log_a_real_variant(self):
        us = [
            usage("Hag", "Dread Gaze", GAZE, 1, edition="legacy"),
            usage("Hag", "Dread Gaze", "", 2, edition="legacy"),
            usage("Griffon", "Dread Gaze", DEMORALIZE, 3),
            usage("Griffon", "Dread Gaze", "", 4),
        ]
        plan = build(us, {}, FAM, {})
        empty = {v["id"]: v for v in plan["variants"] if not v["prose"]}
        by_creature = {
            u["creature"]: empty[u["variant_id"]]
            for u in plan["usages"]
            if u["variant_id"] in empty
        }
        assert by_creature["Hag"]["editions"] == {"legacy"}
        assert by_creature["Griffon"]["editions"] == {"remastered"}
        joins = [m for m in plan["merge_log"] if m["a"] in empty]
        assert len(joins) == 2 and all(m["b"] is not None for m in joins)

    def test_a_join_onto_a_synthetic_identity_logs_a_real_variant(self):
        # R13's ("one", name) node is the root; the log must name a variant in it.
        us = [
            usage("Red", "Breath Weapon", "The dragon breathes fire in a 30-foot cone.", 1),
            usage("Lone", "Breath Weapon", "", 2),
        ]
        plan = build(us, {}, FAM, {})
        lone = next(u["variant_id"] for u in plan["usages"] if u["creature"] == "Lone")
        assert [m["b"] is not None for m in plan["merge_log"] if m["a"] == lone] == [True]

    def test_identical_unplaced_forms_in_different_families_stay_one_identity(self):
        fams = {**family("Flies", 136, {}), **family("Sharks", 90, {})}
        us = [usage("A", "Tongues", "", 1, family=136), usage("B", "Tongues", "", 2, family=90)]
        plan = build(us, fams, FAM, {})
        assert len(plan["identities"]) == 1


def test_uma_usages_share_the_uma_identity():
    uma = {"game-id": "uma-grab"}
    us = [
        usage("A", "Grab", "1d6 piercing, DC 20", 1, universal_monster_ability=uma),
        usage(
            "B", "Grab", "Totally different words entirely here.", 2, universal_monster_ability=uma
        ),
    ]
    plan = build(us, {}, FAM, {})
    ident = identity_of(plan, "A", "grab")
    assert ident == identity_of(plan, "B", "grab")
    assert (
        ident["is_uma"]
        and ident["uma_game_id"] == "uma-grab"
        and ident["canonical_source"] == "uma"
    )


CHANGE_SHAPE = "The creature transforms into a specific form, using the listed polymorph spell."
WERE_SHAPE = "The werecreature changes into its hybrid form; it gains Grab with its jaws."


def _uma_family(name, aonid, ability, text, gid, edition="remastered", alternate=None, **ab):
    """A family whose one ability embeds the UMA gid (R12)."""
    fam = family(name, aonid, {ability: text}, edition, alternate)
    fam[aonid]["abilities"][ability.lower()].update(
        universal_monster_ability={"game-id": gid}, **ab
    )
    return fam


def test_r12_a_family_ability_joins_the_uma_it_embeds_and_its_creatures_follow():
    uma = {"game-id": "uma-cs"}
    fams = _uma_family("Vampire", 10, "Change Shape", "Mist form. " + CHANGE_SHAPE, "uma-cs")
    us = [
        usage("A", "Change Shape", CHANGE_SHAPE, 2, universal_monster_ability=uma),
        usage("V", "Change Shape", "Mist form only.", 1, family=10),  # R5 follows
    ]
    plan = build(us, fams, FAM, {})
    ident = identity_of(plan, "A", "change shape")
    assert ident == identity_of(plan, "V", "change shape")
    assert len(plan["identities"]) == 1
    # a UMA's identity keeps a creature's text as canonical, not the family's
    assert ident["canonical_source"] == "uma" and canonical_prose(plan, ident) == CHANGE_SHAPE


def test_r12_a_family_only_uma_is_still_a_uma_identity():
    fams = _uma_family("Deathless", 30, "Aura", "An aura of dread.", "uma-aura")
    plan = build([], fams, FAM, {})
    (ident,) = plan["identities"]
    assert ident["is_uma"] and ident["uma_game_id"] == "uma-aura"
    assert ident["canonical_source"] == "family"


def test_r12_joins_on_the_abilitys_own_uma_not_a_uma_linked_in_its_text():
    grab = {"game-id": "uma-grab"}
    text_link = {"game-obj": "MonsterAbilities", "aonid": 5, "name": "Grab"}
    fams = _uma_family("Werecreature", 40, "Change Shape", WERE_SHAPE, "uma-cs", links=[text_link])
    us = [
        usage(
            "A", "Change Shape", CHANGE_SHAPE, 1, universal_monster_ability={"game-id": "uma-cs"}
        ),
        usage("B", "Grab", "1d6 piercing, DC 20", 2, universal_monster_ability=grab),
        usage("W", "Change Shape", WERE_SHAPE, 3, links=[text_link]),  # a creature, likewise
    ]
    plan = build(us, fams, FAM, {})
    cs = identity_of(plan, "A", "change shape")
    assert cs["uma_game_id"] == "uma-cs"
    assert identity_of(plan, "B", "grab")["uma_game_id"] == "uma-grab"
    assert identity_of(plan, "W", "change shape")["uma_game_id"] != "uma-grab"
    were = next(v for v in plan["variants"] if v["source_ref"] == "MonsterFamilies:40")
    assert were["identity_id"] == cs["id"]


def test_r12_r1_does_not_join_family_copies_that_embed_different_umas():
    fams = {
        **_uma_family("Dragon", 50, "Change Shape", CHANGE_SHAPE, "uma-old", "legacy", 60),
        **_uma_family("Dragon", 60, "Change Shape", CHANGE_SHAPE, "uma-new", "remastered", 50),
    }
    plan = build([], fams, FAM, {})
    assert sorted(i["uma_game_id"] for i in plan["identities"]) == ["uma-new", "uma-old"]
    assert plan["counts"]["cluster_uma_apart"] == 1  # R9 does not judge them either


def test_r12_r1_still_joins_family_copies_without_a_uma():
    fams = {
        **_uma_family("Dragon", 50, "Change Shape", CHANGE_SHAPE, "uma-old", "legacy", 60),
        **family("Dragon", 60, {"Change Shape": CHANGE_SHAPE}, "remastered", 50),
    }
    # one copy links a UMA: R1 leaves the pair to R12, so the other stands alone
    assert len(build([], fams, FAM, {})["identities"]) == 1  # then R9 auto-merges it
    fams[50]["abilities"]["change shape"].pop("universal_monster_ability")
    assert len(build([], fams, FAM, {})["identities"]) == 1


def test_r12_r7_does_not_score_a_family_ability_that_embeds_a_uma():
    fams = {
        **_uma_family("Vampire", 10, "Change Shape", CHANGE_SHAPE, "uma-cs"),
        **family("Nymph", 20, {"Change Shape": CHANGE_SHAPE}),
    }
    plan = build([], fams, FAM, {})
    assert not any(k.startswith("family_") for k in plan["counts"])


def _link_ctx(**umas):
    uf = ib._UnionFind()
    sets = collections.defaultdict
    ctx = {"uf": uf, "cannot": {}, "hashes": sets(set), "kinds": sets(set), "umas": sets(set)}
    for k, gid in umas.items():
        ctx["umas"][(k,)] = {gid}
    return ctx, uf


@pytest.mark.parametrize("order", ["uma_first", "uma_second"])
def test_r12_a_merged_identity_keeps_its_uma_whichever_side_held_it(order):
    ctx, uf = _link_ctx(A="uma-old", C="uma-new")
    pair = [("A",), ("B",)] if order == "uma_first" else [("B",), ("A",)]
    assert ib._link(*pair, ctx, uf)
    assert ctx["umas"][uf.find(("A",))] == {"uma-old"}
    assert not ib._link(("B",), ("C",), ctx, uf)  # B now holds uma-old


TWICE = " It may change twice each day, at dawn and dusk,"


def test_r12_no_scored_chain_joins_two_umas():
    fams = {
        **_uma_family("Dragon", 50, "Change Shape", CHANGE_SHAPE, "uma-old", "legacy"),
        **_uma_family("Wyrm", 60, "Change Shape", CHANGE_SHAPE, "uma-new"),
    }
    us = [
        usage("X", "Change Shape", CHANGE_SHAPE, 1, family=50),
        usage("Y", "Change Shape", CHANGE_SHAPE, 2, family=60),
        # Z and its twin join each other first; R9 then finds the pair close to both UMAs
        usage("Z", "Change Shape", CHANGE_SHAPE + TWICE + " as mist.", 3),
        usage("Z2", "Change Shape", CHANGE_SHAPE + TWICE + " as bats.", 4),
    ]
    plan = build(us, fams, FAM, {})
    x, y = identity_of(plan, "X", "change shape"), identity_of(plan, "Y", "change shape")
    assert x["uma_game_id"] == "uma-old" and y["uma_game_id"] == "uma-new"
    assert identity_of(plan, "Z", "change shape") in (x, y)
    assert plan["counts"]["blocked"] == 1


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj))


def _creature(name, kind="creature", family_aonid=None, text="The DCs to Track it rise by 10."):
    ct = {"level": 2, **({"family": {"aonid": family_aonid}} if family_aonid else {})}
    ab = {"name": "Trackless", "subtype": "ability", "text": text}
    return {
        "type": kind,
        "name": name,
        "game-id": f"g-{name}",
        "aonid": 1,
        "edition": "remastered",
        "stat_block": {"creature_type": ct, "defense": {"automatic_abilities": [ab]}},
    }


def test_load_corpus_reads_monsters_npcs_and_families(tmp_path):
    _write(tmp_path / "monsters" / "b" / "hodag.json", _creature("Hodag", family_aonid=9))
    _write(tmp_path / "npcs" / "x" / "guard.json", _creature("Guard"))
    _write(tmp_path / "monsters" / "b" / "page.json", {"type": "other", "name": "Swarmling"})
    book = {k: v for k, v in _creature("Mire Lurker").items() if k != "aonid"}
    _write(tmp_path / "monsters" / "b" / "mire_lurker.json", {**book, "corpus": {"book": "PZO1"}})
    fam = {
        "name": "Hodags",
        "aonid": 9,
        "edition": "remastered",
        "alternate_link": {"aonid": 8},
        "sections": [{"abilities": [{"name": "Trackless", "subtype": "ability", "text": "t."}]}],
    }
    _write(tmp_path / "monster_families" / "hodags.json", fam)
    usages, families, names = load_corpus(str(tmp_path))
    assert sorted(u["creature"] for u in usages) == ["Guard", "Hodag"]
    hodag = next(u for u in usages if u["creature"] == "Hodag")
    assert (hodag["family_aonid"], hodag["aonid"], hodag["edition"], hodag["level"]) == (
        9,
        1,
        "remastered",
        2,
    )
    assert hodag["slot"] == "0:automatic"  # the slot ability_usage_enrichment joins on
    assert "Swarmling" in names  # non-creature names still feed family_words
    assert "Mire Lurker" not in names  # a corpus-written record is not AoN's
    assert families[9]["alternate_aonid"] == 8 and list(families[9]["abilities"]) == ["trackless"]


def test_load_corpus_refuses_a_tree_with_no_families(tmp_path):
    _write(tmp_path / "monsters" / "b" / "hodag.json", _creature("Hodag"))
    with pytest.raises(AssertionError, match="no creatures"):
        load_corpus(str(tmp_path))


def test_load_corpus_refuses_an_empty_tree(tmp_path):
    with pytest.raises(AssertionError, match="no creatures"):
        load_corpus(str(tmp_path))


def _judged(verdict, reason="r"):
    return {
        "name": "dread gaze",
        "verdict": verdict,
        "reason": reason,
        "model": "m",
        "prompt": "v2",
        "a": {"creature": "Sea Hag", "prose": GAZE},
        "nearest": {"creature": "Griffon", "prose": DEMORALIZE},
    }


def _gaze_pair_key():
    us = [usage("Sea Hag", "Dread Gaze", GAZE, 1), usage("Griffon", "Dread Gaze", DEMORALIZE, 2)]
    plan = build(us, {}, FAM, {})
    return ("dread gaze", frozenset(norm_hash(v["norm_key"]) for v in plan["variants"]))


def test_compacted_verdicts_key_both_sides_and_skip_automatic_entries():
    judged = [_judged("split", "gaze vs Demoralize"), _judged("merge", reason=None)]
    compact = compact_verdicts(judged, FAM, "2026-12-12")
    assert [(c["a_creature"], c["b_creature"], c["prompt"], c["date"]) for c in compact] == [
        ("Sea Hag", "Griffon", "v2", "2026-12-12")
    ]
    assert load_verdicts(compact) == {_gaze_pair_key(): ("split", "gaze vs Demoralize", "m")}


def test_compacting_refuses_an_unknown_verdict():
    with pytest.raises(AssertionError, match="unknown verdict"):
        compact_verdicts([_judged("Merge")], FAM, "d")


def test_loading_refuses_an_unknown_verdict():
    entry = {"name": "n", "a": "x", "b": "y", "verdict": "Merge", "reason": "r", "model": "m"}
    with pytest.raises(AssertionError, match="unknown verdict"):
        load_verdicts([entry])


def test_committed_verdicts_are_one_judged_pair_each():
    entries = get_data(VERDICTS_FILE)
    keys = [(c["name"], c["a"], c["b"]) for c in entries]
    assert keys == sorted(keys)
    assert len(load_verdicts(entries)) == len(entries)
    assert all(c["reason"] and c["model"] and c["prompt"] and c["date"] for c in entries)


def _load_bin(name):
    path = os.path.join(os.path.dirname(__file__), "..", "bin", name)
    loader = importlib.machinery.SourceFileLoader(name, path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def _load_compactor():
    return _load_bin("pf2_compact_verdicts")


def test_committed_hashes_are_sha256_prefixes():
    # changing the hash invalidates every committed verdict
    assert norm_hash("claws rend") == "5ddeb2c33ed85039"


def _spy_on_loaded_verdicts(monkeypatch):
    loaded = []
    monkeypatch.setattr(ib, "load_verdicts", lambda entries: loaded.append(entries) or {})
    return loaded


def test_build_from_disk_loads_the_committed_verdicts_by_default(data_dir, monkeypatch):
    committed = [{"name": "committed"}]
    monkeypatch.setattr(ib, "get_data", {VERDICTS_FILE: committed}.__getitem__)
    loaded = _spy_on_loaded_verdicts(monkeypatch)
    ib.build_from_disk(str(data_dir / "data"))
    assert loaded == [committed]


def test_build_from_disk_loads_a_named_verdicts_file_instead(data_dir, monkeypatch):
    _write(data_dir / "other.json", [{"name": "other"}])
    loaded = _spy_on_loaded_verdicts(monkeypatch)
    ib.build_from_disk(str(data_dir / "data"), str(data_dir / "other.json"))
    assert loaded == [[{"name": "other"}]]


def test_loading_and_merging_refuse_a_pair_listed_twice():
    a = {"name": "n", "a": "1", "b": "2", "verdict": "merge", "reason": "r", "model": "m"}
    twice = [a, {**a, "a": "2", "b": "1"}]
    with pytest.raises(AssertionError, match="listed twice"):
        load_verdicts(twice)
    with pytest.raises(AssertionError, match="listed twice"):
        _load_compactor().merge(twice, [])


def test_compactor_rewrites_the_committed_file_byte_for_byte():
    cli = _load_compactor()
    committed = [dict(reversed(c.items())) for c in get_data(VERDICTS_FILE)]
    with open(cli.COMMITTED) as f:
        assert cli.dumps(cli.merge(committed[::-1], [])) == f.read()


def test_compactor_refuses_contradictory_verdicts_in_one_batch():
    cli = _load_compactor()
    a = {"name": "n", "a": "1", "b": "2", "verdict": "merge"}
    assert cli.merge([], [a, {**a}]) == [a]  # agreeing duplicates are fine
    with pytest.raises(AssertionError, match="contradictory"):
        cli.merge([], [a, {**a, "a": "2", "b": "1", "verdict": "split"}])


def test_compactor_never_replaces_a_human_verdict():
    cli = _load_compactor()
    human = {"name": "n", "a": "1", "b": "2", "verdict": "split", "model": "human-gold"}
    judged = {**human, "a": "2", "b": "1", "verdict": "merge", "model": "claude-sonnet-5-5"}
    assert cli.merge([human], [judged]) == [human]
    assert cli.merge([{**human, "model": "m"}], [judged]) == [judged]


def test_compactor_replaces_a_committed_pair_even_with_sides_swapped(data_dir, monkeypatch):
    cli = _load_compactor()
    out = data_dir / "committed.json"

    def run(reason):
        _write(data_dir / "judged.json", [_judged("split", reason)])
        argv = ["x", str(data_dir / "judged.json"), "--data-dir", str(data_dir / "data")]
        monkeypatch.setattr(sys, "argv", argv + ["--out", str(out), "--date", "d"])
        cli.main()

    run("first")
    [c] = json.loads(out.read_text())
    out.write_text(cli.dumps([{**c, "a": c["b"], "b": c["a"]}]))
    run("second")
    assert [c["reason"] for c in json.loads(out.read_text())] == ["second"]


def test_compactor_folds_every_judged_file_and_stamps_the_date(data_dir, monkeypatch):
    cli = _load_compactor()
    out = data_dir / "committed.json"
    _write(data_dir / "j1.json", [_judged("split")])
    _write(data_dir / "j2.json", [{**_judged("merge"), "name": "other"}])
    files = [str(data_dir / "j1.json"), str(data_dir / "j2.json")]
    argv = ["x", *files, "--data-dir", str(data_dir / "data"), "--out", str(out)]
    monkeypatch.setattr(sys, "argv", argv + ["--date", "2026-01-02"])
    cli.main()
    assert [(c["name"], c["date"]) for c in json.loads(out.read_text())] == [
        ("dread gaze", "2026-01-02"),
        ("other", "2026-01-02"),
    ]


def test_compactor_starts_a_missing_verdicts_file(data_dir, monkeypatch):
    cli = _load_compactor()
    out = data_dir / "new.json"
    _write(data_dir / "judged.json", [_judged("split", "first")])
    argv = ["x", str(data_dir / "judged.json"), "--data-dir", str(data_dir / "data")]
    monkeypatch.setattr(sys, "argv", argv + ["--out", str(out), "--date", "d"])
    cli.main()
    assert [c["reason"] for c in json.loads(out.read_text())] == ["first"]


def test_compactor_replaces_a_rejudged_pair_and_keeps_the_rest(data_dir, monkeypatch):
    cli = _load_compactor()
    out = data_dir / "committed.json"
    old = {"name": "a", "a": "1", "b": "2", "verdict": "merge", "reason": "old", "model": "m"}
    (out).write_text(cli.dumps([old]))
    _write(data_dir / "judged1.json", [_judged("split", "first")])
    _write(data_dir / "judged2.json", [_judged("split", "second")])
    argv = ["x", str(data_dir / "judged1.json"), str(data_dir / "judged2.json")]
    argv += ["--data-dir", str(data_dir / "data"), "--out", str(out), "--date", "d"]
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    got = json.loads(out.read_text())
    assert [(c["name"], c["reason"]) for c in got] == [("a", "old"), ("dread gaze", "second")]
    assert len(out.read_text().splitlines()) == 4  # brackets plus one line per verdict


def test_rows_land_in_the_right_columns():
    plan = {
        "identities": [
            {
                "id": 1,
                "name": "grab",
                "is_uma": True,
                "uma_game_id": "u",
                "canonical_variant_id": 2,
                "canonical_source": "uma",
            }
        ],
        "variants": [
            {
                "id": 2,
                "identity_id": 1,
                "name": "grab",
                "norm_key": "nk",
                "prose": "p",
                "editions": {"remastered", "legacy"},
                "source_kind": "creature",
                "source_ref": None,
            }
        ],
        "usages": [
            {
                "id": 3,
                "variant_id": 2,
                "creature_game_id": "g",
                "creature": "Hodag",
                "aonid": 7,
                "edition": "legacy",
                "level": 4,
                "slot": "0:automatic",
                "needs_review": True,
                "ab": {"name": "Grab"},
            }
        ],
        "merge_log": [
            {
                "a": 2,
                "b": None,
                "score": 0.5,
                "method": "llm",
                "model": "M",
                "reason": "R",
                "verdict": "split",
            }
        ],
    }
    conn = sqlite3.connect(":memory:")
    replace_identity_tables(conn, plan)
    rows = _rows(conn)
    assert rows["ability_identity"] == [(1, "grab", 1, "u", 2, "uma")]
    assert rows["ability_variant"] == [
        (2, 1, "grab", "nk", "p", '["legacy", "remastered"]', "creature", None)
    ]
    assert rows["ability_usage"] == [
        (3, 2, "g", "Hodag", 7, "legacy", 4, "0:automatic", "aon", 1, '{"name": "Grab"}')
    ]
    assert rows["merge_log"] == [(1, 2, None, 0.5, "llm", "M", "R", "split")]


def _rows(conn):
    return {
        t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in TABLES
    }  # noqa: S608


def test_a_failed_replace_keeps_the_old_rows():
    plan = build([usage("A", "Trackless", "The DCs to Track it rise by 10.", 1)], {}, FAM, {})
    conn = sqlite3.connect(":memory:")
    replace_identity_tables(conn, plan)
    first = _rows(conn)
    broken = {**plan, "usages": [{k: v for k, v in plan["usages"][0].items() if k != "slot"}]}
    with pytest.raises(KeyError):
        replace_identity_tables(conn, broken)
    assert _rows(conn) == first


def test_replacing_twice_gives_identical_rows():
    plan = build([usage("A", "Trackless", "The DCs to Track it rise by 10.", 1)], {}, FAM, {})
    conn = sqlite3.connect(":memory:")
    replace_identity_tables(conn, plan)
    first = _rows(conn)
    replace_identity_tables(conn, plan)
    assert _rows(conn) == first and first["ability_usage"]


def _blocked_plan():
    norm = {v["prose"]: v["norm_key"] for v in _chain_plan({})["variants"]}
    pair = frozenset(norm_hash(norm[CHAIN[c]]) for c in "AC")
    return _chain_plan({("odd", pair): ("split", "different", "m")})


def test_a_blocked_merge_is_written_over_a_store_built_before_blocked_existed():
    conn = sqlite3.connect(":memory:")
    conn.execute(  # merge_log as built before R8: its CHECK has no 'blocked'
        "CREATE TABLE merge_log (merge_id INTEGER PRIMARY KEY, variant_a INTEGER NOT NULL,"
        " variant_b INTEGER, score REAL, method TEXT NOT NULL, model TEXT, reason TEXT,"
        " verdict TEXT NOT NULL CHECK (verdict IN ('merge', 'split', 'queued', 'review')))"
    )
    conn.execute("INSERT INTO merge_log VALUES (1, 1, NULL, NULL, 'auto', NULL, NULL, 'review')")
    conn.commit()
    plan = _blocked_plan()
    replace_identity_tables(conn, plan)
    verdicts = [r[0] for r in conn.execute("SELECT verdict FROM merge_log ORDER BY merge_id")]
    assert verdicts == [m["verdict"] for m in plan["merge_log"]]
    assert "blocked" in verdicts


def _emitted_verdicts():
    """Every verdict identity_builder can pass to _entry: string literals (through
    conditional expressions) and judge verdicts, the only variable it passes."""
    tree = ast.parse(open(ib.__file__).read())
    out = set()

    def literals(node):
        if isinstance(node, ast.IfExp):
            return literals(node.body) | literals(node.orelse)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        assert isinstance(node, ast.Name) and node.id == "verdict", ast.dump(node)
        return set(JUDGE_VERDICTS)  # _judge_pair's verdict comes from load_verdicts

    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_entry"
    ]
    assert calls
    for call in calls:
        out |= literals(call.args[4])
    return out


def test_merge_log_check_allows_exactly_the_verdicts_the_builder_emits():
    assert _emitted_verdicts() == set(MERGE_LOG_VERDICTS)
    conn = sqlite3.connect(":memory:")
    replace_identity_tables(conn, {"identities": [], "variants": [], "usages": [], "merge_log": []})
    ddl = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'merge_log'").fetchone()[0]
    for v in MERGE_LOG_VERDICTS:
        assert f"'{v}'" in ddl


# --- CLI ---


def _load_cli():
    return _load_bin("pf2_build_identities")


@pytest.fixture
def data_dir(tmp_path):
    creature = {
        "type": "creature",
        "name": "Hodag",
        "game-id": "g1",
        "aonid": 7,
        "edition": "remastered",
        "stat_block": {
            "creature_type": {"level": 3},
            "defense": {
                "automatic_abilities": [
                    {
                        "name": "Trackless",
                        "subtype": "ability",
                        "text": "The DCs to Track a hodag rise by 10.",
                    }
                ]
            },
        },
    }
    (tmp_path / "data" / "monsters" / "b").mkdir(parents=True)
    (tmp_path / "data" / "monsters" / "b" / "hodag.json").write_text(json.dumps(creature))
    fam = {"name": "Hodags", "aonid": 9, "edition": "remastered", "sections": []}
    _write(tmp_path / "data" / "monster_families" / "hodags.json", fam)
    (tmp_path / "verdicts.json").write_text("[]")
    return tmp_path


def _run(monkeypatch, tmp, *extra):
    argv = [
        "pf2_build_identities",
        "--data-dir",
        str(tmp / "data"),
        "--verdicts",
        str(tmp / "verdicts.json"),
        "--db",
        str(tmp / "e.db"),
        *extra,
    ]
    monkeypatch.setattr(sys, "argv", argv)
    _load_cli().main()


def test_cli_dry_run_opens_no_database(data_dir, monkeypatch, capsys):
    _run(monkeypatch, data_dir, "--dry-run")
    assert not (data_dir / "e.db").exists()
    assert json.loads(capsys.readouterr().out)["usages"] == 1


def test_cli_backs_up_then_writes_and_is_rerunnable(data_dir, monkeypatch):
    with sqlite3.connect(data_dir / "e.db") as conn:
        conn.execute("CREATE TABLE keep (x)")
        conn.execute("INSERT INTO keep VALUES (42)")
    conn.close()
    _run(monkeypatch, data_dir)
    _run(monkeypatch, data_dir)
    backups = sorted(p for p in data_dir.iterdir() if p.name.startswith("e.db.bak-"))
    assert sqlite3.connect(backups[0]).execute("SELECT x FROM keep").fetchall() == [(42,)]
    conn = sqlite3.connect(data_dir / "e.db")
    assert conn.execute("SELECT count(*) FROM ability_usage").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM ability_identity").fetchone()[0] == 1


def test_cli_refuses_a_store_failing_integrity_check(data_dir, monkeypatch):
    sqlite3.connect(data_dir / "e.db").close()
    cli = _load_cli()
    real_connect = cli.sqlite3.connect

    class Failing:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, *a):
            if sql.startswith("PRAGMA integrity_check"):
                return real_connect(":memory:").execute("SELECT '*** page 3: btree damaged'")
            return self.conn.execute(sql, *a)

        def __getattr__(self, name):
            return getattr(self.conn, name)

    monkeypatch.setattr(cli.sqlite3, "connect", lambda *a, **k: Failing(real_connect(*a, **k)))
    argv = [
        "x",
        "--data-dir",
        str(data_dir / "data"),
        "--verdicts",
        str(data_dir / "verdicts.json"),
        "--db",
        str(data_dir / "e.db"),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit, match="integrity_check failed"):
        cli.main()
    assert not any(p.name.startswith("e.db.bak-") for p in data_dir.iterdir())
    assert (
        real_connect(data_dir / "e.db")
        .execute("SELECT count(*) FROM sqlite_master WHERE name='ability_usage'")
        .fetchone()[0]
        == 0
    )


def test_cli_refuses_a_missing_store_and_creates_nothing(data_dir, monkeypatch):
    with pytest.raises(SystemExit, match="no enrichment DB"):
        _run(monkeypatch, data_dir)
    assert not any(p.name.startswith("e.db") for p in data_dir.iterdir())


def test_cli_reads_the_data_dir_from_the_environment(data_dir, monkeypatch, capsys):
    monkeypatch.setenv("PF2_DATA_DIR", str(data_dir / "data"))
    argv = ["x", "--verdicts", str(data_dir / "verdicts.json"), "--dry-run"]
    monkeypatch.setattr(sys, "argv", argv)
    _load_cli().main()
    assert json.loads(capsys.readouterr().out)["usages"] == 1


def test_cli_reads_the_committed_verdicts_by_default(data_dir, monkeypatch, capsys):
    argv = ["x", "--data-dir", str(data_dir / "data"), "--dry-run"]
    monkeypatch.setattr(sys, "argv", argv)
    _load_cli().main()
    assert json.loads(capsys.readouterr().out)["usages"] == 1


def test_cli_needs_a_data_dir(monkeypatch):
    monkeypatch.delenv("PF2_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "argv", ["x", "--verdicts", "v.json", "--dry-run"])
    with pytest.raises(SystemExit, match="PF2_DATA_DIR is unset"):
        _load_cli().main()


def test_compactor_needs_a_data_dir(monkeypatch):
    monkeypatch.delenv("PF2_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "argv", ["x", "judged.json"])
    with pytest.raises(SystemExit, match="PF2_DATA_DIR is unset"):
        _load_compactor().main()


def test_cli_refuses_a_corrupt_store(data_dir, monkeypatch):
    (data_dir / "e.db").write_bytes(b"SQLite format 3\x00" + b"\x00" * 100)
    with pytest.raises((SystemExit, sqlite3.DatabaseError)):
        _run(monkeypatch, data_dir)
    assert not any(p.name.startswith("e.db.bak-") for p in data_dir.iterdir())


GOLD_DIR = os.path.join(os.path.dirname(__file__), "data")
with open(os.path.join(GOLD_DIR, "identity_gold_pairs.json")) as _fp:
    GOLD_PAIRS = json.load(_fp)
# labelled the same ability but split today; the over-split audit decides them
OVER_SPLIT = {
    *(f"gold-{n}" for n in (6, 9, 11, 12)),
    *(f"heldout-{n}" for n in (5, 10)),
}
# labelled the same, but R11 (multi-option texts differ in kind) splits them; R11 stands
# (PM 2026-12-12, PFSRD2-Parser-ekxq)
R11_SPLIT = {"heldout-18"}
KNOWN = {**dict.fromkeys(OVER_SPLIT, "over-split"), **dict.fromkeys(R11_SPLIT, "R11")}


@pytest.fixture(scope="module")
def gold_identities():
    """(aonid, name, prose) -> identity ids, from the committed corpus slice and verdicts."""
    with gzip.open(os.path.join(GOLD_DIR, "identity_gold_corpus.json.gz")) as fp:
        c = json.load(fp)
    families = {int(a): f for a, f in c["families"].items()}
    verdicts = load_verdicts(get_data(VERDICTS_FILE))
    plan = build(c["usages"], families, family_words(c["names"]), verdicts)
    ident = {v["id"]: v["identity_id"] for v in plan["variants"]}
    out = {}
    for u in plan["usages"]:
        out.setdefault((u["aonid"], u["name"], u["prose"]), set()).add(ident[u["variant_id"]])
    return out


def _side_keys(pair):
    return [(s["aonid"], pair["name"], s["prose"]) for s in (pair["a"], pair["b"])]


def test_every_gold_side_is_in_the_corpus_slice(gold_identities):
    missing = [p["id"] for p in GOLD_PAIRS if any(k not in gold_identities for k in _side_keys(p))]
    assert not missing, "rerun bin/pf2_identity_gold_fixture"


@pytest.mark.parametrize(
    "pair",
    [
        pytest.param(
            p,
            id=p["id"],
            marks=(
                [pytest.mark.xfail(strict=True, reason=KNOWN[p["id"]])] if p["id"] in KNOWN else []
            ),
        )
        for p in GOLD_PAIRS
    ],
)
def test_gold_and_held_out_pairs_land_as_labelled(gold_identities, pair):
    a, b = (gold_identities[k] for k in _side_keys(pair))
    assert bool(a & b) != pair["diff"]


def test_the_slice_keeps_only_the_wanted_names_and_their_families():
    fixture = _load_bin("pf2_identity_gold_fixture")
    fams = {
        **family("Graveknight", 500, {"Claws": "c.", "Other": "o."}, "legacy", 423),
        **family("Graveknight", 423, {"Claws": "c."}, "remastered", 500),
        **family("Lich", 10, {"Other": "o."}, alternate=11),
        **family("Lich", 11, {"Other": "o."}, alternate=10),
        **family("Ghoul", 20, {"Other": "o."}),
    }
    us = [usage("A", "Claws", "c.", 1), usage("B", "Jaws", "j.", 2, family=20)]
    out = fixture.cut(us, fams, ["A", "B"], {"claws"})
    assert [u["creature"] for u in out["usages"]] == ["A"]
    assert set(out["families"]) == {"500", "423"}
    assert out["families"]["500"]["abilities"].keys() == {"claws"}
    assert out["families"]["500"]["alternate_aonid"] == 423
    out = fixture.cut(us, fams, [], {"jaws", "other"})
    assert out["families"]["20"]["abilities"].keys() == {"other"}
    assert out["families"]["10"]["alternate_aonid"] == 11
