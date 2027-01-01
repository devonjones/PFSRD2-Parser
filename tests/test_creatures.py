"""Unit tests for creatures.py helper functions."""

import jsonschema
import pytest
from bs4 import BeautifulSoup

import pfsrd2.constants as constants
import pfsrd2.creatures as creatures
from pfsrd2.creatures import (
    _apply_addons,
    _consume_addon_sections,
    _content_filter,
    _creature_trait_pre_process,
    _fill_stub,
    _name_bold_check,
    _sourced_struct,
    _take_action_glyph,
    action_glyph_pass,
    empty_sidebar_pass,
    get_attacks,
    label_in_text_pass,
    process_defense,
    process_items,
    process_offensive_action,
    sidebar_pass,
    split_named_options,
    split_stat_block_line,
    stub_body_pass,
    unbolded_effect_pass,
)
from pfsrd2.printed_strikes import creature_trait_value
from pfsrd2.schema import get_schema
from tests.test_dryrun_enrichment_read_only import (  # noqa: F401 (store is a fixture)
    _CREATURE,
    _options,
    needs_site,
    store,
)
from universal.attack import parse_attack_damage
from universal.utils import parse_defense_line


def test_sidebar_pass_reads_the_icon():
    icon = '<img alt="Sidebar - Additional Lore" src="Images\\Icons\\Lore.png"/>'
    sidebar = {"name": "<b>Lairs</b>", "sections": [], "text": icon + "Deep <i>caves</i>"}
    sidebar_pass({"name": "Troll", "sections": [sidebar]})
    assert sidebar == {
        "type": "section",
        "subtype": "sidebar",
        "name": "Lairs",
        "sidebar_type": "additional_lore",
        "sidebar_heading": "Additional Lore",
        "image": {"type": "image", "name": "Additional Lore", "image": "Lore.png"},
        "sections": [],
        "text": "Deep <i>caves</i>",
    }


def test_an_empty_sidebar_fails_the_parse():
    icon = '<img alt="Sidebar - Additional Lore" src="Images\\Icons\\Lore.png"/>'
    struct = {"name": "Troll", "sections": [{"name": "Lairs", "sections": [], "text": icon + " "}]}
    sidebar_pass(struct)
    with pytest.raises(AssertionError, match="'Lairs' has no text"):
        empty_sidebar_pass(struct)


def test_a_nested_empty_sidebar_fails_the_parse():
    sidebar = {"name": "Lairs", "subtype": "sidebar", "sections": [], "text": ""}
    with pytest.raises(AssertionError, match="'Lairs' has no text"):
        empty_sidebar_pass(
            {"name": "Troll", "sections": [{"name": "Troll", "sections": [sidebar]}]}
        )


def test_a_sidebar_of_markup_only_fails_the_parse():
    sidebar = {"name": "Lairs", "subtype": "sidebar", "sections": [], "text": "<br/><b> </b>"}
    with pytest.raises(AssertionError, match="'Lairs' has no text"):
        empty_sidebar_pass({"name": "Troll", "sections": [sidebar]})


def test_a_sidebar_with_only_child_sections_passes():
    child = {"name": "Den", "sections": [], "text": "Deep caves"}
    sidebar = {"name": "Lairs", "subtype": "sidebar", "sections": [child], "text": ""}
    empty_sidebar_pass({"name": "Troll", "sections": [sidebar]})


_SIDEBAR_HEAD = (
    '<h3 class="title"><img alt="Sidebar - Advice and Rules" src="x.png"/> Rotbomber Variants</h3>'
)


def test_the_spoiler_warning_after_a_sidebar_heading_is_dropped():
    soup = BeautifulSoup(
        f'<div id="main">{_SIDEBAR_HEAD} <b> Warning - this sidebar contains spoilers for the'
        " Blood Lords adventure path.</b> <br/> Though the stat block <b>Keep</b></div>",
        "html.parser",
    )
    creatures._drop_spoiler_warnings(soup.find(id="main"))
    main = str(soup.find(id="main"))
    assert "Warning" not in main and "<br/>" not in main
    assert "Though the stat block <b>Keep</b>" in main


def test_the_content_filter_drops_the_spoiler_warning():
    soup = BeautifulSoup(
        f'<div id="main"><span>nav</span><hr/>{_SIDEBAR_HEAD}<b>Warning - this sidebar contains'
        " spoilers for the Kingmaker adventure path.</b><br/>Text</div>",
        "html.parser",
    )
    _content_filter(soup)
    assert "Warning" not in str(soup) and "Text" in str(soup)


def test_a_break_after_text_is_kept():
    soup = BeautifulSoup(
        f'<div id="main">{_SIDEBAR_HEAD}<b>Warning - this sidebar contains spoilers for the'
        " Kingmaker adventure path.</b> First<br/>Second</div>",
        "html.parser",
    )
    creatures._drop_spoiler_warnings(soup.find(id="main"))
    assert "First<br/>Second" in str(soup)


def test_a_spoiler_warning_after_body_text_fails():
    soup = BeautifulSoup(
        f'<div id="main">{_SIDEBAR_HEAD} Body. <b>Warning - this sidebar contains spoilers'
        " for the Kingmaker adventure path.</b> text</div>",
        "html.parser",
    )
    with pytest.raises(AssertionError, match="not right after a sidebar heading"):
        creatures._drop_spoiler_warnings(soup.find(id="main"))


_WARNING = "Warning - this sidebar contains spoilers for the Kingmaker adventure path."


@pytest.mark.parametrize(
    "bold",
    [f"Variants. {_WARNING}", f"{_WARNING} Variants", f"{_WARNING} Variants."],
)
def test_a_bold_that_only_contains_the_warning_is_kept(bold):
    soup = BeautifulSoup(f'<div id="main">{_SIDEBAR_HEAD}<b>{bold}</b> text</div>', "html.parser")
    creatures._drop_spoiler_warnings(soup.find(id="main"))
    assert soup.find("b") is not None


def test_a_spoiler_warning_anywhere_else_fails():
    soup = BeautifulSoup(
        '<div id="main"><h3 class="title">Lore</h3><b>Warning - this sidebar contains spoilers'
        " for the Kingmaker adventure path.</b> text</div>",
        "html.parser",
    )
    with pytest.raises(AssertionError, match="not right after a sidebar heading"):
        creatures._drop_spoiler_warnings(soup.find(id="main"))


class TestSplitStatBlockLine:
    """Tests for split_stat_block_line with split_maintain_parens."""

    def test_basic_semicolon_split(self):
        """Should split on semicolons."""
        result = split_stat_block_line("speed 30 feet; fly 60 feet")
        assert result == ["speed 30 feet", "fly 60 feet"]

    def test_basic_comma_split(self):
        """Should split on commas."""
        result = split_stat_block_line("fire 5, cold 5, electricity 5")
        assert result == ["fire 5", "cold 5", "electricity 5"]

    def test_semicolon_inside_parens_not_split(self):
        """Semicolons inside parentheses should NOT be split."""
        result = split_stat_block_line("resistance 10 (except force; double vs. non-magical)")
        assert len(result) == 1
        assert "except force; double vs. non-magical" in result[0]

    def test_commas_inside_parens_not_split(self):
        """Commas inside parentheses should NOT be split."""
        result = split_stat_block_line("attack +15 (1d8+5, grab)")
        assert len(result) == 1
        assert "1d8+5, grab" in result[0]

    def test_mixed_semicolons_and_commas(self):
        """Should split on both semicolons and commas."""
        result = split_stat_block_line("fire 5, cold 5; electricity 10")
        assert result == ["fire 5", "cold 5", "electricity 10"]

    def test_strips_whitespace(self):
        """Should strip whitespace from results."""
        result = split_stat_block_line("  fire 5 ,  cold 5 ;  electricity 10  ")
        assert result == ["fire 5", "cold 5", "electricity 10"]


class TestBreakOutMovementStrip:
    """Regression test for .strip() fix in break_out_movement / process_speed."""

    def test_movement_type_no_leading_space(self):
        """Movement type should not have leading whitespace.

        Bug: regex capture group for 'fly 30 feet' could include
        leading space, producing ' fly' instead of 'fly'.
        """
        # This tests the fix at creatures.py:1747
        # The actual process_speed function is deeply nested, so we test
        # split_stat_block_line as the entry point that feeds into it.
        result = split_stat_block_line(" fly 30 feet")
        assert result[0] == "fly 30 feet"


