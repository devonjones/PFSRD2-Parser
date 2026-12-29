"""Bestiary 1 to 3 dragons: spellcasters and Change Shape (PFSRD2-Parser-7m5a, -znpz, -b0af)."""

import pytest

from pfsrd2.monster_family import _dragon_options_pass, _magma_148_sidebar, _spellcaster_sidebar

_PRIMAL = (
    "To make a primal dragon spellcaster, remove the dragon\u2019s Draconic Frenzy and Draconic "
    "Momentum abilities and give it the spells outlined in its sidebar. You can swap out any "
    "number of these with other primal spells, provided you keep the same number of spells for "
    "each level. You might also want to increase the dragon\u2019s Wisdom or Charisma modifier by "
    "1 or 2 to reflect their mastery of magic."
)
_IMPERIAL = (
    "To make an imperial dragon spellcaster, remove the dragon's Coiling Frenzy and Draconic "
    "Momentum abilities and give them the spells outlined in their sidebar. You can swap any "
    "number of these spells with others from the same tradition, provided you keep the same number "
    "of spells for each level. You might also want to increase the dragon's Intelligence, Wisdom, "
    "or Charisma modifier by 1 or 2 to reflect their mastery of magic."
)
_SHAPE = (
    "The vast majority of them have the following ability, with the tradition trait matching the "
    "dragon's innate spells:"
)


def _age(i, name, kind, spells):
    ranks = [
        {"level": i + 1, "spells": [{"name": f"spell {i}", "links": []}]},
        {"level": i + 1, "cantrips": True, "spells": [{"name": "daze", "links": []}]},
    ]
    block = {"name": spells, "saving_throw": {"dc": 20 + i}, "spell_list": ranks}
    if i:
        block["notes"] = [f"as {('young', 'adult')[i - 1]} {kind.lower()} dragon"]
    return {"name": name, "spells": [block]}


def _page(aonid, kind, rule, text, spells, ages):
    sections = [
        {"name": f"{kind} Dragon Spellcasters", "text": f"{kind} dragons tend to cast these."},
        *[_age(i, age, kind, spells) for i, age in enumerate(ages)],
        {"name": rule, "text": text},
    ]
    return {"aonid": aonid, "sections": sections, "monster_family": {"name": f"Dragon, {kind}"}}


def _brine(aonid=175, kind="Brine"):
    ages = ("Young", "Adult", "Ancient")
    rule = "Primal Dragon Spellcasters"
    return _page(aonid, kind, rule, _PRIMAL, "Primal Prepared Spells", ages)


def _imperial(aonid=231, kind="Underworld", spells="Prepared Arcane Spells"):
    ages = [f"{age} {kind} Dragon" for age in ("Young", "Adult", "Ancient")]
    page = _page(aonid, kind, "Imperial Dragon Spellcasters", _IMPERIAL, spells, ages)
    traits = [{"name": name} for name in ("concentrate", "polymorph", "transmutation")]
    shape = {
        "name": "Change Shape",
        "ability_category": "offensive",
        "action_type": {"name": "One Action"},
        "traits": traits,
    }
    page["sections"].append(
        {"name": "Shape-Changing Dragons", "text": _SHAPE, "abilities": [shape]}
    )
    return page


def _selections(page):
    _dragon_options_pass(page)
    return [c["effects"][0]["selection"] for c in page["monster_family"]["changes"]]


def _names(selection):
    return [option["name"] for option in selection["options"]]


def _spells(option):
    (block,) = [e["item"]["spells"] for e in option["effects"] if "item" in e]
    return [s["name"] for ranks in block["spell_list"] for s in ranks["spells"]]


@pytest.mark.parametrize(
    ("aonid", "kind"),
    [(175, "Brine"), (176, "Cloud"), (177, "Crystal"), (178, "Magma"), (179, "Umbral")],
)
def test_a_primal_dragon_offers_three_ages_and_an_attribute(aonid, kind):
    casters, attribute = _selections(_brine(aonid, kind))
    ages = ("Young", "Adult", "Ancient")
    assert _names(casters) == [f"Spellcaster: {age} {kind} Dragon" for age in ages]
    assert _names(attribute) == ["Wisdom +1", "Wisdom +2", "Charisma +1", "Charisma +2"]
    young, _, ancient = casters["options"]
    assert [e["name"] for e in young["effects"][:2]] == ["Draconic Frenzy", "Draconic Momentum"]
    assert _spells(young) == ["spell 0", "daze"]
    assert _spells(ancient) == ["spell 2", "spell 1", "spell 0", "daze"]
    assert {(s["min"], s["max"]) for s in (casters, attribute)} == {(0, 1)}


