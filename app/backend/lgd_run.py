"""Startet Legendary mit zwei Anpassungen fuer Unreal-Arbeit.

Original-Legendary laedt vor jeder Installation die Metadaten der GESAMTEN
Bibliothek (bei 4700+ Eintraegen -> HTTP 429 von Epic) und blendet dabei alle
Unreal-Engine-Eintraege aus. Hier wird nur der eine benoetigte Eintrag
geholt, Engines eingeschlossen. Aufruf wie das normale legendary-Programm:

    python lgd_run.py -y install <appName> ...
"""
try:  # zuerst - noch vor Legendary
    from . import no_wmi  # noqa: F401
except ImportError:
    import no_wmi  # noqa: F401
import json
import logging
import multiprocessing
import os
import posixpath
import shlex
import shutil
import stat
import subprocess
import sys
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor

import legendary.core as lcore
from legendary.downloader.mp import manager as dl_manager
from legendary.downloader.mp.manager import DLManager
from legendary.downloader.mp.workers import DLWorker, FileWorker
from legendary.models.downloading import AnalysisResult, FileTask, TaskFlags
from legendary.models.game import Game, Sidecar
from legendary.models.manifest import ManifestComparison

try:  # im Paket als backend-Modul, in der Entwicklung als Skript
    from . import fabdl, net_retry, rust_core, winargs  # noqa: F401 - net_retry: Epic-Anfragen wiederholen
except ImportError:
    import fabdl
    import net_retry  # noqa: F401
    import rust_core
    import winargs


def refresh_single(core, app_name, platform="Windows"):
    """Metadaten genau eines Eintrags aktualisieren (auch Engines)."""
    infos = {}
    for plat in {"Windows", platform} | core.get_installed_platforms():
        core.get_assets(update_assets=True, platform=plat)
        asset = next((a for a in core.lgd.assets.get(plat, []) if a.app_name == app_name), None)
        if asset:
            infos[plat] = asset
    if not infos:
        return None
    first = infos.get("Windows") or next(iter(infos.values()))
    meta = core.egs.get_game_info(first.namespace, first.catalog_item_id) or {"title": "Unknown"}

    sidecar = None
    if first.sidecar_rev > 0:
        manifest_info = core.egs.get_game_manifest(first.namespace, first.catalog_item_id, app_name)["elements"][0]
        if "sidecar" in manifest_info:
            sidecar = Sidecar(config=json.loads(manifest_info["sidecar"]["config"]), rev=manifest_info["sidecar"]["rvn"])

    game = Game(app_name=app_name, app_title=meta["title"], metadata=meta, asset_infos=infos, sidecar=sidecar)
    core.lgd.set_game_meta(app_name, game)
    return game


# Asset, das nur ueber Fab kommt (steht nicht in Epics Asset-Liste): {"asset": ..., "namespace": ..., "title": ...}
_FAB = json.loads(os.environ.get("SICCORA_FAB_ASSET") or "null")


def _get_game(self, app_name, update_meta=False, platform="Windows"):
    if _FAB:  # gibt es bei Legendary nicht - Eintrag nur fuer diesen einen Download
        return Game(app_name=app_name, app_title=_FAB["title"], metadata={}, asset_infos={})
    if update_meta:
        refresh_single(self, app_name, platform)
    elif os.environ.get("SICCORA_FETCH_META") and not self.lgd.get_game_meta(app_name) and self.login():
        refresh_single(self, app_name, platform)  # Ubisoft/EA: Daten nicht installierter Spiele raeumt der Launcher weg
    return self.lgd.get_game_meta(app_name)


_orig_cdn_manifest = lcore.LegendaryCore.get_cdn_manifest
_orig_delta_manifest = lcore.LegendaryCore.get_delta_manifest
_current = {}  # was der Download-Manager nicht erfaehrt, Siccora Core aber braucht


def _cdn_manifest(self, game, platform="Windows", disable_https=False):
    if not _FAB:
        result = _orig_cdn_manifest(self, game, platform, disable_https)
    else:
        data, bases = fabdl.fetch(self.lgd.userdata["access_token"], game.app_name, _FAB["asset"], _FAB["namespace"], platform)
        result = data, bases, False, {}
    _current.update(lgd=self.lgd, app=game.app_name, platform=platform, urls=result[1])
    return result


def _delta_manifest(self, *args):
    _current["delta"] = _orig_delta_manifest(self, *args)
    return _current["delta"]


def _never_delete_deselected(self, installed_game):
    # Legendary loescht Dateien "abgewaehlter" Komponenten. Bei aus dem Epic
    # Launcher uebernommenen Engines kennt es die Auswahl nicht und haelt alle
    # optionalen Teile (Quellcode, Templates ...) fuer abgewaehlt -> nie loeschen.
    print(f"[Siccora] Loeschen abgewaehlter Komponenten fuer {installed_game.app_name} uebersprungen")