class TestCreatureTraitValue:
    def _make_trait(self, name):
        return {"name": name, "type": "trait"}

    def test_range_increment(self):
        trait = self._make_trait("range increment 30 feet")
        creature_trait_value(trait)
        assert trait["name"] == "range"
        assert trait["value"] == "increment 30 feet"

    def test_regex_numeric_match(self):
        trait = self._make_trait("Deadly d8")
        creature_trait_value(trait)
        assert trait["name"] == "Deadly"
        assert trait["value"] == "d8"

    def test_regex_plus_match(self):
        trait = self._make_trait("Damage +2")
        creature_trait_value(trait)
        assert trait["name"] == "Damage"
        assert trait["value"] == "+2"

    def test_versatile(self):
        trait = self._make_trait("versatile S")
        creature_trait_value(trait)
        assert trait["name"] == "versatile"
        assert trait["value"] == "S"

    def test_reload(self):
        trait = self._make_trait("reload 1")
        creature_trait_value(trait)
        assert trait["name"] == "reload"
        assert trait["value"] == "1"

    def test_modular(self):
        # no published record carried Modular: "modular B, P, or S" missed the DB
        trait = self._make_trait("modular B, P, or S")
        creature_trait_value(trait)
        assert trait["name"] == "modular"
        assert trait["value"] == "B, P, or S"

    def test_precious(self):
        trait = self._make_trait("precious cold iron")
        creature_trait_value(trait)
        assert trait["name"] == "precious"
        assert trait["value"] == "cold iron"

    def test_attached(self):
        trait = self._make_trait("attached to shield")
        creature_trait_value(trait)
        assert trait["name"] == "attached"
        assert trait["value"] == "to shield"

    def test_no_match_unchanged(self):
        trait = self._make_trait("Fire")
        creature_trait_value(trait)
        assert trait["name"] == "Fire"
        assert "value" not in trait


class TestCreatureTraitPreProcess:
    def test_non_alignment_returns_false(self):
        trait = {"name": "Fire", "type": "trait", "classes": ["energy"]}
        result = _creature_trait_pre_process(trait, [trait], None)
        assert result is False

    def test_no_alignment_trait_returns_false(self):
        trait = {"name": "No Alignment", "type": "trait", "classes": ["alignment"]}
        result = _creature_trait_pre_process(trait, [trait], None)
        assert result is False

    def test_value_extraction_in_pre_process(self):
        trait = {"name": "versatile P", "type": "trait", "classes": ["weapon"]}
        _creature_trait_pre_process(trait, [trait], None)
        assert trait["name"] == "versatile"
        assert trait["value"] == "P"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestParseAttackDamage:
    """The damage parser is shared with hazards, which is where these shapes come from."""

    def test_simple_damage(self):
        damage = parse_attack_damage("2d12+4 slashing")[0]
        assert (damage["formula"], damage["damage_type"]) == ("2d12+4", "slashing")

    def test_trailing_clause_becomes_a_note(self):
        # "slashing; no multiple attack penalty" is a type plus a note, not a type.
        damage = parse_attack_damage("2d12+4 slashing; no multiple attack penalty")[0]
        assert damage["damage_type"] == "slashing"
        assert damage["notes"] == "no multiple attack penalty"

    def test_parenthetical_and_trailing_notes_both_survive(self):
        damage = parse_attack_damage("3d6 slashing (magical); no multiple attack penalty")[0]
        assert damage["damage_type"] == "slashing"
        assert damage["notes"] == "magical; no multiple attack penalty"

    def test_comma_before_dice_separates_instances(self):
        damages = parse_attack_damage("1d6 acid, 2d6 fire, and 2d6 poison")
        assert [(d["formula"], d["damage_type"]) for d in damages] == [
            ("1d6", "acid"),
            ("2d6", "fire"),
            ("2d6", "poison"),
        ]

    def test_a_comma_inside_a_damage_type_is_not_a_separator(self):
        # The guard on the split above: no dice follows these commas.
        damages = parse_attack_damage("1d6 bludgeoning, piercing, or slashing")
        assert len(damages) == 1
        assert damages[0]["damage_type"] == "bludgeoning, piercing, or slashing"

    def test_trailing_separator_is_not_part_of_the_type(self):
        assert parse_attack_damage("5d10 bludgeoning,")[0]["damage_type"] == "bludgeoning"

    def test_plus_still_separates(self):
        damages = parse_attack_damage("4d6+10 slashing plus 1d6 bleed")
        assert [d["damage_type"] for d in damages] == ["slashing", "bleed"]

    def test_a_bare_damage_type_means_it_varies(self):
        # "2d10+13 damage (fire damage from the burning city, ...)" — the types
        # are spelled out in the note, not the type slot.
        damage = parse_attack_damage("2d10+13 damage (fire from the city, sonic from the storm)")[0]
        assert damage["damage_type"] == "varies"
        assert "fire from the city" in damage["notes"]


class TestProcessDefense:
    """Shared with hazards via universal.utils.parse_defense_line."""

    def _run(self, label, text):
        hp = {}
        process_defense(hp, [label, text, None, None])
        return hp[label.lower()]

    def test_immunities_split_into_entries(self):
        entries = self._run("Immunities", "critical hits, object immunities")
        assert [e["name"] for e in entries] == ["critical hits", "object immunities"]
        assert all(e["subtype"] == "immunity" for e in entries)

    def test_valued_weaknesses(self):
        entries = self._run("Weaknesses", "cold 5, fire 10")
        assert [(e["name"], e["value"]) for e in entries] == [("cold", 5), ("fire", 10)]

    def test_trailing_separator_is_trimmed(self):
        # Both callers rely on this; hazards used to trim it themselves.
        assert [e["name"] for e in self._run("Resistances", "fire 5;")] == ["fire"]
        assert [e["name"] for e in self._run("Resistances", "fire 5,")] == ["fire"]

    def test_a_gap_between_separators_fails_loudly(self):
        with pytest.raises(AssertionError, match="Empty entry"):
            self._run("Immunities", "fire,, cold")

    def test_an_unexpected_label_fails_loudly(self):
        with pytest.raises(AssertionError):
            self._run("Speed", "fire 5")

    def test_a_link_in_the_trailing_clause_is_extracted(self):
        # Otherwise the raw anchor ships inside notes.
        damage = parse_attack_damage(
            '2d6 mental; the target is <a game-obj="Conditions" aonid="19">frightened</a> 1'
        )[0]
        assert "<a" not in damage["notes"]
        assert [link["name"] for link in damage["links"]] == ["frightened"]

    def test_subtype_is_what_the_caller_asked_for(self):
        entries = parse_defense_line("cold 5", "resistance")
        assert entries[0]["subtype"] == "resistance"

    def test_one_trailing_separator_is_routine_two_is_malformed(self):
        assert [e["name"] for e in parse_defense_line("fire 5;", "resistance")] == ["fire"]
        with pytest.raises(AssertionError, match="Empty entry"):
            parse_defense_line("fire 5;,", "resistance")

    def test_a_semicolon_inside_the_parenthetical_is_not_a_separator(self):
        # Splitting on it leaks a stray ")" into the note.
        damage = parse_attack_damage(
            "2d12 poison (on a critical hit, the target is enfeebled 1; this has the poison trait)"
        )[0]
        assert damage["damage_type"] == "poison"
        assert damage["notes"] == (
            "on a critical hit, the target is enfeebled 1; this has the poison trait"
        )


def _ability(name, text=None):
    ability = {"type": "stat_block_section", "subtype": "ability", "name": name}
    if text is not None:
        ability["text"] = text
    return ability


def _creature(*abilities):
    return {
        "type": "creature",
        "name": "Test",
        "stat_block": {"type": "stat_block", "defense": {"automatic_abilities": list(abilities)}},
    }


