"""Der neue Epic Launcher (ab Dez. 2026, Version 0.x) - wo er seine Installationen fuehrt.

Er ersetzt den alten und raeumt dessen Ordner weg (LauncherInstalled.dat, *.item, GameUserSettings.ini).
Seine Daten: %LOCALAPPDATA%\\com.epicgames.eglv2 (Registry HKCU\\Software\\Epic Games\\EpicGamesLauncher, AppDataPath),
unter Linux ~/.local/share/com.epicgames.eglv2 (AppImage, gleicher Aufbau; angesehen am 18.12.2026, Version 0.137)
  installations.jsonl  - Protokoll: Kopfzeile, dann je Aenderung eine Zeile; die letzte je Kennung gilt,
                         eine Zeile ohne Ordner heisst "entfernt"
  fab.jsonl            - Fab-Bibliothek mit den Orten heruntergeladener Assets
  ue/project-state.json- bekannte Unreal-Projekte
Die Kennung (installationId) ist dieselbe wie beim alten Launcher, und die Dateiliste liegt weiter unter
<Installation>\\.egstore\\<Kennung>.manifest. Deshalb koennen die Eintraege hier in die Form der alten
.item-Dateien gebracht werden - der Rest des Launchers muss den Unterschied nicht kennen.

Geschrieben wird nur an einer Stelle: report() traegt nach einem Update den neuen Stand ein, genau wie der
Epic Launcher selbst (neue Dateiliste nach .egstore, dann eine Zeile anhaengen; verglichen am 17.12.2026 mit
seinen eigenen Eintraegen, Version 0.137). Ohne das haelt er die alte Dateiliste fuer gueltig und wuerde auf
deren Grundlage aktualisieren - auch von selbst. Das Format ist nicht dokumentiert: Sieht irgendetwas anders
aus als bekannt, wird nichts geschrieben. Der Ordner "auth" (Anmeldung) wird nie angefasst.
"""
import calendar
import json
import os
import re
import shutil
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
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        path = os.path.join(base, "com.epicgames.eglv2")
        return path if os.path.isabs(path) and os.path.isdir(path) else None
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


def unfinished(row):
    """Hat der Epic Launcher in dieser Zeile ein Update angefangen und nicht beendet?
    ("complete": false allein sagt das nicht - steht auch bei heilen, frisch uebernommenen Eintraegen.)"""
    pending = _text(row.get("pendingVersion"))
    return bool(not row.get("complete", True) and pending and pending != _text(row.get("version")))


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
            "bNeedsValidation": unfinished(row),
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


# --- neuen Stand eintragen ---------------------------------------------------------------------
KNOWN = {"installationId", "complete", "dir", "platform", "namespace", "itemId", "artifactId", "version", "tags", "sidecar",
         "launchCommand", "launchExecutable", "writtenAt", "parentInstallationId", "pendingVersion", "pendingTags", "isFab",
         "explicit", "dependencyConfig", "prereqSha1Hash", "lastPrereqSucceededSha1Hash", "componentSelection"}


def _same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def entry(app_name, install_path, root=None):
    """Geltende Zeile dieser Installation, unveraendert - auch wenn der Ordner inzwischen verschoben wurde."""
    current = {}
    for row in _lines("installations.jsonl", root):
        if isinstance(row.get("installationId"), str):
            current[row["installationId"]] = row
    for key, row in current.items():
        path = _text(row.get("dir"))
        if row.get("artifactId") != app_name or not RE_ID.fullmatch(key) or not os.path.isabs(path):
            continue
        moved = not os.path.exists(path) and os.path.isfile(os.path.join(install_path, ".egstore", f"{key}.manifest"))
        if moved or _same(path, install_path):
            return row
    return None


def own_manifest(lgd_dir, app_name, version):
    """Unsere Dateiliste dieser Version, so wie Legendary sie ablegt."""
    return os.path.join(lgd_dir, "manifests", re.sub(r'[<>:"/\\|?*]', "", f"{app_name}_Windows_{version}") + ".manifest")


