"""Windows-Spiele unter Linux starten: Proton (von Steam oder Proton-GE) oder Wine.

Der Launcher bringt selbst kein Proton mit - er findet, was schon installiert ist:
  - Steam: steamapps/common/Proton*/proton (auch "Proton - Experimental")
  - Proton-GE & Co.: compatibilitytools.d/*/proton
  - Steam als Flatpak: ~/.var/app/com.valvesoftware.Steam/data/Steam/...
  - Wine aus der Distribution: "wine" im PATH
Jedes Spiel bekommt einen eigenen Prefix (eigene Windows-Umgebung) unter
<Datenordner>/prefixes/<appName>, damit sich Spiele nicht gegenseitig stoeren.

Gestartet wird ueber Legendary (Epic-Anmeldung beim Spielstart wie unter Windows):
  Proton: legendary launch <app> --no-wine --wrapper "'<proton>' run"  + STEAM_COMPAT_*
  Wine:   legendary launch <app> --wine <wine> --wine-prefix <prefix>
"""
import glob
import os
import re
import shlex
import shutil

from . import plat


def _steam_roots():
    home = os.path.expanduser("~")
    roots = []
    for p in (os.path.join(home, ".steam", "root"), os.path.join(home, ".steam", "steam"),
              os.path.join(home, ".local", "share", "Steam"),
              os.path.join(home, ".var", "app", "com.valvesoftware.Steam", "data", "Steam")):
        real = os.path.realpath(p)
        if os.path.isdir(real) and real not in roots:
            roots.append(real)
    return roots


def _libraries():
    """Alle Steam-Bibliotheken: die Steam-Ordner selbst und die zusaetzlichen Bibliotheken aus
    steamapps/libraryfolders.vdf (z. B. auf einer zweiten Platte) - dort kann Steam Proton ebenfalls ablegen."""
    libs = []
    for root in _steam_roots():
        if root not in libs:
            libs.append(root)  # Steam-Ordner immer (dort liegt auch compatibilitytools.d)
        for lib in _library_paths(root):
            real = os.path.realpath(lib)
            if os.path.isdir(os.path.join(real, "steamapps")) and real not in libs:
                libs.append(real)
    return libs


def _library_paths(root):
    try:
        with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    return re.findall(r'"path"\s+"([^"]+)"', text)


def _safe_dir(folder):
    """Ordner gehoert dem Nutzer oder root und ist nicht fuer alle beschreibbar."""
    try:
        st = os.stat(folder)
    except OSError:
        return False
    return os.path.isdir(folder) and st.st_uid in (os.getuid(), 0) and not st.st_mode & 0o002


# Anti-Cheat-Laufzeiten von Steam. Proton nutzt sie nur, wenn man ihm ihren Ort mitgibt - Steam tut
# das beim Spielstart selbst, der Launcher jetzt auch.
ANTICHEAT = {"PROTON_EAC_RUNTIME": "Proton EasyAntiCheat Runtime", "PROTON_BATTLEYE_RUNTIME": "Proton BattlEye Runtime"}


def anticheat_runtimes():
    """{Umgebungsvariable: Ordner} der installierten Anti-Cheat-Laufzeiten (nur vertrauenswuerdige Ordner)."""
    found = {}
    for lib in _libraries():
        for var, name in ANTICHEAT.items():
            folder = os.path.realpath(os.path.join(lib, "steamapps", "common", name))
            if var not in found and _safe_dir(folder):
                found[var] = folder
    return found


def _plausible(real):
    """Nur echte Proton-Pakete: daneben liegt toolmanifest.vdf (bringen Steams Proton und Proton-GE
    mit), Datei und Ordner gehoeren dem Nutzer oder root und sind nicht fuer alle beschreibbar."""
    folder = os.path.dirname(real)
    if not os.path.isfile(os.path.join(folder, "toolmanifest.vdf")):
        return False
    for p in (real, folder):
        try:
            st = os.stat(p)
        except OSError:
            return False
        if st.st_uid not in (os.getuid(), 0) or st.st_mode & 0o002:  # Ubuntu legt Ordner gruppenbeschreibbar an (eigene Gruppe) - nur "alle" sperren
            return False
    return True


