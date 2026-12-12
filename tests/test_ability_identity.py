import json
from pathlib import Path

import pytest

from pfsrd2.ability_identity import (
    ability_prose,
    ability_to_raw_json,
    compute_identity_hash,
    is_multi_mode,
    is_short_form,
    jaccard,
    mechanics_veto,
    normalise_prose,
    normalize_text,
    parameter_view,
    route,
)


class TestNormalizeText:
    def test_strips_whitespace(self):
        assert normalize_text("  hello  ") == "hello"

    def test_collapses_internal_whitespace(self):
        assert normalize_text("hello   world") == "hello world"

    def test_handles_newlines_and_tabs(self):
        assert normalize_text("hello\n\tworld") == "hello world"

    def test_empty_string(self):
        assert normalize_text("") == ""

    def test_none(self):
        assert normalize_text(None) == ""

    def test_unicode_normalization(self):
        # NFC normalizes composed vs decomposed unicode
        composed = "\u00e9"  # é as single codepoint
        decomposed = "e\u0301"  # e + combining acute
        assert normalize_text(composed) == normalize_text(decomposed)

    def test_curly_apostrophe(self):
        # Common in AoN text
        text = "can\u2019t use Breath Weapon again"
        result = normalize_text(text)
        assert "\u2019" in result  # preserved, just normalized


class TestComputeIdentityHash:
    def test_same_ability_same_hash(self):
        ability = {
            "name": "Breath Weapon",
            "type": "stat_block_section",
            "subtype": "ability",
            "ability_type": "offensive",
            "text": "The dragon breathes acid.",
        }
        assert compute_identity_hash(ability) == compute_identity_hash(ability)

    def test_different_text_different_hash(self):
        a1 = {"name": "Breath Weapon", "text": "12d6 acid damage"}
        a2 = {"name": "Breath Weapon", "text": "16d6 acid damage"}
        assert compute_identity_hash(a1) != compute_identity_hash(a2)

    def test_different_name_different_hash(self):
        a1 = {"name": "Breath Weapon", "text": "same text"}
        a2 = {"name": "Draconic Frenzy", "text": "same text"}
        assert compute_identity_hash(a1) != compute_identity_hash(a2)

    def test_whitespace_normalized(self):
        a1 = {"name": "Breath Weapon", "text": "hello  world"}
        a2 = {"name": "Breath Weapon", "text": "hello world"}
        assert compute_identity_hash(a1) == compute_identity_hash(a2)

    def test_trait_order_independent(self):
        a1 = {
            "name": "Breath Weapon",
            "traits": [
                {"name": "Acid", "type": "trait"},
                {"name": "Arcane", "type": "trait"},
            ],
        }
        a2 = {
            "name": "Breath Weapon",
            "traits": [
                {"name": "Arcane", "type": "trait"},
                {"name": "Acid", "type": "trait"},
            ],
        }
        assert compute_identity_hash(a1) == compute_identity_hash(a2)

    def test_different_traits_different_hash(self):
        a1 = {
            "name": "Breath Weapon",
            "traits": [{"name": "Acid", "type": "trait"}],
        }
        a2 = {
            "name": "Breath Weapon",
            "traits": [{"name": "Fire", "type": "trait"}],
        }
        assert compute_identity_hash(a1) != compute_identity_hash(a2)

    def test_action_type_included(self):
        a1 = {
            "name": "Breath Weapon",
            "action_type": {"name": "Two Actions"},
        }
        a2 = {
            "name": "Breath Weapon",
            "action_type": {"name": "One Action"},
        }
        assert compute_identity_hash(a1) != compute_identity_hash(a2)

    def test_missing_optional_fields(self):
        # Minimal ability should hash without error
        a1 = {"name": "Grab"}
        h = compute_identity_hash(a1)
        assert isinstance(h, str)
        assert len(h) == 64  # sha256 hex

    def test_frequency_changes_hash(self):
        a1 = {"name": "Corrupt Water", "frequency": "Once per day"}
        a2 = {"name": "Corrupt Water"}
        assert compute_identity_hash(a1) != compute_identity_hash(a2)

    def test_effect_changes_hash(self):
        a1 = {"name": "Corrupt Water", "effect": "Befouls 10 cubic feet"}
        a2 = {"name": "Corrupt Water", "effect": "Befouls 20 cubic feet"}
        assert compute_identity_hash(a1) != compute_identity_hash(a2)

    def test_hash_stability(self):
        """Hash should be deterministic across calls."""
        ability = {
            "name": "Breath Weapon",
            "type": "stat_block_section",
            "subtype": "ability",
            "ability_type": "offensive",
            "text": "The dragon breathes a spray of acid.",
            "frequency": None,
            "action_type": {"name": "Two Actions"},
            "traits": [
                {"name": "Acid", "type": "trait"},
                {"name": "Arcane", "type": "trait"},
                {"name": "Evocation", "type": "trait"},
            ],
        }
        h1 = compute_identity_hash(ability)
        h2 = compute_identity_hash(ability)
        assert h1 == h2

    def test_extra_fields_ignored(self):
        """Fields not in the identity set should not affect the hash."""
        a1 = {
            "name": "Grab",
            "text": "The creature grabs.",
            "links": [{"type": "link", "name": "grabbed"}],
        }
        a2 = {
            "name": "Grab",
            "text": "The creature grabs.",
        }
        assert compute_identity_hash(a1) == compute_identity_hash(a2)


