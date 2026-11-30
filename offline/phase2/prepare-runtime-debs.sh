#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C

phase2=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
xrandr=libxrandr2_2%3a1.5.4-1+b3_amd64.deb
xrandr_url=https://deb.debian.org/debian/pool/main/libx/libxrandr/libxrandr2_1.5.4-1%2bb3_amd64.deb
xrandr_manifest="$phase2/runtime-debs/SHA256SUMS"

xrandr_digest=$(awk -v file="$xrandr" '$2 == file { print $1; count++ } END { if (count != 1) exit 1 }' "$xrandr_manifest") || {
  echo "The runtime manifest must contain exactly one entry for $xrandr." >&2
  exit 1
}
if [ ! -f "$phase2/runtime-debs/$xrandr" ]; then
  temporary=$(mktemp "$phase2/runtime-debs/.libxrandr.XXXXXXXX")
  trap 'rm -f -- "$temporary"' EXIT
  if [ -f "$phase2/gui-test-debs/$xrandr" ]; then
    cp -- "$phase2/gui-test-debs/$xrandr" "$temporary"
  else
    echo "Downloading $xrandr from Debian..."
    curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' \
      "$xrandr_url" -o "$temporary"
  fi
  printf '%s  %s\n' "$xrandr_digest" "$temporary" | sha256sum --quiet -c -
  mv -T -- "$temporary" "$phase2/runtime-debs/$xrandr"
fi
(cd "$phase2/runtime-debs" && printf '%s  %s\n' "$xrandr_digest" "$xrandr" | sha256sum --quiet -c -)
