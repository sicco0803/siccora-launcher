"""Abgleich mit dem Epic Launcher und Komponenten-Verwaltung, als eigener Prozess aufgerufen.

  egl_bridge.py import <appName>          - EGL-Installation an Legendary uebergeben (nur Verwaltungsdaten)
  egl_bridge.py export <appName>          - Legendary-Stand an den Epic Launcher zurueckmelden
  egl_bridge.py settags <appName> <a,b>   - gewaehlte Komponenten setzen (nur Verwaltungsdaten)
  egl_bridge.py prune <appName> <a,b>     - Dateien der abgewaehlten Komponenten a,b loeschen
  egl_bridge.py dropped <appName> <alt>   - nach Update im Pruef-Modus: nur in Version <alt> vorhandene Dateien loeschen
  egl_bridge.py adopt <appName> <Ordner>  - vorhandene Installation uebernehmen (z. B. aus Heroic)
  egl_bridge.py verify <appName> [<alteVersion>]
                                          - Nachkontrolle wie beim Epic Launcher: Dateien gegen Epics
                                            Pruefsummen; mit alter Version nur die vom Update geaenderten
  egl_bridge.py verify <appName> --repair - alles fuer "Ueberpruefen" pruefen (mit Siccora Core)
"""
import collections
import json
import os
import stat
import sys
import time

try:  # im Paket (entry.py) als backend-Modul, in der Entwicklung als Skript
    from . import lgd_run  # noqa: F401 - Einzelabruf statt Gesamt-Metadaten, Engines erlaubt
    from . import egl_sync, egl_v2, plat, rust_core
except ImportError:
    import lgd_run  # noqa: F401
    import egl_sync
    import egl_v2
    import plat
    import rust_core
from legendary.core import LegendaryCore

EPIC_LIST = os.path.join(egl_sync.PROGRAMDATA, "Epic", "UnrealEngineLauncher", "LauncherInstalled.dat")


def keep_installed_components(core, app):
    """Optionale Komponenten (Engine-Quellcode, Templates ...) vom Datentraeger ablesen.

    Der Epic Launcher speichert die Auswahl nur als interne IDs, die Legendary
    nicht versteht. Ohne diese Erkennung waeren nach der Uebernahme alle
    optionalen Teile "abgewaehlt". Eine Komponente gilt als installiert, wenn
    mehr als die Haelfte ihrer Dateien vorhanden ist.
    """
    igame = core.get_installed_game(app)
    manifest = core.load_manifest(core.get_installed_manifest(app)[0])
    total, present = collections.Counter(), collections.Counter()
    for fm in manifest.file_manifest_list.elements:
        exists = None
        for tag in fm.install_tags or []:
            if exists is None:
                exists = os.path.exists(os.path.join(igame.install_path, fm.filename))
            total[tag] += 1
            present[tag] += exists
    tags = [""] + sorted(t for t in total if present[t] * 2 > total[t])
    igame.install_tags = tags
    if not igame.install_size:  # der neue Epic Launcher nennt keine Groesse
        igame.install_size = sum(fm.file_size for fm in manifest.file_manifest_list.elements
                                 if not fm.install_tags or set(tags) & set(fm.install_tags))
    core.lgd.set_installed_game(app, igame)
    core.lgd.config.set(app, "install_tags", ",".join(tags))
    core.lgd.save_config()
    print(f"Erkannte Komponenten: {', '.join(t for t in tags if t) or 'keine optionalen'}")


def _epic_guid(app, path):
    """Epics Kennung der Installation in diesem Ordner - nur, wenn auch ihre Dateiliste da ist. Sonst ''"""
    store = os.path.join(path, ".egstore")
    for name in os.listdir(store) if os.path.isdir(store) else []:
        guid, ext = os.path.splitext(name)
        if ext != ".mancpn" or not os.path.isfile(os.path.join(store, guid + ".manifest")):
            continue
        try:
            with open(os.path.join(store, name), encoding="utf-8") as f:
                if json.load(f)["AppName"] == app:
                    return guid
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return ""


