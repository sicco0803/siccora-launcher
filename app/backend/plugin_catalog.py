"""Plugin-Katalog ("Entdecken") - signierte Liste geprueften Plugins, Installation mit einem Klick.

Die Liste liegt oeffentlich (zuerst auf GitHub, spaeter evtl. auf einem eigenen Server - der Launcher
liest immer dasselbe Format). Sie ist mit dem Katalog-Schluessel signiert; eine Liste ohne gueltige
Signatur wird nie angezeigt. Datei catalog.json:

  {"v": 1, "key": "<Kennung>", "sig": "<Base64>", "payload": "<JSON-Text, siehe unten>"}

  payload = {"v": 1, "generated": <Unix-Zeit>, "plugins": [
     {"id", "name", "version", "author", "description", "homepage", "minLauncher",   (wie plugin.json)
      "permissions": {...}, "i18n": {...},      genau die Rechte und Uebersetzungen aus plugin.json
      "url": "https://github.com/...",          Download der .scplugin-Datei
      "size": <Bytes>, "sha256": "<Pruefsumme der Datei>",
      "review": "auto" | "siccora" | "official",  Pruefstufe
      "reviewSig": "<Base64>",                  nur bei "siccora"/"official": Signatur mit Mikes Schluessel
      "updated": <Unix-Zeit>}],
     "designs": [...]}                          Designs, siehe design_catalog.py (gleiche Signatur, gleicher Notausschalter)

Zwei Pruefstufen:
- "automatisch geprueft": hat alle automatischen Pruefungen bestanden (Katalog-Schluessel)
- "von Siccora geprueft": zusaetzlich von Siccora Studio selbst angesehen. Das bestaetigt eine zweite
  Signatur mit dem Schluessel, der nur offline auf Mikes PC liegt - wer nur den Katalog-Schluessel
  hat, kann diese Stufe nicht vergeben.
Dazu "Offiziell": von Siccora Studio selbst entwickelt. Braucht dieselbe zweite Signatur, und beim Installieren
muss auch das Paket selbst signiert sein (nur solche Plugins duerfen einen Programmteil haben).

Notausschalter: Wird der Katalog-Schluessel gestohlen, sperrt Siccora Studio ihn mit dem Offline-Schluessel
(catalog-revoked.json im Launcher-Repo, packaging/catalog_tool.py revoke). Der Launcher merkt sich eine
Sperre fuer immer. Laesst sich nicht nachsehen, ob der Schluessel gesperrt ist, wird keine neue Liste
angenommen und nichts aus dem Katalog installiert.

Beim Installieren wird die Datei geladen und muss exakt zur Liste passen (Groesse, Pruefsumme, ID,
Version, Rechte). Danach laeuft dieselbe Pruefung wie bei jeder anderen Plugin-Datei.
"""
import base64
import hashlib
import json
import os
import re
import secrets as _secrets
import threading
import time
from urllib.parse import urlparse

import requests

from . import ed25519, plugins
from .epic import read_json, write_json
from .i18n import tr
from .selfupdate import REPO

URL = "https://raw.githubusercontent.com/sicco0803/siccora-plugins/main/catalog.json"
CACHE = os.path.join(plugins.ROOT, "catalog.json")
# Absichtlich im Launcher-Repo: Wer das Katalog-Repo uebernimmt, kann die Sperre dort nicht entfernen
REVOKED_URL = f"https://raw.githubusercontent.com/{REPO}/main/catalog-revoked.json"
REVOKED = os.path.join(plugins.ROOT, "catalog-revoked.json")
MAX_AGE = 3600
MAX_LIST = 2 * 1024 * 1024
MAX_ENTRIES = 1000
# Downloads nur von hier (GitHub-Releases und ihre Speicher-Server)
DOWNLOAD_HOSTS = {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
                  "raw.githubusercontent.com"}
_lock = threading.Lock()


class CatalogUnavailable(plugins.PluginError):
    pass


class CatalogRevoked(plugins.PluginError):
    pass


def catalog_message(payload):
    return b"siccora-catalog-v1\n" + payload


