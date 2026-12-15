"""Every schema's ability name needs a word character and two characters (h1pg).
A random-table row's roll lives in roll, not name (2lpx)."""

import jsonschema
import pytest

from pfsrd2.schema import get_schema

SCHEMAS = ["affliction", "creature", "equipment", "hazard", "monster_family", "monster_template"]


def _valid(schema, name):
    sub = get_schema(f"{schema}.schema.json")["definitions"]["ability"]["properties"]["name"]
    return jsonschema.Draft7Validator(sub).is_valid(name)


@pytest.mark.parametrize("schema", SCHEMAS)
def test_ability_name_needs_a_word(schema):
    assert _valid(schema, "Fast Healing")
    assert not _valid(schema, ")")
    assert not _valid(schema, "),")


@pytest.mark.parametrize("schema", SCHEMAS)
def test_ability_name_needs_two_characters(schema):
    assert not _valid(schema, "1")


@pytest.mark.parametrize("schema", SCHEMAS)
def test_ability_roll_is_a_die_result_or_range(schema):
    sub = get_schema(f"{schema}.schema.json")["definitions"]["ability"]["properties"]["roll"]
    validator = jsonschema.Draft7Validator(sub)
    assert validator.is_valid("3")
    assert validator.is_valid("9–10")
    assert not validator.is_valid("1.")
    assert not validator.is_valid("1–2: Acid Rain")
