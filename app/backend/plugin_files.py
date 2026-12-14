"""Plugin-Recht "folder" (experimentell): Arbeiten in einem Ordner, den der Nutzer selbst waehlt.

- Das Plugin bekommt nur eine Kennung und den Ordnernamen, nie den vollen Pfad.
- Alles bleibt innerhalb des Ordners (auch ueber Verknuepfungen/Junctions hinweg geprueft).
- Nur Dateitypen, die das Plugin im Steckbrief angemeldet hat - und nur aus einer sicheren
  Liste (Bilder, Text, Audio, 3D). Programme/Skripte sind nie moeglich.
- Versteckte Ordner und Dateien (.git, .vscode ...) sind tabu: dort liegen Einstellungen, die andere Programme ausfuehren.
- Ueberschreiben verschiebt das Original in den Papierkorb - nichts geht endgueltig verloren.
- Die Freigabe gilt bis zum Schliessen des Launchers.
Bilder skaliert der Launcher selbst (Pillow, Lanczos - wie das Aufloesungs-Tool), damit keine
grossen Datenmengen durch die Sandbox muessen.
"""
import base64
import io
import os
import re
import secrets as _secrets
import threading

from . import image_ops, plugins
from .epic import DATA_DIR
from .i18n import tr
from .projects import _recycle

MAX_READ = 20 * 1024 * 1024
MAX_WRITE = 200 * 1024 * 1024
MAX_LIST = 5000
MAX_SIDE = 16384
IMAGE_IN = {"png", "jpg", "jpeg", "webp", "bmp", "tga", "tif", "tiff", "gif"}
IMAGE_OUT = {"png": ("PNG", {"compress_level": 6}), "jpg": ("JPEG", {"quality": 95, "subsampling": 0}),
             "jpeg": ("JPEG", {"quality": 95, "subsampling": 0}), "webp": ("WEBP", {"lossless": True, "exact": True, "quality": 100, "method": 4}),
             "tga": ("TGA", {}), "tif": ("TIFF", {"compression": "tiff_deflate"}), "tiff": ("TIFF", {"compression": "tiff_deflate"}),
             "bmp": ("BMP", {})}

_grants = {}  # pid -> {kennung: echter Pfad}
_lock = threading.Lock()


def _err(text, **kw):
    return plugins.PluginError(tr(text, **kw))


# Linux: Systemordner und Programme. /home, /media, /mnt und /run/media bleiben erlaubt
# (dort liegen Nutzerdaten und weitere Laufwerke); deren Wurzeln sperrt grant().
_LINUX_SYSTEM = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/libx32", "/lost+found",
                 "/opt", "/proc", "/root", "/run", "/sbin", "/snap", "/srv", "/sys", "/tmp", "/usr", "/var")


def _forbidden_roots():
    env = os.environ.get
    if os.name != "nt":
        roots = list(_LINUX_SYSTEM) + [DATA_DIR]
        return [os.path.realpath(r) for r in roots if r]
    roots = [env("SystemRoot", r"C:\Windows"), env("ProgramFiles", r"C:\Program Files"),
             env("ProgramFiles(x86)", r"C:\Program Files (x86)"), env("ProgramData", r"C:\ProgramData"),
             env("LOCALAPPDATA"), env("APPDATA"), os.path.join(os.path.expanduser("~"), "AppData"), DATA_DIR]
    return [os.path.realpath(r) for r in roots if r]


def _linux_hidden(real):
    """Linux: versteckte Ordner im Benutzerordner (.config, .local, .ssh, .mozilla …) enthalten
    Einstellungen, Schluessel und Programme - wie AppData unter Windows."""
    home = os.path.realpath(os.path.expanduser("~"))
    try:
        if os.path.commonpath([real, home]) != home:
            return False
    except ValueError:
        return False
    return any(part.startswith(".") for part in os.path.relpath(real, home).split(os.sep) if part != ".")


def _dot(path):
    """Liegt der Pfad in einem versteckten Ordner oder ist selbst einer (.git, .vscode, .idea ...)?"""
    return any(part.startswith(".") and part not in (".", "..") for part in path.replace("\\", "/").split("/"))


def _check_place(path):
    """Gemeinsame Pruefung fuer freigegebene Ordner und Dateien. Gibt den echten Pfad zurueck."""
    if not isinstance(path, str) or path.startswith(("\\\\", "//")):
        raise _err("Netzwerkordner können nicht freigegeben werden.")
    real = os.path.realpath(path)
    for root in _forbidden_roots():
        try:
            if os.path.commonpath([real, root]) == root:
                if os.name != "nt":
                    raise _err("Dieser Ordner gehört zum System, zu Programmen oder zum Launcher und wird nicht freigegeben.")
                raise _err("Dieser Ordner gehört zu Windows, zu Programmen oder zum Launcher und wird nicht freigegeben.")
        except ValueError:
            pass  # anderes Laufwerk
    if os.name != "nt" and (real == "/" or _linux_hidden(real)):
        raise _err("Dieser Ordner gehört zum System, zu Programmen oder zum Launcher und wird nicht freigegeben.")
    return real


