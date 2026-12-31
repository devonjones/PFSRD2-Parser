"""Animal companions, and the options that advance them (Nimble, Savage, the specializations).

AoN numbers the three lists separately and serves them all from AnimalCompanions.aspx, so
href_filter gives each its own game-obj, and a page's title link says which one it is on."""

import re

from bs4 import BeautifulSoup

from pfsrd2.action import extract_action_type
from pfsrd2.constants import CREATURE_ATTRIBUTES
from pfsrd2.creatures import process_speed
from pfsrd2.lore import finish_page, start_page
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
    extract_sources_from_bs,
    extract_span_traits,
    extract_title_link,
    handle_alternate_link,
    parse_universal,
)
from universal.utils import (
    content_filter,
    pfs_icon_filter,
    pfs_pass,
    plain_text,
    split_lines,
    split_maintain_parens,
)

OPTIONS = {"AdvancedCompanions": "advanced", "SpecializedCompanions": "specialization"}
SIZES = re.compile(r"(?:Tiny|Small|Medium|Large)(?: or (?:Small|Medium|Large))*")
ATTRIBUTES = re.compile(
    ", ".join(rf"{name.capitalize()} ([+-]\d+)" for name in CREATURE_ATTRIBUTES)
)
ATTACK = re.compile(
    r"(?P<weapon>[a-z ]+?)(?: (?P<traits>\(.+?\)))?, <b>Damage</b> (?P<damage>.+)", re.S
)
EFFECT_NOTE = re.compile(r"(?P<effect>[^()]+) \((?P<note>[^()]+)\)")


def parse_animal_companion(filename, options):
    return parse_and_write(
        filename, options, _companion_struct, subdir="animal_companions", unique=True
    )


def parse_companion_advancement(filename, options):
    return parse_and_write(
        filename, options, _advancement_struct, subdir="companion_advancements", unique=True
    )


def _companion_struct(filename, options):
    struct, companion, bs = _start(filename, "animal_companion", ("AnimalCompanions",))
    (maneuver,) = extract_called_actions(bs)
    _read_front(struct, companion, bs)
    _read_lines(companion, bs)
    _read_maneuver(struct, companion, maneuver)
    return _finish(struct, options)


def _advancement_struct(filename, options):
    struct, advancement, bs = _start(filename, "companion_advancement", tuple(OPTIONS))
    advancement["kind"] = OPTIONS[struct["game-obj"]]
    _read_front(struct, advancement, bs)
    assert not bs.find("b"), f"{struct['name']}: a label, {bs.find('b')}"
    advancement["text"] = str(bs)
    extract_field_links(advancement, "text")
    return _finish(struct, options)


def _start(filename, kind, game_objs):
    """The record with its name, ids, edition and pfs, its page object, and the rest as soup."""
    pfs_found = []
    details = parse_universal(
        filename,
        max_title=3,
        cssclass="main",
        # content_filter twice: a second menu, of the lists, ends in its own <hr>
        pre_filters=[
            pfs_icon_filter(pfs_found),
            content_filter,
            content_filter,
            box_action_filter,
        ],
    )
    alternate_link = handle_alternate_link(details)
    (page,) = details
    struct = {"type": kind, kind: start_page(page, kind)}
    for section in page["sections"]:  # start_page takes the text of Legacy Content
        read = section["name"] == "Legacy Content" and "text" not in section
        assert read and not section["sections"], f"{filename}: unread section {section['name']}"
    if alternate_link:
        struct["alternate_link"] = alternate_link
    struct["edition"] = edition_pass(page["sections"])
    pfs_pass(struct, struct[kind], pfs_found)
    bs = BeautifulSoup(struct[kind].pop("text"), "html.parser")
    for icon in bs.select('img[alt^="PFS"]'):
        icon.decompose()  # pfs_icon_filter has read it
    title = bs.find("a", attrs={"aonid": True})
    assert title["game-obj"] in game_objs, f"{filename} is a page of {title['game-obj']}"
    struct["game-obj"], struct["aonid"] = title["game-obj"], int(title["aonid"])
    struct["name"] = struct[kind]["name"] = extract_title_link(bs, title["game-obj"])
    return struct, struct[kind], bs


def _read_front(struct, page, bs):
    extract_span_traits(page, bs)
    struct["sources"] = extract_sources_from_bs(bs)
    assert struct["sources"], f"{struct['name']} has no source"


