#!/usr/bin/env bash
# Called only on a Linux x86_64 Actions runner. Never extract an unverified archive.
set -euo pipefail
package=typst-x86_64-unknown-linux-musl
version=0.15.1
digest=a6d077d0a95eed5a2eba715b2dae06be954f624ccbf85758a03f389ded33118c
dest="$(mktemp -d "$RUNNER_TEMP/typst.XXXXXXXX")"
archive="$dest/typst.tar.xz"
curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 --max-time 90 \
  "https://github.com/typst/typst/releases/download/v$version/$package.tar.xz" -o "$archive"
printf '%s  %s\n' "$digest" "$archive" | sha256sum --check --strict -
tar -xJf "$archive" -C "$dest" "$package/typst"
"$dest/$package/typst" --version
echo "$dest/$package" >> "$GITHUB_PATH"
