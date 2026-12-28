"""Linux: vor dem Start pruefen, ob das System alles mitbringt, was der Launcher braucht.

GTK und WebKitGTK liefert das AppImage bewusst nicht mit (siehe packaging/siccora-linux.spec) -
fehlen sie, startete der Launcher frueher einfach nicht, ohne jede Meldung. Jetzt bekommt der
Nutzer ein kurzes Fenster: was fehlt und mit welchem Befehl er es auf seinem System installiert.

Bewusst eigenstaendig (eigene Uebersetzungen, keine anderen Module): es muss auch dann laufen,
wenn sonst fast nichts geht.
"""
import json
import os
import shutil
import subprocess
import sys

# Bestandteil -> Paketname je Systemfamilie
PACKAGES = {
    "gi": {"arch": "gobject-introspection-runtime", "debian": "libgirepository-1.0-1",
           "fedora": "gobject-introspection", "suse": "libgirepository-1_0-1"},
    "gtk": {"arch": "gtk3", "debian": "gir1.2-gtk-3.0", "fedora": "gtk3", "suse": "typelib-1_0-Gtk-3_0"},
    "webkit": {"arch": "webkit2gtk-4.1", "debian": "gir1.2-webkit2-4.1", "fedora": "webkit2gtk4.1",
               "suse": "typelib-1_0-WebKit2-4_1"},
}
NAMES = {"gi": "GObject Introspection", "gtk": "GTK 3", "webkit": "WebKitGTK 4.1"}
INSTALL = {"arch": "sudo pacman -S --needed {pkgs}", "debian": "sudo apt install {pkgs}", "fedora": "sudo dnf install {pkgs}",
           "suse": "sudo zypper install {pkgs}"}

TEXTS = {
    "de": ("Siccora Launcher kann nicht starten",
           "Auf diesem System fehlt: {missing}.",
           "Installiere es im Terminal mit diesem Befehl und starte den Launcher danach neu:",
           "Installiere es über die Paketverwaltung deines Systems und starte den Launcher danach neu."),
    "en": ("Siccora Launcher cannot start",
           "This system is missing: {missing}.",
           "Install it in a terminal with this command, then start the launcher again:",
           "Install it with your system's package manager, then start the launcher again."),
    "fr": ("Siccora Launcher ne peut pas démarrer",
           "Il manque sur ce système : {missing}.",
           "Installe-le dans un terminal avec cette commande, puis relance le launcher :",
           "Installe-le avec le gestionnaire de paquets de ton système, puis relance le launcher."),
    "es": ("Siccora Launcher no puede iniciarse",
           "Falta en este sistema: {missing}.",
           "Instálalo en una terminal con este comando y luego vuelve a iniciar el launcher:",
           "Instálalo con el gestor de paquetes de tu sistema y luego vuelve a iniciar el launcher."),
    "it": ("Siccora Launcher non può avviarsi",
           "Su questo sistema manca: {missing}.",
           "Installalo in un terminale con questo comando, poi riavvia il launcher:",
           "Installalo con il gestore pacchetti del tuo sistema, poi riavvia il launcher."),
    "pl": ("Siccora Launcher nie może się uruchomić",
           "W tym systemie brakuje: {missing}.",
           "Zainstaluj to w terminalu tym poleceniem, a potem uruchom launcher ponownie:",
           "Zainstaluj to menedżerem pakietów swojego systemu, a potem uruchom launcher ponownie."),
    "pt": ("O Siccora Launcher não consegue iniciar",
           "Falta neste sistema: {missing}.",
           "Instale pelo terminal com este comando e depois inicie o launcher de novo:",
           "Instale pelo gerenciador de pacotes do seu sistema e depois inicie o launcher de novo."),
    "nl": ("Siccora Launcher kan niet starten",
           "Op dit systeem ontbreekt: {missing}.",
           "Installeer het in een terminal met deze opdracht en start de launcher daarna opnieuw:",
           "Installeer het met het pakketbeheer van je systeem en start de launcher daarna opnieuw."),
    "zh": ("Siccora Launcher 无法启动",
           "此系统缺少：{missing}。",
           "请在终端中使用以下命令安装，然后重新启动启动器：",
           "请通过系统的软件包管理器安装，然后重新启动启动器。"),
    "ja": ("Siccora Launcherを起動できません",
           "このシステムに不足しているもの：{missing}",
           "ターミナルで次のコマンドを実行してインストールし、ランチャーを再起動してください：",
           "システムのパッケージマネージャーでインストールし、ランチャーを再起動してください。"),
    "ko": ("Siccora Launcher를 시작할 수 없습니다",
           "이 시스템에 없는 항목: {missing}",
           "터미널에서 다음 명령으로 설치한 다음 런처를 다시 시작하세요:",
           "시스템의 패키지 관리자로 설치한 다음 런처를 다시 시작하세요."),
}


