"""Bilder skalieren (Pillow, Lanczos) - so, dass auch Spiel-Texturen heil bleiben.

Besonderheiten gegenueber einem einfachen im.resize():
- separate: Alpha ist eine eigene Maske (Rauheit, Blaetter ...). Pillow rechnet RGBA sonst mit
  vormultipliziertem Alpha - die Farbe unter Alpha 0 waere danach schwarz.
- normal:   Normal Maps: Vektoren nach dem Skalieren wieder auf Laenge 1 bringen.
- wrap:     kachelbare Texturen: am Rand mit der gegenueberliegenden Seite rechnen.
- 16-Bit-Farbe (PNG): Pillow kann das nicht und macht still 8 Bit daraus. Hier werden oberes und
  unteres Byte getrennt gelesen, gerechnet und als 16-Bit-PNG geschrieben.
"""
import math
import struct
import zlib

from PIL import Image, ImageChops, ImageMath

PNG16 = {"RGB;16B": ("RGB", "RGB;16L"), "RGBA;16B": ("RGBA", "RGBA;16L")}


def png16_mode(im):
    """"RGB"/"RGBA", wenn die (noch nicht geladene) Datei ein PNG mit 16 Bit je Farbkanal ist, sonst None."""
    if im.format != "PNG" or not getattr(im, "tile", None):
        return None
    args = im.tile[0][3]
    raw = args if isinstance(args, str) else args[0] if args else ""
    return PNG16.get(raw, (None,))[0]


def bits(im):
    """Bit je Kanal laut Datei (vor dem Laden aufrufen)."""
    if im.mode.startswith("I") or png16_mode(im):
        return 16
    if im.mode == "F":
        return 32
    if im.format == "TIFF":
        depth = getattr(im, "tag_v2", {}).get(258) or (8,)
        return max(depth) if isinstance(depth, tuple) else int(depth)
    return 8


def prepare(im):
    """Modi so anpassen, dass Lanczos sauber arbeitet."""
    if im.mode in ("P", "LA", "PA"):
        return im.convert("RGBA")
    if im.mode in ("CMYK", "YCbCr", "LAB", "HSV"):
        return im.convert("RGB")
    if im.mode == "1":
        return im.convert("L")
    if im.mode.startswith("I;16"):
        return im.convert("I")  # ohne Verlust weiterrechnen
    return im


def pad_wrap(im, p):
    """Rand der Breite p mit der jeweils gegenueberliegenden Seite fuellen (p <= Bildgroesse)."""
    w, h = im.size
    out = Image.new(im.mode, (w + 2 * p, h + 2 * p))
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            out.paste(im, (p + i * w, p + j * h))
    return out


def pad_edge(im, p):
    """Rand der Breite p mit den Randpixeln fuellen."""
    w, h = im.size
    wide = Image.new(im.mode, (w + 2 * p, h))
    wide.paste(im.crop((0, 0, 1, h)).resize((p, h), Image.NEAREST), (0, 0))
    wide.paste(im.crop((w - 1, 0, w, h)).resize((p, h), Image.NEAREST), (p + w, 0))
    wide.paste(im, (p, 0))
    out = Image.new(im.mode, (w + 2 * p, h + 2 * p))
    out.paste(wide.crop((0, 0, w + 2 * p, 1)).resize((w + 2 * p, p), Image.NEAREST), (0, 0))
    out.paste(wide.crop((0, h - 1, w + 2 * p, h)).resize((w + 2 * p, p), Image.NEAREST), (0, p + h))
    out.paste(wide, (0, p))
    return out


def lanczos(im, size, wrap=False):
    if im.size == tuple(size):
        return im.copy()
    if not wrap:
        return im.resize(size, Image.LANCZOS)
    w, h = im.size
    reach = 3 * max(1.0, w / size[0], h / size[1])  # so weit greift Lanczos ueber den Rand
    p = min(math.ceil(reach) + 1, w, h)
    return pad_wrap(im, p).resize(size, Image.LANCZOS, box=(p, p, p + w, p + h))


def _normalize(planes, top):
    """Drei Gleitkomma-Ebenen (0..top) als Vektoren auf Laenge 1 bringen."""
    half = top / 2
    vec = [ImageMath.lambda_eval(lambda a: a["v"] / half - 1.0, v=p) for p in planes]
    length = ImageMath.lambda_eval(
        lambda a: a["max"]((a["x"] * a["x"] + a["y"] * a["y"] + a["z"] * a["z"]) ** 0.5, 1e-6), x=vec[0], y=vec[1], z=vec[2])
    return [ImageMath.lambda_eval(lambda a: (a["v"] / a["n"] + 1.0) * half, v=v, n=length) for v in vec]