def _epic_folder(app):
    """Ordner aus der Gesamtliste des alten Epic Launchers - fuer den Fall, dass sein Einzel-Eintrag beschaedigt ist."""
    try:
        with open(EPIC_LIST, encoding="utf-8") as f:
            return next((e["InstallLocation"] for e in json.load(f)["InstallationList"] if e["AppName"] == app), None)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def adopt(core, app, path):
    """Vorhandenen Ordner als Installation uebernehmen - liest nur, veraendert keine Spieldateien.

    Ohne die Pruefung koennte ein falscher Ordner eingetragen und spaeter "repariert" werden.
    Optionale Komponenten zaehlen nicht mit: sie fehlen bei vielen Installationen zu Recht.
    """
    if core.is_installed(app):  # z. B. Fortsetzen nach einer Pause
        print(f"{app} ist bereits uebernommen")
        print("ADOPT_NEEDS_VERIFY" if core.get_installed_game(app).needs_verification else "ADOPT_VERIFIED")
        return 0
    game = core.get_game(app, update_meta=True)
    if not game:
        print(f"ERROR: {app} nicht in der Bibliothek")
        return 1
    guid = _epic_guid(app, path)
    manifest, igame = core.import_game(game, path, egl_guid=guid)
    if not guid:  # Liste kam frisch von Epic: ob die Dateien dazu passen, weiss noch niemand
        igame.needs_verification = True
    files = manifest.file_manifest_list.elements
    base = [f for f in files if not any(t for t in (f.install_tags or []))] or files
    found = sum(os.path.exists(os.path.join(path, f.filename)) for f in base)
    exe = (manifest.meta.launch_exe or "").lstrip("/")
    print(f"Gefunden: {found} von {len(base)} Dateien")
    if found * 2 < len(base) or (exe and not os.path.exists(os.path.join(path, exe))):
        print("ADOPT_WRONG_FOLDER")
        return 1
    if not core.lgd.lock_installed():
        print("ERROR: installed data lock")
        return 1
    core.install_game(igame)
    keep_installed_components(core, app)
    print("ADOPT_NEEDS_VERIFY" if igame.needs_verification else "ADOPT_VERIFIED")
    return 0


def _verify_with_core(core, app, tags, old_version, on_bad):
    """Siccora Core prueft. Gibt die Anzahl zurueck oder None, wenn Legendary pruefen soll."""
    igame = core.get_installed_game(app)

    def saved_list(version):  # wie lgd.load_manifest: aeltere Eintraege ohne Plattform im Namen
        paths = [core.lgd._get_manifest_filename(app, version, p) for p in (igame.platform, None)]
        return next((p for p in paths if os.path.isfile(p)), None)

    path = saved_list(igame.version)
    if not path:
        return None
    old = saved_list(old_version) if old_version and old_version != igame.version else None
    last, last_bytes, speed = time.time(), 0, 0.0

    def progress(e):
        nonlocal last, last_bytes, speed
        now = time.time()
        if now - last > 1:
            speed, last, last_bytes = (e["bytes"] - last_bytes) / 1048576 / (now - last), now, e["bytes"]
        print(f"Verification progress: {e['files']}/{e['total']} ({e['bytes'] * 100 / (e['size'] or 1):.1f}%) [{speed:.1f} MiB/s]", flush=True)

    return rust_core.verify(path, igame.install_path, tags, old, progress, on_bad)


