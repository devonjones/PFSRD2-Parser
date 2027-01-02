#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

checked=0
rm -f "$BIN_DIR/errors.pf2.spell.log"

if test -f "$BIN_DIR/errors.pf2.spell"; then
	cat "$BIN_DIR/errors.pf2.spell" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_spell_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.spell.log"
		fi
	done
else
	# ids before the run: one that vanishes needs an alias (checked below)
	"$BIN_DIR/pf2_check_game_ids" --save "$BIN_DIR/game_ids.before.spells" "$PF2_DATA_DIR/spells" || exit
	for i in `ls $PF2_WEB_DIR/Spells/Spells.aspx.ID_* | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_spell_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.spell.log"
		fi
	done
	# Full runs only: a seeded run leaves older files without game-id.
	# Two objects with one game-id is a parser bug (PFSRD2-Parser-odnx).
	"$BIN_DIR/pf2_check_game_ids" --before "$BIN_DIR/game_ids.before.spells" --aliases "$PF2_DATA_DIR/game_id_aliases.json" "$PF2_DATA_DIR/spells"
	checked=$?
fi

"$BIN_DIR/copy_schema.sh" spell || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" spells || exit
# dependents embed this table: reload it on every run, seeded ones too (vgzm)
"$BIN_DIR/pf2_spell_load" -o "$PF2_DATA_DIR" || exit
exit $checked
