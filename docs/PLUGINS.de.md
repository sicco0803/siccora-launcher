# Ein eigenes Launcher-Plugin schreiben

Ein Plugin gibt dem Siccora Launcher eine neue Funktion: eine Übersicht für deinen Spielserver, ein Bildwerkzeug, eine Statusseite für
deine Mod. Es bekommt einen eigenen Eintrag im Menü und eine eigene Seite. Plugins sind gebaut wie eine kleine Webseite und laufen
**abgeschottet**: Ein Plugin kann nur, worum es bittet und was der Nutzer beim Installieren bestätigt hat.

> Plugins sind noch als **experimentell** gekennzeichnet und anfangs ausgeschaltet. Die Schnittstelle kann sich ändern; dann steht es hier.

## Überblick

| Frage | Antwort |
|---|---|
| Welche Sprache? | **HTML** für den Inhalt, **CSS** für das Aussehen, **JavaScript** für die Funktion. |
| TypeScript, React, Vue …? | Ja, wenn du daraus vorher normale `.js`-Dateien baust. Der Launcher baut nichts. |
| Python, C#, C++, .exe? | Nein. Programme werden abgelehnt. Teile in Python gibt es nur in offiziellen, von Siccora Studio signierten Plugins. |
| Was brauche ich? | Den Launcher und einen Texteditor, z. B. [VS Code](https://code.visualstudio.com/). Nichts weiter zu installieren, kein Konto. |
| Wie viel muss ich können? | Ein Knopf, der etwas tut, sind etwa 10 Zeilen. Grundlagen in JavaScript reichen. |
| Was kommt heraus? | Eine Datei, `<id>-<version>.scplugin`, höchstens 20 MB |
| Windows und Linux? | Dieselbe Datei funktioniert auf beiden. |

## Was geht und was nicht

| Das geht | Das geht nicht |
|---|---|
| Eine eigene Seite mit Text, Bildern, Tabellen, Formularen, Diagrammen, Zeichenfläche | Den Launcher selbst ändern, seine Seiten oder sein Menü (fürs Aussehen gibt es [Designs](https://launcher.siccora.com/guides/designs/)) |
| Webdienste aufrufen, die du vorher angemeldet hast (`network`) | Andere Adressen, dein Heimnetz oder `localhost` erreichen |
| API-Schlüssel benutzen, ohne sie je zu sehen (`secrets`) | Passwörter, die Epic-Anmeldung oder Schlüssel anderer Plugins lesen |
| Dateien lesen und schreiben in einem Ordner, **den der Nutzer auswählt** (`folder`) | Selbst auf dem Rechner stöbern, volle Pfade sehen, Programme starten |
| Den Launcher Bilder verkleinern lassen, auch TGA und 16 Bit (`folder`) | `.exe`, `.dll`, `.bat`, `.py` oder andere Programme schreiben |
| Einstellungen merken, bis 1 MB (`storage`) | `localStorage`, Cookies oder IndexedDB benutzen |
| Einen kurzen Hinweis anzeigen (`notify`) | Systemmeldungen senden oder im Hintergrund arbeiten: Das Plugin läuft nur, solange seine Seite offen ist |
| Eine Webseite im Browser des Nutzers öffnen – der Launcher fragt vorher | Aufklappfenster öffnen oder andere Webseiten einbetten |
| Design und Sprache des Nutzers ohne Mehrarbeit übernehmen | Spiele oder Downloads starten, die Bibliothek des Nutzers lesen |

## Dein erstes Plugin in 10 Minuten

### 1. Plugins einschalten

Launcher → **Einstellungen → Plugins** → **Plugins verwenden** einschalten, danach **Entwicklermodus**.

### 2. Einen Ordner mit drei Dateien anlegen

Zum Beispiel `my-first-plugin`. Zuerst **`plugin.json`**, der Steckbrief:

```json
{
  "id": "my-first-plugin",
  "name": "Mein erstes Plugin",
  "version": "1.0.0",
  "author": "Dein Name",
  "description": "Zählt Klicks.",
  "entry": "index.html",
  "permissions": { "storage": true, "notify": true }
}
```

Dann **`index.html`**, die Seite:

```html
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>Mein erstes Plugin</title>
</head>
<body>
  <section class="sc-card">
    <h2 id="title">Hello!</h2>
    <p>Klicks bisher: <strong id="count">0</strong></p>
    <button class="sc-btn" id="click">Klick mich</button>
  </section>
  <script src="app.js"></script>
</body>
</html>
```

Und **`app.js`**, die Funktion:

```js
const $ = (s) => document.querySelector(s);

siccora.ready().then(async (info) => {
  // info.lang ist die Sprache des Launchers: en, de, fr, es, it, pl, pt, nl, zh, ja, ko
  if (info.lang === 'de') $('#title').textContent = 'Hallo!';
  $('#count').textContent = (await siccora.storage.get('clicks')) || 0;
});

$('#click').onclick = async () => {
  const n = ((await siccora.storage.get('clicks')) || 0) + 1;
  await siccora.storage.set('clicks', n);
  $('#count').textContent = n;
  if (n % 10 === 0) siccora.notify(`${n} Klicks!`);
};
```

### 3. Laden

**Einstellungen → Plugins → Ordner laden …** → deinen Ordner wählen. Das Plugin erscheint links im Menü mit der Markierung **DEV**. Klick es an.
Ab vier Plugins gibt es zusätzlich die Seite **Alle Plugins**. Dort legen Nutzer fest, welche Plugins im Menü stehen.

### 4. Etwas ändern

Datei ändern, speichern, im Launcher auf eine andere Seite wechseln und zurück. Deine Änderung ist da.

Über zwei Dinge stolpert am Anfang fast jeder:

- **JavaScript gehört immer in eine `.js`-Datei.** `<script>` mit Code direkt im HTML und `onclick="…"` sind gesperrt.
- **`fetch()` funktioniert nicht.** Nimm `siccora.fetch()` und melde die Adresse in `plugin.json` an.

Eine Vorlage mit Symbol und Erklärungen liegt im Ordner `plugin-template` des
[Quellcodes](https://github.com/sicco0803/siccora-launcher).

## Ein nützliches Beispiel: einen Webdienst aufrufen

Mehr braucht es nicht, um Daten aus dem Internet zu zeigen. In `plugin.json` die Adresse anmelden:

```json
"permissions": { "network": ["api.github.com"] }
```

In `app.js`:

```js
async function showLatest() {
  const box = document.querySelector('#out');
  try {
    const r = await siccora.fetch('https://api.github.com/repos/sicco0803/siccora-launcher/releases/latest');
    if (r.status !== 200) throw new Error(`Der Server hat mit ${r.status} geantwortet.`);
    box.textContent = JSON.parse(r.body).name;
  } catch (err) {
    box.textContent = `Das hat nicht geklappt: ${err.message}`;
  }
}
showLatest();
```

Bring Text aus dem Internet immer mit `textContent` auf die Seite, nie mit `innerHTML`.

## Testen

Im Entwicklermodus gelten für dein Plugin genau dieselben Grenzen wie später bei den Nutzern. Was hier läuft, läuft auch dort.

**Während du entwickelst**

- Der Launcher prüft den Ordner bei jedem Laden. Stimmt etwas in `plugin.json` nicht, steht es unter Einstellungen → Plugins.
- Fehler in JavaScript siehst du zunächst nicht. Setz beim Entwickeln diese Zeilen an den Anfang von `app.js`, dann stehen sie auf der Seite:

  ```js
  const showError = (text) => document.body.append(Object.assign(document.createElement('pre'), { textContent: text }));
  addEventListener('error', (e) => showError(`${e.message} (${e.filename}:${e.lineno})`));
  addEventListener('unhandledrejection', (e) => showError(e.reason?.message || String(e.reason)));
  ```

**Diese Liste vor dem Veröffentlichen durchgehen**

1. **Jedes Recht:** Braucht das Plugin es wirklich? Weniger Rechte schaffen mehr Vertrauen.
2. **Erster Start:** Plugin entfernen, neu installieren. Läuft es ohne gespeicherte Daten?
3. **Ohne Internet** und mit falschem API-Schlüssel: Erscheint ein Satz, den man versteht?
4. **Abbrechen:** Was passiert, wenn der Nutzer das Fenster zur Ordnerwahl schließt?
5. **Designs:** Stell ein helles und ein dunkles ein, z. B. Light und Siccora Ember. Ist alles lesbar?
6. **Sprache:** Stell den Launcher auf eine Sprache, die du nicht übersetzt hast. Es sollte Englisch erscheinen.
7. **Kleines Fenster:** Ist nichts abgeschnitten?
8. **Die fertige Datei:** Plugin-Datei erstellen, die DEV-Fassung entfernen und die `.scplugin` installieren wie ein Nutzer. Lies das Fenster
   mit den Rechten – würdest du zustimmen?
9. **Wenn möglich: das andere System.** Windows und Linux benutzen verschiedene Browser-Techniken.

## Veröffentlichen

### Die Plugin-Datei erstellen

1. Erhöhe `version` in `plugin.json` (`1.0.0` → `1.0.1`). Der Katalog nimmt nur höhere Nummern an.
   Bei einem Update gehört in `changes.json`, was neu ist ([so sieht die Datei aus](#changes-json)).
2. **Einstellungen → Plugins → Plugin-Datei erstellen …** → deinen Ordner wählen.
3. Der Launcher prüft alles und zeigt Fehler, Warnungen und Rechte. Fehler musst du beheben.
4. `<id>-<version>.scplugin` liegt jetzt neben deinem Ordner.

### Weg A: selbst weitergeben

Lade die Datei hoch, wo du willst – GitHub, deine Webseite, Discord. Nutzer installieren sie über **Einstellungen → Plugins →
Plugin-Datei installieren …**. Sie trägt die Markierung *Community*.

### Weg B: in den Katalog („Entdecken“)

Dann findet jeder dein Plugin direkt im Launcher und installiert es mit einem Klick.

1. Leg dir ein kostenloses Konto bei [GitHub](https://github.com/) an und ein **öffentliches** Repository für dein Plugin.
2. Dort: **Releases → Create a new release** → Version als Tag, z. B. `v1.0.0` → die `.scplugin`-Datei hineinziehen → veröffentlichen.
3. Klick die Datei im Release mit rechts an und kopiere den Link. Er sieht so aus:
   `https://github.com/du/dein-plugin/releases/download/v1.0.0/dein-plugin-1.0.0.scplugin`
4. Öffne [Submit a plugin](https://github.com/sicco0803/siccora-plugins/issues/new?template=submit-plugin.yml), füge den Link ein, beschreib
   das Plugin in ein paar Worten (am besten auf Englisch) und schick es ab.
5. Eine automatische Prüfung antwortet dort innerhalb weniger Minuten. Klappt etwas nicht, steht da, was. Beheb es, bearbeite deine
   Einreichung, und die Prüfung läuft noch einmal.
6. Danach nimmt Siccora Studio das Plugin in den Katalog auf. Das macht ein Mensch und kann etwas dauern.

**Was geprüft wird:** Dateiarten und Größe, Steckbrief und Rechte, kein Code aus dem Internet, keine versteckten Programme, ein Virenscan und ein
Probelauf ohne Netz. Das filtert offensichtliche Probleme heraus, ist aber keine Garantie.

**Updates** gehen genauso, mit einer höheren Version. Nutzer sehen sie im Feld **Updates** auf der Startseite und unter „Entdecken“. Nur das Konto, das eine Plugin-ID zuerst eingereicht hat, kann dafür Updates
veröffentlichen.

**Rechte:** Reiche nur ein, was du selbst geschrieben hast oder veröffentlichen darfst. Sag den Nutzern, welche Daten du wohin schickst. Halte
dich an die Bedingungen der Dienste, die du aufrufst, und benutze Logos anderer Firmen nicht so, als käme das Plugin von ihnen.

---

# Nachschlagen

## Wie die Abschottung funktioniert

Dein Plugin läuft in einem abgeschotteten Rahmen im Launcher, mit eigener Herkunft und einer strengen Inhaltsrichtlinie
(Content-Security-Policy). Praktisch heißt das:

| Erlaubt | Nicht möglich |
|---|---|
| Eigene `.js`, `.css`, Bilder und Schriften | `<script>` mit Code im HTML, `onclick="…"`, `eval`, `new Function` |
| Über `window.siccora` mit dem Launcher sprechen | `fetch`, XHR, WebSocket, `<img src="https://…">` – jeder direkte Netzzugriff |
| Bilder als `data:` und `blob:` | Etwas von CDNs oder anderen Seiten laden |
| Eigener kleiner Speicher über `siccora.storage` | `localStorage`, `IndexedDB`, Cookies |
| | `<iframe>`, Worker, Aufklappfenster, `alert`/`confirm`, wegnavigieren |
| | WebRTC, Kamera, Mikrofon, Zwischenablage |
| | An die Epic-Anmeldung, Einstellungen des Launchers oder andere Plugins kommen |

Alles, was die Abschottung verlässt, geht über `window.siccora`. Der Launcher prüft jeden Aufruf gegen die Rechte, die der Nutzer bestätigt hat.
Baue statt `confirm()` eine eigene kleine Rückfrage in deine Seite, z. B. „zum Bestätigen zweimal klicken“.

## plugin.json

```json
{
  "id": "my-plugin",
  "name": "My Plugin",
  "version": "1.0.0",
  "author": "Your Name",
  "description": "Short text users see before installing (max. 300 characters).",
  "homepage": "https://github.com/you/my-plugin",
  "entry": "index.html",
  "icon": "icon.svg",
  "minLauncher": "1.2.0",
  "permissions": { }
}
```

| Feld | Pflicht | Hinweise |
|---|---|---|
| `id` | ja | 3–41 Zeichen: `a-z`, `0-9`, `-`. Muss über alle Versionen gleich bleiben. |
| `name`, `author` | ja | höchstens 60 Zeichen |
| `shortName` | nein | kurzer Name fürs Menü, höchstens 24 Zeichen (ab Launcher 1.3.2); deine Seite zeigt weiter den vollen `name` |
| `version` | ja | `1.2.3` |
| `description` | nein | höchstens 300 Zeichen |
| `homepage` | nein | muss mit `https://` beginnen |
| `entry` | nein | Startseite, Standard `index.html` |
| `icon` | nein | `.png`, `.svg`, `.webp`, `.jpg` |
| `widget` | nein | kleine Seite für die Startseite des Launchers, siehe [Widgets](#widgets) (ab Launcher 1.3.2) |
| `minLauncher` | nein | älteste Launcher-Version, mit der dein Plugin läuft |
| `permissions` | nein | siehe unten – bitte nur um das, was du brauchst |
| `i18n` | nein | übersetzte Texte, siehe unten |

Der Launcher spricht elf Sprachen (`en`, `de`, `fr`, `es`, `it`, `pl`, `pt`, `nl`, `zh`, `ja`, `ko`). Schreib die Haupttexte auf Englisch und ergänze
Übersetzungen, wenn du magst. Fehlt eine, erscheint der Haupttext:

```json
"i18n": { "de": { "name": "Mein Plugin", "description": "Kurzer Text …", "labels": { "token": "Beispiel-Token" } } }
```

Chinesisch (`zh`), Japanisch (`ja`) und Koreanisch (`ko`) gibt es ab Launcher 1.3.4. Ältere Launcher installieren ein Plugin nicht, wenn
eine dieser Sprachen in `i18n` steht. Nutzt du sie dort, setze `"minLauncher": "1.3.4"`. Für `changes.json` gilt das nicht.

`labels` übersetzt das `label` eines Schlüssels. Übersetzungen ändern nur Texte, nie Rechte.

Unbekannte Felder oder Rechte werden abgelehnt. So kann niemand Rechte einschmuggeln, die erst ein späterer Launcher kennt.

## Rechte

Das Installationsfenster zeigt jedes Recht in verständlichen Worten. Bittet ein Update um **mehr**, wird der Nutzer darauf hingewiesen.

### `network` – Webdienste aufrufen

```json
"network": ["api.example.com", "cdn.example.com"]
```

Bis zu 10 Adressen. Nur `https`, Standard-Port, kein `nutzer:passwort@`. Kein `localhost`, keine IP-Adressen.
`"*.example.com"` erlaubt jede Unteradresse von `example.com` (nicht `example.com` selbst), auch auf Ports ab 1024 – gedacht für Dateiserver, deren
Name wechselt. Damit kommt man nie ins Heimnetz, es gehen keine Schlüssel dorthin, und geteilte Adressen (`*.github.io` …) werden abgelehnt. Nimm
es nur, wenn es nicht anders geht. Aufrufe gehen über `siccora.fetch` (siehe unten); Weiterleitungen folgt der Launcher nicht von selbst.

### `secrets` – API-Schlüssel und Token

```json
"secrets": [
  { "name": "token", "label": "Example API token", "domains": ["api.example.com"],
    "header": "Authorization", "format": "Bearer {value}" }
]
```

Der **Launcher** fragt den Nutzer in einem eigenen Fenster nach dem Wert und speichert ihn sicher: unter Windows verschlüsselt mit DPAPI, unter Linux im
Schlüsselbund des Systems (GNOME-Schlüsselbund, KWallet …), nie als Klartext. Ohne Schlüsselbund speichert Linux keine Token.
Dein Plugin **sieht den Wert nie**. Du gibst `auth: "token"` an `siccora.fetch`, und der Launcher fügt die Kopfzeile hinzu, aber nur für die genannten
`domains` (die auch unter `network` stehen müssen). `header` ist normalerweise `Authorization`, `format` ist `Bearer {value}` und muss `{value}` genau
einmal enthalten. Bis zu 5 Schlüssel.

### `storage` – Einstellungen merken

```json
"storage": true
```

Ein kleiner Speicher für dein Plugin (JSON-Werte, zusammen höchstens 1 MB). Wird gelöscht, wenn das Plugin entfernt wird.

### `notify` – kurze Hinweise

```json
"notify": true
```

Zeigt unten im Launcher eine kurze Meldung (höchstens 200 Zeichen, höchstens eine alle 3 Sekunden).

### `folder` – mit Dateien arbeiten, die der Nutzer auswählt

```json
"folder": { "access": "readwrite", "types": ["png", "jpg", "tga"] }
```

- `access`: `read` (lesen) oder `readwrite` (lesen und schreiben).
- `types`: Dateiendungen nur aus dieser Liste: `png jpg jpeg webp bmp gif tga tif tiff dds exr hdr txt csv
  json md log wav ogg mp3 flac fbx obj gltf glb`. Programme und Skripte sind nie möglich.

Der Nutzer wählt den Ordner oder die Dateien immer **selbst** im Fenster des Systems, nachdem der Launcher gesagt hat, was dein Plugin damit darf.
Dein Plugin bekommt eine Kennung und einen Namen, nie den vollen Pfad. Regeln:

- Windows, Programme, AppData, ganze Laufwerke und der Benutzerordner lassen sich nicht freigeben. Unter Linux gilt dasselbe für Systemordner
  (`/etc`, `/usr`, `/var` …), versteckte Ordner im Benutzerordner (`.config`, `.local`, `.ssh` …), `/home`, `/media` und eingehängte Laufwerke als Ganzes.
- Versteckte Ordner und Dateien (Name beginnt mit einem Punkt, z. B. `.git` oder `.vscode`) lassen sich weder freigeben noch auflisten, lesen oder schreiben.
- Verknüpfungen werden übersprungen; nichts außerhalb des freigegebenen Ordners ist erreichbar.
- Wird eine Datei überschrieben, wandert das Original in den **Papierkorb**.
- Der Zugriff endet, wenn der Launcher geschlossen oder dein Plugin ausgeschaltet wird.

⚠ Hat ein Plugin `folder` und `network` zugleich, bekommt der Nutzer eine deutliche Warnung, dass Dateien hochgeladen werden könnten. Kombiniere beides
nur, wenn es wirklich sein muss.

## Die `siccora`-Schnittstelle

Alle Funktionen geben Promises zurück. Fehler kommen als normale `Error` mit einem Text, den man Nutzern zeigen kann.

### Grundlagen

```js
const info = await siccora.ready();   // { lang: "de", plugin: { id, name, version } } – einmal am Anfang
await siccora.notify('Gespeichert!');  // braucht "notify"
```

### `fetch` (braucht `network`)

```js
const r = await siccora.fetch('https://api.example.com/status', {
  method: 'GET',                        // GET, POST, PUT, PATCH, DELETE
  headers: { Accept: 'application/json' },
  body: JSON.stringify({ a: 1 }),       // Text, höchstens 1 MB
  auth: 'token',                        // freiwillig: Name eines Schlüssels
  // bodyBase64: '…',                   // statt body: Inhalt einer Datei, höchstens 5 MB
  // binary: true,                      // Antwort immer als Base64 (Bytes unverändert)
});
// r = { status, headers, body }        – Antworten als Text oder JSON
// r = { status, headers, base64 }      – andere Antworten (höchstens 5 MB)
// r = { status: 0, secretMissing: 'token' } – der Nutzer hat den Schlüssel noch nicht eingegeben
const data = JSON.parse(r.body);
```

Grenze: 20 Aufrufe in 10 Sekunden. Cookies werden zwischen Aufrufen nicht behalten.

### `open` (braucht kein Recht)

```js
await siccora.open('https://example.com');   // der Launcher zeigt die Adresse und fragt; true, wenn geöffnet
```

### `secret` (braucht `secrets`)

```js
await siccora.secret.isSet('token');    // true / false – nie der Wert
await siccora.secret.request('token');  // der Launcher fragt den Nutzer; true, wenn gespeichert
await siccora.secret.clear('token');
```

### `storage` (braucht `storage`)

```js
await siccora.storage.set('options', { size: 2048 });
const o = await siccora.storage.get('options');   // null, wenn nicht vorhanden
await siccora.storage.remove('options');
const keys = await siccora.storage.keys();
```

### `folder` und `files` (brauchen `folder`)

```js
const dir = await siccora.folder.pick();          // { id, name, access } oder null bei Abbruch
const list = await siccora.folder.list(dir.id, '', true);   // { items: [{ path, dir, size, mtime }], truncated }
const { base64 } = await siccora.folder.read(dir.id, 'textures/rock.png');      // höchstens 20 MB
await siccora.folder.write(dir.id, 'out/rock.png', base64, false);
//   letzter Wert: false = Fehler, wenn vorhanden · true = Original in den Papierkorb · "unique" = rock_1.png …
await siccora.folder.release(dir.id);             // Zugriff vorzeitig zurückgeben

// Einzelne Dateien (Mehrfachauswahl), nur lesen. Mit einem Unterordner, dessen Name mit "_" beginnt,
// gibt es zusätzlich Schreibrecht in genau diesem Unterordner neben den Dateien (steht in der Abfrage):
const sel = await siccora.files.pick('_resized'); // { id, files: [{ path, size }], output: { id, name } | null }
```

Pfade sind immer relativ zum freigegebenen Ordner und benutzen `/`.

### `image` (braucht `folder`)

Der Launcher übernimmt die schwere Arbeit (Lanczos-Verfahren, 16 Bit und Transparenz bleiben erhalten). Du musst keine Megabytes durch die Abschottung
schieben:

```js
await siccora.image.info(dir.id, 'rock.png');                 // { width, height, mode, format, bits }
await siccora.image.thumb(dir.id, 'rock.png', 128);           // { base64, type } – kleine Vorschau als PNG
await siccora.image.resize(dir.id, 'rock.png', '_resized/rock.png',
  { width: 1024, height: 1024, unique: true });               // liefert { path, width, height, size, bits, sourceBits }
// Ziel in einer anderen Freigabe (z. B. einzelne Datei -> Ausgabeordner):
await siccora.image.resize(sel.id, 'rock.png', 'rock.png', { width: 512, height: 512 }, sel.output.id);
```

Eingabe: png, jpg, webp, bmp, tga, tif, gif. Ausgabe: png, jpg, webp, tga, tif, bmp (nach Dateiendung). Höchstens 16384 Pixel.

Zusätzliche Schalter für Spieltexturen (alle normalerweise aus):

| Schalter | Wirkung |
|---|---|
| `separateAlpha: true` | Der Alphakanal ist eine eigene Maske: Die Farbe bleibt erhalten, auch wo Alpha 0 ist |
| `normal: true` | Normal-Map: Die Vektoren werden wieder auf Länge 1 gebracht |
| `wrap: true` | Kachelbare Textur: Die Ränder werden mit der gegenüberliegenden Seite berechnet, keine Naht |

16-Bit-Farbe bleibt bei PNG → PNG erhalten, 16-Bit-Graustufen bei PNG und TIFF. Sonst hat das Ergebnis 8 Bit – vergleiche `bits` mit `sourceBits`.

## Widgets

Ein Plugin kann ein kleines Widget für die rechte Spalte der Launcher-Startseite mitbringen – zum Beispiel einen Status
auf einen Blick. Leg dafür eine zweite HTML-Seite an und trag sie in `plugin.json` ein:

```json
"widget": "widget.html",
"minLauncher": "1.3.2"
```

Das Widget läuft in derselben Sandbox mit denselben Rechten wie deine Plugin-Seite und teilt sich ihr `storage`.
Den Kasten und die Überschrift (den Namen deines Plugins) zeichnet der Launcher; ein- und ausschalten und sortieren
kann man Widgets über „Widgets anpassen“. Halte es klein und zeig nur an:

```js
const info = await siccora.ready();        // info.kind ist hier "widget", auf der Plugin-Seite "page"
siccora.widget.autoHeight();               // der Kasten wächst mit dem Inhalt (40–360 px)
// oder: siccora.widget.height(120);
document.body.onclick = () => siccora.showPage('status');   // öffnet deine Seite; die bekommt info.hint === "status"
```

Im Widget gehen `fetch`, `storage`, `secret.isSet` und `open`. Dialoge (`secret.request`, `folder`, `files`) und
`notify` gehören auf die Plugin-Seite. Widgets laufen nur, solange die Startseite offen ist.

## Aussehen und Sprache

Der Launcher lädt sein Grundaussehen vor deinem. So passt ein Plugin ohne Mehrarbeit dazu:

- Klassen: `.sc-card`, `.sc-btn`, `.sc-btn.ghost`, `.sc-btn.danger`, `.sc-muted`
- Farben: `--sc-bg`, `--sc-surface`, `--sc-raised`, `--sc-line`, `--sc-ink`, `--sc-muted`, `--sc-faint`,
  `--sc-brand`, `--sc-amber`, `--sc-ok`, `--sc-warn`, `--sc-bad`
- Schriften: `--sc-font-display`, `--sc-font-body` (wie im Design des Nutzers)
- Formen: `.sc-btn`, `.sc-card` und Formularfelder übernehmen Ecken, Füllungen und Ränder von selbst aus dem Design.
- Hintergrund: Plugins sind durchsichtig, der Hintergrund des Designs scheint durch. Male nicht die ganze Seite mit `--sc-bg` aus, und lass lieber
  einen inneren Bereich scrollen, statt eine feste Leiste mit Hintergrund zu bauen.

Dein eigenes CSS gewinnt immer. Für Texte liest du `info.lang` aus `siccora.ready()` (`de`, `en`, `fr`, `es`, `it`, `pl`, `pt`, `nl`) und nimmst sonst
Englisch.

## Grenzen

| | |
|---|---|
| Plugin-Datei | 20 MB |
| Entpackt / Anzahl Dateien | 50 MB / 500 Dateien |
| Erlaubte Dateien | `.html .htm .js .mjs .css .json .png .jpg .jpeg .gif .svg .webp .ico .woff .woff2 .ttf .otf .txt .md` |
| Speicher | 1 MB |
| `fetch` | 1 MB senden, 5 MB empfangen, 20 Aufrufe in 10 s |
| Ordner lesen / schreiben | 20 MB / 200 MB je Datei, 5000 Einträge je Liste |

Programme werden abgelehnt, auch umbenannte (z. B. eine `.exe`, die als `.png` gespeichert ist).

## Packen und Updates genauer

**Einstellungen → Plugins → Plugin-Datei erstellen …** macht Folgendes. Der Launcher

1. lässt weg, was nur fürs Entwickeln da ist (versteckte Dateien und Ordner wie `.git`, `node_modules`, `Thumbs.db`, ältere `.scplugin`-Dateien),
2. führt genau die Prüfungen aus, die auch beim Installieren laufen, dazu die Inhaltsprüfung unten,
3. zeigt dir Ergebnis und Rechte – Auffälligkeiten werden genannt, Fehler stoppen,
4. schreibt `<id>-<version>.scplugin` neben deinen Ordner und prüft die fertige Datei noch einmal, so wie es der Launcher eines Nutzers tun würde.

Ohne Launcher (z. B. in einem Skript) macht `python packaging/pack_plugin.py pfad\zu\my-plugin` aus dem Quellcode dasselbe.

### changes.json

Lege neben `plugin.json` eine Datei `changes.json` an. Beim Update zeigt der Launcher daraus „Was ist neu“, bevor der Nutzer zustimmt.

```json
{
  "1.1.0": {
    "en": ["Shows the player list", "Fixed: the counter started at 1"],
    "de": ["Zeigt die Spielerliste", "Behoben: Der Zähler begann bei 1"]
  },
  "1.0.1": ["Fixed: the page stayed empty without internet"]
}
```

- Je Version eine Liste mit höchstens 12 Punkten, jeder bis 240 Zeichen, reiner Text ohne Links oder HTML.
- Sprachen: `en`, `de`, `fr`, `es`, `it`, `pl`, `pt`, `nl`, `zh`, `ja`, `ko`. Fehlt die Sprache des Nutzers, sieht er Englisch. Eine Liste ohne Sprache gilt
  als Englisch.
- Lass ältere Versionen stehen. Wer eine Version übersprungen hat, sieht alle Änderungen seit seiner eigenen, höchstens fünf Versionen.
- Die Datei ist freiwillig. Fehlt sie, steht im Dialog, dass es zu dieser Version keine Beschreibung gibt. Fehler darin verhindern kein
  Update, beim Erstellen der Plugin-Datei weist dich der Launcher darauf hin.
- Launcher bis 1.3.1 zeigen die Hinweise noch nicht an, installieren das Update aber wie gewohnt.

### Der Plugin-Katalog („Entdecken“)

**Einstellungen → Plugins → Entdecken** zeigt Plugins, die die automatischen Prüfungen bestanden haben. So funktioniert er:

- Die Liste ist signiert. Der Launcher zeigt nur eine Liste mit gültiger Signatur und geht nie auf eine ältere zurück als die, die er schon hat.
- Jeder Eintrag nennt die genaue Datei (Größe und SHA-256) und die Rechte. Beim Installieren lädt der Launcher die Datei (nur von GitHub), prüft, ob sie
  genau zur Liste passt, und führt dann dieselben Prüfungen aus wie bei jeder Plugin-Datei. Der Nutzer bestätigt die Rechte trotzdem.
- Drei Abzeichen: **Automatisch geprüft** (alle automatischen Prüfungen bestanden), **Von Siccora geprüft** (zusätzlich von Siccora Studio angesehen; dafür
  braucht es eine zweite Signatur mit einem Schlüssel, der den Rechner von Siccora Studio nie verlässt) und **Offiziell** (von Siccora Studio entwickelt und
  signiert).
- Die Sperrliste gilt auch für Plugins aus dem Katalog.
- Notschalter: Wird der Schlüssel des Katalogs je gestohlen, widerruft ihn Siccora Studio mit dem Offline-Schlüssel. Der Launcher prüft das vor jeder
  Installation aus dem Katalog, merkt sich einen Widerruf dauerhaft und installiert nichts aus dem Katalog, wenn er nicht prüfen kann. Schon installierte
  Plugins bleiben; schädliche werden über die Sperrliste gestoppt.

### Inhaltsprüfung

Beim Packen, beim Installieren und im Entwicklermodus schaut sich der Launcher auch den Code deines Plugins an.

**Abgelehnt** wird, was ein ehrliches Plugin nie braucht:

- Code aus dem Internet nachladen (`<script src="https://…">`, `import("https://…")`, `@import` eines fremden Stylesheets, `importScripts`). Alles, was dein
  Plugin ausführt, muss im Plugin stecken.
- Ein Programm oder Archiv, das als Text versteckt ist (Base64 oder Hex, das wie eine `.exe`, ELF- oder ZIP-Datei beginnt).

**Als Warnung** erscheint – bei dir beim Packen, bei Nutzern beim Installieren:

- Text als Code ausführen (`eval`, `new Function`, `setTimeout("…")`); das ist ohnehin gesperrt,
- verschleierter Code (typisch für Verschleierungs-Werkzeuge); normal verkleinerter Code ist in Ordnung,
- Internetadressen im Code, die nicht unter `network` stehen,
- WebAssembly und einzelne Dateien über 5 MB.

Keine Prüfung kann beweisen, dass Code harmlos ist. Der eigentliche Schutz bleiben die Abschottung und die Rechte.

Beim Installieren prüft der Launcher Art und Größe jeder Datei, den Steckbrief, die Sperrliste und lässt, falls vorhanden, Windows Defender laufen. Danach merkt
er sich eine Prüfsumme: Ändert jemand später die Dateien auf der Festplatte, ist das Plugin gesperrt, bis es neu installiert wird.

**Updates:** `version` erhöhen, packen, weitergeben. Eine neuere Datei aktualisiert das Plugin; der Nutzer sieht die neue Version und wird gewarnt, wenn sie mehr
Rechte will. Gespeicherte Einstellungen bleiben. Schlüssel bleiben auch, außer deine neue Version meldet sie nicht mehr an oder
würde sie anders verschicken (anderer Server, Header oder Aufbau) – dann gibt der Nutzer sie neu ein. Ändert sich `author`, werden alle Schlüssel gelöscht.

## Sperrliste

Stellt sich ein Plugin als schädlich heraus, kann Siccora Studio es oder eine einzelne Version sperren. Der Launcher prüft die Liste
`plugin-blocklist.json` im Quellcode des Launchers alle paar Stunden und schaltet gesperrte Plugins aus. Die Liste kann nur sperren, nie etwas einschalten.

## Offizielle Plugins

Plugins, die **Siccora Studio** signiert hat (z. B. *Map Doctor*), sind als **Offiziell** markiert und dürfen einen Teil in Python enthalten (Recht
`native`), der mit vollen Rechten läuft, zum Beispiel um ein Unreal DevKit zu starten. Der Launcher prüft die Signatur beim Installieren und bei jedem Laden; jede
Änderung an den Dateien macht sie ungültig. Diese Stufe gibt es nicht für andere Entwickler und nie im Entwicklermodus.

Offizielle Plugins können außerdem eine kleine Leiste am unteren Rand zeigen, die beim Seitenwechsel stehen bleibt (`dock`), und einen Teil ihrer Seite
für ein eigenes Fensterelement reservieren (`siccora.area`).

## Wenn etwas nicht klappt

- **Mein Skript läuft nicht** – Code im HTML ist gesperrt: Leg ihn in eine `.js`-Datei und verbinde Knöpfe dort statt mit `onclick="…"`.
- **Aus dem Internet kommt nichts** – nimm `siccora.fetch` und trag die Adresse unter `network` ein.
- **„Unbekannte Felder“ oder „Unbekannte Rechte“** – prüf die Schreibweise in `plugin.json`; Unbekanntes wird abgelehnt.
- **Datei geändert, jetzt ist das Plugin gesperrt** – installierte Plugins haben eine Prüfsumme. Installier die `.scplugin` neu oder arbeite im
  Entwicklermodus.
- **Ich brauche `confirm()`** – gibt es in der Abschottung nicht; bau eine kleine Rückfrage in deine Seite.
