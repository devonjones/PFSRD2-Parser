"""Render a corpus markdown stat block as AoN-shaped HTML.

pfsrd2-48e: the corpus (pfsrd2-corpus, docs/dialect.md) holds stat blocks as
```statblock fences. The creature parser reads AoN HTML, so this front end
writes each block in AoN's shape and hands it to the same pipeline, schema
and validation as every AoN page.
"""

import bisect
import collections
import functools
import html
import re

from universal.ability import is_ability_label
from universal.universal import PRINT_SOURCE_MARKERS, RESULT_LABELS

_ALIGNMENTS = {"LG", "NG", "CG", "LN", "N", "CN", "LE", "NE", "CE"}
_SIZES = {"TINY", "SMALL", "MEDIUM", "LARGE", "HUGE", "GARGANTUAN"}
_RARITIES = {"UNCOMMON", "RARE", "UNIQUE"}
_ACTIONS = {
    "one-action": "Single Action",
    "two-actions": "Two Actions",
    "three-actions": "Three Actions",
    "reaction": "Reaction",
    "free-action": "Free Action",
}
# AoN's skill pages; every Lore links to Lore (8), as AoN does.
_SKILLS = {
    name: k + 1
    for k, name in enumerate(
        [
            "Acrobatics",
            "Arcana",
            "Athletics",
            "Crafting",
            "Deception",
            "Diplomacy",
            "Intimidation",
            "Lore",
            "Medicine",
            "Nature",
            "Occultism",
            "Performance",
            "Religion",
            "Society",
            "Stealth",
            "Survival",
            "Thievery",
        ]
    )
}
# The header names the block's kind, which picks the parser (pfsrd2-2cm).
HEAD = re.compile(r"(.+?) (CREATURE|HAZARD) ([–-]?\d+)$")


# A minus: an en dash, or U+2212 ("**Cha** −1", Grave Robber, PZO12007), before a
# digit, not after a word ("1–4" is a range)
_MINUS = re.compile(r"(?<!\w)[–\u2212](?=\d)")


def _inline(text, prose=False):
    text = html.escape(text, quote=False)
    # The book prints minus as an en dash. AoN prints a hyphen in a stat but
    # keeps the en dash in an ability's prose ("take a –1 status penalty").
    if not prose:
        text = _MINUS.sub("-", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"\*(.+?)\*", r"<i>\1</i>", text)
    return re.sub(
        r"\[(" + "|".join(_ACTIONS) + r")\]",
        lambda m: f'<span class="action" title="{_ACTIONS[m[1]]}">[{m[1]}]</span>',
        text,
    )


def _trait(word):
    up = word.upper()
    if up in _ALIGNMENTS:
        cls = "traitalignment"
    elif up in _SIZES:
        cls = "traitsize"
    elif up in _RARITIES:
        cls = "trait" + up.lower()
    else:
        cls = "trait"
    label = up if cls == "traitalignment" else word.title()
    # The parser accepts a link-less alignment trait only with this marker.
    mark = " data-unlinked" if cls == "traitalignment" else ""
    return f'<span class="{cls}"{mark}>{html.escape(label)}</span>'


# A bonus to every skill, printed after the list: "...Religion +34; +2 circumstance
# to skill checks for rituals" (Enchanting Ritualist, PZO12007)
_ALL_SKILLS_BONUS = re.compile(r"; ([+-]\d+ \w+ to skill checks [^;,()]+)$")
# A Lore qualified before its bonus: "Cult Lore (for the cultist’s own cult) +8",
# "Lore about a magical creature type (such as Demon Lore or Kaiju Lore) +16" (PZO12007)
_QUALIFIED_LORE = re.compile(r"([A-Z][\w' -]* Lore) \(([^)]*)\)")
_LORE_ABOUT = re.compile(r"Lore (about [^()]+) \(([^)]*)\)")


def _split_lore(name):
    """(skill, its qualifier or None): AoN prints the qualifier after the bonus
    ("Cult Lore +19 (applies to the leader's own cult)")."""
    if m := _LORE_ABOUT.fullmatch(name):
        return "Lore", f"{m[1]}, {m[2]}"
    if m := _QUALIFIED_LORE.fullmatch(name):
        return m[1], m[2]
    return name, None


def _link_skills(line, skill_names, unlinked, counts):
    """Link each skill name on a **Skills** line to its AoN page.

    `skill_names` maps a printed name to the AoN skill it is (a ledger
    standing rule, e.g. PZO2102's "Craft"); the printed name is kept.
    `unlinked` maps a printed name with no PF2 skill to its ledger entry id;
    it is written unlinked. Any other unknown name fails.
    """

    def link(m):
        name, qualifier = _split_lore(m[2])
        lore = name == "Lore" or name.endswith(" Lore") or name.startswith("Lore (")
        if name in skill_names:
            rule, aon_name = skill_names[name]
            counts[rule] += 1
            name_for_id = aon_name
        else:
            name_for_id = name
        aonid = 8 if lore else _SKILLS.get(name_for_id)
        if not aonid and name in unlinked:
            counts[unlinked[name]] += 1
            return f"{m[1]}<i data-unlinked>{name}</i> {m[3]}"
        assert aonid, f"unknown skill: {name!r}"
        note = f" ({qualifier})" if qualifier else ""
        return f'{m[1]}<a href="Skills.aspx?ID={aonid}">{name}</a> {m[3]}{note}'

    bonus = _ALL_SKILLS_BONUS.search(line)
    if bonus:
        line = line[: bonus.start()]
        assert "(" not in line, f"a bonus to every skill beside a qualified one: {line!r}"
    # The 2019 books sometimes drop the comma ("Diplomacy +26 Nature +23");
    # AoN restores it, and the parser splits on it.
    line = re.sub(r"(\d|\)) (?=[A-Z][\w' -]*? [+-]\d)", r"\1, ", line)
    # A name may carry a parenthetical ("Lore (any one subcategory) +14"), or
    # start lower case ("any one Lore +18", Great Cyclops); AoN links both to Lore.
    line = re.sub(
        r"(</b> |, )([A-Z][\w' -]*?(?: \([^)]*\))?|[a-z][\w' -]*? Lore) ([+-]\d+)", link, line
    )
    if bonus:  # the schema has no note for the list, so each skill carries it
        counts["skills-bonus-to-each"] += 1
        skills = line.count(", ") + 1
        line, noted = re.subn(r"([+-]\d+)(?=,|$)", lambda m: f"{m[1]} ({bonus[1]})", line)
        assert noted == skills, f"a bonus to every skill reaches {noted} of {skills}: {line!r}"
    return line


def _leading_trait(words, trait_aonid):
    """The AoN id of the longest leading run of words the trait table knows."""
    for n in range(len(words), 0, -1):
        if aonid := trait_aonid(" ".join(words[:n])):
            return aonid
    return None


# "modular B, P, or S" is one trait (Arms Dealer, PZO12007)
_TRAIT_ITEM = re.compile(r"(?:\bmodular [BPS], [BPS],? or [BPS]\b|[^,])+")


def _link_trait_list(traits, trait_aonid, trait_names, counts, unlinked=None):
    """Link each comma-separated trait to its AoN page, as AoN does.

    The trait name is the longest leading run of words the trait table knows:
    "thrown 20 feet" is Thrown, "deadly d10" is Deadly. `trait_names` maps a
    printed trait word to (ledger rule id, AoN trait word); the AoN word is
    written, since the trait object comes from the trait DB by name.
    """

    def link_one(item):
        # a trait's value would swallow the traits after it
        assert ";" not in item, f"traits separated by semicolons: {item!r}"
        words = item.split()
        if words and words[0] in trait_names:
            rule, words[0] = trait_names[words[0]]
            counts[rule] += 1
            item = " ".join(words)
        aonid = _leading_trait(words, trait_aonid)
        if aonid:
            return f'<a href="Traits.aspx?ID={aonid}">{item}</a>'
        if item in (unlinked or {}):  # a ledger entry: printed, no PF2 trait
            counts[unlinked[item]] += 1
            return f"<i data-unlinked>{item}</i>"
        raise AssertionError(f"unknown trait: {item!r}")

    assert not re.search(r"(?:^|,)\s*(?:,|$)", traits), f"empty trait: {traits!r}"
    return ", ".join(link_one(i.strip()) for i in _TRAIT_ITEM.findall(traits))


