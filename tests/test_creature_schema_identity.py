"""creature.schema 1.5: a creature carries an aonid or a corpus citation, never both."""

import copy
import json
from pathlib import Path

import pytest
from jsonschema.exceptions import ValidationError

from pfsrd2.schema import validate_against_schema

FIXTURE = Path(__file__).parent / "fixtures" / "creature_phantasmal_minion.json"
CITATION = {"book": "PZO2102", "page": 56, "printing": "unknown"}


@pytest.fixture
def creature():
    return json.loads(FIXTURE.read_text())


def test_aonid_only_passes(creature):
    validate_against_schema(creature, "creature.schema.json")


def test_citation_only_passes(creature):
    del creature["aonid"]
    creature["corpus"] = CITATION
    validate_against_schema(creature, "creature.schema.json")


def test_both_fail(creature):
    creature["corpus"] = CITATION
    with pytest.raises(ValidationError):
        validate_against_schema(creature, "creature.schema.json")


def test_neither_fails(creature):
    del creature["aonid"]
    with pytest.raises(ValidationError):
        validate_against_schema(creature, "creature.schema.json")


@pytest.mark.parametrize("missing", ["book", "page", "printing"])
def test_citation_needs_every_field(creature, missing):
    del creature["aonid"]
    creature["corpus"] = copy.deepcopy(CITATION)
    del creature["corpus"][missing]
    with pytest.raises(ValidationError):
        validate_against_schema(creature, "creature.schema.json")


@pytest.mark.parametrize(
    "citation",
    [
        {**CITATION, "book": "Bestiary"},  # not a product code
        {**CITATION, "page": "56"},  # page is an integer
        {**CITATION, "isbn": "x"},  # no other keys
    ],
)
def test_citation_shape_is_strict(creature, citation):
    del creature["aonid"]
    creature["corpus"] = citation
    with pytest.raises(ValidationError):
        validate_against_schema(creature, "creature.schema.json")


def test_version_1_4_is_rejected(creature):
    creature["schema_version"] = 1.4
    with pytest.raises(ValidationError):
        validate_against_schema(creature, "creature.schema.json")


def test_parser_stamps_the_published_version():
    # Bump the parser and schema together, so copy_schema.sh writes a new file
    # and the 1.4 contract stays published.
    schema = json.loads(
        (Path(__file__).parent.parent / "pfsrd2" / "schema" / "creature.schema.json").read_text()
    )
    source = (Path(__file__).parent.parent / "pfsrd2" / "creatures.py").read_text()
    (version,) = schema["properties"]["schema_version"]["enum"]
    assert f'struct["schema_version"] = {version}' in source
