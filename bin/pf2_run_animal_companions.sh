#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.animal_companion.log"

if test -f "$BIN_DIR/errors.pf2.animal_companion"; then
	cat "$BIN_DIR/errors.pf2.animal_companion" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_animal_companion_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.animal_companion.log"
		fi
	done
else
	# Player Core only, so far; the pages of the other books are still to be checked against print
	for id in {66..80} 83
	do
		i="$PF2_WEB_DIR/AnimalCompanions/AnimalCompanions.aspx.ID_$id"
		if ! "$BIN_DIR/pf2_animal_companion_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.animal_companion.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" animal_companion || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" animal_companions