def grant(pid, path):
    """Vom Nutzer gewaehlten Ordner freigeben. Gibt Kennung und Namen zurueck."""
    perm = _perm(pid)
    real = _check_place(path)
    if not os.path.isdir(real):
        raise _err("Ordner nicht gefunden.")
    if _dot(real):
        raise _err("Versteckte Ordner (z. B. .git oder .vscode) werden nicht freigegeben.")
    home = os.path.realpath(os.path.expanduser("~"))
    if os.path.dirname(real) == real or real == home or os.path.ismount(real)             or real in ("/home", "/media", "/mnt", "/run/media") or os.path.dirname(real) in ("/media", "/run/media"):
        raise _err("Bitte einen Unterordner wählen – ganze Laufwerke oder dein Benutzerordner werden nicht freigegeben.")
    with _lock:
        mine = _grants.setdefault(pid, {})
        # derselbe Ordner noch einmal: dieselbe Kennung, damit das Plugin ihn wiedererkennt
        gid = next((k for k, v in mine.items() if v == real), None) or _secrets.token_hex(6)
        mine[gid] = real
    return {"id": gid, "name": os.path.basename(real) or real, "access": perm["access"]}


_OUT_SUB = re.compile(r"^_[A-Za-z0-9_-]{1,30}$")


def grant_files(pid, paths, out_sub=None):
    """Vom Nutzer gewaehlte Einzeldateien freigeben - nur zum LESEN, nur diese Dateien.
    Mit out_sub (z. B. "_resized") und Schreibrecht wird zusaetzlich genau dieser Unterordner
    neben den Dateien freigegeben (wird angelegt) - fuer die Ergebnisse."""
    perm = _perm(pid)
    if not isinstance(paths, (list, tuple)) or not paths or len(paths) > MAX_LIST:
        raise _err("Ungültige Auswahl.")
    files = {}
    for p in paths:
        real = _check_place(p)
        if not os.path.isfile(real):
            raise _err("Datei nicht gefunden: {name}", name=os.path.basename(str(p)))
        _type_ok(perm, real)
        name, n = os.path.basename(real), 1
        while name in files:  # gleiche Namen aus verschiedenen Ordnern unterscheiden
            n += 1
            stem, ext = os.path.splitext(os.path.basename(real))
            name = f"{stem} ({n}){ext}"
        files[name] = real
    gid = _secrets.token_hex(6)
    with _lock:
        _grants.setdefault(pid, {})[gid] = {"files": files}
    out = {"id": gid, "files": [{"path": k, "dir": False, "size": os.path.getsize(v)} for k, v in files.items()],
           "output": None}
    if out_sub is not None:
        if perm["access"] != "readwrite" or not isinstance(out_sub, str) or not _OUT_SUB.match(out_sub):
            raise _err("Ungültiger Ausgabe-Ordner.")
        target = os.path.join(os.path.dirname(next(iter(files.values()))), out_sub)
        os.makedirs(target, exist_ok=True)
        out["output"] = grant(pid, target)
    return out


def release(pid, gid):
    """Eine Freigabe zurueckgeben (z. B. beim Leeren der Liste)."""
    with _lock:
        _grants.get(pid, {}).pop(gid, None)
    return True


def revoke_all(pid=None):
    with _lock:
        if pid is None:
            _grants.clear()
        else:
            _grants.pop(pid, None)


def _perm(pid):
    e = plugins.active_entry(pid)
    perm = (e or {}).get("permissions", {}).get("folder")
    if not perm:
        raise _err("Dieses Plugin hat kein Recht auf Ordnerzugriff.")
    return perm


def _resolve(pid, gid, rel, allow_root=False):
    base = _grants.get(pid, {}).get(gid) if isinstance(gid, str) else None
    if not base:
        raise _err("Dieser Ordner ist nicht (mehr) freigegeben – bitte neu auswählen.")
    if isinstance(base, dict):  # Einzeldateien: nur genau diese, nur lesen
        if allow_root and rel in ("", None):
            return None, None
        full = base["files"].get(rel) if isinstance(rel, str) else None
        if not full:
            raise _err("Diese Datei ist nicht freigegeben: {name}", name=str(rel)[:120])
        return None, full
    if rel in ("", None) and allow_root:
        return base, base
    clean = plugins._clean_rel(rel)
    if not clean:
        raise _err("Ungültiger Dateiname: {name}", name=str(rel)[:120])
    full = os.path.realpath(os.path.join(base, *clean.split("/")))
    # _dot nach realpath: erfasst auch Windows-Kurznamen (VSCODE~1) und Verknuepfungen
    if os.path.commonpath([full, base]) != base or _dot(clean) or _dot(os.path.relpath(full, base)):
        raise _err("Ungültiger Dateiname: {name}", name=clean)
    return base, full


