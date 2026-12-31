"""The ravener spellcaster and the divine warden's deity, as picks.

Both add spells: a ravener's to a rank of the dragon's own list, a warden's in
blocks of their own.
"""

import re

from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.enrichment.change_extractor import name_filter, trait_item
from pfsrd2.family_effects import (
    OFFENSE,
    Pick,
    add_ability,
    add_item,
    add_spells,
    assert_printed,
    bare_ability,
    by_level,
    fill,
    line_effects,
    one_own_ability,
    removes,
    replace,
    reword_own,
)
from pfsrd2.family_spells import RANKS, rank_list, spell_item
from universal.creatures import (
    parse_save_dc,
    universal_handle_range,
    universal_handle_save_dc,
)
from universal.universal import build_object, page_link, walk_sections

_AUTOMATIC = CATEGORY_TARGETS["automatic"]
_TRAITS = "$.creature_type.traits"

# A condition has no "or" and the engine passes over a target that isn't there, so a ravener's
# effects come once for each kind of spells that a dragon casts from ranks
_KINDS = tuple(
    f"{OFFENSE}{name_filter(f'{kind} Spells', 'spells.spell_type')}"
    for kind in ("Prepared", "Spontaneous")
)
_CASTER = "Instead of gaining the vicious criticals ability, a ravener spellcaster gains"
_SPELLS = "consider the following spells to fill in the new slots"
_RANK_LINE = re.compile(r"^\* (?:\*\*(\w+)\*\* )?(.+)$", re.MULTILINE)
# (rank, the spells). Bestiary 2 p. 223
_LEGACY_SPELLS = (
    (10, ("wish",)),
    (9, ("power word kill", "telepathic demand", "weird")),
    (8, ("disappearance", "maze", "mind blank")),
    (7, ("contingency", "energy aegis", "spell turning")),
)
# Monster Core 2 p. 271
_REMASTERED_SPELLS = (
    (10, ("manifestation",)),
    (9, ("massacre", "seize soul", "telepathic demand")),
    (8, ("disappearance", "hidden mind", "quandary")),
    (7, ("energy aegis", "execute", "spell riposte")),
)
# Player Core and Player Core 2
_TRADITIONS = {
    "manifestation": ("arcane, divine, occult, primal",),
    "massacre": ("arcane, divine, primal",),
    "seize soul": ("divine, occult",),
    "telepathic demand": ("arcane, divine, occult",),
    "disappearance": ("arcane, occult",),
    "hidden mind": ("arcane, occult",),
    "quandary": ("arcane, occult",),
    "energy aegis": ("arcane, divine, occult, primal",),
    "execute": ("divine, primal",),
    "spell riposte": ("arcane, divine, occult",),
}


def _spellcaster(struct, name):
    rank = "level" if struct["edition"] == "legacy" else "rank"
    assert_printed(struct, f"Either way, increase its cantrip {rank} by 1.")
    target, _ = one_own_ability(struct, "Vicious Criticals")
    effects = [
        {**removes(target, "Vicious Criticals"), "conditional": f"{kind} != null"}
        for kind in _KINDS
    ]
    for kind in _KINDS:
        # The highest first, so that no rank is raised twice. The engine's filter reads no
        # true or false, so not `cantrips`; only cantrips have their rank in brackets
        for level in range(9, 0, -1):
            cantrips = f"{kind}.spells.spell_list{_of_rank(f'({RANKS[level]})')}"
            effects += [
                replace(f"{cantrips}.level", level + 1),
                replace(f"{cantrips}.level_text", f"({RANKS[level + 1]})"),
            ]
    return {"name": name, "effects": effects}


def _of_rank(level_text):
    return name_filter(level_text, "level_text")


def _listed_spells(struct):
    """((rank, spells), ...) and the links of the page's list."""
    (section,) = [s for s in walk_sections(struct["sections"]) if _SPELLS in s.get("text", "")]
    ranks = {text: rank for rank, text in RANKS.items()}
    listed = tuple(
        (ranks.get(text), tuple(line.strip("*").split("*, *")))
        for text, line in _RANK_LINE.findall(section["text"])
    )
    return listed, section["links"]


def _ravener_spell(struct, offered):
    label, name, level = offered
    printed, links = _listed_spells(struct)
    expected = _LEGACY_SPELLS if struct["edition"] == "legacy" else _REMASTERED_SPELLS
    assert printed == expected, f"{struct['name']}: the page's spells are {printed}"
    effects = []
    for kind in _KINDS:
        spells = f"{kind}.spells.spell_list"
        rank = f"{spells}{_of_rank(RANKS[level])}"
        has_no_rank = f"{kind} != null && {rank} == null"
        effects += [
            add_item(spells, rank_list(level, []), conditional=has_no_rank),
            add_item(f"{rank}.spells", spell_item(name, links)),
        ]
    return {"name": label, "effects": effects}


