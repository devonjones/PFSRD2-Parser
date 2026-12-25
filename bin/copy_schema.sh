#!/bin/bash
# Copy a schema file to the data directory with version in the filename.
# Usage: copy_schema.sh <schema_name>
# Example: copy_schema.sh spell
#   Copies pfsrd2/schema/spell.schema.json -> $PF2_DATA_DIR/spell.schema.2.0.json
BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN_DIR/dir.conf"

if [ $# -ne 1 ]; then
	echo "Usage: $0 <schema_name>"
	exit 1
fi

SCHEMA_NAME=$1
SCHEMA_DIR="$BIN_DIR/../pfsrd2/schema"
SCHEMA_FILE="${SCHEMA_DIR}/${SCHEMA_NAME}.schema.json"

if [ ! -f "$SCHEMA_FILE" ]; then
	echo "Error: Schema file not found: $SCHEMA_FILE"
	exit 1
fi

# Each version in schema_version's enum gets its own file, its enum narrowed
# to that version, so a consumer picks the file by a record's schema_version.
# A schema with one version is copied as it is.
# Versions not yet released (the 521 indexer labels a whole type directory
# with the highest version among the file names): drop one from this list to
# publish it.
UNPUBLISHED=" creature:1.5 hazard:1.1 "

VERSIONS=$(jq -ce '.properties.schema_version.enum[]' "$SCHEMA_FILE" 2>/dev/null)

if [ -z "$VERSIONS" ]; then
	echo "Error: No schema_version found in $SCHEMA_FILE"
	exit 1
fi

if [ "$(echo "$VERSIONS" | wc -l)" -eq 1 ]; then
	VERSION=$(echo "$VERSIONS" | jq -r .)
	DEST="${PF2_DATA_DIR}/${SCHEMA_NAME}.schema.${VERSION}.json"
	cp "$SCHEMA_FILE" "$DEST" || exit 1
	echo "Schema copied: $(basename "$DEST")"
	exit 0
fi

while read -r V; do
	VERSION=$(echo "$V" | jq -r .)
	if [[ "$UNPUBLISHED" == *" ${SCHEMA_NAME}:${VERSION} "* ]]; then
		echo "Schema held back (unpublished): ${SCHEMA_NAME}.schema.${VERSION}.json"
		continue
	fi
	DEST="${PF2_DATA_DIR}/${SCHEMA_NAME}.schema.${VERSION}.json"
	jq --argjson v "$V" '.properties.schema_version.enum = [$v]' "$SCHEMA_FILE" >"$DEST" || exit 1
	echo "Schema copied: $(basename "$DEST")"
done <<<"$VERSIONS"