def _verify_with_legendary(core, app, files, old_version, on_bad):
    from legendary.lfs.utils import validate_files
    from legendary.models.game import VerifyResult

    igame, check = core.get_installed_game(app), files
    if old_version and old_version != igame.version:
        old_data = core.lgd.load_manifest(app, old_version, igame.platform)
        if old_data:  # nur, was das Update geschrieben hat
            old = {f.filename: f.sha_hash for f in core.load_manifest(old_data).file_manifest_list.elements}
            check = [f for f in files if old.get(f.filename) != f.sha_hash]
        else:
            print("Alte Dateiliste nicht gefunden - pruefe alle Dateien")
    # Python-Zwischenspeicher (.pyc) schreibt der Unreal-Editor selbst neu - nicht pruefen (siehe lgd_run)
    check = [f for f in check if not f.filename.lower().endswith(".pyc")]
    if not check:
        return 0
    total, total_size = len(check), sum(f.file_size for f in check) or 1
    print(f"Nachkontrolle: {total} Dateien ({total_size / 1048576:.1f} MiB)", flush=True)
    processed, last, last_bytes, speed, shown = 0, time.time(), 0, 0.0, 0.0
    for num, (result, path, _h, read) in enumerate(validate_files(igame.install_path, [(f.filename, f.sha_hash.hex()) for f in check],
                                                                  case_insensitive=True), 1):
        processed += read
        now = time.time()
        if now - last > 1:
            speed, last, last_bytes = (processed - last_bytes) / 1048576 / (now - last), now, processed
        if num == total or now - shown >= 0.25:  # nicht jede Datei melden (DevKits: ueber eine Million)
            shown = now
            print(f"Verification progress: {num}/{total} ({processed * 100 / total_size:.1f}%) [{speed:.1f} MiB/s]", flush=True)
        if result != VerifyResult.HASH_MATCH:
            on_bad(path, "damaged" if result == VerifyResult.HASH_MISMATCH else "missing")
    return total


def verify(core, app, option=None):
    """Stimmen die installierten Dateien mit Epics Pruefsummen ueberein?

    option: alte Version = Nachkontrolle eines Updates (nur die davon geaenderten Dateien),
    "--repair" = alles fuer "Ueberpruefen" (nur mit Siccora Core, sonst prueft Legendary beim Reparieren selbst).
    Ausgabe im Format von Legendarys eigener Pruefung (die Oberflaeche zeigt dann Fortschritt).
    Dazu wird eine Reparatur-Liste geschrieben, in der alle guten Dateien stehen - ein anschliessendes
    "install --repair" laedt dann nur die defekten neu (ohne alles noch einmal zu pruefen).
    Liest nur, aendert keine Spieldateien.
    """
    repair = option == "--repair"
    old_version = None if repair else option
    igame = core.get_installed_game(app)
    tags = igame.install_tags or []
    if repair:  # dieselbe Auswahl wie Legendary: ohne Eintrag zaehlen alle Dateien
        saved = core.lgd.config.get(app, "install_tags", fallback=None)
        tags = None if saved is None else [t.strip() for t in saved.split(",")]
    bad = set()

    def on_bad(path, problem):
        bad.add(path)
        print(f'File does not match hash: "{path}"' if problem == "damaged" else f'File is missing: "{path}"', flush=True)

    def files():
        data, _ = core.get_installed_manifest(app)
        return data and [f for f in core.load_manifest(data).file_manifest_list.elements
                         if tags is None or not f.install_tags or any(t in tags for t in f.install_tags)]

    total = _verify_with_core(core, app, tags, old_version, on_bad)
    selected = None
    if total is None:
        selected = None if repair else files()
        if not selected:
            print("VERIFY_SKIPPED keine Dateiliste" if not repair else "VERIFY_SKIPPED Legendary prueft")
            return 0
        if bad:  # halbe Ergebnisse verwerfen - die Oberflaeche zaehlt mit
            print("VERIFY_RESTART", flush=True)
            bad.clear()
        total = _verify_with_legendary(core, app, selected, old_version, on_bad)
    if bad or repair:
        # gute Dateien mit Epics Pruefsumme eintragen - Legendary laedt nur, was hier fehlt
        with open(os.path.join(core.lgd.get_tmp_path(), f"{app}.repair"), "w", encoding="utf-8") as f:
            f.write("\n".join(f"{fm.sha_hash.hex()}:{fm.filename}" for fm in selected or files() if fm.filename not in bad))
    print(f"VERIFY_BAD {len(bad)}" if bad else f"VERIFY_OK {total}")
    return 0


