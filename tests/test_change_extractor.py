import json
from pathlib import Path

import pytest

from pfsrd2 import ability_placement
from pfsrd2.constants import BREATHS, DAMAGING_BREATHS
from pfsrd2.enrichment import change_extractor
from pfsrd2.enrichment.change_extractor import (
    GRANTS_ABILITIES,
    UnmodelledChangeError,
    _build_ability_effects,
    _build_attribute_effects,
    _build_combat_stat_effects,
    _build_damage_effects,
    _build_effects,
    _build_hit_points_effects,
    _build_immunity_effects,
    _build_speed_effects,
    _build_trait_effects,
    _categorize_change_text,
    _extract_names_from_text,
    _level_text_to_conditional,
    _mirror_creature_type_removals,
    _normalize_movement_type,
    choice_bounds,
    damage_adjustment_item,
    enrich_change,
    immunity_to_effects,
)
from pfsrd2.enrichment.change_extractor import (
    _build_strike_effects as _build_strike_effects_public,
)


class TestCategorizeChangeText:
    def test_traits(self):
        assert _categorize_change_text("Add the undead trait.") == "traits"

    def test_combat_stats(self):
        assert (
            _categorize_change_text(
                "Increase AC, attack modifiers, DCs, saving throws, and skill modifiers by 2, and HP by 10."
            )
            == "combat_stats"
        )

    def test_damage(self):
        assert _categorize_change_text("Increase the damage of Strikes by 2.") == "damage"

    def test_senses(self):
        assert _categorize_change_text("Add darkvision.") == "senses"

    def test_immunities(self):
        assert _categorize_change_text("Add immunity to fire.") == "immunities"

    def test_speed(self):
        assert _categorize_change_text("Change Speed to 20 feet.") == "speed"

    def test_level(self):
        assert _categorize_change_text("Increase the creature\u2019s level by 1.") == "level"

    def test_hit_points(self):
        assert _categorize_change_text("hit points based on level") == "hit_points"

    def test_unknown(self):
        assert _categorize_change_text("random nonsense text") == "unknown"

    def test_choice_pool_without_following(self):
        # Primeval Cryptid: no "following", so only choice_bounds sees the pool
        text = "Primeval cryptids gain two abilities from the list below."
        assert _categorize_change_text(text) == "abilities"
        raw = {"text": text, "abilities": [{"name": n} for n in ("Stench", "Shockwave", "X")]}
        enriched, _ = enrich_change(json.dumps(raw), "Primeval Cryptid")
        (effect,) = json.loads(enriched)["effects"]
        assert effect["operation"] == "select"
        sel = effect["selection"]
        assert (sel["min"], sel["max"], len(sel["options"])) == (2, 3, 3)

    def test_empty_string(self):
        assert _categorize_change_text("") == "unknown"

    def test_whitespace_only(self):
        assert _categorize_change_text("   ") == "unknown"


class TestNormalizeMovementType:
    def test_land_to_walk(self):
        assert _normalize_movement_type("land") == "walk"

    def test_swim_unchanged(self):
        assert _normalize_movement_type("swim") == "swim"

    def test_fly_unchanged(self):
        assert _normalize_movement_type("fly") == "fly"

    def test_burrow_unchanged(self):
        assert _normalize_movement_type("burrow") == "burrow"


class TestDamageAdjustmentItem:
    def test_positive_value(self):
        item = damage_adjustment_item(2)
        assert item["formula"] == "+2"
        assert item["type"] == "stat_block_section"
        assert item["subtype"] == "attack_damage"

    def test_negative_value(self):
        item = damage_adjustment_item(-2)
        assert item["formula"] == "-2"

    def test_with_damage_type(self):
        item = damage_adjustment_item(2, damage_type="fire")
        assert item["damage_type"] == "fire"

    def test_with_notes(self):
        item = damage_adjustment_item(2, notes="Vampire")
        assert item["notes"] == "Vampire"

    def test_without_optional_fields(self):
        item = damage_adjustment_item(3)
        assert "damage_type" not in item
        assert "notes" not in item

    def test_zero_value(self):
        item = damage_adjustment_item(0)
        assert item["formula"] == "0"


class TestEnrichChange:
    def test_trait_change(self):
        raw = json.dumps({"text": "Add the undead trait."})
        enriched_str, method = enrich_change(raw, "Vampire")
        assert enriched_str is not None
        assert method == "regex"
        enriched = json.loads(enriched_str)
        assert enriched["change_category"] == "traits"
        assert "effects" in enriched

    def test_unknown_text_returns_none(self):
        raw = json.dumps({"text": "random nonsense text"})
        enriched_str, method = enrich_change(raw, "Test")
        assert enriched_str is None
        assert method is None

    def test_empty_text_returns_none(self):
        raw = json.dumps({"text": ""})
        enriched_str, method = enrich_change(raw, "Test")
        assert enriched_str is None
        assert method is None

    def test_combat_stats_includes_dc_targets(self):
        raw = json.dumps(
            {"text": "Increase AC, attack modifiers, DCs, saving throws by 2, and HP by 10."}
        )
        enriched_str, _ = enrich_change(raw, "Template")
        enriched = json.loads(enriched_str)
        assert enriched["change_category"] == "combat_stats"
        targets = [e["target"] for e in enriched["effects"]]
        # Every place where a creature's own DCs are
        assert [t for t in targets if t.endswith("dc")] == [
            "$.offense.offensive_actions[*].spells.saving_throw.dc",
            "$.defense.automatic_abilities[*].saving_throw[*].dc",
            "$.defense.reactive_abilities[*].saving_throw[*].dc",
            "$.offense.offensive_actions[*].ability.saving_throw[*].dc",
            "$.interaction_abilities[*].saving_throw[*].dc",
        ]

    def test_damage_produces_attack_damage_items(self):
        raw = json.dumps({"text": "Increase the damage of Strikes by 2."})
        enriched_str, _ = enrich_change(raw, "Vampire")
        enriched = json.loads(enriched_str)
        assert enriched["change_category"] == "damage"
        # Should have effects with attack_damage items
        for eff in enriched["effects"]:
            if "item" in eff:
                assert eff["item"]["subtype"] == "attack_damage"
                assert eff["item"]["notes"] == "Vampire"

    def test_speed_uses_walk_not_land(self):
        # "swim" triggers speed category; test that "land" normalizes to "walk"
        raw = json.dumps({"text": "Add a swim Speed of 30 feet."})
        enriched_str, _ = enrich_change(raw, "Test")
        enriched = json.loads(enriched_str)
        assert enriched["change_category"] == "speed"
        for eff in enriched["effects"]:
            if "item" in eff:
                assert eff["item"]["movement_type"] == "swim"

    def test_speed_land_normalizes_to_walk(self):
        # Test _build_speed_effects directly since "land" alone doesn't trigger speed category
        effects = _build_speed_effects("Add a land Speed of 30 feet.")
        assert len(effects) == 1
        assert effects[0]["item"]["movement_type"] == "walk"

    def test_hit_points_with_adjustments(self):
        adjustments = [
            {"type": "stat_block_section", "subtype": "adjustment", "level": "2-4", "hp": "10"},
            {"type": "stat_block_section", "subtype": "adjustment", "level": "5+", "hp": "20"},
        ]
        raw = json.dumps(
            {"text": "Increase hit points based on level.", "_adjustments": adjustments}
        )
        enriched_str, _ = enrich_change(raw, "Template")
        enriched = json.loads(enriched_str)
        assert enriched["change_category"] == "hit_points"
        assert len(enriched["effects"]) == 2
        # Should have level conditionals
        for eff in enriched["effects"]:
            assert "conditional" in eff
            assert "creature_type.level" in eff["conditional"]


class TestBuildSpeedEffects:
    def test_add_swim_speed(self):
        effects = _build_speed_effects("Add a swim Speed of 25 feet.")
        assert len(effects) == 1
        assert effects[0]["item"]["movement_type"] == "swim"
        assert effects[0]["item"]["value"] == 25

    def test_change_speed_to_value(self):
        effects = _build_speed_effects("Change Speed to 20 feet if higher.")
        assert len(effects) == 1
        assert effects[0]["operation"] == "replace"
        assert effects[0]["value"] == 20
        assert "walk" in effects[0]["target"]

    def test_half_land_speed_normalizes_to_walk(self):
        effects = _build_speed_effects(
            "Add a fly Speed equal to half its land Speed, minimum 20 feet."
        )
        assert len(effects) == 1
        assert effects[0]["item"]["movement_type"] == "fly"
        assert "walk" in effects[0]["value_from"]


def _type_adds(effects):
    """add_item effects on the creature-type list (badge mirrors excluded)."""
    return [
        e
        for e in effects
        if e["operation"] == "add_item" and e["target"] == "$.creature_type.creature_types"
    ]


def _badge_adds(effects):
    return [
        e
        for e in effects
        if e["operation"] == "add_item" and e["target"] == "$.creature_type.traits"
    ]


def _links(*names):
    return [
        {"type": "link", "name": n, "game-obj": "Traits", "aonid": i} for i, n in enumerate(names)
    ]


