"""Tests for pfsrd2/deity.py. _parse takes the text parse_universal returns for a page."""

import json
import re
from hashlib import md5
from types import SimpleNamespace

import jsonschema
import pytest

from pfsrd2 import deity as deity_module
from pfsrd2.deity import deity_license_pass, deity_struct_pass, find_deity, restructure_deity_pass
from pfsrd2.schema import get_schema
from universal.universal import edition_pass
from universal.utils import remove_empty_fields

_ICON = '<a href="PFS.aspx"></a>'
_TITLE = '<a aonid="1" game-obj="Deities">Abadar (Master of the First Vault)</a>'
_LEGACY_TITLE = _TITLE.replace("</a>", " [LN]</a>")
_IMAGE = (
    '<a href="Images\\Deities\\Abadar.png"><img class="thumbnail" '
    'src="Images\\Deities\\Abadar.png"/></a>'
)
_NO_TEXT = "<i>Nethys Note: no description has been provided of this deity</i><br/><br/>"


def _link(aonid, game_obj, name):
    return f'<a aonid="{aonid}" game-obj="{game_obj}">{name}</a>'


def _source(aonid, name):
    return f'<b>Source</b> <a aonid="{aonid}" game-obj="Sources"><i>{name}</i></a><br/>'


_SOURCE = _source(1, "Core Rulebook pg. 437")
_FIELDS = (
    f"<b>Category</b> {_link(1, 'DeityCategories', 'Gods of the Inner Sea')}<br/>"
    "<b>Edicts</b> earn wealth, follow the law<br/><b>Anathema</b> steal"
)
_INTERCESSION = (
    "Abadar gives riches.<br/>"
    + _source(17, "Gods &amp; Magic pg. 13")
    + "<br/>"
    + "<br/><br/>".join(
        f"<b>{label}</b>: The {label} on {_link(5, 'Skills', 'Deception')}."
        for label in sorted(deity_module.INTERCESSION_LABELS)
    )
    + "<br/><br/>"
)


def _section(name, text):
    return {"name": name, "type": "section", "sections": [], "text": text}


def _parse(body=_FIELDS, *sections, title=_TITLE, name=_ICON, before=_SOURCE):
    details = [_section(name, title + before + body)]
    details[0]["sections"] = list(sections)
    struct = restructure_deity_pass(details)
    deity_struct_pass(struct)
    deity = find_deity(struct)
    remove_empty_fields(deity)
    return struct, deity


def _benefits(text):
    _, deity = _parse(_FIELDS, _section("Devotee Benefits", text))
    _validate(deity)
    return deity["devotee_benefits"]


def _validate(deity):
    schema = get_schema("deity.schema.json")
    keep = {key: schema[key] for key in ("$schema", "definitions")}
    jsonschema.validate(deity, {**keep, "$ref": "#/definitions/deity"})


def _names(links):
    return [link["name"] for link in links]


@pytest.mark.parametrize("title, name", [(_TITLE, _ICON), ("", _TITLE)])
def test_the_title_splits_into_name_and_epithet(title, name):
    struct, deity = _parse(title=title, name=name)
    assert struct["name"] == "Abadar (Master of the First Vault)"
    assert (deity["name"], deity["epithet"]) == ("Abadar", "Master of the First Vault")


def test_a_second_image_fails():
    with pytest.raises(AssertionError, match="has 2 images"):
        _parse(before=_IMAGE + _IMAGE + _SOURCE)


def test_a_title_without_an_epithet():
    struct, deity = _parse(title=_link(21, "Deities", " Atheism "))
    assert struct["name"] == deity["name"] == "Atheism"
    assert "epithet" not in deity


@pytest.mark.parametrize("alignment", ["LN", "No Alignment", "Any"])
def test_a_legacy_title_ends_with_the_deitys_own_alignment(alignment):
    title = _link(30, "Deities", f"Alseta (The Welcomer) [{alignment}]")
    struct, deity = _parse(title=title)
    assert struct["name"] == "Alseta (The Welcomer)"
    assert (deity["name"], deity["epithet"]) == ("Alseta", "The Welcomer")
    assert deity["alignment"] == alignment
    _validate(deity)