def _is_trait(item, trait_aonid, trait_names, unlinked):
    """Whether _link_trait_list knows the item."""
    words = item.split()
    return bool(
        words
        and (words[0] in trait_names or _leading_trait(words, trait_aonid))
        or item in (unlinked or {})
    )


def _link_strike_traits(line, link_traits):
    """A Strike's traits sit in the parentheses before its Damage, or its
    Effect when it deals none ("barbed net +14 (ranged trip, thrown 20 feet),
    **Effect** cruel net", Spriggan Stooge, PZO12015)."""
    return re.sub(
        r"\(([^)]*)\)(?=, <b>(?:Damage|Effect)</b>)",
        lambda m: f"({link_traits(m[1])})",
        line,
        count=1,
    )


_ACTION_SPAN = r"<span class=\"action\"[^>]*>[^<]*</span>"
# a glyph or an action range, "[two-actions] or [three-actions]" (Monaciello, PZO12015)
_GLYPHS = rf"(?: {_ACTION_SPAN}(?: (?:or|to) {_ACTION_SPAN})?)?"


def _link_ability_traits(line, link_traits):
    """An ability's traits sit in the parentheses right after its name and glyph.

    Site Bound's parentheses name a place ("(area **D18**)"), which AoN keeps
    as the ability's text.
    A hazard's Routine opens with its action count ("(1 action; auditory)",
    "(2 actions)"), which AoN keeps as text before any traits.
    """

    def link(m):
        if m[1] != "<b>Routine</b> ":
            return f"{m[1]}({link_traits(m[2])})"
        count, _, traits = m[2].partition("; ")
        # every AoN Routine opens with one ("2 actions", "1 per PC")
        assert re.search(r"\baction|\bper\b", count), f"Routine with no action count: {m[2]!r}"
        return f"{m[1]}({count}; {link_traits(traits)})" if traits else m[0]

    return re.sub(
        rf"^(<b>(?!Site Bound</b>)[^<]+</b>{_GLYPHS} )\(([^)]*)\)",
        link,
        line,
        count=1,
    )


def _link_item_traits(item, is_trait, link_traits):
    """A list item's traits, after its name and glyph ("*Remove a Condition*
    [one-action] (concentrate)", Vulot, PZO12006). Its parentheses can hold
    something else ("**Fiery Akkarok** (tyrannosaurus mask)", PZO12007): with no
    trait in them they stay text."""
    return re.sub(
        rf"^(<([bi])>[^<]+</\2>{_GLYPHS} )\(([^)]*)\)",
        lambda m: (
            f"{m[1]}({link_traits(m[3])})"
            if any(is_trait(t.strip()) for t in m[3].split(","))
            else m[0]
        ),
        item,
    )


def add_map(line):
    """Add AoN's multiple attack penalty column to a Strike, which the book omits.

    AoN prints "trait +10 [+5/+0]"; the penalty is -5/-10, or -4/-8 when the
    weapon is agile (Core Rulebook, Multiple Attack Penalty).
    """
    m = re.match(r"(<b>(?:Melee|Ranged)</b> (?:<span[^>]*>[^<]*</span> )?[^,(]*? )([+-]\d+)", line)
    assert m, f"strike has no attack bonus: {line!r}"
    step = 4 if re.search(r"\(([^)]*\b)?agile\b", line) else 5
    bonus = int(m[2])
    maps = "/".join(f"{bonus - step * k:+d}" for k in (1, 2))
    return f'{m[0]} [<a href="Rules.aspx?ID=322">{maps}</a>]{line[m.end():]}'


# The book's printed punctuation, mapped onto the form AoN prints for the same
# field. Parsing only: the words and values are unchanged, so reconciliation
# never sees these. Each entry is one printed separator form, with an example;
# nothing here repairs whitespace inside a token (those are corpus defects,
# pfsrd2-mxf, and must keep failing). Firings are counted per book.
_PRINTED_FORMS = [
    # "**Perception** +18, darkvision" -> "+18; darkvision" (Sphinx, PZO2102)
    ("perception-comma", r"^(\*\*Perception\*\* [+-]\d+), ", r"\1; "),
    # "**AC** 22, **Fort**" / "**AC** 10 **Fort**" -> "22; **Fort**" (Dero Magister, Gelatinous Cube)
    ("ac-comma", r"^(\*\*AC\*\* \d+(?: \([^)]*\))?),? (\*\*Fort\*\*)", r"\1; \2"),
    # "**Will** +24, +1 status to all saves" -> "+24; +1 status" (Ancient White Dragon);
    # once with a colon, "**Will** +11: +1 status" (Aasimar Redeemer, PZO2102 pdf text)
    ("will-comma", r"(\*\*Will\*\* [+-]\d+)[,:] ([+-]\d+ \w+ to )", r"\1; \2"),
    # "**Speed** 30 feet, fly 80 feet; ice climb 30 feet" -> ", ice climb" (Young White Dragon)
    ("speed-semicolon", r"^(\*\*Speed\*\* [^;]*); (?=[a-z][\w ]* \d+ feet$)", r"\1, "),
    # "(agile, finesse); **Damage**" -> "(agile, finesse), **Damage**" (Leopard);
    # also with no traits ("pseudopod +9; **Damage**", Sewer Ooze) and before
    # **Effect** ("(magical, range increment 30 feet); **Effect**", Ether Spider)
    (
        "strike-semicolon",
        r"^(\*\*(?:Melee|Ranged)\*\* [^;]*(?:\)|[+-]\d+)); (\*\*(?:Damage|Effect)\*\*)",
        r"\1, \2",
    ),
    # "torch +7 (fire) **Damage**" -> "(fire), **Damage**": no comma printed on
    # one line (PZOPFS0101 Goblin Pyro printed 34, 41); join_wrapped adds it
    # when **Damage** is wrapped
    (
        "strike-no-comma",
        r"^(\*\*(?:Melee|Ranged)\*\* [^;]*(?:\)|[+-]\d+)) (\*\*(?:Damage|Effect)\*\*)",
        r"\1, \2",
    ),
    # "**Str** +2; **Dex** +3; ..." -> "+2, **Dex** +3, ..." (PZOPFB0006 Blindheim printed 7)
    ("attribute-semicolon", r"(?<=\d); (?=\*\*(?:Dex|Con|Int|Wis|Cha)\*\* )", ", "),
    # "plus 1d6 evil, Improved Grab, and whip" -> "plus 1d6 evil and Improved Grab and whip"
    # (Balor, Phistophilus, Black Pudding): the book lists riders with an Oxford comma
    (
        "damage-rider-list",
        r"^(\*\*(?:Melee|Ranged)\*\* .*\*\*Damage\*\* [^,;]*), ([^,;]+), and ([^,;]+)$",
        r"\1 and \2 and \3",
    ),
]

_BONUS_FIRST = r"^(\*\*(?:Melee|Ranged)\*\* \[one-action\]) (\+\d+) ([^(,]+) (?=\()"


def _bonus_after_name(m):
    label, bonus, name = m.groups()
    assert re.fullmatch(r"[a-z][a-z' -]*", name), f"not a Strike's name: {m[0]!r}"
    return f"{label} {name} {bonus} "


