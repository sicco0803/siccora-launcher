"""Unreal Engine unter Linux verwalten.

Epic verteilt die Linux-Engine nicht ueber den Launcher-Dienst, sondern als ZIP auf
unrealengine.com/linux (mit Anmeldung und Lizenz). Den Download selbst macht der Nutzer
im Browser - der Launcher hilft beim Rest:
  - Einrichten aus dem ZIP: sicher entpacken (kein Pfad ausserhalb des Ziels, keine
    Verweise nach draussen, Ausfuehrbar-Rechte wie im ZIP), mit Fortschritt und Abbrechen
  - Erkennen: selbst hinzugefuegte Ordner + was die Engine in ~/.config/Epic/UnrealEngine/
    Install.ini registriert hat
  - Starten, Startmenue-Eintrag, aus der Liste nehmen
Eine Engine ist gueltig, wenn Engine/Build/Build.version lesbar ist und
Engine/Binaries/Linux/UnrealEditor existiert.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import threading
import time
import zipfile

from . import plat
from .epic import _load, _save

REG = "linux_engines.json"          # {"added": [Pfade], "hidden": [Pfade]}
EDITOR = os.path.join("Engine", "Binaries", "Linux", "UnrealEditor")
_lock = threading.Lock()
_job = {"state": "idle"}            # Einrichten aus ZIP (es laeuft hoechstens eins)


def _key(path):
    return os.path.realpath(os.path.abspath(path))


def version_of(path):
    """(Anzeige "5.5.4", kurz "5.5") oder None, wenn das keine Linux-Engine ist."""
    try:
        with open(os.path.join(path, "Engine", "Build", "Build.version"), encoding="utf-8-sig") as f:
            data = json.load(f)
        major, minor, patch = int(data["MajorVersion"]), int(data["MinorVersion"]), int(data.get("PatchVersion", 0))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not os.path.isfile(os.path.join(path, EDITOR)):
        return None
    return f"{major}.{minor}.{patch}", f"{major}.{minor}"


def _registered():
    """Von der Engine selbst eingetragene Installationen (Install.ini, [Installations])."""
    from .projects import _engine_builds
    builds, _ = _engine_builds()
    return list(builds.values())


def engines(registered=None):
    """Alle gueltigen Linux-Engines, neueste zuerst."""
    reg = _load(REG, {"added": [], "hidden": []})
    hidden = {_key(p) for p in reg.get("hidden", [])}
    out, seen = [], set()
    for source, paths in (("added", reg.get("added", [])),
                          ("registered", _registered() if registered is None else registered)):
        for p in paths:
            k = _key(p)
            if k in seen or k in hidden:
                continue
            seen.add(k)
            v = version_of(k)
            if v:
                out.append({"path": k, "version": v[0], "short": v[1], "title": f"Unreal Engine {v[1]}",
                            "source": source, "desktop": os.path.isfile(_desktop_file(v[1]))})
    out.sort(key=lambda e: [-int(n) for n in e["version"].split(".")])
    return out


def versions_from(builds):
    """{"5.5": Pfad} - fuer Projekte mit EngineAssociation "5.5" (neueste Patch-Version gewinnt).
    builds = bereits gelesene Install.ini-Eintraege (vermeidet Rekursion mit projects)."""
    out = {}
    for e in reversed(engines(list(builds.values()))):
        out[e["short"]] = e["path"]
    return out


def add(path, owned=None):
    """owned: Ordner, den der Launcher selbst angelegt hat (Entpack-Ziel) - wird beim Deinstallieren
    komplett entfernt. Ohne: nur der Engine-Ordner selbst."""
    path = _key(path)
    if not version_of(path):
        return {"error": "invalid"}
    with _lock:
        reg = _load(REG, {"added": [], "hidden": []})
        reg["added"] = [p for p in reg.get("added", []) if _key(p) != path] + [path]
        reg["hidden"] = [p for p in reg.get("hidden", []) if _key(p) != path]
        if owned:
            reg.setdefault("owned", {})[path] = _key(owned)
        _save(REG, reg)
    return {"ok": True}


def forget(path):
    """Nur aus der Liste nehmen - die Dateien bleiben."""
    path = _key(path)
    with _lock:
        reg = _load(REG, {"added": [], "hidden": []})
        reg["added"] = [p for p in reg.get("added", []) if _key(p) != path]
        reg["hidden"] = [p for p in reg.get("hidden", []) if _key(p) != path] + [path]
        _save(REG, reg)
    v = version_of(path)
    if v:
        remove_desktop(v[1])
    return {"ok": True}


def start(path, uproject=None):
    path = _key(path)
    if not version_of(path):
        return False
    args = [os.path.join(path, EDITOR)] + ([uproject] if uproject else [])
    plat.start_detached(args, cwd=path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


# --- Startmenue-Eintrag -------------------------------------------------------
def _desktop_file(short):
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "applications", f"siccora-unreal-engine-{short}.desktop")


def _icon(path):
    for rel in (("Engine", "Source", "Programs", "UnrealVersionSelector", "Private", "Linux", "Resources", "Icon64.png"),
                ("Engine", "Content", "Slate", "Common", "UE_Logo_256.png"),
                ("Engine", "Content", "Editor", "Slate", "Icons", "UE_Logo_256.png")):
        icon = os.path.join(path, *rel)
        if os.path.isfile(icon):
            return icon
    return ""


def add_desktop(path):
    path = _key(path)
    v = version_of(path)
    if not v:
        return {"error": "invalid"}
    editor = os.path.join(path, EDITOR)
    target = _desktop_file(v[1])
    os.makedirs(os.path.dirname(target), exist_ok=True)
    lines = ["[Desktop Entry]", "Type=Application", f"Name=Unreal Engine {v[1]}",
             f"Comment=Unreal Editor {v[0]}", f'Exec="{editor}" %f', f"Path={path}",
             "Terminal=false", "Categories=Development;Graphics;"]
    icon = _icon(path)
    if icon:
        lines.append(f"Icon={icon}")
    with open(target, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return {"ok": True}


def remove_desktop(short):
    try:
        os.remove(_desktop_file(short))
    except FileNotFoundError:
        pass
    return {"ok": True}


# --- Einrichten aus Epics ZIP --------------------------------------------------
def _safe_name(name):
    """Pfad im ZIP -> Teile, oder None bei allem Verdaechtigen (absolut, .., Laufwerk)."""
    name = name.replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return parts


def _inside(path, root):
    root = os.path.realpath(root)
    return os.path.commonpath([os.path.realpath(path), root]) == root


# Entpackt ist Epics Linux-Engine ca. 2,75x so gross wie das ZIP (5.4.4: 24,8 GB -> 68 GB) - mit Reserve.
# Waehrend des Entpackens liegt das ZIP noch daneben, also braucht es ZIP + UNPACK x ZIP.
UNPACK = 3.0

RE_LINUX_ZIP = re.compile(r"^Linux_Unreal_Engine_\d+(\.\d+){1,3}\.zip$", re.I)


def target_parent():
    """Wohin Engines aus dem Launcher-Download kommen: eigener Engine-Ordner, sonst der
    Installationsordner aus den Einstellungen, sonst ~/UnrealEngine."""
    from . import settings
    return settings.get("engineDir") or settings.get("installDir") or os.path.join(os.path.expanduser("~"), "UnrealEngine")


def default_parent():
    parent = target_parent()
    os.makedirs(parent, exist_ok=True)
    return parent


def download_begin(name, size, cancel):
    """Epics Linux-Seite (im Launcher) hat einen Download gestartet. -> (ZIP-Pfad, Zielordner) oder Fehlertext."""
    if not RE_LINUX_ZIP.match(name or ""):
        return None, "notengine"
    with _lock:
        if busy():
            return None, "busy"
        try:
            parent = default_parent()
        except OSError:
            return None, "notwritable"
        if not os.access(parent, os.W_OK):
            return None, "notwritable"
        if os.path.exists(os.path.join(parent, os.path.splitext(name)[0])):
            return None, "exists"
        if size and shutil.disk_usage(parent).free < size * (1 + UNPACK) + 1024 ** 3:  # ZIP + entpackt + Reserve
            return None, "space"
        zip_path = os.path.join(parent, name)
        _job.clear()
        _job.update(state="downloading", dest=os.path.join(parent, os.path.splitext(name)[0]), total=size or 0,
                    done=0, started=time.time(), cancel=False, error=None, cancel_fn=cancel,
                    title=_title_from(name))
    return (zip_path, parent), None


MAX_ZIP = 80 * 1024 ** 3  # groesser ist keine Linux-Engine von Epic


def download_ok(received, parent):
    """Waehrend des Downloads: unter der Obergrenze, und es bleibt Platz fuers Entpacken (UNPACK x ZIP) + 1 GB."""
    if received > MAX_ZIP:
        return False
    try:
        return shutil.disk_usage(parent).free > received * UNPACK + 1024 ** 3
    except OSError:
        return False


def download_pause():
    """Engine-Download anhalten (nur bei bekannter Groesse - Fortsetzen braucht HTTP Range)."""
    if _job.get("state") == "downloading" and _job.get("total") and not _job.get("paused"):
        _job.update(paused=True, paused_at=time.time())
    return {"ok": True}


def download_resume():
    if _job.get("state") == "downloading" and _job.get("paused"):
        # Pausenzeit nicht in Geschwindigkeit/Restzeit einrechnen
        _job["started"] = (_job.get("started") or time.time()) + time.time() - (_job.get("paused_at") or time.time())
        _job.update(paused=False, paused_at=None)
    return {"ok": True}


def download_paused():
    return bool(_job.get("paused"))


def download_abort(reason):
    _job["cancel"] = True
    _job["abort"] = reason


def download_progress(done, total=None):
    _job["done"] = done
    if total:
        _job["total"] = total


def download_finished(zip_path, parent, ok, error=None):
    if not ok:
        try:
            os.remove(zip_path)
        except OSError:
            pass
        if _job.get("abort") == "space":
            _job.update(state="failed", error="space")
        else:
            _job.update(state="canceled" if _job.get("cancel") else "failed", error=error)
        return
    _job["state"] = "idle"
    res = import_start(zip_path, parent, delete_zip=True)
    if "error" in res:
        _job.update(state="failed", error=res["error"])


def import_start(zip_path, parent, delete_zip=False):
    """Entpackt das ZIP nach <parent>/<Name des ZIPs> - im Hintergrund, Stand ueber import_status().
    delete_zip: das ZIP danach loeschen (nur fuer den Download aus dem Launcher - nie fuer ein vom
    Nutzer gewaehltes ZIP)."""
    with _lock:
        if busy():
            return {"error": "busy"}
        if not (zip_path or "").lower().endswith(".zip") or not os.path.isfile(zip_path):
            return {"error": "nozip"}
        if not os.path.isdir(parent or ""):
            return {"error": "noparent"}
        try:
            zf = zipfile.ZipFile(zip_path)
            members = zf.infolist()
        except (OSError, zipfile.BadZipFile):
            return {"error": "badzip"}
        # Epic-Engine erkennen: es muss eine Build.version und der Linux-Editor darin sein
        flat = {m.filename.replace("\\", "/") for m in members}
        if not any(n.endswith("Engine/Build/Build.version") for n in flat) or \
                not any(n.endswith("Engine/Binaries/Linux/UnrealEditor") for n in flat):
            zf.close()
            return {"error": "notengine"}
        dest = os.path.join(parent, os.path.splitext(os.path.basename(zip_path))[0])
        if os.path.exists(dest):
            zf.close()
            return {"error": "exists", "dest": dest}
        total = sum(m.file_size for m in members)
        if shutil.disk_usage(parent).free < total + 1024 ** 3:
            zf.close()
            return {"error": "space", "needGb": round(total / 1024 ** 3, 1)}
        title = _job.get("title") or _title_from(os.path.basename(zip_path))
        _job.clear()
        _job.update(state="running", dest=dest, total=total, done=0, files=len(members), started=time.time(),
                    cancel=False, error=None, title=title)
    threading.Thread(target=_extract, args=(zf, members, dest, zip_path if delete_zip else None), daemon=True).start()
    return {"ok": True, "dest": dest}


def _extract(zf, members, dest, delete_zip=None):
    os.makedirs(dest)
    links = []
    try:
        for m in members:
            if _job["cancel"]:
                raise InterruptedError
            parts = _safe_name(m.filename)
            if parts is None:
                continue  # verdaechtiger Pfad: ueberspringen
            target = os.path.join(dest, *parts)
            if not _inside(os.path.dirname(target) if not m.is_dir() else target, dest):
                continue
            mode = (m.external_attr >> 16) & 0xFFFF
            if m.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            if stat.S_ISLNK(mode):
                links.append((target, zf.read(m).decode("utf-8", "replace")))
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(m) as src, open(target, "wb") as out:
                while chunk := src.read(4 * 1024 * 1024):
                    if _job["cancel"]:
                        raise InterruptedError
                    out.write(chunk)
                    _job["done"] += len(chunk)
            # nur die Ausfuehrbar-Rechte aus dem ZIP uebernehmen - nie setuid/setgid/sticky
            os.chmod(target, 0o755 if mode & 0o111 else 0o644)
        # Verweise zuletzt - und nur, wenn sie innerhalb der Engine bleiben
        for target, link in links:
            resolved = os.path.normpath(os.path.join(os.path.dirname(target), link))
            if os.path.isabs(link) or not _inside(resolved, dest) or not _inside(os.path.dirname(target), dest):
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if not os.path.lexists(target):
                os.symlink(link, target)
        engine = dest if version_of(dest) else next(
            (os.path.join(dest, d) for d in os.listdir(dest) if version_of(os.path.join(dest, d))), None)
        if not engine:
            raise ValueError("notengine")
        add(engine, owned=dest)
        _job.update(state="done", engine=engine, version=version_of(engine)[0], finished=time.time())
    except InterruptedError:
        shutil.rmtree(dest, ignore_errors=True)  # halb Entpacktes wieder weg - es war unser neuer Ordner
        _job.update(state="canceled")
    except Exception as e:  # noqa: BLE001 - Meldung an die Oberflaeche
        shutil.rmtree(dest, ignore_errors=True)
        _job.update(state="failed", error=str(e) or type(e).__name__)
    finally:
        zf.close()
        if delete_zip:
            try:
                os.remove(delete_zip)
            except OSError:
                pass


def _title_from(zip_name):
    m = re.search(r"(\d+(?:\.\d+){1,3})", zip_name or "")
    return f"Unreal Engine {m.group(1)} (Linux)" if m else "Unreal Engine (Linux)"


def _unsafe_target(folder):
    """Nie loeschen: Wurzel, Home, Systemordner oder zu flache Pfade."""
    folder = _key(folder)
    home = _key(os.path.expanduser("~"))
    protected = {"/", home, _key(os.path.join(home, "UnrealEngine")), _key(os.path.join(home, "Downloads"))}
    if folder in protected or len([p for p in folder.split(os.sep) if p]) < 3:
        return True
    return folder.startswith(("/usr", "/etc", "/bin", "/sbin", "/lib", "/boot", "/proc", "/sys", "/dev", "/var"))


def uninstall(path):
    """Engine von der Platte entfernen (im Hintergrund, Stand ueber as_job())."""
    path = _key(path)
    v = version_of(path)
    if not v:
        return {"error": "invalid"}
    reg = _load(REG, {"added": [], "hidden": []})
    owned = (reg.get("owned") or {}).get(path)
    # das Entpack-Ziel nur, wenn die Engine wirklich darin liegt
    folder = owned if owned and _inside(path, owned) else path
    if _unsafe_target(folder):
        return {"error": "unsafe"}
    with _lock:
        if busy():
            return {"error": "busy"}
        _job.clear()
        _job.update(state="removing", dest=folder, title=f"Unreal Engine {v[0]} (Linux)", started=time.time(),
                    cancel=False, error=None, total=0, done=0)
    threading.Thread(target=_remove, args=(path, folder, v[1]), daemon=True).start()
    return {"ok": True}


def _remove(engine, folder, short):
    shutil.rmtree(folder, ignore_errors=True)  # folgt keinen Verweisen nach aussen
    with _lock:
        reg = _load(REG, {"added": [], "hidden": []})
        reg["added"] = [p for p in reg.get("added", []) if _key(p) != engine]
        (reg.get("owned") or {}).pop(engine, None)
        _save(REG, reg)
    if not any(e["short"] == short for e in engines()):
        remove_desktop(short)
    if os.path.exists(folder):
        _job.update(state="failed", error="remove", finished=time.time())
    else:
        _job.update(state="removed", finished=time.time())


def _tree_size(folder):
    total = 0
    for root, _dirs, files in os.walk(folder):
        for f in files:
            try:
                st = os.lstat(os.path.join(root, f))
                if stat.S_ISREG(st.st_mode):
                    total += st.st_size
            except OSError:
                pass
    return total


def move(path, new_parent):
    """Engine in einen anderen Ordner verschieben (im Hintergrund, Stand ueber as_job()).
    Gleiches Laufwerk: nur umbenennen. Anderes Laufwerk: kopieren, erst danach das Original loeschen -
    bei Abbruch/Fehler bleibt die Engine unversehrt am alten Ort."""
    path = _key(path)
    v = version_of(path)
    if not v:
        return {"error": "invalid"}
    reg = _load(REG, {"added": [], "hidden": []})
    owned = (reg.get("owned") or {}).get(path)
    folder = owned if owned and _inside(path, owned) else path   # den ganzen Ordner, den wir angelegt haben
    new_parent = _key(new_parent or "")
    if not os.path.isdir(new_parent):
        return {"error": "noparent"}
    if not os.access(new_parent, os.W_OK):
        return {"error": "notwritable"}
    if os.path.dirname(folder) == new_parent:
        return {"error": "same"}
    if _inside(new_parent, folder):
        return {"error": "inside"}
    if _unsafe_target(folder):
        return {"error": "unsafe"}
    target = os.path.join(new_parent, os.path.basename(folder))
    if os.path.lexists(target):
        return {"error": "exists", "dest": target}
    same_disk = os.stat(folder).st_dev == os.stat(new_parent).st_dev
    total = 0 if same_disk else _tree_size(folder)
    if not same_disk and shutil.disk_usage(new_parent).free < total + 1024 ** 3:
        return {"error": "space", "needGb": round(total / 1024 ** 3, 1)}
    with _lock:
        if busy():
            return {"error": "busy"}
        _job.clear()
        _job.update(state="moving", src=folder, dest=target, title=f"Unreal Engine {v[0]} (Linux)", started=time.time(),
                    cancel=False, error=None, total=total, done=0)
    threading.Thread(target=_move, args=(path, folder, target, v[1], same_disk, bool(owned)), daemon=True).start()
    return {"ok": True, "dest": target}


def _copy_tree(src, dst):
    """Kopie mit Fortschritt und Abbrechen. Verweise bleiben Verweise, Rechte ohne setuid/setgid."""
    os.makedirs(dst)
    for root, dirs, files in os.walk(src):  # folgt keinen Verweisen
        rel = os.path.relpath(root, src)
        troot = dst if rel == "." else os.path.join(dst, rel)
        for name in dirs + files:
            if _job["cancel"]:
                raise InterruptedError
            s, t = os.path.join(root, name), os.path.join(troot, name)
            st = os.lstat(s)
            if stat.S_ISLNK(st.st_mode):
                os.symlink(os.readlink(s), t)
            elif stat.S_ISDIR(st.st_mode):
                os.makedirs(t, exist_ok=True)
                os.chmod(t, stat.S_IMODE(st.st_mode) & 0o777)
            elif stat.S_ISREG(st.st_mode):
                with open(s, "rb") as fi, open(t, "wb") as fo:
                    while chunk := fi.read(4 * 1024 * 1024):
                        if _job["cancel"]:
                            raise InterruptedError
                        fo.write(chunk)
                        _job["done"] += len(chunk)
                os.chmod(t, stat.S_IMODE(st.st_mode) & 0o777)


def _move(engine, folder, target, short, same_disk, owned):
    copied = False
    try:
        if same_disk:
            os.rename(folder, target)
        else:
            _copy_tree(folder, target)
            copied = True
            shutil.rmtree(folder, ignore_errors=True)  # erst jetzt das Original weg
        new_engine = _key(os.path.join(target, os.path.relpath(engine, folder)))
        if not version_of(new_engine):
            raise ValueError("notengine")
        had_desktop = os.path.isfile(_desktop_file(short))
        with _lock:
            reg = _load(REG, {"added": [], "hidden": []})
            reg["added"] = [p for p in reg.get("added", []) if _key(p) != engine] + [new_engine]
            own = reg.get("owned") or {}
            own.pop(engine, None)
            if owned:
                own[new_engine] = _key(target)
            reg["owned"] = own
            _save(REG, reg)
        if had_desktop:
            add_desktop(new_engine)  # Startmenue-Eintrag zeigt auf den neuen Ort
        _job.update(state="moved", engine=new_engine, finished=time.time())
    except InterruptedError:
        shutil.rmtree(target, ignore_errors=True)  # nur die halbe Kopie - das Original ist unberuehrt
        _job.update(state="canceled", finished=time.time())
    except Exception as e:  # noqa: BLE001 - Meldung an die Oberflaeche
        if not same_disk and not copied:
            shutil.rmtree(target, ignore_errors=True)
        _job.update(state="failed", error=str(e) or type(e).__name__, finished=time.time())


JOB_ID = -1  # Platz in der Downloads-Liste (echte Auftraege haben positive Nummern)


def as_job():
    """Der laufende/letzte Engine-Auftrag im Format der Downloads-Liste - oder None."""
    from .i18n import tr
    j = dict(_job)
    st = j.get("state")
    if st in (None, "idle") or j.get("cleared"):
        return None
    total, done = j.get("total") or 0, j.get("done") or 0
    elapsed = max(time.time() - (j.get("started") or time.time()), 0.001)
    paused = st == "downloading" and j.get("paused")
    speed = done / 1048576 / elapsed if st in ("downloading", "running", "moving") and not paused else 0
    left = (total - done) / 1048576 / speed if speed > 0 and total > done else 0
    eta = f"{int(left // 60)}:{int(left % 60):02d}" if left < 3600 else f"{int(left // 3600)}:{int(left % 3600 // 60):02d} h"
    status = {"downloading": "running", "running": "running", "removing": "running", "moving": "running",
              "done": "done", "removed": "done", "moved": "done", "failed": "failed", "canceled": "cancelled"}.get(st, "failed")
    if paused:
        status = "paused"
    msg = {"downloading": tr("Lade von Epic – danach wird die Engine automatisch eingerichtet."),
           "running": tr("Entpacke und richte ein …"),
           "removing": tr("Wird entfernt …"),
           "done": tr("Eingerichtet in {path}", path=j.get("engine") or j.get("dest") or ""),
           "removed": tr("Entfernt: {path}", path=j.get("dest") or ""),
           "moving": tr("Wird verschoben nach {path} …", path=j.get("dest") or ""),
           "moved": tr("Verschoben nach {path}", path=j.get("engine") or j.get("dest") or ""),
           "canceled": tr("Abgebrochen."),
           }.get(st)
    if paused:
        msg = tr("Pausiert – geht beim Fortsetzen an derselben Stelle weiter.")
    if st == "failed":
        err = j.get("error") or ""
        msg = {"space": tr("Zu wenig Speicherplatz im Zielordner für Download und Entpacken."),
               "remove": tr("Nicht alle Dateien ließen sich löschen: {path}", path=j.get("dest") or ""),
               }.get(err, tr("Fehler: {msg}", msg=err))
    removing = st in ("removing", "removed") or (st == "failed" and j.get("error") == "remove")
    moving = st in ("moving", "moved") or (st in ("failed", "canceled") and j.get("src"))
    return {"id": JOB_ID, "linux": True, "appName": "linux-engine", "title": j.get("title") or "Unreal Engine (Linux)",
            "action": "uninstall" if removing else "linuxmove" if moving else "linuxengine",
            "label": tr("Deinstallieren") if removing else tr("Verschieben") if moving else tr("Engine"), "status": status,
            "phase": {"downloading": "download", "running": "extract"}.get(st, ""),
            "progress": round(100 * done / total, 1) if total else 0,
            "downloadMb": round(total / 1048576, 1) if st == "downloading" else 0,
            "pausable": st == "downloading" and bool(total),
            "downloadedMb": round(done / 1048576, 1), "speed": speed, "eta": eta, "message": msg,
            "dest": j.get("dest")}


def busy():
    return _job.get("state") in ("downloading", "running", "removing", "moving")


def shutdown(wait=10):
    """Launcher wird beendet: Download bzw. Entpacken abbrechen und kurz warten, bis die Reste
    weg sind (sonst bliebe eine halbe Engine liegen, die den naechsten Versuch blockiert).
    Ein laufendes Entfernen wird nicht unterbrochen - das ist nach dem Neustart ohnehin unvollstaendig."""
    st = _job.get("state")
    if st == "downloading":
        zip_part = os.path.join(os.path.dirname(_job.get("dest") or ""), os.path.basename(_job.get("dest") or "") + ".zip.part")
        import_cancel()
        try:
            os.remove(zip_part)
        except OSError:
            pass
    elif st in ("running", "moving"):  # Entpacken / Kopieren: abbrechen, halbe Kopie wird geloescht
        import_cancel()
        end = time.time() + wait
        while _job.get("state") == st and time.time() < end:
            time.sleep(0.2)


def clear_finished():
    if _job.get("state") in ("done", "removed", "moved", "failed", "canceled"):
        _job["cleared"] = True


def import_status():
    j = {k: v for k, v in _job.items() if k != "cancel_fn"}
    if j.get("state") in ("running", "downloading") and j.get("total"):
        j["progress"] = round(100 * j["done"] / j["total"], 1)
    return j


def import_cancel():
    if _job.get("state") in ("running", "moving"):  # (Entfernen laesst sich nicht abbrechen)
        _job["cancel"] = True
    elif _job.get("state") == "downloading" and _job.get("cancel_fn"):
        _job["cancel"] = True
        _job["cancel_fn"]()
    return {"ok": True}


def latest_known(library_items):
    """Neueste UE-Version, die Epic anbietet (aus der Bibliothek, ohne Vorschauversionen) -> "5.9" oder None."""
    best = None
    for i in library_items:
        m = re.fullmatch(r"UE_(\d+)\.(\d+)", i.get("appName") or "")
        if m and "preview" not in (i.get("title") or "").lower():
            v = (int(m.group(1)), int(m.group(2)))
            best = max(best, v) if best else v
    return f"{best[0]}.{best[1]}" if best else None
