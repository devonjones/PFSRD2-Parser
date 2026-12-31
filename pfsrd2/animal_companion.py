"""Animal companions, the undead and the unique ones among them, and the options that advance
them (Nimble, Savage, the specializations).

AoN serves all their lists from AnimalCompanions.aspx. Each has its own ids, except that the
undead share the companions'. So href_filter gives the undead the companions' game-obj and each
other list its own, and a page's title link says which one it is on."""

import re

from bs4 import BeautifulSoup

from pfsrd2.action import extract_action_type
from pfsrd2.constants import CREATURE_ATTRIBUTES
from pfsrd2.creatures import process_hp, process_speed
from pfsrd2.lore import finish_page, start_page
from pfsrd2.printed_strikes import creature_trait_value
from pfsrd2.trait import extract_starting_traits
from universal.action_block import box_action_filter, extract_called_actions
from universal.attack import parse_attack_damage
from universal.creatures import universal_handle_special_senses
from universal.link_edition import link_edition_pass
from universal.supersede import cited_books, parse_and_write
from universal.universal import (
    build_object,
    edition_pass,
    extract_field_links,
    extract_link_list,
    extract_modifiers,
    extract_sources_from_bs,
    extract_span_traits,
    extract_title_link,
    get_links,
    handle_alternate_link,
    link_objects,
    page_link,
    parse_universal,
    walk_sections,
)
from universal.utils import (
    content_filter,
    parse_defense_line,
    pfs_icon_filter,
    pfs_pass,
    plain_text,
    split_lines,
    split_maintain_parens,
    trim_breaks,
)

OPTIONS = {"AdvancedCompanions": "advanced", "SpecializedCompanions": "specialization"}
SPOILERS = re.compile(r"This Animal Companion may contain spoilers from the (.+)")
SIZES = re.compile(r"(?:Tiny|Small|Medium|Large|Huge)(?: or (?:Small|Medium|Large))*")
ATTRIBUTES = re.compile(
    ", ".join(rf"{name.capitalize()} ([+-]\d+)" for name in CREATURE_ATTRIBUTES)
)
ATTACK = re.compile(r"(?P<weapon>[a-z ]+?)(?: (?P<traits>\(.+?\)))?, <b>Damage</b> (?P<damage>.+)")
# Every word the books use in these places, so that any other text fails
DAMAGE_TYPES = {"bludgeoning", "fire", "negative", "piercing", "slashing"}
EFFECT_NOTE = re.compile(r"(?P<effect>Grab|poison)(?: \((?P<note>[^()]+)\))?")
HIT_POINTS = re.compile(r"[1-9]\d*(?: \(void healing\))?")
SENSES_WITHOUT_LINK = {"blood scent", "echolocation", "motion sense"}
PRECISIONS = {"imprecise", "precise"}
MOUNT = re.compile(r"(<a [^>]*>mount</a>)(?: at (?P<level>\d+)th level)?(?:; (?P<rest>.+))?")
PROTECTIONS = {"Immunities": "immunity", "Weaknesses": "weakness", "Resistances": "resistance"}
PROTECTION = re.compile(rf"<i>({'|'.join(PROTECTIONS)})</i> (.+?)(?=, <i>|$)")
# Only the two sentences that give it to the companion itself, always and to everyone
IMMUNITY = re.compile(
    r"(?:It has (?:<a [^>]*>)?"
    r"|(?<= trait, )granting it <a [^>]*>void healing</a> and )"
    r"immunity(?:</a>)? to (.+?)\.",
)
EQUAL_TO_LEVEL = re.compile(r"(.+) \(equal to the [a-z ]+'s level\)")
MOTION_SENSE = re.compile(r"an (<a [^>]*>imprecise) sense(</a>) with a range of (\d+ feet)\.")
REQUIREMENT = re.compile(
    r"[^.]*(?: can only be selected by (?P<choice>djinni|efreeti|marid|shaitan)-touched companions"
    r"|, a megafauna companion instead can choose to become a [^.]+)\."
)


def parse_animal_companion(filename, options):
    return parse_and_write(
        filename, options, _companion_struct, subdir="animal_companions", unique=True
    )


def parse_companion_advancement(filename, options):
    return parse_and_write(
        filename, options, _advancement_struct, subdir="companion_advancements", unique=True
    )


