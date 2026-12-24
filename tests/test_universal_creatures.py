"""Unit tests for universal/creatures.py helper functions."""

import pytest

from universal.creatures import universal_handle_special_senses


class TestUniversalHandleSpecialSenses:
    """Tests for universal_handle_special_senses."""

    def test_basic_sense(self):
        """Should parse a simple sense name."""
        result = universal_handle_special_senses(["darkvision"])
        assert len(result) == 1
        assert result[0]["name"] == "darkvision"

    def test_sense_name_stripped(self):
        """Sense name with leading/trailing whitespace should be stripped.

        Regression test for .strip() fix at universal/creatures.py:354.
        """
        result = universal_handle_special_senses([" lifesense "])
        assert len(result) == 1
        assert result[0]["name"] == "lifesense"

    def test_sense_with_range(self):
        """Should parse sense with range like 'darkvision 60 feet'."""
        result = universal_handle_special_senses(["darkvision 60 feet"])
        assert len(result) == 1
        assert result[0]["name"] == "darkvision"
        assert result[0]["range"]["range"] == 60
        assert result[0]["range"]["unit"] == "feet"

    def test_sense_with_modifier(self):
        """Should parse sense with parenthetical modifier."""
        result = universal_handle_special_senses(["blindsense (scent)"])
        assert len(result) == 1
        assert result[0]["name"] == "blindsense"
        assert len(result[0]["modifiers"]) == 1

    def test_qualifier_after_the_range_is_a_range_modifier(self):
        # dlyf.3, Bagman (PZO12015)
        (sense,) = universal_handle_special_senses(["scent (imprecise) 30 feet (humanoids only)"])
        assert sense["name"] == "scent"
        assert [m["name"] for m in sense["modifiers"]] == ["imprecise"]
        assert sense["range"]["text"] == "30 feet"
        assert [m["name"] for m in sense["range"]["modifiers"]] == ["humanoids only"]

    def test_a_nested_qualifier_after_the_range_fails(self):
        with pytest.raises(AssertionError, match="Bad sense qualifier"):
            universal_handle_special_senses(["scent (imprecise) 30 feet (humanoids (only))"])

    def test_an_unclosed_qualifier_after_the_range_fails(self):
        with pytest.raises(AssertionError, match="Bad sense qualifier"):
            universal_handle_special_senses(["scent (imprecise) 30 feet (humanoids only"])

    def test_a_range_unit_still_must_be_a_unit(self):
        with pytest.raises(AssertionError, match="Bad special sense range"):
            universal_handle_special_senses(["scent (imprecise) 30 yards (humanoids only)"])

    @pytest.mark.parametrize(
        "text",
        [
            # Kikimora, Feybound (print and AoN)
            "tremorsense (imprecise) within their entire bound home",
            # Domovoi, Bestiary 3
            "tremorsense (imprecise, within their entire bound home)",
            # Domovoi, Monster Core 2
            "tremorsense (imprecise; within their entire bound home)",
        ],
    )
    def test_a_place_instead_of_a_range_is_a_modifier(self, text):
        (sense,) = universal_handle_special_senses([text])
        assert sense["name"] == "tremorsense"
        assert [m["name"] for m in sense["modifiers"]] == [
            "imprecise",
            "within their entire bound home",
        ]
        assert "range" not in sense

    @pytest.mark.parametrize(
        "text",
        [
            "tremorsense) within their entire bound home",
            # a dropped comma before the next sense
            "tremorsense (imprecise) within their entire bound home darkvision",
            "tremorsense (imprecise) within their entire bound home (only) (twice)",
        ],
    )
    def test_a_malformed_place_fails(self, text):
        with pytest.raises(AssertionError, match="Bad sense place"):
            universal_handle_special_senses([text])

    def test_a_place_may_name_two_rooms(self):
        # Ovinnik, Monster Core 2
        (sense,) = universal_handle_special_senses(
            ["tremorsense (imprecise; within their entire bound granary or storeroom)"]
        )
        assert sense["modifiers"][-1]["name"] == "within their entire bound granary or storeroom"

    def test_an_empty_modifier_fails(self):
        with pytest.raises(AssertionError, match="Empty sense modifier"):
            universal_handle_special_senses(["tremorsense (imprecise;)"])

    def test_a_place_may_carry_one_parenthesised_list(self):
        # House Spirit Mob, PZO12015
        (sense,) = universal_handle_special_senses(
            [
                "tremorsense (imprecise) within their entire bound area (home, granary, bath, and so on)"
            ]
        )
        assert sense["modifiers"][-1]["name"] == (
            "within their entire bound area (home, granary, bath, and so on)"
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