def _long(path):
    """Windows-Pfad ohne 260-Zeichen-Grenze (DevKits haben sehr tiefe Ordner). Linux kennt die Grenze nicht."""
    path = os.path.abspath(path)
    if os.name != "nt":
        return path
    return path if path.startswith("\\\\?\\") else "\\\\?\\" + path


def _same_file(a, b):
    """Gleiche Groesse und Zeit? Die Groesse allein reicht nicht: Windows legt eine Kopie gleich in voller Groesse an, nach einem
    Abbruch ist der Rest leer. Die Zeit des Originals bekommt sie erst ganz am Ende. USB-Platten merken sie sich nur auf 10 ms oder ganze 2 Sekunden genau."""
    try:
        one, two = os.stat(a), os.stat(b)
    except OSError:
        return False
    limit = 2 if two.st_mtime_ns % 1_000_000_000 == 0 else 0.01
    return one.st_size == two.st_size and abs(one.st_mtime - two.st_mtime) <= limit


def _copy_all(src, dst):
    """Alles nach dst kopieren, was dort fehlt oder anders ist. -> None oder die Fehlermeldung

    Jede Datei bekommt ihren richtigen Namen erst, wenn sie fertig ist. Danach wird noch einmal verglichen - das ist zugleich
    die Kontrolle und faengt Dateien ein, die sich waehrenddessen geaendert haben.
    """
    import shutil
    root, target = _long(src), _long(dst)
    os.makedirs(target, exist_ok=True)
    for name in os.listdir(target):  # Rest eines Abbruchs
        if name.startswith(MOVE_PART):
            _force_remove(os.path.join(target, name))
    part = os.path.join(target, f"{MOVE_PART}{os.getpid()}")
    for attempt in range(3):
        todo, done, total = [], 0, 0
        for cur, dirs, names in os.walk(root, onerror=_raise):
            there = os.path.normpath(os.path.join(target, os.path.relpath(cur, root)))
            os.makedirs(there, exist_ok=True)  # auch leere Ordner
            for name in [d for d in dirs if _is_link(os.path.join(cur, d))] + [n for n in names if os.path.islink(os.path.join(cur, n))]:
                if not os.path.lexists(os.path.join(there, name)):
                    goal = os.readlink(os.path.join(cur, name))
                    plain = goal[4:] if goal.startswith("\\\\?\\") else goal
                    if os.path.isabs(plain) and _inside(plain, src):  # zeigt in die Installation: am neuen Ort auf die neue
                        goal = os.path.join(dst, os.path.relpath(plain, src))
                    try:
                        os.symlink(goal, os.path.join(there, name), target_is_directory=name in dirs)
                    except OSError as e:
                        return f"Verknuepfung {name} laesst sich am Ziel nicht anlegen - Original bleibt erhalten ({e})"
            dirs[:] = [d for d in dirs if not _is_link(os.path.join(cur, d))]
            for name in names:
                path = os.path.join(cur, name)
                if os.path.islink(path):
                    continue
                size = os.path.getsize(path)
                total += size
                if _same_file(path, os.path.join(there, name)):
                    done += size
                else:
                    todo.append((path, os.path.join(there, name), size))
        if not todo:
            print(f"MOVE_PROGRESS {total} {total}", flush=True)
            return None
        free = shutil.disk_usage(target).free
        if free < total - done:
            return f"Nicht genug Platz am Ziel ({free // 1048576} MB frei, {(total - done) // 1048576} MB noetig)"
        shown = 0.0
        for path, goal, size in todo:
            try:
                shutil.copy2(path, part)
                if os.path.lexists(goal):
                    _force_remove(goal)
                os.replace(part, goal)
            except FileNotFoundError:
                if os.path.exists(path):
                    raise
                # inzwischen geloescht - der naechste Durchgang sieht es
            done += size
            if time.time() - shown >= 0.5:
                shown = time.time()
                print(f"MOVE_PROGRESS {done} {total}", flush=True)
    return "Dateien aendern sich waehrend des Kopierens - bitte Editor/Spiel schliessen. Original bleibt erhalten"


