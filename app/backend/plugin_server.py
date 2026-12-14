"""Plugin-Server und Bruecke (experimentell).

Jedes Plugin laeuft im Launcher in einem <iframe sandbox="allow-scripts"> und wird von
diesem eigenen kleinen Server geladen - einem ANDEREN Ursprung als die Launcher-Oberflaeche.
Getestet im Spike (epic-launcher/spike/plugin_spike): so kommt ein Plugin weder an die
Launcher-Schnittstelle (pywebview.api) noch am Launcher vorbei ins Netz.

Schutzschichten, die hier sitzen:
  - strenge CSP per Header (kein Netz, keine Rahmen, keine Worker, kein eval) + CSP-sandbox
  - Launcher-Schutzskript vor jedem Plugin-HTML: entfernt WebRTC (das einzige Leck im Spike)
  - nur Dateien aktiver Plugins, nur erlaubte Dateitypen, nur innerhalb des Plugin-Ordners
Netz gibt es nur ueber bridge_fetch(): nur https, nur die angemeldeten Adressen, Tokens
haengt der Launcher selbst an - das Plugin sieht sie nie.
"""
import base64
import http.server
import ipaddress
import os
import socket
import threading
import time
import urllib.parse

import requests

from . import plugins
from .i18n import tr

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK_DIR = os.path.join(HERE, "plugin_sdk")
FONTS = os.path.join(HERE, "ui", "fonts")

CSP = ("sandbox allow-scripts; default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; font-src 'self'; connect-src 'none'; frame-src 'none'; child-src 'none'; "
       "worker-src 'none'; object-src 'none'; form-action 'none'; base-uri 'none'; media-src 'self' data: blob:; "
       "manifest-src 'none'; frame-ancestors http://127.0.0.1:*")
TYPES = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json",
         ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".svg": "image/svg+xml",
         ".webp": "image/webp", ".ico": "image/x-icon", ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf",
         ".otf": "font/otf", ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8"}
# Vor jedes Plugin-HTML: Schutzskript (WebRTC aus), SDK (window.siccora) und Grundlook
INJECT = (b'<script src="/__siccora/guard.js"></script><script src="/__siccora/sdk.js"></script>'
          b'<link rel="stylesheet" href="/__siccora/base.css">')

HOST = "127.0.0.2"
_server = {"srv": None, "origin": None}
_lock = threading.Lock()


class _Handler(http.server.BaseHTTPRequestHandler):
    server_version = "Siccora"
    sys_version = ""

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # 'self' zusaetzlich als feste Adresse: WebKit (Linux) wertet 'self' in einem abgeschotteten
        # Dokument (CSP-sandbox, eigener Ursprung) als "nichts" - Skripte und Styles wuerden fehlen
        own = f"http://{HOST}:{self.server.server_address[1]}"
        self.send_header("Content-Security-Policy", CSP.replace("'self'", "'self' " + own))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        # Nur Anfragen an genau diese Adresse (Schutz gegen DNS-Rebinding: eine fremde Webseite im
        # Browser koennte ihren Namen sonst auf 127.0.0.2 zeigen lassen und Plugin-Dateien lesen)
        if self.headers.get("Host") != f"{HOST}:{self.server.server_address[1]}":
            return self._send(404)
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if path.startswith("/__siccora/"):
            return self._sdk(path[len("/__siccora/"):])
        parts = path.split("/", 3)  # "", "p", id, rest
        if len(parts) < 4 or parts[1] != "p":
            return self._send(404)
        pid, rel = parts[2], plugins._clean_rel(parts[3] or "index.html")
        entry = plugins.active_entry(pid)
        if not entry or not rel:
            return self._send(404)
        base = os.path.realpath(plugins.base_dir(entry, pid))
        full = os.path.realpath(os.path.join(base, *rel.split("/")))
        # Erst pruefen, ob der aufgeloeste Pfad (auch ueber Verknuepfungen) im Plugin-Ordner liegt, dann erst zugreifen
        if not full.startswith(os.path.join(base, "")):
            return self._send(404)
        ext = os.path.splitext(full)[1].lower()
        if rel.lower() == "plugin.json" or ext not in plugins.ALLOWED_EXT or not os.path.isfile(full):
            return self._send(404)
        with open(full, "rb") as f:
            body = f.read()
        if ext in (".html", ".htm"):
            body = INJECT + body
        self._send(200, body, TYPES.get(ext, "application/octet-stream"))

    def _sdk(self, name):
        if name.startswith("fonts/"):
            # Nur Namen, die es im Schriften-Ordner gibt - aus der Anfrage wird nie ein Pfad gebaut
            full = {f: os.path.join(FONTS, f) for f in os.listdir(FONTS) if f.endswith(".woff2")}.get(name[len("fonts/"):])
            if not full:
                return self._send(404)
        elif name in ("guard.js", "sdk.js", "base.css"):
            full = os.path.join(SDK_DIR, name)
        else:
            return self._send(404)
        with open(full, "rb") as f:
            self._send(200, f.read(), TYPES.get(os.path.splitext(full)[1], "font/woff2"))

    def do_POST(self):
        self._send(405)

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_POST


