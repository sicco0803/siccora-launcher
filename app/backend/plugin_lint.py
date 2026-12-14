"""Zusaetzliche Inhaltspruefung fuer Plugins (beim Packen, Installieren und im Entwicklermodus).

Die eigentliche Sicherheit ist die Sandbox: Ein Plugin kann nur, was seine Rechte erlauben.
Diese Pruefung sucht zusaetzlich nach Code, der etwas versucht, das ein ehrliches Plugin nie
braucht - lieber einmal mehr pruefen als zu wenig:

Fehler (Plugin wird abgelehnt):
- laedt Code aus dem Internet nach (<script src="https://...">, import("https://..."), @import ...)
- versteckt ein Programm oder Archiv als Text (Base64/Hex, das mit "MZ", ELF oder ZIP beginnt)

Warnungen (werden angezeigt, Plugin bleibt moeglich):
- fuehrt Text als Code aus (eval, new Function, setTimeout mit Text) - wird im Launcher ohnehin blockiert
- verschleierter Code (typische Muster von Verschleierungs-Werkzeugen)
- Adressen im Code, die nicht unter "network" angemeldet sind (Aufrufe dorthin scheitern)
- WebAssembly, sehr grosse Einzeldateien

Eine Pruefung des Codes kann nie beweisen, dass er harmlos ist - sie faengt das Offensichtliche ab."""
import base64
import binascii
import os
import re

from .i18n import tr

TEXT_EXT = {".js", ".mjs", ".html", ".htm", ".css", ".svg", ".json"}
CODE_EXT = {".js", ".mjs", ".html", ".htm"}
BIG_FILE = 5 * 1024 * 1024
MAX_HOSTS_SHOWN = 5

# Code aus dem Internet nachladen (die Inhaltsrichtlinie blockiert es zwar, aber ein ehrliches Plugin
# versucht es gar nicht erst - alles, was es braucht, liegt im Paket)
_REMOTE = [
    re.compile(r"<script\b[^>]*\bsrc\s*=\s*[\"']?\s*(?:https?:)?//", re.I),
    re.compile(r"<link\b[^>]*\bhref\s*=\s*[\"']?\s*(?:https?:)?//", re.I),
    re.compile(r"<(?:iframe|frame|object|embed)\b[^>]*\b(?:src|data)\s*=\s*[\"']?\s*(?:https?:)?//", re.I),
    re.compile(r"\bimport\s*\(\s*[\"'`]\s*(?:https?:)?//", re.I),
    re.compile(r"\bimport\b[^;\n]{0,200}?\bfrom\s*[\"']\s*(?:https?:)?//", re.I),
    re.compile(r"\bimportScripts\s*\(", re.I),
    re.compile(r"@import\s+(?:url\(\s*)?[\"']?\s*(?:https?:)?//", re.I),
]
# Text als Code ausfuehren
_EVAL = [
    re.compile(r"(?<![\w$.])eval\s*\("),
    re.compile(r"\bnew\s+Function\s*\("),
    re.compile(r"(?<![\w$.])Function\s*\(\s*[\"'`]"),
    re.compile(r"\bset(?:Timeout|Interval)\s*\(\s*[\"'`]"),
]
_WASM = re.compile(r"\bWebAssembly\s*\.\s*(?:instantiate|compile|Module)\b")
_OBF_ID = re.compile(r"\b_0x[0-9a-f]{4,}\b", re.I)
_HEX_ESC = re.compile(r"\\x[0-9a-f]{2}", re.I)
_CHARCODE = re.compile(r"String\s*\.\s*fromCharCode\b")
_B64 = re.compile(rb"[A-Za-z0-9+/]{160,}={0,2}")
_HEX = re.compile(rb"(?:4d5a|7f454c46|504b0304)[0-9a-f]{120,}", re.I)
_URL = re.compile(r"\bhttps?://(?:[^/@\s\"'`]{1,64}@)?((?:[a-z0-9-]{1,63}\.)+[a-z]{2,63})\b", re.I)
# Adressen, die in fast jeder Datei stehen, ohne aufgerufen zu werden (Namensraeume, Lizenzkoepfe)
_HARMLESS_HOSTS = {"www.w3.org", "w3.org", "opensource.org", "www.apache.org", "www.gnu.org", "gnu.org",
                   "mit-license.org", "creativecommons.org", "fb.me", "reactjs.org", "react.dev"}
