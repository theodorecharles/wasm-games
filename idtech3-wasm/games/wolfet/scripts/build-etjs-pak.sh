#!/bin/sh
# Package ETJS-owned data without mixing it into the original game archives.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SOURCE="$ROOT/assets/etjs"
DEST="$ROOT/runtime/legacy/etjs.pk3"

if ! command -v zip >/dev/null 2>&1; then
  echo "zip is required to build the ETJS data pak" >&2
  exit 1
fi
if [ ! -d "$SOURCE" ]; then
  echo "missing ETJS assets: $SOURCE" >&2
  exit 1
fi

mkdir -p "$ROOT/runtime/legacy"
# ET computes its checksum over non-empty file CRCs in archive order.
# Keep the shipped reverse lexical order and discard machine-specific ZIP
# metadata. Never touch the checkout or truncate a previous pak on failure.
STAGE="$(mktemp -d "$ROOT/runtime/legacy/.etjs-pak.XXXXXX")"
trap 'find "$STAGE" -depth -delete' EXIT
export LC_ALL=C TZ=UTC
unset ZIPOPT ZIP
mkdir "$STAGE/assets"
cp -R "$SOURCE/." "$STAGE/assets/"
(
  cd "$STAGE/assets"
  find . -type f -exec chmod 0644 {} + -exec touch -t 198001010000 {} +
  find . -type f -print > "$STAGE/files"
  sort -r "$STAGE/files" > "$STAGE/order"
  zip -q -9 -X -D "$STAGE/etjs.pk3" -@ < "$STAGE/order"
)
chmod 0644 "$STAGE/etjs.pk3"
mv "$STAGE/etjs.pk3" "$DEST"
echo "wrote $DEST"
