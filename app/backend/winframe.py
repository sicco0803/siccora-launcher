"""Eigene Titelleiste: das Fenster bleibt ein echtes Fenster des Betriebssystems, nur die Titelzeile faellt weg.

Windows: Der Rahmen zum Groesseziehen, Andocken, Schatten und Animationen bleiben (kein "rahmenloses" Fenster) -
nur WM_NCCALCSIZE gibt der Oberflaeche den Platz der Titelzeile. Ziehen, Doppelklick und Rechtsklick erledigt
WebView2 selbst ueber die CSS-Angabe `app-region: drag` (Leiste #winbar in index.html).
Linux: GTK zeichnet Schatten und Zieh-Kanten selbst, sobald eine (hier leere) Titelleiste gesetzt ist.

Klappt etwas davon nicht, bleibt die normale Titelzeile - die Oberflaeche zeigt ihre Knoepfe nur,
wenn hier `window.siccoraFrame` gesetzt wurde.
"""
import math
import os

from backend import errlog

BAR = 34        # Hoehe von #winbar in CSS-Pixeln
BUTTONS = 3 * 46  # Breite der drei Knoepfe
RADIUS = 12     # Linux: runde Ecken (Windows 11 rundet selbst)
MARK = "window.siccoraFrame = true;"

_keep = []  # Rueckruf-Funktionen festhalten, sonst raeumt Python sie weg


def install(window):
    """Vor webview.start aufrufen; wirkt, bevor das Fenster zum ersten Mal erscheint."""
    def before_show():
        try:
            (_windows if os.name == "nt" else _linux)(window)
        except Exception:
            errlog.error("ERROR in winframe")  # normale Titelzeile bleibt
    window.events.before_show += before_show


def _u32():
    import ctypes
    from ctypes import wintypes as w
    u = ctypes.WinDLL("user32")
    u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    u.IsZoomed.argtypes = u.IsIconic.argtypes = u.GetDpiForWindow.argtypes = [w.HWND]
    u.SetWindowPos.argtypes = [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]
    return u


def _windows(window):
    form = window.native
    settings_ready = {"done": False}
    load_url = form.browser.load_url

    def first_load(url):
        # Muss vor dem ersten Laden stehen: gilt immer erst fuer die naechste Seite
        if not settings_ready["done"]:
            settings_ready["done"] = True
            try:
                core = form.webview.CoreWebView2
                core.Settings.IsNonClientRegionSupportEnabled = True
                core.AddScriptToExecuteOnDocumentCreatedAsync(MARK)
                _remove_caption(form)
            except Exception:  # aeltere WebView2-Laufzeit
                errlog.error("ERROR in winframe")
        load_url(url)
    form.browser.load_url = first_load


