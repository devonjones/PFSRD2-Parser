"""A creature embeds its family whole (monster_family_db_pass), so the
creature schema must allow every field the family schema does. It did not
for image, equivalent_link and adjustments, and every creature whose family
carried one failed the Data #19 regen."""

import jsonschema
import pytest

from pfsrd2.schema import get_schema

CREATURE = get_schema("creature.schema.json")
FAMILY = get_schema("monster_family.schema.json")


def test_the_embedded_family_allows_every_family_field():
    embedded = CREATURE["definitions"]["family"]["properties"]
    # monster_family_db_pass pops schema_version before embedding.
    assert set(FAMILY["properties"]) - {"schema_version"} <= set(embedded)
    inner = FAMILY["definitions"]["monster_family"]["properties"]
    assert set(inner) <= set(embedded["monster_family"]["properties"])


@pytest.mark.parametrize("name", ["image", "equivalent_link", "adjustment"])
def test_copied_definitions_match_the_family_schema(name):
    assert CREATURE["definitions"][name] == FAMILY["definitions"][name]


def test_a_family_with_image_link_and_adjustments_validates():
    family = {
        "name": "Thylacine",
        "type": "monster_family",
        "aonid": 1,
        "game-obj": "MonsterFamilies",
        "sources": [],
        "image": {
            "game-obj": "MonsterFamilies",
            "image": "Thylacine.png",
            "name": "Thylacine",
            "type": "image",
        },
        "equivalent_link": {
            "edition": "legacy",
            "entry_type": "monster_templates",
            "game_id": "d3b4f731598ea8ac7297c168c40ad65c",
            "name": "Ghoul",
            "type": "equivalent_link",
        },
        "monster_family": {
            "name": "Thylacine",
            "type": "stat_block_section",
            "subtype": "monster_family",
            "adjustments": [
                {
                    "fast_healing/resistance": "10",
                    "hp_decrease": "-40",
                    "starting_level": "8-14",
                    "subtype": "adjustment",
                    "type": "stat_block_section",
                }
            ],
        },
    }
    schema = {"definitions": CREATURE["definitions"], "$ref": "#/definitions/family"}
    jsonschema.validate(family, schema)


def test_an_embedded_family_conditional_survives_the_creature_markdown_pass():
    # yh03: creatures.py ran markdown_pass without skipping "conditional", so
    # every embedded level-table family shipped "$.creature\_type".
    from pfsrd2.creatures import markdown_pass, markdown_valid_set

    cond = "$.creature_type.level >= 3 && $.creature_type.level <= 4"
    struct = {
        "name": "Thylacine",
        "creature_type": {
            "family": {
                "monster_family": {
                    "changes": [{"effects": [{"conditional": cond, "text": "<i>x</i>"}]}]
                }
            }
        },
    }
    markdown_pass(struct, struct["name"], "", fxn_valid_tags=markdown_valid_set)
    effect = struct["creature_type"]["family"]["monster_family"]["changes"][0]["effects"][0]
    assert effect == {"conditional": cond, "text": "*x*"}