def _companion_struct(filename, options):
    lists = ("AnimalCompanions", "UniqueCompanions")
    struct, companion, bs = _start(filename, "animal_companion", lists)
    if struct["game-obj"] == "UniqueCompanions":  # only what differs from its base companion
        _read_front(struct, companion, bs)
        _read_lines(companion, bs, _UNIQUE_READERS)
        return _finish(struct, options)
    (maneuver,) = extract_called_actions(bs)
    _read_front(struct, companion, bs)
    _read_lines(companion, bs, _READERS, _OPTIONAL)
    _read_maneuver(struct, companion, maneuver)
    return _finish(struct, options)


def _advancement_struct(filename, options):
    struct, advancement, bs = _start(filename, "companion_advancement", OPTIONS)
    advancement["kind"] = OPTIONS[struct["game-obj"]]
    _read_front(struct, advancement, bs)
    html = trim_breaks(str(bs))
    access = re.match(r"<b>Access</b> (.+?)<br/>", html)
    if access:
        _read_access(advancement, access[1])
        html = html[access.end() :]
    assert "<b>" not in html, f"{struct['name']}: a label, {html}"
    advancement["text"] = html
    extract_field_links(advancement, "text")
    _read_requirement(advancement)
    if struct["name"] == "Genie-Touched":
        advancement["choices"] = _read_genies(advancement["text"])
    return _finish(struct, options)


def _read_requirement(advancement):
    """The companion that an option is limited to, which print says in the option's text."""
    match = REQUIREMENT.search(advancement["text"])
    rest = REQUIREMENT.sub("", advancement["text"], count=1)
    unread = REQUIREMENT.search(rest) or re.search(r"\bonly\b", rest, re.I)
    assert not unread, f"Unknown limit: {advancement}"
    if not match:
        return
    requirement = _text_object("companion_requirement", match[0])
    if match["choice"]:
        requirement["choice"] = match["choice"]
        requirement["link"] = page_link("Genie-Touched", "AdvancedCompanions", 4)
    advancement["companion_requirement"] = requirement


def _read_genies(text):
    """The kinds of genie to choose from, each with what print gives to that kind alone."""
    (listed,) = re.findall(r"elemental traits are as follows: (.+?)\.", text)
    (resisted,) = re.findall(r"gains resistance 5 to .+? depending on the genie: (.+?)\.", text)
    skills = re.findall(
        r"if .+? is (\w+)-touched or (\w+)-touched, increase its proficiency rank in (\w+) to expert",
        text,
        re.I,
    )
    (burning,) = re.findall(r"this damage is (\w+) damage for an efreet-touched companion", text)
    pairs = [
        (genie, energy)
        for energy, genies in _find_in_list(r"(\w+) for (\w+(?: or \w+)?)", resisted)
        for genie in genies.split(" or ")
    ]
    resistances = dict(pairs)
    choices = []
    for name, trait in _find_in_list(r"(\w+) \((\w+)\)", listed):
        (skill,) = [skill for *genies, skill in skills if name in genies]
        choice = build_object("stat_block_section", "companion_choice", name)
        choice["traits"] = [build_object("stat_block_section", "trait", trait)]
        choice["resistances"] = _protections("resistance", f"{resistances.pop(name)} 5")
        choice["skills"] = [
            build_object("stat_block_section", "skill", skill, {"proficiency": "expert"})
        ]
        if name == "efreeti":
            choice["damage_type"] = burning
        choices.append(choice)
    assert len(choices) == len(pairs) == 4, f"Unknown genies: {text}"
    return choices


def _find_in_list(item, text):
    """The groups of each match of item in a list that holds nothing else, "a, b, and c"."""
    assert re.fullmatch(rf"{item}(?:,(?: and| or)? {item})*", text), f"Unknown genies: {text}"
    return re.findall(item, text)


