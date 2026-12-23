"""Aenderungshinweise eines Plugins: changes.json neben plugin.json, geschrieben vom Plugin-Autor, nur Text.

  {"1.2.0": {"en": ["..."], "de": ["..."]}, "1.1.0": ["nur Englisch geht auch so"]}

Eigene Datei statt Feld in plugin.json: aeltere Launcher lehnen unbekannte Felder ab, eine weitere JSON-Datei
nicht. Fehler darin verhindern nie eine Installation - sie werden nur dem Entwickler beim Packen gezeigt."""
import json
import os
import re
import unicodedata

from . import i18n

FILE = "changes.json"
MAX_FILE = 256 * 1024
MAX_ITEMS = 12      # Punkte je Version
MAX_TEXT = 240      # Zeichen je Punkt
MAX_VERSIONS = 5    # so viele Versionen zeigt der Dialog hoechstens
_VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")


def _ver(v):
    return tuple(int(x) for x in v.split("."))


def _items(raw):
    """Liste kurzer Texte -> saubere Liste, None wenn etwas nicht passt. Steuerzeichen (auch
    Schreibrichtungs-Zeichen, die Text vertauschen) sind verboten."""
    if not isinstance(raw, list) or not 0 < len(raw) <= MAX_ITEMS:
        return None
    for x in raw:
        if not isinstance(x, str) or not x.strip() or len(x) > MAX_TEXT \
                or any(unicodedata.category(c)[0] == "C" and c != "\u200d" for c in x):
            return None
    return [x.strip() for x in raw]


def read(base):
    """-> ({Version: {Sprache: [Punkte]}}, fehlerfrei?)"""
    path = os.path.join(base, FILE)
    if not os.path.isfile(path):
        return {}, True
    try:
        if os.path.getsize(path) > MAX_FILE:
            return {}, False
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):
        return {}, False
    if not isinstance(data, dict):
        return {}, False
    out, clean = {}, True
    for version, texts in data.items():
        rows = {}
        if isinstance(texts, list):
            texts = {"en": texts}
        if _VERSION.match(version) and isinstance(texts, dict):
            for lang, raw in texts.items():
                items = _items(raw) if lang in i18n.LANGUAGES else None
                clean = clean and items is not None
                if items:
                    rows[lang] = items
        if rows:
            out[version] = rows
        else:
            clean = False
    return out, clean


def between(base, old, new):
    """Hinweise fuer alle Versionen nach "old" bis einschliesslich "new", neueste zuerst, in der Sprache des
    Launchers (sonst Englisch, sonst was da ist)."""
    data, _ = read(base)
    picked = sorted((v for v in data if _ver(old) < _ver(v) <= _ver(new)), key=_ver, reverse=True)
    return [{"version": v, "items": data[v].get(i18n.lang()) or data[v].get("en") or next(iter(data[v].values()))}
            for v in picked[:MAX_VERSIONS]]


def state(base, version):
    """Fuer den Entwickler beim Packen: "ok" | "missing" (nichts zu dieser Version) | "invalid" (Datei fehlerhaft)"""
    data, clean = read(base)
    return "invalid" if not clean else "ok" if version in data else "missing"
