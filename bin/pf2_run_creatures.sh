#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"
#./creature_parse -ds $WEB_DIR/Monsters/Monsters.aspx.ID_333
#./creature_parse -ds $WEB_DIR/Monsters/Monsters.aspx.ID_1
#./creature_parse -d $WEB_DIR/Monsters/Monsters.aspx.ID_*
#./creature_parse -o $DATA_DIR $WEB_DIR/Monsters/Monsters.aspx.ID_*

checked=0
rm -f "$BIN_DIR/errors.pf2.creatures.log"
# Corpus records an AoN page left alone, one per line (pfsrd2-l6kg.1)
export PFSRD2_CORPUS_KEPT="$BIN_DIR/corpus_kept.creatures"
rm -f "$PFSRD2_CORPUS_KEPT"

if test -f "$BIN_DIR/errors.pf2.creatures"; then
	cat "$BIN_DIR/errors.pf2.creatures" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_creature_parse" -o $PF2_DATA_DIR "$@" $i ; then
			echo $i >> "$BIN_DIR/errors.pf2.creatures.log"
		fi
	done
else
	# ids before the run: one that vanishes needs an alias (checked below)
	"$BIN_DIR/pf2_check_game_ids" --save "$BIN_DIR/game_ids.before.creatures" "$PF2_DATA_DIR/monsters" || exit
	for i in `ls $PF2_WEB_DIR/Monsters/Monsters.aspx.ID_*.html | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_creature_parse" -o $PF2_DATA_DIR "$@" $i ; then
			echo $i >> "$BIN_DIR/errors.pf2.creatures.log"
		fi
	done
	# Full runs only: a seeded run leaves older files without game-id.
	# Two objects with one game-id is a parser bug (PFSRD2-Parser-odnx).
	"$BIN_DIR/pf2_check_game_ids" --before "$BIN_DIR/game_ids.before.creatures" --aliases "$PF2_DATA_DIR/game_id_aliases.json" "$PF2_DATA_DIR/monsters"
	checked=$?
fi

kept=0
test -f "$PFSRD2_CORPUS_KEPT" && kept=$(wc -l < "$PFSRD2_CORPUS_KEPT")
echo "$kept corpus records kept, not overwritten (pfsrd2-l6kg.1): $PFSRD2_CORPUS_KEPT" >&2

"$BIN_DIR/copy_schema.sh" creature || exit
"$BIN_DIR/pf2_gear" --write "$PF2_DATA_DIR" "$PF2_WEB_DIR" monsters || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" monsters || exit
exit $checked