def test_an_imperial_dragon_gives_up_coiling_frenzy_and_offers_change_shape():
    page = _imperial()
    casters, shape, attribute = _selections(page)
    for option in casters["options"]:
        assert [e["name"] for e in option["effects"][:2]] == ["Coiling Frenzy", "Draconic Momentum"]
    assert _names(shape) == ["Change Shape"]
    assert (shape["min"], shape["max"]) == (0, 1)
    assert _names(attribute)[::2] == ["Intelligence +1", "Wisdom +1", "Charisma +1"]


@pytest.mark.parametrize(
    ("aonid", "kind", "spells", "tradition", "trait"),
    [
        (227, "Forest", "Primal Prepared Spells", "primal", 134),
        (228, "Sea", "Arcane Prepared Spells", "arcane", 11),
        (229, "Sky", "Divine Prepared Spells", "divine", 48),
        (230, "Sovereign", "Occult Prepared Spells", "occult", 120),
        (231, "Underworld", "Prepared Arcane Spells", "arcane", 11),
    ],
)
def test_change_shape_has_the_trait_of_the_dragons_tradition(aonid, kind, spells, tradition, trait):
    page = _imperial(aonid, kind, spells)
    (option,) = _selections(page)[1]["options"]
    traits = option["effects"][0]["item"]["traits"]
    assert [t["name"] for t in traits] == sorted(
        ["concentrate", "polymorph", "transmutation", tradition]
    )
    (link,) = [t["link"] for t in traits if "link" in t]
    assert (link["name"], link["game-obj"], link["aonid"]) == (tradition, "Traits", trait)
    # The page keeps the ability as printed
    assert len(page["sections"][-1]["abilities"][0]["traits"]) == 3


def test_a_primal_dragon_that_prints_change_shape_fails():
    page = _brine()
    page["sections"].append(_imperial()["sections"][-1])
    with pytest.raises(AssertionError, match="now prints Change Shape"):
        _dragon_options_pass(page)


def test_spell_lists_of_two_traditions_fail():
    page = _imperial()
    page["sections"][1]["spells"][0]["name"] = "Occult Prepared Spells"
    with pytest.raises(ValueError, match="too many values"):
        _dragon_options_pass(page)


def test_spell_lists_of_no_tradition_fail():
    with pytest.raises(ValueError, match="not enough values"):
        _dragon_options_pass(_imperial(spells="Prepared Spells"))


def test_an_imperial_dragon_without_change_shape_fails():
    page = _imperial()
    page["sections"].pop()
    with pytest.raises(AssertionError, match="no longer prints Shape-Changing Dragons"):
        _dragon_options_pass(page)


def test_another_rule_for_change_shape_fails():
    page = _imperial()
    page["sections"][-1]["text"] = "Though it's uncommon, some dragons can take humanoid forms."
    with pytest.raises(AssertionError, match="Dragon, Underworld: "):
        _dragon_options_pass(page)


@pytest.mark.parametrize("make", [_brine, _imperial])
@pytest.mark.parametrize(
    ("printed", "other", "error"),
    [
        ("Draconic Momentum", "Frightful Presence", "new spellcaster wording"),
        ("for each level", "for each rank", "new spellcaster wording"),
        ("Charisma modifier", "Luck modifier", "not attributes"),
        ("by 1 or 2", "by 1", "new spellcaster attribute wording"),
    ],
)
def test_another_rule_for_spellcasters_fails(make, printed, other, error):
    page = make()
    (rule,) = [s for s in page["sections"] if printed in s.get("text", "")]
    rule["text"] = rule["text"].replace(printed, other)
    with pytest.raises(AssertionError, match=error):
        _dragon_options_pass(page)


