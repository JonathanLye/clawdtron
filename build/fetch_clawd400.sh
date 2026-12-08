#!/usr/bin/env bash
# Download the Clawd 400 GIF pack (CC BY 4.0, by 风花叶) into a NEW, empty directory and unzip it there.
#   build/fetch_clawd400.sh DEST
# The archive is third-party data: only read it (gif2sheet.py does, under `python -I`); never run
# anything from inside DEST.
set -euo pipefail

URL="https://khiqwq.github.io/clawd-400/downloads/clawd-400.zip"

if [ "$#" -ne 1 ]; then
    echo "usage: $0 DEST   (DEST must be missing or empty)" >&2
    exit 2
fi
dest="$1"
if [ -e "$dest" ] && { [ ! -d "$dest" ] || [ -n "$(ls -A "$dest")" ]; }; then
    echo "refusing: $dest exists and is not an empty directory" >&2
    exit 1
fi
mkdir -p "$dest"
curl -fL --retry 3 -o "$dest/clawd-400.zip" "$URL"
unzip -q "$dest/clawd-400.zip" -d "$dest"
echo "unpacked into $dest"