class TestBuildTraitEffects:
    def test_add_multiple_traits(self):
        effects = _build_trait_effects("Add the ghost, spirit, and undead traits.")
        adds = _type_adds(effects)
        assert len(adds) == 3
        names = {e["name"] for e in adds}
        assert names == {"Ghost", "Spirit", "Undead"}
        # every type-list add mirrors into the badge array (v25)
        badge_names = {e["item"]["name"] for e in _badge_adds(effects)}
        assert names <= badge_names

    def test_gains_traits(self):
        effects = _build_trait_effects("The creature gains the undead and vampire traits.")
        adds = _type_adds(effects)
        assert len(adds) == 2
        names = {e["name"] for e in adds}
        assert names == {"Undead", "Vampire"}
        badge_names = {e["item"]["name"] for e in _badge_adds(effects)}
        assert names <= badge_names

    def test_replace_trait(self, monkeypatch):
        # Pin the creature-type set so the test is deterministic regardless
        # of the local enrichment DB state (empty in CI).
        monkeypatch.setattr(change_extractor, "_CREATURE_TYPES_CACHE", frozenset({"human"}))
        effects = _build_trait_effects("Replace the human trait with the dwarf trait.")
        remove_effects = [e for e in effects if e["operation"] == "remove_item"]
        add_effects = [e for e in effects if e["operation"] == "add_item"]
        # Removing a creature type also removes its badge copy from
        # $.creature_type.traits (mirrored removal).
        assert len(remove_effects) == 2
        assert all(e["name"] == "Human" for e in remove_effects)
        assert [e["target"] for e in remove_effects] == [
            "$.creature_type.creature_types",
            "$.creature_type.traits",
        ]
        assert len(add_effects) == 1
        # Badge-array adds carry the full canonical trait object (a
        # name-only badge crashes the display's trait.classes access).
        item = add_effects[0]["item"]
        assert item["name"].lower() == "dwarf"
        assert item["game-id"]
        assert "classes" in item

    def test_mirror_inserts_traits_removal_after_type_removal(self):
        effects = _mirror_creature_type_removals(
            [
                {
                    "name": "Human",
                    "operation": "remove_item",
                    "target": "$.creature_type.creature_types",
                },
                {
                    "name": "Orc",
                    "operation": "add_item",
                    "target": "$.creature_type.creature_types",
                },
            ]
        )
        assert effects == [
            {
                "name": "Human",
                "operation": "remove_item",
                "target": "$.creature_type.creature_types",
            },
            {
                "name": "Human",
                "operation": "remove_item",
                "target": "$.creature_type.traits",
            },
            {
                "name": "Orc",
                "operation": "add_item",
                "target": "$.creature_type.creature_types",
            },
        ]

    def test_mirror_conditional_removal_carries_conditional(self):
        conditional = "$.creature_type.creature_types[?(@ == 'Aquatic')]"
        effects = _mirror_creature_type_removals(
            [
                {
                    "name": "Aquatic",
                    "operation": "remove_item",
                    "target": "$.creature_type.creature_types",
                    "conditional": conditional,
                }
            ]
        )
        assert len(effects) == 2
        mirror = effects[1]
        assert mirror["target"] == "$.creature_type.traits"
        assert mirror["conditional"] == conditional

    def test_mirror_skips_plain_trait_removals(self):
        effects = _mirror_creature_type_removals(
            [{"name": "Mindless", "operation": "remove_item", "target": "$.traits"}]
        )
        assert len(effects) == 1

    def test_link_based_extraction_avoids_fragments(self):
        """pfsrd2-bfy: use Traits links instead of regex to avoid sentence fragments."""
        text = "Add the skeleton and undead traits and, optionally, the mindless trait."
        links = [
            {"type": "link", "name": "skeleton", "game-obj": "Traits", "aonid": 236},
            {"type": "link", "name": "undead", "game-obj": "Traits", "aonid": 160},
            {"type": "link", "name": "mindless", "game-obj": "Traits", "aonid": 108},
        ]
        effects = _build_trait_effects(text, links)
        # Skeleton and Undead are mandatory add_item
        mandatory = {e["name"] for e in _type_adds(effects)} | {
            e["item"]["name"] for e in _badge_adds(effects)
        }
        assert {"Skeleton", "Undead"} <= mandatory
        # Mindless is optional (select with min=0)
        selects = [e for e in effects if e["operation"] == "select"]
        assert len(selects) == 1
        assert selects[0]["selection"]["min"] == 0
        assert selects[0]["selection"]["max"] == 1
        # Options are full effect objects
        opts = selects[0]["selection"]["options"]
        assert len(opts) == 1
        assert opts[0]["name"] == "Mindless"
        assert opts[0]["operation"] == "add_item"
        # Should NOT contain fragments
        for e in effects:
            assert "Traits And" not in e.get("name", "")
            assert "Optionally" not in e.get("name", "")

    def test_link_based_extraction_water_template(self):
        """Water template: 'either the amphibious or aquatic' is a choice of one."""
        text = "Add the water trait and either the amphibious or aquatic trait."
        links = [
            {"type": "link", "name": "water", "game-obj": "Traits", "aonid": 165},
            {"type": "link", "name": "amphibious", "game-obj": "Traits", "aonid": 13},
            {"type": "link", "name": "aquatic", "game-obj": "Traits", "aonid": 14},
        ]
        effects = _build_trait_effects(text, links)
        # Water is mandatory
        mandatory = {
            e.get("name") or (e.get("item") or {}).get("name")
            for e in effects
            if e["operation"] == "add_item"
        }
        assert mandatory == {"Water"}
        # Amphibious/Aquatic is a choice (select with min=1, max=1)
        selects = [e for e in effects if e["operation"] == "select"]
        assert len(selects) == 1
        assert selects[0]["selection"]["min"] == 1
        assert selects[0]["selection"]["max"] == 1
        # Options are full effect objects
        opts = selects[0]["selection"]["options"]
        assert len(opts) == 2
        opt_names = {o["name"] for o in opts}
        assert opt_names == {"Amphibious", "Aquatic"}
        assert all(o["operation"] == "add_item" for o in opts)

    def test_gains_then_remove_keeps_gained_traits_added(self):
        """Sporeborn: a later "Remove any traits ..." sentence must not turn
        the traits it gains into removals (PFSRD2-Parser-rx0c)."""
        text = (
            "A sporeborn gains the fungus, mindless, rare, and sporeborn traits. "
            "Remove any traits that represent its life, such as animal or humanoid."
        )
        effects = _build_trait_effects(text)
        assert not [e for e in effects if e["operation"] == "remove_item"]
        badge = {e["item"]["name"] for e in _badge_adds(effects)}
        assert {"Fungus", "Mindless", "Rare", "Sporeborn"} <= badge

    def test_conditional_swap_adds_before_gated_removal(self):
        """Rumored cryptid: the animal->beast swap applies only to animals,
        and the engine checks each gate against the already-patched
        creature, so the Beast add must come before the Animal removal."""
        text = (
            "- Add the rare trait. If the creature was an animal, it loses the "
            "animal trait and gains the beast trait."
        )
        links = [
            {"type": "link", "name": n, "game-obj": "Traits", "aonid": i}
            for i, n in enumerate(["rare", "animal", "beast"])
        ]
        effects = _build_trait_effects(text, links)
        gate = "$.creature_type.creature_types[?(@=='Animal')] != null"
        # "Add the rare trait" sets both the badge and the rarity string
        rare = [e for e in _badge_adds(effects) if e["item"]["name"] == "Rare"]
        assert rare
        assert {e["value"] for e in effects if e["target"] == "$.creature_type.rarity"} == {"Rare"}
        beast = [e for e in _type_adds(effects) if e["name"] == "Beast"]
        removes = [e for e in effects if e["operation"] == "remove_item"]
        assert beast[0]["conditional"] == gate
        assert {e["name"] for e in removes} == {"Animal"}
        assert all(e["conditional"] == gate for e in removes)
        assert effects.index(beast[0]) < min(effects.index(e) for e in removes)

    def test_rarity_increase_is_not_a_trait_removal(self):
        """Primeval cryptid: "increase rarity to uncommon if it was common or
        rare if it was uncommon" steps rarity; it removes no rarity badge."""
        text = (
            "- Increase the creature's rarity to uncommon if it was common or rare if it "
            "was uncommon. If the creature was an animal, it loses the animal trait and "
            "gains the beast trait."
        )
        links = [
            {"type": "link", "name": n, "game-obj": "Traits", "aonid": i}
            for i, n in enumerate(["uncommon", "rare", "animal", "beast"])
        ]
        effects = _build_trait_effects(text, links)
        removed = {e["name"] for e in effects if e["operation"] == "remove_item"}
        assert removed == {"Animal"}
        assert {e["value"] for e in effects if e["target"] == "$.creature_type.rarity"} == {
            "Uncommon",
            "Rare",
        }

    def test_rarity_badge_and_string_move_together(self):
        """Engine conditionals cannot compare strings, so rarity is keyed on
        badges: an Uncommon badge is swapped for Rare, a creature with no
        rarity badge gets one, and the string follows the badge."""
        effects = _build_trait_effects("It gains the rare trait.")
        swap = [e for e in effects if e["operation"] == "replace" and "Uncommon" in e["target"]]
        assert swap and swap[0]["value"]["name"] == "Rare"
        add = [e for e in _badge_adds(effects) if e["item"]["name"] == "Rare"][0]
        assert "[?(@.name=='Rare')] == null" in add["conditional"]
        assert "[?(@.name=='Unique')] == null" in add["conditional"]
        string = [e for e in effects if e["target"] == "$.creature_type.rarity"][0]
        assert string["conditional"] == "$.creature_type.traits[?(@.name=='Rare')] != null"
        assert effects.index(add) < effects.index(string)
        assert not any("'Common'" in (e.get("conditional") or "") for e in effects)

    def test_override_rarity_add_is_expanded_once(self):
        """Override seeding canonicalizes hand-written effects, so a plain
        Rare badge add (Blackfrost Dead) gets the same rarity change, and
        re-seeding an expanded list leaves it unchanged."""
        plain = [{"operation": "add_item", "target": "$.creature_type.traits", "name": "Rare"}]
        once = change_extractor.canonicalize_trait_effects(plain)
        assert [e for e in once if e["target"] == "$.creature_type.rarity"]
        assert change_extractor.canonicalize_trait_effects(once) == once

    @pytest.mark.parametrize(
        "text, name, op",
        [
            ("remove the undead trait.", "undead", "remove_item"),
            ("it has the ghost trait.", "ghost", "add_item"),
            ("all of them have the cold trait.", "cold", "add_item"),
            ("it gains the beast trait, then loses the animal trait.", "animal", "remove_item"),
            ("it gains the beast trait, then loses the animal trait.", "beast", "add_item"),
            # an add verb after a remove verb wins for the later trait
            ("it loses the fire trait but has the cold trait.", "cold", "add_item"),
            ("it loses the fire trait and adds the cold trait.", "cold", "add_item"),
            ("it loses the fire trait; all have the cold trait.", "cold", "add_item"),
            ("it loses the fire or cold traits.", "fire", "remove_item"),
            # no "the X trait" list: falls back to the first mention
            ("the creature loses fire immunity", "fire", "remove_item"),
        ],
    )
    def test_operation_follows_nearest_verb(self, text, name, op):
        assert change_extractor._trait_operation(text, name) == op

    def test_gate_reads_it_is_form(self):
        effects = _build_trait_effects("If it is a plant, it gains the wood trait.", _links("wood"))
        wood = [e for e in _type_adds(effects) if e["name"] == "Wood"]
        assert wood[0]["conditional"] == "$.creature_type.creature_types[?(@=='Plant')] != null"

    def test_review_errors_carry_their_reason_kind(self):
        assert issubclass(change_extractor.TraitLookupError, change_extractor.ChangeReviewError)
        assert change_extractor.TraitLookupError("x").kind == "unknown_trait"
        assert change_extractor.UnmodelledChangeError("x").kind == "unmodelled"

    def test_condition_trait_from_links_is_skipped_by_the_gate(self):
        """The condition's own trait reaches _trait_gate via links (no
        "remove it" special case here) and must not become an add."""
        effects = _build_trait_effects(
            "If the creature has the cold trait, it gains the water trait.", _links("cold", "water")
        )
        assert {e["name"] for e in _type_adds(effects)} == {"Water"}
        assert {e["item"]["name"] for e in _badge_adds(effects)} == {"Water"}

    def test_unknown_badge_gate_goes_to_review(self, monkeypatch):
        def unknown(name):
            raise change_extractor.TraitLookupError(name)

        monkeypatch.setattr(change_extractor, "trait_item", unknown)
        with pytest.raises(change_extractor.TraitLookupError):
            change_extractor._trait_gate(
                "if the creature has the shiny trait, it gains the water trait.", "water"
            )

    @pytest.mark.parametrize(
        "text",
        [
            "- If the base creature was an animal, it gains the beast trait.",
            "If it was an animal, it gains the beast trait.",
        ],
    )
    def test_gate_clause_variants(self, text):
        _, cond = change_extractor._trait_gate(text.lower(), "beast")
        assert cond == "$.creature_type.creature_types[?(@=='Animal')] != null"

    def test_raise_rarity_exact_effects(self):
        """Badges, not strings, decide each step (engine conditionals cannot
        compare strings); every condition is pinned."""
        assert change_extractor._raise_rarity() == [
            {
                "operation": "replace",
                "target": "$.creature_type.traits[?(@.name=='Uncommon')]",
                "value": change_extractor.trait_item("Rare"),
            },
            {
                "operation": "add_item",
                "conditional": "$.creature_type.traits[?(@.name=='Uncommon')] == null"
                " && $.creature_type.traits[?(@.name=='Rare')] == null"
                " && $.creature_type.traits[?(@.name=='Unique')] == null",
                "target": "$.creature_type.traits",
                "item": change_extractor.trait_item("Uncommon"),
            },
            {
                "operation": "replace",
                "conditional": "$.creature_type.traits[?(@.name=='Rare')] != null",
                "target": "$.creature_type.rarity",
                "value": "Rare",
            },
            {
                "operation": "replace",
                "conditional": "$.creature_type.traits[?(@.name=='Uncommon')] != null",
                "target": "$.creature_type.rarity",
                "value": "Uncommon",
            },
        ]

    def test_raise_keyword_steps_rarity(self):
        effects = _build_trait_effects("Raise the creature's rarity by one step.")
        assert effects[0]["target"] == "$.creature_type.traits[?(@.name=='Uncommon')]"

    def test_rarity_step_text_adds_no_rarity_badge_of_its_own(self):
        """The rarity words in a rarity-step sentence are steps, not trait
        adds: only _raise_rarity's two string replaces touch the string."""
        effects = _build_trait_effects(
            "Increase the creature's rarity to uncommon if it was common or rare if it was uncommon.",
            _links("uncommon", "rare"),
        )
        assert len([e for e in effects if e["target"] == "$.creature_type.rarity"]) == 2

    def test_duplicate_trait_names_collected_once(self):
        assert change_extractor._collect_trait_names(
            "add the beast trait.", _links("beast", "Beast")
        ) == ["Beast"]

    def test_gate_on_badge_trait_filters_by_name(self):
        """A gate trait that is not a creature type lives in the badge array,
        whose elements are objects: the filter reads @.name."""
        effects = _build_trait_effects(
            "If the creature has the cold trait, it gains the water trait."
        )
        water = [e for e in _type_adds(effects) if e["name"] == "Water"]
        assert water[0]["conditional"] == "$.creature_type.traits[?(@.name=='Cold')] != null"

    def test_trait_named_in_the_condition_is_not_an_effect(self):
        """Amphibious: "If the creature has the aquatic trait, remove it" must
        not ADD the aquatic trait it tests for."""
        effects = _build_trait_effects(
            "Add the amphibious trait. If the creature has the aquatic trait, remove it."
        )
        assert "Aquatic" not in {e.get("name") for e in _type_adds(effects)}
        assert {e["name"] for e in effects if e["operation"] == "remove_item"} == {"Aquatic"}

    @pytest.mark.parametrize(
        "text",
        [
            "Add the wood trait. If the creature is a growing plant, you can also add the plant trait.",
            "If the creature is not an animal, it gains the beast trait.",
            "If the creature was a humanoid or animal, it gains the beast trait.",
        ],
    )
    def test_condition_that_is_not_one_trait_goes_to_review(self, text):
        with pytest.raises(change_extractor.UnmodelledChangeError):
            _build_trait_effects(text, _links("wood", "plant", "beast"))

    def test_gated_badge_removal_runs_before_type_removal(self):
        """The badge removal's gate reads the type list, so the type-list
        removal must come after it or the Animal badge survives."""
        effects = _build_trait_effects(
            "If the creature was an animal, it loses the animal trait and gains the beast trait.",
            _links("animal", "beast"),
        )
        removes = [e["target"] for e in effects if e["operation"] == "remove_item"]
        assert removes == ["$.creature_type.traits", "$.creature_type.creature_types"]

    def test_rarity_raise_runs_before_other_badge_adds(self):
        """The engine runs target+operation groups in first-seen order, so the
        Uncommon->Rare swap must precede the Beast badge add or a Common
        creature steps twice."""
        effects = _build_trait_effects(
            "Increase the creature's rarity to uncommon if it was common or rare if it "
            "was uncommon. If the creature was an animal, it loses the animal trait and "
            "gains the beast trait."
        )
        assert effects[0]["operation"] == "replace"
        assert effects[0]["target"] == "$.creature_type.traits[?(@.name=='Uncommon')]"

    def test_rarity_mentioned_without_increase_does_not_step(self):
        effects = _build_trait_effects("Its rarity does not change; it gains the beast trait.")
        assert not [e for e in effects if e["target"] == "$.creature_type.rarity"]

    @pytest.mark.parametrize(
        "rarity, swapped",
        [("Uncommon", []), ("Rare", ["Uncommon"]), ("Unique", ["Uncommon", "Rare"])],
    )
    def test_set_rarity_swaps_only_lower_badges(self, rarity, swapped):
        effects = change_extractor._set_rarity(rarity)
        swaps = [e["target"] for e in effects if e["target"].startswith("$.creature_type.traits[")]
        assert swaps == [f"$.creature_type.traits[?(@.name=='{r}')]" for r in swapped]
        assert effects[-1] == {
            "operation": "replace",
            "conditional": f"$.creature_type.traits[?(@.name=='{rarity}')] != null",
            "target": "$.creature_type.rarity",
            "value": rarity,
        }

    def test_conditional_rarity_add_goes_to_review(self):
        gated = [
            {
                "operation": "add_item",
                "target": "$.creature_type.traits",
                "conditional": "$.creature_type.level >= 5",
                "item": {"name": "Rare"},
            }
        ]
        with pytest.raises(change_extractor.ChangeReviewError):
            change_extractor.canonicalize_trait_effects(gated)

    def test_non_trait_links_ignored(self):
        """Links with game-obj != Traits should not be extracted as traits."""
        text = "Add the undead trait."
        links = [
            {"type": "link", "name": "undead", "game-obj": "Traits", "aonid": 160},
            {"type": "link", "name": "Bestiary", "game-obj": "Sources", "aonid": 2},
        ]
        effects = _build_trait_effects(text, links)
        names = {e.get("name") or (e.get("item") or {}).get("name") for e in effects}
        assert "Undead" in names
        assert "Bestiary" not in names


