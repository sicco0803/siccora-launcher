# PyInstaller-Bauplan fuer den Siccora Launcher (Ordner-Paket, keine Einzel-exe:
# startet schneller und wird seltener von Virenscannern faelschlich gemeldet).
# Aufruf ueber build.ps1.
import os

from PyInstaller.utils.hooks import collect_submodules

HERE = os.path.abspath(SPECPATH)
APP = os.path.join(HERE, "..", "app")

a = Analysis(
    [os.path.join(APP, "entry.py")],
    pathex=[APP],
    # Siccora Core nur in Testversionen (SICCORA_WITH_CORE=1, siehe build.ps1). Ohne ihn macht Legendary alles
    binaries=[(os.path.join(HERE, "..", "core-rs", "target", "release", "siccora-core.exe"), ".")] if os.environ.get("SICCORA_WITH_CORE") == "1" else [],
    datas=[(os.path.join(APP, "ui"), "ui"), (os.path.join(APP, "plugin_sdk"), "plugin_sdk")],
    # Legendary und unsere Hintergrund-Module werden teils erst zur Laufzeit geladen
    hiddenimports=collect_submodules("legendary") + collect_submodules("backend") + ["main"],
    # Pillow gehoert seit den Plugins dazu (Bilder verkleinern, backend/image_ops.py), nur ohne das grosse AVIF
    excludes=["_wmi", "tkinter", "PIL._avif", "PIL.AvifImagePlugin", "PyInstaller", "setuptools", "pkg_resources"],
    noarchive=False,
)

# Verschluesselung (pycryptodomex): Legendary braucht nur AES-GCM (verschluesselte Chunks/Manifeste).
# Von 42 Bibliotheken bleiben die, die dafuer geladen werden (gemessen, Selbsttest prueft AES-GCM).
CRYPTO_KEEP = {"_raw_aes", "_raw_aesni", "_raw_ctr", "_raw_ecb", "_BLAKE2s", "_ghash_clmul", "_ghash_portable",
               "_cpuid_c", "_strxor"}


def keep_binary(dest):
    parts = dest.replace("\\", "/").split("/")
    if parts[0] == "Cryptodome":
        return os.path.splitext(parts[-1])[0].split(".")[0] in CRYPTO_KEEP
    return True


a.binaries = [b for b in a.binaries if keep_binary(b[0])]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SiccoraLauncher",
    icon=os.path.join(HERE, "siccora.ico"),
    version=os.path.join(HERE, "version_info.txt"),
    console=False,  # Fenster-Anwendung, keine Konsole
    upx=False,      # UPX-Kompression loest haeufig Virenscanner-Fehlalarme aus
)
coll = COLLECT(exe, a.binaries, a.datas, name="SiccoraLauncher", upx=False)
