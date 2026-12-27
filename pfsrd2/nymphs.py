"""Nymph wards: the ability a nymph queen loses, and what every queen gains."""

import re

from pfsrd2.ability_placement import CATEGORY_TARGETS

# The ability that binds each printed nymph to her ward, and the list it is in
WARD_ABILITIES = {
    "Tree Dependent": "automatic",  # Dryad
    "Water Dependent": "automatic",  # Naiad, Pendidia
    "Sunset Dependent": "automatic",  # Hesperid
    "Cavern Dependent": "automatic",  # Lampad
    "Solstice Dependent": "automatic",  # Summer Hora
    "Starlight Dependent": "automatic",  # Asterid
    "Ocean Dependency": "interaction",  # Oceanid
}
_WARD_NAME = re.compile(r"\bDependen(?:t|cy|ce)$")


def ward_removals():
    """One effect for each name: an engine that does not read "names" ignores it."""
    return [
        {"target": CATEGORY_TARGETS[category], "operation": "remove_item", "name": name}
        for name, category in WARD_ABILITIES.items()
    ]


def ward_abilities_pass(struct):
    """A new nymph's ward ability must be in WARD_ABILITIES, or her queen keeps it."""
    stat_block = struct["stat_block"]
    if "Nymph" not in stat_block["creature_type"].get("creature_types", []):
        return
    lists = {
        "automatic": stat_block["defense"].get("automatic_abilities", []),
        "reactive": stat_block["defense"].get("reactive_abilities", []),
        "interaction": stat_block.get("interaction_abilities", []),
        "offensive": stat_block["offense"].get("offensive_actions", []),
    }
    for category, abilities in lists.items():
        for name in (a.get("name") or "" for a in abilities):
            assert (
                not _WARD_NAME.search(name) or WARD_ABILITIES.get(name) == category
            ), f"{stat_block['name']}: add {name!r} ({category}) to WARD_ABILITIES"