# Printed shapes that are not separators: a label word, a reordering. Held
# apart from _PRINTED_FORMS so the PM can rule on them.
_PRINTED_SHAPES = [
    # "**Melee**[one-action] fist +7" (Acolyte of Iomedae and Drunkard, PZO12007
    # printed 29 and 41): no space between a Strike's label and its icon
    ("strike-label-space", r"^(\*\*(?:Melee|Ranged)\*\*)(?=\[)", r"\1 "),
    # "**Perception** +24 plus vigilance; low-light vision" -> "+24; vigilance,
    # low-light vision" (Elven Court Guard, PZO12007): AoN lists it as a sense
    ("perception-plus", r"^(\*\*Perception\*\* [+-]\d+) plus ([a-z ]+); ", r"\1; \2, "),
    # "**Speed** 25 feet, swift sneak" -> "25 feet; swift sneak" (Assassin,
    # PZO12007): an ability after the last speed is not a movement. Named, because
    # "25 feet, ice climb" is a movement that lost its distance, and must fail.
    (
        "speed-ability-comma",
        r"^(\*\*Speed\*\* [^;*]* feet), "
        r"(earth glide|float|jungle stride|swift sneak|troop movement)$",
        r"\1; \2",
    ),
    # "**Damage** 3d8+12 and see integrated weapon" -> "3d8+12 varies (and see
    # integrated weapon)", as AoN has it (Juggernaut and Dynamo, PZO12007)
    (
        "damage-see-ability",
        r"(\*\*Damage\*\* \d+d\d+(?:[+–-]\d+)?) and see ([^,;()]+)$",
        r"\1 varies (and see \2)",
    ),
    # "(modular B, P, or S; range increment 30 feet; reload 1)" (Arms Dealer,
    # PZO12007): after a modular list the book separates the traits with semicolons
    (
        "modular-semicolons",
        r"\bmodular [BPS], [BPS],? or [BPS];[^()]*(?=\))",
        lambda m: m[0].replace(";", ","),
    ),
    # "**Rituals (8th)** DC 37; *resurrect*" -> "DC 37; **8th** *resurrect*": the
    # list's rank, printed in its label (Peerless Healer, PZO12007)
    (
        "rituals-rank",
        r"^\*\*Rituals \((\d+(?:st|nd|rd|th))\)\*\* (DC \d+; )(?=\*\w)",
        r"**Rituals** \2**\1** ",
    ),
    # "1d6+3 bludgeoning, slashing, or piercing damage" (PZOPFQ0004 Port Peril Bar
    # Fight printed 13-18): AoN and the schema list the three in one order
    (
        "damage-bps-order",
        r"(\*\*Damage\*\* [^*]*)\bbludgeoning, slashing, or piercing\b",
        r"\1bludgeoning, piercing, or slashing",
    ),
    # "1d8 piercing or bola bolt" -> "1d8 piercing (or bola bolt)", as AoN has it
    # (Duergar Sharpshooter, Bestiary; PZOPFQ0013): the other ammunition, not a type
    (
        "damage-or-bola-bolt",
        r"(\*\*Damage\*\* \d+d\d+(?:[+–-]\d+)? \w+) or bola bolt$",
        r"\1 (or bola bolt)",
    ),
    # "modular prosthesis +20 (see below), **Damage**" (Dynamo): a pointer where
    # the traits go, which AoN drops
    ("strike-see-below", r" \(see below\)(?=, \*\*Damage\*\*)", ""),
    # "2d6 acid, cold, or fire plus 2 persistent damage and 2 splash damage of the
    # same type" (Reckless Scientist and Hobgoblin Vanguard, PZO12007): AoN repeats
    # the type on the persistent damage and leaves the splash "varies"
    (
        "damage-of-the-same-type",
        r"(\*\*Damage\*\* \d+d\d+(?:[+–-]\d+)? )((?:(?! plus ).)+) plus (\d+) persistent damage"
        r" and (\d+) splash damage of the same type$",
        r"\1\2 plus \3 persistent \2 and \4 splash varies (of the same type)",
    ),
    # "*remove fear* (at will) **2nd** *invisibility*" -> "(at will); **2nd**": the
    # book sometimes drops the semicolon between ranks (PZO12003 Phistophilus
    # pdf 91 / printed 90, PZO12009 Hesperid pdf 238 / printed 237)
    (
        "spell-rank-semicolon",
        r"(?<=[)*]) (?=\*\*(?:\d+(?:st|nd|rd|th)|Cantrips|Constant)\b)",
        "; ",
    ),
    # "**Language** Common" -> "**Languages** Common" (Hill Giant; PZO2102 pdf 171, printed 170)
    ("language-singular", r"^\*\*Language\*\* ", "**Languages** "),
    # "**Range** [one-action] sand slash +17" -> "**Ranged**" (Grit Flinger,
    # PZO12015; Ore Louse, PZO2113)
    ("range-strike", r"^\*\*Range\*\* (?=\[one-action\] )", "**Ranged** "),
    # "**AC** 19; **Fortitude** +6, **Reflex** +12" -> "**Fort**", "**Ref**" (PZOPFQ0007)
    (
        "save-full-name",
        r"^\*\*AC\*\* .*\*\*(?:Fortitude|Reflex)\*\* .*$",
        lambda m: m[0].replace("**Fortitude**", "**Fort**").replace("**Reflex**", "**Ref**"),
    ),
    # "**Melee** [one-action] +10 kukri (agile" -> "kukri +10 (agile" (PZOPFQ0007)
    ("strike-bonus-first", _BONUS_FIRST, _bonus_after_name),
    # "lance +10 (deadly d8, jousting d6, reach 10 feet), Damage 1d8+4": the book
    # sets a Strike's Damage label in plain type (PZOPFQ0010 Otyughs, PZOPFS0103
    # lances, PZOPFS0106 shortbows), and the traits are linked only before a bold one
    (
        "strike-plain-damage",
        r"^(\*\*(?:Melee|Ranged)\*\* .*?(?:\+\d+|\))), Damage ",
        r"\1, **Damage** ",
    ),
    # "**Saving throw** DC 15", "**Maximum duration** 3 rounds": the parser reads
    # the usual capitals (Marcon Tinol, PZOPFS0107; Young Sea Serpents, PZOPFQ0003)
    (
        "affliction-label-case",
        r"\*\*(?:Saving throw|Maximum duration)\*\*",
        lambda m: m[0].title(),
    ),
    # Watery Void's fourth degree is misprinted "Critical Success" (Deep One
    # Elder, PZO12009 printed 89). Tied to its text: elsewhere a second
    # "Critical Success" can open a second set of degrees.
    (
        "watery-void-critical-failure",
        r"\*\*Critical Success\*\*(?= The creature takes double damage, is knocked prone, "
        r"and takes a –10-foot circumstance penalty)",
        "**Critical Failure**",
    ),
    # "**HP** 100; **Weakness** cold 5" -> "**Weaknesses** cold 5" (Auldegrund
    # Grimcarver, PZOPF1002); the label can also open the line (PZO12008)
    ("weakness-singular", r"(^|; )\*\*Weakness\*\* ", r"\1**Weaknesses** "),
    # "**Weaknesses:** fire 5" (Mummy Shamblers, PZOPFQ0001)
    ("weaknesses-colon", r"\*\*Weaknesses:\*\* ", "**Weaknesses** "),
    # As weakness-singular, and "**Resist** fire 5" (Auldegrund Grimcarver)
    ("resistance-singular", r"(^|; )\*\*Resist(?:ance)?\*\* ", r"\1**Resistances** "),
    # "**Immunity** death effects" (Smiler, PZO90151), "**Immune** visual" (PZO2104)
    ("immunity-singular", r"(^|; )\*\*Immun(?:ity|e)\*\* ", r"\1**Immunities** "),
    # "**Champion Focus Spell** DC 46" -> "Spells" (Draconal, PZO2107)
    ("focus-spell-singular", r"^(\*\*[\w ]*Focus Spell)\*\* (?=DC )", r"\1s** "),
    # "**Constant (5th)** *tongues*" -> "**Constant** **(5th)** *tongues*"
    # (PZO12003 Balisse pdf 17 / printed 16, Pleroma pdf 12 / printed 11)
    (
        "rank-in-constant-label",
        r"\*\*Constant \((\d+(?:st|nd|rd|th))\)\*\*",
        r"**Constant** **(\1)**",
    ),
    # "**Melee** wave +24 [one-action] (reach" / "**Melee** jaws [one-action] +21":
    # the glyph is printed after the name (PZO2102 Dragon Turtle pdf 129 / printed
    # 128, Elemental Tsunami pdf 154 / printed 153; PZO12003 Quai Dau To pdf 285 /
    # printed 284); AoN and the parser want it first
    (
        "strike-glyph-after-name",
        r"^(\*\*(?:Melee|Ranged)\*\*) ([^\[(]*?) (\[one-action\]) ",
        r"\1 \3 \2 ",
    ),
    # "(arcane, aura, evocation, fire); 5 feet, 3d6 fire damage (DC 30 basic Reflex)"
    # -> "5 feet, DC 30 basic Reflex, 3d6 fire damage": the DC is printed after the
    # damage (PZO2102 Adult Red Dragon pdf 113 / printed 112, Adult White Dragon
    # pdf 115 / printed 114); AoN and the parser want it first
    (
        "aura-dc-after-damage",
        r"(\); \d+ feet), (\d+d\d+ \w+ damage) \((DC \d+ basic \w+)\)",
        r"\1, \3, \2",
    ),
    # "**HP** (body) 90, hydra regeneration" -> "**HP** 90 ([body], hydra regeneration)"
    # (PZO12003 Hydra pdf 205 / printed 204, PZO12005 Stargut Hydra pdf 165 / printed 164)
    ("hp-part-first", r"^\*\*HP\*\* \((\w+)\) (\d+), ([^;]*)", r"**HP** \2 ([\1], \3)"),
    # "Athletics + 15", "wing + 30", "mandibles + 12": a space printed between a
    # bonus's sign and its digits (corpus checked each by eye, mxf). PZO2102:
    # Greater Barghest pdf 38 / printed 37, Ancient Brass Dragon pdf 119 / 118,
    # Giant Mantis pdf 234 / 233, Wendigo pdf 328 / 327. Only after a word.
    ("sign-space-digits", r"(?<=[A-Za-z] )([+\-\u2013]) (?=\d)", r"\1"),
    # "**Damage** 1d4 +3 piercing": a space printed between the dice and their
    # modifier. PZO2102: Catfolk Pouncer pdf 55 / printed 54, Satyr pdf 285 / 284;
    # PZO12003: Catfolk Pouncer pdf 53 / printed 52, Satyr pdf 297 / printed 296.
    ("dice-space-modifier", r"(\d+d\d+) ([+\-\u2013]\d)", r"\1\2"),
    # "*drop dead* PC2" -> "*drop dead*": print names the source book after an
    # italic name (PZO12015 Booted Tom, printed 96), sometimes with no space
    # ("*heartbond*PC2", Enchanting Ritualist, PZO12007); only after a closing italic, not a
    # bold label, so a name that ends in those letters is untouched
    ("source-marker", rf"(?<=[^\s*]\*) ?(?:{'|'.join(PRINT_SOURCE_MARKERS)})\b", ""),
    # "(see **Table 5: Nature of the Haunt** below)" (Scrabbling Hands), "(see the
    # table **Ritual Flaws and Solutions** below)" (Deeply Flawed Ritual, PZOPFS0101):
    # bold here would read as the name of a new ability
    ("bold-table-reference", r"(\(see (?:the table )?)\*\*([^*]+)\*\*", r"\1\2"),
    # "**jaws** [one-action] (attack)" -> "**Jaws**": a few zombies print an action's
    # name in lower case (Zombie Shambler, PZO2102; Mummy Shamblers, PZOPFQ0001).
    # A Strike's name follows its Melee or Ranged, so it keeps its lower case.
    (
        "action-name-case",
        rf"^\*\*[a-z](?=[^*]*\*\* ?\[(?:{'|'.join(_ACTIONS)})\])",
        lambda m: m[0].upper(),
    ),
    # "- **•** **Brave, Bold, and Courteous** ...": the bullet's mark printed bold
    # (Green Knight, PZO12015)
    ("bold-bullet-mark", r"^- \*\*•\*\* ", "- "),
    # "(agile, magical, versatile B, P)" -> "versatile B or P": a two-type
    # versatile printed as a list, which reads as a trait "P" (PZO12015 Risen
    # Fetch); AoN prints the pair in one trait ("versatile S or P")
    ("versatile-pair-comma", r"\bversatile ([BPS]), ([BPS])(?=[,)])", r"versatile \1 or \2"),
]


