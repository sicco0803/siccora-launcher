# PyInstaller-Bauplan fuer Linux (Ordner-Paket, wird danach zum AppImage).
# Aufruf ueber build-linux.sh. GTK und WebKitGTK kommen bewusst vom System, nicht aus dem
# Paket: WebKit startet eigene Hilfsprozesse aus festen Systempfaden und laesst sich nicht
# sinnvoll mitliefern. Mitgeliefert werden nur Python, unsere Module und PyGObject (gi).
import os

from PyInstaller.utils.hooks import collect_submodules

HERE = os.path.abspath(SPECPATH)
APP = os.path.join(HERE, "..", "app")

# Nur was Python selbst braucht, kommt ins Paket. Alles andere (GTK, WebKit, Grafik, TLS ...)
# liefert das System - mitgelieferte Kopien kollidieren sonst mit den Systemversionen.
# Auch NICHT mitliefern: libexpat, libz, libuuid (stehen in der Ausschlussliste von AppImage). GTKs Bibliotheken nutzen sie
# im selben Prozess, und unsere Kopie aus Ubuntu 22.04 geht vor: Mit fontconfig 2.19 (Arch, 28.12.2026) fehlte darin
# XML_GetCurrentLineNumber64, der Launcher startete nicht mehr. Jedes System mit GTK hat sie.
KEEP_LIBS = ("libpython3", "libssl.", "libcrypto.", "libffi.", "libbz2.", "liblzma.",
             "libsqlite3.", "libreadline.", "libtinfo.", "libmpdec.", "libzstd.",
             # PyGObjects Bruecke zu GTK: auf Arch/CachyOS nicht vorinstalliert (dort nur girepository-2.0).
             # Mitgeliefert, damit der Launcher auch dann starten bzw. sein Hinweisfenster zeigen kann.
             "libgirepository-1.0.")


def keep(dest):
    name = os.path.basename(dest)
    if dest.startswith(("gio_modules", "lib/gdk-pixbuf", "lib/girepository")):
        return False
    if "/" not in dest and name.startswith("lib") and ".so" in name:
        return name.startswith(KEEP_LIBS)
    return True


a = Analysis(
    [os.path.join(APP, "entry.py")],
    pathex=[APP],
    # Siccora Core nur in Testversionen (SICCORA_WITH_CORE=1, siehe build-linux.sh). Ohne ihn macht Legendary alles
    binaries=[(os.path.join(HERE, "..", "core-rs", "target", "release", "siccora-core"), ".")] if os.environ.get("SICCORA_WITH_CORE") == "1" else [],
    datas=[(os.path.join(APP, "ui"), "ui"), (os.path.join(APP, "plugin_sdk"), "plugin_sdk")],
    hiddenimports=collect_submodules("legendary") + collect_submodules("backend") + ["main", "gi", "cairo", "gi._gi_cairo", "webview.platforms.gtk"],
    # Pillow gehoert seit den Plugins dazu (Bilder verkleinern, backend/image_ops.py), nur ohne das grosse AVIF
    excludes=["tkinter", "PIL._avif", "PIL.AvifImagePlugin", "PyInstaller", "webview.platforms.winforms", "webview.platforms.edgechromium",
              "webview.platforms.qt", "webview.platforms.cocoa", "clr", "clr_loader", "pythonnet"],
    # keine GTK-/WebKit-Typelibs und -Bibliotheken einsammeln (kommen vom System)
    hooksconfig={"gi": {"module-versions": {}}},
    noarchive=False,
)
a.binaries = [b for b in a.binaries if keep(b[0])]
a.datas = [d for d in a.datas if not d[0].startswith(("gio_modules", "gi_typelibs", "share/glib-2.0", "share/icons", "share/themes",
                                                       "lib/gdk-pixbuf", "etc/gtk"))]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="SiccoraLauncher", console=False, upx=False, strip=False)
coll = COLLECT(exe, a.binaries, a.datas, name="SiccoraLauncher", upx=False)
