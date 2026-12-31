"""Fab / Epic Store rechts im Hauptfenster.

Fab und Epic verbieten das Einbetten per iframe. Stattdessen liegt ein
zweites WebView2-Element im selben Windows-Formular wie die Launcher-
Oberflaeche und deckt genau die Flaeche ab, die die Oberflaeche dafuer
freihaelt (Position kommt aus dem HTML, in CSS-Pixeln * devicePixelRatio).
Es nutzt dieselben Erstellungs-Eigenschaften wie das Hauptelement - also
dasselbe dauerhafte Profil: einmal bei Fab/Epic angemeldet, bleibt man es.

Alle WinForms-Zugriffe muessen im UI-Thread laufen -> _ui().
"""
import json
import os
import re
import threading
import time
import urllib.parse

from . import debuglog

_lock = threading.Lock()
# Zusaetzlich erlaubte Urspruenge NUR fuer eingebettete Rahmen (Plugins, eigener Plugin-Server).
# Das Hauptdokument selbst darf weiterhin nur die eigene Oberflaeche zeigen.
FRAME_ORIGINS = set()


def guard_main(window):
    """Das Hauptfenster darf nur die eigene Oberflaeche zeigen. pywebview gibt JEDER Seite im
    Fenster Zugriff auf die Launcher-Funktionen - eine fremde Seite (Link, hineingezogene Datei)
    koennte sonst z. B. Programme starten oder Projekte loeschen. Einmal nach dem ersten Laden aufrufen."""
    if os.name != "nt":
        return _guard_gtk(window)
    from System import Action
    from Microsoft.Web.WebView2.WinForms import WebView2

    form = window.native
    parts = urllib.parse.urlsplit(window.get_current_url() or "")
    home = f"{parts.scheme}://{parts.netloc}/"
    if parts.scheme != "http" or parts.hostname != "127.0.0.1":
        return  # unbekannter Start - lieber nichts sperren als die Oberflaeche

    def starting(sender, args):
        if not str(args.Uri).startswith(home):
            args.Cancel = True

    def frame_starting(sender, args):
        # Eingebettete Rahmen: nur der Plugin-Server - auch nicht die eigene Oberflaeche
        # (ein Plugin koennte sonst seinen Rahmen auf die Launcher-Seite umlenken)
        uri = str(args.Uri)
        if not any(uri.startswith(o + "/") for o in list(FRAME_ORIGINS)):
            args.Cancel = True

    def attach():
        main = next(c for c in form.Controls if isinstance(c, WebView2))
        main.CoreWebView2.NavigationStarting += starting
        main.CoreWebView2.FrameNavigationStarting += frame_starting
    form.Invoke(Action(attach))


def _guard_gtk(window):
    """Wie guard_main, fuer Linux (pywebview mit GTK/WebKit): jede Navigation, die nicht zur
    eigenen Oberflaeche fuehrt, wird abgelehnt - auch neue Fenster und Rahmen."""
    from gi.repository import GLib, WebKit2

    parts = urllib.parse.urlsplit(window.get_current_url() or "")
    home = f"{parts.scheme}://{parts.netloc}/"
    if parts.scheme != "http" or parts.hostname != "127.0.0.1":
        return

    def decide(_view, decision, kind):
        if kind in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION, WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            uri = decision.get_navigation_action().get_request().get_uri() or ""
            # Plugin-Rahmen (eigener Plugin-Server) duerfen laden. WebKit sagt hier nicht, ob es
            # der Hauptrahmen ist; das Hauptfenster dorthin lenken koennte ohnehin nur die eigene
            # Oberflaeche (Plugin-Rahmen haben kein allow-top-navigation), und Seiten dort
            # erreichen den Launcher nicht (bridge_guard).
            frame_ok = kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION and                 any(uri.startswith(o + "/") for o in list(FRAME_ORIGINS))
            if not uri.startswith(home) and not frame_ok:
                decision.ignore()
                return True
        return False

    done = threading.Event()

    def find_view(widget):
        if isinstance(widget, WebKit2.WebView):
            return widget
        children = widget.get_children() if hasattr(widget, "get_children") else []
        for child in children:
            found = find_view(child)
            if found:
                return found
        return None

    def attach():
        find_view(window.native).connect("decide-policy", decide)
        done.set()
        return False
    GLib.idle_add(attach)
    done.wait(5)


