"""Liste der Installationen (installed.json) ohne Legendary fuehren. Format und Sperre sind dieselben, damit beide
Motoren nebeneinander funktionieren. Der Launcher nutzt es noch nicht (core-rs/PLAN.md, Schritt 4)."""
import json
import os

from filelock import FileLock, Timeout

from .epic import write_json


class Busy(Exception):
    """Gerade laeuft eine Installation - Legendary sperrt die Liste so lange"""


def entry(info, game, folder, tags, platform="Windows", old=None):
    """Eintrag einer fertigen Installation. info: Ausgabe von "siccora-core manifest info <liste> --tags ...",
    game: Epics Angaben zum Programm (Legendarys metadata/<app>.json), old: bisheriger Eintrag"""
    attributes = game["metadata"].get("customAttributes") or {}
    flag = lambda name, default: (attributes.get(name) or {}).get("value", default).lower() == "true"  # noqa: E731
    old = old or {}
    return {
        "app_name": game["app_name"], "title": game["app_title"], "version": info["version"], "platform": platform,
        "install_path": folder, "install_size": info["installSize"], "install_tags": tags or [],
        "executable": info["exe"], "launch_parameters": info["command"], "base_urls": game["base_urls"],
        "prereq_info": info["prereq"], "uninstaller": info["uninstaller"], "manifest_path": None,
        "can_run_offline": flag("CanRunOffline", "true"), "requires_ot": flag("OwnershipToken", "false"),
        "is_dlc": bool(game["metadata"].get("mainGameItem")), "is_preloaded": False, "needs_verification": False,
        "egl_guid": old.get("egl_guid") or "", "save_path": old.get("save_path"),
    }


def change(folder, app, new):
    """Eintrag setzen, None = entfernen. folder: Legendarys Datenordner"""
    path = os.path.join(folder, "installed.json")
    try:
        with FileLock(path + ".lock", timeout=5):
            try:
                with open(path, encoding="utf-8") as f:
                    apps = json.load(f)
            except FileNotFoundError:
                apps = {}
            if new is None:
                apps.pop(app, None)
            else:
                apps[app] = new
            write_json(path, apps, indent=2, sort_keys=True)
    except Timeout:
        raise Busy from None
