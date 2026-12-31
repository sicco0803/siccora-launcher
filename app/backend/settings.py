"""App-Einstellungen in %LOCALAPPDATA%\\SiccoraLauncher\\settings.json.

Fehlende Werte kommen aus DEFAULTS; save() prueft jeden Wert, bevor er
gespeichert wird - Unsinniges (z. B. ein nicht vorhandener Ordner) wird abgelehnt.
"""
import configparser
import os
import re

from . import bridge_guard
from .epic import DATA_DIR, legendary_dir, read_json, write_json
from .i18n import LANGUAGES, tr

PATH = os.path.join(DATA_DIR, "settings.json")
WORKER_CHOICES = (8, 16, 24, 32, 48, 64)
MENU_STYLES = ("", "both", "text", "slim")
SPEED_CHOICES = (0, 1, 2, 5, 10, 20, 50, 100)  # MB/s, 0 = keine Begrenzung


def _legendary_workers():
    """Bisheriger Wert aus Legendarys config.ini (dort hatten wir 32 eingetragen)."""
    cfg = configparser.ConfigParser()
    try:
        cfg.read(os.path.join(legendary_dir(), "config.ini"), encoding="utf-8")
        return cfg.getint("Legendary", "max_workers", fallback=16)
    except (configparser.Error, ValueError):
        return 16



DEFAULTS = {
    "language": None,          # None = beim ersten Start die Windows-Sprache
    "showGames": True,
    "installDir": None,
    "vaultDir": os.path.join(DATA_DIR, "vault"),
    "maxWorkers": None,        # None = aus Legendarys config.ini bzw. 16
    "speedLimit": 0,           # MB/s fuer Downloads, 0 = keine Begrenzung
    "useEpicVault": True,      # Fab-Assets aus Epics VaultCache kopieren statt neu laden (nur lesend)
    "keepAssets": False,       # geladene Fab-Assets im Zwischenordner behalten (wie Epics Vault)
    "closeToTray": False,      # X versteckt nur das Fenster, der Launcher laeuft im Infobereich weiter
    "verifyAfter": True,       # Nachkontrolle nach Installation/Update wie beim Epic Launcher
    "fastVerify": True,        # Pruefen mit Siccora Core (core-rs), aus = wie frueher mit Legendary
    "coreDownload": False,     # Herunterladen mit Siccora Core (Test, nur Windows), aus = mit Legendary
    "gameRunner": None,        # nur Linux: Proton/Wine fuer Spiele (Pfad, wie proton.find() ihn liefert)
    "toolRunner": None,        # nur Linux: Proton/Wine fuer DevKits & Tools (leer = wie bei Spielen)
    "engineDir": None,         # nur Linux: Ziel fuer Engines aus dem Launcher-Download (None = Installationsordner bzw. ~/UnrealEngine)
    "theme": "ember",          # Design der Oberflaeche (Standard seit 06.12.2026: Siccora Ember) (Datei ui/themes/<id>.css, siehe themes.py)
    "menuExpanded": False,     # bis 1.3.4: Design "cinematic" immer ausgeklappt; gilt nur noch, solange menuStyle leer ist
    "menuStyle": "",           # "" = wie im Design, "both" = Symbole und Text, "text" = nur Text, "slim" = schmal, klappt beim Darueberfahren auf
    "pluginsEnabled": False,   # Plugin-System (experimentell) - aus: es wird nichts davon geladen
    "pluginDevMode": False,    # ungepackte Plugins aus einem Ordner laden (fuer Plugin-Entwickler)
    # Startseite, rechte Spalte: Reihenfolge und ausgeblendete Widgets ("disk", "plugin:<id>"). Updates bleibt fest oben.
    "homeWidgets": {"order": [], "hidden": []},
    "pluginMenu": {"pinned": [], "hidden": []},  # Menue: vorne angeheftete und herausgenommene Plugins (alle anderen dahinter)
}
RE_PLUGIN = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
RE_WIDGET = re.compile(r"^(disk|plugin:[a-z0-9][a-z0-9-]{1,40})$")