def _to_l(plane):
    return ImageMath.lambda_eval(lambda a: a["convert"](a["min"](a["max"](a["v"] + 0.5, 0), 255), "L"), v=plane)


def resize(im, size, separate=False, normal=False, wrap=False):
    """Vorbereitetes 8-Bit- oder Graustufenbild (siehe prepare) skalieren."""
    if normal and im.mode in ("RGB", "RGBA"):
        bands = im.split()
        rgb = _normalize([lanczos(b.convert("F"), size, wrap) for b in bands[:3]], 255)
        return Image.merge(im.mode, [_to_l(b) for b in rgb] + [lanczos(b, size, wrap) for b in bands[3:]])
    if separate and im.mode == "RGBA":
        return Image.merge("RGBA", [lanczos(b, size, wrap) for b in im.split()])
    return lanczos(im, size, wrap)


# --- 16 Bit je Farbkanal ----------------------------------------------------
def resize16(opener, size, normal=False, wrap=False):
    """16-Bit-Farb-PNG skalieren. opener() oeffnet die Datei neu. -> Liste von Ebenen ("I", 0..65535)"""
    with opener() as im:
        mode = png16_mode(im)
        im.load()
        high = im.split()
    with opener() as im:  # dieselben Daten, aber das untere Byte lesen
        tile = im.tile[0]
        args = PNG16[tile[3] if isinstance(tile[3], str) else tile[3][0]][1]
        im.tile = [type(tile)(*tile[:3], args)] if hasattr(tile, "_fields") else [(*tile[:3], args)]
        im.load()
        low = im.split()
    planes = []
    for hi, lo in zip(high, low):
        full = ImageMath.lambda_eval(lambda a: a["float"](a["h"]) * 256 + a["float"](a["l"]), h=hi, l=lo)
        planes.append(lanczos(full, size, wrap))
    if normal:
        planes[:3] = _normalize(planes[:3], 65535)
    assert len(planes) == len(mode)
    return [ImageMath.lambda_eval(lambda a: a["int"](a["min"](a["max"](a["v"] + 0.5, 0), 65535)), v=p) for p in planes]


def save_png16(planes, path):
    """Ebenen ("I", 0..65535) als PNG mit 16 Bit je Kanal schreiben (RGB oder RGBA)."""
    w, h = planes[0].size
    n = len(planes)
    raw = bytearray(w * h * n * 2)
    for c, p in enumerate(planes):
        hi = ImageMath.lambda_eval(lambda a: a["convert"](a["v"] / 256, "L"), v=p)
        lo = ImageMath.lambda_eval(lambda a: a["convert"](a["v"] % 256, "L"), v=p)
        raw[c * 2::n * 2] = hi.tobytes()
        raw[c * 2 + 1::n * 2] = lo.tobytes()
    stride = w * n * 2
    rows = Image.frombytes("L", (stride, h), bytes(raw))
    del raw
    above = Image.new("L", (stride, h))
    above.paste(rows, (0, 1))
    data = ImageChops.subtract_modulo(rows, above).tobytes()  # PNG-Filter "Up": packt deutlich besser
    del rows, above

    def chunk(f, kind, body):
        f.write(struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body)))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        chunk(f, b"IHDR", struct.pack(">IIBBBBB", w, h, 16, 2 if n == 3 else 6, 0, 0, 0))
        z = zlib.compressobj(6)
        buf = bytearray()
        for y in range(h):
            buf += z.compress(b"\x02" + data[y * stride:(y + 1) * stride])
            if len(buf) > 1 << 20:
                chunk(f, b"IDAT", bytes(buf))
                buf.clear()
        chunk(f, b"IDAT", bytes(buf) + z.flush())
        chunk(f, b"IEND", b"")


def for_format(out, fmt, sixteen):
    """Fertiges Bild an das Zielformat anpassen."""
    if sixteen and fmt in ("PNG", "TIFF"):
        return out.convert("I;16")  # begrenzt Lanczos-Ueberschwinger selbst auf 0..65535
    if out.mode == "I":  # Format kann kein 16 Bit -> 8 Bit
        return out.point(lambda v: v / 256).convert("L")
    if out.mode == "F" and fmt != "TIFF":
        return out.convert("L")
    if fmt in ("JPEG", "BMP") and out.mode in ("RGBA", "LA", "P"):
        return out.convert("RGB")
    return out
