"""Weitere gemerkte Epic-Konten (Konto wechseln).

Das aktive Konto steht wie bisher in Legendarys user.json. Hier liegen nur die anderen - nie im Klartext:
unter Windows mit DPAPI verschluesselt (nur dieser Windows-Benutzer kann es lesen), unter Linux im
Schluesselbund des Systems. Es sind Anmeldedaten von Epic (Tokens), nie Passwoerter.
"""
import json
import os

from . import plugins
from .epic import DATA_DIR

PATH = os.path.join(DATA_DIR, "accounts.bin")
_KEYRING_ID = "siccora:accounts"  # Doppelpunkt: so kann kein Plugin heissen
_ENTROPY = b"SiccoraLauncher-epic-accounts"


def load():
    """{account_id: {"name": Anzeigename, "data": Anmeldedaten}}"""
    if os.name != "nt":
        data = plugins._keyring_load(_KEYRING_ID)
    else:
        try:
            with open(PATH, "rb") as f:
                data = json.loads(plugins._dpapi(f.read(), False, _ENTROPY).decode())
        except (OSError, ValueError):
            return {}
    return data if isinstance(data, dict) else {}


def _save(data):
    if os.name != "nt":
        return plugins._keyring_save(_KEYRING_ID, data)
    if not data:
        try:
            os.remove(PATH)
        except FileNotFoundError:
            pass
        return
    os.makedirs(DATA_DIR, exist_ok=True)
    blob = plugins._dpapi(json.dumps(data).encode(), True, _ENTROPY)
    with open(PATH + ".tmp", "wb") as f:
        f.write(blob)
    os.replace(PATH + ".tmp", PATH)


def remember(userdata):
    """Konto merken bzw. seine Anmeldung auffrischen."""
    data = load()
    data[userdata["account_id"]] = {"name": userdata.get("displayName") or "Epic", "data": dict(userdata)}
    _save(data)


def forget(account_id):
    data = load()
    if data.pop(account_id, None) is not None:
        _save(data)