def _start(filename, kind, game_objs):
    """The record with its name, ids, edition and pfs, its page object, and the rest as soup."""
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=3,
        cssclass="main",
        pre_filters=[pfs_icon_filter(pfs_found), _menu_filter, box_action_filter],
    )
    alternate_link = handle_alternate_link(details)
    (page,) = details
    struct = {"type": kind, "edition": edition_pass(page["sections"])}
    headings = _take_headings(page)
    struct[kind] = {**start_page(page, kind), **headings}
    if alternate_link:
        struct["alternate_link"] = alternate_link
    pfs_pass(struct, struct[kind], pfs_found)
    bs = BeautifulSoup(struct[kind].pop("text"), "html.parser")
    for icon in bs.select('img[alt^="PFS"]'):
        icon.decompose()  # pfs_icon_filter has read it
    title = bs.find("a", attrs={"aonid": True})
    assert title["game-obj"] in game_objs, f"{filename} is a page of {title['game-obj']}"
    struct["game-obj"], struct["aonid"] = title["game-obj"], int(title["aonid"])
    struct["name"] = struct[kind]["name"] = extract_title_link(bs, title["game-obj"])
    return struct, struct[kind], bs


def _menu_filter(soup):
    """content_filter for each menu above the title: most pages have a second, of the lists."""
    content_filter(soup)
    title = soup.find("h1", class_="title")
    if title.find_previous("hr"):
        content_filter(soup)


def _take_headings(page):
    """Read the headings between the title and the stat block, and move the text below the
    last one to the page."""
    headings, text, sections = {}, "", page["sections"]
    page["sections"] = []  # start_page would look for Legacy Content there
    for section in walk_sections(sections):
        assert not text, f"unread section {section['name']}"
        level = re.fullmatch(r"Level (\d+)", section["name"])
        spoilers = SPOILERS.fullmatch(section["name"])
        if level or spoilers:
            name = "level" if level else "spoilers"
            assert name not in headings, f"{name} twice: {section['name']}"
            headings[name] = int(level[1]) if level else spoilers[1]
        else:
            assert section["name"] == "Legacy Content", f"unread section {section['name']}"
        text = section.get("text", "")
    page["text"] = page.get("text", "") + text
    return headings


def _read_front(struct, page, bs):
    extract_span_traits(page, bs)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"


def _finish(struct, options):
    # finish_page reads the ids from a file name, which for an option names another list's page
    finish_page(struct, f"{struct['game-obj']}.aspx.ID_{struct['aonid']}", options)
    # After finish_page: its trait pass embeds the traits, whose links must follow too
    link_edition_pass(struct)
    return struct


def _read_lines(companion, bs, readers, optional=frozenset()):
    """Read the description and the labelled lines, one to a line."""
    companion["attacks"], companion["special"], text, seen = [], [], [], set()
    for line in split_lines(str(bs)):
        label = re.match(r"<b>([^<]+)</b>", line)
        if not label:
            assert not seen, f"Text below the statistics: {line}"
            text.append(line)
            continue
        name, value = label[1], line[label.end() :].strip()
        assert name in readers, f"Unknown label: {name}"
        assert value, f"{name} is empty"
        assert name not in seen or name == "Melee", f"{name} is printed twice"
        seen.add(name)
        # the attributes share a line, so they are read with their labels, as are named abilities
        readers[name](companion, line if readers[name] in _WITH_LABEL else value)
    missing = readers.keys() - optional - seen
    assert not missing, f"No line for {sorted(missing)}"
    _check_traits(companion)
    companion["text"] = "<br/><br/>".join(text)
    extract_field_links(companion, "text")


def _check_traits(companion):
    """The rules all undead and all mindless companions share are known by the trait alone."""
    special = " ".join(special["text"] for special in companion["special"]).lower()
    traits = {trait["name"].lower() for trait in companion["traits"]}
    for name in ("undead", "mindless"):
        assert name in traits or name not in special, f"No trait {name}: {special}"


def _read_access(companion, html):
    companion["access"] = html
    extract_field_links(companion, "access")


def _read_size(companion, html):
    assert SIZES.fullmatch(html), f"Unknown size: {html}"
    companion["sizes"] = html.split(" or ")


def _read_melee(companion, html):
    text, action_type = extract_action_type(html)
    match = ATTACK.fullmatch(text)
    assert action_type and match, f"Unknown attack: {html}"
    attack = build_object("stat_block_section", "attack", "Melee", {"attack_type": "melee"})
    attack["weapon"], attack["action_type"] = match["weapon"], action_type
    if match["traits"]:
        rest, attack["traits"] = extract_starting_traits(match["traits"])
        assert not rest, f"Attack traits not parsed: {html}"
        for trait in attack["traits"]:
            creature_trait_value(trait)
    attack["damage"] = parse_attack_damage(match["damage"])
    assert attack["damage"][0].get("damage_type") in DAMAGE_TYPES, f"Unknown damage: {html}"
    for damage in attack["damage"][1:]:
        _read_added_effect(damage, html)
    companion["attacks"].append(attack)