def _finish(struct, options):
    link_edition_pass(struct)
    # finish_page reads the ids from a file name, which for an option names another list's page
    finish_page(struct, f"{struct['game-obj']}.aspx.ID_{struct['aonid']}", options)
    return struct


def _read_lines(companion, bs):
    """Read the description and the labelled lines, one to a line."""
    companion["attacks"], companion["special"], text, seen = [], [], [], set()
    for line in split_lines(str(bs)):
        label = re.match(r"<b>([^<]+)</b>\s*", line)
        if not label:
            assert not seen, f"Text below the statistics: {line}"
            text.append(line)
            continue
        name, value = label[1].strip(), line[label.end() :].strip()
        assert name in _READERS, f"Unknown label: {name}"
        assert value, f"{name} is empty"
        assert name not in seen or name == "Melee", f"{name} is printed twice"
        seen.add(name)
        # the attributes share a line, so they are read with their labels
        _READERS[name](companion, line if name == "Str" else value)
    missing = _READERS.keys() - _OPTIONAL - seen
    assert not missing, f"No line for {sorted(missing)}"
    companion["text"] = "<br/><br/>".join(text)
    extract_field_links(companion, "text")


def _read_access(companion, html):
    companion["access"] = html
    extract_field_links(companion, "access")


def _read_size(companion, html):
    assert SIZES.fullmatch(html), f"Unknown size: {html}"
    companion["sizes"] = html.split(" or ")


def _read_melee(companion, html):
    text, action_type = extract_action_type(html)
    match = ATTACK.fullmatch(text.strip())
    assert action_type and match, f"Unknown attack: {html}"
    attack = build_object("stat_block_section", "attack", "Melee", {"attack_type": "melee"})
    attack["weapon"], attack["action_type"] = match["weapon"], action_type
    if match["traits"]:
        rest, attack["traits"] = extract_starting_traits(match["traits"])
        assert not rest, f"Attack traits not parsed: {html}"
    attack["damage"] = parse_attack_damage(match["damage"])
    assert attack["damage"][0].get("damage_type"), f"Unknown damage: {html}"
    for damage in attack["damage"][1:]:
        _read_added_effect(damage, html)
    companion["attacks"].append(attack)


def _read_added_effect(damage, html):
    """What a Strike adds, as "plus poison (see Special)"."""
    match = EFFECT_NOTE.fullmatch(damage.get("effect", ""))
    assert match and " plus " in html, f"Unknown damage: {html}"
    damage.update(joiner="plus", effect=match["effect"], notes=match["note"])


def _read_attributes(companion, html):
    match = ATTRIBUTES.fullmatch(plain_text(html))
    assert match, f"Unknown attributes: {html}"
    companion.update(zip(CREATURE_ATTRIBUTES, map(int, match.groups()), strict=True))


def _read_hit_points(companion, html):
    companion["hit_points"] = int(html)
    assert companion["hit_points"] > 0, f"Unknown Hit Points: {html}"


def _read_skills(companion, html):
    companion["skills"] = [
        build_object("stat_block_section", "skill", link["name"], {"link": link})
        for link in extract_link_list(html, "Skills")
    ]


def _read_senses(companion, html):
    # "scent (imprecise, 30 feet)" is a creature's "scent (imprecise) 30 feet"
    html = re.sub(r", (\d+ feet)\)", r") \1", html)
    companion["senses"] = universal_handle_special_senses(split_maintain_parens(html, ","))
    for sense in companion["senses"]:  # text beside the link is a second sense, or lost
        link = sense.get("link", sense)
        assert sense["name"] == link["name"], f"Sense not parsed: {html}"


def _read_speed(companion, html):
    companion["speed"] = process_speed(("Speed", html, None, None))
    kinds = [movement["movement_type"] for movement in companion["speed"]["movement"]]
    assert len(kinds) == len(set(kinds)), f"Two Speeds of one type: {html}"


def _read_special(companion, html):
    if plain_text(html) == "mount":
        (link,) = extract_link_list(html, "Rules")
        companion["mount"] = {
            "type": "stat_block_section",
            "subtype": "companion_mount",
            "link": link,
        }
        return
    assert not re.search(r"\bmount\b", html, re.I), f"Unknown mount: {html}"
    companion["special"].append(_text_object("companion_special", html))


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
    "Support Benefit": _read_support_benefit,
    "Advanced Maneuver": _read_maneuver_name,
}
_OPTIONAL = {"Access", "Special"}