def test_an_alignment_behind_a_title_without_an_epithet():
    struct, deity = _parse(title=_link(21, "Deities", "Atheism [No Alignment]"))
    assert struct["name"] == deity["name"] == "Atheism"
    assert deity["alignment"] == "No Alignment"


@pytest.mark.parametrize("edition, deity", [("legacy", {"alignment": "LN"}), ("remastered", {})])
def test_the_alignment_check_passes_a_deity_that_fits_its_edition(edition, deity):
    deity_module._check_alignment({"name": "Abadar", "edition": edition, "deity": deity})


def test_the_schema_and_the_parser_know_the_same_alignments():
    schema = get_schema("deity.schema.json")
    enum = schema["definitions"]["deity"]["properties"]["alignment"]["enum"]
    assert enum == deity_module.OWN_ALIGNMENTS


def test_a_title_without_an_alignment():
    _, deity = _parse()
    assert "alignment" not in deity


def test_an_unknown_alignment_in_a_title_fails():
    with pytest.raises(AssertionError, match="Unknown alignment"):
        _parse(title=_link(1, "Deities", "Abadar [XX]"))


@pytest.mark.parametrize("title", ["Abadar[LN]", "Abadar [LN", "Abadar LN]", "Abadar [LN] [N]"])
def test_a_misplaced_bracket_fails(title):
    with pytest.raises(AssertionError, match="Unknown title"):
        _parse(title=_link(1, "Deities", title))


@pytest.mark.parametrize("edition, deity", [("legacy", {}), ("remastered", {"alignment": "LN"})])
def test_only_and_every_legacy_deity_has_an_alignment(edition, deity):
    with pytest.raises(AssertionError, match=f"{edition} Abadar"):
        deity_module._check_alignment({"name": "Abadar", "edition": edition, "deity": deity})


@pytest.mark.parametrize("title", ["Abadar (Master) of Vaults", "Abadar (Master) (Vaults)"])
def test_an_unknown_title_fails(title):
    with pytest.raises(AssertionError, match="Unknown title"):
        _parse(title=_link(1, "Deities", title))


def test_fields():
    body = (
        f"Abadar likes {_link(2, 'Planes', 'Axis')}.<br/><br/>{_FIELDS}<br/>"
        "<b>Areas of Concern</b> cities <br/><b>Religious Symbol</b> key<br/>"
        "<b>Sacred Animal</b> monkey<br/><b>Sacred Color(s)</b> gold, silver"
        f"<br/><b>Pantheons/Covenants</b> {_link(198, 'Deities', 'The Godclaw')}, "
        f"{_link(256, 'Deities', 'Urban Prosperity')}"
    )
    struct, deity = _parse(body, before=_IMAGE + _SOURCE)
    assert [(s["name"], s["page"]) for s in struct["sources"]] == [("Core Rulebook", 437)]
    assert (deity["image"]["image"], deity["image"]["game-obj"]) == ("Abadar.png", "Deities")
    assert deity["text"] == "Abadar likes Axis."
    assert _names(deity["links"]) == ["Axis"]
    assert deity["category"]["aonid"] == 1
    assert deity["edicts"] == "earn wealth, follow the law"
    assert deity["anathema"] == "steal"
    assert deity["areas_of_concern"] == "cities"
    assert deity["religious_symbol"] == "key"
    assert deity["sacred_animal"] == "monkey"
    assert deity["sacred_colors"] == "gold, silver"
    assert _names(deity["pantheons"]) == ["The Godclaw", "Urban Prosperity"]
    _validate(deity)


def test_links_in_edicts_and_anathema_are_kept():
    body = _FIELDS.replace("steal", f"aid {_link(3, 'Deities', 'Rovagug')}").replace(
        "earn wealth", _link(4, "Actions", "Fly")
    )
    _, deity = _parse(body)
    assert (deity["edicts"], deity["anathema"]) == ("Fly, follow the law", "aid Rovagug")
    assert _names(deity["links"]) == ["Fly", "Rovagug"]


