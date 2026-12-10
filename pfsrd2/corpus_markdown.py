"""Render a corpus markdown stat block as AoN-shaped HTML.

pfsrd2-48e: the corpus (pfsrd2-corpus, docs/dialect.md) holds stat blocks as
```statblock fences. The creature parser reads AoN HTML, so this front end
writes each block in AoN's shape and hands it to the same pipeline, schema
and validation as every AoN page.
"""

import collections
import html
import re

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
_HEAD = re.compile(r"(.+?) (CREATURE) ([–-]?\d+)$")


def _inline(text):
    text = html.escape(text, quote=False)
    # The book prints minus as an en dash; AoN prints a hyphen. A range's dash
    # (1–4) follows a digit and stays.
    text = re.sub(r"(?<!\w)–(?=\d)", "-", text)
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
    return f'<span class="{cls}">{html.escape(label)}</span>'


def _link_skills(line, skill_names, counts):
    """Link each skill name on a **Skills** line to its AoN page.

    `skill_names` maps a printed name to the AoN skill it is (a ledger
    standing rule, e.g. PZO2102's "Craft"); the printed name is kept.
    """

    def link(m):
        name = m[2]
        lore = name.endswith(" Lore") or name.startswith("Lore (")
        if name in skill_names:
            rule, aon_name = skill_names[name]
            counts[rule] += 1
            name_for_id = aon_name
        else:
            name_for_id = name
        aonid = 8 if lore else _SKILLS.get(name_for_id)
        assert aonid, f"unknown skill: {name!r}"
        return f'{m[1]}<a href="Skills.aspx?ID={aonid}">{name}</a> {m[3]}'

    # The 2019 books sometimes drop the comma ("Diplomacy +26 Nature +23");
    # AoN restores it, and the parser splits on it.
    line = re.sub(r"(\d|\)) (?=[A-Z][\w' -]*? [+-]\d)", r"\1, ", line)
    # "Lore (any one subcategory) +14" carries its parenthetical in the name
    return re.sub(r"(</b> |, )([A-Z][\w' -]*?(?: \([^)]*\))?) ([+-]\d)", link, line)


def _link_trait_list(traits, trait_aonid, trait_names, counts):
    """Link each comma-separated trait to its AoN page, as AoN does.

    The trait name is the longest leading run of words the trait table knows:
    "thrown 20 feet" is Thrown, "deadly d10" is Deadly. `trait_names` maps a
    printed trait word to (ledger rule id, AoN trait word); the AoN word is
    written, since the trait object comes from the trait DB by name.
    """

    def link_one(item):
        words = item.split()
        if words and words[0] in trait_names:
            rule, words[0] = trait_names[words[0]]
            counts[rule] += 1
            item = " ".join(words)
        for n in range(len(words), 0, -1):
            aonid = trait_aonid(" ".join(words[:n]))
            if aonid:
                return f'<a href="Traits.aspx?ID={aonid}">{item}</a>'
        raise AssertionError(f"unknown trait: {item!r}")

    return ", ".join(link_one(i.strip()) for i in traits.split(","))


def _link_strike_traits(line, link_traits):
    """A Strike's traits sit in the parentheses before its Damage.

    The book ends some with a cross-reference ("sweep; page 313"); AoN does
    not print it, and it is navigation, not a trait.
    """
    line = re.sub(r"; page \d+\)(?=, <b>Damage</b>)", ")", line, count=1)
    return re.sub(
        r"\(([^)]*)\)(?=, <b>Damage</b>)",
        lambda m: f"({link_traits(m[1])})",
        line,
        count=1,
    )


def _link_ability_traits(line, link_traits):
    """An ability's traits sit in the parentheses right after its name and glyph."""
    return re.sub(
        r"^(<b>[^<]+</b>(?: <span class=\"action\"[^>]*>[^<]*</span>)? )\(([^)]*)\)",
        lambda m: f"{m[1]}({link_traits(m[2])})",
        line,
        count=1,
    )


def _add_map(line):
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


