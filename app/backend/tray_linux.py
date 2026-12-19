"""Symbol im Infobereich unter Linux - Gegenstueck zu tray.py (Windows), gleiche Schnittstelle.

Spricht die Standard-Schnittstellen ueber D-Bus selbst (StatusNotifierItem + com.canonical.dbusmenu),
die KDE nativ und Ubuntu ueber seine vorinstallierte AppIndicator-Erweiterung anzeigen. Braucht nur
GLib/Gio und GdkPixbuf, die mit GTK ohnehin auf dem System sind - keine Zusatzpakete.
Reines GNOME ohne Erweiterung hat keinen Infobereich: available() sagt das vorher, dann gibt es kein Symbol.

Alles hier laeuft im GTK-Hauptthread (D-Bus-Aufrufe kommen ueber die GLib-Schleife von pywebview).
"""
import os
import threading

from gi.repository import Gio, GLib
from . import errlog

WATCHER = "org.kde.StatusNotifierWatcher"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"

XML = """<node>
 <interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="IconPixmap" type="a(iiay)" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewIcon"/>
  <signal name="NewToolTip"/>
 </interface>
 <interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="TextDirection" type="s" access="read"/>
  <property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout">
   <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
   <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
  </method>
  <method name="GetGroupProperties">
   <arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/>
  </method>
  <method name="GetProperty">
   <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/>
  </method>
  <method name="Event">
   <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/>
  </method>
  <method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="AboutToShowGroup">
   <arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/>
  </method>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
 </interface>
</node>"""


def _bus():
    return Gio.bus_get_sync(Gio.BusType.SESSION, None)


def available():
    """Gibt es auf diesem Desktop einen Infobereich, der unser Symbol zeigt?"""
    try:
        bus = _bus()
        owner = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                              GLib.Variant("(s)", (WATCHER,)), GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 2000, None)
        if not owner.unpack()[0]:
            return False
        host = bus.call_sync(WATCHER, "/StatusNotifierWatcher", "org.freedesktop.DBus.Properties", "Get",
                             GLib.Variant("(ss)", (WATCHER, "IsStatusNotifierHostRegistered")),
                             GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 2000, None)
        return bool(host.unpack()[0])
    except GLib.Error:
        return False


def _pixmaps(icon_path):
    """Bild in den Groessen, die Desktops anfragen - als ARGB in Netzwerk-Byte-Reihenfolge (so will es die Norm)."""
    from gi.repository import GdkPixbuf
    out = []
    for size in (22, 32, 48, 64):
        pix = GdkPixbuf.Pixbuf.new_from_file_at_size(icon_path, size, size)
        if not pix.get_has_alpha():
            pix = pix.add_alpha(False, 0, 0, 0)
        w, h, stride, data = pix.get_width(), pix.get_height(), pix.get_rowstride(), pix.get_pixels()
        argb = bytearray()
        for y in range(h):
            row = data[y * stride:y * stride + w * 4]
            for x in range(0, w * 4, 4):
                r, g, b, a = row[x:x + 4]
                argb += bytes((a, r, g, b))
        out.append((w, h, bytes(argb)))
    return out


