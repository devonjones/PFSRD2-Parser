"""Tests for the unified ability parser in universal/ability.py."""

import pytest
from bs4 import BeautifulSoup

import pfsrd2.creatures as creatures
from pfsrd2.action import extract_action_type
from pfsrd2.change_extraction import collect_ability_nodes
from pfsrd2.corpus_markdown import join_wrapped
from pfsrd2.enrichment.overrides import load_overrides
from tests.test_dryrun_enrichment_read_only import (  # noqa: F401 (store is a fixture)
    _SITE,
    _options,
    needs_site,
    store,
)
from universal.ability import (
    parse_abilities_from_nodes,
    parse_ability_from_html,
)
from universal.universal import walk


def _make_nodes(html):
    """Parse HTML and return child nodes."""
    bs = BeautifulSoup(html, "html.parser")
    return list(bs.children)


class TestParseAbilitiesFromNodes:
    def test_simple_ability(self):
        nodes = _make_nodes("<b>Grab</b> The creature grabs.")
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert abilities[0]["name"] == "Grab"
        assert "text" in abilities[0]

    def test_multiple_abilities(self):
        nodes = _make_nodes("<b>Grab</b> The creature grabs.<br/><b>Push</b> It pushes.")
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 2
        assert abilities[0]["name"] == "Grab"
        assert abilities[1]["name"] == "Push"

    def test_linked_ability(self):
        nodes = _make_nodes('<a href="/Abilities.aspx?ID=1"><b>Grab</b></a> The creature grabs.')
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert abilities[0]["name"] == "Grab"
        assert "link" in abilities[0]

    def test_action_type_from_span(self):
        nodes = _make_nodes(
            '<b>Swift Leap</b> <span class="action" title="Single Action">'
            "[one-action]</span> The ghoul jumps."
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert abilities[0]["action_type"]["name"] == "One Action"

    def test_parenthesized_traits(self):
        nodes = _make_nodes(
            '<b>Paralysis</b> (<a style="text-decoration:underline" href="Traits.aspx?ID=93" '
            'game-obj="Traits" aonid="93">incapacitation</a>, '
            '<a style="text-decoration:underline" href="Traits.aspx?ID=120" '
            'game-obj="Traits" aonid="120">occult</a>, '
            '<a style="text-decoration:underline" href="Traits.aspx?ID=117" '
            'game-obj="Traits" aonid="117">necromancy</a>) Any creature hit.'
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert len(abilities[0]["traits"]) == 3
        trait_names = {t["name"] for t in abilities[0]["traits"]}
        assert "incapacitation" in trait_names
        assert "occult" in trait_names

    def test_addon_merging(self):
        # Trait links must use real <a game-obj="Traits"> elements, not bare text
        # like "(manipulate)". The parser uses strategic fragility to assert that
        # parenthesized text at the start of an ability has proper trait links.
        # Bare trait text triggers an assertion — the fix is in the HTML, not the parser.
        nodes = _make_nodes(
            "<b>Consume Flesh</b> "
            '<span class="action" title="Single Action">[one-action]</span> '
            '(<a href="Traits.aspx?ID=104" game-obj="Traits" aonid="104">manipulate</a>) '
            "<b>Requirements</b> Adjacent to corpse. "
            "<b>Effect</b> Devours chunk."
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert abilities[0]["name"] == "Consume Flesh"
        assert "requirement" in abilities[0]
        assert "effect" in abilities[0]
        assert abilities[0]["action_type"]["name"] == "One Action"
        assert len(abilities[0]["traits"]) == 1
        assert abilities[0]["traits"][0]["name"] == "manipulate"

    def test_affliction_detection(self):
        # Trait links must be real <a game-obj="Traits"> — see test_addon_merging comment.
        nodes = _make_nodes(
            '<b>Ghoul Fever</b> (<a href="Traits.aspx?ID=46" game-obj="Traits" aonid="46">disease</a>) '
            "<b>Saving Throw</b> DC 26 Fortitude; "
            "<b>Stage 1</b> carrier (1 day); "
            "<b>Stage 2</b> 3d8 negative damage (1 day); "
            "<b>Stage 3</b> dead"
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert abilities[0]["name"] == "Ghoul Fever"
        assert abilities[0]["ability_type"] == "affliction"
        assert "saving_throw" in abilities[0]
        assert len(abilities[0]["stages"]) == 3
        assert abilities[0]["stages"][0]["name"] == "Stage 1"

    def test_mixed_abilities_and_affliction(self):
        nodes = _make_nodes(
            "<b>Darkvision</b><br/>"
            "<b>Negative Healing</b><br/>"
            '<b>Ghoul Fever</b> (<a href="Traits.aspx?ID=46" game-obj="Traits" aonid="46">disease</a>) '
            "<b>Saving Throw</b> Fortitude; "
            "<b>Stage 1</b> carrier; "
            "<b>Stage 2</b> damage<br/>"
            '<b>Paralysis</b> (<a href="Traits.aspx?ID=93" game-obj="Traits" aonid="93">incapacitation</a>) Text.'
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 4
        assert abilities[0]["name"] == "Darkvision"
        assert abilities[2]["name"] == "Ghoul Fever"
        assert abilities[2]["ability_type"] == "affliction"
        assert abilities[3]["name"] == "Paralysis"
        assert abilities[3].get("ability_type") != "affliction"

    def test_saving_throw_as_array(self):
        """Saving Throw addon should produce array of save_dc objects."""
        nodes = _make_nodes(
            '<b>Ghoul Fever</b> (<a href="Traits.aspx?ID=46" game-obj="Traits" aonid="46">disease</a>) '
            "<b>Saving Throw</b> DC 26 Fortitude; "
            "<b>Stage 1</b> carrier (1 day)"
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        st = abilities[0]["saving_throw"]
        assert isinstance(st, list)
        assert len(st) == 1
        assert st[0]["subtype"] == "save_dc"
        assert st[0]["dc"] == 26
        assert st[0]["save_type"] == "Fort"

    def test_saving_throw_without_dc(self):
        """Freeform saving throw text should still produce array."""
        nodes = _make_nodes(
            "<b>Curse</b> " "<b>Saving Throw</b> Fortitude; " "<b>Stage 1</b> doomed 1"
        )
        abilities = parse_abilities_from_nodes(nodes)
        st = abilities[0]["saving_throw"]
        assert isinstance(st, list)
        assert st[0]["save_type"] == "Fort"
        assert "dc" not in st[0]

    def test_no_abilities(self):
        nodes = _make_nodes("just some text")
        result = parse_abilities_from_nodes(nodes)
        assert result is None

    def test_post_process_hook(self):
        processed = []

        def hook(ability):
            processed.append(ability["name"])

        nodes = _make_nodes("<b>Grab</b> text")
        parse_abilities_from_nodes(nodes, fxn_post_process=hook)
        assert processed == ["Grab"]


class TestRandomTableRows:
    """A random-table row's roll moves out of its name into roll (2lpx)."""

    def test_a_named_row_keeps_the_name_after_the_roll(self):
        # Dragonstorm (Hazards 88)
        nodes = _make_nodes(
            "<b>1–2: Acid Rain</b> A torrent of acid drenches creatures.<br/>"
            "<b>3–4: Freezing Wind</b> A barrage of freezing wind."
        )
        rows = parse_abilities_from_nodes(nodes)
        assert [(a["roll"], a["name"]) for a in rows] == [
            ("1–2", "Acid Rain"),
            ("3–4", "Freezing Wind"),
        ]

    def test_a_spell_row_is_named_for_its_spell(self):
        # Wheel of Misery (Hazards 496)
        nodes = _make_nodes(
            '<b>3</b> <a game-obj="Spells" aonid="1586"><i>lightning bolt</i></a> (100-foot line)'
        )
        (row,) = parse_abilities_from_nodes(nodes)
        assert (row["roll"], row["name"]) == ("3", "lightning bolt")
        assert row["links"][0]["name"] == "lightning bolt"

    def test_a_single_roll_and_colon_name_the_row(self):
        nodes = _make_nodes("<b>3: Acid Rain</b> A torrent of acid drenches creatures.")
        (row,) = parse_abilities_from_nodes(nodes)
        assert (row["roll"], row["name"]) == ("3", "Acid Rain")

    def test_a_named_row_led_by_a_spell_keeps_its_printed_name(self):
        nodes = _make_nodes(
            '<b>1–2: Drowsy Mist</b> <a game-obj="Spells" aonid="1"><i>sleep</i></a> fills the room.'
        )
        (row,) = parse_abilities_from_nodes(nodes)
        assert (row["roll"], row["name"]) == ("1–2", "Drowsy Mist")

    def test_a_row_with_no_name_keeps_its_printed_roll(self):
        # Rakkatak (Monsters 2690)
        nodes = _make_nodes("<b>1.</b> Trapped noxious gas rushes out.")
        (row,) = parse_abilities_from_nodes(nodes)
        assert (row["roll"], row["name"]) == ("1", "1.")

    def test_a_single_ability_from_html_takes_its_roll_too(self):
        # Clockwork Serpent (Monsters 3362) reaches parse_ability_from_html.
        row = parse_ability_from_html("1–2 Cobra Mode", "The serpent can use Intimidating Hood.")
        assert (row["roll"], row["name"]) == ("1–2", "Cobra Mode")

    def test_a_row_with_two_spells_keeps_its_roll_as_name(self):
        nodes = _make_nodes(
            '<b>3</b> <a game-obj="Spells" aonid="1"><i>sleep</i></a> or '
            '<a game-obj="Spells" aonid="2"><i>paralyze</i></a>'
        )
        (row,) = parse_abilities_from_nodes(nodes)
        assert (row["roll"], row["name"]) == ("3", "3")

    def test_a_row_led_by_a_non_spell_link_keeps_its_roll_as_name(self):
        nodes = _make_nodes('<b>3</b> <a game-obj="Actions" aonid="69"><i>stride</i></a>')
        (row,) = parse_abilities_from_nodes(nodes)
        assert (row["roll"], row["name"]) == ("3", "3")

    @pytest.mark.parametrize(
        "name",
        [
            "1st Level or Higher:",
            "Grab",
            "10-Foot Reach",
            "2 Actions",
            "500 Toads",
            "1–2 acid rain",
            "1–2: acid rain",
            "1-2 Cobra Mode",
            "1–2:",
        ],
    )
    def test_a_name_that_only_starts_with_a_number_has_no_roll(self, name):
        row = parse_ability_from_html(name, "Text.")
        assert "roll" not in row and row["name"] == name


class TestParseAbilityFromHtml:
    def test_basic_ability(self):
        ability = parse_ability_from_html("Grab", "The creature grabs.")
        assert ability["name"] == "Grab"
        assert ability["text"] == "The creature grabs."

    def test_pre_extracted_action_type(self):
        action = {"type": "stat_block_section", "subtype": "action_type", "name": "One Action"}
        ability = parse_ability_from_html("Push", "It pushes.", action_type=action)
        assert ability["action_type"]["name"] == "One Action"

    def test_action_type_from_span(self):
        html = '<span class="action" title="Reaction">[reaction]</span> When hit.'
        ability = parse_ability_from_html("Shield Block", html)
        assert ability["action_type"]["name"] == "Reaction"

    def test_a_pre_supplied_action_type_is_kept_over_a_glyph_after_the_traits(self):
        # nmx1b: the glyph pass after the traits doesn't override a given action_type
        action = {"type": "stat_block_section", "subtype": "action_type", "name": "One Action"}
        html = (
            '(<a href="Traits.aspx?ID=110" game-obj="Traits" aonid="110">move</a>) '
            '<span class="action" title="Reaction">[reaction]</span> It moves.'
        )
        ability = parse_ability_from_html("Step", html, action_type=action)
        assert ability["action_type"]["name"] == "One Action"

    def test_action_glyph_printed_after_the_traits(self):
        # nmx1b: "**Follow Trespasser** (move) [reaction]" (PZOPFS0106)
        html = (
            '(<a href="Traits.aspx?ID=110" game-obj="Traits" aonid="110">move</a>) '
            '<span class="action" title="Reaction">[reaction]</span> <b>Trigger</b> A creature moves.'
        )
        ability = parse_ability_from_html("Follow Trespasser", html)
        assert ability["action_type"]["name"] == "Reaction"
        assert [t["name"] for t in ability["traits"]] == ["move"]
        assert "span" not in ability.get("text", "")

    def test_parenthesized_traits(self):
        html = (
            '(<a href="Traits.aspx?ID=46" game-obj="Traits" aonid="46">disease</a>, '
            '<a href="Traits.aspx?ID=126" game-obj="Traits" aonid="126">poison</a>) '
            "DC 20 Fort."
        )
        ability = parse_ability_from_html("Poison", html)
        assert len(ability["traits"]) == 2

    def test_bold_fields(self):
        html = "<b>Trigger</b> An enemy moves. <b>Effect</b> Strike."
        ability = parse_ability_from_html("Attack of Opportunity", html)
        assert ability["trigger"] == "An enemy moves."
        assert ability["effect"] == "Strike."

    def test_result_blocks(self):
        html = (
            "Make a check. "
            "<b>Critical Success</b> Great effect. "
            "<b>Success</b> Good effect. "
            "<b>Failure</b> Bad effect. "
            "<b>Critical Failure</b> Terrible effect."
        )
        ability = parse_ability_from_html("Recall Knowledge", html)
        assert "critical_success" in ability
        assert "success" in ability
        assert "failure" in ability
        assert "critical_failure" in ability

    def test_affliction(self):
        # Trait links must be real <a game-obj="Traits"> — see TestParseAbilitiesFromNodes
        # test_addon_merging comment for why bare "(disease)" would fail.
        html = (
            '(<a href="Traits.aspx?ID=46" game-obj="Traits" aonid="46">disease</a>) '
            "<b>Saving Throw</b> DC 26 Fortitude; "
            "<b>Stage 1</b> carrier (1 day); "
            "<b>Stage 2</b> damage (1 day)"
        )
        ability = parse_ability_from_html("Brain Rot", html)
        assert ability["ability_type"] == "affliction"
        assert "saving_throw" in ability
        assert len(ability["stages"]) == 2

    def test_custom_addon_labels(self):
        html = "<b>Access</b> Member of guild."
        # Default labels include Access
        ability = parse_ability_from_html("Guild Entry", html)
        assert ability.get("access") == "Member of guild."

        # Custom labels without Access
        ability2 = parse_ability_from_html("Guild Entry", html, addon_labels={"Trigger"})
        assert "access" not in ability2

    def test_link_extraction(self):
        html = 'Deals <a href="/Traits.aspx?ID=1">fire</a> damage.'
        ability = parse_ability_from_html("Burn", html)
        assert "links" in ability

    def test_post_process_hook(self):
        def hook(ability):
            ability["custom_field"] = True

        ability = parse_ability_from_html("Test", "text", fxn_post_process=hook)
        assert ability["custom_field"] is True


class TestBoldWrappedLinkPattern:
    """Tests for <b><a>Name</a></b> pattern (link inside bold)."""

    def test_bold_wrapping_link(self):
        """<b><a href="MonsterAbilities.aspx?ID=12">Darkvision</a></b> should extract the link."""
        nodes = _make_nodes(
            '<b><a style="text-decoration:underline" href="MonsterAbilities.aspx?ID=12" '
            'game-obj="MonsterAbilities" aonid="12">Darkvision</a></b>'
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert abilities[0]["name"] == "Darkvision"
        assert abilities[0]["link"]["game-obj"] == "MonsterAbilities"

    def test_bold_wrapping_link_triggers_uma(self):
        """<b><a> to MonsterAbilities should trigger UMA skeleton detection."""
        nodes = _make_nodes(
            '<b><a href="MonsterAbilities.aspx?ID=42" '
            'game-obj="MonsterAbilities" aonid="42">Negative Healing</a></b>'
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert "universal_monster_ability" in abilities[0]
        assert abilities[0]["universal_monster_ability"]["game-obj"] == "MonsterAbilities"

    def test_multiple_bold_wrapped_links(self):
        """Multiple <b><a>Name</a></b> abilities separated by <br>."""
        nodes = _make_nodes(
            '<b><a href="MonsterAbilities.aspx?ID=12" game-obj="MonsterAbilities" '
            'aonid="12">Darkvision</a></b><br/>'
            '<b><a href="MonsterAbilities.aspx?ID=42" game-obj="MonsterAbilities" '
            'aonid="42">Negative Healing</a></b>'
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 2
        assert abilities[0]["link"]["game-obj"] == "MonsterAbilities"
        assert abilities[1]["link"]["game-obj"] == "MonsterAbilities"


class TestTraitExtractionCleanup:
    """Tests for text cleanup after trait extraction."""

    def test_semicolon_after_traits_removed(self):
        """Leading semicolon after trait extraction should be cleaned."""
        nodes = _make_nodes(
            '<b>Drain Life</b> (<a href="Traits.aspx?ID=48" '
            'game-obj="Traits" aonid="48">divine</a>, '
            '<a href="Traits.aspx?ID=117" game-obj="Traits" '
            'aonid="117">necromancy</a>); When the creature damages a target.'
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert abilities[0]["text"].startswith("When")
        assert not abilities[0]["text"].startswith(";")

    def test_non_trait_parentheses_preserved(self):
        """Parenthesized text that isn't a trait should be preserved in text."""
        nodes = _make_nodes("<b>Mythic Weakness</b> (Frailty) A mythic ambusher relies on stealth.")
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert "(Frailty)" in abilities[0]["text"]


class TestAuraParsing:
    """Tests for aura stat extraction from ability text."""

    def test_aura_range_extracted(self):
        """Aura with range should extract structured range object."""
        nodes = _make_nodes(
            '<b>Stench</b> (<a href="Traits.aspx?ID=206" game-obj="Traits" '
            'aonid="206">aura</a>, <a href="Traits.aspx?ID=246" game-obj="Traits" '
            'aonid="246">olfactory</a>) 30 feet. A creature entering the area.'
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert len(abilities) == 1
        assert "range" in abilities[0]
        assert abilities[0]["range"]["range"] == 30
        assert abilities[0]["range"]["unit"] == "feet"
        # Stats sentence removed from text
        assert abilities[0]["text"] == "A creature entering the area."

    def test_aura_range_and_dc(self):
        """Aura with range and DC should extract both."""
        nodes = _make_nodes(
            '<b>Frightful Presence</b> (<a href="Traits.aspx?ID=206" game-obj="Traits" '
            'aonid="206">aura</a>) 30 feet, DC 22 Will. Creatures in the area.'
        )
        abilities = parse_abilities_from_nodes(nodes)
        ab = abilities[0]
        assert ab["range"]["range"] == 30
        assert len(ab["saving_throw"]) == 1
        assert ab["saving_throw"][0]["dc"] == 22
        assert ab["text"] == "Creatures in the area."

    def test_aura_with_damage(self):
        """Aura with damage should extract structured damage."""
        nodes = _make_nodes(
            '<b>Heat</b> (<a href="Traits.aspx?ID=206" game-obj="Traits" '
            'aonid="206">aura</a>) 10 feet, 2d6 fire damage. Burns nearby.'
        )
        abilities = parse_abilities_from_nodes(nodes)
        ab = abilities[0]
        assert ab["range"]["range"] == 10
        assert "damage" in ab
        assert ab["text"] == "Burns nearby."

    def test_non_aura_trait_no_extraction(self):
        """Abilities without aura trait should not trigger aura parsing."""
        nodes = _make_nodes(
            '<b>Fire Shield</b> (<a href="Traits.aspx?ID=48" game-obj="Traits" '
            'aonid="48">divine</a>) 30 feet. A wall of flame.'
        )
        abilities = parse_abilities_from_nodes(nodes)
        # No range extracted because no aura trait
        assert "range" not in abilities[0]

    def test_aura_no_stats_in_text(self):
        """Aura without stats in first sentence should not extract."""
        nodes = _make_nodes(
            '<b>Calm Emotions</b> (<a href="Traits.aspx?ID=206" game-obj="Traits" '
            'aonid="206">aura</a>) Allies nearby feel at peace.'
        )
        abilities = parse_abilities_from_nodes(nodes)
        assert "range" not in abilities[0]
        assert "Allies nearby feel at peace" in abilities[0]["text"]


class TestValuedTraits:
    """Tests for valued trait splitting (e.g., 'Additive 1' → name + value)."""

    def test_valued_trait_split(self):
        """'Additive 1' should split into name='Additive', value='1'."""
        ability = parse_ability_from_html(
            "Test",
            '<span class="trait"><a href="Traits.aspx?ID=1" game-obj="Traits">'
            "Additive 1</a></span> Some text.",
        )
        assert len(ability["traits"]) == 1
        assert ability["traits"][0]["name"] == "Additive"
        assert ability["traits"][0]["value"] == "1"

    def test_non_valued_trait_preserved(self):
        """Regular traits like 'Move' should not be split."""
        ability = parse_ability_from_html(
            "Test",
            '<span class="trait"><a href="Traits.aspx?ID=114" game-obj="Traits">'
            "Move</a></span> Some text.",
        )
        assert ability["traits"][0]["name"] == "Move"
        assert "value" not in ability["traits"][0]

    def test_multi_digit_value(self):
        """'Additive 12' should capture multi-digit values."""
        ability = parse_ability_from_html(
            "Test",
            '<span class="trait"><a href="Traits.aspx?ID=1" game-obj="Traits">'
            "Additive 12</a></span> Some text.",
        )
        assert ability["traits"][0]["name"] == "Additive"
        assert ability["traits"][0]["value"] == "12"


class TestActionTypeFix:
    """Tests for extract_action_type handling of spans without title."""

    def test_span_without_title_skipped(self):
        """Spans without title attribute should not crash extract_action_type."""

        # A trait span has class="trait" but no title
        html = '<span class="trait"><a>Move</a></span> Some text.'
        text, action = extract_action_type(html)
        assert action is None

    def test_action_span_with_title_extracted(self):
        """Normal action spans with title should still work."""

        html = '<span class="action" title="Single Action">[one-action]</span> Some text.'
        text, action = extract_action_type(html)
        assert action is not None
        assert action["name"] == "One Action"


class TestCollectAbilityNodes:
    """Tests for the shared collect_ability_nodes utility."""

    def test_collects_from_first_bold(self):

        bs = BeautifulSoup(
            "Intro text <b>Ability</b> description <b>Another</b> more",
            "html.parser",
        )
        nodes = collect_ability_nodes(bs)
        assert nodes is not None
        text = "".join(str(n) for n in nodes)
        assert "Ability" in text
        assert "Another" in text
        # Intro text should NOT be in collected nodes
        assert "Intro text" not in text

    def test_skips_bold_in_table(self):

        bs = BeautifulSoup(
            "<table><tr><td><b>Table Bold</b></td></tr></table>" "<b>Real Ability</b> text",
            "html.parser",
        )
        nodes = collect_ability_nodes(bs)
        assert nodes is not None
        text = "".join(str(n) for n in nodes)
        assert "Real Ability" in text
        assert "Table Bold" not in text

    def test_returns_none_without_bold(self):

        bs = BeautifulSoup("Just some text without bold.", "html.parser")
        nodes = collect_ability_nodes(bs)
        assert nodes is None

    def test_bold_inside_link(self):
        """<a><b>Name</b></a> should start from the <a>, not the <b>."""

        bs = BeautifulSoup(
            'Intro <a href="test"><b>Linked</b></a> description',
            "html.parser",
        )
        nodes = collect_ability_nodes(bs)
        assert nodes is not None
        text = "".join(str(n) for n in nodes)
        assert "Linked" in text
        assert "<a" in text  # The <a> tag should be included


class TestOptionListAddons:
    """PFSRD2-Parser-dqhe: an <li> option's addons are its own, not the parent's."""

    _MUTATIONS = (
        "A greater barghest has one mutation. <ul>"
        "<li><b>Wings</b> It gains a fly Speed of 25 feet.</li>"
        '<li><b>Vestigial Arm Strike</b> <span class="action" title="Free Action">'
        "[free-action]</span> <b>Frequency</b> once per round; <b>Trigger</b> "
        "The barghest completes a Strike. <b>Effect</b> The barghest makes a claw "
        "Strike.</li></ul>"
    )

    def test_option_addons_stay_with_the_option(self):
        ability = parse_ability_from_html("Mutations", self._MUTATIONS, "offensive")
        for key in ("frequency", "trigger", "effect"):
            assert key not in ability
        assert "<b>Trigger</b> The barghest completes a Strike." in ability["text"]

    def test_option_damage_stays_with_the_option(self):
        # Quasit Change Shape (ID_97): each form's Damage used to be stripped
        # from its option, and only the last one survived on the parent.
        html = (
            "Forms: <ul><li><b>Bat</b> <b>Melee</b> fangs +7, <b>Damage</b> 1d4-1 piercing</li>"
            "<li><b>Wolf</b> <b>Melee</b> jaws +7, <b>Damage</b> 1d10-1 piercing</li></ul>"
        )
        ability = parse_ability_from_html("Change Shape", html, "offensive")
        assert "<b>Damage</b> 1d4-1 piercing" in ability["text"]
        assert "<b>Damage</b> 1d10-1 piercing" in ability["text"]

    def test_parent_addons_are_still_extracted(self):
        html = "<b>Trigger</b> A foe moves. <b>Effect</b> Choose one: <ul><li>Bite.</li></ul>"
        ability = parse_ability_from_html("Pick", html, "reactive")
        assert ability["trigger"] == "A foe moves."
        assert ability["effect"].startswith("Choose one:")


@needs_site
@pytest.mark.usefixtures("store")
def test_greater_barghest_mutations_override_matches_the_parse(monkeypatch):
    """The 'no frequency' override only applies while its text matches the parse."""
    texts = []

    def spy(struct):
        walk(
            struct,
            lambda o: isinstance(o, dict) and o.get("name") == "Mutations" and "text" in o,
            lambda o, _p: texts.append(o["text"]),
        )

    monkeypatch.setattr(creatures, "ability_enrichment_pass", spy)
    creatures.parse_creature(str(_SITE / "Monsters" / "Monsters.aspx.ID_43.html"), _options(True))
    (override,) = [
        f
        for f in load_overrides("ability_overrides.json", key="fields")
        if f["name"] == "Mutations"
    ]
    assert override["enriched"] == {"frequency": None}
    assert texts == [override["text"]]


class TestDamageLabelDc:
    """Pagulin's Constrict prints "Damage 1d10+6 piercing, DC 25" (j7n7)."""

    @staticmethod
    def _assert_constrict(ability):
        (damage,) = ability["damage"]
        assert (damage["formula"], damage["damage_type"]) == ("1d10+6", "piercing")
        assert "notes" not in damage
        assert ability["saving_throw"][0]["dc"] == 25
        assert ability["ability_type"] != "affliction"
        assert "damage_dc" not in ability

    def test_bold_field_path(self):
        ability = parse_ability_from_html("Constrict", "<b>Damage</b> 1d10+6 piercing, DC 25")
        self._assert_constrict(ability)

    def test_addon_path(self):
        nodes = _make_nodes("<b>Constrict</b> <b>Damage</b> 1d10+6 piercing, DC 25")
        (ability,) = parse_abilities_from_nodes(nodes)
        self._assert_constrict(ability)

    def test_damage_without_a_dc_has_no_save(self):
        ability = parse_ability_from_html("Rend", "<b>Damage</b> 2d6 slashing")
        assert "saving_throw" not in ability

    @pytest.mark.parametrize("value", ["1d10+6 piercing (DC 25)", "1d10+6 piercing, DC 25 basic"])
    def test_a_dc_it_cannot_place_fails(self, value):
        with pytest.raises(AssertionError, match="cannot place"):
            parse_ability_from_html("Constrict", f"<b>Damage</b> {value}")

    def test_a_damage_dc_beside_a_saving_throw_fails(self):
        html = "<b>Damage</b> 1d10+6 piercing, DC 25 <b>Saving Throw</b> DC 20 Reflex"
        with pytest.raises(AssertionError):
            parse_ability_from_html("Constrict", html)


class TestRuleAfterTheSave:
    """The Wererat's curse prints its full-moon rule after the save (e52z)."""

    RULE = "On each full moon, the cursed creature must succeed at another Fortitude save."

    @staticmethod
    def _both_paths(fields):
        (from_nodes,) = parse_abilities_from_nodes(_make_nodes(f"<b>Curse</b> {fields}"))
        return parse_ability_from_html("Curse", fields), from_nodes

    @pytest.mark.parametrize(
        "save, save_type",
        [
            ("DC 18 Fortitude save", "Fort"),
            ("DC 18 Fortitude", "Fort"),
            ("DC 18 Reflex", "Ref"),
            ("DC 18 Will save", "Will"),
        ],
    )
    @pytest.mark.parametrize("stop", [".", ";"])
    def test_the_rule_goes_to_effect(self, save, save_type, stop):
        for ability in self._both_paths(f"<b>Saving Throw</b> {save}{stop} {self.RULE}"):
            (parsed,) = ability["saving_throw"]
            assert (parsed["dc"], parsed["save_type"], parsed["text"]) == (18, save_type, save)
            assert ability["effect"] == self.RULE

    def test_a_rule_may_hold_a_newline(self):
        # AoN breaks the line inside its tags
        rule = "On each full\nmoon, roll."
        for ability in self._both_paths(f"<b>Saving Throw</b> DC 18 Will. {rule}"):
            assert ability["effect"] == rule

    @pytest.mark.parametrize("label", ["Maximum Duration 6 rounds", "Onset 1 day", "Stage 1 dead"])
    def test_a_label_left_in_the_rule_fails(self, label):
        html = f"<b>Saving Throw</b> DC 18 Fortitude; {label}"
        with pytest.raises(AssertionError, match="not extracted"):
            parse_ability_from_html("Venom", html)

    @pytest.mark.parametrize("tail", ["", " <br/>", "<br/><br/>"])
    def test_a_bare_full_stop_leaves_no_effect(self, tail):
        for ability in self._both_paths(f"<b>Saving Throw</b> DC 16 Fortitude.{tail}"):
            (parsed,) = ability["saving_throw"]
            assert (parsed["dc"], parsed["text"]) == (16, "DC 16 Fortitude")
            assert "effect" not in ability

    @pytest.mark.parametrize("swap", [False, True])
    def test_a_rule_beside_a_printed_effect_fails(self, swap):
        fields = [f"<b>Saving Throw</b> DC 18 Fortitude. {self.RULE} ", "<b>Effect</b> Other. "]
        html = "".join(reversed(fields) if swap else fields)
        with pytest.raises(AssertionError, match="twice"):
            parse_ability_from_html("Curse", html)
        with pytest.raises(AssertionError, match="twice"):
            parse_abilities_from_nodes(_make_nodes(f"<b>Curse</b> {html}"))

    def test_a_repeated_saving_throw_fails(self):
        html = "<b>Curse</b> <b>Saving Throw</b> DC 18 Will <b>Saving Throw</b> DC 19 Will"
        with pytest.raises(AssertionError, match="twice"):
            parse_abilities_from_nodes(_make_nodes(html))

    def test_a_formula_dc_stays_text(self):
        text = f"Fortitude DC is the moderate spell DC for the new level. {self.RULE}"
        for ability in self._both_paths(f"<b>Saving Throw</b> {text}"):
            (parsed,) = ability["saving_throw"]
            assert parsed["text"] == text
            assert "dc" not in parsed
            assert "effect" not in ability

    @pytest.mark.parametrize("text", ["DC 18 Fortitude, or else", "DC 18 Fortitude. or else"])
    def test_a_number_that_does_not_parse_fails(self, text):
        with pytest.raises(AssertionError, match="Broken DC"):
            parse_ability_from_html("Curse", f"<b>Saving Throw</b> {text}")
        with pytest.raises(AssertionError, match="Broken DC"):
            parse_abilities_from_nodes(_make_nodes(f"<b>Curse</b> <b>Saving Throw</b> {text}"))


class TestSaveByReference:
    """Monster Core's Ofalth prints its disease as the larval ofalth's (e52z)."""

    @pytest.mark.parametrize("stop", [".", ""])
    def test_ofalths_wrapped_line(self, stop):
        (line,) = join_wrapped(
            ["**Wretched Weeps** (disease) **Saving Throw** As larval", f"ofalth, but DC 26{stop}"]
        )
        value = line.partition("**Saving Throw** ")[2]
        trait = '<a href="Traits.aspx?ID=46" game-obj="Traits" aonid="46">disease</a>'
        fields = f"({trait}) <b>Saving Throw</b> {value}"
        (from_nodes,) = parse_abilities_from_nodes(_make_nodes(f"<b>Wretched Weeps</b> {fields}"))
        for ability in (parse_ability_from_html("Wretched Weeps", fields), from_nodes):
            (save,) = ability["saving_throw"]
            assert (save["dc"], save["text"]) == (26, "DC 26")
            assert "save_type" not in save
            assert ability["text"] == "As larval ofalth"
            assert "effect" not in ability

    def test_a_reference_beside_printed_text_fails(self):
        fields = "It bleeds. <b>Saving Throw</b> As larval ofalth, but DC 26."
        with pytest.raises(AssertionError, match="twice"):
            parse_ability_from_html("Weeps", fields)
        with pytest.raises(AssertionError, match="twice"):
            parse_abilities_from_nodes(_make_nodes(f"<b>Weeps</b> {fields}"))

    @pytest.mark.parametrize(
        "value",
        [
            "Like larval ofalth, but DC 26.",
            "As larval ofalth, but DC 26 Fortitude.",
            "As larval ofalth, but DC 26. It bleeds.",
            "As larval ofalth, DC 26.",
            "As larval ofalth. It bleeds, but DC 26.",
        ],
    )
    def test_a_near_miss_fails(self, value):
        fields = f"<b>Saving Throw</b> {value}"
        with pytest.raises(AssertionError, match="Broken DC"):
            parse_ability_from_html("Weeps", fields)
        with pytest.raises(AssertionError, match="Broken DC"):
            parse_abilities_from_nodes(_make_nodes(f"<b>Weeps</b> {fields}"))


class TestSeparatorAfterTheText:
    """A ";" before a label parts two fields; it is not part of the text (e52z)."""

    CURSE = "This curse affects only humanoids%s <b>Saving Throw</b> DC 15 Fortitude"

    @pytest.mark.parametrize("end", [";", ".;", " ;"])
    def test_html_path(self, end):
        ability = parse_ability_from_html("Curse", self.CURSE % end)
        assert ability["text"] == "This curse affects only humanoids" + "." * ("." in end)

    def test_node_path_before_a_label(self):
        nodes = _make_nodes("<b>Curse</b> " + self.CURSE % ";")
        assert parse_abilities_from_nodes(nodes)[0]["text"] == "This curse affects only humanoids"

    def test_node_path_before_the_next_entry(self):
        first, last = parse_abilities_from_nodes(
            _make_nodes("<b>Opera</b> 5 gp; <b>Music</b> 5 cp;")
        )
        assert first["text"] == "5 gp"
        assert last["text"] == "5 cp;"

    def test_a_stage_or_a_degree_counts_as_a_label(self):
        for label in ("Stage 1", "Success"):
            ability = parse_ability_from_html("Rot", f"Undead are immune; <b>{label}</b> fine")
            assert ability["text"] == "Undead are immune"

    def test_nothing_but_the_separator_leaves_no_text(self):
        ability = parse_ability_from_html("Leap", "; <b>Trigger</b> A foe moves")
        assert "text" not in ability

    def test_one_that_ends_the_page_stays(self):
        ability = parse_ability_from_html("Swallow Whole", "Large, 2d10+9 bludgeoning, Rupture 30;")
        assert ability["text"] == "Large, 2d10+9 bludgeoning, Rupture 30;"

    def test_traits_before_the_text_are_no_label(self):
        ability = parse_ability_from_html(
            "Swallow Whole", '(<a game-obj="Traits" aonid="15">attack</a>) Large, Rupture 30;'
        )
        assert ability["traits"]
        assert ability["text"] == "Large, Rupture 30;"

    def test_one_that_ends_the_page_after_a_label_stays(self):
        html = "<b>Success</b> It lands<br/><br/>It leaps;"
        assert parse_ability_from_html("Leap", html)["text"] == "It leaps;"

    def test_a_label_whose_own_value_ends_in_one(self):
        ability = parse_ability_from_html("Rot", "Undead are immune; <b>Stage 1</b> fine;")
        assert ability["text"] == "Undead are immune"

    def test_blank_space_does_not_end_the_page(self):
        html = "Undead are immune; <b>Success</b> It lands<br/><br/>\n"
        assert parse_ability_from_html("Rot", html)["text"] == "Undead are immune"

    def test_a_label_that_ends_the_page_with_a_word_the_text_has_too(self):
        html = "Cast <i>fear</i> twice; <b>Effect</b> <i>fear</i>"
        assert parse_ability_from_html("Dread", html)["text"].endswith("twice")

    def test_one_inside_the_text_stays(self):
        ability = parse_ability_from_html("Leap", "It leaps; it lands. <b>Trigger</b> A foe moves")
        assert ability["text"] == "It leaps; it lands."

    @pytest.mark.parametrize("addons", [True, False])
    def test_labels_the_creature_parser_takes_first(self, addons):
        sections = [("Trigger", "A foe moves", None, None)] if addons else []
        ability = creatures.process_interaction_ability(
            {}, ("Buck", "It bucks;", None, None), sections
        )
        assert ability["text"] == ("It bucks" if addons else "It bucks;")
