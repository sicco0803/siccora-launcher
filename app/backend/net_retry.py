"""Epic-Anfragen bei kurzen Verbindungsabbruechen automatisch wiederholen.

Gemessen bei einem Tester (20.12.2026): "Remote end closed connection without response" fuenfmal an
einem Tag - Update-Suche, Update-Vorschau und der Start eines DevKit-Updates scheiterten jeweils beim
ersten Abbruch. Legendarys Sitzungen haben keine Wiederholungen; hier bekommen beide (angemeldet und
anonym) bis zu 3 Wiederholungen mit kurzer Pause (ca. 0 / 2 / 4 s).

Nur Lese-Anfragen (GET/HEAD) - eine Anmeldung (POST) wird nie doppelt geschickt.
Die eigentlichen Datei-Downloads haben in Legendary eigene Wiederholungen und bleiben unberuehrt.
So frueh wie moeglich importieren (gleich nach no_wmi); mehrfacher Import schadet nicht.
"""
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

RETRY = Retry(total=3, connect=3, read=3, status=0, other=0, backoff_factor=1.0,
              allowed_methods=frozenset({"GET", "HEAD"}), raise_on_status=False)


def mount(session, pool=16):
    adapter = HTTPAdapter(pool_maxsize=pool, max_retries=RETRY)
    session.mount("https://", adapter)
    session.mount("http://", adapter)


def _install():
    from legendary.api import egs

    if getattr(egs.EPCAPI.__init__, "_siccora_retry", False):
        return
    original = egs.EPCAPI.__init__

    def __init__(self, *args, **kwargs):
        original(self, *args, **kwargs)
        for name in ("session", "unauth_session"):
            if getattr(self, name, None) is not None:
                mount(getattr(self, name))

    __init__._siccora_retry = True
    egs.EPCAPI.__init__ = __init__


try:
    _install()
except ImportError:  # ohne Legendary (z. B. reine Werkzeug-Aufrufe) gibt es nichts zu tun
    pass
