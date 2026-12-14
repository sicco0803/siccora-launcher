"""Uebersetzungen der Meldungen aus dem Hintergrund (Gegenstueck zu ui/i18n.js).

Der deutsche Text ist der Schluessel; fehlt eine Uebersetzung, gilt Englisch.
Je Sprache eine Datei lang_xx.py. Platzhalter: tr("{n} Dateien", n=3).
"""
from . import lang_es, lang_fr, lang_it, lang_nl, lang_pl, lang_pt

_lang = "de"

EN = {
    # Auftragsarten
    "Installieren": "Install",
    "Update": "Update",
    "Deinstallieren": "Uninstall",
    "Reparieren": "Verify",
    "Fab-Asset": "Fab asset",
    "Zum Projekt hinzufügen": "Add to project",
    "In Engine installieren": "Install to engine",
    "Projekt erstellen": "Create project",
    "Komponenten ändern": "Change components",

    "Projekt nicht gefunden.": "Project not found.",

    "Bestätigung passt nicht zum Projektnamen.": "Confirmation does not match the project name.",
    "Nur reine Unreal-Engine-Projekte können gelöscht werden – keine DevKit- oder ModKit-Projekte.":
        "Only plain Unreal Engine projects can be deleted – no DevKit or ModKit projects.",
    "Das Projekt liegt direkt auf einem Laufwerk.": "The project is located directly on a drive.",
    "Das Projekt liegt in oder um eine installierte Engine, ein DevKit oder ein Spiel.":
        "The project is located inside or around an installed engine, DevKit or game.",
    "Der Projektordner ist ein geschützter Windows-Ordner.": "The project folder is a protected Windows folder.",
    "Der Projektordner enthält eine Engine.": "The project folder contains an engine.",
    "Der Ordner sieht nicht wie ein Unreal-Projekt aus (kein Content- oder Config-Ordner).":
        "The folder does not look like an Unreal project (no Content or Config folder).",
    "Im Projektordner liegen weitere Projekte – zum Schutz wird nicht gelöscht.":
        "The project folder contains other projects – not deleted for safety.",
    "Das Projekt ist gerade geöffnet oder Dateien sind gesperrt – bitte den Editor schließen.":
        "The project is open or files are locked – please close the editor.",
    "Löschen abgebrochen oder fehlgeschlagen.": "Deletion was cancelled or failed.",

    "Bereite Prüfung vor …": "Preparing verification …",
    "Prüfe Dateien …": "Verifying files …",
    "Prüfung fertig – alles in Ordnung.": "Verification done – everything is fine.",
    "Prüfung fertig – lade defekte und fehlende Dateien neu …": "Verification done – re-downloading damaged and missing files …",
    "Lädt defekte und fehlende Dateien neu …": "Re-downloading damaged and missing files …",
    "Fertig – alle {n} Dateien sind in Ordnung.": "Done – all {n} files are fine.",
    "Fertig – {bad} von {n} Dateien waren defekt oder fehlten und wurden neu geladen.":
        "Done – {bad} of {n} files were damaged or missing and have been re-downloaded.",

    "Startprogramm nicht gefunden.": "Launch executable not found.",

    "Die Asset-Version passt nicht zur Engine des Ziels.": "The asset version does not match the target engine.",

    "Asset nicht gefunden.": "Asset not found.",
    "Der Ordner gehört zu einer installierten Engine oder einem DevKit.": "The folder belongs to an installed engine or DevKit.",
    "Das Asset wird gerade verwendet. Warte, bis der Auftrag fertig ist.": "The asset is in use. Wait until the job has finished.",
    "Der Epic Launcher läuft gerade. Bitte schließen, er könnte diesen Ordner benutzen.":
        "The Epic Games Launcher is running. Please close it, it might be using this folder.",
    "Dateien sind gerade in Benutzung oder der Zugriff ist nicht erlaubt.": "Files are in use or access is not allowed.",
    "Der Ordner konnte nicht vollständig gelöscht werden.": "The folder could not be deleted completely.",

    "Diese Version ist derzeit nicht ladbar. Epic bietet sie nicht mehr an.": "This version cannot be downloaded right now. Epic no longer offers it.",

    "Spiel konnte nicht gestartet werden: {msg}": "The game could not be started: {msg}",

    "Ungültiges Tempolimit.": "Invalid speed limit.",

    # Komponenten
    "Bitte Optionen neu öffnen.": "Please reopen the options.",
    "Keine Änderung ausgewählt.": "No change selected.",
    "Nicht genug Speicherplatz.": "Not enough disk space.",
    "Komponenten-Auswahl konnte nicht gespeichert werden.": "Component selection could not be saved.",
    "Entferne abgewählte Komponenten …": "Removing deselected components …",
    "Entfernen der Komponenten fehlgeschlagen.": "Removing the components failed.",
    "Fertig – {n} Dateien abgewählter Komponenten entfernt ({size} GB frei).":
        "Done – {n} files of deselected components removed ({size} GB freed).",

    # Fortschritt
    "Wartet …": "Queued …",
    "Bereite Download vor …": "Preparing download …",
    "Lädt herunter …": "Downloading …",
    "Setze fort – {n} Dateien waren schon fertig …": "Resuming – {n} files were already done …",
    "Schließe Installation ab …": "Finishing installation …",
    "Übernehme Installation aus dem Epic Launcher …": "Taking over installation from the Epic Launcher …",
    "Melde Stand an den Epic Launcher …": "Reporting new state to the Epic Launcher …",
    "Entferne Dateien …": "Removing files …",
    "Kopiere ins Ziel …": "Copying to target …",
    "Fertig.": "Done.",
    "Fertig: {copied} Dateien kopiert.": "Done: {copied} files copied.",
    "Fertig: {copied} Dateien kopiert, {skipped} vorhandene übersprungen.": "Done: {copied} files copied, {skipped} existing skipped.",
    "Bereits aktuell – nichts zu tun.": "Already up to date – nothing to do.",
    "Fertig: {copied} Dateien aus Epics Vault-Cache kopiert.": "Done: {copied} files copied from Epic’s vault cache.",
    "Fertig: {copied} Dateien aus Epics Vault-Cache kopiert, {skipped} vorhandene übersprungen.":
        "Done: {copied} files copied from Epic’s vault cache, {skipped} existing skipped.",
    "Fertig: {copied} Dateien aus behaltenem Asset kopiert.": "Done: {copied} files copied from kept asset.",
    "Fertig: {copied} Dateien aus behaltenem Asset kopiert, {skipped} vorhandene übersprungen.":
        "Done: {copied} files copied from kept asset, {skipped} existing skipped.",

    # Pause / Abbrechen
    "Pausiert – mit „Fortsetzen“ geht es an derselben Stelle weiter.": "Paused – “Resume” continues where it left off.",
    "Beim Schließen angehalten – mit „Fortsetzen“ geht es weiter.": "Stopped when closing – “Resume” continues.",
    "Beim letzten Beenden angehalten – mit „Fortsetzen“ geht es weiter.": "Stopped at last exit – “Resume” continues.",
    "Abgebrochen.": "Cancelled.",
    "Abgebrochen – Zwischendateien gelöscht.": "Cancelled – temporary files deleted.",
    "Abgebrochen – halbfertige Installation gelöscht.": "Cancelled – partial installation deleted.",
    "Abgebrochen – die Installation ist evtl. unvollständig. Bitte später „Update“ oder „Prüfen“ ausführen.":
        "Cancelled – the installation may be incomplete. Please run “Update” or “Verify” later.",
    "Nichts zu pausieren.": "Nothing to pause.",
    "Nichts fortzusetzen.": "Nothing to resume.",
    "Nichts abzubrechen.": "Nothing to cancel.",
    "Entfernen lässt sich nicht pausieren.": "Removing cannot be paused.",
    "Entfernen läuft bereits und lässt sich nicht mehr abbrechen.": "Removal is already running and can no longer be cancelled.",
    "{title} ist bereits in der Liste (ggf. pausiert – dort fortsetzen).": "{title} is already in the list (possibly paused – resume it there).",

    # Fehler
    "Übernahme aus dem Epic Launcher fehlgeschlagen.": "Taking over from the Epic Launcher failed.",
    "Unbekannter Fehler – siehe Protokoll.": "Unknown error – see log.",
    "Download fehlgeschlagen.": "Download failed.",
    "Ein anderes Programm installiert gerade mit Legendary (z. B. eine zweite Launcher-Instanz oder Heroic). "
    "Bitte warten, bis es fertig ist, und dann erneut versuchen.":
        "Another program is currently installing with Legendary (e.g. a second launcher instance or Heroic). "
        "Please wait until it has finished, then try again.",
    "Kein Code im Text gefunden.": "No code found in the text.",
    "Epic hat den Code abgelehnt - vermutlich abgelaufen. Bitte neu holen.": "Epic rejected the code – probably expired. Please get a new one.",
    "Eintrag nicht in der Bibliothek gefunden.": "Entry not found in the library.",
    "Eintrag nicht in der Bibliothek - bitte einmal „Aktualisieren“.": "Entry not in the library – please “Refresh” once.",
    "Nicht installiert.": "Not installed.",
    "UnrealEditor.exe nicht gefunden.": "UnrealEditor.exe not found.",
    "Asset nicht gefunden.": "Asset not found.",
    "Asset nicht in der Fab-Bibliothek gefunden.": "Asset not found in the Fab library.",
    "Zielordner existiert nicht.": "Target folder does not exist.",
    "Diese Version ist nicht direkt ladbar – bitte über das Fab-Plugin im Editor holen.":
        "This version cannot be downloaded directly – please get it via the Fab plugin in the editor.",
    "Ungültiger Pfad in der Dateiliste: {rel}": "Invalid path in file list: {rel}",
    "Unbekannte Asset-Art: {kind}": "Unknown asset type: {kind}",
    "Dateiliste der installierten Version nicht gefunden - Vorschau nicht möglich.":
        "File list of the installed version not found – preview not possible.",

    # Fenster
    "Downloads laufen noch": "Downloads still running",
    "Beim Schließen wird der Download pausiert. Nach dem nächsten Start kannst du ihn unter „Downloads“ an derselben Stelle fortsetzen.\n\nTrotzdem schließen?":
        "Closing will pause the download. After the next start you can resume it under “Downloads” where it left off.\n\nClose anyway?",
    "Store - {name}": "Store - {name}",
    "Mit Epic anmelden": "Sign in with Epic",
    "Unreal-Projekt": "Unreal project",

    # Einstellungen
    "Unbekannte Sprache.": "Unknown language.",
    "Ordner existiert nicht oder ist ein Netzwerkpfad.": "Folder does not exist or is a network path.",
    "Ungültige Anzahl Verbindungen.": "Invalid number of connections.",
    "Das ist der Vault-Cache des Epic Launchers – bitte einen eigenen Ordner wählen.":
        "This is the Epic Launcher's vault cache – please choose a separate folder.",
    "Siccora Launcher öffnen": "Open Siccora Launcher",
    "Beenden": "Quit",
    "Der Launcher läuft im Infobereich weiter.": "The launcher keeps running in the notification area.",
    "Launcher-Design": "Launcher design",
    "Bitte eine Design-Datei (.scdesign oder .css) wählen.": "Please choose a design file (.scdesign or .css).",
    "Dieses Design ist nicht mehr im Katalog.": "This design is no longer in the catalog.",
    "Dieses Design ist gesperrt.": "This design is blocked.",
    "Dieses Design braucht mindestens Launcher-Version {v}.": "This design needs at least launcher version {v}.",
    "Ungültiger Dateiname: nur Kleinbuchstaben, Ziffern und - sind erlaubt (z. B. ocean.scdesign). Der Dateiname ist die ID des Designs.": "Invalid file name: only lowercase letters, digits and - are allowed (e.g. ocean.scdesign). The file name is the design's ID.",
    "„{id}“ ist der Name eines mitgelieferten Designs – bitte die Datei umbenennen (und data-theme=\"{id}\" in der Datei ebenso).": "“{id}” is the name of a built-in design – please rename the file (and data-theme=\"{id}\" inside it as well).",
    "Die Datei ist zu groß (höchstens 512 KB).": "The file is too large (512 KB at most).",
    "Die Datei ist keine Textdatei (UTF-8).": "The file is not a text file (UTF-8).",
    "Die Datei konnte nicht gelesen oder geschrieben werden.": "The file could not be read or written.",
    "Das ist kein Launcher-Design: am Anfang der Datei fehlt der Infoblock /* @design … */.": "This is not a launcher design: the info block /* @design … */ is missing at the top of the file.",
    "Das Design lädt Inhalte von außerhalb (Internetadresse oder @import). Aus Sicherheitsgründen geht das nicht – Bilder nur als data:-Adresse einbetten.": "The design loads content from outside (web address or @import). For security reasons this is not allowed – embed images as data: URLs only.",
    "Die Regeln der Datei gehören nicht zu diesem Design: sie müssen mit :root[data-theme=\"{id}\"] beginnen – passend zum Dateinamen.": "The rules in this file don't belong to this design: they must start with :root[data-theme=\"{id}\"] – matching the file name.",
    "Design nicht gefunden.": "Design not found.",
    "Anleitung nicht gefunden.": "Guide not found.",
    "Ungültige Autostart-Einstellung.": "Invalid autostart setting.",
    "Kein Update zum Installieren.": "No update to install.",
    "Update konnte nicht geladen werden.": "The update could not be downloaded.",
    "Kein passendes Setup im Release gefunden.": "No matching setup found in the release.",
    "Unerwartete Download-Adresse.": "Unexpected download address.",
    "Prüfsumme des Updates stimmt nicht – Download verworfen.": "The update’s checksum does not match – download discarded.",
    "Das Update ist nicht vom selben Herausgeber signiert – verworfen.": "The update is not signed by the same publisher – discarded.",
    "Übernehmen": "Add existing",
    "Ordner wird geprüft …": "Checking folder …",
    "Fertig – Installation übernommen.": "Done – installation added.",
    "Übernahme fehlgeschlagen.": "Adding the installation failed.",
    "Dieser Ordner passt nicht zu {title}. Bitte den Hauptordner der Installation wählen.": "This folder does not match {title}. Please choose the main folder of the installation.",
    "Diese Installation ist schon im Launcher.": "This installation is already in the launcher.",
    "Bitte den Hauptordner der Installation wählen, nicht das ganze Laufwerk.": "Please choose the main folder of the installation, not the whole drive.",
    "Im selben Ordner liegt auch {title}. Damit beides heil bleibt, geht das nur über den Epic Launcher.": "{title} is in the same folder. To keep both intact, this only works in the Epic Launcher.",
    "plugin.json: „i18n“ ist ungültig.": "plugin.json: “i18n” is invalid.",
    "Dieser Ordner gehört schon zu {title}.": "This folder already belongs to {title}.",
    "Fertig – Versionsstand aktualisiert, es musste nichts geladen werden.": "Done – version updated, nothing had to be downloaded.",
    "Bitte zuerst den Unreal Editor schließen.": "Please close the Unreal Editor first.",
    "Nachkontrolle: prüfe die geschriebenen Dateien …": "Checking the written files …",
    "Lade {n} fehlerhafte Dateien neu …": "Downloading {n} faulty files again …",
    "Fertig – Nachkontrolle: {bad} von {n} Dateien waren fehlerhaft und wurden neu geladen.": "Done – check: {bad} of {n} files were faulty and have been downloaded again.",
    "Fertig – Nachkontrolle: alle {n} geänderten Dateien sind in Ordnung.": "Done – check: all {n} changed files are fine.",
    "Fehlerhafte Dateien konnten nicht neu geladen werden – bitte „Prüfen“ ausführen.": "Faulty files could not be downloaded again – please run \"Verify\".",
    "Bitte zuerst das Spiel installieren.": "Please install the game first.",
    "Großes Paket – bereite Download speichersparend vor …": "Large package – preparing a memory-saving download …",
    "Zu wenig Arbeitsspeicher für dieses Paket. Bitte andere Programme schließen oder weniger optionale Komponenten wählen.": "Not enough memory for this package. Please close other programs or choose fewer optional components.",
    "Download wurde unterbrochen – setze automatisch fort …": "Download was interrupted – resuming automatically …",
    "Der Download wurde mehrmals unerwartet unterbrochen.": "The download was unexpectedly interrupted several times.",
    "Siccora Plugin": "Siccora Plugin",
    "Plugins sind ausgeschaltet.": "Plugins are turned off.",
    "Der Entwicklermodus ist ausgeschaltet.": "Developer mode is turned off.",
    "Plugin ist nicht aktiv.": "Plugin is not active.",
    "Plugin nicht gefunden.": "Plugin not found.",
    "Dieses Plugin hat kein Recht auf „{name}“.": "This plugin has no permission for “{name}”.",
    "Das ist keine Plugin-Datei (*{ext}).": "This is not a plugin file (*{ext}).",
    "Die Plugin-Datei ist zu groß (höchstens 20 MB).": "The plugin file is too large (max. 20 MB).",
    "Die Plugin-Datei ist beschädigt oder kein Plugin.": "The plugin file is damaged or not a plugin.",
    "Das Plugin hat zu viele Dateien (höchstens {n}).": "The plugin has too many files (max. {n}).",
    "Das Plugin ist zu groß.": "The plugin is too large.",
    "Verschlüsselte Plugin-Dateien werden nicht unterstützt.": "Encrypted plugin files are not supported.",
    "Verknüpfungen sind in Plugins nicht erlaubt.": "Links are not allowed in plugins.",
    "Ungültiger Dateiname im Plugin: {name}": "Invalid file name in plugin: {name}",
    "Nicht erlaubte Datei im Plugin: {name} (erlaubt sind nur HTML, JavaScript, CSS, JSON, Bilder und Schriften)": "File not allowed in plugin: {name} (only HTML, JavaScript, CSS, JSON, images and fonts are allowed)",
    "Das Plugin enthält ein verstecktes Programm: {name}": "The plugin contains a hidden program: {name}",
    "Im Plugin fehlt die Datei plugin.json.": "The plugin is missing the file plugin.json.",
    "Die Startseite „{name}“ fehlt im Plugin.": "The start page “{name}” is missing from the plugin.",
    "Dieses Plugin braucht mindestens Launcher-Version {v}.": "This plugin needs launcher version {v} or newer.",
    "Unbekannte Rechte angefragt: {list}": "Unknown permissions requested: {list}",
    "Windows Defender hat in diesem Plugin Schadsoftware gefunden. Es wird nicht installiert.": "Windows Defender found malware in this plugin. It will not be installed.",
    "Die Prüfung ist abgelaufen – bitte die Datei erneut auswählen.": "The check has expired – please select the file again.",
    "Ein installiertes Plugin mit der ID „{id}“ gibt es schon. Bitte zuerst entfernen.": "An installed plugin with the ID “{id}” already exists. Please remove it first.",
    "Die ID im Entwicklungsordner hat sich geändert.": "The ID in the development folder has changed.",
    "Der Speicher des Plugins ist voll (1 MB).": "The plugin’s storage is full (1 MB).",
    "Ungültiger Schlüssel.": "Invalid key.",
    "Ungültiger Wert.": "Invalid value.",
    "Ungültige Anfrage.": "Invalid request.",
    "Ungültige Adresse.": "Invalid address.",
    "Plugins dürfen nur https-Adressen ohne Zusatzangaben aufrufen.": "Plugins may only call plain https addresses.",
    "Dieses Plugin darf {host} nicht aufrufen.": "This plugin may not call {host}.",
    "Ungültige Kopfzeile: {name}": "Invalid header: {name}",
    "„{name}“ darf nicht an {host} gesendet werden.": "“{name}” may not be sent to {host}.",
    "Die Anfrage ist zu groß.": "The request is too large.",
    "Zu viele Anfragen – bitte kurz warten.": "Too many requests – please wait a moment.",
    "Verbindung fehlgeschlagen: {msg}": "Connection failed: {msg}",
    "Die Antwort ist zu groß (höchstens 5 MB).": "The response is too large (max. 5 MB).",
    "Dieses Plugin hat kein Recht auf Netzwerkzugriff.": "This plugin has no network permission.",
    "Dieses Plugin hat kein Recht auf eigenen Speicher.": "This plugin has no storage permission.",
    "Unbekannte Anfrage: {name}": "Unknown request: {name}",
    "plugin.json ist kein gültiges JSON.": "plugin.json is not valid JSON.",
    "plugin.json ist kein gültiges Objekt.": "plugin.json is not a valid object.",
    "plugin.json enthält unbekannte Felder: {list}": "plugin.json contains unknown fields: {list}",
    "plugin.json: „{key}“ fehlt oder ist ungültig.": "plugin.json: “{key}” is missing or invalid.",
    "plugin.json: „{key}“ ist ungültig.": "plugin.json: “{key}” is invalid.",
    "plugin.json: „{key}“ muss true oder false sein.": "plugin.json: “{key}” must be true or false.",
    "plugin.json: „id“ darf nur Kleinbuchstaben, Ziffern und Bindestriche enthalten (3–41 Zeichen).": "plugin.json: “id” may only contain lowercase letters, digits and hyphens (3–41 characters).",
    "plugin.json: „version“ muss so aussehen: 1.0.0": "plugin.json: “version” must look like this: 1.0.0",
    "plugin.json: „homepage“ muss eine https-Adresse sein.": "plugin.json: “homepage” must be an https address.",
    "plugin.json: „minLauncher“ ist ungültig.": "plugin.json: “minLauncher” is invalid.",
    "plugin.json: „permissions“ ist ungültig.": "plugin.json: “permissions” is invalid.",
    "plugin.json: „network“ muss eine Liste mit höchstens 10 Adressen sein.": "plugin.json: “network” must be a list of at most 10 addresses.",
    "plugin.json: Ungültige Adresse in „network“: {host}": "plugin.json: invalid address in “network”: {host}",
    "plugin.json: „secrets“ muss eine Liste mit höchstens 5 Einträgen sein.": "plugin.json: “secrets” must be a list of at most 5 entries.",
    "plugin.json: Ein Eintrag in „secrets“ ist ungültig.": "plugin.json: an entry in “secrets” is invalid.",
    "plugin.json: „{name}“ darf nur an Adressen aus „network“ gesendet werden.": "plugin.json: “{name}” may only be sent to addresses listed in “network”.",
    "plugin.json: „header“ bei „{name}“ ist ungültig.": "plugin.json: “header” of “{name}” is invalid.",
    "plugin.json: „format“ bei „{name}“ muss genau einmal {{value}} enthalten.": "plugin.json: “format” of “{name}” must contain {{value}} exactly once.",
    "plugin.json: „label“ bei „{name}“ ist ungültig.": "plugin.json: “label” of “{name}” is invalid.",
    "Dieses Plugin hat kein Recht auf Ordnerzugriff.": "This plugin has no folder permission.",
    "Netzwerkordner können nicht freigegeben werden.": "Network folders can’t be shared.",
    "Ordner nicht gefunden.": "Folder not found.",
    "Bitte einen Unterordner wählen – ganze Laufwerke oder dein Benutzerordner werden nicht freigegeben.": "Please choose a subfolder – whole drives or your user folder are not shared.",
    "Dieser Ordner gehört zu Windows, zu Programmen oder zum Launcher und wird nicht freigegeben.": "This folder belongs to Windows, to programs or to the launcher and is not shared.",
    "Dieser Ordner gehört zum System, zu Programmen oder zum Launcher und wird nicht freigegeben.": "This folder belongs to the system, to programs or to the launcher and is not shared.",
    "Kein Schlüsselbund gefunden. Unter Linux speichert der Launcher Tokens nur im Schlüsselbund des Systems (z. B. GNOME-Schlüsselbund oder KWallet).": "No keyring found. On Linux the launcher stores tokens only in the system keyring (e.g. GNOME Keyring or KWallet).",
    "Dieser Ordner ist nicht (mehr) freigegeben – bitte neu auswählen.": "This folder is not (or no longer) shared – please choose it again.",
    "Ungültiger Dateiname: {name}": "Invalid file name: {name}",
    "Dieser Dateityp ist für das Plugin nicht freigegeben: {name}": "This file type is not allowed for the plugin: {name}",
    "Datei nicht gefunden: {name}": "File not found: {name}",
    "Die Datei ist zu groß zum Lesen (höchstens 20 MB).": "The file is too large to read (max. 20 MB).",
    "Dieses Plugin darf im Ordner nur lesen.": "This plugin may only read in the folder.",
    "Dort liegt ein Ordner: {name}": "There is a folder there: {name}",
    "Die Datei gibt es schon: {name}": "The file already exists: {name}",
    "Die vorhandene Datei konnte nicht in den Papierkorb verschoben werden: {name}": "The existing file could not be moved to the Recycle Bin: {name}",
    "Die Datei ist zu groß (höchstens 200 MB).": "The file is too large (max. 200 MB).",
    "Ungültige Daten.": "Invalid data.",
    "Kein unterstütztes Bildformat: {name}": "Not a supported image format: {name}",
    "Bild kann nicht gelesen werden: {name} ({msg})": "Image can’t be read: {name} ({msg})",
    "Ungültige Zielgröße.": "Invalid target size.",
    "Die Zielgröße muss zwischen 1 und {max} Pixeln liegen.": "The target size must be between 1 and {max} pixels.",
    "plugin.json: „folder“ braucht „access“ (read oder readwrite) und „types“.": "plugin.json: “folder” needs “access” (read or readwrite) and “types”.",
    "plugin.json: Dateityp „{type}“ ist für Ordnerzugriff nicht erlaubt.": "plugin.json: file type “{type}” is not allowed for folder access.",
    "Dateien": "Files",
    "Ungültige Auswahl.": "Invalid selection.",
    "Versteckte Ordner (z. B. .git oder .vscode) werden nicht freigegeben.": "Hidden folders (e.g. .git or .vscode) can't be shared.",
    "Ungültiger Ausgabe-Ordner.": "Invalid output folder.",
    "Diese Datei ist nicht freigegeben: {name}": "This file is not shared: {name}",
    "Einzeln freigegebene Dateien dürfen nur gelesen werden.": "Individually shared files may only be read.",
    "Die Signatur dieses Plugins ist ungültig – es wurde verändert oder stammt nicht von Siccora Studio.": "This plugin’s signature is invalid – it was changed or does not come from Siccora Studio.",
    "Der Programmteil „{name}“ fehlt im Plugin.": "The program part “{name}” is missing from the plugin.",
    "Dieses Plugin will Programme auf deinem PC ausführen. Das dürfen nur offizielle, von Siccora Studio signierte Plugins.": "This plugin wants to run programs on your PC. Only official plugins signed by Siccora Studio may do that.",
    "Dieses Plugin darf keine Programme ausführen.": "This plugin may not run programs.",
    "Das Plugin wurde verändert und ist gesperrt. Bitte neu installieren.": "The plugin was changed and is blocked. Please reinstall it.",
    "plugin.json: „native“ braucht „module“ und „does“.": "plugin.json: “native” needs “module” and “does”.",
    "Dieses Plugin wurde von Siccora Studio gesperrt: {reason}": "This plugin was blocked by Siccora Studio: {reason}",
    "Entfernt – aber {n} Dateien ließen sich nicht löschen (vielleicht von einem anderen Programm geöffnet). Bitte den Ordner von Hand löschen: {path}": "Removed – but {n} files could not be deleted (maybe opened by another program). Please delete the folder manually: {path}",
    "Spiele laufen unter Linux über Proton oder Wine. Bitte zuerst in den Einstellungen unter „Spiele starten mit“ eine Version wählen.": "On Linux, games run through Proton or Wine. Please choose a version under “Start games with” in the settings first.",
    "DevKits laufen unter Linux über Proton oder Wine. Bitte zuerst in den Einstellungen unter „DevKits starten mit“ eine Version wählen.": "On Linux, DevKits run through Proton or Wine. Please choose a version under “Start DevKits with” in the settings first.",
    "Proton-GE wird gerade schon geladen.": "Proton-GE is already being downloaded.",
    "Die neueste Proton-GE-Version ist schon installiert.": "The latest Proton-GE version is already installed.",
    "Die Datei ist ungewöhnlich groß – Download abgebrochen.": "The file is unusually large – download cancelled.",
    "Die Datei stimmt nicht mit der Prüfsumme von GitHub überein – sie wurde verworfen.": "The file does not match the checksum from GitHub – it was discarded.",
    "Das Paket enthält kein Proton – es wurde verworfen.": "The package does not contain Proton – it was discarded.",
    "Proton-GE konnte nicht geladen werden: {msg}": "Proton-GE could not be downloaded: {msg}",
    "Nur unter Linux.": "Linux only.",
    "Diese Proton- oder Wine-Version wurde nicht gefunden.": "This Proton or Wine version was not found.",
    "In diesem Ordner liegt keine Unreal Engine für Linux (Engine/Binaries/Linux/UnrealEditor fehlt).": "This folder doesn't contain Unreal Engine for Linux (Engine/Binaries/Linux/UnrealEditor is missing).",
    "Engine nicht gefunden.": "Engine not found.",
    "ZIP-Archiv": "ZIP archive",
    "Es wird schon eine Engine eingerichtet.": "An engine is already being set up.",
    "Bitte eine ZIP-Datei wählen.": "Please choose a ZIP file.",
    "Der Zielordner existiert nicht.": "The target folder doesn't exist.",
    "Die ZIP-Datei ist beschädigt oder unvollständig.": "The ZIP file is damaged or incomplete.",
    "Diese ZIP-Datei enthält keine Unreal Engine für Linux.": "This ZIP file doesn't contain Unreal Engine for Linux.",
    "Im Zielordner gibt es schon einen Ordner mit diesem Namen: {dest}": "A folder with this name already exists in the target folder: {dest}",
    "Zu wenig Speicherplatz – es werden etwa {need} GB gebraucht.": "Not enough disk space – about {need} GB are needed.",
    "Dieses Asset enthält nur Windows-Dateien und lässt sich unter Linux nicht verwenden.": "This asset only contains Windows files and can't be used on Linux.",
    "In diesen Ordner darf der Launcher nicht schreiben.": "The launcher can't write to this folder.",
    "Es wird gerade eine Engine geladen oder eingerichtet.": "An engine is currently being downloaded or set up.",
    "Dieser Ordner wird aus Sicherheitsgründen nicht gelöscht: {path}": "For safety reasons this folder is not deleted: {path}",
    "Lade von Epic – danach wird die Engine automatisch eingerichtet.": "Downloading from Epic – the engine is set up automatically afterwards.",
    "Entpacke und richte ein …": "Extracting and setting up …",
    "Pausiert – geht beim Fortsetzen an derselben Stelle weiter.": "Paused – resumes at the same point.",
    "Wird entfernt …": "Removing …",
    "Eingerichtet in {path}": "Set up in {path}",
    "Entfernt: {path}": "Removed: {path}",
    "Zu wenig Speicherplatz im Zielordner für Download und Entpacken.": "Not enough disk space in the target folder for downloading and extracting.",
    "Nicht alle Dateien ließen sich löschen: {path}": "Not all files could be deleted: {path}",
    "Fehler: {msg}": "Error: {msg}",
    "Engine": "Engine",
    "Ordner wählen": "Choose folder",
    "Datei wählen": "Choose file",
    "Die Ordnerauswahl ließ sich nicht öffnen: {msg}": "The file chooser could not be opened: {msg}",
    "Verschieben": "Move",
    "Wird verschoben nach {path} …": "Moving to {path} …",
    "Verschoben nach {path}": "Moved to {path}",
    "Die Engine liegt schon in diesem Ordner.": "The engine is already in this folder.",
    "Eine Engine lässt sich nicht in ihren eigenen Ordner verschieben.": "An engine can't be moved into its own folder.",
    "Dieser Ordner wird aus Sicherheitsgründen nicht verschoben: {path}": "For safety reasons this folder is not moved: {path}",
    "Unbekanntes Design.": "Unknown design.",
    # Plugin-Datei erstellen und Inhaltspruefung (Dezember 2026)
    "{file}: sehr große Datei ({mb} MB).": "{file}: very large file ({mb} MB).",
    "{file}: enthält ein als Text verstecktes Programm oder Archiv.": "{file}: contains a program or archive hidden as text.",
    "{file}: lädt Code aus dem Internet nach. Alles, was ein Plugin ausführt, muss im Plugin selbst liegen.": "{file}: loads code from the internet. Everything a plugin runs must be inside the plugin itself.",
    "{file}: führt Text als Code aus (eval o. ä.). Der Launcher blockiert das – das Plugin funktioniert an dieser Stelle nicht.": "{file}: runs text as code (eval or similar). The launcher blocks this – the plugin won’t work at that point.",
    "{file}: Der Code ist verschleiert – man kann nicht nachvollziehen, was er tut.": "{file}: the code is obfuscated – there’s no way to tell what it does.",
    "{file}: nutzt WebAssembly (vorkompilierten Code, der sich nicht lesen lässt).": "{file}: uses WebAssembly (precompiled code that can’t be read).",
    "Adressen im Code, die nicht unter „network“ angemeldet sind: {list}. Aufrufe dorthin werden blockiert.": "Addresses in the code that aren’t declared under “network”: {list}. Calls to them are blocked.",
    "(und {n} weitere Funde)": "(and {n} more findings)",
    "Bitte das Plugin erneut auswählen.": "Please select the plugin again.",
    # Plugin-Katalog „Entdecken“ (Dezember 2026)
    "Der Katalog ist nicht korrekt signiert und wird nicht angezeigt.": "The catalog isn’t signed correctly and won’t be shown.",
    "Der Plugin-Katalog ist noch nicht verfügbar.": "The plugin catalog isn’t available yet.",
    "Der Katalog hat ein unbekanntes Format.": "The catalog has an unknown format.",
    "Der Katalog ist beschädigt.": "The catalog is damaged.",
    "Der Download wurde umgeleitet und abgebrochen.": "The download was redirected and stopped.",
    "Die heruntergeladene Datei passt nicht zum Katalog.": "The downloaded file doesn’t match the catalog.",
    "Die Datei konnte nicht geladen werden. Besteht eine Internetverbindung?": "The file couldn’t be downloaded. Are you connected to the internet?",
    "Der Plugin-Katalog ist aus Sicherheitsgründen abgeschaltet.": "The plugin catalog has been switched off for security reasons.",
    "Die Sicherheit des Katalogs konnte nicht geprüft werden. Besteht eine Internetverbindung?": "The catalog’s security couldn’t be checked. Are you connected to the internet?",
    "Dieses Plugin ist nicht mehr im Katalog.": "This plugin is no longer in the catalog.",
    "Fab-Plugin": "Fab plugin",
    "Für diese Engine gibt es bei Epic kein Fab-Plugin.": "Epic has no Fab plugin for this engine.",
    "Das Fab-Plugin ist bereits aktuell.": "The Fab plugin is already up to date.",
    "Für diese Engine läuft gerade ein anderer Auftrag – bitte warten, bis er fertig ist.": "Another task for this engine is still open – please wait until it is finished.",
    "Ersetze das Plugin …": "Replacing the plugin …",
    "Der Download passt nicht zu dieser Engine – es wurde nichts verändert.": "The download does not match this engine – nothing was changed.",
    "Das Plugin ließ sich nicht ersetzen. Bitte schließe den Unreal Editor und klicke auf „Erneut versuchen“.": "The plugin could not be replaced. Please close the Unreal Editor and click “Try again”.",
}

LANGUAGES = ("de", "en", "fr", "es", "it", "pl", "pt", "nl")
_LANGS = {"fr": lang_fr.TEXTS, "es": lang_es.TEXTS, "it": lang_it.TEXTS, "pl": lang_pl.TEXTS, "pt": lang_pt.TEXTS,
          "nl": lang_nl.TEXTS}


def lang():
    """Aktuelle Sprache des Launchers ("de", "en" ...)."""
    return _lang


def set_lang(lang):
    global _lang
    _lang = lang if lang in LANGUAGES else "en"


def _text(key):
    if _lang == "de":
        return key
    return _LANGS.get(_lang, {}).get(key) or EN.get(key) or key  # Fehlendes: Englisch


def tr(key, /, **kw):
    text = _text(key)
    if not kw:
        return text
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):  # z. B. Legendary-Logzeile mit {…}
        return text