def start():
    """Server starten (einmal). Gibt den Ursprung zurueck, z. B. http://127.0.0.1:53211"""
    with _lock:
        if _server["srv"]:
            return _server["origin"]
        # Eigene Loopback-Adresse: Die Oberflaeche erlaubt Rahmen nur von 127.0.0.2 (frame-src).
        # Der Port wechselt, die Adresse nicht - so kann ein Plugin seinen Rahmen nicht auf
        # andere lokale Dienste (127.0.0.1:*) umlenken. Die Navigationssperre allein reicht
        # nicht: sie bricht ab, wenn die Anfrage schon unterwegs ist (im Test nachgewiesen).
        srv = http.server.ThreadingHTTPServer((HOST, 0), _Handler)
        srv.daemon_threads = True
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True, name="plugin-server").start()
        _server.update(srv=srv, origin=f"http://{HOST}:{port}")
        return _server["origin"]


def stop():
    with _lock:
        if _server["srv"]:
            _server["srv"].shutdown()
            _server["srv"].server_close()
        _server.update(srv=None, origin=None)


def origin():
    return _server["origin"]


# --- Netz fuer Plugins (Recht "network") ---------------------------------
MAX_BODY = 1024 * 1024
MAX_UPLOAD = 5 * 1024 * 1024  # Dateien (bodyBase64)
MAX_RESPONSE = 5 * 1024 * 1024
_rate = {}  # pid -> Zeitstempel der letzten Anfragen
_KEEP_HEADERS = ("content-type", "content-length", "location", "retry-after", "etag", "last-modified", "date")


def _limit(pid, n=20, window=10):
    now = time.time()
    hits = [t for t in _rate.get(pid, []) if now - t < window]
    if len(hits) >= n:
        raise plugins.PluginError(tr("Zu viele Anfragen – bitte kurz warten."))
    hits.append(now)
    _rate[pid] = hits


def _public(host):
    """Zeigt der Name nur auf Adressen im Internet? (Bei *.beispiel.de nie ins Heimnetz)"""
    try:
        found = {i[4][0].split("%")[0] for i in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError):
        return True  # gibt es nicht - die Anfrage scheitert gleich von selbst
    return all(ipaddress.ip_address(a).is_global for a in found)