def unsafe_name(name):
    """Zeigt ein Dateiname aus Epics Dateiliste aus dem Zielordner heraus? Legendary setzt ihn ungeprueft
    an den Zielordner. Reine Textpruefung, weil DevKits ueber eine Million Dateien haben."""
    if not name or "\0" in name or ":" in name:  # ":" = Laufwerk oder versteckter Datenstrom
        return True
    name = name.replace("\\", "/")
    if name.startswith("/"):
        return True
    # Windows ignoriert Punkte/Leerzeichen am Ende: ".. " ist dort dasselbe wie ".."
    return ".." in name and any(len(p) > 1 and not p.strip(". ") for p in name.split("/"))


def unsafe_link(name, target):
    """Zeigt eine Verknuepfung aus der Dateiliste (nur Mac/Linux) aus dem Zielordner heraus?"""
    if not target:
        return False
    target = target.replace("\\", "/")
    if target.startswith("/") or ":" in target or "\0" in target:
        return True
    full = posixpath.normpath(posixpath.join(posixpath.dirname(name.replace("\\", "/")), target))
    return full == ".." or full.startswith("../")


def _refuse_unsafe(manifest):
    """Vor dem ersten Schreiben: ist auch nur ein Eintrag unsicher, wird gar nichts geladen."""
    for fm in manifest.file_manifest_list.elements if manifest else ():
        if unsafe_name(fm.filename) or unsafe_link(fm.filename, fm.symlink_target):
            print(f"SICCORA_UNSAFE_PATH {fm.filename!r}", flush=True)
            sys.exit(1)


_SILENT_DELETE = TaskFlags.DELETE_FILE | TaskFlags.SILENT
_orig_run_analysis = DLManager.run_analysis


def _grouped_order(manifest, old_manifest=None, install_tags=None, spread=2000):
    """Download-Reihenfolge, bei der deutlich weniger Zwischenspeicher noetig ist.

    Legendary arbeitet die Dateien alphabetisch ab. Ein Download-Stueck, das Dateien an weit
    entfernten Stellen gemeinsam nutzen, bleibt so lange im Speicher, bis die letzte davon fertig
    ist - bei sehr grossen DevKits braucht das 4-5 GB. Hier rueckt jede Datei, die solche Stuecke
    nutzt, direkt hinter die erste Datei mit demselben Stueck. Gemessen am ARK DevKit:
    4103 -> 1102 MiB (nur Grundpaket), 5333 -> 1688 MiB (alles), Rechenzeit 2-4 s.
    Legendarys eigene Umsortierung schaltet sich ab 100.000 Dateien ab (zu langsam)."""
    elements = manifest.file_manifest_list.elements
    tags = None if install_tags is None else ([install_tags] if isinstance(install_tags, str) else list(install_tags))
    unchanged = set()
    if old_manifest is not None:
        old = {fm.filename: fm.sha_hash for fm in old_manifest.file_manifest_list.elements}
        unchanged = {fm.filename for fm in elements if old.get(fm.filename) == fm.sha_hash}

    def wanted(fm):  # dieselbe Regel wie Legendary (leeres Tag = Grundpaket)
        if fm.filename in unchanged:
            return False
        return tags is None or any((t in fm.install_tags) or (not t and not fm.install_tags) for t in tags)

    byname = sorted(elements, key=lambda f: f.filename.lower())
    relevant = [fm for fm in byname if wanted(fm)]
    first, last = {}, {}
    for i, fm in enumerate(relevant):
        for cp in fm.chunk_parts:
            first.setdefault(cp.guid_num, i)
            last[cp.guid_num] = i
    key = {}
    for i, fm in enumerate(relevant):
        anchor = min((first[cp.guid_num] for cp in fm.chunk_parts if last[cp.guid_num] - first[cp.guid_num] > spread),
                     default=i)
        key[fm.filename] = (min(anchor, i), i)
    order = sorted(relevant, key=lambda f: key[f.filename])
    return order + [fm for fm in byname if fm.filename not in key]  # Rest ueberspringt Legendary ohnehin


def _missing_files(folder, names):
    """Welche dieser Dateien fehlen (ganze Pfade)? Schaut je Ordner einmal nach statt je Datei.

    Gemessen am ARK DevKit Beta (1,8 Mio. Dateien, 27.12.2026): einzeln 2,5 Minuten vor jedem Update."""
    groups = {}
    for name in names:
        groups.setdefault(os.path.dirname(name), []).append(name)

    def look(item):
        sub, files = item
        paths = [os.path.join(folder, name) for name in files]
        try:
            with os.scandir(os.path.join(folder, sub)) as entries:
                there = {e.name for e in entries if not e.is_symlink()}
        except (FileNotFoundError, NotADirectoryError):
            return paths
        except OSError:
            there = ()
        # nicht gesehen (andere Schreibweise, Verknuepfung, Ordner nicht lesbar): einzeln nachfragen wie Legendary
        return [p for name, p in zip(files, paths) if os.path.basename(name) not in there and not os.path.exists(p)]

    with ThreadPoolExecutor(4) as pool:
        return {p for found in pool.map(look, groups.items()) for p in found}


