#!/usr/bin/env bash
# Install Kolibri (K-12 education platform) via its portable PEX.
set -e
: "${APP_DIR:?}" "${DATA_DIR:?}"
mkdir -p "$APP_DIR" "$DATA_DIR"
echo "==> Downloading Kolibri (~105 MB)..."
API_JSON="$(wget -qO- https://api.github.com/repos/learningequality/kolibri/releases/latest)"
URL="$(echo "$API_JSON" | grep -oE 'https://[^"]+\.pex' | head -n 1)"
wget -q --show-progress -O "$APP_DIR/kolibri.pex" "$URL"
chmod +x "$APP_DIR/kolibri.pex"
cat > "$APP_DIR/run.sh" <<'RUN'
#!/usr/bin/env bash
# args: port appDir dataDir host
# Kolibri has no --listen-address CLI flag; bind address is the
# [Deployment] LISTEN_ADDRESS option, settable via env var.
export KOLIBRI_HOME="$3"
export KOLIBRI_LISTEN_ADDRESS="${4:-127.0.0.1}"
exec python3 "$2/kolibri.pex" start --foreground --port "$1"
RUN
chmod +x "$APP_DIR/run.sh"
echo "==> Kolibri installed. First open runs facility setup;"
echo "    then import channels (Khan Academy etc.) from inside Kolibri."
