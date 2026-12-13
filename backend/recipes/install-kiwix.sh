#!/usr/bin/env bash
# Install Kiwix tools (kiwix-serve / kiwix-manage) for arm64, plus a
# best-effort sample ZIM (simple-English Wikipedia, mini) so the library
# has something in it on first start. Content is optional: if the sample
# download fails we warn and still succeed.
set -e

: "${APP_DIR:?APP_DIR not set}"
: "${DATA_DIR:?DATA_DIR not set}"
mkdir -p "$APP_DIR" "$DATA_DIR"

echo "==> Downloading kiwix-tools (linux-aarch64)..."
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
wget -q --show-progress -O "$TMP/kiwix-tools.tar.gz" \
  https://download.kiwix.org/release/kiwix-tools/kiwix-tools_linux-aarch64.tar.gz

echo "==> Extracting..."
tar -xzf "$TMP/kiwix-tools.tar.gz" -C "$TMP"

for bin in kiwix-serve kiwix-manage; do
  found="$(find "$TMP" -name "$bin" -type f | head -n 1)"
  if [ -z "$found" ]; then
    echo "ERROR: $bin not found in kiwix-tools tarball" >&2
    exit 1
  fi
  cp "$found" "$APP_DIR/$bin"
  chmod +x "$APP_DIR/$bin"
  echo "    installed $bin"
done

"$APP_DIR/kiwix-serve" --version || true

# --- Content (best effort; never fail the install over this) ---
# KIWIX_ZIM_NAMES is a space-separated list from the install option
# the user picked (Wikipedia flavors and/or the Survival pack).
ZIM_NAMES="${KIWIX_ZIM_NAMES:-${KIWIX_ZIM_NAME:-wikipedia_en-simple_all_mini}}"
for ZIM_NAME in $ZIM_NAMES; do
  echo "==> Looking for ZIM: $ZIM_NAME ..."
  zim_url="$(wget -qO- "https://library.kiwix.org/catalog/v2/entries?name=${ZIM_NAME}" \
    | grep -oE 'https://[^"]+\.zim\.meta4' | head -n 1 | sed 's/\.meta4$//' || true)"
  if [ -z "$zim_url" ]; then
    zim_name="$(wget -qO- https://download.kiwix.org/zim/wikipedia/ \
      | grep -oE "${ZIM_NAME}_[0-9]{4}-[0-9]{2}\.zim" \
      | sort | tail -n 1 || true)"
    [ -n "$zim_name" ] && zim_url="https://download.kiwix.org/zim/wikipedia/$zim_name"
  fi
  existing="$(ls "$DATA_DIR/${ZIM_NAME}"_*.zim 2>/dev/null | head -n 1 || true)"
  if [ -n "$existing" ]; then
    echo "==> $ZIM_NAME already in $DATA_DIR, skipping."
  elif [ -n "$zim_url" ]; then
    zim_name="$(basename "$zim_url")"
    echo "==> Downloading $zim_name (this can take a while)..."
    if wget -c --show-progress -O "$DATA_DIR/$zim_name.part" "$zim_url"; then
      mv "$DATA_DIR/$zim_name.part" "$DATA_DIR/$zim_name"
      echo "    saved to $DATA_DIR/$zim_name"
    else
      echo "WARNING: $zim_name download failed; partial kept as .part for resume."
    fi
  else
    echo "WARNING: could not find $ZIM_NAME in the Kiwix catalog."
  fi
done

echo "==> Kiwix install complete."
