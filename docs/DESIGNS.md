# Make your own launcher design

A design changes how Siccora Launcher looks: colours, shapes, fonts, background, every single button. It never
changes what the launcher does. A design is **one file** with the ending `.scdesign` – you share it like a picture, or put it
into the launcher catalog, where everyone can install it with one click.

## Overview

| Question | Answer |
|---|---|
| Which language? | **CSS**, the language that styles web pages. Nothing else – no JavaScript, no HTML. |
| Do I have to write code? | **No.** The [design tool](https://launcher.siccora.com/designer/) writes the file for you. |
| What do I need? | A browser. For writing by hand also a text editor (Notepad is enough, [VS Code](https://code.visualstudio.com/) is nicer). |
| What comes out? | One file, e.g. `ocean.scdesign`, at most 512 KB. Inside it is plain CSS text |
| Windows and Linux? | The same file works on both. |
| Can a design do harm? | No. It can't run programs, can't read anything and can't contact the internet – the launcher checks this every time. |

## The easy way: design tool

1. Open [launcher.siccora.com/designer](https://launcher.siccora.com/designer/) in your browser. You see the launcher with
   example content.
2. Type a **name** at the top left.
3. **Whole design**: choose what to start from, then a colour mood, corners, fonts, background.
4. **Click any part** of the launcher – a button, a card, the menu – and change just that part. Many parts also have a look
   for *Mouse over* and *Active*.
5. Switch between the pages above the preview (Home, Games, Settings …). **Try out** lets you use the menu and see
   mouse-over effects, **Edit** goes back to changing things.
6. **Export design** → fill in your name and a short description → **Download file**. You get a file like `ocean.scdesign`.
7. In the launcher: **Settings → Appearance → Install design …** → pick the file. Done, it's active.

Good to know:

- Everything stays in your browser. Nothing is uploaded, there is no account.
- Want to change the design later? **Open design** in the tool brings everything back as you left it.
- The tool warns you when text gets hard to read.
- The ID of the design comes from its name in the tool. If you change the name, it becomes a new design.
- You can add your own CSS to an exported file. Put it at the end and keep in mind: if you open the file in the tool
  again and export it, your own additions are gone.

## Writing a design by hand

1. Create a text file and paste this:

   ```css
   /* @design
      id:      ocean
      name:    Ocean
      name-de: Ozean
      author:  Your name
      version: 1.0.0
      description: Calm blue design with round corners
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

   /* One single part: a brighter card while the mouse is over it */
   :root[data-theme="ocean"] .card:hover { border-color: var(--brand); }
   ```

2. Save it as `ocean.scdesign`. In the Windows Notepad choose **All files** as type, otherwise it becomes `ocean.scdesign.txt`.
3. Launcher → **Settings → Appearance → Install design …** → pick the file.
4. From now on work on the installed copy: **Open folder** shows it. Change it, save, press **F5** in the launcher – you see the
   change at once.

You can also copy one of the designs that ship with the launcher (program folder, `ui/themes`, they end with `.css`). Save the copy
under a new name, add an `id:` line and replace every `data-theme="…"` in it with that ID.

Files ending with `.css` from older guides still work.

### The two rules everything depends on

1. **Every design has an ID.** Lowercase letters, digits and `-` only, at most 30 characters. It is in the line `id:`. If that
   line is missing, the file name counts: `ocean.scdesign` has the ID `ocean`.
2. **Every rule starts with `:root[data-theme="<id>"]`.** Only then does it belong to your design.

```css
:root[data-theme="ocean"] .side { background: #0A1A24; }     /* correct */
.side { background: #0A1A24; }                                /* wrong: not tied to your design */
```

### The info block

Sits at the very top. Without it the launcher doesn't recognise the file.

| Field | Values | Meaning |
|---|---|---|
| `id` | e.g. `ocean` | The ID, see above. Needed for the catalog |
| `name` | text, max. 40 characters | Name in the design list |
| `name-xx` | text, optional | Name in another language: `name-de`, `name-es`, `name-fr`, `name-it`, `name-ja`, `name-ko`, `name-nl`, `name-pl`, `name-pt`, `name-zh` |
| `author` | text, max. 60 characters | Your name or nickname. Needed for the catalog |
| `version` | e.g. `1.0.0` | Three numbers with dots. Needed for the catalog, it finds updates by it |
| `description` | text, max. 200 characters | One sentence for the catalog. Other languages like the name: `description-de` and so on |
| `min-launcher` | e.g. `1.2.0` | Oldest launcher version the design works with, optional |
| `base` | `siccora` or `modern` | `siccora`: square corners, capitals, Oswald font. `modern`: round corners, normal text, Inter font, menu icons |
| `light` | `yes` or `no` | `yes` for light designs: soft shadows instead of dark borders, darker red and so on |
| `order` | number | Position in the list, smaller = higher up. Default 100 |
| `extras` | `hero`, `menu` | `hero`: large title image on the home page. `menu`: the design brings its own slim icon bar. For the menu styles "Icons and text" and "Text only" the launcher sets `data-menu="open"`, and the design then shows the bar at full width. All other designs get the menu styles from the launcher; use `var(--nav-w, 194px)` wherever something has to start next to the menu. Separate with a space |

## What you can change

### Colours and shapes with variables

Almost everything in the launcher uses these. Setting them is often enough:

| Variable | Used for |
|---|---|
| `--bg` | Window background |
| `--surface` | Cards, boxes, dialogs |
| `--raised` | Input fields, active menu item, picture placeholders |
| `--line`, `--line-soft` | Borders: clearly visible, subtle |
| `--ink`, `--muted`, `--faint` | Text: main, secondary, very subtle |
| `--brand` | Accent colour: main buttons, highlights |
| `--on-brand` | Text on the accent colour – must contrast with it |
| `--amber` | Second accent colour |
| `--ok`, `--danger` | Done, error and delete |
| `--warn` | Warnings inside plugins |
| `--radius`, `--radius-sm` | Corner radius of surfaces and of buttons (only with `base: modern`) |
| `--font-body`, `--font-display` | Font for text and for headings |
| `--ease` | Feel of animations |
| `--side` | Menu background (light designs) |
| `--art-a`, `--art-b`, `--art-base` | Gradient for items without a picture (light designs) |

### Single parts with CSS classes

| Class | What it is |
|---|---|
| `.side`, `.brand` | Menu bar, logo and name in it |
| `.nav`, `.nav.active`, `.nav .ico` | Menu item, the open one, menu icon |
| `.count` | Counter, e.g. running downloads |
| `#acc-open`, `#acc-name` | Account at the bottom |
| `main`, `.bar h1` | Content area, page title |
| `.home`, `.home-main`, `.home-head h2` | Home page and its headings |
| `.hero` | Large title image (only with `extras: hero`) |
| `.status-box` | Boxes on the right of the home page |
| `.tile`, `.card`, `.tile .img`, `.card .img` | Cards and their picture |
| `.tile-title`, `.card .title`, `.tile-sub` | Text on cards |
| `.btn`, `.btn.ghost`, `.btn.danger`, `.btn.small`, `.btn.big` | Buttons: main, quiet, delete, small, large |
| `.row`, `.job`, `.setting` | Rows: lists, downloads, settings |
| `.track`, `.fill` | Progress bar: empty and filled part |
| `.switch` | On/off switch |
| `.badge`, `.chip`, `.tab` | Labels, tabs |
| `.panel`, `.overlay`, `.toast` | Dialog, area behind it, short message at the bottom |
| `.more-menu`, `.more-item` | The "⋯" menu |
| `.note`, `.note.bad` | Info and error boxes |

Anything CSS can do works here: colours, gradients, borders, corners, shadows, font sizes, spacing, animations, the width of
the menu.

### Special shapes and effects

The launcher can draw cards and buttons in almost any shape, with the border following along. In the design tool click a part, then
**Corners**:

| Shape | Looks like |
|---|---|
| Curved in, Extra smooth | Corners bent inwards, or rounded very softly |
| Ticket | A round notch on the left and right |
| Wave | Wavy bottom edge |
| Folder tab | A tab at the top left, like a filing folder |
| Arrow | Pointed on the right, for buttons and menu items |
| Docked sign | Cards only: the corner wraps around a round sign (tick, star, lightning …) |

Under **Mouse over** there is more: **Shape grows** opens the shape while the mouse is over it, **Effect** adds a pulsing glow, a changing
border, a wobble or a rainbow.

By hand you can draw any shape you like with `border-shape` and `corner-shape`:

```css
:root[data-theme="ocean"] .tile { border: 2px solid var(--brand); border-radius: 14px; transition: border-shape .3s; }
:root[data-theme="ocean"] .tile { border-shape: polygon(round 10px, 0 0, 80% 0, 100% 30%, 100% 100%, 0 100%); }
:root[data-theme="ocean"] .tile:hover { border-shape: polygon(round 10px, 0 0, 60% 0, 100% 50%, 100% 100%, 0 100%); }
```

Good to know:

- **Linux** can't draw these shapes by itself yet, so the launcher converts them when it loads the design. They look almost the same
  (checked with WebKitGTK 2.52). Differences: shadows and glows around a shaped part are cut off, and `squircle` stays a normal round corner. `shape()` and
  `polygon()` are converted, `circle()` and others are not. Always set `border-radius` too: it is used wherever a shape can't be drawn.
- Everything outside the shape is cut off, text included. Leave enough space (`padding`).
- Let movement run only while the mouse is over something. Endless animations use power all the time.

### Your own background picture

Pictures have to be **inside** the file, as a `data:` address. The design tool does this for you: **Background → Own picture**.
By hand, use any "image to data URL" converter and keep the 512 KB limit in mind:

```css
:root[data-theme="ocean"] body { background: url("data:image/webp;base64,…") center / cover fixed; }
```

### Plugins

Plugins take their colours, fonts and button shapes from your design by themselves. You don't have to do anything.

## What is not possible

- **New functions, buttons, pages or texts.** A design only changes the look. For new functions you need a
  [plugin](https://launcher.siccora.com/guides/plugins/).
- **Anything from the internet.** Web addresses (`https://…`, `//…`) and `@import` are refused, so no design can report
  anything to anyone.
- **Your own fonts.** The launcher only loads its own: Inter, Oswald and what is installed on the computer. A font that is only
  on your computer looks different for everyone else.
- **The store window** of Fab and Epic. That is Epic's own web page.
- **Window frame and title bar.** They come from Windows or Linux.
- **Hiding important things.** It works technically, but please don't: without error messages, warnings or buttons a
  feature is simply missing in your design.

## Testing

Go through this list before you share a design:

1. **Every page:** Home, Games, Unreal Engine, Projects, Fab library, Downloads, Tools, Settings. In Settings every tab.
2. **A dialog:** for example the "⋯" menu on a card → an entry that asks you something. Cancel it again.
3. **Mouse and keyboard:** move over buttons and menu items. Press **Tab** – you have to see which button is selected.
4. **Readable text:** secondary text on cards, text on main buttons. The design tool checks the contrast for you.
5. **Small window:** make the window as small as it gets. Nothing may overlap.
6. **Long names:** games and projects with long names.
7. **If you can: the other system.** Windows and Linux use different browser engines; blur effects and shadows can look
   slightly different.

**A rule has no effect?** Then another rule is stronger. Make yours more exact, e.g.
`:root[data-theme="ocean"] .card .btn.ghost` instead of `.btn.ghost`. F5 loads all designs again.

**The design broke something?** It can only affect itself. Choose another design in Settings and everything is as before.

### Messages when installing

| Message | What to do |
|---|---|
| The info block `/* @design … */` is missing | It has to be at the very top of the file |
| The rules don't belong to this design | The ID (`id:` or file name) and `data-theme="…"` have to be the same |
| The design loads content from outside | Remove web addresses and `@import`, embed pictures as `data:` |
| Name of a built-in design | Choose another ID – in `id:` and in `data-theme` |
| Invalid file name | Only lowercase letters, digits and `-` |
| File too large | More than 512 KB, usually a picture. Make it smaller |

## Publishing

### In the launcher catalog

Everyone finds your design under **Settings → Appearance → Discover** and installs it with one click, updates included. You don't
need an account.

1. In the design tool: **Export design**, fill in **Your name**, **Version** and **Description**.
2. Open **Share it with everyone in the launcher catalog**, tick the confirmation and click **Submit design**.
3. You get the address of your **personal page**. Keep it: it shows whether your design was accepted, and if not, why. We don't ask
   for your email address. Until the decision you can withdraw the design there.
4. Siccora Studio looks at the design and approves it. That can take a few days. Then it is in the catalog, in every launcher within an
   hour or so.

Written by hand? Submit the file on [this page](https://launcher.siccora.com/designer/submit.html). The info block needs `id`, `name`,
`author`, `version` and `description`.

**What is checked:** the info block, the size, nothing from the internet, and readable text. The launcher is drawn with your
design, and that picture is also the preview in the catalog. You don't need a screenshot of your own.

**What is refused:** designs that hide warnings or buttons, add misleading text, or use logos and pictures without permission.

**New version:** raise the version number and submit again from the same browser. That is how we recognise you. On another computer, or
after clearing your browser data, add a short message so we know it is you. While a design is still waiting, submitting it again replaces it.

### On your own

You can also share the `.scdesign` file yourself, on your website, a forum or Discord. Nobody has to approve that. Add a screenshot and tell
people how to install it: *Settings → Appearance → Install design …* If they already have your design, the launcher asks whether to
replace it.

### Rights

Only use pictures you made yourself or are allowed to share. No logos or pictures of games and companies without
permission. State a licence if others may change your design, e.g. MIT or CC BY 4.0.

## Installing designs from others

- **From the catalog:** Settings → Appearance → **Discover** → **Install**. Click the picture to enlarge it.
- **From a file:** Settings → Appearance → **Install design …**
- **Updates:** the **Updates** box on the home page and the number at Discover show when there is a new version of a design from the catalog. You decide when to install it. Designs you changed
  yourself are never replaced without asking.
- **Remove:** choose the design, then **Remove this design**.
- **Where they are:** Windows `%LOCALAPPDATA%\SiccoraLauncher\themes`, Linux `~/.local/share/SiccoraLauncher/themes`.
  Updates of the launcher never touch this folder.
- A design can't access your account or your files. At worst it looks bad.

## For developers

Load order, later wins when rules are equally strong:

1. `styles.css` – the base look
2. `themes/_basis.css` – shared parts for `base: modern` and `light: yes`
3. the designs that ship with the launcher, each only for its own `data-theme`
4. your design, only while it is selected

With the source code you can also preview in a browser: run `python app/dev_server.py` and open `http://127.0.0.1:8765`.
Right-click → **Inspect** shows which rule wins.