class TestBuildCombatStatEffects:
    def test_increase_ac_attack_dcs_saves(self):
        text = "Increase AC, attack modifiers, DCs, saving throws by 2."
        effects = _build_combat_stat_effects(text)
        targets = [e["target"] for e in effects]
        # Should include AC
        assert any("ac" in t for t in targets)
        # Should include attack
        assert any("attack" in t for t in targets)
        # Should include 5 DC targets
        dc_targets = [t for t in targets if "dc" in t.lower()]
        assert len(dc_targets) == 5
        # Should include saves
        save_targets = [t for t in targets if "saves" in t]
        assert len(save_targets) == 3  # fort, ref, will
        # All values positive
        for eff in effects:
            assert eff["value"] == 2

    @pytest.mark.parametrize("verb, value", [("Increase", 1), ("Decrease", -1)])
    @pytest.mark.parametrize("whose", ["its", "their", "the creature's", "the creature\u2019s"])
    def test_a_level_in_the_list_changes_too(self, verb, value, whose):
        rest = "AC, attack modifiers, DCs, saving throws, and skill modifiers by 1."
        level, *others = _build_combat_stat_effects(f"- {verb} {whose} level, {rest}")
        assert level == {
            "target": "$.creature_type.level",
            "operation": "adjustment",
            "value": value,
        }
        assert others == _build_combat_stat_effects(f"- {verb} its {rest}")

    @pytest.mark.parametrize(
        "text",
        [
            "Increase its AC by 1. Use the moderate value for a creature of its level.",
            "Increase its AC by 1 for its level, as the table says.",
            "Increase its AC, based on its level by 2.",
            "Increase their AC, based on their level by 2.",
        ],
    )
    def test_a_level_outside_the_list_does_not_change(self, text):
        targets = [e["target"] for e in _build_combat_stat_effects(text)]
        assert targets == ["$.defense.ac.value"]

    @pytest.mark.parametrize(
        "text",
        [
            "It gains fast healing.",
            "It is leveled to the ground.",
            "Use the moderate AC for a creature of its level.",
        ],
    )
    def test_a_text_with_no_amount_and_no_level_change_has_no_effect(self, text):
        assert _build_combat_stat_effects(text) == []

    @pytest.mark.parametrize(
        "text",
        [
            "Increase its level and AC by 1.",
            "Increase its AC, level, and DCs by 1.",
            "Increase the level, AC by 1.",
            "Increase its levels, AC by 1.",
            "Increase its AC by 1 and its level by 1.",
            "Increase its AC by 1. Increase its level, saves by 1.",
            "Increase its level, AC by 1 and its level by 1.",
            "Its level changes. Increase its level, AC by 1.",
            "Increase its level.",
        ],
    )
    def test_a_level_listed_another_way_raises(self, text):
        with pytest.raises(UnmodelledChangeError, match="level in a combat change"):
            _build_combat_stat_effects(text)

    def test_a_level_leaves_single_saves_alone(self):
        level, *saves = _build_combat_stat_effects("Increase its level, Fort, and Will by 1.")
        assert level["target"] == "$.creature_type.level"
        assert {e["target"] for e in saves} == {
            "$.defense.saves.fort.value",
            "$.defense.saves.will.value",
        }

    def test_decrease_negative_values(self):
        text = "Decrease AC, attack modifiers by 2."
        effects = _build_combat_stat_effects(text)
        for eff in effects:
            assert eff["value"] == -2

    def test_attack_emits_spell_attack_target(self):
        """pfsrd2-j7ko: 'attack modifiers' must bump strike attack AND spell attack."""
        text = "Increase attack modifiers by 2."
        effects = _build_combat_stat_effects(text)
        targets = [e["target"] for e in effects]
        assert "$.offense.offensive_actions[*].attack.bonus.bonuses" in targets
        assert "$.offense.offensive_actions[*].spells.spell_attack" in targets


class TestBuildHitPointsEffects:
    def test_with_adjustments(self):
        adjustments = [
            {"type": "stat_block_section", "subtype": "adjustment", "level": "1-4", "hp": "5"},
            {"type": "stat_block_section", "subtype": "adjustment", "level": "5+", "hp": "15"},
        ]
        effects = _build_hit_points_effects("Increase hit points based on level.", adjustments)
        assert len(effects) == 2
        assert all(e["target"] == "$.defense.hitpoints[*].hp" for e in effects)
        assert all("conditional" in e for e in effects)

    def test_without_adjustments(self):
        effects = _build_hit_points_effects("Increase hit points based on level.", None)
        assert effects == []


class TestLevelTextToConditional:
    def test_range(self):
        result = _level_text_to_conditional("2-4")
        assert result == "$.creature_type.level >= 2 && $.creature_type.level <= 4"

    def test_plus_suffix(self):
        result = _level_text_to_conditional("20+")
        assert result == "$.creature_type.level >= 20"

    def test_or_lower(self):
        result = _level_text_to_conditional("1 or lower")
        assert result == "$.creature_type.level <= 1"

    def test_single_number(self):
        result = _level_text_to_conditional("5")
        assert result == "$.creature_type.level == 5"

    def test_en_dash_range(self):
        """pfsrd2-sz3: en-dash should be treated as range separator."""
        result = _level_text_to_conditional("4\u20138")
        assert result == "$.creature_type.level >= 4 && $.creature_type.level <= 8"

    def test_em_dash_range(self):
        result = _level_text_to_conditional("9\u201413")
        assert result == "$.creature_type.level >= 9 && $.creature_type.level <= 13"

    @pytest.mark.parametrize("text", ["15 or higher", "21 or greater", "15 or more"])
    def test_or_higher(self, text):
        """Legacy vampire/ravener rows; these fell through to '== N'."""
        num = text.split()[0]
        assert _level_text_to_conditional(text) == f"$.creature_type.level >= {num}"


class TestExtractNamesFromText:
    def test_simple_list(self):
        result = _extract_names_from_text("immunities: fire, cold, poison.", "immunities:")
        assert result == ["fire", "cold", "poison"]

    def test_colon_after_descriptive_text(self):
        """pfsrd2-3e5: colon separates description from actual names."""
        result = _extract_names_from_text(
            "weaknesses, with a value based on the creature's level: force, ghost touch, positive.",
            "weaknesses",
        )
        assert result == ["force", "ghost touch", "positive"]

    def test_no_match(self):
        result = _extract_names_from_text("no marker here", "immunities:")
        assert result == []


