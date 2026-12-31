
# Pathfinder 2

1. ./pf2_run_deps.sh
2. ./pf2_run_creatures.sh
3. ./pf2_run_npcs.sh

A run script for a type other records embed (traits, spells, actions, ...)
reloads its pfsrd2.db table itself, seeded runs included. A bare `*_parse`
call does not: run the type's `pf2_*_load` before parsing its dependents.
Actions, conditions, domains, equipment, feats, monster abilities, rituals, skills, traits
and weapons share `pf2_edition_entry_load`.

# Starfinder

1. ./sf_run_aliens.sh

# Pathfinder 1

1. ./pf_run_monsters.sh
2. ./pf_run_npcs.sh