MOVE_PART = ".siccora-umzug-"


def _raise(error):
    raise error  # os.walk uebergeht unlesbare Ordner sonst still - ihr Inhalt waere mit dem Original weg


def _is_link(path):
    return os.path.islink(path) or os.path.isjunction(path)


def _inside(path, root):
    path, root = (os.path.normcase(os.path.abspath(p)) for p in (path, root))
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _force_remove(path):
    if not os.path.islink(path):
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)  # schreibgeschuetzte Datei
    os.remove(path)


def _covered(old, new):
    """Gibt es die Datei am neuen Ort, und ist die alte nicht inzwischen neuer? Nach dem Vergleich kann noch etwas gespeichert haben."""
    if not os.path.lexists(new):
        return False
    if _is_link(old) or _is_link(new) or not os.path.isfile(old):
        return True
    return _same_file(old, new) or os.stat(old).st_mtime < os.stat(new).st_mtime - 0.01


def _clear_old(src, dst):
    """Original wegraeumen - nur, was es am neuen Ort auch gibt. Inzwischen Neues bleibt liegen."""
    root, target = _long(src), _long(dst)
    if not os.path.isdir(root):
        return
    kept = failed = 0
    folders = []
    for cur, dirs, names in os.walk(root):
        folders.append(cur)
        there = os.path.normpath(os.path.join(target, os.path.relpath(cur, root)))
        links = [d for d in dirs if _is_link(os.path.join(cur, d))]
        dirs[:] = [d for d in dirs if d not in links]  # nie hineingehen: was dahinter liegt, gehoert nicht zur Installation
        for name in names + links:
            path = os.path.join(cur, name)
            if not _covered(path, os.path.join(there, name)):
                kept += 1
                continue
            try:
                if os.path.isjunction(path) or os.path.islink(path) and os.path.isdir(path) and os.name == "nt":
                    os.rmdir(path)  # nur die Verknuepfung
                else:
                    _force_remove(path)
            except OSError as e:
                failed += 1
                print(f"WARNING: {path}: {e}")
    for cur in reversed(folders):  # von innen nach aussen
        try:
            os.rmdir(cur)  # scheitert, solange noch etwas darin liegt
        except OSError:
            pass
    if kept or failed:
        print(f"Am alten Ort geblieben: {kept} neue Dateien, {failed} nicht loeschbar", flush=True)


