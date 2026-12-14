"""Der neue Epic Launcher (ab Dez. 2026, Version 0.x) - wo er seine Installationen fuehrt. Liest NUR.

Er ersetzt den alten und raeumt dessen Ordner weg (LauncherInstalled.dat, *.item, GameUserSettings.ini).
Seine Daten: %LOCALAPPDATA%\\com.epicgames.eglv2 (Registry HKCU\\Software\\Epic Games\\EpicGamesLauncher, AppDataPath)
  installations.jsonl  - Protokoll: Kopfzeile, dann je Aenderung eine Zeile; die letzte je Kennung gilt,
                         eine Zeile ohne Ordner heisst "entfernt"
  fab.jsonl            - Fab-Bibliothek mit den Orten heruntergeladener Assets
  ue/project-state.json- bekannte Unreal-Projekte
Die Kennung (installationId) ist dieselbe wie beim alten Launcher, und die Dateiliste liegt weiter unter
<Installation>\\.egstore\\<Kennung>.manifest. Deshalb koennen die Eintraege hier in die Form der alten
.item-Dateien gebracht werden - der Rest des Launchers muss den Unterschied nicht kennen.

Nie in diese Dateien schreiben: das Format ist nicht dokumentiert und der Launcher haelt sie offen.
Der Ordner "auth" (Anmeldung) wird nie angefasst.
"""
import calendar
import json
import os
import re
import time

try:  # im Paket und als Skript (egl_bridge)
    from . import plat
except ImportError:
    import plat

try:
    import winreg
except ImportError:
    winreg = None

MAX_BYTES = 64 * 1024 * 1024  # die Liste ist winzig (12 KB bei 15 Eintraegen) - alles andere ist kaputt
RE_ID = re.compile(r"[0-9A-Za-z_-]{8,64}")


def data_dir():
    """Datenordner des neuen Epic Launchers oder None."""
    if not plat.WINDOWS:
        return None
    default = os.path.join(os.environ.get("LOCALAPPDATA", ""), "com.epicgames.eglv2")
    if os.path.isdir(default):
        return default
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Epic Games\EpicGamesLauncher") as k:
            path = str(winreg.QueryValueEx(k, "AppDataPath")[0])
    except (OSError, AttributeError):
        return None
    return path if os.path.isabs(path) and os.path.isdir(path) else None


def _lines(name, root=None):
    """Zeilen eines Protokolls als Dicts. Eine halb geschriebene oder kaputte Zeile wird uebergangen;
    fehlt die Datei gerade (sie wird beim Aufraeumen ersetzt), gilt die vorige Fassung."""
    root = root or data_dir()
    if not root:
        return []
    for path in (os.path.join(root, name), os.path.join(root, name + ".prev")):
        try:
            if os.path.getsize(path) > MAX_BYTES:
                return []
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        out = []
        for line in text.splitlines():
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict):
                out.append(data)
        return out
    return []


def _when(text):
    try:
        return calendar.timegm(time.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return 0


def _text(value):
    return value if isinstance(value, str) else ""


def _tags(value):
    return [t for t in value if isinstance(t, str)] if isinstance(value, list) else []


def items(root=None):
    """{appName: Eintrag in der Form der alten .item-Dateien} - nur was wirklich installiert ist.

    Zusaetzlich: "_changed" (Zeit des Eintrags) und "_installed" (Zeit der Dateiliste = wann Epic diese
    Version installiert hat; der Eintrag selbst wird auch ohne neue Version neu geschrieben).
    """
    current = {}
    for row in _lines("installations.jsonl", root):
        key = row.get("installationId")
        if isinstance(key, str) and RE_ID.fullmatch(key):
            current.pop(key, None)  # ans Ende: spaetere Aenderung zaehlt als neuer
            if _text(row.get("dir")) and _text(row.get("artifactId")):
                current[key] = row
    found = {}
    for key, row in current.items():
        path, app, version = row["dir"], row["artifactId"], _text(row.get("version"))
        manifest = os.path.join(path, ".egstore", f"{key}.manifest")
        # ohne Version oder Dateiliste ist es nur ein angefangener Download (der Ordner kann leer sein)
        if not version or not os.path.isabs(path) or not os.path.isfile(manifest):
            continue
        parent = current.get(row.get("parentInstallationId")) or {}
        pending = _text(row.get("pendingVersion"))
        found[app] = {
            "AppName": app, "AppVersionString": version, "InstallLocation": os.path.normpath(path),
            "InstallationGuid": key, "CatalogItemId": _text(row.get("itemId")),
            "CatalogNamespace": _text(row.get("namespace")), "InstallTags": _tags(row.get("tags")),
            "LaunchExecutable": _text(row.get("launchExecutable")), "LaunchCommand": _text(row.get("launchCommand")),
            "MainGameAppName": _text(parent.get("artifactId")) or app,
            # angefangenes Update: die Dateien koennen gemischt sein -> vor dem naechsten Auftrag pruefen.
            # "complete": false allein sagt das nicht (steht auch bei heilen, frisch uebernommenen Eintraegen).
            "bNeedsValidation": bool(not row.get("complete", True) and pending and pending != version),
            "_changed": _when(row.get("writtenAt")), "_installed": os.path.getmtime(manifest),
        }
    return found


def find(app_name, root=None):
    return items(root).get(app_name)


def folders(root=None):
    """Alle Ordner, die der neue Epic Launcher irgendwie fuehrt - auch angefangene. Fuer Schutzpruefungen."""
    return {os.path.normcase(os.path.abspath(r["dir"])) for r in _lines("installations.jsonl", root) if _text(r.get("dir"))}


def vault_dirs(root=None):
    """Ordner "VaultCache", in denen der neue Epic Launcher Fab-Downloads fuehrt. Nur Ordner mit genau
    diesem Namen: in Epics Vault darf der Nutzer Assets loeschen, ein fremder Ordner darf nie hineinrutschen."""
    dirs = []
    for row in _lines("fab.jsonl", root):
        downloads = row.get("downloads")
        for d in downloads if isinstance(downloads, list) else []:
            path = _text(d.get("path")) if isinstance(d, dict) else ""
            if not path or not os.path.isabs(path):
                continue
            parent = os.path.dirname(os.path.normpath(path))
            if os.path.basename(parent).lower() == "vaultcache" and parent not in dirs and os.path.isdir(parent):
                dirs.append(parent)
    return dirs


def project_dirs(root=None):
    """Projektordner, die der neue Epic Launcher kennt."""
    root = root or data_dir()
    try:
        with open(os.path.join(root or "", "ue", "project-state.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return [os.path.normpath(p["projectDir"]) for p in data if isinstance(p, dict) and _text(p.get("projectDir"))] \
        if isinstance(data, list) else []
