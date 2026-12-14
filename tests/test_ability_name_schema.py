"""Every schema's ability name needs a word character, and two characters
except in hazard, whose d6 table rows still parse as abilities "1"-"6"
until PFSRD2-Parser-2lpx (h1pg)."""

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


@pytest.mark.parametrize("schema", [s for s in SCHEMAS if s != "hazard"])
def test_ability_name_needs_two_characters(schema):
    assert not _valid(schema, "1")


def test_hazard_ability_name_still_allows_one_character():
    assert _valid("hazard", "1")
