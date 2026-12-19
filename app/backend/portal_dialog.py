"""Linux: Datei-/Ordnerauswahl ueber das Desktop-Portal (org.freedesktop.portal.FileChooser).

Der Dialog ist dann der des Systems (KDE: KDE-Dialog, GNOME: GNOME-Dialog) und laeuft in einem eigenen
Programm. Ein Fehler dort - z. B. ein kaputtes Symbol im Icon-Theme, an dem GTKs eigener Dialog den ganzen
Launcher abbricht ("Bail out! ... ensure_surface_for_gicon") - beendet so nie den Launcher.
Ohne Portal (oder wenn es nicht antwortet): Unavailable -> der Aufrufer nimmt GTKs eigenen Dialog.
Nur fuer den Aufruf aus einem Arbeits-Thread (nicht dem GTK-Hauptthread): wartet mit eigener Ereignisschleife.
"""
import os
import secrets

BUS, PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
IFACE = "org.freedesktop.portal.FileChooser"


class Unavailable(Exception):
    """Kein Portal mit Dateiauswahl - bitte anders fragen."""


def _parent(window):
    """Fensterkennung fuer das Portal (damit der Dialog zum Launcher gehoert). Unter X11 "x11:<id>",
    unter Wayland leer (die Kennung dort gibt es nur asynchron im Hauptthread - der Dialog erscheint trotzdem)."""
    try:
        gdk_window = window.get_window()
        if type(gdk_window).__name__ == "X11Window":
            return f"x11:{gdk_window.get_xid():x}"
    except Exception:  # noqa: BLE001
        pass
    return ""


def choose(title, folder, start=None, file_types=(), multiple=False, window=None):
    """Tupel mit Pfaden, None bei Abbruch. Unavailable, wenn das Portal fehlt oder nicht antwortet."""
    from gi.repository import Gio, GLib
    ctx = GLib.MainContext.new()
    ctx.push_thread_default()
    try:
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            version = bus.call_sync(BUS, PATH, "org.freedesktop.DBus.Properties", "Get",
                                    GLib.Variant("(ss)", (IFACE, "version")), GLib.VariantType("(v)"),
                                    Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        except GLib.Error as e:
            raise Unavailable(e.message) from e
        token = "siccora_" + secrets.token_hex(8)
        sender = bus.get_unique_name()[1:].replace(".", "_")
        request = f"{PATH}/request/{sender}/{token}"
        box, loop = {}, GLib.MainLoop.new(ctx, False)

        def on_response(_conn, _sender, _path, _iface, _signal, params):
            box["code"], box["results"] = params.unpack()
            loop.quit()
        # vor dem Aufruf anmelden, sonst kann die Antwort schon da sein, bevor wir zuhoeren
        sub = bus.signal_subscribe(BUS, "org.freedesktop.portal.Request", "Response", request, None,
                                   Gio.DBusSignalFlags.NONE, on_response)
        try:
            opts = {"handle_token": GLib.Variant("s", token), "modal": GLib.Variant("b", True),
                    "multiple": GLib.Variant("b", bool(multiple and not folder)),
                    "directory": GLib.Variant("b", bool(folder))}
            if start and os.path.isdir(start) and version >= 3:
                opts["current_folder"] = GLib.Variant("ay", os.fsencode(start) + b"\0")
            filters = []
            for ft in file_types:  # "Beschreibung (*.zip;*.7z)"
                pats = [p.strip() for p in ft.partition("(")[2].rstrip(")").split(";") if p.strip()]
                if pats:
                    filters.append((ft, [(0, p) for p in pats]))
            if filters:
                opts["filters"] = GLib.Variant("a(sa(us))", filters)
            try:
                bus.call_sync(BUS, PATH, IFACE, "OpenFile",
                              GLib.Variant("(ssa{sv})", (_parent(window) if window is not None else "", title, opts)),
                              GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 10000, None)
            except GLib.Error as e:
                raise Unavailable(e.message) from e
            loop.run()  # bis der Benutzer waehlt oder abbricht
        finally:
            bus.signal_unsubscribe(sub)
        if box.get("code") == 1:  # abgebrochen
            return None
        if box.get("code") != 0:  # Portal-Fehler (z. B. Dialog-Programm abgestuerzt) -> anders fragen
            raise Unavailable(f"portal response {box.get('code')}")
        paths = tuple(p for p in (Gio.File.new_for_uri(u).get_path() for u in box["results"].get("uris", [])) if p)
        return paths or None
    finally:
        ctx.pop_thread_default()