class TestBuildDamageEffects:
    def test_magical_trait_added(self):
        """pfsrd2-yyr: 'Strikes are magical' should add magical trait."""
        text = "The damage of physical Strikes changes to negative damage, and those Strikes are magical."
        effects = _build_damage_effects(text, "Ghost")
        ops = [e["operation"] for e in effects]
        assert "replace" in ops
        assert "add_item" in ops
        magical = [
            e
            for e in effects
            if e.get("operation") == "add_item" and e.get("item", {}).get("name") == "Magical"
        ]
        assert len(magical) == 1
        # The canonical trait object, not a name-only stub (Data #19 regen)
        assert magical[0]["item"]["game-obj"] == "Traits"

    @pytest.mark.parametrize(
        ("breath", "persistent"),
        [
            ("Breath Weapon deals an additional 4d6 persistent void damage", True),
            ("breath abilities deal an additional 4d6 void damage", False),
        ],
    )
    def test_ravener_melee_and_breath_damage(self, breath, persistent):
        text = (
            "- The ravener's melee strikes deal an additional 2d6 void damage, "
            f"and their damaging {breath}."
        )
        # As the change store holds it
        assert _build_damage_effects(f"<li>{text[2:]}</li>", "Ravener") == (
            _build_damage_effects(text, "Ravener")
        )
        assert _build_damage_effects(text.replace("void", "<i>void</i>"), "Ravener") == (
            _build_damage_effects(text, "Ravener")
        )
        melee, *breaths = _build_damage_effects(text, "Ravener")
        item = {
            "type": "stat_block_section",
            "subtype": "attack_damage",
            "formula": "2d6",
            "damage_type": "void",
            "notes": "Ravener",
        }
        assert melee == {
            "target": "$.offense.offensive_actions[?(@.attack.attack_type=='melee')].attack.damage",
            "operation": "add_item",
            "item": item,
        }
        breath_item = item | {"formula": "4d6"} | ({"persistent": True} if persistent else {})
        # Each effect has its own item, so changing one leaves the others alone
        assert len({id(e["item"]) for e in breaths}) == len(breaths)
        for name, effect in zip(DAMAGING_BREATHS, breaths, strict=True):
            escaped = name.replace("'", "\\'")
            target = f"$.offense.offensive_actions[?(@.name=='{escaped}')].ability.damage"
            assert effect == {
                "conditional": f"{target} != null",
                "target": target,
                "operation": "add_item",
                "item": breath_item,
            }

    def test_extra_damage_without_a_source_has_no_notes(self):
        (effect,) = _build_damage_effects(
            "The ravener's melee strikes deal an additional 2d6 void damage."
        )
        assert "notes" not in effect["item"]

    def test_breaths_added_for_damage(self):
        assert DAMAGING_BREATHS[len(BREATHS) :] == (
            "Drake Breath",
            "Explosive Breath",
            "Focused Breath Weapon",
            "Scattershot",
            "Storm Breath",
        )
        assert len(set(DAMAGING_BREATHS)) == len(DAMAGING_BREATHS), "each gets the dice once"

    @pytest.mark.parametrize(
        "text",
        [
            "Its claws deal an additional 1d6 fire damage.",
            "Its bite deals an additional 1d6 fire damage.",
            "The ravener's melee strikes deal an additional 2d6 void damage and 1d6 cold damage.",
            "The ravener's ranged and melee strikes deal an additional 2d6 void damage.",
            "The ravener's melee strikes deal an additional 1d6 persistent damage.",
            "The young ravener's melee strikes deal an additional 2d6 void damage.",
            "Its melee strikes deal an additional 2d6 void damage.",
            "The ravener's melee strikes deal an additional 2d6 void damage, and sometimes damaging "
            "breath abilities deal an additional 4d6 void damage.",
            "It deals 1d6 cold damage. The ravener's melee strikes deal an additional 2d6 void damage.",
            "The ravener's melee strikes deal an additional 2d6 void damage, and their claws deal 1d6 "
            "cold damage.",
        ],
    )
    def test_new_extra_damage_wording_fails(self, text):
        with pytest.raises(AssertionError, match="new wording"):
            _build_damage_effects(text, "Test")

    @pytest.mark.parametrize(
        "text",
        [
            "- They gain the undead trait and the Necril language.",
            "- They gain the undead and unholy traits, as well as the Necril language.",
            "<li>They gain the undead trait and the Necril language. </li>",
            '- They gain the undead trait and the <a href="Languages.aspx?ID=20">Necril</a> language.',
        ],
    )
    def test_language_gained_with_traits(self, text):
        effects = _build_effects(text, "traits", "Ravener")
        assert [e["item"] for e in effects if "languages" in e["target"]] == [
            {"type": "stat_block_section", "subtype": "language", "name": "Necril"}
        ]
        assert any(e.get("name") == "Undead" for e in effects)

    @pytest.mark.parametrize(
        "text",
        [
            "- They gain the undead trait and the Necril and Draconic languages.",
            "- They gain the Necril language and the undead trait.",
            "- They gain the undead or evil trait and the Necril language.",
            "- They gain the undead and evil and unholy traits and the Necril language.",
            "- Gain the undead trait and the Necril language.",
            "- It gains the undead trait and the Necril language.",
            "- They gain the ability to fly and the undead trait and the Necril language.",
            "- They fly. They gain the undead trait and the Necril language.",
            "- They gain the undead trait and the Necril language. They fly.",
            "- They gain the undead trait and the Necril language and the Draconic language.",
            "- They gain the undead trait, the Draconic language, the evil trait and the Necril language.",
        ],
    )
    def test_new_gained_language_wording_fails(self, text):
        with pytest.raises(AssertionError, match="new language wording"):
            _build_effects(text, "traits", "Test")

    @pytest.mark.parametrize(
        ("text", "names", "conditional"),
        [
            ("- Add the Necril and Draconic languages.", ["Necril", "Draconic"], None),
            (
                "- If it has any languages, add Pyric.",
                ["Pyric"],
                "$.statistics.languages.languages != null",
            ),
        ],
    )
    def test_added_languages(self, text, names, conditional):
        effects = _build_effects(text, "languages", "Test")
        assert effects == [
            {
                "target": "$.statistics.languages.languages",
                "operation": "add_item",
                "item": {"type": "stat_block_section", "subtype": "language", "name": name},
            }
            | ({"conditional": conditional} if conditional else {})
            for name in names
        ]

    @pytest.mark.parametrize(
        "text",
        [
            "- They gain the undead trait.",
            # Sporeborn: loses its languages, in another sentence
            "A sporeborn gains the fungus trait. Remove any traits that represent its life, such "
            "as animal, as well as all languages.",
        ],
    )
    def test_no_language_when_none_is_gained(self, text):
        effects = _build_effects(text, "traits", "Test")
        assert effects and not any("languages" in e["target"] for e in effects)

    def test_no_magical_without_keyword(self):
        text = "The damage of physical Strikes changes to negative damage."
        effects = _build_damage_effects(text, "Ghost")
        magical = [e for e in effects if e.get("operation") == "add_item"]
        assert len(magical) == 0

    LIMITED = (
        "{verb} the damage of its Strikes and other offensive abilities by {base}. "
        "If the creature has limits on how many times or how often it can use an ability "
        "(such as a spellcaster's spells or a dragon's Breath Weapon), "
        "{lower} the damage by {limited} instead."
    )

    @staticmethod
    def _formulas(effects):
        """(Strikes, abilities at will, abilities of limited use, the spell note)."""
        damage = [e["item"]["formula"] for e in effects if e["target"].endswith(".damage")]
        notes = [e["item"] for e in effects if e["target"].endswith(".spells.notes")]
        return (*damage, *notes)

    @pytest.mark.parametrize(
        "name,verb,base,limited,expected",
        [
            ("Elite", "Increase", 2, 4, "damage +2 at will or +4 limited use (Elite)"),
            ("Weak", "Decrease", 2, 4, "damage -2 at will or -4 limited use (Weak)"),
            ("", "Increase", 2, 4, "damage +2 at will or +4 limited use"),
        ],
    )
    def test_limited_use_spell_note(self, name, verb, base, limited, expected):
        """Spells have no damage field to change, so one note gives both amounts."""
        text = self.LIMITED.format(verb=verb, lower=verb.lower(), base=base, limited=limited)
        effects = _build_damage_effects(text, name)
        sign = "+" if verb == "Increase" else "-"
        assert self._formulas(effects) == (f"{sign}{base}",) * 2 + (f"{sign}{limited}", expected)

    def test_who_gets_which_amount(self):
        """Strikes and abilities at will get the first amount, abilities of limited use the other."""
        text = self.LIMITED.format(verb="Increase", lower="increase", base=2, limited=4)
        ability = "$.offense.offensive_actions[*].ability"
        assert [
            (e["conditional"], e["target"], e["item"]["formula"], e["item"]["notes"])
            for e in _build_damage_effects(text, "Elite")
            if e["target"].endswith(".damage")
        ] == [
            ("default", "$.offense.offensive_actions[*].attack.damage", "+2", "Elite"),
            (
                f"{ability}.damage != null && {ability}.frequency == null",
                f"{ability}.damage",
                "+2",
                "Elite",
            ),
            (
                f"{ability}.damage != null && {ability}.frequency != null",
                f"{ability}.damage",
                "+4",
                "Elite, limited use",
            ),
        ]

    def test_damage_notes_without_a_source_name(self):
        text = self.LIMITED.format(verb="Increase", lower="increase", base=2, limited=4)
        items = [e["item"] for e in _build_damage_effects(text) if e["target"].endswith(".damage")]
        assert [i.get("notes") for i in items] == [None, None, "limited use"]
        assert "notes" not in items[0]

    @pytest.mark.parametrize("stop", [";", "."])
    def test_amount_stays_in_its_clause(self, stop):
        """Herexen's 2 is for its attack bonus."""
        text = (
            f"If the weapon is simple, increase the damage die by one step{stop} if it's "
            "two-handed, decrease the herexen's attack bonus with that weapon by 2."
        )
        assert _build_damage_effects(text, "Herexen") == []

    def test_spell_note_skips_rituals(self):
        text = self.LIMITED.format(verb="Increase", lower="increase", base=2, limited=4)
        [note] = [e for e in _build_damage_effects(text, "Elite") if "spells" in e["target"]]
        assert note["operation"] == "add_item"
        assert note["target"] == (
            "$.offense.offensive_actions[?(@.spells.spell_type != 'Rituals')].spells.notes"
        )

    @pytest.mark.parametrize(
        "text",
        [
            # Jiang-Shi (286)
            "Increase the creature's damage with Strikes and other offensive abilities by 1. If an "
            "ability can be used only a small number of times (such as a dragon's breath weapon), "
            "increase the damage by 2 instead.",
            # Strigoi: no article
            "Increase damage with Strikes and other offensive abilities by 1. If an ability can be "
            "used only a small number of times, increase the damage by 2 instead.",
            # Ghoul, Monster Core (419)
            "Increase its damage with Strikes and other offensive abilities by 1. If the creature is "
            "limited in how often it can use an ability (such as dragon breath), increase that "
            "ability's damage by 2 instead.",
        ],
    )
    @pytest.mark.parametrize("apostrophe", ["'", "’"])
    def test_family_wordings(self, text, apostrophe):
        effects = _build_damage_effects(text.replace("'", apostrophe), "Family")
        assert self._formulas(effects) == (
            "+1",
            "+1",
            "+2",
            "damage +1 at will or +2 limited use (Family)",
        )

    def test_no_limited_amount_no_spell_note(self):
        text = "Increase the damage of its Strikes and other offensive abilities by 2."
        assert self._formulas(_build_damage_effects(text, "Elite")) == ("+2", "+2")

    @pytest.mark.parametrize(
        "text",
        [
            "Increase its damage by 1. If it is limited, double that increase instead.",
            "Increase its damage by 1. Instead, double that increase if it is limited.",
            # The limited amount is not the base amount
            "Increase the ghoul's damage by 1. If it is limited, increase the damage by 12 instead.",
            "Increase the ghoul's damage by 1. If limited, increase that ability's damage by 2 instead.",
        ],
    )
    def test_unread_amount_fails(self, text):
        with pytest.raises(AssertionError, match="new wording"):
            _build_damage_effects(text, "Family")