def needs_report(app_name, version, install_path, tags, manifest, root=None):
    """Fuehrt er diese Installation mit anderem Stand, und ist unserer (Dateiliste manifest) der neuere?"""
    row = entry(app_name, install_path, root)
    if not row or not os.path.isfile(manifest):
        return False
    if unfinished(row) and row.get("version") != version:
        # Epic hat ein Update angefangen und nicht beendet, wir sind fertig: immer melden,
        # egal wann er zuletzt geschrieben hat - sonst bliebe sein halbes Update stehen
        return True
    theirs = os.path.join(install_path, ".egstore", f"{row['installationId']}.manifest")
    if os.path.isfile(theirs) and os.path.getmtime(theirs) > os.path.getmtime(manifest):
        return False
    return row.get("version") != version or not _same(row["dir"], install_path) or bool(tags) and set(_tags(row.get("tags"))) != set(tags) | {""}


def report(app_name, version, install_path, tags, manifest, executable, command, prereq_sha1, backup_dir, running, root=None):
    """Neuen Stand eintragen. running(): laeuft der Epic Launcher? Dann wuerde er die Zeile nicht bemerken.
    manifest: unsere Dateiliste dieser Version. -> None, wenn eingetragen, sonst der Grund."""
    root = root or data_dir()
    path = os.path.join(root, "installations.jsonl")
    row = entry(app_name, install_path, root)
    if not row:
        return "kein Eintrag"
    try:
        with open(path, "rb") as f:
            text = f.read(MAX_BYTES + 1)
        lines = [json.loads(line) for line in text.decode("utf-8").splitlines()]
    except (OSError, ValueError) as e:
        return f"Liste nicht lesbar: {e}"
    if len(text) > MAX_BYTES or not text.endswith(b"\n") or lines[0].get("version") != 1 or "entries" not in lines[0]:
        return "unbekanntes Format der Liste"
    if row not in lines or set(row) - KNOWN or row.get("platform") != "Windows":
        return "unbekannte Angaben im Eintrag"
    # Ein im Epic Launcher angefangenes Update (pendingVersion) wird hier bewusst beendet: unsere Dateien sind
    # geprueft und vollstaendig, also gilt unser Stand. Frueher wurde abgelehnt, wenn Epic auf eine andere
    # Version wollte - dann blieb sein "halbes Update" ewig stehen. Ist Epics Version neuer, bietet er sie
    # danach einfach wieder als Update an.
    new_tags = [""] + sorted({t for t in tags if t}) if tags else _tags(row.get("tags"))
    if "componentSelection" in row and set(new_tags) != set(_tags(row.get("tags"))):
        return "Auswahl der Optionen laesst sich nicht uebertragen"
    new = {k: v for k, v in row.items() if k not in ("pendingVersion", "pendingTags")}
    new.update(complete=True, dir=install_path, version=version, tags=new_tags, launchCommand=command, launchExecutable=executable,
               writtenAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    if "prereqSha1Hash" in row and prereq_sha1:
        new["prereqSha1Hash"] = prereq_sha1

    # Zuerst die Dateiliste: Bricht es danach ab, sieht er nur ein Update ohne geaenderte Dateien
    store = os.path.join(install_path, ".egstore")
    target = os.path.join(store, f"{row['installationId']}.manifest")
    os.makedirs(store, exist_ok=True)
    shutil.copyfile(manifest, target + ".siccora-tmp")
    try:
        if running():
            return "EGL_BUSY"
        os.makedirs(backup_dir, exist_ok=True)
        saved = os.path.join(backup_dir, time.strftime("installations-%Y%m%d-%H%M%S.jsonl"))
        if not os.path.exists(saved):  # zwei Meldungen in derselben Sekunde: der aeltere Stand zaehlt
            shutil.copy2(path, saved)
        os.replace(target + ".siccora-tmp", target)
        with open(path, "ab") as f:  # eine Zeile anhaengen macht er bei jeder Aenderung genauso
            f.write(json.dumps(new, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")
            f.flush()
            os.fsync(f.fileno())
    finally:
        if os.path.exists(target + ".siccora-tmp"):
            os.remove(target + ".siccora-tmp")
    for old in sorted(n for n in os.listdir(backup_dir) if re.fullmatch(r"installations-[\d-]+\.jsonl", n))[:-10]:
        os.remove(os.path.join(backup_dir, old))
    return None