def load():
    saved = read_json(PATH, {})
    if not isinstance(saved, dict):
        saved = {}
    data = {**DEFAULTS, **saved}
    if data["maxWorkers"] is None:
        data["maxWorkers"] = _legendary_workers()
    return data


def get(key):
    return load()[key]


def _write(data):
    write_json(PATH, {k: v for k, v in data.items() if k in DEFAULTS}, indent=1)


def local_dir(path):
    return bool(path) and not path.startswith(("\\\\", "//")) and os.path.isdir(path)


def _is_epic_vault(path):
    """Epic-Launcher-VaultCache erkennen: Unterordner mit 'manifest'-Datei + 'data'-Ordner.

    Unser Zwischenordner wird nach dem Kopieren geleert - dort wuerden wir
    Epics Cache-Eintraege desselben Assets mitloeschen.
    """
    try:
        for entry in os.scandir(path):
            if entry.is_dir() and os.path.isfile(os.path.join(entry.path, "manifest")) \
                    and os.path.isdir(os.path.join(entry.path, "data")):
                return True
    except OSError:
        pass
    return False


def save(changes):
    """Teilweise Aenderungen pruefen und uebernehmen. Gibt die neuen Einstellungen zurueck."""
    data = load()
    for key, value in (changes or {}).items():
        if key == "language":
            if value not in LANGUAGES:
                return {"error": tr("Unbekannte Sprache.")}
        elif key in ("showGames", "useEpicVault", "keepAssets", "closeToTray", "verifyAfter", "fastVerify", "coreDownload", "menuExpanded",
                     "pluginsEnabled", "pluginDevMode"):
            value = bool(value)
            if key in ("pluginsEnabled", "pluginDevMode") and not bridge_guard.plugins_supported():
                value = False  # Linux ohne aktiven Bruecken-Schutz: Plugins bleiben aus (siehe bridge_guard)
        elif key in ("installDir", "vaultDir", "engineDir"):
            if value is None:  # zuruecksetzen auf Standard
                value = DEFAULTS[key]
            elif not local_dir(value):
                return {"error": tr("Ordner existiert nicht oder ist ein Netzwerkpfad.")}
            elif key == "vaultDir" and _is_epic_vault(value):
                return {"error": tr("Das ist der Vault-Cache des Epic Launchers – bitte einen eigenen Ordner wählen.")}
        elif key == "maxWorkers":
            if int(value) not in WORKER_CHOICES:
                return {"error": tr("Ungültige Anzahl Verbindungen.")}
            value = int(value)
        elif key == "speedLimit":
            if int(value) not in SPEED_CHOICES:
                return {"error": tr("Ungültiges Tempolimit.")}
            value = int(value)
        elif key == "menuStyle":
            if value not in MENU_STYLES:
                return {"error": tr("Unbekanntes Design.")}
            data["menuExpanded"] = False  # die alte Einstellung ist damit abgeloest
        elif key == "theme":
            from . import themes
            if value not in themes.ids():  # nur Designs, die als Datei im Programmordner liegen
                return {"error": tr("Unbekanntes Design.")}
        elif key in ("homeWidgets", "pluginMenu"):
            parts, allowed, limit, error = (("order", "hidden"), RE_WIDGET, 60, "Ungültige Widget-Einstellung.") if key == "homeWidgets" \
                else (("pinned", "hidden"), RE_PLUGIN, 500, "Ungültige Menü-Einstellung.")
            if not isinstance(value, dict):
                return {"error": tr(error)}
            clean = {}
            for part in parts:
                items = value.get(part) or []
                if not isinstance(items, list) or len(items) > limit or not all(isinstance(i, str) and allowed.match(i) for i in items):
                    return {"error": tr(error)}
                clean[part] = list(dict.fromkeys(items))
            value = clean
        elif key in ("gameRunner", "toolRunner"):
            from . import proton
            if value is not None and proton.get(value) is None:  # nur, was der Launcher selbst gefunden hat
                return {"error": tr("Diese Proton- oder Wine-Version wurde nicht gefunden.")}
        else:
            continue  # unbekannte Schluessel ignorieren
        data[key] = value
    _write(data)
    return data
