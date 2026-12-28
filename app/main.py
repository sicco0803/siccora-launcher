"""Siccora Launcher - schlanker Ersatz fuer den Epic Games Launcher."""
import collections
import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser

import requests
import webview

from backend import bridge_guard, design_catalog, linux_engines, plat, portal_dialog, proton, proton_ge, themes
from backend import autostart, cleanup, components, crashes, debuglog, errlog, freefab, launch, projects, selfupdate, settings
from backend.tray import Tray
from backend.downloads import Downloads, _total_ram_mib, egl_pending_flush, egl_startup_check, hide_servers
from backend.epic import DATA_DIR, LOGIN_URL, EpicService
from backend.storepanel import GtkStorePanel, StorePanel, guard_main
from backend import partner, plugin_blocklist, plugin_catalog, plugin_files, plugin_native, plugin_server, plugins, storepanel, winframe
from backend.fab_install import KINDS, compatibility, read_project
from backend.fab_install import plan as fab_plan
from backend.i18n import set_lang, tr
from backend.preview import _installed_manifest, update_preview, progress as preview_progress
from backend import rust_core, vault
from backend.vault import asset_updates, epic_cached, epic_vault_dirs

# im fertigen Paket liegen ui/ usw. im Entpack-Ordner von PyInstaller
HERE = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
APP_VERSION = "1.3.4"

# Sprache fest in der Adresse: Fab ignoriert die Browsersprache und entscheidet sonst
# selbst (bei Mike kam so eine fremde Sprache heraus); Fab: ?lang=de, Epic: /de/ bzw. /en-US/
STORES = {
    "fab": "https://www.fab.com/?lang={fab}",
    "epic": "https://store.epicgames.com/{epic}/",
}
STORE_LANG = {"de": {"fab": "de", "epic": "de"}, "en": {"fab": "en", "epic": "en-US"},
              "fr": {"fab": "fr", "epic": "fr"}, "es": {"fab": "es", "epic": "es-ES"},
              "it": {"fab": "it", "epic": "it"}, "pl": {"fab": "pl", "epic": "pl"},
              "pt": {"fab": "pt", "epic": "pt-BR"}, "nl": {"fab": "en", "epic": "en-US"},
              "zh": {"fab": "zh-cn", "epic": "zh-CN"}, "ja": {"fab": "ja", "epic": "ja"}, "ko": {"fab": "ko", "epic": "ko"}}  # Fab/Epic: kein Niederlaendisch
BROWSER_LANG = {"de": "de-DE", "en": "en-US", "fr": "fr-FR", "es": "es-ES", "it": "it-IT", "pl": "pl-PL",
                "pt": "pt-PT", "nl": "nl-NL", "zh": "zh-CN", "ja": "ja-JP", "ko": "ko-KR"}