class TestAbilityToRawJson:
    def test_deterministic(self):
        ability = {"name": "Grab", "text": "The creature grabs.", "type": "ability"}
        assert ability_to_raw_json(ability) == ability_to_raw_json(ability)

    def test_sorted_keys(self):
        a1 = {"z": 1, "a": 2}
        a2 = {"a": 2, "z": 1}
        assert ability_to_raw_json(a1) == ability_to_raw_json(a2)

    def test_unicode_preserved(self):
        ability = {"name": "Test", "text": "can\u2019t use"}
        result = ability_to_raw_json(ability)
        assert "\u2019" in result


# --- Same-name identity scoring (PFSRD2-Parser-xr73) ---------------------------

PAIRS = json.loads((Path(__file__).parent / "fixtures" / "xr73_identity_pairs.json").read_text())
FAM = frozenset(PAIRS["family_words"])


def _side(creature, prose, **ab):
    return {"creature": creature, "prose": prose, "ab": ab}


class TestNormaliseProse:
    def test_masks_own_name_numbers_damage_type_and_strike_part(self):
        a = normalise_prose(
            "The red dragon's jaws deal 4d6 fire damage (DC 30).", "Red Dragon", FAM
        )
        b = normalise_prose(
            "The blue dragon's claw deals 3d8 electricity damage (DC 25).", "Blue Dragon", FAM
        )
        assert "fire" not in a and "30" not in a and "red" not in a
        assert a.split()[:3] == b.split()[:3]  # "the <self> <atk>"

    def test_elite_prefix_is_still_self(self):
        assert "<self>" in normalise_prose("The ogre roars.", "Elite Ogre", FAM)

    def test_markdown_links_and_tags_keep_their_words(self):
        assert (
            normalise_prose("[frightened](/Conditions.aspx?ID=1) <b>2</b>", "X", FAM)
            == "frightened #"
        )


class TestShortForm:
    def test_parameter_only_forms(self):
        assert is_short_form("DC 34")
        assert is_short_form("24 hours, DC 26, standby")
        assert is_short_form("")

    def test_one_sentence_ability_is_not_short(self):
        assert not is_short_form("A stygira in an area of bright light is sickened 1.")

    def test_six_words_without_a_period_is_the_limit(self):
        assert is_short_form("one two three four five six")
        assert not is_short_form("one two three four five six seven")


def test_ability_prose_takes_every_meaning_field_and_stage_text():
    ab = {
        "text": "T.",
        "effect": "E.",
        "trigger": "Tr.",
        "requirement": "R.",
        "frequency": "once per day",
        "stages": [{"text": "S1"}, {"text": "S2"}],
        "name": "ignored",
    }
    assert ability_prose(ab) == "T. | E. | Tr. | R. | once per day | S1 | S2"


class TestMechanicsVeto:
    def test_damage_type_alone_is_a_parameter(self):
        a = _side("A", "Deals 4d6 fire damage in a 30-foot cone (DC 30 basic Reflex save).")
        b = _side("B", "Deals 6d6 cold damage in a 60-foot cone (DC 34 basic Reflex save).")
        assert mechanics_veto(a, b) == []

    def test_action_save_and_area_shape_differ(self):
        a = _side(
            "A",
            "Deals 4d6 fire damage in a cone (DC 30 Reflex).",
            action_type={"name": "Two Actions"},
        )
        b = _side(
            "B", "Creatures in the aura take 2d6 fire damage.", action_type={"name": "Reaction"}
        )
        assert set(mechanics_veto(a, b)) == {"act", "save", "dmg"}


class TestRoute:
    def test_overlapping_wording_merges(self):
        a = _side("Hodag", "The DCs of checks to Track a hodag are increased by 10.")
        b = _side("Kaava", "The DCs of checks to Track a kaava are increased by 10.")
        assert route(a, b, FAM)[0] == "merge"

    def test_same_wording_with_different_action_type_goes_to_judge(self):
        text = "The creature makes a tail Strike against each enemy within its reach."
        a = _side("A", text, action_type={"name": "Two Actions"})
        b = _side("B", text, action_type={"name": "Reaction"})
        decision, j, veto = route(a, b, FAM)
        assert (decision, j, veto) == ("judge", 1.0, ["act"])

    def test_unrelated_wording_goes_to_judge(self):
        a = _side("A", "The creature gazes upon a foe, who must attempt a Will save or be doomed.")
        b = _side("B", "The creature turns its head and attempts to Demoralize the triggering foe.")
        assert route(a, b, FAM)[0] == "judge"

    def test_short_form_goes_to_review(self):
        assert (
            route(_side("Lich", "DC 34"), _side("B", "A long sentence about magic."), FAM)[0]
            == "needs_review"
        )

    def test_jaccard_of_two_empty_sets_is_one(self):
        assert jaccard(set(), set()) == 1.0


