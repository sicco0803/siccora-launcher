"""Fab-Plugin der Unreal Engine (Fab-Fenster im Editor).

Epic fuehrt es als eigenen Eintrag je Engine ("FabPlugin_5.8"), er liegt aber im Ordner der Engine
(Engine/Plugins/Fab) und steht nicht in deren Dateiliste. Darum bewusst NICHT ueber Legendarys
Installation in den Engine-Ordner: geladen wird in einen Zwischenordner auf demselben Laufwerk,
geprueft, und dann wird nur der Ordner Engine/Plugins/Fab als Ganzes ausgetauscht. Geht dabei
etwas schief, kommt der alte zurueck. Andere Engine-Dateien werden nie angefasst.
"""
import json
import os
import re
import shutil

APP = re.compile(r"^UE_(\d+\.\d+)$")
TMP_DIR = ".siccora-tmp"
MARKER = ".siccora-plugin"  # von uns installiert -> beim Entfernen der Engine mit wegraeumen
_PLUGIN = ("Engine", "Plugins", "Fab")


class PluginMismatch(Exception):
    """Der Download gehoert nicht (nur) zum Fab-Plugin dieser Engine."""


def app_for(engine_app):
    m = APP.match(engine_app or "")
    return f"FabPlugin_{m.group(1)}" if m else None


def engine_for(plugin_app):
    return "UE_" + plugin_app.split("_", 1)[1]


def folder(root):
    return os.path.join(root, *_PLUGIN)


def staging(engine_path, plugin_app):
    """(Basisordner, Ordner des Downloads) - im Engine-Ordner, damit der Austausch ein reines Umbenennen ist."""
    base = os.path.join(engine_path, TMP_DIR)
    return base, os.path.join(base, plugin_app)


def _uplugin(root):
    try:
        with open(os.path.join(folder(root), "Fab.uplugin"), encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def installed_version(root):
    """Version laut Platte - stimmt immer, egal welcher Launcher das Plugin installiert hat."""
    return _uplugin(root).get("VersionName") or None


def latest_version(build):
    """'5.8.0-55116800+++UE5+Release-5.8-0.0.23-60393117-Windows' -> '0.0.23'"""
    m = re.search(r"-(\d+(?:\.\d+)+)-\d+-Windows$", build or "")
    return m.group(1) if m else None


def _num(version):
    return tuple(int(x) for x in re.findall(r"\d+", version or ""))


def status(engine_app, engine_path, versions):
    """{"app", "installed", "latest", "state": missing|update|ok} oder None (kein Plugin fuer diese Engine)."""
    app = app_for(engine_app)
    latest = latest_version(versions.get(app)) if app else None
    if not latest or not os.path.isdir(os.path.join(engine_path, "Engine", "Plugins")):
        return None
    have = installed_version(engine_path)
    state = "missing" if not have else "update" if _num(latest) > _num(have) else "ok"
    return {"app": app, "installed": have, "latest": latest, "state": state}


def check_staged(staged, plugin_app):
    """Enthaelt der Download nur Engine/Plugins/Fab und passt er zur Engine-Version?"""
    want = os.path.normcase(folder(staged)) + os.sep
    for root, dirs, files in os.walk(staged):
        dirs[:] = [d for d in dirs if d != ".egstore"]
        for name in files:
            if not os.path.normcase(os.path.join(root, name)).startswith(want):
                raise PluginMismatch(os.path.relpath(os.path.join(root, name), staged))
    info = _uplugin(staged)
    if not info.get("VersionName"):
        raise PluginMismatch("Fab.uplugin")
    engine = plugin_app.split("_", 1)[1]
    if _num(info.get("EngineVersion"))[:2] != _num(engine):
        raise PluginMismatch(f"EngineVersion {info.get('EngineVersion')}")


def _linked(path):
    return os.path.normcase(os.path.realpath(path)) != os.path.normcase(
        os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path)))


def swap(engine_path, plugin_app):
    """Geprueften Download einsetzen. OSError = nicht moeglich (z. B. Editor offen), alter Stand bleibt."""
    base, staged = staging(engine_path, plugin_app)
    check_staged(staged, plugin_app)
    target, parent = folder(engine_path), os.path.join(engine_path, "Engine", "Plugins")
    if not os.path.isdir(parent):
        raise PluginMismatch("Engine/Plugins")
    for p in (os.path.join(engine_path, "Engine"), parent, target):
        if _linked(p):  # Verknuepfung auf einen anderen Ort - nicht anfassen
            raise PluginMismatch(p)
    with open(os.path.join(folder(staged), MARKER), "w", encoding="utf-8") as f:
        f.write("Siccora Launcher\n")
    old = None
    if os.path.lexists(target):
        old = os.path.join(base, plugin_app + "-old")
        shutil.rmtree(old, ignore_errors=True)
        os.rename(target, old)  # schlaegt fehl, solange der Editor das Plugin geladen hat
    try:
        os.rename(folder(staged), target)
    except OSError:
        if old:
            os.rename(old, target)
        raise
    clear(engine_path)


def clear(engine_path):
    """Zwischenordner wegraeumen - nie, wenn der alte Plugin-Ordner darin der einzige waere."""
    if not os.path.isdir(folder(engine_path)):
        base = os.path.join(engine_path, TMP_DIR)
        if os.path.isdir(base) and any(n.endswith("-old") for n in os.listdir(base)):
            return
    shutil.rmtree(os.path.join(engine_path, TMP_DIR), ignore_errors=True)


def remove_leftover(engine_path):
    """Nach dem Entfernen der Engine: unser Plugin-Ordner steht in keiner Dateiliste und bliebe liegen.
    Nur, wenn er von uns stammt und die Engine wirklich weg ist."""
    target = folder(engine_path)
    if not os.path.isfile(os.path.join(target, MARKER)) or _linked(target) \
            or os.path.exists(os.path.join(engine_path, "Engine", "Build", "Build.version")):
        return False
    shutil.rmtree(target, ignore_errors=True)
    shutil.rmtree(os.path.join(engine_path, TMP_DIR), ignore_errors=True)
    for d in (os.path.join(engine_path, "Engine", "Plugins"), os.path.join(engine_path, "Engine"), engine_path):
        try:
            os.rmdir(d)  # nur wenn leer
        except OSError:
            break
    return True
