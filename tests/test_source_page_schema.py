"""A cited book needs a page; our own text, which creatures and families embed, has none (t4hn)."""

import jsonschema
import pytest

from pfsrd2.schema import get_schema


@pytest.mark.parametrize("schema", ["creature", "monster_family"])
@pytest.mark.parametrize(
    "fields, valid",
    [
        ({"name": "Bestiary", "page": 7}, True),
        ({"name": "Bestiary"}, False),
        ({"name": "Masterwork Tools"}, True),
        ({"name": "Masterwork Tools LLC"}, False),
        ({}, False),
    ],
    ids=["a book's page", "a book without a page", "our own", "another name", "no name"],
)
def test_only_our_own_source_may_lack_a_page(schema, fields, valid):
    full = get_schema(f"{schema}.schema.json")
    link = {"type": "link", "name": "x", "alt": "x"}
    validator = jsonschema.Draft7Validator(
        {"$ref": "#/definitions/source", "definitions": full["definitions"]}
    )
    assert validator.is_valid({"type": "source", "link": link, **fields}) is valid