def _ext(path):
    return os.path.splitext(path)[1].lower().lstrip(".")


def _type_ok(perm, path):
    if _ext(path) not in perm["types"]:
        raise _err("Dieser Dateityp ist für das Plugin nicht freigegeben: {name}", name=os.path.basename(path))


def _rel(base, full):
    return os.path.relpath(full, base).replace("\\", "/")


def _is_link(path):
    return os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def list_files(pid, gid, sub="", recursive=False):
    perm = _perm(pid)
    base, start = _resolve(pid, gid, sub, allow_root=True)
    if base is None:  # Einzeldateien
        files = _grants[pid][gid]["files"]
        return {"items": [{"path": k, "dir": False, "size": os.path.getsize(v), "mtime": int(os.path.getmtime(v))}
                          for k, v in files.items() if os.path.isfile(v)], "truncated": False}
    if not os.path.isdir(start):
        raise _err("Ordner nicht gefunden.")
    out = []
    depth0 = start.count(os.sep)
    for dirpath, dirs, files in os.walk(start):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not _is_link(os.path.join(dirpath, d)))
        if not recursive:  # nur diese Ebene: Unterordner nennen, nicht betreten
            out += [{"path": _rel(base, os.path.join(dirpath, d)), "dir": True} for d in dirs]
            dirs[:] = []
        elif dirpath.count(os.sep) - depth0 >= 6:  # nicht endlos tief
            dirs[:] = []
        for f in sorted(files):
            full = os.path.join(dirpath, f)
            if f.startswith(".") or _ext(f) not in perm["types"] or _is_link(full):
                continue
            try:
                st = os.stat(full)
            except OSError:
                continue
            out.append({"path": _rel(base, full), "dir": False, "size": st.st_size, "mtime": int(st.st_mtime)})
            if len(out) >= MAX_LIST:
                return {"items": out, "truncated": True}
    return {"items": out, "truncated": False}


def read(pid, gid, rel):
    perm = _perm(pid)
    _, full = _resolve(pid, gid, rel)
    _type_ok(perm, full)
    if not os.path.isfile(full):
        raise _err("Datei nicht gefunden: {name}", name=rel)
    if os.path.getsize(full) > MAX_READ:
        raise _err("Die Datei ist zu groß zum Lesen (höchstens 20 MB).")
    with open(full, "rb") as f:
        return {"base64": base64.b64encode(f.read()).decode()}


def _prepare_target(pid, gid, rel, overwrite, unique=False):
    """Ziel pruefen. Gibt (voller Pfad, relativer Pfad) zurueck.
    Vorhandenes Ziel: mit unique -> freien Namen waehlen (name_1, name_2 ... wie das Aufloesungs-Tool),
    mit overwrite -> Original wandert in _write_atomic in den Papierkorb, sonst Fehler."""
    perm = _perm(pid)
    if perm["access"] != "readwrite":
        raise _err("Dieses Plugin darf im Ordner nur lesen.")
    base, full = _resolve(pid, gid, rel)
    if base is None:
        raise _err("Einzeln freigegebene Dateien dürfen nur gelesen werden.")
    _type_ok(perm, full)
    if os.path.isdir(full):
        raise _err("Dort liegt ein Ordner: {name}", name=rel)
    if os.path.exists(full) and unique:
        stem, ext = os.path.splitext(rel)
        n = 1
        while os.path.exists(full):
            rel = f"{stem}_{n}{ext}"
            base, full = _resolve(pid, gid, rel)
            n += 1
    elif os.path.exists(full) and not overwrite:
        raise _err("Die Datei gibt es schon: {name}", name=rel)
    parent = os.path.dirname(full)
    os.makedirs(parent, exist_ok=True)
    if os.path.commonpath([os.path.realpath(parent), base]) != base:  # nach dem Anlegen nochmal
        raise _err("Ungültiger Dateiname: {name}", name=rel)
    return full, rel