class Tray:
    def __init__(self, icon_path, on_open, on_quit, texts, entries=None, on_start=None, on_page=None):
        """Wie tray.Tray. Aufruf im GTK-Hauptthread oder von woanders - die Arbeit landet in der GLib-Schleife."""
        self._on_open, self._on_quit = on_open, on_quit
        self._on_start, self._on_page = on_start, on_page
        self._texts = texts
        self._entries = entries
        self._shown = {"recent": [], "pages": []}
        self._loading = threading.Lock()
        self._actions = {}  # Menue-Nummer -> Funktion
        self._revision = 1
        self._bus = _bus()
        self._icons = _pixmaps(icon_path)
        self._ids = []
        self._watch = 0
        if threading.current_thread() is threading.main_thread():
            self._start()
            return
        ready, failed = threading.Event(), []

        def boot():
            try:
                self._start()
            except Exception as e:  # noqa: BLE001 - im Aufrufer melden, nicht in der GLib-Schleife verlieren
                failed.append(e)
            ready.set()
            return False
        GLib.idle_add(boot)
        if not ready.wait(10) or failed:
            raise RuntimeError(f"tray did not start: {failed}")

    # --- im GTK-Hauptthread -----------------------------------------------------
    def _start(self):
        node = Gio.DBusNodeInfo.new_for_xml(XML)
        self._ids = [self._bus.register_object(ITEM_PATH, node.interfaces[0], self._item_call, self._item_prop, None),
                     self._bus.register_object(MENU_PATH, node.interfaces[1], self._menu_call, self._menu_prop, None)]
        # Taucht der Infobereich neu auf - z. B. nach einem Neustart der Oberflaeche - wieder anmelden
        self._watch = self._bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                                 "/org/freedesktop/DBus", WATCHER, Gio.DBusSignalFlags.NONE,
                                                 lambda *a: a[5].unpack()[2] and self._register())
        self._register()

    def _register(self):
        self._bus.call(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                       GLib.Variant("(s)", (self._bus.get_unique_name(),)), None, Gio.DBusCallFlags.NONE, 3000, None, None)

    def _item_prop(self, conn, sender, path, iface, name):
        return {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "siccora-launcher"),
            "Title": GLib.Variant("s", "Siccora Launcher"),
            "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", ""),
            "IconPixmap": GLib.Variant("a(iiay)", self._icons),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", ("", [], "Siccora Launcher", "")),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", MENU_PATH),
        }.get(name)

    def _item_call(self, conn, sender, path, iface, method, params, invocation):
        if method == "Activate":  # Linksklick
            self._call(self._on_open)
        invocation.return_value(None)

    def _menu_prop(self, conn, sender, path, iface, name):
        return {
            "Version": GLib.Variant("u", 3),
            "Status": GLib.Variant("s", "normal"),
            "TextDirection": GLib.Variant("s", "ltr"),
            "IconThemePath": GLib.Variant("as", []),
        }.get(name)

    def _items(self):
        """Menue als Liste (Nummer, Eigenschaften) - Nummer 0 ist die Wurzel."""
        self._actions = {}
        rows = []

        def add(props, fn=None):
            n = len(rows) + 1
            rows.append((n, props))
            if fn:
                self._actions[n] = fn

        add({"label": GLib.Variant("s", "Siccora Launcher"), "enabled": GLib.Variant("b", False)})
        add({"label": GLib.Variant("s", self._texts["open"])}, self._on_open)
        for group, action in (("recent", self._on_start), ("pages", self._on_page)):
            for n, (key, title) in enumerate(self._shown[group]):
                if n == 0:
                    add({"type": GLib.Variant("s", "separator")})
                # Unterstriche wuerden sonst als Tastenkuerzel gelesen und verschwinden
                add({"label": GLib.Variant("s", title.replace("_", "__"))}, lambda key=key, action=action: action(key))
        add({"type": GLib.Variant("s", "separator")})
        add({"label": GLib.Variant("s", self._texts["quit"])}, self._on_quit)
        return rows

    def _layout(self):
        children = [GLib.Variant("(ia{sv}av)", (n, props, [])) for n, props in self._items()]
        return (0, {"children-display": GLib.Variant("s", "submenu")}, children)

    def _menu_call(self, conn, sender, path, iface, method, params, invocation):
        args = params.unpack()
        if method == "GetLayout":
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self._revision, self._layout())))
        elif method == "GetGroupProperties":
            rows = dict(self._items())
            invocation.return_value(GLib.Variant("(a(ia{sv}))", ([(n, rows[n]) for n in args[0] if n in rows],)))
        elif method == "GetProperty":
            props = dict(self._items()).get(args[0], {})
            invocation.return_value(GLib.Variant("(v)", (props.get(args[1], GLib.Variant("s", "")),)))
        elif method == "Event":
            if args[1] == "clicked" and args[0] in self._actions:
                self._call(self._actions[args[0]])
            invocation.return_value(None)
        elif method == "EventGroup":
            for n, event, _, _ in args[0]:
                if event == "clicked" and n in self._actions:
                    self._call(self._actions[n])
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (self._refresh(),)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([0] if self._refresh() else [], [])))
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def _load(self):
        with self._loading:
            try:
                self._shown = self._entries()
            except Exception:  # dann bleibt der letzte Stand stehen
                errlog.error("ERROR in tray_linux._load")

    def _refresh(self):
        """Vor dem Aufklappen: Eintraege neu holen (hoechstens eine halbe Sekunde warten). True = Menue geaendert."""
        if not self._entries:
            return False
        before = self._shown
        loader = threading.Thread(target=self._load, daemon=True)
        loader.start()
        loader.join(0.5)
        if self._shown == before:
            return False
        self._changed()
        return True

    def _changed(self):
        self._revision += 1
        self._bus.emit_signal(None, MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated", GLib.Variant("(ui)", (self._revision, 0)))

    @staticmethod
    def _call(fn):
        # nie in der GLib-Schleife warten (Fenster oeffnen/schliessen braucht genau diese Schleife)
        threading.Thread(target=fn, daemon=True).start()

    # --- oeffentlich (aus jedem Thread) ---------------------------------------------
    def set_texts(self, texts):
        self._texts = texts
        GLib.idle_add(lambda: self._changed() and False)

    def preload(self):
        """Eintraege einmal vorab laden, damit schon das erste Aufklappen vollstaendig ist."""
        if self._entries:
            self._load()
            GLib.idle_add(lambda: self._changed() and False)

    def notify(self, text):
        """Kurze Desktop-Benachrichtigung."""
        self._bus.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
                       "Notify", GLib.Variant("(susssasa{sv}i)", ("Siccora Launcher", 0, "", "Siccora Launcher", text, [], {}, 4000)),
                       None, Gio.DBusCallFlags.NONE, 3000, None, None)

    def close(self):
        """Nicht mehr antworten. Das Symbol selbst verschwindet, sobald der Prozess endet (die D-Bus-Verbindung
        ist unsere Kennung beim Infobereich)."""
        def stop():
            if self._watch:
                self._bus.signal_unsubscribe(self._watch)
                self._watch = 0
            for i in self._ids:
                self._bus.unregister_object(i)
            self._ids = []
        if threading.current_thread() is threading.main_thread():
            stop()
        else:
            GLib.idle_add(lambda: stop() and False)


def create(icon_path, *args):
    """Tray oder None, wenn der Desktop keinen Infobereich hat."""
    if not os.path.isfile(icon_path) or not available():
        return None
    return Tray(icon_path, *args)
