"""Engines und DevKits starten - mit denselben Startparametern wie der Epic Launcher.

Woher die Startdaten kommen:
  - von Legendary installiert: installed.json (executable + launch_parameters)
  - vom Epic Launcher installiert: dessen .item-Manifeste (LaunchExecutable + LaunchCommand)
  - Engine ohne Angaben: Engine\\Binaries\\Win64\\UnrealEditor.exe
DevKits brauchen ihre Parameter (z. B. ShooterGame.uproject -Installed ...), sonst
oeffnet der Editor ohne Projekt.

Zuletzt Gestartetes merkt sich launches.json (fuer die Startseite).
"""
import glob
import json
import os
import subprocess
import tempfile
import time

from . import egl_v2, plat
from .downloads import BRIDGE, LEGENDARY, NO_WINDOW
from .epic import _load, _save, legendary_dir

HISTORY = "launches.json"
EGL_MANIFESTS = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data",
                             "Manifests")


def _inside(path, root):
    try:
        return os.path.commonpath([os.path.normcase(os.path.abspath(path)),
                                   os.path.normcase(os.path.abspath(root))]) == os.path.normcase(os.path.abspath(root))
    except ValueError:
        return False


def _from_legendary(app):
    try:
        with open(os.path.join(legendary_dir(), "installed.json"), encoding="utf-8") as f:
            ig = json.load(f).get(app)
    except (OSError, ValueError):
        return None
    if ig and ig.get("executable"):
        return ig["executable"], ig.get("launch_parameters") or ""
    return None


def _from_egl(app):
    for item in glob.glob(os.path.join(EGL_MANIFESTS, "*.item")):
        try:
            with open(item, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if data.get("AppName") == app and data.get("LaunchExecutable"):
            return data["LaunchExecutable"], data.get("LaunchCommand") or ""
    item = egl_v2.find(app)
    if item and item["LaunchExecutable"]:
        return item["LaunchExecutable"], item["LaunchCommand"]
    return None


def target(app, install_path):
    """(Programm, Parameter) oder None. Das Programm muss im Installationsordner liegen."""
    found = _from_legendary(app) or _from_egl(app)
    if not found:
        exe = os.path.join("Engine", "Binaries", "Win64", "UnrealEditor.exe")
        found = (exe, "") if os.path.isfile(os.path.join(install_path, exe)) else None
    if not found:
        return None
    exe = os.path.abspath(os.path.join(install_path, found[0]))
    if not _inside(exe, install_path) or not os.path.isfile(exe):
        return None
    return exe, found[1]


def start(app, title, kind, install_path):
    """-> None (gestartet) oder Fehlerschluessel: "NOT_FOUND", "NO_RUNNER" (nur Linux)."""
    tgt = target(app, install_path)
    if not tgt:
        return "NOT_FOUND"
    exe, params = tgt
    if not plat.WINDOWS:  # Linux: DevKits sind Windows-Programme -> ueber Proton/Wine
        from . import proton, settings
        runner = proton.get(settings.get("toolRunner") or settings.get("gameRunner"))
        if not runner:
            return "NO_RUNNER"
        import threading
        threading.Thread(target=_start_linux, args=(app, exe, params, install_path, runner), daemon=True).start()
        record(app, title, kind)
        return None
    # eine Befehlszeile wie beim Epic Launcher; Arbeitsordner = Installationsordner
    plat.start_detached(f'"{exe}" {params}'.strip(), cwd=install_path)
    record(app, title, kind)
    return None


def linux_log(app):
    import re
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", app)[:80] or "app"
    folder = os.path.join(plat.data_dir(), "logs")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"start-{safe}.log")


def _prereqs(log, runner, prefix, install_path):
    """Linux, vor dem ersten Start im Prefix: Epics Voraussetzungen einrichten (Visual C++, DirectX-Teile)."""
    from . import proton
    setup = proton.prereq_installer(install_path)
    marker = os.path.join(prefix, proton.PREREQ_DONE)
    if not setup or os.path.isfile(marker):
        return
    log.write("Erster Start: richte Visual C++/DirectX aus dem DevKit ein (UEPrereqSetup) ...\n")
    log.flush()
    cmd, env = proton.command(runner, prefix, setup, ["/quiet", "/norestart"])
    try:
        code = subprocess.run(cmd, cwd=os.path.dirname(setup), env=dict(os.environ, **env), stdout=log,
                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=900).returncode
        log.write(f"UEPrereqSetup beendet (Code {code})\n\n")
        # 0 = ok, 3010 = ok (Neustart empfohlen), 1638 = neuere Version schon da. Linux liefert davon nur das letzte Byte.
        if code in {c & 0xFF for c in (0, 3010, 1638)}:
            with open(marker, "w", encoding="utf-8") as f:
                f.write(str(time.time()))
    except (OSError, subprocess.TimeoutExpired) as e:
        log.write(f"UEPrereqSetup fehlgeschlagen: {e} - starte trotzdem\n\n")
    log.flush()