class StorePanel:
    def __init__(self, window):
        self._window = window
        self._view = None
        self._ready = threading.Event()

    # --- UI-Thread ---------------------------------------------------------
    def _form(self):
        return self._window.native  # pywebview: das WinForms-Formular des Fensters

    def _ui(self, fn):
        from System import Action
        form = self._form()
        result = {}

        def run():
            result["value"] = fn()
        if form.InvokeRequired:
            form.Invoke(Action(run))
        else:
            run()
        return result.get("value")

    def _later(self, fn):
        """Im Fenster-Thread ausfuehren, ohne darauf zu warten. CoreWebView2 nur dort anfassen:
        aus anderen Threads blockiert der Zugriff und der ganze Launcher friert ein."""
        from System import Action
        self._form().BeginInvoke(Action(fn))

    def _ensure(self):
        if self._view is not None:
            return self._view
        from Microsoft.Web.WebView2.WinForms import WebView2
        from System.Drawing import Color

        form = self._form()
        main = next(c for c in form.Controls if isinstance(c, WebView2))
        view = WebView2()
        view.CreationProperties = main.CreationProperties  # gleiches Profil = gleiche Anmeldung
        view.DefaultBackgroundColor = Color.FromArgb(255, 0x15, 0x11, 0x0E)
        view.Visible = False

        def ready(sender, args):
            if args.IsSuccess:
                view.CoreWebView2.Settings.AreDevToolsEnabled = False
                # Links, die ein neues Fenster wollen, im selben Bereich oeffnen - nur https,
                # keine lokalen Dateien oder Programm-Links (z. B. file:, ms-settings:)
                def new_window(s, e):
                    e.Handled = True
                    if str(e.Uri).startswith("https://"):
                        view.CoreWebView2.Navigate(e.Uri)
                view.CoreWebView2.NewWindowRequested += new_window
            self._ready.set()
        view.CoreWebView2InitializationCompleted += ready
        form.Controls.Add(view)
        view.BringToFront()
        view.EnsureCoreWebView2Async(None)
        self._view = view
        return view

    # --- oeffentlich (aus beliebigen Threads) --------------------------------
    def show(self, url, rect):
        """rect = {x, y, w, h} in Geraetepixeln, relativ zum Fensterinhalt."""
        with _lock:
            def run():
                view = self._ensure()
                self._place(view, rect)
                view.Visible = True
                view.BringToFront()
            self._ui(run)
        self._ready.wait(15)
        if url:
            self.navigate(url)
        return {"ok": True}

    def _place(self, view, rect):
        from System.Drawing import Point, Size
        view.Location = Point(int(rect["x"]), int(rect["y"]))
        view.Size = Size(max(int(rect["w"]), 1), max(int(rect["h"]), 1))

    def resize(self, rect):
        if self._view is not None:
            self._ui(lambda: self._place(self._view, rect))
        return {"ok": True}

    def hide(self):
        if self._view is not None:
            self._ui(lambda: setattr(self._view, "Visible", False))
        return {"ok": True}

    def navigate(self, url):
        if self._view is None or not url.startswith("https://"):
            return {"ok": False}
        self._ui(lambda: self._view.CoreWebView2.Navigate(url))
        return {"ok": True}

    def go(self, action):
        if self._view is None:
            return {"ok": False}
        script = {"back": "history.back()", "forward": "history.forward()", "reload": "location.reload()"}.get(action)
        if script:
            self._later(lambda: self._view.CoreWebView2 and self._view.CoreWebView2.ExecuteScriptAsync(script))
        return {"ok": True}

    def current(self):
        if self._view is None:
            return {"url": None}

        def run():
            v = self._view
            if v.CoreWebView2 is None:
                return {"url": None}
            return {"url": v.CoreWebView2.Source, "title": v.CoreWebView2.DocumentTitle, "visible": bool(v.Visible),
                    "bounds": [v.Left, v.Top, v.Width, v.Height]}
        return self._ui(run)


