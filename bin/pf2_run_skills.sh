#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.skill.log"

if test -f "$BIN_DIR/errors.pf2.skill"; then
	cat "$BIN_DIR/errors.pf2.skill" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_skill_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.skill.log"
		fi
	done
else
	for i in `ls $PF2_WEB_DIR/Skills/Skills.aspx.ID_* | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_skill_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.skill.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" skill || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" skills || exit
"$BIN_DIR/pf2_edition_entry_load" -o "$PF2_DATA_DIR"
