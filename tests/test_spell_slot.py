"""Tests for spell slot decoration (pfsrd2/spell_slot.py)."""

import pytest

from pfsrd2.spell_slot import (
    parse_spell_entries,
    spell_slot_pass,
    staff_list_pass,
    variant_rank,
)


def _staff(name, text=None, variants=None, abilities=None, links=None):
    stat_block = {
        "type": "stat_block",
        "subtype": "equipment",
        "item_category": "Staves",
    }
    if text:
        stat_block["text"] = text
    if links:
        stat_block["links"] = links
    if variants:
        stat_block["variants"] = variants
    if abilities:
        stat_block["statistics"] = {
            "type": "stat_block_section",
            "subtype": "statistics",
            "abilities": abilities,
        }
    return {"name": name, "stat_block": stat_block}


def _template(name, category, variants, craft=None, subcategory=None):
    stat_block = {
        "type": "stat_block",
        "subtype": "equipment",
        "item_category": category,
        "variants": [{"name": v} for v in variants],
    }
    if subcategory:
        stat_block["item_subcategory"] = subcategory
    if craft:
        stat_block["craft_requirements"] = craft
    return {"name": name, "stat_block": stat_block}


def _link(name, aonid):
    return {"type": "link", "game-obj": "Spells", "name": name, "alt": name, "aonid": aonid}


def _ul(*items):
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>"


def _entries(html, *links):
    index = {}
    for name, aonid in links:
        index.setdefault(name, set()).add(("Spells", aonid))
    return parse_spell_entries(html, index)


def _names(entry):
    return [spell["name"] for spell in entry["spells"]]


LIGHT = _ul("<b>Cantrip</b> <i>light</i>", "<b>2nd</b> <i>everlight</i>")
LINKS = [_link("light", 171), _link("everlight", 1518), _link("holy light", 1557)]