def find():
    """Alle gefundenen Laufzeitumgebungen: [{"id", "name", "kind": "proton"|"wine", "path"}].
    id ist der Pfad zum Programm (proton-Skript bzw. wine) - so steht es auch in den Einstellungen."""
    found, seen = [], set()
    for root in _libraries():  # Steam-Ordner + weitere Bibliotheken (compatibilitytools.d gibt es nur im Steam-Ordner)
        candidates = glob.glob(os.path.join(root, "steamapps", "common", "Proton*", "proton")) \
            + glob.glob(os.path.join(root, "compatibilitytools.d", "*", "proton"))
        for script in sorted(candidates):
            real = os.path.realpath(script)
            if real in seen or not os.path.isfile(real) or not _plausible(real):
                continue
            seen.add(real)
            found.append({"id": real, "name": os.path.basename(os.path.dirname(real)), "kind": "proton", "path": real})
    xdg_tools = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"),
                             "Steam", "compatibilitytools.d")
    for script in sorted(glob.glob(os.path.join(xdg_tools, "*", "proton"))):
        real = os.path.realpath(script)
        if real not in seen and os.path.isfile(real) and _plausible(real):
            seen.add(real)
            found.append({"id": real, "name": os.path.basename(os.path.dirname(real)), "kind": "proton", "path": real})
    from . import proton_ge  # selbst geladenes Proton-GE (Einstellungen -> "Proton-GE herunterladen")
    for own in proton_ge.installed():
        real = own["path"]
        if real not in seen and _plausible(real):
            seen.add(real)
            found.append({"id": real, "name": f"{own['version']} (Launcher)", "kind": "proton", "path": real})
    wine = shutil.which("wine")
    if wine:
        found.append({"id": os.path.realpath(wine), "name": "Wine (System)", "kind": "wine", "path": os.path.realpath(wine)})
    # neueste Proton-Versionen zuerst
    found.sort(key=lambda r: (r["kind"] != "proton", [-int(n) for n in re.findall(r"\d+", r["name"])[:3]], r["name"]))
    return found


def get(runner_id):
    """Die gewaehlte Umgebung - nur wenn sie (noch) gefunden wird. So kann die Einstellung nie auf
    ein beliebiges Programm zeigen: gestartet wird nur, was find() selbst ermittelt hat."""
    return next((r for r in find() if r["id"] == runner_id), None) if runner_id else None


def prefix_dir(app):
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", app)[:80] or "game"
    return os.path.join(plat.data_dir(), "prefixes", safe)


def launch_args(app, runner):
    """(zusaetzliche Legendary-Argumente, Umgebungsvariablen) fuer legendary launch."""
    prefix = prefix_dir(app)
    os.makedirs(prefix, exist_ok=True)
    if runner["kind"] == "wine":
        return ["--wine", runner["path"], "--wine-prefix", prefix], {}
    roots = _steam_roots()
    env = {
        "STEAM_COMPAT_DATA_PATH": prefix,
        # Proton will wissen, wo Steam liegt; ohne Steam (nur Proton-GE) genuegt ein vorhandener Ordner
        "STEAM_COMPAT_CLIENT_INSTALL_PATH": roots[0] if roots else prefix,
        "SteamAppId": "0", "SteamGameId": "0",
        **anticheat_runtimes(),  # EasyAntiCheat/BattlEye, falls in Steam installiert
    }
    return ["--no-wine", "--wrapper", f"{shlex.quote(runner['path'])} run"], env


# --- Windows-Programme direkt starten (DevKits & Tools) ----------------------------------------
# DevKits brauchen keine Epic-Anmeldung beim Start: das Programm laeuft direkt ueber Proton/Wine,
# mit denselben Startparametern wie unter Windows. Eigener Prefix je DevKit (wie bei Spielen).

PREREQ_DONE = ".siccora-prereq-done"


def _compat_env(prefix):
    roots = _steam_roots()
    return {
        "STEAM_COMPAT_DATA_PATH": prefix,
        "STEAM_COMPAT_CLIENT_INSTALL_PATH": roots[0] if roots else prefix,
        "SteamAppId": "0", "SteamGameId": "0",
    }


def command(runner, prefix, exe, args):
    """(Befehlsliste, Umgebungsvariablen) fuer ein Windows-Programm im gegebenen Prefix."""
    os.makedirs(prefix, exist_ok=True)
    if runner["kind"] == "wine":
        return [runner["path"], exe] + list(args), {"WINEPREFIX": prefix}
    return [runner["path"], "run", exe] + list(args), _compat_env(prefix)


def split_params(params):
    """Startparameter (eine Windows-Befehlszeile) in einzelne Argumente."""
    try:
        return shlex.split(params or "")
    except ValueError:
        return (params or "").split()


def prereq_installer(install_path):
    """Epics Voraussetzungen-Paket, das jede Engine/jedes DevKit mitbringt (Visual C++, DirectX-Teile)."""
    for rel in (("Engine", "Extras", "Redist", "en-us", "UEPrereqSetup_x64.exe"),
                ("Engine", "Extras", "Redist", "en-us", "UE4PrereqSetup_x64.exe")):
        path = os.path.join(install_path, *rel)
        if os.path.isfile(path):
            return path
    return None