PHANTOM = (
    "Phantoms gain immunity to {names}, and precision damage and resistance to all damage "
    "(except {but}; double resistance vs. non-magical) from being incorporeal."
)


class TestImmunityTo:
    @pytest.mark.parametrize(
        "names,but",
        [
            # 255 (Bestiary 3) and 455 (Monster Core)
            ("disease, paralyzed, poison", "force or ghost touch"),
            ("bleed, disease, paralyzed, poison", "force, ghost touch, or spirit"),
        ],
    )
    def test_phantom(self, names, but):
        *immunities, resistance = _build_immunity_effects(PHANTOM.format(names=names, but=but))
        assert [e["item"]["name"] for e in immunities] == [*names.split(", "), "precision"]
        for effect in immunities:
            assert effect["target"] == "$.defense.hitpoints[*].immunities"
            assert effect["operation"] == "add_item"
            assert effect["item"]["subtype"] == "immunity"
        assert resistance == {
            "target": "$.defense.hitpoints[*].resistances",
            "operation": "add_item",
            "item": {
                "type": "stat_block_section",
                "subtype": "resistance",
                "name": "all damage",
                "modifiers": [
                    {
                        "type": "stat_block_section",
                        "subtype": "modifier",
                        "name": f"except {but}; double resistance vs. non-magical",
                    }
                ],
            },
            "value_from": "$.creature_type.level",
            "minimum": 1,
        }

    @pytest.mark.parametrize("text", ["- Add immunity to fire.", "<li>Add immunity to fire.</li>"])
    def test_one_immunity(self, text):
        [effect] = _build_immunity_effects(text)
        assert effect["item"]["name"] == "fire"

    @pytest.mark.parametrize(
        "text",
        [
            "Add immunity to fire, cold, and poison.",
            "Add immunity to fire and cold.",
            "Immunity to fire.",
            "Add immunity to fire. It also gains resistance 5 to cold.",
            PHANTOM.format(names="disease and poison", but="force"),
            PHANTOM.format(names="disease, , poison", but="force"),
            PHANTOM.format(names="disease", but="force").replace("gain", "often gain"),
            PHANTOM.format(names="disease", but="force") + " They also have fast healing.",
            # as the sentence was stored when "vs." ended it
            PHANTOM.format(names="disease", but="force").partition(" non-magical")[0],
        ],
    )
    def test_new_wording_raises(self, text):
        with pytest.raises(UnmodelledChangeError, match="immunity to"):
            _build_immunity_effects(text)

    def test_immunities_list(self):
        text = "- Add the following immunities: death effects, disease, poison."
        names = [e["item"]["name"] for e in _build_immunity_effects(text)]
        assert names == ["death effects", "disease", "poison"]

    def test_a_change_without_it_is_left_alone(self):
        assert immunity_to_effects("Increase its AC by 1.") == []


WOODBLESSED = (
    "- It gains the wood trait, as well as weakness to fire and mental based on its level."
)


def _holds(conditional, level):
    return eval(conditional.replace("$.creature_type.level", str(level)).replace("&&", "and"))


class TestLevelWeakness:
    # GM Core 119, levels -1 to 24: halfway between maximum and minimum, rounded
    # down. 25 is past the table and keeps its last value.
    VALUES = [1, 2, 2, 3, 4, 5, 6, 7, 7, 8, 9, 10, 10, 11, 12, 13]
    VALUES += [13, 14, 14, 15, 16, 16, 17, 18, 19, 19, 19]

    @pytest.mark.parametrize("level, value", list(zip(range(-1, 26), VALUES, strict=True)))
    def test_every_level_has_one_value(self, level, value):
        effects = change_extractor._level_weakness_effects(WOODBLESSED)
        assert [e["item"] for e in effects if _holds(e["conditional"], level)] == [
            {"type": "stat_block_section", "subtype": "weakness", "name": name, "value": value}
            for name in ("fire", "mental")
        ]
        for effect in effects:
            assert effect["target"] == "$.defense.hitpoints[*].weaknesses"
            assert effect["operation"] == "add_item"

    def test_the_trait_stays(self):
        effects = change_extractor._build_effects(WOODBLESSED, "traits", "Woodblessed")
        weak = change_extractor._level_weakness_effects(WOODBLESSED)
        assert effects == _build_trait_effects(WOODBLESSED) + weak
        assert [e["item"]["name"] for e in _badge_adds(effects)] == ["Wood"]

    def test_the_printed_page_reference(self):
        printed = f"<li>{WOODBLESSED.replace('level.', 'level (<i>GM Core</i> 119).')}</li>"
        read = change_extractor._level_weakness_effects
        assert read(printed) == read(WOODBLESSED)
        assert read(WOODBLESSED.replace("wood trait", "wood and plant traits")) == read(WOODBLESSED)

    @pytest.mark.parametrize(
        "text",
        [
            WOODBLESSED.replace(" and mental", ""),
            WOODBLESSED.replace("fire and", "fire, cold, and"),
            WOODBLESSED.replace("based on", "equal to"),
            WOODBLESSED + " It loses its resistances.",
            WOODBLESSED.replace("weakness", "weaknesses"),
            "It gains the wood trait. Weakness to fire and mental based on its level.",
        ],
    )
    def test_new_wording_raises(self, text):
        with pytest.raises(UnmodelledChangeError, match="weakness to"):
            change_extractor._level_weakness_effects(text)

    def test_a_trait_change_without_it_is_left_alone(self):
        assert change_extractor._level_weakness_effects("It gains the wood trait.") == []


class TestBuildAbilityEffects:
    def test_empty_abilities_falls_back_to_blanket_target(self):
        effects = _build_ability_effects(None)
        assert effects == [
            {
                "target": "$.defense.automatic_abilities",
                "operation": "add_items",
                "source": "$.changes[*].abilities",
            }
        ]

    def test_empty_list_falls_back(self):
        assert _build_ability_effects([]) == _build_ability_effects(None)

    def test_routes_per_ability_by_action_type(self):
        """One-action → offensive, reaction → reactive, three actions → offensive."""
        abilities = [
            {"name": "A", "action_type": {"name": "One Action"}},
            {"name": "B", "action_type": {"name": "Reaction"}},
            {"name": "C", "action_type": {"name": "Three Actions"}},
        ]
        effects = _build_ability_effects(abilities)
        assert len(effects) == 3
        by_name = {e["source"].split("'")[1]: e["target"] for e in effects}
        assert by_name["A"] == "$.offense.offensive_actions"
        assert by_name["B"] == "$.defense.reactive_abilities"
        assert by_name["C"] == "$.offense.offensive_actions"

    def test_escapes_quotes_and_backslashes_in_source(self):
        abilities = [{"name": "Bob's \\Backslash", "action_type": {"name": "Reaction"}}]
        effects = _build_ability_effects(abilities)
        assert len(effects) == 1
        # Single-quote escaped and backslash escaped so JSONPath stays valid
        assert r"Bob\'s \\Backslash" in effects[0]["source"]
        assert effects[0]["target"] == "$.defense.reactive_abilities"

    def test_asserts_on_unnamed_ability(self):
        """Strategic fragility — parser bug should not be swallowed."""
        abilities = [{"action_type": {"name": "One Action"}}]
        with pytest.raises(AssertionError):
            _build_ability_effects(abilities)


class TestDeterministicAbilityCategory:
    def test_reaction(self):
        assert (
            ability_placement.deterministic_ability_category({"action_type": {"name": "Reaction"}})
            == "reactive"
        )

    def test_one_two_three_action_offensive(self):
        for n in ("One Action", "Two Actions", "Three Actions"):
            assert (
                ability_placement.deterministic_ability_category({"action_type": {"name": n}})
                == "offensive"
            )

    def test_free_action_with_trigger_is_reactive(self):
        ability = {"action_type": {"name": "Free Action"}, "trigger": "something"}
        assert ability_placement.deterministic_ability_category(ability) == "reactive"

    def test_free_action_without_trigger_is_none(self):
        assert (
            ability_placement.deterministic_ability_category(
                {"action_type": {"name": "Free Action"}}
            )
            is None
        )

    def test_missing_or_non_dict_action_type(self):
        assert ability_placement.deterministic_ability_category({}) is None
        assert ability_placement.deterministic_ability_category({"action_type": None}) is None
        assert (
            ability_placement.deterministic_ability_category({"action_type": "One Action"}) is None
        )


class TestAbilityTarget:
    def test_uses_deterministic_category_when_available(self):
        ability = {"name": "Anything", "action_type": {"name": "Reaction"}}
        assert ability_placement.ability_target(ability) == "$.defense.reactive_abilities"

    def test_missing_name_asserts(self):
        with pytest.raises(AssertionError):
            ability_placement.ability_target({})

    def test_interaction_category_targets_top_level_path(self):
        # Regression: CATEGORY_TARGETS["interaction"] used to point at
        # $.stat_block.interaction_abilities — a path that doesn't exist in
        # the creature schema (interaction_abilities lives directly on the
        # stat block), so interaction abilities (e.g. Zombie's Slow) were
        # routed to a dead path and silently vanished on template apply.
        from pfsrd2.sql.enrichment import (
            get_enrichment_db_connection,
            insert_ability_record,
            insert_creature_link,
        )

        conn = get_enrichment_db_connection(db_path=":memory:")
        try:
            curs = conn.cursor()
            ability_id = insert_ability_record(curs, "Slow", "hash_slow", "{}")
            insert_creature_link(
                curs, ability_id, "1234", "Zombie Shambler", 1, "[]", "Bestiary", "interaction"
            )
            category, target = ability_placement.lookup_ability_category("Slow", conn=conn)
            assert category == "interaction"
            assert target == "$.interaction_abilities"
        finally:
            conn.close()


class TestBuildSpeedEffectsRemoveAll:
    def test_replace_highest_with_remove_all(self):
        """pfsrd2-3b0: should have item template and remove_all_except."""
        text = "Change its highest Speed to a fly Speed. Remove all other Speeds."
        effects = _build_speed_effects(text)
        assert len(effects) == 2
        assert effects[0]["operation"] == "replace_highest_with"
        assert "item" in effects[0]
        assert effects[0]["item"]["movement_type"] == "fly"
        assert effects[1]["operation"] == "remove_all_except"

    def test_replace_highest_without_remove(self):
        text = "Change its highest Speed to a fly Speed."
        effects = _build_speed_effects(text)
        assert len(effects) == 1
        assert effects[0]["operation"] == "replace_highest_with"


class TestBuildAttributeEffects:
    def test_threshold_floor_targets_statistics(self):
        # Regression: the threshold form targeted
        # $.creature_type.intelligence_modifier — a path that exists on no
        # creature, so Broodpiercer/cryptid Int floors never fired.
        effects = _build_attribute_effects(
            "If the creature's Intelligence modifier is –4 or lower, increase it to –3."
        )
        assert effects == [
            {
                "conditional": "$.statistics.int <= -4",
                "target": "$.statistics.int",
                "operation": "replace",
                "value": -3,
            }
        ]

    def test_plain_modifier_form_unchanged(self):
        effects = _build_attribute_effects("It has a Strength modifier of +5.")
        assert effects == [{"target": "$.statistics.str", "operation": "replace", "value": 5}]

    def test_threshold_variants(self):
        # ASCII hyphen, "set it to" wording, non-int attribute
        effects = _build_attribute_effects(
            "If the creature's Wisdom modifier is -2 or lower, set it to -1."
        )
        assert effects == [
            {
                "conditional": "$.statistics.wis <= -2",
                "target": "$.statistics.wis",
                "operation": "replace",
                "value": -1,
            }
        ]

    def test_threshold_unknown_attribute_asserts(self):
        # Blind [:3] truncation must never map an unknown word onto a valid
        # stat path ("internal" -> int).
        with pytest.raises(AssertionError, match="unknown stat"):
            _build_attribute_effects(
                "If the creature's Internal modifier is -4 or lower, increase it to -3."
            )

    def test_plain_form_skips_non_attribute_modifiers(self):
        # The scanning branch must skip prose mentioning non-attribute
        # modifiers instead of emitting a bogus $.statistics.per.
        effects = _build_attribute_effects(
            "It has a Strength modifier of +5 and a Perception modifier of +10."
        )
        assert effects == [{"target": "$.statistics.str", "operation": "replace", "value": 5}]


