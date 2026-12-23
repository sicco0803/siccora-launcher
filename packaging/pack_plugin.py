"""Plugin-Ordner zu einer .scplugin-Datei packen (fuer Plugin-Entwickler, z. B. in Build-Skripten).

Aufruf: python pack_plugin.py <plugin-ordner>
Macht dasselbe wie "Plugin-Datei erstellen ..." im Launcher (Entwicklermodus): laesst Entwicklerreste weg,
prueft wie bei der Installation samt Inhaltspruefung, schreibt <id>-<version>.scplugin neben den Ordner
und prueft die fertige Datei noch einmal.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from backend import plugins  # noqa: E402


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    try:
        r = plugins.pack_prepare(sys.argv[1], None)
        for w in r["warnings"]:
            print("Warnung:", w)
        if r["changes"] != "ok":
            print("Hinweis: changes.json", "enthaelt Fehler" if r["changes"] == "invalid" else f"nennt keine Aenderungen zu {r['manifest']['version']}")
        if r["skippedCount"]:
            print("Weggelassen:", ", ".join(r["skipped"]))
        out = plugins.pack_write(r["token"], None)
    except plugins.PluginError as e:
        print("Fehler:", e)
        return 1
    print(f"OK: {out['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
