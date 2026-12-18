#!/usr/bin/env bash
# N.O.M.A.D. 2 Go bootstrap — run this in TERMUX (not inside Debian).
#
# What it does:
#   1. Installs proot-distro + curl in Termux
#   2. Installs Debian (arm64) via proot-distro if not already present
#   3. Copies this pocket-nomad folder into Debian at /root/pocket-nomad
#      (preserving data/ and state.json from any previous copy)
#   4. Installs Node, Python, and tools inside Debian
#
# Note: proot-distro v5 moved the rootfs from
#   $PREFIX/var/lib/proot-distro/installed-rootfs/<name>
# to
#   $PREFIX/var/lib/proot-distro/containers/<name>/rootfs
# so we detect whichever layout is actually present instead of
# assuming one. (v1 of this script assumed the old path and copied
# N.O.M.A.D. 2 Go where Debian never sees it.)
set -e

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"

find_rootfs() {
  local candidate
  for candidate in \
    "$PREFIX/var/lib/proot-distro/containers/debian/rootfs" \
    "$PREFIX/var/lib/proot-distro/installed-rootfs/debian"; do
    # A real rootfs has a shell. A directory without one is a stray
    # copy left by an old bootstrap, not an installed Debian — treating
    # it as one makes proot-distro migrate a broken container.
    if [ -e "$candidate/usr/bin/sh" ] || [ -e "$candidate/bin/sh" ]; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

echo "==> Updating Termux packages..."
pkg update -y
pkg install -y proot-distro curl

# Remove a stray legacy-path copy (no shell = not a real rootfs) before
# proot-distro tries to migrate it into a broken container.
LEGACY="$PREFIX/var/lib/proot-distro/installed-rootfs/debian"
if [ -d "$LEGACY" ] && [ ! -e "$LEGACY/usr/bin/sh" ] && [ ! -e "$LEGACY/bin/sh" ]; then
  echo "==> Removing stray copy at the legacy path (not a real Debian)..."
  rm -rf "$LEGACY"
fi

if ROOTFS="$(find_rootfs)"; then
  echo "==> Debian already installed, keeping it."
  echo "    rootfs: $ROOTFS"
else
  echo "==> Installing Debian via proot-distro (a few minutes)..."
  proot-distro install debian
  if ! ROOTFS="$(find_rootfs)"; then
    echo "ERROR: Debian installed but its rootfs was not found in either"
    echo "known location. Please report the output of:"
    echo "  ls \$PREFIX/var/lib/proot-distro/"
    exit 1
  fi
  echo "    rootfs: $ROOTFS"
fi

# Clean up the stray copy the buggy v1 bootstrap left at the legacy
# path (only if it isn't a real rootfs — no bin/ — and the real
# container lives at the new path).
LEGACY="$PREFIX/var/lib/proot-distro/installed-rootfs/debian"
if [ "$ROOTFS" != "$LEGACY" ] && [ -d "$LEGACY/root/pocket-nomad" ] && [ ! -d "$LEGACY/bin" ]; then
  echo "==> Removing stray copy left by the old bootstrap at the legacy path..."
  rm -rf "$LEGACY"
fi

DEST="$ROOTFS/root/pocket-nomad"
echo "==> Copying N.O.M.A.D. 2 Go into Debian at /root/pocket-nomad..."
if [ -d "$DEST" ]; then
  # Preserve user data across re-runs of this bootstrap.
  STASH="$(mktemp -d)"
  [ -d "$DEST/data" ] && cp -a "$DEST/data" "$STASH/data"
  [ -d "$DEST/apps" ] && cp -a "$DEST/apps" "$STASH/apps"
  [ -f "$DEST/state.json" ] && cp -a "$DEST/state.json" "$STASH/state.json"
  rm -rf "$DEST"
  mkdir -p "$(dirname "$DEST")"
  cp -a "$SRC_DIR" "$DEST"
  [ -d "$STASH/data" ] && rm -rf "$DEST/data" && cp -a "$STASH/data" "$DEST/data"
  [ -d "$STASH/apps" ] && rm -rf "$DEST/apps" && cp -a "$STASH/apps" "$DEST/apps"
  [ -f "$STASH/state.json" ] && cp -a "$STASH/state.json" "$DEST/state.json"
  rm -rf "$STASH"
  echo "    (previous data/, apps/ and state.json preserved)"
else
  mkdir -p "$(dirname "$DEST")"
  cp -a "$SRC_DIR" "$DEST"
fi
chmod +x "$DEST/start.sh" "$DEST"/recipes/*.sh 2>/dev/null || true

echo "==> Installing packages inside Debian (Node, Python, tools)..."
proot-distro login debian -- bash -c \
  'apt-get update && apt-get install -y nodejs npm curl wget unzip python3 python3-venv git ca-certificates procps'

cat <<'EOF'

============================================================
 N.O.M.A.D. 2 Go is ready.
============================================================

 Start the dashboard (run this in Termux):

   proot-distro login debian -- bash /root/pocket-nomad/start.sh

 Then open this in your phone browser:

   http://127.0.0.1:8080

 Install Kiwix / Ollama / flatnotes / CyberChef from the
 dashboard cards. First installs download a lot — use Wi-Fi.

 IMPORTANT: do the Android survival tweaks in README.md
 (battery-optimization whitelist + phantom process killer),
 or Android will kill your services in the background.
============================================================
EOF