def _safe(fn):
    """Fehler als Daten an die Oberflaeche geben statt die App zu stoppen."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            errlog.error(f"ERROR in action \"{fn.__name__}\"")
            debuglog.exception("api", f"{fn.__name__} fehlgeschlagen")
            return {"error": hide_servers(f"{type(e).__name__}: {e}")}
    wrapper.__name__ = fn.__name__
    return wrapper


def _file_types(key, patterns):
    """Filter fuer die Dateiauswahl. pywebview nimmt in der Beschreibung nur Buchstaben, Ziffern und Leerzeichen an -
    ein Bindestrich ("Unreal-Projekt") liess den Dialog sonst mit einem Fehler abbrechen."""
    return (" ".join("".join(c if c.isalnum() else " " for c in tr(key)).split()) + f" ({patterns})",)


def _file_dialog(kind, start=None, **kw):
    """Datei-/Ordnerauswahl -> Tupel mit Pfad oder None. Windows: pywebview. Linux: eigener GTK-Dialog."""
    if plat.WINDOWS:
        return webview.windows[0].create_file_dialog(kind, **kw)
    return _gtk_file_dialog(kind, start, kw.get("file_types") or (), bool(kw.get("allow_multiple")))


def _gtk_file_dialog(kind, start, file_types, multiple=False):
    """Linux: zuerst der Dialog des Systems ueber das Desktop-Portal (eigenes Programm - ein Fehler dort,
    z. B. ein kaputtes Symbol im Icon-Theme, beendet nicht den Launcher). Ohne Portal: GTK direkt.
    pywebviews Dialog startete in "Zuletzt verwendet" ("Oeffnen" gesperrt) und blieb im AppImage bei
    einem Fehler still haengen - hier startet er in einem echten Ordner, und ein Fehler kommt als Meldung zurueck."""
    from gi.repository import GLib, Gtk
    start = start if start and os.path.isdir(start) else os.path.expanduser("~")
    title = tr("Ordner wählen") if kind == webview.FOLDER_DIALOG else tr("Datei wählen")
    try:
        return portal_dialog.choose(title, kind == webview.FOLDER_DIALOG, start, file_types, multiple, webview.windows[0].native)
    except portal_dialog.Unavailable as e:
        debuglog.log("dialog", "Kein Desktop-Portal, GTK-Dialog", reason=str(e))
    box, done = {}, threading.Event()

    def run():
        try:
            folder = kind == webview.FOLDER_DIALOG
            parent = webview.windows[0].native
            dlg = Gtk.FileChooserNative.new(title, parent,
                                            Gtk.FileChooserAction.SELECT_FOLDER if folder else Gtk.FileChooserAction.OPEN,
                                            None, None)
            dlg.set_modal(True)
            dlg.set_current_folder(start)
            dlg.set_select_multiple(multiple and not folder)
            for ft in file_types:  # "Beschreibung (*.zip)"
                name, _, pats = ft.partition("(")
                flt = Gtk.FileFilter()
                flt.set_name(ft)
                for p in pats.rstrip(")").split(";"):
                    if p.strip():
                        flt.add_pattern(p.strip())
                dlg.add_filter(flt)
            if dlg.run() == Gtk.ResponseType.ACCEPT and dlg.get_filename():
                box["value"] = tuple(dlg.get_filenames()) if multiple else (dlg.get_filename(),)
            dlg.destroy()
        except Exception as e:  # noqa: BLE001 - nie still haengen bleiben
            errlog.error("ERROR in the folder/file dialog (GTK)")
            box["error"] = f"{type(e).__name__}: {e}"
        finally:
            done.set()
        return False
    GLib.idle_add(run)
    done.wait()
    if "error" in box:
        raise RuntimeError(tr("Die Ordnerauswahl ließ sich nicht öffnen: {msg}", msg=box["error"]))
    return box.get("value")


plugin_native._dialog[:] = [_file_dialog]  # Plugins mit Programmteil nutzen dieselbe Auswahl


def _page_text(win):
    """Text der gerade geladenen Seite (Epics Anmelde-Abschluss mit dem einmaligen Code).
    Windows: per Skript. Linux (WebKit): Epics Seite verbietet dort per Content-Security-Policy
    das Skript, das pywebview dafuer nutzt - deshalb die geladenen Rohdaten direkt aus WebKit."""
    if os.name == "nt":
        # Adresse und Text in EINEM Skriptaufruf lesen und die Herkunft genau dieser Daten pruefen
        try:
            snap = win.evaluate_js("JSON.stringify({u: location.href, t: document.body.innerText})") or "{}"
            snap = json.loads(snap) if isinstance(snap, str) else snap  # pywebview liefert teils schon ein Objekt
            if not isinstance(snap, dict):
                raise ValueError
        except (TypeError, ValueError):
            return ""
        src = urllib.parse.urlparse(snap.get("u") or "")
        if src.scheme != "https" or src.hostname != "www.epicgames.com" or not src.path.startswith("/id/api/redirect"):
            return ""
        return snap.get("t") or ""
    from gi.repository import GLib, WebKit2

    def find_view(widget):
        if isinstance(widget, WebKit2.WebView):
            return widget
        for child in (widget.get_children() if hasattr(widget, "get_children") else []):
            found = find_view(child)
            if found:
                return found
        return None

    box, done = {}, threading.Event()

    def got(resource, res):
        try:
            box["text"] = bytes(resource.get_data_finish(res)).decode("utf-8", "replace")
        except Exception:
            box["text"] = ""
        done.set()

    def ask():
        view = find_view(win.native)
        resource = view.get_main_resource() if view else None
        # Herkunft genau der Daten pruefen, die gelesen werden (nicht nur die Adresse beim Laden-Ereignis)
        src = urllib.parse.urlparse(resource.get_uri() if resource else "")
        if src.scheme != "https" or src.hostname != "www.epicgames.com" or not src.path.startswith("/id/api/redirect"):
            resource = None
        if resource is None:
            box["text"] = ""
            done.set()
        else:
            resource.get_data(None, got)
        return False
    GLib.idle_add(ask)
    done.wait(10)
    return box.get("text", "")


def _plugin_shown(r):
    """Pruefergebnis fuer die Oberflaeche: Texte in der Sprache des Launchers. Hinweise der Inhaltspruefung nur bei
    fremden Plugins - bei offiziellen hat Siccora Studio sie vor dem Signieren gelesen."""
    m = plugins.localized(r["manifest"])
    if m.get("tier") == "official":
        m["warnings"] = []
    return {**r, "manifest": m}


def _themes_shown():
    """Alle Designs fuer die Oberflaeche; "catalog" = unveraendert aus dem Katalog, "shot" = Vorschaubild liegt bei."""
    mine = design_catalog.installed()
    return [{**x, "catalog": x["user"] and x["id"] in mine,
             "shot": not x["user"] and os.path.isfile(os.path.join(HERE, "ui", "previews", x["id"] + ".webp"))} for x in themes.available()]


class Api:
    def __init__(self):
        set_lang(settings.get("language") or "en")
        self._epic = EpicService()
        self._downloads = Downloads(on_change=self._after_job, owner=self._epic.account_id)
        self._components = {}  # appName -> (Zeitpunkt, letzte Komponenten-Analyse)
        self._store = None  # StorePanel, sobald das Fenster existiert (main)
        self._account = None  # eigenes StorePanel fuer die Kontoseite
        self._window = None  # Hauptfenster (main)
        self._login_window = None
        self._web_stale = False  # eingebauter Browser ist (noch) nicht mit dem aktiven Konto angemeldet
        self._close_confirmed = False
        self._tray = None  # Symbol im Infobereich (main)
        self._move_sizes = {}  # appName -> gemessene Ordnergroesse (Verschieben-Fenster)
        self._theme_pick = None  # zuletzt gewaehlte Design-Datei (Rueckfrage "ersetzen?")

    def _after_job(self, job):
        """Nach einer Aenderung am Element den Komponenten-Stand im Hintergrund neu pruefen,
        damit "Optionen" beim naechsten Oeffnen sofort da ist."""
        app = job["appName"]
        fab = job.get("fab") or {}
        if job["action"] == "fab" and job["status"] == "done" and fab.get("kind") == "COMPLETE_PROJECT":
            projects.register_created(fab["target"], fab.get("projectName"))
            return
        self._components.pop(app, None)
        if job["action"] == "uninstall":
            components.forget(app)
            return
        if job["status"] != "done" or job["action"] not in ("install", "update", "repair", "modify"):
            return
        if job["action"] in ("install", "update"):
            threading.Thread(target=self._follow_dlcs, args=(job,), daemon=True).start()
            threading.Thread(target=lambda: components.refresh_options(self._epic), daemon=True).start()
        comp = job.get("components") or {}
        if job["action"] == "modify" and components.record_change(
                self._epic, app, comp.get("selected", []), comp.get("removed", []), comp.get("adding", False)):
            return  # Stand direkt nachgefuehrt - sofort aktuell
        threading.Thread(target=lambda: components.analyse(self._epic, app, refresh=True), daemon=True).start()

    def _follow_dlcs(self, job):
        """Wie der Epic Launcher: nach der Installation eines Spiels seine DLCs mitinstallieren,
        nach einem Update die DLCs mit neuer Version nachziehen."""
        try:
            data = self._epic.library()
            dlcs = [i for i in data["items"] if i["kind"] == "dlc" and i.get("parent") == job["appName"]]
            for d in dlcs:
                if job["action"] == "install" and not d["installed"]:
                    self.install(d["appName"])
                elif d["installed"] and d.get("updateAvailable"):
                    self._queue_existing("update", d["appName"])
            if dlcs:
                debuglog.log("dlc", "Folgeauftraege", game=job["appName"], action=job["action"], dlcs=len(dlcs))
        except Exception:
            debuglog.exception("dlc", "DLC-Folgeauftraege fehlgeschlagen")

    @_safe
    def dlcs(self, app_name):
        return {"items": self._dlcs_of(app_name)}

    # --- Einstellungen -------------------------------------------------------
    @_safe
    def settings(self):
        return {**settings.load(), "workerChoices": settings.WORKER_CHOICES, "speedChoices": settings.SPEED_CHOICES,
                "ramGb": round(_total_ram_mib() / 1024),
                "epicVaultDirs": epic_vault_dirs(), "autostart": autostart.get(),
                "platform": "windows" if os.name == "nt" else "linux",
                "logDir": errlog.LOG_DIR,
                "core": bool(rust_core.executable()),  # nur in Testversionen
                "tray": os.name == "nt" or self._tray is not None,  # Linux: nur mit Infobereich auf dem Desktop
                "gameRunners": [] if os.name == "nt" else proton.find(),
                "themes": _themes_shown(),
                "antiCheat": [] if os.name == "nt" else [{"PROTON_EAC_RUNTIME": "EasyAntiCheat", "PROTON_BATTLEYE_RUNTIME": "BattlEye"}[k]
                                                         for k in sorted(proton.anticheat_runtimes())]}

    @_safe
    def save_settings(self, changes):
        changes = dict(changes or {})
        if "autostart" in changes:  # steht in Windows, nicht in settings.json
            if changes["autostart"] not in autostart.MODES:
                return {"error": tr("Ungültige Autostart-Einstellung.")}
            autostart.set_mode(changes.pop("autostart"))
        result = settings.save(changes)
        if "error" not in result and "language" in changes:
            set_lang(result["language"])
            if self._tray:
                self._tray.set_texts(_tray_texts())
        return {**result, "autostart": autostart.get()} if "error" not in result else result

    # --- Eigene Designs (Datenordner/themes, siehe backend/themes.py) ----------
    _THEME_ERRORS = {
        "nocss": "Bitte eine Design-Datei (.scdesign oder .css) wählen.",
        "name": "Ungültiger Dateiname: nur Kleinbuchstaben, Ziffern und - sind erlaubt (z. B. ocean.scdesign). Der Dateiname ist die ID des Designs.",
        "reserved": "„{id}“ ist der Name eines mitgelieferten Designs – bitte die Datei umbenennen (und data-theme=\"{id}\" in der Datei ebenso).",
        "big": "Die Datei ist zu groß (höchstens 512 KB).",
        "text": "Die Datei ist keine Textdatei (UTF-8).",
        "read": "Die Datei konnte nicht gelesen oder geschrieben werden.",
        "noinfo": "Das ist kein Launcher-Design: am Anfang der Datei fehlt der Infoblock /* @design … */.",
        "remote": "Das Design lädt Inhalte von außerhalb (Internetadresse oder @import). Aus Sicherheitsgründen geht das nicht – Bilder nur als data:-Adresse einbetten.",
        "noscope": "Die Regeln der Datei gehören nicht zu diesem Design: sie müssen mit :root[data-theme=\"{id}\"] beginnen – passend zum Dateinamen.",
        "missing": "Design nicht gefunden.",
    }

    def _theme_error(self, res):
        return tr(self._THEME_ERRORS.get(res["error"], "Design nicht gefunden."), id=res.get("id", ""))

    @_safe
    def theme_css(self, theme_id):
        res = themes.css(str(theme_id or ""))
        return {"error": self._theme_error(res)} if res.get("error") else res

    @_safe
    def install_theme(self, replace=False):
        """Design-Datei waehlen und in den Designs-Ordner kopieren. Bei schon vorhandenem Design erst
        nachfragen (replace=True installiert dann die zuletzt gewaehlte Datei - kein Pfad von aussen)."""
        if replace and self._theme_pick:
            path = self._theme_pick
        else:
            picked = _file_dialog(webview.OPEN_DIALOG, os.path.join(os.path.expanduser("~"), "Downloads"),
                                  file_types=_file_types("Launcher-Design", "*.scdesign;*.css"))
            if not picked:
                return {"cancelled": True}
            path = picked[0]
        self._theme_pick = None
        res = themes.install(path, replace=bool(replace))
        if res.get("exists"):
            self._theme_pick = path
            return res
        if res.get("error"):
            return {"error": self._theme_error(res)}
        debuglog.log("themes", "Design installiert", id=res["id"])
        return {**res, "themes": _themes_shown()}

    @_safe
    def remove_theme(self, theme_id):
        res = themes.remove(str(theme_id or ""))
        if res.get("error"):
            return {"error": self._theme_error(res)}
        current = settings.load().get("theme")
        if current not in themes.ids():  # das gewaehlte Design ist weg -> Standard
            settings.save({"theme": themes.default_id()})
        return {"ok": True, "themes": _themes_shown(), "theme": settings.load().get("theme")}

    def _design(self, fn):
        try:
            return fn()
        except plugins.PluginError as e:
            return {"error": str(e)}

    @_safe
    def design_catalog(self, force=False):
        return self._design(lambda: design_catalog.listing(APP_VERSION, bool(force)))

    @_safe
    def design_preview(self, theme_id):
        return self._design(lambda: design_catalog.preview(str(theme_id), APP_VERSION))

    @_safe
    def design_install(self, theme_id, replace=False):
        def run():
            res = design_catalog.install(str(theme_id), APP_VERSION, bool(replace))
            if res.get("error"):
                return {"error": self._theme_error(res)}
            if res.get("id"):
                debuglog.log("themes", "Design aus dem Katalog installiert", id=res["id"])
            return {**res, "themes": _themes_shown()}
        return self._design(run)

    @_safe
    def guide(self, name, lang="en"):
        """Anleitung als HTML (gebaut mit packaging/build_guides.py aus docs/). Deutsch und Englisch,
        andere Sprachen bekommen Englisch. Nur feste Namen - kein Pfad von aussen."""
        if name not in ("designs", "plugins"):
            return {"error": tr("Anleitung nicht gefunden.")}
        lang = "de" if lang == "de" else "en"
        try:
            with open(os.path.join(HERE, "ui", "guides", f"{name}.{lang}.html"), encoding="utf-8") as f:
                return {"html": f.read()}
        except OSError:
            return {"error": tr("Anleitung nicht gefunden.")}

    @_safe
    def open_themes_folder(self):
        plat.open_folder(themes.user_folder())
        return {"ok": True}

    @_safe
    def set_language(self, lang):
        return self.save_settings({"language": lang})

    @_safe
    def account(self):
        return self._epic.account()

    @_safe
    def open_login_page(self):
        webbrowser.open(LOGIN_URL)
        return {"ok": True}

    def _leave_account(self):
        """Vor einem Kontowechsel: None oder Fehlermeldung. Laufende Auftraege brauchen das jetzige Konto."""
        if self._downloads.active():
            return tr("Es laufen noch Downloads oder Installationen. Warte, bis sie fertig sind, oder halte sie an.")
        return None

    def _forget_web_login(self):
        """Eingebauten Browser abmelden - sonst kaufte man im Store noch mit dem vorigen Konto ein."""
        for panel in (self._store, self._account):
            if panel:
                _quiet(panel.hide)
        if self._window is not None:
            self._window.clear_cookies()
        self._web_stale = True

    @_safe
    def accounts(self):
        return self._epic.accounts()

    @_safe
    def switch_account(self, account_id):
        problem = self._leave_account()
        if problem:
            return {"error": problem}
        problem = self._epic.switch_account(str(account_id))
        debuglog.log("account", "Konto gewechselt", problem=problem)
        if problem == "OFFLINE":
            return {"error": tr("Epic ist gerade nicht erreichbar. Du bleibst beim bisherigen Konto.")}
        if problem:
            return {"expired": True}
        self._forget_web_login()
        return {"ok": True}

    @_safe
    def forget_account(self, account_id):
        self._epic.forget_account(str(account_id))
        return self._epic.accounts()

    @_safe
    def start_login(self, another=False):
        """Epics Anmeldefenster im Launcher - wie bei Heroic, ohne Code kopieren.

        Nach dem Login leitet Epic auf /id/api/redirect weiter; die Seite enthaelt
        den einmaligen authorizationCode. Den lesen wir dort aus, melden an und
        schliessen das Fenster. Das Passwort geht nur an Epic.
        """
        if self._login_window is not None:
            return {"ok": True}
        if another:  # weiteres Konto: ohne Abmelden im Browser meldete Epic gleich wieder dasselbe an
            problem = self._leave_account()
            if problem:
                return {"error": problem}
            self._forget_web_login()
        win = webview.create_window(tr("Mit Epic anmelden"), self._epic.core.egs.get_auth_url(),
                                    width=520, height=780, background_color="#15110E")
        self._login_window = win

        def on_loaded():
            try:
                url = win.get_current_url() or ""
            except Exception:
                return
            # Pfad UND Server pruefen: die Anmeldeseite traegt die Weiterleitung als Parameter in ihrer
            # Adresse, und eine fremde Seite mit gleichem Pfad duerfte keinen Code unterschieben
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme != "https" or parsed.hostname != "www.epicgames.com" \
                    or not parsed.path.startswith("/id/api/redirect"):
                return
            text = _page_text(win)  # prueft die Herkunft genau der gelesenen Daten
            if not text:
                return  # nicht Epics Abschlussseite - Fenster bleibt offen
            problem = self._leave_account() if self._epic.account_id() else None
            try:
                result = {"ok": False, "error": problem} if problem else self._epic.login_with_text(text)
            except Exception as e:  # noqa: BLE001 - z. B. Linux ohne Schluesselbund
                debuglog.log("account", "Anmeldung fehlgeschlagen", error=type(e).__name__)
                result = {"ok": False, "error": str(e)}
            self._web_stale = not result["ok"] and self._web_stale  # angemeldet ist jetzt auch der Browser
            self._login_window = None
            win.destroy()
            self._window.evaluate_js(f"onEpicLogin({json.dumps(result)})")

        def on_closed():
            self._login_window = None

        win.events.loaded += on_loaded
        win.events.closed += on_closed
        return {"ok": True}

    @_safe
    def login(self, text):
        return self._epic.login_with_text(text)

    @_safe
    def logout(self):
        # auch im eingebauten Browser abmelden (Epic, Fab) - sonst meldet die naechste
        # Anmeldung ohne Rueckfrage wieder dasselbe Konto an
        if self._window is not None:
            self._window.clear_cookies()
        return self._epic.logout()

    @_safe
    def library(self, refresh=False):
        return self._epic.library(refresh)

    @_safe
    def check_updates(self, force=False):
        t = time.time()
        res = self._epic.check_updates(min_age=0 if force else 1800)
        if res:
            debuglog.log("library", "Abgleich", force=force, s=round(time.time() - t, 1),
                         updates=[i["appName"] for i in res["items"] if i.get("updateAvailable")], neu=res.get("newItems"))
        return res

    @_safe
    def update_preview_progress(self):
        return dict(preview_progress)

    @_safe
    def update_preview(self, app_name):
        t = time.time()
        res = update_preview(self._epic, app_name)
        debuglog.log("preview", app_name, s=round(time.time() - t, 1),
                     **{k: res.get(k) for k in ("oldVersion", "newVersion", "upToDate", "acknowledged", "changed", "added",
                                                "removed", "downloadMb", "error") if k in res})
        return res

    # --- Komponenten (Optionen) ------------------------------------------------
    @_safe
    def components(self, app_name, refresh=False):
        result = components.analyse(self._epic, app_name, refresh)
        if "error" not in result:
            self._components[app_name] = (time.time(), result)
        return result

    @_safe
    def components_summary(self, app_name, selected):
        cached = self._components.get(app_name)
        if not cached:
            return {"error": tr("Bitte Optionen neu öffnen.")}
        return components.summarize(cached[1], selected)

    @_safe
    def modify_components(self, app_name, selected):
        busy = self._shared_folder(app_name) or self._egl_busy(app_name)
        if busy:
            return busy
        # Grundlage ist genau die Analyse, deren Zahlen der Nutzer gesehen hat (max. 30 Min. alt)
        cached = self._components.get(app_name)
        if not cached or time.time() - cached[0] > 1800:
            return {"error": tr("Bitte Optionen neu öffnen.")}
        analysis = cached[1]
        plan = components.summarize(analysis, selected)
        if not plan["added"] and not plan["removed"]:
            return {"error": tr("Keine Änderung ausgewählt.")}
        if plan["download"] > analysis["freeSpace"] + plan["freed"]:
            return {"error": tr("Nicht genug Speicherplatz.")}
        item = self._epic.find(app_name)
        del self._components[app_name]
        return self._downloads.add("modify", app_name, item["title"] if item else app_name,
                                   from_egl=analysis["source"] == "egl", components={
                                       "selected": plan["selected"], "removed": plan["removed"],
                                       # nur bei neu gewaehlten Komponenten laden - ein reines Abwaehlen
                                       # soll nie nebenbei ein ausstehendes Update starten
                                       "adding": bool(plan["added"])})

    # --- Unreal-Projekte ---------------------------------------------------
    def _engines(self):
        """Installierte Engines und DevKits (fuer Zuordnung und Projektsuche)."""
        lib = self._epic.library()["items"]
        kinds = ("engine", "tool") if plat.WINDOWS else ("tool",)  # Linux: DevKits von Epic wie unter Windows
        found = [{"appName": i["appName"], "title": i["title"], "path": i["path"], "kind": i["kind"]}
                 for i in lib if i["kind"] in kinds and i["installed"] and i.get("path")]
        if not plat.WINDOWS:  # dazu die selbst eingerichteten Linux-Engines
            found = [{"appName": f"linux:{e['short']}", "title": e["title"], "path": e["path"], "kind": "engine"}
                     for e in linux_engines.engines()] + found
        return found

    def _protected(self):
        """Ordner, die beim Projekt-Loeschen nie betroffen sein duerfen: alles Installierte
        (Spiele, Engines, DevKits) und die Asset-Zwischenordner."""
        lib = self._epic.library()["items"]
        paths = [i["path"] for i in lib if i.get("installed") and i.get("path")]
        return paths + list(epic_vault_dirs()) + [settings.get("vaultDir")]

    @_safe
    def projects(self, refresh=False):
        items = projects.cached()
        if refresh or not items:
            items = projects.scan(self._engines(), self._protected())
        for p in items:
            p["deleteBlockText"] = tr(p["deleteBlock"]) if p.get("deleteBlock") else None
        return {"items": items, "updated": time.time()}

    @staticmethod
    def _tr_result(res):
        if res.get("error"):
            res["error"] = tr(res["error"])
        if res.get("blocked"):
            res["blockedText"] = tr(res["blocked"])
        return res

    @_safe
    def delete_project_info(self, uproject):
        return self._tr_result(projects.delete_info(uproject, self._protected()))

    @_safe
    def delete_project(self, uproject, confirm_name):
        info = projects.find(uproject)
        if not info or confirm_name != info["name"]:
            return {"error": tr("Bestätigung passt nicht zum Projektnamen.")}
        return self._tr_result(projects.delete(uproject, self._protected()))

    @_safe
    def project_thumb(self, uproject):
        return {"url": projects.thumbnail(uproject)}

    @_safe
    def open_project(self, uproject):
        proj = projects.open_project(uproject)
        if not proj:
            return {"error": tr("Projekt nicht gefunden.")}
        # fuer "Zuletzt gestartet": die Engine bzw. das DevKit dahinter merken
        eng = next((e for e in self._engines() if proj.get("enginePath")
                    and os.path.normcase(e["path"]) == os.path.normcase(proj["enginePath"])), None)
        if eng:
            launch.record(eng["appName"], eng["title"], eng["kind"])
        return {"ok": True}

    @_safe
    def rename_project(self, uproject, name):
        if not projects.rename(uproject, name):
            return {"error": tr("Projekt nicht gefunden.")}
        return self.projects()

    @_safe
    def add_project(self):
        picked = _file_dialog(
            webview.OPEN_DIALOG, file_types=_file_types("Unreal-Projekt", "*.uproject"))
        if not picked:
            return {"cancelled": True}
        projects.add_project(picked[0])
        return self.projects(refresh=True)

    @_safe
    def add_project_folder(self):
        picked = _file_dialog(webview.FOLDER_DIALOG)
        if not picked:
            return {"cancelled": True}
        projects.add_folder(picked[0])
        return self.projects(refresh=True)

    @_safe
    def hide_project(self, uproject):
        projects.hide(uproject)
        return self.projects(refresh=True)

    # --- Fab-Assets in Projekte/Engines -----------------------------------
    @_safe
    def local_assets(self):
        return {"items": vault.local_assets(self._epic.core, self._epic.fab_cached()["items"])}

    @_safe
    def delete_local_asset(self, key):
        lib = self._epic.library()["items"]
        installed = [i["path"] for i in lib if i.get("installed") and i.get("path")]
        res = vault.delete_local(key, installed, self._downloads.paths_in_use())
        if res.get("error"):
            res["error"] = tr(res["error"])
        return res

    @_safe
    def fab_options(self, asset_id):
        item = self._epic.fab_item(asset_id)
        if not item:
            return {"error": tr("Asset nicht gefunden.")}
        if not projects.cached():
            projects.scan(self._engines(), self._protected())
        # Engines und DevKits mit ihrer UE-Version (Software ohne UE-Version scheidet aus)
        engines = [{**e, "ue": ue} for e in self._engines() if (ue := projects.engine_version(e["path"]))]
        return {"item": item, "action": tr(KINDS.get(item.get("kind"), "")), "engines": engines,
                "projects": projects.targets()}

    @_safe
    def choose_project(self):
        picked = _file_dialog(
            webview.OPEN_DIALOG, file_types=_file_types("Unreal-Projekt", "*.uproject"))
        if not picked:
            return {"cancelled": True}
        return projects.describe(picked[0], self._engines()) or read_project(picked[0])

    @_safe
    def choose_folder(self, start=None):
        picked = _file_dialog(webview.FOLDER_DIALOG, start if isinstance(start, str) else None)
        return {"path": picked[0]} if picked else {"cancelled": True}

    # --- Unreal Engine unter Linux (Download als ZIP von Epics Seite) -------------
    def _linux_engine(self, path):
        """Nur Engines, die der Launcher selbst kennt - nie ein beliebiger Pfad aus der Oberflaeche."""
        return next((e for e in linux_engines.engines() if e["path"] == path), None)

    # --- Proton-GE selbst laden (nur Linux) ----------------------------------------
    PROTON_GE_ERRORS = {
        "busy": "Proton-GE wird gerade schon geladen.",
        "installed": "Die neueste Proton-GE-Version ist schon installiert.",
        "space": "Nicht genug Speicherplatz.",
        "too large": "Die Datei ist ungewöhnlich groß – Download abgebrochen.",
        "checksum mismatch": "Die Datei stimmt nicht mit der Prüfsumme von GitHub überein – sie wurde verworfen.",
        "not a Proton package": "Das Paket enthält kein Proton – es wurde verworfen.",
    }

    def _proton_ge_error(self, err):
        key = self.PROTON_GE_ERRORS.get(err)
        return tr(key) if key else tr("Proton-GE konnte nicht geladen werden: {msg}", msg=err)

    @_safe
    def proton_ge_info(self):
        if plat.WINDOWS:
            return {"installed": [], "latest": None}
        res = proton_ge.info()
        if res["job"].get("error"):
            res["job"]["errorText"] = self._proton_ge_error(res["job"]["error"])
        return res

    @_safe
    def proton_ge_install(self):
        if plat.WINDOWS:
            return {"error": tr("Nur unter Linux.")}
        res = proton_ge.start()
        return {"error": self._proton_ge_error(res["error"])} if res.get("error") else res

    @_safe
    def proton_ge_cancel(self):
        return proton_ge.cancel()

    @_safe
    def linux_engines_list(self):
        if plat.WINDOWS:
            return {"engines": []}
        latest = linux_engines.latest_known(self._epic.library()["items"])
        return {"engines": linux_engines.engines(), "latest": latest, "import": linux_engines.import_status(),
                "target": linux_engines.target_parent(), "targetSet": bool(settings.get("engineDir"))}

    @_safe
    def linux_engine_choose_dir(self):
        """Ordner, in den Engines aus dem Launcher-Download kommen (nur Linux)."""
        picked = _file_dialog(webview.FOLDER_DIALOG, linux_engines.target_parent())
        if not picked:
            return {"cancelled": True}
        if not os.access(picked[0], os.W_OK):
            return {"error": tr("In diesen Ordner darf der Launcher nicht schreiben.")}
        saved = settings.save({"engineDir": picked[0]})
        return saved if "error" in saved else {"ok": True, "target": linux_engines.target_parent()}

    @_safe
    def linux_engine_page(self):
        """Epics Linux-Seite im Store-Bereich - mit der Anmeldung des Launchers.
        Ueber einen einmaligen, kurzlebigen Austauschcode meldet Epic die Webseite selbst an,
        das Passwort muss nicht noch einmal eingegeben werden. Klappt das nicht: Seite ohne Anmeldung."""
        page = "https://www.unrealengine.com/linux"
        # Epic-Konto per Code anmelden, dann ueber Unreals eigene Anmeldung (laeuft danach ohne
        # Rueckfrage durch) zurueck auf die Linux-Seite. Der Code steht nur in dieser Adresse fuer das
        # eigene Browser-Element - nie im Protokoll.
        then = "https://www.unrealengine.com/login?" + urllib.parse.urlencode({"state": page})
        return {"url": self._epic.web_login_url(then) or page}

    @_safe
    def linux_engine_uninstall(self, path):
        e = self._linux_engine(path)
        if not e:
            return {"error": tr("Engine nicht gefunden.")}
        if cleanup.editor_running():
            return {"error": tr("Bitte zuerst den Unreal Editor schließen.")}
        res = linux_engines.uninstall(e["path"])
        if "error" in res:
            return {"error": tr({"busy": "Es wird gerade eine Engine geladen oder eingerichtet.",
                                 "unsafe": "Dieser Ordner wird aus Sicherheitsgründen nicht gelöscht: {path}"}
                                .get(res["error"], res["error"]), path=e["path"])}
        return res

    @_safe
    def linux_engine_move(self, path):
        """Engine verschieben: Zielordner waehlen, dann im Hintergrund (Fortschritt unter Downloads)."""
        e = self._linux_engine(path)
        if not e:
            return {"error": tr("Engine nicht gefunden.")}
        if cleanup.editor_running():
            return {"error": tr("Bitte zuerst den Unreal Editor schließen.")}
        picked = _file_dialog(webview.FOLDER_DIALOG, os.path.dirname(e["path"]))
        if not picked:
            return {"cancelled": True}
        res = linux_engines.move(e["path"], picked[0])
        if "error" in res:
            errors = {"busy": "Es wird gerade eine Engine geladen oder eingerichtet.",
                      "noparent": "Der Zielordner existiert nicht.",
                      "notwritable": "In diesen Ordner darf der Launcher nicht schreiben.",
                      "same": "Die Engine liegt schon in diesem Ordner.",
                      "inside": "Eine Engine lässt sich nicht in ihren eigenen Ordner verschieben.",
                      "exists": "Im Zielordner gibt es schon einen Ordner mit diesem Namen: {dest}",
                      "space": "Zu wenig Speicherplatz – es werden etwa {need} GB gebraucht.",
                      "unsafe": "Dieser Ordner wird aus Sicherheitsgründen nicht verschoben: {path}"}
            return {"error": tr(errors.get(res["error"], res["error"]), dest=res.get("dest", ""),
                                need=res.get("needGb", ""), path=e["path"])}
        return res

    @_safe
    def linux_engine_add(self):
        picked = _file_dialog(webview.FOLDER_DIALOG)
        if not picked:
            return {"cancelled": True}
        res = linux_engines.add(picked[0])
        if "error" in res:
            return {"error": tr("In diesem Ordner liegt keine Unreal Engine für Linux (Engine/Binaries/Linux/UnrealEditor fehlt).")}
        return res

    @_safe
    def linux_engine_forget(self, path):
        e = self._linux_engine(path)
        return linux_engines.forget(e["path"]) if e else {"error": tr("Engine nicht gefunden.")}

    @_safe
    def linux_engine_start(self, path):
        e = self._linux_engine(path)
        if not e or not linux_engines.start(e["path"]):
            return {"error": tr("Engine nicht gefunden.")}
        launch.record(f"linux:{e['short']}", e["title"], "engine")
        return {"ok": True}

    @_safe
    def linux_engine_desktop(self, path, on):
        e = self._linux_engine(path)
        if not e:
            return {"error": tr("Engine nicht gefunden.")}
        return linux_engines.add_desktop(e["path"]) if on else linux_engines.remove_desktop(e["short"])

    @_safe
    def linux_engine_import(self):
        """ZIP von Epic waehlen, dann den Ordner, in dem die Engine landen soll."""
        zipf = _file_dialog(webview.OPEN_DIALOG, os.path.join(os.path.expanduser("~"), "Downloads"),
                            file_types=_file_types("ZIP-Archiv", "*.zip"))
        if not zipf:
            return {"cancelled": True}
        parent = _file_dialog(webview.FOLDER_DIALOG, linux_engines.target_parent())
        if not parent:
            return {"cancelled": True}
        res = linux_engines.import_start(zipf[0], parent[0])
        errors = {"busy": "Es wird schon eine Engine eingerichtet.", "nozip": "Bitte eine ZIP-Datei wählen.",
                  "noparent": "Der Zielordner existiert nicht.", "badzip": "Die ZIP-Datei ist beschädigt oder unvollständig.",
                  "notengine": "Diese ZIP-Datei enthält keine Unreal Engine für Linux.",
                  "exists": "Im Zielordner gibt es schon einen Ordner mit diesem Namen: {dest}",
                  "space": "Zu wenig Speicherplatz – es werden etwa {need} GB gebraucht."}
        if "error" in res:
            return {"error": tr(errors[res["error"]], dest=res.get("dest", ""), need=res.get("needGb", ""))}
        return res

    @_safe
    def linux_engine_import_status(self):
        return linux_engines.import_status()

    @_safe
    def linux_engine_import_cancel(self):
        return linux_engines.import_cancel()

    @_safe
    def fab_plan(self, asset_id, artifact_id, target):
        p = fab_plan(self._epic, asset_id, artifact_id, target)
        if "error" not in p:
            p["compat"] = self._fab_compat(p["kind"], asset_id, artifact_id, target)
        return p

    def _fab_compat(self, kind, asset_id, artifact_id, target):
        """Versionspruefung im Backend - die Oberflaeche kann sie nicht umgehen."""
        if kind == "COMPLETE_PROJECT":
            return {"state": "ok"}  # das Projekt entsteht neu, die Version waehlt der Nutzer
        ue = projects.engine_version(target)
        if kind == "ASSET_PACK":
            found = glob.glob(os.path.join(glob.escape(target), "*.uproject"))
            info = projects.describe(found[0], self._engines()) if found else None
            ue = info.get("ueVersion") if info else None
        return compatibility(self._epic.fab_item(asset_id), artifact_id, ue)

    @_safe
    def fab_install(self, asset_id, artifact_id, target, overwrite=False, override=False):
        p = fab_plan(self._epic, asset_id, artifact_id, target)
        if "error" in p:
            return p
        if self._fab_compat(p["kind"], asset_id, artifact_id, target)["state"] != "ok" and not override:
            return {"error": tr("Die Asset-Version passt nicht zur Engine des Ziels.")}
        if p.get("linux") == "none":  # Pruefung im Backend - die Oberflaeche kann sie nicht umgehen
            return {"error": tr("Dieses Asset enthält nur Windows-Dateien und lässt sich unter Linux nicht verwenden.")}
        return self._downloads.add("fab", artifact_id, p["title"], label=p["actionKey"], fab={
            "kind": p["kind"], "target": target, "projectName": p["projectName"], "overwrite": bool(overwrite),
            "source": p["source"], "sourcePath": p["sourcePath"], "version": p["version"], "viaFab": p.get("viaFab"),
            "keep": settings.get("keepAssets")})

    @_safe
    def fab(self, refresh=False):
        # welche Versionen schon in Epics Vault-Cache liegen -> auch ohne Download installierbar
        return {**self._epic.fab(refresh), "epicCached": sorted(epic_cached())}

    @_safe
    def open_store(self, which):
        url = STORES.get(which)
        if url:
            lang = STORE_LANG.get(settings.get("language") or "en", STORE_LANG["en"])
            webview.create_window(tr("Store - {name}", name=which.capitalize()),
                                  url.format(**lang), width=1280, height=860)
        return {"ok": bool(url)}

    # --- Store rechts im Hauptfenster -----------------------------------------
    @_safe
    def store_home(self, which):
        url = STORES.get(which)
        lang = STORE_LANG.get(settings.get("language") or "en", STORE_LANG["en"])
        return {"url": url.format(**lang) if url else None}

    @_safe
    def account_url(self):
        """Epics Kontoseite in der Launcher-Sprache."""
        lang = STORE_LANG.get(settings.get("language") or "en", STORE_LANG["en"])["fab"]
        return {"url": f"https://www.epicgames.com/account/personal?lang={lang}"}

    def _panel(self, which):
        """Store und Konto haben je ein eigenes Browser-Element, damit sich ihre Verlaeufe nicht mischen."""
        return self._account if which == "account" else self._store

    @_safe
    def store_show(self, url, rect, which="store"):
        panel = self._panel(which)
        if panel and url and self._web_stale:  # nach einem Kontowechsel: Browser mit dem neuen Konto anmelden
            url = self._epic.web_login_url(url) or url
            self._web_stale = False
        return panel.show(url, rect) if panel else {"error": "no window"}

    @_safe
    def store_resize(self, rect, which="store"):
        panel = self._panel(which)
        return panel.resize(rect) if panel else {"ok": False}

    @_safe
    def store_hide(self, which="store"):
        panel = self._panel(which)
        return panel.hide() if panel else {"ok": False}

    @_safe
    def store_go(self, action, which="store"):
        panel = self._panel(which)
        return panel.go(action) if panel else {"ok": False}

    @_safe
    def store_current(self, which="store"):
        panel = self._panel(which)
        return panel.current() if panel else {"url": None}

    # --- Launcher-Updates (GitHub-Releases) ------------------------------------
    @_safe
    def self_update(self, force=False):
        res = selfupdate.check(APP_VERSION, force)
        # nur die installierte exe kann sich selbst ersetzen - aus dem Quellcode (Start.bat) nur Hinweis
        res["canInstall"] = bool(selfupdate.can_install() and res["setup"])
        return res

    @_safe
    def debug_event(self, kind, text):
        """Fehler aus der Oberflaeche: ins Fehlerprotokoll (hoechstens 30 je Start) und mit debug.flag ins Debug-Protokoll."""
        debuglog.log("ui", str(kind)[:40], text=str(text)[:2000])
        self._ui_errors = getattr(self, "_ui_errors", 0) + 1
        if self._ui_errors <= 30:
            errlog.error(f"ERROR in the interface ({str(kind)[:40]})", str(text)[:2000])
        return {"ok": True}

    def self_update_progress(self):
        return dict(selfupdate.progress)

    @_safe
    def install_self_update(self):
        info = selfupdate.check(APP_VERSION)
        debuglog.log("selfupdate", "Update angefordert", current=APP_VERSION, latest=info.get("latest"))
        if not (selfupdate.can_install() and info["setup"]):
            return {"error": tr("Kein Update zum Installieren.")}
        try:
            path = selfupdate.download(info)
        except (ValueError, requests.RequestException) as e:
            debuglog.exception("selfupdate", "Download fehlgeschlagen")
            return {"error": tr(str(e)) if isinstance(e, ValueError) else tr("Update konnte nicht geladen werden.")}
        selfupdate.progress["phase"] = "install"
        debuglog.log("selfupdate", "Setup gestartet, Launcher wird beendet", path=path)
        selfupdate.install(path)
        # Launcher schliessen, damit das Setup die Dateien ersetzen kann (Downloads werden pausiert)
        self._close_confirmed = True
        threading.Thread(target=self._window.destroy, daemon=True).start()
        return {"ok": True}

    @_safe
    def open_partner(self, app_name):
        """Spiel im Launcher des Herstellers oeffnen (Ubisoft Connect, EA app) - dort wird es installiert oder gestartet."""
        item = self._epic.find(app_name)
        info = item and self._epic.partner_of(item)
        if not info:
            return {"error": tr("Eintrag nicht in der Bibliothek gefunden.")}
        problem = partner.open_game(app_name, info)
        debuglog.log("partner", "An anderen Launcher uebergeben", app=app_name, store=info["store"], problem=problem)
        if not problem and partner.install_dir(info):
            launch.record(app_name, item["title"], "game")
        return self._partner_answer(info, problem)

    @_safe
    def uninstall_partner(self, app_name):
        """Anderen Launcher zum Deinstallieren oeffnen - entfernt wird das Spiel dort, nie von uns."""
        item = self._epic.find(app_name)
        info = item and self._epic.partner_of(item)
        if not info:
            return {"error": tr("Eintrag nicht in der Bibliothek gefunden.")}
        problem = partner.uninstall(info)
        debuglog.log("partner", "Zum Deinstallieren uebergeben", app=app_name, store=info["store"], problem=problem)
        return self._partner_answer(info, problem)

    @staticmethod
    def _partner_answer(info, problem):
        store = info["store"]
        if problem == "MISSING":
            return {"missing": True, "store": store, "url": partner.STORES[info["id"]]["url"]}
        if problem == "UNKNOWN":
            return {"error": tr("Dieses Spiel läuft über {store}. Bitte öffne es dort.", store=store)}
        if problem:
            return {"error": tr("{store} konnte nicht geöffnet werden. Bitte versuche es gleich noch einmal.", store=store)}
        return {"ok": True, "store": store}

    @_safe
    def open_epic_launcher(self):
        """Den Epic Launcher oeffnen (bzw. nach vorne holen) - fuer Updates, die nur dort sicher sind."""
        if not plat.WINDOWS:
            return {"error": tr("Der Epic Launcher ist auf diesem PC nicht installiert.")}
        try:
            os.startfile("com.epicgames.launcher://")
        except OSError:
            return {"error": tr("Der Epic Launcher ist auf diesem PC nicht installiert.")}
        return {"ok": True}

    @_safe
    def open_url(self, url):
        if url and url.startswith("https://"):
            webbrowser.open(url)
        return {"ok": True}

    # --- Downloads -----------------------------------------------------------
    @_safe
    def choose_install_dir(self):
        picked = _file_dialog(webview.FOLDER_DIALOG, settings.get("installDir"))
        if not picked:
            return {"cancelled": True}
        return settings.save({"installDir": picked[0]})

    @_safe
    def install(self, app_name, base_dir=None, remember=False, tags=None):
        """base_dir: Ordner nur fuer diese Installation (sonst der Standard aus den Einstellungen);
        remember: diesen Ordner ausserdem als neuen Standard speichern."""
        item = self._epic.find(app_name)
        if not item:
            return {"error": tr("Eintrag nicht in der Bibliothek gefunden.")}
        other = self._epic.partner_of(item)
        if other:
            return {"partner": other["store"]}
        if item["kind"] == "dlc":  # landet im Ordner des Spiels
            parent = self._epic.installed().get(item["parent"])
            if not parent:
                return {"error": tr("Bitte zuerst das Spiel installieren.")}
            busy = self._egl_busy(item["parent"])
            if busy:
                return busy
            return self._downloads.add("install", app_name, item["title"], parent_from_egl=parent["source"] == "egl",
                                       parent=item["parent"])
        if base_dir:
            if remember:  # prueft den Ordner gleich mit (lokal, vorhanden)
                saved = settings.save({"installDir": base_dir})
                if "error" in saved:
                    return saved
            elif not settings.local_dir(base_dir):
                return {"error": tr("Ordner existiert nicht oder ist ein Netzwerkpfad.")}
            base = os.path.abspath(base_dir)
        else:
            base = settings.get("installDir")
        if not base:
            return {"needsInstallDir": True}
        if tags is not None:  # gewaehlte Komponenten aus dem Installieren-Fenster
            tags = [str(t) for t in tags if t and isinstance(t, str)]
        tags = components.with_needed(self._epic, app_name, tags)
        return self._downloads.add("install", app_name, item["title"], base_path=base, tags=tags)

    @_safe
    def install_options(self, app_name):
        """Optionale Komponenten vor der Installation (Groessen fuer die Auswahl im Fenster)."""
        return components.available(self._epic, app_name)

    @_safe
    def disk_free(self, path):
        """Freier Platz auf dem Laufwerk eines Ordners (fuer das Installieren-Fenster)."""
        if not settings.local_dir(path):
            return {"freeGb": None}
        return {"freeGb": round(shutil.disk_usage(path).free / 1024 ** 3)}

    def _all_projects(self):
        """Eigene Projekte plus die Projekte in Engines und DevKits (z. B. Projects/ShooterGame)."""
        projs = list(self.projects()["items"])
        for e in self._engines():
            projs += [{**p, "displayName": f"{e['title']} · {p['name']}"} for p in cleanup.kit_projects(e["path"])]
        return projs

    @_safe
    def crash_reports(self):
        return crashes.scan(self._all_projects())

    def _private_names(self):
        """Namen, die nicht an eine KI gehen: Benutzerkonto, Rechnername, Epic-Anzeigename."""
        names = [os.environ.get(k) for k in ("USERNAME", "USER", "LOGNAME", "COMPUTERNAME")]
        names += [socket.gethostname(), os.path.basename(os.path.expanduser("~"))]
        try:
            names.append(self._epic.account().get("name"))
        except Exception:
            pass
        # Allerweltsnamen verraten nichts - sie zu ersetzen wuerde nur den Text entstellen ("userdata")
        return [n for n in names if n and n.lower() not in ("user", "root", "admin", "localhost", "linux")]

    @_safe
    def ai_prompt(self, text):
        return {"text": crashes.scrub(str(text or ""), self._private_names())}

    @_safe
    def ask_ai(self, provider, text):
        """Oeffnet den gewaehlten KI-Dienst im Browser mit der Frage - nur feste Adressen, Text erneut bereinigt."""
        url = crashes.ai_url(provider, crashes.scrub(str(text or ""), self._private_names()))
        if not url:
            return {"error": tr("Unbekannter Anbieter.")}
        webbrowser.open(url)
        return {"ok": True}

    # --- Speicher aufraeumen ---------------------------------------------------
    @_safe
    def cleanup_scan(self):
        projs = self._all_projects()
        installed = self._epic.installed()
        installs = {app: v["path"] for app, v in installed.items()}

        def load(app):
            try:
                return _installed_manifest(self._epic, app, installed[app])
            except Exception:  # ohne Dateiliste wird das Projekt nicht angeboten
                errlog.error("ERROR in load")
                return None
        kits = [{"dir": e["path"], "name": e["title"], "displayName": e["title"]} for e in self._engines()]
        return cleanup.scan(projs, installs, load, kits)

    def cleanup_progress(self):
        return dict(cleanup.progress)

    @_safe
    def cleanup_run(self, ids):
        res = cleanup.clean(list(ids or []))
        return {"error": tr("Bitte zuerst den Unreal Editor schließen.")} if res.get("blocked") else res

    @_safe
    def adopt_options(self):
        return {"heroic": self._epic.heroic_installed()}

    # --- Installation verschieben ----------------------------------------------
    def _install_size(self, app_name, local):
        """Groesse laut Legendary bzw. Epic Launcher (ohne den Ordner zu durchsuchen) - der groessere
        Wert, weil Legendary nach einer Uebernahme manchmal nur einen Teil kennt. Die genaue Groesse
        ermittelt das Verschieben selbst und prueft den Platz am Ziel dann noch einmal."""
        sizes = []
        try:
            with open(os.path.join(self._epic.core.lgd.path, "installed.json"), encoding="utf-8") as f:
                sizes.append(int((json.load(f).get(app_name) or {}).get("install_size") or 0))
        except (OSError, ValueError, TypeError):
            pass
        from backend.egl_sync import find_item
        try:
            with open(find_item(app_name) or "", encoding="utf-8") as f:
                sizes.append(int(json.load(f).get("InstallSize") or 0))
        except (OSError, ValueError, TypeError):
            pass
        return max(sizes + [self._move_sizes.get(app_name, 0)], default=0)

    def _move_target(self, app_name, target_dir):
        """-> (lokal, Quelle, Ziel) oder {"error": ...}. Ziel = gewaehlter Ordner + Name des Installationsordners,
        also z. B. D:\\Devkit -> D:\\Work\\Devkit oder E:\\Work\\Devkit."""
        local = self._epic.installed().get(app_name)
        if not local:
            return {"error": tr("Nicht installiert.")}
        src = os.path.abspath(local["path"])
        if not target_dir or not settings.local_dir(target_dir):
            return {"error": tr("Ordner existiert nicht oder ist ein Netzwerkpfad.")}
        dst = os.path.join(os.path.abspath(target_dir), os.path.basename(src.rstrip("\\/")))
        n = os.path.normcase
        if n(dst) == n(src):
            return {"error": tr("Die Installation liegt bereits dort.")}
        if os.path.splitdrive(src)[0].lower() == os.path.splitdrive(dst)[0].lower() \
                and os.path.commonpath([n(src), n(dst)]) == n(src):
            return {"error": tr("Das Ziel darf nicht innerhalb der Installation liegen.")}
        if os.path.exists(dst):
            return {"error": tr("Am Ziel gibt es schon einen Ordner „{name}“.", name=os.path.basename(dst))}
        return local, src, dst

    @_safe
    def move_info(self, app_name, target_dir=None):
        local = self._epic.installed().get(app_name)
        if not local:
            return {"error": tr("Nicht installiert.")}
        info = {"path": local["path"], "size": self._install_size(app_name, local)}
        if target_dir:
            res = self._move_target(app_name, target_dir)
            if isinstance(res, dict):
                info["problem"] = res["error"]
            else:
                _, src, dst = res
                same = plat.same_volume(src, dst)
                info.update(target=dst, sameDrive=same, free=shutil.disk_usage(target_dir).free)
        return info

    @_safe
    def move_size(self, app_name):
        """Echte Groesse des Installationsordners (bei DevKits mit 1,6 Mio. Dateien rund eine Minute)."""
        local = self._epic.installed().get(app_name)
        if not local:
            return {"error": tr("Nicht installiert.")}
        total, stack = 0, [plat.long_path(local["path"])]
        while stack:
            try:
                entries = list(os.scandir(stack.pop()))
            except OSError:
                continue
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
        self._move_sizes[app_name] = total
        return {"size": total}

    @_safe
    def move_install(self, app_name, target_dir):
        busy = self._shared_folder(app_name) or self._egl_busy(app_name)
        if busy:
            return busy
        res = self._move_target(app_name, target_dir)
        if isinstance(res, dict):
            return res
        local, src, dst = res
        if not plat.same_volume(src, dst) \
                and shutil.disk_usage(target_dir).free < self._install_size(app_name, local):
            return {"error": tr("Nicht genug Speicherplatz.")}
        item = self._epic.find(app_name)
        return self._downloads.add("move", app_name, item["title"] if item else app_name,
                                   from_egl=local["source"] == "egl", move={"from": src, "to": dst})

    @_safe
    def adopt_install(self, app_name, path):
        """Vorhandenen Ordner (z. B. aus Heroic oder einem anderen PC) als Installation uebernehmen."""
        item = self._epic.find(app_name)
        if not item or item["kind"] not in ("engine", "tool", "game"):
            return {"error": tr("Eintrag nicht in der Bibliothek gefunden.")}
        installed = self._epic.installed()
        if app_name in installed:
            return {"error": tr("Diese Installation ist schon im Launcher.")}
        other = self._epic.partner_of(item)
        if other:
            return {"error": tr("Dieses Spiel läuft über {store}. Bitte öffne es dort.", store=other["store"])}
        path = os.path.expanduser(path.strip()) if isinstance(path, str) else ""  # auch von Hand eingetippt (~/..., Leerzeichen)
        folder = os.path.abspath(path or "")
        if not path or path.startswith(("\\\\", "//")) or not os.path.isdir(folder):
            return {"error": tr("Ordner existiert nicht oder ist ein Netzwerkpfad.")}
        if os.path.dirname(folder) == folder:
            return {"error": tr("Bitte den Hauptordner der Installation wählen, nicht das ganze Laufwerk.")}
        key = os.path.normcase(folder)
        users = [app for app, local in installed.items() if os.path.normcase(os.path.abspath(local["path"])) == key]
        if users:  # Plugins teilen sich den Ordner der Engine - den lesbaren Namen nennen
            names = [i["title"] for i in map(self._epic.find, users) if i]
            return {"error": tr("Dieser Ordner gehört schon zu {title}.", title=names[0] if names else users[0])}
        problem = _adopt_mismatch(item, folder)
        if problem:
            return {"error": problem}
        return self._downloads.add("adopt", app_name, item["title"], base_path=folder)

    def _egl_busy(self, app_name):
        """Fuehrt auch der Epic Launcher diese Installation, und laeuft er gerade? Dann erst nach dem
        Schliessen arbeiten - sonst gleicht er mit seinem alten Stand ab (Vorfall 14.11.2026)."""
        local = self._epic.installed().get(app_name)
        if not local or not (local["source"] == "egl" or local.get("inEgl")):
            return None
        from backend.egl_sync import egl_running
        if not egl_running():
            return None
        item = self._epic.find(app_name)
        return {"eglRunning": True, "title": item["title"] if item else app_name}

    def _shared_folder(self, app_name):
        """Liegt ein zweites Programm im selben Ordner (UEFN liegt in dem von Fortnite)? Dann gehoeren Dateien
        beiden: einzeln aktualisieren, verschieben oder loeschen wuerde das andere beschaedigen. Plugins im
        Engine-Ordner und DLCs zaehlen nicht - sie gehoeren dazu."""
        installed = self._epic.installed()
        mine = installed.get(app_name)
        if not mine:
            return None
        key = os.path.normcase(os.path.abspath(mine["path"]))
        for app, local in installed.items():
            if app == app_name or os.path.normcase(os.path.abspath(local["path"])) != key:
                continue
            item = self._epic.find(app)
            if item and item["kind"] in ("engine", "tool", "game"):
                return {"error": tr("Im selben Ordner liegt auch {title}. Damit beides heil bleibt, geht das nur über den Epic Launcher.",
                                    title=item["title"])}
        return None

    @_safe
    def update(self, app_name):
        return self._shared_folder(app_name) or self._egl_busy(app_name) or self._queue_existing("update", app_name)

    @_safe
    def install_fab_plugin(self, engine_app):
        """Fab-Plugin (Fab-Fenster im Editor) einer installierten Engine installieren oder aktualisieren."""
        item = next((i for i in self._epic.library()["items"] if i["appName"] == engine_app and i["kind"] == "engine"), None)
        info = (item or {}).get("fabPlugin")
        if not info:
            return {"error": tr("Für diese Engine gibt es bei Epic kein Fab-Plugin.")}
        if info["state"] == "ok":
            return {"error": tr("Das Fab-Plugin ist bereits aktuell.")}
        title = f"{tr('Fab-Plugin')} (UE {engine_app[3:]})"
        busy = self._egl_busy(info["app"])
        if busy:
            return {**busy, "title": title}
        return self._downloads.add("engineplugin", info["app"], title, base_path=item["path"])

    @_safe
    def repair(self, app_name):
        return self._shared_folder(app_name) or self._egl_busy(app_name) or self._queue_existing("repair", app_name)

    @_safe
    def uninstall(self, app_name):
        busy = self._shared_folder(app_name) or self._egl_busy(app_name)
        if busy:
            return busy
        # erst die DLCs des Spiels sauber austragen (sie liegen in seinem Ordner)
        installed = self._epic.installed()
        for d in self._dlcs_of(app_name):
            if d["appName"] in installed and installed[d["appName"]]["source"] == "legendary":
                self._downloads.add("uninstall", d["appName"], d["title"])
        return self._queue_existing("uninstall", app_name)

    def _dlcs_of(self, app_name):
        data = self._epic.library()
        return [i for i in data["items"] if i["kind"] == "dlc" and i.get("parent") == app_name]

    def _queue_existing(self, action, app_name):
        local = self._epic.installed().get(app_name)
        if not local:
            return {"error": tr("Nicht installiert.")}
        item = self._epic.find(app_name)
        title = item["title"] if item else app_name
        return self._downloads.add(action, app_name, title, from_egl=local["source"] == "egl")

    @_safe
    def downloads_list(self):
        jobs = self._downloads.list()
        engine = None if plat.WINDOWS else linux_engines.as_job()
        return {"jobs": jobs + [engine] if engine else jobs}

    @_safe
    def window_state(self):
        return {"ok": True, "max": winframe.is_maximized(self._window)}

    @_safe
    def window_cmd(self, what):
        winframe.command(self._window, str(what))
        return {"ok": True}

    @_safe
    def close_app(self):
        """Schliessen bestaetigt (Rueckfrage laufende Downloads)."""
        self._close_confirmed = True
        threading.Thread(target=self._window.destroy, daemon=True).start()
        return {"ok": True}

    @_safe
    def download_log(self, job_id):
        if job_id == linux_engines.JOB_ID:
            return {"lines": []}
        return self._downloads.log(job_id)

    @_safe
    def download_activity(self, job_id):
        if job_id == linux_engines.JOB_ID:
            return {"samples": []}
        return self._downloads.activity(job_id)

    @_safe
    def remove_leftover(self, job_id):
        return self._downloads.remove_leftover(job_id)

    @_safe
    def download_repair_files(self, job_id):
        return self._downloads.repair_files(job_id)

    @_safe
    def cancel_download(self, job_id):
        if job_id == linux_engines.JOB_ID:
            return linux_engines.import_cancel()
        return self._downloads.cancel(job_id)

    @_safe
    def pause_download(self, job_id):
        if job_id == linux_engines.JOB_ID:
            return linux_engines.download_pause()
        return self._downloads.pause(job_id)

    @_safe
    def resume_download(self, job_id):
        if job_id == linux_engines.JOB_ID:
            return linux_engines.download_resume()
        return self._downloads.resume(job_id)

    @_safe
    def clear_downloads(self):
        if not plat.WINDOWS:
            linux_engines.clear_finished()
        return self._downloads.clear_finished()

    @_safe
    def launch_app(self, app_name):
        item = next((i for i in self._epic.library()["items"] if i["appName"] == app_name), None)
        if not item or not item["installed"]:
            return {"error": tr("Nicht installiert.")}
        if item.get("partner"):
            return self.open_partner(app_name)
        if item["kind"] == "game":
            problem = launch.start_game(app_name, item["title"], item.get("source"))
            if problem == "NO_RUNNER":
                return {"error": tr("Spiele laufen unter Linux über Proton oder Wine. Bitte zuerst in den Einstellungen unter „Spiele starten mit“ eine Version wählen."),
                        "noRunner": True}
            return {"error": tr("Spiel konnte nicht gestartet werden: {msg}", msg=problem)} if problem else {"ok": True}
        problem = launch.start(app_name, item["title"], item["kind"], item["path"])
        if problem == "NO_RUNNER":
            return {"error": tr("DevKits laufen unter Linux über Proton oder Wine. Bitte zuerst in den Einstellungen unter „DevKits starten mit“ eine Version wählen."),
                    "noRunner": True}
        if problem:
            return {"error": tr("Startprogramm nicht gefunden.")}
        return {"ok": True}

    # --- Startseite -----------------------------------------------------------
    def _last_used(self, lib):
        """Zuletzt gestartet [(appName, Zeitpunkt)], Neuestes zuerst: ueber den Launcher gestartet ODER ein Projekt
        damit geoeffnet (der Editor merkt sich geoeffnete Projekte - so zaehlen auch Starts ausserhalb)."""
        games = settings.get("showGames")
        shown = {i["appName"]: i for i in lib if i["installed"] and (i["kind"] != "game" or games)}
        last = {}
        for h in launch.history():
            if h["appName"] in shown:
                last[h["appName"]] = max(last.get(h["appName"], 0), h["time"])
        use = projects.engine_use(self._engines())
        for i in shown.values():
            ts = use.get(os.path.normcase(os.path.abspath(i["path"]))) if i["kind"] in ("engine", "tool") else None
            if ts:
                last[i["appName"]] = max(last.get(i["appName"], 0), ts)
        return sorted(last.items(), key=lambda x: -x[1])

    def _tray_entries(self):
        """Menue im Infobereich: zuletzt Gestartetes und die Bereiche des Launchers."""
        pages = [("games", "Spiele"), ("unreal", "Unreal Engine"), ("projects", "UE-Projekte"), ("fab", "Fab-Bibliothek"),
                 ("store", "Store"), ("downloads", "Downloads"), ("settings", "Einstellungen")]
        pages = [(k, tr(title)) for k, title in pages if k != "games" or settings.get("showGames")]
        if not os.path.isfile(os.path.join(DATA_DIR, "library.json")):  # noch nicht angemeldet: hier nichts laden
            return {"recent": [], "pages": pages}
        lib = self._epic.library()["items"]
        titles = {i["appName"]: i["title"] for i in lib}
        return {"recent": [(a, titles[a]) for a, _ in self._last_used(lib)[:5]], "pages": pages}

    @_safe
    def home(self):
        lib = self._epic.library()["items"]
        by_app = {i["appName"]: i for i in lib}
        startable = [i for i in lib if i["installed"] and i["kind"] in ("engine", "tool")]

        projs = projects.cached() or projects.scan(self._engines(), self._protected())
        recent = [{"appName": a, "title": by_app[a]["title"], "kind": by_app[a]["kind"], "time": t,
                   "image": by_app[a].get("image"), "installed": by_app[a]["installed"], "path": by_app[a]["path"]}
                  for a, t in self._last_used(lib)[:3]]

        # zuletzt benutzt: geoeffnet oder neu angelegt - was spaeter war
        newest = sorted(projs, key=lambda p: -max(p.get("lastOpened") or 0, p.get("created") or 0))[:3]

        updates = [{"appName": i["appName"], "title": i["title"], "kind": i["kind"], "image": i.get("image"),
                    "version": i.get("version"), "latest": i.get("latest"), "sharedWith": i.get("sharedWith")}
                   for i in lib if i["installed"] and i.get("updateAvailable")
                   and (i["kind"] not in ("game", "dlc") or settings.get("showGames"))]
        try:
            fab = self._epic.fab_cached()  # nie laden: die Startseite soll sofort da sein
            titles = {v["artifactId"]: it["title"] for it in fab["items"] for v in it["versions"]}
            assets = asset_updates(self._epic.core, titles)
            counts = {"fab": len(fab["items"])}
        except Exception:  # Fab nicht erreichbar -> Startseite trotzdem zeigen
            assets, counts = [], {"fab": None}
        counts.update(engines=sum(1 for i in startable if i["kind"] == "engine"),
                      tools=sum(1 for i in startable if i["kind"] == "tool"), projects=len(projs))
        return {"recent": recent, "projects": newest, "updates": updates, "assetUpdates": assets,
                "counts": counts, "libraryUpdated": (lambda d: d.get("checked") or d.get("updated"))(self._epic.library())}

    @_safe
    def home_storage(self):
        """Laufwerke, auf denen Installiertes liegt, und Platz der Fab-Downloads."""
        lib = self._epic.library()["items"]
        paths = [i["path"] for i in lib if i.get("installed") and i.get("path")] + list(epic_vault_dirs())             + [settings.get("installDir")]
        if plat.WINDOWS:
            roots = {os.path.splitdrive(p)[0].upper() + os.sep for p in paths if p and os.path.splitdrive(p)[0]}
        else:  # Linux: keine Laufwerksbuchstaben - die Datentraeger (Einhaengepunkte), dazu der Fab-Zwischenordner
            roots = {plat.volume_root(p) for p in paths + [settings.get("vaultDir")] if p}
        drives = []
        for root in sorted(roots):
            try:
                use = shutil.disk_usage(root)
            except OSError:  # Laufwerk gerade nicht da
                continue
            drives.append({"drive": root.rstrip(os.sep) or root, "totalGb": round(use.total / 1024 ** 3), "freeGb": round(use.free / 1024 ** 3),
                           "usedPct": round(100 * (use.total - use.free) / use.total) if use.total else 0})
        return {"drives": drives, "vaultMb": round(vault.used_space() / 1048576)}

    @_safe
    def free_assets(self, refresh=False):
        return freefab.current([i.get("url") for i in self._epic.fab_cached()["items"]], refresh)

    @_safe
    def open_folder(self, path):
        # nur lokale, vollstaendige Ordnerpfade, keine Netzwerkpfade (\\server\...) - und immer nur der
        # Explorer: ein Ordner wird angezeigt, nie etwas ausgefuehrt
        path = os.path.normpath(str(path or ""))
        if os.path.isabs(path) and not path.startswith(("\\\\", "//")) and os.path.isdir(path):
            plat.open_folder(path)
        return {"ok": True}

    # --- Plugins (experimentell) ---------------------------------------------
    # Die Oberflaeche ist die einzige, die diese Funktionen ruft: Plugins selbst laufen in
    # einem abgeschotteten Rahmen ohne Zugriff hierauf. plugin_call bekommt die Plugin-ID
    # von der Oberflaeche - die weiss, aus welchem Rahmen eine Nachricht kam.
    @_safe
    def plugins_state(self):
        s = settings.load()
        if not bridge_guard.plugins_supported():
            # Linux: ohne den Bruecken-Schutz koennte ein Plugin-Rahmen die Launcher-Funktionen
            # direkt aufrufen (WebKit) - dann bleiben Plugins aus
            return {"enabled": False, "unsupported": True, "devMode": False, "items": []}
        if not s["pluginsEnabled"]:
            if plugin_server.origin():
                storepanel.FRAME_ORIGINS.discard(plugin_server.origin())
                plugin_server.stop()
                plugin_files.revoke_all()
            plugin_native.unload()
            return {"enabled": False, "devMode": s["pluginDevMode"], "items": []}
        origin = plugin_server.start()
        storepanel.FRAME_ORIGINS.add(origin)
        # Sperrliste im Hintergrund abgleichen (hoechstens alle 6 h); bei Aenderung Liste neu laden
        plugin_blocklist.refresh_async(
            on_change=lambda: self._window and self._window.evaluate_js("typeof loadPlugins === 'function' && loadPlugins()"))
        items = plugins.listing(s["pluginDevMode"], APP_VERSION)
        plugin_native.unload_inactive()
        return {"enabled": True, "devMode": s["pluginDevMode"], "origin": origin, "items": items}

    def _plugin_err(self, fn, *args):
        if not bridge_guard.plugins_supported() or not settings.get("pluginsEnabled"):
            return {"error": tr("Plugins sind ausgeschaltet.")}
        try:
            return fn(*args)
        except plugins.PluginError as e:
            return {"error": str(e)}

    @_safe
    def plugin_choose_package(self):
        def run():
            picked = _file_dialog(
                webview.OPEN_DIALOG, file_types=_file_types("Siccora Plugin", "*.scplugin"))
            if not picked:
                return {"cancelled": True}
            return _plugin_shown(plugins.inspect(picked[0], APP_VERSION))
        return self._plugin_err(run)

    @_safe
    def plugin_catalog(self, force=False):
        return self._plugin_err(lambda: plugin_catalog.listing(APP_VERSION, bool(force)))

    @_safe
    def plugin_catalog_prepare(self, pid):
        return self._plugin_err(lambda: _plugin_shown(plugin_catalog.prepare(str(pid), APP_VERSION)))

    @_safe
    def plugin_install(self, token):
        return self._plugin_err(lambda: {"installed": plugins.install(token, APP_VERSION)["id"]})

    @_safe
    def plugin_dev_add(self):
        def run():
            if not settings.get("pluginDevMode"):
                return {"error": tr("Der Entwicklermodus ist ausgeschaltet.")}
            picked = _file_dialog(webview.FOLDER_DIALOG)
            if not picked:
                return {"cancelled": True}
            return {"added": plugins.add_dev(picked[0], APP_VERSION)["id"]}
        return self._plugin_err(run)

    @_safe
    def plugin_pack_prepare(self):
        """Entwicklermodus: Plugin-Ordner waehlen und pruefen - Ergebnis mit Warnungen, noch nichts geschrieben."""
        def run():
            if not settings.get("pluginDevMode"):
                return {"error": tr("Der Entwicklermodus ist ausgeschaltet.")}
            picked = _file_dialog(webview.FOLDER_DIALOG)
            if not picked:
                return {"cancelled": True}
            return _plugin_shown(plugins.pack_prepare(picked[0], APP_VERSION))
        return self._plugin_err(run)

    @_safe
    def plugin_pack_write(self, token):
        def run():
            if not settings.get("pluginDevMode"):
                return {"error": tr("Der Entwicklermodus ist ausgeschaltet.")}
            return _plugin_shown(plugins.pack_write(token, APP_VERSION))
        return self._plugin_err(run)

    @_safe
    def plugin_remove(self, pid):
        plugin_files.revoke_all(str(pid))
        plugin_native.unload(str(pid))

        def run():
            plugins.remove(str(pid))  # kennt nur eingetragene Plugins - erst danach deren Daten loeschen
            plugin_native.purge(str(pid))
            return {"ok": True}
        return self._plugin_err(run)

    @_safe
    def plugin_area(self, pid, rect):
        """Bereich, in dem ein offizielles Plugin sein eigenes Fensterelement zeigen darf (None = verstecken)."""
        plugin_native.area(str(pid), rect)
        return {"ok": True}

    @_safe
    def plugin_enable(self, pid, on):
        if not on:
            plugin_files.revoke_all(str(pid))  # Ordner-Freigaben enden mit dem Ausschalten
        return self._plugin_err(lambda: plugins.set_enabled(str(pid), on) or {"ok": True})

    @_safe
    def plugin_secret_set(self, pid, name, value):
        return self._plugin_err(lambda: plugins.secret_set(str(pid), name, value) or {"ok": True})

    @_safe
    def plugin_call(self, pid, method, args):
        """Bruecke: eine Anfrage eines Plugins, gegen seine bestaetigten Rechte geprueft."""
        def run():
            entry = plugins.active_entry(str(pid))
            if not entry:
                raise plugins.PluginError(tr("Plugin ist nicht aktiv."))
            perms = entry["permissions"]
            a = list(args) if isinstance(args, list) else []
            if method == "fetch":
                if not perms["network"]:
                    raise plugins.PluginError(tr("Dieses Plugin hat kein Recht auf Netzwerkzugriff."))
                return {"result": plugin_server.bridge_fetch(str(pid), a[0] if a else None, a[1] if len(a) > 1 else {})}
            if method.startswith("storage."):
                if not perms["storage"]:
                    raise plugins.PluginError(tr("Dieses Plugin hat kein Recht auf eigenen Speicher."))
                op = method.split(".", 1)[1]
                return {"result": plugins.storage(str(pid), op, *a[:2])}
            if method == "secret.isSet":
                plugins.secret_spec(str(pid), a[0] if a else None)
                return {"result": bool(plugins.secret_value(str(pid), a[0]))}
            if method == "secret.clear":
                plugins.secret_spec(str(pid), a[0] if a else None)
                plugins.secret_clear(str(pid), a[0])
                return {"result": True}
            files = {"folder.list": plugin_files.list_files, "folder.read": plugin_files.read,
                     "folder.write": plugin_files.write, "image.info": plugin_files.image_info,
                     "image.thumb": plugin_files.image_thumb, "image.resize": plugin_files.image_resize,
                     "folder.release": plugin_files.release}
            if method in files:
                if not perms.get("folder"):
                    raise plugins.PluginError(tr("Dieses Plugin hat kein Recht auf Ordnerzugriff."))
                return {"result": files[method](str(pid), *a[:5])}
            if method == "native.call":
                # nur offizielle, signierte Plugins (prueft plugin_native vor jedem Laden erneut)
                return {"result": plugin_native.call(str(pid), a[0] if a else None, a[1] if len(a) > 1 else [],
                                                     lambda: webview.windows[0], lambda: settings.get("language") or "en")}
            raise plugins.PluginError(tr("Unbekannte Anfrage: {name}", name=str(method)[:40]))
        return self._plugin_err(run)

    @_safe
    def plugin_folder_pick(self, pid):
        """Ordner fuer ein Plugin freigeben - der Nutzer waehlt ihn selbst im Windows-Dialog.
        Die Rueckfrage davor stellt die Oberflaeche (pluginRequest)."""
        def run():
            if not (plugins.active_entry(str(pid)) or {}).get("permissions", {}).get("folder"):
                raise plugins.PluginError(tr("Dieses Plugin hat kein Recht auf Ordnerzugriff."))
            picked = _file_dialog(webview.FOLDER_DIALOG)
            if not picked:
                return {"cancelled": True}
            return plugin_files.grant(str(pid), picked[0])
        return self._plugin_err(run)

    @_safe
    def plugin_files_pick(self, pid, out_sub=None):
        """Einzelne Dateien fuer ein Plugin freigeben (Mehrfachauswahl im Windows-Dialog)."""
        def run():
            perm = (plugins.active_entry(str(pid)) or {}).get("permissions", {}).get("folder")
            if not perm:
                raise plugins.PluginError(tr("Dieses Plugin hat kein Recht auf Ordnerzugriff."))
            types = ";".join(f"*.{t}" for t in perm["types"])
            picked = _file_dialog(webview.OPEN_DIALOG, allow_multiple=True,
                                                           file_types=_file_types("Dateien", types))
            if not picked:
                return {"cancelled": True}
            return plugin_files.grant_files(str(pid), list(picked), out_sub)
        return self._plugin_err(run)


def _adopt_mismatch(item, folder):
    """Schnelle Vorpruefung beim Hinzufuegen, bevor ein Auftrag entsteht: Liegt dort ueberhaupt das Gewaehlte?
    Die genaue Pruefung gegen Epics Dateiliste macht danach der Auftrag (egl_bridge.adopt)."""
    if item["kind"] == "engine":
        found, wanted = projects.engine_version(folder), item["appName"][3:]  # UE_5.7 -> 5.7
        if not found:
            return tr("In diesem Ordner wurde keine Unreal Engine gefunden. Bitte den Hauptordner der Installation wählen.")
        if found != wanted:
            return tr("In diesem Ordner liegt Unreal Engine {found}, nicht {wanted}.", found=found, wanted=wanted)
        return None
    # Spiele und DevKits sind Windows-Programme: in den oberen Ebenen liegt eine .exe. Ebene fuer Ebene suchen,
    # Programmordner (z. B. ShooterGame/Binaries/Win64) zuerst - DevKits haben Hunderttausende Dateien in Content
    seen, queue = 0, collections.deque([(folder, 0)])
    while queue and seen < 50000:
        path, depth = queue.popleft()
        try:
            entries = list(os.scandir(path))
        except OSError:
            continue
        seen += len(entries)
        for e in entries:
            try:
                if e.is_file(follow_symlinks=False) and e.name.lower().endswith(".exe"):
                    return None
                if depth < 4 and e.is_dir(follow_symlinks=False):
                    (queue.appendleft if e.name.lower() in ("binaries", "bin", "win64", "x64") else queue.append)((e.path, depth + 1))
            except OSError:
                continue
    return tr("In diesem Ordner wurde kein Programm und kein Spiel erkannt. Bitte den Hauptordner der Installation wählen.")


def _quiet(fn, *args):
    """Hintergrundarbeit, deren Fehler nur ins Protokoll gehen."""
    try:
        fn(*args)
    except Exception:
        errlog.error(f"ERROR in background work \"{getattr(fn, '__name__', fn)}\"")
        debuglog.exception("background", f"{getattr(fn, '__name__', fn)} fehlgeschlagen")


_instance = {}  # Windows-Handles der laufenden Instanz (duerfen nicht freigegeben werden)


def _first_instance_posix(on_wake):
    """Linux: Sperrdatei (fcntl, faellt beim Beenden/Absturz von selbst weg) + lokaler Socket
    zum Wecken. Beides liegt im eigenen Datenordner, nur fuer diesen Benutzer lesbar."""
    import fcntl
    import socket
    os.makedirs(DATA_DIR, mode=0o700, exist_ok=True)
    sock_path = os.path.join(DATA_DIR, "instance.sock")
    lock = open(os.path.join(DATA_DIR, "instance.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        try:  # die laufende Instanz nach vorn holen
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(3)
                s.connect(sock_path)
                s.sendall(b"show")
        except OSError:
            pass
        return False
    _instance["lock"] = lock  # offen halten = Sperre halten
    try:
        os.remove(sock_path)  # Rest eines abgestuerzten Laufs
    except FileNotFoundError:
        pass
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(sock_path)
    os.chmod(sock_path, 0o600)
    server.listen(2)
    _instance["sock"] = server

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(2)
                try:
                    if conn.recv(16) == b"show":
                        on_wake()
                except OSError:
                    pass
    threading.Thread(target=serve, daemon=True).start()
    return True


def _first_instance(on_wake):
    """Nur ein Launcher je Benutzer und Datenordner. Laeuft schon einer (z. B. still im
    Infobereich nach dem Windows-Start), wird der nach vorn geholt und False geliefert."""
    if os.name != "nt":
        return _first_instance_posix(on_wake)
    import ctypes
    import hashlib
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = k32.CreateEventW.restype = k32.OpenEventW.restype = ctypes.c_void_p
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    k32.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_bool, ctypes.c_wchar_p]
    k32.OpenEventW.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_wchar_p]
    k32.SetEvent.argtypes = [ctypes.c_void_p]
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    tag = hashlib.sha1(os.path.normcase(os.path.abspath(DATA_DIR)).encode()).hexdigest()[:16]
    mutex = k32.CreateMutexW(None, False, f"Local\\SiccoraLauncher-{tag}")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        event = k32.OpenEventW(0x0002, False, f"Local\\SiccoraLauncher-{tag}-show")  # EVENT_MODIFY_STATE
        if event:
            k32.SetEvent(event)
        return False
    event = k32.CreateEventW(None, False, False, f"Local\\SiccoraLauncher-{tag}-show")
    _instance.update(mutex=mutex, event=event)

    def wait():
        while k32.WaitForSingleObject(event, 0xFFFFFFFF) == 0:
            on_wake()
    threading.Thread(target=wait, daemon=True).start()
    return True


def _bring_to_front(window):
    """Fenster zeigen, wiederherstellen und nach vorn holen (aus dem Infobereich oder minimiert)."""
    window.show()
    window.restore()
    if os.name != "nt":
        from gi.repository import GLib
        GLib.idle_add(lambda: window.native.present() and False)  # GTK: nach vorn holen
        return
    from System import Action
    form = window.native
    form.Invoke(Action(lambda: (form.Activate(), form.BringToFront())))


def _tray_texts():
    return {"open": tr("Siccora Launcher öffnen"), "quit": tr("Beenden")}


def main(selftest=None):
    started = time.time()
    errlog.setup(APP_VERSION)  # Fehler- und Absturzprotokoll, vor allem anderen
    debuglog.prune()
    debuglog.log("start", "Launcher startet", version=APP_VERSION, frozen=getattr(sys, "frozen", False),
                 args=sys.argv[1:], exe=sys.executable)
    holder = {}
    if not selftest and not _first_instance(lambda: holder.get("show") and holder["show"]()):
        errlog.already_running()
        return  # laeuft schon - wurde nach vorn geholt
    if not selftest:
        errlog.running()
    start_hidden = autostart.TRAY_ARG in sys.argv[1:]
    # Ohne GPU-Prozess spart die Anzeige ~125 MB (gemessen 242 -> 117 MB);
    # fuer eine Oberflaeche aus Karten und Listen reicht Software-Zeichnen.
    # --lang: Sprache, die die Fenster an Webseiten melden (sonst nur Windows-Anzeigesprache)
    lang = BROWSER_LANG.get(settings.get("language") or "", "en-US")
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", f"--disable-gpu --lang={lang}")
    if not plat.WINDOWS:
        # Vor dem ersten Fenster: nur die eigene Seite darf den Launcher aufrufen (siehe bridge_guard)
        bridge_guard.install()
        try:  # Symbol in Taskleiste und Startmenue (vor webview.screens - das startet GTK)
            from backend import desktop_entry
            desktop_entry.setup(os.path.join(HERE, "ui", "siccora-mark.png"))
        except Exception:
            errlog.error("ERROR in main")
    api = Api()
    # gross genug fuer 3 Boxen in voller Breite, aber nie groesser als der Bildschirm
    try:
        screen = webview.screens[0]
        start_w, start_h = min(1640, screen.width - 40), min(920, screen.height - 80)
    except (IndexError, AttributeError):
        start_w, start_h = 1320, 860
    window = webview.create_window("Siccora Launcher", os.path.join(HERE, "ui", "index.html"), js_api=api,
                                   width=start_w, height=start_h, min_size=(960, 600), background_color="#15110E",
                                   hidden=start_hidden)
    panel = StorePanel if os.name == "nt" else GtkStorePanel
    api._store = panel(window)
    api._account = panel(window)
    api._window = window
    holder["show"] = lambda: _bring_to_front(window)
    winframe.install(window)  # eigene Titelleiste statt der des Systems

    def ask_close():
        try:
            window.evaluate_js("void askClose()")  # Rueckfrage im Launcher-Design
        except Exception:  # Oberflaeche antwortet nicht -> Schliessen nie blockieren
            api.close_app()

    def quit_from_tray():
        if api._downloads.active():
            _bring_to_front(window)  # Rueckfrage zu laufenden Downloads im Fenster
            ask_close()
        else:
            api.close_app()

    def start_from_tray(app_name):
        title = next((i["title"] for i in api._epic.library()["items"] if i["appName"] == app_name), app_name)
        api._tray.notify(tr("{title} wird gestartet …", title=title))
        res = api.launch_app(app_name)
        if not res.get("ok"):  # Meldung im Fenster zeigen, das Symbol hat dafuer keinen Platz
            _bring_to_front(window)
            window.evaluate_js(f"void trayProblem({json.dumps(res)})")

    def page_from_tray(view):
        _bring_to_front(window)
        window.evaluate_js(f"void trayShow({json.dumps(view)})")

    def on_closing():
        # X bei "im Infobereich weiterlaufen": nur verstecken, Downloads laufen weiter
        if not api._close_confirmed and api._tray and settings.get("closeToTray"):
            threading.Thread(target=window.hide, daemon=True).start()
            if not holder.get("hinted"):
                holder["hinted"] = True
                api._tray.notify(tr("Der Launcher läuft im Infobereich weiter."))
            return False
        # laufende Downloads nicht still abwuergen
        if (api._downloads.active() or (not plat.WINDOWS and linux_engines.busy())) and not api._close_confirmed:
            threading.Thread(target=ask_close, daemon=True).start()  # hier nicht warten: das ist der Fenster-Thread
            return False
        debuglog.log("start", "Launcher wird beendet", laufzeit_min=round((time.time() - started) / 60, 1))
        _shutdown(api)
        if api._tray:
            api._tray.close()  # jetzt, solange die Nachrichtenschleifen noch laufen
        # Haengt das Abbauen des Fensters, bliebe ein unsichtbarer Prozess zurueck - der haelt die
        # Einzel-Instanz-Sperre, und der naechste Start taete scheinbar nichts. Spaetestens dann hart beenden.
        threading.Thread(target=_exit_after, args=(8,), daemon=True).start()
        return True

    def on_started():
        # erst jetzt: die Windows-Bausteine (.NET) laedt pywebview beim Start
        if os.name != "nt":
            try:
                from backend import tray_linux  # nur hier: braucht die GLib-Schleife von pywebview
                api._tray = tray_linux.create(os.path.join(HERE, "ui", "siccora-mark.png"), holder["show"], quit_from_tray,
                                              _tray_texts(), api._tray_entries, start_from_tray, page_from_tray)
                if api._tray:
                    threading.Thread(target=api._tray.preload, daemon=True).start()
            except Exception:
                errlog.error("ERROR in on_started")  # ohne Symbol weiter - das X beendet dann normal
            if start_hidden and not api._tray:
                holder["show"]()  # still gestartet, aber kein Infobereich: sonst gaebe es keinen Weg zum Fenster
            return _after_start_common()
        try:
            # Herunterfahren/Abmelden/Installer-Update: nie aufhalten (kein Verstecken, keine Rueckfrage) -
            # laufende Downloads werden pausiert und lassen sich spaeter fortsetzen
            from Microsoft.Win32 import SystemEvents
            SystemEvents.SessionEnding += lambda s, e: setattr(api, "_close_confirmed", True)
        except Exception:
            errlog.error("ERROR in on_started")
        try:
            api._tray = Tray(os.path.join(HERE, "ui", "siccora.ico"), holder["show"], quit_from_tray, _tray_texts(),
                             api._tray_entries, start_from_tray, page_from_tray)
            threading.Thread(target=api._tray.preload, daemon=True).start()
        except Exception:
            errlog.error("ERROR in on_started")  # ohne Symbol weiter - das X beendet dann normal
        _after_start_common()

    def _after_start_common():
        # einmal nach dem Start: wo gibt es ueberhaupt "Optionen"? (nur fuer neue/aktualisierte Versionen)
        threading.Thread(target=lambda: _quiet(components.refresh_options, api._epic), daemon=True).start()
        threading.Thread(target=lambda: _quiet(api._epic.fill_partners), daemon=True).start()
        # Meldungen an den Epic Launcher nachholen, die warten mussten, weil er offen war
        def egl_sync_loop():
            from backend import egl_sync
            _quiet(egl_sync.remember_all)  # Auswahl des Epic Launchers merken, bevor seine Protokolle verschwinden
            _quiet(egl_startup_check)  # falsche Eintraege beim Epic Launcher (aeltere Versionen) richtigstellen
            while True:
                if not api._downloads.active():
                    _quiet(egl_pending_flush)
                time.sleep(60)
        threading.Thread(target=egl_sync_loop, daemon=True).start()
        if selftest:
            _selftest(window, selftest)()

    window.events.closing += on_closing

    def on_first_load():
        window.events.loaded -= on_first_load
        debuglog.log("start", "Oberflaeche geladen", s=round(time.time() - started, 1))
        try:
            guard_main(window)
        except Exception:
            errlog.error("ERROR in on_first_load")  # Sperre fehlgeschlagen - im Protokoll sichtbar
    window.events.loaded += on_first_load
    # Kein privater Modus: Anmeldungen bei Fab/Epic im Store-Bereich bleiben erhalten.
    # Eigener Profilordner, getrennt von Edge; liegt in %LOCALAPPDATA%\SiccoraLauncher\webview.
    # Ohne privaten Modus nimmt pywebview sonst immer Port 42001 fuer die Oberflaeche -
    # eine zweite Instanz (oder ein Test) wuerde dann die Oberflaeche der ersten laden.
    # Popups im selben Fenster oeffnen: Epics Anmeldung ueber Steam & Co. nutzt ein Popup. Im
    # System-Browser landete der Anmeldecode sonst dort, und der Launcher bekam ihn nie.
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    try:
        webview.start(on_started, gui="edgechromium" if os.name == "nt" else "gtk", debug=bool(os.environ.get("SICCORA_DEBUG")),
                      icon=None if os.name == "nt" else os.path.join(HERE, "ui", "siccora-mark.png"),  # Fenster-Symbol unter X11
                      private_mode=False, storage_path=os.path.join(DATA_DIR, "webview"), http_port=free_port())
    except Exception:  # noqa: BLE001 - nur protokollieren, beendet wird trotzdem
        errlog.error("ERROR in main")
    finally:
        if api._tray:
            _quiet(api._tray.close)
    # Fenster zu: alles beenden, was zum Launcher gehoert, und den Prozess wirklich verlassen -
    # sonst koennen Hintergrund-Threads ihn am Leben halten (unsichtbar, mit Einzel-Instanz-Sperre).
    # Vom Launcher gestartete Spiele und Editoren laufen eigenstaendig weiter.
    _shutdown(api)
    _exit_after(0)


def _shutdown(api):
    """Alles anhalten, was zum Launcher gehoert (mehrfacher Aufruf ist harmlos)."""
    _quiet(api._downloads.shutdown)  # Downloads pausieren, Legendary-Prozesse samt Kindern beenden
    _quiet(plugin_native.shutdown)  # vom Plugin gestartete Programme (z. B. KI-Vergroesserung)
    if not plat.WINDOWS:
        _quiet(linux_engines.shutdown)  # laufender Engine-Download: abbrechen, halbe Datei weg
    errlog.closed()


def _exit_after(seconds):
    if seconds:
        time.sleep(seconds)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(0)


def _selftest(window, out_file):
    """Fuer Paket-Tests ohne Bildschirm: Oberflaeche laden lassen, Zustand notieren, beenden."""
    def run():
        time.sleep(12)
        state = window.evaluate_js("""JSON.stringify({
            title: document.querySelector('#view-title').textContent,
            meta: document.querySelector('#meta').textContent,
            loginShown: !document.querySelector('#login').hidden,
            nav: [...document.querySelectorAll('.nav')].filter(b => !b.hidden).map(b => b.dataset.view)})""")
        window.evaluate_js("show('projects')")
        time.sleep(4)
        proj = window.evaluate_js("""JSON.stringify({
            meta: document.querySelector('#meta').textContent,
            cards: document.querySelectorAll('.card.project').length,
            thumbs: document.querySelectorAll('.card.project img').length})""")
        result = {"version": APP_VERSION, "frozen": bool(getattr(sys, "frozen", False)),
                  "ui": json.loads(state), "projects": json.loads(proj)}
        try:  # Legendary entschluesselt Chunks/Manifeste mit AES-GCM - sind die Krypto-Teile im Paket?
            from Cryptodome.Cipher import AES
            ct, tag = AES.new(bytes(32), AES.MODE_GCM, nonce=bytes(12)).encrypt_and_digest(b"siccora")
            result["crypto"] = AES.new(bytes(32), AES.MODE_GCM, nonce=bytes(12)).decrypt_and_verify(ct, tag) == b"siccora"
        except Exception as e:  # noqa: BLE001
            result["crypto"] = f"error {e!r}"
        try:  # Siccora Core im Paket und lauffaehig? (nur Testversionen)
            result["core"] = "not included" if not rust_core.executable() else subprocess.run([rust_core.executable(), "--version"], capture_output=True, text=True, timeout=20,
                                            creationflags=plat.NO_WINDOW).stdout.strip()
        except Exception as e:  # noqa: BLE001
            result["core"] = f"error {e!r}"
        if os.name != "nt":  # Linux: kann WebKit verschluesselt laden (Epic-Login, Store)? -> GIO-TLS-Modul
            try:
                from gi.repository import Gio
                result["tls"] = bool(Gio.TlsBackend.get_default().supports_tls())
            except Exception as e:  # noqa: BLE001
                result["tls"] = f"error {e!r}"
            result["env"] = {k: os.environ.get(k) for k in ("GIO_MODULE_DIR", "GIO_EXTRA_MODULES", "GI_TYPELIB_PATH",
                                                            "LD_LIBRARY_PATH")}
        with open(out_file, "w", encoding="utf-8") as f:
            f.write(json.dumps(result))
        window.destroy()
    return run


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


if __name__ == "__main__":
    main()
