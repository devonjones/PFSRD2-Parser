"""Nymph wards: the ability a nymph queen loses."""

import re

from pfsrd2.ability_enrichment import _walk_abilities
from pfsrd2.ability_placement import CATEGORY_TARGETS
from pfsrd2.family_effects import removes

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
    return [removes(CATEGORY_TARGETS[category], name) for name, category in WARD_ABILITIES.items()]


def ward_abilities_pass(struct):
    """A new nymph's ward ability must be in WARD_ABILITIES, or her queen keeps it."""
    stat_block = struct["stat_block"]
    if "Nymph" not in stat_block["creature_type"]["creature_types"]:
        return
    for category, ability in _walk_abilities(struct):
        name = ability["name"]
        assert (
            not _WARD_NAME.search(name) or WARD_ABILITIES.get(name) == category
        ), f"{stat_block['name']}: add {name!r} ({category}) to WARD_ABILITIES"
