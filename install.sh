#!/data/data/com.termux/files/usr/bin/bash
# N.O.M.A.D. 2 Go installer — run inside Termux:
#   curl -fsSL https://raw.githubusercontent.com/pizzownzore-gif/nomad2go/main/install.sh | bash
#
# Installs a Debian environment (proot-distro) with the N.O.M.A.D. 2 Go
# dashboard backend, sets it to auto-start with Termux, and offers to
# install the N.O.M.A.D. 2 Go front-end app.
set -e

REPO="https://raw.githubusercontent.com/pizzownzore-gif/nomad2go/main"
APK="nomad2go-dashboard-2.5.4.apk"

echo "==============================================="
echo "  N.O.M.A.D. 2 Go installer"
echo "  Offline services, in your pocket"
echo "==============================================="
echo


# Run a long, quiet command with a live progress readout: spinner,
# elapsed time, and the latest line of output, so the install never
# looks frozen. Full output goes to a log; on failure the tail of
# the log is shown. Usage: run_with_progress "label" command...
run_with_progress() {
  local label="$1"; shift
  local log="${TMPDIR:-/tmp}/nomad2go-install.log"
  : > "$log"
  "$@" >>"$log" 2>&1 &
  local pid=$!
  local start=$SECONDS
  local frames='|/-\'
  local i=0
  while kill -0 "$pid" 2>/dev/null; do
    local elapsed=$((SECONDS - start))
    local last
    last=$(tail -n 1 "$log" 2>/dev/null | tr -d '\r' | cut -c1-52)
    printf '\r      %s %s (%dm %02ds) %-52s' \
      "${frames:i++%4:1}" "$label" $((elapsed / 60)) $((elapsed % 60)) "$last"
    sleep 1
  done
  wait "$pid"
  local rc=$?
  local elapsed=$((SECONDS - start))
  if [ "$rc" -eq 0 ]; then
    printf '\r      ✓ %s done (%dm %02ds)%-40s\n' "$label" $((elapsed / 60)) $((elapsed % 60)) ""
  else
    printf '\r      ✗ %s failed (exit %s) — last output:%-20s\n' "$label" "$rc" ""
    tail -n 15 "$log" | sed 's/^/        /'
  fi
  return "$rc"
}

echo "[1/6] Updating Termux packages (can take a few minutes)…"
run_with_progress "Refreshing package lists" pkg update -y || true
run_with_progress "Upgrading Termux packages" pkg upgrade -y || true
run_with_progress "Installing tools" pkg install -y proot-distro curl wget termux-api unzip

echo "[2/6] Installing Debian (first time takes a few minutes)…"
if [ -d "$PREFIX/var/lib/proot-distro/containers/debian/rootfs" ] || \
   [ -d "$PREFIX/var/lib/proot-distro/installed-rootfs/debian" ]; then
  echo "      Debian already installed, keeping it."
else
  proot-distro install debian
fi

echo "[3/6] Downloading N.O.M.A.D. 2 Go backend…"
cd ~
curl -fSL --progress-bar -o pocket-nomad-repo.zip \
  https://github.com/pizzownzore-gif/nomad2go/archive/refs/heads/main.zip
rm -rf ~/pocket-nomad-main ~/nomad2go-main ~/pocket-nomad
unzip -q pocket-nomad-repo.zip
# Repo was renamed pocket-nomad -> nomad2go; the zip's top folder
# follows the repo name, so accept either.
if [ -d ~/nomad2go-main/backend ]; then
  mv ~/nomad2go-main/backend ~/pocket-nomad
elif [ -d ~/pocket-nomad-main/backend ]; then
  mv ~/pocket-nomad-main/backend ~/pocket-nomad
else
  echo "ERROR: backend folder not found in downloaded zip." >&2
  exit 1
fi
rm -rf ~/pocket-nomad-main ~/nomad2go-main pocket-nomad-repo.zip

echo "[4/6] Setting up Debian + dashboard…"
cd ~/pocket-nomad
bash bootstrap-termux.sh

echo "[5/6] Auto-start + wake lock…"
# Start the backend whenever Termux opens (once per boot session is
# handled by start.sh killing any previous dashboard).
if ! grep -q "pocket-nomad" ~/.bashrc 2>/dev/null; then
  cat >> ~/.bashrc <<'EOF'

# N.O.M.A.D. 2 Go: keep backend alive
termux-wake-lock 2>/dev/null
if ! curl -s -o /dev/null --max-time 2 http://127.0.0.1:8080/; then
  (proot-distro login debian -- bash /root/pocket-nomad/start.sh >/dev/null 2>&1 &)
fi
EOF
fi
termux-wake-lock 2>/dev/null || true

echo "[6/6] Starting backend…"
(proot-distro login debian -- bash /root/pocket-nomad/start.sh >/dev/null 2>&1 &)
for i in $(seq 1 30); do
  if curl -s -o /dev/null --max-time 2 http://127.0.0.1:8080/; then
    echo "      Backend is up: http://127.0.0.1:8080/"
    break
  fi
  sleep 2
done

echo
echo "N.O.M.A.D. 2 Go backend installed."
echo "Dashboard: http://127.0.0.1:8080/ (or open the N.O.M.A.D. 2 Go app)"
echo
echo "NOTE for existing users: the app's signing key changed in 2.5.2."
echo "If you already have the N.O.M.A.D. 2 Go app from before 2.5.2,"
echo "uninstall the old app first, then install this one. Your"
echo "backend and data in Termux are untouched."
echo
printf "Install the N.O.M.A.D. 2 Go app now? [y/N] "
read -r answer </dev/tty || answer=""
case "$answer" in
  y|Y|yes|YES)
    echo "Downloading app…"
    # Android's installer can't read APKs from Termux's private folder
    # (parse error), so put it in shared Downloads and open it there.
    if [ ! -d ~/storage/downloads ]; then
      echo "Android will ask for storage permission — tap Allow."
      termux-setup-storage
      sleep 3
    fi
    (curl -fsSL "$REPO/$APK.b64" || wget -qO- "$REPO/$APK.b64") | base64 -d > ~/storage/downloads/"$APK"
    echo
    echo "Almost done — one tap left:"
    echo "  In the Downloads screen that opens, tap"
    echo "  $APK, then tap Install."
    echo
    sleep 2
    am start -a android.intent.action.VIEW_DOWNLOADS >/dev/null 2>&1 || \
      echo "Open your Downloads folder and tap $APK to install."
    ;;
  *)
    echo "Skipped. You can install it later from:"
    echo "  $REPO/$APK"
    ;;
esac
echo
echo "Tip: set Termux battery usage to Unrestricted, and lock Termux"
echo "in your recent-apps screen, so Android doesn't freeze the backend."