def _notify(text):
    # Nicht im GTK-Hauptthread auf die Oberflaeche warten (evaluate_js) - das Fenster froere ein
    def send():
        try:
            import webview
            webview.windows[0].evaluate_js(f"onLinuxEngineDownload({json.dumps(text)})")
        except Exception:  # noqa: BLE001 - Hinweis ist nicht kritisch
            pass
    threading.Thread(target=send, daemon=True).start()


def _epic_page(view):
    """Ist im Store-Bereich gerade Epics/Unreals Seite zu sehen? Zaehlt die zuletzt wirklich angezeigte Seite
    (load-changed COMMITTED) - view.get_uri() springt schon beim Anfordern auf die Download-Adresse um."""
    shown = getattr(view, "_siccora_shown", "") or ""  # noch keine Seite angezeigt = nicht Epic
    return _epic_host(urllib.parse.urlsplit(shown).hostname or "")


def _filename_from(resp, fallback):
    """Dateiname aus Content-Disposition, sonst aus dem Pfad der (End-)Adresse, sonst fallback - nur der Name."""
    cd = resp.headers.get("Content-Disposition", "")
    m = re.search(r"filename\*\s*=\s*[^']*''([^;]+)", cd) or re.search(r'filename\s*=\s*"?([^";]+)"?', cd)
    name = urllib.parse.unquote(m.group(1).strip()) if m else ""
    if not name:
        name = urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(resp.url).path))
    if not name.lower().endswith(".zip") and fallback:
        name = fallback
    return os.path.basename(name.replace("\\", "/"))


def _engine_fetch(view, uri, webkit_name, webkit_size):
    """Linux: Epics Engine-ZIP laedt der Launcher selbst (requests) statt ueber WebKits Download.
    WebKits Download-Signale verhalten sich je nach Version anders (2.54 auf CachyOS/Arch: keine
    Nachfrage nach dem Ziel, Datei landete in ~/Downloads oder gar nicht) - so ist es ueberall gleich.
    Angenommen wird nur Linux_Unreal_Engine_<Version>.zip (prueft linux_engines.download_begin).
    Anmelde-Cookies aus dem Store-Bereich gehen nur an Epics eigene Hosts, nie an Weiterleitungsziele."""
    from gi.repository import GLib
    ua = view.get_settings().get_user_agent() or "Mozilla/5.0"
    try:
        manager = view.get_website_data_manager().get_cookie_manager()
    except Exception:  # noqa: BLE001 - aeltere WebKit-Versionen
        manager = view.get_context().get_cookie_manager()

    def start(cookie_header):
        threading.Thread(target=_engine_fetch_run, args=(uri, ua, cookie_header, webkit_name, webkit_size),
                         daemon=True).start()

    def got_cookies(mgr, result, *_):
        try:
            cookies = mgr.get_cookies_finish(result) or []
            header = "; ".join(f"{c.get_name()}={c.get_value()}" for c in cookies)
        except Exception as e:  # noqa: BLE001 - ohne Cookies versuchen (Epics Link ist meist signiert)
            debuglog.log("linux", "Engine-Download: Cookies nicht lesbar", fehler=str(e))
            header = ""
        start(header)

    try:
        manager.get_cookies(uri, None, got_cookies, None)
    except Exception as e:  # noqa: BLE001
        debuglog.log("linux", "Engine-Download: Cookies nicht abrufbar", fehler=str(e))
        GLib.idle_add(lambda: start("") and False)


def _epic_host(host):
    return host in ("unrealengine.com", "epicgames.com") or host.endswith((".unrealengine.com", ".epicgames.com"))


# Woher die Engine-ZIP kommen darf: Epics eigene Server und Epics Download-Speicher bei Amazon S3
ENGINE_HOSTS = ("ucs-blob-store.s3-accelerate.amazonaws.com", "ucs-blob-store.s3.amazonaws.com")


