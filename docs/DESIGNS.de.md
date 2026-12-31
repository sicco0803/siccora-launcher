# Ein eigenes Launcher-Design erstellen

Ein Design ändert, wie der Siccora Launcher aussieht: Farben, Formen, Schriften, Hintergrund, jeden einzelnen Knopf. Es ändert nie,
was der Launcher tut. Ein Design ist **eine einzige Datei** mit der Endung `.scdesign` – du gibst sie weiter wie ein Bild oder
stellst sie in den Katalog des Launchers, wo sie jeder mit einem Klick installiert.

## Überblick

| Frage | Antwort |
|---|---|
| Welche Sprache? | **CSS**, die Sprache für das Aussehen von Webseiten. Sonst nichts – kein JavaScript, kein HTML. |
| Muss ich programmieren? | **Nein.** Das [Design-Tool](https://launcher.siccora.com/designer/) schreibt die Datei für dich. |
| Was brauche ich? | Einen Browser. Wenn du selbst schreiben willst, dazu einen Texteditor (der Windows-Editor reicht, [VS Code](https://code.visualstudio.com/) ist bequemer). |
| Was kommt heraus? | Eine Datei, z. B. `ocean.scdesign`, höchstens 512 KB. Innen ist es normaler CSS-Text |
| Windows und Linux? | Dieselbe Datei funktioniert auf beiden. |
| Kann ein Design Schaden anrichten? | Nein. Es kann keine Programme starten, nichts auslesen und keine Verbindung ins Internet aufbauen – der Launcher prüft das jedes Mal. |

## Der einfache Weg: das Design-Tool

1. Öffne [launcher.siccora.com/designer](https://launcher.siccora.com/designer/) im Browser. Du siehst den Launcher mit
   Beispiel-Inhalten. Das Werkzeug ist auf Englisch, die Knöpfe stehen hier deshalb auch so.
2. Gib oben links einen **Namen** ein.
3. **Whole design** (ganzes Design): Wähle, womit du anfängst, dann eine Farbstimmung, Ecken, Schriften und Hintergrund.
4. **Klicke ein Teil des Launchers an** – einen Knopf, eine Karte, das Menü – und ändere nur dieses Teil. Viele Teile haben
   zusätzlich ein Aussehen für *Mouse over* (Maus darüber) und *Active* (ausgewählt).
5. Über der Vorschau wechselst du die Seite (Home, Games, Settings …). Mit **Try out** bedienst du das Menü und siehst die Wirkung der
   Maus, mit **Edit** änderst du weiter.
6. **Export design** → Namen und kurze Beschreibung eintragen → **Download file**. Du bekommst eine Datei wie `ocean.scdesign`.
7. Im Launcher: **Einstellungen → Aussehen → Design installieren …** → Datei wählen. Fertig, das Design ist aktiv.

Gut zu wissen:

- Alles bleibt in deinem Browser. Es wird nichts hochgeladen, du brauchst kein Konto.
- Später weiterarbeiten? **Open design** holt im Werkzeug alles so zurück, wie du es verlassen hast.
- Das Werkzeug warnt dich, wenn Text schlecht lesbar wird.
- Die Kennung des Designs entsteht aus seinem Namen im Werkzeug. Änderst du den Namen, wird es ein neues Design.
- Du kannst eine exportierte Datei mit eigenem CSS ergänzen. Schreib es ans Ende und denk daran: Öffnest du die Datei wieder im
  Werkzeug und exportierst neu, sind deine Ergänzungen weg.

## Ein Design von Hand schreiben

1. Lege eine Textdatei an und füge das ein:

   ```css
   /* @design
      id:      ocean
      name:    Ocean
      name-de: Ozean
      author:  Dein Name
      version: 1.0.0
      description: Calm blue design with round corners
      description-de: Ruhiges blaues Design mit runden Ecken
      base:    modern
      light:   no
      order:   50
      extras:
   */
   :root[data-theme="ocean"] {
     --bg: #0B141B;  --surface: #111D26;  --raised: #172631;
     --line: #22343F;  --line-soft: #1A2A34;
     --ink: #E8F1F6;  --muted: #9DB2BF;  --faint: #6F8794;
     --brand: #2FA4D9;  --amber: #F2B858;  --on-brand: #04141D;
   }

   /* Ein einzelnes Teil: Karte mit hellem Rand, solange die Maus darauf ist */
   :root[data-theme="ocean"] .card:hover { border-color: var(--brand); }
   ```

2. Speichere sie als `ocean.scdesign`. Im Windows-Editor als Typ **Alle Dateien** wählen, sonst heißt sie `ocean.scdesign.txt`.
3. Launcher → **Einstellungen → Aussehen → Design installieren …** → Datei wählen.
4. Arbeite ab jetzt an der installierten Datei: **Ordner öffnen** zeigt sie dir. Ändern, speichern, im Launcher **F5** drücken – du
   siehst die Änderung sofort.

Du kannst auch eines der mitgelieferten Designs kopieren (Programmordner, `ui/themes`, sie enden auf `.css`). Speichere die
Kopie unter einem neuen Namen, ergänze eine Zeile `id:` und ersetze darin jedes `data-theme="…"` durch diese Kennung.

Dateien mit der Endung `.css` aus älteren Anleitungen funktionieren weiter.

### Die zwei Regeln, an denen alles hängt

1. **Jedes Design hat eine Kennung.** Nur Kleinbuchstaben, Ziffern und `-`, höchstens 30 Zeichen. Sie steht in der Zeile `id:`.
   Fehlt diese Zeile, zählt der Dateiname: `ocean.scdesign` hat die Kennung `ocean`.
2. **Jede Regel beginnt mit `:root[data-theme="<Kennung>"]`.** Nur dann gehört sie zu deinem Design.

```css
:root[data-theme="ocean"] .side { background: #0A1A24; }     /* richtig */
.side { background: #0A1A24; }                                /* falsch: gehört zu keinem Design */
```

### Der Infoblock

Steht ganz am Anfang. Ohne ihn erkennt der Launcher die Datei nicht.

| Feld | Werte | Bedeutung |
|---|---|---|
| `id` | z. B. `ocean` | Die Kennung, siehe oben. Pflicht für den Katalog |
| `name` | Text, höchstens 40 Zeichen | Name in der Design-Liste |
| `name-xx` | Text, freiwillig | Name in einer anderen Sprache: `name-de`, `name-es`, `name-fr`, `name-it`, `name-ja`, `name-ko`, `name-nl`, `name-pl`, `name-pt`, `name-zh` |
| `author` | Text, höchstens 60 Zeichen | Dein Name oder Spitzname. Pflicht für den Katalog |
| `version` | z. B. `1.0.0` | Drei Zahlen mit Punkten. Pflicht für den Katalog, daran erkennt er Updates |
| `description` | Text, höchstens 200 Zeichen | Ein Satz für den Katalog, am besten auf Englisch. Andere Sprachen wie beim Namen: `description-de` und so weiter |
| `min-launcher` | z. B. `1.2.0` | Älteste Launcher-Version, mit der das Design läuft, freiwillig |
| `base` | `siccora` oder `modern` | `siccora`: eckig, Großbuchstaben, Schrift Oswald. `modern`: runde Ecken, normale Schreibung, Schrift Inter, Symbole im Menü |
| `light` | `yes` oder `no` | `yes` für helle Designs: weiche Schatten statt dunkler Ränder, dunkleres Rot und so weiter |
| `order` | Zahl | Platz in der Liste, kleiner = weiter oben. Standard 100 |
| `extras` | `hero`, `menu` | `hero`: großes Titelbild auf der Übersicht. `menu`: Das Design bringt eine eigene schmale Symbolleiste mit. Bei den Menü-Darstellungen „Symbole und Text“ und „Nur Text“ setzt der Launcher `data-menu="open"`, das Design zeigt die Leiste dann in voller Breite. Alle anderen Designs bekommen die Menü-Darstellungen vom Launcher. Nutze `var(--nav-w, 194px)` überall, wo etwas neben dem Menü beginnen soll. Mehrere mit Leerzeichen trennen |

## Was du ändern kannst

### Farben und Formen über Variablen

Fast alles im Launcher benutzt diese Variablen. Oft reicht es, sie zu setzen:

| Variable | Wofür |
|---|---|
| `--bg` | Hintergrund des Fensters |
| `--surface` | Karten, Kästen, Dialoge |
| `--raised` | Eingabefelder, aktiver Menüpunkt, Platzhalter für Bilder |
| `--line`, `--line-soft` | Ränder: deutlich, zart |
| `--ink`, `--muted`, `--faint` | Text: Haupttext, Nebentext, sehr zart |
| `--brand` | Akzentfarbe: wichtige Knöpfe, Hervorhebungen |
| `--on-brand` | Text auf der Akzentfarbe – muss sich gut abheben |
| `--amber` | Zweite Akzentfarbe |
| `--ok`, `--danger` | Fertig, Fehler und Löschen |
| `--warn` | Warnungen in Plugins |
| `--radius`, `--radius-sm` | Eckenrundung von Flächen und von Knöpfen (nur mit `base: modern`) |
| `--font-body`, `--font-display` | Schrift für Text und für Überschriften |
| `--ease` | Verlauf der Bewegungen |
| `--side` | Hintergrund des Menüs (helle Designs) |
| `--art-a`, `--art-b`, `--art-base` | Farbverlauf für Einträge ohne Bild (helle Designs) |

### Einzelne Teile über CSS-Klassen

| Klasse | Was das ist |
|---|---|
| `.side`, `.brand` | Menüleiste, Logo und Name darin |
| `.nav`, `.nav.active`, `.nav .ico` | Menüpunkt, der geöffnete, Symbol im Menü |
| `.count` | Zähler, z. B. laufende Downloads |
| `#acc-open`, `#acc-name` | Konto unten im Menü |
| `main`, `.bar h1` | Inhaltsbereich, Seitentitel |
| `.home`, `.home-main`, `.home-head h2` | Übersicht und ihre Überschriften |
| `.hero` | Großes Titelbild (nur mit `extras: hero`) |
| `.status-box` | Kästen rechts auf der Übersicht |
| `.tile`, `.card`, `.tile .img`, `.card .img` | Karten und ihr Bild |
| `.tile-title`, `.card .title`, `.tile-sub` | Text auf Karten |
| `.btn`, `.btn.ghost`, `.btn.danger`, `.btn.small`, `.btn.big` | Knöpfe: Haupt, zurückhaltend, Löschen, klein, groß |
| `.row`, `.job`, `.setting` | Zeilen: Listen, Downloads, Einstellungen |
| `.track`, `.fill` | Fortschrittsbalken: leerer und gefüllter Teil |
| `.switch` | Schalter an/aus |
| `.badge`, `.chip`, `.tab` | Kleine Schilder, Reiter |
| `.panel`, `.overlay`, `.toast` | Dialog, Fläche dahinter, kurze Meldung unten |
| `.more-menu`, `.more-item` | Das Menü „⋯“ |
| `.note`, `.note.bad` | Hinweis- und Fehlerkästen |

Alles, was CSS kann, geht auch hier: Farben, Verläufe, Ränder, Ecken, Schatten, Schriftgrößen, Abstände, Animationen, die Breite
des Menüs.

### Besondere Formen und Effekte

Der Launcher kann Karten und Knöpfe in fast jeder Form zeichnen, und der Rand folgt der Form. Klicke im Design-Tool ein Teil an, dann
**Corners**:

| Form | Sieht aus wie |
|---|---|
| Curved in, Extra smooth | Nach innen gebogene oder besonders weich gerundete Ecken |
| Ticket | Eintrittskarte mit runder Kerbe links und rechts |
| Wave | Wellige Unterkante |
| Folder tab | Reiter oben links, wie bei einer Aktenmappe |
| Arrow | Rechts spitz, für Knöpfe und Menüpunkte |
| Docked sign | Nur Karten: Die Ecke schmiegt sich um ein rundes Zeichen (Haken, Stern, Blitz …) |

Unter **Mouse over** gibt es noch mehr: **Shape grows** öffnet die Form, solange die Maus darauf ist. **Effect** bringt ein pulsierendes Leuchten,
einen wechselnden Rand, ein Wackeln oder einen Regenbogen.

Von Hand zeichnest du mit `border-shape` und `corner-shape` jede Form, die du willst:

```css
:root[data-theme="ocean"] .tile { border: 2px solid var(--brand); border-radius: 14px; transition: border-shape .3s; }
:root[data-theme="ocean"] .tile { border-shape: polygon(round 10px, 0 0, 80% 0, 100% 30%, 100% 100%, 0 100%); }
:root[data-theme="ocean"] .tile:hover { border-shape: polygon(round 10px, 0 0, 60% 0, 100% 50%, 100% 100%, 0 100%); }
```

Gut zu wissen:

- **Linux** kann diese Formen noch nicht selbst zeichnen, darum rechnet der Launcher sie beim Laden des Designs um. Sie sehen fast gleich
  aus (geprüft mit WebKitGTK 2.52). Unterschiede: Schatten und Leuchten um ein geformtes Teil werden abgeschnitten, und `squircle` bleibt eine normale runde Ecke.
  Umgerechnet werden `shape()` und `polygon()`, `circle()` und andere nicht. Setz immer auch `border-radius`: Das gilt überall, wo eine Form nicht geht.
- Alles außerhalb der Form wird abgeschnitten, auch Text. Lass genug Platz (`padding`).
- Lass Bewegung nur laufen, solange die Maus auf etwas ist. Endlose Animationen kosten die ganze Zeit Strom.

### Ein eigenes Hintergrundbild

Bilder müssen **in** der Datei stecken, als `data:`-Adresse. Das Design-Tool macht das für dich: **Background → Own picture**. Von Hand
hilft ein beliebiger Umwandler „Bild zu Data-URL“; denk an die Grenze von 512 KB:

```css
:root[data-theme="ocean"] body { background: url("data:image/webp;base64,…") center / cover fixed; }
```

### Plugins

Plugins übernehmen Farben, Schriften und Knopfformen von selbst aus deinem Design. Du musst dafür nichts tun.

## Was nicht geht

- **Neue Funktionen, Knöpfe, Seiten oder Texte.** Ein Design ändert nur das Aussehen. Für neue Funktionen brauchst du ein
  [Plugin](https://launcher.siccora.com/guides/plugins/).
- **Etwas aus dem Internet laden.** Internetadressen (`https://…`, `//…`) und `@import` werden abgelehnt. So kann kein Design
  irgendjemandem etwas melden.
- **Eigene Schriften.** Der Launcher lädt nur seine eigenen, Inter und Oswald, dazu das, was auf dem Rechner installiert ist. Eine Schrift, die nur
  du hast, sieht bei allen anderen anders aus.
- **Das Shop-Fenster** von Fab und Epic. Das ist Epics eigene Webseite.
- **Fensterrahmen und Titelleiste.** Die kommen von Windows oder Linux.
- **Wichtiges verstecken.** Technisch geht es, aber bitte nicht: Ohne Fehlermeldungen, Warnungen oder Knöpfe fehlt in deinem
  Design einfach eine Funktion.

## Testen

Geh diese Liste durch, bevor du ein Design weitergibst:

1. **Jede Seite:** Übersicht, Spiele, Unreal Engine, UE-Projekte, Fab-Bibliothek, Downloads, Werkzeuge, Einstellungen. In den Einstellungen jeden Reiter.
2. **Ein Dialog:** zum Beispiel das Menü „⋯“ auf einer Karte → ein Eintrag, der dich etwas fragt. Danach abbrechen.
3. **Maus und Tastatur:** Fahre über Knöpfe und Menüpunkte. Drücke **Tab** – du musst sehen, welcher Knopf gerade dran ist.
4. **Lesbarkeit:** Nebentext auf Karten, Text auf wichtigen Knöpfen. Das Design-Tool prüft den Kontrast für dich.
5. **Kleines Fenster:** Mach das Fenster so klein wie möglich. Nichts darf sich überlappen.
6. **Lange Namen:** Spiele und Projekte mit langen Namen.
7. **Wenn möglich: das andere System.** Windows und Linux benutzen verschiedene Browser-Techniken; Unschärfe und Schatten können
   leicht anders aussehen.

**Eine Regel wirkt nicht?** Dann ist eine andere stärker. Mach deine genauer, z. B. `:root[data-theme="ocean"] .card .btn.ghost`
statt `.btn.ghost`. F5 lädt alle Designs neu.

**Das Design hat etwas zerschossen?** Es wirkt nur auf sich selbst. Wähle in den Einstellungen ein anderes, und alles ist wie vorher.

### Meldungen beim Installieren

| Meldung | Was zu tun ist |
|---|---|
| Der Infoblock `/* @design … */` fehlt | Er muss ganz am Anfang der Datei stehen |
| Die Regeln gehören nicht zu diesem Design | Die Kennung (`id:` oder Dateiname) und `data-theme="…"` müssen gleich sein |
| Das Design lädt Inhalte von außerhalb | Internetadressen und `@import` entfernen, Bilder als `data:` einbetten |
| Name eines mitgelieferten Designs | Andere Kennung wählen – in `id:` und in `data-theme` |
| Ungültiger Dateiname | Nur Kleinbuchstaben, Ziffern und `-` |
| Datei zu groß | Über 512 KB, meist wegen eines Bildes. Bild verkleinern |

## Veröffentlichen

### Im Katalog des Launchers

Jeder findet dein Design unter **Einstellungen → Aussehen → Entdecken** und installiert es mit einem Klick, Updates inklusive. Ein Konto
brauchst du nicht. Das Formular ist auf Englisch.

1. Im Design-Tool: **Export design**, dann **Your name** (dein Name), **Version** und **Description** (Beschreibung) ausfüllen.
2. **Share it with everyone in the launcher catalog** aufklappen, den Haken bei der Bestätigung setzen und auf **Submit design** klicken.
3. Du bekommst die Adresse deiner **persönlichen Seite**. Heb sie auf: Dort siehst du, ob dein Design angenommen wurde, und wenn nicht,
   warum. Nach deiner E-Mail-Adresse fragen wir nicht. Bis zur Entscheidung kannst du das Design dort auch zurückziehen.
4. Siccora Studio sieht sich das Design an und gibt es frei. Das kann ein paar Tage dauern. Danach steht es im Katalog, nach etwa einer
   Stunde in jedem Launcher.

Von Hand geschrieben? Reich die Datei auf [dieser Seite](https://launcher.siccora.com/designer/submit.html) ein. Im Infoblock müssen `id`,
`name`, `author`, `version` und `description` stehen.

**Was geprüft wird:** der Infoblock, die Größe, nichts aus dem Internet und lesbarer Text. Dazu wird der Launcher mit deinem Design
gezeichnet; dieses Bild ist auch die Vorschau im Katalog. Ein eigenes Bildschirmfoto brauchst du nicht.

**Was abgelehnt wird:** Designs, die Warnungen oder Knöpfe verstecken, irreführenden Text einblenden oder Logos und Bilder ohne Erlaubnis benutzen.

**Neue Version:** Erhöhe die Versionsnummer und reiche das Design im selben Browser noch einmal ein. Daran erkennen wir dich. An einem anderen
Computer oder nach dem Löschen der Browserdaten schreib bitte eine kurze Nachricht dazu. Solange ein Design noch wartet, ersetzt ein
erneutes Einreichen die alte Fassung.

### Auf eigene Faust

Du kannst die `.scdesign`-Datei auch selbst weitergeben, auf deiner Webseite, in einem Forum oder auf Discord. Das muss niemand freigeben. Zeig ein
Bildschirmfoto dazu und sag, wie man es installiert: *Einstellungen → Aussehen → Design installieren …* Wer dein Design schon hat, wird
gefragt, ob er es ersetzen will.

### Rechte

Nimm nur Bilder, die du selbst gemacht hast oder weitergeben darfst. Keine Logos oder Bilder von Spielen und Firmen ohne
Erlaubnis. Nenne eine Lizenz, wenn andere dein Design verändern dürfen, z. B. MIT oder CC BY 4.0.

## Designs von anderen installieren

- **Aus dem Katalog:** Einstellungen → Aussehen → **Entdecken** → **Installieren**. Ein Klick auf das Bild vergrößert es.
- **Aus einer Datei:** Einstellungen → Aussehen → **Design installieren …**
- **Updates:** Das Feld **Updates** auf der Startseite und die Zahl an „Entdecken“ zeigen, wenn es für ein Design aus dem Katalog eine neue Version gibt. Du entscheidest, wann du sie
  installierst. Von dir veränderte Designs werden nie ohne Rückfrage ersetzt.
- **Entfernen:** Design auswählen, dann **Dieses Design entfernen**.
- **Wo sie liegen:** Windows `%LOCALAPPDATA%\SiccoraLauncher\themes`, Linux `~/.local/share/SiccoraLauncher/themes`.
  Updates des Launchers rühren diesen Ordner nie an.
- Ein Design kommt nicht an dein Konto oder deine Dateien. Im schlimmsten Fall sieht es nicht gut aus.

## Für Entwickler

Reihenfolge beim Laden; bei gleich starken Regeln gewinnt die spätere:

1. `styles.css` – das Grundaussehen
2. `themes/_basis.css` – gemeinsame Teile für `base: modern` und `light: yes`
3. die mitgelieferten Designs, jedes nur für sein eigenes `data-theme`
4. dein Design, nur solange es ausgewählt ist

Mit dem Quellcode geht auch eine Vorschau im Browser: `python app/dev_server.py` starten und `http://127.0.0.1:8765` öffnen.
Rechtsklick → **Untersuchen** zeigt, welche Regel gewinnt.
