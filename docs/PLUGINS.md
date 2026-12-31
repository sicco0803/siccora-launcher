# Write your own launcher plugin

A plugin adds a function to Siccora Launcher: a panel for your game server, an image tool, a status page for your mod. It gets its
own entry in the menu and its own page. Plugins are built like a small web page and run **isolated**: a plugin can only do what it asks
for and what the user confirmed when installing it.

> Plugins are still marked **experimental** and are off by default. The interface may change; if it does, it's written here.

## Overview

| Question | Answer |
|---|---|
| Which language? | **HTML** for the content, **CSS** for the look, **JavaScript** for the function. |
| TypeScript, React, Vue …? | Yes, if you build it into plain `.js` files first. The launcher doesn't build anything. |
| Python, C#, C++, .exe? | No. Programs are refused. Python parts are only possible in official plugins signed by Siccora Studio. |
| What do I need? | The launcher and a text editor, e.g. [VS Code](https://code.visualstudio.com/). Nothing to install, no account. |
| How much do I have to know? | A button that does something is about 10 lines. Basic JavaScript is enough. |
| What comes out? | One file, `<id>-<version>.scplugin`, at most 20 MB |
| Windows and Linux? | The same file works on both. |

## What is possible and what isn't

| You can | You can't |
|---|---|
| Show your own page with text, pictures, tables, forms, charts, canvas | Change the launcher itself, its pages or its menu (for the look: [designs](https://launcher.siccora.com/guides/designs/)) |
| Call web services you named beforehand (`network`) | Reach any other address, your home network or `localhost` |
| Use API keys without ever seeing them (`secrets`) | Read passwords, the Epic sign-in or keys of other plugins |
| Read and write files in a folder **the user picks** (`folder`) | Browse the computer by yourself, see full paths, start programs |
| Have the launcher resize pictures, also TGA and 16 bit (`folder`) | Write `.exe`, `.dll`, `.bat`, `.py` or other programs |
| Remember settings, up to 1 MB (`storage`) | Use `localStorage`, cookies or IndexedDB |
| Show a short notice (`notify`) | Send system notifications, play in the background: the plugin only runs while its page is open |
| Open a web page in the user's browser – the launcher asks first | Open pop-ups or embed other web pages |
| Match the user's design and language without extra work | Start games or downloads, read the library of the user |

## Your first plugin in 10 minutes

### 1. Switch on plugins

Launcher → **Settings → Plugins** → turn on **Use plugins**, then **Developer mode**.

### 2. Create a folder with three files

For example `my-first-plugin`. First **`plugin.json`**, the fact sheet:

```json
{
  "id": "my-first-plugin",
  "name": "My first plugin",
  "version": "1.0.0",
  "author": "Your name",
  "description": "Counts clicks.",
  "entry": "index.html",
  "permissions": { "storage": true, "notify": true }
}
```

Then **`index.html`**, the page:

```html
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>My first plugin</title>
</head>
<body>
  <section class="sc-card">
    <h2 id="title">Hello!</h2>
    <p>Clicks so far: <strong id="count">0</strong></p>
    <button class="sc-btn" id="click">Click me</button>
  </section>
  <script src="app.js"></script>
</body>
</html>
```

And **`app.js`**, the function:

```js
const $ = (s) => document.querySelector(s);

siccora.ready().then(async (info) => {
  // info.lang is the language of the launcher: en, de, fr, es, it, pl, pt, nl, zh, ja, ko
  if (info.lang === 'de') $('#title').textContent = 'Hallo!';
  $('#count').textContent = (await siccora.storage.get('clicks')) || 0;
});

$('#click').onclick = async () => {
  const n = ((await siccora.storage.get('clicks')) || 0) + 1;
  await siccora.storage.set('clicks', n);
  $('#count').textContent = n;
  if (n % 10 === 0) siccora.notify(`${n} clicks!`);
};
```

### 3. Load it

**Settings → Plugins → Load folder …** → pick your folder. The plugin appears in the menu on the left, marked **DEV**. Click it.
With four or more plugins there is also an **All plugins** page, where users choose which plugins stay in the menu.

### 4. Change something

Edit a file, save, go to another page in the launcher and back. Your change is there.

Two things trip up almost everyone at the start:

- **JavaScript always goes into a `.js` file.** `<script>` with code in the HTML and `onclick="…"` are blocked.
- **`fetch()` doesn't work.** Use `siccora.fetch()` and name the address in `plugin.json`.

A template with an icon and comments is in the folder `plugin-template` of the
[source code](https://github.com/sicco0803/siccora-launcher).

## A useful example: call a web service

This is all it takes to show data from the internet. In `plugin.json` name the address:

```json
"permissions": { "network": ["api.github.com"] }
```

In `app.js`:

```js
async function showLatest() {
  const box = document.querySelector('#out');
  try {
    const r = await siccora.fetch('https://api.github.com/repos/sicco0803/siccora-launcher/releases/latest');
    if (r.status !== 200) throw new Error(`The server answered with ${r.status}.`);
    box.textContent = JSON.parse(r.body).name;
  } catch (err) {
    box.textContent = `That didn't work: ${err.message}`;
  }
}
showLatest();
```

Put text from the internet on the page with `textContent`, never with `innerHTML`.

## Testing

In developer mode your plugin has exactly the same limits as later for users. What works here works there.

**While developing**

- The launcher checks the folder every time it loads. If something is wrong in `plugin.json`, it says so in
  Settings → Plugins.
- Errors in JavaScript are invisible at first. Put these lines at the top of `app.js` while developing, then you see them on the page:

  ```js
  const showError = (text) => document.body.append(Object.assign(document.createElement('pre'), { textContent: text }));
  addEventListener('error', (e) => showError(`${e.message} (${e.filename}:${e.lineno})`));
  addEventListener('unhandledrejection', (e) => showError(e.reason?.message || String(e.reason)));
  ```

**Before you publish, go through this list**

1. **Every permission:** does the plugin really need it? Fewer permissions mean more trust.
2. **First start:** remove the plugin, install it again. Does it work without saved data?
3. **Without internet** and with a wrong API key: does a sentence appear that people understand?
4. **Cancel:** what happens if the user closes the folder dialog?
5. **Designs:** switch to a light and a dark one, e.g. Light and Siccora Ember. Is everything readable?
6. **Language:** set the launcher to a language you haven't translated. English should appear.
7. **Small window:** nothing cut off?
8. **The finished file:** create the plugin file, remove the DEV version and install the `.scplugin` like a user would. Read the
   permissions dialog – would you agree to it?
9. **If you can: the other system.** Windows and Linux use different browser engines.

## Publishing

### Create the plugin file

1. Raise `version` in `plugin.json` (`1.0.0` → `1.0.1`). The catalog only accepts higher numbers.
   For an update, write what is new into `changes.json` ([this is what the file looks like](#changes-json)).
2. **Settings → Plugins → Create plugin file …** → pick your folder.
3. The launcher checks everything and shows errors, warnings and permissions. Errors have to be fixed.
4. `<id>-<version>.scplugin` is now next to your folder.

### Way A: share it yourself

Upload the file wherever you like – GitHub, your website, Discord. Users install it with **Settings → Plugins → Install plugin
file …**. It is marked *Community*.

### Way B: into the catalog ("Discover")

Then everyone finds your plugin right in the launcher and installs it with one click.

1. Create a free account on [GitHub](https://github.com/) and a **public** repository for your plugin.
2. There: **Releases → Create a new release** → version as tag, e.g. `v1.0.0` → drag the `.scplugin` file into it → publish.
3. Right-click the file in the release and copy the link. It looks like this:
   `https://github.com/you/your-plugin/releases/download/v1.0.0/your-plugin-1.0.0.scplugin`
4. Open [Submit a plugin](https://github.com/sicco0803/siccora-plugins/issues/new?template=submit-plugin.yml), paste the link,
   describe the plugin in a few words, send.
5. An automatic check answers there within a few minutes. If something fails, it says what. Fix it, edit your submission, and
   the check runs again.
6. After that Siccora Studio adds the plugin to the catalog. This step is done by a person and can take a while.

**What is checked:** file types and size, fact sheet and permissions, no code loaded from the internet, no hidden programs, a virus scan and
a trial run without network. This is a filter for obvious problems, not a guarantee.

**Updates** go the same way with a higher version. Users see them in the **Updates** box on the home page and under Discover. Only the account that first submitted a plugin ID can publish updates for it.

**Rights:** only submit what you wrote yourself or are allowed to publish. Tell users which data you send where. Respect the terms of the
services you call, and don't use other companies' logos as if the plugin came from them.

---

# Reference

## How the sandbox works

Your plugin runs in a sandboxed frame inside the launcher, served from its own origin with a strict
Content-Security-Policy. In practice:

| Allowed | Not possible |
|---|---|
| Your own `.js` / `.css` / images / fonts | Inline `<script>`, `onclick="…"` attributes, `eval`, `new Function` |
| Talking to the launcher through `window.siccora` | `fetch`, XHR, WebSocket, `<img src="https://…">` – any direct network access |
| `data:` and `blob:` images | Loading anything from CDNs or other sites |
| Your own small storage via `siccora.storage` | `localStorage`, `IndexedDB`, cookies |
| | `<iframe>`, workers, pop-ups, `alert`/`confirm`, navigating away |
| | WebRTC, camera, microphone, clipboard |
| | Reaching the Epic login, launcher settings or other plugins |

Everything that leaves the sandbox goes through `window.siccora`, and the launcher checks every call against
the permissions the user confirmed. Use your own in-page dialogs instead of `confirm()` – e.g. "click twice to
confirm".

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

| Field | Required | Notes |
|---|---|---|
| `id` | yes | 3–41 characters: `a-z`, `0-9`, `-`. Must stay the same across versions. |
| `name`, `author` | yes | max. 60 characters |
| `shortName` | no | short name for the menu, max. 24 characters (launcher 1.3.2 or newer); your page keeps the full `name` |
| `version` | yes | `1.2.3` |
| `description` | no | max. 300 characters |
| `homepage` | no | must be `https://` |
| `entry` | no | start page, default `index.html` |
| `icon` | no | `.png`, `.svg`, `.webp`, `.jpg` |
| `widget` | no | small page for the launcher's home page, see [Widgets](#widgets) (launcher 1.3.2 or newer) |
| `minLauncher` | no | oldest launcher version your plugin works with |
| `permissions` | no | see below – ask only for what you need |
| `i18n` | no | translated texts, see below |

The launcher speaks eleven languages (`en`, `de`, `fr`, `es`, `it`, `pl`, `pt`, `nl`, `zh`, `ja`, `ko`). Write the main texts in English and add
translations if you like – missing ones fall back to the main text:

```json
"i18n": { "de": { "name": "Mein Plugin", "description": "Kurzer Text …", "labels": { "token": "Beispiel-Token" } } }
```

Chinese (`zh`), Japanese (`ja`) and Korean (`ko`) are new in launcher 1.3.4. Older launchers refuse to install a plugin whose `i18n`
contains one of them. If you use them there, set `"minLauncher": "1.3.4"`. `changes.json` is not affected.

`labels` translates the `label` of a secret. Translations only change texts, never permissions.

Unknown fields or permissions are rejected, so the file can't smuggle in rights a later launcher might know.

## Permissions

The install dialog lists every permission in plain language. If an update asks for **more**, the user is told.

### `network` – call web APIs

```json
"network": ["api.example.com", "cdn.example.com"]
```

Up to 10 host names. Only `https`, default port, no `user:password@`. No `localhost` or IP addresses.
`"*.example.com"` allows every subdomain of `example.com` (not `example.com` itself), also on ports from 1024 up – meant for
file servers whose name changes. It never reaches the home network, can't receive secrets, and shared hosts
(`*.github.io` …) are refused. Use it only if you must.
Calls go through `siccora.fetch` (see below); redirects are not followed automatically.

### `secrets` – API keys and tokens

```json
"secrets": [
  { "name": "token", "label": "Example API token", "domains": ["api.example.com"],
    "header": "Authorization", "format": "Bearer {value}" }
]
```

The **launcher** asks the user for the value in its own dialog and stores it securely: encrypted with Windows DPAPI on Windows, in the system keyring
(GNOME Keyring, KWallet …) on Linux – never as plain text. Without a keyring, Linux stores no tokens.
Your plugin **never sees it** – you pass `auth: "token"` to `siccora.fetch` and the launcher adds the header,
but only for the listed `domains` (which must also be in `network`). `header` defaults to `Authorization`,
`format` to `Bearer {value}` and must contain `{value}` exactly once. Up to 5 secrets.

### `storage` – remember settings

```json
"storage": true
```

A small key/value store for your plugin (JSON values, max. 1 MB in total). Deleted when the plugin is removed.

### `notify` – short notices

```json
"notify": true
```

Shows a short message at the bottom of the launcher (max. 200 characters, at most one every 3 seconds).

### `folder` – work with files the user picks

```json
"folder": { "access": "readwrite", "types": ["png", "jpg", "tga"] }
```

- `access`: `read` or `readwrite`.
- `types`: file extensions from this list only: `png jpg jpeg webp bmp gif tga tif tiff dds exr hdr txt csv
  json md log wav ogg mp3 flac fbx obj gltf glb`. Programs and scripts are never possible.

The user always chooses the folder or files **themselves** in a system file dialog, after a launcher prompt that
says what your plugin may do. Your plugin gets an ID and a name – never the full path. Rules:

- Windows, Program Files, AppData, whole drives and the user's profile folder can't be shared. On Linux the
  same applies to system folders (`/etc`, `/usr`, `/var` …), hidden folders in the home folder (`.config`,
  `.local`, `.ssh` …), `/home`, `/media` and mounted drives as a whole.
- Hidden folders and files (names starting with a dot, such as `.git` or `.vscode`) can't be shared, listed, read or written.
- Links/junctions/symlinks are skipped; nothing outside the shared folder is reachable.
- Overwriting a file moves the original to the **Recycle Bin** (Linux: the desktop's trash).
- Access ends when the launcher closes, or when your plugin is turned off.

⚠ If a plugin has both `folder` and `network`, the user gets a clear warning that files could be uploaded.
Only combine them if you really have to.

## The `siccora` API

All functions return Promises. Errors are thrown as normal `Error`s with a user-readable message.

### Basics

```js
const info = await siccora.ready();   // { lang: "de", plugin: { id, name, version } } – call once at start
await siccora.notify('Saved!');        // "notify"
```

### `fetch` (needs `network`)

```js
const r = await siccora.fetch('https://api.example.com/status', {
  method: 'GET',                        // GET, POST, PUT, PATCH, DELETE
  headers: { Accept: 'application/json' },
  body: JSON.stringify({ a: 1 }),       // text, max. 1 MB
  auth: 'token',                        // optional: name of a secret
  // bodyBase64: '…',                   // instead of body: a file's bytes, max. 5 MB
  // binary: true,                      // always answer with base64 (bytes unchanged)
});
// r = { status, headers, body }        – text/JSON responses
// r = { status, headers, base64 }      – binary responses (max. 5 MB)
// r = { status: 0, secretMissing: 'token' } – the user hasn't entered the secret yet
const data = JSON.parse(r.body);
```

Rate limit: 20 requests per 10 seconds. Cookies are not kept between calls.

### `open` (no permission needed)

```js
await siccora.open('https://example.com');   // the launcher shows the address and asks; true if opened
```

### `secret` (needs `secrets`)

```js
await siccora.secret.isSet('token');    // true / false – never the value
await siccora.secret.request('token');  // the launcher asks the user; true if stored
await siccora.secret.clear('token');
```

### `storage` (needs `storage`)

```js
await siccora.storage.set('options', { size: 2048 });
const o = await siccora.storage.get('options');   // null if not set
await siccora.storage.remove('options');
const keys = await siccora.storage.keys();
```

### `folder` and `files` (need `folder`)

```js
const dir = await siccora.folder.pick();          // { id, name, access } or null if cancelled
const list = await siccora.folder.list(dir.id, '', true);   // { items: [{ path, dir, size, mtime }], truncated }
const { base64 } = await siccora.folder.read(dir.id, 'textures/rock.png');      // max. 20 MB
await siccora.folder.write(dir.id, 'out/rock.png', base64, false);
//   overwrite: false = error if it exists · true = original to Recycle Bin · "unique" = rock_1.png …
await siccora.folder.release(dir.id);             // give the access back early

// Single files (multi-select). Read-only – plus, if you pass a sub-folder name starting with "_",
// write access to exactly that sub-folder next to the files (shown in the prompt):
const sel = await siccora.files.pick('_resized'); // { id, files: [{ path, size }], output: { id, name } | null }
```

Paths are always relative to the shared folder and use `/`.

### `image` (needs `folder`)

The launcher does the heavy lifting (Lanczos resampling, 16-bit and alpha preserved), so you don't push
megabytes through the sandbox:

```js
await siccora.image.info(dir.id, 'rock.png');                 // { width, height, mode, format, bits }
await siccora.image.thumb(dir.id, 'rock.png', 128);           // { base64, type } – small PNG preview
await siccora.image.resize(dir.id, 'rock.png', '_resized/rock.png',
  { width: 1024, height: 1024, unique: true });               // returns { path, width, height, size, bits, sourceBits }
// Different target share (e.g. single file -> output folder):
await siccora.image.resize(sel.id, 'rock.png', 'rock.png', { width: 512, height: 512 }, sel.output.id);
```

Input: png, jpg, webp, bmp, tga, tif, gif. Output: png, jpg, webp, tga, tif, bmp (by file extension). Max. 16384 px.

Optional flags for game textures (all off by default):

| Option | Effect |
|---|---|
| `separateAlpha: true` | Alpha is an independent mask: colour is kept even where alpha is 0 |
| `normal: true` | Normal map: vectors are brought back to length 1 |
| `wrap: true` | Tiling texture: the borders are computed with the opposite side, no seam |

16-bit colour is kept for PNG → PNG, 16-bit greyscale for PNG and TIFF. Otherwise the result has 8 bits –
compare `bits` with `sourceBits`.

## Widgets

A plugin can bring a small widget for the right column of the launcher's home page – for example a status at a glance.
Add a second HTML page and name it in `plugin.json`:

```json
"widget": "widget.html",
"minLauncher": "1.3.2"
```

The widget runs in the same sandbox with the same permissions as your plugin page and shares its `storage`.
The launcher draws the box and its title (your plugin's name), the user switches widgets on or off and orders them
with "Customize widgets". Keep it small and read-only:

```js
const info = await siccora.ready();        // info.kind is "widget" here, "page" on your plugin page
siccora.widget.autoHeight();               // the box follows your content (40–360 px)
// or: siccora.widget.height(120);
document.body.onclick = () => siccora.showPage('status');   // opens your page; it gets info.hint === "status"
```

In a widget, `fetch`, `storage`, `secret.isSet` and `open` work. Dialogs (`secret.request`, `folder`, `files`) and
`notify` belong to your plugin page. Widgets only run while the home page is open.

## Look and language

The launcher adds its base stylesheet before yours, so plugins look at home without extra work:

- Classes: `.sc-card`, `.sc-btn`, `.sc-btn.ghost`, `.sc-btn.danger`, `.sc-muted`
- Colours: `--sc-bg`, `--sc-surface`, `--sc-raised`, `--sc-line`, `--sc-ink`, `--sc-muted`, `--sc-faint`,
  `--sc-brand`, `--sc-amber`, `--sc-ok`, `--sc-warn`, `--sc-bad`
- Fonts: `--sc-font-display`, `--sc-font-body` (as in the user's design)
- Shapes: `.sc-btn`, `.sc-card` and form fields take corners, fills and borders from the user's design by themselves.
- Background: plugins are see-through, so the design's background shows. `--sc-bg` is its plain colour – don't paint
  the whole page with it, and let an inner area scroll instead of using a sticky bar with a background.

Your own CSS always wins. For text, read `info.lang` from `siccora.ready()` (`de`, `en`, `fr`, `es`, `it`,
`pl`, `pt`, `nl`) and fall back to English.

## Limits

| | |
|---|---|
| Package file | 20 MB |
| Unpacked size / files | 50 MB / 500 files |
| Allowed files | `.html .htm .js .mjs .css .json .png .jpg .jpeg .gif .svg .webp .ico .woff .woff2 .ttf .otf .txt .md` |
| Storage | 1 MB |
| `fetch` | 1 MB request, 5 MB response, 20 requests / 10 s |
| Folder read / write | 20 MB / 200 MB per file, 5000 entries per listing |

Executables are rejected even if renamed (e.g. an `.exe` saved as `.png`).

## Packing and updating in detail

In developer mode: **Settings → Plugins → Create plugin file …** → pick your plugin folder. The launcher

1. leaves out files that are only for development (hidden files and folders such as `.git`, `node_modules`,
   `Thumbs.db`, older `.scplugin` files),
2. runs exactly the checks it runs on install, plus the content check below,
3. shows you the result and the permissions – findings are listed, errors stop it,
4. writes `<id>-<version>.scplugin` next to your folder and checks the written file once more, the way a
   user's launcher would install it.

Without the launcher (e.g. in a build script): `python packaging/pack_plugin.py path\to\my-plugin` does the same.

### changes.json

Put a file named `changes.json` next to `plugin.json`. On an update the launcher uses it to show "What's new" before the user agrees.

```json
{
  "1.1.0": {
    "en": ["Shows the player list", "Fixed: the counter started at 1"],
    "de": ["Zeigt die Spielerliste", "Behoben: Der Zähler begann bei 1"]
  },
  "1.0.1": ["Fixed: the page stayed empty without internet"]
}
```

- One list per version with at most 12 items of up to 240 characters each, plain text without links or HTML.
- Languages: `en`, `de`, `fr`, `es`, `it`, `pl`, `pt`, `nl`, `zh`, `ja`, `ko`. If the user's language is missing, they see English. A list without a
  language counts as English.
- Keep the older versions in the file. Users who skipped a version see every change since their own, up to five versions.
- The file is optional. Without it the dialog says that there is no description for this version. Errors in it never block an update;
  the launcher points them out when you create the plugin file.
- Launchers up to 1.3.1 don't show the notes yet, but install the update as usual.

### Plugin catalog ("Discover")

**Settings → Plugins → Discover** lists plugins that passed the automatic checks; users install them with one
click. How it works:

- The list is signed. The launcher only shows a list with a valid signature and never goes back to an older
  list than the one it already has.
- Each entry names the exact file (size and SHA-256) and the plugin's permissions. On install the launcher
  downloads the file (only from GitHub), checks that it matches the list exactly and then runs the same checks as
  for any plugin file. The user still confirms the permissions.
- Three badges: **Automatically checked** (passed all automatic checks), **Reviewed by Siccora** (also looked
  at by Siccora Studio – this needs a second signature with a key that never leaves Siccora Studio's own PC) and
  **Official** (developed and signed by Siccora Studio).
- The blocklist applies to catalog plugins as well.
- Emergency switch: if the catalog key is ever stolen, Siccora Studio revokes it with its offline key
  (published as `catalog-revoked.json` with the launcher's source code). Launchers
  check this before every catalog install, remember a revocation permanently and install nothing from the catalog
  if they cannot check. Plugins that are already installed stay; harmful ones are stopped through the blocklist.

How to submit a plugin is described above under *Publishing*.

### Content check

On packing, installing and in developer mode the launcher also scans the code of your plugin.

**Rejected** – an honest plugin never needs this:
- loading code from the internet (`<script src="https://…">`, `import("https://…")`, `@import` of a remote
  stylesheet, `importScripts`) – everything your plugin runs must be inside the plugin,
- a program or archive hidden as text (Base64 or hex data that starts like an `.exe`, ELF or ZIP file).

**Shown as a warning** – to you when packing and to users when they install:
- running text as code (`eval`, `new Function`, `setTimeout("…")`) – blocked at runtime anyway,
- obfuscated code (typical output of obfuscation tools); plain minified code is fine,
- web addresses in your code that are not listed under `network`,
- WebAssembly, single files larger than 5 MB.

No scan can prove that code is harmless – the sandbox and your permissions remain the actual protection.

When installing, the launcher checks the file type and size of every file, the manifest, the blocklist and
(if available) runs Windows Defender. After installing it remembers a checksum: if anyone changes your files on
disk afterwards, the plugin is blocked until it's reinstalled.

**Updates:** bump `version`, pack, share. Installing a newer file updates the plugin; the user sees the new
version and is warned if it asks for more permissions. Stored settings stay. Secrets stay
too, unless your new version no longer declares them or would send them differently (another server, header or
format) – the user then enters them again. If `author` changes, all secrets are deleted.

## Blocklist

Siccora Studio can block a plugin (or one version of it) if it turns out to be harmful. Launchers check
`plugin-blocklist.json` in the launcher's source code every few hours and turn blocked
plugins off. The list can only block, never enable anything.

## Official plugins

Plugins signed by **Siccora Studio** (e.g. *Map Doctor*) are marked **Official** and may include a Python part
(`native` permission) that runs with full rights – for example to start an Unreal DevKit. The launcher verifies
the Ed25519 signature on install and every time it loads; any change to the files invalidates it. This tier is
not available to third-party plugins, and never in developer mode.

Official plugins may also show a small bar at the bottom of the window that stays while you switch pages
(`dock`, e.g. the mini player of *Music*) and reserve part of their page for a native element (`siccora.area`).

## Troubleshooting

- **My script doesn't run** – no inline scripts: move code into a `.js` file and attach events in JS instead of
  `onclick="…"`.
- **`fetch is not allowed` / nothing loads** – use `siccora.fetch` and list the host under `network`.
- **"Unknown fields" / "Unknown permissions"** – check spelling in `plugin.json`; unknown keys are rejected.
- **Changed a file, now the plugin is blocked** – installed plugins are checksummed; reinstall the
  `.scplugin`, or use developer mode while working on it.
- **Need `confirm()`** – not available in the sandbox; build a small in-page confirmation instead.
