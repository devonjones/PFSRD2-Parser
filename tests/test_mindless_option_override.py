"""BotD Skeleton/Undead: choosing Mindless also adds mental immunity (PFSRD2-Parser-qeii).

"If it's mindless, add mental as well." Selections apply after every change,
so the immunity must ride inside the Mindless option, not on the immunities
change.
"""

import pytest

from pfsrd2.enrichment.overrides import load_overrides


@pytest.mark.parametrize("template", ["Skeleton", "Undead"])
def test_the_mindless_option_adds_mental_immunity(template):
    (entry,) = [
        o
        for o in load_overrides("change_overrides.json")
        if o["source_name"] == template
        and o["source_type"] == "monster_template"
        and "mindless trait" in o["change_text"]
    ]
    (select,) = [e for e in entry["enriched"]["effects"] if e["operation"] == "select"]
    option = select["selection"]["options"][0]  # Mindless; [1] is Not mindless (s0xm)
    adds = {(e["target"], e.get("name") or e["item"]["name"]) for e in option["effects"]}
    assert adds == {
        ("$.creature_type.creature_types", "Mindless"),
        ("$.defense.hitpoints[*].immunities", "mental"),
    }


def _override(name, text):
    (entry,) = [
        o
        for o in load_overrides("change_overrides.json")
        if o["source_name"] == name
        and o["source_type"] == "monster_template"
        and o["change_text"] == text
    ]
    return entry["enriched"]


@pytest.mark.parametrize("name", ["Skeleton", "Undead"])
def test_necril_is_the_not_mindless_option(name):
    # Devon GO (s0xm): exactly one of Mindless or Not mindless, and every
    # option carries a non-empty bundle (an empty one makes the engine add an
    # item named after the option).
    (traits,) = [
        o
        for o in load_overrides("change_overrides.json")
        if o["source_name"] == name
        and o["source_type"] == "monster_template"
        and "mindless trait" in o["change_text"]
    ]
    (select,) = [e for e in traits["enriched"]["effects"] if e["operation"] == "select"]
    sel = select["selection"]
    assert (sel["min"], sel["max"]) == (1, 1)
    assert all(option["effects"] for option in sel["options"])
    assert [o.get("default", False) for o in sel["options"]] == [False, True]
    mindless, not_mindless = sel["options"]
    assert any(e.get("name") == "Mindless" for e in mindless["effects"])
    assert not_mindless["effects"] == [
        {
            "item": {"name": "Necril", "subtype": "language", "type": "stat_block_section"},
            "operation": "add_item",
            "target": "$.statistics.languages.languages",
        }
    ]


@pytest.mark.parametrize("name", ["Skeleton", "Undead"])
def test_the_languages_line_no_longer_adds_necril(name):
    enriched = _override(name, "- Add the Necril language if it isn't mindless.")
    assert enriched == {"change_category": "languages", "effects": []}
