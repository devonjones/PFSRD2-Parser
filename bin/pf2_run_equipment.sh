#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ $# -ne 1 ]; then
	echo "Usage: $0 <equipment_type>"
	echo "  equipment_type: weapon, armor, shield, siege_weapon, vehicle, or equipment"
	exit 1
fi

EQUIPMENT_TYPE=$1

# Pluralize for directory names and error files
# NOTE: When adding a new equipment type, you must add a new case here.
case "$EQUIPMENT_TYPE" in
	weapon)
		PLURAL="Weapons"
		ERROR_SUFFIX="weapons"
		;;
	armor)
		PLURAL="Armor"
		ERROR_SUFFIX="armor"
		;;
	shield)
		PLURAL="Shields"
		ERROR_SUFFIX="shields"
		;;
	siege_weapon)
		PLURAL="SiegeWeapons"
		ERROR_SUFFIX="siege_weapons"
		;;
	vehicle)
		PLURAL="Vehicles"
		ERROR_SUFFIX="vehicles"
		;;
	equipment)
		PLURAL="Equipment"
		ERROR_SUFFIX="equipment"
		;;
	*)
		echo "Error: Invalid equipment type '$EQUIPMENT_TYPE'. Must be weapon, armor, shield, siege_weapon, vehicle, or equipment"
		exit 1
		;;
esac

source "$BIN_DIR/dir.conf"

checked=0
rm -f "$BIN_DIR/errors.pf2.${ERROR_SUFFIX}.log"

if test -f "$BIN_DIR/errors.pf2.${ERROR_SUFFIX}"; then
	cat "$BIN_DIR/errors.pf2.${ERROR_SUFFIX}" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_equipment_parse" -o "$PF2_DATA_DIR" "$EQUIPMENT_TYPE" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.${ERROR_SUFFIX}.log"
		fi
	done
else
	# ids before the run: one that vanishes needs an alias (checked below)
	"$BIN_DIR/pf2_check_game_ids" --save "$BIN_DIR/game_ids.before.${ERROR_SUFFIX}" "$PF2_DATA_DIR/$ERROR_SUFFIX" || exit
	for i in `ls $PF2_WEB_DIR/$PLURAL/$PLURAL.aspx.ID_*.html | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_equipment_parse" -o "$PF2_DATA_DIR" "$EQUIPMENT_TYPE" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.${ERROR_SUFFIX}.log"
		fi
	done
	# Full runs only: a seeded run leaves older files without game-id.
	# Two objects with one game-id is a parser bug (PFSRD2-Parser-odnx).
	"$BIN_DIR/pf2_check_game_ids" --before "$BIN_DIR/game_ids.before.${ERROR_SUFFIX}" --aliases "$PF2_DATA_DIR/game_id_aliases.json" "$PF2_DATA_DIR/$ERROR_SUFFIX"
	checked=$?
fi

"$BIN_DIR/copy_schema.sh" equipment || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" "$ERROR_SUFFIX" || exit
if [[ "$EQUIPMENT_TYPE" == weapon || "$EQUIPMENT_TYPE" == equipment ]]; then
	"$BIN_DIR/pf2_edition_entry_load" -o "$PF2_DATA_DIR" || exit
fi
exit $checked