_PROGRAM_HEADS = (b"MZ", b"\x7fELF", b"PK\x03\x04", b"#!/", b"\xca\xfe\xba\xbe")


def _hidden_program(data):
    """Base64- oder Hex-Text, der ein Programm oder Archiv enthaelt."""
    for m in _B64.finditer(data):
        chunk = m.group(0)
        try:
            head = base64.b64decode(chunk[:len(chunk) // 4 * 4][:64], validate=True)
        except (binascii.Error, ValueError):
            continue
        if head.startswith(_PROGRAM_HEADS):
            return True
    for m in _HEX.finditer(data):
        try:
            head = bytes.fromhex(m.group(0)[:16].decode())
        except ValueError:
            continue
        if head.startswith(_PROGRAM_HEADS):
            return True
    return False


def lint(base, files, network):
    """Alle Textdateien eines Plugin-Ordners pruefen. Rueckgabe: (fehler, warnungen) - je eine Liste
    lesbarer Saetze. network = angemeldete Adressen aus plugin.json."""
    errors, warnings = [], []
    foreign = set()
    allowed = {h.lower() for h in network}
    for rel in sorted(files):
        full = os.path.join(base, rel)
        ext = os.path.splitext(rel)[1].lower()
        size = os.path.getsize(full)
        if size > BIG_FILE:
            warnings.append(tr("{file}: sehr große Datei ({mb} MB).", file=rel, mb=round(size / 1048576, 1)))
        if ext not in TEXT_EXT:
            continue
        with open(full, "rb") as f:
            data = f.read()
        if _hidden_program(data):
            errors.append(tr("{file}: enthält ein als Text verstecktes Programm oder Archiv.", file=rel))
        text = data.decode("utf-8", "replace")
        if any(p.search(text) for p in _REMOTE):
            errors.append(tr("{file}: lädt Code aus dem Internet nach. Alles, was ein Plugin ausführt, muss im Plugin selbst liegen.", file=rel))
        if ext not in CODE_EXT:
            continue
        if any(p.search(text) for p in _EVAL):
            warnings.append(tr("{file}: führt Text als Code aus (eval o. ä.). Der Launcher blockiert das – das Plugin funktioniert an dieser Stelle nicht.", file=rel))
        if len(_OBF_ID.findall(text)) >= 20 or len(_HEX_ESC.findall(text)) >= 300 or len(_CHARCODE.findall(text)) >= 30:
            warnings.append(tr("{file}: Der Code ist verschleiert – man kann nicht nachvollziehen, was er tut.", file=rel))
        if _WASM.search(text):
            warnings.append(tr("{file}: nutzt WebAssembly (vorkompilierten Code, der sich nicht lesen lässt).", file=rel))
        for host in _URL.findall(text):
            h = host.lower().rstrip(".")
            if h not in allowed and not any(a.startswith("*.") and h.endswith(a[1:]) for a in allowed) and h not in _HARMLESS_HOSTS and not h.endswith(".w3.org"):
                foreign.add(h)
    if foreign:
        shown = sorted(foreign)[:MAX_HOSTS_SHOWN]
        more = len(foreign) - len(shown)
        warnings.append(tr("Adressen im Code, die nicht unter „network“ angemeldet sind: {list}. Aufrufe dorthin werden blockiert.",
                           list=", ".join(shown) + (f" (+{more})" if more > 0 else "")))
    return errors, warnings
