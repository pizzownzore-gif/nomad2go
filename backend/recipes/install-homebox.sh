#!/usr/bin/env bash
# Install Homebox (home inventory) arm64 binary from GitHub releases.
set -e
: "${APP_DIR:?}" "${DATA_DIR:?}"
mkdir -p "$APP_DIR" "$DATA_DIR"
echo "==> Downloading Homebox (linux arm64)..."
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
API_JSON="$(wget -qO- https://api.github.com/repos/sysadminsmedia/homebox/releases/latest)"
URL="$(echo "$API_JSON" | grep -oE 'https://[^"]+homebox_Linux_arm64\.tar\.gz' | head -n 1)"
wget -q --show-progress -O "$TMP/homebox.tar.gz" "$URL"
tar -xzf "$TMP/homebox.tar.gz" -C "$TMP"
BIN="$(find "$TMP" -name homebox -type f | head -n 1)"
cp "$BIN" "$APP_DIR/homebox"; chmod +x "$APP_DIR/homebox"
if [ ! -f "$DATA_DIR/pepper" ]; then
  head -c 48 /dev/urandom | base64 > "$DATA_DIR/pepper"
  chmod 400 "$DATA_DIR/pepper"
fi
cat > "$APP_DIR/run.sh" <<'RUN'
#!/usr/bin/env bash
# args: port appDir dataDir
export HBOX_WEB_HOST="${4:-127.0.0.1}"
export HBOX_WEB_PORT="$1"
export HBOX_STORAGE_DATA="$3"
export HBOX_AUTH_API_KEY_PEPPER="$(cat "$3/pepper")"
exec "$2/homebox"
RUN
chmod +x "$APP_DIR/run.sh"
echo "==> Homebox installed. First open: create your account."