def test_aons_note_that_there_is_no_description_is_dropped():
    variants = [("no desc", "No desc"), ("of this", "for this"), ("deity<", "deity.<")]
    for note in (_NO_TEXT, *(_NO_TEXT.replace(old, new) for old, new in variants)):
        assert "text" not in _parse(note + _FIELDS)[1]
        assert "is old" in _parse(note + "Abadar is old.<br/>" + _FIELDS)[1]["text"]
    _, deity = _parse("Real text. " + _NO_TEXT + _FIELDS)
    assert deity["text"].startswith("Real text.")


def test_a_second_category_fails():
    second = _link(2, "DeityCategories", "Dead Gods")
    with pytest.raises(ValueError, match="too many values"):
        _parse(_FIELDS.replace("</a><br/><b>Edicts", f"</a>, {second}<br/><b>Edicts"))


def test_the_tombstone_after_a_dead_deitys_category():
    body = _FIELDS.replace("</a><br/>", '</a> <i class="ra ra-tombstone"></i><br/>', 1)
    assert _parse(body)[1]["category"]["name"] == "Gods of the Inner Sea"


@pytest.mark.parametrize(
    "label",
    [
        "Sacred Plant",
        "The Lyrune-Quah (Moon Clan)",
        "Lyrune-Quah (Moon Clan) totems",
        "Lyrune-Quah (Moon)",
    ],
)
def test_an_unknown_label_fails(label):
    with pytest.raises(AssertionError, match="Unknown label"):
        _parse(f"{_FIELDS}<br/><b>{label}</b> fern")


@pytest.mark.parametrize(
    "value, codes, note",
    [
        ("LG, LN, N", ["LG", "LN", "N"], None),
        ("LE, NE plus N if hidden", ["LE", "NE"], "plus N if hidden"),
        ("all", deity_module.ALIGNMENTS, None),
    ],
)
def test_follower_alignments(value, codes, note):
    _, deity = _parse(f"{_FIELDS}<br/><b>Follower Alignments</b> {value}")
    assert deity["follower_alignments"] == codes
    assert deity.get("follower_alignments_note") == note
    _validate(deity)


@pytest.mark.parametrize("value", ["LG, XX", "None", "LG, NG; CG", "LG NG, CG"])
def test_an_unknown_alignment_fails(value):
    with pytest.raises(AssertionError, match="Unknown alignments"):
        _parse(f"{_FIELDS}<br/><b>Follower Alignments</b> {value}")


@pytest.mark.parametrize("label", ["Pantheon Members", "Covenant Members"])
def test_members_are_links_or_descriptions(label):
    trio = _link(302, "Deities", "Srikalis, Sritaming, and Sribaril")
    leshies = _link(65, "Ancestries", "leshies")
    _, deity = _parse(f"{_FIELDS}<br/><b>{label}</b> {trio}, wood spirits, powerful {leshies}")
    members = deity[label.lower().replace(" ", "_")]
    assert _names(members) == [
        "Srikalis, Sritaming, and Sribaril",
        "wood spirits",
        "powerful leshies",
    ]
    assert [m.get("link", {}).get("aonid") for m in members] == [302, None, 65]
    _validate(deity)


def test_shoanti_clans_become_sections():
    clans = (
        "Seven quahs:<br/><br/><b>Tamiir-Quah (Wind Clan)</b> roc, wind<br/>"
        "<b>Lyrune-Quah (Moon Clan)</b> bat, moon<br/><br/>Their faith is old.<br/><br/>"
    )
    _, deity = _parse(clans + _FIELDS)
    assert [(s["name"], s["text"]) for s in deity["sections"]] == [
        ("Tamiir-Quah (Wind Clan)", "roc, wind"),
        ("Lyrune-Quah (Moon Clan)", "bat, moon"),
    ]
    assert "Seven quahs" in deity["text"] and "Their faith is old." in deity["text"]
    _validate(deity)


