"""templated_creature_reference.schema.json (pfsrd2-5y3)."""

import copy
import json
import os

import jsonschema
import pytest

from universal.universal import source_name_for_label

_SCHEMA = json.load(
    open(
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "pfsrd2",
            "schema",
            "templated_creature_reference.schema.json",
        )
    )
)
_GID = "0" * 32
_RECORD = {
    "type": "templated_creature_reference",
    "schema_version": 1.0,
    "name": "Elite Zombie Hill Giant",
    "game-id": _GID,
    "base": {"name": "Hill Giant", "game-id": _GID, "edition": "legacy"},
    "adjustments": [
        {"kind": "template", "name": "Zombie", "unresolved": True, "selections": []},
        {"kind": "elite", "name": "Elite", "game-id": _GID, "selections": []},
    ],
    "cited_source": {
        "type": "source",
        "name": "Bestiary",
        "page": 170,
        "link": {
            "type": "link",
            "name": "Bestiary",
            "alt": "Bestiary",
            "game-obj": "Sources",
            "aonid": 1,
        },
    },
    "cited_label": "Pathfinder Bestiary",
    "printed": {"level": 8},
    "edition": "remastered",
    "shape": "encounter_line",
    "corpus": {"book": "PZO12003", "page": 10, "printing": "x", "occurrence": 1, "location": "a"},
}


def _valid(record):
    return not list(jsonschema.Draft7Validator(_SCHEMA).iter_errors(record))


def test_the_sample_record_is_valid():
    assert _valid(_RECORD)


@pytest.mark.parametrize("where", ["base", "adjustment"])
@pytest.mark.parametrize(
    "keys", [{}, {"game-id": _GID, "unresolved": True}], ids=["neither", "both"]
)
def test_exactly_one_of_game_id_and_unresolved(where, keys):
    record = copy.deepcopy(_RECORD)
    target = record["base"] if where == "base" else record["adjustments"][1]
    target.pop("game-id", None)
    target.pop("unresolved", None)
    target.update(keys)
    assert not _valid(record)


def test_occurrence_is_required_so_the_id_can_be_recomputed():
    record = copy.deepcopy(_RECORD)
    del record["corpus"]["occurrence"]
    assert not _valid(record)


@pytest.mark.parametrize(
    "printed, name",
    [
        ("Bestiary", "Bestiary"),
        ("Pathfinder Bestiary", "Bestiary"),
        ("*Pathfinder Monster Core*", "Monster Core"),
        ("Player Core ", "Player Core"),
        ("Pathfinder Bestiary 3 Bonus Monster", "Pathfinder Bestiary 3 Bonus Monster"),
    ],
)
def test_printed_labels_resolve_to_registered_names(printed, name):
    assert source_name_for_label(printed) == name


def test_an_unknown_label_fails():
    with pytest.raises(AssertionError, match="Unknown book label"):
        source_name_for_label("Pathfinder Bestiary of Lies")
