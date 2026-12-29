"""Strikes that a page prints outside a stat block, as the stat block's Strikes are parsed."""

import re

from bs4 import BeautifulSoup

from pfsrd2.action import extract_action_type
from pfsrd2.corpus_markdown import add_map
from universal.attack import parse_attack_action
from universal.universal import build_object
from universal.utils import get_text, handle_trait_value

_PREFIX_TRAITS = ["versatile", "reload", "precious", "attached", "modular"]


def creature_trait_value(trait):
    """Creature traits split on a numeric value or one of the known prefixes."""
    handle_trait_value(trait, prefix_traits=_PREFIX_TRAITS)


def take_strikes(bs):
    """The Strikes printed in `bs`, each line taken out, so the abilities after it parse alone."""
    return [_take_strike(b) for b in bs.find_all("b") if get_text(b).strip() in ("Melee", "Ranged")]


def _take_strike(b):
    """Print gives no multiple attack penalty here, so it is added as for a corpus Strike
    (Core Rulebook, Multiple Attack Penalty)."""
    nodes = [b]
    node = b.next_sibling
    while node is not None and getattr(node, "name", None) != "br":
        nodes.append(node)
        node = node.next_sibling
    line = re.sub(r"\s+", " ", "".join(str(n) for n in nodes))
    line = re.sub(r"<b> *(Melee|Ranged|Damage|Effect) *</b>", r"<b>\1</b>", line).strip()
    # An action icon after the bold ("<b>Melee</b><span ...>[one-action]</span> flare"),
    # spaced as add_map reads a corpus Strike.
    line = re.sub(r"</b> *(<span[^>]*>[^<]*</span>) *", r"</b> \1 ", line)
    for n in nodes:
        n.extract()
    # The page's links are already game-obj links; add_map writes an href one.
    line = add_map(line).replace('<a href="Rules.aspx?ID=322">', '<a aonid="322" game-obj="Rules">')
    assert "href=" not in line, f"add_map's link was not rewritten: {line}"
    soup = BeautifulSoup(line, "html.parser")
    name = get_text(soup.b).strip()
    soup.b.extract()
    text, action = extract_action_type(str(soup).strip())
    strike = build_object(
        "stat_block_section",
        "offensive_action",
        name,
        {"offensive_action_type": "attack", "text": text.strip()},
    )
    if action:
        strike["action_type"] = action
    parse_attack_action(strike, name.lower())
    return strike