def _remove_caption(form):
    import ctypes
    from ctypes import wintypes as w
    u, comctl, dwm = _u32(), ctypes.WinDLL("comctl32"), ctypes.WinDLL("dwmapi")
    hwnd = form.Handle.ToInt64()
    lresult = ctypes.c_ssize_t
    proc_type = ctypes.WINFUNCTYPE(lresult, w.HWND, w.UINT, w.WPARAM, w.LPARAM, ctypes.c_size_t, ctypes.c_size_t)
    comctl.DefSubclassProc.restype = lresult
    comctl.DefSubclassProc.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    comctl.SetWindowSubclass.argtypes = [w.HWND, proc_type, ctypes.c_size_t, ctypes.c_size_t]
    default = comctl.DefSubclassProc

    state = {"big": False, "restoring": 0}

    def proc(h, msg, wp, lp, _id, _data):
        if msg == 0x0047:  # WM_WINDOWPOSCHANGED
            # Nach Minimieren/Maximieren stellt Windows die Groesse selbst richtig her. Windows Forms setzt sie
            # danach nochmal und rechnet die fehlende Titelzeile dazu - das Fenster wuchs jedes Mal (31 px).
            big = bool(u.IsZoomed(h) or u.IsIconic(h))
            back = state["big"] and not big
            state["big"] = big
            state["restoring"] += back
            try:
                return default(h, msg, wp, lp)
            finally:
                state["restoring"] -= back
        if msg == 0x0046 and state["restoring"]:  # WM_WINDOWPOSCHANGING: nur diese eine Aenderung ignorieren
            flags = w.UINT.from_address(lp + 2 * ctypes.sizeof(ctypes.c_void_p) + 16)
            flags.value |= 0x0001  # SWP_NOSIZE
        if msg != 0x0083 or u.IsIconic(h):  # WM_NCCALCSIZE
            return default(h, msg, wp, lp)
        rect = w.RECT.from_address(lp)
        top = rect.top
        result = default(h, msg, wp, lp)
        if u.IsZoomed(h):  # maximiert ragt das Fenster um die Rahmenbreite ueber den Bildschirm hinaus
            dpi = u.GetDpiForWindow(h)
            top += u.GetSystemMetricsForDpi(33, dpi) + u.GetSystemMetricsForDpi(92, dpi)
        rect.top = top
        return result
    callback = proc_type(proc)
    _keep.append(callback)
    if not comctl.SetWindowSubclass(hwnd, callback, 1, 0):
        raise OSError("SetWindowSubclass")
    none = ctypes.c_uint(0xFFFFFFFE)  # Windows 11: keine helle Randlinie (Windows 10 kennt das nicht)
    dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 34, ctypes.byref(none), 4)
    u.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0037)  # Rahmen neu berechnen, Groesse und Platz bleiben


def _linux(window):
    from gi.repository import Gdk, Gtk
    try:
        import gi
        gi.require_version("WebKit2", "4.1")
    except ValueError:
        pass
    from gi.repository import WebKit2
    from webview.platforms.gtk import BrowserView
    view = BrowserView.instances.get(window.uid)
    web, win = (view.webview, view.window) if view else (window.native.webview, window.native)
    empty = Gtk.Box()
    empty.set_no_show_all(True)  # unsichtbar: sonst haelt das GTK-Thema dafuer einen leeren Streifen frei
    win.set_titlebar(empty)
    try:
        _round_corners(win)
    except Exception:
        errlog.error("ERROR in winframe")  # Ecken wie bisher
    script = WebKit2.UserScript.new(MARK, WebKit2.UserContentInjectedFrames.TOP_FRAME,
                                    WebKit2.UserScriptInjectionTime.START, None, None)
    web.get_user_content_manager().add_script(script)

    start = []  # Stelle, an der die Taste im Streifen gedrueckt wurde

    def press(_w, ev):
        # Direkt in GTK, nicht ueber JavaScript: Wayland erlaubt Ziehen nur mit dem echten Mausereignis
        start.clear()
        if ev.y >= BAR or ev.x >= web.get_allocated_width() - BUTTONS:
            return False
        if ev.button == 1 and ev.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
            win.unmaximize() if win.is_maximized() else win.maximize()
        elif ev.button == 1 and ev.type == Gdk.EventType.BUTTON_PRESS:
            start[:] = [ev.x_root, ev.y_root]
        elif ev.button == 3 and ev.type == Gdk.EventType.BUTTON_PRESS:
            win.get_window().show_window_menu(ev)
        return True

    def move(_w, ev):
        # Erst bei echter Bewegung ziehen (wie GTK selbst): sonst verliert GNOME beim Doppelklick den alten Platz
        if not start:
            return False
        if not ev.state & Gdk.ModifierType.BUTTON1_MASK:
            start.clear()
            return False
        if web.drag_check_threshold(int(start[0]), int(start[1]), int(ev.x_root), int(ev.y_root)):
            x, y = start
            start.clear()
            win.begin_move_drag(1, int(x), int(y), ev.time)
        return True

    def release(_w, _ev):
        start.clear()
        return False
    web.connect("button-press-event", press)
    web.connect("motion-notify-event", move)
    web.connect("button-release-event", release)