class TestActionGlyphPass:
    """PFSRD2-Parser-nq5j: a glyph typed into an ability name must fail."""

    def test_ember_fox_split_glyph_fails(self):
        # Pre-fix Ember Fox: '<b>Cloak in Embers [reaction</b> ]'
        with pytest.raises(AssertionError, match="Action glyph in ability name"):
            action_glyph_pass(_creature(_ability("Cloak in Embers [reaction", "]")))

    @pytest.mark.parametrize(
        "glyph", ["reaction", "free-action", "one-action", "two-actions", "three-actions"]
    )
    def test_every_glyph_word_fails(self, glyph):
        with pytest.raises(AssertionError, match="Action glyph in ability name"):
            action_glyph_pass(_creature(_ability(f"Thing [{glyph}]")))

    def test_lone_bracket_text_fails(self):
        with pytest.raises(AssertionError, match="lone"):
            action_glyph_pass(_creature(_ability("Cloak in Embers", " ] ")))

    def test_bracketed_non_glyph_name_passes(self):
        # draconic_codex dragons carry '[Magical Tradition]' legitimately
        action_glyph_pass(_creature(_ability("[Magical Tradition] Breath", "text")))

    @pytest.mark.parametrize("subtype", ["mythic_ability", "mythic_activation"])
    def test_mythic_names_are_checked(self, subtype):
        ability = _ability("Recall [reaction]")
        ability["subtype"] = subtype
        with pytest.raises(AssertionError, match="Action glyph in ability name"):
            action_glyph_pass(_creature(ability))

    def test_nested_ability_is_checked(self):
        parent = _ability("Mutations", "text")
        parent["abilities"] = [_ability("Arm [free-action]")]
        with pytest.raises(AssertionError):
            action_glyph_pass(_creature(parent))


class TestContentFilterActionGlyphInLink:
    """PFSRD2-Parser-nq5j: an action span nested in a link must fail."""

    @staticmethod
    def _soup(body):
        return BeautifulSoup(f'<div id="main"><hr/>{body}</div>', "html.parser")

    def test_glyph_inside_trait_link_fails(self):
        # Pre-fix Chained Norn ID_3849 'occult [reaction]'
        soup = self._soup(
            '(<a href="Traits.aspx?ID=654">occult <span class="action" title="Reaction">'
            "[reaction]</span></a>)"
        )
        with pytest.raises(AssertionError, match="Action glyph inside a link"):
            _content_filter(soup)

    def test_glyph_beside_link_passes(self):
        soup = self._soup(
            '<span class="action" title="Reaction">[reaction]</span> '
            '(<a href="Traits.aspx?ID=654">occult</a>)'
        )
        _content_filter(soup)


@needs_site
@pytest.mark.usefixtures("store")
def test_parse_creature_runs_action_glyph_pass(monkeypatch):
    seen = []
    monkeypatch.setattr(creatures, "action_glyph_pass", seen.append)
    struct = creatures.parse_creature(str(_CREATURE), _options(True))
    assert seen == [struct]


@needs_site
@pytest.mark.usefixtures("store")
@pytest.mark.parametrize(
    "page, edition", [(_CREATURE.name, "legacy"), ("Monsters.aspx.ID_4619.html", "remastered")]
)
def test_parse_creature_picks_ability_rules_by_its_edition(monkeypatch, page, edition):
    seen = []

    def rules_pass(struct, fxn_handle_trait_template):
        seen.append(fxn_handle_trait_template.args)

    monkeypatch.setattr(creatures, "universal_monster_ability_db_pass", rules_pass)
    monkeypatch.setattr(creatures, "ability_enrichment_pass", lambda _: seen.append("enrichment"))
    monkeypatch.setattr(creatures, "drop_legacy_sneak_attack_pass", lambda _: seen.append("drop"))
    creatures.parse_creature(str(_CREATURE.with_name(page)), _options(True))
    # Enrichment attaches rules too, so the drop comes after it
    assert seen == [(edition,), "enrichment", "drop"]


def _with(name, **fields):
    ability = _ability(name)
    ability.update(fields)
    return ability


class TestLabelInTextPass:
    """PFSRD2-Parser-pc08: an ability's text that opens on a label must fail."""

    @pytest.mark.parametrize(
        "text, label",
        [
            ("Trigger The minchgorm Grabs a creature", "Trigger"),  # Fast Swallow, ID_1011
            ("Requirements The rage rider has a hand free", "Requirements"),  # ID_3371
            ("Requirement It has a hand free", "Requirement"),
            ("Frequency once per day; Effect The lich taps", "Frequency"),  # ID_2561
            ("Cost 1 Mythic Point; Effect It ends one condition", "Cost"),  # ID_4264
            ("Effect Tokainen screams in rage", "Effect"),  # NPCs ID_3884
            ("; Effect Corrosive fluid sprays the attacker", "Effect"),  # ID_2407
            ("Saving Throw DC 17 Fortitude", "Saving Throw"),  # ID_3323
            ("**Frequency** once per round", "Frequency"),  # MonsterFamilies ID_220
        ],
    )
    def test_label_first_fails(self, text, label):
        with pytest.raises(AssertionError) as error:
            label_in_text_pass(_creature(_ability("Rip", text)), "Monsters.aspx.ID_1.html")
        assert str(error.value).startswith(
            f"Monsters.aspx.ID_1.html: 'Rip' text opens on the label {label}:"
        )

    @pytest.mark.parametrize(
        "text",
        [
            "Effects of this ability end at dawn.",
            "Costly gems feed it.",
            "Triggering it takes one action.",
            "The Trigger is a loud noise.",
            "effect as the lich's.",
            "**Effective** bites hurt.",
        ],
    )
    def test_other_text_passes(self, text):
        label_in_text_pass(_creature(_ability("Rip", text)), "Monsters.aspx.ID_1.html")

    def test_ability_without_text_passes(self):
        label_in_text_pass(_creature(_with("Rip", trigger="It is hit")), "Monsters.aspx.ID_1.html")

    @pytest.mark.parametrize("subtype", ["mythic_ability", "mythic_activation"])
    def test_mythic_text_is_checked(self, subtype):
        with pytest.raises(AssertionError, match="the label Effect"):
            label_in_text_pass(
                _creature(_with("Rip", text="Effect It rips", subtype=subtype)),
                "Monsters.aspx.ID_1.html",
            )

    @needs_site
    @pytest.mark.usefixtures("store")
    def test_parse_creature_runs_it(self, monkeypatch):
        seen = []
        monkeypatch.setattr(creatures, "label_in_text_pass", lambda *args: seen.append(args[1]))
        creatures.parse_creature(str(_CREATURE), _options(True))
        assert seen == [_CREATURE.name]


class TestMythicActivationParts:
    """PFSRD2-Parser-pc08: a ";" part must not replace what an earlier part set."""

    @staticmethod
    def _activation(body):
        section = {
            "name": "Mythic Power",
            "text": f"3 Mythic Points <ul><li><b>Recharge</b> {body}</li></ul>",
            "sections": [],
        }
        process_offensive_action(section, 1)
        return section["mythic_ability"]["mythic_activations"][0]

    @pytest.mark.parametrize(
        "body, field",
        [
            # Pre-fix Pyroclastic Mukradi ID_4268: the cost was lost
            ("Cost 1 Mythic Point; Effect It gains one use", "text"),
            ("<b>Cost</b> 1 Mythic Point; <b>Cost</b> 2 Mythic Points", "cost"),
        ],
    )
    def test_overwrite_fails(self, body, field):
        with pytest.raises(AssertionError, match=f"Recharge: {field} would overwrite"):
            self._activation(body)

    def test_bold_labels_pass(self):
        activation = self._activation("<b>Cost</b> 1 Mythic Point; <b>Effect</b> It gains one use")
        assert (activation["cost"], activation["effect"]) == ("1 Mythic Point", "It gains one use")
        assert "text" not in activation

    def test_one_plain_part_passes(self):
        # Eylthia NPCs ID_3992
        activation = self._activation("<b>Cost</b> 1 Mythic Point; Acrobatics")
        assert (activation["cost"], activation["text"]) == ("1 Mythic Point", "Acrobatics")


_GLYPH = '<span class="action" title="Reaction">[reaction]</span>'


