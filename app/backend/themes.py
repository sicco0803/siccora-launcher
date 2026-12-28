"""Launcher designs: every file <folder>/<id>.scdesign (or .css) is a design and is detected automatically.

A .scdesign file is plain CSS text with an info block at the top - the same content as a .css design, the
name just says what it is for. The designs that ship with the launcher stay .css (loaded by <link>).

Two folders:
- ui/themes/ in the program folder: the designs that ship with the launcher (loaded as files).
- <data folder>/themes/ (Windows %LOCALAPPDATA%\\SiccoraLauncher\\themes, Linux
  ~/.local/share/SiccoraLauncher/themes): the user's own designs. Installed from Settings -> Design
  or copied there by hand. Updates never touch this folder. Their CSS is checked (no content from
  the internet) and only loaded while that design is selected.

Each file starts with an info block (guide: ui/themes/DESIGNS.md):

    /* @design
       name:     Sand              name shown in the design list (English)
       name-de:  Sand              optional: name in another language (de, es, fr, it, ja, ko, nl, pl, pt, zh)
       base:     modern            siccora | modern   (take shapes, font and icons from Modern?)
       light:    yes               yes | no           (light colours: enable the light-surface tweaks)
       order:    50                position in the list (smaller = higher up)
       extras:   hero menu         optional: hero = big title image on the home page,
                                             menu = "Always expand menu" switch
       id:       sand              optional: ID of the design, if the file name is something else
       author:   Your name         needed for the catalog
       version:  1.0.0             needed for the catalog, three numbers
       description: Warm and light  optional, also description-de etc.
       min-launcher: 1.2.0         optional: oldest launcher version it works with
    */

Files starting with "_" (e.g. _basis.css) are shared parts, not designs.
"""
import os
import re
import shutil

from . import plat

DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui", "themes")
USER_DIR = os.path.join(plat.data_dir(), "themes")
DEFAULT = "siccora"   # always exists (base look in styles.css), even without its file
PREFERRED = "ember"   # default for new installs and after removing the chosen design (since 2026-12-06)
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,29}$")
BASES = ("siccora", "modern")
EXTRAS = ("hero", "menu")
LANGS = ("de", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "zh")
YES = ("yes", "true", "1", "ja")
MAX_BYTES = 512 * 1024
EXT = ".scdesign"
EXTS = (EXT, ".css")  # .css: written by hand or exported before 1.2.0
VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")

_cache = None


def _parse_info(text):
    """Fields of the info block at the top of the text - or None if there is none."""
    m = re.search(r"/\*\s*@design\b(.*?)\*/", text[:4000], re.S)
    if not m:
        return None
    fields = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip().lower()] = value.strip()
    return fields


def _info(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return _parse_info(f.read(4000))
    except OSError:
        return None


def _entry(theme_id, info, user):
    base = (info.get("base") or "siccora").split()[0].lower()
    try:
        order = int(info.get("order", "100"))
    except ValueError:
        order = 100
    return {
        "id": theme_id,
        "name": (info.get("name") or theme_id)[:40],
        "names": {lang: info["name-" + lang][:40] for lang in LANGS if info.get("name-" + lang)},
        "base": base if base in BASES else "siccora",
        "light": info.get("light", "no").lower() in YES,
        "order": order,
        "extras": [x for x in info.get("extras", "").lower().split() if x in EXTRAS],
        "user": user,
        "author": info.get("author", "")[:60] if user else "",
        "version": info.get("version", "") if VERSION.match(info.get("version", "")) else "",
    }


def details(text):
    """Everything the catalog shows about a design, from its info block: {"id", "name", "names", "version", "author",
    "description", "descriptions", "minLauncher", "light"}. Raises ValueError(field) if something is missing."""
    info = _parse_info(text)
    if info is None:
        raise ValueError("info")

    def clean(key, limit, need=False):
        v = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "", info.get(key, "")).strip()
        if len(v) > limit or (need and not v):
            raise ValueError(key)
        return v
    for key, pattern, need in (("id", ID, True), ("version", VERSION, True), ("min-launcher", VERSION, False)):
        if (info.get(key) or need) and not pattern.match(info.get(key, "")):
            raise ValueError(key)
    return {"id": info["id"], "name": clean("name", 40, True), "version": info["version"], "author": clean("author", 60, True),
            "names": {x: clean("name-" + x, 40) for x in LANGS if info.get("name-" + x)},
            "description": clean("description", 200),
            "descriptions": {x: clean("description-" + x, 200) for x in LANGS if info.get("description-" + x)},
            "minLauncher": info.get("min-launcher", ""), "light": info.get("light", "no").lower() in YES}