def _engine_host(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return url.startswith("https://") and (_epic_host(host) or host in ENGINE_HOSTS)


def _host_for_log(url):
    # Debug-Protokoll schwaerzt Server - der Host (ohne Pfad/Signatur) ist hier aber genau die gesuchte Angabe
    return (urllib.parse.urlsplit(url).hostname or "").replace(".", "[.]")


def _engine_fetch_run(uri, ua, cookie_header, webkit_name, webkit_size):
    import requests
    from . import linux_engines
    state = {"cancel": False}
    url, resp = uri, None
    try:
        for _ in range(6):  # Weiterleitungen selbst folgen: nur https, Cookies nur fuer Epics Hosts
            host = urllib.parse.urlsplit(url).hostname or ""
            headers = {"User-Agent": ua}
            if cookie_header and _epic_host(host):
                headers["Cookie"] = cookie_header
            resp = requests.get(url, headers=headers, stream=True, timeout=30, allow_redirects=False)
            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("Location"):
                url = urllib.parse.urljoin(url, resp.headers["Location"])
                resp.close()
                resp = None
                if not _engine_host(url):
                    debuglog.log("linux", "Engine-Download: Weiterleitung abgelehnt", host=_host_for_log(url))
                    raise ValueError("Weiterleitung zu fremdem Server")
                continue
            break
        if resp is None:
            raise ValueError("zu viele Weiterleitungen")
        resp.raise_for_status()
    except (requests.RequestException, ValueError) as e:
        debuglog.log("linux", "Engine-Download: Anfrage fehlgeschlagen", fehler=str(e)[:200])
        if resp is not None:
            resp.close()
        _notify("failed")
        return
    name = _filename_from(resp, webkit_name)
    size = int(resp.headers.get("Content-Length") or 0) or webkit_size or 0
    debuglog.log("linux", "Engine-Download", host=_host_for_log(resp.url), name=name, size=size,
                 cookies=bool(cookie_header))
    found, error = linux_engines.download_begin(name, size, lambda: state.update(cancel=True))
    if error:
        resp.close()
        _notify(error)
        return
    zip_path, parent = found
    part = zip_path + ".part"
    _notify("started")
    got, err, retries = 0, None, 0
    # Bricht die Verbindung ab (bei ~25 GB nicht selten) oder wird pausiert, geht es an derselben Stelle
    # weiter (HTTP Range) - Epics signierter Link gilt allerdings nur begrenzt (lange Pausen -> Fehler)
    headers = {"User-Agent": ua}
    if cookie_header and _epic_host(urllib.parse.urlsplit(url).hostname or ""):
        headers["Cookie"] = cookie_header

    def reopen():
        r = requests.get(url, headers=dict(headers, Range=f"bytes={got}-"), stream=True, timeout=30,
                         allow_redirects=False)
        if r.status_code != 206 or not r.headers.get("Content-Range", "").startswith(f"bytes {got}-"):
            r.close()
            raise ValueError(f"Server setzt nicht fort (HTTP {r.status_code})")
        return r

    try:
        with open(part, "wb") as f:
            while True:
                paused = False
                try:
                    if resp is None:
                        resp = reopen()
                    with resp:
                        for chunk in resp.iter_content(1024 * 1024):
                            if state["cancel"]:
                                err = "canceled"
                                break
                            if linux_engines.download_paused():
                                paused = True
                                break
                            f.write(chunk)
                            got += len(chunk)
                            retries = 0
                            linux_engines.download_progress(got, size or None)
                            # nicht auf die Groessenangabe des Servers verlassen: Obergrenze + freier Platz
                            if not linux_engines.download_ok(got, parent):
                                linux_engines.download_abort("space")
                                err = "space"
                                break
                    resp = None
                    if err or (not paused and (not size or got >= size)):
                        break
                    if paused:  # Verbindung ist zu; warten bis Fortsetzen oder Abbrechen
                        debuglog.log("linux", "Engine-Download pausiert", bei=got)
                        while linux_engines.download_paused() and not state["cancel"]:
                            time.sleep(0.5)
                        if state["cancel"]:
                            err = "canceled"
                            break
                        debuglog.log("linux", "Engine-Download fortgesetzt", bei=got)
                        continue
                    raise requests.ConnectionError("Verbindung vorzeitig beendet")
                except requests.RequestException as e:
                    if resp is not None:
                        resp.close()
                    resp = None
                    retries += 1
                    if retries > 8 or not size or state["cancel"]:
                        raise
                    debuglog.log("linux", "Engine-Download unterbrochen, setze fort", bei=got, versuch=retries,
                                 fehler=str(e)[:120])
                    time.sleep(min(30, 2 ** retries))
        if not err and size and got != size:
            err = f"unvollstaendig ({got} von {size} Bytes)"
    except (requests.RequestException, OSError, ValueError) as e:
        err = str(e)[:200]
    debuglog.log("linux", "Engine-Download fertig", ok=not err, fehler=err, bytes=got)
    if err:
        linux_engines.download_finished(part, parent, False, None if err == "canceled" else err)
        return
    try:
        os.replace(part, zip_path)
    except OSError as e:
        linux_engines.download_finished(part, parent, False, str(e))
        return
    linux_engines.download_finished(zip_path, parent, True)


def _engine_download(_ctx, download, suggested=None, size=0):
    """Linux: Downloads aus dem Store-Bereich. Angenommen wird NUR Epics Linux-Engine
    (Linux_Unreal_Engine_<Version>.zip) - sie wird danach automatisch eingerichtet. Alles andere
    wird abgebrochen (der Store-Bereich ist kein allgemeiner Browser).
    suggested/size: vom Launcher selbst gestartet (Name aus Epics Antwort) - dann wird das Ziel sofort
    festgelegt. WebKit 2.54 (CachyOS/Arch) fragt mit dem mitgelieferten PyGObject nicht mehr ueber
    "decide-destination" nach und speichert sonst ungefragt nach ~/Downloads.
    Wird je Download nur einmal angehaengt - aeltere WebKit-Versionen melden ihn zusaetzlich ueber
    das Kontext-Signal, neuere (z. B. CachyOS/Arch) nur noch ueber unseren direkten Aufruf."""
    debuglog.log("linux", "Download gemeldet", ueber="Kontext" if _ctx is not None else "direkt",
                 schon=bool(getattr(download, "_siccora", False)))
    if getattr(download, "_siccora", False):
        if suggested:  # Kontext-Signal war schneller - Ziel trotzdem gleich festlegen
            download._siccora_decide(download, suggested, size)
        return
    download._siccora = True
    from gi.repository import GLib
    from . import linux_engines
    state = {}

    def notify(text):
        # Nicht im GTK-Hauptthread auf die Oberflaeche warten (evaluate_js) - das Fenster froere ein
        def send():
            try:
                import webview
                webview.windows[0].evaluate_js(f"onLinuxEngineDownload({json.dumps(text)})")
            except Exception:  # noqa: BLE001 - Hinweis ist nicht kritisch
                pass
        threading.Thread(target=send, daemon=True).start()

    def decide(d, suggested, known_size=0):
        if state.get("decided"):  # schon selbst festgelegt; aeltere WebKit fragen zusaetzlich nach
            return True
        state["decided"] = True
        debuglog.log("linux", "Download angefragt", name=os.path.basename(suggested or ""),
                     store=bool(d.get_web_view()) and d.get_web_view().get_name() == "siccora-store")
        # nur aus dem Store-Bereich, waehrend dort Epics/Unreals Seite offen ist, und nur ueber https
        view = d.get_web_view()
        uri = (d.get_request().get_uri() or "") if d.get_request() else ""
        if view is None or view.get_name() != "siccora-store" or not _epic_page(view) or not _engine_host(uri):
            d.cancel()
            notify("notengine")
            return True
        name = os.path.basename(suggested or "")
        resp = d.get_response()
        size = (resp.get_content_length() if resp else 0) or known_size
        found, error = linux_engines.download_begin(name, size, lambda: GLib.idle_add(d.cancel))
        if error:
            d.cancel()
            notify(error)
            return True
        state["zip"], state["parent"] = found
        debuglog.log("linux", "Engine-Download", host=urllib.parse.urlsplit(uri).hostname, name=name, size=size)
        d.set_allow_overwrite(False)
        d.set_destination(GLib.filename_to_uri(state["zip"] + ".part", None))
        notify("started")
        return True

    def received(d, _length):
        resp = d.get_response()
        got = d.get_received_data_length()
        linux_engines.download_progress(got, resp.get_content_length() if resp else None)
        # nicht auf die Groessenangabe des Servers verlassen: Obergrenze + freier Platz waehrend des Ladens
        if "zip" in state and not state.get("stopped") and not linux_engines.download_ok(got, state["parent"]):
            state["stopped"] = True
            linux_engines.download_abort("space")
            d.cancel()

    def finished(_d):
        debuglog.log("linux", "Download fertig", angenommen="zip" in state, fehler=bool(state.get("failed")))
        if "zip" not in state or state.get("failed"):
            return
        try:
            os.replace(state["zip"] + ".part", state["zip"])
        except OSError as e:
            linux_engines.download_finished(state["zip"] + ".part", state["parent"], False, str(e))
            return
        linux_engines.download_finished(state["zip"], state["parent"], True)

    def failed(_d, error):
        debuglog.log("linux", "Download fehlgeschlagen", fehler=getattr(error, "message", str(error)))
        state["failed"] = True
        if "zip" in state:
            linux_engines.download_finished(state["zip"] + ".part", state["parent"], False, getattr(error, "message", str(error)))

    download.connect("decide-destination", decide)
    download._siccora_decide = decide
    if suggested:
        decide(download, suggested, size)
    download.connect("created-destination", lambda _d, dest: debuglog.log("linux", "Download-Ziel angelegt",
                                                                           ordner=os.path.dirname(GLib.filename_from_uri(dest)[0])))
    download.connect("received-data", received)
    download.connect("finished", finished)
    download.connect("failed", failed)


class GtkStorePanel:
    """Linux-Fassung von StorePanel (gleiche Methoden): ein zweites WebKit-Element ueber dem
    Fensterinhalt (Gtk.Overlay), im selben Profil wie die Oberflaeche - Anmeldung bleibt erhalten.
    Alle GTK-Zugriffe laufen im GTK-Hauptthread (_ui)."""

    def __init__(self, window):
        self._window = window
        self._view = None
        self._main = None
        self._rect = None

    def _ui(self, fn):
        from gi.repository import GLib
        box, done = {}, threading.Event()

        def run():
            try:
                box["value"] = fn()
            finally:
                done.set()
            return False
        GLib.idle_add(run)
        done.wait(15)
        return box.get("value")

    def _ensure(self):
        if self._view is not None:
            return self._view
        from gi.repository import Gtk, WebKit2
        win = self._window.native
        overlay = win.get_child()
        if not isinstance(overlay, Gtk.Overlay):     # erstes Panel: Overlay einziehen (Store und Konto teilen es)
            scrolled = overlay                       # pywebview: Fenster -> ScrolledWindow -> WebView
            overlay = Gtk.Overlay()
            win.remove(scrolled)
            overlay.add(scrolled)
            win.add(overlay)
        self._main = overlay.get_child().get_child()
        if isinstance(self._main, Gtk.Viewport):
            self._main = self._main.get_child()
        view = WebKit2.WebView(related_view=self._main)  # gleiches Profil = gleiche Anmeldung
        view.set_name("siccora-store")
        view.get_settings().set_enable_developer_extras(False)

        def new_window(_v, action):
            # Links, die ein neues Fenster wollen, im selben Bereich oeffnen - nur https
            uri = action.get_request().get_uri() or ""
            debuglog.log("linux", "Store: neues Fenster", https=uri.startswith("https://"))
            if uri.startswith("https://"):
                view.load_uri(uri)
            return None
        view.connect("create", new_window)

        def page_changed(_v, event):
            # Nur Seiten, die wirklich angezeigt werden (COMMITTED) - ein Download wird nie angezeigt, seine
            # Adresse darf weder die Epic-Pruefung noch die Fenster-Erlaubnis aendern.
            if event != WebKit2.LoadEvent.COMMITTED:
                return
            view._siccora_shown = view.get_uri() or ""
            # Epics Linux-Seite oeffnet den Engine-Download erst nach einer Serverabfrage in einem neuen
            # Fenster - neuere WebKit-Versionen (z. B. CachyOS/Arch) blocken das ohne diese Erlaubnis.
            # Nur auf unrealengine.com erlaubt; das "Fenster" landet ohnehin in diesem Bereich (new_window).
            host = urllib.parse.urlsplit(view._siccora_shown).hostname or ""
            view.get_settings().set_javascript_can_open_windows_automatically(
                host == "unrealengine.com" or host.endswith(".unrealengine.com"))
        view.connect("load-changed", page_changed)

        def response_policy(_v, decision, kind):
            # was WebKit nicht anzeigen kann (z. B. die Engine-ZIP), wird zum Download
            if kind == WebKit2.PolicyDecisionType.RESPONSE and not decision.is_mime_type_supported():
                debuglog.log("linux", "Store: Antwort wird Download", mime=decision.get_response().get_mime_type())
                uri = decision.get_request().get_uri() or ""
                resp = decision.get_response()
                name = (resp.get_suggested_filename() if resp else None) or urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(uri).path))
                size = resp.get_content_length() if resp else 0
                # Nicht WebKit laden lassen, sondern selbst (_engine_fetch) - WebKits Download-Signale
                # verhalten sich je nach Version anders (CachyOS: Datei in ~/Downloads oder gar nicht)
                decision.ignore()
                if not _engine_host(uri) or not _epic_page(view):
                    debuglog.log("linux", "Store: Download abgelehnt", host=_host_for_log(uri),
                                 seite=_host_for_log(getattr(view, "_siccora_shown", "") or ""))
                    _notify("notengine")
                else:  # ob es Epics Linux-Engine ist, entscheidet der Dateiname aus Epics Antwort
                    _engine_fetch(view, uri, name, size)
                return True
            return False
        view.connect("decide-policy", response_policy)
        ctx = view.get_context()
        if not getattr(GtkStorePanel, "_ctx_hooked", False):  # Store und Konto teilen den Kontext
            GtkStorePanel._ctx_hooked = True
            ctx.connect("download-started", _engine_download)
        overlay.connect("get-child-position", self._position)
        view.set_no_show_all(True)
        overlay.add_overlay(view)
        overlay.show()  # nie show_all: das blendete versteckte Fenster (Musik-Player, zweites Panel) wieder ein
        self._view = view
        return view

    def _place(self, view, rect):
        scale = max(self._main.get_scale_factor(), 1) if self._main else 1
        x, y = int(rect["x"] / scale), int(rect["y"] / scale)
        self._rect = (x, y, max(int((rect["x"] + rect["w"]) / scale) - x, 1), max(int((rect["y"] + rect["h"]) / scale) - y, 1))
        view.queue_resize()

    def _position(self, _overlay, child, area):
        # Lage genau vorgeben. Mit set_size_request (nur eine Mindestgroesse) wurde das WebKit-Element nie wieder kleiner
        # und verdeckte z. B. die Musikleiste, die erst nach dem Store erscheint.
        if child is not self._view or not self._rect:
            return False
        area.x, area.y, area.width, area.height = self._rect
        return True

    def show(self, url, rect):
        with _lock:
            def run():
                view = self._ensure()
                self._place(view, rect)
                view.show()
            self._ui(run)
        if url:
            self.navigate(url)
        return {"ok": True}

    def resize(self, rect):
        if self._view is not None:
            self._ui(lambda: self._place(self._view, rect))
        return {"ok": True}

    def hide(self):
        if self._view is not None:
            self._ui(self._view.hide)
        return {"ok": True}

    def navigate(self, url):
        if self._view is None or not url.startswith("https://"):
            return {"ok": False}
        self._ui(lambda: self._view.load_uri(url))
        return {"ok": True}

    def go(self, action):
        if self._view is None:
            return {"ok": False}
        fn = {"back": "go_back", "forward": "go_forward", "reload": "reload"}.get(action)
        if fn:
            self._ui(getattr(self._view, fn))
        return {"ok": True}

    def current(self):
        if self._view is None:
            return {"url": None}
        return self._ui(lambda: {"url": self._view.get_uri(), "title": self._view.get_title(),
                                 "visible": self._view.get_visible()})