class TestNameBoldCheck:
    """PFSRD2-Parser-ze8h: a name's bold that holds more than the name must fail."""

    @staticmethod
    def _check(body):
        _name_bold_check(BeautifulSoup(body, "html.parser"), "Monsters.aspx.ID_1.html")

    @pytest.mark.parametrize(
        "body, match",
        [
            # Pre-fix Living Landslide ID_2978
            (f"<b>Crumble {_GLYPH} <b>Trigger</b> It takes damage</b> <b>Effect</b> x", "inside"),
            # Pre-fix Terror Shrike ID_4579: no glyph in the bold
            ("<b>Sprint <b>Frequency</b> once per minute</b> <b>Effect</b> x", "inside"),
            # Pre-fix Warden ID_920: the label alone, its text outside
            (f"<b>Warding Strike {_GLYPH} <b>Trigger</b></b> An enemy attacks", "inside"),
            # Pre-fix Vorvorak ID_3820: the name bolded, then its text in the outer bold
            ("<b><b>Canal Walker</b> A vorvorak ignores terrain.</b>", "inside"),
            # An empty bold first, then the label's
            ("<b><b></b>Rip <b>Trigger</b> It hit</b>", "inside"),
            # Pre-fix Lacridaemon ID_4304: the label is plain text
            (
                f"<b>Steal Bearings {_GLYPH} Trigger A creature Strides</b> x",
                "after the action glyph",
            ),
            # Pre-fix Eron of Jandelay ID_4264: no glyph or label tag in the bold
            (f"<b>Rip Requirements It hit</b> {_GLYPH} Effect It rips", "unbolded Effect"),
            ("<b>Rip Requirements It hit</b> Effect It rips", "unbolded Effect"),
        ],
    )
    def test_more_than_the_name_fails(self, body, match):
        with pytest.raises(AssertionError, match=match):
            self._check(body)

    def test_message_names_the_page_and_the_bold(self):
        with pytest.raises(AssertionError) as error:
            self._check(f"<b>Rip {_GLYPH} Trigger It hit</b>")
        assert "Monsters.aspx.ID_1.html" in str(error.value)
        assert "'Rip Trigger It hit'" in str(error.value)

    @pytest.mark.parametrize(
        "body",
        [
            f"<b>Crumble {_GLYPH}</b> <b>Trigger</b> It takes damage; <b>Effect</b> x",
            f"<b>Crumble {_GLYPH} </b> <b>Trigger</b> x",
            # Names that hold a label's word
            f"<b>Remote Trigger</b> {_GLYPH} x",
            "<b>Secondary Effect</b> x",
            # Bolded twice, with and without the glyph (Biomineralize ID_4099)
            f"<b><b>Biomineralize</b> {_GLYPH}</b> <b>Trigger</b> x",
            "<b><b>Frightful Presence</b></b> x",
            # An empty bold inside (Light of Fate ID_4369)
            "<b><b> </b>Light of Fate</b> x",
            # Prose that opens on a longer word, or a bold at the end
            "<b>Aura</b> Effects of the aura last",
            "<b>Speed</b>",
            # A label heads its own text
            "<b>Success</b> Effect as failure",
            "<b>Critical Failure</b> Effect as failure",
            "<b>Stage 1</b> Effect as stage 2 (1 round)",
        ],
    )
    def test_a_name_alone_passes(self, body):
        self._check(body)


class TestUnboldedEffectPass:
    """PFSRD2-Parser-fnzu: an unbolded '; Effect' belongs in effect."""

    def test_trigger_effect_is_split(self):
        # Xulgath Herd-Tender (ID_2112) Mounted Defense
        ability = _with(
            "Mounted Defense", trigger="The herd-tender is targeted; Effect It gains +2 AC."
        )
        unbolded_effect_pass(_creature(ability))
        assert ability["trigger"] == "The herd-tender is targeted"
        assert ability["effect"] == "It gains +2 AC."

    @pytest.mark.parametrize("field", ["requirement", "frequency", "prerequisite"])
    def test_other_addon_fields_are_split(self, field):
        ability = _with("A", **{field: "once per round; Effect It acts."})
        unbolded_effect_pass(_creature(ability))
        assert (ability[field], ability["effect"]) == ("once per round", "It acts.")

    def test_prose_starting_with_effect_is_untouched(self):
        ability = _with("A", requirement="Effect of the curse lingers")
        unbolded_effect_pass(_creature(ability))
        assert ability == _with("A", requirement="Effect of the curse lingers")

    def test_effects_plural_is_not_a_label(self):
        ability = _with("A", trigger="X; Effects of the curse linger")
        unbolded_effect_pass(_creature(ability))
        assert ability == _with("A", trigger="X; Effects of the curse linger")

    def test_space_before_the_semicolon_is_stripped(self):
        ability = _with("A", trigger="X ; Effect Y")
        unbolded_effect_pass(_creature(ability))
        assert ability == _with("A", trigger="X", effect="Y")

    def test_a_non_ability_is_untouched(self):
        attack = {"type": "stat_block_section", "subtype": "attack", "trigger": "X; Effect Y"}
        unbolded_effect_pass(_creature(attack))
        assert attack["trigger"] == "X; Effect Y"

    def test_a_clean_ability_is_untouched(self):
        ability = _with("A", trigger="A foe moves.", effect="It acts.")
        unbolded_effect_pass(_creature(ability))
        assert ability == _with("A", trigger="A foe moves.", effect="It acts.")

    def test_a_second_effect_fails(self):
        ability = _with("A", trigger="A foe moves; Effect It acts.", effect="Other.")
        with pytest.raises(AssertionError, match="Two effects"):
            unbolded_effect_pass(_creature(ability))

    @pytest.mark.parametrize("label", ["Trigger", "Requirement", "Requirements", "Frequency"])
    def test_another_unbolded_label_fails(self, label):
        ability = _with("A", requirement=f"It is grabbing; {label} Something happens")
        with pytest.raises(AssertionError, match="Unbolded addon label"):
            unbolded_effect_pass(_creature(ability))

    @pytest.mark.parametrize("rest", ["Effect It bites", "Frequency once per day"])
    def test_a_label_left_in_the_moved_effect_fails(self, rest):
        ability = _with("A", trigger=f"A foe moves; Effect It acts; {rest}")
        with pytest.raises(AssertionError, match="Unbolded addon label in A effect"):
            unbolded_effect_pass(_creature(ability))


@needs_site
@pytest.mark.usefixtures("store")
def test_parse_creature_runs_unbolded_effect_pass(monkeypatch):
    seen = []
    monkeypatch.setattr(creatures, "unbolded_effect_pass", seen.append)
    struct = creatures.parse_creature(str(_CREATURE), _options(True))
    assert seen == [struct]


def _abilities(struct, name):
    found = []

    def _keep(ability, _parent):
        if ability["name"].startswith(name):
            found.append(ability)

    creatures.walk(struct, creatures.is_ability, _keep)
    return found


@needs_site
@pytest.mark.usefixtures("store")
def test_top_block_ability_glyph_is_not_part_of_the_name():
    # PFSRD2-Parser-ke1h: name and action glyph share one <b> above Items
    page = _CREATURE.parent / "Monsters.aspx.ID_3850.html"
    struct = creatures.parse_creature(str(page), _options(True))
    [quick_change] = _abilities(struct, "Quick Change")
    assert quick_change["name"] == "Quick Change"
    assert quick_change["action_type"]["name"] == "Free Action"


class TestTakeActionGlyph:
    """PFSRD2-Parser-ke1h: the glyph span leaves the <b>; anything else fails."""

    def test_glyph_is_removed_and_returned(self):
        bold = BeautifulSoup(
            '<b>Quick Change <span class="action" title="Free Action">[free-action]</span></b>',
            "html.parser",
        ).b
        assert _take_action_glyph(bold)["name"] == "Free Action"
        assert bold.get_text().strip() == "Quick Change"

    def test_non_glyph_span_fails(self):
        bold = BeautifulSoup('<b>Bite <span class="trait">Fire</span></b>', "html.parser").b
        with pytest.raises(AssertionError, match="Non-glyph span"):
            _take_action_glyph(bold)


class TestConsumeAddonSections:
    """PFSRD2-Parser-0yc6: the lookahead claims every label in CREATURE_ABILITY_ADDON_NAMES."""

    @pytest.mark.parametrize("label", constants.CREATURE_ABILITY_ADDON_NAMES)
    def test_every_constant_label_is_claimed(self, label):
        value = "60 feet" if label == "Range" else "x"
        sections = [(label, value, None, None), ("Bite", "next ability", None, None)]
        _consume_addon_sections(sections)
        assert sections == [("Bite", "next ability", None, None)]

    def test_a_label_printed_twice_fails(self):
        sections = [("Requirement", "a", None, None), ("Requirements", "b", None, None)]
        with pytest.raises(AssertionError, match="printed twice"):
            _consume_addon_sections(sections)

    def test_an_empty_label_fails(self):
        with pytest.raises(AssertionError, match="has no value"):
            _consume_addon_sections([("Trigger", " ;", None, None)])

    def test_an_addon_never_overwrites_the_ability(self):
        with pytest.raises(AssertionError, match="would overwrite"):
            _apply_addons({"name": "Bite", "effect": "old"}, {"effect": ("new", [])})

    def test_range_is_structured(self):
        sections = [("Range", "60 feet;", None, None)]
        value, _links = _consume_addon_sections(sections)["range"]
        assert value["range"] == 60 and value["unit"] == "feet"

    def test_unparseable_range_fails(self):
        with pytest.raises(AssertionError, match="Unparseable range"):
            _consume_addon_sections([("Range", "touch", None, None)])

    def test_multi_word_label_becomes_snake_case(self):
        sections = [("Critical Success", "It wins", None, None)]
        assert "critical_success" in _consume_addon_sections(sections)

    def test_requirements_is_singular(self):
        sections = [("Requirements", "It is flying", None, None)]
        assert "requirement" in _consume_addon_sections(sections)


