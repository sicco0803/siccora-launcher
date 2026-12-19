"""Programmteil ("native") offizieller Plugins (experimentell).

Nur Plugins, die Siccora Studio signiert hat (plugins.verify_signature), duerfen einen Python-Teil
mitbringen. Er laeuft im Launcher mit vollen Rechten - z. B. um den DevKit-Editor fuer den Map
Doctor zu starten. Deshalb: vor JEDEM Laden Pruefsumme + Signatur erneut pruefen.

Das Modul stellt seine Funktionen in einem dict EXPORTS bereit. Optional setup(ctx) mit:
  ctx["data_dir"]  eigener Arbeitsordner des Plugins (bleibt bei Updates erhalten)
  ctx["plugin_dir"] Installationsordner (nur lesen - Aenderungen machen das Plugin ungueltig)
  ctx["pick_file"](title, patterns) / ctx["pick_folder"]()   Windows-Dialoge des Launchers
  ctx["open_path"](pfad)   Datei/Ordner mit dem Standardprogramm oeffnen
  ctx["windows_command"](devkit, exe, args)   Linux: (Befehl, Umgebung), um ein Windows-Programm des DevKits ueber
                           Proton/Wine zu starten; None = nichts gewaehlt. Unter Windows nicht vorhanden. Kann dauern.
  ctx["lang"]()            aktuelle Sprache
  ctx["private_dir"]       wie data_dir, wird beim Entfernen des Plugins aber geloescht (z. B. Anmeldungen)
  ctx["window"]()          Fenster des Launchers
  ctx["emit"](daten)       Nachricht an die eigenen Seiten (siccora.on) - aus jedem Thread, wartet nicht
Ebenfalls optional:
  area(rect)               Bereich im Fenster, den die Plugin-Seite mit siccora.area() reserviert hat
                           ({x, y, w, h} in Geraetepixeln) - None, sobald er verdeckt oder verlassen ist
  teardown()               Plugin wird ausgeschaltet, entfernt oder ersetzt
  shutdown()               Launcher wird beendet: eigene Programme anhalten (Fenster gibt es dann evtl. nicht mehr)
"""
import importlib.util
import json
import os
import queue
import shutil
import sys
import threading
import time

from . import errlog
from . import plat, plugins
from .i18n import tr

_mods = {}  # pid -> (pruefsumme, modul)
_lock = threading.Lock()
_events = queue.Queue()
_dialog = []  # Dateiauswahl des Launchers, von main.py eingetragen
_sender = {"thread": None}


def _emit(pid, data, window_fn):
    # Nie im aufrufenden Thread: evaluate_js aus dem Fenster-Thread fror den Launcher ein
    _events.put((pid, json.dumps(data), window_fn))
    if _sender["thread"] is None:
        def run():
            while True:
                p, text, win = _events.get()
                try:
                    if p in _mods:
                        win().evaluate_js(f"typeof pluginEvent === 'function' && pluginEvent({json.dumps(p)}, {text})")
                except Exception:  # noqa: BLE001 - Fenster gerade nicht da
                    pass
        _sender["thread"] = threading.Thread(target=run, daemon=True)
        _sender["thread"].start()


def _data_dir(pid):
    return os.path.join(plugins.ROOT, "native-data", pid)


def _ctx(pid, base, window_fn, lang_fn):
    data = _data_dir(pid)
    os.makedirs(data, exist_ok=True)

    def pick_file(title="", patterns=None):
        import webview
        types = (f"{tr('Dateien')} ({';'.join(patterns)})",) if patterns else ()
        r = dialog_fn(webview.OPEN_DIALOG, file_types=types)
        return r[0] if r else None

    def pick_folder():
        import webview
        r = dialog_fn(webview.FOLDER_DIALOG)
        return r[0] if r else None

    def open_path(path):
        if os.path.exists(path):
            plat.open_with_default_app(path)  # z. B. Browser fuer HTML-Berichte
            return True
        return False

    def dialog_fn(kind, **kw):
        # Linux: pywebviews eigener Dialog haengt im AppImage - der Launcher hat dafuer einen GTK-Dialog
        return _dialog[0](kind, **kw) if _dialog else window_fn().create_file_dialog(kind, **kw)

    ctx = {"data_dir": data, "plugin_dir": base, "pick_file": pick_file, "pick_folder": pick_folder,
            "open_path": open_path, "lang": lang_fn, "private_dir": os.path.join(data, "private"),
            "window": window_fn, "emit": lambda d: _emit(pid, d, window_fn)}
    if not plat.WINDOWS:
        from . import launch
        ctx["windows_command"] = launch.windows_command
    return ctx


