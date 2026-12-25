#!/bin/bash
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

# The keys of KINDS in pfsrd2/subclass.py
FOLDERS="ArcaneSchools ArcaneThesis Bloodlines Causes ConsciousMinds Doctrines DruidicOrders Eidolons Elements HuntersEdge HybridStudies Innovations Instincts Methodologies Muses Mysteries Patrons Practices Rackets ResearchFields Styles SubconsciousMinds Ways"

rm -f "$BIN_DIR/errors.pf2.subclass.log"

if test -f "$BIN_DIR/errors.pf2.subclass"; then
	cat "$BIN_DIR/errors.pf2.subclass" | while read i
	do
		if [[ "$i" == "done" ]]; then
			exit
		fi
		if ! "$BIN_DIR/pf2_subclass_parse" -o "$PF2_DATA_DIR" "$i" ; then
			echo "$i" >> "$BIN_DIR/errors.pf2.subclass.log"
		fi
	done
else
	for folder in $FOLDERS
	do
		# A digit, because two index pages are saved with an empty ID
		for i in `ls $PF2_WEB_DIR/$folder/$folder.aspx.ID_[0-9]* | msort -j -q -l -n 1 -c hybrid`
		do
			if ! "$BIN_DIR/pf2_subclass_parse" -o "$PF2_DATA_DIR" "$i" ; then
				echo "$i" >> "$BIN_DIR/errors.pf2.subclass.log"
			fi
		done
	done
fi

"$BIN_DIR/copy_schema.sh" subclass || exit
"$BIN_DIR/pf2_entry_ids" --stamp "$PF2_DATA_DIR" subclasses