# Das Paket selbst passt nicht zum System (auf einem neueren System gebaut) - Pakete nachinstallieren hilft dann nicht
BROKEN = {
    "de": "Diese Launcher-Datei passt nicht zu deinem System. Du musst nichts installieren, die Datei wurde für ein neueres "
          "System gebaut. Bitte melde den Fehler mit dieser Zeile:",
    "en": "This launcher file does not fit your system. You don't need to install anything, the file was built for a newer "
          "system. Please report the problem with this line:",
    "fr": "Ce fichier du launcher ne convient pas à ton système. Tu n'as rien à installer, le fichier a été créé pour un "
          "système plus récent. Signale le problème avec cette ligne :",
    "es": "Este archivo del launcher no es compatible con tu sistema. No tienes que instalar nada, el archivo se creó para un "
          "sistema más reciente. Informa del problema con esta línea:",
    "it": "Questo file del launcher non è adatto al tuo sistema. Non devi installare nulla, il file è stato creato per un "
          "sistema più recente. Segnala il problema con questa riga:",
    "pl": "Ten plik launchera nie pasuje do twojego systemu. Nie musisz nic instalować, plik powstał dla nowszego systemu. "
          "Zgłoś problem, podając ten wiersz:",
    "pt": "Este arquivo do launcher não é compatível com o seu sistema. Você não precisa instalar nada, o arquivo foi criado "
          "para um sistema mais recente. Informe o problema com esta linha:",
    "nl": "Dit launcherbestand past niet bij je systeem. Je hoeft niets te installeren, het bestand is gemaakt voor een nieuwer "
          "systeem. Meld het probleem met deze regel:",
    "zh": "此启动器文件与你的系统不兼容。你无需安装任何内容，该文件是为更新的系统构建的。请附上以下这行内容报告问题：",
    "ja": "このランチャーのファイルはお使いのシステムに対応していません。何もインストールする必要はありません。このファイルは、より新しいシステム向けに"
          "作成されています。次の行を添えて問題を報告してください：",
    "ko": "이 런처 파일은 사용 중인 시스템과 맞지 않습니다. 아무것도 설치할 필요가 없습니다. 이 파일은 더 새로운 시스템용으로 만들어졌습니다. 다음 줄과 함께 "
          "문제를 신고해 주세요:",
}
# libgirepository-1.0 liegt im Paket; wird etwas anderes verlangt, wurde mit falschen Versionen gebaut
BROKEN_SIGNS = ("GLIBC_", "GLIBCXX_", "undefined symbol", "libgirepository-2.0")

DETAILS = []  # genaue Fehlermeldungen - fuers Terminal, bei "broken" auch im Fenster


def missing():
    """Fehlende Bestandteile in Startreihenfolge: [] = alles da."""
    try:
        import gi
    except (ImportError, OSError) as e:  # PyGObject ist dabei, aber Systembibliotheken fehlen evtl.
        DETAILS.append(f"gi: {e}")
        if any(sign in str(e) for sign in BROKEN_SIGNS):
            return ["broken"]
        return ["gi", "gtk", "webkit"]
    out = []
    for key, ns, ver in (("gtk", "Gtk", "3.0"), ("webkit", "WebKit2", "4.1")):
        try:
            gi.require_version(ns, ver)
            __import__("gi.repository." + ns)
        except (ImportError, ValueError, OSError) as e:
            DETAILS.append(f"{ns}: {e}")
            text = str(e)
            # Fehlt nicht GTK/WebKit selbst, sondern Introspektionsdaten, die sie brauchen (z. B. xlib-2.0
            # auf Arch ohne gobject-introspection-runtime), ist das der fehlende Teil
            if "Typelib file for namespace" in text and f"'{ns}'" not in text:
                key = "gi"
            if key not in out:
                out.append(key)
    if "gtk" in out and "webkit" not in out:  # WebKit ohne GTK geht nicht - beides nennen
        out.append("webkit")
    if "gi" in out and "webkit" not in out:  # ob WebKit da ist, laesst sich dann nicht pruefen - mit nennen
        out.append("webkit")
    return sorted(out, key=["gi", "gtk", "webkit"].index)