def _load(pid, window_fn, lang_fn):
    e = plugins.active_entry(pid)
    perm = (e or {}).get("permissions", {}).get("native")
    if not e or e.get("tier") != "official" or not perm:
        raise plugins.PluginError(tr("Dieses Plugin darf keine Programme ausführen."))
    base = plugins.base_dir(e, pid)
    digest = plugins._hash_dir(base)
    if digest != e.get("hash") or plugins.verify_signature(base) != "official":
        raise plugins.PluginError(tr("Das Plugin wurde verändert und ist gesperrt. Bitte neu installieren."))
    with _lock:
        cached = _mods.get(pid)
        if cached and cached[0] == digest:
            return cached[1]
        if cached:
            _teardown(_mods.pop(pid)[1])
        path = os.path.join(base, *perm["module"].split("/"))
        spec = importlib.util.spec_from_file_location(f"siccora_native_{pid.replace('-', '_')}", path)
        mod = importlib.util.module_from_spec(spec)
        old = sys.dont_write_bytecode
        sys.dont_write_bytecode = True  # keine __pycache__ im Plugin-Ordner (wuerde die Pruefsumme aendern)
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.dont_write_bytecode = old
        if hasattr(mod, "setup"):
            mod.setup(_ctx(pid, base, window_fn, lang_fn))
        _mods[pid] = (digest, mod)
        return mod


def call(pid, fn, args, window_fn, lang_fn):
    mod = _load(pid, window_fn, lang_fn)
    exports = getattr(mod, "EXPORTS", {})
    if not isinstance(fn, str) or fn not in exports:
        raise plugins.PluginError(tr("Unbekannte Anfrage: {name}", name=str(fn)[:40]))
    return exports[fn](*(args if isinstance(args, list) else []))


def area(pid, rect):
    """Bereich im Fenster an das Plugin melden. Laedt nie etwas nach; None geht immer durch."""
    cached = _mods.get(pid)
    if not cached or not hasattr(cached[1], "area"):
        return
    if rect is not None:
        e = plugins.active_entry(pid)
        if not e or e.get("tier") != "official":
            return
        rect = {k: max(0, int(rect[k])) for k in ("x", "y", "w", "h")}
    cached[1].area(rect)


def _teardown(mod):
    try:
        if hasattr(mod, "teardown"):
            mod.teardown()
    except Exception:  # noqa: BLE001 - ein Fehler im Plugin darf das Ausschalten nicht verhindern
        errlog.error("ERROR in plugin_native._teardown")


def unload(pid=None):
    with _lock:
        gone = [_mods.pop(p) for p in ([pid] if pid else list(_mods)) if p in _mods]
    for _, mod in gone:
        _teardown(mod)


def shutdown():
    """Launcher wird beendet: Plugins halten ihre eigenen Programme an (freiwillig, siehe oben)."""
    for _, mod in list(_mods.values()):
        try:
            if hasattr(mod, "shutdown"):
                mod.shutdown()
        except Exception:  # noqa: BLE001 - das Beenden darf nie haengen bleiben
            errlog.error("ERROR in plugin_native.shutdown")


def unload_inactive():
    """Ausgeschaltete oder gesperrte Plugins beenden (nach jedem Einlesen der Plugin-Liste)."""
    for pid in list(_mods):
        if not plugins.active_entry(pid):
            unload(pid)


def purge(pid):
    """Nach dem Entfernen: private Daten (Anmeldungen) loeschen. Ein gerade beendeter
    eingebetteter Browser gibt seine Dateien erst nach einem Moment frei."""
    path = os.path.join(_data_dir(pid), "private")

    def run():
        for _ in range(20):
            shutil.rmtree(path, ignore_errors=True)
            if not os.path.exists(path):
                return
            time.sleep(0.5)
    if os.path.basename(os.path.dirname(path)) == pid and os.path.isdir(path):
        threading.Thread(target=run, daemon=True).start()
