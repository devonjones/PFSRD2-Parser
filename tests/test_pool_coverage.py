"""Template/family pool abilities are added, consumed, or exempt (pool coverage)."""

import json

import pytest

from pfsrd2.enrichment.pool_coverage import load_exemptions, unreferenced_pool_abilities


def _ability(name):
    return {"name": name}


def test_no_changes_array_means_the_engine_adds_the_whole_pool():
    assert unreferenced_pool_abilities({"abilities": [_ability("Darkvision")]}) == []


def test_a_pool_ability_no_effect_names_is_reported():
    obj = {
        "abilities": [_ability("Darkvision")],
        "changes": [
            {
                "text": "Add the following abilities.",
                "effects": [
                    {"operation": "add_items", "source": "$.changes[*].abilities", "target": "$.x"}
                ],
            }
        ],
    }
    # the blanket source selects the changes' abilities, and this change has none
    assert unreferenced_pool_abilities(obj) == ["Darkvision"]


def test_named_and_blanket_sources_and_select_options_cover():
    obj = {
        "abilities": [_ability("Official Bully")],
        "changes": [
            {
                "abilities": [_ability("Rusty"), _ability("Keen Eyes")],
                "effects": [
                    {
                        "operation": "add_items",
                        "names": ["Rusty"],
                        "source": "$.changes[*].abilities[?(@.name=='Rusty')]",
                        "target": "$.x",
                    },
                    {
                        "operation": "add_items",
                        "source": "$.changes[*].abilities[?(@.name=='Keen Eyes')]",
                        "target": "$.x",
                    },
                ],
            },
            {
                "effects": [
                    {
                        "operation": "select",
                        "selection": {
                            "options": [
                                {
                                    "effects": [
                                        {
                                            "operation": "add_items",
                                            "source": "$.abilities[?(@.name=='Official Bully')]",
                                            "target": "$.x",
                                        }
                                    ]
                                }
                            ]
                        },
                    }
                ]
            },
        ],
    }
    assert unreferenced_pool_abilities(obj) == []


def test_an_unknown_source_form_fails():
    obj = {
        "changes": [{"effects": [{"operation": "add_items", "source": "$.foo", "target": "$.x"}]}]
    }
    with pytest.raises(AssertionError):
        unreferenced_pool_abilities(obj)


def test_every_exemption_carries_a_reason():
    exempt = load_exemptions()
    assert exempt and all(reason.strip() for reason in exempt.values())


def test_ancestry_listed_abilities_belong_to_their_change():
    # "- Add the following abilities." then the abilities after the </ul>:
    # the change owns them, so its add_items names them (pool coverage).
    from pfsrd2.monster_template import _adding_change

    changes = [
        {"text": "<li>Add the Dwarven language.</li>"},
        {"text": "<li>Add the following abilities.<br/></li>"},
    ]
    assert _adding_change(changes) is changes[1]
    assert (
        _adding_change(
            [{"text": "<li>Add the following abilities.</li>", "abilities": [_ability("X")]}]
        )
        is None
    )
    with pytest.raises(AssertionError):
        _adding_change(
            [
                {"text": "<li>Add the following abilities.</li>"},
                {"text": "<li>Add the following ability.</li>"},
            ]
        )


def test_a_change_that_gains_abilities_is_restaled():
    from pfsrd2.change_enrichment import _adjustments_changed

    existing = {"human_verified": 0, "raw_json": json.dumps({"text": "t"})}
    assert _adjustments_changed(existing, {"text": "t", "abilities": [_ability("Darkvision")]})
    same = {
        "human_verified": 0,
        "raw_json": json.dumps({"text": "t", "abilities": [{"name": "Darkvision", "x": 1}]}),
    }
    # names only: per-parse enrichment detail on the ability does not re-stale
    assert not _adjustments_changed(same, {"text": "t", "abilities": [_ability("Darkvision")]})
    verified = dict(existing, human_verified=1)
    assert not _adjustments_changed(verified, {"text": "t", "abilities": [_ability("Darkvision")]})


def test_abilities_after_the_list_go_to_its_adding_change_and_a_later_section_stays_pooled():
    from pfsrd2.monster_template import _try_extract_changes

    ability = "<b>Darkvision</b> The creature can see in darkness.<br/>"
    mt = {
        "name": "Dwarf",
        "text": "<ul><li>Add the Dwarven language.</li><li>Add the following abilities.</li></ul>"
        + ability,
    }
    _try_extract_changes(mt, mt)
    owner = [c for c in mt["changes"] if "abilities" in c]
    assert [a["name"] for a in owner[0]["abilities"]] == ["Darkvision"]
    assert "abilities" not in mt
    # a later section with abilities and no list of its own stays in the pool
    later = {"name": "Extra", "text": "<b>Keen Eyes</b> The creature notices things.<br/>"}
    _try_extract_changes(later, mt)
    assert [a["name"] for a in mt["abilities"]] == ["Keen Eyes"]