class TestParseSpellEntries:
    def test_bold_labels(self):
        html = _ul("<b>Cantrip</b> <i>light</i>", "<b>3rd</b> <i>everlight</i>, <i>holy light</i>")
        entries = _entries(html)
        assert [e["rank"] for e in entries] == ["cantrip", 3]
        assert _names(entries[1]) == ["everlight", "holy light"]

    def test_plain_labels(self):
        entries = _entries(_ul("Cantrip daze", "1st fear, phantom pain"))
        assert [e["rank"] for e in entries] == ["cantrip", 1]
        assert _names(entries[1]) == ["fear", "phantom pain"]

    def test_plural_cantrips(self):
        # Staff of Sieges (Equipment 672)
        [entry] = _entries(_ul("<b>Cantrips</b> <i>shield</i>, <i>telekinetic projectile</i>"))
        assert entry["rank"] == "cantrip"
        assert _names(entry) == ["shield", "telekinetic projectile"]

    def test_prose_around_the_list_is_ignored(self):
        entries = _entries(f"You expend a number of charges.{LIGHT}The item bonus is +2.")
        assert [_names(e) for e in entries] == [["light"], ["everlight"]]

    def test_a_line_break_inside_a_name_is_a_space(self):
        [entry] = _entries(_ul("<b>\n1st </b>\n <i>\ntrue\nstrike</i>\n"))
        assert _names(entry) == ["true strike"]

    def test_aonids_come_from_links(self):
        [entry] = _entries(_ul("Cantrip light"), ("light", 171))
        assert entry["spells"][0]["aonid"] == 171

    def test_spell_without_a_link_still_parses(self):
        [entry] = _entries(_ul("1st obscure spell"))
        assert _names(entry) == ["obscure spell"]
        assert "aonid" not in entry["spells"][0]

    def test_an_apostrophe_matches_either_way_and_stays_as_printed(self):
        # Accursed Staff (Equipment 2244)
        [entry] = _entries(_ul("4th warrior\u2019s regret"), ("warrior's regret", 1030))
        assert entry["spells"][0]["aonid"] == 1030
        assert _names(entry) == ["warrior\u2019s regret"]
        [entry] = _entries(_ul("4th warrior\u02bcs regret"), ("warrior's regret", 1030))
        assert entry["spells"][0]["aonid"] == 1030

    def test_trailing_qualifier_becomes_a_note(self):
        [entry] = _entries(_ul("6th summon dragon (6th)"), ("summon dragon", 319))
        [spell] = entry["spells"]
        assert (spell["name"], spell["note"], spell["aonid"]) == ("summon dragon", "6th", 319)

    def test_comma_inside_a_qualifier_does_not_split_the_spell(self):
        [entry] = _entries(
            _ul("4th summon plant or fungus (fungus only, not a tree), wall of thorns")
        )
        assert _names(entry) == ["summon plant or fungus", "wall of thorns"]
        assert entry["spells"][0]["note"] == "fungus only, not a tree"

    def test_text_with_no_list_has_no_entries(self):
        assert _entries("This staff is made of hawthorn.") == []
        assert _entries("") == []

    @pytest.mark.parametrize(
        "label", ["1s", "3 rd", "<b>2 nd</b>", "Cantripss", "1", "lst", "bane, 1st"]
    )
    def test_a_mistyped_rank_fails(self, label):
        for html in (_ul(f"{label} fear"), _ul(f"{label} fear", "4th bane")):
            with pytest.raises(AssertionError, match="Not a rank"):
                _entries(html)

    def test_a_rank_with_no_spells_fails(self):
        with pytest.raises(AssertionError, match="No spells at a rank"):
            _entries(_ul("1st ,"))

    @pytest.mark.parametrize("second", ["2nd haste", "Cantrip light", "2 haste", "; bane"])
    def test_two_spells_with_no_comma_fail(self, second):
        with pytest.raises(AssertionError, match="Not one spell name"):
            _entries(_ul(f"1st fear {second}"))

    @pytest.mark.parametrize(
        "spells", ["fear (heightened, bane", "fear)", "fear (6th) bane", "fear: bane"]
    )
    def test_a_name_with_anything_but_a_name_in_it_fails(self, spells):
        with pytest.raises(AssertionError, match="Not one spell name"):
            _entries(_ul(f"1st {spells}"))

    def test_accents_and_hyphens_are_in_names(self):
        [entry] = _entries(_ul("2nd d\u00e9j\u00e0 vu, life-draining roots"))
        assert _names(entry) == ["d\u00e9j\u00e0 vu", "life-draining roots"]

    @pytest.mark.parametrize("stray", ["<b>2nd</b> haste<br>", "2nd haste", "Cantrip light"])
    def test_a_rank_outside_the_items_fails(self, stray):
        for html in (stray, _ul("1st fear") + stray, f"A staff.<br>{stray}" + _ul("1st fear")):
            with pytest.raises(AssertionError, match="Outside the items"):
                _entries(html)

    @pytest.mark.parametrize("tag", ["ul", "ol"])
    def test_a_spell_between_the_items_fails(self, tag):
        # A misplaced </li>
        html = f"<{tag}><li>1st fear</li>, <i>bane</i><li>2nd haste</li></{tag}>"
        with pytest.raises(AssertionError, match="Outside the items"):
            _entries(html)

    def test_a_rank_in_the_prose_around_a_list_is_ignored(self):
        [entry] = _entries("It holds 1st-rank spells." + _ul("1st fear"))
        assert _names(entry) == ["fear"]

    def test_a_qualifier_with_no_name_fails(self):
        with pytest.raises(AssertionError, match="No spell name"):
            _entries(_ul("1st fear, (6th)"))

    def test_a_link_to_a_spell_wins_over_another_kind(self):
        links = {"light": {("Traits", 9), ("Spells", 171)}}
        [entry] = parse_spell_entries(_ul("Cantrip light"), links)
        assert entry["spells"][0]["aonid"] == 171

    def test_a_rank_twice_fails(self):
        with pytest.raises(AssertionError, match="A rank twice"):
            _entries(_ul("1st fear", "1st bane"))

    def test_a_name_that_links_to_two_spells_fails(self):
        # Composer Staff (Equipment 2249), before its page was fixed
        with pytest.raises(AssertionError, match="more than one spell"):
            _entries(_ul("1st bane"), ("bane", 18), ("bane", 1447))

    def test_a_name_that_links_only_to_something_else_fails(self):
        # Hell Staff (Equipment 2253), before its page was fixed
        links = {"darkvision": {("Familiars", 142)}}
        with pytest.raises(AssertionError, match="in a spell list links to"):
            parse_spell_entries(_ul("2nd darkvision"), links)


class TestVariantRank:
    @pytest.mark.parametrize(
        "name,expected",
        [
            ("Magic Wand (3rd-rank Spell)", 3),
            ("Magic Wand (2nd-Level Spell)", 2),
            ("1st-rank Scroll", 1),
            ("10th-rank Scroll", 10),
            ("Wand of Widening (9th-rank Spell)", 9),
            ("Staff of Healing (Greater)", None),
        ],
    )
    def test_rank_extraction(self, name, expected):
        assert variant_rank(name) == expected