def _ordinal(n):
    return f"{n}" + ("th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def _add_spell_ranks(line, spell_rank, counts):
    """Print the ranks AoN prints and the book leaves out.

    The book lists rituals bare ("**Divine Rituals** DC 32; *geas*") and a
    constant spell without its rank ("**Constant** *speak with plants*"); AoN
    prints "**3rd** *geas*" and "**Constant** **(4th)**", and the parser needs
    the rank. `spell_rank(name, ritual)` gives the book edition's rank.
    """
    if re.match(r"\*\*[\w ]*Rituals\*\*", line):
        parts = line.split("; ")
        for k, part in enumerate(parts[1:], 1):
            if re.fullmatch(r"[a-z][\w' -]*", part):
                # printed in roman, not italics ("**Rituals** DC 26; infernal pact", Erinys)
                counts["ritual-in-roman"] += 1
                part = f"*{part}*"
            m = re.match(r"\*([^*]+)\*", part)
            if m:
                rank = spell_rank(m[1], ritual=True)
                assert rank, f"unknown ritual: {m[1]!r}"
                parts[k] = f"**{_ordinal(rank)}** {part}"
        return "; ".join(parts)

    def constant(m):
        rank = spell_rank(m[1], ritual=False)
        assert rank, f"unknown constant spell: {m[1]!r}"
        return f"**Constant** **({_ordinal(rank)})** *{m[1]}*"

    return re.sub(r"\*\*Constant\*\* \*([^*]+)\*(?![^;]*\*[^*;]+\*)", constant, line)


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
    # "plus 1d6 evil, Improved Grab, and whip" -> "plus 1d6 evil and Improved Grab and whip"
    # (Balor, Phistophilus, Black Pudding): the book lists riders with an Oxford comma
    (
        "damage-rider-list",
        r"^(\*\*(?:Melee|Ranged)\*\* .*\*\*Damage\*\* [^,;]*), ([^,;]+), and ([^,;]+)$",
        r"\1 and \2 and \3",
    ),
]

# Printed shapes that are not separators: a label word, a reordering. Same
# content, but held apart from _PRINTED_FORMS so the PM can rule on them.
_PRINTED_SHAPES = [
    # "*remove fear* (at will) **2nd** *invisibility*" -> "(at will); **2nd**": the
    # book sometimes drops the semicolon between ranks (Balisse, Succubus, Marid)
    (
        "spell-rank-semicolon",
        r"(?<=[)*]) (?=\*\*(?:\d+(?:st|nd|rd|th)|Cantrips|Constant)\b)",
        "; ",
    ),
    # "**Language** Common" -> "**Languages** Common" (Hill Giant; PZO2102 pdf 171, printed 170)
    ("language-singular", r"^\*\*Language\*\* ", "**Languages** "),
    # "**HP** (body) 90, hydra regeneration" -> "**HP** 90 ([body], hydra regeneration)" (Hydra; PZO2102 pdf 211, printed 210)
    # "**Constant (5th)** *tongues*" -> "**Constant** **(5th)** *tongues*" (Succubus)
    (
        "rank-in-constant-label",
        r"\*\*Constant \((\d+(?:st|nd|rd|th))\)\*\*",
        r"**Constant** **(\1)**",
    ),
    # "**Melee** wave +24 [one-action] (reach" / "**Melee** jaws [one-action] +21":
    # the glyph is printed after the name (Elemental Tsunami pdf 9264-line page,
    # Dragon Turtle); AoN and the parser want it first
    (
        "strike-glyph-after-name",
        r"^(\*\*(?:Melee|Ranged)\*\*) ([^\[(]*?) (\[one-action\]) ",
        r"\1 \3 \2 ",
    ),
    ("hp-part-first", r"^\*\*HP\*\* \((\w+)\) (\d+), ([^;]*)", r"**HP** \2 ([\1], \3)"),
]


def _printed_to_aon(line, counts):
    for name, pattern, repl in _PRINTED_FORMS + _PRINTED_SHAPES:
        line, n = re.subn(pattern, repl, line)
        counts[name] += n
    return line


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


def _titlecase(name):
    return " ".join(w.capitalize() for w in name.split())


def _is_hanging(line):
    """A line AoN sets as a hanging-indent entry: a strike or a named ability."""
    m = re.match(r"\*\*(.+?)\*\*", line)
    return (
        bool(m)
        and m.end() < len(line)
        and not re.match(r"\*\*(Perception|Languages|Skills|Str|Items|AC|HP|Speed)\*\*", line)
    )


