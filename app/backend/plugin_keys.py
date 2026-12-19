"""Oeffentliche Schluessel fuer offizielle Plugins (Siccora Studio).

Ein Plugin gilt nur dann als "offiziell", wenn seine signature.json mit einem dieser Schluessel
gueltig ist. Kennung = erste 16 Zeichen von SHA-256 des Schluessels. Mehrere Eintraege erlauben
einen spaeteren Schluesselwechsel. Eintraege setzt packaging/plugin_sign.py keygen.
"""
TRUSTED = {
    "ac92b7dcdcbe65e5": "b499d7b6c03acb04df9044398ac9a097047eb41d1dc78917dff901476ebbd413",  # Siccora Studio
    "cf914d095320d562": "74a30b63f22051278d5495290a5b621adef8bbf8e65b92ac68cc5e3f818c23aa",  # Siccora Studio (Reserve)
}

# Schluessel fuer die Plugin-Liste im Katalog ("automatisch geprueft"). Er darf auf dem Pruef-Server
# liegen (GitHub Actions) - deshalb kann er nur diese Stufe vergeben; "von Siccora geprueft" braucht
# zusaetzlich eine Signatur mit einem Schluessel aus TRUSTED. Eintraege setzt packaging/catalog_tool.py keygen.
CATALOG_KEYS = {
    "f6610b403789f989": "528ff976a6582771e47fd90849f3306041b5ea4626197b00a055c1d36c3259ca",  # Katalog
}
