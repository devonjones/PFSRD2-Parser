#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

rm -f "$BIN_DIR/errors.pf2.monster_family.log"

if test -f "$BIN_DIR/errors.pf2.monster_family"; then
	cat "$BIN_DIR/errors.pf2.monster_family" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_monster_family_parse" -o "$PF2_DATA_DIR" "$@" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.monster_family.log"
		fi
	done
else
	for i in `ls $PF2_WEB_DIR/MonsterFamilies/MonsterFamilies.aspx.ID_* | msort -j -q -l -n 1 -c hybrid`
	do
		if ! "$BIN_DIR/pf2_monster_family_parse" -o "$PF2_DATA_DIR" "$@" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.monster_family.log"
		fi
	done
fi

# Once a template has changes, the engine drops any pool ability no effect
# references; fail loudly instead.
"$BIN_DIR/pf2_check_ability_pools" "$PF2_DATA_DIR/monster_families"
checked=$?
"$BIN_DIR/copy_schema.sh" monster_family || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" monster_families || exit
# dependents embed this table: reload it on every run, seeded ones too (vgzm)
"$BIN_DIR/pf2_monster_family_load" -o "$PF2_DATA_DIR" || exit
exit $checked