def _write_atomic(full, data_fn):
    """Erst die neue Datei vollstaendig schreiben, dann das Original in den Papierkorb, dann tauschen.
    Geht unterwegs etwas schief, bleibt das Original unangetastet."""
    tmp = full + ".siccora-tmp"
    try:
        data_fn(tmp)
        if os.path.exists(full) and not _recycle(full):
            raise _err("Die vorhandene Datei konnte nicht in den Papierkorb verschoben werden: {name}",
                       name=os.path.basename(full))
        os.replace(tmp, full)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def write(pid, gid, rel, b64, overwrite=False):
    if not isinstance(b64, str) or len(b64) > MAX_WRITE * 4 // 3 + 4:
        raise _err("Die Datei ist zu groß (höchstens 200 MB).")
    try:
        data = base64.b64decode(b64, validate=True)
    except ValueError:
        raise _err("Ungültige Daten.") from None
    full, rel = _prepare_target(pid, gid, rel, overwrite is True, overwrite == "unique")

    def put(tmp):
        with open(tmp, "wb") as f:
            f.write(data)
    _write_atomic(full, put)
    return {"path": rel, "size": len(data)}


# --- Bilder: vom Launcher erledigt (Pillow) ---------------------------------
def _open_image(pid, gid, rel):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = MAX_SIDE * MAX_SIDE  # grosse Texturen ja, Bild-Bomben nein
    perm = _perm(pid)
    _, full = _resolve(pid, gid, rel)
    _type_ok(perm, full)
    if _ext(full) not in IMAGE_IN:
        raise _err("Kein unterstütztes Bildformat: {name}", name=rel)
    try:
        return Image.open(full)
    except FileNotFoundError:
        raise _err("Datei nicht gefunden: {name}", name=rel) from None
    except Exception as e:
        raise _err("Bild kann nicht gelesen werden: {name} ({msg})", name=rel, msg=type(e).__name__) from None


def image_info(pid, gid, rel):
    with _open_image(pid, gid, rel) as im:
        return {"width": im.width, "height": im.height, "mode": im.mode, "format": im.format, "bits": image_ops.bits(im)}


def image_thumb(pid, gid, rel, size=128):
    size = max(16, min(512, int(size or 128)))
    with _open_image(pid, gid, rel) as im:
        im.draft("RGB", (size, size))
        im = image_ops.prepare(im)
        if im.mode in ("I", "F"):  # 16 Bit/Gleitkomma: fuer die Vorschau auf 8 Bit herunterrechnen
            im = im.point(lambda v: v / 256).convert("L")
        if im.mode not in ("RGB", "RGBA", "L", "LA"):
            im = im.convert("RGBA")
        im.thumbnail((size, size))
        buf = io.BytesIO()
        im.save(buf, "PNG")
    return {"base64": base64.b64encode(buf.getvalue()).decode(), "type": "image/png"}


def image_resize(pid, gid, src, dst, opts, dst_gid=None):
    """Bild aus Freigabe gid skalieren und nach dst schreiben - in derselben Freigabe oder in dst_gid
    (z. B. Einzeldatei -> Ausgabe-Ordner). Beide Freigaben muss der Nutzer erteilt haben."""
    opts = opts if isinstance(opts, dict) else {}
    try:
        w, h = int(opts.get("width")), int(opts.get("height"))
    except (TypeError, ValueError):
        raise _err("Ungültige Zielgröße.") from None
    if not (1 <= w <= MAX_SIDE and 1 <= h <= MAX_SIDE):
        raise _err("Die Zielgröße muss zwischen 1 und {max} Pixeln liegen.", max=MAX_SIDE)
    out_ext = _ext(dst)
    if out_ext not in IMAGE_OUT:
        raise _err("Kein unterstütztes Bildformat: {name}", name=dst)
    fmt, params = IMAGE_OUT[out_ext]
    flag = lambda name: opts.get(name) is True  # noqa: E731
    with _open_image(pid, gid, src) as im:
        src_bits, colour16 = image_ops.bits(im), image_ops.png16_mode(im)
        sixteen = im.mode.startswith("I;16")
        if not (colour16 and fmt == "PNG"):
            im = image_ops.prepare(im)
            im.load()
            out = image_ops.resize(im, (w, h), flag("separateAlpha"), flag("normal"), flag("wrap"))
            out = image_ops.for_format(out, fmt, sixteen)
            bits = 16 if out.mode.startswith("I") else 8

            def write_to(tmp):
                out.save(tmp, format=fmt, **params)
    if colour16 and fmt == "PNG":
        planes = image_ops.resize16(lambda: _open_image(pid, gid, src), (w, h), flag("normal"), flag("wrap"))
        bits = 16

        def write_to(tmp):
            image_ops.save_png16(planes, tmp)
    path, size = save_result(pid, dst_gid or gid, dst, opts, write_to)
    return {"path": path, "width": w, "height": h, "size": size, "bits": bits, "sourceBits": src_bits}


def save_result(pid, gid, dst, opts, write_to):
    """Ergebnis in eine Freigabe schreiben (Rechte, Typ, Name werden geprueft). -> (Name, Groesse)"""
    full, rel = _prepare_target(pid, gid, dst, bool(opts.get("overwrite")), bool(opts.get("unique")))
    _write_atomic(full, write_to)
    return rel, os.path.getsize(full)