def _join_wrapped(lines):
    """Join a field's wrapped tail back onto it ("(see" / "Choose Weakness)")."""
    out = []
    for line in lines:
        # A line ending on a bare label ("... **Cantrips**") wrapped before
        # its value, even when the value opens bold ("**(1st)** *light*").
        bare_label = out and re.search(r"[;,] \*\*[^*]+\*\*$", out[-1])
        # a spell list wraps onto a line opening with its next rank
        next_rank = (
            out
            and re.match(r"\*\*[\w ]*(Spells|Rituals)\*\*", out[-1])
            and re.match(r"\*\*(\d+(st|nd|rd|th)|Cantrips|Constant)\*\*", line)
        )
        # a Strike wraps before its Damage/Effect; the book prints no comma
        # at the break ("(agile, ... magical)" / "**Damage** 1d8 ...", Cacodaemon)
        strike_tail = (
            out
            and re.match(r"\*\*(Melee|Ranged)\*\*", out[-1])
            and not re.search(r"\*\*(Damage|Effect)\*\*", out[-1])
            and re.match(r"\*\*(Damage|Effect)\*\* ", line)
        )
        if strike_tail:
            out[-1] += ", " + line
        elif out and (bare_label or next_rank or not re.match(r"\*\*|---$|- |\||\[", line)):
            out[-1] += " " + line
        else:
            out.append(line)
    return out


def statblock_html(
    block,
    source,
    source_aonid,
    page,
    edition,
    trait_aonid,
    spell_rank,
    skill_names=None,
    counts=None,
    trait_names=None,
):
    """AoN-shaped HTML for one statblock fence body (continuations joined).

    `edition` is the book's: legacy books get AoN's "Legacy Content" marker.
    `trait_aonid` maps a trait name to its AoN id, or None.
    `spell_rank(name, ritual)` gives a spell's or ritual's rank, or None.
    `skill_names` / `trait_names` map a printed name to (ledger rule id, AoN name).
    `counts` (a Counter) tallies each printed-form rewrite and ledger rule.
    """
    skill_names = skill_names or {}
    trait_names = trait_names or {}
    counts = counts if counts is not None else collections.Counter()

    def link_traits(traits):
        return _link_trait_list(traits, trait_aonid, trait_names, counts)

    assert edition in ("legacy", "remastered"), edition
    lines = _join_wrapped([line for line in block.split("\n") if line.strip()])
    m = _HEAD.match(lines[0])
    assert m, f"not a creature header: {lines[0]!r}"
    name, kind, level = m[1], m[2].capitalize(), m[3].replace("–", "-")
    out = [
        f'<h1 class="title">{html.escape(_titlecase(name))}' f"<span>{kind} {level}</span></h1>",
    ]
    if edition == "legacy":
        out.append('<h3 class="title">Legacy Content</h3>')
    rest = lines[1:]
    if rest and rest[0].startswith("["):
        out.append("".join(_trait(t) for t in re.findall(r"\[([^\]]+)\]", rest[0])))
        out.append("<br>")
        rest = rest[1:]
    out.append(
        f'<b>Source</b> <a href="Sources.aspx?ID={source_aonid}">'
        f"<i>{html.escape(source)} pg. {page}</i></a><br>"
    )
    rest = _languages_first([_printed_to_aon(line, counts) for line in rest], counts)
    for line in rest:
        line = _add_spell_ranks(line, spell_rank, counts)
        if line == "---":
            if out[-1].endswith("<br>"):
                out[-1] = out[-1][: -len("<br>")]
            out.append("<hr>")
        elif _is_hanging(line):
            body = _inline(line)
            if re.match(r"\*\*(Melee|Ranged)\*\*", line):
                body = _link_strike_traits(_add_map(body), link_traits)
            else:
                body = _link_ability_traits(body, link_traits)
            out.append(f'<span class="hanging-indent">{body}</span>')
        elif line.startswith("**Skills**"):
            out.append(_link_skills(_inline(line), skill_names, counts) + "<br>")
        else:
            out.append(_inline(line) + "<br>")
    return '<div class="main" id="main"><hr><span>' + "".join(out) + "</span></div>"


_FENCE = re.compile(
    r"<!-- page pdf=\d+ printed=([^ ]*) -->|```statblock( continued(?: ([^\n]+))?)?\n(.*?)\n```",
    re.S,
)


def statblocks(md):
    """[(body, printed page)] with "continued" fences joined to their owner.

    A named continuation ("continued GIANT CR 9") goes to the block it names;
    an unnamed one to the block the previous fence went into (a page break).
    """
    out, last, page = [], -1, None
    for m in _FENCE.finditer(md):
        if m[4] is None:
            page = m[1]
            continue
        cont, name, body = m[2], m[3], m[4]
        if cont and out:
            if name:
                owners = [n for n, (b, _) in enumerate(out) if b.split("\n", 1)[0] == name]
                last = owners[-1] if owners else last
            out[last] = (out[last][0] + "\n" + body, out[last][1])
        else:
            out.append((body, page))
            last = len(out) - 1
    return out
