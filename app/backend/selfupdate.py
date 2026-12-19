"""Neue Launcher-Versionen aus dem oeffentlichen GitHub-Repo.

Ablauf: GitHub nach dem neuesten Release fragen (hoechstens alle 6 Stunden, ohne
Anmeldung, es gehen keine Daten mit), das Setup laden, gegen die Pruefsumme pruefen,
die GitHub selbst zum Release angibt, und still ueber die alte Version installieren.

Sicherheit: Geladen wird nur von github.com aus genau diesem Repo, nur eine Datei mit
dem erwarteten Namen, und nur, wenn die Pruefsumme und die Signatur von Siccora Studio
(.sig, siehe release_keys) stimmen. Unter Windows muss das Setup zusaetzlich mit dem
Zertifikat desselben Herausgebers signiert sein wie der laufende Launcher.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time

import requests

from . import plat
from . import debuglog, signcheck
from .epic import DATA_DIR

REPO = "sicco0803/siccora-launcher"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
# Windows: Setup, Linux: AppImage - beide mit Ed25519-Signatur daneben (<Name>.sig, siehe release_keys)
ASSET = re.compile(r"^SiccoraLauncher-(\d+(?:\.\d+){1,3})-Setup\.exe$") if plat.WINDOWS else     re.compile(r"^SiccoraLauncher-(\d+(?:\.\d+){1,3})-x86_64\.AppImage$")
SIG_MAX = 4096
CACHE = os.path.join(DATA_DIR, "self_update.json")
UPDATE_DIR = os.path.join(DATA_DIR, "update")
MAX_AGE = 6 * 3600
RE_NOTES_BLOCK = re.compile(r"<!--\s*notes:([a-z]{2})\s*\n(.*?)-->", re.S)
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "SiccoraLauncher"}
# Download: GitHub verteilt ueber viele Server, ab und zu erwischt man einen sehr langsamen.
# Kriecht die Verbindung, wird sie neu aufgebaut (der letzte Versuch laeuft ohne Mindesttempo durch)
ATTEMPTS = 4
MIN_SPEED = 100 * 1024  # Byte/s, gemessen je CHECK_EVERY Sekunden
CHECK_EVERY = 15
READ_TIMEOUT = 20
progress = {"phase": "", "done": 0, "total": 0, "attempt": 0, "attempts": ATTEMPTS}


class _TooSlow(Exception):
    pass


def _version(text):
    try:
        return tuple(int(p) for p in str(text).lstrip("vV").split("."))
    except ValueError:
        return ()


def parse_notes(body):
    """Patch Notes aus dem Release-Text: {"en": [Stichpunkte], "de": [...], ...}.

    Englisch steht sichtbar unter "## What's new", die anderen Sprachen in unsichtbaren
    Bloecken <!-- notes:de ... -->. Nur Stichpunkte, ohne Formatierung; angezeigt als reiner Text.
    """
    body = (body or "").replace("\r\n", "\n")
    notes = {}
    for code, block in RE_NOTES_BLOCK.findall(body):
        notes[code] = _bullets(block)
    visible = RE_NOTES_BLOCK.sub("", body)
    section = re.search(r"^##\s*What's new\s*$(.*?)(?=^##\s|\Z)", visible, re.M | re.S | re.I)
    notes["en"] = _bullets(section.group(1) if section else visible)
    return {k: v for k, v in notes.items() if v}


def _bullets(text):
    out = []
    for m in re.finditer(r"^\s*[-*•]\s+(.+?)\s*$", text, re.M):
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", m.group(1))  # Links -> nur der Text
        line = re.sub(r"[*_`]{1,3}", "", line).strip()
        if line:
            out.append(line[:240])
    return out[:25]


def _fetch():
    """Neuestes Release bei GitHub abfragen."""
    r = requests.get(API, headers=HEADERS, timeout=20)
    if r.status_code == 404:  # noch kein Release veroeffentlicht
        return {"tag": None, "checked": time.time()}
    r.raise_for_status()
    data = r.json()
    setup = None
    assets = data.get("assets", [])
    for a in assets:
        m = ASSET.match(a.get("name", ""))
        url = a.get("browser_download_url", "")
        digest = a.get("digest") or ""
        # Version im Dateinamen (mitsigniert) = Version des Releases: sonst liesse sich ein altes Setup als neu ausgeben
        if m and url.startswith(DOWNLOAD_PREFIX) and digest.startswith("sha256:") \
                and _version(m.group(1)) == _version(data.get("tag_name")):
            setup = {"name": a["name"], "url": url, "sha256": digest[7:].lower(), "size": a.get("size", 0)}
            sig = next((s for s in assets if s.get("name") == a["name"] + ".sig"
                        and str(s.get("browser_download_url", "")).startswith(DOWNLOAD_PREFIX)), None)
            setup = {**setup, "sig": sig["browser_download_url"]} if sig else None  # ohne Signaturdatei kein Update
    return {"tag": data.get("tag_name"), "page": data.get("html_url"), "draft": data.get("draft"),
            "prerelease": data.get("prerelease"), "setup": setup, "notes": parse_notes(data.get("body")),
            "checked": time.time()}


def check(current, force=False):
    """{"current", "latest", "available", "page", "setup": {...} | None, "checked"}"""
    try:
        with open(CACHE, encoding="utf-8") as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = None
    if cached and not force and time.time() - cached.get("checked", 0) < MAX_AGE:
        release = cached
    else:
        try:
            release = _fetch()
            debuglog.log("selfupdate", "GitHub gefragt", force=force, tag=release.get("tag"), setup=bool(release.get("setup")))
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(CACHE, "w", encoding="utf-8") as f:
                json.dump(release, f)
        except (requests.RequestException, ValueError):  # offline, GitHub-Limit: letzter bekannter Stand
            debuglog.exception("selfupdate", "GitHub nicht erreichbar - letzter bekannter Stand")
            release = cached or {"tag": None, "checked": 0}
    latest = (release.get("tag") or "").lstrip("vV") or None
    available = bool(latest) and not release.get("draft") and not release.get("prerelease") \
        and _version(latest) > _version(current)
    page = release.get("page") if str(release.get("page") or "").startswith(f"https://github.com/{REPO}/") else None
    return {"current": current, "latest": latest, "available": available, "page": page,
            "setup": release.get("setup") if available else None, "notes": release.get("notes") or {},
            "checked": release.get("checked")}


def _signer(path):
    """Herausgeber einer gueltig signierten Datei als "Name|Aussteller-Organisation", sonst None.
    Bewusst nicht der Fingerabdruck: das Zertifikat wird jaehrlich erneuert, der Fingerabdruck
    wechselt dabei. Die Organisation stellt sicher, dass es dieselbe Zertifizierungsstelle ist.
    Direkt ueber Windows (signcheck), nicht ueber PowerShell - das kann blockiert sein."""
    try:
        return signcheck.signer(path)
    except Exception:  # im Zweifel gilt die Datei als nicht gueltig signiert
        debuglog.exception("selfupdate", "Signaturpruefung fehlgeschlagen")
        return None


def download(info):
    """Setup laden und pruefen. Gibt den Pfad zurueck oder wirft ValueError."""
    setup = info.get("setup") or {}
    if not ASSET.match(setup.get("name", "")) or not setup.get("url", "").startswith(DOWNLOAD_PREFIX):
        raise ValueError("Kein passendes Setup im Release gefunden.")
    os.makedirs(UPDATE_DIR, exist_ok=True)
    for old in os.listdir(UPDATE_DIR):  # alte Setups wegraeumen
        try:
            os.remove(os.path.join(UPDATE_DIR, old))
        except OSError:
            pass
    path = os.path.join(UPDATE_DIR, setup["name"])
    sha = None
    for attempt in range(1, ATTEMPTS + 1):
        try:
            sha = _download_once(setup, path + ".part", attempt, enforce_speed=attempt < ATTEMPTS)
            break
        except (_TooSlow, requests.ConnectionError, requests.Timeout) as e:
            debuglog.log("selfupdate", "Download-Versuch abgebrochen", attempt=attempt, grund=type(e).__name__,
                         mb=round(progress["done"] / 1048576, 2))
            if attempt == ATTEMPTS:
                progress["phase"] = ""
                raise requests.ConnectionError("download failed")
    progress["phase"] = "verify"
    debuglog.log("selfupdate", "Download fertig", attempt=progress["attempt"], mb=round(progress["done"] / 1048576, 2))
    if sha.hexdigest() != setup["sha256"]:
        debuglog.log("selfupdate", "Pruefsumme passt nicht")
        os.remove(path + ".part")
        raise ValueError("Prüfsumme des Updates stimmt nicht – Download verworfen.")
    if not _signed_by_siccora(setup, sha.hexdigest()):
        os.remove(path + ".part")
        raise ValueError("Das Update ist nicht von Siccora Studio signiert – verworfen.")
    os.replace(path + ".part", path)
    if not plat.WINDOWS:
        os.chmod(path, 0o755)
        return path
    if getattr(sys, "frozen", False):
        # Streng: ohne gueltige Signatur auf BEIDEN Seiten wird nichts installiert. Offizielle
        # Versionen sind immer signiert; selbst gebaute ohne Signatur aktualisiert man ueber GitHub.
        mine, theirs = _signer(sys.executable), _signer(path)
        debuglog.log("selfupdate", "Signatur", launcher=mine, setup=theirs)
        if not mine or theirs != mine:
            os.remove(path)
            raise ValueError("Das Update ist nicht vom selben Herausgeber signiert – verworfen.")
    return path


def _signed_by_siccora(setup, sha256_hex):
    """Ed25519-Signatur (.sig) des Updates pruefen - nur Schluessel aus release_keys."""
    from . import ed25519, release_keys
    try:
        r = requests.get(setup["sig"], headers={"User-Agent": "SiccoraLauncher"}, timeout=20)
        r.raise_for_status()
        if len(r.content) > SIG_MAX:
            return False
        data = json.loads(r.content.decode("utf-8"))
        public = release_keys.TRUSTED.get(str(data.get("key")))
        ok = bool(public) and data.get("v") == 1 and ed25519.verify(
            bytes.fromhex(public), release_keys.message(setup["name"], sha256_hex), bytes.fromhex(str(data.get("sig"))))
    except (requests.RequestException, ValueError, TypeError, KeyError):
        ok = False
    debuglog.log("selfupdate", "Siccora-Signatur", ok=ok)
    return ok


def _download_once(setup, part, attempt, enforce_speed):
    """Ein Versuch mit frischer Verbindung. Wirft _TooSlow, wenn es zu langsam vorangeht."""
    progress.update(phase="download", done=0, total=setup.get("size") or 0, attempt=attempt)
    began = time.time()
    sha = hashlib.sha256()
    with requests.get(setup["url"], headers={"User-Agent": "SiccoraLauncher"}, stream=True,
                      timeout=(15, READ_TIMEOUT)) as r:
        r.raise_for_status()
        if not r.url.startswith(("https://github.com/", "https://objects.githubusercontent.com/",
                                 "https://release-assets.githubusercontent.com/")):
            raise ValueError("Unerwartete Download-Adresse.")
        progress["total"] = int(r.headers.get("Content-Length") or progress["total"] or 0)
        done, mark_time, mark_done = 0, time.time(), 0
        with open(part, "wb") as f:
            for chunk in r.iter_content(1024 * 256):
                sha.update(chunk)
                f.write(chunk)
                done += len(chunk)
                progress["done"] = done
                now = time.time()
                if now - mark_time >= CHECK_EVERY:
                    if enforce_speed and (done - mark_done) / (now - mark_time) < MIN_SPEED:
                        debuglog.log("selfupdate", "zu langsam", attempt=attempt,
                                     kb_s=round((done - mark_done) / (now - mark_time) / 1024), host=r.url.split("/")[2])
                        raise _TooSlow()
                    mark_time, mark_done = now, done
    debuglog.log("selfupdate", "Versuch fertig", attempt=attempt, s=round(time.time() - began, 1),
                 mb_s=round(done / 1048576 / max(time.time() - began, 0.1), 2))
    return sha


def can_install():
    """Kann sich diese Version selbst ersetzen? Windows: das installierte Paket. Linux: nur als
    AppImage (die Laufzeit setzt APPIMAGE auf die eigene Datei) und wenn deren Ordner beschreibbar ist."""
    if not getattr(sys, "frozen", False):
        return False
    if plat.WINDOWS:
        return True
    target = os.environ.get("APPIMAGE", "")
    return target.endswith(".AppImage") and os.path.isfile(target) and os.access(os.path.dirname(target), os.W_OK)


def install(path):
    """Windows: Setup still starten (Fortschrittsfenster, keine Fragen). Es schliesst den Launcher
    und startet ihn danach neu (installer.iss: [Run] mit WizardSilent).
    Linux: die eigene AppImage-Datei austauschen (gleicher Name, atomar) und neu starten."""
    if plat.WINDOWS:
        subprocess.Popen([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                         close_fds=True, **plat.detached_kwargs())
        return
    import shutil
    target = os.environ["APPIMAGE"]
    temp = target + ".update"
    shutil.copyfile(path, temp)
    os.chmod(temp, 0o755)
    os.replace(temp, target)  # die laufende Version bleibt bis zum Beenden im Speicher gueltig
    os.remove(path)
    # kurz warten, bis diese Instanz beendet ist (Einzel-Instanz-Sperre), dann die neue starten
    subprocess.Popen(["/bin/sh", "-c", 'sleep 3; exec "$0"', target], close_fds=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **plat.detached_kwargs())