def test_devotee_benefits():
    benefits = _benefits(
        "<b>Special</b> Needs the " + _link(307, "Archetypes", "Razmiran priest") + "<br/>"
        "<b>Divine Attribute</b> Constitution or Wisdom<br/>"
        f"<b>Divine Font</b> <i>{_link(146, 'Spells', 'harm')}</i> or "
        f"<i>{_link(148, 'Spells', 'heal')}</i><br/>"
        f"<b>Divine Skill</b> {_link(30, 'Skills', 'Society')}<br/>"
        f"<b>Favored Weapon</b> {_link(1, 'Weapons', 'jaws')} or {_link(16, 'Weapons', 'axe')}<br/>"
        f"<b>Domains</b> {_link(4, 'Domains', 'cities')}, {_link(36, 'Domains', 'wealth')}<br/>"
        f"<b>Alternate Domains</b> {_link(9, 'Domains', 'duty')}<br/>"
        f"<b>Cleric Spells</b> 1st: {_link(2, 'Spells', 'fang')}, "
        f"4th: {_link(3, 'Spells', 'creation')} (bull only, appears as stag)"
    )
    assert benefits["special"] == "Needs the Razmiran priest"
    assert _names(benefits["links"]) == ["Razmiran priest"]
    assert benefits["divine_attribute"] == ["Constitution", "Wisdom"]
    assert _names(benefits["divine_font"]) == ["harm", "heal"]
    assert _names(benefits["divine_skill"]) == ["Society"]
    assert _names(benefits["favored_weapon"]) == ["jaws", "axe"]
    assert _names(benefits["domains"]) == ["cities", "wealth"]
    assert _names(benefits["alternate_domains"]) == ["duty"]
    spells = [(s["level"], s["spell"]["name"], s.get("note")) for s in benefits["cleric_spells"]]
    assert spells == [(1, "fang", None), (4, "creation", "bull only, appears as stag")]


@pytest.mark.parametrize(
    "value",
    ["any, though characters who commit are bound", "any (characters who commit are bound)"],
)
def test_any_attribute(value):
    benefits = _benefits(f"<b>Divine Attribute</b> {value}")
    assert benefits["divine_attribute"] == deity_module.ATTRIBUTES
    assert benefits["divine_attribute_note"] == "characters who commit are bound"


def test_a_favored_weapons_note():
    axe = _link(16, "Weapons", "axe")
    benefits = _benefits(f"<b>Favored Weapon</b> {axe}; a cleric of X gains no bombs")
    assert _names(benefits["favored_weapon"]) == ["axe"]
    assert benefits["favored_weapon_note"] == "a cleric of X gains no bombs"


@pytest.mark.parametrize(
    "value, choice, options, note",
    [
        ("none", "none", None, None),
        ("must choose unholy", "must", ["unholy"], None),
        ("can choose holy or unholy", "can", ["holy", "unholy"], None),
        ("can choose holy <i>[Nethys Note: Generated]</i>", "can", ["holy"], "Generated"),
        (
            "can choose unholy, can choose holy if a tengu",
            "can",
            ["unholy"],
            "can choose holy if a tengu",
        ),
    ],
)
def test_divine_sanctification(value, choice, options, note):
    sanctification = _benefits(f"<b>Divine Sanctification</b> {value}")["divine_sanctification"]
    assert sanctification["choice"] == choice
    assert sanctification.get("options") == options
    assert sanctification.get("note") == note


_CHOICE = {"type": "stat_block_section", "subtype": "divine_sanctification"}