def move(core, app, src, dst):
    """Installation verschieben - auch in einen Unterordner oder auf ein anderes Laufwerk.

    src/dst sind die vollstaendigen Ordner (z. B. D:\\Devkit -> E:\\Work\\Devkit). Gleiches Laufwerk:
    nur umbenennen (Sekunden). Anderes Laufwerk: kopieren, vergleichen, dann erst Legendary auf den
    neuen Ort umstellen und das Original loeschen. Abgebrochen/neu gestartet: fertige Dateien werden
    uebersprungen; steht Legendary schon auf dem Ziel, wird nur noch das Original weggeraeumt.
    """
    igame = core.get_installed_game(app)
    if not igame:
        print(f"ERROR: {app} ist nicht installiert")
        return 1
    src, dst = os.path.abspath(src), os.path.abspath(dst)
    current = os.path.abspath(igame.install_path)
    if os.path.normcase(current) == os.path.normcase(dst):
        print("Neuer Ort ist bereits eingetragen - raeume das Original weg")
    else:
        if os.path.normcase(current) != os.path.normcase(src):
            print(f"ERROR: Installation liegt nicht mehr in {src}")
            return 1
        if _inside(dst, src):
            print("ERROR: Das Ziel liegt innerhalb der Installation")
            return 1
        same_drive = plat.same_volume(src if os.path.exists(src) else os.path.dirname(src), dst)
        if not os.path.isdir(_long(src)):
            # umbenannt, aber vor dem Eintragen abgebrochen? Sonst ist das Laufwerk gerade nicht da - dann nichts eintragen
            if not same_drive or not os.path.isdir(_long(dst)):
                print(f"ERROR: Ordner nicht gefunden: {src}")
                return 1
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            moved = False
            if not os.path.exists(dst) and same_drive:
                try:
                    os.rename(_long(src), _long(dst))  # gleiches Laufwerk: sofort, auch in einen Unterordner
                    moved = True
                    print("MOVE_PROGRESS 1 1", flush=True)
                except OSError as e:
                    if getattr(e, "winerror", None) in (5, 32):  # Zugriff verweigert / in Benutzung
                        print(f"ERROR: Dateien sind in Benutzung - bitte Editor/Spiel und Explorer-Fenster schliessen ({e})")
                        return 1
                    print(f"Umbenennen nicht moeglich ({e}) - kopiere stattdessen")
            if not moved:
                try:
                    problem = _copy_all(src, dst)
                except OSError as e:
                    problem = f"Kopieren fehlgeschlagen - Original bleibt erhalten ({e})"
                if problem:
                    print(f"ERROR: {problem}")
                    return 1
        if not core.lgd.lock_installed():
            print("ERROR: installed data lock")
            return 1
        igame.install_path = dst
        core.lgd.set_installed_game(app, igame)
        print("MOVE_RECORDED", flush=True)
    # Zusatzinhalte und Plugins liegen im selben Ordner und ziehen mit
    for other in core.lgd.get_installed_list():
        if other.app_name != app and other.install_path and _inside(other.install_path, src):
            if not core.lgd.lock_installed():
                print("ERROR: installed data lock")
                return 1
            other.install_path = os.path.normpath(os.path.join(dst, os.path.relpath(os.path.abspath(other.install_path), src)))
            core.lgd.set_installed_game(other.app_name, other)
    if os.path.isdir(_long(src)):
        print("Loesche das Original …", flush=True)
        _clear_old(src, dst)
    print("MOVE_DONE")
    return 0


def set_tags(core, app, tags):
    igame = core.get_installed_game(app)
    igame.install_tags = [""] + sorted(t for t in tags if t)
    core.lgd.set_installed_game(app, igame)
    core.lgd.config.set(app, "install_tags", ",".join(igame.install_tags))
    core.lgd.save_config()
    print(f"Gewaehlte Komponenten: {', '.join(igame.install_tags[1:]) or 'keine optionalen'}")


def prune(core, app, removed):
    """Dateien loeschen, die zu einer ABGEWAEHLTEN Komponente gehoeren und zu keiner gewaehlten.

    Dieselbe Regel wie in components.summarize() - geloescht wird also genau,
    was der Nutzer in der Vorschau bestaetigt hat. Dateien von Komponenten, die
    nie gewaehlt waren, und Basisdateien bleiben immer stehen.
    """
    igame = core.get_installed_game(app)
    selected = {t for t in igame.install_tags if t}
    removed = set(removed) - selected
    if not removed:
        print("Nichts zu entfernen")
        return
    manifest = core.load_manifest(core.get_installed_manifest(app)[0])
    targets = [fm for fm in manifest.file_manifest_list.elements
               if fm.install_tags and removed & set(fm.install_tags) and not selected & set(fm.install_tags)]
    _delete(os.path.abspath(igame.install_path), targets)