def _analyse(self, names, *args, **kwargs):
    """Legendary fragt fuer jede dieser Dateien einzeln, ob sie noch da ist. Nur diese Antworten kommen hier aus
    _missing_files, alles andere rechnet Legendary selbst."""
    missing = _missing_files(self.dl_dir, names)
    path = types.SimpleNamespace(**{**vars(os.path), "exists": lambda p: os.path.exists(p) if p == self.resume_file else p not in missing})
    dl_manager.os = types.SimpleNamespace(**{**vars(os), "path": path})
    try:
        return _orig_run_analysis(self, *args, **kwargs)
    finally:
        dl_manager.os = os


def _analyse_with_resume(self, *args, **kwargs):
    """Merkliste fertiger Dateien (.repair nach einer Pruefung, .resume nach einem Abbruch) aus einer aelteren Version.

    Steht darin eine Datei, die es in der neuen Version nicht mehr gibt, verwirft Legendary die GANZE Liste und laedt alles neu
    (Tester 24.12.2026: ARK DevKit wollte 813 GiB). Darum bekommt es nur die Eintraege, die es noch gibt. Bei einem Update nach
    einer Pruefung kennt Legendary ausserdem die alte Version nicht: Es laesst entfallene Dateien liegen und verlangt Platz,
    als waeren die Dateien nicht da, die es ueberschreibt."""
    manifest = kwargs.get("manifest", args[0] if args else None)
    has_old = kwargs.get("old_manifest", args[1] if len(args) > 1 else None) is not None
    path = self.resume_file
    if not (kwargs.get("resume", True) and path and os.path.isfile(path)):
        # Neuinstallation: Legendary fragt nach keiner Datei
        names = [fm.filename for fm in manifest.file_manifest_list.elements] if has_old and kwargs.get("resume", True) else []
        return _analyse(self, names, *args, **kwargs)
    with open(path, encoding="utf-8") as f:
        lines = [line for line in f.read().split("\n") if line.strip()]
    names = {fm.filename for fm in manifest.file_manifest_list.elements}
    gone = {n for n in (line.strip().partition(":")[2] for line in lines) if n not in names}
    if gone:
        print(f"[Siccora] {len(gone)} Dateien der Merkliste gibt es in der neuen Version nicht mehr", flush=True)
        self.resume_file = path + ".tmp"  # nur zum Lesen, die echte Liste bleibt (und waechst beim Laden weiter)
        with open(self.resume_file, "w", encoding="utf-8") as f:
            f.write("\n".join(line for line in lines if line.strip().partition(":")[2] not in gone))
    try:
        listed = [line.strip().partition(":")[2] for line in lines]
        result = _analyse(self, [n for n in listed if n not in gone], *args, **kwargs)
    finally:
        if gone:
            os.remove(self.resume_file)
            self.resume_file = path
    if has_old:
        return result  # Update mit bekannter alter Version: Entfallenes und Platz stimmen schon
    # Gross-/Kleinschreibung: Unter Windows waere eine nur umbenannte Datei dieselbe
    lower = {n.lower() for n in names} if gone else ()
    old = [n for n in sorted(gone) if n and not unsafe_name(n) and n.lower() not in lower and os.path.isfile(os.path.join(self.dl_dir, n))]
    if old:
        print(f"[Siccora] {len(old)} entfallene Dateien werden entfernt", flush=True)
        self.tasks.extend(FileTask(n, flags=TaskFlags.DELETE_FILE) for n in old)
    if result.disk_space_delta > shutil.disk_usage(self.dl_dir if os.path.isdir(self.dl_dir) else os.path.dirname(self.dl_dir)).free:
        result.disk_space_delta = min(result.disk_space_delta, _space_when_overwriting(self.tasks, manifest, self.dl_dir))
    return result


def _space_when_overwriting(tasks, manifest, folder):
    """Hoechster Platzbedarf, wenn vorhandene Dateien vor dem Schreiben geleert werden (so arbeitet Legendary ohne alte Version)."""
    sizes, used, peak = {fm.filename: fm.file_size for fm in manifest.file_manifest_list.elements}, 0, 0
    for task in tasks:
        if isinstance(task, FileTask) and task.flags & TaskFlags.OPEN_FILE:
            try:
                used -= os.path.getsize(os.path.join(folder, task.filename))
            except OSError:
                pass  # noch nicht da
            used += sizes[task.filename]
            peak = max(peak, used)
    return peak


