import re

from bs4 import BeautifulSoup

from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import set_edition_from_db_pass
from pfsrd2.sql.traits import trait_db_pass
from universal.ability import parse_ability_from_html
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    edition_pass,
    extract_bold_fields,
    extract_field_links,
    extract_legacy_marker,
    extract_link,
    extract_sources_from_bs,
    extract_span_traits,
    extract_title_link,
    game_id_pass,
    handle_alternate_link,
    parse_universal,
    restructure_pass,
)
from universal.utils import (
    content_filter,
    get_text,
    nodes_after,
    pfs_icon_filter,
    pfs_pass,
    remove_empty_fields,
    strip_block_tags,
    trim_breaks,
)

LABELS = {"Region", "Access", "Prerequisites"}
CLOSING_LABELS = {
    "Connection:": "connection",
    "Reputation Points:": "reputation_points",
    "Special": "special",
}
ABILITY_LABELS = {"Frequency", "Trigger", "Requirements", "Effect"}

ATTRIBUTE = "Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma"
ATTRIBUTES = rf"(?:{ATTRIBUTE})(?:(?:, or |, | or )(?:{ATTRIBUTE}))*"
BOOST = r"(?:ability|attribute) boost"
RESTRICTION = (
    r"(?P<restriction>an (?:ability|attribute) specified in (?:the |your )[^.,]+?"  # Raised by Belief
    r"|(?:the (?:ability|attribute)(?: score)? tied to )?your [^.,]+?)"  # card's suit, sign
)
BOOSTS = re.compile(
    rf"Choose two {BOOST}s\. One(?: boost)? must be (?:to )?(?:(?P<attributes>{ATTRIBUTES})"
    rf"|{RESTRICTION}),? and (?:one is|the other is) a free {BOOST}\."
    rf"|(?:You gain|Choose) one {BOOST}\. It must be (?:to )?(?P<only>{ATTRIBUTES})\."
    rf"|You gain (?P<free>two|three) free {BOOST}s[.;] [Yy]ou choose (?:one|two), "
    r"and the GM chooses (?:one|the other|the third)[^.]*\."
)
COUNTS = {"two": 2, "three": 3}

# Backgrounds that word their training in a way of their own; only the text holds it
FREE_FORM_TRAINING = {
    "Banished Celestial",
    "Bookish Providence",
    "Brevic Outcast",
    "Child of Notoriety",
    "Chosen One",
    "Close Ties",
    "Concordance Researcher",
    "Concordance Scout",
    "Crown of Chaos",
    "Eagle Hunter",
    "Eclipseborn",
    "Elementally Infused",
    "Fated Rival",
    "Feral Child",
    "Fiendbreaking Pilgrim",
    "Godless Graycloak",
    "Hammered by Fate",
    "Haunted",
    "Hermean Heritor",
    "Kaiju Stalker",
    "Keys to Destiny",
    "Mechanical Symbiosis",
    "Mystic Tutor",
    "Nirmathi Guerrilla",
    "Planar Migrant",
    "Professional Letter Writer",
    "Raised by Belief",
    "Reborn Soul",
    "Returned",
    "Royalty",
    "Student of Archery",
    "Tall-Tale",
    "Tech-Reliant",
    "Time Traveler",
    "Writ in the Stars",
}
ITEM = r"\{\d+\}|(?:[A-Z][\w-]* )*Lore"
CHOICE = rf"(?:the |an? )?(?:{ITEM})(?: skills?)?"
CHOICES = rf"{CHOICE}(?:(?:, {CHOICE})*(?:,? or {CHOICE})+)?"  # a list with no "or" is not a choice
REST = r"(?:(?! You )[^.])+"  # a note never runs into a sentence whose full stop is missing
PARENS = r" \((?:[^()]|\([^()]*\))+\)"
NOTE = (
    rf"(?:{PARENS}|(?: related | associated | appropriate | specializing | thematically | for | of | about "
    rf"| with |, an? (?:uncommonly )?broad | (?=\{{)){REST})"
)
PICK = r"(?:one of )?(?:your choice of )?(?:either )?"
SKILLS = rf"{PICK}(?P<choices>{CHOICES})(?P<note>{NOTE})?"
TRAINED = re.compile(
    r"(?:(?P<condition>If you have the \w+ persona trait), you also become"
    r"|You(?:'re| are)(?: also)?) trained in (?P<skills>.+)\."
)
NEXT_SKILL = re.compile(rf",? (?:and|as well as|plus) (?={PICK}{CHOICE})")
NEXT_IN_LIST = re.compile(rf", (?={CHOICE})|{NEXT_SKILL.pattern}")
# "..., and you gain the X feat" is a sentence of its own
JOINED = (
    (
        re.compile(r",? and (?:you )?gain (?=(?:the |a )?(?:\{|[A-Z]|bonus|resistance))"),
        ". You gain ",
    ),
    (re.compile(r",? and you're trained "), ". You're trained "),
    (re.compile(r", and you can "), ". You can "),
    (re.compile(r",? (?:and also gain|as well as) the following "), ". You gain the following "),
)
FEAT_NOTE = rf"(?:{PARENS}|(?: with | in | for | related |, choosing |, but |; |—){REST})?"
FEAT = re.compile(
    rf"You(?: also)? gain {PICK}(?:the )?(?P<choices>\{{\d+\}}(?: or \{{\d+\}})?)"
    rf"(?: as a)?(?: general| skill)? feats?(?P<note>{FEAT_NOTE})\."
)
FEAT_BY_SKILL = re.compile(r"You gain a skill feat: (?P<pairs>.+)\.")
FEAT_IF_CHOSEN = re.compile(r"(\{\d+\}) if you chose (\{\d+\}|[A-Z]\w+)")
IF_CHOSEN_FEAT = re.compile(
    r"If you (?:choose|chose|selected) (\{\d+\}|[A-Z]\w+), you gain the (\{\d+\}) skill feat"
    rf"({FEAT_NOTE})\."
)