@needs_site
@pytest.mark.usefixtures("store")
def test_stub_takes_its_body_from_the_family_block_on_the_page():
    # PFSRD2-Parser-yeh7: Strigoi Progenitor prints Shadow Escape as a name and glyph
    page = _CREATURE.parent / "Monsters.aspx.ID_3894.html"
    sb = creatures.parse_creature(str(page), _options(True))["stat_block"]
    [escape] = [a for a in sb["defense"]["reactive_abilities"] if a["name"] == "Shadow Escape"]
    assert escape["trigger"] == "The strigoi is reduced to 0 HP"
    assert escape["effect"].startswith("The strigoi uses Shadow Form.")
    assert "Shadow Escape" not in [a["name"] for a in sb["defense"].get("automatic_abilities", [])]


def _stub(name, ability_type="automatic", **fields):
    return {
        "type": "stat_block_section",
        "subtype": "ability",
        "name": name,
        "ability_type": ability_type,
        **fields,
    }


def _trait(name, aonid):
    return {"name": name, "link": {"aonid": aonid}}


def _family_struct(stat_block, family_text):
    stat_block["creature_type"] = {"family": {"name": "Vampire, Strigoi"}}
    family = {
        "name": '<a aonid="564" game-obj="MonsterFamilies">Vampire, Strigoi</a>',
        "type": "section",
        "text": family_text,
        "sections": [],
    }
    return {"stat_block": stat_block, "sections": [family]}


_ESCAPE = (
    '<b>Shadow Escape</b> <span class="action" title="Free Action">[free-action]</span> '
    "<b>Trigger</b> The strigoi is reduced to 0 HP; <b>Effect</b> The strigoi uses Shadow Form."
)


class TestStubBodyPass:
    """PFSRD2-Parser-yeh7: a stat-block name stub takes the same page's family body."""

    def test_stub_is_filled_and_moves_to_reactive(self):
        stub = _stub("Shadow Escape")
        struct = _family_struct({"defense": {"automatic_abilities": [stub]}}, _ESCAPE)
        stub_body_pass(struct)
        defense = struct["stat_block"]["defense"]
        assert defense == {"reactive_abilities": [stub]}
        assert stub["ability_type"] == "reactive"
        assert stub["trigger"] == "The strigoi is reduced to 0 HP"

    def test_offensive_stub_is_filled(self):
        stub = _stub("Shadow Escape", "offensive")
        sb = {
            "offense": {
                "offensive_actions": [{"offensive_action_type": "ability", "ability": stub}]
            }
        }
        stub_body_pass(_family_struct(sb, _ESCAPE))
        assert stub["effect"] == "The strigoi uses Shadow Form."

    def test_ability_with_a_body_is_left_alone(self):
        own = _stub("Shadow Escape", "offensive", text="Its own text.")
        sb = {
            "offense": {"offensive_actions": [{"offensive_action_type": "ability", "ability": own}]}
        }
        stub_body_pass(_family_struct(sb, _ESCAPE))
        assert "trigger" not in own

    def test_name_with_two_bodies_fails(self):
        sb = {
            "offense": {
                "offensive_actions": [
                    {
                        "offensive_action_type": "ability",
                        "ability": _stub("Shadow Escape", "offensive"),
                    }
                ]
            }
        }
        with pytest.raises(AssertionError, match="2 bodies"):
            stub_body_pass(_family_struct(sb, _ESCAPE + "<br/><br/>" + _ESCAPE))

    def test_other_section_is_not_a_source(self):
        stub = _stub("Shadow Escape", "offensive")
        struct = _family_struct(
            {
                "offense": {
                    "offensive_actions": [{"offensive_action_type": "ability", "ability": stub}]
                }
            },
            _ESCAPE,
        )
        struct["sections"][0]["name"] = "Strigoi Progenitor"
        stub_body_pass(struct)
        assert "trigger" not in stub

    def test_reference_is_not_filled(self):
        # Change Shape on Monsters 3113/3114 links its universal monster ability
        linked = _stub("Shadow Escape", "offensive", link={"aonid": 55})
        listed = _stub("Shadow Escape", "offensive", links=[{"aonid": 55}])
        sb = {
            "offense": {
                "offensive_actions": [
                    {"offensive_action_type": "ability", "ability": linked},
                    {"offensive_action_type": "ability", "ability": listed},
                ]
            }
        }
        stub_body_pass(_family_struct(sb, _ESCAPE))
        assert "trigger" not in linked and "trigger" not in listed

    def test_interaction_and_reactive_stubs_are_filled(self):
        interaction, reactive = _stub("Shadow Escape", "interaction"), _stub(
            "Shadow Escape", "reactive"
        )
        for sb in (
            {"interaction_abilities": [interaction]},
            {"defense": {"reactive_abilities": [reactive]}},
        ):
            stub_body_pass(_family_struct(sb, _ESCAPE))
        assert interaction["effect"] == reactive["effect"] == "The strigoi uses Shadow Form."

    def test_hp_and_language_lines_are_left_alone(self):
        hp, language = _stub("Shadow Escape"), _stub("Shadow Escape", "communication")
        sb = {
            "defense": {"hitpoints": [{"automatic_abilities": [hp]}]},
            "statistics": {"languages": {"communication_abilities": [language]}},
        }
        stub_body_pass(_family_struct(sb, _ESCAPE))
        assert "trigger" not in hp and "trigger" not in language

    def test_filled_ability_without_a_trigger_stays_automatic(self):
        stub = _stub("Sunlight Weakness")
        text = "<b>Sunlight Weakness</b> The strigoi falls unconscious in sunlight."
        struct = _family_struct({"defense": {"automatic_abilities": [stub]}}, text)
        stub_body_pass(struct)
        assert struct["stat_block"]["defense"] == {"automatic_abilities": [stub]}
        assert stub["ability_type"] == "automatic"

    def test_moved_ability_joins_existing_reactive_list(self):
        own, stub = _stub("Attack of Opportunity", "reactive", text="t"), _stub("Shadow Escape")
        sb = {"defense": {"automatic_abilities": [stub], "reactive_abilities": [own]}}
        stub_body_pass(_family_struct(sb, _ESCAPE))
        assert sb["defense"] == {"reactive_abilities": [own, stub]}

    def test_section_whose_name_only_contains_the_family_is_not_a_source(self):
        stub = _stub("Shadow Escape")
        struct = _family_struct({"defense": {"automatic_abilities": [stub]}}, _ESCAPE)
        struct["sections"][0]["name"] = "Vampire, Strigoi Progenitor"
        stub_body_pass(struct)
        assert "trigger" not in stub

    def test_no_family_changes_nothing(self):
        stub = _stub("Shadow Escape")
        struct = _family_struct({"defense": {"automatic_abilities": [stub]}}, _ESCAPE)
        del struct["stat_block"]["creature_type"]["family"]
        stub_body_pass(struct)
        assert stub == _stub("Shadow Escape")

    def test_family_without_a_name_fails(self):
        struct = _family_struct(
            {"defense": {"automatic_abilities": [_stub("Shadow Escape")]}}, _ESCAPE
        )
        struct["stat_block"]["creature_type"]["family"] = {"link": {"aonid": 564}}
        with pytest.raises(KeyError):
            stub_body_pass(struct)

    def test_subsection_without_a_stub_name_is_not_parsed(self):
        # Its unlinked "(divine, void)" would fail the family extractor
        stub = _stub("Shadow Escape", "offensive")
        struct = _family_struct(
            {
                "offense": {
                    "offensive_actions": [{"offensive_action_type": "ability", "ability": stub}]
                }
            },
            _ESCAPE,
        )
        struct["sections"][0]["sections"] = [
            {
                "name": "Basic",
                "text": "<b>Coffin Restoration</b> (divine, void) It rests.",
                "sections": [],
            }
        ]
        stub_body_pass(struct)
        assert stub["effect"] == "The strigoi uses Shadow Form."


