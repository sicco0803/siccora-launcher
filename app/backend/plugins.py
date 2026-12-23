"""Plugin-System (experimentell): Pruefen, Installieren, Verwalten.

Grundsatz: Wir versuchen nicht, boesen Code zu erkennen, sondern machen ihn harmlos.
Ein Plugin ist reines HTML/JS und laeuft in einem abgeschotteten Rahmen (siehe
plugin_server.py). Hier wird nur sichergestellt, dass ins Plugin-Verzeichnis nichts
anderes gelangt als geprueftes HTML/JS/CSS/Bilder - und dass es danach niemand
unbemerkt veraendert.

Ablage in %LOCALAPPDATA%\\SiccoraLauncher\\plugins\\
  registry.json         welche Plugins es gibt, an/aus, Pruefsumme
  pkg\\<id>\\            entpackte Plugins (nur ueber install() befuellt)
  data\\<id>.json        kleiner Speicher je Plugin (Recht "storage")
  secrets\\<id>.bin      Tokens je Plugin, mit Windows (DPAPI) verschluesselt
  staging\\<token>\\     gepruefte Pakete, die auf die Bestaetigung warten
"""
import base64
import ctypes
import hashlib
import json
import os
import re
import secrets as _secrets
import shutil
import stat
import subprocess
import threading
import time
import zipfile

from . import i18n
from .epic import DATA_DIR, read_json, write_json
from .i18n import tr

ROOT = os.path.join(DATA_DIR, "plugins")
REGISTRY = os.path.join(ROOT, "registry.json")
PKG_DIR = os.path.join(ROOT, "pkg")
DATA = os.path.join(ROOT, "data")
SECRETS = os.path.join(ROOT, "secrets")
STAGING = os.path.join(ROOT, "staging")

EXT = ".scplugin"
MAX_PACKAGE = 20 * 1024 * 1024        # Paketdatei
MAX_UNPACKED = 50 * 1024 * 1024       # entpackt (gegen ZIP-Bomben)
MAX_FILES = 500
MAX_STORAGE = 1024 * 1024             # Recht "storage" je Plugin
ALLOWED_EXT = {".html", ".htm", ".js", ".mjs", ".css", ".json", ".png", ".jpg", ".jpeg", ".gif", ".svg",
               ".webp", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".txt", ".md"}
PERMISSIONS = ("network", "secrets", "storage", "notify", "folder", "native")
# Dateitypen, die ein Plugin im Recht "folder" anmelden darf: nur Daten, nie Ausfuehrbares
FOLDER_TYPES = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tga", "tif", "tiff", "dds", "exr", "hdr",
                "txt", "csv", "json", "md", "log", "wav", "ogg", "mp3", "flac", "fbx", "obj", "gltf", "glb"}

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,40}$")
_VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
_HOST = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_SECRET_NAME = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
_HEADER = re.compile(r"^[A-Za-z0-9-]{1,40}$")
_FORBIDDEN_HEADERS = {"host", "cookie", "content-length", "transfer-encoding", "connection", "upgrade",
                      "proxy-authorization", "te", "trailer"}
_lock = threading.RLock()
# Geraetenamen, die Windows auch mit Endung nicht als Datei behandelt
_RESERVED = ({"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
             | {f"{d}{n}" for d in ("COM", "LPT") for n in "123456789¹²³"})


class PluginError(Exception):
    """Fehler mit Text fuer den Nutzer."""


# --- Registry -------------------------------------------------------------
def _registry():
    data = read_json(REGISTRY, {})
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), dict):
        data = {"plugins": {}}
    return data


def _save_registry(data):
    os.makedirs(ROOT, exist_ok=True)
    write_json(REGISTRY, data, indent=1)


# --- Manifest -------------------------------------------------------------
def _text(m, key, limit, required=True):
    v = m.get(key)
    if v is None and not required:
        return ""
    if not isinstance(v, str) or not v.strip() or len(v) > limit or any(ord(c) < 32 for c in v):
        raise PluginError(tr("plugin.json: „{key}“ fehlt oder ist ungültig.", key=key))
    return v.strip()


def _ver_tuple(v):
    return tuple(int(x) for x in v.split("."))


