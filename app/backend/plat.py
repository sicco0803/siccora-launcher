"""Alles, was Windows und Linux unterschiedlich machen - an einer Stelle.

Der Windows-Teil ist jeweils unveraendert der bisherige Code aus den einzelnen Modulen
(nur hierher verschoben). Der Linux-Teil nutzt nur, was ein normales Desktop-Linux
mitbringt (xdg-open, gio, /proc).

Bewusst "plat" und nicht "platform": sonst wuerde das Python-Modul platform verdeckt.
"""
import os
import signal
import subprocess
import sys

WINDOWS = os.name == "nt"

# Kindprozesse ohne eigenes Konsolenfenster (nur Windows kennt das)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def child_kwargs():
    """Fuer Hilfsprozesse, die der Launcher wieder beenden koennen muss (Downloads):
    Windows ohne Fenster; Linux in eigener Prozessgruppe, damit kill_tree alle erwischt."""
    return {"creationflags": NO_WINDOW} if WINDOWS else {"start_new_session": True}


def detached_kwargs():
    """Fuer Programme, die unabhaengig vom Launcher weiterlaufen (Editor, Spiel, Setup)."""
    if WINDOWS:
        return {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def start_detached(args, **kwargs):
    """Programm starten, das unabhaengig vom Launcher weiterlaeuft (Editor, Spiel).
    Linux: ein Hintergrund-Thread wartet auf das Ende und raeumt den Prozess ab - sonst bleibt
    nach dem Beenden ein Zombie ("<defunct>") stehen, der als "laeuft noch" zaehlt.
    Ohne eigene Angabe keine geerbte Ausgabe: unter Linux zeigt die des Launchers ins Fehlerprotokoll
    (errlog), und Spiele/Editoren sollen dort nichts hineinschreiben (Startzeilen enthalten Anmeldecodes)."""
    kwargs.setdefault("stdout", subprocess.DEVNULL)
    kwargs.setdefault("stderr", subprocess.DEVNULL)
    proc = subprocess.Popen(args, close_fds=True, **detached_kwargs(), **kwargs)
    if not WINDOWS:
        import threading
        threading.Thread(target=proc.wait, daemon=True).start()
    return proc


def long_path(path):
    """Windows: Pfad ohne 260-Zeichen-Grenze (DevKits haben sehr tiefe Ordner). Linux kennt die Grenze nicht."""
    path = os.path.abspath(path)
    if not WINDOWS or path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\" + path


def same_volume(src, dst):
    """Liegen beide Pfade auf demselben Laufwerk (Windows) bzw. Dateisystem (Linux)? Dann geht
    Verschieben sofort per Umbenennen. dst muss noch nicht existieren - es zaehlt der naechste vorhandene Ordner."""
    if WINDOWS:
        return os.path.splitdrive(src)[0].lower() == os.path.splitdrive(dst)[0].lower()
    probe = os.path.abspath(dst)
    while not os.path.exists(probe) and os.path.dirname(probe) != probe:
        probe = os.path.dirname(probe)
    try:
        return os.stat(src).st_dev == os.stat(probe).st_dev
    except OSError:
        return False


def _zombie(pid):
    """Schon beendet, nur noch nicht abgeraeumt (Zustand Z/X in /proc/<pid>/stat)?"""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            stat = f.read()
        return stat[stat.rindex(b")") + 2:stat.rindex(b")") + 3] in (b"Z", b"X")
    except (OSError, ValueError):
        return False


def data_dir():
    """Eigener Datenordner. Windows: %LOCALAPPDATA%\\SiccoraLauncher (wie bisher).
    Linux: $XDG_DATA_HOME/SiccoraLauncher, sonst ~/.local/share/SiccoraLauncher."""
    if WINDOWS:
        return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "SiccoraLauncher")
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "SiccoraLauncher")


