#!/usr/bin/env bash
set -euo pipefail

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
work=$(mktemp -d)
trap 'rm -r -- "$work"' EXIT

mkdir -p "$work/project/scripts" "$work/bin"
cp "$project/scripts/build_line_runner.sh" "$work/project/scripts/"
cat > "$work/bin/python3" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
cp -- "$3" "$4"
printf 'stubbed\n' >> "$4"
STUB
chmod +x "$work/bin/python3"
export PATH="$work/bin:$PATH"

files=(i386-windows/wintrust.dll x86_64-windows/wintrust.dll
       i386-windows/secur32.dll x86_64-windows/secur32.dll
       x86_64-windows/dwrite.dll x86_64-unix/winex11.so)

check_runner() {
  local workspace=$1 runners=$2 marker=$3 file
  for file in "${files[@]}"; do
    mkdir -p "$workspace/out/$(dirname -- "$file")" "$runners/soda-11.0-10/lib/wine/$(dirname -- "$file")"
    printf '%s\n' "$marker" > "$workspace/out/$file"
    printf 'original\n' > "$runners/soda-11.0-10/lib/wine/$file"
  done
  for file in ntdll user32 dnsapi; do
    printf 'original\n' > "$runners/soda-11.0-10/lib/wine/i386-windows/$file.dll"
  done

  if [ "$marker" = custom ]; then
    LINE_WINE_WORKSPACE="$workspace" LINE_RUNNERS_DIR="$runners" LINE_WITH_WINEX11=1 \
      bash "$work/project/scripts/build_line_runner.sh"
  else
    env -u LINE_WINE_WORKSPACE LINE_RUNNERS_DIR="$runners" LINE_WITH_WINEX11=1 \
      bash "$work/project/scripts/build_line_runner.sh"
  fi

  for file in "${files[@]}"; do
    test "$(cat "$runners/soda-11.0-10-line/lib/wine/$file")" = "$marker"
    test "$(cat "$runners/soda-11.0-10/lib/wine/$file")" = original
  done
  for file in ntdll user32 dnsapi; do
    test "$(cat "$runners/soda-11.0-10/lib/wine/i386-windows/$file.dll")" = original
    grep -qx stubbed "$runners/soda-11.0-10-line/lib/wine/i386-windows/$file.dll"
  done
  (cd "$workspace/out" && sha256sum --quiet -c SHA256SUMS)
}

check_runner "$work/project/wine-src" "$work/default runners" default
check_runner "$work/isolated workspace" "$work/isolated runners" custom
test "$(cat "$work/project/wine-src/out/x86_64-unix/winex11.so")" = default
echo 'Default and isolated Wine workspaces passed.'