def test_an_older_age_has_the_younger_ages_rituals_at_its_own_dc():
    """As on the Sky Dragon's page: each age prints a Rituals line of its own."""
    page = _imperial(229, "Sky", "Divine Prepared Spells")
    for i, name in enumerate(("consecrate", "atone", "legend lore")):
        ritual = {"name": name, "links": []}
        page["sections"][i + 1]["spells"].append(
            {
                "name": "Rituals",
                "saving_throw": {"dc": 30 + i},
                "spell_list": [{"spells": [ritual]}],
            }
        )
    casters = _selections(page)[0]
    blocks = [option["effects"][-1]["item"]["spells"] for option in casters["options"]]
    assert {b["name"] for b in blocks} == {"Spellcaster Rituals"}
    assert [b["saving_throw"]["dc"] for b in blocks] == [30, 31, 32]
    found = [{s["name"] for s in b["spell_list"][0]["spells"]} for b in blocks]
    assert found == [
        {"consecrate"},
        {"consecrate", "atone"},
        {"consecrate", "atone", "legend lore"},
    ]


@pytest.mark.parametrize("make", [_brine, _imperial])
def test_an_age_that_is_missing_fails(make):
    page = make()
    del page["sections"][3]
    with pytest.raises(AssertionError, match="spell lists for"):
        _dragon_options_pass(page)


@pytest.mark.parametrize("aonid", [164, 180, 226, 232])
def test_the_pages_next_to_them_offer_nothing(aonid):
    page = {**_imperial(), "aonid": aonid}
    _dragon_options_pass(page)
    assert "changes" not in page["monster_family"]


_BESTIARY = (
    "Each type of {0} dragon features a sidebar on spellcasting dragons of that type. To make a "
    "{0} dragon spellcaster, remove the dragon\u2019s Draconic Frenzy and Draconic Momentum "
    "abilities, and give it the spells outlined in its sidebar. You can swap out any number of "
    "these with other arcane spells, provided you keep the same number of spells for each level. "
    "You might also want to increase the dragon\u2019s {1} modifier by 1 or 2 to reflect its "
    "mastery of magic."
)
_BESTIARY_SHAPE = (
    "Some dragons can take humanoid form, allowing them to infiltrate settlements or influence "
    "others without revealing their true nature. They gain the following ability:"
)
_DIVINE = " Unlike most dragons, they cast divine spells instead of arcane."
_CHROMATIC = {"Black": 127, "Blue": 130, "Green": 133, "Red": 136, "White": 139}
_METALLIC = {"Brass": 142, "Bronze": 145, "Copper": 148, "Gold": 151, "Silver": 154}
_BESTIARY_DRAGONS = list(enumerate([*_CHROMATIC, *_METALLIC], 165))


def _sidebar_html(kind, ages):
    tradition, note = ("Divine", _DIVINE) if kind in ("Gold", "Silver") else ("Arcane", "")
    html = (
        '<html><body><div id="main"><h1 class="title">A dragon</h1>text\n'
        '<h3 class="title">\n<img alt="Sidebar - Advice and Rules" src="x.png">\n'
        f"{kind} Dragon Spellcasters</h3>\n{kind} dragon spellcasters tend to cast the following "
        f"spells.{note}<br>\n"
    )
    for i, age in enumerate(("Young", "Adult", "Ancient")[:ages]):
        plus = f"As {('young', 'adult')[i - 1]} {kind.lower()} dragon, plus " if i else ""
        html += (
            f"<br>\n<b>\n{age} {kind} Dragon</b>\n<br>\n<b>\n{tradition} Prepared Spells</b>\n "
            f"DC {25 + i}, attack +{18 + i}; {plus}<b>\n{i + 3}th</b>\n "
            f'<a href="Spells.aspx?ID={100 + i}">\n<i>\nspell {i}</i>\n</a>\n; '
            f'<b>\nCantrips ({i + 3}th)</b>\n <a href="Spells.aspx?ID=61">\n<i>\ndaze</i>\n</a>\n'
        )
    return html + '<h2 class="title">Dragon</h2>Lore of every dragon.</div></body></html>'