def _scan(folder, exts=(".css",)):
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    out, seen = [], set()
    for name in sorted(names, key=lambda n: not n.endswith(EXT)):  # ocean.scdesign wins over an old ocean.css
        theme_id, ext = os.path.splitext(name)
        if ext not in exts or name.startswith("_") or not ID.match(theme_id) or theme_id in seen:
            continue
        path = os.path.join(folder, name)
        if os.path.isfile(path) and os.path.getsize(path) <= MAX_BYTES:
            info = _info(path)
            if info is not None:
                seen.add(theme_id)
                out.append((theme_id, info))
    return out


def available(fresh=False):
    """All designs: [{"id", "name", "names", "base", "light", "order", "extras", "user"}], sorted for the list."""
    global _cache
    if _cache is not None and not fresh:
        return _cache
    found = [_entry(i, info, False) for i, info in _scan(DIR)]
    builtin = {t["id"] for t in found}
    if DEFAULT not in builtin:  # the default design always exists, even without its file
        found.append({"id": DEFAULT, "name": "Siccora (default)", "names": {}, "base": "siccora", "light": False,
                      "order": 0, "extras": [], "user": False})
        builtin.add(DEFAULT)
    # the user's own designs - never under the ID of a design that ships with the launcher
    found += [_entry(i, info, True) for i, info in _scan(USER_DIR, EXTS) if i not in builtin]
    found.sort(key=lambda t: (t["order"], t["name"].lower()))
    _cache = found
    return found


def default_id():
    """The design new users get: Siccora Ember, or the classic look if its file is missing."""
    return PREFERRED if PREFERRED in ids() else DEFAULT


def ids():
    return [t["id"] for t in available()]


# --- Checking user designs ------------------------------------------------------
def _unescape(css):
    """Resolve CSS escapes (\\68ttps -> https) so they can't hide anything from the checks below."""
    def one(m):
        h = m.group(1)
        if h:
            try:
                return chr(int(h, 16)) if 0 < int(h, 16) <= 0x10FFFF else ""
            except ValueError:
                return ""
        return m.group(2)
    return re.sub(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))", one, css, flags=re.S)


REMOTE = re.compile(r"@import|//|\b(?:https?|ftp|wss?|file|blob|javascript|ms-[a-z-]+)\s*:", re.I)
DATA = re.compile(r"\s*data:(?:image|font)/", re.I)  # embedded images/fonts may contain "//" (Base64, SVG namespace)
URL_OPEN = re.compile(r"url\(\s*", re.I)


def _visible(css):
    """The CSS as a browser reads it: without comments, embedded data: images shortened to "data:".
    Character by character, because a comment sign inside a string ("/*") or inside url(/*) is no
    comment - a simple search-and-replace could be tricked into skipping a real web address.
    None if the text uses tricks no honest design needs (escaped letters outside of strings)."""
    out, i, n = [], 0, len(css)
    while i < n:
        c = css[i]
        if css.startswith("/*", i):
            end = css.find("*/", i + 2)
            out.append(" ")
            i = n if end < 0 else end + 2
        elif c in "\"'":
            j = i + 1
            while j < n and css[j] != c and css[j] not in "\n\r\f":  # a line break ends a broken string
                j += 2 if css[j] == "\\" else 1
            text = css[i + 1:min(j, n)]
            out.append(" data: " if DATA.match(text) else f" {_unescape(text)} ")
            i = j + 1 if j < n and css[j] == c else j
        elif c == "\\":
            if i + 1 < n and css[i + 1].isalnum():
                return None  # \75rl( or \url( - hides a url() from this reader
            i += 2
        elif (not (i and (css[i - 1].isalnum() or css[i - 1] in "-_"))  # "my-url(" is something else
              and (m := URL_OPEN.match(css, i))) and (m.end() >= n or css[m.end()] not in "\"'"):
            end = css.find(")", m.end())  # url(...) without quotes: runs to the next ")"
            text = css[m.end():n if end < 0 else end]
            if "\\" in text:
                return None
            out.append("url( data: )" if DATA.match(text) else f"url( {text} )")
            i = n if end < 0 else end + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def check(text, theme_id):
    """None if the CSS may be used as a user design, otherwise an error code."""
    if _parse_info(text) is None:
        return "noinfo"
    plain = _visible(text)
    # content: "//" is only text on the screen (Ember's headings use it) - a bare "//" is no address
    if plain is None or REMOTE.search(re.sub(r"(content\s*:\s+)//(?=\s*[;}])", r"\1", plain)):
        return "remote"  # nothing may be loaded from outside - a design must not report anything anywhere
    if not re.search(r"data-theme\s*=\s*['\"]?\s*" + re.escape(theme_id) + r"\s*['\"\]\s]", plain):
        return "noscope"
    return None


