"""Fehler- und Absturzprotokoll des Launchers - immer an, bleibt auf dem PC, nichts wird gesendet.

    Windows: %LOCALAPPDATA%\\SiccoraLauncher\\logs\\launcher.log
    Linux:   ~/.local/share/SiccoraLauncher/logs/launcher.log
    (in den Einstellungen unter Allgemein -> "Fehlerprotokoll" -> "Ordner öffnen")

Lesbar fuer Menschen (englisch, weil es oft an andere weitergegeben wird): pro Start ein Kopf mit Version und
System, pro Meldung Uhrzeit + Ueberschrift, darunter eingerueckt die Einzelheiten. Wurde der vorige Start
nicht sauber beendet (Absturz, abgewuergt), steht das beim naechsten Start im Kopf.
Wird es groesser als 1 MB, wird es beim Start zu launcher.old.log. Anmeldedaten, Server-Adressen und der
Benutzerordner (enthaelt den Benutzernamen) werden ausgeblendet - das Protokoll wird bei Problemen weitergegeben.
"""
import faulthandler
import os
import platform
import sys
import threading
import time
import traceback

from . import plat
from .debuglog import _clean

LOG_DIR = os.path.join(plat.data_dir(), "logs")
LOG = os.path.join(LOG_DIR, "launcher.log")
OLD = os.path.join(LOG_DIR, "launcher.old.log")
_MARK = os.path.join(LOG_DIR, ".running")  # bleibt nach einem Absturz liegen
MAX_BYTES = 1024 * 1024
_HOME = os.path.expanduser("~")
_lock = threading.RLock()
_file = None


def _hide(text):
    text = _clean(text)
    if len(_HOME) > 3:  # Benutzerordner enthaelt den Benutzernamen - auch in der Schreibweise mit \\ (repr)
        text = text.replace(_HOME.replace("\\", "\\\\"), "~").replace(_HOME, "~")
    return text


class _Writer:
    """Ersatz fuer sys.stderr: jede Ausgabe gefiltert ins Protokoll."""

    def write(self, text):
        if _file and text:
            with _lock:
                _file.write(_hide(text))
        return len(text or "")

    def flush(self):
        if _file:
            _file.flush()

    def fileno(self):  # faulthandler schreibt direkt in die Datei (nur Python-Stapel, keine Adressen)
        return _file.fileno()

    def isatty(self):
        return False


def _system():
    if os.name == "nt":
        build = platform.version().rsplit(".", 1)[-1]
        return f"Windows {'11' if build.isdigit() and int(build) >= 22000 else platform.release()} (build {build})"
    name = "Linux"
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            name = next((line.split("=", 1)[1].strip().strip('"') for line in f if line.startswith("PRETTY_NAME=")), name)
    except OSError:
        pass
    desktop = os.environ.get("XDG_CURRENT_DESKTOP") or "unknown desktop"
    return f"{name} - {desktop} / {os.environ.get('XDG_SESSION_TYPE') or 'unknown session'}"


def _package():
    if os.environ.get("APPIMAGE"):
        return "AppImage"
    return "installed" if getattr(sys, "frozen", False) else "from source"


def _entry(title, details=""):
    lines = [f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] {title}"]
    lines += ["    " + line for line in str(details or "").rstrip().splitlines()]
    with _lock:
        _Writer().write("\n".join(lines) + "\n")
        _Writer().flush()


def error(title, details=None):
    """Fehler festhalten. Im except-Block ohne details: der aktuelle Fehler samt Stapel."""
    try:
        if details is None:
            details = traceback.format_exc() if sys.exc_info()[0] else ""
        _entry(title, details)
    except Exception:  # noqa: BLE001 - das Protokoll darf den Launcher nie stoeren
        pass


def setup(version):
    """Beim Start (vor allem anderen): Protokoll oeffnen und alle Fehlerwege hierher leiten."""
    global _file
    os.makedirs(LOG_DIR, exist_ok=True)
    old_place = os.path.join(plat.data_dir(), "launcher.log")  # bis 1.2.0 lag es direkt im Datenordner
    for path in (old_place, old_place + ".old"):
        try:
            if os.path.exists(path):
                if path == old_place and not os.path.exists(OLD):
                    os.replace(path, OLD)
                else:
                    os.remove(path)
        except OSError:
            pass
    try:
        if os.path.getsize(LOG) > MAX_BYTES:
            os.replace(LOG, OLD)
    except OSError:
        pass
    _file = open(LOG, "a", encoding="utf-8", errors="replace", buffering=1)
    writer = _Writer()
    head = [f"\n{'=' * 24} {time.strftime('%Y-%m-%d %H:%M:%S')} {'=' * 24}",
            f"Siccora Launcher {version} ({_package()}) - {_system()} - Python {platform.python_version()}"]
    writer.write("\n".join(head) + "\n")
    sys.stderr = writer
    if sys.stdout is None:
        sys.stdout = writer
    # Linux: Meldungen von GTK, GLib und WebKit (z. B. kurz vor einem harten Absturz) kommen nicht ueber
    # Python, sondern direkt auf die Fehlerausgabe des Prozesses - die auch hierher, ausser beim Start
    # aus einem Terminal (dort sollen sie sichtbar bleiben). Gestartete Programme bekommen eigene Ausgaben.
    if os.name != "nt":
        try:
            if not os.isatty(2):
                os.dup2(_file.fileno(), 2)
        except OSError:
            pass
    try:  # harte Abstuerze: Python-Stapel aller Threads (ohne die lange Liste von Speicheradressen, ab Python 3.14)
        faulthandler.enable(writer, c_stack=False)
    except TypeError:
        faulthandler.enable(writer)
    sys.excepthook = lambda t, v, tb: error("CRASH - unexpected error", "".join(traceback.format_exception(t, v, tb)))
    threading.excepthook = lambda a: error(f"ERROR in background task \"{a.thread.name if a.thread else '?'}\"",
                                           "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))


def running():
    """Nach der Einzelinstanz-Pruefung: dieser Start ist der Launcher. Lag der Merker noch vom vorigen
    Start, ist der nicht sauber zu Ende gegangen."""
    try:
        if os.path.exists(_MARK):
            _entry("NOTE: the previous start did not end normally (crash or forced close) - see the end of the previous block.")
        open(_MARK, "w").close()
    except Exception:  # noqa: BLE001
        pass


def already_running():
    _entry("Launcher is already running - brought its window to the front instead.")


def closed():
    """Sauberes Ende: Vermerk schreiben, Absturz-Merker weg (mehrfacher Aufruf ist harmlos)."""
    try:
        if not os.path.exists(_MARK):
            return
        os.remove(_MARK)
        _entry("Launcher closed normally")
    except Exception:  # noqa: BLE001
        pass
