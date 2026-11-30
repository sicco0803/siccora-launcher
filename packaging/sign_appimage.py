"""Linux-AppImage fuer ein Release signieren (nur auf Mikes PC - dort liegt der Schluessel).

  python packaging/sign_appimage.py dist/SiccoraLauncher-1.1.0-x86_64.AppImage

Schreibt daneben <Name>.sig ({"v": 1, "key": Kennung, "sig": hex}). Beide Dateien kommen ins
GitHub-Release; der Launcher installiert unter Linux nur Updates mit gueltiger Signatur.
Signiert wird mit demselben Ed25519-Schluessel wie offizielle Plugins (plugin_sign.py):
privat und DPAPI-verschluesselt in %USERPROFILE%\\.siccora\\plugin-signing-key.bin.
"""
import ctypes
import ctypes.wintypes
import hashlib
import json
import os
import sys

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app")
sys.path.insert(0, APP)
from backend import ed25519, release_keys  # noqa: E402

KEY = os.path.join(os.path.expanduser("~"), ".siccora", "plugin-signing-key.bin")


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _unprotect(data):
    """DPAPI entschluesseln - wie plugins._dpapi (gleiche Zusatz-Entropie)."""
    entropy = b"SiccoraLauncher-plugin-secrets"
    src = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    ent = _Blob(len(entropy), ctypes.cast(ctypes.create_string_buffer(entropy, len(entropy)), ctypes.POINTER(ctypes.c_char)))
    dst = _Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1,
                                                    ctypes.byref(dst)):
        raise OSError("Schluessel liess sich nicht entschluesseln (anderes Windows-Konto?)")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


def main(path):
    if not os.path.isfile(path) or not path.endswith(".AppImage"):
        sys.exit("Bitte eine .AppImage-Datei angeben.")
    with open(KEY, "rb") as f:
        seed = _unprotect(f.read())
    public = ed25519.public_key(seed)
    kid = hashlib.sha256(public).hexdigest()[:16]
    if release_keys.TRUSTED.get(kid) != public.hex():
        sys.exit(f"Schluessel {kid} steht nicht in release_keys.TRUSTED.")
    sha = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            sha.update(chunk)
    name = os.path.basename(path)
    sig = ed25519.sign(seed, release_keys.message(name, sha.hexdigest()))
    assert ed25519.verify(public, release_keys.message(name, sha.hexdigest()), sig)
    with open(path + ".sig", "w", encoding="utf-8") as f:
        json.dump({"v": 1, "key": kid, "sig": sig.hex()}, f)
    print(f"Signiert: {name}.sig (SHA-256 {sha.hexdigest()}, Schluessel {kid})")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
