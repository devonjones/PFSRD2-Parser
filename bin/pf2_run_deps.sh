#!/bin/bash
set -e
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f ~/.pfsrd2/pfsrd2.db

"$BIN_DIR/pf2_run_licenses.sh"
"$BIN_DIR/pf2_run_sources.sh"
"$BIN_DIR/pf2_run_traits.sh"
"$BIN_DIR/pf2_run_spells.sh"
"$BIN_DIR/pf2_run_monster_abilities.sh"
"$BIN_DIR/pf2_run_actions.sh"
"$BIN_DIR/pf2_run_armor_groups.sh"
"$BIN_DIR/pf2_run_weapon_groups.sh"
"$BIN_DIR/pf2_run_monster_families.sh"
# the other types in edition_entries.EDITION_FOLDERS as last parsed: nothing parsed here
# runs link_edition_pass
"$BIN_DIR/pf2_edition_entry_load" -o "$PF2_DATA_DIR"
