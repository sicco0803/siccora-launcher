"""Proton-GE selbst laden (nur Linux) - wie Epics Linux-Launcher, aber frei waehlbar.

Ablauf: GitHub nach dem neuesten Release von GE-Proton fragen (hoechstens stuendlich), das
x86_64-Paket laden, gegen die Pruefsumme pruefen, die GitHub selbst zur Datei angibt, und in
<Datenordner>/proton/<Version> auspacken. proton.find() findet es dort wie jedes andere Proton.

Sicherheit: Geladen wird nur von github.com aus genau diesem Repo, nur Dateien mit dem erwarteten
Namen, und ausgepackt wird nur, wenn die Pruefsumme stimmt. Beim Auspacken gilt Pythons Filter
"data" (keine Pfade ausserhalb, keine Geraetedateien, kein setuid); Verweise, die aus dem Ordner
heraus zeigen (z. B. das Laufwerk Z: der Vorlage), werden ausgelassen - Wine legt sie selbst an.
"""
import hashlib
import json
import os
import re
import shutil
import tarfile
import threading
import time

import requests

from . import debuglog, plat

REPO = "GloriousEggroll/proton-ge-custom"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "SiccoraLauncher"}
TAG = re.compile(r"^GE-Proton\d+-\d+$")
MAX_AGE = 3600
MAX_SIZE = 3 * 1024 ** 3  # Paket; ausgepackt etwa doppelt so gross
_lock = threading.Lock()
status = {"state": "idle", "done": 0, "total": 0, "version": None, "error": None}
_cancel = threading.Event()


def root():
    return os.path.join(plat.data_dir(), "proton")


def _cache_path():
    return os.path.join(root(), "latest.json")


def installed():
    """Selbst geladene Versionen, neueste zuerst: [{"version", "path"}]."""
    found = []
    try:
        names = os.listdir(root())
    except OSError:
        return []
    for n in names:
        script = os.path.join(root(), n, "proton")
        if TAG.match(n) and os.path.isfile(script):
            found.append({"version": n, "path": os.path.realpath(script)})
    return sorted(found, key=lambda r: [-int(x) for x in re.findall(r"\d+", r["version"])])


def _fetch():
    r = requests.get(API, headers=HEADERS, timeout=20)
    r.raise_for_status()
    data = r.json()
    tag = data.get("tag_name") or ""
    if not TAG.match(tag) or data.get("draft") or data.get("prerelease"):
        return {"version": None, "checked": time.time()}
    pack = None
    for a in data.get("assets", []):
        name, url, digest = a.get("name", ""), a.get("browser_download_url", ""), a.get("digest") or ""
        # neuere Releases: GE-ProtonX-Y-x86_64.tar.gz, aeltere: GE-ProtonX-Y.tar.gz
        if name in (f"{tag}-x86_64.tar.gz", f"{tag}.tar.gz") and url == f"{DOWNLOAD_PREFIX}{tag}/{name}" \
                and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            pack = {"name": name, "url": url, "sha256": digest[7:], "size": int(a.get("size") or 0)}
    return {"version": tag if pack else None, "pack": pack, "checked": time.time()}


def latest(force=False):
    """Neueste Version bei GitHub (gemerkt fuer eine Stunde). Fehler -> {"version": None, "error": ...}."""
    try:
        with open(_cache_path(), encoding="utf-8") as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = None
    if cached and not force and time.time() - cached.get("checked", 0) < MAX_AGE:
        return cached
    try:
        rel = _fetch()
    except (requests.RequestException, ValueError) as e:
        return {**(cached or {}), "error": str(e)} if cached else {"version": None, "error": str(e)}
    os.makedirs(root(), exist_ok=True)
    with open(_cache_path(), "w", encoding="utf-8") as f:
        json.dump(rel, f)
    return rel


def info():
    """Fuer die Einstellungen: was ist da, was gibt es neu, laeuft gerade ein Download?"""
    have = installed()
    rel = latest()
    newest = rel.get("version")
    return {"installed": [h["version"] for h in have], "latest": newest,
            "updateAvailable": bool(newest) and newest not in [h["version"] for h in have],
            "sizeMb": round((rel.get("pack") or {}).get("size", 0) / 1024 ** 2),
            "fetchError": rel.get("error"), "job": dict(status)}