@pytest.mark.parametrize(
    "changes, benefits",
    [
        ({"follower_alignments": ["LG", "LG"]}, None),
        ({"follower_alignments_note": "plus N"}, None),
        ({}, {}),
        ({}, {"divine_attribute": ["Wisdom", "Wisdom"]}),
        ({}, {"divine_attribute_note": "x", "special": "y"}),
        ({}, {"favored_weapon_note": "x", "special": "y"}),
        ({}, {"divine_sanctification": {**_CHOICE, "choice": "none", "options": ["holy"]}}),
        ({}, {"divine_sanctification": {**_CHOICE, "choice": "must"}}),
        ({}, {"divine_sanctification": {**_CHOICE, "choice": "can", "options": ["holy"] * 2}}),
    ],
)
def test_the_schema_rejects_contradictory_fields(changes, benefits):
    _, deity = _parse()
    _validate(deity)
    deity.update(changes)
    if benefits is not None:
        base = {"type": "stat_block_section", "subtype": "devotee_benefits"}
        deity["devotee_benefits"] = {**base, **benefits}
    with pytest.raises(jsonschema.ValidationError):
        _validate(deity)


@pytest.mark.parametrize(
    "field, game_obj",
    [
        ("feats", "Feats"),
        ("pantheons", "Deities"),
        ("domains", "Domains"),
        ("alternate_domains", "Domains"),
        ("divine_font", "Spells"),
        ("divine_skill", "Skills"),
        ("favored_weapon", "Weapons"),
    ],
)
def test_the_schema_rejects_a_repeated_or_wrong_link(field, game_obj):
    _, deity = _parse()
    base = {"type": "stat_block_section", "subtype": "devotee_benefits"}
    holder = deity if field in ("feats", "pantheons") else base
    if holder is base:
        deity["devotee_benefits"] = base
    link = {"type": "link", "name": "a", "alt": "a", "game-obj": game_obj, "aonid": 1}
    holder[field] = [link]
    _validate(deity)
    holder[field] = [link, link]
    with pytest.raises(jsonschema.ValidationError, match="non-unique"):
        _validate(deity)
    holder[field] = [{**link, "game-obj": "Rules"}]
    with pytest.raises(jsonschema.ValidationError, match="'Rules' is not one of"):
        _validate(deity)


@pytest.mark.parametrize("field, value", [("follower_alignments", ["LG"]), ("alignment", "LG")])
def test_the_schema_rejects_alignments_on_a_remastered_deity(field, value):
    schema = get_schema("deity.schema.json")
    rule = {key: schema[key] for key in ("$schema", "if", "then")}
    deity = {field: value}
    jsonschema.validate({"edition": "legacy", "deity": deity}, rule)
    jsonschema.validate({"edition": "remastered", "deity": {}}, rule)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"edition": "remastered", "deity": deity}, rule)


def test_a_sanctification_without_a_devotee_heading():
    _, deity = _parse(_FIELDS + "<br/><b>Divine Sanctification</b> can choose unholy")
    assert deity["devotee_benefits"]["divine_sanctification"]["options"] == ["unholy"]
    _validate(deity)


@pytest.mark.parametrize(
    "text, message",
    [
        ("<b>Divine Attribute</b> Luck or Wisdom", "Unknown attributes"),
        ("<b>Divine Sanctification</b> may choose holy", "Unknown sanctification"),
        ("<b>Divine Sanctification</b> must choose holy water", "Unknown sanctification"),
        ("<b>Divine Sanctification</b> can choose holy, unholy", "Unknown sanctification"),
        ("<b>Divine Sanctification</b> can choose holy, can choose unholy", "Unknown sanct"),
        ("<b>Divine Attribute</b> any, though not Wisdom", "Unknown attributes"),
        (f"<b>Favored Weapon</b> {_link(356, 'Weapons', 'jaw')}; 360", "Unknown weapon note"),
        (f"<b>Favored Weapon</b> {_link(356, 'Weapons', 'jaw')}; a claw", "Unknown weapon note"),
        (
            f"<b>Cleric Spells</b> 4th: {_link(2, 'Spells', 'a')}, 1st: {_link(3, 'Spells', 'b')}",
            "out of order",
        ),
        (f"<b>Cleric Spells</b> {_link(2, 'Spells', 'fang')}", "Unknown cleric spells"),
        (f"<b>Cleric Spells</b> 1st: {_link(2, 'Spells', 'a')} or b", "Unknown cleric spells"),
        (f"<b>Cleric Spells</b> 1st: {_link(2, 'Spells', 'a')} (*)", "already has a"),
        (
            f"<b>Cleric Spells</b> 1st: {_link(2, 'Spells', 'a')}, 1st: {_link(3, 'Spells', 'b')}",
            "out of order",
        ),
        (f"<b>Cleric Spells</b> 1st: {_link(2, 'Feats', 'a')}", "Not a spell"),
        (
            f"<b>Divine Font</b> {_link(146, 'Spells', 'harm')} and {_link(148, 'Spells', 'heal')}",
            "Text between the links",
        ),
        (f"<b>Domains</b> {_link(2, 'Domains', 'a')} and more", "Text between the links"),
        (f"<b>Domains</b> {_link(2, 'Spells', 'a')}", "Not a Domains link"),
        ("<b>Divine Attribute</b> Wisdom<br/>stray", "Unparsed devotee benefits"),
    ],
)
def test_unknown_devotee_benefits_fail(text, message):
    with pytest.raises(AssertionError, match=message):
        _benefits(text)


