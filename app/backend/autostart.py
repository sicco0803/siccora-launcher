"""Mit dem System starten.

Windows: Eintrag unter HKCU\\...\\Run (nur fuer diesen Benutzer, keine Adminrechte).
Linux: Desktop-Datei in ~/.config/autostart (XDG-Standard: GNOME, KDE, Cinnamon ...).

Der Eintrag in Windows ist die einzige Quelle - schaltet ihn jemand im Task-Manager
ab, zeigt der Launcher das auch so an. Der Installer entfernt ihn beim Deinstallieren.
"""
import os
import sys
try:
    import winreg  # nur Windows
except ImportError:
    winreg = None

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Hier merkt sich der Task-Manager "Autostart deaktiviert" (erstes Byte ungerade = aus)
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
NAME = "SiccoraLauncher"
MODES = ("off", "normal", "tray")
TRAY_ARG = "--tray"


def _command(mode):
    if getattr(sys, "frozen", False):
        cmd = f'"{sys.executable}"'
    else:  # Entwicklung: wie Start.bat, ohne Konsolenfenster
        main_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
        cmd = f'"{os.path.join(os.path.dirname(sys.executable), "pythonw.exe")}" "{main_py}"'
    return f"{cmd} {TRAY_ARG}" if mode == "tray" else cmd


def _disabled_in_task_manager():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as key:
            data, _ = winreg.QueryValueEx(key, NAME)
        return bool(data) and data[0] % 2 == 1
    except OSError:
        return False


def _desktop_file():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "autostart", "siccora-launcher.desktop")


def _linux_command():
    if getattr(sys, "frozen", False):
        exe = os.environ.get("APPIMAGE") or sys.executable  # AppImage: Pfad der .AppImage-Datei
        return f'"{exe}"'
    main_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
    return f'"{sys.executable}" "{main_py}"'


def _get_linux():
    try:
        with open(_desktop_file(), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return "off"
    if "Hidden=true" in text or "X-GNOME-Autostart-enabled=false" in text:
        return "off"  # im System abgeschaltet
    return "tray" if TRAY_ARG in text else "normal"


def _set_linux(mode):
    path = _desktop_file()
    if mode == "off":
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return _get_linux()
    # "still starten": fehlt beim Anmelden der Infobereich, zeigt main das Fenster trotzdem (nie unsichtbar)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Siccora Launcher\n"
                f"Exec={_linux_command()}{' ' + TRAY_ARG if mode == 'tray' else ''}\nX-GNOME-Autostart-enabled=true\nTerminal=false\n")
    return _get_linux()


def get():
    if winreg is None:
        return _get_linux()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, NAME)
    except OSError:
        return "off"
    if _disabled_in_task_manager():
        return "off"
    return "tray" if TRAY_ARG in str(value) else "normal"


def set_mode(mode):
    if mode not in MODES:
        raise ValueError(mode)
    if winreg is None:
        return _set_linux(mode)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if mode == "off":
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, _command(mode))
    # eine fruehere Abschaltung im Task-Manager aufheben - der Nutzer hat es hier bewusst eingestellt
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, NAME)
    except OSError:
        pass
    return get()