class TestTraitTargetFallback:
    def test_non_creature_type_routes_to_badge_array(self, monkeypatch):
        # $.traits exists on zero creatures — the badge array is the only
        # trait array a remove/add can actually hit.
        monkeypatch.setattr(change_extractor, "_CREATURE_TYPES_CACHE", frozenset({"undead"}))
        from pfsrd2.enrichment.change_extractor import _trait_target

        assert _trait_target("Undead") == "$.creature_type.creature_types"
        assert _trait_target("Uncommon") == "$.creature_type.traits"


class TestStrikeRenameOrdering:
    def test_name_replace_precedes_weapon_replace(self):
        # Sequential application: the weapon replace kills the =='fist'
        # filter, so the name replace must come first (Lizardfolk's Claw
        # rename silently never fired).
        effects = _build_strike_effects_public(
            "Replace any fist attacks with claw attacks. They deal slashing "
            "damage instead of bludgeoning."
        )
        targets = [e["target"] for e in effects]
        assert targets[0].endswith(".attack.name")
        assert targets[1].endswith(".attack.weapon")
        assert "=='claw'" in targets[2]

    def test_set_reach_targets_attack(self):
        effects = _build_strike_effects_public(
            "Reduce the reach of the creature's melee Strikes to 5 feet."
        )
        assert effects[0]["operation"] == "set_reach"
        assert effects[0]["target"].endswith(".attack")


class TestMoralAxis:
    """PFSRD2-Parser-953g."""

    @pytest.mark.parametrize(
        ("text", "links"),
        [
            ("A lich gains the undead trait and becomes evil.", ()),
            ("A siabrae gains the earth and undead traits and becomes evil.", ()),
            # Nosferatu
            (
                "<li>It gains the undead and vampire traits, and it becomes evil.</li>",
                ("undead", "vampire"),
            ),
            # Vrykolakas
            (
                "<li>It gains the undead and vampire traits, and it becomes evil. </li>",
                ("undead", "vampire"),
            ),
        ],
    )
    def test_becomes_evil_is_the_last_effect(self, text, links):
        *others, last = _build_trait_effects(text, _links(*links))
        assert last == {
            "operation": "set_moral_axis",
            "target": "$.creature_type.alignment",
            "value": "Evil",
            "item": change_extractor.trait_item("Evil"),
        }
        assert "Undead" in {e["name"] for e in _type_adds(others)}
        assert all(e["operation"] == "add_item" for e in others)

    @pytest.mark.parametrize(
        "text",
        [
            # Vampire, Jiang-Shi and Vetalarana
            "<li>It gains the undead and vampire traits, and usually becomes evil.</li>",
            # Ghoul
            "A ghoul gains the undead and ghoul traits, and it usually becomes evil.",
            # Strigoi
            "<li>It gains the shadow, undead, and vampire traits, and almost always becomes evil.</li>",
            # Ghost
            "A ghost gains the incorporeal, spirit, and undead traits. Many become evil.",
            # Worm That Walks, Graveknight
            "<li>It gains the aberration and swarm traits and usually remains evil. </li>",
            "A graveknight gains the undead and graveknight traits, and its alignment is "
            "usually adjusted to evil.",
        ],
    )
    def test_a_hedged_alignment_sets_nothing(self, text):
        effects = _build_trait_effects(text)
        assert effects
        assert "set_moral_axis" not in {e["operation"] for e in effects}

    @pytest.mark.parametrize(
        "text",
        [
            "It gains the undead trait. If it was neutral, it becomes evil.",
            "If slain, it gains the undead trait and becomes evil.",
            "It gains the undead trait, and usually it becomes evil.",
            "It gains the undead trait and often becomes evil.",
            "It gains the undead trait and always becomes evil.",
            "It gains the undead trait and becomes evil at night.",
            "It gains the undead and usually vampire traits and becomes evil.",
            "It gains the undead trait and becomes neutral evil.",
            "Its Strikes gain the magical trait and it becomes evil.",
            "It gains the undead trait and becomes evil",
            "It gains the undead trait and usually becomes evil. A slain one becomes evil.",
        ],
    )
    def test_a_condition_or_unknown_wording_goes_to_review(self, text):
        with pytest.raises(
            change_extractor.UnmodelledChangeError, match=r"becomes (neutral )?evil"
        ):
            _build_trait_effects(text)

    def test_a_condition_in_another_sentence_changes_nothing(self):
        text = "If slain, it rises. It gains the undead trait and becomes evil. If burned, it dies."
        assert _build_trait_effects(text)[-1]["operation"] == "set_moral_axis"

    def test_it_follows_a_strike_trait(self):
        text = (
            "Its Strikes gain the magical trait. It gains the rare, shadow, undead, and vampire "
            "traits and becomes evil."
        )
        *others, last = _build_trait_effects(text)
        assert others and others == change_extractor._build_strike_trait_effects(text)
        assert last["operation"] == "set_moral_axis"

    def test_it_follows_a_gated_removal(self):
        text = (
            "If the creature was an animal, it loses the animal trait and gains the beast "
            "trait. It gains the undead trait and becomes evil."
        )
        *_, gated, last = _build_trait_effects(text, _links("animal", "beast", "undead"))
        assert gated["operation"] == "remove_item" and gated["conditional"]
        assert last["operation"] == "set_moral_axis"

    @pytest.mark.parametrize("kind", ["monster_family", "monster_template"])
    def test_the_schemas_know_the_operation(self, kind):
        path = Path(__file__).parents[1] / f"pfsrd2/schema/{kind}.schema.json"
        effect = json.loads(path.read_text())["definitions"]["effect"]
        assert "set_moral_axis" in effect["properties"]["operation"]["enum"]


# Bound at import time, before the autouse stub_trait_items fixture patches
# the module attribute — these tests exercise the real lookup.
_REAL_TRAIT_ITEM = change_extractor.trait_item


class TestTraitItem:
    def test_unknown_trait_raises(self, monkeypatch):
        monkeypatch.setattr(change_extractor, "_TRAIT_ITEM_CACHE", {})
        monkeypatch.setattr(
            change_extractor, "fetch_trait_by_name_preferring_edition", lambda c, n: None
        )
        monkeypatch.setattr(change_extractor, "get_db_connection", lambda p: _FakeConn())
        with pytest.raises(change_extractor.TraitLookupError):
            _REAL_TRAIT_ITEM("Revulsion")

    def test_known_trait_builds_full_object(self, monkeypatch):
        row = {
            "trait": json.dumps(
                {
                    "name": "Uncommon",
                    "game-id": "f317",
                    "game-obj": "Traits",
                    "aonid": 99,
                    "schema_version": 1.1,
                    "license": {"name": "OGL"},
                    "type": "trait",
                }
            ),
            "classes": json.dumps([]),
        }
        monkeypatch.setattr(change_extractor, "_TRAIT_ITEM_CACHE", {})
        monkeypatch.setattr(
            change_extractor, "fetch_trait_by_name_preferring_edition", lambda c, n: row
        )
        monkeypatch.setattr(change_extractor, "get_db_connection", lambda p: _FakeConn())
        item = _REAL_TRAIT_ITEM("Uncommon")
        assert item["name"] == "Uncommon"
        # rarity class derived; license/schema noise stripped — the badge
        # trait definition is additionalProperties: false
        assert item["classes"] == ["rarity"]
        assert "aonid" not in item
        assert "license" not in item
        assert "schema_version" not in item
        # cached second call takes the no-DB path and returns a fresh copy
        item2 = _REAL_TRAIT_ITEM("Uncommon")
        assert item2 == item and item2 is not item

    @pytest.mark.parametrize(
        ("name", "classes"),
        [(n, ["alignment"]) for n in ("Good", "Evil", "Lawful", "Chaotic")] + [("Undead", [])],
    )
    def test_an_alignment_trait_gets_its_class(self, monkeypatch, name, classes):
        trait = {"name": name, "schema_version": 1.1, "type": "trait"}
        row = {"trait": json.dumps(trait), "classes": "[]"}
        monkeypatch.setattr(change_extractor, "_TRAIT_ITEM_CACHE", {})
        monkeypatch.setattr(
            change_extractor, "fetch_trait_by_name_preferring_edition", lambda c, n: row
        )
        monkeypatch.setattr(change_extractor, "get_db_connection", lambda p: _FakeConn())
        assert _REAL_TRAIT_ITEM(name)["classes"] == classes


class _FakeConn:
    def cursor(self):
        return None

    def close(self):
        pass


class TestChoiceAbilityEffects:
    ABILITIES = [
        {"name": "Hybrid Form", "action_type": {"name": "One Action"}},
        {"name": "Howl", "action_type": {"name": "Two Actions"}},
    ]

    def test_choice_pool_builds_select(self):
        effects = _build_ability_effects(
            self.ABILITIES,
            "The rumored cryptid might have one or both of the following " "optional abilities.",
        )
        assert len(effects) == 1
        sel = effects[0]["selection"]
        assert effects[0]["operation"] == "select"
        assert (sel["min"], sel["max"]) == (0, 2)
        assert len(sel["options"]) == 2
        assert sel["options"][0]["operation"] == "add_items"
        assert sel["options"][0]["names"] == ["Hybrid Form"]
        assert "one or both" in sel["description"]

    def test_all_or_two_pool_maxes_at_pool_size(self):
        effects = _build_ability_effects(
            self.ABILITIES
            + [
                {"name": "A", "action_type": {"name": "Reaction"}},
                {"name": "B", "action_type": {"name": "Reaction"}},
            ],
            "A mutant cryptid should typically either have all four the "
            "following abilities or just two abilities, not including "
            "unusual bane.",
        )
        sel = effects[0]["selection"]
        assert (sel["min"], sel["max"]) == (2, 4)
        assert "not including unusual bane" in sel["description"]

    def test_granting_text_stays_flat(self):
        effects = _build_ability_effects(
            self.ABILITIES, "All host creatures gain the following abilities."
        )
        assert [e["operation"] for e in effects] == ["add_items", "add_items"]

    def test_three_from_list_bounds(self):
        effects = _build_ability_effects(
            self.ABILITIES + [{"name": "C", "action_type": {"name": "Reaction"}}],
            "The creature gains three abilities from the list below.",
        )
        sel = effects[0]["selection"]
        assert (sel["min"], sel["max"]) == (3, 3)

    def test_every_detected_choice_has_bounds(self):
        # Structural guarantee: parser detection IS choice_bounds, so any
        # wording that creates a choice change must produce bounds — a
        # choice pool can never fall through to auto-applied add_items.
        for text in (
            "might have one or both of the following optional abilities.",
            "should typically either have all four the following abilities or just two",
            "gain two abilities from the list below.",
            "gains four abilities from the list below.",
        ):
            assert choice_bounds(text) is not None
            assert not GRANTS_ABILITIES.search(text)