def open_folder(path):
    """Ordner im Dateimanager zeigen - nie etwas ausfuehren. Der Aufrufer prueft den Pfad."""
    if WINDOWS:
        explorer = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")  # voller Pfad
        subprocess.Popen([explorer, path], close_fds=True)
    else:
        subprocess.Popen(["xdg-open", path], close_fds=True, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_with_default_app(path):
    """Datei mit dem zugeordneten Programm oeffnen (z. B. .uproject ohne bekannten Editor)."""
    if WINDOWS:
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", path], close_fds=True, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def recycle(path):
    """In den Papierkorb. Windows: Shell (fragt selbst, wenn er nicht hineinpasst bzw. aus ist).
    Linux: gio trash (Papierkorb des Desktops). True, wenn es geklappt hat."""
    if not WINDOWS:
        try:
            return subprocess.run(["gio", "trash", "--", os.path.abspath(path)], capture_output=True,
                                  timeout=600).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_WANTNUKEWARNING = 3, 0x4, 0x10, 0x40, 0x4000
    op = SHFILEOPSTRUCTW(wFunc=FO_DELETE, pFrom=os.path.abspath(path) + "\0\0",
                         fFlags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_WANTNUKEWARNING)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return rc == 0 and not op.fAnyOperationsAborted


def process_names():
    """Namen aller laufenden Programme. Windows wie bisher aus tasklist (ein Name je Zeile,
    mit .exe); Linux je Prozess mehrere Namen (Programmdatei, Befehlszeile, comm), ohne Endung -
    Aufrufer vergleichen deshalb ohne .exe."""
    if WINDOWS:
        try:
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace",
                                 creationflags=NO_WINDOW, timeout=15).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        return [line.split('","')[0].strip('"') for line in out.splitlines() if line.strip()]
    names = []
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return []
    for pid in pids:
        # Pro Prozess ALLE Namen sammeln - Schutzpruefungen ("Editor offen?") sollen im Zweifel
        # anschlagen: die echte Programmdatei (vom Kernel, nicht faelschbar), der Name aus der
        # Befehlszeile (Startskripte, umbenannte Aufrufe) und comm (auf 15 Zeichen gekuerzt).
        if _zombie(pid):
            continue  # beendet - darf keine Schutzpruefung ("Editor offen?") ausloesen
        found = set()
        try:
            found.add(os.path.basename(os.readlink(f"/proc/{pid}/exe")).removesuffix(" (deleted)"))
        except OSError:
            pass  # fremde Prozesse oder Kernel-Threads
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                first = f.read().split(b"\0", 1)[0].decode("utf-8", "replace")
            if first:
                # unter Wine/Proton steht hier ein Windows-Pfad (Z:\...\UnrealEditor.exe)
                found.add(os.path.basename(first.replace("\\", "/")))
        except OSError:
            pass
        try:
            with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as f:
                found.add(f.read().strip())
        except OSError:
            pass  # Prozess inzwischen weg
        names.extend(n for n in found if n)
    return names


def is_running(exe_name):
    """Laeuft ein Programm mit diesem Namen (z. B. "EpicGamesLauncher.exe")?"""
    want = exe_name.lower().removesuffix(".exe")
    for name in process_names():
        have = name.lower().removesuffix(".exe")
        if have == want or (is_truncated(name) and want.startswith(have)):
            return True
    return False


def is_truncated(name):
    """Linux kuerzt Programmnamen in /proc/<pid>/comm auf 15 Zeichen. Solche Namen koennen der
    Anfang eines laengeren sein - Schutzpruefungen werten sie deshalb grosszuegig aus."""
    return not WINDOWS and len(name) == 15


def kill_tree(proc):
    """Prozess samt seinen Kindern beenden (Legendary startet eigene Download-Prozesse)."""
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)  # gestartet mit child_kwargs() -> eigene Gruppe
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass


def volume_root(path):
    """Linux: Einhaengepunkt des Datentraegers, auf dem path liegt (z. B. "/" oder "/mnt/games").
    Existiert path (noch) nicht, zaehlt der naechste vorhandene Elternordner."""
    path = os.path.abspath(path)
    while not os.path.exists(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    while not os.path.ismount(path):
        path = os.path.dirname(path)
    return path


def total_ram_mib():
    """Arbeitsspeicher in MiB (0, wenn unbekannt)."""
    if not WINDOWS:
        try:
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1048576
        except (ValueError, OSError):
            return 0
    import ctypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(st)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return 0
    return st.ullTotalPhys // 1048576


def rotational(path):
    """Liegt path auf einer drehenden Festplatte? Laesst es sich nicht feststellen (z. B. manche USB-Laufwerke): ja."""
    if not WINDOWS:
        try:
            dev = os.stat(path).st_dev
            base = os.path.realpath(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}")
            for folder in (base, os.path.dirname(base)):  # bei einer Partition steht es beim Laufwerk darueber
                if os.path.exists(flag := os.path.join(folder, "queue", "rotational")):
                    with open(flag) as f:
                        return f.read().strip() != "0"
        except OSError:
            pass
        return True
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    k32.DeviceIoControl.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                    ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID)
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    # Zugriff 0: nur Eigenschaften abfragen, braucht keine Administratorrechte
    drive = k32.CreateFileW("\\\\.\\" + os.path.splitdrive(os.path.abspath(path))[0], 0, 3, None, 3, 0, None)
    if drive == wintypes.HANDLE(-1).value:
        return True
    query, answer, size = (ctypes.c_uint32 * 3)(7, 0, 0), (ctypes.c_uint32 * 3)(), wintypes.DWORD()  # 7 = Suchzeit
    ok = k32.DeviceIoControl(drive, 0x2D1400, query, ctypes.sizeof(query), answer, ctypes.sizeof(answer), ctypes.byref(size), None)
    k32.CloseHandle(drive)
    return not ok or bool(answer[2] & 0xFF)


def python_exe():
    """Python fuer Hilfsprozesse in der Entwicklung (ohne Konsolenfenster unter Windows)."""
    if WINDOWS:
        return os.path.join(os.path.dirname(sys.executable), "python.exe")
    return sys.executable