def dropped(core, app, old_version):
    """Nach einem Update im Pruef-Modus: Dateien loeschen, die es nur in der alten Version gab.

    Ein normales Update macht das selbst. Hat der Epic Launcher aber ein Update angefangen und nicht beendet,
    prueft Legendary erst alles und aktualisiert dann im Reparatur-Modus - der loescht weggefallene Dateien
    nicht. Geloescht wird genau, was in Epics alter Dateiliste stand und in der neuen fehlt; eigene Dateien
    (in keiner der beiden Listen) bleiben immer stehen.
    """
    igame = core.get_installed_game(app)
    if not old_version or old_version == igame.version:
        print("PRUNED 0 0 (keine alte Version)")
        return
    old_data = core.lgd.load_manifest(app, old_version, igame.platform)
    new_data, _ = core.get_installed_manifest(app)
    if not old_data or not new_data:
        print("PRUNED 0 0 (Dateiliste fehlt)")
        return
    keep = {fm.filename.lower() for fm in core.load_manifest(new_data).file_manifest_list.elements}
    targets = [fm for fm in core.load_manifest(old_data).file_manifest_list.elements if fm.filename.lower() not in keep]
    _delete(os.path.abspath(igame.install_path), targets)


def _delete(root, targets):
    """Dateien aus einer Dateiliste loeschen - nur innerhalb von root - und leer gewordene Ordner entfernen."""
    done = size = 0
    dirs = set()
    for i, fm in enumerate(targets, 1):
        path = os.path.abspath(os.path.join(root, fm.filename))
        if os.path.commonpath([root, path]) != root:
            continue  # nie ausserhalb des Installationsordners
        if os.path.isfile(path):
            try:
                if not os.stat(path).st_mode & stat.S_IWRITE:
                    os.chmod(path, stat.S_IWRITE)  # Epic liefert Quelltext schreibgeschuetzt aus
                os.remove(path)
                done += 1
                size += fm.file_size
                dirs.add(os.path.dirname(path))
            except OSError as e:
                print(f"WARNING: {fm.filename}: {e}")
        if i % 2000 == 0:
            print(f"PRUNE {i}/{len(targets)}", flush=True)
    # leer gewordene Ordner aufraeumen (nur innerhalb, von innen nach aussen)
    for d in sorted(dirs, key=len, reverse=True):
        while d != root and os.path.commonpath([root, d]) == root:
            try:
                os.rmdir(d)  # schlaegt fehl, sobald der Ordner nicht leer ist
            except OSError:
                break
            d = os.path.dirname(d)
    print(f"PRUNED {done} {size}", flush=True)


def report_v2(core, app):
    """Neuen Stand beim neuen Epic Launcher eintragen. -> None oder der Grund, warum nicht"""
    if egl_sync.egl_running():
        return "EGL_BUSY"
    ig = core.get_installed_game(app)
    raw, _ = core.get_installed_manifest(app)
    if not raw:
        return "eigene Dateiliste fehlt"
    files = core.load_manifest(raw)
    if files.meta.build_version != ig.version:
        return "eigene Dateiliste passt nicht zur Version"
    need = (files.meta.prereq_path or "").replace("\\", "/").lower()
    prereq = next((f.hash.hex() for f in files.file_manifest_list.elements if f.filename.lower() == need), None) if need else None
    return egl_v2.report(app, ig.version, os.path.normpath(ig.install_path), ig.install_tags or [],
                         egl_v2.own_manifest(core.lgd.path, app, ig.version), files.meta.launch_exe, files.meta.launch_command,
                         prereq, egl_sync.BACKUP_DIR, egl_sync.egl_running)


