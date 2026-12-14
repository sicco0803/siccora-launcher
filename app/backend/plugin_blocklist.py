"""Sperrliste fuer Plugins (Notbremse, experimentell).

Siccora Studio kann ein schaedliches oder fehlerhaftes Plugin sperren, ohne jedes Plugin vorab
pruefen zu muessen: Eintrag in plugin-blocklist.json im oeffentlichen Repo, und alle Launcher
schalten es beim naechsten Abgleich ab.

Format:
  {"v": 1, "entries": [
     {"id": "boeses-plugin", "versions": "*",          "reason": "Sendet Daten an Dritte"},
     {"id": "anderes",       "versions": ["1.0.0"],    "reason": "Loescht Dateien (Fehler)"},
     {"sha256": "<Pruefsumme aller Dateien ohne signature.json>", "reason": "..."}]}

Die Liste kann nur SPERREN, nie etwas freischalten - eine gefaelschte oder fehlende Liste kann
also nichts Boeses einschalten. Ohne Netz gilt die zuletzt geladene Liste weiter.
"""
import json
import os
import threading
import time

import requests

from . import plugins
from .epic import read_json, write_json
from .selfupdate import REPO

URL = f"https://raw.githubusercontent.com/{REPO}/main/plugin-blocklist.json"
CACHE = os.path.join(plugins.ROOT, "blocklist.json")
MAX_AGE = 6 * 3600
_lock = threading.Lock()
_busy = {"on": False}


def _clean(data):
    out = []
    for e in (data or {}).get("entries", [])[:2000] if isinstance(data, dict) else []:
        if not isinstance(e, dict):
            continue
        reason = str(e.get("reason") or "")[:200]
        if isinstance(e.get("sha256"), str) and len(e["sha256"]) == 64:
            out.append({"sha256": e["sha256"].lower(), "reason": reason})
        elif isinstance(e.get("id"), str):
            vers = e.get("versions", "*")
            if vers != "*" and not (isinstance(vers, list) and all(isinstance(v, str) for v in vers)):
                continue
            out.append({"id": e["id"], "versions": vers, "reason": reason})
    return out


def entries():
    return _clean(read_json(CACHE, {}).get("data"))


def refresh(force=False):
    """Liste von GitHub holen (hoechstens alle 6 h). Gibt True zurueck, wenn sich etwas geaendert hat."""
    cached = read_json(CACHE, {})
    if not force and time.time() - cached.get("fetched", 0) < MAX_AGE:
        return False
    try:
        r = requests.get(URL, headers={"User-Agent": "SiccoraLauncher"}, timeout=15)
        if r.status_code == 404:
            data = {"v": 1, "entries": []}  # (noch) keine Liste veroeffentlicht
        elif r.ok and len(r.content) < 1024 * 1024:
            data = r.json()
        else:
            return False
    except (requests.RequestException, ValueError):
        return False  # offline: alte Liste gilt weiter
    os.makedirs(plugins.ROOT, exist_ok=True)
    changed = _clean(data) != entries()
    write_json(CACHE, {"fetched": time.time(), "data": data})
    return changed


def refresh_async(on_change=None):
    with _lock:
        if _busy["on"]:
            return
        _busy["on"] = True

    def run():
        try:
            if refresh() and on_change:
                on_change()
        finally:
            _busy["on"] = False
    threading.Thread(target=run, daemon=True, name="plugin-blocklist").start()


def match(pid, version, digest=None, items=None):
    """Grund der Sperre oder None."""
    for e in items if items is not None else entries():
        if "sha256" in e:
            if digest and e["sha256"] == digest:
                return e["reason"] or "-"
        elif e["id"] == pid and (e["versions"] == "*" or version in e["versions"]):
            return e["reason"] or "-"
    return None
