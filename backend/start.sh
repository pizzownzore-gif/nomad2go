#!/usr/bin/env bash
# Start the N.O.M.A.D. 2 Go dashboard. Run inside proot Debian:
#   proot-distro login debian -- bash /root/pocket-nomad/start.sh
# Safe to re-run: stops any dashboard already running first, so updating
# is just "run start.sh again".
cd "$(dirname "$0")"
if pkill -f "node server.js" 2>/dev/null; then
  echo "Stopped the dashboard that was already running."
  sleep 1
fi
if [ "$1" = "shared" ]; then export NOMAD_SHARED=1; echo "Shared mode: dashboard + shared services visible on the network."; fi
exec node server.js
