#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.deity.log"

if test -f "$BIN_DIR/errors.pf2.deity"; then
	cat "$BIN_DIR/errors.pf2.deity" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_deity_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.deity.log"
		fi
	done
else
	for i in `ls $PF2_WEB_DIR/Deities/Deities.aspx.ID_* | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_deity_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.deity.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" deity || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" deities
