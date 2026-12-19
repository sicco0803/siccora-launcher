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

# Bauumgebung muss den festgeschriebenen Versionen entsprechen. Ein Paket mit neuerem PyGObject (>= 3.51) startet auf
# Mint/aelterem Ubuntu nicht: es verlangt libgirepository-2.0 (so passiert am 12.12.2026)
"$PY" - packaging/requirements-linux.txt <<'EOF'
import sys
from importlib.metadata import PackageNotFoundError, version
wrong = []
for line in open(sys.argv[1], encoding="utf-8"):
    name, _, want = line.strip().partition("==")
    want = want.split(" ")[0]  # dahinter folgen die Pruefsummen
    if want and not name.startswith(("#", "--")):
        try:
            got = version(name)
        except PackageNotFoundError:
            got = "fehlt"
        if got != want:
            wrong.append(f"  {name}: erwartet {want}, installiert {got}")
if wrong:
    sys.exit("Bauumgebung weicht von packaging/requirements-linux.txt ab:\n" + "\n".join(wrong))
EOF

# Siccora Core (Rust) nur in Testversionen: SICCORA_WITH_CORE=1. Veroeffentlichte Versionen kommen ohne ihn,
# bis er Legendary ganz ersetzt (core-rs/PLAN.md). --locked: genau die Bausteine aus Cargo.lock, mit Pruefsummen
if [ "${SICCORA_WITH_CORE:-}" = "1" ]; then
    RUSTFLAGS="--remap-path-prefix=$HOME=~ --remap-path-prefix=$PWD=." cargo build --release --locked --manifest-path core-rs/Cargo.toml
else
    echo "Ohne Siccora Core (Legendary prueft und laedt)"
fi

echo "Baue Siccora Launcher ${VERSION} fuer Linux ..."
"$PY" -m PyInstaller packaging/siccora-linux.spec --noconfirm --clean --distpath dist --workpath build

# Kein Teil darf eine neuere glibc verlangen als die des aeltesten unterstuetzten Systems (Ubuntu 22.04 / Mint 21)
MAX_GLIBC="2.35"
NEED="$(find dist/SiccoraLauncher -type f \( -name '*.so*' -o -name SiccoraLauncher -o -name siccora-core \) -exec objdump -T {} + 2>/dev/null |
    grep -o 'GLIBC_[0-9][0-9.]*' | sed 's/GLIBC_//' | sort -uV | tail -1)"
if [ -z "$NEED" ] || [ "$(printf '%s\n%s\n' "$NEED" "$MAX_GLIBC" | sort -V | tail -1)" != "$MAX_GLIBC" ]; then
    echo "Abbruch: Das Paket verlangt glibc '${NEED}', erlaubt ist hoechstens ${MAX_GLIBC}. Auf Ubuntu 22.04 bauen." >&2
    exit 1
fi
echo "glibc: hoechstens ${NEED} noetig"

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
# Startpunkt im AppImage. Ob GTK/WebKitGTK vorhanden sind, prueft der Launcher selbst beim Start
# (backend/linux_check.py: Hinweisfenster mit dem passenden Befehl fuer die jeweilige Distribution).
HERE="$(dirname "$(readlink -f "$0")")"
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