def test_divine_intercession():
    heading = _link(804, "Rules", "Divine Intercession")
    text = _INTERCESSION.replace("riches", _link(3, "Rules", "riches"))
    struct, deity = _parse(_FIELDS, _section(heading, text))
    section = deity["divine_intercession"]
    assert section["text"] == "Abadar gives riches."
    assert section["minor_boon"] == "The Minor Boon on Deception."
    assert section["major_curse"] == "The Major Curse on Deception."
    assert _names(section["links"]) == ["riches"] + ["Deception"] * 6
    assert [s["name"] for s in section["sources"]] == ["Gods & Magic"]
    assert [s["name"] for s in struct["sources"]] == ["Core Rulebook"]
    _validate(deity)
    del section["text"]
    with pytest.raises(jsonschema.ValidationError, match="'text' is a required property"):
        _validate(deity)


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("<b>Major Boon</b>", "", "Missing boons or curses"),
        ("<b>Major Boon</b>:", "<b>Major Boon</b>", "Unknown major_boon"),
        ("Abadar gives", "<b>Trigger</b> Abadar gives", "Unknown label"),
        ("<b>Source</b>", "", "No source found"),
    ],
)
def test_an_unexpected_intercession_fails(old, new, message):
    text = _INTERCESSION.replace(old, new)
    with pytest.raises(AssertionError, match=message):
        _parse(_FIELDS, _section("Divine Intercession", text))


def test_a_deity_without_a_source_fails():
    with pytest.raises(AssertionError, match="has no source"):
        _parse(before="")


def test_a_member_can_hold_a_list_in_parentheses():
    _, deity = _parse(
        f"{_FIELDS}<br/><b>Pantheon Members</b> Abadar, three sisters (Desna, Shelyn)"
    )
    assert _names(deity["pantheon_members"]) == ["Abadar", "three sisters (Desna, Shelyn)"]


def test_a_link_in_a_cleric_spells_note_fails():
    spells = f"1st: {_link(2, 'Spells', 'a')} (as {_link(3, 'Spells', 'b')})"
    with pytest.raises(ValueError, match="longer"):
        _benefits(f"<b>Cleric Spells</b> {spells}")


def test_two_links_in_one_member_fail():
    links = _link(1, "Deities", "Abadar") + " and " + _link(2, "Deities", "Asmodeus")
    with pytest.raises(AssertionError, match="Two links in one member"):
        _parse(f"{_FIELDS}<br/><b>Pantheon Members</b> {links}")


def test_text_beside_a_deitys_link_fails():
    members = _link(1, "Deities", "Abadar") + " Torag"
    with pytest.raises(AssertionError, match="Text beside a deity's link"):
        _parse(f"{_FIELDS}<br/><b>Pantheon Members</b> {members}")


def test_empty_devotee_benefits_fail():
    with pytest.raises(AssertionError, match="No devotee benefits"):
        _parse(_FIELDS, _section("Devotee Benefits", "<br/>"))


