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

# --- Sample content (best effort; never fail the install over this) ---
# Which Wikipedia flavor to fetch comes from the install option the user
# picked in the dashboard (KIWIX_ZIM_NAME); default is the light one.
ZIM_NAME="${KIWIX_ZIM_NAME:-wikipedia_en-simple_all_mini}"
echo "==> Looking for sample ZIM: $ZIM_NAME ..."
# Primary: Kiwix catalog API (OPDS). The download link ends in
# .zim.meta4; strip that suffix for the direct .zim URL.
zim_url="$(wget -qO- "https://library.kiwix.org/catalog/v2/entries?name=${ZIM_NAME}" \
  | grep -oE 'https://[^"]+\.zim\.meta4' | head -n 1 | sed 's/\.meta4$//' || true)"
# Fallback: scrape the download server's directory listing.
if [ -z "$zim_url" ]; then
  zim_name="$(wget -qO- https://download.kiwix.org/zim/wikipedia/ \
    | grep -oE "${ZIM_NAME}_[0-9]{4}-[0-9]{2}\.zim" \
    | sort | tail -n 1 || true)"
  [ -n "$zim_name" ] && zim_url="https://download.kiwix.org/zim/wikipedia/$zim_name"
fi

existing="$(ls "$DATA_DIR/${ZIM_NAME}"_*.zim 2>/dev/null | head -n 1 || true)"
if [ -n "$existing" ] && [ -n "$zim_url" ] \
   && [ "$(basename "$existing")" = "$(basename "$zim_url")" ]; then
  # Same edition already on disk: only trust it if it is whole. An
  # interrupted download used to land under the final .zim name, look
  # like ~1 GB downloaded, serve an empty library, and block every
  # reinstall from fetching it again. Compare sizes (best effort) and
  # resume anything short instead of skipping it.
  remote_size="$(wget --spider -S "$zim_url" 2>&1 \
    | grep -i '^ *Content-Length:' | tail -n 1 | grep -oE '[0-9]+' || true)"
  local_size="$(stat -c %s "$existing" 2>/dev/null || echo 0)"
  if [ -n "$remote_size" ] && [ "$local_size" -lt "$remote_size" ]; then
    echo "==> Existing $(basename "$existing") is incomplete"
    echo "    ($local_size of $remote_size bytes); resuming download."
    mv "$existing" "$existing.part"
    existing=""
  fi
fi

if [ -n "$existing" ]; then
  echo "==> $ZIM_NAME already in $DATA_DIR, skipping sample download."
elif [ -n "$zim_url" ]; then
  zim_name="$(basename "$zim_url")"
  echo "==> Downloading $zim_name (this can take a while)..."
  # Download to .part and rename on success, so a partial file never
  # masquerades as a finished ZIM (kiwix-serve globs *.zim at start).
  if wget -c --show-progress -O "$DATA_DIR/$zim_name.part" "$zim_url"; then
    mv "$DATA_DIR/$zim_name.part" "$DATA_DIR/$zim_name"
    echo "    sample ZIM saved to $DATA_DIR/$zim_name"
  else
    echo "WARNING: sample ZIM download failed. Kiwix is installed;"
    echo "         drop any .zim file into $DATA_DIR and restart it."
    echo "         (Partial download kept as $zim_name.part for resume.)"
  fi
else
  echo "WARNING: could not find a sample ZIM in the Kiwix listing."
  echo "         Kiwix is installed; drop any .zim file into $DATA_DIR"
  echo "         and restart it."
fi

echo "==> Kiwix install complete."
