"""Dateien fuer ein Launcher-Release signieren (nur auf Mikes PC - dort liegt der Schluessel).

  python packaging/sign_release.py dist/SiccoraLauncher-1.3.0-Setup.exe dist/SiccoraLauncher-1.3.0-x86_64.AppImage

Schreibt neben jede Datei <Name>.sig ({"v": 1, "key": Kennung, "sig": hex}). Alle kommen ins GitHub-Release:
Der Launcher installiert nur Updates mit gueltiger .sig. Das Setup muss vorher schon mit dem Zertifikat (Certum)
signiert sein, denn das veraendert die Datei. Signiert wird mit demselben Ed25519-Schluessel wie offizielle
Plugins (plugin_sign.py), das Passwort wird einmal abgefragt (siehe signing_key.py).
"""
import hashlib
import json
import os
import re
import sys

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app")
sys.path[:0] = [APP, os.path.dirname(os.path.abspath(__file__))]
from backend import ed25519, release_keys, signcheck  # noqa: E402
import signing_key  # noqa: E402

KEY = signing_key.KEY
NAME = re.compile(r"^SiccoraLauncher-\d+(\.\d+){1,3}-(Setup\.exe|x86_64\.AppImage)$")


def main(path):
    if not os.path.isfile(path) or not NAME.match(os.path.basename(path)):
        sys.exit(f"Kein Release-Paket: {path}")
    if path.endswith(".exe") and not signcheck.signer(path):
        sys.exit(f"Das Setup hat noch keine gueltige Zertifikat-Signatur: {path}")
    seed = signing_key.load(KEY)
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
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for file in sys.argv[1:]:
        main(file)