# An in-book cross-reference: "Knockdown (page 210)", "(sweep; page 313)",
# "(as asterid, page 134)", "(page 40, DC 26)". Left in, it reads as a trait, a
# modifier or a sense range (PZO12015, pfsrd2-dlyf.1). Parens holding a title
# ("(*GM Core*, page 248)", "(page 61, *Pathfinder Bestiary* 43)") keep it:
# that page is another book's. These run before the other forms: a cite in a
# Strike's parens hides the ";" that strike-semicolon reads.
_PAGE_CITES = [
    ("in-book-page-cite", r" \((?:see )?page \d+\)", ""),
    ("in-book-page-cite", r"\(([^()*]*?)[;,] page \d+\)", r"(\1)"),
    ("in-book-page-cite", r"\(page \d+[;,] ([^()*]*)\)", r"(\1)"),
]


# "Divine Innate Spells", "Kereek’s Arcane Spontaneous Spells" (PZO2020),
# "Occult Spells Known" (PZO2103), "Witch Hexes" (PZO16Q023)
_SPELLS_LABEL = r"[\w'’ ]*(?:Spells(?: Known)?|Focus Spell|Rituals|Hexes|Hex Cantrips)"

_RANK = r"\d+(?:st|nd|rd|th)"
# What follows "**Hex Cantrip" where it is a rank: " (7th)**", "** **(7th)**"
_HEX_RANK_TAIL = rf"(?:\*\*)? (?:\*\*)?\({_RANK}\)"
_SPELL_COUNT = r"\d+ (?:slots?|Focus Points?)"

# A book and page inside a spell's parens: "*Player Core 2* 256", once with the
# page in the italics and once with none.
_BOOK_CITE = r"(?:\*[A-Z][\w’' ]*\* \d+|\*[A-Z][\w’' ]* \d+\*|Core Rulebook \d+)"


def _count_on_first_spell(m):
    rank, count, name, tail, note = m.groups()
    note = f"; {note}" if note else ""
    # italics that hold several spells close after the first and open again
    return f"{rank} *{name}* ({count}{note})" + (", *" if tail == ", " else "")


# A spell entry's printed label -> the one whose spell type the schema has: the
# class is inferred where the label leaves no doubt (Devon 2026-12-22, pfsrd2-1aic).
# A label with no entry here still fails the schema; never guess an ambiguous one.
_SPELL_LABELS = {
    "Bloodline Spells": "Sorcerer Bloodline Spells",
    "Order Spells": "Druid Order Spells",
    "Witch Hex Spells": "Witch Hexes",
}


_FOCUS_FIRST = r"^(\*\*[^*]+\*\*) \((\d+ Focus Points?)\)"

# "*fear*", "*fear* (at will)"
_PLAIN_SPELL = r"\*[^*]+\*(?: \([^()*]*\))?"