def _read_added_effect(damage, html):
    """What a Strike adds, as "plus Grab" or "plus poison (see Special)"."""
    match = EFFECT_NOTE.fullmatch(damage.get("effect", ""))
    assert match and " plus " in html, f"Unknown damage: {html}"
    damage.update(joiner="plus", effect=match["effect"])
    if match["note"]:
        damage["notes"] = match["note"]


def _read_attributes(companion, html):
    match = ATTRIBUTES.fullmatch(plain_text(html))
    assert match, f"Unknown attributes: {html}"
    companion.update(zip(CREATURE_ATTRIBUTES, map(int, match.groups()), strict=True))


def _read_hit_points(companion, html):
    assert HIT_POINTS.fullmatch(plain_text(html)), f"Unknown Hit Points: {html}"
    hit_points = process_hp(("HP", html, None, None), "hitpoints")
    companion["hit_points"] = hit_points["hp"]
    companion["automatic_abilities"] = hit_points.get("automatic_abilities", [])


def _read_skills(companion, html):
    if plain_text(html) == "none (mindless)":
        _add_mindless(companion, html)
        return
    # "Thievery (Palm an Object or Steal only)"
    html, modifiers = extract_modifiers(html)
    companion["skills"] = [
        build_object("stat_block_section", "skill", link["name"], {"link": link})
        for link in extract_link_list(html, "Skills")
    ]
    if modifiers:
        (skill,) = companion["skills"]
        skill["modifiers"] = modifiers


def _add_mindless(companion, html):
    """The trait mindless, where print has it only in the statistics (Severed Head)."""
    if any(trait["name"] == "Mindless" for trait in companion["traits"]):
        return
    links = get_links(BeautifulSoup(html, "html.parser"))
    assert [link["game-obj"] for link in links] == ["Traits"], f"No trait mindless: {html}"
    companion["traits"].append(build_object("stat_block_section", "trait", "Mindless"))


def _read_senses(companion, html):
    if html.lower() == "normal":  # AoN's word where print has no line (Water Wraith)
        return
    named = re.fullmatch(r"<b>Motion Sense</b> (.+)", html)
    if named:  # printed as an ability (Oozeform Chair)
        _read_named_special(companion, html)
        precision = MOTION_SENSE.search(named[1])
        assert precision, f"Sense not parsed: {html}"
        html = f"motion sense ({precision[1]}{precision[2]}) {precision[3]}"
    # "scent (imprecise, 30 feet)" is a creature's "scent (imprecise) 30 feet"
    html = re.sub(r", (\d+ feet)\)", r") \1", html)
    companion["senses"] = universal_handle_special_senses(split_maintain_parens(html, ","))
    for sense in companion["senses"]:  # text beside the link is a second sense, or lost
        names = {sense["link"]["name"]} if "link" in sense else SENSES_WITHOUT_LINK
        assert sense["name"] in names, f"Sense not parsed: {html}"
        beside = {modifier["name"] for modifier in sense.get("modifiers", [])} - PRECISIONS
        assert not beside, f"Unknown words beside a sense: {html}"


def _read_speed(companion, html):
    companion["speed"] = process_speed(("Speed", html, None, None))
    kinds = [movement["movement_type"] for movement in companion["speed"]["movement"]]
    assert len(kinds) == len(set(kinds)), f"Two Speeds of one type: {html}"


def _read_special(companion, html):
    mindless = re.fullmatch(r"(<a [^>]*>mindless</a>), (.+)", html)
    if mindless:
        companion["special"].append(_text_object("companion_special", mindless[1]))
        html = mindless[2]
    mount = MOUNT.fullmatch(html)
    if mount:
        _read_mount(companion, mount[1], mount["level"])
        html = mount["rest"]
        if not html:
            return
    assert not re.search(r"\bmount\b", html, re.I), f"Unknown mount: {html}"
    _read_protections(companion, html)
    companion["special"].append(_text_object("companion_special", html))


def _read_mount(companion, html, level=None):
    assert "mount" not in companion, f"mount twice: {html}"
    (link,) = extract_link_list(html, "Rules")
    companion["mount"] = {"type": "stat_block_section", "subtype": "companion_mount", "link": link}
    if level:
        companion["mount"]["level"] = int(level)


