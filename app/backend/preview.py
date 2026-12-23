"""Update-Vorschau: was ein Update tun WUERDE - liest nur, schreibt nichts.

Vergleicht die Dateiliste (Manifest) der installierten Version mit der
aktuellen von Epic. Bewusst ohne Legendarys Installationsablauf: der hat bei
UE 5.5 schon vor der Rueckfrage Dateien geloescht.
"""
import glob
import json
import os
import shutil
import threading
import types

from . import egl_v2
from .i18n import tr

EGL_MANIFESTS = r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests"


def _egl_item(app_name):
    for path in glob.glob(os.path.join(EGL_MANIFESTS, "*.item")):
        try:
            with open(path, encoding="utf-8") as f:
                item = json.load(f)
        except (OSError, ValueError):
            continue
        if item.get("AppName") == app_name:
            return item
    return egl_v2.find(app_name)



_SPACE_RESERVE = 1024 ** 3   # 1 GiB Luft fuer Zwischenspeicher, Logs und Rundungen


def _peak_space(old_files, new_files, changed, added):
    """Wie viel Platz das Update hoechstens zusaetzlich braucht - gerechnet wie Legendary selbst.

    Dateien werden nacheinander ersetzt: die neue Fassung wird fertig geschrieben, dann verschwindet die
    alte. Es braucht also nie Platz fuer alle neuen Dateien auf einmal, sondern nur den hoechsten
    Zwischenstand (Zuwachs bis dahin + die Datei, die gerade geschrieben wird). Entfernte Dateien
    werden erst am Ende geloescht und zaehlen hier nicht.
    """
    current = peak = 0
    for name in sorted(new_files, key=str.lower):
        if name in added:
            current += new_files[name].file_size
            peak = max(peak, current)
        elif name in changed:
            current += new_files[name].file_size
            peak = max(peak, current)
            current -= old_files[name].file_size
    return peak


def _download_chunks(old_files, new_files, changed, added):
    """Bausteine (Chunks), die das Update wirklich laedt - gezaehlt wie Legendary selbst.

    Ein alter Baustein wird nur wiederverwendet, wenn er in derselben Datei steckt und dort weit genug reicht. Liegt er
    in einer anderen Datei (umbenannt, verschoben), wird er neu geladen. Vorher zaehlte die Vorschau jeden irgendwo
    vorhandenen Baustein als gespart und lag zu niedrig (ARK DevKit: 87 statt 90 GB, Mike 22.12.2026).
    """
    load = {cp.guid_num for name in added if not new_files[name].symlink_target for cp in new_files[name].chunk_parts}
    for name in changed:
        if new_files[name].symlink_target:
            continue
        have = {}
        for cp in old_files[name].chunk_parts:
            have.setdefault(cp.guid_num, []).append((cp.offset, cp.offset + cp.size))
        for cp in new_files[name].chunk_parts:
            if cp.guid_num not in load and not any(start <= cp.offset and cp.offset + cp.size <= end
                                                   for start, end in have.get(cp.guid_num, ())):
                load.add(cp.guid_num)
    return load


def _installed_manifest(service, app_name, local):
    """Manifest der installierten Version - vom Epic Launcher oder von Legendary."""
    core = service.core
    if local["source"] == "legendary":
        igame = core.lgd.get_installed_game(app_name)
        data = core.lgd.load_manifest(app_name, igame.version, igame.platform)
        return core.load_manifest(data) if data else None
    item = _egl_item(app_name)
    if not item:
        return None
    path = os.path.join(item["InstallLocation"], ".egstore", f"{item['InstallationGuid']}.manifest")
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return core.load_manifest(f.read())


def _present_tags(manifest, root):
    """Optionale Komponenten, von denen mehr als die Haelfte der Dateien da ist."""
    total, present = {}, {}
    for fm in manifest.file_manifest_list.elements:
        if not fm.install_tags:
            continue
        exists = os.path.exists(os.path.join(root, fm.filename))
        for tag in fm.install_tags:
            total[tag] = total.get(tag, 0) + 1
            present[tag] = present.get(tag, 0) + exists
    return sorted(t for t in total if present[t] * 2 > total[t])


def _selected(fm, tags):
    return not fm.install_tags or any(t in tags for t in fm.install_tags)