def review_message(pid, version, sha256, level="siccora"):
    kind = "official" if level == "official" else "reviewed"
    return f"siccora-{kind}-v1\n{pid}\n{version}\n{sha256.lower()}".encode()


def revoke_message(payload):
    return b"siccora-catalog-revoked-v1\n" + payload


def parse_revoked(env):
    """Gesperrte Schluessel aus einer mit dem Offline-Schluessel signierten Sperre. None = ungueltig."""
    from .plugin_keys import TRUSTED
    try:
        pub = TRUSTED.get(env.get("key"))
        payload = env["payload"].encode("utf-8")
        if env.get("v") != 1 or not pub:
            return None
        if not ed25519.verify(bytes.fromhex(pub), revoke_message(payload), base64.b64decode(env.get("sig", ""), validate=True)):
            return None
        kids = json.loads(payload)["revoked"]
        if not isinstance(kids, list) or not all(isinstance(k, str) and re.fullmatch(r"[0-9a-f]{16}", k) for k in kids):
            return None
        return set(kids)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _revoked():
    data = read_json(REVOKED, {})
    kids = data.get("revoked") if isinstance(data, dict) else None
    return {k for k in kids if isinstance(k, str)} if isinstance(kids, list) else set()


def _refresh_revoked():
    """Sperre nachsehen. False = liess sich nicht pruefen (dann nichts Neues annehmen).
    Bekannte Sperren bleiben fuer immer, auch wenn die Datei wieder verschwindet."""
    try:
        r = requests.get(REVOKED_URL, headers={"User-Agent": "SiccoraLauncher"}, timeout=15)
        if r.status_code == 404:
            return True  # es gibt keine Sperre
        if not r.ok or len(r.content) > 65536:
            return False
        kids = parse_revoked(r.json())
    except (requests.RequestException, ValueError):
        return False
    if kids is None:
        return False
    known = _revoked()
    if kids - known:
        os.makedirs(plugins.ROOT, exist_ok=True)
        write_json(REVOKED, {"revoked": sorted(known | kids)})
    return True


def _keys():
    """Katalog-Schluessel, denen der Launcher vertraut - ohne die gesperrten."""
    from .plugin_keys import CATALOG_KEYS
    gone = _revoked()
    return {k: v for k, v in CATALOG_KEYS.items() if k not in gone}


def _need_keys():
    from .plugin_keys import CATALOG_KEYS
    if not CATALOG_KEYS:
        raise CatalogUnavailable(tr("Der Plugin-Katalog ist noch nicht verfügbar."))
    if not _keys():
        raise CatalogRevoked(tr("Der Plugin-Katalog ist aus Sicherheitsgründen abgeschaltet."))


def _verify_envelope(env):
    """Signierte Liste pruefen. Gibt die rohen payload-Bytes zurueck oder wirft PluginError."""
    bad = plugins.PluginError(tr("Der Katalog ist nicht korrekt signiert und wird nicht angezeigt."))
    try:
        pub = _keys().get(env.get("key"))
        payload = env["payload"].encode("utf-8")
        if env.get("v") != 1 or not pub or len(payload) > MAX_LIST:
            raise bad
        if not ed25519.verify(bytes.fromhex(pub), catalog_message(payload), base64.b64decode(env.get("sig", ""), validate=True)):
            raise bad
    except (KeyError, TypeError, ValueError, AttributeError):
        raise bad from None
    return payload


def _reviewed(e):
    """Stimmt die zweite Signatur fuer "von Siccora geprueft" bzw. "Offiziell"?"""
    from .plugin_keys import TRUSTED
    try:
        sig = base64.b64decode(e.get("reviewSig") or "", validate=True)
    except (ValueError, TypeError):
        return False
    msg = review_message(e["id"], e["version"], e["sha256"], e["review"])
    return any(ed25519.verify(bytes.fromhex(pub), msg, sig) for pub in TRUSTED.values())


def _download_ok(url):
    try:
        u = urlparse(url)
    except ValueError:
        return False
    return u.scheme == "https" and (u.hostname or "").lower() in DOWNLOAD_HOSTS and not u.username and not u.port


