#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.action.log"

if test -f "$BIN_DIR/errors.pf2.action"; then
	cat "$BIN_DIR/errors.pf2.action" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_action_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.action.log"
		fi
	done
else
	for i in `ls $PF2_WEB_DIR/Actions/Actions.aspx.ID_* | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_action_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.action.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" action || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" actions || exit
"$BIN_DIR/pf2_edition_entry_load" -o "$PF2_DATA_DIR" || exit
# dependents embed this table: reload it on every run, seeded ones too (vgzm)
"$BIN_DIR/pf2_action_load" -o "$PF2_DATA_DIR"
