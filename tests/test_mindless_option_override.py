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
        and "mindless" in o["change_text"]
    ]
    (select,) = [e for e in entry["enriched"]["effects"] if e["operation"] == "select"]
    (option,) = select["selection"]["options"]
    adds = {(e["target"], e.get("name") or e["item"]["name"]) for e in option["effects"]}
    assert adds == {
        ("$.creature_type.creature_types", "Mindless"),
        ("$.defense.hitpoints[*].immunities", "mental"),
    }