def validate_manifest(m, launcher_version=None, official=False):
    """Steckbrief pruefen und in eine saubere Form bringen. Unbekanntes wird abgelehnt,
    damit niemand Rechte einschleust, die eine spaetere Launcher-Version kennen koennte."""
    if not isinstance(m, dict):
        raise PluginError(tr("plugin.json ist kein gültiges Objekt."))
    known = {"id", "name", "version", "author", "description", "minLauncher", "entry", "icon", "permissions",
             "homepage", "i18n", "widget", "shortName"}
    extra = set(m) - known
    if extra:
        raise PluginError(tr("plugin.json enthält unbekannte Felder: {list}", list=", ".join(sorted(extra))))
    pid = m.get("id")
    if not isinstance(pid, str) or not _ID.match(pid):
        raise PluginError(tr("plugin.json: „id“ darf nur Kleinbuchstaben, Ziffern und Bindestriche enthalten (3–41 Zeichen)."))
    version = m.get("version")
    if not isinstance(version, str) or not _VERSION.match(version):
        raise PluginError(tr("plugin.json: „version“ muss so aussehen: 1.0.0"))
    # shortName: kurzer Name fuers Menue (z. B. "CF Author"); die Plugin-Seite zeigt weiter den vollen Namen
    out = {"id": pid, "version": version, "name": _text(m, "name", 60), "shortName": _text(m, "shortName", 24, required=False), "author": _text(m, "author", 60),
           "description": _text(m, "description", 300, required=False),
           "homepage": "", "entry": "index.html", "icon": "", "minLauncher": "", "widget": ""}
    home = m.get("homepage")
    if home is not None:
        if not isinstance(home, str) or not home.startswith("https://") or len(home) > 200:
            raise PluginError(tr("plugin.json: „homepage“ muss eine https-Adresse sein."))
        out["homepage"] = home
    # widget: kleine Seite fuer die rechte Spalte der Startseite (gleiche Sandbox und Rechte wie die Plugin-Seite)
    for key, exts in (("entry", (".html", ".htm")), ("icon", (".png", ".svg", ".webp", ".jpg", ".jpeg")), ("widget", (".html", ".htm"))):
        if m.get(key) is not None:
            rel = _clean_rel(m[key])
            if not rel or not rel.lower().endswith(exts):
                raise PluginError(tr("plugin.json: „{key}“ ist ungültig.", key=key))
            out[key] = rel
    if m.get("minLauncher") is not None:
        mv = m["minLauncher"]
        if not isinstance(mv, str) or not re.match(r"^\d{1,4}(\.\d{1,4}){1,3}$", mv):
            raise PluginError(tr("plugin.json: „minLauncher“ ist ungültig."))
        out["minLauncher"] = mv
        if launcher_version and _ver_tuple3(launcher_version) < _ver_tuple3(mv):
            raise PluginError(tr("Dieses Plugin braucht mindestens Launcher-Version {v}.", v=mv))
    out["permissions"] = _validate_permissions(m.get("permissions") or {}, official)
    out["i18n"] = _validate_i18n(m.get("i18n"), out["permissions"])
    return out


def _validate_i18n(tr_, perms):
    """Uebersetzte Texte aus plugin.json: {"de": {"name", "description", "does", "labels": {Token: Text}}}.
    Nur Texte - Rechte, Adressen und alles andere stehen genau einmal im Steckbrief."""
    if tr_ is None:
        return {}
    bad = PluginError(tr("plugin.json: „i18n“ ist ungültig."))
    if not isinstance(tr_, dict) or not all(isinstance(v, dict) for v in tr_.values()) or set(tr_) - set(i18n.LANGUAGES):
        raise bad
    names = {s["name"] for s in perms["secrets"]}
    out = {}
    for lang, texts in tr_.items():
        if set(texts) - {"name", "description", "does", "labels"} or ("does" in texts and not perms["native"]):
            raise bad
        try:
            row = {k: _text(texts, k, n) for k, n in (("name", 60), ("description", 300), ("does", 200)) if k in texts}
            labels = texts.get("labels", {})
            if not isinstance(labels, dict) or set(labels) - names:
                raise bad
            if labels:
                row["labels"] = {k: _text(labels, k, 60) for k in labels}
        except PluginError:
            raise bad from None
        if row:
            out[lang] = row
    return out


def localized(e):
    """Steckbrief (oder Registry-/Katalog-Eintrag) mit den Texten in der Sprache des Launchers - nur zum Anzeigen."""
    texts = (e.get("i18n") or {}).get(i18n.lang()) or {}
    out = {k: v for k, v in e.items() if k != "i18n"}
    out.update({k: texts[k] for k in ("name", "description") if k in texts})
    perms = dict(e.get("permissions") or {})
    if "does" in texts and perms.get("native"):
        perms["native"] = {**perms["native"], "does": texts["does"]}
    labels = texts.get("labels") or {}
    if labels and perms.get("secrets"):
        perms["secrets"] = [{**s, "label": labels.get(s["name"], s["label"])} for s in perms["secrets"]]
    if perms:
        out["permissions"] = perms
    return out


def _ver_tuple3(v):
    parts = [int(x) for x in re.findall(r"\d+", v)][:4]
    return tuple(parts + [0] * (4 - len(parts)))


# Darunter kann jeder eine eigene Adresse bekommen - "*." davor gaebe praktisch das ganze Internet frei
_SHARED_HOSTS = {"github.io", "githubusercontent.com", "gitlab.io", "pages.dev", "workers.dev", "vercel.app", "netlify.app",
                 "herokuapp.com", "web.app", "firebaseapp.com", "appspot.com", "run.app", "amazonaws.com", "cloudfront.net",
                 "azurewebsites.net", "azureedge.net", "windows.net", "ngrok.io", "ngrok.app", "ngrok-free.app", "trycloudflare.com",
                 "onrender.com", "fly.dev", "glitch.me", "repl.co", "replit.app", "surge.sh", "blogspot.com", "duckdns.org",
                 "r2.dev", "deno.dev", "nip.io", "sslip.io", "googleapis.com", "digitaloceanspaces.com"}


def _host_ok(h):
    """Adresse fuer "network": example.com oder *.example.com (alle Unteradressen)."""
    base = h[2:] if h.startswith("*.") else h
    if not _HOST.match(base) or base.startswith("localhost") or base.startswith("127."):
        return False
    if h.startswith("*."):
        labels = base.split(".")
        # co.uk, com.br ... sind keine Anbieter, sondern Laender-Endungen
        if len(labels) == 2 and len(labels[1]) == 2 and labels[0] in ("co", "com", "net", "org", "gov", "edu", "ac", "or", "ne", "gob", "nom"):
            return False
        if any(base == s or base.endswith("." + s) for s in _SHARED_HOSTS):
            return False
    return True


def host_rule(host, network):
    """Welche angemeldete Adresse erlaubt diesen Host? "exact", "wild" oder None."""
    if host in network:
        return None if host.startswith("*") else "exact"
    return "wild" if any(n.startswith("*.") and host.endswith(n[1:]) and _HOST.match(host) for n in network) else None


def _validate_permissions(p, official=False):
    if not isinstance(p, dict):
        raise PluginError(tr("plugin.json: „permissions“ ist ungültig."))
    extra = set(p) - set(PERMISSIONS)
    if extra:
        raise PluginError(tr("Unbekannte Rechte angefragt: {list}", list=", ".join(sorted(extra))))
    out = {"network": [], "secrets": [], "storage": False, "notify": False, "folder": None, "native": None}
    nat = p.get("native")
    if nat is not None:
        # Programmteil mit vollen Rechten - nur fuer Plugins, die Siccora Studio signiert hat
        if not official:
            raise PluginError(tr("Dieses Plugin will Programme auf deinem PC ausführen. Das dürfen nur offizielle, von Siccora Studio signierte Plugins."))
        if not isinstance(nat, dict) or set(nat) - {"module", "does", "dock"}:
            raise PluginError(tr("plugin.json: „native“ braucht „module“ und „does“."))
        mod = _clean_rel(nat.get("module"))
        does = nat.get("does")
        if not mod or not mod.endswith(".py") or not isinstance(does, str) or not does.strip() or len(does) > 200:
            raise PluginError(tr("plugin.json: „native“ braucht „module“ und „does“."))
        out["native"] = {"module": mod, "does": does.strip()}
        if nat.get("dock") is not None:  # kleine Leiste am unteren Rand, bleibt beim Seitenwechsel (z. B. Miniplayer)
            dock = _clean_rel(nat["dock"])
            if not dock or not dock.lower().endswith((".html", ".htm")):
                raise PluginError(tr("plugin.json: „{key}“ ist ungültig.", key="dock"))
            out["native"]["dock"] = dock
    fol = p.get("folder")
    if fol is not None:
        if not isinstance(fol, dict) or set(fol) - {"access", "types"} or fol.get("access") not in ("read", "readwrite"):
            raise PluginError(tr("plugin.json: „folder“ braucht „access“ (read oder readwrite) und „types“."))
        types = fol.get("types")
        if not isinstance(types, list) or not types or len(types) > 30:
            raise PluginError(tr("plugin.json: „folder“ braucht „access“ (read oder readwrite) und „types“."))
        clean = []
        for t in types:
            t = str(t).lower().lstrip(".")
            if t not in FOLDER_TYPES:
                raise PluginError(tr("plugin.json: Dateityp „{type}“ ist für Ordnerzugriff nicht erlaubt.", type=t[:20]))
            if t not in clean:
                clean.append(t)
        out["folder"] = {"access": fol["access"], "types": clean}
    net = p.get("network", [])
    if not isinstance(net, list) or len(net) > 10:
        raise PluginError(tr("plugin.json: „network“ muss eine Liste mit höchstens 10 Adressen sein."))
    for h in net:
        if not isinstance(h, str) or not _host_ok(h.lower()):
            raise PluginError(tr("plugin.json: Ungültige Adresse in „network“: {host}", host=str(h)[:80]))
        if h.lower() not in out["network"]:
            out["network"].append(h.lower())
    sec = p.get("secrets", [])
    if not isinstance(sec, list) or len(sec) > 5:
        raise PluginError(tr("plugin.json: „secrets“ muss eine Liste mit höchstens 5 Einträgen sein."))
    names = set()
    for s in sec:
        if not isinstance(s, dict) or set(s) - {"name", "label", "domains", "header", "format"}:
            raise PluginError(tr("plugin.json: Ein Eintrag in „secrets“ ist ungültig."))
        name = s.get("name")
        if not isinstance(name, str) or not _SECRET_NAME.match(name) or name in names:
            raise PluginError(tr("plugin.json: Ein Eintrag in „secrets“ ist ungültig."))
        names.add(name)
        domains = s.get("domains")
        if not isinstance(domains, list) or not domains or any(
                not isinstance(d, str) or d.startswith("*") or d.lower() not in out["network"] for d in domains):
            raise PluginError(tr("plugin.json: „{name}“ darf nur an Adressen aus „network“ gesendet werden.", name=name))
        header = s.get("header", "Authorization")
        fmt = s.get("format", "Bearer {value}")
        if not isinstance(header, str) or not _HEADER.match(header) or header.lower() in _FORBIDDEN_HEADERS:
            raise PluginError(tr("plugin.json: „header“ bei „{name}“ ist ungültig.", name=name))
        if not isinstance(fmt, str) or fmt.count("{value}") != 1 or len(fmt) > 60 or any(ord(c) < 32 for c in fmt):
            raise PluginError(tr("plugin.json: „format“ bei „{name}“ muss genau einmal {{value}} enthalten.", name=name))
        label = s.get("label") or name
        if not isinstance(label, str) or len(label) > 60 or any(ord(c) < 32 for c in label):
            raise PluginError(tr("plugin.json: „label“ bei „{name}“ ist ungültig.", name=name))
        out["secrets"].append({"name": name, "label": label, "domains": [d.lower() for d in domains],
                               "header": header, "format": fmt})
    for flag in ("storage", "notify"):
        v = p.get(flag, False)
        if not isinstance(v, bool):
            raise PluginError(tr("plugin.json: „{key}“ muss true oder false sein.", key=flag))
        out[flag] = v
    return out


# --- Dateien pruefen ------------------------------------------------------
def _clean_rel(name):
    """Pfad im Paket pruefen: nur einfache relative Pfade, nichts ausserhalb des Plugins."""
    if not isinstance(name, str) or not name or len(name) > 200:
        return None
    n = name.replace("\\", "/")
    if n.startswith("/") or ":" in n or "\x00" in n:
        return None
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if not parts:
        return None
    for p in parts:
        if p == ".." or p.endswith((" ", ".")) or re.search(r'[<>"|?*]', p) \
                or p.upper().split(".")[0].rstrip() in _RESERVED:
            return None
    return "/".join(parts)


def _check_file(rel, head, official=False):
    ext = os.path.splitext(rel)[1].lower()
    # Python-Dateien nur in offiziellen (von Siccora Studio signierten) Plugins - fuer deren "native"-Teil
    if ext not in ALLOWED_EXT and not (official and ext == ".py"):
        raise PluginError(tr("Nicht erlaubte Datei im Plugin: {name} (erlaubt sind nur HTML, JavaScript, CSS, JSON, Bilder und Schriften)", name=rel))
    if head[:2] == b"MZ" or head[:4] == b"\x7fELF":
        raise PluginError(tr("Das Plugin enthält ein verstecktes Programm: {name}", name=rel))


def _hash_dir(base, exclude=()):
    h = hashlib.sha256()
    for rel in sorted(_walk(base)):
        if rel in exclude:
            continue
        h.update(rel.encode() + b"\0")
        with open(os.path.join(base, rel), "rb") as f:
            h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()


# --- Signatur (offizielle Plugins) -----------------------------------------
SIGNATURE = "signature.json"


def content_hash(base):
    """Pruefsumme ueber alle Dateien des Plugins ausser der Signatur selbst."""
    return _hash_dir(base, exclude={SIGNATURE})


def signing_message(pid, version, digest):
    return f"siccora-plugin-v1\n{pid}\n{version}\n{digest}".encode()


def verify_signature(base):
    """None = nicht signiert. "official" = gueltig signiert von Siccora Studio.
    Eine vorhandene, aber ungueltige Signatur ist ein Fehler (nie still herabstufen)."""
    path = os.path.join(base, SIGNATURE)
    if not os.path.isfile(path):
        return None
    from . import ed25519
    from .plugin_keys import TRUSTED
    bad = PluginError(tr("Die Signatur dieses Plugins ist ungültig – es wurde verändert oder stammt nicht von Siccora Studio."))
    try:
        with open(path, encoding="utf-8") as f:
            sig = json.load(f)
        with open(os.path.join(base, "plugin.json"), encoding="utf-8") as f:
            raw = json.load(f)
        pub = TRUSTED.get(sig.get("key"))
        if sig.get("v") != 1 or not pub:
            raise bad
        msg = signing_message(str(raw.get("id")), str(raw.get("version")), content_hash(base))
        if not ed25519.verify(bytes.fromhex(pub), msg, base64.b64decode(sig.get("sig", ""), validate=True)):
            raise bad
    except (OSError, ValueError, TypeError, AttributeError):
        raise bad from None
    return "official"


def _is_link(path):
    return os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def _walk(base):
    out = []
    if _is_link(base):
        raise PluginError(tr("Verknüpfungen sind in Plugins nicht erlaubt."))
    for dirpath, dirs, files in os.walk(base):
        for d in list(dirs):
            if _is_link(os.path.join(dirpath, d)):
                raise PluginError(tr("Verknüpfungen sind in Plugins nicht erlaubt."))
        for f in files:
            full = os.path.join(dirpath, f)
            if _is_link(full):
                raise PluginError(tr("Verknüpfungen sind in Plugins nicht erlaubt."))
            out.append(os.path.relpath(full, base).replace("\\", "/"))
    return out


def _check_folder(base, launcher_version, dev=False):
    """Ordner (entpackt oder Entwicklungsordner) vollstaendig pruefen. Gibt das Manifest zurueck,
    mit "tier": official (gueltig signiert) / community / dev (Entwicklermodus, nie Sonderrechte)."""
    files = _walk(base)
    if len(files) > MAX_FILES:
        raise PluginError(tr("Das Plugin hat zu viele Dateien (höchstens {n}).", n=MAX_FILES))
    for rel in files:
        if _clean_rel(rel) != rel:
            raise PluginError(tr("Ungültiger Dateiname im Plugin: {name}", name=rel))
    official = not dev and verify_signature(base) == "official"
    total = 0
    for rel in files:
        full = os.path.join(base, rel)
        total += os.path.getsize(full)
        with open(full, "rb") as f:
            _check_file(rel, f.read(4), official)
    if total > MAX_UNPACKED:
        raise PluginError(tr("Das Plugin ist zu groß."))
    try:
        with open(os.path.join(base, "plugin.json"), encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        raise PluginError(tr("Im Plugin fehlt die Datei plugin.json.")) from None
    except (ValueError, UnicodeDecodeError):
        raise PluginError(tr("plugin.json ist kein gültiges JSON.")) from None
    m = validate_manifest(raw, launcher_version, official)
    if m["entry"] not in files:
        raise PluginError(tr("Die Startseite „{name}“ fehlt im Plugin.", name=m["entry"]))
    if m["icon"] and m["icon"] not in files:
        m["icon"] = ""
    if m["widget"] and m["widget"] not in files:
        raise PluginError(tr("Das Widget „{name}“ fehlt im Plugin.", name=m["widget"]))
    native = m["permissions"].get("native")
    if native and native["module"] not in files:
        raise PluginError(tr("Der Programmteil „{name}“ fehlt im Plugin.", name=native["module"]))
    from . import plugin_lint
    errors, warnings = plugin_lint.lint(base, files, m["permissions"]["network"])
    if errors:
        raise PluginError(errors[0] + (" " + tr("(und {n} weitere Funde)", n=len(errors) - 1) if len(errors) > 1 else ""))
    m["warnings"] = warnings
    m["tier"] = "dev" if dev else "official" if official else "community"
    return m


def _extract(package, dest):
    """Paket sicher entpacken: Groesse, Anzahl, Pfade, keine Verknuepfungen, keine Programme."""
    if not package.lower().endswith(EXT):
        raise PluginError(tr("Das ist keine Plugin-Datei (*{ext}).", ext=EXT))
    if os.path.getsize(package) > MAX_PACKAGE:
        raise PluginError(tr("Die Plugin-Datei ist zu groß (höchstens 20 MB)."))
    try:
        zf = zipfile.ZipFile(package)
    except zipfile.BadZipFile:
        raise PluginError(tr("Die Plugin-Datei ist beschädigt oder kein Plugin.")) from None
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > MAX_FILES:
            raise PluginError(tr("Das Plugin hat zu viele Dateien (höchstens {n}).", n=MAX_FILES))
        if sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise PluginError(tr("Das Plugin ist zu groß."))
        seen = set()
        for i in infos:
            if i.flag_bits & 0x1:
                raise PluginError(tr("Verschlüsselte Plugin-Dateien werden nicht unterstützt."))
            if stat.S_ISLNK(i.external_attr >> 16):
                raise PluginError(tr("Verknüpfungen sind in Plugins nicht erlaubt."))
            rel = _clean_rel(i.filename)
            if not rel or rel.lower() in seen:
                raise PluginError(tr("Ungültiger Dateiname im Plugin: {name}", name=i.filename[:120]))
            seen.add(rel.lower())
            target = os.path.join(dest, *rel.split("/"))
            if os.path.commonpath([os.path.abspath(target), os.path.abspath(dest)]) != os.path.abspath(dest):
                raise PluginError(tr("Ungültiger Dateiname im Plugin: {name}", name=rel))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            written = 0
            with zf.open(i) as src, open(target, "wb") as out:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > i.file_size or written > MAX_UNPACKED:  # gelogene Groessenangabe
                        raise PluginError(tr("Das Plugin ist zu groß."))
                    out.write(chunk)


def _defender_scan(path):
    """Zusaetzlicher Virenscan mit Windows Defender. Erkennt nur Bekanntes - der eigentliche
    Schutz ist die Sandbox. Ergebnis: 'clean', 'threat' oder 'unavailable'."""
    exe = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Windows Defender", "MpCmdRun.exe")
    if not os.path.isfile(exe):
        return "unavailable"
    try:
        r = subprocess.run([exe, "-Scan", "-ScanType", "3", "-File", path, "-DisableRemediation"],
                           capture_output=True, timeout=120, creationflags=0x08000000)  # CREATE_NO_WINDOW
    except (OSError, subprocess.TimeoutExpired):
        return "unavailable"
    # Code 2 heisst "Fund" ODER "Fehler" (z. B. Defender aus, weil ein anderer Virenscanner laeuft) -
    # deshalb nach dem Text entscheiden
    out = (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")
    if "LIST OF DETECTED THREATS" in out:
        return "threat"
    if r.returncode == 0 and "found no threats" in out:
        return "clean"
    return "unavailable"


# --- Packen (Entwicklermodus) ---------------------------------------------
# Dateien, die beim Entwickeln anfallen, aber nicht ins Plugin gehoeren
_PACK_SKIP_DIRS = {"node_modules", "__pycache__"}
_PACK_SKIP_FILES = {"thumbs.db", "desktop.ini"}


def pack_prepare(folder, launcher_version):
    """Plugin-Ordner fuer eine .scplugin-Datei vorbereiten: Entwicklerreste weglassen, in einen
    Zwischenordner kopieren und genauso pruefen wie bei der Installation. Geschrieben wird erst mit
    pack_write(token) - so kann der Entwickler Warnungen vorher lesen."""
    folder = os.path.abspath(folder)
    if not os.path.isfile(os.path.join(folder, "plugin.json")):
        raise PluginError(tr("Im Plugin fehlt die Datei plugin.json."))
    os.makedirs(STAGING, exist_ok=True)
    _clean_staging()
    token = _secrets.token_hex(8)
    dest = os.path.join(STAGING, "pack-" + token)
    skipped = []
    try:
        for rel in _walk(folder):
            parts = rel.split("/")
            if any(p.startswith(".") or p.lower() in _PACK_SKIP_DIRS for p in parts[:-1])                     or parts[-1].startswith(".") or parts[-1].lower() in _PACK_SKIP_FILES                     or parts[-1].lower().endswith(EXT):
                skipped.append(rel)
                continue
            target = os.path.join(dest, *parts)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(folder, rel), target)
        m = _check_folder(dest, launcher_version)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    name = f"{m['id']}-{m['version']}{EXT}"
    _pending_pack[token] = {"dir": dest, "target": os.path.join(os.path.dirname(folder), name)}
    from . import plugin_changes
    return {"token": token, "manifest": m, "changes": plugin_changes.state(dest, m["version"]), "warnings": m["warnings"], "skipped": sorted(skipped)[:20],
            "skippedCount": len(skipped), "target": os.path.join(os.path.dirname(folder), name)}


_pending_pack = {}


def pack_write(token, launcher_version):
    """Die vorbereitete .scplugin-Datei neben den Plugin-Ordner schreiben und zur Sicherheit
    sofort wieder so pruefen, wie der Launcher sie bei der Installation pruefen wuerde."""
    job = _pending_pack.pop(str(token), None)
    if not job or not os.path.isdir(job["dir"]):
        raise PluginError(tr("Bitte das Plugin erneut auswählen."))
    tmp = job["target"][:-len(EXT)] + ".tmp" + EXT  # Endung bleibt - _extract prueft sie
    check = os.path.join(STAGING, "packcheck-" + _secrets.token_hex(8))
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for rel in sorted(_walk(job["dir"])):
                z.write(os.path.join(job["dir"], *rel.split("/")), rel)
        os.makedirs(check)
        _extract(tmp, check)
        m = _check_folder(check, launcher_version)
        os.replace(tmp, job["target"])
    finally:
        shutil.rmtree(job["dir"], ignore_errors=True)
        shutil.rmtree(check, ignore_errors=True)
        if os.path.exists(tmp):
            os.remove(tmp)
    return {"path": job["target"], "size": os.path.getsize(job["target"]), "manifest": m}


# --- Installieren ---------------------------------------------------------
def inspect(package, launcher_version):
    """Paket pruefen und bereitlegen. Installiert wird erst nach Bestaetigung (install)."""
    os.makedirs(STAGING, exist_ok=True)
    _clean_staging()
    token = _secrets.token_hex(8)
    dest = os.path.join(STAGING, token)
    os.makedirs(dest)
    try:
        _extract(package, dest)
        m = _check_folder(dest, launcher_version)
        from . import plugin_blocklist
        reason = plugin_blocklist.match(m["id"], m["version"], content_hash(dest))
        if reason:
            raise PluginError(tr("Dieses Plugin wurde von Siccora Studio gesperrt: {reason}", reason=reason))
        scan = _defender_scan(dest)
        if scan == "threat":
            raise PluginError(tr("Windows Defender hat in diesem Plugin Schadsoftware gefunden. Es wird nicht installiert."))
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    old = _registry()["plugins"].get(m["id"])
    from . import plugin_changes
    return {"token": token, "manifest": m, "tier": m["tier"], "scan": scan,
            "changes": plugin_changes.between(dest, old["version"], m["version"]) if old else [],
            "update": bool(old), "oldVersion": old["version"] if old else None,
            "newRights": _new_rights(old["permissions"], m["permissions"]) if old else None}


def _secret_changed(old, new):
    """True, wenn ein Token mit der neuen Angabe anders verschickt wuerde (weitere Server, anderer Header/Aufbau)."""
    return not old or bool(set(new["domains"]) - set(old["domains"])) or \
        (old["header"], old["format"]) != (new["header"], new["format"])


def _drop_stale_secrets(pid, prev, m):
    """Vor dem Wechsel auf eine andere Fassung: gespeicherte Tokens behalten nur, wenn sie genauso wie bisher
    verwendet werden. Sonst koennte eine neue Fassung ein altes Token an einen anderen Server schicken lassen -
    der Nutzer gibt es dann neu ein. Wechselt der Herausgeber, gehen alle Tokens weg."""
    old = {s["name"]: s for s in (prev.get("permissions") or {}).get("secrets", [])}
    other_owner = prev.get("author") != m["author"] or (prev.get("tier") == "official" and m["tier"] != "official")
    keep = set() if other_owner else {s["name"] for s in m["permissions"]["secrets"]
                                      if not _secret_changed(old.get(s["name"]), s)}
    store = _load_secrets(pid)
    # auch wenn sich der Speicher gerade nicht lesen laesst (leer): bisher Angemeldetes sicher entfernen
    if (set(store) | set(old)) - keep:
        _save_secrets(pid, {k: v for k, v in store.items() if k in keep})


def _new_rights(old, new):
    """Rechte, die eine neue Version zusaetzlich will (muessen erneut bestaetigt werden)."""
    out = []
    out += [f"network:{h}" for h in new["network"] if h not in old.get("network", [])]
    old_sec = {s["name"]: s for s in old.get("secrets", [])}
    for s in new["secrets"]:
        if _secret_changed(old_sec.get(s["name"]), s):
            out.append(f"secret:{s['name']}")
    out += [k for k in ("storage", "notify") if new[k] and not old.get(k)]
    nf, of = new.get("folder"), old.get("folder")
    if nf and (not of or (nf["access"] == "readwrite" and of["access"] != "readwrite")
               or set(nf["types"]) - set(of["types"])):
        out.append("folder")
    nn, on = new.get("native"), old.get("native")
    if nn and (not on or nn["does"] != on["does"]):
        out.append("native")
    return out


def _clean_staging():
    try:
        for name in os.listdir(STAGING):
            p = os.path.join(STAGING, name)
            if time.time() - os.path.getmtime(p) > 3600:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


_reviews = {}  # Token -> Pruefstufe aus dem Katalog ("auto" / "siccora")


def remember_review(token, review):
    _reviews[token] = review


def discard(token):
    _reviews.pop(token, None)
    if re.match(r"^[0-9a-f]{16}$", str(token)):
        shutil.rmtree(os.path.join(STAGING, token), ignore_errors=True)


def install(token, launcher_version):
    if not re.match(r"^[0-9a-f]{16}$", str(token)):
        raise PluginError(tr("Ungültige Anfrage."))
    src = os.path.join(STAGING, token)
    if not os.path.isdir(src):
        raise PluginError(tr("Die Prüfung ist abgelaufen – bitte die Datei erneut auswählen."))
    review = _reviews.pop(token, None)
    with _lock:
        m = _check_folder(src, launcher_version)  # nochmal: zwischen Pruefung und Bestaetigung nichts veraendert
        _drop_stale_secrets(m["id"], _registry()["plugins"].get(m["id"], {}), m)  # bevor die neue Fassung aktiv ist
        os.makedirs(PKG_DIR, exist_ok=True)
        dest = os.path.join(PKG_DIR, m["id"])
        old = dest + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if os.path.exists(dest):
            os.replace(dest, old)
        os.replace(src, dest)
        shutil.rmtree(old, ignore_errors=True)
        reg = _registry()
        prev = reg["plugins"].get(m["id"], {})
        reg["plugins"][m["id"]] = {
            "name": m["name"], "version": m["version"], "author": m["author"], "description": m["description"],
            "homepage": m["homepage"], "entry": m["entry"], "icon": m["icon"], "permissions": m["permissions"],
            "widget": m["widget"], "shortName": m["shortName"], "i18n": m["i18n"], "source": "package", "tier": m["tier"], "review": review, "enabled": prev.get("enabled", True) if prev else True,
            "hash": _hash_dir(dest), "installed": int(time.time())}
        _save_registry(reg)
    return m


def add_dev(folder, launcher_version):
    """Entwicklermodus: ungepacktes Plugin aus einem Ordner. Laeuft wie jedes Community-Plugin
    in der Sandbox; wird bei jedem Laden neu geprueft (keine Pruefsumme, der Ordner aendert sich ja)."""
    folder = os.path.abspath(folder)
    m = _check_folder(folder, launcher_version, dev=True)
    with _lock:
        reg = _registry()
        old = reg["plugins"].get(m["id"])
        if old and old.get("source") != "dev":
            raise PluginError(tr("Ein installiertes Plugin mit der ID „{id}“ gibt es schon. Bitte zuerst entfernen.", id=m["id"]))
        _drop_stale_secrets(m["id"], old or {}, m)
        reg["plugins"][m["id"]] = {
            "name": m["name"], "version": m["version"], "author": m["author"], "description": m["description"],
            "homepage": m["homepage"], "entry": m["entry"], "icon": m["icon"], "permissions": m["permissions"],
            "widget": m["widget"], "shortName": m["shortName"], "i18n": m["i18n"], "source": "dev", "tier": "dev", "devPath": folder, "enabled": True, "installed": int(time.time())}
        _save_registry(reg)
    return m


def remove(pid):
    with _lock:
        reg = _registry()
        entry = reg["plugins"].pop(pid, None)
        if entry is None:
            raise PluginError(tr("Plugin nicht gefunden."))
        _save_registry(reg)
    if entry.get("source") != "dev":  # Entwicklungsordner gehoert dem Entwickler - nie loeschen
        shutil.rmtree(os.path.join(PKG_DIR, pid), ignore_errors=True)
    for p in (os.path.join(DATA, pid + ".json"), os.path.join(SECRETS, pid + ".bin")):
        try:
            os.remove(p)
        except OSError:
            pass
    if os.name != "nt":
        _keyring_save(pid, {})  # Tokens im Schluesselbund mit entfernen


def set_enabled(pid, on):
    with _lock:
        reg = _registry()
        if pid not in reg["plugins"]:
            raise PluginError(tr("Plugin nicht gefunden."))
        reg["plugins"][pid]["enabled"] = bool(on)
        _save_registry(reg)


def base_dir(entry, pid):
    return entry["devPath"] if entry.get("source") == "dev" else os.path.join(PKG_DIR, pid)


def listing(dev_mode, launcher_version):
    """Alle Plugins mit Zustand. Installierte werden gegen ihre Pruefsumme kontrolliert:
    wer von aussen etwas veraendert hat, bekommt ein deaktiviertes Plugin."""
    from . import plugin_blocklist
    blocked = plugin_blocklist.entries()
    out = []
    reg = _registry()
    changed = False
    for pid, e in sorted(reg["plugins"].items(), key=lambda kv: kv[1].get("name", "").lower()):
        status = "ok"
        e.pop("problem", None)
        if e.get("source") == "dev":
            if not dev_mode:
                status = "devoff"
            else:
                try:
                    m = _check_folder(e["devPath"], launcher_version, dev=True)
                    if m["id"] != pid:
                        raise PluginError(tr("Die ID im Entwicklungsordner hat sich geändert."))
                    if any(m[k] != e.get(k) for k in ("permissions", "entry", "i18n", "widget", "shortName")):
                        _drop_stale_secrets(pid, e, m)
                        e.update({k: m[k] for k in ("name", "version", "author", "description", "entry", "icon",
                                                    "permissions", "homepage", "i18n", "widget", "shortName")})
                        changed = True
                except (PluginError, OSError) as err:
                    status = "invalid"
                    e["problem"] = str(err)
        else:
            try:
                base = base_dir(e, pid)
                if _hash_dir(base) != e.get("hash"):
                    status = "tampered"
                # offizielle Plugins: Signatur jedes Mal neu pruefen (auch die Registry koennte jemand aendern)
                elif e.get("tier") == "official" and verify_signature(base) != "official":
                    status = "tampered"
            except (OSError, PluginError):
                status = "tampered"
        # Notbremse: von Siccora Studio gesperrt (nach ID/Version oder Pruefsumme)
        if status in ("ok", "devoff"):
            try:
                digest = content_hash(base_dir(e, pid)) if e.get("source") != "dev" else None
            except (OSError, PluginError):
                digest = None
            reason = plugin_blocklist.match(pid, e.get("version"), digest, blocked)
            if reason:
                status = "blocked"
                e["problem"] = reason
        shown = localized(e)
        out.append({"id": pid, **{k: shown.get(k) for k in ("name", "version", "author", "description", "homepage",
                                                         "entry", "icon", "widget", "shortName", "permissions", "source", "tier", "enabled",
                                                         "problem", "review")},
                    "status": status, "active": bool(e.get("enabled")) and status == "ok",
                    "secretsSet": sorted(_load_secrets(pid))})
    if changed:
        _save_registry(reg)
    _status.clear()
    _status.update({p["id"]: p["status"] for p in out})
    return out


_status = {}  # pid -> Ergebnis der letzten Pruefung (listing); nur "ok" wird ausgeliefert


def active_entry(pid):
    """Registry-Eintrag eines laufenden Plugins (fuer den Plugin-Server und die Bruecke).
    Nur, was eingeschaltet ist UND bei der letzten Pruefung in Ordnung war - ein veraendertes
    Plugin oder ein Entwicklungs-Plugin bei ausgeschaltetem Entwicklermodus wird nie geladen."""
    e = _registry()["plugins"].get(pid)
    return e if e and e.get("enabled") and _status.get(pid) == "ok" else None


# --- Speicher (Recht "storage") -------------------------------------------
def storage(pid, op, key=None, value=None):
    path = os.path.join(DATA, pid + ".json")
    with _lock:
        data = read_json(path, {})
        if not isinstance(data, dict):
            data = {}
        if op == "keys":
            return sorted(data)
        if not isinstance(key, str) or not key or len(key) > 100:
            raise PluginError(tr("Ungültiger Schlüssel."))
        if op == "get":
            return data.get(key)
        if op == "remove":
            data.pop(key, None)
        elif op == "set":
            data[key] = value
            if len(json.dumps(data, ensure_ascii=False).encode()) > MAX_STORAGE:
                raise PluginError(tr("Der Speicher des Plugins ist voll (1 MB)."))
        else:
            raise PluginError(tr("Ungültige Anfrage."))
        os.makedirs(DATA, exist_ok=True)
        write_json(path, data)
        return True


# --- Tokens (Recht "secrets"): Windows mit DPAPI verschluesselt, Linux im Schluesselbund --
def _dpapi(data, protect, entropy=b"SiccoraLauncher-plugin-secrets"):
    # Windows-Teile erst hier laden: das Modul muss auch unter Linux importierbar sein
    import ctypes.wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt = ctypes.windll.crypt32
    src = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    dst = _Blob()
    ent = _Blob(len(entropy), ctypes.cast(ctypes.create_string_buffer(entropy, len(entropy)), ctypes.POINTER(ctypes.c_char)))
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    ok = fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(dst))  # UI_FORBIDDEN
    if not ok:
        raise OSError("DPAPI fehlgeschlagen")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


# Linux: Tokens liegen im Schluesselbund des Systems (Secret Service: GNOME Keyring, KWallet …),
# ein Eintrag je Plugin. Ohne Schluesselbund werden keine Tokens gespeichert - nie im Klartext.
_KEYRING_SCHEMA = "com.siccora.Launcher.PluginSecrets"


def _keyring():
    import gi
    gi.require_version("Secret", "1")
    from gi.repository import Secret
    schema = Secret.Schema.new(_KEYRING_SCHEMA, Secret.SchemaFlags.NONE,
                               {"plugin": Secret.SchemaAttributeType.STRING})
    return Secret, schema


class KeyringMissing(PluginError):
    pass


def _keyring_load(pid):
    try:
        Secret, schema = _keyring()
        raw = Secret.password_lookup_sync(schema, {"plugin": pid}, None)
        return json.loads(raw) if raw else {}
    except Exception:  # noqa: BLE001 - kein Schluesselbund / gesperrt / kaputter Eintrag
        return {}


def _keyring_save(pid, data):
    try:
        Secret, schema = _keyring()
        if not data:
            Secret.password_clear_sync(schema, {"plugin": pid}, None)
            return
        ok = Secret.password_store_sync(schema, {"plugin": pid}, Secret.COLLECTION_DEFAULT,
                                        f"Siccora Launcher – Plugin {pid}", json.dumps(data), None)
        if not ok:
            raise OSError("store failed")
    except Exception as e:  # noqa: BLE001
        if not data:
            return  # Loeschen ohne Schluesselbund: es gibt dort auch nichts
        raise KeyringMissing(tr("Kein Schlüsselbund gefunden. Unter Linux speichert der Launcher Tokens nur im "
                                "Schlüsselbund des Systems (z. B. GNOME-Schlüsselbund oder KWallet).")) from e


def _load_secrets(pid):
    if os.name != "nt":
        return _keyring_load(pid)
    try:
        with open(os.path.join(SECRETS, pid + ".bin"), "rb") as f:
            return json.loads(_dpapi(f.read(), False).decode())
    except (OSError, ValueError):
        return {}


def _save_secrets(pid, data):
    if os.name != "nt":
        return _keyring_save(pid, data)
    os.makedirs(SECRETS, exist_ok=True)
    path = os.path.join(SECRETS, pid + ".bin")
    if not data:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(_dpapi(json.dumps(data).encode(), True))
    os.replace(tmp, path)


def secret_spec(pid, name):
    e = active_entry(pid)
    for s in (e or {}).get("permissions", {}).get("secrets", []):
        if s["name"] == name:
            return s
    raise PluginError(tr("Dieses Plugin hat kein Recht auf „{name}“.", name=str(name)[:40]))


def secret_set(pid, name, value):
    secret_spec(pid, name)
    if not isinstance(value, str) or not value.strip() or len(value) > 4096 or any(ord(c) < 32 for c in value):
        raise PluginError(tr("Ungültiger Wert."))
    with _lock:
        data = _load_secrets(pid)
        data[name] = value.strip()
        _save_secrets(pid, data)


def secret_clear(pid, name):
    with _lock:
        data = _load_secrets(pid)
        data.pop(name, None)
        _save_secrets(pid, data)


def secret_value(pid, name):
    return _load_secrets(pid).get(name)