# Forms of a spell line only, applied in order after the others.
_SPELL_FORMS = [
    (
        "spell-label-alias",
        rf"^\*\*({'|'.join(_SPELL_LABELS)})\*\*",
        lambda m: f"**{_SPELL_LABELS[m[1]]}**",
    ),
    # "2 Focus Points; DC 22; **4th**" (Champion of Shelyn, PZO12007)
    ("spell-dc-semicolon", r"(\d+ Focus Points?); (?=DC \d)", r"\1, "),
    # "DC 38, attack +34, (3 Focus Points);" (Grandmaster, PZO12007)
    ("spell-focus-points-parens", r", \((\d+ Focus Points?)\)(?=;)", r", \1"),
    # "**Order Spells** (1 Focus Point);" (Dorobu, PZOPFS0106), "(1 Focus Point) DC 16;"
    # (PZOPFS0103), "(2 Focus Points), DC 29;" (Raja-Krodha, PZO12003)
    ("spell-focus-points-first", rf"{_FOCUS_FIRST},? (?=DC \d)", r"\1 \2, "),
    ("spell-focus-points-first", rf"{_FOCUS_FIRST}(?=;)", r"\1 \2"),
    # An entry of its own (Kerrdremak, PZO9562) takes its class. With a rank,
    # inside "Witch Hexes", it is a cantrip rank: "**Hex Cantrips (3rd)**" (PZO90181),
    # "**Hex Cantrip** **(7th)**" (PZO90167)
    ("hex-cantrips-entry", r"^\*\*Hex Cantrips\*\*", "**Witch Hex Cantrips**"),
    (
        "hex-cantrips-rank",
        rf"\*\*Hex Cantrips?(?={_HEX_RANK_TAIL})",
        "**Cantrips",
    ),
    # "*lay on hands* (*Player Core 2* 256)" cites the spell's page; a use beside
    # it stays: "(at will; *Player Core* 372)", "(*Player Core* 372; ×2)"
    ("spell-page-cite", rf" \({_BOOK_CITE}\)", ""),
    ("spell-page-cite", rf"\(([^()]*?)[;,] {_BOOK_CITE}(?=[;,)])", r"(\1"),
    ("spell-page-cite", rf"\({_BOOK_CITE}[;,] ", "("),
    # "(4 slots*) charm*": the italics open early (Gnome Bard, PZO12003)
    ("spell-count-italics", rf"\(({_SPELL_COUNT})\*\) ", r"(\1) *"),
    # "**Constant** (6th) *true seeing*" (Zelekhut, PZO2104), "; 1st *bane*",
    # "; Cantrips (1st) *daze*" (PZOPFS0106): a rank printed outside the bold.
    # Its spells may be plain, "; 2nd enlarge" (Dorobu), or follow the rank's slots,
    # "; 2nd (4 slots) *darkness*" (Skeletal Mage), which the next form reads.
    ("spell-rank-bold", rf"(?<=\*\*Constant\*\* )(\({_RANK}\)) (?=\*\w)", r"**\1** "),
    (
        "spell-rank-bold",
        rf"(?<=; )((?:Cantrips |Constant )?\({_RANK}\)|{_RANK}) "
        rf"(?=\*\w|[a-z][\w’ -]*(?:[,;]|$| \()|\({_SPELL_COUNT}\) \*)",
        r"**\1** ",
    ),
    # "**7th** (3 slots) *fear* (self only), *slow*" -> "**7th** *fear* (3 slots; self
    # only), *slow*": AoN sets the rank's count on its first spell (Grigori)
    (
        "spell-count-first",
        rf"(\*\*(?:{_RANK}|\({_RANK}\))\*\*) \(({_SPELL_COUNT})\) \*([^*,]+)(\*(?: \(([^)]*)\))?|, )",
        _count_on_first_spell,
    ),
    # "*truespeech*, **(2nd)** *speak with animals*" (Morrigna, PZO12003): a comma
    # printed for the semicolon between ranks
    ("spell-rank-comma", rf", (?=\*\*(?:\(?{_RANK}\)?|(?:Cantrips|Constant)[^*]*)\*\*)", "; "),
    # "**Bard Composition Spells** 2 Focus Points, DC 23; *counter performance*,
    # *inspire courage*" (Zatqualmish, PZOPFQ0008): no rank on the whole list, so it
    # stays unset, as printed (PM 2026-12-28, PFSRD2-Parser-aih6). A list that ranks
    # some of its spells doesn't match, and fails in the parser.
    (
        "focus-spells-unranked",
        rf"^(\*\*[^*]+\*\* \d+ Focus Points?, DC \d+(?:, attack [+-]\d+)?; )"
        rf"(?={_PLAIN_SPELL}(?:, {_PLAIN_SPELL})*$)",
        r"\1**(unranked)** ",
    ),
]


# Printed shapes that decide where a line starts, so they apply before
# join_wrapped: "Ranged [one-action] illusory weapon" in plain type would join
# the Strike above it (Brainchild, PZO2107)
_PRINTED_LINE_STARTS = [
    (
        "strike-plain-label",
        r"^(Melee|Ranged) (?=\[(?:" + "|".join(_ACTIONS) + r")\] )",
        r"**\1** ",
    ),
]


def _rewrite(line, forms, counts):
    for name, pattern, repl in forms:
        line, n = re.subn(pattern, repl, line)
        counts[name] += n
    return line


# "cytillesh oil PC2 (2)", "tethered PC2 harpoon": on an Items line print
# names an item's source book after a plain name too (PZO12015 Veredram,
# printed 161; PZO12007 Leaping Thief's claw blade).
# Bold inside an item isn't a stat block label: a shield's stats in its brackets
# (PZOPFS0106 Skeletal Champion), or a map area ("key to strongbox in area
# **A10**", PZO90156; "at **A10**", PZO90146).
_ITEM_FORMS = [
    ("item-source-marker", rf"(?<=\w) (?:{'|'.join(PRINT_SOURCE_MARKERS)})\b", ""),
    ("item-shield-stat", r"\*\*(Hardness|HP|BT)\*\*(?=[^()]*\))", r"\1"),
    ("item-map-area", r"(\b(?:area|at) )\*\*([A-Z]\d+)\*\*", r"\1\2"),
]


# Adventures bold a map area in running text ("120 feet from area **F2**", "(see
# areas **D12** and **D34**)"). The creature parser would make an ability of it.
_MAP_AREA = r"\*\*[A-Z]\d+[a-z]?\*\*"
_MAP_AREA_LEAD = r"\b(?:areas?|at|to)"
# any bold that opens on a map area ("**A1–A3**", "**area A1**", "**A1.**"): only
# the plain form is unbolded, so the others fail the block
_ANY_MAP_AREA = r"\*\*(?:[Aa]reas? )?[A-Z]\d[^*]*\*\*"
_AREA_FORMS = [
    (
        "map-area",
        rf"{_MAP_AREA_LEAD} {_MAP_AREA}(?:(?:,? and |,? or |, |[–-]){_MAP_AREA})*",
        lambda m: m[0].replace("**", ""),
    ),
]


def _printed_to_aon(line, counts):
    forms = _PAGE_CITES + _PRINTED_FORMS + _PRINTED_SHAPES
    if re.match(rf"\*\*{_SPELLS_LABEL}\*\*", line):
        forms = forms + _SPELL_FORMS
    if line.startswith("**Items**"):
        line = _rewrite(line, forms + _ITEM_FORMS, counts)
        # the parser would make an ability of any other label here
        assert "**" not in line.removeprefix("**Items**"), f"bold inside Items: {line[:200]!r}"
        return line
    line = _rewrite(line, forms + _AREA_FORMS, counts)
    assert not re.search(_ANY_MAP_AREA, line), f"a bold map area that no area names: {line[:200]!r}"
    return line


