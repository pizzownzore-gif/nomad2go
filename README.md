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
