#!/usr/bin/env bash
# Install flatnotes from source.
#
# Verified against dullage/flatnotes (develop, v5.5.5) on 2026-12-12:
#   - package.json / package-lock.json live at the repo ROOT;
#     `npm ci && npm run build` (vite) builds client/ into client/dist/
#   - server/main.py is the app: `uvicorn main:app --app-dir server`
#     (matches the repo's own entrypoint.sh)
#   - no server/requirements.txt anymore — Python deps are declared in
#     pyproject.toml (requires Python >=3.13,<3.14; Debian 13 ships 3.13)
#   - FLATNOTES_AUTH_TYPE=none is a valid value (server/global_config.py)
set -e

: "${APP_DIR:?APP_DIR not set}"
: "${DATA_DIR:?DATA_DIR not set}"
mkdir -p "$APP_DIR" "$DATA_DIR"

echo "==> Installing system packages (git, python3-venv)..."
apt-get install -y git python3-venv

if [ -f "$APP_DIR/server/main.py" ]; then
  echo "==> flatnotes source already present, skipping clone."
else
  echo "==> Cloning flatnotes..."
  # APP_DIR exists (backend created it) and is empty on first install,
  # so cloning straight into it works.
  git clone --depth 1 https://github.com/dullage/flatnotes "$APP_DIR"
fi

echo "==> Building web client (npm ci + vite build; takes a few minutes)..."
cd "$APP_DIR"

# flatnotes' current toolchain needs Node >=22; Debian 13 ships Node 20
# and npm ci dies with exit 254. Fetch a standalone Node 22 arm64 into
# the app dir and use it for the build only.
NODE_MAJOR="$(node -v 2>/dev/null | sed -E 's/^v([0-9]+).*/\1/')"
if [ -z "$NODE_MAJOR" ] || [ "$NODE_MAJOR" -lt 22 ]; then
  echo "==> System Node is v${NODE_MAJOR:-?}; fetching standalone Node 22 for the build..."
  NODE_VER="v22.24.0"
  TMP="$(mktemp -d)"
  wget -q --show-progress -O "$TMP/node.tar.xz" \
    "https://nodejs.org/dist/$NODE_VER/node-$NODE_VER-linux-arm64.tar.xz"
  mkdir -p "$APP_DIR/.node"
  tar -xJf "$TMP/node.tar.xz" -C "$APP_DIR/.node" --strip-components=1
  rm -rf "$TMP"
  export PATH="$APP_DIR/.node/bin:$PATH"
  echo "    using $(node -v) from $APP_DIR/.node"
fi

npm ci || npm install
npm run build

echo "==> Creating Python venv and installing server dependencies..."
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
# Dependency list mirrors pyproject.toml [project] dependencies.
# Unpinned on purpose so a future flatnotes release does not break this
# recipe on an exact-version yank; the venv keeps it isolated either way.
"$APP_DIR/.venv/bin/pip" install \
  whoosh \
  fastapi \
  "uvicorn[standard]" \
  aiofiles \
  "python-jose[cryptography]" \
  pyotp \
  qrcode \
  python-multipart

echo "==> flatnotes install complete. Notes will live in $DATA_DIR"
