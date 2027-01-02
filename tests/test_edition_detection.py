"""Tests for edition detection and source override functions."""

from universal.universal import edition_from_alternate_link, source_edition_override_pass


class TestEditionFromAlternateLink:
    """Tests for edition_from_alternate_link()."""

    def test_no_alternate_link_returns_none(self):
        struct = {"name": "Longsword"}
        assert edition_from_alternate_link(struct) is None

    def test_alternate_link_none_returns_none(self):
        struct = {"name": "Longsword", "alternate_link": None}
        assert edition_from_alternate_link(struct) is None

    def test_remastered_alternate_type_means_legacy(self):
        """If the alternate version is remastered, THIS item is legacy."""
        struct = {
            "alternate_link": {
                "alternate_type": "remastered",
                "name": "Tethered (Remastered)",
            }
        }
        assert edition_from_alternate_link(struct) == "legacy"

    def test_legacy_alternate_type_means_remastered(self):
        """If the alternate version is legacy, THIS item is remastered."""
        struct = {
            "alternate_link": {
                "alternate_type": "legacy",
                "name": "Tethered (Legacy)",
            }
        }
        assert edition_from_alternate_link(struct) == "remastered"

    def test_unknown_alternate_type_returns_none(self):
        struct = {
            "alternate_link": {
                "alternate_type": "unknown",
            }
        }
        assert edition_from_alternate_link(struct) is None

    def test_missing_alternate_type_returns_none(self):
        struct = {
            "alternate_link": {
                "name": "Some Link",
            }
        }
        assert edition_from_alternate_link(struct) is None


def _source(name):
    return {"type": "source", "name": name, "link": {"name": name, "alt": name}}


class TestSourceEditionOverridePass:
    """Tests for source_edition_override_pass()."""

    def test_no_edition_does_nothing(self):
        struct = {"sources": [_source("Treasure Vault")]}
        source_edition_override_pass(struct)
        assert struct["sources"][0]["name"] == "Treasure Vault"

    def test_legacy_treasure_vault_unchanged(self):
        """Legacy Treasure Vault items keep the original source name."""
        struct = {
            "edition": "legacy",
            "sources": [_source("Treasure Vault")],
        }
        source_edition_override_pass(struct)
        assert struct["sources"][0]["name"] == "Treasure Vault"

    def test_remastered_treasure_vault_renamed(self):
        """Remastered Treasure Vault items get renamed source, even one without a link."""
        struct = {
            "edition": "remastered",
            "sources": [{"type": "source", "name": "Treasure Vault"}],
        }
        source_edition_override_pass(struct)
        assert struct["sources"][0]["name"] == "Treasure Vault (Remastered)"

    def test_remastered_treasure_vault_link_updated(self):
        """Source link name and alt are updated when source is renamed."""
        struct = {
            "edition": "remastered",
            "sources": [
                {
                    "type": "source",
                    "name": "Treasure Vault",
                    "link": {
                        "name": "Treasure Vault",
                        "alt": "Treasure Vault",
                        "href": "Sources.aspx?ID=191",
                    },
                }
            ],
        }
        source_edition_override_pass(struct)
        assert struct["sources"][0]["link"]["name"] == "Treasure Vault (Remastered)"
        assert struct["sources"][0]["link"]["alt"] == "Treasure Vault (Remastered)"

    def test_unrelated_source_unchanged(self):
        """Sources not in the override map are never renamed."""
        struct = {
            "edition": "remastered",
            "sources": [_source("Player Core")],
        }
        source_edition_override_pass(struct)
        assert struct["sources"][0]["name"] == "Player Core"

    def test_multiple_sources_only_matching_renamed(self):
        struct = {
            "edition": "remastered",
            "sources": [
                _source("Treasure Vault"),
                _source("Player Core"),
            ],
        }
        source_edition_override_pass(struct)
        assert struct["sources"][0]["name"] == "Treasure Vault (Remastered)"
        assert struct["sources"][1]["name"] == "Player Core"

    def test_no_sources_does_not_crash(self):
        struct = {"edition": "remastered"}
        source_edition_override_pass(struct)  # Should not raise

    def test_a_variant_follows_its_items_edition(self):
        """PFSRD2-Parser-7pcqm: an item's variants have sources but no edition."""
        for edition, name in (
            ("remastered", "Treasure Vault (Remastered)"),
            ("legacy", "Treasure Vault"),
        ):
            variant = {"type": "stat_block", "sources": [_source("Treasure Vault")]}
            struct = {
                "edition": edition,
                "sources": [_source("Treasure Vault")],
                "stat_block": {"type": "stat_block", "variants": [variant]},
            }
            source_edition_override_pass(struct)
            (source,) = variant["sources"]
            assert source["name"] == struct["sources"][0]["name"] == name
            assert source["link"]["name"] == source["link"]["alt"] == name

    def test_a_piece_with_its_own_edition_keeps_to_it(self):
        """Both ways round, and for what the piece holds."""
        for record, piece, name in (
            ("remastered", "legacy", "Treasure Vault"),
            ("legacy", "remastered", "Treasure Vault (Remastered)"),
        ):
            inner = {"type": "section", "sources": [_source("Treasure Vault")]}
            trait = {"edition": piece, "sources": [_source("Treasure Vault")], "sections": [inner]}
            struct = {"edition": record, "sources": [_source("Player Core")], "traits": [trait]}
            source_edition_override_pass(struct)
            assert trait["sources"][0]["name"] == inner["sources"][0]["name"] == name

    def test_only_sources_are_renamed(self):
        section = {"type": "section", "name": "Treasure Vault"}
        source_edition_override_pass({"edition": "remastered", "sections": [section]})
        assert section["name"] == "Treasure Vault"