def _bestiary(tmp_path, aonid, kind, edit=lambda html, ages: html):
    """The family page as parsed, and the path of the page it was parsed from."""
    group = "Chromatic" if kind in _CHROMATIC else "Metallic"
    attributes = "Intelligence or Charisma"
    if group == "Metallic":
        attributes = "Intelligence, Wisdom, or Charisma"
    page = _imperial(aonid, kind)
    shape = page["sections"][-1]
    shape["text"] = _BESTIARY_SHAPE
    shape["abilities"][0]["traits"].insert(0, {"name": "arcane"})
    rule = {
        "name": f"{group} Dragon Spellcasters",
        "text": _BESTIARY.format(group.lower(), attributes),
    }
    page["sections"] = [shape, rule]
    (tmp_path / "Monsters").mkdir()
    (tmp_path / "MonsterFamilies").mkdir()
    young = {**_CHROMATIC, **_METALLIC}[kind]
    for ages in (1, 2, 3):
        html = edit(_sidebar_html(kind, ages), ages)
        (tmp_path / "Monsters" / f"Monsters.aspx.ID_{young + ages - 1}.html").write_text(html)
    return page, str(tmp_path / "MonsterFamilies" / f"MonsterFamilies.aspx.ID_{aonid}.html")


def _bestiary_selections(page, filename):
    _dragon_options_pass(page, _spellcaster_sidebar(page, filename))
    return [c["effects"][0]["selection"] for c in page["monster_family"]["changes"]]


@pytest.mark.parametrize(("aonid", "kind"), _BESTIARY_DRAGONS)
def test_a_bestiary_dragon_offers_the_lists_of_its_creatures_sidebar(tmp_path, aonid, kind):
    page, filename = _bestiary(tmp_path, aonid, kind)
    casters, shape, attribute = _bestiary_selections(page, filename)
    ages = ("Young", "Adult", "Ancient")
    assert _names(casters) == [f"Spellcaster: {age} {kind} Dragon" for age in ages]
    young, _, ancient = casters["options"]
    assert [e["name"] for e in young["effects"][:2]] == ["Draconic Frenzy", "Draconic Momentum"]
    assert _spells(young) == ["spell 0", "daze"]
    assert _spells(ancient) == ["spell 2", "spell 1", "spell 0", "daze"]
    block = ancient["effects"][-1]["item"]["spells"]
    assert (block["saving_throw"]["dc"], block["spell_attack"]) == (27, 20)
    names = ["Intelligence", "Charisma"]
    if kind in _METALLIC:
        names.insert(1, "Wisdom")
    assert _names(attribute) == [f"{name} +{value}" for name in names for value in (1, 2)]
    # One Change Shape is printed for them all, with the arcane trait
    assert _names(shape) == ["Change Shape"]
    traits = shape["options"][0]["effects"][0]["item"]["traits"]
    assert [t["name"] for t in traits] == ["arcane", "concentrate", "polymorph", "transmutation"]


def test_the_sidebars_spells_link_to_spells(tmp_path):
    page, filename = _bestiary(tmp_path, 165, "Black")
    ancient = _bestiary_selections(page, filename)[0]["options"][-1]
    ranks = ancient["effects"][-1]["item"]["spells"]["spell_list"]
    links = [link for rank in ranks for spell in rank["spells"] for link in spell["links"]]
    assert [(link["game-obj"], link["aonid"]) for link in links] == [
        ("Spells", 102),
        ("Spells", 101),
        ("Spells", 100),
        ("Spells", 61),
    ]


@pytest.mark.parametrize(("aonid", "kind"), _BESTIARY_DRAGONS)
def test_gold_and_silver_dragons_cast_divine_spells(tmp_path, aonid, kind):
    page, filename = _bestiary(tmp_path, aonid, kind)
    casters = _bestiary_selections(page, filename)[0]
    divine = kind in ("Gold", "Silver")
    names = {option["effects"][-1]["item"]["spells"]["name"] for option in casters["options"]}
    assert names == {"Divine Prepared Spells" if divine else "Arcane Prepared Spells"}
    assert casters["description"].endswith(_DIVINE) == divine


def test_the_family_page_does_not_get_the_sidebar(tmp_path):
    page, filename = _bestiary(tmp_path, 165, "Black")
    before = [s["name"] for s in page["sections"]]
    _bestiary_selections(page, filename)
    assert [s["name"] for s in page["sections"]] == before


@pytest.mark.parametrize("changed", [1, 2, 3])
def test_a_sidebar_changed_on_one_page_only_fails(tmp_path, changed):
    def edit(html, ages):
        return html.replace("spell 0", "spell 9") if ages == changed else html

    page, filename = _bestiary(tmp_path, 165, "Black", edit)
    with pytest.raises(AssertionError, match="not the start of the sidebar"):
        _spellcaster_sidebar(page, filename)