def parse_background(filename, options):
    return parse_and_write(filename, options, _background_struct)


def _background_struct(filename, options):
    """Every pass up to a validated background; parse_and_write decides whether to write it."""
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=1,
        cssclass="main",
        pre_filters=[pfs_icon_filter(pfs_found), content_filter],
    )
    alternate_link = handle_alternate_link(details)
    struct = restructure_background_pass(details)
    if alternate_link:
        struct["alternate_link"] = alternate_link
    pfs_pass(struct, find_background(struct), pfs_found)
    background_struct_pass(struct)
    aon_pass(struct, filename.split("/")[-1])
    restructure_pass(struct, "background", find_background)
    struct["edition"] = edition_pass(struct.pop("sections"))
    game_id_pass(struct)
    set_edition_from_db_pass(struct)
    trait_db_pass(struct, pre_process=_split_trait_value)
    license_pass(struct)
    license_consolidation_pass(struct)
    strip_block_tags(struct, extra_tags=["u"])
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=_valid_tags)
    remove_empty_fields(struct)
    if not options.skip_schema:
        struct["schema_version"] = 1.0
        validate_against_schema(struct, "background.schema.json")
    return struct


def _split_trait_value(trait, parent, curs):
    """ "Legacy - Age of Ashes" is the Legacy trait, for that campaign."""
    trait["name"], _, value = trait["name"].partition(" - ")
    if value:
        trait["value"] = value


def _valid_tags(struct, name, path, validset):
    """A bold or a rule left in a background's text is a label the parser missed."""
    if "/license" not in path:
        validset -= {"b", "hr"}


def restructure_background_pass(details):
    assert len(details) == 1, f"Expected one section, got {len(details)}"
    background = details[0]
    background["type"] = "stat_block_section"
    background["subtype"] = "background"
    return {"type": "background", "sections": [background]}


def find_background(struct):
    for section in struct["sections"]:
        if section.get("subtype") == "background":
            return section


def background_struct_pass(struct):
    """Read the background's fields out of its title and its text."""
    background = find_background(struct)
    badges = [section.pop("name") for section in background["sections"]]
    badges += [background.pop("subname")] if "subname" in background else []
    assert badges == ["Background"], f"Unknown title: {badges}"
    del background["sections"]
    bs = BeautifulSoup(background["name"] + background.pop("text"), "html.parser")
    struct["name"] = background["name"] = extract_title_link(bs, "Backgrounds")
    extract_legacy_marker(bs, struct)

    abilities = _extract_called_actions(bs)
    extract_span_traits(background, bs)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"
    extract_bold_fields(background, bs, LABELS, decompose=True, stop_at_br=True)
    for key in ("region", "access", "prerequisite"):
        if key in background:
            background[key] = background[key].lstrip(": ")
            extract_field_links(background, key)
    _extract_closing_fields(background, bs)
    background["abilities"] = _extract_abilities(bs) + abilities
    background["options"] = _extract_options(bs)

    before, boosts, after = _split_on_boosts(background, bs)
    background["attribute_boosts"] = boosts
    background["text"] = before
    extract_field_links(background, "text")
    if after:
        background["benefits"] = _benefits(background["name"], after)