def _keep_renamed(tasks, manifest):
    """Aendert sich an einem Namen nur die Gross-/Kleinschreibung, ist es unter Windows dieselbe Datei - Legendary schreibt sie
    neu und loescht sie danach als "entfallen"."""
    def deletes(t):
        return isinstance(t, FileTask) and t.flags & TaskFlags.DELETE_FILE and not t.flags & (TaskFlags.RENAME_FILE | TaskFlags.SILENT)
    if not any(deletes(t) for t in tasks):
        return
    names = {fm.filename.lower() for fm in manifest.file_manifest_list.elements}
    keep = [t for t in tasks if not (deletes(t) and t.filename.lower() in names)]
    if len(keep) < len(tasks):
        print(f"[Siccora] {len(tasks) - len(keep)} nur umbenannte Dateien bleiben", flush=True)
        tasks.clear()
        tasks.extend(keep)


def _run_analysis_without_tag_deletes(self, *args, **kwargs):
    # Zweiter Loeschweg: Bei jeder Installation/jedem Update mit Komponenten-Auswahl
    # haengt Legendary still Loeschauftraege fuer alle Dateien ausserhalb der Auswahl an
    # (DELETE_FILE|SILENT). Uebersieht die Komponenten-Erkennung je eine Komponente,
    # waeren deren Dateien weg. Nur erlaubt, wenn der Launcher es ausdruecklich will
    # (Komponenten bewusst abwaehlen) - echte Loeschungen entfallener Dateien
    # (nur DELETE_FILE) bleiben unberuehrt.
    _refuse_unsafe(kwargs.get("manifest", args[0] if args else None))
    _refuse_unsafe(kwargs.get("old_manifest", args[1] if len(args) > 1 else None))  # daraus wird geloescht
    if os.environ.get("SICCORA_GROUP_ORDER") == "1":
        # vom Launcher angefordert (nach "zu wenig Zwischenspeicher"): gruppierte Reihenfolge unterschieben -
        # Legendary sortiert die Dateiliste selbst; nur genau dieser Aufruf bekommt unsere Reihenfolge
        import builtins
        manifest = kwargs.get("manifest", args[0] if args else None)
        order = _grouped_order(manifest, kwargs.get("old_manifest"), kwargs.get("file_install_tag"))
        elements = manifest.file_manifest_list.elements
        print(f"[Siccora] Speichersparende Reihenfolge fuer {len(order)} Dateien", flush=True)

        def _sorted(iterable, *a, **kw):
            if iterable is elements:
                return list(order)
            return builtins.sorted(iterable, *a, **kw)
        dl_manager.sorted = _sorted
        try:
            result = _analyse_with_resume(self, *args, **kwargs)
        finally:
            del dl_manager.sorted
    else:
        result = _analyse_with_resume(self, *args, **kwargs)
    if os.environ.get("SICCORA_ALLOW_TAG_DELETE") != "1":
        keep = [t for t in self.tasks if not (isinstance(t, FileTask) and (t.flags & _SILENT_DELETE) == _SILENT_DELETE)]
        dropped = len(self.tasks) - len(keep)
        if dropped:
            self.tasks.clear()
            self.tasks.extend(keep)
            print(f"[Siccora] {dropped} Loeschauftraege fuer nicht gewaehlte Komponenten verworfen")
    if os.name == "nt":
        _keep_renamed(self.tasks, kwargs.get("manifest", args[0] if args else None))
    # fuer die Abschlusszeile im Launcher: wie viele Dateien dieser Lauf schreibt
    written = sum(1 for t in self.tasks if isinstance(t, FileTask)
                  and t.flags & (TaskFlags.OPEN_FILE | TaskFlags.CREATE_EMPTY_FILE))
    print(f"SICCORA_FILES {written}", flush=True)
    if not result.dl_size and kwargs.get("old_manifest") is None and (self.resume_file or "").endswith(".resume"):
        # kurz vor Schluss angehaltene Neuinstallation, es fehlen hoechstens leere Dateien. Damit kommt Legendary nicht zurecht
        # (Absturz, die Installation wird nie eingetragen): Dateien hier anlegen, danach traegt Legendary sie normal ein
        for task in self.tasks:
            if isinstance(task, FileTask) and task.flags & TaskFlags.CREATE_EMPTY_FILE:
                path = os.path.join(self.dl_dir, task.filename)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
        self.tasks.clear()
        result.dl_size = result.uncompressed_dl_size = 1
    return result


def _saved_list(manifest):
    """Datei, in der Legendary diese Dateiliste abgelegt hat (aeltere ohne Plattform im Namen)"""
    paths = [_current["lgd"]._get_manifest_filename(_current["app"], manifest.meta.build_version, p) for p in (_current["platform"], None)]
    return next((p for p in paths if os.path.isfile(p)), None)


