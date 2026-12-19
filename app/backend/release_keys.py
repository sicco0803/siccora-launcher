"""Oeffentliche Schluessel von Siccora Studio fuer Launcher-Updates.

Jedes Update braucht eine Ed25519-Signatur (<Name>.sig), die zu einem dieser Schluessel passt -
unter Windows zusaetzlich zur Code-Signatur (Certum), unter Linux ist sie die einzige. Es ist
derselbe Schluessel wie fuer offizielle Plugins (packaging/plugin_sign.py), der private Teil
liegt nur mit Passwort verschluesselt auf Mikes PC.
Kennung = erste 16 Zeichen von SHA-256 des Schluessels.
"""
TRUSTED = {
    "ac92b7dcdcbe65e5": "b499d7b6c03acb04df9044398ac9a097047eb41d1dc78917dff901476ebbd413",  # Siccora Studio
    "cf914d095320d562": "74a30b63f22051278d5495290a5b621adef8bbf8e65b92ac68cc5e3f818c23aa",  # Siccora Studio (Reserve)
}


def message(name, sha256_hex):
    """Was signiert wird: Zweck, Dateiname und Pruefsumme (nichts davon laesst sich umdeuten)."""
    purpose = "siccora-setup-v1" if name.endswith(".exe") else "siccora-appimage-v1"
    return f"{purpose}\n{name}\n{sha256_hex.lower()}".encode("utf-8")
