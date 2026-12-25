#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.language.log"

if test -f "$BIN_DIR/errors.pf2.language"; then
	cat "$BIN_DIR/errors.pf2.language" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_language_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.language.log"
		fi
	done
else
	for i in `ls $PF2_WEB_DIR/Languages/Languages.aspx.ID_* | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_language_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.language.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" language || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" languages