# Where a book prints a section's rule instead, by the section it stands for: above
# the attributes or the hit points (PZOPFS0106), or above the hit points for Speed.
_MISPLACED_RULES = {"AC": ("Str", "HP"), "Speed": ("HP",)}


def _section_rules(lines, counts):
    """AoN rules off defense (from **AC**) and offense (from **Speed**). Some books
    print no rule there (PZO9555 Mangy Wolves, Orc Alchemists), so add it, and drop
    the one they print in its place, and a rule under the top stats (PZOPFS0106).
    A rule anywhere else stays, for the creature parser to fail on (the hazard
    parser skips every rule)."""
    keys = [line.split("**")[1] if line.startswith("**") else line for line in lines] + [None]
    unruled = {
        k for i, k in enumerate(keys) if k in _MISPLACED_RULES and i and keys[i - 1] != "---"
    }
    misplaced = {k for section in unruled for k in _MISPLACED_RULES[section]}
    above_abilities = _rule_above_abilities(lines, keys) if "AC" in unruled else None
    out = []
    for i, line in enumerate(lines):
        below = keys[i + 1]
        if i == above_abilities or (
            line == "---"
            and (
                # PZOPFS0106 rules under the top stats even when AC has its own
                (below == "Str" and i and keys[i - 1] in _TOP_STATS)
                or below in misplaced
                or (keys[i - 1] == "Speed" and "Speed" in unruled)  # PZOPFS0104 Frog Swarm
            )
        ):
            counts["section-rule-dropped"] += 1
            continue
        if keys[i] in _MISPLACED_RULES and out and out[-1] != "---":
            out.append("---")
            counts["section-rule-added"] += 1
        out.append(line)
    return out


# The stats a book prints above the attributes.
_TOP_STATS = {"Perception", "Languages", "Skills"}


def _rule_above_abilities(lines, keys):
    """Index of a rule printed above abilities that stand just before an unruled
    **AC**, or None. The book's defense rule, printed above the abilities AoN
    lists with the stats (PZOPFB0001 Ssalarn printed 7: "---", **Natural
    Camouflage**, **AC**): the abilities stay with the stats."""
    ac = keys.index("AC")
    i = ac - 1
    while i > 0 and _is_hanging(lines[i]):
        i -= 1
    return i if lines[i] == "---" else None


def _label_skills(lines, counts):
    """The skills printed as bold names with no **Skills** label ("**Acrobatics**
    +9, **Aspis Consortium Lore** +7", PZOPFQ0007) take the label. Only above the
    attributes, which a hazard (whose **Stealth** is a stat of its own) doesn't
    print, and only a line that opens on a skill; `_link_skills` then fails any
    name in it that is no skill."""
    keys = [line.split("**")[1] if line.startswith("**") else None for line in lines]
    above = keys[: keys.index("Str")] if "Str" in keys else []
    for k, key in enumerate(above):
        if key in _SKILLS:
            line = lines[k]
            assert "Skills" not in keys, f"a second skills line: {line!r}"
            assert re.fullmatch(
                r"\*\*[^*]+\*\* [+-]\d+(?:, \*\*[^*]+\*\* [+-]\d+)*", line
            ), f"not a plain list of skills: {line!r}"
            lines[k] = "**Skills** " + line.replace("**", "")
            keys[k] = "Skills"
            counts["skills-label-added"] += 1
    return lines


def _languages_first(lines, counts):
    """The book prints a few blocks Skills-then-Languages (the PZO2102 gnolls,
    pdf 179-180, printed 178-179);
    AoN and the parser want Languages first."""
    keys = [line.split("**")[1] if line.startswith("**") else None for line in lines]
    if "Skills" in keys and "Languages" in keys:
        s, g = keys.index("Skills"), keys.index("Languages")
        if s + 1 == g:
            lines[s], lines[g] = lines[g], lines[s]
            counts["languages-before-skills"] += 1
    return lines


def _abilities_after_attributes(lines, counts):
    """An ability printed between Skills and the attributes (Unsanctioned
    Sheriff's Greased Palms, PZO12007) goes after them and the items, where AoN
    and the parser want it."""
    keys = [line.split("**")[1] if line.startswith("**") else None for line in lines]
    if "Skills" in keys and "Str" in keys:
        s, a = keys.index("Skills") + 1, keys.index("Str")
        if s < a:
            end = a + 1 + (keys[a + 1 : a + 2] == ["Items"])
            lines[s:end] = lines[a:end] + lines[s:a]
            counts["ability-before-attributes"] += 1
    return lines


_DEFENSES_AFTER_SAVES = re.compile(
    r"(\*\*AC\*\* .*?)((?:; \*\*(?:Immunities|Weaknesses|Resistances)\*\* [^;*]+)+)$"
)


def _defenses_after_hp(lines, counts):
    """Immunities, weaknesses and resistances printed after the saves (Siegebreaker,
    PZO12007) belong to the HP line below. A line that holds the HP too (a book
    with one defense line) is left alone, and so is any other text there."""
    for k, line in enumerate(lines):
        m = _DEFENSES_AFTER_SAVES.match(line)
        if m and "**HP**" not in line:
            hp = lines[k + 1] if k + 1 < len(lines) else ""
            assert hp.startswith("**HP**"), f"no HP line under: {line!r}"
            lines[k : k + 2] = [m[1], hp.removesuffix(";") + m[2]]
            counts["defenses-after-saves"] += 1
    return lines


def _numbered_options(lines, counts):
    """An ability's numbered options ("**1** **Spongy Flesh** ...", Fleshwarper,
    PZO12007) are its list, as AoN sets them: the order keeps the numbers."""
    out, last = [], 0
    for line in lines:
        m = re.match(r"\*\*(\d+)\*\* (?=\*\*)", line)
        if m:
            assert int(m[1]) == last + 1, f"option {m[1]} after {last}: {line[:60]!r}"
            line = "- " + line[m.end() :]
            counts["numbered-option"] += 1
        last = int(m[1]) if m else 0
        out.append(line)
    return out


# The book prints creature names in capitals, so their casing is ours to
# choose: title case, each part after a space, hyphen or "(" ("Will-O’-Wisp").
# AoN capitalises particles about as often as not ("Weaver Of Webs", "Mage for
# Hire"), so no convention matches it; its casing is a ledger identity alias.
def titlecase(name):
    return re.sub(r"(^|[\s(-])(\w)", lambda m: m[1] + m[2].upper(), " ".join(name.lower().split()))


_STAT_LABELS = "Perception|Languages?|Skills|Str|Items|AC|HP|Speed"


def _is_hanging(line):
    """A line AoN sets as a hanging-indent entry: a strike or a named ability."""
    m = re.match(r"\*\*(.+?)\*\*", line)
    return bool(m) and m.end() < len(line) and not re.match(rf"\*\*({_STAT_LABELS})\*\*", line)


def _is_label_line(line):
    """A line opening on a label of the ability above ("**Stage 2** ...",
    "**Success** ..."). A glyph after it makes it a Strike's misprinted "Range"."""
    m = re.match(r"\*\*(.+?)\*\*(?! \[)", line)
    return bool(m) and is_ability_label(m[1])


# "**Hex Cantrips (3rd)**", a cantrip rank inside "Witch Hexes"
_HEX_RANK = re.compile(rf"\*\*Hex Cantrips?{_HEX_RANK_TAIL}")
# The next line of a spell list: "**2nd**", "**(7th)**", "**Cantrips (1st)**"
_NEXT_RANK = re.compile(
    rf"\*\*(?:{_RANK}|\({_RANK}\)|(?:Cantrips|Constant)(?: \({_RANK}\))?)\*\*|{_HEX_RANK.pattern}"
)

# What a label can join: an ability, or a bullet or table row inside one. The
# lines still have their printed forms here ("Language", "Range" for a Strike).
_TAKES_A_LABEL = re.compile(
    rf"\*\*(?!(?:Melee|Ranged?|{_STAT_LABELS}|Immun(?:e|ity|ities)|Weakness(?:es)?|Resist(?:ances?)?"
    rf"|{_SPELLS_LABEL})\*\*)|- |\|"
)


