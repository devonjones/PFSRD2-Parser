"""checks: the DCs of skill checks and named actions (PFSRD2-Parser-2cby)."""

import jsonschema
import pytest

from pfsrd2.schema import get_schema

SCHEMAS = ["creature", "hazard", "monster_family", "monster_template"]
BLOCK = {"type": "stat_block_section"}
LINK = {"type": "link", "game-obj": "Skills", "aonid": 17, "name": "Thievery", "alt": "Thievery"}
THIEVERY = {**BLOCK, "subtype": "check_skill", "name": "Thievery", "link": LINK}
DISABLE = {
    **BLOCK,
    "subtype": "check_action",
    "name": "Disable a Device",
    "link": {**LINK, "game-obj": "Actions", "aonid": 2411},
}
SKILLS = {"skills": [THIEVERY]}
SKILL = {**BLOCK, "subtype": "skill_check", "text": "DC 31 Thievery check", "dc": 31, **SKILLS}
ACTION = {**BLOCK, "subtype": "action_check", "text": "DC 22", "dc": 22, "action": DISABLE}
CHECKS = [SKILL, ACTION]
RANKS = ["trained", "expert", "master", "legendary"]
NOTE = {**BLOCK, "subtype": "modifier", "name": "attempted as a single action"}
NOTES = {"proficiency": "expert", "modifiers": [NOTE]}
SAVE = {
    **BLOCK,
    "subtype": "save_dc",
    "text": "DC 5 flat check",
    "dc": 5,
    "save_type": "Flat Check",
}


def _valid(schema, definition, value):
    root = get_schema(f"{schema}.schema.json")
    part = {"$ref": f"#/definitions/{definition}", "definitions": root["definitions"]}
    return jsonschema.Draft7Validator(part).is_valid(value)


def _broken(part, *optional):
    """`part` with each required key missing, each value wrong, and a key too many."""
    for key in part:
        if key not in optional:
            yield {k: v for k, v in part.items() if k != key}
        yield {**part, key: 0.5}
    yield {**part, "save_type": "Ref"}


def _on(owner, checks):
    if owner == "degree_effect":
        return {**BLOCK, "subtype": owner, "degree": "failure", "checks": checks}
    return {
        **BLOCK,
        "subtype": owner,
        "ability_type": "automatic",
        "name": "Wind-Up",
        "checks": checks,
    }


@pytest.mark.parametrize("schema", SCHEMAS)
@pytest.mark.parametrize("owner", ["ability", "degree_effect"])
@pytest.mark.parametrize(
    "checks, valid",
    [
        ([SKILL], True),
        ([ACTION], True),
        ([{**SKILL, "skills": [{**BLOCK, "subtype": "check_skill", "name": "Lore"}]}], True),
        ([{**ACTION, "action": {**BLOCK, "subtype": "check_action", "name": "Escape"}}], True),
        ([{**ACTION, "skills": [THIEVERY]}], True),
        ([{**SKILL, "skills": [THIEVERY, {**THIEVERY, "name": "Crafting"}]}, ACTION], True),
        *(([{**check, **NOTES, "proficiency": rank}], True) for check in CHECKS for rank in RANKS),
        ([], False),
        (SKILL, False),
        (["DC 31 Thievery check"], False),
        ([{**SKILL, "skills": ["Thievery"]}], False),
        ([SAVE], False),
        ([{**SKILL, "action": DISABLE}], False),
        ([{**ACTION, "action": THIEVERY}], False),
        *(
            ([{**check, **wrong}], False)
            for check in CHECKS
            for wrong in ({"skills": []}, {"skills": [DISABLE]}, {"proficiency": "good"})
        ),
        *(([check], False) for check in _broken({**SKILL, **NOTES}, *NOTES)),
        *(([check], False) for check in _broken({**ACTION, **NOTES, **SKILLS}, *NOTES, *SKILLS)),
        *(([{**SKILL, "skills": [skill]}], False) for skill in _broken(THIEVERY, "link")),
        *(([{**ACTION, "action": action}], False) for action in _broken(DISABLE, "link")),
    ],
)
def test_checks(schema, owner, checks, valid):
    assert _valid(schema, owner, _on(owner, checks)) == valid


@pytest.mark.parametrize("schema", SCHEMAS)
def test_a_degree_can_carry_a_saving_throw(schema):
    degree = {**BLOCK, "subtype": "degree_effect", "degree": "failure"}
    assert _valid(schema, "degree_effect", {**degree, "saving_throw": [SAVE]})
    assert not _valid(schema, "degree_effect", {**degree, "saving_throw": [ACTION]})
    assert not _valid(schema, "degree_effect", {**degree, "saving_throw": SAVE})


def test_the_four_schemas_define_checks_alike():
    names = ["checks", "skill_check", "action_check", "check_skill", "check_action"]
    first, *others = (get_schema(f"{schema}.schema.json")["definitions"] for schema in SCHEMAS)
    assert all(other[name] == first[name] for other in others for name in names)
