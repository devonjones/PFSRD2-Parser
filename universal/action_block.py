"""An action's printed block, on skill and Actions pages or boxed on other pages."""

import re

from bs4 import BeautifulSoup

from pfsrd2.action import ACTION_TITLE_MAP, extract_action_type
from universal.ability import parse_ability_from_html
from universal.universal import build_object, extract_link, extract_sources_from_bs, is_trait
from universal.utils import get_text, nodes_after, trim_breaks

HEADINGS = ["h1", "h2", "h3"]
_PROFICIENCY_LEVELS = ["untrained", "trained", "expert", "master", "legendary"]


def extract_sample_tasks(action, section=None):
    """Move the tasks of a Sample Tasks section, at any depth, into the action's sample_tasks."""
    section = section or action
    remaining = []
    for sub in section.get("sections", []):
        extract_sample_tasks(action, sub)
        if "Sample" in sub.get("name", "") and "Tasks" in sub.get("name", ""):
            sub["text"], tasks = _split_sample_tasks(sub.get("text", ""))
            if tasks:
                assert "sample_tasks" not in action, f"{action.get('name')}: two sample task lists"
                action["sample_tasks"] = tasks
            if not sub["text"] and not sub.get("sections"):
                continue
        remaining.append(sub)
    section["sections"] = remaining


def _split_sample_tasks(html):
    """The introduction, and the tasks listed under each proficiency."""
    intro, tasks, level = [], [], None
    for node in BeautifulSoup(html, "html.parser").children:
        tag = getattr(node, "name", None)
        label = get_text(node).strip().lower() if tag == "b" else None
        if tag == "br" and level:
            continue
        if label in _PROFICIENCY_LEVELS:
            level = label
        elif level is None:
            intro.append(str(node))
        else:
            assert isinstance(node, str), f"Unparsed sample task: {node}"
            for name in filter(None, map(str.strip, node.split(","))):
                task = build_object("stat_block_section", "sample_task", name)
                task["proficiency"] = level
                tasks.append(task)
    return trim_breaks("".join(intro)), tasks


def extract_action_type_from_name(section):
    """Extract action type span from section name before links are stripped."""
    name = section.get("name", "")
    bs = BeautifulSoup(name, "html.parser")
    action_span = bs.find("span", {"class": "action"})
    if action_span:
        title = action_span.get("title", "")
        assert title in ACTION_TITLE_MAP, f"Unknown action title: {title}"
        section["action_type"] = build_object(
            "stat_block_section", "action_type", ACTION_TITLE_MAP[title]
        )


# What parse_ability_from_html says about the ability itself, not its fields
_ABILITY_ENVELOPE = {"name", "type", "subtype", "ability_type", "action_type", "links", "traits"}


def extract_action_text(section, bs, labels):
    """Move the traits, labelled fields, degrees and links in bs into section.

    What is left becomes section["text"]. The <hr> between the fields and the
    description bounds the last field, which would otherwise absorb the description.
    """
    section.pop("text", None)
    blocks = [str(bs)]
    hr = bs.find("hr")
    if hr:
        assert hr.parent is bs, f"{section.get('name')}: the rule is inside a tag"
        fields = "".join(reversed([str(node) for node in hr.previous_siblings]))
        description = "".join(str(node) for node in hr.next_siblings)
        blocks = [fields, description]
    for html in blocks:
        ability = parse_ability_from_html(
            section.get("name", ""),
            html.strip(),
            action_type=section.get("action_type"),
            addon_labels=labels,
        )
        assert ability.get("action_type") == section.get(
            "action_type"
        ), f"{section.get('name')}: a block starts with an action icon"
        for key in ("traits", "links"):
            if key in ability:
                section.setdefault(key, []).extend(ability[key])
        for key in ability.keys() - _ABILITY_ENVELOPE:
            assert key not in section, f"{section.get('name')}: two values for {key}"
            section[key] = ability[key]


def box_action_filter(soup):
    """A pre-filter: put an action that is printed under a bare heading, up to the next
    heading, in the box AoN gives most of them."""
    for icon in soup.select("h2.title > span.action, h3.title > span.action"):
        heading = icon.parent
        if heading.find_parent("div", class_="calledAction"):
            continue
        box = soup.new_tag("div", attrs={"class": "calledAction"})
        heading.insert_before(box)
        node = heading
        while node is not None and (node is heading or node.name not in HEADINGS):
            following = node.next_sibling
            box.append(node.extract())
            node = following


def extract_called_actions(bs):
    """The actions AoN prints in full, each in a box under its own heading."""
    abilities = []
    for div in bs.find_all("div", class_="calledAction"):
        heading = div.find(HEADINGS).extract()
        title = heading.find("a")
        if title:
            name, link = extract_link(title)
            assert (
                link.get("game-obj") == "Actions" and "aonid" in link
            ), f"{name}: heading {heading}"
        else:  # AoN has no page for this action
            title, link = heading.find(string=True, recursive=False), None
            name = (title or "").strip()
        assert name, f"An action with no name: {heading}"
        title.extract()
        icons = [get_text(icon) for icon in heading.select("span.action")]
        printed = " ".join(get_text(heading).split())
        joined = (" to ".join(icons), " or ".join(icons))
        assert len(icons) < 3 and printed in joined, f"{name}: heading {heading}"
        _, action_type = extract_action_type(heading.decode_contents())
        # an exploration activity has no action icon
        traits = [get_text(span).strip() for span in div.find_all("span") if is_trait(span)]
        no_icon = not icons and "Exploration" in traits
        assert action_type or no_icon, f"{name}: heading {heading}"
        assert div.find("hr"), f"{name}: no rule between the fields and the description"
        ability = called_ability(name, heading.decode_contents(), link)
        ability["sources"] = extract_sources_from_bs(div)
        assert ability["sources"], f"{name} has no source"
        extract_action_text(ability, div, None)
        abilities.append(ability)
        div.decompose()
    return abilities


def take_called_ability(bold, stop):
    """Remove an ability's bold name and the text after it, up to the next bold where stop
    is true, and return the ability."""
    html = "".join(str(node.extract()) for node in nodes_after(bold, stop=stop))
    ability = called_ability(get_text(bold).strip(), trim_breaks(html))
    bold.decompose()
    return ability


def called_ability(name, html, link=None):
    """html as an ability, which fails if all that is left as its text is punctuation."""
    ability = parse_ability_from_html(name, html, "called", link=link)
    assert re.search(r"\w", ability.get("text", "none")), f"{name}: stray {ability['text']!r}"
    return ability