def _split_spell_entries(line):
    """A spell entry printed on the line of the one before it, on its own line:
    "*dimension door* (at will) **Rituals** DC 19; ..." (Barbazu, PZOPF1002)."""
    if not re.match(rf"\*\*{_SPELLS_LABEL}\*\*", line):
        return [line]
    return re.split(rf" (?=\*\*{_SPELLS_LABEL}\*\*)(?!{_HEX_RANK.pattern})", line)


# "**Roar** [one-action] ...", "**Roar** (fire) ...": a new ability, not a Strike
_OPENS_ABILITY = re.compile(r"\*\*(?!(?:Melee|Ranged)\*\*)[^*]+\*\* [\[(]")


_TRAITS = re.compile(r"\[[^\]]+\](?: \[[^\]]+\])*")  # a block's trait line


def join_wrapped(lines):
    """Join a field's wrapped tail back onto it ("(see" / "Choose Weakness)")."""
    head = HEAD.match(lines[0])
    creature = bool(head) and head[2] == "CREATURE"
    out = []
    for line in lines:
        # A line ending on a bare label ("... **Cantrips**") wrapped before
        # its value, even when the value opens bold ("**(1st)** *light*").
        bare_label = out and re.search(r"[;,] \*\*[^*]+\*\*$", out[-1])
        # a spell list wraps onto a line opening with its next rank
        next_rank = (
            out and re.match(rf"\*\*{_SPELLS_LABEL}\*\*", out[-1]) and _NEXT_RANK.match(line)
        )
        assert next_rank or not _HEX_RANK.match(line), f"a hex rank in no spell list: {line[:60]!r}"
        # a Strike wraps before its Damage/Effect; the book prints no comma
        # at the break ("(agile, ... magical)" / "**Damage** 1d8 ...", Cacodaemon)
        strike_tail = (
            out
            and re.match(r"\*\*(Melee|Ranged?)\*\*", out[-1])
            and not re.search(r"\*\*(Damage|Effect)\*\*", out[-1])
            and re.match(r"\*\*(Damage|Effect)\*\* ", line)
        )
        # an ability that grants defenses wraps between them ("gains **Immunities**
        # healing;" / "**Resistances** physical 3", Stone Lion Cub, PZO2107)
        granted_defense = (
            out
            and re.search(r" gains? \*\*Immunities\*\* [^*]*;$", out[-1])
            and re.match(r"\*\*(Weaknesses|Resistances)\*\*", line)
        )
        # a bullet ending on ";" goes on, even onto a Strike or a label: "...climb
        # 25 feet;" / "**Melee** fangs +9" (Imp, PZOPF1002)
        open_bullet = (
            creature
            and out
            and re.match(r"- .*;$", out[-1])
            and not re.match(r"---$|- |\||\[(?!one-|two-|three-|free-|reaction)", line)
        )
        # a line wraps before a map area ("in area" / "**A1** ends.", PZOPFQ0009)
        map_area = re.match(_MAP_AREA, line)
        assert not map_area or (
            out and re.search(rf"{_MAP_AREA_LEAD}$|\*\*(?:,|,? (?:and|or))$", out[-1])
        ), f"a line opens on a map area that no area names: {line[:60]!r}"
        if map_area:
            out[-1] += " " + line
        elif open_bullet:
            assert not _OPENS_ABILITY.match(line), f"an ability after an open bullet: {line[:60]!r}"
            out[-1] += " " + line
        elif strike_tail:
            # one ends the Strike line on its ";" (Asterid Queen, PZO12015);
            # strike-semicolon then makes it AoN's comma
            out[-1] += (" " if out[-1].endswith(";") else ", ") + line
        elif creature and _is_label_line(line):
            # the hazard parser joins its own; a creature's offense takes each
            # bold line for a new ability (PFSRD2-Parser-l8r5)
            assert _TAKES_A_LABEL.match(
                out[-1]
            ), f"a label with no ability above it: {line[:60]!r} after {out[-1][:60]!r}"
            out[-1] += " " + line
        elif (
            out
            # a rule and the traits don't wrap: below them is a new line ("Male human cultist")
            and not (out[-1] == "---" or _TRAITS.fullmatch(out[-1]))
            and (
                bare_label
                or next_rank
                or granted_defense
                or not re.match(r"\*\*|---$|- |\||\[", line)
            )
        ):
            out[-1] += " " + line
        else:
            out.append(line)
    return out


_DEGREE = re.compile(rf"\*\*({'|'.join(RESULT_LABELS)})\*\*")


def _assert_degrees_once(lines):
    """Fail when an ability prints a degree twice: the parser would keep only the
    last (PFSRD2-Parser-6w9e). Its bullets and table rows are part of it."""
    seen = set()
    for line in lines:
        if line.startswith("**") and not _is_label_line(line):
            seen = set()
        for degree in _DEGREE.findall(line):
            assert degree not in seen, f"{degree!r} is printed twice in one ability: {line[:60]!r}"
            seen.add(degree)


def _add_list_item(out, item):
    """AoN sets an ability's options as a list inside its entry, the last of out."""
    entry = out[-1].removesuffix("</span>")
    entry = entry.removesuffix("</ul>") if entry.endswith("</ul>") else entry + " <ul>"
    out[-1] = f"{entry}<li>{item}</li></ul></span>"


def _hanging_entry(line, hazard, link_traits):
    if re.match(r"\*\*(Melee|Ranged)\*\*", line):
        body = _inline(line)
        # AoN prints no multiple attack penalty on a hazard's Strike
        body = _link_strike_traits(body if hazard else add_map(body), link_traits)
    else:
        body = _inline(line, prose=True)
        if line.startswith("**Stealth**"):
            # A hazard's Stealth is a stat: AoN prints "Stealth -10" (Town Hall
            # Fire). A parenthesis is prose and keeps the en dash, as print and
            # AoN both do (Quicksand's "(or –10 and no minimum proficiency...)").
            assert re.fullmatch(
                r"[^()]*(\([^()]*\)[^()]*)*", body
            ), f"nested or open parenthesis: {line!r}"
            body = re.sub(
                r"\([^)]*\)|[^(]+",
                lambda m: m[0] if m[0].startswith("(") else _MINUS.sub("-", m[0]),
                body,
            )
        # Cantrips a ledger ruling says the book prints with no rank (Mirror Seer,
        # PZO12007): the parser fails any others that have none.
        body = body.replace("<b>Cantrips (unranked)</b>", "<b data-unranked>Cantrips</b>")
        body = body.replace("<b>(unranked)</b>", "<b data-unranked></b>")  # focus-spells-unranked
        body = _link_ability_traits(body, link_traits)
    # AoN sets a hazard's entries as plain runs, a creature's as hanging indents
    return body + "<br>" if hazard else f'<span class="hanging-indent">{body}</span>'