def _plan_with_core(dlm, manifest, old_manifest=None, file_install_tag=None, resume=True, patch=True, **other):
    """Download mit Siccora Core vorbereiten. None = Legendary soll laden, geschrieben ist dann noch nichts."""
    if not os.environ.get(rust_core.ENV_DOWNLOAD):
        return None
    tags = [file_install_tag] if isinstance(file_install_tag, str) else file_install_tag
    if not _current or _current.get("delta") or not (resume and patch and dlm.resume_file) or any(other.values()) \
            or tags is not None and "" not in tags:  # Legendary liesse dann das Grundpaket weg
        print("[Siccora] Sonderfall, Legendary laedt", flush=True)
        return None
    new, old = _saved_list(manifest), old_manifest and _saved_list(old_manifest)
    # gleiche Versionsnummer, anderer Inhalt: Die alte Liste ist dann schon ueberschrieben
    if not new or old_manifest and (not old or old == new and old_manifest.sha_hash != manifest.sha_hash):
        print("[Siccora] Dateiliste nicht gespeichert, Legendary laedt", flush=True)
        return None
    urls = [dlm.base_url] + [u for u in _current["urls"] if u != dlm.base_url and u.startswith("https://")]
    try:
        core = rust_core.Download(new, dlm.dl_dir, dlm.resume_file, urls, dlm.manifest_secrets or {}, dlm.max_workers, tags, old)
    except (OSError, ValueError) as e:
        print(f"[Siccora] Siccora Core: {e} - Legendary laedt", flush=True)
        return None
    print("[Siccora] Siccora Core laedt", flush=True)
    plan = core.plan
    if plan["files"]:
        print(f"Skipping {plan['files']} files based on resume data.", flush=True)
    print(f"SICCORA_FILES {plan['total'] - plan['files']}", flush=True)
    # Bei 0 traegt Legendary nur die Version ein, ohne etwas zu tun. Das stimmt nur, wenn wirklich nichts zu tun ist
    # (zu schreiben kann auch etwas sein, das ganz aus vorhandenen Dateien entsteht, zu loeschen immer bei neuer Version).
    idle = plan["total"] == plan["files"] and not plan.get("gone") and (dlm.resume_file.endswith(".repair") or old == new)
    size = 0 if idle else max(plan["download"], 1)
    dlm.core = core
    changes = ManifestComparison()  # Legendary schaut nur bei neuen Installationen hinein (Ubisoft-Installer)
    if not old:
        changes.added = {f.filename for f in manifest.file_manifest_list.elements}
    return AnalysisResult(dl_size=size, uncompressed_dl_size=size, install_size=plan["install"], disk_space_delta=plan["space"],
                          manifest_comparison=changes)


def _follow_core(core):
    """Fortschritt im Format von Legendary ausgeben, bis der Download fertig ist"""
    mib, began = 1 << 20, time.monotonic()
    first, last, shown = core.plan["bytes"], (0, 0), began
    size = max(core.plan["size"] - first, 1)
    for e in core.events():
        if e["event"] == "failed":
            print(f"SICCORA_CORE_FAILED {e['reason']}", flush=True)
            sys.exit(1)
        if e["event"] == "done":
            if e["left"]:
                print(f"[Siccora] {len(e['left'])} entfallene Dateien liessen sich nicht loeschen", flush=True)
            return
        now, loaded, written = time.monotonic(), e["downloaded"], max(e["bytes"] - first, 0)
        finished = e["files"] == e["total"]
        if now - shown < 1 and not finished:
            continue
        took, part = max(now - shown, 0.001), min(written / size, 1)
        eta = int((now - began) * (1 - part) / part) if part else 0
        speed, disk = (loaded - last[0]) / mib / took, max(written - last[1], 0) / mib / took
        print(f"[DLManager] INFO: = Progress: {part * 100:.2f}% ({e['files']}/{e['total']}), ETA: {eta // 3600:02d}:{eta // 60 % 60:02d}:{eta % 60:02d}\n"
              f"[DLManager] INFO:  - Downloaded: {loaded / mib:.2f} MiB, Written: {written / mib:.2f} MiB\n"
              f"[DLManager] INFO:  + Download - {speed:.2f} MiB/s (raw)\n"
              f"[DLManager] INFO:  + Disk - {disk:.2f} MiB/s (write) / 0.00 MiB/s (read)", flush=True)
        shown, last = now, (loaded, written)
    print("[Siccora] Siccora Core hat sich unerwartet beendet", flush=True)
    os._exit(CRASH_EXIT)


_limit = {"until": 0.0, "bps": 0.0}


def _limit_bps():
    """Bytes/s je Verbindung, 0 = frei. Liest die Launcher-Einstellung hoechstens einmal je
    Sekunde - so wirkt eine Aenderung sofort, auch auf laufende Downloads."""
    now = time.monotonic()
    if now >= _limit["until"]:
        _limit["until"] = now + 1
        try:
            with open(os.environ["SICCORA_SETTINGS"], encoding="utf-8") as f:
                mb = int(json.load(f).get("speedLimit") or 0)
            _limit["bps"] = mb * 1024 * 1024 / max(int(os.environ.get("SICCORA_WORKERS") or 1), 1)
        except (KeyError, OSError, TypeError, ValueError):
            pass  # keine Einstellung lesbar: letzter Stand gilt
    return _limit["bps"]


