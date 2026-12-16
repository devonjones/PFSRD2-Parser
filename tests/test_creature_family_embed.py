"""A creature embeds its family whole (monster_family_db_pass), so the
creature schema must allow every field the family schema does. It did not
for image, equivalent_link and adjustments, and every creature whose family
carried one failed the Data #19 regen."""

from pfsrd2.schema import get_schema


def test_the_embedded_family_allows_every_family_field():
    embedded = get_schema("creature.schema.json")["definitions"]["family"]["properties"]
    family = get_schema("monster_family.schema.json")
    # monster_family_db_pass pops schema_version before embedding.
    assert set(family["properties"]) - {"schema_version"} <= set(embedded)
    inner = family["definitions"]["monster_family"]["properties"]
    assert set(inner) <= set(embedded["monster_family"]["properties"])
