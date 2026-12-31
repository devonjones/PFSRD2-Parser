"""checks: every printed DC that is not a saving throw (PFSRD2-Parser-2cby)."""

import jsonschema
import pytest

from pfsrd2.schema import get_schema

SCHEMAS = ["creature", "hazard", "monster_family", "monster_template"]
BLOCK = {"type": "stat_block_section"}
THIEVERY = {**BLOCK, "subtype": "check_skill", "name": "Thievery"}
LINK = {"type": "link", "game-obj": "Actions", "aonid": 2411}
DISABLE = {
    **BLOCK,
    "subtype": "check_action",
    "name": "Disable a Device",
    "link": {**LINK, "name": "Disable a Device", "alt": "Disable a Device"},
}
SKILL = {**BLOCK, "subtype": "skill_check", "text": "DC 31 Thievery check", "dc": 31}
SKILL["skills"] = [THIEVERY]
ACTION = {**BLOCK, "subtype": "action_check", "text": "DC 22", "dc": 22, "action": DISABLE}
NOTE = {**BLOCK, "subtype": "modifier", "name": "attempted as a single action"}
SAVE = {
    **BLOCK,
    "subtype": "save_dc",
    "text": "DC 5 flat check",
    "dc": 5,
    "save_type": "Flat Check",
}


def _without(check, key):
    return {k: v for k, v in check.items() if k != key}


def _valid(schema, definition, value):
    root = get_schema(f"{schema}.schema.json")
    part = {"$ref": f"#/definitions/{definition}", "definitions": root["definitions"]}
    return jsonschema.Draft7Validator(part).is_valid(value)


def _on(owner, checks):
    if owner == "degree_effect":
        return {**BLOCK, "subtype": owner, "degree": "failure", "checks": checks}
    return {**BLOCK, "subtype": owner, "ability_type": "automatic", "name": "Wind-Up", "checks": checks}


@pytest.mark.parametrize("schema", SCHEMAS)
@pytest.mark.parametrize("owner", ["ability", "degree_effect"])
@pytest.mark.parametrize(
    "checks, valid",
    [
        ([SKILL], True),
        ([ACTION], True),
        ([{**ACTION, "skills": [THIEVERY]}], True),
        ([{**SKILL, "skills": [THIEVERY, {**THIEVERY, "name": "Crafting"}]}, ACTION], True),
        ([{**SKILL, "proficiency": "expert", "modifiers": [NOTE]}], True),
        ([], False),
        ([{**SKILL, "action": DISABLE}], False),
        ([{**SKILL, "skills": []}], False),
        ([{**SKILL, "skills": ["Thievery"]}], False),
        ([{**SKILL, "proficiency": "good"}], False),
        ([{**ACTION, "action": "Escape"}], False),
        ([{**ACTION, "action": THIEVERY}], False),
        ([{**ACTION, "save_type": "Ref"}], False),
        ([SAVE], False),
        *(([_without(SKILL, key)], False) for key in SKILL),
        *(([_without(ACTION, key)], False) for key in ACTION),
    ],
)
def test_checks(schema, owner, checks, valid):
    assert _valid(schema, owner, _on(owner, checks)) == valid


@pytest.mark.parametrize("schema", SCHEMAS)
def test_a_degree_can_carry_a_saving_throw(schema):
    degree = {**BLOCK, "subtype": "degree_effect", "degree": "failure"}
    assert _valid(schema, "degree_effect", {**degree, "saving_throw": [SAVE]})
    assert not _valid(schema, "degree_effect", {**degree, "saving_throw": [ACTION]})