class TestFillStub:
    def test_fills_only_missing_fields(self):
        stub = _stub("X", action_type={"name": "Free Action"})
        _fill_stub(stub, _stub("X", "ability", action_type={"name": "Free Action"}, text="t"))
        assert stub["text"] == "t"
        assert stub["ability_type"] == "automatic"

    def test_name_is_matched_literally(self):
        stub = _stub("Feed+Flee", "offensive")
        text = "<b>Feed+Flee</b> The strigoi feeds, then flees."
        stub_body_pass(
            _family_struct(
                {
                    "offense": {
                        "offensive_actions": [{"offensive_action_type": "ability", "ability": stub}]
                    }
                },
                text,
            )
        )
        assert stub["text"] == "The strigoi feeds, then flees."

    def test_empty_field_is_not_a_body(self):
        stub = _stub("Shadow Escape", "offensive", text="")
        stub_body_pass(
            _family_struct(
                {
                    "offense": {
                        "offensive_actions": [{"offensive_action_type": "ability", "ability": stub}]
                    }
                },
                _ESCAPE,
            )
        )
        assert stub["effect"] == "The strigoi uses Shadow Form."

    def test_traits_are_copied_when_stub_has_none(self):
        stub = _stub("X")
        _fill_stub(stub, _stub("X", traits=[_trait("divine", 579)], text="t"))
        assert stub["traits"] == [_trait("divine", 579)]

    def test_filled_values_are_copies(self):
        body = _stub("X", links=[{"aonid": 1}], text="t")
        stub = _stub("X")
        _fill_stub(stub, body)
        assert stub["links"] == body["links"] and stub["links"] is not body["links"]

    @pytest.mark.parametrize(
        "field",
        [
            "text",
            "trigger",
            "effect",
            "requirement",
            "frequency",
            "prerequisite",
            "duration",
            "critical_success",
            "success",
            "failure",
            "critical_failure",
            "cost",
            "range",
            "damage",
            "saving_throw",
            "affliction",
            "spell",
            "area",
        ],
    )
    def test_any_body_field_counts_as_a_body(self, field):
        own = _stub("Shadow Escape", "offensive", **{field: "x"})
        stub_body_pass(
            _family_struct(
                {
                    "offense": {
                        "offensive_actions": [{"offensive_action_type": "ability", "ability": own}]
                    }
                },
                _ESCAPE,
            )
        )
        assert own == _stub("Shadow Escape", "offensive", **{field: "x"})

    def test_conflicting_field_fails(self):
        stub = _stub("X", action_type={"name": "Free Action"})
        with pytest.raises(AssertionError, match="stub action_type"):
            _fill_stub(stub, _stub("X", action_type={"name": "Reaction"}, text="t"))

    def test_traits_agree_by_name(self):
        stub = _stub("X", traits=[_trait("divine", 48)])
        _fill_stub(stub, _stub("X", traits=[_trait("divine", 579)], text="t"))
        assert stub["traits"] == [_trait("divine", 48)]

    def test_traits_that_only_overlap_fail(self):
        stub = _stub("X", traits=[_trait("primal", 134)])
        with pytest.raises(AssertionError, match="stub traits"):
            _fill_stub(
                stub, _stub("X", traits=[_trait("polymorph", 127), _trait("primal", 134)], text="t")
            )

    def test_traits_with_other_names_fail(self):
        stub = _stub("X", traits=[_trait("divine", 48)])
        with pytest.raises(AssertionError, match="stub traits"):
            _fill_stub(stub, _stub("X", traits=[_trait("occult", 50)], text="t"))


def _items(html):
    return [
        (i["name"], [m["name"] for m in i.get("modifiers", [])])
        for i in process_items(["Items", html, None, None])
    ]


class TestProcessItems:
    def test_comma_inside_parens_stays_with_its_item(self):
        html = (
            '<a href="Weapons.aspx?ID=66"><u>blowgun</u></a> (10 darts, 1 of which is coated '
            'with <a href="Equipment.aspx?ID=2898">giant centipede venom</a>), dagger'
        )
        assert _items(html) == [
            ("blowgun", ["10 darts", "1 of which is coated with giant centipede venom"]),
            ("dagger", []),
        ]

    @pytest.mark.parametrize(
        "html, name",
        [
            # 9v2h: spaces at the edges of a tag inside a link (Alyce Quinley, Ziondriel, Zaiho)
            (
                '<a href="E.aspx?ID=1">lesser <i>potion of healing</i></a>',
                "lesser potion of healing",
            ),
            (
                '<a href="W.aspx?ID=1">+1 striking </a><a href="W.aspx?ID=2">composite</a>',
                "+1 striking composite",
            ),
            ('+1 <a href="W.aspx?ID=1">\n rapier</a>', "+1 rapier"),
            (
                '<a href="W.aspx?ID=1"><i>Gun Sword</i>\n with 20 rounds</a>',
                "Gun Sword with 20 rounds",
            ),
            # jh75: the space before an <i> in a link (Horde Lich before PFSRD2-Web #160)
            ('<a href="S.aspx?ID=1">wand of <i>dispel magic</i></a>', "wand of dispel magic"),
            # spaces on both sides of a tag edge, and AoN's newlines inside the link
            ('<a href="E.aspx?ID=1">lesser <i> potion</i></a>', "lesser potion"),
            ('<a href="E.aspx?ID=1">\nlesser\n<i>\npotion</i>\n</a>', "lesser potion"),
        ],
    )
    def test_a_space_at_a_tag_edge_is_kept(self, html, name):
        (item,) = process_items(["Items", html, None, None])
        assert item["name"] == name
        assert all(l["name"] == " ".join(l["name"].split()) for l in item.get("links", []))

    def test_shield_stats_become_modifiers(self):
        html = '<a href="Equipment.aspx?ID=327"><i>lesser sturdy shield</i></a> (Hardness 10, HP 80, BT 40)'
        assert _items(html) == [("lesser sturdy shield", ["Hardness 10", "HP 80", "BT 40"])]

    @pytest.mark.parametrize(
        "html",
        [
            # AoN split the parenthesised note off its item (Grand Defender, Highhelm).
            "<i>defender's shield</i>, can't be damaged), warhammer",
            # AoN doubled the parens around shield stats (Wereant Sentinel, Lomok).
            "<i>major sturdy shield</i> ( (Hardness 17, HP 136, BT 68)), dagger",
            # An unclosed ( inside the note would otherwise ship as a "(b" modifier.
            "dagger (a, (b)",
        ],
    )
    def test_unbalanced_parens_fail_loudly(self, html):
        with pytest.raises(AssertionError, match="unbalanced parentheses"):
            process_items(["Items", html, None, None])


def _icon(status):
    return f'<a href="PFS.aspx"><span><img alt="PFS {status}"/></span></a>' if status else ""


_PFS_NOTE = '<u><a href="PFS.aspx"><b><i>PFS Note</i></b></a></u> Ask first.<br/><br/>'


@pytest.fixture
def parse_troll(tmp_path, monkeypatch):
    """Parse a creature page up to its sources, with HTML added in three places."""
    # The page has no stat block to read
    for name in ("creature_stat_block_pass", "source_pass", "source_edition_override_pass"):
        monkeypatch.setattr(creatures, name, lambda *args: None)

    def parse(title="", text="", nested=""):
        page = tmp_path / "Monsters.aspx.ID_1.html"
        page.write_text(
            f'<html><body><div id="main"><hr><h1 class="title">{title}<a href="Monsters.aspx?ID=1">'
            f'Troll</a></h1>{text}Big and green.<br><h1 class="title">Troll<span>Creature 5</span></h1>'
            '<b>Source</b> <a href="Sources.aspx?ID=1"><i>Bestiary pg. 1</i></a><br>'
            f'<h2 class="title">Trolls</h2>Body.<h3 class="title">More</h3>{nested}Body.'
            "</div></body></html>"
        )
        return _sourced_struct(str(page), "creature")

    return parse


@pytest.mark.parametrize("place", ["title", "text", "nested"])
@pytest.mark.parametrize("status", ["Standard", "Limited", "Restricted", None])
def test_pfs_comes_from_the_icon_wherever_it_is(parse_troll, status, place):
    struct = parse_troll(**{place: _icon(status)})
    assert struct["pfs"]["availability"] == (status or "Not listed")
    assert "alt=" not in str(struct)
    jsonschema.validate(struct["pfs"], get_schema("creature.schema.json")["definitions"]["pfs"])


def test_a_page_is_checked_for_text_in_a_name_bold(parse_troll):
    match = r"Monsters\.aspx\.ID_1\.html: a bold inside a longer bold: 'Rip Trigger It hit'"
    with pytest.raises(AssertionError, match=match):
        parse_troll(text="<b>Rip <b>Trigger</b> It hit</b>")


