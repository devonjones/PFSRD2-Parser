#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.monster_abilities.log"

if test -f "$BIN_DIR/errors.pf2.monster_abilities"; then
	cat "$BIN_DIR/errors.pf2.monster_abilities" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_monster_ability_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.monster_abilities.log"
		fi
	done
else
	for i in `ls $PF2_WEB_DIR/MonsterAbilities/MonsterAbilities.aspx.ID_*.html | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_monster_ability_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.monster_abilities.log"
		fi
	done
fi

"$BIN_DIR/copy_schema.sh" monster_ability || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" monster_abilities || exit
"$BIN_DIR/pf2_edition_entry_load" -o "$PF2_DATA_DIR" || exit
# dependents embed this table: reload it on every run, seeded ones too (vgzm)
"$BIN_DIR/pf2_monster_ability_load" -o "$PF2_DATA_DIR"