def _activation(effect, links=()):
    return {"name": "Activate", "effect": effect, "links": list(links)}


class TestStaffListPass:
    def test_list_in_an_activation_ability(self):
        struct = _staff(
            "Staff of Illumination",
            abilities=[_activation(LIGHT, LINKS), _activation("Interact; light the gem.")],
        )
        staff_list_pass(struct)
        slots = struct["stat_block"]["spell_slots"]
        assert slots["holder"] == "staff"
        assert slots["cantrips_free"] is True
        assert [e["rank"] for e in slots["entries"]] == ["cantrip", 2]
        assert [e["spells"][0]["aonid"] for e in slots["entries"]] == [171, 1518]

    def test_list_in_variants_is_cumulative(self):
        struct = _staff(
            "Staff of Impossible Visions",
            variants=[
                {"name": "Base", "text": _ul("Cantrip daze", "1st fear")},
                {"name": "Greater", "text": _ul("3rd hypnotic pattern")},
            ],
        )
        staff_list_pass(struct)
        base, greater = struct["stat_block"]["variants"]
        assert base["spell_slots"]["holder"] == "staff"
        assert base["spell_slots"]["cumulative"] is True
        assert [e["rank"] for e in base["spell_slots"]["entries"]] == ["cantrip", 1]
        assert [e["rank"] for e in greater["spell_slots"]["entries"]] == [3]
        # The holder block stays, carrying the charge rule.
        assert struct["stat_block"]["spell_slots"]["holder"] == "staff"
        assert "entries" not in struct["stat_block"]["spell_slots"]

    def test_a_later_grade_uses_the_link_of_an_earlier_one(self):
        struct = _staff(
            "Verdant Staff",
            variants=[
                {
                    "name": "Base",
                    "text": _ul("2nd oaken resilience"),
                    "links": [_link("oaken resilience", 1612)],
                },
                {"name": "Greater", "text": _ul("4th oaken resilience")},
            ],
        )
        staff_list_pass(struct)
        [entry] = struct["stat_block"]["variants"][1]["spell_slots"]["entries"]
        assert entry["spells"][0]["aonid"] == 1612

    def test_the_text_of_a_link_is_folded(self):
        text = _ul("4th warrior's regret")
        struct = _staff("Accursed", text=text, links=[_link("Warrior\u2019s Regret", 1030)])
        staff_list_pass(struct)
        [entry] = struct["stat_block"]["spell_slots"]["entries"]
        assert entry["spells"][0]["aonid"] == 1030

    def test_list_in_item_text(self):
        struct = _staff("Musket Staff", text="A firearm and staff." + _ul("1st gust of wind"))
        staff_list_pass(struct)
        assert struct["stat_block"]["spell_slots"]["entries"][0]["rank"] == 1

    def test_staff_with_no_list_still_gets_the_holder_block(self):
        # Whispering Staff functions as another staff and lists nothing.
        struct = _staff("Whispering Staff", text="It functions as a major staff.")
        struct["aonid"] = 2146
        staff_list_pass(struct)
        slots = struct["stat_block"]["spell_slots"]
        assert slots["holder"] == "staff"
        assert "entries" not in slots

    @pytest.mark.parametrize(
        "other",
        [
            {"variants": [{"name": "Base", "text": _ul("1st fear")}]},
            {"text": _ul("1st fear")},
        ],
    )
    def test_two_lists_fail(self, other):
        struct = _staff("Both", abilities=[_activation(_ul("9th meteor swarm"))], **other)
        with pytest.raises(AssertionError, match="more than one spell list"):
            staff_list_pass(struct)

    def test_a_list_with_no_list_markup_fails(self):
        struct = _staff("Odd", text="It holds fear and haste.")
        with pytest.raises(AssertionError, match="has no spell list"):
            staff_list_pass(struct)

    @pytest.mark.parametrize("unread", [0, 1, 2])
    def test_a_grade_with_no_list_fails(self, unread):
        variants = [{"name": "Grade", "text": _ul("1st fear")} for _ in range(3)]
        variants[unread]["text"] = "It holds haste."
        with pytest.raises(AssertionError, match="a grade has no spell list"):
            staff_list_pass(_staff("Odd", variants=variants))

    def test_one_name_linked_to_two_spells_on_a_page_fails(self):
        links = [_link("bane", 18), _link("Bane", 1447)]
        with pytest.raises(AssertionError, match="more than one spell"):
            staff_list_pass(_staff("Composer Staff", text=_ul("1st bane"), links=links))

    def test_a_list_of_something_else_fails_on_a_staff_only(self):
        struct = _staff("Odd", text=_ul("Bludgeoning", "Resist a 3rd-rank spell"))
        with pytest.raises(AssertionError, match="Not a rank"):
            staff_list_pass(struct)
        struct["stat_block"]["item_category"] = "Adventuring Gear"
        staff_list_pass(struct)
        assert "spell_slots" not in struct["stat_block"]

    def test_a_list_in_a_field_that_is_not_read_fails(self):
        struct = _staff("Odd", text="A staff.")
        struct["stat_block"]["craft_requirements"] = _ul("1st fear")
        with pytest.raises(AssertionError, match="not read"):
            staff_list_pass(struct)

    @pytest.mark.parametrize(
        "item", ["1st fear", "1s fear", "2nd fear", "3 rd haste", "4th fear", "Cantrip light"]
    )
    def test_a_list_on_an_item_that_is_no_staff_fails(self, item):
        struct = _staff("Rope", text=_ul("Hemp"), abilities=[_activation(_ul("Rope", item))])
        struct["stat_block"]["item_category"] = "Adventuring Gear"
        with pytest.raises(AssertionError, match="not a staff"):
            staff_list_pass(struct)

    def test_an_item_with_no_list_is_untouched(self):
        struct = {"name": "Rope", "stat_block": {"item_category": "Adventuring Gear"}}
        staff_list_pass(struct)
        assert "spell_slots" not in struct["stat_block"]

    def test_a_link_to_another_site_is_no_spell(self):
        # Many items link the Player's Guide on paizo.com
        site = {"type": "link", "name": "fear", "alt": "fear", "href": "https://paizo.com/x"}
        rope = {"name": "Rope", "stat_block": {"item_category": "Gear", "links": [site]}}
        staff_list_pass(rope)
        assert "spell_slots" not in rope["stat_block"]
        with pytest.raises(AssertionError, match="in a spell list links to"):
            staff_list_pass(_staff("Odd", text=_ul("1st fear"), links=[site]))

    def test_an_artifact_that_casts_like_a_staff(self):
        # Fiendbreaker (Equipment 3751)
        struct = _staff("Fiendbreaker", abilities=[_activation(LIGHT, LINKS)])
        struct["stat_block"]["item_category"] = "Artifacts"
        struct["aonid"] = 3751
        staff_list_pass(struct)
        slots = struct["stat_block"]["spell_slots"]
        assert slots["holder"] == "staff"
        assert [e["rank"] for e in slots["entries"]] == ["cantrip", 2]
        struct["stat_block"]["statistics"]["abilities"] = []
        with pytest.raises(AssertionError, match="has no spell list"):
            staff_list_pass(struct)