def statblock_html(
    block,
    source,
    source_aonid,
    page,
    edition,
    trait_aonid,
    skill_names=None,
    counts=None,
    trait_names=None,
    unlinked_skills=None,
    unlinked_traits=None,
):
    """AoN-shaped HTML for one statblock fence body (continuations joined).

    `edition` is the book's: legacy books get AoN's "Legacy Content" marker.
    `trait_aonid` maps a trait name to its AoN id, or None.
    `skill_names` / `trait_names` map a printed name to (ledger rule id, AoN name).
    `counts` (a Counter) tallies each printed-form rewrite and ledger rule.
    """
    skill_names = skill_names or {}
    trait_names = trait_names or {}
    unlinked_skills = unlinked_skills or {}
    counts = counts if counts is not None else collections.Counter()

    def link_traits(traits):
        return _link_trait_list(traits, trait_aonid, trait_names, counts, unlinked_traits)

    is_trait = functools.partial(
        _is_trait, trait_aonid=trait_aonid, trait_names=trait_names, unlinked=unlinked_traits
    )

    assert edition in ("legacy", "remastered"), edition
    joined = join_wrapped(
        [_rewrite(line, _PRINTED_LINE_STARTS, counts) for line in block.split("\n") if line.strip()]
    )
    lines = [entry for line in joined for entry in _split_spell_entries(line)]
    m = HEAD.match(lines[0])
    assert m, f"not a stat block header: {lines[0]!r}"
    name, kind, level = m[1], m[2].capitalize(), m[3].replace("–", "-")
    hazard = kind == "Hazard"
    out = [
        f'<h1 class="title">{html.escape(titlecase(name))}' f"<span>{kind} {level}</span></h1>",
    ]
    if edition == "legacy":
        out.append('<h3 class="title">Legacy Content</h3>')
    rest = lines[1:]
    if rest and rest[0].startswith("["):
        assert _TRAITS.fullmatch(rest[0]), f"text on the trait line: {rest[0]!r}"
        out.append("".join(_trait(t) for t in re.findall(r"\[([^\]]+)\]", rest[0])))
        out.append("<br>")
        rest = rest[1:]
    out.append(
        f'<b>Source</b> <a href="Sources.aspx?ID={source_aonid}">'
        f"<i>{html.escape(source)} pg. {page}</i></a><br>"
    )
    rest = [_printed_to_aon(line, counts) for line in rest]
    rest = _label_skills(rest, counts)
    rest = _languages_first(rest, counts)
    rest = _section_rules(rest, counts)  # first: the next two would take a rule for a stat line
    rest = _abilities_after_attributes(rest, counts)
    rest = _defenses_after_hp(rest, counts)
    rest = _numbered_options(rest, counts)
    _assert_degrees_once(rest)
    for line in rest:
        if line.startswith("- ") and out[-1].startswith('<span class="hanging-indent">'):
            item = _inline(line[2:], prose=True)
            _add_list_item(out, _link_item_traits(item, is_trait, link_traits))
        elif line == "---":
            if out[-1].endswith("<br>"):
                out[-1] = out[-1][: -len("<br>")]
            out.append("<hr>")
        elif _is_hanging(line):
            out.append(_hanging_entry(line, hazard, link_traits))
        elif line.startswith("**Skills**"):
            out.append(_link_skills(_inline(line), skill_names, unlinked_skills, counts) + "<br>")
        else:
            out.append(_inline(line) + "<br>")
    return '<div class="main" id="main"><hr><span>' + "".join(out) + "</span></div>"


_FENCE = re.compile(
    r"<!-- page pdf=\d+ printed=([^ ]*) -->|```statblock( continued(?: ([^\n]+))?)?\n(.*?)\n```",
    re.S,
)


def _statblocks(md):
    """[(body, printed page, offset of its first fence in md)]."""
    out, last, page = [], -1, None
    for m in _FENCE.finditer(md):
        if m[4] is None:
            page = m[1]
            continue
        cont, name, body = m[2], m[3], m[4]
        if cont and out:
            if name:
                owners = [n for n, (b, _, _) in enumerate(out) if b.split("\n", 1)[0] == name]
                # a named owner that isn't found would merge into the wrong block
                assert owners, f"continuation names no earlier block: {name!r}"
                last = owners[-1]
            out[last] = (out[last][0] + "\n" + body, out[last][1], out[last][2])
        else:
            out.append((body, page, m.start()))
            last = len(out) - 1
    return out


_ENTRY_HEADING = re.compile(r"^# (.+)$", re.M)
_PAGE_MARK = re.compile(r"<!-- page pdf=\d+ printed=([^ ]*) -->")


def entry_headings(md):
    """Per block (as statblocks), (text, printed page) of the nearest "# NAME"
    heading before it, or None. An entry's heading can be a page ahead of its
    stat block, and AoN and the book's own references cite the heading's page
    (Emaliza Zandivar, PZO90150: heading p86, block p87)."""
    heads = [(m.start(), m[1].strip()) for m in _ENTRY_HEADING.finditer(md)]
    marks = [(m.start(), m[1]) for m in _PAGE_MARK.finditer(md)]
    out = []
    for _, _, at in _statblocks(md):
        i = bisect.bisect(heads, (at,)) - 1
        if i < 0:
            out.append(None)
            continue
        pos, text = heads[i]
        j = bisect.bisect(marks, (pos,)) - 1
        out.append((text, marks[j][1] if j >= 0 else None))
    return out


def statblocks(md):
    """[(body, printed page)] with "continued" fences joined to their owner.

    A named continuation ("continued GIANT CR 9") goes to the block it names;
    an unnamed one to the block the previous fence went into (a page break).
    """
    return [(body, page) for body, page, _ in _statblocks(md)]


_COPYRIGHT = re.compile(r"^15\. COPYRIGHT NOTICE\s+(.*)$", re.M)
_ENTRY = re.compile(r"(\*{0,2})([^*©]+)\1 ?© \d{4},")
# what the books print after their last entry: the staff list, alone or in a
# panel, or the compatibility line
_SECTION_15_END = re.compile(r"(> \[!panel\] > )?\*\*PAIZO INC\*\*|This product is compliant")


def copyright_entries(md, book):
    """The book's printed OGL section 15 entries, [(title, html)], in order.

    An entry is a paragraph that opens with a title and a © year; a paragraph
    after an entry that breaks mid-credit ("Author:") continues it. The list
    ends at what the books print after it (_SECTION_15_END); any other
    paragraph there fails, since stopping on it would name the book after an
    earlier entry.
    """
    notices = list(_COPYRIGHT.finditer(md))
    assert len(notices) == 1, f"{book}: {len(notices)} section 15 notices"
    (m,) = notices
    entries = []
    for para in [m[1], *md[m.end() :].split("\n\n")]:
        para = " ".join(para.split())
        if not para:
            continue
        if _ENTRY.match(para):
            entries.append(para)
        elif _SECTION_15_END.match(para):
            break
        else:
            assert entries and entries[-1].endswith(
                ":"
            ), f"{book}: section 15 ends at {para[:60]!r}"
            entries[-1] += " " + para
    return [(_ENTRY.match(e)[2].strip(), _inline(e)) for e in entries]


_HEADING = re.compile(r"^(#+) (.+)$", re.M)
_SUBTIER = re.compile(r"\bSubtier (\d+)[–-](\d+)", re.I)


def subtiers(md):
    """Per statblocks() block, the "Subtier X–Y" its innermost enclosing heading
    prints ("### Subtier 1–2", "# Appendix 1: Subtier 1–2 Statistics"), or None.

    The book's running head (its title, reprinted as an H1 on each page) is not
    a heading: it would end an appendix's subtier at the next page break.
    """
    heads = [(m.start(), len(m[1]), m[2]) for m in _HEADING.finditer(md)]
    # ponytail: the running head is taken as the H1 printed most often; a book
    # without one loses only its most repeated H1 from nesting
    h1 = collections.Counter(text for _, depth, text in heads if depth == 1).most_common(1)
    running = h1[0][0] if h1 and h1[0][1] > 1 else None
    heads = [h for h in heads if h[2] != running]
    out = []
    for _, _, start in _statblocks(md):
        enclosing = []
        for pos, depth, text in heads:
            if pos > start:
                break
            while enclosing and enclosing[-1][0] >= depth:
                enclosing.pop()
            enclosing.append((depth, text))
        found = [m for _, text in reversed(enclosing) if (m := _SUBTIER.search(text))]
        # one printed subtier, one label, whatever dash or case the heading used
        out.append(f"Subtier {found[0][1]}–{found[0][2]}" if found else None)
    return out
