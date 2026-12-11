#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"
#./npc_parse -ds $WEB_DIR/NPCs/NPCs.aspx.ID_333
#./npc_parse -ds $WEB_DIR/NPCs/NPCs.aspx.ID_1
#./npc_parse -d $WEB_DIR/NPCs/NPCs.aspx.ID_*
#./npc_parse -o $DATA_DIR $WEB_DIR/NPCs/NPCs.aspx.ID_*

rm -f "$BIN_DIR/errors.pf2.npc.log"

if test -f "$BIN_DIR/errors.pf2.npc"; then
	cat "$BIN_DIR/errors.pf2.npc" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_npc_parse" -o $PF2_DATA_DIR "$@" $i ; then
			echo $i >> "$BIN_DIR/errors.pf2.npc.log"
		fi
	done
else
	for i in `ls $PF2_WEB_DIR/NPCs/NPCs.aspx.ID_*.html | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_npc_parse" -o $PF2_DATA_DIR "$@" $i ; then
			echo $i >> "$BIN_DIR/errors.pf2.npc.log"
		fi
	done
	# Full runs only: a seeded run leaves older files without game-id.
	# Two objects with one game-id is a parser bug (PFSRD2-Parser-odnx).
	"$BIN_DIR/pf2_check_game_ids" "$PF2_DATA_DIR/npcs" || echo "pf2_check_game_ids failed: see above" >&2
fi


"$BIN_DIR/copy_schema.sh" creature
