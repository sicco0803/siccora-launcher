// Siccora Launcher - Plugin-SDK (window.siccora). Vom Launcher vor jedes Plugin-HTML gesetzt.
// Alles laeuft ueber Nachrichten an den Launcher; der prueft jede Anfrage gegen die Rechte,
// die der Nutzer bei der Installation bestaetigt hat.
(() => {
  const pending = new Map();
  let seq = 0;
  let resolveReady;
  const ready = new Promise((r) => { resolveReady = r; });
  const info = {};
  const listeners = new Set();

  window.addEventListener('message', (e) => {
    if (e.source !== window.parent) return;
    const m = e.data;
    if (!m || m.siccora !== 1) return;
    if (m.type === 'init') {
      Object.assign(info, m.info || {});
      const root = document.documentElement;
      for (const [k, v] of Object.entries(m.theme || {})) root.style.setProperty(`--sc-${k}`, v);
      root.lang = info.lang || 'en';
      resolveReady(Object.freeze({ ...info }));
      return;
    }
    if (m.type === 'event') {
      for (const fn of listeners) { try { fn(m.data); } catch (err) { console.error(err); } }
      return;
    }
    const p = pending.get(m.id);
    if (!p) return;
    pending.delete(m.id);
    if (m.ok) p.resolve(m.result); else p.reject(new Error(m.error || 'Fehler'));
  });

  const req = (method, ...args) => new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    window.parent.postMessage({ siccora: 1, id, method, args }, '*');
  });

  const api = {
    /** Wartet, bis der Launcher Sprache und Farben geschickt hat. */
    ready: () => ready,
    /** Anfrage an eine in plugin.json unter "network" angemeldete https-Adresse.
     *  opts: { method, headers, body (Text), auth: "<secret-name>" }
     *  Antwort: { status, headers, body | base64, secretMissing? } */
    fetch: (url, opts = {}) => req('fetch', String(url), opts),
    storage: Object.freeze({
      get: (key) => req('storage.get', key),
      set: (key, value) => req('storage.set', key, value),
      remove: (key) => req('storage.remove', key),
      keys: () => req('storage.keys'),
    }),
    secret: Object.freeze({
      /** Ist das Token hinterlegt? (Den Wert selbst bekommt ein Plugin nie.) */
      isSet: (name) => req('secret.isSet', name),
      /** Launcher fragt den Nutzer in einem eigenen Dialog nach dem Wert. */
      request: (name) => req('secret.request', name),
      clear: (name) => req('secret.clear', name),
    }),
    /** Nur offizielle (signierte) Plugins mit Recht "native": Funktion im eigenen Python-Teil aufrufen. */
    native: (fn, ...args) => req('native.call', String(fn), args),
    /** Nur offizielle Plugins: Nachrichten aus dem eigenen Python-Teil (ctx["emit"]). */
    on: (fn) => { listeners.add(fn); },
    /** Nur offizielle Plugins: Bereich dieser Seite ({ x, y, w, h } in CSS-Pixeln), ueber den der Python-Teil
     *  ein eigenes Fensterelement legt. null = keiner. Der Launcher versteckt ihn selbst bei Seitenwechsel und Dialogen. */
    area: (rect) => req('area', rect),
    /** Nur die Leiste ("dock") offizieller Plugins: Hoehe in Pixeln (48-96), 0 = versteckt. */
    dock: (height) => req('dock', Number(height) || 0),
    /** Leiste oder Widget: die Seite des Plugins oeffnen. hint (nur Widget, z. B. "cook") kommt dort als info.hint an. */
    showPage: (hint) => req('page.show', hint == null ? '' : String(hint)),
    /** Nur Widgets (plugin.json "widget"): Hoehe des Widgets auf der Startseite (40-360 px).
     *  autoHeight() passt sie von selbst an den Inhalt an. */
    widget: Object.freeze({
      height: (px) => req('widget.height', Number(px) || 0),
      autoHeight: () => {
        let last = 0;
        const fit = () => {
          const h = Math.ceil(document.documentElement.getBoundingClientRect().height);
          if (h !== last) { last = h; req('widget.height', h).catch(() => {}); }
        };
        new ResizeObserver(fit).observe(document.documentElement);
        fit();
      },
    }),
    /** Kurzer Hinweis unten im Launcher. */
    notify: (text) => req('notify', String(text)),
    /** https-Seite im Browser des Nutzers oeffnen. Der Launcher zeigt die Adresse und fragt jedes Mal. Antwort true/false. */
    open: (url) => req('open', String(url)),
    /** Recht "folder": Der Nutzer waehlt selbst einen Ordner. Antwort { id, name, access } oder null.
     *  Pfade sind immer relativ zum gewaehlten Ordner, z. B. "Texturen/stein.png". */
    folder: Object.freeze({
      pick: () => req('folder.pick'),
      list: (id, sub = '', recursive = false) => req('folder.list', id, sub, recursive),
      read: (id, path) => req('folder.read', id, path),                       // { base64 }
      /** overwrite: false (Fehler, wenn vorhanden) | true (Original -> Papierkorb) | "unique" (name_1 ...) */
      write: (id, path, base64, overwrite = false) => req('folder.write', id, path, base64, overwrite),
      /** Freigabe zurueckgeben, z. B. beim Leeren einer Liste. */
      release: (id) => req('folder.release', id),
    }),
    /** Einzelne Dateien (Mehrfachauswahl) - nur lesen. Mit outSub (z. B. "_resized") gibt es zusaetzlich
     *  Schreibrecht in genau diesen Unterordner neben den Dateien.
     *  Antwort { id, files: [{ path, size }], output: { id, name } | null } oder null. */
    files: Object.freeze({
      pick: (outSub) => req('files.pick', outSub),
    }),
    /** Bilder im freigegebenen Ordner - der Launcher rechnet selbst (Lanczos, auch 16 Bit). */
    image: Object.freeze({
      info: (id, path) => req('image.info', id, path),                        // { width, height, mode, format }
      thumb: (id, path, size = 128) => req('image.thumb', id, path, size),    // { base64, type }
      /** opts: { width, height, overwrite, unique }. Zielformat = Endung von dst (png, jpg, webp, tga, tif, bmp).
       *  unique: vorhandenes Ziel nicht ersetzen, sondern name_1, name_2 ... waehlen. Antwort enthaelt den echten path. */
      // dstId: Ziel in einer anderen Freigabe (z. B. Einzeldatei -> Ausgabe-Ordner); sonst dieselbe wie id
      resize: (id, src, dst, opts, dstId) => req('image.resize', id, src, dst, opts, dstId),
    }),
  };
  Object.defineProperty(window, 'siccora', { value: Object.freeze(api), writable: false, configurable: false });
})();
