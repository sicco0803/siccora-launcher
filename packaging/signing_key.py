"""Der Signierschluessel von Siccora Studio: laden, mit Passwort schuetzen, sichern (nur auf Mikes PC).

Auf dem PC doppelt verschluesselt: innen mit dem Passwort (scrypt + AES-256-GCM), aussen mit Windows-DPAPI.
So reicht weder eine Kopie der Datei noch ein Programm, das unter Mikes Konto laeuft - es braucht das Passwort.
(Ein Programm, das Tastatureingaben mitliest, haelt auch das nicht auf.)
Das Passwort wird nur hier im Fenster abgefragt: nie als Argument, Umgebungsvariable oder in einer Datei.
"""
import getpass
import hashlib
import json
import os
import secrets
import sys

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app")
if APP not in sys.path:
    sys.path.insert(0, APP)
from backend import ed25519, plugins  # noqa: E402

KEY = os.path.join(os.path.expanduser("~"), ".siccora", "plugin-signing-key.bin")
MIN_PASSWORD = 12
KDF = {"n": 2 ** 17, "r": 8, "p": 1}  # rund 130 MB Speicher je Versuch - bremst das Durchprobieren
_cache = {}  # ein Programmlauf fragt nur einmal, auch wenn er viele Dateien signiert


class WrongPassword(Exception):
    pass


def kid(seed):
    return hashlib.sha256(ed25519.public_key(seed)).hexdigest()[:16]


def ask(prompt):
    if not (sys.stdin and sys.stdin.isatty()):
        sys.exit("Das Passwort laesst sich nur in einem eigenen Terminal-Fenster eingeben. Nichts geaendert.")
    return getpass.getpass(prompt)


def ask_new():
    """Neues Passwort, zweimal eingegeben."""
    while True:
        password = ask(f"Neues Passwort (mindestens {MIN_PASSWORD} Zeichen, wird nicht angezeigt): ")
        if len(password) < MIN_PASSWORD or len(set(password)) < 5:
            print("Zu kurz oder zu einfach. Tipp: vier bis fuenf zufaellige Woerter.")
        elif ask("Noch einmal zur Kontrolle: ") != password:
            print("Die beiden Eingaben sind verschieden. Bitte noch einmal.")
        else:
            return password


def _derive(password, salt, n, r, p):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=256 * 1024 * 1024, dklen=32)


def _head(box):
    """Unverschluesselte Angaben, deren Aenderung beim Oeffnen auffaellt."""
    return json.dumps([box[k] for k in ("v", "kid", "n", "r", "p", "salt")]).encode()


def seal(seed, password):
    from Cryptodome.Cipher import AES
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    box = {"v": 2, "kid": kid(seed), **KDF, "salt": salt.hex(), "nonce": nonce.hex()}
    cipher = AES.new(_derive(password, salt, **KDF), AES.MODE_GCM, nonce=nonce)
    cipher.update(_head(box))
    data, tag = cipher.encrypt_and_digest(seed)
    return {**box, "data": data.hex(), "tag": tag.hex()}


def unseal(box, password):
    from Cryptodome.Cipher import AES
    if box.get("v") != 2 or {k: box.get(k) for k in KDF} != KDF:  # nie mit schwaecheren oder riesigen Werten rechnen
        sys.exit("Unbekanntes Schluesselformat.")
    cipher = AES.new(_derive(password, bytes.fromhex(box["salt"]), **KDF), AES.MODE_GCM, nonce=bytes.fromhex(box["nonce"]))
    cipher.update(_head(box))
    try:
        seed = cipher.decrypt_and_verify(bytes.fromhex(box["data"]), bytes.fromhex(box["tag"]))
    except ValueError:
        raise WrongPassword from None
    if len(seed) != 32 or kid(seed) != box["kid"]:
        sys.exit("Der Schluessel passt nicht zu seiner Kennung.")
    return seed


def open_box(box):
    for left in (2, 1, 0):
        try:
            return unseal(box, ask(f"Passwort fuer den Schluessel {box['kid']} (wird nicht angezeigt): "))
        except WrongPassword:
            print("Falsches Passwort." + (f" Noch {left} Versuch(e)." if left else ""))
    sys.exit("Abgebrochen, nichts signiert.")


def _read(path):
    """-> (Schluessel, None) beim alten Format ohne Passwort, sonst (None, verschluesselte Angaben)"""
    with open(path, "rb") as f:
        raw = plugins._dpapi(f.read(), False)
    if len(raw) == 32:
        return raw, None
    return None, json.loads(raw)


def is_protected(path=None):
    return _read(path or KEY)[1] is not None


def load(path=None):
    path = path or KEY
    if not os.path.isfile(path):
        sys.exit("Kein Signierschluessel gefunden. Sicherung einspielen: python plugin_sign.py restore <datei>")
    if path not in _cache:
        seed, box = _read(path)
        if box is None:
            print("Hinweis: Der Schluessel hat noch kein Passwort. Einrichten: python plugin_sign.py einrichten")
        _cache[path] = seed or open_box(box)
    return _cache[path]


def _write(path, data):
    """Erst vollstaendig daneben schreiben, dann tauschen - ein Abbruch laesst die alte Datei heil."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".neu"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def store(seed, password, path=None):
    """Mit Passwort auf dem PC ablegen. Vor dem Tauschen wird geprueft, dass es sich wieder oeffnen laesst."""
    path = path or KEY
    data = plugins._dpapi(json.dumps(seal(seed, password)).encode(), True)
    if unseal(json.loads(plugins._dpapi(data, False)), password) != seed:
        sys.exit("Kontrolle fehlgeschlagen, nichts geaendert.")
    _write(path, data)
    _cache.pop(path, None)


def write_backup(seed, password, target):
    """Sicherungsdatei mit Passwort (ohne DPAPI, damit sie auf jedem PC geht)."""
    text = "SICCORA SIGNING KEY - mit Passwort geschuetzt, nur offline aufbewahren\n" + json.dumps(seal(seed, password)) + "\n"
    _write(target, text.encode("utf-8"))


def read_backup(source):
    """Sicherungsdatei lesen: neue mit Passwort oder alte ohne. Gibt den Schluessel zurueck."""
    try:
        with open(source, encoding="utf-8-sig") as f:
            last = [line.strip() for line in f.read(10000).splitlines() if line.strip()][-1]
        if not last.startswith("{"):
            seed = bytes.fromhex(last)
            if len(seed) == 32:
                return seed
            raise ValueError
        box = json.loads(last)
        if not all(isinstance(box.get(k), str) for k in ("kid", "salt", "nonce", "data", "tag")):
            raise ValueError
    except (OSError, ValueError, IndexError):
        sys.exit("Das ist keine gueltige Sicherungsdatei.")
    return open_box(box)