def bridge_fetch(pid, url, opts):
    entry = plugins.active_entry(pid)
    if not entry:
        raise plugins.PluginError(tr("Plugin ist nicht aktiv."))
    perms = entry["permissions"]
    opts = opts if isinstance(opts, dict) else {}
    if not isinstance(url, str) or len(url) > 4000:
        raise plugins.PluginError(tr("Ungültige Adresse."))
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower()
    rule = plugins.host_rule(host, perms["network"])
    try:
        port = u.port
    except ValueError:
        raise plugins.PluginError(tr("Ungültige Adresse.")) from None
    # Dateiserver (*.anbieter.de) laufen oft auf eigenen Ports, normale Adressen nie
    port_ok = port in (None, 443) or (rule == "wild" and port >= 1024)
    if u.scheme != "https" or u.username or u.password or not port_ok:
        raise plugins.PluginError(tr("Plugins dürfen nur https-Adressen ohne Zusatzangaben aufrufen."))
    if not rule or (rule == "wild" and not _public(host)):
        raise plugins.PluginError(tr("Dieses Plugin darf {host} nicht aufrufen.", host=host[:80]))
    method = str(opts.get("method") or "GET").upper()
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        raise plugins.PluginError(tr("Ungültige Anfrage."))
    headers = {}
    raw = opts.get("headers") or {}
    if not isinstance(raw, dict) or len(raw) > 30:
        raise plugins.PluginError(tr("Ungültige Anfrage."))
    for k, v in raw.items():
        if not isinstance(k, str) or not isinstance(v, str) or not plugins._HEADER.match(k) or len(v) > 4000 \
                or k.lower() in plugins._FORBIDDEN_HEADERS or any(ord(c) < 32 for c in v):
            raise plugins.PluginError(tr("Ungültige Kopfzeile: {name}", name=str(k)[:40]))
        headers[k] = v
    auth = opts.get("auth")
    if auth is not None:
        spec = plugins.secret_spec(pid, auth)
        if host not in spec["domains"]:
            raise plugins.PluginError(tr("„{name}“ darf nicht an {host} gesendet werden.", name=spec["label"], host=host))
        value = plugins.secret_value(pid, auth)
        if not value:
            return {"status": 0, "secretMissing": auth, "headers": {}, "body": ""}
        headers = {k: v for k, v in headers.items() if k.lower() != spec["header"].lower()}
        headers[spec["header"]] = spec["format"].replace("{value}", value)
    body = opts.get("body")
    if body is not None and (not isinstance(body, str) or len(body.encode()) > MAX_BODY):
        raise plugins.PluginError(tr("Die Anfrage ist zu groß."))
    payload = body.encode() if body else None
    b64 = opts.get("bodyBase64")  # Dateien unveraendert senden
    if b64 is not None:
        if body is not None or not isinstance(b64, str):
            raise plugins.PluginError(tr("Ungültige Anfrage."))
        if len(b64) > MAX_UPLOAD * 4 // 3 + 4:
            raise plugins.PluginError(tr("Die Anfrage ist zu groß."))
        try:
            payload = base64.b64decode(b64, validate=True)
        except ValueError:
            raise plugins.PluginError(tr("Ungültige Anfrage.")) from None
    _limit(pid)
    headers.setdefault("User-Agent", "SiccoraLauncher-Plugin")
    try:
        r = requests.request(method, url, headers=headers, data=payload, timeout=20,
                             allow_redirects=False, stream=True)
    except requests.RequestException as e:
        raise plugins.PluginError(tr("Verbindung fehlgeschlagen: {msg}", msg=type(e).__name__)) from None
    data = b""
    try:
        for chunk in r.iter_content(65536):
            data += chunk
            if len(data) > MAX_RESPONSE:
                raise plugins.PluginError(tr("Die Antwort ist zu groß (höchstens 5 MB)."))
    finally:
        r.close()
    # Das Token kann in einer Antwort zurueckkommen (z. B. Echo-Dienste) - nie ans Plugin geben
    if auth is not None and value:
        data = data.replace(value.encode(), b"***")
    ctype = r.headers.get("content-type", "")
    out = {"status": r.status_code, "headers": {k: r.headers[k] for k in _KEEP_HEADERS if k in r.headers}}
    out["headers"].update({k.lower(): v for k, v in r.headers.items() if k.lower().startswith("x-ratelimit")})
    if not opts.get("binary") and (ctype.startswith(("text/", "application/json")) or "json" in ctype or "xml" in ctype):
        out["body"] = data.decode(r.encoding or "utf-8", errors="replace")
    else:
        out["base64"] = base64.b64encode(data).decode()
    if auth is not None and value and value in out.get("body", ""):
        out["body"] = out["body"].replace(value, "***")
    return out
