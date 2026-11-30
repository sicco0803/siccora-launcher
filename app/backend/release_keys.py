"""Oeffentliche Schluessel von Siccora Studio fuer Launcher-Updates unter Linux.

Unter Windows prueft der Launcher die Code-Signatur (Certum). Fuer das AppImage gibt es
keine solche Signatur - dort muss jedes Update eine Ed25519-Signatur (.sig) haben, die zu
einem dieser Schluessel passt. Es ist derselbe Schluessel wie fuer offizielle Plugins
(packaging/plugin_sign.py), der private Teil liegt nur verschluesselt auf Mikes PC.
Kennung = erste 16 Zeichen von SHA-256 des Schluessels.
"""
TRUSTED = {
    "ac92b7dcdcbe65e5": "b499d7b6c03acb04df9044398ac9a097047eb41d1dc78917dff901476ebbd413",  # Siccora Studio
}


def message(name, sha256_hex):
    """Was signiert wird: Zweck, Dateiname und Pruefsumme (nichts davon laesst sich umdeuten)."""
    return f"siccora-appimage-v1\n{name}\n{sha256_hex.lower()}".encode("utf-8")
