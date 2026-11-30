#!/usr/bin/env bash
# Baut das Linux-Paket: dist/SiccoraLauncher-<Version>-x86_64.AppImage
# Aufruf (aus epic-launcher/):  PYTHON=<python mit Abhaengigkeiten> packaging/build-linux.sh
# Fuer breite Kompatibilitaet auf einem AELTEREN System bauen (offiziell: Ubuntu 22.04, siehe
# .github/workflows/linux-appimage.yml) - ein Paket von einem neueren System laeuft dort nicht.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
VERSION="$(tr -d '\r' < app/main.py | sed -n 's/^APP_VERSION = "\([0-9.]*\)"/\1/p')"
OUT="dist/SiccoraLauncher-${VERSION}-x86_64.AppImage"

# appimagetool (offizielles AppImage-Projekt) - feste Version, Pruefsumme kontrolliert
TOOL_URL="https://github.com/AppImage/appimagetool/releases/download/1.9.0/appimagetool-x86_64.AppImage"
TOOL_SHA256="${APPIMAGETOOL_SHA256:-46fdd785094c7f6e545b61afcfb0f3d98d8eab243f644b4b17698c01d06083d1}"
TOOL="build/appimagetool-x86_64.AppImage"

echo "Baue Siccora Launcher ${VERSION} fuer Linux ..."
"$PY" -m PyInstaller packaging/siccora-linux.spec --noconfirm --clean --distpath dist --workpath build

APPDIR="build/AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib"
cp -a dist/SiccoraLauncher "$APPDIR/usr/lib/siccora-launcher"
cp LICENSE "$APPDIR/usr/lib/siccora-launcher/LICENSE.txt"
cp app/ui/siccora-mark.png "$APPDIR/siccora-launcher.png"
cat > "$APPDIR/siccora-launcher.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Siccora Launcher
Comment=Unreal Engine, Fab and Epic games
Exec=SiccoraLauncher
Icon=siccora-launcher
Categories=Development;Game;
Terminal=false
EOF
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
# Startpunkt im AppImage. GTK und WebKitGTK kommen vom System - fehlen sie, klar sagen, was zu tun ist.
HERE="$(dirname "$(readlink -f "$0")")"
found=""
for d in /usr/lib/x86_64-linux-gnu/girepository-1.0 /usr/lib64/girepository-1.0 /usr/lib/girepository-1.0; do
    [ -f "$d/WebKit2-4.1.typelib" ] && found=1
done
if [ -z "$found" ]; then
    MSG="Siccora Launcher needs WebKitGTK 4.1. Please install it, e.g. on Ubuntu/Mint:\n\nsudo apt install gir1.2-webkit2-4.1"
    if command -v zenity >/dev/null 2>&1; then zenity --error --no-wrap --text="$MSG"; else printf "%b\n" "$MSG" >&2; fi
    exit 1
fi
exec "$HERE/usr/lib/siccora-launcher/SiccoraLauncher" "$@"
EOF
chmod +x "$APPDIR/AppRun"

if [ ! -x "$TOOL" ]; then
    mkdir -p build
    "$PY" -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' "$TOOL_URL" "$TOOL"
    chmod +x "$TOOL"
fi
if [ -n "$TOOL_SHA256" ]; then
    echo "$TOOL_SHA256  $TOOL" | sha256sum -c -
fi
rm -f "$OUT"
APPIMAGE_EXTRACT_AND_RUN=1 ARCH=x86_64 "$TOOL" --no-appstream "$APPDIR" "$OUT"
sha256sum "$OUT"
echo "Fertig: $OUT"