def _extract_called_actions(bs):
    """The actions AoN prints in full, each in a box under its own heading."""
    abilities = []
    for div in bs.find_all("div", class_="calledAction"):
        heading = div.find("h3")
        name, link = extract_link(heading.find("a"))
        heading.replace_with(heading.find("span", class_="action"))
        sources = extract_sources_from_bs(div)
        fields, effect = "".join(map(str, div.contents)).split("<hr/>")
        ability = _ability(name, fields, link)
        assert "text" not in ability, f"{name}: text before the rule: {ability['text']}"
        effect = _ability(name, effect)
        links = ability.get("links", []) + effect.get("links", [])
        ability.update(effect, sources=sources, links=links)
        abilities.append(ability)
        div.decompose()
    return abilities


def _ability(name, html, link=None):
    ability = parse_ability_from_html(name, html, "called", link=link)
    assert re.search(r"\w", ability.get("text", "none")), f"{name}: stray {ability['text']!r}"
    return ability


def _extract_abilities(bs):
    """Abilities in the text: a bold name, an action icon or traits, then the fields."""
    names = [bold for bold in bs.find_all("b") if _names_an_ability(bold)]
    abilities = []
    for bold in names:
        nodes = nodes_after(bold, stop=lambda label: any(label is name for name in names))
        html = "".join(str(node.extract()) for node in nodes)
        abilities.append(_ability(get_text(bold).strip(), trim_breaks(html)))
        bold.decompose()
    return abilities


def _names_an_ability(bold):
    label = bold.find_next_sibling("b")
    return (
        get_text(bold).strip() not in ABILITY_LABELS
        and label is not None
        and get_text(label).strip() in ABILITY_LABELS
    )


def _extract_closing_fields(background, bs):
    """Labels after the benefits: a player's guide's standing with an NPC, or a note."""
    for bold in bs.find_all("b"):
        label = get_text(bold).strip()
        key = CLOSING_LABELS.get(label)
        if not key:
            continue
        assert key not in background, f"{background['name']}: {label} is printed twice"
        nodes = nodes_after(bold, stop_at_br=True)
        background[key] = "".join(str(node.extract()) for node in nodes).strip()
        assert background[key], f"{background['name']}: {label} has no value"
        extract_field_links(background, key)
        bold.decompose()


def _extract_options(bs):
    """Named options to pick from, each a list item or a line that starts with its name."""
    options = []
    for bold in bs.find_all("b"):
        name = get_text(bold).strip()
        if re.fullmatch(ATTRIBUTES, name):
            continue
        item = bold.parent if bold.parent.name == "li" else None
        text = "".join(str(node.extract()) for node in nodes_after(bold, stop_at_br=not item))
        assert item or _starts_a_line(bold), f"An unknown label in the text: {name}"
        option = {"type": "section", "name": name.rstrip(":"), "text": text.strip(" :")}
        assert option["text"], f"An option with no text: {name}"
        extract_field_links(option, "text")
        options.append(option)
        bold.decompose()
        if item:
            assert not get_text(item).strip(), f"Text beside the option {name}: {item}"
            item.decompose()
    for ul in bs.find_all("ul"):
        if not get_text(ul).strip():
            ul.decompose()
    return options


def _starts_a_line(bold):
    before = "".join(str(node) for node in reversed(list(bold.previous_siblings)))
    return before.rstrip().endswith("<br/>")


def _split_on_boosts(background, bs):
    """The text before the attribute boosts, the boosts, and the benefits after them."""
    for bold in bs.find_all("b"):
        bold.unwrap()
    html = re.sub(r"\s+", " ", str(bs))
    html = re.sub(r"(<br/> ?){3,}", "<br/><br/>", html)  # an option left its line's break
    matches = list(BOOSTS.finditer(html))
    assert len(matches) == 1, f"{background['name']}: {len(matches)} attribute boost entries"
    (match,) = matches
    boosts = {"type": "stat_block_section", "subtype": "attribute_boosts", "text": match[0]}
    attributes = match["attributes"] or match["only"]
    if attributes:
        boosts["attributes"] = re.findall(ATTRIBUTE, attributes)
    boosts["restriction"] = match["restriction"]
    boosts["free"] = COUNTS[match["free"]] if match["free"] else int(not match["only"])
    return trim_breaks(html[: match.start()]), boosts, trim_breaks(html[match.end() :])


