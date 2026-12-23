"""Spiele, die bei Epic gekauft sind, aber ueber den Launcher des Herstellers laufen (Ubisoft Connect, EA app).

Epic liefert fuer sie keine Dateien: Installieren, Aktualisieren und Entfernen macht der andere Launcher. Wir
uebergeben das Spiel nur - mit derselben Adresse wie der Epic Launcher (Legendary baut sie, mit einmaligem
Anmeldecode; sie darf nie ins Protokoll) - und lesen in der Registry nach, ob es installiert ist.
"""
import json
import os
import re

from . import plat

STORES = {
    "ubisoftconnect": {"store": "Ubisoft Connect", "scheme": "uplay", "flag": "--ubisoft",
                       "url": "https://www.ubisoft.com/ubisoft-connect/download"},
    "origin": {"store": "EA app", "scheme": "link2ea", "flag": "--origin", "url": "https://www.ea.com/ea-app"},
}
STORES["the ea app"] = STORES["origin"]


def from_catalog(item):
    """Angaben aus Epics Katalog -> {"id", "store", "regPath", "regKey"} oder None (normales Epic-Spiel)."""
    attrs = item.get("customAttributes") or {}

    def value(name):
        return str((attrs.get(name) or {}).get("value") or "")
    provider = value("ThirdPartyManagedApp") or value("ThirdPartyManagedProvider")
    if not provider:
        return None
    known = STORES.get(provider.lower())
    return {"id": provider.lower(), "store": known["store"] if known else provider[:60],
            "regPath": value("RegistryPath"), "regKey": value("RegistryKey")}


def install_dir(info):
    """Ordner, in den der andere Launcher das Spiel installiert hat, sonst None."""
    path = (info.get("regPath") or "").replace("\\\\", "\\").strip("\\")
    if not plat.WINDOWS or not path.lower().startswith("software\\"):
        return None
    import winreg
    for view in (0, winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | view) as key:
                folder = winreg.QueryValueEx(key, info.get("regKey") or "")[0]
        except OSError:
            continue
        if isinstance(folder, str) and os.path.isabs(folder) and os.path.isdir(folder):
            return os.path.normpath(folder)
    return None


def available(store):
    """Ist der andere Launcher installiert (kennt Windows seine Adressen)?"""
    if not plat.WINDOWS:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, store["scheme"] + r"\shell\open\command") as key:
            return bool(winreg.QueryValueEx(key, "")[0])
    except OSError:
        return False


def uninstall(info):
    """Deinstallieren im anderen Launcher - nur oeffnen, entfernt wird dort. -> None oder Fehlerschluessel wie open_game."""
    store = STORES.get(info.get("id"))
    if not store or not plat.WINDOWS:
        return "UNKNOWN"
    if store["scheme"] == "uplay":  # dieselbe Adresse traegt Ubisoft Connect selbst in Windows ein (UninstallString)
        number = re.search(r"\\Ubisoft\\+Launcher\\+Installs\\+(\d{1,10})\\*$", info.get("regPath") or "", re.I)
        if not number:
            return "UNKNOWN"
        uri = f"uplay://uninstall/{number[1]}"
    else:  # die EA app kennt keine Adresse fuer ein einzelnes Spiel - ihre Bibliothek oeffnen
        uri = "origin2://library/open"
    if not available({"scheme": uri.split(":")[0]}):
        return "MISSING"
    try:
        os.startfile(uri)
    except OSError:
        return "FAILED"
    return None


def open_game(app, info):
    """Spiel im anderen Launcher oeffnen (installiert oder startet es dort). -> None oder Fehlerschluessel:
    "UNKNOWN" (Store kennen wir nicht), "MISSING" (Launcher nicht installiert), "FAILED" (Epic gab keine Adresse)."""
    store = STORES.get(info.get("id"))
    if not store or not plat.WINDOWS:
        return "UNKNOWN"
    if not available(store):
        return "MISSING"
    from .launch import _run
    from .downloads import LEGENDARY
    code, text = _run(LEGENDARY + ["launch", app, store["flag"], "--json"], {"SICCORA_FETCH_META": "1"})
    uri = None
    for line in text.splitlines():
        if line.startswith("{"):
            try:
                uri = json.loads(line).get("uri")
            except ValueError:
                pass
    if code != 0 or not isinstance(uri, str) or not uri.startswith(store["scheme"] + "://"):
        return "FAILED"
    try:
        os.startfile(uri)
    except OSError:
        return "FAILED"
    return None
