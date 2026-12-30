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
from pfsrd2.family_spells import RANKS, page_link, rank_list, spell_item
from universal.creatures import universal_handle_range
from universal.universal import build_object, walk_sections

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
_RANK_LINE = re.compile(r"^\* \*\*(\w+)\*\* (.+)$", re.MULTILINE)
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
    listed = []
    for text, line in _RANK_LINE.findall(section["text"]):
        names = tuple(line.strip("*").split("*, *"))
        assert line == ", ".join(f"*{n}*" for n in names), f"{struct['name']}: {text} is {line!r}"
        listed.append((ranks[text], names))
    return tuple(listed), section["links"]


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
# Not print's "Divine Innate Spells": a golem has a block of that name itself, and the sample
# deity takes the cantrip pick's block away by its name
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
        save = {"type": "stat_block_section", "subtype": "save_dc", "text": "DC"}
        keys = {
            "spell_tradition": "Divine",
            "spell_type": spell_type,
            "saving_throw": save,
            **build(level, min(max((level + 1) // 2, 1), 10)),
        }
        return build_object("stat_block_section", "spells", name, keys)

    dc = f"{OFFENSE}{name_filter(name)}.spells.saving_throw.dc"
    return [*by_level(_add_block, block), _destruction_dc(dc)]


def _innate_spells(struct, cantrip):
    target, rule = one_own_ability(struct, "Divine Innate Spells")
    spell = spell_item(cantrip, rule["links"])
    effects = [
        # The rule that the block carries out, and the cantrip pick's block
        *(
            {**removes(held, name), "conditional": f"{held}{name_filter(name)} != null"}
            for held, name in ((target, "Divine Innate Spells"), (OFFENSE, _INNATE))
        ),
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


def _domain_spells(struct, basic, advanced):
    """`basic`, `advanced`: (spell, aonid) for each of the two domains."""
    assert_printed(
        struct,
        "If the divine warden is at least 10th level, it also gains the advanced domain spells for "
        "its chosen domains, and its focus pool increases to 2 Focus Points.",
    )

    def build(level, rank):
        known = basic + advanced if level >= 10 else basic
        spells = [spell_item(name, [page_link(name, "Spells", aonid)]) for name, aonid in known]
        return {"focus_points": 2 if level >= 10 else 1, "spell_list": [rank_list(rank, spells)]}

    return _spell_block(struct, _DOMAIN, "Cleric Domain Spells", build)


def _faithful_weapon(struct, weapon, aonid):
    wields = "always wields its patron deity's favored weapon"
    reworded = reword_own(
        struct, "Faithful Weapon", "text", f"{wields}.", f"{wields}, in this case a {weapon}."
    )
    links = reworded["target"].removesuffix(".text") + ".links"
    return [reworded, add_item(links, page_link(weapon, "Weapons", aonid))]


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
        # After the other pick, a sample deity's font takes the place of the one chosen there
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
        saving_throw=[
            {
                "type": "stat_block_section",
                "subtype": "save_dc",
                "save_type": "Will",
                "text": "Will save",
            }
        ],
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


_NO_STRIKE = (
    "Faithful Weapon names the {}, but no Strike is added: print gives no attack bonus or damage "
    "for a construct that becomes a divine warden, only for its own sample."
)
_SPELL_NUMBERS = (
    "The spells are at half the warden's level, rounded up, and use Divine Destruction's DC{}. If "
    "that has none, because the construct had a DC of its own, neither do they."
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
            "determined by the patron deity's divine font",
            ("Positive", "Negative"),
            "The patron deity's divine font: the damage type and the trait of Divine Destruction. "
            "Leave this empty if you choose the sample deity, whose font would replace it.",
            most=1,
            option=_font_option,
        ),
        Pick(
            "whose patron deity has any alignment components gains *divine lance*",
            ("divine lance", "daze"),
            "Divine lance if the patron deity's alignment has any component, daze if the deity is "
            f"neutral. {_SPELL_NUMBERS.format(' (for divine lance, an attack of that less 8)')} "
            "Leave this empty if you choose the sample deity, whose cantrip would replace it.",
            most=1,
            option=_cantrip_option,
        ),
        Pick(
            "This deity is the divine warden's patron deity.",
            ("Nethys",),
            "The deity of print's sample warden, neutral, with negative energy, daze and the "
            "spells of the destruction and protection domains. "
            f"{_ADVANCED.format("destructive aura and protector's sphere")} "
            f"It wins over a divine font or cantrip picked above. {_SPELL_NUMBERS.format('')} "
            f"{_NO_STRIKE.format('staff')}",
            option=_nethys,
        ),
    ),
    # Monster Core 2 p. 114-115
    581: (
        Pick(
            "This deity is the divine warden's patron deity.",
            ("Pharasma",),
            "The deity of print's sample warden, with divine lance, the spells of the death and "
            f"healing domains, and Mask of Fate. "
            f"{_ADVANCED.format('eradicate undeath and rebuke death')} "
            f"{_SPELL_NUMBERS.format(', with an attack of that less 8')} "
            f"{_NO_STRIKE.format('dagger')}",
            option=_pharasma,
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
