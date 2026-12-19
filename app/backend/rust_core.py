"""Siccora Core (core-rs, in Rust) aufrufen: installierte Dateien pruefen und (Einstellung, Standard aus) herunterladen.

Fehlt er, ist er abgeschaltet oder kommt er mit einer Dateiliste nicht zurecht, uebernimmt wie frueher Legendary.
"""
import json
import os
import subprocess
import sys

try:
    from . import plat
except ImportError:  # egl_bridge laeuft in der Entwicklung als Skript
    import plat

ENV = "SICCORA_CORE"  # downloads.py gibt den Pfad an den Hilfsprozess weiter, leer = abgeschaltet
ENV_DOWNLOAD = "SICCORA_CORE_DOWNLOAD"  # ebenso, fuer das Herunterladen
_NAME = "siccora-core" + (".exe" if plat.WINDOWS else "")


def executable():
    """Pfad des Programms oder None. Im Paket liegt es bei den anderen Programmteilen."""
    if getattr(sys, "frozen", False):
        path = os.path.join(sys._MEIPASS, _NAME)
    else:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "core-rs", "target", "release", _NAME)
    return os.path.abspath(path) if os.path.isfile(path) else None


def verify(manifest, folder, tags=None, old=None, on_progress=lambda event: None, on_bad=lambda file, problem: None):
    """Dateien in folder mit der Dateiliste vergleichen (liest nur). tags: gewaehlte Komponenten (None = alles),
    old: aeltere Dateiliste, dann nur das seither Geaenderte. Ergebnis: Anzahl geprueft oder None."""
    exe = os.environ.get(ENV)
    if not exe:
        return None
    # Auf drehenden Festplatten bremsen mehrere Dateien gleichzeitig
    cmd = [exe, "verify", manifest, folder, "--threads", "1" if plat.rotational(folder) else "4"]
    if tags is not None:
        cmd += ["--tags", ",".join(tags)]
    if old:
        cmd += ["--old", old]
    total = None
    try:
        with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                              creationflags=plat.NO_WINDOW) as proc:
            for line in proc.stdout:
                event = json.loads(line)
                if event["event"] == "progress":
                    on_progress(event)
                elif event["event"] == "bad":
                    on_bad(event["file"], event["problem"])
                else:
                    total = event["total"]
    except (OSError, ValueError, KeyError) as e:
        print(f"Siccora Core: {e!r}", flush=True)
        return None
    return total if proc.returncode == 0 else None


class Download:
    """Ein Download. Er plant sofort (plan), schreibt aber erst nach start() - vorher laesst er sich ohne Folgen verwerfen."""

    def __init__(self, manifest, folder, state, urls, secrets, threads, tags=None, old=None):
        cmd = [os.environ[ENV_DOWNLOAD], "download", manifest, folder, state, "--threads", str(threads)]
        if tags is not None:
            cmd += ["--tags", ",".join(tags)]
        if old:
            cmd += ["--old", old]
        if os.environ.get("SICCORA_SETTINGS"):
            cmd += ["--settings", os.environ["SICCORA_SETTINGS"]]
        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                                      creationflags=plat.NO_WINDOW)
        # Server und Schluessel ueber die Eingabe: in der Prozessliste koennte sie jedes Programm lesen
        self._send(json.dumps({"urls": urls, "secrets": secrets, "confirm": True}))
        self.plan = next(self.events(), {})
        if self.plan.get("event") != "plan":
            self._proc.stdin.close()
            self._proc.wait()
            raise OSError(f"keine Planung: {self.plan.get('reason') or self._proc.returncode}")

    def _send(self, text):
        self._proc.stdin.write(text + "\n")
        self._proc.stdin.flush()

    def start(self):
        self._send("los")

    def events(self):
        for line in self._proc.stdout:
            yield json.loads(line)


def clear_parts(folder):
    """Zwischendateien eines Downloads entfernen, den Siccora Core nicht selbst beendet hat"""
    try:
        for e in os.scandir(folder):
            if e.name.startswith(".siccora-") and e.name.endswith(".part") and e.is_file(follow_symlinks=False):
                os.remove(e.path)
    except OSError:
        pass