def main():
    action, app = sys.argv[1], sys.argv[2]
    core = LegendaryCore(timeout=120)  # Epics Asset-Liste ist sehr gross
    if not core.login():
        print("ERROR: Nicht angemeldet")
        return 1
    if action == "adopt":
        code = adopt(core, app, sys.argv[3])
        if code:
            return code
    elif action == "import":
        # Spielinfos von Epic (Titel, Startparameter) - ohne sie startet Legendary das Spiel nicht.
        # Nur wenn sie fehlen nachladen: das holt die ganze Liste und verzoegerte sonst jeden Start.
        game = core.get_game(app) or core.get_game(app, update_meta=True)
        if not game:
            print(f"ERROR: {app} nicht in der Bibliothek")
            return 1
        if core.is_installed(app):
            ig = core.get_installed_game(app)
            if not egl_sync.egl_is_newer(app, ig.version, ig.install_path, core.lgd.path):
                print(f"{app} ist bereits uebernommen")
                return 0
            # im Epic Launcher inzwischen aktualisiert/geaendert: dessen Stand neu uebernehmen
            # (nur unsere Verwaltungsdaten - Dateien bleiben unberuehrt)
            print("Der Epic Launcher hat einen neueren Stand - uebernehme ihn neu")
            core.lgd.remove_installed_game(app)
        core.get_assets(update_assets=True)
        if core.egl.programdata_path:  # alter Epic Launcher (unter Linux gibt es nur den neuen)
            core.egl.read_manifests()
        item = egl_v2.find(app)  # neuer Epic Launcher: gleiche Kennung und Dateiliste, nur anders notiert
        if item and app not in core.egl.manifests:
            core.egl.manifests[app] = {**item, "DisplayName": game.app_title}
        if app not in core.egl.manifests:  # Eintrag beschaedigt: aus dem Ordner selbst uebernehmen
            folder = _epic_folder(app)
            if not folder or not os.path.isdir(folder):
                print(f"ERROR: Eintrag des Epic Launchers zu {app} fehlt oder ist beschaedigt")
                return 1
            return adopt(core, app, folder)
        core.egl_import(app)
        if not core.is_installed(app):
            print(f"ERROR: Uebernahme von {app} fehlgeschlagen")
            return 1
        keep_installed_components(core, app)
    elif action == "export" and core.is_installed(app) and egl_v2.entry(app, core.get_installed_game(app).install_path):
        why = report_v2(core, app)
        print("EGL_BUSY Epic Launcher laeuft - Meldung folgt, sobald er geschlossen ist" if why == "EGL_BUSY"
              else f"EGL_SYNC nicht eingetragen: {why}" if why else "EGL_SYNC neuer Stand im neuen Epic Launcher eingetragen")
        return 0
    elif action == "export":
        if not core.egl.programdata_path or not os.path.isdir(core.egl.programdata_path):
            print("Kein (alter) Epic Launcher installiert - nichts zurueckzumelden")
            return 0
        if not core.is_installed(app):
            print(f"{app} ist nicht ueber Legendary installiert - nichts zurueckzumelden")
            return 0
        if egl_sync.egl_running():
            # er wuerde unseren Eintrag beim Beenden mit seinem alten Stand ueberschreiben
            print("EGL_BUSY Epic Launcher laeuft - Meldung folgt, sobald er geschlossen ist")
            return 0
        previous = egl_sync.snapshot(app)  # Legendarys Export ueberschreibt die Komponenten
        core.get_game(app, update_meta=True)
        core.egl_export(app)
        ig = core.get_installed_game(app)
        egl_sync.finish_export(app, ig.version, ig.install_path, ig.install_tags or [], previous)
    elif action == "move":
        return move(core, app, sys.argv[3], sys.argv[4])
    elif action == "verify":
        if not core.is_installed(app):
            print(f"ERROR: {app} ist nicht installiert")
            return 1
        return verify(core, app, sys.argv[3] if len(sys.argv) > 3 else None)
    elif action == "dropped":
        if not core.is_installed(app):
            print(f"ERROR: {app} ist nicht installiert")
            return 1
        dropped(core, app, sys.argv[3] if len(sys.argv) > 3 else None)
    elif action in ("settags", "prune"):
        if not core.is_installed(app):
            print(f"ERROR: {app} ist nicht uebernommen")
            return 1
        tags = [t for t in (sys.argv[3] if len(sys.argv) > 3 else "").split(",") if t]
        if action == "settags":
            set_tags(core, app, tags)
        else:
            prune(core, app, tags)
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