def _ravener(ranks, traditions, notes):
    """`traditions`: what each option's name says after the rank."""
    return (
        Pick(
            _CASTER,
            ("Ravener spellcaster",),
            "Takes away Vicious Criticals and raises the cantrip rank by 1, to 10 at most. Choose "
            "its new spells in the next pick. This does nothing on a dragon without prepared or "
            "spontaneous spells.",
            option=_spellcaster,
        ),
        Pick(
            _SPELLS,
            tuple(
                (f"{name} ({'; '.join((RANKS[rank], *traditions.get(name, ())))})", name, rank)
                for rank, names in ranks
                for name in names
            ),
            "For a ravener spellcaster. If the dragon had two spells of its highest rank, add one "
            "more of that rank and two of the next. If it had three, add three of the next. Add "
            "only a single 10th-rank spell. A rank that the dragon lacks is made. This does "
            f"nothing on a dragon without prepared or spontaneous spells.{notes}",
            most=3,
            option=_ravener_spell,
        ),
    )


_DESTRUCTION = f"{_AUTOMATIC}{name_filter('Divine Destruction')}"
_DESTRUCTION_DC = f"{_DESTRUCTION}.saving_throw[*].dc"
# Not print's "Divine Innate Spells": a golem has a block of that name itself, and a
# picked deity takes the cantrip pick's block away by its name
_INNATE = "Divine Warden Innate Spells"
_DOMAIN = "Divine Warden Domain Spells"


def _destruction_dc(target, less=""):
    return {"target": target, "operation": "fill", "value_from": f"{_DESTRUCTION_DC} | max{less}"}


def _destruction(struct):
    _, ability = one_own_ability(struct, "Divine Destruction")
    # The new spells and Mask of Fate read its DC
    assert len(ability.get("saving_throw", ())) == 1, f"{struct['name']}: Divine Destruction's save"
    return ability


def _add_block(spells):
    # Not add_items, which reads no condition: every level would get the first block
    return {**add_spells(spells), "operation": "add_item"}


