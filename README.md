# Pulse-HWM

A glorified hardware monitor: a small native Windows desktop app with high
hopes. It watches your machine (CPU, RAM, disks, network, GPU, temps,
battery, top processes), tracks the health of websites you care about
(status, latency, uptime, SSL expiry), drives your RGB lighting without any
vendor apps, and makes a noise when anything goes wrong.

![Pulse-HWM dashboard](docs/images/dashboard.png)

Yellow and black pixel-art look by default (shown above in one of the
other palettes), changeable live in the THEMES tab (15 color palettes, 15
font sets, adjustable font size, all persisted).

## Features

- **Hardware** (1 s polling): CPU/RAM/disks/network/GPU/temps/battery, plus
  top processes Task-Manager style (every instance of an app nests under
  it with combined RAM/CPU; click a header to sort).
- **RGB lighting, no vendor bloat**: one app for the motherboard, RAM,
  mouse, keyboard and headset through a bundled headless
  [OpenRGB](https://openrgb.org). Per-device effects (static, breathe,
  rainbow, spectrum, wave, or your own JSON effects), a REACTIVE mode that
  maps CPU/GPU temperature to color and flashes on alerts, and an OVERRIDE
  mode that holds one look everywhere. Verified on MSI Mystic Light,
  Corsair Vengeance RGB, Razer Kraken V3 X, Logitech G203 and AULA F75.
  See [docs/RGB.md](docs/RGB.md).
- **Websites** (configurable checks): up/down + status, latency history,
  uptime %, SSL expiry warnings, keyword rules.
- **Alerts**: tray + desktop toasts, 8-bit sound, Discord/Slack webhooks.
- **History**: charts + event log, SQLite-backed retention.
- **Accounts** (optional): email/password, Google or GitHub sign-in that
  syncs your sites and portable settings. The app is 100% functional
  offline; refresh tokens live in Windows Credential Manager, never files.
  See [docs/ACCOUNTS.md](docs/ACCOUNTS.md).
- **Secure in-app updates**: every installer is checked against an Ed25519
  signed manifest and its SHA-256 digest before it runs, with
  anti-downgrade built in. See [docs/UPDATES.md](docs/UPDATES.md).

## Light on your PC

Measured on the author's desktop (Core i7-12700F, 6 RGB devices, an RGB
effect running at 30 FPS):

| | |
|---|---|
| Window on screen | ~1.6 s after launch |
| Idle CPU | ~0.5 % average (whole machine) |
| Memory | ~270 MB (+30 MB for the OpenRGB helper) |
| Install size | 171 MB |

Heavy work (process scans, RGB device I/O, website checks, sensor reads)
runs on background threads, and the full process scan pauses whenever the
PROCESSES tab is hidden.

## Install

Grab **`PulseHWM-Setup-<version>.exe`** from the
[latest release](https://github.com/AymanKhaled20/Pulse-HWM/releases/latest).

1. Windows SmartScreen may say "unknown publisher". Click **More info → Run
   anyway** (the release isn't code-signed yet; every release ships a
   verifiable `SHA256SUMS` and build provenance).
2. Follow the wizard (per-user install, no admin rights needed).
3. Launch **PulseHWM**. It docks to the system tray; closing the window
   minimizes it there. Quit from the tray menu.
4. For CPU/motherboard temperatures, use **Settings → RESTART AS ADMIN**
   (Windows only exposes those sensors to elevated apps).

Requirements: Windows 10 / 11 (64-bit). Everything is bundled; no Python
needed.

## Getting started (from source)

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env   # add webhook URLs if you use them
pre-commit install
python -m pulse_hwm
```

Run tests with `pytest`. Build the exe with
`.venv\Scripts\pyinstaller.exe pulse_hwm.spec --noconfirm`. Releases are
built by CI when a `vX.Y.Z` tag is pushed (installer only).

## Configuration

Secrets live only in `.env` (gitignored, never committed):
`DISCORD_WEBHOOK_URL`, `SLACK_WEBHOOK_URL`, `ALERT_SOUND_ENABLED`.
Everything else (intervals, retention, sites, theme, RGB) is configured in
the app and persisted in the local SQLite database.

Two secret scanners (`scripts/scan_secrets.py` and
[gitleaks](https://github.com/gitleaks/gitleaks)) run before every commit and
block on detected secrets.

## Stack

Python 3.13 · PySide6 (Qt6) · pyqtgraph · psutil · httpx · SQLite ·
LibreHardwareMonitorLib (MPL-2.0) · OpenRGB (GPL-2.0, run as a separate
process) · PyInstaller + Inno Setup. Licences in
[THIRD_PARTY.md](THIRD_PARTY.md).

## Project structure

```
pulse_hwm/     # app package
  collectors/  # hardware, processes, websites (each on its own thread)
  rgb/         # effects, mode planner, engine, OpenRGB SDK client
  cloud/       # accounts, sync, signed updates
  controllers/ # UI-thread glue between services and widgets
  ui/          # tabs, pixel widgets, themes
workers/       # Cloudflare Worker backend (accounts, sync, update metadata)
scripts/       # release signing, secret scanners
tests/         # pytest suite
installer/     # Inno Setup script
```

## License

MIT. See [LICENSE](LICENSE).