def start():
    """Neueste Version im Hintergrund laden. -> {"ok"} oder {"error"}."""
    with _lock:
        if status["state"] in ("downloading", "verifying", "extracting"):
            return {"error": "busy"}
        rel = latest(force=True)
        pack = rel.get("pack")
        if not pack:
            return {"error": rel.get("error") or "no release"}
        if pack["size"] > MAX_SIZE:
            return {"error": "too large"}
        if rel["version"] in [h["version"] for h in installed()]:
            return {"error": "installed"}
        os.makedirs(root(), exist_ok=True)
        if shutil.disk_usage(root()).free < pack["size"] * 4:  # Paket + ausgepackt + Reserve
            return {"error": "space"}
        _cancel.clear()
        status.update(state="downloading", done=0, total=pack["size"], version=rel["version"], error=None)
        threading.Thread(target=_run, args=(rel["version"], pack), daemon=True).start()
        return {"ok": True}


def cancel():
    _cancel.set()
    return {"ok": True}


def _run(version, pack):
    tmp = os.path.join(root(), ".download")
    work = os.path.join(root(), f".{version}.part")
    try:
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        archive = os.path.join(tmp, pack["name"])
        digest = hashlib.sha256()
        with requests.get(pack["url"], headers={"User-Agent": "SiccoraLauncher"}, stream=True, timeout=30) as r:
            r.raise_for_status()
            with open(archive, "wb") as f:
                for chunk in r.iter_content(1024 * 1024):
                    if _cancel.is_set():
                        raise _Cancelled()
                    f.write(chunk)
                    digest.update(chunk)
                    status["done"] += len(chunk)
                    if status["done"] > MAX_SIZE:
                        raise ValueError("download too large")
        status["state"] = "verifying"
        if digest.hexdigest() != pack["sha256"]:
            raise ValueError("checksum mismatch")
        status["state"] = "extracting"
        skipped = _extract(archive, work, version)
        if _cancel.is_set():
            raise _Cancelled()
        final = os.path.join(root(), version)
        if not os.path.isfile(os.path.join(work, version, "proton")) \
                or not os.path.isfile(os.path.join(work, version, "toolmanifest.vdf")):
            raise ValueError("not a Proton package")
        shutil.rmtree(final, ignore_errors=True)
        os.replace(os.path.join(work, version), final)
        _select_and_prune(os.path.realpath(os.path.join(final, "proton")))
        status.update(state="done")
        debuglog.log("proton_ge", "installiert", version=version, skipped=skipped)
    except _Cancelled:
        status.update(state="idle", error=None)
    except Exception as e:  # noqa: BLE001 - Fehler sichtbar machen statt den Thread sterben zu lassen
        status.update(state="failed", error=str(e))
        debuglog.log("proton_ge", "fehlgeschlagen", version=version, error=str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)


class _Cancelled(Exception):
    pass


def _extract(archive, dest, version):
    """Sicher auspacken: alles muss in EINEM Hauptordner liegen (<Version> oder <Version>-x86_64), Filter "data";
    Verweise nach draussen auslassen. Der Hauptordner heisst danach immer <Version>."""
    skipped, top = 0, None
    allowed = {version, f"{version}-x86_64"}
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            if _cancel.is_set():
                return skipped
            name = member.name[2:] if member.name.startswith("./") else member.name
            first = name.split("/", 1)[0]
            if first not in allowed or (top and first != top):
                raise ValueError(f"unexpected entry {member.name}")
            top = first
            try:
                tar.extract(member, dest, filter="data")
            except (tarfile.AbsoluteLinkError, tarfile.LinkOutsideDestinationError):
                skipped += 1  # z. B. dosdevices/z: -> /  (legt Wine beim ersten Start selbst an)
    if top and top != version:
        os.replace(os.path.join(dest, top), os.path.join(dest, version))
    return skipped


def _prune(keep):
    """Aeltere selbst geladene Versionen entfernen - nur, wenn sie in keiner Einstellung gewaehlt sind."""
    from . import settings
    chosen = {settings.get("gameRunner"), settings.get("toolRunner")}
    for h in installed():
        if h["version"] != keep and h["path"] not in chosen:
            shutil.rmtree(os.path.dirname(h["path"]), ignore_errors=True)


def _select_and_prune(path):
    """Ist fuer Spiele noch nichts gewaehlt, gleich diese Version nehmen; war eine aeltere selbst geladene
    gewaehlt, auf die neue umstellen. Danach die alten Versionen entfernen."""
    from . import proton, settings
    own_root = os.path.realpath(root()) + os.sep
    if proton.get(path):
        for key in ("gameRunner", "toolRunner"):
            cur = settings.get(key)
            if (key == "gameRunner" and not cur) or (cur and cur != path and cur.startswith(own_root)):
                settings.save({key: path})
    _prune(keep=os.path.basename(os.path.dirname(path)))
