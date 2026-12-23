"""Zugriff auf Epic (Bibliothek, Engines, DevKits) und Fab.

Alles, was teuer abzurufen ist, wird in %LOCALAPPDATA%\\SiccoraLauncher
zwischengespeichert. Epic reagiert auf viele Anfragen mit HTTP 429, darum
werden Kataloginfos nur einmal je Eintrag geholt und dann dauerhaft gemerkt.
"""
import glob
import json
import os
import re
import tempfile
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from legendary.core import LegendaryCore

from . import net_retry  # noqa: F401 - Epic-Anfragen bei kurzen Verbindungsabbruechen wiederholen
from . import errlog
from . import plat
from . import debuglog, egl_v2, engine_plugin, partner
from .i18n import tr

DATA_DIR = plat.data_dir()
_PROGRAMDATA = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
EGL_INSTALLED = os.path.join(_PROGRAMDATA, "Epic", "UnrealEngineLauncher", "LauncherInstalled.dat")
EGL_ITEMS = os.path.join(_PROGRAMDATA, "Epic", "EpicGamesLauncher", "Data", "Manifests")


def _egl_items():
    """Die Einzel-Eintraege des Epic Launchers (.item): {appName: (Version, Ordner, Zeitpunkt)}.
    Genauer als LauncherInstalled.dat - dort bleibt die Version nach einem Update manchmal alt stehen."""
    found = {}
    for path in glob.glob(os.path.join(EGL_ITEMS, "*.item")):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            found[data["AppName"]] = (data.get("AppVersionString"), data.get("InstallLocation") or "",
                                      os.path.getmtime(path))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def _same_dir(a, b):
    return os.path.normcase(os.path.abspath(a or "")) == os.path.normcase(os.path.abspath(b or ""))


def _legendary_time(lgd_dir, app, version):
    """Wann Legendary diese Version eingetragen hat: ihre Dateiliste wird dabei gespeichert."""
    pattern = os.path.join(lgd_dir, "manifests", f"{glob.escape(app)}_*_{glob.escape(version)}.manifest")
    found = glob.glob(pattern) + glob.glob(os.path.join(lgd_dir, "manifests", f"{glob.escape(app)}.manifest"))
    return max((os.path.getmtime(f) for f in found), default=0)
LOGIN_URL = "https://legendary.gl/epiclogin"

UE_NS = "ue"
MEGASCANS_NS = "89efe5924d3d467c839449ab6ab52e7f"
TOOL_WORDS = ("devkit", "modkit", "mod kit", "editor", "sdk")
REQUEST_PAUSE = 0.3  # Sekunden zwischen Katalog-Anfragen im langsamen Tempo
PARALLEL = 4  # so viele Katalog-Anfragen gleichzeitig, solange Epic sich nicht beschwert
BUSY_TRIES = 4  # so oft darf Epic "zu viele Anfragen" melden, dann hoeren wir auf
BUSY_WAIT = 5  # Sekunden Wartezeit nach der ersten Meldung, danach jeweils doppelt so lange
LIB_SCHEMA = 2  # hochzaehlen, wenn library.json neue Eintragsarten bekommt (2: DLCs) -> einmal neu aufbauen
FAB_SCHEMA = 3  # hochzaehlen, wenn fab.json neue Felder bekommt -> Cache wird neu geladen


def read_json(path, default):
    """JSON lesen; fehlt die Datei oder ist sie kaputt -> default. Wird sie gerade ausgetauscht
    (write_json), sperrt Windows sie fuer einen Augenblick - dann kurz warten statt default zu liefern,
    sonst wuerde z. B. settings.save die Standardwerte zurueckschreiben."""
    for attempt in range(20):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except PermissionError:
            time.sleep(0.02)
        except (OSError, ValueError):
            return default
    return default


def _load(name, default):
    return read_json(os.path.join(DATA_DIR, name), default)