class TestLabelledPairs:
    """120 hand-labelled same-name pairs (80 gold + 40 held out, labelled before any
    verdict was seen) with the judge verdicts recorded when the pipeline was measured.
    The pipeline must never merge a pair labelled different: a wrong merge corrupts
    an identity, while a false split only leaves two identities, as before."""

    def _outcome(self, p):
        decision = route(p["a"], p["b"], FAM)[0]
        if decision != "judge":
            assert p["judge_verdict"] is None, f"#{p['set']}{p['id']} {p['name']}: routing drifted"
            return decision
        assert p[
            "judge_verdict"
        ], f"#{p['set']}{p['id']} {p['name']}: routing drifted, no recorded verdict"
        return p["judge_verdict"]

    def test_no_pair_labelled_different_is_merged(self):
        wrong = [
            p["name"]
            for p in PAIRS["pairs"]
            if p["label"] == "different" and self._outcome(p) == "merge"
        ]
        assert wrong == []

    def test_both_sets_are_present_and_cover_both_labels(self):
        sets = {(p["set"], p["label"]) for p in PAIRS["pairs"]}
        assert sets == {
            ("gold", "same"),
            ("gold", "different"),
            ("heldout", "same"),
            ("heldout", "different"),
        }
        assert len(PAIRS["pairs"]) == 120


class TestParameterView:
    @pytest.mark.parametrize(
        "rider",
        [
            "Creatures that fail their save become confused for 1 round.",
            "A creature that fails the save also takes 1d6 persistent negative damage.",
            "A creature who takes damage from this breath weapon is exposed to crystal corruption.",
            "On a critical failure, the duration is 1 minute.",
            "If the target was already frightened, it becomes fleeing for 1d4 rounds.",
            "In addition, if the creature was already sickened and fails its save, it is fascinated.",
            "At the beginning of its next turn, each creature that failed must save or be drained 1.",
        ],
    )
    def test_drops_rider_sentences(self, rider):
        assert parameter_view(f"It breathes. {rider} It recharges.") == "It breathes. It recharges."

    def test_keeps_the_main_effect_even_when_it_mentions_the_target(self):
        main = "If the target wasn't already frightened, it must attempt a DC 33 Will save."
        assert parameter_view(main) == main
        main = "Each creature in the area must succeed at a DC 16 Will save or become stupefied 2."
        assert parameter_view(main) == main

    def test_drops_a_persistent_damage_add_on(self):
        text = "It deals 7d6 fire and 2d8 persistent fire damage to every creature."
        assert parameter_view(text) == "It deals 7d6 fire damage to every creature."

    @pytest.mark.parametrize(
        "shape", ["30-foot cone", "60-foot line", "10-foot radius", "10-foot-wide, 60-foot line"]
    )
    def test_masks_the_area_shape(self, shape):
        assert (
            parameter_view(f"It breathes in a {shape} (DC 20).")
            == "It breathes in an area (DC 20)."
        )

    def test_drops_a_lingering_area_after_damage_until_the_recharge(self):
        text = (
            "It breathes acid that deals 6d6 acid damage. The mist persists for 1 round. Anyone"
            " in it coughs. It can't use Breath Weapon again for 1d4 rounds. | 1d4 rounds"
        )
        assert parameter_view(text) == (
            "It breathes acid that deals 6d6 acid damage. It can't use Breath Weapon again for"
            " 1d4 rounds. | 1d4 rounds"
        )

    def test_keeps_a_lingering_area_that_is_the_whole_ability(self):
        text = "It emits poisonous gas. The gas persists for 1 round. Anyone in it is poisoned."
        assert parameter_view(text) == text


class TestIsMultiMode:
    @pytest.mark.parametrize(
        "text",
        [
            "Two ways.\n* **Flame** fire.\n* **Gas** gas.",
            "Roll 1d4.  \n**1.** charm.  \n**2.** sleep.",
            "By colour.\n**Black** (acid) line\n**Blue** (electricity) line",
        ],
    )
    def test_two_named_options(self, text):
        assert is_multi_mode(text)

    @pytest.mark.parametrize(
        "text",
        [
            "One blast of fire.",
            "Only one.\n* **Flame** fire.",
            "Save.\n**Critical Success** none.\n**Success** half.\n**Failure** full.",
        ],
    )
    def test_one_effect_or_degrees_of_success(self, text):
        assert not is_multi_mode(text)