def _read(path):
    """Text of a CSS file - or an error code."""
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return None, "big"
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        return raw.decode("utf-8-sig"), None
    except UnicodeDecodeError:
        return None, "text"
    except OSError:
        return None, "read"


def user_file(theme_id):
    """Path of an installed user design or None."""
    for ext in EXTS:
        path = os.path.join(USER_DIR, theme_id + ext)
        if ID.match(theme_id) and os.path.isfile(path):
            return path
    return None


def css(theme_id):
    """CSS of a user design, checked again on every load (the file may have been changed by hand)."""
    t = next((x for x in available() if x["id"] == theme_id and x["user"]), None)
    if not t:
        return {"error": "missing"}
    text, err = _read(user_file(theme_id) or "")
    if err:
        return {"error": err}
    err = check(text, theme_id)
    return {"error": err, "id": theme_id} if err else {"css": text}


def file_id(path):
    """ID from the file name: "Ocean (1).scdesign" = the same file downloaded twice, "ocean.scdesign.txt" = the form in
    which a design is attached to a catalog submission. None if it is no design file at all."""
    name = re.sub(r"(\.(?:scdesign|css))\.txt$", r"\1", os.path.basename(path or ""), flags=re.I)
    stem, ext = os.path.splitext(name)
    if ext.lower() not in EXTS:
        return None
    return re.sub(r"\s*\(\d+\)$", "", stem).lower()


def install(path, replace=False):
    """Copy a design file into the user's designs folder. {"id"} | {"error": code} | {"exists": id}."""
    theme_id = file_id(path)
    if theme_id is None or not os.path.isfile(path):
        return {"error": "nocss"}
    text, err = _read(path)
    if err:
        return {"error": err}
    theme_id = (_parse_info(text) or {}).get("id") or theme_id  # the ID inside the file is the reliable one
    return store(text, theme_id, replace)


def store(text, theme_id, replace=False):
    """Check the text of a design and save it as <id>.scdesign. Results as in install()."""
    if theme_id.startswith("_") or not ID.match(theme_id):
        return {"error": "name"}
    if theme_id in {t["id"] for t in available(fresh=True) if not t["user"]}:
        return {"error": "reserved", "id": theme_id}
    err = check(text, theme_id)
    if err:
        return {"error": err, "id": theme_id}
    if user_file(theme_id) and not replace:
        return {"exists": theme_id, "name": (_parse_info(text).get("name") or theme_id)[:40]}
    os.makedirs(USER_DIR, exist_ok=True)
    target = os.path.join(USER_DIR, theme_id + EXT)
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, target)
    try:
        os.remove(os.path.join(USER_DIR, theme_id + ".css"))  # same design, older file type
    except OSError:
        pass
    available(fresh=True)
    return {"id": theme_id}


def remove(theme_id):
    """Delete a user design (only those - never one that ships with the launcher)."""
    if not any(t["id"] == theme_id and t["user"] for t in available(fresh=True)):
        return {"error": "missing"}
    try:
        while path := user_file(theme_id):
            os.remove(path)
    except OSError:
        return {"error": "read"}
    available(fresh=True)
    return {"ok": True}


def user_folder():
    """The user's designs folder (created if needed), with a current copy of the guide in it."""
    os.makedirs(USER_DIR, exist_ok=True)
    guide = os.path.join(DIR, "DESIGNS.md")
    copy = os.path.join(USER_DIR, "DESIGNS.md")
    try:
        if os.path.isfile(guide) and (not os.path.isfile(copy) or os.path.getmtime(copy) < os.path.getmtime(guide)):
            shutil.copyfile(guide, copy)
    except OSError:
        pass
    return USER_DIR