def _read_named_special(companion, line):
    """An ability under its own name, as "<b>Fiery Pelt</b> (fire) Creatures that ..."."""
    name, text = re.fullmatch(r"<b>(.+?)</b> (.+)", line).groups()
    text, traits = extract_starting_traits(text)
    special = {**_text_object("companion_special", text), "name": name}
    if traits:
        special["traits"] = traits
    companion["special"].append(special)


def _read_unsteady_mount(companion, line):
    (mount,) = re.findall(r"has the (<a [^>]*>mount</a>) ability but", line)
    _read_mount(companion, mount)
    _read_named_special(companion, line)


def _read_protections(companion, html):
    """The immunities, weaknesses and resistances that a Special entry gives."""
    found = PROTECTION.findall(html)
    beside = PROTECTION.sub("", html).strip(", ")
    assert not (found and beside), f"Unknown words beside a protection: {html}"
    found += [("Immunities", names) for names in IMMUNITY.findall(html)]
    unread = IMMUNITY.sub("", PROTECTION.sub("", html))
    unknown = re.search(r"immun|weakness|resistan", unread, re.I)
    assert not unknown, f"Unknown immunity, weakness or resistance: {html}"
    for label, names in found:
        level = EQUAL_TO_LEVEL.fullmatch(names)
        if level:
            names = level[1]
        assert "equal to" not in names, f"Unknown level: {html}"
        assert label.lower() not in companion, f"{label} twice: {html}"
        companion[label.lower()] = _protections(PROTECTIONS[label], names, bool(level))


def _protections(subtype, names, equal_to_level=False):
    names = re.sub(r",? and (?![^(]*\))", ", ", names)
    protections = link_objects(parse_defense_line(names, subtype))
    for protection in protections:  # any other words are a condition, or text after the list
        name = protection["name"]
        known = name == protection.get("link", {}).get("name") or re.fullmatch("[a-z]+", name)
        assert known, f"Unknown {subtype}: {name}"
        amounts = ("value" in protection) + equal_to_level
        assert amounts == (subtype != "immunity"), f"{amounts} amounts for {subtype} {name}"
        if equal_to_level:
            protection["level_value"] = {"times": 1}
    return protections


def _read_base_companion(companion, html):
    (companion["base_companion"],) = extract_link_list(html, "AnimalCompanions")


def _read_unique_protections(companion, html):
    immunities, weaknesses = html.split("; <b>Weaknesses</b> ")
    companion["immunities"] = _protections("immunity", immunities)
    companion["weaknesses"] = _protections("weakness", weaknesses)


def _read_support_benefit(companion, html):
    companion["support_benefit"] = _text_object("support_benefit", html)


def _text_object(subtype, html):
    section = {"type": "stat_block_section", "subtype": subtype, "text": html}
    extract_field_links(section, "text")
    return section


def _read_maneuver_name(companion, html):
    companion["advanced_maneuver"] = html  # the name, until _read_maneuver puts the block here


def _read_maneuver(struct, companion, maneuver):
    name = companion["advanced_maneuver"]
    assert maneuver["name"] == name, f"Advanced Maneuver {name}, but {maneuver['name']} follows"
    printed_in, books = cited_books(maneuver.pop("sources")), cited_books(struct["sources"])
    assert printed_in == books, f"{name} is from {printed_in}, not {books}"
    companion["advanced_maneuver"] = {**maneuver, "ability_type": "advanced_maneuver"}


_READERS = {
    "Access": _read_access,
    "Size": _read_size,
    "Melee": _read_melee,
    "Str": _read_attributes,
    "Hit Points": _read_hit_points,
    "Skill": _read_skills,
    "Senses": _read_senses,
    "Speed": _read_speed,
    "Special": _read_special,
    "Unsteady Mount": _read_unsteady_mount,
    "Support Benefit": _read_support_benefit,
    "Advanced Maneuver": _read_maneuver_name,
}
_OPTIONAL = {"Access", "Special", "Unsteady Mount"}
_UNIQUE_READERS = {
    "Base Animal Companion": _read_base_companion,
    "Immunities": _read_unique_protections,
    "Flaming Attacks": _read_named_special,
    "Fiery Pelt": _read_named_special,
    "Burning Glow": _read_named_special,
}
_WITH_LABEL = {_read_attributes, _read_unsteady_mount, _read_named_special}