def _benefits(name, html):
    benefits = {"type": "stat_block_section", "subtype": "background_benefits", "text": html}
    training = _training(name, html)
    if training:
        benefits["training"] = training
    extract_field_links(benefits, "text")
    return benefits


def _training(name, html):
    """The skills and feats, when every sentence about them follows a known pattern."""
    bs = BeautifulSoup(html, "html.parser")
    links = []
    for a in bs.find_all("a"):
        a.replace_with(f"{{{len(links)}}}")
        links.append(extract_link(a)[1])
    for br in bs.find_all("br"):
        br.replace_with(" ")
    text = re.sub(r"\s+", " ", get_text(bs)).replace("’", "'").strip()
    for joined, split in JOINED:
        text = joined.sub(split, text)
    skills, feats, unknown = [], [], []
    for sentence in re.split(r"(?<=\.) (?=[A-Z])", text):
        known = _read_skills(sentence, links, skills) or _read_feats(sentence, links, feats)
        if not known and _about_training(sentence, links):
            unknown.append(sentence)
    free_form = name in FREE_FORM_TRAINING
    assert bool(unknown) == free_form, f"{name}: training {unknown or 'is no longer free-form'}"
    if unknown or not skills + feats:
        return None
    training = {"type": "stat_block_section", "subtype": "background_training"}
    training["skills"], training["feats"] = skills, feats
    return training


def _about_training(sentence, links):
    linked = (links[int(n)] for n in re.findall(r"\{(\d+)\}", sentence))
    return "trained in" in sentence or any(link.get("game-obj") == "Feats" for link in linked)


def _read_skills(sentence, links, skills):
    """Add the skills the sentence trains; False if it follows no known pattern."""
    trained = TRAINED.fullmatch(sentence)
    if not trained:
        return False
    separator = NEXT_SKILL if " or " in trained["skills"] else NEXT_IN_LIST
    matches = [re.fullmatch(SKILLS, part) for part in separator.split(trained["skills"])]
    if not all(matches):
        return False
    for match in matches:
        entry = _entry("skill", re.findall(ITEM, match["choices"]), links, match["note"])
        entry["condition"] = trained["condition"]
        skills.append(entry)
    return True


def _read_feats(sentence, links, feats):
    """Add the feats the sentence grants; False if it follows no known pattern."""
    feat = FEAT.fullmatch(sentence)
    if feat:
        feats.append(_entry("feat", re.findall(ITEM, feat["choices"]), links, feat["note"]))
        return True
    by_skill = FEAT_BY_SKILL.fullmatch(sentence)
    if by_skill:
        pairs = [FEAT_IF_CHOSEN.fullmatch(p) for p in re.split(r",? or ", by_skill["pairs"])]
        if not all(pairs):
            return False
        feats.append(_entry("feat", [pair[1] for pair in pairs], links))
        for choice, pair in zip(feats[-1]["choices"], pairs, strict=True):
            choice["skill"] = _resolve(pair[2], links)[0]
        return True
    chosen = IF_CHOSEN_FEAT.fullmatch(sentence)
    if not chosen:
        return False
    entry = _entry("feat", [chosen[2]], links)
    skill = _resolve(chosen[1], links)[0]
    entry["choices"][0].update(skill=skill, note=_note(chosen[3], links))
    if feats and "skill" in feats[-1]["choices"][0]:  # the other half of the pair
        feats[-1]["choices"] += entry["choices"]
    else:
        feats.append(entry)
    return True


def _entry(kind, items, links, note=None):
    """One skill or feat gained, picked from its choices when there is more than one."""
    choices = []
    for item in items:
        name, link = _resolve(item, links)
        names = [name]
        if " or " in name:  # one link for "Darklands, Desert, or Jungle Lore"
            names = [f"{part.removesuffix(' Lore')} Lore" for part in re.split(r",? or |, ", name)]
        for name in names:
            choices.append(
                {"type": "stat_block_section", "subtype": f"{kind}_choice", "name": name}
            )
            choices[-1]["link"] = link
    entry = {"type": "stat_block_section", "subtype": f"background_{kind}", "choices": choices}
    if note:
        entry["note"] = _note(note, links)
    return entry


def _note(note, links):
    note = re.sub(r"\{(\d+)\}", lambda match: links[int(match[1])]["name"], note).strip(" ,;—")
    return note[1:-1] if re.fullmatch(PARENS, f" {note}") else note


def _resolve(item, links):
    """The name and link behind a link's placeholder, or the plain name of an unlinked item."""
    if not item.startswith("{"):
        return item, None
    link = links[int(item[1:-1])]
    return link["name"], link