CRASH_EXIT = 75  # Rueckgabewert "Download-Prozess abgestuerzt" - der Launcher setzt dann von selbst fort


def _die_with_parent():
    """Stirbt der uebergeordnete Prozess, auch diesen beenden - sonst liefe er verwaist weiter und
    kaeme dem neuen Versuch in die Quere."""
    parent = multiprocessing.parent_process()
    if parent is not None:
        threading.Thread(target=lambda: (parent.join(), os._exit(1)), daemon=True).start()


def _crash_safe(worker, run):
    """Arbeiter ausfuehren; bei einem unerwarteten Fehler melden und hart beenden. Ohne das zeigt die
    fertige exe ein Fehlerfenster und der Prozess gilt bis zum Klick als lebendig."""
    _die_with_parent()
    try:
        run()
    except Exception as e:  # noqa: BLE001
        try:
            logging.getLogger(worker.name).error(f"Worker crashed: {e!r}")
            time.sleep(1)  # die Meldung geht ueber einen eigenen Thread hinaus
        finally:
            os._exit(1)


class _SafeFileWorker(FileWorker):
    def run(self):
        _crash_safe(self, super().run)


class _LimitedWorker(DLWorker):
    """Tempolimit: Legendary kennt keins. Jede Verbindung wartet nach einem Stueck so lange,
    bis ihr Anteil am Limit eingehalten ist."""

    def run(self):
        plain_get = self.session.get

        def limited_get(url, **kwargs):
            start = time.monotonic()
            response = plain_get(url, **kwargs)
            while rate := _limit_bps():
                pause = len(response.content) / rate - (time.monotonic() - start)
                if pause <= 0:
                    break
                time.sleep(min(pause, 1))  # kurz, damit ein geaendertes Limit gleich greift
            return response

        self.session.get = limited_get
        _crash_safe(self, super().run)


def _installed_size(manifest, old_manifest=None, file_install_tag=None, file_prefix_filter=None, file_exclude_filter=None, **other):
    """Groesse aller gewaehlten Dateien. None = unbekannt (Filter nach Namen, nutzt der Launcher nicht).

    Mit Komponenten-Auswahl zaehlt Legendary nur die Dateien, die neu dazukommen, und traegt das als Groesse der ganzen
    Installation ein (ARK DevKit nach einem Update: 41 statt 781 GiB)."""
    if file_prefix_filter or file_exclude_filter:
        return None
    tags = [file_install_tag] if isinstance(file_install_tag, str) else file_install_tag
    return sum(fm.file_size for fm in manifest.file_manifest_list.elements
               if tags is None or any((t in fm.install_tags) or (not t and not fm.install_tags) for t in tags))


class _LimitedManager(DLManager):
    """Legendarys Download-Manager laeuft als eigener Prozess und startet dort die Arbeiter.
    Diese Klasse sorgt dafuer, dass der Prozess dieses Modul laedt - auch in der fertigen exe,
    sonst bekaeme er die Original-Arbeiter ohne Tempolimit.

    Ausserdem: Legendary merkt nicht, wenn ein Arbeiter abstuerzt, und wartet dann ewig auf dessen
    Download-Stueck. Und stirbt der Manager selbst, haelt Legendary den Download fuer fertig.

    Laedt Siccora Core (Einstellung), steht er in core und es startet gar kein eigener Prozess."""

    core = None
    installed_size = None  # Groesse der ganzen Installation nach diesem Lauf

    def run_analysis(self, *args, **kwargs):
        self.installed_size = _installed_size(*args, **kwargs)
        return _plan_with_core(self, *args, **kwargs) or super().run_analysis(*args, **kwargs)

    def start(self):
        if self.core:
            self.core.start()
        else:
            super().start()

    def run_real(self):
        _die_with_parent()
        threading.Thread(target=self._watch_workers, daemon=True).start()
        super().run_real()

    def _watch_workers(self):
        # 0 = normal fertig, -15 = am Ende von Legendary selbst beendet (terminate)
        while True:
            time.sleep(1)
            dead = []
            for child in list(self.children):
                try:
                    if child.exitcode not in (None, 0, -15):
                        dead.append(child)
                except (AssertionError, ValueError):  # gerade im Start
                    pass
            if dead:
                break
        try:
            for child in dead:
                self.log.error(f"{child.name} crashed (exit code {child.exitcode}), stopping download")
            for child in list(self.children):
                if child.exitcode is None:
                    child.kill()
            time.sleep(1)
            if os.name != "nt":
                self.shared_memory.unlink()
        finally:
            os._exit(CRASH_EXIT)

    def join(self, timeout=None):
        if self.core:
            _follow_core(self.core)
            if self.resume_file.endswith(".repair"):
                # der Core raeumt seine Merkliste weg - Legendary nimmt "muss geprueft werden" nur zurueck, wenn sie da ist
                open(self.resume_file, "w").close()
            return
        super().join(timeout)
        if self.exitcode:  # sonst traegt Legendary die unvollstaendige Installation als fertig ein
            time.sleep(0.5)
            print(f"[Siccora] Download-Prozess abgestuerzt (Code {self.exitcode})", flush=True)
            os._exit(CRASH_EXIT)
        rust_core.clear_parts(self.dl_dir)  # falls Siccora Core diesen Download begonnen hatte