def family(os_release="/etc/os-release"):
    """arch | debian | fedora | suse | None - aus ID und ID_LIKE (CachyOS, Mint, Pop!_OS ... ueber ID_LIKE)."""
    fields = {}
    try:
        with open(os_release, encoding="utf-8", errors="replace") as f:
            for line in f:
                key, _, value = line.strip().partition("=")
                fields[key] = value.strip().strip('"').lower()
    except OSError:
        return None
    for ident in [fields.get("ID", "")] + fields.get("ID_LIKE", "").split():
        if ident in ("arch", "archlinux"):
            return "arch"
        if ident in ("debian", "ubuntu"):
            return "debian"
        if ident in ("fedora", "rhel", "centos"):
            return "fedora"
        if ident == "suse" or ident.startswith("opensuse"):
            return "suse"
    return None


def _language():
    """Sprache aus den Launcher-Einstellungen, sonst die des Systems."""
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    try:
        with open(os.path.join(base, "SiccoraLauncher", "settings.json"), encoding="utf-8") as f:
            lang = json.load(f).get("language")
        if lang in TEXTS:
            return lang
    except (OSError, ValueError, AttributeError):
        pass
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        lang = (os.environ.get(var) or "")[:2].lower()
        if lang:
            return lang if lang in TEXTS else "en"
    return "en"


def message(keys, fam, lang="en"):
    """(Titel, Text, Befehl oder None)."""
    title, what, how_cmd, how_generic = TEXTS.get(lang, TEXTS["en"])
    if "broken" in keys:
        return title, BROKEN.get(lang, BROKEN["en"]) + "\n\n" + "\n".join(DETAILS), None
    text = what.format(missing=", ".join(NAMES[k] for k in keys))
    if fam in INSTALL:
        cmd = INSTALL[fam].format(pkgs=" ".join(dict.fromkeys(PACKAGES[k][fam] for k in keys)))
        return title, text + "\n\n" + how_cmd, cmd
    return title, text + "\n\n" + how_generic, None


def _gtk_dialog(title, full):
    """GTK-Fenster in einem eigenen Kindprozess: stuerzt GTK ab (halbes System), geht es mit dem
    naechsten Weg weiter statt dass der Hinweis still verschwindet. True = Fenster wurde gezeigt."""
    try:
        pid = os.fork()
    except OSError:
        return False
    if pid == 0:
        code = 1
        try:
            from gi.repository import Gtk
            # Im Paket fehlen PyGObjects "overrides", die GTK sonst beim Import starten - selbst starten
            started = Gtk.init_check(sys.argv[:1])
            if (started[0] if isinstance(started, tuple) else started):
                # nur GTK-Eigenschaften, keine overrides-Hilfsfunktionen (format_secondary_text gibt es ohne sie nicht)
                dlg = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE, text=title,
                                        secondary_text=full)
                for child in dlg.get_message_area().get_children():
                    if isinstance(child, Gtk.Label):
                        child.set_selectable(True)  # Befehl zum Kopieren markierbar
                dlg.set_title("Siccora Launcher")
                dlg.run()
                dlg.destroy()
                code = 0
            else:
                print("  (GTK: Start nicht moeglich)", file=sys.stderr, flush=True)
        except Exception as e:  # noqa: BLE001 - dann eben ueber ein Systemwerkzeug
            print(f"  (GTK: {e!r})", file=sys.stderr, flush=True)
        os._exit(code)
    try:
        _, status = os.waitpid(pid, 0)
    except OSError:
        return False
    return os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0


def _show(title, text, cmd, gtk_ok):
    full = text + ("\n\n" + cmd if cmd else "")
    details = "".join(f"\n  ({d})" for d in DETAILS)
    print(f"{title}\n{full}\n{details}", file=sys.stderr, flush=True)  # im Terminal immer sichtbar
    if gtk_ok and _gtk_dialog(title, full):
        return
    # Ohne GTK: Dialogwerkzeuge (KDE/GNOME), sonst eine Desktop-Benachrichtigung - gdbus gehoert zu GLib
    # und ist praktisch ueberall da, auch wo kdialog/zenity/notify-send fehlen
    notify = ["call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path",
              "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.Notify",
              "Siccora Launcher", "0", "dialog-error", title, full, "[]", "{'urgency': <byte 2>}", "0"]
    for tool, args in (("kdialog", ["--title", title, "--error", full]),
                       ("zenity", ["--error", "--no-markup", "--title", title, "--text", full]),
                       ("notify-send", ["-u", "critical", title, full]),
                       ("gdbus", notify)):
        path = shutil.which(tool)
        if path:
            try:
                subprocess.run([path] + args, check=False, timeout=600)
                return
            except (OSError, subprocess.SubprocessError):
                continue


def ensure():
    """True = alles da. Sonst Hinweis zeigen und False (der Launcher beendet sich dann)."""
    keys = missing()
    if not keys:
        return True
    _show(*message(keys, family(), _language()), gtk_ok="gtk" not in keys and "broken" not in keys)
    return False
