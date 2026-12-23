"""An action's printed block, as skill pages and Actions pages both lay it out."""

from bs4 import BeautifulSoup

from pfsrd2.action import ACTION_TITLE_MAP
from universal.ability import parse_ability_from_html
from universal.universal import build_object
from universal.utils import get_text

_PROFICIENCY_LEVELS = ["untrained", "trained", "expert", "master", "legendary"]


def extract_sample_tasks(section):
    """Extract Sample Tasks section into structured sample_tasks array."""
    remaining = []
    for sub in section.get("sections", []):
        if "Sample" not in sub.get("name", "") or "Tasks" not in sub.get("name", ""):
            remaining.append(sub)
            continue
        text = sub.get("text", "")
        bs = BeautifulSoup(text, "html.parser")
        sample_tasks = []
        intro = []
        current_level = None
        for node in bs.children:
            if getattr(node, "name", None) == "b":
                label = get_text(node).strip().lower()
                if label in _PROFICIENCY_LEVELS:
                    current_level = label
            elif getattr(node, "name", None) == "br":
                continue
            elif current_level is None:
                intro.append(str(node))
            elif isinstance(node, str):
                for task_name in node.split(","):
                    task_name = task_name.strip()
                    if task_name:
                        task = build_object("stat_block_section", "sample_task", task_name)
                        task["proficiency"] = current_level
                        sample_tasks.append(task)
        sub["text"] = "".join(intro).strip()
        if sub["text"]:
            remaining.append(sub)
        if sample_tasks:
            section["sample_tasks"] = sample_tasks
    section["sections"] = remaining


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
