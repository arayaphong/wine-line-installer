#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 2 ] || ! [[ "$2" =~ ^[0-9]+$ ]]; then
  echo 'Usage: count-emoji-color.sh SCREENSHOT X_OFFSET' >&2
  exit 2
fi

magick "$1" -crop "14x24+$2+137" +repage \
  -fx '(max(r,max(g,b)) - min(r,min(g,b))) / max(max(r,max(g,b)), 1/65535) > 0.20 ? 1 : 0' \
  -format '%[fx:round(mean*w*h)]' info:
