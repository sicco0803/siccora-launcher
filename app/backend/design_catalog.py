"""Design-Katalog ("Entdecken" unter Aussehen) - gepruefte Designs mit einem Klick installieren.

Die Eintraege stehen in derselben signierten Liste wie die Plugins (plugin_catalog.py): eine Signatur, ein
Notausschalter. Feld "designs" im payload:

  {"id", "name", "version", "author", "description", "minLauncher", "light",     aus dem Infoblock der Datei
   "i18n": {"de": {"name": "...", "description": "..."}},
   "url": "https://github.com/...", "size": <Bytes>, "sha256": "...",              die .scdesign-Datei
   "preview": {"url": "https://github.com/...", "size": <Bytes>, "sha256": "..."}, Bild (JPEG), von der Pruefung erzeugt
   "review": "auto" | "siccora" | "official", "reviewSig": "<Base64>",             Pruefstufe wie bei Plugins
   "updated": <Unix-Zeit>}

Ein Design kann nichts ausfuehren und nichts aus dem Internet laden - themes.check prueft das bei der
Installation und bei jedem Laden erneut. Die Vorschaubilder laedt der Launcher selbst, vergleicht die
Pruefsumme und gibt sie als data:-Adresse an die Oberflaeche.

Was aus dem Katalog kam, steht in themes/catalog.json (Version, Pruefsumme). Passt die Datei nicht mehr dazu,
hat der Nutzer sie selbst geaendert oder eine eigene mit gleichem Namen - sie wird nie ohne Rueckfrage ersetzt.
"""
import base64
import hashlib
import os
import secrets as _secrets

from . import ed25519, i18n, plugin_blocklist, plugin_catalog, plugins, themes
from .epic import read_json, write_json
from .i18n import tr

PREVIEWS = os.path.join(os.path.dirname(themes.USER_DIR), "theme-previews")
MAX_PREVIEW = 400 * 1024
MAX_ENTRIES = 1000
_texts = ("name", "description")


def _registry_file():
    return os.path.join(themes.USER_DIR, "catalog.json")


def _registry():
    data = read_json(_registry_file(), {})
    return data if isinstance(data, dict) else {}


def _digest(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def installed():
    """{id: {"version", "review"}} der Designs, die unveraendert aus dem Katalog stammen."""
    out = {}
    for tid, e in _registry().items():
        path = themes.user_file(tid)
        if path and isinstance(e, dict) and _digest(path) == e.get("sha256"):
            out[tid] = {"version": str(e.get("version") or "0.0.0"), "review": e.get("review")}
    return out


def review_message(tid, version, sha256, level="siccora"):
    """Eigener Text: Eine Signatur fuer ein Plugin gilt nie fuer ein Design und umgekehrt."""
    kind = "official" if level == "official" else "reviewed"
    return f"siccora-design-{kind}-v1\n{tid}\n{version}\n{sha256.lower()}".encode()


def _reviewed(e, sig):
    from .plugin_keys import TRUSTED
    try:
        raw = base64.b64decode(sig or "", validate=True)
    except (ValueError, TypeError):
        return False
    msg = review_message(e["id"], e["version"], e["sha256"], e["review"])
    return any(ed25519.verify(bytes.fromhex(pub), msg, raw) for pub in TRUSTED.values())


def _file_ok(f, limit):
    digest = f.get("sha256") if isinstance(f, dict) else None
    return (isinstance(digest, str) and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)
            and isinstance(f.get("url"), str) and plugin_catalog._download_ok(f["url"])
            and type(f.get("size")) is int and 0 < f["size"] <= limit)


def clean_entry(e, launcher_version=None):
    """Eintrag pruefen; ungueltige fallen weg (None). Die Texte laufen durch dieselbe Pruefung wie der Infoblock."""
    if not isinstance(e, dict) or not _file_ok(e, themes.MAX_BYTES) or not _file_ok(e.get("preview"), MAX_PREVIEW):
        return None
    texts = e.get("i18n") or {}
    if not isinstance(texts, dict) or not all(isinstance(x, dict) for x in texts.values()):
        return None
    fields = [(k, e.get(k)) for k in ("id", "name", "version", "author", "description")]
    fields += [("min-launcher", e.get("minLauncher"))]
    fields += [(f"{k}-{lang}", texts[lang].get(k)) for lang in texts if lang in themes.LANGS for k in _texts]
    if any(v is not None and (not isinstance(v, str) or "\n" in v or "*/" in v) for _, v in fields):
        return None
    try:
        d = themes.details("/* @design\n" + "\n".join(f"{k}: {v}" for k, v in fields if v) + "\n*/")
    except ValueError:
        return None
    p = e["preview"]
    out = {**entry_fields(d), "light": e.get("light") is True, "url": e["url"], "size": e["size"], "sha256": e["sha256"],
           "preview": {"url": p["url"], "size": p["size"], "sha256": p["sha256"]},
           "review": e.get("review") if e.get("review") in ("siccora", "official") else "auto",
           "updated": e.get("updated") if isinstance(e.get("updated"), int) else 0}
    if out["review"] != "auto" and not _reviewed(out, e.get("reviewSig")):
        out["review"] = "auto"  # Stufe behauptet, aber nicht von Siccora bestaetigt
    out["compatible"] = not (d["minLauncher"] and launcher_version
                             and plugins._ver_tuple3(launcher_version) < plugins._ver_tuple3(d["minLauncher"]))
    return out


def entry_fields(d):
    """Angaben aus themes.details() in der Form des Katalogs."""
    i = {lang: {k: v for k, v in (("name", d["names"].get(lang)), ("description", d["descriptions"].get(lang))) if v}
         for lang in sorted(set(d["names"]) | set(d["descriptions"]))}
    return {**{k: d[k] for k in ("id", "name", "version", "author", "description", "minLauncher", "light")}, "i18n": i}


def _entries(launcher_version):
    payload = plugin_catalog.cached_payload()
    if not payload:
        return None
    data = plugin_catalog._data(payload)
    builtin = {t["id"] for t in themes.available() if not t["user"]}
    seen, out = set(builtin), []  # nie unter dem Namen eines mitgelieferten Designs
    for e in (data.get("designs") or [])[:MAX_ENTRIES]:
        c = clean_entry(e, launcher_version)
        if c and c["id"] not in seen:
            seen.add(c["id"])
            out.append(c)
    return out


def _blocked(e, blocked):
    """Sperrliste wie bei Plugins, Designs stehen dort als "design:<id>"."""
    return plugin_blocklist.match("design:" + e["id"], e["version"], e["sha256"], blocked)


def listing(launcher_version, force=False):
    """Katalog fuer die Ansicht. state: available / installed / update / own (eigene Datei gleichen Namens) / blocked."""
    try:
        status = plugin_catalog.refresh(launcher_version, force)
    except plugin_catalog.CatalogUnavailable:
        return {"status": "unavailable", "items": []}
    except plugin_catalog.CatalogRevoked:
        return {"status": "revoked", "items": []}
    plugin_blocklist.refresh()
    entries = _entries(launcher_version)
    if entries is None:
        return {"status": "missing" if status == "missing" else "offline", "items": []}
    blocked, mine, items = plugin_blocklist.entries(), installed(), []
    for e in entries:
        have = mine.get(e["id"])
        if _blocked(e, blocked):
            state = "blocked"
        elif have:
            newer = plugins._ver_tuple3(e["version"]) > plugins._ver_tuple3(have["version"])
            state = "update" if newer else "installed"
        else:
            state = "own" if themes.user_file(e["id"]) else "available"
        shown = {**e, **(e["i18n"].get(i18n.lang()) or {})}
        items.append({**{k: shown[k] for k in ("id", "name", "version", "author", "description", "light", "size", "review",
                                             "compatible", "minLauncher", "updated")},
                      "state": state, "installedVersion": have["version"] if have else None})
    items.sort(key=lambda x: (x["state"] != "update", x["review"] != "official", x["name"].lower()))
    _tidy({e["preview"]["sha256"] for e in entries})
    return {"status": "ok" if status != "offline" else "stale", "items": items}


def _tidy(keep):
    """Vorschaubilder entfernen, die zu keinem Eintrag mehr gehoeren."""
    try:
        for name in os.listdir(PREVIEWS):
            if os.path.splitext(name)[0] not in keep and name.endswith((".jpg", ".part")):
                os.remove(os.path.join(PREVIEWS, name))
    except OSError:
        pass


def _find(tid, launcher_version):
    e = next((x for x in _entries(launcher_version) or [] if x["id"] == tid), None)
    if not e:
        raise plugins.PluginError(tr("Dieses Design ist nicht mehr im Katalog."))
    return e


def preview(tid, launcher_version):
    """Vorschaubild als data:-Adresse. Einmal geladen, danach aus dem Zwischenspeicher."""
    p = _find(tid, launcher_version)["preview"]
    path = os.path.join(PREVIEWS, p["sha256"] + ".jpg")
    if _digest(path) != p["sha256"]:
        os.makedirs(PREVIEWS, exist_ok=True)
        tmp = os.path.join(PREVIEWS, _secrets.token_hex(8) + ".part")
        try:
            plugin_catalog._download(p["url"], p["size"], p["sha256"], tmp)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    with open(path, "rb") as f:
        raw = f.read()
    if not raw.startswith(b"\xff\xd8\xff"):
        raise plugins.PluginError(tr("Die heruntergeladene Datei passt nicht zum Katalog."))
    return {"image": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}


def install(tid, launcher_version, replace=False):
    """Design laden, pruefen und speichern. {"id"} | {"exists", "name"} | {"error": <Code aus themes>} oder PluginError."""
    plugin_catalog.need_safe()
    plugin_blocklist.refresh()
    e = _find(tid, launcher_version)
    if _blocked(e, plugin_blocklist.entries()):
        raise plugins.PluginError(tr("Dieses Design ist gesperrt."))
    if not e["compatible"]:
        raise plugins.PluginError(tr("Dieses Design braucht mindestens Launcher-Version {v}.", v=e["minLauncher"]))
    if themes.user_file(tid) and tid not in installed() and not replace:
        return {"exists": tid, "name": e["name"]}
    os.makedirs(themes.USER_DIR, exist_ok=True)
    tmp = os.path.join(themes.USER_DIR, f"_dl-{_secrets.token_hex(8)}.part")
    try:
        plugin_catalog._download(e["url"], e["size"], e["sha256"], tmp)
        text, err = themes._read(tmp)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    if err:
        return {"error": err}
    try:
        same = themes.details(text)
    except ValueError:
        same = {}
    if (same.get("id"), same.get("version")) != (e["id"], e["version"]):
        raise plugins.PluginError(tr("Die heruntergeladene Datei passt nicht zum Katalog."))
    res = themes.store(text, tid, replace=True)
    if not res.get("error"):
        reg = _registry()
        reg[tid] = {"version": e["version"], "review": e["review"], "sha256": _digest(themes.user_file(tid))}
        write_json(_registry_file(), reg)
    return res