class TestHornOfRust:
    def _horn(self, text):
        struct = _staff("Horn of Rust", text=text, abilities=[_activation(LIGHT, LINKS)])
        struct["stat_block"]["item_category"] = "Artifacts"
        struct["aonid"] = 2698
        return struct

    def test_the_resurrected_list_stays_in_the_text(self):
        text = "<b>Xar-Azmak Resurrected</b> You can cast more." + _ul(
            "<b>10th</b> <i>cataclysm</i>"
        )
        struct = self._horn(text)
        staff_list_pass(struct)
        assert [e["rank"] for e in struct["stat_block"]["spell_slots"]["entries"]] == ["cantrip", 2]
        assert struct["stat_block"]["text"] == text

    def test_a_page_without_the_conditional_list_just_once_fails(self):
        heading = "<b>Xar-Azmak Resurrected</b> You can cast more."
        twice = self._horn(heading + LIGHT)
        twice["stat_block"]["statistics"]["abilities"].append(_activation(heading + LIGHT))
        for struct in (self._horn("A horn."), self._horn(heading), twice):
            with pytest.raises(AssertionError, match="is not there once"):
                staff_list_pass(struct)

    def test_both_lists_in_one_field_fail(self):
        struct = self._horn(LIGHT + "<b>Xar-Azmak Resurrected</b>" + _ul("10th cataclysm"))
        struct["stat_block"]["statistics"]["abilities"] = []
        with pytest.raises(AssertionError, match="has no spell list"):
            staff_list_pass(struct)