def _prepare_download(self, game, *args, **kwargs):
    """Nur das Grundpaket installiert (keine optionalen Komponenten): Legendary merkt sich das als leeren Text
    "install_tags = ", haelt den bei Update und Reparatur aber fuer "nichts festgelegt" und laedt dann ALLE Komponenten
    (Mike, 22.12.2026: ARK DevKit wollte 650 GB laden). Darum hier ausdruecklich "nur Grundpaket" sagen."""
    if kwargs.get("file_install_tag") is None:
        igame = self.get_installed_game(game.app_name)
        tags = igame.install_tags if igame else None
        if tags and not any(tags):  # [""] - eine ganz leere Liste heisst dagegen "keine Auswahl bekannt"
            kwargs["file_install_tag"] = [""]
            print("[Siccora] Nur Grundpaket installiert - optionale Komponenten bleiben weg", flush=True)
    dlm, analysis, igame = _orig_prepare_download(self, game, *args, **kwargs)
    # Nur der Eintrag in der Installationsliste - die Platzpruefung rechnet weiter mit Legendarys Analyse
    size = getattr(dlm, "installed_size", None)
    if size is not None:
        igame.install_size = size
    return dlm, analysis, igame


def _no_dlc_lookup(self, app_name, platform="Windows"):
    # Legendary sucht nach Installieren/Entfernen DLCs - dafuer laedt es die Metadaten der
    # GESAMTEN Bibliothek (4700+ Eintraege, Epic antwortet mit 429/401) und haengt minutenlang.
    # Der Launcher installiert DLCs nicht ueber Legendary (--skip-dlcs); beim Entfernen liegen
    # DLC-Dateien im Spielordner und gehen mit ihm weg.
    return []


def is_cache_file(path):
    """Python-Zwischenspeicher (.pyc): legt der Unreal-Editor bei jedem Start neu an. Beim Pruefen
    zaehlen sie sonst immer als "defekt" und werden sinnlos neu geladen - das verwirrt nur."""
    return path.lower().endswith(".pyc")


def _validate_without_cache(base_path, filelist, *args, **kwargs):
    """Wie Legendarys validate_files, aber .pyc gelten ungeprueft als in Ordnung (mit Epics
    Pruefsumme - so laedt die anschliessende Reparatur sie auch nicht neu)."""
    from legendary.models.game import VerifyResult
    keep = []
    for path, sha in filelist:
        if is_cache_file(path):
            yield VerifyResult.HASH_MATCH, path, sha, 0
        else:
            keep.append((path, sha))
    yield from _validate_files(base_path, keep, *args, **kwargs)


