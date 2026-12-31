#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.companion_advancement.log"

if test -f "$BIN_DIR/errors.pf2.companion_advancement"; then
	cat "$BIN_DIR/errors.pf2.companion_advancement" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_companion_advancement_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.companion_advancement.log"
		fi
	done
else
	# Player Core only, so far; the pages of the other books are still to be checked against print
	for page in {7,8}.Advanced_true {13..18}.Specialized_true
	do
		i="$PF2_WEB_DIR/AnimalCompanions/AnimalCompanions.aspx.ID_$page"
		if ! "$BIN_DIR/pf2_companion_advancement_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.companion_advancement.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" companion_advancement || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" companion_advancements
