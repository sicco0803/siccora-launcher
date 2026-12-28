"""Startparameter aus Epics Angaben sind fertige Windows-Befehlszeilen. Ohne Abhaengigkeiten, auch fuer lgd_run.py."""
import re


def split(line):
    """In einzelne Angaben teilen, wie Windows-Programme es tun: "\\" ist ein gewoehnliches Zeichen (Ordner\\Datei.uproject),
    ausser vor einem Anfuehrungszeichen; Anfuehrungszeichen halten Leerzeichen zusammen (-a="b c")."""
    out, word, quoted = [], None, False
    for slashes, char in re.findall(r'(\\*)([^\\]|$)', line or "", re.S):
        if char == '"':
            word = (word or "") + "\\" * (len(slashes) // 2)
            if len(slashes) % 2:
                word += '"'
            else:
                quoted = not quoted
            continue
        if slashes:
            word = (word or "") + slashes
        if char and (quoted or char not in " \t\r\n"):
            word = (word or "") + char
        elif word is not None:
            out.append(word)
            word = None
    return out
