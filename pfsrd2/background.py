import re

from bs4 import BeautifulSoup

from pfsrd2.license import license_consolidation_pass, license_pass
from pfsrd2.schema import validate_against_schema
from pfsrd2.sql.sources import set_edition_from_db_pass
from pfsrd2.sql.traits import trait_db_pass
from universal.ability import parse_ability_from_html
from universal.action_block import extract_action_text
from universal.markdown import forbid_labels
from universal.markdown import markdown_pass as universal_markdown_pass
from universal.supersede import parse_and_write
from universal.universal import (
    aon_pass,
    build_object,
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
    mask_links,
    parse_universal,
    restructure_pass,
)
from universal.utils import (
    content_filter,
    extract_named_items,
    get_text,
    is_one_paren_group,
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
ITEM = r"\{\d+\}(?: Lore)?|(?:[A-Z][\w-]* )*Lore"
CHOICE = rf"(?:the |an? |any one )?(?:{ITEM})(?: skills?)?"
CHOICES = rf"{CHOICE}(?:(?:, {CHOICE})*(?:,? or {CHOICE})+)?"  # a list with no "or" is not a choice
REST = r"(?:(?! You )[^.])+"  # a note never runs into a sentence whose full stop is missing
PARENS = r" \([^()]+\)"
NOTE = (
    rf"(?:{PARENS}|(?: related | associated | appropriate | specializing | thematically | for | of | about "
    rf"| with |, depending |, which |, an? (?:uncommonly )?broad | (?=\{{)){REST})"
)
PICK = r"(?:one of )?(?:your choice of )?(?:either )?"
COUNTS = {"two": 2, "three": 3, "four": 4}
COUNT = rf"(?:(?P<count>{'|'.join(COUNTS)}) )?"
SKILL = re.compile(
    rf"{PICK}{COUNT}(?P<choices>{CHOICES})(?P<note>{NOTE})?"
    rf"|(?:{COUNT.replace('count', 'count_of')}(?:one )?of the following|the corresponding)"
    rf"(?: {ITEM}| lore)?(?: skills?)?(?P<reason>[^:]*): (?P<listed>{CHOICES})"
    rf"|your choice of (?P<kind>an? [a-z ]+ (?P<of_kind>{ITEM}) skill{PARENS})"
    # An open grant names no skill, so its wording is all there is to record
    rf"|(?P<open>(?:an additional|(?:any )?one) skill {REST}|your [^,.]+ skill)"
)
TRAINED = re.compile(
    r"You(?:'re| are| become)(?: also)? trained in (?P<skills>.+)\."
    r"|You gain (?P<gained>an? \{\d+\} skill .+)\."
)
NEXT_SKILL = re.compile(
    rf",? (?:and|as well as|plus) (?={PICK}{CHOICE}|one of the following|an additional skill"
    r"|your choice of an? )"
)
NEXT_IN_LIST = re.compile(rf", (?={CHOICE})|{NEXT_SKILL.pattern}")
FEAT_KIND = r"(?: general| skill| deviant| human ancestry)*"
# One sentence may grant several things; each becomes a sentence of its own
JOINED = (
    (re.compile(r"(\{\d+\}) and (?=\{\d+\} skill feats)"), r"\1. You gain "),
    (
        re.compile(rf",? and (?=the \{{\d+\}}{FEAT_KIND} feat|a \+1 )"),
        ". You gain ",
    ),
    (
        re.compile(
            r",? and (?:you )?gain (?=(?:the |a |one )?(?:\{|[A-Z]|bonus|resistance|following))"
        ),
        ". You gain ",
    ),
    (re.compile(r"(?:,? and you're|,? and are|, are|; you're) trained "), ". You're trained "),
    (re.compile(r"(?:, and you|(?<=feat),?(?: and)?) can "), ". You can "),
    (re.compile(r", but gain "), ". You gain "),
    (re.compile(r"(?<=feat) and have "), ". You have "),
    (re.compile(r", and your (?!choice)"), ". Your "),
    (re.compile(r",? (?:and also gain|as well as) the following "), ". You gain the following "),
)
CONDITION = re.compile(r"(?P<condition>(?:If|So long as|For the) [^,]+), you")
# A feat the character may gain later is not a grant
MENTION = re.compile(r"(?:If you later gain |You can gain )(?!.*\b(?:trained in|gain)\b)")
ABOUT_TRAINING = re.compile(
    r"\btrain(?:ed|ing) in\b|\bfeats?\b(?! of\b)|\bgain\b.*\b(?:feats?\b|Lore\b(?! checks\b))"
)
FEAT_NOTE = (
    rf"(?:{PARENS}|(?: with | in | for | related |, choosing |, but |, even if |; |—){REST})?"
)
FEAT = re.compile(
    rf"You(?: also)? gain (?:one skill feat of your choice between )?{PICK}(?:the )?"
    rf"(?P<choices>\{{\d+\}}(?: or \{{\d+\}})?)(?P<of>{PARENS})?"
    rf"(?: as a)?(?:{FEAT_KIND} feats?)?(?P<note>{FEAT_NOTE})\."
    rf"|You gain the (?P<first>\{{\d+\}}) skill feat or the (?P<second>\{{\d+\}}) skill feat"
    rf"(?P<second_note>{FEAT_NOTE})\."
    rf"|You gain (?P<open>one [A-Z]\w+ skill feat {REST})\."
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
    universal_markdown_pass(struct, struct["name"], "", fxn_valid_tags=forbid_labels)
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
    # Some grants are printed before the boosts
    training = _training(background["name"], f"{before} {after}")
    if after:
        background["benefits"] = _benefits(after, training)
    else:
        assert not training, f"{background['name']}: training but no benefits"


def _extract_called_actions(bs):
    """The actions AoN prints in full, each in a box under its own heading."""
    abilities = []
    for div in bs.find_all("div", class_="calledAction"):
        heading = div.find("h3").extract()
        name, link = extract_link(heading.find("a"))
        heading.find("a").decompose()
        icon = heading.find("span", class_="action")
        assert icon and get_text(heading).strip() == get_text(icon), f"{name}: heading {heading}"
        assert div.find("hr"), f"{name}: no rule between the fields and the description"
        ability = _ability(name, str(icon), link)
        ability["sources"] = extract_sources_from_bs(div)
        assert ability["sources"], f"{name} has no source"
        extract_action_text(ability, div, None)
        abilities.append(ability)
        div.decompose()
    return abilities


def _ability(name, html, link=None):
    ability = parse_ability_from_html(name, html, "called", link=link)
    assert re.search(r"\w", ability.get("text", "none")), f"{name}: stray {ability['text']!r}"
    return ability


def _extract_abilities(bs):
    """Abilities in the text: a bold name, then a bold field label."""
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
    extract_bold_fields(background, bs, set(CLOSING_LABELS), decompose=True, stop_at_br=True)
    for label, key in CLOSING_LABELS.items():
        printed = label.lower().replace(" ", "_")
        if printed in background:
            background[key] = background.pop(printed)
            extract_field_links(background, key)


def _extract_options(bs):
    """Named options to pick from, each a list item or a line that starts with its name."""
    options = []
    for name, text in extract_named_items(bs, _names_an_option):
        option = {"type": "section", "name": name.rstrip(":"), "text": text.strip(" :")}
        option["training"] = _training(option["name"], option["text"])
        extract_field_links(option, "text")
        options.append(option)
    assert len(options) != 1, f"One option is no choice; is it a mistyped label? {options}"
    return options


def _names_an_option(bold):
    name = get_text(bold).strip()
    if re.fullmatch(ATTRIBUTES, name):
        # An option's text ends at the next bold, which leaves that bold first in the line
        assert not _starts_a_line(bold), f"The option before {name} is cut short"
        return False
    assert _starts_a_line(bold), f"An unknown label in the text: {name}"
    return True


def _starts_a_line(bold):
    before = "".join(str(node) for node in reversed(list(bold.previous_siblings)))
    return before.endswith("<br/>")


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


def _benefits(html, training):
    benefits = {"type": "stat_block_section", "subtype": "background_benefits", "text": html}
    if training:
        benefits["training"] = training
    extract_field_links(benefits, "text")
    return benefits


def _training(name, html):
    """The skills and feats the text grants; a sentence about them that reads no known way fails."""
    bs = BeautifulSoup(html, "html.parser")
    links = mask_links(bs, mark=lambda number: f"{{{number}}}")
    for br in bs.find_all("br"):
        br.replace_with(" ")
    text = re.sub(r"\s+", " ", get_text(bs)).replace("’", "'").strip()
    skills, feats = [], []
    for sentence in _sentences(text):
        if not _read_feat_by_skill(sentence, links, feats) and not MENTION.match(sentence):
            _read_sentence(name, sentence, links, skills, feats)
    if not skills + feats:
        return None
    training = {"type": "stat_block_section", "subtype": "background_training"}
    training["skills"], training["feats"] = skills, feats
    return training


def _read_sentence(name, sentence, links, skills, feats):
    """Add every skill and feat the sentence grants, under its condition if it has one."""
    condition = CONDITION.match(sentence)
    if condition:
        sentence = "You" + sentence[condition.end() :].replace(" also become", " become")
    for joined, split in JOINED:
        sentence = joined.sub(split, sentence)
    for grant in _sentences(sentence):
        trained = _read_skills(grant, links)
        gained = _read_feats(grant, links)
        for entry in trained + gained:
            entry["condition"] = condition and condition["condition"]
        read = trained or gained or not _about_training(grant, links)
        assert read, f"{name}: unread training: {grant}"
        skills += trained
        feats += gained


def _sentences(text):
    return re.split(r"(?:(?<=[.!?])|(?<=[.!?]”)) (?=[A-Z])", text)


def _about_training(sentence, links):
    linked = (links[int(n)] for n in re.findall(r"\{(\d+)\}", sentence))
    return bool(
        TRAINED.fullmatch(sentence)
        or ABOUT_TRAINING.search(_note(sentence, links))
        or any(link.get("game-obj") == "Feats" for link in linked)
    )


def _read_skills(sentence, links):
    """The skills the sentence trains; none if it follows no known pattern."""
    trained = TRAINED.fullmatch(sentence)
    if not trained:
        return []
    skills = trained["skills"] or trained["gained"]
    separator = NEXT_SKILL if " or " in skills else NEXT_IN_LIST
    matches = [SKILL.fullmatch(part) for part in separator.split(skills)]
    if not all(matches):
        return []
    entries = []
    for match in matches:
        choices = match["choices"] or match["listed"] or match["of_kind"] or ""
        note = match["note"] or match["reason"] or match["kind"] or match["open"]
        entries.append(_entry("skill", re.findall(ITEM, choices), links, note))
        entries[-1]["count"] = COUNTS.get(match["count"] or match["count_of"])
    return entries


def _read_feats(sentence, links):
    """The feats the sentence grants; none if it follows no known pattern."""
    feat = FEAT.fullmatch(sentence)
    if not feat:
        return []
    if feat["open"]:
        return [_entry("feat", [], links, feat["open"])]
    if feat["first"]:
        entry = _entry("feat", [feat["first"], feat["second"]], links)
        entry["choices"][1]["note"] = _note(feat["second_note"], links)
        return [entry]
    choices = re.findall(ITEM, feat["choices"])
    if any(_resolve(choice, links)[1].get("game-obj") != "Feats" for choice in choices):
        return []  # an action or a trait, say
    return [_entry("feat", choices, links, feat["of"] or feat["note"])]


def _read_feat_by_skill(sentence, links, feats):
    """Add a feat that depends on the skill chosen; False if the sentence grants none."""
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
    if feats and any(
        "skill" in choice for choice in feats[-1]["choices"]
    ):  # the other half of the pair
        feats[-1]["choices"] += entry["choices"]
    else:
        feats.append(entry)
    return True


def _entry(kind, items, links, note=None):
    """One skill or feat gained, picked from its choices when there is more than one."""
    choices = []
    for item in items:
        name, link = _resolve(item, links)
        right = not link or link.get("game-obj") == f"{kind.title()}s"
        assert right, f"{name} is no {kind}: {link}"
        names = [name]
        if kind == "skill" and " or " in name:  # one link for "Darklands, Desert, or Jungle Lore"
            names = [f"{part.removesuffix(' Lore')} Lore" for part in re.split(r",? or |, ", name)]
        for name in names:
            choices.append(
                build_object("stat_block_section", f"{kind}_choice", name, {"link": link})
            )
    entry = {"type": "stat_block_section", "subtype": f"background_{kind}", "choices": choices}
    if note:
        entry["note"] = _note(note, links)
    return entry


def _note(note, links):
    note = re.sub(r"\{(\d+)\}", lambda match: links[int(match[1])]["name"], note).strip(" ,;—")
    return note[1:-1] if is_one_paren_group(note) else note


def _resolve(item, links):
    """The name and link behind a link's placeholder, or the plain name of an unlinked item."""
    if not item.startswith("{"):
        return item, None
    number, lore = re.fullmatch(r"\{(\d+)\}( Lore)?", item).groups()
    link = links[int(number)]
    if lore:  # the link is to the lore's topic, not to a skill
        return link["name"] + lore, None
    return link["name"], link