@pytest.mark.parametrize(
    "sections, expected",
    [
        ([], ["Core Rulebook"]),
        ([_section("Divine Intercession", _INTERCESSION)], ["Core Rulebook", "Gods & Magic"]),
    ],
)
def test_the_license_covers_the_intercessions_book(monkeypatch, sections, expected):
    struct, deity = _parse(_FIELDS, *sections)
    struct["deity"] = deity
    books = []
    monkeypatch.setattr(deity_module, "license_pass", lambda _, sources: books.extend(sources))
    deity_license_pass(struct)
    assert [book["name"] for book in books] == expected


def test_feats_that_require_worship():
    feat = _link(895, "Feats", "Red Mantis Assassin Dedication")
    _, deity = _parse(_FIELDS, _section("Feats Requiring Worship of Achaekek...", feat))
    assert _names(deity["feats"]) == ["Red Mantis Assassin Dedication"]
    _validate(deity)


@pytest.mark.parametrize(
    "body, name, text",
    [
        ("<br/><b>Divine Sanctification</b> none", "Devotee Benefits", "<b>Special</b> x"),
        ("", "Divine Intercession", _INTERCESSION),
        ("", "Feats Requiring Worship of Abadar", _link(1, "Feats", "Vault")),
    ],
)
def test_a_repeated_section_fails(body, name, text):
    sections = [_section(name, text) for _ in range(1 if body else 2)]
    with pytest.raises(AssertionError, match="A second "):
        _parse(_FIELDS + body, *sections)


def test_a_heading_under_a_heading_fails():
    section = _section("Devotee Benefits", "")
    section["sections"].append(_section("Notes", ""))
    with pytest.raises(AssertionError, match="a heading under Devotee Benefits"):
        _parse(_FIELDS, section)


def test_an_unknown_heading_fails():
    with pytest.raises(AssertionError, match="Unknown heading"):
        _parse(_FIELDS, _section("Holy Texts", "a book"))


@pytest.mark.parametrize(
    "marker, edition", [('<h3 class="title">Legacy Content</h3>', "legacy"), ("", "remastered")]
)
def test_edition(marker, edition):
    struct, _ = _parse(before=marker + _SOURCE)
    struct["sections"].remove(find_deity(struct))
    assert edition_pass(struct["sections"]) == edition


@pytest.mark.parametrize("count, message", [(0, "Expected one section"), (2, "Expected one")])
def test_a_page_of_more_than_one_section_fails(count, message):
    with pytest.raises(AssertionError, match=message):
        restructure_deity_pass([_section(_ICON, "")] * count)


_POSTS = [{"name": "Gods", "type": "blog_post", "url": "https://x", "date": "2024-01-01"}]


def _mark_links(struct):
    for spell in struct["deity"]["devotee_benefits"]["divine_font"]:
        spell["aonid"] += {"legacy": 1000, "remastered": 2000}[struct["edition"]]