def _writable(full):
    """Schreibschutz entfernen. Epic liefert z. B. den Engine-Quelltext (.h/.cpp/.cs) schreibgeschuetzt
    aus - Legendarys os.remove scheitert daran mit "Access is denied" (Deinstallieren liess bei
    UE 5.5 ueber 60 000 Dateien liegen)."""
    try:
        if not os.stat(full).st_mode & stat.S_IWRITE:
            os.chmod(full, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def _delete_filelist(path, filenames, *args, **kwargs):
    filenames = [n for n in filenames if not unsafe_name(n)]  # nie ausserhalb des Ordners loeschen
    for name in filenames:
        _writable(os.path.join(path, name))
    return _orig_delete_filelist(path, filenames, *args, **kwargs)


def _delete_folder(path, recursive=True):
    if recursive and os.path.isdir(path):
        for root, _dirs, files in os.walk(path):
            for name in files:
                _writable(os.path.join(root, name))
    return _orig_delete_folder(path, recursive)


_orig_delete_filelist, _orig_delete_folder = lcore.delete_filelist, lcore.delete_folder
lcore.delete_filelist, lcore.delete_folder = _delete_filelist, _delete_folder

_last_tick = [0.0]


def _rising_counter():
    """Uhr fuer Legendarys Pruef-Tempoanzeige, die nie zweimal denselben Wert liefert. Legendary teilt
    bei Dateien ueber 512 MiB durch (jetzt - Start); in VMs (kvm-clock) liefert perf_counter bei sehr
    schnellem Lesen manchmal zweimal denselben Wert -> ZeroDivisionError -> die Datei galt als
    "fehlend" und wurde sinnlos neu geladen (ARK DevKit: 73 der groessten Dateien, ~100 GB)."""
    now = time.perf_counter()
    if now <= _last_tick[0]:
        now = _last_tick[0] + 1e-6
    _last_tick[0] = now
    return now


import legendary.lfs.utils as lutils  # noqa: E402
lutils.perf_counter = _rising_counter

import legendary.cli as lcli  # noqa: E402
_validate_files = lcli.validate_files
lcli.validate_files = _validate_without_cache



# --- Spiele starten: ohne Eingabeaufforderung, Startparameter unveraendert
class _Raw(str):
    """Fertige Windows-Befehlszeile, wird genau so weitergegeben"""


def _split(line, comments=False, posix=True):
    """Legendary zerlegt Epics Startparameter mit posix=False und zerreisst dabei Angaben wie -a="b c"."""
    if posix:
        return shlex.split(line, comments)
    if os.name == "nt":
        return [_Raw(line.strip())] if line.strip() else []
    return winargs.split(line)


def _popen(args, shell=False, **kwargs):
    """Legendary startet Spiele unter Windows mit shell=True: Ein & im Kontonamen oder in einem Startparameter schnitte
    den Rest ab und fuehrte ihn als eigenen Befehl aus. Hier startet das Programm direkt."""
    if not shell or not kwargs.get("env"):  # nur der Spielstart gibt eine Umgebung mit, Deinstallationsprogramme bleiben wie sie sind
        return subprocess.Popen(args, shell=shell, **kwargs)
    exe, rest = os.path.normpath(args[0]), args[1:]
    if exe.lower().endswith((".bat", ".cmd")) and any(set(a) & set('&|<>^%"') for a in [exe] + rest if not isinstance(a, _Raw)):
        lcli.logger.error("Batch file cannot be started safely with these parameters")  # die laufen immer ueber die Eingabeaufforderung
        sys.exit(1)
    line = " ".join(a if isinstance(a, _Raw) else subprocess.list2cmdline([a]) for a in rest)
    try:
        try:
            return subprocess.Popen(f'"{exe}" {line}', **kwargs)
        except OSError as e:
            if getattr(e, "winerror", None) != 740:
                raise
            os.startfile(exe, "runas", line, kwargs.get("cwd") or os.path.dirname(exe))  # Windows fragt nach Administratorrechten
    except OSError as e:
        lcli.logger.error(e.strerror or "Program could not be started")
        sys.exit(1)


def _read_items(self):
    """Eintraege des alten Epic Launchers lesen. Ist einer beschaedigt (z. B. leer nach einem Absturz), brach Legendary
    ganz ab - auch wenn er zu einem anderen Spiel gehoerte (Tester 27.12.2026). Jetzt wird nur dieser eine uebergangen."""
    if not self.programdata_path or not os.path.isdir(self.programdata_path):
        return
    for name in os.listdir(self.programdata_path):
        if not name.endswith(".item"):
            continue
        try:
            with open(os.path.join(self.programdata_path, name), encoding="utf-8") as f:
                data = json.load(f)
            self.manifests[data["AppName"]] = data
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"WARNING: Epic Launcher: Eintrag {name} ist nicht lesbar und wird uebergangen ({type(e).__name__})", flush=True)


class _Patched:
    """Modul, bei dem einzelne Funktionen ersetzt sind"""

    def __init__(self, module, **changed):
        self.__dict__.update(changed, _module=module)

    def __getattr__(self, name):
        return getattr(self._module, name)


lcore.shlex = _Patched(shlex, split=_split)
if os.name == "nt":
    lcli.subprocess = _Patched(subprocess, Popen=_popen)

lcore.EPCLFS.read_manifests = _read_items
lcore.LegendaryCore.get_game = _get_game
lcore.LegendaryCore.get_cdn_manifest = _cdn_manifest
lcore.LegendaryCore.get_delta_manifest = _delta_manifest
lcore.LegendaryCore.get_dlc_for_game = _no_dlc_lookup
lcore.LegendaryCore.uninstall_tag = _never_delete_deselected
_orig_prepare_download = lcore.LegendaryCore.prepare_download
lcore.LegendaryCore.prepare_download = _prepare_download
DLManager.run_analysis = _run_analysis_without_tag_deletes
lcore.DLManager = _LimitedManager
dl_manager.DLWorker = _LimitedWorker
dl_manager.FileWorker = _SafeFileWorker
dl_manager.exit = sys.exit

if "download" in sys.argv[1:]:
    # Reiner Download (Fab-Assets in einen Zwischenordner) schreibt nichts in
    # Legendarys Installationsliste - darf also parallel zu einer laufenden
    # Installation arbeiten, statt stundenlang auf deren Sperre zu warten.
    from legendary.lfs.lgndry import LGDLFS
    LGDLFS.lock_installed = lambda self: True

def run(args):
    from legendary.cli import main
    sys.argv = ["legendary"] + list(args)
    main()


if __name__ == "__main__":
    run(sys.argv[1:])