def _spell_block(struct, name, spell_type, build):
    """Spells at half the warden's level, rounded up, with Divine Destruction's DC."""
    _destruction(struct)

    def block(level):
        keys = {
            "spell_tradition": "Divine",
            "spell_type": spell_type,
            "saving_throw": universal_handle_save_dc("DC"),
            **build(level, min(max((level + 1) // 2, 1), 10)),
        }
        return build_object("stat_block_section", "spells", name, keys)

    dc = f"{OFFENSE}{name_filter(name)}.spells.saving_throw.dc"
    return [*by_level(_add_block, block), _destruction_dc(dc)]


def _no_innate_spells(struct):
    """Take away what a new cantrip block replaces: the printed rule and the cantrip pick's block."""
    target, _ = one_own_ability(struct, "Divine Innate Spells")
    return [
        {**removes(held, name), "conditional": f"{held}{name_filter(name)} != null"}
        for held, name in ((target, "Divine Innate Spells"), (OFFENSE, _INNATE))
    ]


def _innate_spells(struct, cantrip):
    _, rule = one_own_ability(struct, "Divine Innate Spells")
    spell = spell_item(cantrip, rule["links"])
    effects = [
        *_no_innate_spells(struct),
        *_spell_block(
            struct,
            _INNATE,
            "Innate Spells",
            lambda _level, rank: {"spell_list": [rank_list(rank, [spell], cantrips=True)]},
        ),
    ]
    if cantrip == "divine lance":
        attack = f"{OFFENSE}{name_filter(_INNATE)}.spells.spell_attack"
        effects.append(_destruction_dc(attack, less=" - 8"))
    return effects


def _assert_domain_rule(struct):
    assert_printed(
        struct,
        "If the divine warden is at least 10th level, it also gains the advanced domain spells for "
        "its chosen domains, and its focus pool increases to 2 Focus Points.",
    )


def _domain_spells(struct, basic, advanced):
    """`basic`, `advanced`: (spell, aonid) for each of the two domains."""
    _assert_domain_rule(struct)

    def build(level, rank):
        known = basic + advanced if level >= 10 else basic
        spells = [spell_item(name, [page_link(name, "Spells", aonid)]) for name, aonid in known]
        return {"focus_points": 2 if level >= 10 else 1, "spell_list": [rank_list(rank, spells)]}

    return _spell_block(struct, _DOMAIN, "Cleric Domain Spells", build)


def _names_weapon(struct, weapon):
    """(the path of the ability Faithful Weapon, its text with the weapon named)."""
    wields = "always wields its patron deity's favored weapon"
    reworded = reword_own(
        struct, "Faithful Weapon", "text", f"{wields}.", f"{wields}, in this case {weapon}."
    )
    return reworded["target"].removesuffix(".text"), reworded["value"]


def _faithful_weapon(struct, weapon, aonid):
    held, text = _names_weapon(struct, f"a {weapon}")
    return [
        replace(f"{held}.text", text),
        add_item(f"{held}.links", page_link(weapon, "Weapons", aonid)),
    ]


def _font(struct, energy):
    assert_printed(
        struct,
        "This damage is either positive or negative, determined by the patron deity's divine font",
    )
    # The enrichment store gives the damage: a new store has none yet
    damage = _destruction(struct).get("damage", [{}])
    assert [d.get("damage_type") for d in damage] == [None], f"{struct['name']}: {damage}"
    traits = f"{_DESTRUCTION}.traits"
    damage_type = f"{_DESTRUCTION}.damage[*].damage_type"
    other = {"Positive": "Negative", "Negative": "Positive"}[energy]
    return [
        # After the other pick, a deity's font takes the place of the one chosen there
        *(
            {**removes(traits, name), "conditional": f"{traits}{name_filter(name)} != null"}
            for name in (energy, other)
        ),
        add_item(traits, trait_item(energy)),
        fill(damage_type, energy.lower()),
        replace(damage_type, energy.lower()),
    ]


def _font_option(struct, energy):
    return {"name": energy, "effects": _font(struct, energy)}


def _cantrip_option(struct, cantrip):
    assert_printed(
        struct,
        "A divine warden whose patron deity has any alignment components gains *divine lance* as "
        "an innate cantrip. A divine warden with a neutral patron deity instead gains *daze* as an "
        "innate cantrip.",
    )
    return {"name": cantrip, "effects": _innate_spells(struct, cantrip)}


# Bestiary 3 p. 73
def _nethys(struct, name):
    line_effects(struct, "Its alignment changes to match that of its patron deity.")
    neutral = f"{_TRAITS}{name_filter('Neutral')} == null"
    effects = [
        replace("$.creature_type.alignment", "Neutral"),
        *(
            {**removes(_TRAITS, part), "conditional": f"{_TRAITS}{name_filter(part)} != null"}
            for part in ("Lawful", "Chaotic", "Good", "Evil")
        ),
        add_item(_TRAITS, trait_item("Neutral"), conditional=neutral),
        *_font(struct, "Negative"),
        *_innate_spells(struct, "daze"),
        *_domain_spells(
            struct,
            (("cry of destruction", 410), ("protector's sacrifice", 441)),
            (("destructive aura", 415), ("protector's sphere", 442)),
        ),
        *_faithful_weapon(struct, "staff", 12),
    ]
    return {"name": name, "effects": effects}


# Monster Core 2 p. 115
def _pharasma(struct, name):
    assert_printed(struct, "A divine warden gains *divine lance* as an innate cantrip.")
    worshipper = "a divine effect from a divine warden of Pharasma or worshipper of Pharasma"
    mask = bare_ability(
        "Mask of Fate",
        "offensive",
        action_type=build_object("stat_block_section", "action_type", "Two Actions"),
        traits=[trait_item("Divine"), trait_item("Misfortune")],
        text="The divine warden of Pharasma peers at a single creature within 60 feet through the "
        "eyes of its mask to alter its destiny. The target must attempt a Will save.",
        critical_success="The target is unaffected.",
        success="The target takes a –1 status penalty to the next saving throw it attempts within "
        f"the next minute against {worshipper}.",
        failure="For the next saving throw the target attempts within the next minute against "
        f"{worshipper}, it rolls twice and takes the worse result.",
        critical_failure="As failure, but the misfortune effect applies to all applicable saving "
        "throws.",
        range={**universal_handle_range("60 feet"), "text": "within 60 feet"},
        links=[page_link("Pharasma", "Deities", 290)],
        saving_throw=[parse_save_dc("Will save")],
    )
    dc = f"{OFFENSE}{name_filter('Mask of Fate')}.ability.saving_throw[*].dc"
    effects = [
        *_innate_spells(struct, "divine lance"),
        *_domain_spells(
            struct,
            (("death's call", 1792), ("healer's blessing", 1808)),
            (("eradicate undeath", 1793), ("rebuke death", 1809)),
        ),
        *_faithful_weapon(struct, "dagger", 358),
        add_ability(mask, OFFENSE),
        _destruction_dc(dc),
    ]
    return {"name": name, "effects": effects}


_ANOTHER = "Another deity"
# Entry ids. Print gives these philosophies no domains, divine font or favored weapon
_NOTHING_TO_TAKE = {
    # legacy
    "9d4470ac-7283-4ada-ad1a-0c89cb8f4ef9": "Atheism",
    "5eb58bf7-007c-48b1-b404-f56cb7b1ec9c": "Esoteric Order of the Palatine Eye",
    "4c8ee0e1-5833-4609-90f5-2c2e98afad9b": "God Calling",
    "d0b09b0d-78cb-4b37-a6b9-acced7a6b890": "Green Faith",
    "7a089561-5e88-427d-a2e4-1df6497fbd33": "Laws of Mortality",
    "13184370-9ebc-49a3-8d37-40de718f8763": "Prophecies of Kalistrade",
    "dc5dedbe-4943-4528-920c-77c4a4b943af": "Sangpotshi",
    "ef285dd1-4385-4254-a05f-cd62e950f581": "Shoanti Animism",
    "4b5b357a-0799-4b01-a125-0c19b22fabf1": "Whispering Way",
    # remastered
    "61a71be0-54a9-48be-8429-3ef946bfa41c": "Atheism",
    "036a2796-175e-4854-a702-480d92d413b7": "Laws of Mortality",
    "686ea284-6690-4711-bd3e-c1db81ecf551": "Prophecies of Kalistrade",
    "7ff5046e-99e7-4cf0-b5f6-990748366204": "Whispering Way",
}


def _select(struct, words):
    """(id, options) of the page's own select. The id is what saved picks and `replaces` name."""
    found = [
        (f"c{i}/e{j}", e["selection"]["options"])
        for i, change in enumerate(struct["monster_family"]["changes"])
        for j, e in enumerate(change.get("effects", []))
        if words in change["text"] and e["operation"] == "select"
    ]
    assert len(found) == 1, f"{struct['name']}: {len(found)} selects say {words!r}"
    return found[0]


def _sanctification_part(struct):
    id_, options = _select(struct, "gaining the holy or unholy traits as preferred by their deity")
    effects = {o["name"].lower(): o["effects"] for o in options}
    assert set(effects) == {"holy", "unholy"}, f"{struct['name']}: sanctified as {set(effects)}"
    return {"replaces": [id_], "effects": effects}


def _cantrip_part(struct, neutral=None):
    _destruction(struct)
    _, rule = one_own_ability(struct, "Divine Innate Spells")
    cantrips = {"spell": "divine lance", **({"neutral": neutral} if neutral else {})}
    return {
        "effects": _no_innate_spells(struct),
        "name": _INNATE,
        "spell_type": "Innate Spells",
        "dc": f"{_DESTRUCTION_DC} | max",
        "attack": f"{_DESTRUCTION_DC} | max - 8",
        **{key: spell_item(name, rule["links"])["links"][0] for key, name in cantrips.items()},
    }


def _domains_part(struct):
    assert_printed(struct, "The divine warden selects two of its patron deity's domains.")
    assert_printed(struct, "The divine warden has a focus pool of 1 Focus Point.")
    _assert_domain_rule(struct)
    return {
        "count": 2,
        "name": _DOMAIN,
        "spell_type": "Cleric Domain Spells",
        "focus_points": 1,
        "advanced": {"level": 10, "focus_points": 2},
        "dc": f"{_DESTRUCTION_DC} | max",
    }


def _another_deity(struct, name, parts):
    """Any published deity: the engine reads its record, `parts` says what this page takes.

    The shape is in 521-engine docs/design/07-pf2e-integration.md, under choose_deity.
    """
    weapon, text = _names_weapon(struct, "{weapon}")
    choose = {
        # The edition that the list opens on; the other is allowed
        "from": {"type": "deity", "edition": struct["edition"]},
        "except": list(_NOTHING_TO_TAKE),
        "parts": {
            **parts,
            "domains": _domains_part(struct),
            "weapon": {"target": weapon, "text": text},
        },
    }
    return {"name": name, "choose_deity": choose}


def _legacy_patron(struct, name):
    if name != _ANOTHER:
        return _nethys(struct, name)
    line_effects(struct, "Its alignment changes to match that of its patron deity.")
    words = ("Lawful", "Neutral", "Chaotic", "Good", "Evil")
    font, _ = _select(struct, _FONT_RULE)
    cantrip, _ = _select(struct, _CANTRIP_RULE)
    parts = {
        "alignment": {"traits": [trait_item(word) for word in words]},
        "font": {
            "replaces": [font],
            "effects": {"heal": _font(struct, "Positive"), "harm": _font(struct, "Negative")},
        },
        "cantrip": {"replaces": [cantrip], **_cantrip_part(struct, neutral="daze")},
    }
    return _another_deity(struct, name, parts)


def _remastered_patron(struct, name):
    if name != _ANOTHER:
        return _pharasma(struct, name)
    parts = {"sanctification": _sanctification_part(struct), "cantrip": _cantrip_part(struct)}
    return _another_deity(struct, name, parts)


_FONT_RULE = "determined by the patron deity's divine font"
_CANTRIP_RULE = "whose patron deity has any alignment components gains *divine lance*"
_NO_STRIKE = (
    "Faithful Weapon names the favored weapon, but no Strike is added: print gives no attack bonus "
    "or damage for a construct that becomes a divine warden, only for its own sample."
)
_SPELL_NUMBERS = (
    "The spells are at half the warden's level, rounded up, and use Divine Destruction's DC{}. If "
    "the construct had DCs of its own, that is the highest of them, which is our reading."
)
_ADVANCED = "From level 10 it also has the advanced spells, {}, and 2 Focus Points."

# Family aonid -> its picks
CASTER_PICKS = {
    # Bestiary 2 p. 223
    148: _ravener(_LEGACY_SPELLS, {}, ""),
    # Monster Core 2 p. 271
    617: _ravener(
        _REMASTERED_SPELLS,
        _TRADITIONS,
        " The spells should come from the same tradition as the original dragon's.",
    ),
    # Bestiary 3 p. 72-73
    279: (
        Pick(
            _FONT_RULE,
            ("Positive", "Negative"),
            "The patron deity's divine font: the damage type and the trait of Divine Destruction. "
            "Leave this empty if you choose a deity below, whose font would replace it.",
            most=1,
            option=_font_option,
        ),
        Pick(
            _CANTRIP_RULE,
            ("divine lance", "daze"),
            "Divine lance if the patron deity's alignment has any component, daze if the deity is "
            f"neutral. {_SPELL_NUMBERS.format(' (for divine lance, an attack of that less 8)')} "
            "Leave this empty if you choose a deity below, whose cantrip would replace it.",
            most=1,
            option=_cantrip_option,
        ),
        Pick(
            "This deity is the divine warden's patron deity.",
            ("Nethys", _ANOTHER),
            "Nethys is the deity of print's sample warden, neutral, with negative energy, daze and "
            "the spells of the destruction and protection domains. "
            f"{_ADVANCED.format("destructive aura and protector's sphere")} "
            "Another deity is any other: the warden takes its alignment, divine font, cantrip, "
            "two of its domains and its favored weapon. "
            "The deity wins over a divine font or cantrip picked above. "
            f"{_SPELL_NUMBERS.format(' (for divine lance, an attack of that less 8)')} "
            f"{_NO_STRIKE}",
            most=1,
            option=_legacy_patron,
        ),
    ),
    # Monster Core 2 p. 114-115
    581: (
        Pick(
            "This deity is the divine warden's patron deity.",
            ("Pharasma", _ANOTHER),
            "Pharasma is the deity of print's sample warden, with divine lance, the spells of the "
            "death and healing domains, and Mask of Fate. "
            f"{_ADVANCED.format('eradicate undeath and rebuke death')} "
            "Another deity is any other: the warden takes its sanctification, two of its domains "
            "and its favored weapon, with divine lance. Its sanctification wins over one picked "
            f"above. {_SPELL_NUMBERS.format(', with an attack of that less 8')} "
            f"The same goes for Mask of Fate's DC. {_NO_STRIKE}",
            most=1,
            option=_remastered_patron,
        ),
    ),
}

_RAVENER = {
    "Darkvision",
    "Soulsense",
    "Cowering Fear",
    "Soul Ward",
    "Consume Soul",
    "Discorporate",
    "Vicious Criticals",
}
_WARDEN = {
    "Divine Destruction",
    "Divine Innate Spells",
    "Divine Domain Spells",
    "Faith Bound",
    "Faithful Weapon",
    "Instrument of Faith",
}
# What every member has
CASTER_NOT_OFFERED = {
    148: _RAVENER | {"Negative Healing", "Ravenous Breath"},
    617: _RAVENER | {"Void Healing", "Void Breath"},
    279: _WARDEN,
    581: _WARDEN,
}
