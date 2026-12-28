# Siccora Launcher

A lightweight replacement for the Epic Games Launcher, built for working with
Unreal Engine, DevKits and Fab. For Windows and Linux.

Developed and maintained by Mike Rieckhoff ([@sicco0803](https://github.com/sicco0803)).

## Features

- **Home:** slim update bar with direct links (engines, DevKits, locally stored
  Fab assets; checked at every start), the current free Fab assets, the 3 most
  recently launched editors/DevKits (also counts projects opened outside the
  launcher) and the 3 most recent projects
- **Launch** engines and DevKits with the same parameters as the Epic Games
  Launcher (e.g. a DevKit's project and flags)
- **Library:** games, Unreal Engine versions, DevKits and tools (every DevKit
  available through Epic). Install, update (with preview), verify, remove;
  pause, resume and cancel downloads. New engines, DevKits and games show up
  by themselves; Unreal Engine previews are marked "Preview"
- **Add existing installs:** games, engines and DevKits from your Epic library
  that are already on your PC (e.g. installed with Heroic) can be added without
  a new download. The folder is checked against Epic's file list first; only
  missing or outdated files are downloaded
- **Options:** add and remove optional components (e.g. DLC maps, high-res
  textures, templates), just like in the Epic Games Launcher
- **UE projects:** all your Unreal projects in one place (recently opened,
  Unreal/Epic project folders, projects of installed DevKits, added manually),
  open them with the matching engine or DevKit, add Fab assets directly,
  delete plain UE projects (to the Recycle Bin, after typing the project name;
  never DevKit/ModKit projects, engines, games, drives or folders that contain
  other projects; refused while the project is open)
- **Stored locally:** see what Fab downloads occupy in Epic's vault cache and
  delete them to free disk space (only there, never in engines or projects)
- **Activity view:** live progress while verifying (files checked, read
  speed, problems found) and downloading (written, write/read speed),
  plus the raw log per job
- **Fab library:** filter by type and category, sort by name, category,
  seller or newest UE version; pick the exact engine version when installing,
  with a version check against the target (DevKits included) and an override
  that warns first; add assets to projects, plugins to engines, or create
  complete projects; reuses Epic's vault cache if an asset is already there
- **Store:** Fab and the Epic Games Store on the right side of the window;
  you stay signed in
- **Tools:**
  - **Clean up storage:** finds logs, crash reports, caches and local cooks in
    your projects and DevKits that Unreal creates again when needed, with live
    progress. You choose what gets deleted; files from Epic are never touched
  - **Crashes:** reads the crash reports of your projects and DevKits, groups
    identical errors and explains them in simple words: what was open, which
    plugin or engine area was involved, the affected asset, the last log
    warnings and concrete steps to fix it
  - **Ask AI:** send a crash to Claude, ChatGPT, Gemini or Grok with one click.
    You see and can edit the text first; personal paths, names and IDs are
    removed
- **Sign-in** through Epic's own login window, also with Steam and other
  providers
- **Launcher updates** from GitHub releases, with patch notes shown before
  updating; only updates signed by Siccora Studio with a matching checksum are installed
- **Designs:** Siccora Ember (default), Siccora Classic, Modern, ModernGrey,
  Lumen, Cinematic, Light and Sand. More designs can be installed from the
  catalog (Settings → Appearance → Discover) or from a file. Make your own in the
  [design tool](https://launcher.siccora.com/designer/) or by hand, see the
  [design guide](docs/DESIGNS.md)
- **Plugins (experimental, off by default):** Nitrado game servers, Map Doctor
  for ARK maps and mods, Image Resizer and Music, installed from the
  [catalog](https://github.com/sicco0803/siccora-plugins). Every plugin runs
  isolated and may only do what you allow when installing it. Write your own
  with the [plugin guide](docs/PLUGINS.md) and the folder `plugin-template`
- **Epic's new launcher:** installations made with it are recognised; after an
  update both launchers show the same version
- English, German, French, Spanish, Italian, Polish, Portuguese, Dutch, plus Chinese, Japanese and Korean (beta); settings,
  download speed limit
- ~200 MB RAM, 0 % CPU when idle

An installed Epic Games Launcher is **not** required.

## Install

Download `SiccoraLauncher-<version>-Setup.exe` and run it. It installs for the
current user to `%LOCALAPPDATA%\Programs\Siccora Launcher`, without admin
rights. Alternatively unpack `SiccoraLauncher-<version>-portable.zip` and start
`SiccoraLauncher.exe`.

Requirements: Windows 10 (version 1809 or newer) or Windows 11. The installer
checks everything else: if Microsoft Edge WebView2 is missing, it installs it
with Microsoft's official installer.

Releases are code-signed (publisher: Open Source Developer Mike Rieckhoff).
Windows SmartScreen may still warn while a new release builds up reputation
("More info" → "Run anyway").

### Linux

Download `SiccoraLauncher-<version>-x86_64.AppImage`, make it executable and
start it (tested on Ubuntu, Linux Mint and CachyOS). It needs WebKitGTK 4.1, which
most desktops already have (Ubuntu/Mint: `sudo apt install gir1.2-webkit2-4.1`).
If it is missing, the launcher shows the command for your distribution.

- **Unreal Engine for Linux:** Epic offers it only on its Linux download page.
  The launcher opens that page signed in, then downloads, sets up and cleans up
  automatically; engines can be launched, moved and uninstalled
- **Fab library, store and UE projects** work just like on Windows
- **DevKits** can be installed, verified and moved, and their options chosen, just
  like on Windows. Epic ships them only for Windows; starting them through Proton
  or Wine is experimental
- **Games (experimental):** Epic ships games only for Windows; on Linux they run
  through Proton (Steam's Proton or Proton-GE) or Wine, which the launcher finds
  by itself. Each game gets its own prefix. If Steam's EasyAntiCheat and
  BattlEye runtimes are installed (Steam → Library → Tools), they are used too.
  Not every game works
- **Updates** are only installed with a valid Ed25519 signature (`.sig` next to
  the AppImage in the release)

Data is stored in `~/.local/share/SiccoraLauncher` (or `$XDG_DATA_HOME`).

macOS is not planned for now.

## Development

Siccora Launcher is designed, directed and tested by me. Much of the code was
written with AI assistance. Every feature was tested on real installations,
including fresh Windows VMs, engine and DevKit installs, updates and Fab
downloads.

## Running from source

`Start.bat` runs the launcher from source using the Python environment in
`spike/.venv` (Python 3.12 with `legendary-gl`, `pywebview`, `requests`).
The exact package versions, with checksums, are pinned in
`packaging/requirements.txt`; `build.ps1` refuses to build if the environment
differs from it.

```
app/
  main.py              window + interface to the UI (Api)
  entry.py             entry point of the packaged exe
  backend/
    epic.py            sign-in, library, Fab library, cache
    downloads.py       queue (two lanes), pause/resume/cancel
    lgd_run.py         Legendary wrapper with safety guards (see below)
    egl_bridge.py      sync with the Epic Games Launcher, set/remove components
    preview.py         update preview (read-only)
    components.py      component analysis + saved state
    fab_install.py     Fab assets into projects/engines
    vault.py           Epic's vault cache / kept assets
    storepanel.py      store as a second WebView2 in the main window
    cleanup.py         clean up storage (read-only scan, deletes only what you pick)
    crashes.py         crash reports explained, text cleanup for "Ask AI"
    selfupdate.py      launcher updates from GitHub releases
    signcheck.py       code signature check of update files (Windows API)
    linux_engines.py   Unreal Engine for Linux: download, setup, move, uninstall
    proton.py          Proton/Wine for games on Linux (incl. anti-cheat runtimes)
    plat.py            platform differences (folders, file dialogs, Windows/Linux)
    release_keys.py    trusted keys for signed launcher updates (ed25519.py)
    tray.py            icon in the notification area
    autostart.py       start with Windows
    settings.py        settings
    egl_v2.py          reads installations of Epic's new launcher
    engine_plugin.py   Unreal Engine's Fab plugin
    themes.py          designs; design_catalog.py: designs from the catalog
    plugins.py         plugins: install, permissions, storage
    plugin_server.py   serves plugins on their own local address, isolated
    plugin_catalog.py  signed plugin and design catalog
    plugin_*.py        content check, files, native parts, keys, blocklist
    proton_ge.py       Proton-GE download (Linux)
    i18n.py            translations (backend)
  ui/                  user interface (HTML/CSS/JS, i18n.js), designs in themes/
  plugin_sdk/          interface plugins use to talk to the launcher
  dev_server.py        browser preview (development only, localhost only)
packaging/             PyInstaller specs, Inno Setup script, build scripts (Windows, Linux)
docs/                  guides for designs and plugins
plugin-template/       starting point for your own plugin
plugin-blocklist.json  plugins and designs the launcher must not run (read by every launcher)
spike/                 feasibility test + Python environment
```

Data is stored in `%LOCALAPPDATA%\SiccoraLauncher` (cache, settings, browser
profile); Legendary's data in `%USERPROFILE%\.config\legendary`.

## Safety guards (do not remove)

Legendary on its own deletes files of "deselected" components. For
installations taken over from the Epic Games Launcher it does not know the
selection, which once deleted the templates/source code of an engine during
testing. Therefore:

- `lgd_run.py` disables `uninstall_tag` and drops silent delete tasks
  (`DELETE_FILE|SILENT`), unless `SICCORA_ALLOW_TAG_DELETE=1`
- `egl_bridge.py` detects installed components from the files on disk
- Removing components is done by the launcher itself, and only for files of
  just-deselected components that no selected component also uses
- Cancelling only deletes unfinished new installations below the install
  folder, never anything installed; Epic's vault cache only changes when you
  delete a download there yourself under "Stored locally"

## Building the package and installer

```
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

Creates in `dist\`:

- `SiccoraLauncher\SiccoraLauncher.exe`: standalone package (no Python needed)
- `SiccoraLauncher-<version>-portable.zip`: unpack and run
- `SiccoraLauncher-<version>-Setup.exe`: installer (requires Inno Setup 6)

Downloads and file checks are done by Legendary.

The Linux AppImage is built by `packaging/build-linux.sh` (on Linux / in CI).
Both the setup and the AppImage are then signed with `packaging/sign_release.py`;
the launcher only installs updates that come with a valid `.sig` file.

New version: raise `APP_VERSION` in `app/main.py` and run `build.ps1`. The new
setup installs over the old one (fixed `AppId` in `packaging/installer.iss`,
never change it). Sign-in, settings and library are kept; uninstalling removes
only the program, never installed games, engines or DevKits.

## License

Copyright (C) 2026 Mike Rieckhoff

Siccora Launcher is licensed under the [GNU General Public License v3.0](LICENSE).

It uses Epic's unofficial interfaces through
[Legendary](https://github.com/derrod/legendary) (GPL-3.0). Not affiliated with
or endorsed by Epic Games. Unreal Engine, Fab and Epic Games Store are
trademarks of Epic Games, Inc.

The bundled Inter font is licensed under the SIL Open Font License 1.1
(`app/ui/fonts/Inter-OFL.txt`).