@pytest.mark.parametrize(
    ("printed", "other", "error"),
    [
        ("Black Dragon Spellcasters", "Blue Dragon Spellcasters", "0 sidebars named"),
        ("</h3>\n", "</h3>\nx<h3>Black Dragon Spellcasters</h3>\n", "2 sidebars named"),
        ("following spells.", "following spells. They sing.", "the sidebar says"),
        ("daze</i>\n</a>\n", "daze</i>\n</a>\n<br>\n<br>\nThey sing.", "also says"),
    ],
)
def test_another_sidebar_fails(tmp_path, printed, other, error):
    def edit(html, ages):
        assert printed in html
        return html.replace(printed, other)

    page, filename = _bestiary(tmp_path, 165, "Black", edit)
    with pytest.raises(AssertionError, match=error):
        _spellcaster_sidebar(page, filename)


def test_a_sidebar_without_the_ancient_dragon_fails(tmp_path):
    def edit(html, ages):
        return _sidebar_html("Black", min(ages, 2))

    page, filename = _bestiary(tmp_path, 165, "Black", edit)
    with pytest.raises(AssertionError, match="spell lists for"):
        _bestiary_selections(page, filename)


def test_a_bestiary_dragon_with_another_rule_for_change_shape_fails(tmp_path):
    page, filename = _bestiary(tmp_path, 165, "Black")
    page["sections"][0]["text"] = _SHAPE
    with pytest.raises(AssertionError, match="Dragon, Black: "):
        _bestiary_selections(page, filename)


def test_a_page_without_a_sidebar_elsewhere_reads_no_other_page():
    assert _spellcaster_sidebar(_brine(), "no such file") == []


_MAGMA_RULE = (
    "To make a magma dragon spellcaster, remove the dragon&rsquo;s Draconic Frenzy and draconic "
    "momentum abilities and give it the following spells. You can swap out any number of these "
    "with other primal spells, provided you keep the same number of spells for each level. You "
    "might also want to increase the dragon&rsquo;s Wisdom or Charisma modifier by 1 or 2 to "
    "reflect its mastery of magic."
)
# As printed: rank -> spells. The older two ages' cantrips have a rank and no names.
_MAGMA_LISTS = {
    "Young": ("DC 28, attack +20; ", {"4th": ["stoneskin", "wall of fire"], "5th": ["light"]}),
    "Adult": (
        "DC 33, attack +25; As young magma dragon, plus ",
        {"6th": ["chain lightning", "true seeing"], "4th": ["solid fog"], "7th": []},
    ),
    "Ancient": (
        "DC 42, attack +34; As adult magma dragon, plus ",
        {"8th": ["wind walk"], "6th": ["flesh to stone"], "9th": []},
    ),
}


def _magma_html():
    html = f'<div><h3 class="title"><img> Magma Dragon Spellcasters</h3>{_MAGMA_RULE} <br><br>'
    for age, (start, ranks) in _MAGMA_LISTS.items():
        html += f" <b>{age} Magma Dragon</b> <br> <b>Primal Prepared Spells</b> {start}"
        *_, cantrips = ranks
        html += "; ".join(
            f"<b>{f'Cantrips ({rank})' if rank == cantrips else rank}</b> "
            + ", ".join(f'<a href="Spells.aspx?ID=9"><i>{spell}</i></a>' for spell in spells)
            for rank, spells in ranks.items()
        )
        html += " <br><br>"
    # The page goes on with a copy of the family page, which has the other book's lists
    return html + (
        '<h2 class="title">All Monsters in "<a>Dragon, Magma</a>"</h2><h2>Dragon, Primal</h2>'
        "<h3>Magma Dragon Spellcasters</h3>Magma dragon spellcasters tend to cast these.</div>"
    )


def _magma(tmp_path, edit=lambda html, aonid: html):
    for kind in ("Monsters", "MonsterFamilies"):
        (tmp_path / kind).mkdir()
    for aonid in (631, 632, 633):
        html = edit(_magma_html(), aonid)
        (tmp_path / "Monsters" / f"Monsters.aspx.ID_{aonid}.html").write_text(html)
    filename = str(tmp_path / "MonsterFamilies" / "MonsterFamilies.aspx.ID_178.html")
    page = _brine(178, "Magma")
    return page, _magma_148_sidebar(page, filename)