def _round_corners(win):
    """GTK rundet nur Rand und Schatten, die Oberflaeche ist eckig und stuende in den Ecken ueber. Darum hier beides
    gleich: rund zugeschnitten, maximiert und angedockt eckig. Ohne pycairo bleiben Rand und Inhalt eckig."""
    from gi.repository import Gdk, Gtk
    try:
        import gi
        import cairo  # noqa: F401
        gi.require_foreign("cairo")
        radius = RADIUS
    except ImportError:
        radius = 0
    free = "window.siccora-frame.csd" + "".join(f":not(.{c})" for c in (
        "maximized", "fullscreen", "solid-csd", "tiled", "tiled-top", "tiled-bottom", "tiled-left", "tiled-right"))
    css = Gtk.CssProvider()
    css.load_from_data(f"{free}, {free} > decoration, {free} > decoration-overlay {{ border-radius: {radius}px; }}"
                       # sonst scheint die Hintergrundfarbe des Fensters in den Ecken durch
                       f"{free} {{ background: none; }}".encode())
    Gtk.StyleContext.add_provider_for_screen(win.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    win.get_style_context().add_class("siccora-frame")
    if not radius:
        return
    edge = (Gdk.WindowState.MAXIMIZED | Gdk.WindowState.FULLSCREEN | Gdk.WindowState.TILED | Gdk.WindowState.TOP_TILED
            | Gdk.WindowState.BOTTOM_TILED | Gdk.WindowState.LEFT_TILED | Gdk.WindowState.RIGHT_TILED)

    # je Pixelzeile der Abstand vom Rand. Ganze Rechtecke statt eines weichen Bogens: sonst kann GTK die Seite nicht mehr
    # direkt von der Grafikkarte zeigen und muesste jedes Bild ueber den Hauptspeicher holen
    inset = [math.floor(radius - math.sqrt(radius ** 2 - (radius - y - 0.5) ** 2)) for y in range(radius)]

    def clip(w, cr):
        width, height = w.get_allocated_width(), w.get_allocated_height()
        top, bottom = cr.clip_extents()[1::2]
        if top >= radius and bottom <= height - radius:
            return False  # neu gezeichnet wird nur etwas zwischen den Ecken
        gdk = win.get_window()
        if gdk and not gdk.get_state() & edge and not win.get_style_context().has_class("solid-csd"):
            for y, x in enumerate(inset):
                cr.rectangle(x, y, width - 2 * x, 1)
                cr.rectangle(x, height - 1 - y, width - 2 * x, 1)
            cr.rectangle(0, radius, width, height - 2 * radius)
            cr.clip()
        return False  # danach zeichnet GTK wie immer
    # am aeussersten Kasten um die Webseite: er hat eine eigene Hintergrundfarbe, die sonst in den Ecken zu sehen waere
    win.get_child().connect("draw", clip)


def is_maximized(window):
    if os.name != "nt":
        win = window.native
        return bool(win and win.is_maximized())
    return bool(_u32().IsZoomed(window.native.Handle.ToInt64()))


def command(window, what):
    """min | max (umschalten) | close | top (obere Kante ziehen). Laeuft wie beim echten Knopf des Systems,
    also auch mit Rueckfrage bei Downloads und Infobereich."""
    if os.name != "nt":
        from gi.repository import GLib
        win = window.native
        run = {"min": win.iconify, "max": lambda: win.unmaximize() if win.is_maximized() else win.maximize(),
               "close": win.close}.get(what)
        if run:
            GLib.idle_add(lambda: run() and False)
        return
    u, hwnd = _u32(), window.native.Handle.ToInt64()
    code = {"min": 0xF020, "max": 0xF120 if u.IsZoomed(hwnd) else 0xF030, "close": 0xF060, "top": 0xF003}.get(what)
    if code is None or (what == "top" and u.IsZoomed(hwnd)):
        return
    if what == "top":
        import ctypes
        from System import Action
        window.native.BeginInvoke(Action(lambda: ctypes.windll.user32.ReleaseCapture()))
    u.PostMessageW(hwnd, 0x0112, code, 0)  # WM_SYSCOMMAND