class TestTemplatePass:
    def test_wand_ceiling_and_exclusions(self):
        struct = _template("Magic Wand", "Wands", ["Magic Wand (1st-rank Spell)"])
        spell_slot_pass(struct)
        slots = struct["stat_block"]["spell_slots"]
        assert slots["holder"] == "wand"
        assert slots["capacity"] == 1
        assert slots["max_rank"] == 9
        assert slots["excluded_spell_types"] == ["cantrip", "focus", "ritual"]

    def test_scroll_ceiling_is_ten_and_has_no_exclusions(self):
        struct = _template(
            "Magic Scroll", "Consumables", ["10th-rank Scroll"], subcategory="Scrolls"
        )
        spell_slot_pass(struct)
        slots = struct["stat_block"]["spell_slots"]
        assert slots["holder"] == "scroll"
        assert slots["max_rank"] == 10
        assert "excluded_spell_types" not in slots

    def test_variants_carry_their_rank(self):
        struct = _template(
            "Magic Wand",
            "Wands",
            ["Magic Wand (1st-rank Spell)", "Magic Wand (5th-rank Spell)"],
        )
        spell_slot_pass(struct)
        assert [v["spell_rank"] for v in struct["stat_block"]["variants"]] == [1, 5]

    def test_fixed_spell_wand(self):
        struct = _template(
            "Wand of Shardstorm",
            "Wands",
            ["Wand of Shardstorm (1st-rank Spell)"],
            craft="Supply a casting of *force barrage* of the appropriate rank.",
        )
        # AoN links the spell in the activation, not in the craft requirements
        ability = _activation("You cast <i>force barrage</i>.", [_link("force barrage", 999)])
        struct["stat_block"]["statistics"] = {"abilities": [ability]}
        spell_slot_pass(struct)
        spell = struct["stat_block"]["spell_slots"]["spell"]
        assert spell["name"] == "force barrage"
        assert spell["aonid"] == 999

    def test_a_wand_holds_the_spell_it_is_crafted_with(self):
        struct = _template(
            "Wand of the Spider",
            "Wands",
            ["Wand of the Spider (2nd-rank Spell)"],
            craft="Supply a casting of *web* of the appropriate rank.",
        )
        effect = "You cast <i>web</i>. A creature that fails is affected by <i>slow</i>."
        for links in ([_link("slow", 1677), _link("web", 2045)], [_link("slow", 1677)]):
            struct["stat_block"]["statistics"] = {"abilities": [_activation(effect, links)]}
            spell_slot_pass(struct)
            spell = struct["stat_block"]["spell_slots"]["spell"]
            assert spell["name"] == "web"
            assert spell.get("aonid") == (2045 if len(links) == 2 else None)

    def test_open_slot_wand_records_no_constraint(self):
        struct = _template(
            "Magic Wand",
            "Wands",
            ["Magic Wand (1st-rank Spell)"],
            craft="Supply a casting of the spell at the listed rank.",
        )
        spell_slot_pass(struct)
        slots = struct["stat_block"]["spell_slots"]
        assert "spell" not in slots and "constraint_text" not in slots

    def test_specialty_wand_keeps_its_predicate_as_prose(self):
        craft = (
            "Supply a casting of a spell of the appropriate rank. The spell must have a "
            "casting time of [#] or [##], can't have a duration, and must have an area."
        )
        struct = _template(
            "Wand of Widening", "Wands", ["Wand of Widening (1st-rank Spell)"], craft=craft
        )
        spell_slot_pass(struct)
        assert struct["stat_block"]["spell_slots"]["constraint_text"] == craft

    def test_variant_without_a_rank_fails_loudly(self):
        struct = _template("Magic Wand", "Wands", ["Magic Wand (Greater)"])
        with pytest.raises(AssertionError, match="names no spell rank"):
            spell_slot_pass(struct)

    def test_wand_variant_above_the_rank_ceiling_fails_loudly(self):
        # Wands stop at 9th; a 10th-rank wand means the parse crossed a scroll.
        struct = _template("Magic Wand", "Wands", ["Magic Wand (10th-rank Spell)"])
        with pytest.raises(AssertionError, match="above the 9 the rules allow"):
            spell_slot_pass(struct)

    def test_non_holder_equipment_is_untouched(self):
        struct = {"name": "Rope", "stat_block": {"item_category": "Adventuring Gear"}}
        spell_slot_pass(struct)
        assert "spell_slots" not in struct["stat_block"]

    def test_struct_without_a_stat_block_is_a_no_op(self):
        struct = {"name": "Broken"}
        spell_slot_pass(struct)
        assert struct == {"name": "Broken"}