class TestSpellScopedCombatStats:
    """v24: spell-scoped stat phrases must not fan out to melee attacks,
    AC, or non-spell ability DCs (Lich: 'Increase spell DCs and spell
    attack roll by 2')."""

    def test_spell_only_line_emits_exactly_spell_targets(self):
        for text in (
            "Increase spell DCs and spell attack roll by 2.",
            "It increases spell DCs and spell attack modifier by 2.",
        ):
            effects = _build_combat_stat_effects(text)
            targets = sorted(e["target"] for e in effects)
            assert targets == [
                "$.offense.offensive_actions[*].spells.saving_throw.dc",
                "$.offense.offensive_actions[*].spells.spell_attack",
            ], text
            assert all(e["value"] == 2 for e in effects)

    def test_generic_line_keeps_full_fanout(self):
        text = "Increase AC, attack bonuses, DCs, saving throws, and skill modifiers by 1."
        effects = _build_combat_stat_effects(text)
        targets = [e["target"] for e in effects]
        assert "$.defense.ac.value" in targets
        assert "$.offense.offensive_actions[*].attack.bonus.bonuses" in targets
        assert "$.offense.offensive_actions[*].spells.spell_attack" in targets
        assert "$.defense.saves.fort.value" in targets
        assert "$.statistics.skills[*].value" in targets
        # spell targets not duplicated by the scoped pass
        assert len(targets) == len(set(targets))

    def test_ac_requires_word_boundary(self):
        # 'reACh' fired the substring gate: Primeval Cryptid grew a bogus
        # AC+5 from 'increase the reach of all its Strikes by 5 feet'.
        text = (
            "Increase the creature's size by one size. If this makes the "
            "creature Huge or Gargantuan, increase the reach of all its "
            "Strikes by 5 feet."
        )
        effects = _build_combat_stat_effects(text)
        assert not any(e["target"] == "$.defense.ac.value" for e in effects)


class TestGeneralizedLevelSubject:
    def test_any_possessive_subject_categorizes_and_builds(self):
        from pfsrd2.enrichment.change_extractor import (
            _build_level_effects,
            _categorize_change_text,
        )

        text = "Increase the dragon’s level by 2 and change their statistics as follows."
        assert _categorize_change_text(text) == "level"
        assert _build_level_effects(text) == [
            {"target": "$.creature_type.level", "operation": "adjustment", "value": 2}
        ]


class TestTraitAddBadgeMirror:
    """v25: creature-type adds mirror into the badge array (display renders
    badges — Catfolk/Amphibious/Athamaru adds were invisible without it)."""

    def test_type_list_add_gains_badge_mirror(self):
        from pfsrd2.enrichment.change_extractor import canonicalize_trait_effects

        effects = canonicalize_trait_effects(
            [
                {
                    "target": "$.creature_type.creature_types",
                    "operation": "add_item",
                    "name": "Catfolk",
                }
            ]
        )
        badge = [
            e
            for e in effects
            if e["target"] == "$.creature_type.traits" and e["operation"] == "add_item"
        ]
        assert len(badge) == 1
        assert badge[0]["item"]["name"] == "Catfolk"

    def test_name_only_badge_add_upgraded_to_item(self):
        from pfsrd2.enrichment.change_extractor import canonicalize_trait_effects

        effects = canonicalize_trait_effects(
            [
                {
                    "target": "$.creature_type.traits",
                    "operation": "add_item",
                    "name": "Amphibious",
                }
            ]
        )
        assert "name" not in effects[0]
        assert effects[0]["item"]["name"] == "Amphibious"

    def test_no_double_badge_when_already_present(self):
        from pfsrd2.enrichment.change_extractor import canonicalize_trait_effects

        effects = canonicalize_trait_effects(
            [
                {
                    "target": "$.creature_type.creature_types",
                    "operation": "add_item",
                    "name": "Catfolk",
                },
                {
                    "target": "$.creature_type.traits",
                    "operation": "add_item",
                    "name": "Catfolk",
                },
            ]
        )
        badges = [
            e
            for e in effects
            if e["target"] == "$.creature_type.traits" and e["operation"] == "add_item"
        ]
        assert len(badges) == 1

    def test_replace_with_added_trait_tail(self):
        # Athamaru: "Replace the human trait with the athamaru trait and add
        # the amphibious trait."
        import json as _json

        from pfsrd2.enrichment.change_extractor import enrich_change

        raw = _json.dumps(
            {
                "text": "- Replace the human trait with the athamaru trait "
                "and add the amphibious trait.",
                "subtype": "change",
                "type": "stat_block_section",
            }
        )
        enriched_json, method = enrich_change(raw, "Athamaru")
        eff = _json.loads(enriched_json)["effects"]
        added = {
            (e.get("name") or (e.get("item") or {}).get("name"))
            for e in eff
            if e["operation"] == "add_item"
        }
        assert "Athamaru" in added or "athamaru" in {str(a).lower() for a in added}
        assert any(str(a).lower() == "amphibious" for a in added)


class TestStrikeTraitRouting:
    def test_strike_traits_target_attacks_not_badges(self):
        effects = _build_trait_effects(
            "Their Strikes gain the magical trait (and the finesse trait, "
            "for melee Strikes) and the phantom gets the phantom touch ability."
        )
        by_name = {e["item"]["name"]: e["target"] for e in effects}
        assert by_name["Magical"] == "$.offense.offensive_actions[*].attack.traits"
        assert by_name["Finesse"] == (
            "$.offense.offensive_actions[?(@.attack.attack_type=='melee')].attack.traits"
        )
        assert all("creature_type" not in e["target"] for e in effects)
        assert all(e["item"]["game-obj"] == "Traits" for e in effects)

    def test_multi_trait_strike_grant(self):
        effects = _build_trait_effects(
            "Their Strikes gain the magical and force traits (and the finesse "
            "trait, for melee Strikes) and deal force damage instead."
        )
        names = [e["item"]["name"] for e in effects]
        assert names == ["Magical", "Force", "Finesse"]

    def test_an_unknown_strike_trait_goes_to_review(self, monkeypatch):
        def unknown(name):
            raise change_extractor.TraitLookupError(name)

        monkeypatch.setattr(change_extractor, "trait_item", unknown)
        with pytest.raises(change_extractor.TraitLookupError):
            _build_trait_effects("Their Strikes gain the shiny trait.")

    def test_swallowed_sentence_words_rejected(self):
        effects = _build_trait_effects("The creature's Strikes gain the magical trait.")
        names = [e["item"]["name"] for e in effects]
        assert names == ["Magical"]


class TestOptionalSpeedAndRaiseOnly:
    def test_optional_speed_change_becomes_selection(self):
        effects = _build_effects("- Optionally change Speed to 30 feet if lower.", "speed", "Elf")
        assert len(effects) == 1
        sel = effects[0]
        assert sel["operation"] == "select"
        assert "value < 30" in sel["conditional"]
        assert sel["selection"]["min"] == 0
        assert sel["selection"]["max"] == 1
        opt = sel["selection"]["options"][0]
        assert opt["name"] == "Speed 30 feet"
        inner = opt["effects"][0]
        assert inner["operation"] == "replace"
        assert inner["value"] == 30
        assert "value < 30" in inner["conditional"]

    def test_non_optional_speed_change_stays_direct(self):
        effects = _build_effects("- Change Speed to 20 feet if higher.", "speed", "Dwarf")
        assert effects[0]["operation"] == "replace"
        assert effects[0]["value"] == 20

    def test_increase_modifier_to_high_skill_is_raise_only(self):
        effects = _build_effects(
            "- Increase the creature\u2019s Thievery modifier to a high skill bonus "
            "of the failed prophet\u2019s level unless it was already higher.",
            "skills",
            "Failed Prophet",
        )
        assert len(effects) == 1
        e = effects[0]
        assert e["operation"] == "add_item"
        assert e["item"]["name"] == "Thievery"
        assert e["value_from"] == "$.statistics.skills | high_for_level"


class TestChooseSkillSelection:
    def test_corrupt_official_bully_surfaces_selection(self):
        effects = _build_effects(
            "- Choose an Intelligence-, Wisdom-, or Charisma-based skill "
            "that's thematically important to the creature's office, such as "
            "Legal Lore for a judge. The creature gains the official bully "
            "ability for that skill.",
            "abilities",
            "Corrupt",
        )
        assert len(effects) == 1
        sel = effects[0]["selection"]
        assert sel["action"] == "choose_skill"
        assert sel["min"] == 1 and sel["max"] == 1
        opt = sel["options"][0]
        assert opt["name"] == "Official Bully"
        assert opt["effects"][0]["source"] == "$.abilities[?(@.name=='Official Bully')]"

    def test_plain_ability_grant_unaffected(self):
        effects = _build_effects("- Add the following abilities.", "abilities", "Catfolk")
        assert effects[0]["operation"] == "add_items"


class TestTableDefenseEffects:
    """Family defense changes valued 'as indicated in the table'."""

    VAMPIRE = [
        {"starting_level": "3-4", "hp_decrease": "-20", "fast_healing/resistance": "5"},
        {"starting_level": "15+", "hp_decrease": "-60", "fast_healing/resistance": "15"},
    ]
    RAVENER = [
        {"starting_level": "13-20", "hp_increase": "50", "weakness": "15"},
        {"starting_level": "21 or greater", "hp_increase": "80", "weakness": "20"},
    ]

    def _enrich(self, text, adjustments):
        out, _ = enrich_change(json.dumps({"text": text, "_adjustments": adjustments}), "X")
        return json.loads(out)

    def _items(self, effects, target_suffix):
        return [
            (e["conditional"], e["item"]["name"], e["item"]["value"])
            for e in effects
            if e["target"].endswith(target_suffix)
        ]

    def test_vampire_fast_healing_and_resistance(self):
        text = (
            "- The vampire gains fast healing and resistance to physical damage "
            "(except silver) as indicated in the table. These abilities are the "
            "reason the vampire has fewer HP."
        )
        effects = self._enrich(text, self.VAMPIRE)["effects"]
        low = "$.creature_type.level >= 3 && $.creature_type.level <= 4"
        high = "$.creature_type.level >= 15"
        assert self._items(effects, "automatic_abilities") == [
            (low, "Fast Healing", 5),
            (high, "Fast Healing", 15),
        ]
        assert self._items(effects, "resistances") == [
            (low, "physical", 5),
            (high, "physical", 15),
        ]
        mods = [m["name"] for m in effects[2]["item"]["modifiers"]]
        assert mods == ["except silver"]
        # "fewer HP" is flavour, not an HP change
        assert not [e for e in effects if e["target"].endswith(".hp")]

    def test_worm_that_walks_paired_weaknesses(self):
        text = (
            "- The worm that walks gains fast healing, resistance to physical damage, "
            "and weakness to area damage and splash damage as indicated in the table."
        )
        effects = self._enrich(text, self.VAMPIRE[:1])["effects"]
        assert [n for _, n, _ in self._items(effects, "weaknesses")] == [
            "area damage",
            "splash damage",
        ]
        assert self._items(effects, "resistances")[0][1:] == ("physical", 5)

    def test_werecreature_weakness_name_drops_table_phrase(self):
        text = "- The creature gains weakness to silver as shown on the table."
        table = [{"starting_level": "4 or lower", "hp_increase": "+25", "weakness_to_silver": "5"}]
        effects = self._enrich(text, table)["effects"]
        assert self._items(effects, "weaknesses") == [("$.creature_type.level <= 4", "silver", 5)]

    @pytest.mark.parametrize("wrap", ["<li>{}</li>", "- {}"])
    def test_werecreature_hp_line_is_hit_points(self, wrap):
        """The DB holds the parser's <li> HTML; the data holds markdown."""
        text = wrap.format(
            "Increase its HP by the amount shown on the table. This HP increase is "
            "more than typical in order to compensate for the creature's weakness to silver."
        )
        assert _categorize_change_text(text) == "hit_points"

    def test_ravener_weakness_and_hp(self):
        text = "- They gain weakness to holy damage and more HP (see below)."
        effects = self._enrich(text, self.RAVENER)["effects"]
        assert self._items(effects, "weaknesses") == [
            ("$.creature_type.level >= 13 && $.creature_type.level <= 20", "holy", 15),
            ("$.creature_type.level >= 21", "holy", 20),
        ]
        assert [e["value"] for e in effects if e["target"].endswith(".hp")] == [50, 80]

    def test_strigoi_bare_except_and_all_prefix(self):
        text = (
            "- The strigoi gains fast healing and resistance to all physical damage "
            "except from silver weapons or weapons that shed bright light (such as "
            "one with a *light* spell) based on the table below."
        )
        effects = self._enrich(text, self.VAMPIRE[:1])["effects"]
        res = [e["item"] for e in effects if e["target"].endswith("resistances")]
        assert [(r["name"], r["value"]) for r in res] == [("all physical", 5)]
        assert [m["name"] for m in res[0]["modifiers"]] == [
            "except silver weapons or weapons that shed bright light"
        ]

    @pytest.mark.parametrize("verb", ["reduce", "decrease"])
    def test_hp_clause_reduce_is_negative(self, verb):
        text = f"- It gains weakness to fire and {verb} its HP (see below)."
        effects = self._enrich(text, self.RAVENER)["effects"]
        assert [e["value"] for e in effects if e["target"].endswith(".hp")] == [-50, -80]

    def test_named_column_beats_first_column(self):
        """Ravener-style table: the weakness column is chosen over an
        unrelated earlier column."""
        table = [{"starting_level": "13-20", "fast_healing": "99", "weakness": "15"}]
        effects = self._enrich("- It gains weakness to holy damage (see below).", table)
        assert self._items(effects["effects"], "weaknesses")[0][2] == 15

    @pytest.mark.parametrize(
        "lead",
        ["Reduce its HP", "Decrease their Hit Points", "Increase the creature's HP"],
    )
    def test_table_hp_lead_variants(self, lead):
        text = f"<li>{lead} as shown on the table, offsetting its weakness to fire.</li>"
        assert _categorize_change_text(text) == "hit_points"

    def test_level_key_and_negative_cell(self):
        """Template-style 'level' column; a '-5' cell is still a value of 5."""
        table = [{"level": "3 or lower", "weakness": "-5"}]
        effects = self._enrich("- It gains weakness to holy damage (see below).", table)
        assert self._items(effects["effects"], "weaknesses") == [
            ("$.creature_type.level <= 3", "holy", 5)
        ]

    @pytest.mark.parametrize(
        "category,target",
        [("weaknesses", "weaknesses"), ("resistances", "resistances")],
    )
    def test_defense_dispatch_by_category(self, category, target):
        text = "- Add weakness to fire and resistance to cold."
        effects = _build_effects(text, category, "X")
        assert {e["target"].rsplit(".", 1)[1] for e in effects} == {target}

    def test_row_without_level_fails_loudly(self):
        with pytest.raises(AssertionError, match="without a level"):
            self._enrich("- It gains weakness to holy damage (see below).", [{"weakness": "5"}])

    def test_table_citing_change_with_nothing_to_value_fails_loudly(self):
        with pytest.raises(AssertionError, match="no effects"):
            _build_effects(
                "- Its resistances work as shown on the table.",
                "resistances",
                "X",
                self.VAMPIRE,
            )

    def test_already_valued_effects_keep_their_path(self):
        """Frostbound's 'value dependent on level (see table below)' is
        already valued by the weakness builder; the table path stays out."""
        text = (
            "- Add a resistance to cold and a weakness to fire, value dependent on "
            "the creature's level (see table below)."
        )
        table = [{"level": "3 or lower", "resistance/weakness": "3"}]
        effects = _build_effects(text, "weaknesses", "X", table)
        assert effects == change_extractor._build_weakness_effects(text, table)
        assert effects  # and that path does value it


