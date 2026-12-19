"""Linux: Symbol in Taskleiste und Startmenue.

Unter Wayland zeigt die Taskleiste kein Fenster-Symbol, sondern das des Startmenue-Eintrags, dessen Name zum
Programmnamen des Fensters passt (app_id). Das AppImage bringt seinen Eintrag nur intern mit - ohne eigenen
Eintrag im Benutzerordner gaebe es nur das Standard-Symbol. Deshalb:
  1. fester Programmname "siccora-launcher" (vor dem ersten Fenster setzen),
  2. Eintrag ~/.local/share/applications/siccora-launcher.desktop mit Symbol aus dem eigenen Datenordner.
Unter X11 (z. B. Mint Cinnamon) setzt zusaetzlich pywebview das Fenster-Symbol (webview.start(icon=...)).
Geschrieben wird nur im eigenen Benutzerordner und nur, wenn sich etwas geaendert hat.
"""
import os

from . import autostart, plat

APP_ID = "siccora-launcher"


def _applications_dir():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "applications")


def _write_if_changed(path, data):
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def setup(icon_src):
    """Vor dem ersten Fenster aufrufen. Fehler hier duerfen den Start nie aufhalten (der Aufrufer faengt sie)."""
    from gi.repository import GLib
    GLib.set_prgname(APP_ID)  # wird unter Wayland zur app_id, unter X11 zur Fensterklasse
    GLib.set_application_name("Siccora Launcher")
    # Symbol in den eigenen Datenordner: bleibt gueltig, auch wenn das AppImage verschoben wird
    icon = os.path.join(plat.data_dir(), APP_ID + ".png")
    with open(icon_src, "rb") as f:
        _write_if_changed(icon, f.read())
    entry = ("[Desktop Entry]\nType=Application\nName=Siccora Launcher\nComment=Unreal Engine, Fab and Epic games\n"
             f"Exec={autostart._linux_command()}\nIcon={icon}\nStartupWMClass={APP_ID}\n"
             "Categories=Development;Game;\nTerminal=false\n")
    _write_if_changed(os.path.join(_applications_dir(), APP_ID + ".desktop"), entry.encode("utf-8"))


def remove():
    """Eintrag wieder entfernen (z. B. fuer Tests)."""
    for path in (os.path.join(_applications_dir(), APP_ID + ".desktop"), os.path.join(plat.data_dir(), APP_ID + ".png")):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

