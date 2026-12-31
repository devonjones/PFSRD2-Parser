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
	for i in "$PF2_WEB_DIR"/AnimalCompanions/AnimalCompanions.aspx.ID_[0-9]*{Advanced,Specialized}_true
	do
		if ! "$BIN_DIR/pf2_companion_advancement_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.companion_advancement.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" companion_advancement || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" companion_advancements