def _parse_page(tmp_path, monkeypatch, set_edition, skip_schema=False, title=_LEGACY_TITLE):
    """Run parse_deity on a whole page and return the records it wrote."""
    monkeypatch.setattr(deity_module, "set_edition_from_db_pass", set_edition)
    monkeypatch.setattr("universal.supersede.link_edition_pass", _mark_links)
    monkeypatch.setattr("pfsrd2.license.book_is_orc", lambda _sources: False)
    monkeypatch.setattr("universal.universal._IMAGE_CLEARANCE", {"Deities/Abadar.png": _POSTS})
    monkeypatch.setattr(
        "pfsrd2.license.get_ogl_license",
        lambda sources, _: {"name": "OGL", "sections": [{"name": s["name"]} for s in sources]},
    )
    icon = '<a href="PFS.aspx"><span style="float:left;"><img alt="PFS Limited"></span></a>'
    sidebar = (
        '<div class="siderbarlook">There is a Remastered version '
        '<a href="Deities.aspx?ID=277&NoRedirect=1">here</a>.</div>'
    )
    marker = '<h3 class="title">Legacy Content</h3>'
    font = f"<b>Divine Font</b> <u>{_link(148, 'Spells', 'heal')}</u>"
    body = (
        f"{title}{marker}{_IMAGE}{_SOURCE}A <i>rich</i> <u>god</u>.<br/><br/>{_FIELDS}"
        f'<h2 class="title">Devotee Benefits</h2>{font}<br><b>Divine Sanctification</b> none'
        f'<h2 class="title">Divine Intercession</h2>{_INTERCESSION}'
    )
    # Turn the aonid and game-obj attributes back into the hrefs AoN writes
    body = re.sub(r'aonid="(\d+)" game-obj="(\w+)"', r'href="\2.aspx?ID=\1"', body)
    page = tmp_path / "Deities.aspx.ID_1.html"
    page.write_text(
        f'<html><body><div id="main"><a href="Deities.aspx">Deities</a><hr>{sidebar}\n'
        f'<h1 class="title">{icon}</h1>{body}</div></body></html>'
    )
    options = SimpleNamespace(
        output=str(tmp_path / "out"), dryrun=False, stdout=False, skip_schema=skip_schema
    )
    deity_module.parse_deity(str(page), options)
    return {path: json.loads(path.read_text()) for path in (tmp_path / "out").rglob("*.json")}


def test_the_pipeline_validates_unless_told_to_skip(tmp_path, monkeypatch):
    def add_unknown_field(struct):
        struct["bogus"] = True

    with pytest.raises(jsonschema.ValidationError):
        _parse_page(tmp_path, monkeypatch, add_unknown_field)
    assert not list(tmp_path.rglob("*.json"))
    assert _parse_page(tmp_path, monkeypatch, add_unknown_field, skip_schema=True)


def test_the_pipeline_stops_on_a_legacy_title_without_an_alignment(tmp_path, monkeypatch):
    with pytest.raises(AssertionError, match="legacy Abadar"):
        _parse_page(tmp_path, monkeypatch, lambda struct: None, title=_TITLE)


def test_the_pipeline_checks_the_alignment_against_the_edition_it_writes(tmp_path, monkeypatch):
    def remaster(struct):
        struct["edition"] = "remastered"

    with pytest.raises(AssertionError, match="remastered Abadar"):
        _parse_page(tmp_path, monkeypatch, remaster)


def test_links_follow_the_edition_the_store_sets(tmp_path, monkeypatch):
    def remaster(struct):
        struct["edition"] = "remastered"

    (record,) = _parse_page(tmp_path, monkeypatch, remaster, title=_TITLE).values()
    (heal,) = record["deity"]["devotee_benefits"]["divine_font"]
    assert heal["aonid"] == 2148  # _mark_links


def test_parse_deity_writes_a_valid_record(tmp_path, monkeypatch):
    editions = []
    ((path, record),) = _parse_page(tmp_path, monkeypatch, editions.append).items()

    assert path.parent.parent.name == "deities"
    assert record["name"] == "Abadar (Master of the First Vault)"
    assert record["game-id"] == md5(f"Core Rulebook: 437: {record['name']}".encode()).hexdigest()
    assert (record["aonid"], record["game-obj"], record["type"]) == (1, "Deities", "deity")
    assert len(editions) == 1
    assert record["edition"] == "legacy" and record["schema_version"] == 1.0
    assert record["deity"]["alignment"] == "LN"
    assert record["pfs"]["availability"] == "Limited"
    assert record["alternate_link"]["aonid"] == 277
    assert "sections" not in record
    assert record["deity"]["text"] == "A *rich* god."
    assert record["deity"]["image"]["blog_clearance"]["posts"] == _POSTS
    (heal,) = record["deity"]["devotee_benefits"]["divine_font"]
    assert (heal["name"], heal["aonid"]) == ("heal", 1148)  # _mark_links
    books = [{"name": "Core Rulebook"}, {"name": "Gods & Magic"}]
    assert record["license"] == {"name": "OGL", "sections": books}
    jsonschema.validate(record, get_schema("deity.schema.json"))