def _clean_entry(e, launcher_version):
    """Eintrag pruefen wie ein plugin.json. Ungueltige Eintraege fallen einfach weg."""
    if not isinstance(e, dict):
        return None
    try:
        man = {k: e[k] for k in ("id", "name", "version", "author", "description", "homepage", "minLauncher",
                                 "permissions", "i18n") if e.get(k) not in (None, "")}
        m = plugins.validate_manifest(man, None, official=True)  # echte Grenze prueft das Paket selbst
        url, size, digest = e.get("url"), e.get("size"), str(e.get("sha256") or "").lower()
        if not (isinstance(url, str) and _download_ok(url) and isinstance(size, int) and 0 < size <= plugins.MAX_PACKAGE
                and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)):
            return None
    except (plugins.PluginError, KeyError, TypeError):
        return None
    review = e.get("review") if e.get("review") in ("siccora", "official") else "auto"
    out = {**{k: m[k] for k in ("id", "name", "version", "author", "description", "homepage", "minLauncher",
                               "permissions", "i18n")},
           "url": url, "size": size, "sha256": digest, "review": review,
           "updated": e.get("updated") if isinstance(e.get("updated"), int) else 0}
    if review != "auto" and not _reviewed({**out, "reviewSig": e.get("reviewSig")}):
        out["review"] = "auto"  # Stufe behauptet, aber nicht von Siccora bestaetigt
    out["compatible"] = not (m["minLauncher"] and launcher_version
                             and plugins._ver_tuple3(launcher_version) < plugins._ver_tuple3(m["minLauncher"]))
    return out


def _data(payload):
    data = json.loads(payload.decode("utf-8"))
    if not isinstance(data, dict) or data.get("v") != 1:
        raise plugins.PluginError(tr("Der Katalog hat ein unbekanntes Format."))
    return data


def _parse(payload, launcher_version):
    data = _data(payload)
    seen, out = set(), []
    for e in (data.get("plugins") or [])[:MAX_ENTRIES]:
        c = _clean_entry(e, launcher_version)
        if c and c["id"] not in seen:
            seen.add(c["id"])
            out.append(c)
    return {"generated": data.get("generated") if isinstance(data.get("generated"), int) else 0, "plugins": out}


def cached_payload():
    """Payload der zuletzt geladenen Liste - Signatur jedes Mal neu geprueft. None = keine (gueltige)."""
    env = read_json(CACHE, {}).get("data")
    if not env:
        return None
    try:
        return _verify_envelope(env)
    except (plugins.PluginError, ValueError):
        return None


def _cached(launcher_version):
    payload = cached_payload()
    try:
        return _parse(payload, launcher_version) if payload else None
    except (plugins.PluginError, ValueError):
        return None


def need_safe():
    """Vor jeder Installation: frisch nachsehen, ob der Katalog-Schluessel inzwischen gesperrt ist."""
    with _lock:
        if not _refresh_revoked():
            raise plugins.PluginError(tr("Die Sicherheit des Katalogs konnte nicht geprüft werden. Besteht eine Internetverbindung?"))
    _need_keys()


def refresh(launcher_version, force=False):
    """Liste holen (hoechstens stuendlich, ausser force). Rueckgabe: "ok", "offline" oder "missing"."""
    _need_keys()
    with _lock:
        cached = read_json(CACHE, {})
        if not force and time.time() - cached.get("fetched", 0) < MAX_AGE and cached.get("data"):
            return "ok"
        if not _refresh_revoked():
            return "offline"
        _need_keys()
        try:
            r = requests.get(URL, headers={"User-Agent": "SiccoraLauncher"}, timeout=15)
        except requests.RequestException:
            return "offline"
        if r.status_code == 404:
            return "missing"
        if not r.ok or len(r.content) > MAX_LIST + 4096:
            return "offline"
        try:
            env = r.json()
            payload = _verify_envelope(env)
            fresh = _parse(payload, launcher_version)
        except ValueError:
            raise plugins.PluginError(tr("Der Katalog ist beschädigt.")) from None
        old = _cached(launcher_version)
        # Nie auf eine aeltere Liste zurueckfallen (sonst koennte jemand eine alte Liste mit
        # inzwischen entfernten Plugins wieder einspielen)
        if old and fresh["generated"] < old["generated"]:
            return "ok"
        os.makedirs(plugins.ROOT, exist_ok=True)
        write_json(CACHE, {"fetched": time.time(), "data": env})
        return "ok"


