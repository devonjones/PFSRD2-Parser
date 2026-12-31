#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

# The class archetypes. The other archetypes have no record yet.
IDS="98 99 103 104 122 207 282 283 284 285 286 303 304 306 329 331"

rm -f "$BIN_DIR/errors.pf2.archetype.log"

if test -f "$BIN_DIR/errors.pf2.archetype"; then
	cat "$BIN_DIR/errors.pf2.archetype" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_archetype_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.archetype.log"
		fi
	done
else
	for id in $IDS
	do
		i="$PF2_WEB_DIR/Archetypes/Archetypes.aspx.ID_$id"
		if ! "$BIN_DIR/pf2_archetype_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.archetype.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" archetype || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" archetypes
