"""Fab / Epic Store rechts im Hauptfenster.

Fab und Epic verbieten das Einbetten per iframe. Stattdessen liegt ein
zweites WebView2-Element im selben Windows-Formular wie die Launcher-
Oberflaeche und deckt genau die Flaeche ab, die die Oberflaeche dafuer
freihaelt (Position kommt aus dem HTML, in CSS-Pixeln * devicePixelRatio).
Es nutzt dieselben Erstellungs-Eigenschaften wie das Hauptelement - also
dasselbe dauerhafte Profil: einmal bei Fab/Epic angemeldet, bleibt man es.

Alle WinForms-Zugriffe muessen im UI-Thread laufen -> _ui().
"""
import os
import threading
import urllib.parse

_lock = threading.Lock()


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

    def attach():
        main = next(c for c in form.Controls if isinstance(c, WebView2))
        main.CoreWebView2.NavigationStarting += starting
        main.CoreWebView2.FrameNavigationStarting += starting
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
            if not uri.startswith(home):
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


def _engine_download(_ctx, download):
    """Linux: Downloads aus dem Store-Bereich. Angenommen wird NUR Epics Linux-Engine
    (Linux_Unreal_Engine_<Version>.zip) - sie wird danach automatisch eingerichtet. Alles andere
    wird abgebrochen (der Store-Bereich ist kein allgemeiner Browser)."""
    from gi.repository import GLib
    from . import linux_engines
    state = {}

    def notify(text):
        # Nicht im GTK-Hauptthread auf die Oberflaeche warten (evaluate_js) - das Fenster froere ein
        def send():
            try:
                import webview
                webview.windows[0].evaluate_js(f"onLinuxEngineDownload({text!r})")
            except Exception:  # noqa: BLE001 - Hinweis ist nicht kritisch
                pass
        threading.Thread(target=send, daemon=True).start()

    def epic_page(view):
        host = urllib.parse.urlsplit(view.get_uri() or "").hostname or ""
        return host == "unrealengine.com" or host.endswith((".unrealengine.com", ".epicgames.com"))             or host == "epicgames.com"

    def decide(d, suggested):
        # nur aus dem Store-Bereich, waehrend dort Epics/Unreals Seite offen ist, und nur ueber https
        view = d.get_web_view()
        uri = (d.get_request().get_uri() or "") if d.get_request() else ""
        if view is None or view.get_name() != "siccora-store" or not epic_page(view) or not uri.startswith("https://"):
            d.cancel()
            notify("notengine")
            return True
        name = os.path.basename(suggested or "")
        resp = d.get_response()
        size = resp.get_content_length() if resp else 0
        found, error = linux_engines.download_begin(name, size, lambda: GLib.idle_add(d.cancel))
        if error:
            d.cancel()
            notify(error)
            return True
        state["zip"], state["parent"] = found
        from . import debuglog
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
        if "zip" not in state or state.get("failed"):
            return
        try:
            os.replace(state["zip"] + ".part", state["zip"])
        except OSError as e:
            linux_engines.download_finished(state["zip"] + ".part", state["parent"], False, str(e))
            return
        linux_engines.download_finished(state["zip"], state["parent"], True)

    def failed(_d, error):
        state["failed"] = True
        if "zip" in state:
            linux_engines.download_finished(state["zip"] + ".part", state["parent"], False, getattr(error, "message", str(error)))

    download.connect("decide-destination", decide)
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
        view.set_halign(Gtk.Align.START)
        view.set_valign(Gtk.Align.START)
        view.get_settings().set_enable_developer_extras(False)

        def new_window(_v, action):
            # Links, die ein neues Fenster wollen, im selben Bereich oeffnen - nur https
            uri = action.get_request().get_uri() or ""
            if uri.startswith("https://"):
                view.load_uri(uri)
            return None
        view.connect("create", new_window)

        def response_policy(_v, decision, kind):
            # was WebKit nicht anzeigen kann (z. B. die Engine-ZIP), wird zum Download
            if kind == WebKit2.PolicyDecisionType.RESPONSE and not decision.is_mime_type_supported():
                decision.download()
                return True
            return False
        view.connect("decide-policy", response_policy)
        ctx = view.get_context()
        if not getattr(GtkStorePanel, "_ctx_hooked", False):  # Store und Konto teilen den Kontext
            GtkStorePanel._ctx_hooked = True
            ctx.connect("download-started", _engine_download)
        overlay.add_overlay(view)
        overlay.show_all()
        view.hide()
        self._view = view
        return view

    def _place(self, view, rect):
        scale = max(self._main.get_scale_factor(), 1) if self._main else 1
        view.set_margin_start(int(rect["x"] / scale))
        view.set_margin_top(int(rect["y"] / scale))
        view.set_size_request(max(int(rect["w"] / scale), 1), max(int(rect["h"] / scale), 1))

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