def test_two_pfs_icons_fail(parse_troll):
    with pytest.raises(AssertionError, match="More than one PFS icon"):
        parse_troll(title=_icon("Standard"), nested=_icon("Limited"))


@pytest.mark.parametrize("status", ["Limited", None])
def test_a_pfs_note_joins_the_icon(parse_troll, status):
    pfs = parse_troll(title=_icon(status), text=_PFS_NOTE)["pfs"]
    assert (pfs["availability"], pfs["note"]) == (status or "Not listed", "Ask first.")


@pytest.mark.parametrize(
    "first",
    [
        "Arcane Wizard Spells Prepared",
        "Primal Spells Known",
        "Divine Innate Spells",
        "Rituals",
        "Occult Witch Hexes",
        "Alchemical Formulas",
        "Witch Hex Cantrips",
    ],
)
def test_each_spell_entry_after_a_br_is_its_own(first):
    # Aliriel (Monsters 1962) has a school entry and rituals after "Spells Prepared"
    text = (
        "DC 36; <b>1st</b> <i>grease</i><br/>"
        "<b>Wizard School Spells</b> DC 36, 3 Focus Points; <b>8th</b> <i>dread aura</i><br/>"
        "<b>Rituals</b> DC 33; <b>6th</b> <i>geas</i><br/>"
        "<b>Witch Hex Cantrips</b> DC 17; <b>1st</b> <i>stoke the heart</i>"
    )
    parts = get_attacks({"sections": [{"name": first, "text": text, "sections": []}]})
    blocks = [process_offensive_action(p, None)["spells"] for p in parts]
    assert [b["name"] for b in blocks] == [
        first,
        "Wizard School Spells",
        "Rituals",
        "Witch Hex Cantrips",
    ]
    assert [[s["name"] for x in b["spell_list"] for s in x["spells"]] for b in blocks] == [
        ["grease"],
        ["dread aura"],
        ["geas"],
        ["stoke the heart"],
    ]
    assert [b.get("focus_points") for b in blocks] == [None, 3, None, None]


def test_a_spell_entry_after_a_br_has_no_subsections_of_the_first():
    text = "DC 36; <b>1st</b> <i>grease</i><br/><b>Rituals</b> DC 33; <b>6th</b> <i>geas</i>"
    section = {"name": "Arcane Innate Spells", "text": text, "sections": [{"name": "Note"}]}
    assert [len(p["sections"]) for p in get_attacks({"sections": [section]})] == [1, 0]


def test_a_blank_br_in_a_spell_run_makes_no_entry():
    text = "DC 36; <b>1st</b> <i>grease</i><br/> <br/><b>Rituals</b> <b>6th</b> <i>geas</i><br/>\n"
    parts = get_attacks({"sections": [{"name": "Innate Spells", "text": text, "sections": []}]})
    assert [p["name"] for p in parts] == ["Innate Spells", "Rituals"]


@pytest.mark.parametrize(
    "rank",
    [
        "2nd",
        "\n(2nd)",
        "Cantrips (1st)",
        "Cantrips 1st",
        "Cantrips",
        "Constant",
        "Hex Cantrips (3rd)",
        "Hex Cantrip",
    ],
)
def test_a_spell_rank_after_a_br_fails(rank):
    text = f"DC 36; <b>1st</b> <i>grease</i><br/><b>{rank}</b> <i>light</i>"
    with pytest.raises(AssertionError, match="A spell rank after a <br>"):
        get_attacks({"sections": [{"name": "Arcane Innate Spells", "text": text, "sections": []}]})


_COLD = "<i>Glacier</i> (Pravan; cold) Save.<br/><b>Success</b> A.<br/><b>Failure</b> B."
_ACID = "<i>Volcano</i> (Usvani; acid) Save.<br/><b>Success</b> C.<br/><b>Failure</b> D."


_TWO_ACTIONS = '<span class="action" title="Two Actions">[two-actions]</span> '


def _linked_trait(name):
    return f'(<a aonid="1" game-obj="Traits">{name}</a>) '


def _breath(text):
    """As get_attacks gets it: the actions and the traits are still in the text."""
    return {"name": "Breath", "text": _TWO_ACTIONS + _linked_trait("monk") + text, "sections": []}


def test_named_options_are_an_ability_each():
    """Arms of Balance's Breath of Energy Technique."""
    parts = get_attacks({"sections": [_breath(f"It breathes.<br/>{_COLD}<br/>{_ACID}")]})
    assert [p["name"] for p in parts] == ["Breath", "Glacier", "Volcano"]
    abilities = [process_offensive_action(p, None)["ability"] for p in parts]
    # an option is used as its ability is: same actions, same traits
    assert [a["action_type"]["name"] for a in abilities] == ["Two Actions"] * 3
    assert [[t["name"] for t in a["traits"]] for a in abilities] == [["monk"]] * 3
    assert abilities[1]["action_type"] is not abilities[2]["action_type"]
    assert abilities[0]["text"] == "It breathes."
    assert "success" not in abilities[0]
    assert abilities[1]["text"].startswith("(Pravan; cold) Save.")
    assert [(a["success"], a["failure"]) for a in abilities[1:]] == [("A.", "B."), ("C.", "D.")]


def test_an_options_own_traits_and_actions_come_with_or_over_the_intros():
    own = _COLD.replace(
        "(Pravan; cold)", '<span title="Reaction">[r]</span> ' + _linked_trait("cold")
    )
    parts = split_named_options(_breath(f"It breathes.<br/>{own}<br/>{_ACID}"))
    glacier, volcano = (process_offensive_action(p, None)["ability"] for p in parts[1:])
    assert glacier["action_type"]["name"] == "Reaction"
    assert [t["name"] for t in glacier["traits"]] == ["monk", "cold"]
    assert volcano["action_type"]["name"] == "Two Actions"
    assert [t["name"] for t in volcano["traits"]] == ["monk"]


def test_options_of_an_ability_with_no_actions_or_traits_get_none():
    acid = _ACID.replace("<i>Volcano</i>", "\n<i> Volcano </i>\n")
    section = {"name": "Breath", "text": f"It breathes.<br/>{_COLD}<br/>{acid}", "sections": []}
    parts = split_named_options(section)
    assert [p["name"] for p in parts] == ["Breath", "Glacier", "Volcano"]
    assert not any(p.keys() & {"action_type", "traits"} for p in parts)


def test_a_lowercase_italic_stays_in_its_options_text():
    cold = _COLD.replace("Save.", "Save.<br/><i>slowed</i> lasts.")
    parts = split_named_options(_breath(f"It breathes.<br/>{cold}<br/>{_ACID}"))
    assert [p["name"] for p in parts] == ["Breath", "Glacier", "Volcano"]
    assert "<i>slowed</i> lasts." in parts[1]["text"]


def test_one_set_of_degrees_is_not_split():
    section = _breath(f"It breathes.<br/>{_COLD}")
    assert split_named_options(section) == [section]


def test_options_without_degrees_of_their_own_stay_one_ability():
    """The umbral dragons' breath weapons name options and print no repeated degree."""
    section = _breath("It breathes.<br/><i>Fire</i> A cone.<br/><i>Shadow</i> A line.")
    assert split_named_options(section) == [section]


@pytest.mark.parametrize(
    "text",
    [
        "Save.<br/><b>Success</b> A.<br/><b>Success</b> B.",
        # an option printed mid-line, as the corpus prints Magma's Gasp
        f"It breathes.<br/>{_COLD} {_ACID}",
        # degrees above the first option
        f"Save.<br/><b>Success</b> E.<br/>{_COLD}",
        # a bold name is a spell's option, not a creature's
        "Save.<br/><b>Din</b> X.<br/><b>Success</b> A.<br/><b>Leaps</b> Y.<br/><b>Success</b> B.",
        # an option with no degrees beside ones that have them
        f"It breathes.<br/><i>Wind</i> It blows.<br/>{_COLD}<br/>{_ACID}",
        # a spell or condition opening a line is not an option
        "Save.<br/><i>fear</i> X.<br/><b>Success</b> A.<br/><i>slowed</i> Y.<br/><b>Success</b> B.",
        # an italic line that would take a degree from the option above it
        f"It breathes.<br/>{_COLD}<br/><i>Ice</i> X.<br/><b>Critical Failure</b> E.<br/>{_ACID}",
        # as many degrees in every option, but not the same ones
        f"It breathes.<br/>{_COLD}<br/>{_ACID.replace('Failure', 'Critical Failure')}",
        # a degree twice in every option
        "It breathes.<br/><i>Ice</i> X.<br/><b>Success</b> A.<br/><b>Success</b> B.",
    ],
)
def test_any_other_repeated_degree_fails(text):
    parts = split_named_options(_breath(text))
    assert len(parts) == 1
    with pytest.raises(AssertionError, match="is printed twice"):
        process_offensive_action(parts[0], None)


