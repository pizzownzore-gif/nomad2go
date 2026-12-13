# Pocket NOMAD

Offline services, in your pocket. A phone-sized companion to
[Project N.O.M.A.D.](https://github.com/Crosstalk-Solutions/project-nomad):
Wikipedia, local AI chat, offline maps, drug reference, notes and more,
running entirely on your Android phone — no cloud, no account.

Unofficial community project, not affiliated with Crosstalk Solutions.

## Install

1. Install [Termux](https://f-droid.org/packages/com.termux/) from F-Droid
   (not the Play Store version — it's outdated).
2. Open Termux and paste:

   ```
   curl -fsSL https://raw.githubusercontent.com/pizzownzore-gif/pocket-nomad/main/install.sh | bash
   ```

3. When the installer asks, accept the Pocket NOMAD app install.
4. Open the **Pocket NOMAD** app and install the services you want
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