def listing(launcher_version, force=False):
    """Katalog fuer die Ansicht: jeder Eintrag mit Zustand (available / installed / update / blocked)."""
    try:
        status = refresh(launcher_version, force)
    except CatalogUnavailable:
        return {"status": "unavailable", "items": []}
    except CatalogRevoked:
        return {"status": "revoked", "items": []}
    data = _cached(launcher_version)
    if not data:
        return {"status": "missing" if status == "missing" else "offline", "items": []}
    from . import plugin_blocklist
    blocked = plugin_blocklist.entries()
    reg = plugins._registry()["plugins"]
    items = []
    for e in data["plugins"]:
        mine = reg.get(e["id"])
        state = "available"
        if plugin_blocklist.match(e["id"], e["version"], None, blocked):
            state = "blocked"
        elif mine and mine.get("source") == "dev":
            state = "dev"
        elif mine:
            state = "update" if plugins._ver_tuple(e["version"]) > plugins._ver_tuple(mine.get("version", "0")) else "installed"
        shown = plugins.localized(e)
        items.append({**{k: shown[k] for k in ("id", "name", "version", "author", "description", "homepage", "permissions",
                                           "size", "review", "compatible", "minLauncher", "updated")},
                      "state": state, "installedVersion": mine.get("version") if mine else None})
    items.sort(key=lambda x: (x["state"] != "update", x["review"] != "official", x["name"].lower()))
    return {"status": "ok" if status != "offline" else "stale", "generated": data["generated"], "items": items}


def _download(url, size, digest, dest):
    """Datei laden, hoechstens size Bytes, nur von erlaubten Servern, Pruefsumme muss passen."""
    try:
        with requests.get(url, headers={"User-Agent": "SiccoraLauncher"}, timeout=30, stream=True) as r:
            hops = [h.url for h in r.history] + [r.url]
            if not all(_download_ok(u) for u in hops):
                raise plugins.PluginError(tr("Der Download wurde umgeleitet und abgebrochen."))
            r.raise_for_status()
            h, got = hashlib.sha256(), 0
            with open(dest, "wb") as f:
                for chunk in r.iter_content(65536):
                    got += len(chunk)
                    if got > size:
                        raise plugins.PluginError(tr("Die heruntergeladene Datei passt nicht zum Katalog."))
                    h.update(chunk)
                    f.write(chunk)
    except requests.RequestException:
        raise plugins.PluginError(tr("Die Datei konnte nicht geladen werden. Besteht eine Internetverbindung?")) from None
    if got != size or h.hexdigest() != digest:
        raise plugins.PluginError(tr("Die heruntergeladene Datei passt nicht zum Katalog."))


def prepare(pid, launcher_version):
    """Plugin aus dem Katalog laden und pruefen. Danach wie bei einer Datei: Bestaetigung + plugins.install."""
    need_safe()
    data = _cached(launcher_version)
    e = next((x for x in (data or {}).get("plugins", []) if x["id"] == pid), None)
    if not e:
        raise plugins.PluginError(tr("Dieses Plugin ist nicht mehr im Katalog."))
    if not e["compatible"]:
        raise plugins.PluginError(tr("Dieses Plugin braucht mindestens Launcher-Version {v}.", v=e["minLauncher"]))
    os.makedirs(plugins.STAGING, exist_ok=True)
    tmp = os.path.join(plugins.STAGING, f"dl-{_secrets.token_hex(8)}{plugins.EXT}")
    try:
        _download(e["url"], e["size"], e["sha256"], tmp)
        r = plugins.inspect(tmp, launcher_version)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    m = r["manifest"]
    if (m["id"], m["version"], m["permissions"]) != (e["id"], e["version"], e["permissions"]) \
            or (e["review"] == "official" and r["tier"] != "official"):
        plugins.discard(r["token"])
        raise plugins.PluginError(tr("Die heruntergeladene Datei passt nicht zum Katalog."))
    plugins.remember_review(r["token"], e["review"])
    return {**r, "review": e["review"]}
