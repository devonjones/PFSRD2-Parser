#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.ritual.log"

if test -f "$BIN_DIR/errors.pf2.ritual"; then
	cat "$BIN_DIR/errors.pf2.ritual" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_ritual_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.ritual.log"
		fi
	done
else
	for i in `ls $PF2_WEB_DIR/Rituals/Rituals.aspx.ID_* | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_ritual_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.ritual.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" ritual || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" rituals || exit
"$BIN_DIR/pf2_edition_entry_load" -o "$PF2_DATA_DIR"
