#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.background.log"

if test -f "$BIN_DIR/errors.pf2.background"; then
	cat "$BIN_DIR/errors.pf2.background" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_background_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.background.log"
		fi
	done
else
	for i in `ls $PF2_WEB_DIR/Backgrounds/Backgrounds.aspx.ID_* | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_background_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.background.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" background || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" backgrounds
