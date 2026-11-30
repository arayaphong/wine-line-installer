#!/usr/bin/env bash
set -euo pipefail

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
work=$(mktemp -d)
trap 'rm -r -- "$work"' EXIT

magick -size 200x200 xc:white -fill '#221932' -draw 'rectangle 67,140 70,143' "$work/dark-color.png"
magick "$work/dark-color.png" -colorspace gray -colorspace sRGB "$work/gray.png"
magick -size 200x200 xc:white "$work/blank.png"
magick -size 200x200 xc:black "$work/black.png"

test "$(bash "$project/offline/phase5/count-emoji-color.sh" "$work/dark-color.png" 67)" = 16
test "$(bash "$project/offline/phase5/count-emoji-color.sh" "$work/gray.png" 67)" = 0
test "$(bash "$project/offline/phase5/count-emoji-color.sh" "$work/blank.png" 67)" = 0
test "$(bash "$project/offline/phase5/count-emoji-color.sh" "$work/black.png" 67)" = 0
echo 'Dark color is counted; grayscale and blank glyphs are rejected.'