def _app_at(install_path):
    """appName der Installation in diesem Ordner oder None."""
    want = os.path.realpath(install_path)
    try:
        with open(os.path.join(legendary_dir(), "installed.json"), encoding="utf-8") as f:
            return next((app for app, ig in json.load(f).items()
                         if ig.get("install_path") and os.path.realpath(ig["install_path"]) == want), None)
    except (OSError, ValueError, AttributeError):
        return None


def windows_command(install_path, exe, args):
    """Linux, fuer offizielle Plugins (Map Doctor): (Befehl, Umgebung) fuer ein Windows-Programm eines DevKits -
    mit derselben Proton-Auswahl und demselben Prefix wie beim normalen Start. None = kein Proton/Wine gewaehlt.
    Kann beim ersten Mal dauern (Voraussetzungen), also nicht im Fenster-Thread aufrufen."""
    import hashlib
    from . import proton, settings
    runner = proton.get(settings.get("toolRunner") or settings.get("gameRunner"))
    if not runner:
        return None
    app = _app_at(install_path) or "devkit-" + hashlib.sha256(os.path.realpath(install_path).encode()).hexdigest()[:12]
    prefix = proton.prefix_dir(app)
    cmd, env = proton.command(runner, prefix, exe, args)  # legt den Prefix-Ordner an
    with open(linux_log(app + "-tools"), "w", encoding="utf-8", errors="replace") as log:
        _prereqs(log, runner, prefix, install_path)
    return cmd, env


def _start_linux(app, exe, params, install_path, runner):
    """Im Hintergrund: beim ersten Start Epics Voraussetzungen im Prefix einrichten, dann das Programm
    starten. Alle Ausgaben (auch von Proton) landen in logs/start-<app>.log - hilft bei Problemen."""
    from . import proton, winargs
    prefix = proton.prefix_dir(app)
    log_path = linux_log(app)
    with open(log_path, "w", encoding="utf-8", errors="replace") as log:
        log.write(f"Runner: {runner['name']} ({runner['path']})\nPrefix: {prefix}\nProgramm: {exe}\nParameter: {params}\n\n")
        log.flush()
        _prereqs(log, runner, prefix, install_path)
        cmd, env = proton.command(runner, prefix, exe, winargs.split(params))
        log.write("Start: " + " ".join(cmd) + "\n\n")
        log.flush()
        plat.start_detached(cmd, cwd=install_path, env=dict(os.environ, **env), stdout=log, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL)


# Update-Pruefung uebernimmt die Startseite; ein veraltetes Spiel soll trotzdem starten koennen
LAUNCH_ARGS = ["--skip-version-check"]


def _run(cmd, extra_env=None):
    """Befehl ausfuehren. Ausgabe in eine Datei: ein Spiel erbt sonst evtl. die Pipe, und
    wir warteten, bis es beendet wird. -> (Exit-Code, Ausgabe)"""
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", **(extra_env or {}))
    with tempfile.TemporaryFile() as out:
        code = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                              creationflags=NO_WINDOW, timeout=300).returncode
        out.seek(0)
        return code, out.read().decode("utf-8", "replace")


def start_game(app, title, source):
    """Spiele laufen ueber Legendary (Anmeldung beim Spielstart). Vom Epic Launcher Installiertes
    wird dafuer zuerst uebernommen - nur Verwaltungsdaten, keine Spieldateien. -> Fehlertext oder None"""
    if source == "egl":
        code, text = _run(BRIDGE + ["import", app])
        if code != 0:
            return text.strip().splitlines()[-1] if text.strip() else "import failed"
    extra, env = [], None
    if not plat.WINDOWS:  # Linux: Windows-Spiel ueber Proton/Wine (in den Einstellungen gewaehlt)
        from . import proton, settings
        runner = proton.get(settings.get("gameRunner"))
        if not runner:
            return "NO_RUNNER"
        extra, env = proton.launch_args(app, runner)
    code, text = _run(LEGENDARY + ["launch", app] + LAUNCH_ARGS + extra, env)
    if code != 0:
        problems = [line for line in text.splitlines() if "ERROR" in line or "CRITICAL" in line or "FATAL" in line]
        return (problems or text.strip().splitlines() or ["launch failed"])[-1]
    record(app, title, "game")
    return None


def record(app, title, kind):
    hist = [h for h in _load(HISTORY, []) if h.get("appName") != app]
    hist.insert(0, {"appName": app, "title": title, "kind": kind, "time": time.time()})
    _save(HISTORY, hist[:20])


def history():
    return _load(HISTORY, [])