# Live-Stand fuer die Oberflaeche ("Lade Dateiliste von Epic ..."), wird parallel abgefragt
progress = {"step": ""}


def _installed_tags(core, app_name, local):
    """Gewaehlte Komponenten: bei Launcher-Installationen kennt Legendary sie schon (schnell),
    beim Epic Launcher werden sie von der Platte abgelesen (bei DevKits ueber eine Minute)."""
    if local["source"] == "legendary":
        igame = core.lgd.get_installed_game(app_name)
        if igame and igame.install_tags:
            return sorted(t for t in igame.install_tags if t)
    return None


def update_preview(service, app_name):
    try:
        return _update_preview(service, app_name)
    finally:
        progress["step"] = ""


def _update_preview(service, app_name):
    local = service.installed().get(app_name)
    if not local:
        return {"error": tr("Nicht installiert.")}
    item = service.find(app_name)
    if not item:
        return {"error": tr("Eintrag nicht in der Bibliothek - bitte einmal „Aktualisieren“.")}

    core = service.core
    progress["step"] = "login"
    core.login()

    # neue Dateiliste schon laden, waehrend die installierte eingelesen wird
    game = types.SimpleNamespace(namespace=item["namespace"], catalog_item_id=item["catalogItemId"], app_name=app_name)
    fetched = {}

    def fetch():
        try:
            fetched["bytes"] = core.get_cdn_manifest(game)[0]
        except Exception as e:  # im Hauptablauf weiterwerfen
            fetched["error"] = e
    loader = threading.Thread(target=fetch, daemon=True)
    loader.start()
    progress["step"] = "read"
    old = _installed_manifest(service, app_name, local)
    if old is None:
        return {"error": tr("Dateiliste der installierten Version nicht gefunden - Vorschau nicht möglich.")}
    progress["step"] = "download"
    loader.join()
    if "error" in fetched:
        raise fetched["error"]
    progress["step"] = "unpack"
    new = core.load_manifest(fetched["bytes"])

    root = local["path"]
    progress["step"] = "compare"
    tags = _installed_tags(core, app_name, local)
    if tags is None:
        progress["step"] = "disk"
        tags = _present_tags(old, root)
        progress["step"] = "compare"
    old_files = {fm.filename: fm for fm in old.file_manifest_list.elements if _selected(fm, tags)}
    new_files = {fm.filename: fm for fm in new.file_manifest_list.elements if _selected(fm, tags)}

    changed = [f for f, fm in new_files.items() if f in old_files and old_files[f].hash != fm.hash]
    added = [f for f in new_files if f not in old_files]
    removed = [f for f in old_files if f not in new_files]

    sizes = {c.guid_num: c.file_size for c in new.chunk_data_list.elements}
    download = sum(sizes.get(g, 0) for g in _download_chunks(old_files, new_files, changed, added))

    write = sum(new_files[f].file_size for f in changed + added)
    need = _peak_space(old_files, new_files, set(changed), set(added))
    old_size = sum(fm.file_size for fm in old_files.values())
    new_size = sum(fm.file_size for fm in new_files.values())
    free = shutil.disk_usage(root).free

    up_to_date = not (changed or added or removed)
    # Gleiche Dateien und gleiche Manifest-Version, nur Epics Asset-Liste nennt eine andere Nummer:
    # nichts zu tun - merken, damit der Update-Hinweis verschwindet
    acknowledged = bool(up_to_date and old.meta.build_version == new.meta.build_version
                        and item.get("latest") and item["latest"] != local["version"])
    if acknowledged:
        service.ack_version(app_name, item["latest"])

    return {
        "appName": app_name,
        "acknowledged": acknowledged,
        "title": item["title"],
        "path": root,
        "source": local["source"],
        "oldVersion": old.meta.build_version,
        "newVersion": new.meta.build_version,
        "upToDate": up_to_date,
        "components": tags,
        "changed": len(changed),
        "added": len(added),
        "removed": len(removed),
        "removedSample": sorted(removed)[:12],
        "downloadMb": download / 1024 / 1024,
        "writeMb": write / 1024 / 1024,
        "sizeChangeMb": (new_size - old_size) / 1024 / 1024,
        "freeMb": free / 1024 / 1024,
        "needMb": need / 1024 / 1024,
        "enoughSpace": free > need * 1.05 + _SPACE_RESERVE,
    }
