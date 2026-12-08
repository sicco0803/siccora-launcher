"""Windows: Pythons WMI-Abfrage abschalten (vor allem anderen importieren).

Legendary fragt beim Laden platform.system() - Python 3.12 befragt dafuer WMI in einem Hilfs-Thread.
Antwortet WMI nicht binnen 100 ms (langsamer PC, viele Download-Prozesse starten zugleich), gibt Python
auf, der Thread laeuft aber mit ungueltigem Speicher weiter und schliesst ein FREMDES Handle. Verdacht
(nicht bewiesen): daher "Das Handle ist ungueltig" / "Zugriff verweigert" in den Download-Prozessen.
Ohne _wmi kommen dieselben Angaben aus sys.getwindowsversion()."""
import sys

if sys.platform == "win32":
    sys.modules["_wmi"] = None
    import platform

    def _no_wmi(*_args):
        raise OSError("not supported")

    def _ver(system="", release="", version="", *_args, **_kw):
        # Pythons Ersatzweg startet sonst "cmd /c ver" - je Download-Prozess ein kurz aufblitzendes Fenster
        return "Microsoft Windows", release, "%d.%d.%d" % sys.getwindowsversion().platform_version

    platform._wmi_query, platform._syscmd_ver = _no_wmi, _ver
