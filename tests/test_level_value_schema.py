"""level_value, the mark of a number that print makes equal to the creature's level (9ngk)."""

import jsonschema
import pytest

from pfsrd2.schema import get_schema

SCHEMAS = ["creature", "monster_family", "monster_template"]
MARK = {"times": 1}


def _valid(schema, definition, value):
    root = get_schema(f"{schema}.schema.json")
    part = {"$ref": f"#/definitions/{definition}", "definitions": root["definitions"]}
    return jsonschema.Draft7Validator(part).is_valid(value)


def _effect(item=None, **more):
    item = {"name": "fire", "level_value": MARK, **(item or {})}
    return {"target": "$.x", "operation": "add_item", "item": item, **more}


@pytest.mark.parametrize("schema", SCHEMAS)
@pytest.mark.parametrize(
    "mark, valid",
    [
        ({"times": 0.5}, True),
        ({"times": 2, "minimum": 6}, True),
        ({"times": 3}, False),
        ({"minimum": 1}, False),
        ({"times": 1, "minimum": 0.5}, False),
        ({"times": 1, "maximum": 9}, False),
    ],
)
def test_the_mark(schema, mark, valid):
    assert _valid(schema, "level_value", mark) == valid
    assert _valid(schema, "effect", _effect({"level_value": mark})) == valid


@pytest.mark.parametrize("schema", SCHEMAS)
def test_a_marked_effect_has_no_other_number(schema):
    assert _valid(schema, "effect", _effect(conditional="$.x >= 1"))
    assert not _valid(schema, "effect", _effect({"value": 5}))
    text = {"target": "$.x", "operation": "add_item", "item": "a line of print"}
    assert _valid(schema, "effect", text)
    assert _valid(schema, "effect", {**text, "value": 5})
    no_item = {"target": "$.x", "operation": "adjustment", "value": 5, "minimum": 1}
    assert _valid(schema, "effect", no_item)
    for key, number in (("value", 5), ("value_from", "$.creature_type.level"), ("minimum", 1)):
        assert not _valid(schema, "effect", _effect(**{key: number}))
        unmarked = {"target": "$.x", "operation": "add_item", "item": {"name": "fire"}, key: number}
        assert _valid(schema, "effect", unmarked)


@pytest.mark.parametrize("schema", SCHEMAS)
def test_an_ability_keeps_the_mark_beside_its_value(schema):
    ability = {
        "type": "stat_block_section",
        "subtype": "ability",
        "ability_type": "automatic",
        "name": "fast healing",
        "value": 7,
    }
    assert _valid(schema, "ability", {**ability, "level_value": MARK})
    assert not _valid(schema, "ability", {**ability, "level_value": {"times": 3}})


def test_a_creatures_resistance_keeps_the_mark_beside_its_value():
    fire = {"type": "stat_block_section", "subtype": "resistance", "name": "fire", "value": 3}
    assert _valid("creature", "protection", {**fire, "level_value": MARK})
    assert not _valid("creature", "protection", {**fire, "level_value": {"times": 3}})
