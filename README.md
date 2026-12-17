# Pocket NOMAD

Offline services, in your pocket. A phone-sized companion to
[Project N.O.M.A.D.](https://github.com/Crosstalk-Solutions/project-nomad):
Wikipedia, local AI chat, offline maps, drug reference, notes and more,
running entirely on your Android phone — no cloud, no account.

Unofficial community project, not affiliated with Crosstalk Solutions.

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
   curl -fsSL https://raw.githubusercontent.com/pizzownzore-gif/pocket-nomad/main/install.sh | bash
   ```

4. When the installer asks, accept the Pocket NOMAD app install.
5. Open the **Pocket NOMAD** app and install the services you want
   from their cards (Wikipedia, Ollama AI, maps, …).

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
Pocket NOMAD app, so if you have a pre-2.5.2 version installed,
**uninstall the old app once, then install 2.5.2**. Your backend
and data in Termux are untouched — only the app window is replaced.
Future updates will install over the top normally.

To verify your download is genuine, the app's signing certificate
SHA-256 fingerprint is:

```
f584b6ab2eab0c67862b524e9a73cf7415e97ced0fef0ed40be0199fd45c595e
```