def test_options_with_sections_of_their_own_fail():
    section = {**_breath(f"It breathes.<br/>{_COLD}<br/>{_ACID}"), "sections": [{"name": "X"}]}
    with pytest.raises(AssertionError, match="options with sections"):
        split_named_options(section)


def _sections(text, monkeypatch):
    """The three sections of (label, text, link, action) lines creature_stat_block_pass makes."""
    got = []
    monkeypatch.setattr(
        creatures, "process_stat_block", lambda sb, sections, aonid: got.extend(sections)
    )
    sb = {"type": "stat_block", "text": text, "sections": [], "creature_type": {}}
    creatures.creature_stat_block_pass({"sections": [sb], "aonid": 1})
    return got


def _stat_lines(stats, monkeypatch):
    """The lines of the statistics section."""
    return _sections(f"{stats}<hr/><b>AC</b> 20<hr/><b>Speed</b> 25 feet", monkeypatch)[0]


def test_a_paragraph_after_an_ability_stays_with_it_not_the_items(monkeypatch):
    """9v2h: the kami Ward's second paragraph is the Ward's, not the first Items entry."""
    lines = _stat_lines(
        "<b>Str</b> +1<br/><b>Ward</b> A kami is bound.<br/>It can leave.<br/><b>Items</b> dagger",
        monkeypatch,
    )
    assert [(label, text) for label, text, _, _ in lines] == [
        ("Str", "+1"),
        ("Ward", "A kami is bound.<br/>It can leave."),
        ("Items", "dagger"),
    ]


def test_two_paragraphs_after_an_ability_keep_their_break(monkeypatch):
    lines = _stat_lines("<b>Ward</b> One.<br/>Two.<br/>Three.<br/><b>Items</b> dagger", monkeypatch)
    assert lines[0][1] == "One.<br/>Two.<br/>Three."


def test_a_paragraph_keeps_the_ability_link_and_action(monkeypatch):
    lines = _stat_lines(
        '<b><a href="A.aspx?ID=7">Ward</a> <span class="action" title="Reaction">[reaction]</span></b>'
        " One.<br/>Two.<br/><b>Items</b> dagger",
        monkeypatch,
    )
    label, text, link, action = lines[0]
    assert (label, text, link["name"]) == ("Ward", "One.<br/>Two.", "Ward")
    assert action["name"] == "Reaction"


def test_a_paragraph_before_the_section_break_stays_with_its_ability(monkeypatch):
    """The paragraph before the <hr> joins the line above, with its link (was: the link dropped)."""
    label, text, link, _ = _stat_lines(
        '<b><a href="A.aspx?ID=7">Ward</a></b> One.<br/>Two.', monkeypatch
    )[0]
    assert (label, text, link["name"]) == ("Ward", "One.<br/>Two.", "Ward")


def test_a_bold_name_inside_a_link_is_an_ability(monkeypatch):
    """9v2h: <a><b>Light Blindness</b></a> (Morlock Thrall) is an ability, not Items text."""
    lines = _stat_lines(
        '<b>Str</b> +1<br/><a game-obj="MonsterAbilities" aonid="9">\n<b>Light Blindness</b>\n</a><br/><b>Items</b> club',
        monkeypatch,
    )
    assert [(label, text) for label, text, _, _ in lines] == [
        ("Str", "+1"),
        ("Light Blindness", ""),
        ("Items", "club"),
    ]
    assert lines[1][2]["aonid"] == 9


def test_a_link_with_a_bold_and_more_fails(monkeypatch):
    with pytest.raises(AssertionError, match="A link holds a bold and more"):
        _stat_lines(
            '<a href="A.aspx?ID=9"><b>Light</b> Blindness</a><br/><b>Items</b> club', monkeypatch
        )


def test_text_before_the_first_label_stays_for_it(monkeypatch):
    """The thumbnail before Source is read by process_source, so it stays with Source."""
    lines = _stat_lines(
        '<a href="x.png"><img src="x.png"/></a><b>Source</b> Book<br/><b>Str</b> +1', monkeypatch
    )
    assert lines[0][:2] == ("Source", '<a href="x.png"><img src="x.png"/></a> Book')


@pytest.mark.parametrize(
    "stats",
    [
        # 9v2h: a stray <br> in mid-sentence (Hero Hunter, Tyrafdir before PFSRD2-Web #162)
        "<b>Nimble Dodge</b> It gains a +2 circumstance<br/>bonus to AC.<br/><b>Items</b> club",
        # a lost label after the attributes (Peerless Healer): the value is no sentence
        "<b>Cha</b> +5<br/>Doctor's Hand It gets a failure instead.<br/><b>Items</b> club",
        # a period earlier in the line is not the end of it
        "<b>Ward</b> It gains a bonus. It can also<br/>move.<br/><b>Items</b> club",
    ],
)
def test_a_paragraph_after_an_unfinished_sentence_fails(stats, monkeypatch):
    with pytest.raises(AssertionError, match="continuation after unfinished sentence"):
        _stat_lines(stats, monkeypatch)


@pytest.mark.parametrize(
    "first",
    [
        "Choose one: <ul><li>Tremorsense</li><li>Darkvision</li></ul>",  # The Shadow Prince
        'It carries a <a href="E.aspx?ID=1"><i>wand</i></a>.',
        'It says "Stop."',
        'It carries a <a href="E.aspx?ID=1"><i>wand.</i></a>',
        "It can choose:",
        "It roars!",
        "Who goes there?",
        "It gains a bonus;",  # a finished entry, not a mid-line separator (#454 round 1)
        "It says 'Stop.'",
        "It says “Stop.”",
        "It says ‘Stop.’",
        "Choose one: <ol><li>Tremorsense</li><li>Darkvision</li></ol>",
        "Choose one: <li>Tremorsense</li><li>Darkvision</li>",  # items with no list
        "It carries a <i>wand.</i>",
        "It carries a <u>wand.</u>",
        "It carries a <span>wand.</span>",
        "It carries a <sup>wand.</sup>",
        "It carries a <sub>wand.</sub>",
        "It carries a <strong>wand.</strong>",
        "It carries a <em>wand.</em>",
    ],
)
def test_a_paragraph_after_a_finished_sentence_or_list_joins(first, monkeypatch):
    lines = _stat_lines(f"<b>Ward</b> {first}<br/>Two.<br/><b>Items</b> club", monkeypatch)
    assert lines[0][1] == f"{first}<br/>Two."


def test_a_newline_between_a_br_and_the_next_label_is_no_paragraph(monkeypatch):
    lines = _stat_lines("<b>Cha</b> +5<br/>\n<b>Items</b> club", monkeypatch)
    assert [(label, text) for label, text, _, _ in lines] == [("Cha", "+5"), ("Items", "club")]


def test_a_paragraph_right_before_a_label_joins_the_line_above(monkeypatch):
    lines = _stat_lines("<b>Ward</b> One.<br/>Two.<b>Items</b> club", monkeypatch)
    assert [(label, text) for label, text, _, _ in lines] == [
        ("Ward", "One.<br/>Two."),
        ("Items", "club"),
    ]


def test_a_paragraph_at_the_end_of_the_block_joins_the_line_above(monkeypatch):
    sections = _sections(
        "<b>Str</b> +1<hr/><b>AC</b> 20<hr/><b>Speed</b> 25 feet<br/><b>Ward</b> One.<br/>Two.",
        monkeypatch,
    )
    assert sections[2][-1][:2] == ("Ward", "One.<br/>Two.")


def test_a_paragraph_under_a_name_only_ability_becomes_its_text(monkeypatch):
    lines = _stat_lines("<b>Ward</b><br/>It is bound.<br/><b>Items</b> club", monkeypatch)
    assert lines[0][:2] == ("Ward", "It is bound.")


def test_text_before_the_first_label_of_a_section_fails(monkeypatch):
    """9v2h: it would join the next label (here AC) instead."""
    with pytest.raises(AssertionError, match="text before the first label"):
        _sections(
            "<b>Str</b> +1<hr/>It can climb.<br/><b>AC</b> 20<hr/><b>Speed</b> 25 feet", monkeypatch
        )