class TestLostResistance:
    """A strigoi in sunlight loses its resistance; that is not a grant (PFSRD2-Parser-oz44)."""

    SUNLIGHT = (
        "- **Sunlight** When exposed to direct sunlight, a strigoi immediately becomes "
        "unconscious. While in sunlight and unconscious, the strigoi loses its resistance "
        "to physical damage. If the strigoi takes enough damage that it would be reduced "
        "to 0 Hit Points, its body quickly decomposes."
    )

    def test_a_lost_resistance_adds_no_resistance(self):
        enriched = json.loads(
            enrich_change(json.dumps({"text": self.SUNLIGHT}), "Vampire, Strigoi")[0]
        )
        assert enriched == {"change_category": "resistances"}

    def test_a_granted_resistance_still_adds_one(self):
        text = "- The creature gains resistance to physical damage."
        enriched = json.loads(enrich_change(json.dumps({"text": text}), "X")[0])
        assert [e["item"]["name"] for e in enriched["effects"]] == ["physical"]

    def test_only_the_lost_resistance_is_removed(self):
        text = "- It loses its resistance to fire damage and gains resistance to cold damage."
        enriched = json.loads(enrich_change(json.dumps({"text": text}), "X")[0])
        assert [e["item"]["name"] for e in enriched["effects"]] == ["cold"]


class TestGhostCombatStats:
    """521Studios-i5k4: ghost prints "saves", not "saving throws"."""

    TEXT = (
        "- Increase AC, saves, Perception, DCs, and skill modifiers by 2. Increase the most "
        "appropriate melee attack modifier by 4 to become ghostly hand (described below), "
        "and increase all other attack modifiers by 2."
    )

    def test_saves_reach_all_three_saves_once(self):
        for text in (self.TEXT, "Increase saving throws and saves by 1."):
            targets = [
                e["target"] for e in _build_combat_stat_effects(text) if ".saves." in e["target"]
            ]
            assert sorted(targets) == [
                f"$.defense.saves.{s}.value" for s in ("fort", "ref", "will")
            ]

    def test_the_ghostly_hand_strike_is_left_to_the_user(self):
        effects = _build_combat_stat_effects(self.TEXT)
        (pick,) = [e for e in effects if e["operation"] == "select"]
        assert pick["target"] == "$.offense.offensive_actions[*].attack.bonus.bonuses"
        assert pick["selection"]["description"].startswith("Increase the most appropriate melee")
        assert pick["selection"]["description"].endswith("other attack modifiers by 2.")
        assert {"target": pick["target"], "operation": "adjustment", "value": 2} in effects


class TestCombatStatRiders:
    """521Studios-1pf6: Graveknight's HP and Strike damage riders carry their
    own amounts, separate from the lead 'by 1'."""

    TEXT = (
        "- Increase its attack rolls, AC, saving throws, Perception, and skills "
        "by 1, its HP by 5, and its Strike damage by 1."
    )

    def test_graveknight_riders(self):
        assert _categorize_change_text(self.TEXT) == "combat_stats"
        effects = _build_combat_stat_effects(self.TEXT, "Graveknight")
        hp = [e for e in effects if e["target"] == "$.defense.hitpoints[*].hp"]
        assert hp == [
            {"target": "$.defense.hitpoints[*].hp", "operation": "adjustment", "value": 5}
        ]
        dmg = [e for e in effects if "damage" in e["target"]]
        assert dmg == [
            {
                "conditional": "default",
                "target": "$.offense.offensive_actions[*].attack.damage",
                "operation": "add_item",
                "item": {
                    "type": "stat_block_section",
                    "subtype": "attack_damage",
                    "formula": "+1",
                    "notes": "Graveknight",
                },
            }
        ]
        ac = [e for e in effects if e["target"] == "$.defense.ac.value"]
        assert ac[0]["value"] == 1

    def test_decrease_riders_are_negative(self):
        effects = _build_combat_stat_effects(
            "Decrease its AC by 2, its HP by 10, and its Strike damage by 2."
        )
        by_target = {e["target"]: e for e in effects}
        assert by_target["$.defense.hitpoints[*].hp"]["value"] == -10
        assert by_target["$.offense.offensive_actions[*].attack.damage"]["item"]["formula"] == "-2"

    def test_rider_verb_sets_its_own_sign(self):
        effects = _build_combat_stat_effects("Increase AC by 1 and decrease its HP by 5.")
        by_target = {e["target"]: e for e in effects}
        assert by_target["$.defense.ac.value"]["value"] == 1
        assert by_target["$.defense.hitpoints[*].hp"]["value"] == -5

    def test_sign_comes_from_nearest_verb(self):
        for text, hp in (
            ("Increase AC by 1 and reduce its HP by 5.", -5),
            ("Increase AC by 1 and lower the creature's HP by 5.", -5),
            ("Increase AC by 1 and decrease its maximum HP by 5.", -5),
            ("Decrease AC by 1 and increase its HP by 5.", 5),
            ("Decrease AC by 1 and raise its HP by 5.", 5),
            ("Decrease its HP by 5 and increase its AC by 1.", -5),
        ):
            effects = _build_combat_stat_effects(text)
            by_target = {e["target"]: e for e in effects}
            assert by_target["$.defense.hitpoints[*].hp"]["value"] == hp, text

    def test_hp_non_flat_amount_is_not_a_flat_rider(self):
        for text in (
            "Increase AC by 1 and its HP by 1d6.",
            "Increase AC by 1 and its HP by 1/10.",
            "Increase AC by 1 and its HP by 10%.",
            "Increase AC by 1 and its HP by 2.5.",
            "Increase AC by 1 and its HP by 1,000.",
            "Increase AC by 1 and its HP by 5 per level.",
            "Increase AC by 1 and its HP by 2 times its level.",
            "Increase AC by 1 and its HP by 5 for each level.",
            "Increase AC by 1 and its HP by 5 × level.",
            "Increase AC by 1 and its HP by 5 permanently.",
        ):
            effects = _build_combat_stat_effects(text)
            assert not any("hitpoints" in e["target"] for e in effects), text

    def test_rider_without_a_verb_fails(self):
        with pytest.raises(AssertionError, match="rider without a sign verb"):
            change_extractor._combat_stat_riders("its hp by 5", "x")

    def test_hit_points_spelling(self):
        effects = _build_combat_stat_effects("Increase its AC by 1 and its Hit Points by 10.")
        hp = [e for e in effects if e["target"] == "$.defense.hitpoints[*].hp"]
        assert [e["value"] for e in hp] == [10]

    def test_rider_clause_ends(self):
        for text in (
            "Increase AC by 1 and its HP by 5; it gains darkvision.",
            "Increase AC by 1 and its HP by 5 and it gains darkvision.",
        ):
            hp = [e for e in _build_combat_stat_effects(text) if "hitpoints" in e["target"]]
            assert [e["value"] for e in hp] == [5], text

    def test_dice_amount_is_not_a_flat_rider(self):
        effects = _build_combat_stat_effects("Increase AC by 1 and its Strike damage by 1d6.")
        assert not any("damage" in e["target"] for e in effects)

    def test_damage_rider_needs_strike(self):
        effects = _build_combat_stat_effects(self.TEXT.replace("Strike damage", "damage"))
        assert not any("damage" in e["target"] for e in effects)

    def test_source_name_reaches_damage_notes(self):
        effects = _build_effects(self.TEXT, "combat_stats", "Graveknight")
        dmg = [e for e in effects if "damage" in e["target"]]
        assert dmg[0]["item"]["notes"] == "Graveknight"

    def test_no_rider_no_effect(self):
        effects = _build_combat_stat_effects("Increase AC and saving throws by 1.")
        assert not any("hitpoints" in e["target"] or "damage" in e["target"] for e in effects)


@pytest.mark.parametrize(
    "is_type, targets", [(True, ["creature_types", "traits"]), (False, ["traits"])]
)
def test_trait_add_effects_adds_the_badge_and_a_type_to_both_lists(monkeypatch, is_type, targets):
    monkeypatch.setattr(change_extractor, "_CREATURE_TYPES_CACHE", {"holy"} if is_type else {"x"})
    monkeypatch.setattr(change_extractor, "trait_item", lambda name: {"name": name})
    effects = change_extractor.trait_add_effects("Holy")
    assert [e["target"] for e in effects] == [f"$.creature_type.{t}" for t in targets]
    assert {e["operation"] for e in effects} == {"add_item"}
    assert effects[-1]["item"] == {"name": "Holy"}