def test_a_magma_dragon_offers_the_lists_of_both_books(tmp_path):
    alone = _selections(_brine(178, "Magma"))
    page, sidebar = _magma(tmp_path)
    sections = [s["name"] for s in page["sections"]]
    _dragon_options_pass(page, magma_148=sidebar)
    casters, attribute = [c["effects"][0]["selection"] for c in page["monster_family"]["changes"]]
    # Bestiary 2's come first and are as before, so a saved pick still finds its option
    assert casters["options"][:3] == alone[0]["options"]
    assert attribute == alone[1]
    young, adult, ancient = casters["options"][3:]
    assert [option["name"] for option in (young, adult, ancient)] == [
        f"Spellcaster: {age} Magma Dragon (Pathfinder #148)"
        for age in ("Young", "Adult", "Ancient")
    ]
    for option in (young, adult, ancient):
        assert [e["name"] for e in option["effects"][:2]] == [
            "Draconic Frenzy",
            "Draconic Momentum",
        ]
    assert [s["name"] for s in page["sections"]] == sections


def test_the_other_books_lists_add_up(tmp_path):
    page, sidebar = _magma(tmp_path)
    _dragon_options_pass(page, magma_148=sidebar)
    casters = page["monster_family"]["changes"][0]["effects"][0]["selection"]
    lists = []
    for option in casters["options"][3:]:
        block = option["effects"][-1]["item"]["spells"]
        ranks = [(r["level_text"], [s["name"] for s in r["spells"]]) for r in block["spell_list"]]
        lists.append((block["saving_throw"]["dc"], block["spell_attack"], dict(ranks)))
        assert len(dict(ranks)) == len(ranks)
    fourth = ["stoneskin", "wall of fire", "solid fog"]
    assert lists == [
        (28, 20, {"4th": fourth[:2], "(5th)": ["light"]}),
        (33, 25, {"6th": ["chain lightning", "true seeing"], "4th": fourth, "(7th)": ["light"]}),
        (
            42,
            34,
            {
                "8th": ["wind walk"],
                "6th": ["chain lightning", "true seeing", "flesh to stone"],
                "4th": fourth,
                "(9th)": ["light"],
            },
        ),
    ]


@pytest.mark.parametrize(
    ("printed", "other", "error"),
    [
        ("Wisdom or Charisma", "Charisma", "the sidebar says"),
        ("<b>Cantrips (7th)</b> ", "<b>Cantrips (7th)</b> <i>daze</i>", "now names its cantrips"),
        ("; <b>Cantrips (9th)</b> ", "", "cantrips for 2 ages"),
        ("<h3 ", "<h3>Magma Dragon Spellcasters</h3>x<h3 ", "2 sidebars named"),
        ("All Monsters in", "Monsters in", "2 sidebars named"),
        ('<h3 class="title"><img> Magma', "<h3>Lava", "0 sidebars named"),
    ],
)
def test_another_magma_sidebar_fails(tmp_path, printed, other, error):
    def edit(html, aonid):
        assert html.count(printed) == 1
        return html.replace(printed, other)

    with pytest.raises(AssertionError, match=error):
        _magma(tmp_path, edit)


@pytest.mark.parametrize("changed", [631, 632, 633])
def test_a_magma_sidebar_changed_on_one_page_only_fails(tmp_path, changed):
    def edit(html, aonid):
        return html.replace("solid fog", "ice storm") if aonid == changed else html

    with pytest.raises(AssertionError, match="not the sidebar on"):
        _magma(tmp_path, edit)


def test_both_books_must_remove_the_same_abilities(tmp_path):
    page, sidebar = _magma(tmp_path)
    page["sections"][-1]["text"] = _PRIMAL.replace("Draconic Frenzy", "Coiling Frenzy")
    with pytest.raises(AssertionError, match="#148 doesn't remove Coiling Frenzy"):
        _dragon_options_pass(page, magma_148=sidebar)


def test_no_other_dragon_has_another_books_lists():
    assert _magma_148_sidebar(_brine(177, "Crystal"), "no such file") is None