def write_json(path, data, **dump_args):
    """JSON sicher schreiben: erst in eine eigene Zwischendatei, dann austauschen. Jeder Aufruf hat
    seine eigene Zwischendatei - zwei Hintergrundaufgaben koennen sich so nicht in die Quere kommen."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, **dump_args)
        for attempt in range(10):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:  # Windows: liest gerade jemand die Datei, kurz warten
                if attempt == 9:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _save(name, data):
    write_json(os.path.join(DATA_DIR, name), data)


def _image(key_images, *types):
    for t in types:
        for img in key_images or []:
            if img.get("type") == t:
                return img.get("url")
    return (key_images or [{}])[0].get("url") if key_images else None


def legendary_dir():
    """Legendarys Datenordner - dieselbe Reihenfolge wie Legendary selbst (lfs/lgndry.py)."""
    return os.environ.get("LEGENDARY_CONFIG_PATH") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config")), "legendary")


def _prune_legendary_cache():
    """Legendary laedt beim Start ALLE gespeicherten Metadaten in den Speicher.

    Wir brauchen sie nur fuer installierte Eintraege (lgd_run holt sie bei
    Bedarf einzeln nach) - der Rest kostet nur RAM und Startzeit.
    """
    base = legendary_dir()
    try:
        with open(os.path.join(base, "installed.json"), encoding="utf-8") as f:
            keep = tuple(json.load(f))
    except (OSError, ValueError):
        return  # im Zweifel nichts loeschen
    for folder in ("metadata", "manifests"):
        path = os.path.join(base, folder)
        if not os.path.isdir(path):
            continue
        # Dateinamen beginnen mit dem appName (metadata/<app>.json, manifests/<app>_<...>.manifest)
        for name in os.listdir(path):
            if name.endswith((".json", ".manifest")) and not name.startswith(keep):
                try:
                    os.remove(os.path.join(path, name))
                except OSError:
                    pass


class _Busy(Exception):
    """Epic nimmt gerade keine weiteren Anfragen an."""


class _Polite:
    """Anfragen an Epic, mehrere gleichzeitig. Meldet Epic "zu viele Anfragen" (429), warten alle, und ab da
    geht es einzeln und mit Pausen weiter. Kommt die Meldung zu oft, ist Schluss (_Busy), statt weiter zu draengen."""

    def __init__(self, session):
        self.session = session
        self._lock = threading.Lock()
        self._one = threading.Lock()  # langsames Tempo: immer nur eine Anfrage
        self._until = 0  # vorher nichts schicken
        self.busy = 0

    def _send(self, url, **args):
        while True:
            if self.busy >= BUSY_TRIES:
                raise _Busy
            wait = self._until - time.time()
            if wait <= 0:
                break
            time.sleep(min(wait, 1))
        sent = time.time()
        r = self.session.get(url, **args)
        if r.status_code != 429:
            return r
        with self._lock:
            if sent >= self._until:  # gleichzeitig abgewiesene Anfragen zaehlen als eine Meldung
                self.busy += 1
                try:
                    wait = float(r.headers.get("Retry-After") or 0)
                except (TypeError, ValueError):
                    wait = 0
                self._until = time.time() + min(max(wait, BUSY_WAIT * 2 ** (self.busy - 1)), 60)
                debuglog.log("library", "Epic meldet zu viele Anfragen", mal=self.busy)
        return None

    def get(self, url, **args):
        while True:
            if self.busy:
                with self._one:
                    r = self._send(url, **args)
                    time.sleep(REQUEST_PAUSE)
            else:
                r = self._send(url, **args)
            if r is not None:
                r.raise_for_status()
                return r


_partner_lock = threading.Lock()


def _remember_partners(found):
    """partners.json: {catalogItemId: Angaben zum fremden Launcher oder None (normales Epic-Spiel)}."""
    with _partner_lock:
        known = _load("partners.json", {})
        known.update({cid: partner.from_catalog(item) for cid, item in found.items()})
        _save("partners.json", known)
        return known


def _catalog_entry(item):
    main = item.get("mainGameItem") or {}
    return {
        "title": item.get("title"),
        "dlc": bool(main),
        # appName des Hauptspiels - so haengt Legendary DLCs an ihr Spiel
        "mainApp": next((x.get("appId") for x in main.get("releaseInfo") or [] if x.get("appId")), None),
        "categories": [c.get("path") for c in item.get("categories", [])],
        "image": _image(item.get("keyImages"), "DieselGameBoxTall", "DieselGameBox", "Thumbnail"),
        "wide": _image(item.get("keyImages"), "DieselGameBox", "Featured", "DieselGameBoxTall"),
        "developer": item.get("developer"),
    }


def _shared_folders(items, installed):
    """Eigenstaendige Programme, die sich einen Ordner teilen (UEFN liegt in dem von Fortnite): appName -> Titel
    des anderen. Plugins im Engine-Ordner und DLCs zaehlen nicht - sie gehoeren dazu."""
    folders, result = {}, {}
    for i in items:
        if i["appName"] in installed and i["kind"] in ("engine", "tool", "game"):
            folders.setdefault(os.path.normcase(os.path.abspath(installed[i["appName"]]["path"])), []).append(i)
    for group in folders.values():
        for i in group:
            other = next((o for o in group if o is not i), None)
            if other:
                result[i["appName"]] = other["title"]
    return result


class EpicService:
    def __init__(self):
        _prune_legendary_cache()
        self.core = LegendaryCore()
        self.core.egs.request_timeout = 120  # die Rohliste ist sehr gross
        self._lock = threading.Lock()

    # --- Anmeldung -----------------------------------------------------------
    def account(self):
        with self._lock:
            try:
                if self.core.lgd.userdata and self.core.login():
                    return {"loggedIn": True, "name": self.core.lgd.userdata.get("displayName")}
            except Exception:
                pass
            return {"loggedIn": False, "name": None}

    def account_id(self):
        return (self.core.lgd.userdata or {}).get("account_id")

    def _save_own(self, who, name, data):
        """Kontodaten speichern - ausser das Konto wurde waehrend des Ladens gewechselt."""
        if self.account_id() != who:
            raise RuntimeError(tr("Das Konto wurde inzwischen gewechselt."))
        _save(name, data)

    def _drop_account_data(self):
        """Alles vergessen, was nur zum bisherigen Konto gehoert."""
        lgd = self.core.lgd
        lgd._assets = lgd._entitlements = lgd._achievements = None
        for path in [os.path.join(DATA_DIR, n) for n in ("library.json", "fab.json")] \
                + [os.path.join(lgd.path, n) for n in ("assets.json", "entitlements.json", "achievements.json")]:
            try:
                os.remove(path)
            except OSError:
                pass

    def accounts(self):
        """Aktives und gemerkte Konten - nur Kennung und Name, nie die Anmeldedaten."""
        from . import accounts
        current = self.account_id()
        others = [{"id": i, "name": a["name"]} for i, a in accounts.load().items() if i != current]
        return {"current": {"id": current, "name": self.core.lgd.userdata.get("displayName")} if current else None,
                "others": sorted(others, key=lambda a: a["name"].lower())}

    def switch_account(self, account_id):
        """Zu einem gemerkten Konto wechseln. Klappt das nicht, bleibt das bisherige angemeldet.
        -> None oder Fehlerschluessel: "UNKNOWN", "EXPIRED" (neu anmelden), "OFFLINE"."""
        from . import accounts
        with self._lock:
            other = accounts.load().get(account_id)
            if not other:
                return "UNKNOWN"
            with self.core.lgd.userdata_lock as lock:
                old = dict(lock.data) if lock.data else None
                if old and old.get("account_id") == account_id:
                    return None
                if old:
                    accounts.remember(old)  # zuerst: misslingt das, wird nicht gewechselt
                lock.data = dict(other["data"])
                self.core.logged_in = False
                try:
                    ok = self.core._login(lock)
                except Exception:  # noqa: BLE001 - nur die Art melden, nie die Anmeldedaten
                    ok = False
                if not ok:
                    problem = "EXPIRED" if lock.data is None else "OFFLINE"
                    self.core.logged_in = False  # naechster Zugriff meldet das bisherige Konto wieder an
                    if old:
                        lock.data = old
                    else:
                        lock.clear()
                    if problem == "EXPIRED":
                        accounts.forget(account_id)
                    return problem
                new = dict(lock.data)
            self._drop_account_data()
            accounts.remember(new)
        return None

    def forget_account(self, account_id):
        """Gemerktes Konto entfernen und seine Anmeldung auch bei Epic beenden."""
        from legendary.api.egs import EPCAPI

        from . import accounts
        with self._lock:
            other = accounts.load().get(account_id)
            if not other or account_id == self.account_id():
                return
            accounts.forget(account_id)
        try:
            egs = EPCAPI(timeout=10)
            self._kill_session(egs, egs.start_session(refresh_token=other["data"]["refresh_token"])["access_token"])
        except Exception:  # noqa: BLE001 - offline oder schon abgelaufen: hier ist es trotzdem weg
            pass

    @staticmethod
    def _kill_session(egs, token):
        egs.session.delete(f"https://{egs._oauth_host}/account/api/oauth/sessions/kill/{token}",
                           headers={"Authorization": f"bearer {token}"}, timeout=10)

    def web_login_url(self, then):
        """Adresse, die Epics Webseite im eingebauten Browser mit dem aktiven Konto anmeldet und dann `then`
        zeigt - ueber einen einmaligen, kurzlebigen Code (nie protokollieren). None, wenn Epic keinen gibt."""
        try:
            with self._lock:
                self.core.login()
                code = self.core.egs.get_game_token().get("code")
        except Exception as e:  # noqa: BLE001 - dann eben ohne automatische Anmeldung
            debuglog.log("account", "Austauschcode fehlgeschlagen", error=type(e).__name__)
            return None
        return "https://www.epicgames.com/id/exchange?" + urllib.parse.urlencode(
            {"exchangeCode": code, "redirectUrl": then}) if code else None

    def login_with_text(self, text):
        match = re.search(r'"authorizationCode"\s*:\s*"([0-9a-f]{32})"', text or "") \
            or re.search(r"\b([0-9a-f]{32})\b", text or "")
        if not match:
            return {"ok": False, "error": tr("Kein Code im Text gefunden.")}
        from . import accounts
        with self._lock:
            before = dict(self.core.lgd.userdata or {})
            if before:
                accounts.remember(before)  # weiteres Konto: das bisherige bleibt gemerkt
            ok = self.core.auth_code(match.group(1))
            if ok:
                if before.get("account_id") != self.account_id():
                    self._drop_account_data()
                try:
                    accounts.remember(self.core.lgd.userdata)
                except Exception:  # noqa: BLE001 - Linux ohne Schluesselbund: dann nur dieses eine Konto
                    debuglog.log("account", "Konto nicht gemerkt")
        if not ok:
            return {"ok": False, "error": tr("Epic hat den Code abgelehnt - vermutlich abgelaufen. Bitte neu holen.")}
        return {"ok": True, **self.account()}

    def logout(self):
        with self._lock:
            # auch bei Epic beenden - sonst bliebe die Anmeldung dort noch eine Weile gueltig
            # (Legendarys eigenes invalidate_session nutzt ein nie gesetztes Feld - darum hier selbst)
            try:
                if self.core.lgd.userdata:
                    self.core.login()  # abgelaufenes Token erst erneuern, sonst lehnt Epic das Beenden ab
                token = (self.core.lgd.userdata or {}).get("access_token")
                if token:
                    self._kill_session(self.core.egs, token)
            except Exception:  # offline o. ae.: lokal trotzdem abmelden
                pass
            who = self.account_id()
            self.core.lgd.invalidate_userdata()
            self.core.logged_in = False
            self._drop_account_data()
            if who:
                from . import accounts
                accounts.forget(who)  # abgemeldet heisst abgemeldet - andere gemerkte Konten bleiben
        return {"loggedIn": False}

    # --- Lokal installiert ---------------------------------------------------
    def installed(self):
        """Installiert von Epic Launcher oder von uns (appName -> Ort/Version/Quelle).

        Legendary-Eintraege gewinnen: nach Uebernahme/Update sind sie aktueller.
        Epic-Launcher-Eintraege zaehlen nur, solange der Ordner noch existiert.
        """
        try:
            with open(EGL_INSTALLED, encoding="utf-8") as f:
                entries = json.load(f).get("InstallationList", [])
        except (OSError, ValueError):
            entries = []
        items = _egl_items()
        result, egl_time = {}, {}
        for e in entries:
            if not os.path.isdir(e["InstallLocation"]):
                continue
            version, item_dir, changed = items.get(e["AppName"], (None, None, 0))
            # die .item-Datei wird bei jedem Update geschrieben - ihre Version gilt, wenn sie zum Ordner passt
            if version and _same_dir(item_dir, e["InstallLocation"]):
                e = {**e, "AppVersion": version}
            result[e["AppName"]] = {"path": e["InstallLocation"], "version": e["AppVersion"], "source": "egl"}
            egl_time[e["AppName"]] = changed
        # der neue Epic Launcher (er ersetzt den alten); Reste des alten gelten nur, wenn sie juenger sind
        for app, item in egl_v2.items().items():
            if app in result and egl_time[app] > item["_changed"]:
                continue
            result[app] = {"path": item["InstallLocation"], "version": item["AppVersionString"], "source": "egl",
                           "eglNew": True}
            egl_time[app] = item["_installed"]
        # direkt lesen: die Download-Prozesse schreiben die Datei, unser Core-Objekt merkt das nicht
        lgd_dir = self.core.lgd.path
        try:
            with open(os.path.join(lgd_dir, "installed.json"), encoding="utf-8") as f:
                own = json.load(f)
        except (OSError, ValueError):
            own = {}
        for app, ig in own.items():
            egl = result.get(app)
            # Steht die Installation in beiden Listen mit verschiedener Version (z. B. im Epic Launcher
            # aktualisiert, nachdem sie einmal hier lief), gilt der neuere Eintrag - sonst bliebe nach
            # einem Update im Epic Launcher die Update-Meldung hier stehen.
            if egl and egl["version"] != ig["version"] and _same_dir(egl["path"], ig["install_path"]) \
                    and egl_time.get(app, 0) > _legendary_time(lgd_dir, app, ig["version"]):
                continue
            # inEgl: der Epic Launcher fuehrt dieselbe Installation ebenfalls (fuer Hinweise in der Oberflaeche)
            result[app] = {"path": ig["install_path"], "version": ig["version"], "source": "legendary",
                           "inEgl": bool(egl and _same_dir(egl["path"], ig["install_path"]))}
            if result[app]["inEgl"] and egl.get("eglNew"):
                result[app]["eglNew"] = True
        return result

    def heroic_installed(self):
        """Was Heroic installiert hat (appName -> Ordner): Vorschlaege fuer "Vorhandene hinzufuegen"."""
        path = os.path.join(os.environ.get("APPDATA", ""), "heroic", "legendaryConfig", "legendary", "installed.json")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        return {app: ig["install_path"] for app, ig in data.items()
                if isinstance(ig, dict) and os.path.isdir(ig.get("install_path") or "")}

    # --- Bibliothek: Spiele, Engines, Tools ----------------------------------
    def _catalog(self, wanted):
        """Katalog-Infos je catalogItemId, dauerhaft gecacht. wanted: {ns: [ids]}."""
        cache = _load("catalog.json", {})
        polite = _Polite(self.core.egs.session)
        host = self.core.egs._catalog_host
        chunks = []
        for ns, ids in wanted.items():
            missing = [i for i in ids if i not in cache or (cache[i].get("dlc") and "mainApp" not in cache[i])]
            chunks += [(ns, missing[start:start + 50]) for start in range(0, len(missing), 50)]
        if not chunks:
            return cache

        def fetch(ns, chunk):
            return polite.get(f"https://{host}/catalog/api/shared/namespace/{ns}/bulk/items",
                              params=[("id", i) for i in chunk] + [("includeMainGameDetails", "true"),
                                                                    ("country", "DE"), ("locale", "de")],
                              timeout=60).json()

        started, problem, found = time.time(), None, {}

        def keep():  # Geladenes sichern - nach einem Abbruch geht es dort weiter
            if found:
                _remember_partners(found)
                cache.update({cid: _catalog_entry(item) for cid, item in found.items()})
                found.clear()
                _save("catalog.json", cache)

        with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
            jobs = [pool.submit(fetch, *c) for c in chunks]
            for job in as_completed(jobs):
                if job.cancelled():
                    continue
                try:
                    found.update(job.result())
                except _Busy:  # der Rest kommt beim naechsten Aktualisieren
                    pass
                except Exception as e:  # noqa: BLE001 - erst Geladenes sichern, dann melden
                    if problem is None:
                        problem = e
                        for other in jobs:
                            other.cancel()
                if len(found) >= 50:
                    keep()
        keep()
        debuglog.log("library", "Katalog geladen", anfragen=len(chunks), s=round(time.time() - started, 1), zu_viele=polite.busy)
        if problem:
            raise problem
        return cache

    def _fetch_partners(self, ns, ids):
        session, host = self.core.egs.session, self.core.egs._catalog_host
        r = session.get(f"https://{host}/catalog/api/shared/namespace/{ns}/bulk/items",
                        params=[("id", i) for i in ids] + [("country", "DE"), ("locale", "de")], timeout=30)
        if r.status_code == 429:
            return None
        r.raise_for_status()
        # auch Nichtgefundenes merken, sonst wird es jedes Mal neu gefragt
        return _remember_partners({**{i: {} for i in ids}, **r.json()})

    def partner_of(self, item):
        """Laeuft dieses Spiel ueber einen anderen Launcher? Noch unbekannt -> bei Epic nachfragen."""
        cid = item.get("catalogItemId")
        known = _load("partners.json", {})
        if item["kind"] != "game" or not cid:
            return None
        if cid not in known:
            try:
                with self._lock:
                    self.core.login()
                known = self._fetch_partners(item["namespace"], [cid]) or known
            except Exception:  # dann sagt es Legendary beim Installieren
                errlog.error("ERROR in epic.partner_of")
        return known.get(cid)

    def fill_partners(self):
        """Im Hintergrund: fuer Spiele aus einer Bibliothek von vor dieser Version nachfragen (einmalig, langsam)."""
        known, todo = _load("partners.json", {}), {}
        for i in _load("library.json", {"items": []})["items"]:
            if i["kind"] == "game" and i.get("catalogItemId") and i["catalogItemId"] not in known:
                todo.setdefault(i["namespace"], set()).add(i["catalogItemId"])
        if todo:
            with self._lock:
                self.core.login()
        for ns, ids in todo.items():
            ids = sorted(ids)
            for start in range(0, len(ids), 50):
                if self._fetch_partners(ns, ids[start:start + 50]) is None:
                    return  # zu viele Anfragen: beim naechsten Mal weiter
                time.sleep(2 * REQUEST_PAUSE)

    def library(self, refresh=False):
        cached = _load("library.json", None)
        if cached and not refresh and cached.get("schema") == LIB_SCHEMA:
            return self._with_install_state(cached)
        return self._with_install_state(self._fetch_library())

    def check_updates(self, min_age=1800):
        """Aktuelle Versionsnummern holen (eine Anfrage). Taucht bei Epic etwas Neues auf (neue
        Engine, Preview, DevKit, Spiel), wird die Bibliothek einmal komplett neu geladen."""
        who = self.account_id()
        data = _load("library.json", None)
        if not data:
            return None
        if data.get("schema") != LIB_SCHEMA:  # aeltere Launcher-Version: Bibliothek einmal neu aufbauen
            try:
                data = self._fetch_library()
            except Exception:
                errlog.error("ERROR in epic.check_updates")
        announce = []
        if time.time() - data.get("checked", data.get("updated", 0)) >= min_age:
            with self._lock:
                self.core.login()
                assets = self.core.egs.get_game_assets(platform="Windows")
            latest = {a["appName"]: a.get("buildVersion") for a in assets}
            known = {i["appName"] for i in data["items"]}
            others = _other_apps(assets)
            seen = data.get("seenApps")
            current = {a["appName"] for a in assets if _is_engine(a)}
            # neu hinzugekommen ODER bei Epic weggefallen (z. B. zurueckgezogen) -> Liste neu aufbauen
            is_new = bool(current - known) or any(i["kind"] == "engine" and i["appName"] not in current for i in data["items"]) \
                or (seen is not None and (bool(others - set(seen)) or bool(set(seen) - others)))
            refreshed = None
            if is_new:
                try:
                    refreshed = self._fetch_library()
                except Exception:  # Epic gerade nicht erreichbar - beim naechsten Mal erneut
                    errlog.error("ERROR in epic.check_updates")
            if refreshed:
                data = refreshed
                announce = [i["title"] for i in data["items"] if i["appName"] not in known and i["kind"] in ("engine", "tool")]
            else:
                ids = {a["appName"]: a["catalogItemId"] for a in assets}
                for item in data["items"]:
                    item["latest"] = latest.get(item["appName"], item.get("latest"))
                    item["catalogItemId"] = ids.get(item["appName"], item.get("catalogItemId"))
                if seen is None:
                    data["seenApps"] = sorted(others)
                with self._lock:
                    self._mark_previews(data["items"])  # auch der Wechsel von Preview zur fertigen Version
            data["checked"] = time.time()
            # aktuelle Versionen auch der Fab-Assets merken (Startseite: Asset-Updates)
            self._save_own(who, "asset_versions.json", {"checked": data["checked"], "versions": latest})
            self._save_own(who, "library.json", data)
        return {**self._with_install_state(data), "newItems": announce}

    def _mark_previews(self, items):
        """Preview-Versionen der Engine erkennen: Epic fuehrt sie unter engines/preview. Immer frisch
        fragen (nicht aus catalog.json), geprueft werden nur die neuesten und bisherige Previews."""
        engines = sorted((i for i in items if i["kind"] == "engine"), key=_engine_sort)
        ids = list({i["catalogItemId"] for i in engines[:3]} | {i["catalogItemId"] for i in engines if i.get("preview")})
        if not ids:
            return
        try:
            r = self.core.egs.session.get(f"https://{self.core.egs._catalog_host}/catalog/api/shared/namespace/{UE_NS}/bulk/items",
                                          params=[("id", i) for i in ids] + [("country", "DE"), ("locale", "de")], timeout=60)
            r.raise_for_status()
            info = r.json()
        except (requests.RequestException, ValueError):
            return  # bisheriger Stand bleibt
        for item in engines:
            found = info.get(item["catalogItemId"])
            if found is not None:
                item["preview"] = any(c.get("path") == "engines/preview" for c in found.get("categories", []))
                item["title"] = "Unreal Engine " + item["appName"][3:] + (" Preview" if item["preview"] else "")

    def find(self, app_name):
        data = _load("library.json", {"items": []})
        return next((i for i in data["items"] if i["appName"] == app_name), None)

    def _fetch_library(self):
        with self._lock:
            self.core.login()
            who = self.account_id()
            assets = self.core.egs.get_game_assets(platform="Windows")

        # Katalog-Infos direkt zu jedem Download holen (die Asset-Liste ist genau das, was das Konto
        # besitzt) - nicht ueber die separate Bibliotheksliste, deren Eintraege nicht immer passen
        wanted = {}
        for a in assets:
            if a["namespace"] not in (UE_NS, MEGASCANS_NS):
                wanted.setdefault(a["namespace"], set()).add(a["catalogItemId"])
        catalog = self._catalog({ns: sorted(ids) for ns, ids in wanted.items()})

        items, pending = [], set()
        for a in assets:
            ns, name = a["namespace"], a["appName"]
            if ns == UE_NS:
                if not _is_engine(a):
                    continue  # Vault-Assets und Plugins kommen ueber Fab
                items.append({"appName": name, "kind": "engine", "title": "Unreal Engine " + name[3:],
                              "namespace": ns, "catalogItemId": a["catalogItemId"],
                              "latest": a.get("buildVersion"), "image": None})
                continue
            if ns == MEGASCANS_NS:
                continue
            info = catalog.get(a["catalogItemId"])
            if not info:
                pending.add(name)  # Epic gerade nicht erreichbar/zu viele Anfragen: beim naechsten Abgleich erneut
                continue
            cats = set(info["categories"])
            title = info["title"] or name
            launchable = "addons/launchable" in cats
            if info["dlc"] and not launchable:
                if info.get("mainApp"):  # wird unten nur behalten, wenn das Hauptspiel in der Bibliothek ist
                    items.append({"appName": name, "kind": "dlc", "parent": info["mainApp"], "title": title, "namespace": ns,
                                  "catalogItemId": a["catalogItemId"], "latest": a.get("buildVersion"),
                                  "image": info["image"], "wide": info["wide"], "developer": info["developer"]})
                continue
            if cats == {"addons"} and not launchable:
                continue  # reine Zusatzinhalte ohne eigenen Download-Sinn
            # Epic fuehrt DevKits/ModKits/Editoren unter "engines" oder "software"
            if cats & {"engines", "software"} or launchable or any(w in title.lower() for w in TOOL_WORDS):
                kind = "tool"
            else:
                kind = "game"
            items.append({"appName": name, "kind": kind, "title": title, "namespace": ns,
                          "catalogItemId": a["catalogItemId"], "latest": a.get("buildVersion"),
                          "image": info["image"], "wide": info["wide"], "developer": info["developer"]})

        # DLCs nur zu Spielen, die das Konto besitzt (ohne Hauptspiel nicht installierbar)
        games = {i["appName"] for i in items if i["kind"] == "game"}
        items = [i for i in items if i["kind"] != "dlc" or i["parent"] in games]
        items.sort(key=lambda i: (i["kind"], _engine_sort(i) if i["kind"] == "engine" else i["title"].lower()))
        with self._lock:
            self._mark_previews(items)
        now = time.time()
        # noch nicht eingeordnete Eintraege gelten nicht als gesehen - so holt der naechste Abgleich sie nach
        data = {"updated": now, "checked": now, "items": items, "seenApps": sorted(_other_apps(assets) - pending),
                "schema": LIB_SCHEMA}
        debuglog.log("library", "Bibliothek neu aufgebaut", assets=len(assets), eintraege=len(items),
                     nicht_eingeordnet=sorted(pending)[:20])
        self._save_own(who, "library.json", data)
        return data

    def ack_version(self, app_name, latest):
        """Epics Asset-Liste nennt fuer manche Eintraege eine andere Nummer als das Manifest
        (z. B. Conan Exiles Enhanced Dev Kit). Hat die Vorschau bestaetigt, dass die installierte
        Version schon dem aktuellen Manifest entspricht, gilt diese Nummer als erledigt - bis
        Epic eine neue meldet."""
        acks = _load("version_ack.json", {})
        debuglog.log("library", "Abweichende Epic-Versionsnummer als aktuell markiert", app=app_name, latest=latest)
        acks[app_name] = latest
        _save("version_ack.json", acks)

    def _with_install_state(self, data):
        inst = self.installed()
        shared = _shared_folders(data["items"], inst)
        acks = _load("version_ack.json", {})
        partners = _load("partners.json", {})
        versions = None  # Epics aktuelle Versionen (fuer das Fab-Plugin der Engines), nur bei Bedarf gelesen
        options = _load("options.json", {})  # von components.refresh_options im Hintergrund ermittelt
        for item in data["items"]:
            local = inst.get(item["appName"])
            item["installed"] = bool(local)
            item["source"] = local["source"] if local else None
            item["inEgl"] = bool(local) and (local["source"] == "egl" or local.get("inEgl", False))
            item["eglNew"] = bool(local and local.get("eglNew"))  # neuer Epic Launcher: bekommt keine Rueckmeldung
            item["path"] = local["path"] if local else None
            item["sharedWith"] = shared.get(item["appName"])  # Update nur ueber den Epic Launcher
            item["version"] = local["version"] if local else None
            item["updateAvailable"] = bool(local and item.get("latest") and local["version"] != item["latest"]
                                           and acks.get(item["appName"]) != item["latest"])
            other = partners.get(item.get("catalogItemId")) if item["kind"] == "game" \
                and not (local and local["source"] == "legendary") else None
            item["partner"] = other["store"] if other else None
            if other:  # installiert und aktualisiert wird im anderen Launcher
                folder = partner.install_dir(other)
                item.update(installed=bool(folder), path=folder, source="partner" if folder else None,
                            version=None, updateAvailable=False, inEgl=False, eglNew=False, sharedWith=None)
                continue
            known = options.get(item["appName"]) or {}
            # None = noch unbekannt (Button bleibt sichtbar); nur fuer die installierte Version gueltig
            item["hasOptions"] = known.get("has") if local and known.get("version") == local["version"] else None
            if item["kind"] == "engine" and local:
                item["plugins"] = sorted(n.split("_")[0] for n, v in inst.items()
                                         if v["path"] == local["path"] and n != item["appName"])
                if versions is None:
                    versions = _load("asset_versions.json", {}).get("versions") or {}
                item["fabPlugin"] = engine_plugin.status(item["appName"], local["path"], versions) if plat.WINDOWS else None
        return data

    # --- Fab-Bibliothek -------------------------------------------------------
    @staticmethod
    def _fab_pages(user):
        """Alle Seiten der Fab-Bibliothek, nacheinander (jede Seite nennt erst die naechste)."""
        s = requests.Session()
        s.headers["Authorization"] = f"bearer {user['access_token']}"
        polite = _Polite(s)
        raw, cursor = [], None
        for _ in range(200):
            params = {"count": 100, **({"cursor": cursor} if cursor else {})}
            try:
                page = polite.get(f"https://www.fab.com/e/accounts/{user['account_id']}/ue/library", params=params,
                                  timeout=60).json()
            except _Busy:
                raise RuntimeError(tr("Fab nimmt gerade keine weiteren Anfragen an. Bitte versuche es in ein paar Minuten noch einmal.")) from None
            raw += page.get("results", [])
            cursor = (page.get("cursors") or {}).get("next")
            if not cursor:
                break
        return raw

    def fab(self, refresh=False):
        cached = _load("fab.json", None)
        if cached and not refresh and cached.get("schema") == FAB_SCHEMA:
            return cached

        with self._lock:
            self.core.login()
            user = dict(self.core.lgd.userdata)

        def own_assets():
            with self._lock:
                return {a["appName"] for a in self.core.egs.get_game_assets(platform="Windows")}

        # Epics Asset-Liste braucht allein bis zu 10 Sekunden - sie laeuft neben den Seiten von Fab her
        with ThreadPoolExecutor(max_workers=1) as pool:
            assets = pool.submit(own_assets)
            raw = self._fab_pages(user)
            assets = assets.result()

        items = []
        for it in raw:
            # Fehlt eine Version in Epics Asset-Liste, kommt sie ueber Fab - ladbar sind alle
            versions = [{"artifactId": v["artifactId"], "engines": v.get("engineVersions", []),
                         "downloadable": True, "direct": v["artifactId"] in assets}
                        for v in it.get("projectVersions", [])]
            images = it.get("images") or []
            items.append({
                "id": it.get("assetId"),
                "namespace": it.get("assetNamespace"),
                "title": it.get("title"),
                "seller": it.get("seller"),
                "type": it.get("listingType"),
                "kind": it.get("distributionMethod"),  # ASSET_PACK / CODE_PLUGIN / COMPLETE_PROJECT
                "categories": [c.get("name") for c in it.get("categories", [])],
                "image": images[0]["url"] if images else None,
                "url": it.get("url"),
                "versions": versions,
                "engines": sorted({e for v in versions for e in v["engines"]}, key=_version_key),
                "downloadable": any(v["downloadable"] for v in versions),
            })
        items.sort(key=lambda i: (i["title"] or "").lower())
        data = {"updated": time.time(), "schema": FAB_SCHEMA, "items": items}
        self._save_own(user["account_id"], "fab.json", data)
        return data

    def locked(self):
        """Sperre fuer Zugriffe auf Legendarys Anmeldung (Token-Erneuerung)."""
        return self._lock

    def fab_cached(self):
        """Fab-Bibliothek nur aus dem Zwischenspeicher - laedt nie von Epic (fuer die Startseite)."""
        return _load("fab.json", None) or {"items": []}

    def fab_item(self, asset_id):
        return next((i for i in self.fab()["items"] if i["id"] == asset_id), None)

    def asset_ref(self, artifact_id):
        """namespace/catalogItemId zu einer Fab-Version (aus Epics Asset-Liste)."""
        with self._lock:
            self.core.login()
            for a in self.core.get_assets(update_assets=False) or self.core.get_assets(update_assets=True):
                if a.app_name == artifact_id:
                    return a
        return None


def _version_key(engine):
    nums = re.findall(r"\d+", engine or "")
    return tuple(int(n) for n in nums) or (0,)


def _is_engine(asset):
    return asset["namespace"] == UE_NS and bool(re.match(r"^UE_\d", asset["appName"]))


def _other_apps(assets):
    """Alles ausser Engines und Vault-Inhalten - daran erkennt der Launcher neue DevKits und Spiele."""
    return {a["appName"] for a in assets if a["namespace"] not in (UE_NS, MEGASCANS_NS)}


def _engine_sort(item):
    return tuple(-n for n in _version_key(item["appName"]))
