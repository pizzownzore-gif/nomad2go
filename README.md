<p align="center">
  <img src="nomad2go-banner-mock.png" alt="N.O.M.A.D. 2 Go — offline services, in your pocket">
</p>

<h1 align="center">N.O.M.A.D. 2 Go</h1>

Offline services, in your pocket. A phone-sized companion to
[Project N.O.M.A.D.](https://github.com/Crosstalk-Solutions/project-nomad):
Wikipedia, local AI chat, offline maps, drug reference, notes and more,
running entirely on your Android phone — no cloud, no account.

Unofficial community project, not affiliated with Crosstalk Solutions.

**N.O.M.A.D. 2 Go is a work in progress.** It already works — it's in
daily use on the developer's phone, install has been tested on a
second phone, and the services have been checked install-to-use
(Wikipedia tiers and survival packs, Ollama models, offline maps,
drug reference, Homebox, Kolibri, notes, and tools). But it's
young, built in the open, and still being polished, so expect
rough edges and things changing between versions. Bug reports,
ideas, and "this worked / this didn't on my phone" feedback are
very welcome — that's how it gets better. Where it's headed is at
the bottom, under Phase 2 goals.

## Screenshots

The dashboard in its two themes — Dark and Pip-Boy (tap the theme
button top-right to switch):

<p align="center">
  <img src="Screenshot_20261218_091839.jpg" alt="N.O.M.A.D. 2 Go dashboard, Dark theme" width="45%">
  <img src="Screenshot_20261218_091844.jpg" alt="N.O.M.A.D. 2 Go dashboard, Pip-Boy theme" width="45%">
</p>

## Requirements

- An Android phone running **Android 8.0 or newer**, 64-bit (arm64)
 — most services download arm64 builds
- **Termux**, installed from
  [F-Droid](https://f-droid.org/packages/com.termux/) or from the
  [Termux GitHub releases](https://github.com/termux/termux-app/releases)
- **The Play Store version of Termux will not work.** It is outdated
  and abandoned — do not use it. If you already have the Play Store
  version installed, uninstall it first, then install Termux from
  F-Droid or GitHub above (the two builds can't be installed over
  each other).

## Install

1. Install Termux (see Requirements above).
2. Open Termux. **Fresh Termux install, or the install command
   below errors out right away?** Run this first, then continue:

   ```
   pkg update -y && pkg upgrade -y
   ```

   A half-updated Termux can leave `curl` itself broken, which
   stops the install command before it starts. Upgrading first
   fixes that.
3. Paste the install command:

   ```
   curl -fsSL https://raw.githubusercontent.com/pizzownzore-gif/nomad2go/main/install.sh | bash
   ```

4. When the installer asks, accept the N.O.M.A.D. 2 Go app install.
5. Open the **N.O.M.A.D. 2 Go** app. **Survival Guides** and **Local Chat** are preloaded
   and ready immediately; install the other services you want from
   their cards (Wikipedia, Ollama AI, maps, …).

First install downloads a Debian environment and takes a few minutes
on Wi-Fi. After that everything runs offline.

## Keep it alive

Android likes to freeze background apps. For a backend that stays up:

- Set Termux battery usage to **Unrestricted**
- Lock Termux in your recent-apps screen
- In Developer options, enable **Disable child process restrictions**

## How it works

The backend is a small Node dashboard inside a proot Debian in Termux,
managing each service as a plain process (no Docker — Android can't).
The app is just a window onto that dashboard at `127.0.0.1:8080`.

## Updating from before 2.5.2

The app's signing key changed in **2.5.2** (it's now signed with a
proper release key). Android won't install 2.5.2 over an older
N.O.M.A.D. 2 Go app, so if you have a pre-2.5.2 version installed,
**uninstall the old app once, then install the current version**. Your backend
and data in Termux are untouched — only the app window is replaced.
Future updates will install over the top normally.

To verify your download is genuine, the app's signing certificate
SHA-256 fingerprint is:

```
f584b6ab2eab0c67862b524e9a73cf7415e97ced0fef0ed40be0199fd45c595e
```

## Sharing with other devices (optional)

By default N.O.M.A.D. 2 Go is local-only: the dashboard and services
listen on `127.0.0.1` and nothing is reachable from your network.

If you want other devices to use it — family on your phone hotspot,
for example — stop the backend, then tap **🌐 Start in shared mode**
on the app's start screen. The dashboard banner shows the address
other devices should open, like `http://192.168.1.50:8080/`.

- Shared mode is per-start, never sticky. A normal start is private
  again.
- Each service card has a **🌐 Shared / 🔒 Private** toggle.
  Notes (flatnotes) start Private even in shared mode, because
  flatnotes has no password — turning its sharing on asks first.
- **Local Chat** is a LAN-only chat room hosted on the phone: in
  shared mode anyone on the network can open it from the dashboard
  — fully offline. An account is required (no guests): create one
  (username + password, stored hashed on the host phone) and you're
  the same person with the same private chats on every device.
  Tap a person's name for a private chat that only the two of you
  see. The **first account created is the admin** — the host owner
  should register first — and gets a Manage panel to remove
  accounts, reset forgotten passwords, clear history, or factory
  reset the whole chat (all accounts + history wiped, next account
  created becomes admin). Lost the admin password? Inside Debian
  on the host phone, create an empty `~/pocket-nomad/data/chat/RESET_CHAT`
  file and restart chat — or stop chat, delete the contents of
  `~/pocket-nomad/data/chat/`, and start it again.
  Forgot a password? There's no email reset offline — the host
  owner can reset accounts in the chat data folder.
- **Offline Maps** does **offline turn-by-turn routing** (Valhalla):
  tap 🧭 Routing and pick your state once: its map downloads from
  Geofabrik and the routing tiles build on the phone itself
  (Georgia: ~344 MB download on Wi-Fi, a few minutes to build,
  ~585 MB kept; the download is deleted after). All 50 states + DC.
  Then long-press the map or tap Directions on a pin/mesh node for
  driving, walking or cycling directions with no signal. Start and
  end can each be your GPS location, a saved pin, a tap on the map,
  or an address/place search (search uses OpenStreetMap Nominatim
  while online; successful searches are saved on the phone so
  repeats work offline).
- **Offline Maps** can show public **Meshtastic** node pins: tap
  📡 Mesh, then ↻ Refresh nodes while online to cache nodes near
  you (node data: Meshtastic public map); offline, the map shows
  the cached pins with their last-updated time.
- Other devices get a read-only dashboard: they can open and use
  shared services, but install/start/stop controls only work from
  the phone itself.
- Only use shared mode on a network you trust (your own Wi-Fi or
  hotspot). Anyone on that network can open the shared services.

## Phase 2 goals

Where N.O.M.A.D. 2 Go is headed next. None of this is built yet —
it's the list we're working toward, roughly in order:

  while it works.
- **Content catalog** — browse and download ZIM files, AI models,
  and map packs from one place in the dashboard, with download
  progress, instead of per-card flows.
- **Service autostart** — chosen services come back up on their
  own after a reboot or crash, instead of starting each from its
  card.
- **Built-in AI chat** — chat with the local Ollama model right in
  the dashboard. (For now, the Ollama card links a tested external
  client app.)
- **Other countries & languages** — right now maps cover the US and
  the guides/Wikipedia defaults are English/US-flavored. The plan:
  map regions for other countries, Wikipedia and survival content in
  other languages, and region-appropriate defaults (units, emergency
  numbers). Forks for specific countries are welcome under the
  license — an Australian version is already being discussed.
- **Your own Meshtastic node** — Offline Maps already shows public
  Meshtastic node pins (refresh while online, cached for offline).
  Next: plug your own LoRa radio into the phone (USB/Bluetooth) to
  see the mesh around you with no internet at all, and send/receive
  mesh messages from the dashboard.
- **Ask your library** — let the local AI search your offline
  content (Wikipedia, survival guides, your own documents) and
  answer from it with citations, the way Project N.O.M.A.D. does
  on a server — done the light way, with plain full-text search
  instead of a vector database.

## License

The code is Apache 2.0 (`LICENSE`). The **N.O.M.A.D. 2 Go name, logo,
banner and app icon are reserved** and not covered by that license;
if you ship a fork, please give it its own name and icon. See
`NOTICE`.
