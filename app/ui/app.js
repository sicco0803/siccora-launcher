'use strict';

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const PAGE = 120; // so viele Karten auf einmal zeichnen, Rest beim Scrollen

// Epics Cover sind 1200x1600 (entpackt ~7,7 MB je Bild). Der Bildserver
// liefert auf Wunsch eine passende Groesse - 2x Kartenbreite reicht fuer scharfe Anzeige.
function thumb(url, width = 336) {
  if (!url) return '';
  try {
    const u = new URL(url);  // Servername exakt pruefen, nicht nur "kommt irgendwo in der Adresse vor"
    if (u.protocol === 'https:' && u.hostname === 'cdn1.epicgames.com' && !u.search) {
      u.search = `?h=${Math.round(width * 4 / 3)}&w=${width}&resize=1&quality=medium`;
      return u.toString();
    }
  } catch { /* keine gueltige Adresse - unveraendert lassen */ }
  return url;
}

const state = { openLogs: new Set(), logs: {}, activity: {}, openRepair: new Set(), repair: {}, fabTab: 'library', settingsTab: 'general', settingsAdv: false, pluginPane: 'installed', catalog: null, designPane: 'installed', designs: null, designShots: {}, local: null, view: 'home', library: null, fab: null, projects: null, thumbs: {}, fabProject: null, shown: 0, list: [] };
let api;

// Deutsche Texte sind die Uebersetzungs-Schluessel (siehe i18n.js)
const TITLES = { plugins: 'Alle Plugins', tools: 'Werkzeuge', crashes: 'Abstürze', cleanup: 'Speicher aufräumen', account: 'Konto verwalten', home: 'Übersicht', games: 'Spiele', unreal: 'Unreal Engine', projects: 'UE-Projekte', fab: 'Fab-Bibliothek', store: 'Store', downloads: 'Downloads', settings: 'Einstellungen' };
const FAB_ACTION = { ASSET_PACK: 'Zum Projekt', CODE_PLUGIN: 'In Engine', COMPLETE_PROJECT: 'Als Projekt' };
const STATUS = { queued: 'Wartet', running: 'Läuft', paused: 'Pausiert', done: 'Fertig', failed: 'Fehler', cancelled: 'Abgebrochen' };
const OPEN = ['queued', 'running', 'paused'];
let jobs = [];
// Designs kommen aus ui/themes/*.css (vom Backend gelesen, siehe ui/themes/DESIGNS.md)
// state.themes bleibt erhalten, auch wenn state.settings nach dem Speichern geleert wird
const themeList = () => state.themes || (state.settings && state.settings.themes) || [{ id: 'siccora', name: 'Siccora (default)', names: {}, base: 'siccora', light: false, extras: [] }];
// Anzeigename in der aktuellen Sprache (name-xx im Infoblock), sonst der englische name
const themeName = (x) => (x.names && x.names[LANG]) || x.name;
const themeInfo = (id) => themeList().find((x) => x.id === id) || themeList().find((x) => x.id === 'ember') || themeList().find((x) => x.id === 'siccora') || themeList()[0];
const themeHas = (extra) => (themeInfo(document.documentElement.dataset.theme).extras || []).includes(extra);

// Farben eines Designs fuer die Vorschau-Kacheln in den Einstellungen: aus den geladenen
// Stylesheets (Grundwerte :root, dann die Regel des Designs), bei eigenen Designs aus deren CSS
const PREVIEW_VARS = ['--bg', '--surface', '--raised', '--line', '--ink', '--muted', '--brand'];
const safeColor = (v) => /^[#\w(),.%\s-]{1,60}$/.test(v) ? v : '';
function themeColors(x) {
  const out = {};
  const sels = [':root', x.base === 'modern' ? ':root[data-theme-base="modern"]' : '', `:root[data-theme="${x.id}"]`];
  for (const sel of sels) {
    if (!sel) continue;
    for (const sheet of document.styleSheets) {
      let rules;
      try { rules = sheet.cssRules; } catch { continue; }
      for (const r of rules) {
        if (r.selectorText !== sel) continue;
        for (const k of PREVIEW_VARS) { const v = safeColor(r.style.getPropertyValue(k).trim()); if (v) out[k] = v; }
      }
    }
  }
  if (x.user && userCss[x.id]) {
    for (const k of PREVIEW_VARS) {
      const m = userCss[x.id].match(new RegExp(`${k}\\s*:\\s*([^;}]+)`));
      const v = m && safeColor(m[1].trim());
      if (v) out[k] = v;
    }
  }
  return out;
}
const themeStyle = (x) => Object.entries(themeColors(x)).map(([k, val]) => `--p${k.slice(2)}:${val}`).join(';');

// Kacheln eigener Designs: deren Farben stehen nur in ihrer CSS-Datei, also fuer die Auswahl einmal nachladen
function loadTileColors() {
  for (const x of themeList()) {
    if (!x.user || x.catalog || x.id in userCss) continue;
    call('theme_css', x.id).then((r) => {
      if (!(x.id in userCss)) userCss[x.id] = shapeFallback(r.css || '');
      document.querySelector(`[data-theme-pick="${CSS.escape(x.id)}"]`)?.setAttribute('style', themeStyle(x));
    }, () => {});  // fehlerhafte Datei: Meldung kommt beim Auswaehlen
  }
}

// Alle Design-Dateien laden (jede wirkt nur bei ihrem data-theme) - so wechselt das Design sofort
function loadThemeFiles(list) {
  return Promise.all(list.filter((x) => !x.user).map((x) => new Promise((done) => {
    if (document.querySelector(`link[data-theme-file="${CSS.escape(x.id)}"]`)) return done();
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = `themes/${encodeURIComponent(x.id)}.css`;
    link.dataset.themeFile = x.id;
    link.onload = () => builtinShapes(link).then(done);
    link.onerror = () => done();
    document.head.appendChild(link);
    setTimeout(done, 1500);
  })));
}

// Linux: besondere Formen auch in den mitgelieferten Designs nachbilden (shapes.js)
async function builtinShapes(link) {
  if (!shapeFallback.needed()) return;
  try {
    const css = await (await fetch(link.href)).text(), all = shapeFallback(css);
    if (all === css) return;
    const el = document.createElement('style');
    el.textContent = all.slice(css.length);  // nur die zusaetzlichen Regeln
    link.after(el);
  } catch (err) { console.error('shapes', err); }
}

function applyTheme(id, s = {}) {
  const info = themeInfo(id);
  const root = document.documentElement;
  root.dataset.theme = info.id;
  if (info.base === 'modern') root.dataset.themeBase = 'modern'; else delete root.dataset.themeBase;
  if (info.light) root.dataset.themeLight = ''; else delete root.dataset.themeLight;
  // Menue-Darstellung: gilt fuer jedes Design. Designs mit "extras: menu" (Cinematic) haben ihre eigene schmale Leiste
  // und bekommen fuer die ausgeklappte Fassung data-menu="open"; alle anderen regelt styles.css ueber data-nav
  const own = (info.extras || []).includes('menu'), style = s.menuStyle || '';
  root.dataset.menu = own && (style ? style !== 'slim' : s.menuExpanded) ? 'open' : '';
  root.dataset.nav = own && style === 'slim' ? '' : style;
  setUserTheme(info.user ? info.id : null);
  placeNav();
}

// Menue links (fast alle Designs) oder oben (Lumen)? Nur links wirken die Regeln fuer die schmale Leiste
function placeNav() {
  document.body.classList.toggle('nav-left', $('.side').offsetHeight > innerHeight / 2);
  fitNav();
}

// Eigene Designs (Datenordner/themes): CSS kommt geprueft vom Backend und wirkt nur, solange das
// Design gewaehlt ist - ein fehlerhaftes eigenes Design kann so die anderen nicht verstellen.
const userCss = {};
async function setUserTheme(id, fresh = false) {
  let el = $('#user-theme');
  if (!el) {
    el = document.createElement('style');
    el.id = 'user-theme';
    document.head.appendChild(el);  // nach allen Design-Dateien -> gewinnt bei gleicher Spezifitaet
  }
  el.dataset.id = id || '';
  if (!id) { el.textContent = ''; return; }
  if (fresh || !(id in userCss)) {
    try {
      userCss[id] = shapeFallback((await call('theme_css', id)).css || '');
    } catch (err) {
      userCss[id] = '';
      toast(err.message);
    }
  }
  if (el.dataset.id === id) { el.textContent = userCss[id]; placeNav(); }  // inzwischen kein anderes gewaehlt
}

function toast(msg) {
  if (!msg) return;  // z. B. vom Nutzer abgebrochen - nichts zu melden
  const el = $('#toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (el.hidden = true), 4000);
}

// Rueckfrage im Launcher-Design statt des Browser-Fensters ("127.0.0.1 says").
// Erster Absatz = Frage, Rest = Erklaerung. Antwort: true/false.
// Mit input: { value } gibt es ein Eingabefeld; Antwort: der Text oder null.
function askConfirm(message, { ok = 'OK', cancel = 'Abbrechen', danger = false, input = null, news = null } = {}) {
  const [title, ...rest] = message.split('\n\n');
  $('#ask-title').textContent = title;
  $('#ask-body').innerHTML = rest.map((para) => `<p>${esc(para).replace(/\n/g, '<br>')}</p>`).join('');
  if (news?.length) {  // "Was ist neu" (Plugin-Update): nach dem ersten Absatz, je Version ein Block
    $('#ask-body p').insertAdjacentHTML('afterend', `<div class="ask-news" tabindex="0">${news.map((n) => `<h3>${esc(t('Was ist neu in {v}', { v: n.version }))}</h3>
      <ul class="update-notes">${n.items.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`).join('')}</div>`);
  }
  const yes = $('#ask-ok');
  const no = $('#ask-cancel');
  yes.textContent = t(ok);
  no.textContent = cancel ? t(cancel) : '';
  no.hidden = !cancel;  // reine Meldung: nur ein Knopf
  yes.className = danger ? 'btn danger' : 'btn';
  const dlg = $('#askdlg');
  const field = $('#ask-input');
  field.hidden = !input;
  field.value = input?.value || '';
  field.maxLength = input?.maxLength || 60;
  field.type = input?.secret ? 'password' : 'text';
  const before = document.activeElement;
  dlg.hidden = false;
  if (input) { field.focus(); field.select(); } else (danger ? no : yes).focus(); // bei Riskantem steht der Fokus auf dem sicheren Knopf
  return new Promise((resolve) => {
    const done = (answer) => {
      dlg.hidden = true;
      dlg.onkeydown = yes.onclick = no.onclick = dlg.onclick = null;
      before?.focus?.();
      resolve(input ? (answer ? field.value : null) : answer);
    };
    yes.onclick = () => done(true);
    no.onclick = () => done(false);
    dlg.onclick = (e) => { if (e.target === dlg) done(false); };
    dlg.onkeydown = (e) => {
      if (e.key === 'Escape') done(false);
      if (input && e.key === 'Enter' && e.target === field) done(true);
      if (!input && e.key === 'Tab') { e.preventDefault(); (document.activeElement === yes ? no : yes).focus(); }
    };
  });
}

// Fenster schliessen, waehrend Downloads laufen (Aufruf aus main.py)
window.askClose = async () => {
  if (!$('#askdlg').hidden) return;
  if (state.view === 'store' || state.view === 'account') await show('downloads'); // der Store liegt sonst ueber dem Dialog
  // Engine-Download von Epics Linux-Seite laesst sich nicht pausieren - er wird abgebrochen
  const engine = jobs.some((j) => j.linux && j.status === 'running' && j.action !== 'uninstall');
  const sure = await askConfirm(`${t('Downloads laufen noch')}\n\n${t(engine ? 'Beim Schließen wird der Engine-Download abgebrochen und der bisher geladene Teil gelöscht.' : 'Beim Schließen wird der Download pausiert. Nach dem nächsten Start kannst du ihn unter „Downloads“ an derselben Stelle fortsetzen.')}`,
    { ok: 'Trotzdem schließen', cancel: 'Zurück' });
  if (sure) call('close_app');
};

// Aus dem Menue im Infobereich (main.py): Bereich oeffnen bzw. melden, warum ein Start nicht ging.
// Ist gerade ein Dialog oder die Anmeldung offen, bleibt der Launcher dort.
window.trayShow = async (view) => {
  if (!document.querySelector('.overlay:not([hidden])') && state.view !== view) await show(view);
};
window.trayProblem = async (res) => {
  if (state.view === 'store' || state.view === 'account') await show('home'); // sonst laege der Store ueber der Meldung
  if (res.error) toast(res.error);
  else await openPartner(res);
};

// Fehler der Oberflaeche ins Fehlerprotokoll (und mit debug.flag ins Debug-Protokoll). Nicht: Fehler, die das
// Backend schon gemeldet hat, und bewusste Abbrueche (leere Meldung, z. B. "Epic Launcher schliessen" abgelehnt)
let uiErrors = 0;
function reportUiError(kind, text) {
  if (!text || uiErrors++ > 50 || !api) return;
  try { Promise.resolve(api.debug_event(kind, String(text).slice(0, 2000))).catch(() => {}); } catch { /* egal */ }
}
window.addEventListener('error', (e) => reportUiError('error', `${e.message} @ ${e.filename}:${e.lineno}`));
window.addEventListener('unhandledrejection', (e) => {
  const r = e.reason;  // WebKit (Linux) laesst die Meldung im Stapel weg - darum beides
  if (!r?.fromBackend && (r?.message ?? r)) reportUiError('promise', r?.message ? `${r.message}\n${r.stack || ''}` : r);
});

async function call(name, ...args) {
  let res = await api[name](...args);
  // Installation, die auch der Epic Launcher fuehrt: erst arbeiten, wenn er geschlossen ist -
  // sonst arbeiten beide mit unterschiedlichem Stand an denselben Dateien
  while (res && res.eglRunning) {
    if (!(await askConfirm(t('Bitte schließe zuerst den Epic Launcher.\n\n„{title}“ ist auch im Epic Launcher eingetragen. Damit beide auf demselben Stand bleiben, muss er geschlossen sein: rechts unten im Infobereich auf das Epic-Symbol klicken und „Beenden“ wählen.',
      { title: res.title || '' }), { ok: 'Erneut prüfen' }))) throw new Error('');
    res = await api[name](...args);
  }
  if (res && res.error) throw Object.assign(new Error(res.error), { fromBackend: true });  // schon im Fehlerprotokoll
  return res;
}

function ago(ts) {
  if (!ts) return '';
  const min = Math.round((Date.now() / 1000 - ts) / 60);
  if (min < 1) return t('gerade eben');
  if (min < 60) return t('vor {n} Min.', { n: min });
  if (min < 1440) return t('vor {n} Std.', { n: Math.round(min / 60) });
  const days = Math.round(min / 1440);
  return days === 1 ? t('gestern') : t('vor {n} Tagen', { n: days });
}

// --- Sprache & Spiele-Bereich ----------------------------------------------
async function setLanguage(lang) {
  LANG = lang;
  await call('set_language', lang);
  applyStatic();
}

// Der Launcher ist aufs Arbeiten ausgerichtet - der Spiele-Bereich laesst sich ausblenden
function applyGamesVisibility(visible) {
  $('.nav[data-view="games"]').hidden = !visible;
  if (!visible && state.view === 'games') show('home');
}

// --- Anmeldung -----------------------------------------------------------
async function refreshAccount() {
  const acc = await call('account');
  $('#acc-dot').classList.toggle('on', acc.loggedIn);
  $('#acc-name').textContent = acc.loggedIn ? acc.name : t('Nicht angemeldet');
  $('#acc-open').title = acc.loggedIn ? acc.name : ''; // lange Namen werden abgeschnitten
  $('#acc-open').disabled = !acc.loggedIn;
  $('#acc-manage').hidden = $('#acc-arrow').hidden = $('#acc-logout').hidden = $('#acc-switch').hidden = !acc.loggedIn;
  $('#login').hidden = acc.loggedIn;
  if (!acc.loggedIn) await showSavedAccounts();
  return acc.loggedIn;
}

$('#login-open').onclick = () => call('open_login_page');
$('#login-start').onclick = async () => {
  $('#login-error').textContent = '';
  $('#login-status').textContent = t('Anmeldefenster ist offen – bitte dort anmelden …');
  await call('start_login');
};

// Rueckruf aus dem Anmeldefenster (main.py start_login), sobald Epic den Code geliefert hat
// Beim Ab-/Anmelden alles vergessen, was zum Konto gehoert - nie die Startseite des vorigen Kontos zeigen
function forgetAccountData() {
  state.library = state.fab = state.projects = state.home = state.storageHtml = state.free = null;
  state.homeAt = 0;
  state.storeOpened = {}; // Store neu oeffnen - die alte Seite gehoert noch zum vorigen Konto
  state.storeUrl = null;
}

// Gemerkte Konten: im Fenster "Konto wechseln" und, wenn niemand angemeldet ist, in der Anmeldung
const accountRow = (a, use) => `<div class="acc-row"><span title="${esc(a.name)}">${esc(a.name)}</span>
    <button class="btn small" data-acc-use="${esc(a.id)}">${esc(t(use))}</button>
    <button class="btn ghost small" data-acc-forget="${esc(a.id)}" data-name="${esc(a.name)}">${esc(t('Entfernen'))}</button></div>`;

async function showSavedAccounts() {
  const { others } = await call('accounts');
  $('#login-saved').hidden = !others.length;
  $('#login-saved').innerHTML = others.length ? `<p class="hint">${esc(t('Gemerkte Konten'))}</p><div class="acc-list">${others.map((a) => accountRow(a, 'Anmelden')).join('')}</div>` : '';
}

async function openAccounts() {
  if (state.view === 'store' || state.view === 'account') await show('home'); // das Browser-Element laege sonst ueber dem Fenster
  const { current, others } = await call('accounts');
  $('#accdlg-error').textContent = '';
  $('#accdlg-list').innerHTML = `<div class="acc-list">
    ${current ? `<div class="acc-row"><span title="${esc(current.name)}">${esc(current.name)}</span><span class="dlc-state ok">${esc(t('Angemeldet'))}</span></div>` : ''}
    ${others.map((a) => accountRow(a, 'Wechseln')).join('')}</div>`;
  $('#accdlg').hidden = false;
  $('#accdlg-close').focus();
}

async function afterAccountChange() {
  $('#accdlg').hidden = true;
  forgetAccountData();
  $('#content').innerHTML = `<p class="loading">${esc(t('Lade Bibliothek …'))}</p>`;
  await refreshAccount();
  await show('home');
  toast(t('Angemeldet als {name}', { name: $('#acc-name').textContent }));
}

$('#acc-switch').onclick = () => openAccounts().catch((err) => toast(err.message));
$('#accdlg-close').onclick = () => { $('#accdlg').hidden = true; };
$('#accdlg').addEventListener('keydown', (e) => { if (e.key === 'Escape') $('#accdlg').hidden = true; });
$('#accdlg-add').onclick = async () => {
  try {
    await call('start_login', true);
    $('#accdlg-error').textContent = '';
    toast(t('Anmeldefenster ist offen – bitte dort anmelden …'));
  } catch (err) { $('#accdlg-error').textContent = err.message; }
};
for (const box of ['#accdlg-list', '#login-saved']) {
  $(box).addEventListener('click', async (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    const error = $(box === '#accdlg-list' ? '#accdlg-error' : '#login-error');
    const buttons = [...$(box).querySelectorAll('button')];
    error.textContent = '';
    try {
      if (b.dataset.accForget) {
        if (!(await askConfirm(t('„{name}“ entfernen?\n\nDer Launcher vergisst die Anmeldung dieses Kontos. Installierte Spiele und Programme bleiben auf dem PC.', { name: b.dataset.name }),
          { ok: 'Entfernen', danger: true }))) return;
        buttons.forEach((x) => { x.disabled = true; });
        await call('forget_account', b.dataset.accForget);
      } else {
        buttons.forEach((x) => { x.disabled = true; });
        const res = await call('switch_account', b.dataset.accUse);
        if (!res.expired) return await afterAccountChange();
      }
      await (box === '#accdlg-list' ? openAccounts() : showSavedAccounts());
      if (b.dataset.accUse) error.textContent = t('Die Anmeldung dieses Kontos ist abgelaufen. Bitte melde es neu an.');
    } catch (err) {
      error.textContent = err.message;
      buttons.forEach((x) => { x.disabled = false; });
    }
  });
}

window.onEpicLogin = async (res) => {
  if ((!res || !res.ok) && $('#login').hidden) { // weiteres Konto: das bisherige bleibt angemeldet
    const text = (res && res.error) || t('Anmeldung fehlgeschlagen – bitte erneut versuchen.');
    if ($('#accdlg').hidden) toast(text); else $('#accdlg-error').textContent = text;
    return;
  }
  if (res && res.ok && $('#login').hidden) { await afterAccountChange(); return; }
  if (!res || !res.ok) {
    $('#login-error').textContent = (res && res.error) || t('Anmeldung fehlgeschlagen – bitte erneut versuchen.');
    $('#login-status').textContent = t('Es öffnet sich Epics Anmeldefenster. Dein Passwort geht nur an Epic – diese App sieht es nie.');
    return;
  }
  forgetAccountData();
  await refreshAccount();
  const s = await call('settings');
  show(s.showGames ? 'games' : 'unreal');
  autoCheckUpdates(true);
};
$('#login-send').onclick = async () => {
  $('#login-error').textContent = '';
  const res = await call('login', $('#login-text').value);
  $('#login-text').value = '';
  if (!res.ok) { $('#login-error').textContent = res.error; return; }
  forgetAccountData();
  await refreshAccount();
  show(state.view);
};
$('#acc-logout').onclick = async () => {
  if (state.view === 'store' || state.view === 'account') await show('downloads'); // das Browser-Element laege sonst ueber der Anmeldung
  await call('logout');
  forgetAccountData();
  $('#content').innerHTML = '';
  refreshAccount();
};

// --- Daten ---------------------------------------------------------------
async function loadLibrary(refresh = false) {
  if (!state.library || refresh) state.library = await call('library', refresh);
  return state.library;
}

function rebuildEngineFilter() {
  if (!state.fab) return;
  const sel = $('#filter-engine');
  const current = sel.value;
  const engines = [...new Set(state.fab.items.flatMap((i) => i.engines))]
    .sort((a, b) => b.localeCompare(a, undefined, { numeric: true }));
  sel.innerHTML = `<option value="">${esc(t('Alle UE-Versionen'))}</option>` +
    engines.map((e) => `<option>${esc(e)}</option>`).join('');
  sel.value = current;
}

async function loadProjects(refresh = false) {
  if (!state.projects || refresh) state.projects = await call('projects', refresh);
  return state.projects;
}

function fabCategoryOf(a) { return a.categories[0] || ''; }

function rebuildFabFilters() {
  if (!state.fab) return;
  const items = state.fab.items;
  const typeSel = $('#filter-type');
  const catSel = $('#filter-cat');
  const curType = typeSel.value;
  const curCat = catSel.value;
  const count = (list, key) => list.reduce((m, a) => { const k = key(a); if (k) m.set(k, (m.get(k) || 0) + 1); return m; }, new Map());
  const opts = (map) => [...map].sort((x, y) => x[0].localeCompare(y[0])).map(([k, n]) => `<option value="${esc(k)}">${esc(k)} (${n})</option>`).join('');
  typeSel.innerHTML = `<option value="">${esc(t('Alle Typen'))}</option>${opts(count(items, (a) => a.type))}`;
  typeSel.value = curType;
  if (typeSel.value !== curType) typeSel.value = '';
  const inType = items.filter((a) => !typeSel.value || a.type === typeSel.value);
  catSel.innerHTML = `<option value="">${esc(t('Alle Kategorien'))}</option>${opts(count(inType, fabCategoryOf))}`;
  catSel.value = curCat;
  if (catSel.value !== curCat) catSel.value = '';
}

const newestEngine = (a) => a.engines.reduce((m, e) => (e.localeCompare(m, undefined, { numeric: true }) > 0 ? e : m), '');
const FAB_SORT = {
  title: (x, y) => x.title.localeCompare(y.title),
  category: (x, y) => (x.type || '').localeCompare(y.type || '') || fabCategoryOf(x).localeCompare(fabCategoryOf(y)) || x.title.localeCompare(y.title),
  seller: (x, y) => (x.seller || '').localeCompare(y.seller || '') || x.title.localeCompare(y.title),
  engine: (x, y) => newestEngine(y).localeCompare(newestEngine(x), undefined, { numeric: true }) || x.title.localeCompare(y.title),
};

async function loadFab(refresh = false) {
  if (!state.fab || refresh) {
    state.fab = await call('fab', refresh);
    state.cached = new Set(state.fab.epicCached || []); // schon in Epics Vault-Cache
    rebuildEngineFilter();
    rebuildFabFilters();
  }
  return state.fab;
}

// installierbar = direkt ladbar ODER schon in Epics Vault-Cache
const versionUsable = (v) => v.downloadable || state.cached?.has(v.artifactId);

// --- Ansichten -----------------------------------------------------------
function matches(text) {
  const q = $('#search').value.trim().toLowerCase();
  return !q || text.toLowerCase().includes(q);
}

function stateFilter(item) {
  const f = $('#filter-state').value;
  return !f || (f === 'installed' && item.installed) || (f === 'update' && item.updateAvailable);
}

function busy(appName) {
  return jobs.find((j) => j.appName === appName && OPEN.includes(j.status));
}

// Knoepfe je Zustand - gleich fuer Spiele, Engines und DevKits
// Kurzer Stand eines Auftrags: Entfernen meldet keinen Fortschritt, darum ohne Prozent
function jobBadge(job) {
  if (job.action === 'uninstall' && job.status === 'running') return t('Wird entfernt …');
  if (job.action === 'move' && job.status === 'running') return `${t('Verschiebe …')} ${Math.floor(job.progress)} %`;
  if (job.status !== 'running' || job.phase === 'verify' && !job.verifyTotal) return t(STATUS[job.status]);
  return `${t(STATUS[job.status])} · ${Math.floor(job.progress)} %`;
}

// Teilt sich das Programm den Ordner mit einem anderen (UEFN mit Fortnite), ist das Update nur im Epic Launcher sicher
function updateButton(i) {
  const app = esc(i.appName);
  if (!i.sharedWith) return `<button class="btn small" data-update="${app}">${esc(t('Update'))}</button>`;
  return `<button class="btn small" data-epic-update="${app}" data-title="${esc(i.title)}" data-shared="${esc(i.sharedWith)}"
    title="${esc(t('Update über den Epic Launcher'))}">${esc(t('Update über Epic'))}</button>`;
}

// Spiele von Ubisoft und EA: Epic hat nur die Lizenz, installiert und gestartet wird im Launcher des Herstellers
async function installViaPartner(appName, store) {
  toast(t('{store} wird geöffnet …', { store }));
  await openPartner(await call('open_partner', appName));
}

async function uninstallViaPartner(appName, title, store) {
  if (!(await askConfirm(t('Deinstallieren über {store}\n\n„{title}“ wird von {store} verwaltet und auch dort deinstalliert. Jetzt {store} öffnen?',
    { title, store }), { ok: t('{store} öffnen', { store }) }))) return;
  await openPartner(await call('uninstall_partner', appName));
}

async function openPartner(res) {
  if (!res.missing) return true;
  if (await askConfirm(t('{store} fehlt\n\nDieses Spiel braucht {store}, das auf diesem PC nicht installiert ist. Installiere es zuerst von der Seite des Herstellers und versuche es dann noch einmal.',
    { store: res.store }), { ok: 'Seite öffnen' })) await call('open_url', res.url);
  return false;
}

// Zurueck aus einem anderen Fenster: wurde ein Ubisoft-/EA-Spiel inzwischen dort installiert oder deinstalliert?
const partnerInstalls = (lib) => lib.items.filter((i) => i.partner && i.installed).map((i) => `${i.appName}|${i.path}`).sort().join('\n');
window.addEventListener('focus', async () => {
  const before = state.library;
  if (state.partnerChecking || !before?.items.some((i) => i.partner)) return;
  state.partnerChecking = true;
  try {
    const lib = await call('library');
    // nur, wenn die Bibliothek inzwischen nicht anderweitig neu geladen wurde (z. B. Kontowechsel)
    if (state.library === before && partnerInstalls(lib) !== partnerInstalls(before)) {
      state.library = lib;
      if (['games', 'home'].includes(state.view)) render();
    }
  } catch { /* beim naechsten Mal */ }
  state.partnerChecking = false;
});

async function updateInEpic(appName, title, other) {
  if (!(await askConfirm(t('Update über den Epic Launcher\n\n„{title}“ liegt im selben Ordner wie „{other}“. Beide teilen sich Dateien, deshalb kann nur der Epic Launcher sie sicher aktualisieren.\n\nÖffne ihn und starte das Update dort in der Bibliothek. Danach zeigt der Siccora Launcher die neue Version von selbst an.',
    { title, other }), { ok: 'Epic Launcher öffnen' }))) return;
  await call('open_epic_launcher');
  state.epicWait = appName;
}

// Zurueck aus dem Epic Launcher: nachsehen, ob das Update dort fertig ist
window.addEventListener('focus', async () => {
  const app = state.epicWait;
  if (!app || state.epicChecking) return;
  state.epicChecking = true;
  try {
    const before = state.library?.items.find((i) => i.appName === app)?.version;
    let lib = await call('library');
    const now = lib.items.find((i) => i.appName === app);
    // aktualisiert, aber auf eine neuere Version als uns bekannt: Epics Stand frisch holen
    if (now?.updateAvailable && before && now.version !== before) lib = await call('check_updates', true) || lib;
    if (!lib.items.find((i) => i.appName === app)?.updateAvailable) {
      state.epicWait = null;
      state.library = lib;
      if (['games', 'unreal', 'home'].includes(state.view)) render();
    }
  } catch { /* beim naechsten Mal */ }
  state.epicChecking = false;
});

function itemActions(i, extra = '', tile = false) {
  const app = esc(i.appName);
  const job = busy(i.appName);
  if (job) return `<button class="btn ghost small" data-view-go="downloads" data-job-app="${app}">${esc(jobBadge(job))}</button>`;
  if (!i.installed && i.partner) return `<button class="btn small" data-partner="${app}" data-store="${esc(i.partner)}"
    title="${esc(t('Wird über {store} installiert', { store: i.partner }))}">${esc(t('Installieren'))}</button>`;
  if (!i.installed) return `<button class="btn small" data-install="${app}">${esc(t('Installieren'))}</button>`;
  // in der Box sitzen Update (neben dem Namen) und Entfernen (X oben rechts) woanders
  // Sichtbar: Update/Starten; alles Weitere im Menue "⋯" (sonst brechen die Knoepfe in zwei Zeilen um)
  const entry = (attrs, label, cls = '') => `<button class="more-item${cls}" ${attrs}>${esc(t(label))}</button>`;
  const menu = i.partner ? entry(`data-folder="${esc(i.path)}"`, 'Ordner öffnen')  // den Rest macht der andere Launcher
    + entry(`data-partner-remove="${app}" data-title="${esc(i.title)}" data-store="${esc(i.partner)}"`, t('Deinstallieren über {store}', { store: i.partner }), ' danger') : [
    // nur, wo es optionale Inhalte gibt (unbekannt = anzeigen, bis der Launcher es weiss)
    i.kind !== 'game' && i.hasOptions !== false ? entry(`data-options="${app}"`, 'Optionen') : '',
    entry(`data-folder="${esc(i.path)}"`, 'Ordner öffnen'),
    i.kind !== 'dlc' ? entry(`data-move="${app}"`, 'Verschieben') : '',
    entry(`data-repair="${app}" title="${esc(t('Dateien prüfen und defekte neu laden'))}"`, 'Prüfen'),
    tile ? '' : entry(`data-uninstall="${app}" data-title="${esc(i.title)}"`, 'Entfernen', ' danger'),
  ].join('');
  return (i.updateAvailable && !tile ? updateButton(i) : '') + extra +
    `<span class="more"><button class="btn ghost small more-btn" data-more="1" aria-haspopup="menu" aria-expanded="false"
      title="${esc(t('Weitere Aktionen'))}" aria-label="${esc(t('Weitere Aktionen'))}">⋯</button>
      <span class="more-menu" role="menu" hidden>${menu}</span></span>`;
}

// Menue "⋯" oeffnen/schliessen. Offen haengt es direkt am <body>: in der Kachel wuerde es von deren
// Zeichen-Optimierung (content-visibility) abgeschnitten bzw. von der Hover-Verschiebung mitbewegt.
function closeMoreMenus() {
  document.querySelectorAll('.more-menu:not([hidden])').forEach((m) => {
    m.hidden = true;
    const btn = m.moreBtn;
    btn?.setAttribute('aria-expanded', 'false');
    if (btn?.isConnected) btn.after(m); else m.remove();  // zurueck in die Kachel (oder weg, wenn neu gezeichnet)
  });
}
function toggleMore(btn) {
  const menu = btn.nextElementSibling;
  const open = !!menu && menu.hidden;
  closeMoreMenus();
  if (!open) return;
  menu.moreBtn = btn;
  document.body.appendChild(menu);
  menu.hidden = false;
  btn.setAttribute('aria-expanded', 'true');
  const r = btn.getBoundingClientRect();
  const w = menu.offsetWidth, h = menu.offsetHeight;
  menu.style.left = `${Math.max(8, r.left + w + 8 <= innerWidth ? r.left : r.right - w)}px`;  // nach rechts, sonst nach links
  menu.style.top = `${r.bottom + h + 6 > innerHeight ? r.top - h - 4 : r.bottom + 4}px`;
}
document.addEventListener('click', (e) => { if (!e.target.closest('.more, .more-menu')) closeMoreMenus(); });
// Klick auf einen Punkt im offenen Menue: das haengt am <body>, die Auswertung sitzt aber in #content.
// Menue zurueck in die Kachel und den Klick dort noch einmal ausloesen.
document.addEventListener('click', (e) => {
  const item = e.target.closest('.more-menu .more-item');
  if (!item || $('#content').contains(item)) return;
  if (!item.closest('.more-menu').moreBtn?.isConnected) { closeMoreMenus(); return; }
  closeMoreMenus();
  // neues Ereignis statt item.click(): ein Klick auf dasselbe Element waehrend seines eigenen Klicks
  // ignoriert der Browser
  if (!item.disabled) item.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
});
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeMoreMenus(); });

// F5: Stylesheets (Grundlook + alle Designs) frisch laden - zum Basteln an Designs ohne Neustart.
// Nur CSS, die Seite selbst bleibt (offene Ansicht, laufende Downloads usw. bleiben unberuehrt).
document.addEventListener('keydown', (e) => {
  if (e.key !== 'F5') return;
  e.preventDefault();
  const stamp = Date.now();
  for (const link of document.querySelectorAll('link[rel="stylesheet"]')) {
    const url = new URL(link.getAttribute('href'), location.href);
    url.searchParams.set('v', stamp);
    link.href = url.href;
  }
  const own = $('#user-theme')?.dataset.id;
  if (own) setUserTheme(own, true);
  toast(t('Designs neu geladen.'));
});
window.addEventListener('resize', closeMoreMenus);
document.addEventListener('scroll', closeMoreMenus, true);

// --- DLCs: haengen am Spiel; ohne Spiel nicht installierbar ------------------------
function dlcsOf(appName) {
  return (state.library?.items || []).filter((i) => i.kind === 'dlc' && i.parent === appName);
}

function dlcLink(g) {
  if (g.partner) return '';  // DLCs verwaltet der andere Launcher
  const list = dlcsOf(g.appName);
  if (!list.length) return '';
  const inst = list.filter((d) => d.installed).length;
  const upd = list.some((d) => d.installed && d.updateAvailable);
  return `<button class="link dlc-link" data-dlcs="${esc(g.appName)}">${esc(t('DLCs: {i} von {n} installiert', { i: inst, n: list.length }))}${upd ? ` · ${esc(t('Update'))}` : ''}</button>`;
}

function openDlcs(appName) {
  const game = state.library?.items.find((i) => i.appName === appName);
  if (!game) return;
  const list = dlcsOf(appName).sort((a, b) => a.title.localeCompare(b.title));
  const dlg = $('#dlcdlg');
  $('#dlc-title').textContent = t('DLCs – {title}', { title: game.title });
  const row = (d) => {
    const job = busy(d.appName);
    let state_ = d.installed ? t('Installiert') : t('Nicht installiert');
    let btns = '';
    if (job) state_ = jobBadge(job);
    else if (!game.installed) btns = '';
    else if (!d.installed) btns = `<button class="btn small" data-dlc-install="${esc(d.appName)}">${esc(t('Installieren'))}</button>`;
    else {
      btns = (d.updateAvailable ? `<button class="btn small" data-dlc-update="${esc(d.appName)}">${esc(t('Update'))}</button>` : '')
        + `<button class="btn ghost small" data-dlc-remove="${esc(d.appName)}" data-title="${esc(d.title)}">${esc(t('Entfernen'))}</button>`;
    }
    return `<div class="dlc-row"><span class="dlc-name" title="${esc(d.title)}">${esc(d.title)}</span>
      <span class="dlc-state${d.installed && !job ? ' ok' : ''}">${esc(state_)}</span><span class="dlc-btns">${btns}</span></div>`;
  };
  $('#dlc-body').innerHTML = `${game.installed ? '' : `<p class="note">${esc(t('Installiere zuerst das Spiel – seine DLCs werden dann automatisch mitinstalliert.'))}</p>`}
    <div class="dlc-list">${list.map(row).join('')}</div>`;
  const missing = list.filter((d) => !d.installed && !busy(d.appName));
  $('#dlc-all').hidden = !game.installed || !missing.length;
  const refresh = async () => { await pollDownloads.once(); openDlcs(appName); };
  const run = async (fn) => { try { await fn(); } catch (err) { toast(err.message); } await refresh(); };
  $('#dlc-all').onclick = () => run(async () => { for (const d of missing) await call('install', d.appName); toast(t('Zur Warteschlange hinzugefügt.')); });
  dlg.querySelectorAll('[data-dlc-install]').forEach((b) => { b.onclick = () => run(() => call('install', b.dataset.dlcInstall)); });
  dlg.querySelectorAll('[data-dlc-update]').forEach((b) => { b.onclick = () => run(() => call('update', b.dataset.dlcUpdate)); });
  dlg.querySelectorAll('[data-dlc-remove]').forEach((b) => {
    b.onclick = async () => {
      if (!(await askConfirm(t('„{title}“ wirklich entfernen?', { title: b.dataset.title }), { ok: 'Entfernen', danger: true }))) return;
      run(() => call('uninstall', b.dataset.dlcRemove));
    };
  });
  $('#dlc-close').onclick = () => { dlg.hidden = true; state.dlcOpen = null; };
  state.dlcOpen = appName;
  dlg.hidden = false;
}

function gameCard(g) {
  const job = busy(g.appName);
  const badge = g.installed ? `<span class="badge ok">${esc(t('Installiert'))}</span>` : '';
  const img = g.image ? `<img src="${esc(thumb(g.image))}" loading="lazy" decoding="async" alt="">` : '';
  const remove = g.installed && !g.partner && !job ? `<button class="tile-x" data-uninstall="${esc(g.appName)}" data-title="${esc(g.title)}" title="${esc(t('Entfernen'))}" aria-label="${esc(t('{title} entfernen', { title: g.title }))}">✕</button>` : '';
  const update = g.installed && g.updateAvailable && !job ? updateButton(g) : '';
  const start = g.installed && !job ? `<button class="btn small" data-start="${esc(g.appName)}" data-title="${esc(g.title)}">${esc(t('Starten'))}</button>` : '';
  return `<article class="card" data-app="${esc(g.appName)}">
    <div class="img">${img}${badge}${remove}</div>
    <div class="body">
      <div class="tile-name"><div class="title" title="${esc(g.title)}">${esc(g.title)}</div>${update}</div>
      ${g.developer ? `<div class="sub">${esc(g.developer)}</div>` : ''}
      ${dlcLink(g)}
      <div class="actions${start ? ' game-actions' : ''}">${itemActions(g, start, true)}</div>
    </div></article>`;
}

function fabCard(a) {
  const img = a.image ? `<img src="${esc(a.image)}" loading="lazy" decoding="async" alt="">` : '';
  const engines = a.engines.slice(-3).map((e) => `<span class="chip">${esc(e.replace('UE_', ''))}</span>`).join('');
  const usable = a.versions.some(versionUsable);
  const badge = a.downloadable ? ''
    : usable ? `<span class="badge ok">${esc(t('Im Epic-Cache'))}</span>`
      : `<span class="badge">${esc(t('Nur im Editor'))}</span>`;
  return `<article class="card">
    <div class="img">${img}${badge}</div>
    <div class="body">
      <div class="title" title="${esc(a.title)}">${esc(a.title)}</div>
      <div class="sub">${esc(a.seller || '')}</div>
      <div class="cat">${a.type ? `<button class="link" data-fab-type="${esc(a.type)}">${esc(a.type)}</button>` : ''}${fabCategoryOf(a) ? ` › <button class="link" data-fab-cat="${esc(fabCategoryOf(a))}" data-fab-cat-type="${esc(a.type || '')}">${esc(fabCategoryOf(a))}</button>` : ''}</div>
      <div class="chips">${engines}</div>
      <div class="actions">
        ${usable && FAB_ACTION[a.kind] ? `<button class="btn small" data-fab="${esc(a.id)}">${esc(t(FAB_ACTION[a.kind]))}</button>` : ''}
        <button class="btn ghost small" data-url="${esc(a.url)}">${esc(t('Auf Fab'))}</button>
      </div>
    </div></article>`;
}

function projectCard(p) {
  const thumb = state.thumbs[p.uproject];
  const img = thumb ? `<img src="${esc(thumb)}" alt="">`
    : `<span class="initial">${esc(p.displayName.slice(0, 1).toUpperCase())}</span>`;
  const when = p.lastOpened ? t('Zuletzt geöffnet {ago}', { ago: ago(p.lastOpened) }) : t('Geändert {ago}', { ago: ago(p.modified) });
  const engine = p.engineLabel || t('Engine unbekannt ({a})', { a: p.association || '–' });
  const up = esc(p.uproject);
  return `<article class="card project" ${p.hasThumb && !thumb ? `data-thumb="${up}"` : ''}>
    <div class="img">${img}
      <div class="card-corner">
        <button class="corner-btn" data-hide-project="${up}" data-name="${esc(p.displayName)}" title="${esc(t('Nur aus dieser Liste nehmen. Das Projekt bleibt auf der Festplatte.'))}">${esc(t('Ausblenden'))}</button>
        ${p.deleteBlock ? '' : `<button class="corner-btn danger" data-delete-project="${up}" title="${esc(t('Projektordner von der Festplatte löschen'))}">${esc(t('Projekt löschen'))}</button>`}
      </div></div>
    <div class="body">
      <div class="title-row"><div class="title" title="${esc(p.description || p.displayName)}">${esc(p.displayName)}</div>
        <button class="tile-edit" data-rename-project="${up}" title="${esc(t('Anzeigename ändern'))}" aria-label="${esc(t('Anzeigename ändern'))}">✎</button></div>
      <div class="sub">${p.displayName !== p.name ? `${esc(p.name)} · ` : ''}${esc(engine)}</div>
      <div class="path" title="${up}">${esc(p.dir)}</div>
      <div class="sub">${esc(when)}</div>
      <div class="actions">
        ${p.canOpen ? `<button class="btn small" data-open-project="${up}">${esc(t('Öffnen'))}</button>`
          : `<button class="btn ghost small" data-open-project="${up}" title="${esc(t('Passende Engine nicht gefunden – Windows fragt nach der Engine.'))}">${esc(t('Öffnen …'))}</button>`}
        <button class="btn ghost small" data-project-assets="${up}" title="${esc(t('Fab-Assets zu diesem Projekt hinzufügen'))}">${esc(t('Assets'))}</button>
        <button class="btn ghost small" data-folder="${esc(p.dir)}">${esc(t('Ordner'))}</button>
      </div>
    </div></article>`;
}

// Vorschaubilder nachladen (liegen als Datei im Projekt, kommen als data:-URL)
async function loadThumbs() {
  for (const card of document.querySelectorAll('#content [data-thumb]')) {
    const key = card.dataset.thumb;
    card.removeAttribute('data-thumb');
    try {
      const { url } = await call('project_thumb', key);
      if (!url) continue;
      state.thumbs[key] = url;
      // nur Platzhalter/Bild tauschen - Knoepfe im Bildbereich (Ausblenden, Loeschen) bleiben stehen
      const box = card.querySelector('.img') || card;
      const img = document.createElement('img');
      img.src = url;
      img.alt = '';
      const old = box.querySelector(':scope > img, :scope > .initial, :scope > .engine-art');
      if (old) old.replaceWith(img); else box.prepend(img);
    } catch { /* ohne Bild weiter */ }
  }
}

// --- Fab: lokal gespeicherte Assets (Vault) ansehen und loeschen ----------------
function fabTabs() {
  const tab = (k, label) => `<button class="tab ${state.fabTab === k ? 'active' : ''}" data-fab-tab="${k}">${esc(t(label))}</button>`;
  return `<div class="tabs fab-tabs">${tab('library', 'Bibliothek')}${tab('local', 'Lokal gespeichert')}</div>`;
}

const engineRange = (list) => {
  const e = (list || []).map(engineLabel);
  return e.length > 1 ? `${e[0]} – ${e[e.length - 1].replace('UE ', '')}` : (e[0] || '');
};

function localTile(a) {
  const art = a.image ? `<img src="${esc(a.image)}" loading="lazy" decoding="async" alt="">`
    : `<span class="initial">${esc(a.title.slice(0, 1).toUpperCase())}</span>`;
  const badge = a.incomplete ? `<span class="badge">${esc(t('Unvollständig'))}</span>`
    : a.redownload ? '' : `<span class="badge">${esc(t('Nicht neu ladbar'))}</span>`;
  const place = t(a.where === 'epic' ? 'Epics Vault-Cache' : 'Behaltenes Asset');
  const usable = a.assetId && FAB_ACTION[a.kind] && !a.incomplete;
  return `<article class="tile">
    <div class="img">${art}${badge}<button class="tile-x" data-del-local="${esc(a.key)}" title="${esc(t('Löschen'))}" aria-label="${esc(t('{title} löschen', { title: a.title }))}">✕</button></div>
    <div class="tile-body"><div class="tile-name"><div class="tile-title" title="${esc(a.title)}">${esc(a.title)}</div><span class="tile-size">${esc(mb(a.sizeMb))}</span></div>
      <div class="tile-sub">${esc([engineRange(a.engines), place].filter(Boolean).join(' · '))}</div>
      <div class="actions">${usable ? `<button class="btn small" data-fab="${esc(a.assetId)}">${esc(t(FAB_ACTION[a.kind]))}</button>` : ''}
        <button class="btn ghost small" data-folder="${esc(a.path)}">${esc(t('Ordner'))}</button></div></div></article>`;
}

async function renderLocal() {
  if (!state.local) {
    $('#meta').textContent = '';
    $('#content').innerHTML = `${fabTabs()}<p class="loading">${esc(t('Lese lokale Assets …'))}</p>`;
    state.local = (await call('local_assets')).items;
    if (state.view !== 'fab' || state.fabTab !== 'local') return;
  }
  const items = state.local.filter((a) => matches(`${a.title} ${a.seller} ${a.name}`));
  const total = state.local.reduce((sum, a) => sum + a.sizeMb, 0);
  $('#meta').textContent = t('{n} Assets · {size} belegt', { n: state.local.length, size: mb(total) });
  $('#content').innerHTML = `${fabTabs()}
    <p class="local-note">${esc(t('Downloads im Zwischenspeicher, aus denen Assets in Projekte kopiert werden. Löschen betrifft nur diesen Speicher – nie Engines, DevKits oder Projekte.'))}</p>
    ${items.length ? `<div class="items">${items.map(localTile).join('')}</div>` : `<p class="home-empty">${esc(t(state.local.length ? 'Nichts gefunden.' : 'Keine lokal gespeicherten Assets.'))}</p>`}`;
}

async function deleteLocal(key) {
  const a = state.local.find((x) => x.key === key);
  if (!a) return;
  const why = a.incomplete ? t('Das ist ein abgebrochener Download, er ist nicht nutzbar.')
    : a.redownload ? t('Das Asset lässt sich jederzeit neu laden.')
      : a.assetId ? t('Achtung: Der Launcher kann dieses Asset nicht selbst neu laden. Das geht danach nur noch über das Fab-Plugin im Editor.')
        : t('Achtung: Dieses Asset steht nicht in deiner Fab-Bibliothek und lässt sich danach evtl. nicht mehr laden.');
  const sure = await askConfirm(`${t('„{title}“ löschen?', { title: a.title })}\n\n${why}\n\n${t('{size} werden endgültig gelöscht, nicht in den Papierkorb. Projekte, in die das Asset schon kopiert wurde, sind nicht betroffen.', { size: mb(a.sizeMb) })}`,
    { ok: 'Löschen', danger: true });
  if (!sure) return;
  const res = await call('delete_local_asset', key);
  toast(t('„{title}“ gelöscht – {size} frei.', { title: a.title, size: mb(res.sizeMb || 0) }));
  state.local = null;
  state.fab = null; // Kennzeichnung "Im Epic-Cache" neu einlesen
  await render();
}

// --- Startseite: Bausteine ----------------------------------------------------
const LOCALES = { de: 'de-DE', en: 'en-US', fr: 'fr-FR', es: 'es-ES', it: 'it-IT', pl: 'pl-PL', pt: 'pt-PT', nl: 'nl-NL',
  zh: 'zh-CN', ja: 'ja-JP', ko: 'ko-KR' };
const locale = () => LOCALES[LANG] || 'en-US';

function money(value, currency) {
  if (value == null || !currency) return '';
  return new Intl.NumberFormat(locale(), { style: 'currency', currency }).format(value);
}

function shortDate(iso) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(locale(), { day: 'numeric', month: 'short' });
}

// Fortnite/UEFN: "++Fortnite+Release-44.00-CL-61638074-Windows" -> "44.00 (61638074)"
const fortniteVersion = (v) => { const m = /^\+\+.*?-(\d[\d.]*)-CL-(\d+)/.exec(v || ''); return m ? `${m[1]} (${m[2]})` : ''; };
const shortVersion = (v) => fortniteVersion(v) || (v || '').split('+')[0].split('-')[0];

function updateCard(u) {
  const version = u.title.match(/\d+\.\d+/);
  const art = u.image ? `<img src="${esc(thumb(u.image, 336))}" loading="lazy" decoding="async" alt="">`
    : `<span class="engine-art small">${esc(version ? version[0] : '')}</span>`;
  return `<div class="status-update">
    <div class="status-art">${art}</div>
    <div class="status-text"><div class="tile-title" title="${esc(u.title)}">${esc(u.title)}</div>
      <div class="tile-sub" title="${esc(shortVersion(u.version))} → ${esc(shortVersion(u.latest))}">${esc(shortVersion(u.version))} → ${esc(shortVersion(u.latest))}</div></div>
    ${updateButton(u)}</div>`;
}

function assetUpdateCard(a) {
  return `<div class="status-update">
    <div class="status-text"><div class="tile-title" title="${esc(a.title)}">${esc(a.title)}</div>
      <div class="tile-sub">${esc(a.local)} → ${esc(a.current)}</div></div>
    <button class="btn ghost small" data-go-asset="${esc(a.title)}">${esc(t('Zum Asset'))}</button></div>`;
}

// Neue Version des Launchers selbst (GitHub-Release)
function selfUpdateCard(s) {
  const action = s.canInstall
    ? `<button class="btn small" data-self-update="1">${esc(t('Update'))}</button>`
    : s.page ? `<button class="btn ghost small" data-url="${esc(s.page)}">${esc(t('Auf GitHub'))}</button>` : '';
  return `<div class="status-update">
    <div class="status-art"><img class="mark" src="siccora-mark.png" alt=""></div>
    <div class="status-text"><div class="tile-title">Siccora Launcher</div>
      <div class="tile-sub">${esc(s.current)} → ${esc(s.latest)}</div></div>
    ${action}</div>`;
}

// Neue Version eines Plugins oder Designs aus dem Katalog
function catalogUpdateCard(x, kind) {
  const version = `${shortVersion(x.installedVersion)} → ${shortVersion(x.version)}`;
  return `<div class="status-update">
    <div class="status-text"><div class="tile-title" title="${esc(x.name)}">${esc(x.name)}</div>
      <div class="tile-sub" title="${esc(version)}">${kind === 'design' ? 'Design' : 'Plugin'} · ${esc(version)}</div></div>
    <button class="btn small" data-${kind === 'design' ? 'design' : 'catalog'}-install="${esc(x.id)}">${esc(t('Update'))}</button></div>`;
}
const updatable = (list) => (list?.items || []).filter((i) => i.state === 'update' && i.compatible);
const pluginUpdateList = () => (state.plugins?.enabled ? updatable(state.catalog) : []);

// Kataloge nur abfragen, wenn es etwas zu aktualisieren geben kann: Plugins an und eins installiert, Design aus dem Katalog
async function checkCatalogs(force) {
  const jobs = [];
  const p = state.plugins || await loadPlugins();
  if (p.enabled && p.items?.some((x) => x.source !== 'dev')) jobs.push(loadCatalog(force));
  if (themeList().some((x) => x.catalog)) jobs.push(loadDesigns(force));
  await Promise.all(jobs);
  if (jobs.length && state.view === 'home') render();
}

function renderVersion() {
  const s = state.self;
  const el = $('#app-version');
  if (!s) return;
  el.hidden = false;
  el.textContent = `v${s.current}`;
  el.classList.toggle('has-update', !!s.available);
  el.title = s.available ? t('Update auf {v} verfügbar', { v: s.latest }) : t('Siccora Launcher ist aktuell');
}

async function checkSelfUpdate(force = false) {
  try { state.self = await call('self_update', force); } catch { /* offline - beim naechsten Mal */ }
  renderVersion();
}

// Vor dem Update zeigen, was neu ist (Patch Notes aus dem GitHub-Release, in der Launcher-Sprache)
function openSelfUpdate() {
  const s = state.self;
  const notes = (s.notes && (s.notes[LANG] || s.notes.en)) || [];
  const running = jobs.some((j) => j.status === 'running' || j.status === 'queued');
  $('#update-heading').textContent = `Siccora Launcher ${s.latest}`;
  $('#update-versions').textContent = t('Installiert: {v}', { v: s.current });
  $('#update-notes').innerHTML = notes.length
    ? `<ul class="update-notes">${notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>`
    : `<p class="home-empty">${esc(t('Für diese Version gibt es keine Beschreibung.'))}</p>`;
  $('#update-info').textContent = t('Das Update wird geladen und geprüft. Danach schließt sich der Launcher kurz und startet von selbst neu.')
    + (running ? ` ${t('Laufende Downloads werden pausiert und lassen sich danach fortsetzen.')}` : '');
  $('#update-go').disabled = false;
  $('#updatedlg').hidden = false;
}

$('#update-close').onclick = () => ($('#updatedlg').hidden = true);
$('#update-go').onclick = async () => {
  $('#update-go').disabled = true;
  $('#update-close').disabled = true;
  $('#update-progress').hidden = false;
  $('#update-info').hidden = true;
  $('#update-step').textContent = t('Lade Update …');
  let running = true;
  (async () => {  // Fortschritt sichtbar machen - sonst wirkt ein langsamer Download wie ein Haenger
    while (running) {
      try { paintSelfUpdate(await call('self_update_progress')); } catch { /* naechster Versuch */ }
      await new Promise((r) => setTimeout(r, 500));
    }
  })();
  try {
    await call('install_self_update');
  } catch (err) {
    toast(err.message);
    $('#update-go').disabled = $('#update-close').disabled = false;
    $('#update-progress').hidden = true;
    $('#update-info').hidden = false;
  } finally { running = false; }
};

function paintSelfUpdate(p) {
  if (p.phase === 'download') {
    $('#update-fill').style.width = `${p.total ? Math.min(100, (p.done / p.total) * 100) : 0}%`;
    $('#update-step').textContent = t('Lade Update … {done} von {total}', { done: mb(p.done / 1048576), total: mb(p.total / 1048576) })
      + (p.attempt > 1 ? ` · ${t('Langsame Verbindung – neuer Versuch {n} von {m}', { n: p.attempt, m: p.attempts })}` : '');
  } else if (p.phase === 'verify') {
    $('#update-fill').style.width = '100%';
    $('#update-step').textContent = t('Prüfe Signatur und Prüfsumme …');
  } else if (p.phase === 'install') {
    $('#update-step').textContent = t('Starte Installation – der Launcher startet gleich neu …');
  }
}

function statusUpdates(h) {
  const self = state.self?.available ? 1 : 0;
  const plugins = pluginUpdateList(), designs = updatable(state.designs);
  const n = h.updates.length + h.assetUpdates.length + self + plugins.length + designs.length;
  const body = state.checking && !n ? `<p class="status-empty">${esc(t('Suche nach Updates …'))}</p>`
    : n ? (self ? selfUpdateCard(state.self) : '') + h.updates.map(updateCard).join('') + h.assetUpdates.map(assetUpdateCard).join('')
        + plugins.map((x) => catalogUpdateCard(x, 'plugin')).join('') + designs.map((x) => catalogUpdateCard(x, 'design')).join('')
      : `<p class="status-empty ok">${esc(t('Alles aktuell'))}</p>`;
  return `<section class="status-box ${n ? 'has-updates' : ''}">
    <div class="home-head"><h2>${esc(t('Updates'))}${n ? ` <span class="count">${n}</span>` : ''}</h2>
      <button class="link" data-check-updates="1" ${state.checking ? 'disabled' : ''}>${esc(t('Jetzt prüfen'))}</button></div>
    ${body}
    ${h.libraryUpdated ? `<p class="status-note">${esc(t('Stand {ago}', { ago: ago(h.libraryUpdated) }))}</p>` : ''}</section>`;
}

async function loadStorage() {
  try {
    const s = await call('home_storage');
    const el = $('#status-storage');
    if (!el) return;
    // kompakt: eine Zeile je Laufwerk (Name, Balken, frei); die genaue Angabe steht im Hinweis beim Darueberfahren
    const html = `<div class="disk-list">${s.drives.map((d) => {
      const full = t('{free} GB von {total} GB frei', { free: d.freeGb, total: d.totalGb });
      return `<div class="disk-row" title="${esc(full)}"><span class="disk-name">${esc(d.drive)}</span>
        <div class="track"><div class="fill ${d.usedPct >= 90 ? 'full' : ''}" style="width:${d.usedPct}%"></div></div>
        <span class="disk-free">${esc(t('{free} GB frei', { free: d.freeGb }))}</span></div>`;
    }).join('')}</div>` +
      `<button class="status-link" data-go-local="1"><span>${esc(t('Fab-Downloads'))}</span><span class="tile-size">${esc(mb(s.vaultMb))}</span></button>` +
      // mehrfach gefragt: "warum so wenige Laufwerke?" - es sind bewusst nur die, die der Launcher nutzt
      `<p class="status-note disk-note">${esc(t('Nur Laufwerke mit Installationen aus dem Launcher, Fab-Downloads und dem Ziel für neue Installationen.'))}</p>`;
    state.storageHtml = html; // beim naechsten Besuch der Startseite sofort zeigen
    if (el.innerHTML !== html) el.innerHTML = html;
  } catch { /* Startseite funktioniert auch ohne */ }
}

// --- Widgets: rechte Spalte der Startseite (Updates bleibt fest oben) ---------------------------------
// Eingebaut: "disk" (Speicherplatz). Plugins mit "widget" in plugin.json bringen eine kleine eigene Seite mit,
// die wie die Plugin-Seite in der Sandbox laeuft. Reihenfolge + Ausgeblendete stehen in settings.homeWidgets.
const widgetFrames = new Map(); // Plugin-ID -> { kind: 'widget', id, el, version, height }
function widgetList() {
  const cfg = state.widgetCfg || { order: [], hidden: [] };
  const plugins = state.plugins?.enabled ? state.plugins.items.filter((p) => p.active && p.widget) : [];
  const all = [{ id: 'disk', name: t('Speicherplatz') }, ...plugins.map((p) => ({ id: `plugin:${p.id}`, name: p.name, plugin: p }))];
  const pos = (w, i) => { const k = cfg.order.indexOf(w.id); return k < 0 ? 1000 + i : k; }; // neue Widgets ans Ende
  return all.map((w, i) => ({ ...w, pos: pos(w, i), on: !cfg.hidden.includes(w.id) })).sort((a, b) => a.pos - b.pos);
}

function widgetBox(w) {
  if (w.id === 'disk') {
    return `<section class="status-box widget" data-widget="disk"><div class="home-head"><h2>${esc(t('Speicherplatz'))}</h2><button class="link" data-view-go="cleanup">${esc(t('Aufräumen'))}</button></div><div id="status-storage">${state.storageHtml || `<p class="status-empty">${esc(t('Lade …'))}</p>`}</div></section>`;
  }
  // Ueberschrift vom Launcher: man sieht immer, welches Plugin das Widget zeigt
  return `<section class="status-box widget widget-plugin" data-widget="${esc(w.id)}"><div class="home-head"><h2>${esc(w.name)}</h2><button class="link" data-widget-open="${esc(w.plugin.id)}">${esc(t('Öffnen'))}</button></div><div class="widget-slot" data-wslot="${esc(w.plugin.id)}"></div></section>`;
}

function renderWidgets() {
  const box = $('#home-widgets');
  if (!box) return;
  parkWidgets();
  const list = widgetList();
  if (state.widgetEdit) {
    box.innerHTML = `<section class="status-box widget-edit"><div class="home-head"><h2>${esc(t('Widgets'))}</h2><button class="link" data-widget-done="1">${esc(t('Fertig'))}</button></div>
      <p class="status-note">${esc(t('Ein- und ausschalten und die Reihenfolge ändern. Plugins können eigene Widgets mitbringen.'))}</p>
      ${list.map((w, i) => `<div class="widget-row"><label class="switch"><input type="checkbox" data-widget-toggle="${esc(w.id)}" ${w.on ? 'checked' : ''} aria-label="${esc(w.name)}"><span></span></label><span class="widget-name">${esc(w.name)}</span>
        <button class="btn ghost small" data-widget-move="${esc(w.id)}" data-dir="-1" ${i ? '' : 'disabled'} title="${esc(t('Nach oben'))}" aria-label="${esc(t('Nach oben'))}">↑</button>
        <button class="btn ghost small" data-widget-move="${esc(w.id)}" data-dir="1" ${i < list.length - 1 ? '' : 'disabled'} title="${esc(t('Nach unten'))}" aria-label="${esc(t('Nach unten'))}">↓</button></div>`).join('')}
    </section>`;
  } else {
    const shown = list.filter((w) => w.on);
    box.innerHTML = shown.map(widgetBox).join('')
      + `<button class="link widget-adjust" data-widget-edit="1">${esc(t('Widgets anpassen'))}</button>`;
  }
  const live = new Set();
  for (const slot of box.querySelectorAll('[data-wslot]')) {
    const p = pluginById(slot.dataset.wslot);
    if (p) { placeWidget(p, slot); live.add(p.id); }
  }
  for (const id of [...widgetFrames.keys()]) if (!live.has(id)) dropWidget(id); // ausgeblendet oder Plugin weg
  if (box.querySelector('#status-storage')) loadStorage();
}

// Rahmen eines Plugin-Widgets in seinen Platz setzen - vorhandene nur umhaengen (ohne Neuladen, wo moeglich)
function placeWidget(p, slot) {
  let f = widgetFrames.get(p.id);
  if (f && (f.version !== p.version || !f.el.isConnected)) { dropWidget(p.id); f = null; }
  if (!f) {
    const el = document.createElement('iframe');
    el.className = 'plugin-frame widget-frame';
    el.setAttribute('sandbox', 'allow-scripts');
    el.referrerPolicy = 'no-referrer';
    el.allow = PLUGIN_ALLOW;
    el.title = p.name;
    el.style.height = '72px';
    f = { kind: 'widget', id: p.id, el, version: p.version, height: 72 };
    el.addEventListener('load', () => { pluginInit(el, p, 'widget'); el.classList.add('ready'); });
    el.src = `${state.plugins.origin}/p/${encodeURIComponent(p.id)}/${p.widget.split('/').map(encodeURIComponent).join('/')}`;
    widgetFrames.set(p.id, f);
    slot.append(el);
    return;
  }
  if (slot.moveBefore) slot.moveBefore(f.el, null); else slot.append(f.el);
}

// Vor dem Neuzeichnen der Startseite: Rahmen in eine unsichtbare Ablage, damit sie nicht mit dem alten Inhalt verschwinden
function parkWidgets() {
  let park = $('#widget-park');
  if (!park) {
    park = document.createElement('div');
    park.id = 'widget-park';
    park.hidden = true;
    document.body.append(park);
  }
  for (const f of widgetFrames.values()) {
    if (!f.el.isConnected || f.el.parentElement === park) continue;
    if (park.moveBefore) park.moveBefore(f.el, null); else park.append(f.el);
  }
}

function dropWidget(id) {
  widgetFrames.get(id)?.el.remove();
  widgetFrames.delete(id);
}

// Andere Seite: Widgets beenden (sie laufen nur auf der Startseite)
function stopWidgets() {
  for (const id of [...widgetFrames.keys()]) dropWidget(id);
}

async function saveWidgets(cfg) {
  state.widgetCfg = cfg;
  renderWidgets();
  try {
    const r = await call('save_settings', { homeWidgets: cfg });
    if (r?.error) toast(r.error);
  } catch (err) { toast(err.message); }
}

function widgetAction(e) {
  const b = e.target.closest('[data-widget-edit], [data-widget-done], [data-widget-move], [data-widget-open]');
  if (!b || !b.closest('#home-widgets')) return false;
  const list = widgetList();
  if (b.dataset.widgetEdit) { state.widgetEdit = true; renderWidgets(); }
  else if (b.dataset.widgetDone) { state.widgetEdit = false; renderWidgets(); }
  else if (b.dataset.widgetOpen) show(`plugin:${b.dataset.widgetOpen}`);
  else {
    const ids = list.map((w) => w.id);
    const i = ids.indexOf(b.dataset.widgetMove);
    const j = i + Number(b.dataset.dir);
    if (i < 0 || j < 0 || j >= ids.length) return true;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    saveWidgets({ order: ids, hidden: list.filter((w) => !w.on).map((w) => w.id) });
    requestAnimationFrame(() => $(`#home-widgets [data-widget-move="${CSS.escape(b.dataset.widgetMove)}"][data-dir="${b.dataset.dir}"]`)?.focus());
  }
  return true;
}
document.addEventListener('click', (e) => { if (widgetAction(e)) e.stopPropagation(); }, true);
document.addEventListener('change', (e) => {
  const c = e.target.closest?.('[data-widget-toggle]');
  if (!c) return;
  const list = widgetList();
  const hidden = list.filter((w) => (w.id === c.dataset.widgetToggle ? !c.checked : !w.on)).map((w) => w.id);
  saveWidgets({ order: list.map((w) => w.id), hidden });
});

// Die Spalte rueckt auf Hoehe der Seitenueberschrift (wenn sie neben den Kaesten steht)
function liftHomeStatus() {
  const aside = $('.home-status');
  const bar = $('header.bar');
  if (!aside || !bar) return;
  aside.style.marginTop = '';
  const home = $('.home');
  const beside = aside.getBoundingClientRect().top - home.getBoundingClientRect().top < 4;
  const lift = beside ? Math.max(0, aside.getBoundingClientRect().top - bar.getBoundingClientRect().top) : 0;
  aside.style.marginTop = lift ? `${-lift}px` : '';
}
window.addEventListener('resize', () => { if (state.view === 'home') liftHomeStatus(); });

function freeTile(a) {
  const img = a.image ? `<img src="${esc(a.image)}" loading="lazy" decoding="async" alt="">` : '';
  const foot = a.owned
    ? `<span class="owned">${esc(t('In deiner Bibliothek'))}</span>`
    : `${a.price ? `<s>${esc(money(a.price, a.currency))}</s>` : ''}<strong>${esc(t('Gratis'))}</strong>${a.until ? `<span>${esc(t('bis {date}', { date: shortDate(a.until) }))}</span>` : ''}`;
  return `<button class="tile free" data-url="${esc(a.url)}">
    <span class="img">${img}</span>
    <span class="tile-body"><span class="tile-title" title="${esc(a.title)}">${esc(a.title)}</span>
      <span class="tile-sub">${esc(a.seller)}</span><span class="tile-foot">${foot}</span></span></button>`;
}

function freeTiles(data) {
  if (data.items.length) return `<div class="tiles">${data.items.map(freeTile).join('')}</div>`;
  return `<p class="home-empty">${esc(t(data.failed ? 'Fab ist gerade nicht erreichbar.' : 'Gerade keine Gratis-Assets.'))}</p>`;
}

async function loadFree() {
  try {
    state.free = await call('free_assets');
    const el = $('#home-free');
    if (el) el.innerHTML = freeTiles(state.free);
  } catch { /* Startseite funktioniert auch ohne */ }
}

function launchTile(r) {
  const version = r.title.match(/\d+\.\d+/);
  const art = r.image ? `<img src="${esc(thumb(r.image, 800))}" loading="lazy" decoding="async" alt="">`
    : `<span class="engine-art"><small>Unreal Engine</small>${esc(version ? version[0] : '')}</span>`;
  return `<article class="tile" data-app="${esc(r.appName)}">
    <div class="img">${art}</div>
    <div class="tile-body"><div class="tile-title" title="${esc(r.title)}">${esc(r.title)}</div>
      <div class="tile-row"><span class="tile-sub">${esc(ago(r.time))}</span>
        <button class="btn small" data-start="${esc(r.appName)}" data-title="${esc(r.title)}">${esc(t('Starten'))}</button></div></div></article>`;
}

// Design "Cinematic": das zuletzt Gestartete gross oben auf der Startseite
function heroTile(r) {
  const art = r.image ? `<img src="${esc(thumb(r.image, 1600))}" decoding="async" alt="">` : '';
  return `<section class="hero ${r.image ? '' : 'no-art'}" data-app="${esc(r.appName)}">${art}
    <div class="hero-body"><span class="hero-kicker">${esc(t('Weitermachen'))}</span>
      <h2 class="hero-title">${esc(r.title)}</h2>
      <div class="hero-row"><button class="btn" data-start="${esc(r.appName)}" data-title="${esc(r.title)}">${esc(t('Starten'))}</button>
        <span class="hero-sub">${esc(t('Zuletzt gestartet'))} · ${esc(ago(r.time))}</span></div></div></section>`;
}

function projectTile(p) {
  const url = state.thumbs[p.uproject];
  const when = p.lastOpened ? ago(p.lastOpened) : t('angelegt {ago}', { ago: ago(p.created) });
  return `<article class="tile" ${p.hasThumb && !url ? `data-thumb="${esc(p.uproject)}"` : ''}>
    <div class="img">${url ? `<img src="${esc(url)}" alt="">` : `<span class="initial">${esc(p.displayName.slice(0, 1).toUpperCase())}</span>`}</div>
    <div class="tile-body"><div class="tile-title" title="${esc(p.name)}">${esc(p.displayName)}</div>
      <div class="tile-row"><span class="tile-sub">${esc(p.engineLabel || p.association)} · ${esc(when)}</span>
        <button class="btn small" data-open-project="${esc(p.uproject)}">${esc(t('Öffnen'))}</button></div></div></article>`;
}

async function goToAsset(title) {
  state.fabTab = 'library';
  $('#filter-type').value = '';
  $('#filter-engine').value = '';
  rebuildFabFilters();
  $('#filter-cat').value = '';
  $('#search').value = title;
  await show('fab');
}

function itemTile(e) {
  const job = busy(e.appName);
  const badge = job ? `<span class="badge">${esc(t(STATUS[job.status]))}</span>` : '';
  const remove = e.installed && !job ? `<button class="tile-x" data-uninstall="${esc(e.appName)}" data-title="${esc(e.title)}" title="${esc(t('Entfernen'))}" aria-label="${esc(t('{title} entfernen', { title: e.title }))}">✕</button>` : '';
  const update = e.updateAvailable && e.installed && !job ? updateButton(e) : '';
  const version = e.title.match(/\d+\.\d+/);
  const art = e.image ? `<img src="${esc(thumb(e.image, 800))}" loading="lazy" decoding="async" alt="">`
    : `<span class="engine-art"><small>Unreal Engine</small>${esc(version ? version[0] : '')}</span>`;
  const info = e.installed ? [fortniteVersion(e.version) || (e.version || '').split('+')[0], e.path].filter(Boolean).join(' · ') : t('Wird installiert …');
  const launch = e.installed && !job ? `<button class="btn small" data-start="${esc(e.appName)}" data-title="${esc(e.title)}">${esc(t('Starten'))}</button>` : '';
  return `<article class="tile" data-app="${esc(e.appName)}">
    <div class="img">${art}${badge}${remove}</div>
    <div class="tile-body"><div class="tile-name"><div class="tile-title" title="${esc(e.title)}">${esc(e.title)}</div>${update}</div>
      <div class="tile-sub" title="${esc(info)}">${esc(info)}</div>
      ${e.plugins?.length ? `<div class="tile-sub" title="${esc(e.plugins.join(', '))}">${esc(t('Plugins'))}: ${esc(e.plugins.join(', '))}</div>` : ''}
      ${fabPluginLine(e, job)}
      <div class="actions">${itemActions(e, launch, true)}</div></div></article>`;
}

// Fab-Plugin der Engine (Fab-Fenster im Editor): nur zeigen, wenn es fehlt oder veraltet ist
function fabPluginLine(e, engineJob) {
  const p = e.fabPlugin;
  if (!p || p.state === 'ok' || engineJob) return '';
  const job = busy(p.app);
  const act = job
    ? `<button class="link-btn" data-view-go="downloads" data-job-app="${esc(p.app)}">${esc(jobBadge(job))}</button>`
    : `<button class="link-btn" data-fab-plugin="${esc(e.appName)}">${esc(p.state === 'missing' ? t('Installieren') : t('Auf {v} aktualisieren', { v: p.latest }))}</button>`;
  return `<div class="tile-sub">${esc(t('Fab-Plugin'))}${p.installed ? ` ${esc(p.installed)}` : ''}: ${act}</div>`;
}

async function installFabPlugin(engineApp) {
  const e = state.library?.items.find((i) => i.appName === engineApp);
  if (!e?.fabPlugin) return;
  const missing = e.fabPlugin.state === 'missing';
  const text = t(missing ? 'Fab-Plugin für {title} installieren?\n\nDamit kannst du Fab direkt im Unreal Editor nutzen. Bitte schließe vorher den Unreal Editor dieser Version.'
    : 'Fab-Plugin für {title} aktualisieren?\n\nDamit kannst du Fab direkt im Unreal Editor nutzen. Bitte schließe vorher den Unreal Editor dieser Version.', { title: e.title });
  if (!(await askConfirm(text, { ok: missing ? 'Installieren' : 'Update' }))) return;
  await call('install_fab_plugin', engineApp);
  toast(t('Zur Warteschlange hinzugefügt.'));
  await pollDownloads.once();
}

const mb = (v) => (v >= 1024 ? `${(v / 1024).toFixed(1)} GB` : `${Math.round(v)} MB`);

const n0 = (v) => Number(v || 0).toLocaleString(locale());

// Was gerade auf der Platte passiert - Pruefen liest, Laden schreibt
function activity(j) {
  if (j.phase === 'verify' && j.verifyTotal) {
    return t('Geprüft: {num} von {total} Dateien · Lesen {read} MB/s · Probleme: {bad}',
      { num: n0(j.verifyNum), total: n0(j.verifyTotal), read: (j.readSpeed || 0).toFixed(1), bad: n0(j.verifyBad) });
  }
  if (j.writeSpeed !== undefined) {
    const parts = [t('Geladen {a}', { a: mb(j.downloadedMb || 0) }), t('Geschrieben {a}', { a: mb(j.writtenMb || 0) }),
      t('Schreiben {w} MB/s · Lesen {r} MB/s', { w: (j.writeSpeed || 0).toFixed(1), r: (j.readSpeed || 0).toFixed(1) })];
    if (j.tasks !== undefined) parts.push(t('{n} aktive Aufgaben', { n: j.tasks }));
    if (j.verifyBad) parts.push(t('{n} Dateien werden repariert', { n: n0(j.verifyBad) }));
    return parts.join(' · ');
  }
  return t('Arbeitet … (Details unter „Aktivität“)');
}

// Nach dem Pruefen: welche Dateien neu geladen wurden, wie viele, wie gross
const fileSize = (b) => (b == null ? '–' : b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);
// Reste nach dem Deinstallieren: Ordner zeigen und auf Wunsch in den Papierkorb (nie bei Projekten darin)
function leftoverInfo(j) {
  const l = j.leftover;
  if (!l || j.action !== 'uninstall') return '';
  return `<div class="leftover">
    <span class="leftover-text">${esc(l.project ? t('Darin liegen Unreal-Projekte (.uproject) – deshalb löscht der Launcher hier nichts.') : l.path)}</span>
    <button class="btn ghost small" data-folder="${esc(l.path)}">${esc(t('Ordner öffnen'))}</button>
    ${l.project ? '' : `<button class="btn danger small" data-leftover="${j.id}">${esc(t('Reste löschen'))}</button>`}
  </div>`;
}
function repairInfo(j) {
  const r = j.repairSummary;
  if (!r || !r.files) return '';
  const open = state.openRepair.has(j.id);
  let txt = t('{n} Dateien neu geladen ({bad} defekt, {missing} fehlten) · Download {dl} · auf der Platte {size}', {
    n: n0(r.files + (r.notListed || 0)), bad: n0(r.files - r.missing), missing: n0(r.missing),
    dl: mb(r.downloadedMb || 0), size: `${(r.sizeMb || 0).toFixed(1)} MB` });
  if (r.cache) txt += ` · ${t('davon {n} Python-Cache-Dateien (.pyc)', { n: n0(r.cache) })}`;
  let list = '';
  if (open) {
    const d = state.repair[j.id];
    if (!d) list = `<pre class="joblog">${esc(t('Lade Liste …'))}</pre>`;
    else {
      const rows = d.files.map((f) => `<tr><td class="rf-path" title="${esc(f.path)}">${esc(f.path)}</td>
        <td>${esc(t(f.reason === 'missing' ? 'fehlte' : 'defekt'))}</td><td class="num">${esc(fileSize(f.size))}</td></tr>`).join('');
      const hint = r.cache ? `<p class="rf-hint">${esc(t('Python-Cache-Dateien (.pyc) legt der DevKit-Editor beim Start neu an – sie gelten danach als „defekt“, sind aber harmlos.'))}</p>` : '';
      const more = r.notListed ? `<p class="rf-hint">${esc(t('{n} weitere Dateien sind nicht aufgelistet.', { n: n0(r.notListed) }))}</p>` : '';
      list = `<div class="repairlist" data-job="${j.id}">${hint}<table><thead><tr><th>${esc(t('Datei'))}</th><th>${esc(t('Grund'))}</th>
        <th class="num">${esc(t('Größe'))}</th></tr></thead><tbody>${rows}</tbody></table>${more}</div>`;
    }
  }
  return `<div class="activity repairsum">${esc(txt)}
    <button class="link-btn" data-repair-toggle="${j.id}">${esc(t(open ? 'Liste ausblenden' : 'Dateien anzeigen'))}</button></div>${list}`;
}

// Abschlusszeile nach Installieren/Update
function duration(sec) {
  if (sec < 60) return t('{n} Sek.', { n: Math.max(1, Math.round(sec)) });
  if (sec < 3600) return t('{n} Min.', { n: Math.round(sec / 60) });
  return t('{h} Std. {m} Min.', { h: Math.floor(sec / 3600), m: Math.round((sec % 3600) / 60) });
}
function doneInfo(j) {
  const d = j.doneSummary;
  if (!d) return '';
  return `<div class="activity">${esc(t('{files} Dateien · {dl} heruntergeladen · {written} geschrieben · {time}', {
    files: n0(d.files), dl: mb(d.downloadedMb || 0), written: mb(d.writtenMb || 0), time: duration(d.seconds || 0) }))}</div>`;
}

// Download-Seite: was laeuft, dann Pausiertes, dann Wartendes in Startreihenfolge, darunter Erledigtes (Neuestes zuerst)
function jobOrder(list) {
  const pick = (status) => list.filter((j) => j.status === status);
  return [...pick('running'), ...pick('paused'), ...pick('queued'), ...list.filter((j) => !OPEN.includes(j.status)).reverse()];
}

function jobRow(j) {
  const size = j.downloadMb ? ` · ${t('{a} von {b}', { a: mb(j.downloadedMb), b: mb(j.downloadMb) })}` : '';
  const live = j.status === 'running' && j.progress > 0 && j.phase !== 'verify' ? ` · ${j.speed.toFixed(1)} MB/s · ${t('noch {eta}', { eta: j.eta })}` : '';
  const pausable = j.action !== 'uninstall';
  let btn = '';
  // j.linux: Engine von Epics Linux-Seite - Pause nur waehrend des Downloads (Entpacken laesst sich nur abbrechen)
  if (j.status === 'running' && pausable && (!j.linux || j.pausable)) btn = `<button class="btn ghost small" data-pause="${j.id}">${esc(t('Pause'))}</button>`;
  if (j.status === 'paused') btn = `<button class="btn small" data-resume="${j.id}">${esc(t('Fortsetzen'))}</button>`;
  if (j.status === 'failed' && !j.linux) btn = `<button class="btn ghost small" data-resume="${j.id}">${esc(t('Erneut versuchen'))}</button>`;
  if (OPEN.includes(j.status) && (j.status !== 'running' || pausable)) {
    btn += `<button class="btn danger small" data-cancel="${j.id}" data-action="${esc(j.action)}">${esc(t('Abbrechen'))}</button>`;
  }
  const bar = (j.status === 'running' || j.status === 'paused') && pausable;
  const logOpen = state.openLogs.has(j.id);
  if (!j.linux) btn = `<button class="btn ghost small ${logOpen ? 'active' : ''}" data-log-toggle="${j.id}" title="${esc(t('Was der Launcher gerade tut'))}">${esc(t('Aktivität'))}</button>` + btn;
  return `<div class="job ${j.status}">
    <div><span class="name">${esc(j.title)}</span><span class="kind">${esc(j.label)} · ${esc(t(STATUS[j.status]))}</span></div>
    <div class="actions">${btn}</div>
    ${bar ? `<div class="track"><div class="fill" style="width:${j.progress}%"></div></div>` : ''}
    <div class="msg">${esc(j.message)}${bar ? esc(` ${Math.floor(j.progress)} %${j.phase === 'verify' ? '' : size}${j.status === 'running' ? live : ''}`) : ''}</div>
    ${j.status === 'running' && !j.linux ? `<div class="activity">${esc(activity(j))}</div>` : ''}
    ${j.linux && j.dest && j.status === 'running' ? `<div class="activity">${esc(t('Ziel: {path}', { path: j.dest }))}</div>` : ''}
    ${j.status === 'done' ? repairInfo(j) + doneInfo(j) + leftoverInfo(j) : ''}
    ${logOpen ? `<div class="dlgraph" data-graph="${j.id}"><canvas></canvas><div class="dlgraph-legend"></div></div>` : ''}
    ${logOpen ? `<pre class="joblog">${esc((state.logs[j.id] || []).join('\n') || t('Noch keine Ausgabe.'))}</pre>` : ''}
  </div>`;
}

// Downloadleiste unten: nur solange ein Auftrag laeuft - und nicht auf der Download-Seite, dort steht schon alles
let dlBarJobs = [];   // letzter Stand, damit die Leiste beim Seitenwechsel sofort kommt und geht
function dlBar(active, waiting) {
  dlBarJobs = [active, waiting];
  const running = state.view === 'downloads' ? null : active;
  const bar = $('#dl-bar');
  bar.hidden = !running;
  if (running) {
    const removing = running.action === 'uninstall';
    const loading = running.progress > 0 && running.phase !== 'verify' && !removing;
    const parts = [running.label, removing ? t('Wird entfernt …') : `${Math.floor(running.progress)} %`];
    if (loading && running.downloadMb) parts.push(t('{a} von {b}', { a: mb(running.downloadedMb || 0), b: mb(running.downloadMb) }));
    if (loading) parts.push(`${running.speed.toFixed(1)} MB/s`, t('noch {eta}', { eta: running.eta }));
    $('#dl-bar-title').textContent = running.title;
    $('#dl-bar-meta').textContent = parts.join(' · ');
    $('#dl-bar-fill').style.width = removing ? '100%' : `${running.progress}%`;
    $('#dl-bar-fill').classList.toggle('busy', removing);
    $('#dl-bar-more').hidden = !waiting;
    $('#dl-bar-more').textContent = t('+{n} in der Warteschlange', { n: waiting });
    $('#dl-bar-pause').hidden = removing || (running.linux && !running.pausable);
    $('#dl-bar-pause').dataset.job = running.id;
  }
  document.documentElement.style.setProperty('--dlbar-h', `${running ? bar.offsetHeight : 0}px`);
  placeBar();
  if (document.body.classList.contains('has-dlbar') === !!running) return;
  document.body.classList.toggle('has-dlbar', !!running);
  window.dispatchEvent(new Event('resize')); // Store-Bereich und Plugin-Seite passen sich an
}
// so breit wie der Inhaltsbereich - das Menue (je nach Design links oder oben) bleibt frei
function placeBar() {
  const bar = $('#dl-bar');
  if (bar.hidden) return;
  const r = document.querySelector('main').getBoundingClientRect();
  bar.style.left = `${r.left}px`;
  bar.style.width = `${r.width}px`;
}
$('#dl-bar-open').onclick = () => show('downloads');
$('#dl-bar-pause').onclick = async (e) => {
  try { await call('pause_download', Number(e.currentTarget.dataset.job)); } catch (err) { toast(err.message); }
  await pollDownloads.once();
};

// Aktivitaet: Download (Flaeche) und Schreiben auf die Platte (Linie) ueber die ganze Laufzeit, wie bei Steam und Epic.
// Beim Pruefen wird nur gelesen: dann ist das Lesen die Flaeche (oder eine eigene Linie nach einem Download).
const niceMax = (v) => { const p = 10 ** Math.floor(Math.log10(v)); return [1, 2, 5, 10].map((f) => f * p).find((x) => x >= v); };
function drawGraphs() {
  document.querySelectorAll('.dlgraph[data-graph]').forEach((box) => {
    const s = state.activity[box.dataset.graph] || [];
    const canvas = box.querySelector('canvas');
    const legend = box.querySelector('.dlgraph-legend');
    canvas.hidden = s.length < 2;
    if (canvas.hidden) { legend.textContent = t('Noch keine Messwerte.'); return; }
    // Pausen: dort faellt die Kurve auf null, statt die Luecke zu ueberbruecken
    const pts = [];
    s.forEach((p, i) => {
      if (i && p[0] - s[i - 1][0] > 5) pts.push([s[i - 1][0] + 1, 0, 0], [p[0] - 1, 0, 0]);
      pts.push(p);
    });
    const css = getComputedStyle(document.documentElement);
    const color = (name) => css.getPropertyValue(name).trim();
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    const g = canvas.getContext('2d');
    g.scale(dpr, dpr);
    const t0 = pts[0][0];
    const span = Math.max(pts.at(-1)[0] - t0, 1);
    const has = (k) => s.some((p) => (p[k] || 0) > 0);
    const main = has(1) || !has(3) ? 1 : 3;  // Download, sonst Lesen
    const top = niceMax(Math.max(1, ...pts.map((p) => Math.max(p[1], p[2], p[3] || 0))) * 1.05);
    const x = (v) => ((v - t0) / span) * w;
    const y = (v) => h - (v / top) * (h - 14);
    g.strokeStyle = color('--line-soft');
    g.lineWidth = 1;
    for (let i = 1; i <= 4; i++) {
      const yy = Math.round(y((top * i) / 4)) + 0.5;
      g.beginPath(); g.moveTo(0, yy); g.lineTo(w, yy); g.stroke();
    }
    const line = (k) => { g.beginPath(); pts.forEach((p, i) => g[i ? 'lineTo' : 'moveTo'](x(p[0]), y(p[k] || 0))); };
    line(main);
    g.lineTo(w, h); g.lineTo(0, h); g.closePath();
    g.globalAlpha = 0.22; g.fillStyle = color('--brand'); g.fill(); g.globalAlpha = 1;
    line(main); g.strokeStyle = color('--brand'); g.lineWidth = 1.5; g.stroke();
    if (has(2)) { line(2); g.strokeStyle = color('--ok'); g.lineWidth = 1.2; g.stroke(); }
    if (main === 1 && has(3)) { line(3); g.strokeStyle = color('--muted'); g.lineWidth = 1.2; g.stroke(); }
    g.fillStyle = color('--faint');
    g.font = `11px ${color('--font-body') || 'sans-serif'}`;
    g.fillText(`${top} MB/s`, 4, 11);
    const net = s.map((p) => p[main] || 0);
    const last = s.at(-1);
    legend.innerHTML = [
      main === 1 && `<span class="lg-net">${esc(t('Download'))} ${last[1].toFixed(1)} MB/s</span>`,
      has(2) && `<span class="lg-disk">${esc(t('Schreiben'))} ${last[2].toFixed(1)} MB/s</span>`,
      has(3) && `<span class="${main === 3 ? 'lg-net' : 'lg-read'}">${esc(t('Lesen'))} ${(last[3] || 0).toFixed(1)} MB/s</span>`,
      `<span>${esc(t('Spitze {v} MB/s', { v: Math.max(...net).toFixed(1) }))}</span>`,
      `<span>${esc(t('Schnitt {v} MB/s', { v: (net.reduce((a, b) => a + b, 0) / net.length).toFixed(1) }))}</span>`,
      `<span>${esc(t('Dauer {d}', { d: duration(span) }))}</span>`,
    ].filter(Boolean).join('');
  });
}

// Fortschritt abfragen: schnell solange etwas laeuft, sonst selten
async function pollDownloads() {
  try {
    const before = jobs;
    jobs = (await call('downloads_list')).jobs;
    const active = jobs.filter((j) => j.status === 'queued' || j.status === 'running');
    const running = jobs.find((j) => j.status === 'running');
    const open = jobs.filter((j) => OPEN.includes(j.status));
    $('#dl-count').hidden = !open.length;
    if (state.dlcOpen && !$('#dlcdlg').hidden) openDlcs(state.dlcOpen);  // DLC-Fenster live halten
    // Fortschritt auf Karten und Boxen live halten (sie werden nur beim Oeffnen der Seite gezeichnet)
    document.querySelectorAll('[data-job-app]').forEach((el) => {
      const job = busy(el.dataset.jobApp);
      if (job) el.textContent = jobBadge(job);
    });
    $('#dl-count').textContent = open.length;
    dlBar(running, jobs.filter((j) => j.status === 'queued').length);
    const finished = jobs.some((j) => {
      const old = before.find((o) => o.id === j.id);
      return old && old.status !== j.status && !OPEN.includes(j.status);
    });
    if (finished) {
      state.library = null; // Installationsstatus neu einlesen
      const last = jobs.filter((j) => ['done', 'failed'].includes(j.status)).pop();
      if (last) toast(t(last.status === 'done' ? '{title}: fertig' : '{title}: Fehler', { title: last.title }));
    }
    if (state.view === 'downloads') render();
    else if (finished && ['games', 'unreal', 'home'].includes(state.view)) render();
    setTimeout(pollDownloads, active.length || state.view === 'downloads' ? 1000 : 5000);
  } catch {
    setTimeout(pollDownloads, 5000);
  }
}

const PREVIEW_STEPS = {
  login: 'Verbinde mit Epic …',
  read: 'Lese die installierte Dateiliste …',
  download: 'Lade die neue Dateiliste von Epic …',
  unpack: 'Entpacke die neue Dateiliste …',
  disk: 'Prüfe installierte Komponenten auf der Platte …',
  compare: 'Vergleiche alte und neue Version …',
};

// --- Update-Vorschau: erst zeigen, was passieren wuerde, dann auf Wunsch starten
async function openPreview(appName) {
  const body = $('#preview-body');
  $('#preview').hidden = false;
  $('#preview-start').hidden = true;
  body.innerHTML = `<p class="loading" id="preview-step">${esc(t('Verbinde mit Epic …'))}</p>
    <p class="preview-hint">${esc(t('Bei großen DevKits dauert das etwas – ihre Dateilisten haben über eine Million Einträge.'))}</p>`;
  let p;
  let waiting = true;
  (async () => {
    while (waiting) {
      try {
        const s = await call('update_preview_progress');
        const el = $('#preview-step');
        if (el && PREVIEW_STEPS[s.step]) el.textContent = t(PREVIEW_STEPS[s.step]);
      } catch { /* naechster Versuch */ }
      await new Promise((r) => setTimeout(r, 400));
    }
  })();
  try { p = await call('update_preview', appName); } catch (err) {
    body.innerHTML = `<p class="note bad">${esc(err.message)}</p>`;
    return;
  } finally { waiting = false; }
  // Klartext statt Technik: kurze Versionsnummern, echte Komponenten-Namen, ganze Saetze
  const short = (v) => fortniteVersion(v) || String(v || '').split('+')[0];
  const onlyVersion = p.upToDate && p.oldVersion !== p.newVersion;
  const comps = p.components.length ? `${p.components.map(compName).join(', ')} – ${t('bleiben installiert')}` : t('keine');
  const files = [
    p.changed && t('{n} werden aktualisiert', { n: n0(p.changed) }),
    p.added && t('{n} kommen neu dazu', { n: n0(p.added) }),
    p.removed && t('{n} werden entfernt', { n: n0(p.removed) }),
  ].filter(Boolean).join(', ');
  const change = Math.abs(p.sizeChangeMb) < 1 ? t('kaum Änderung')
    : t(p.sizeChangeMb > 0 ? '{size} mehr belegt' : '{size} weniger belegt', { size: mb(Math.abs(p.sizeChangeMb)) });
  const lead = p.upToDate
    ? t(p.acknowledged ? 'Bereits aktuell. Epic führt für diesen Eintrag intern eine abweichende Versionsnummer – der Update-Hinweis wird ausgeblendet, bis eine wirklich neue Version erscheint.'
      : onlyVersion ? 'Es haben sich keine Dateien geändert, nur die Versionsnummer. Es wird nichts heruntergeladen, nur der Stand wird aktualisiert.'
        : 'Bereits aktuell – nichts zu tun.')
    : t('Das Update lädt {dl} herunter und bringt {title} auf Version {v}.', { dl: mb(p.downloadMb), title: p.title, v: short(p.newVersion) });
  const removed = p.removed
    ? `<div class="note${p.removed > 50 ? ' bad' : ''}">${esc(t('{n} Dateien gibt es in der neuen Version nicht mehr und werden entfernt.', { n: n0(p.removed) }))}
         ${esc(t('Deine eigenen Dateien (z. B. Mod-Projekte) sind nicht betroffen – entfernt wird nur, was Epic selbst installiert hat.'))}
         <details class="preview-files"><summary>${esc(t('Beispiele anzeigen'))}</summary>
         <ul>${p.removedSample.map((f) => `<li>${esc(f)}</li>`).join('')}${p.removed > p.removedSample.length ? '<li>…</li>' : ''}</ul></details></div>` : '';
  body.innerHTML = `
    <p class="preview-lead">${esc(lead)}</p>
    <dl class="facts">
      <dt>${esc(t('Was'))}</dt><dd>${esc(p.title)}</dd>
      <dt>${esc(t('Version'))}</dt><dd title="${esc(`${p.oldVersion} → ${p.newVersion}`)}">${esc(p.upToDate && !onlyVersion ? short(p.oldVersion) : `${short(p.oldVersion)} → ${short(p.newVersion)}`)}</dd>
      <dt>${esc(t('Ordner'))}</dt><dd>${esc(p.path)}</dd>
      ${p.upToDate ? '' : `
      <dt>${esc(t('Herunterladen'))}</dt><dd>${esc(mb(p.downloadMb))}</dd>
      <dt>${esc(t('Dateien'))}</dt><dd>${esc(files || t('keine Änderungen'))}</dd>
      <dt>${esc(t('Speicherplatz'))}</dt><dd>${esc(t('{change} · noch {free} frei', { change, free: mb(p.freeMb) }))}${p.enoughSpace ? '' : ` <strong class="bad-text">${esc(t('– zu wenig Platz!'))}</strong>`}</dd>`}
      <dt>${esc(t('Optionale Inhalte'))}</dt><dd>${esc(comps)}</dd>
    </dl>
    ${p.upToDate ? '' : removed}
    ${p.upToDate ? '' : p.source === 'egl' || state.library?.items.find((i) => i.appName === appName)?.eglNew
      ? `<p class="note">${esc(t('Wurde mit dem Epic Launcher installiert. Er bekommt den neuen Stand danach automatisch mitgeteilt.'))}</p>` : ''}`;
  // Neue Versionsnummer ohne geaenderte Dateien: das Update muss trotzdem laufen, sonst bleibt die Meldung stehen
  $('#preview-start').hidden = p.upToDate ? !onlyVersion : !p.enoughSpace;
  if (p.acknowledged) {  // Hinweis sofort aus Liste und Uebersicht nehmen
    const lib = state.library?.items.find((i) => i.appName === appName);
    if (lib) lib.updateAvailable = false;
    if (['games', 'unreal', 'home'].includes(state.view)) render();
  }
  $('#preview-start').onclick = async () => {
    $('#preview').hidden = true;
    try {
      await call('update', appName);
      toast(t('Update in der Warteschlange.'));
      await pollDownloads.once();
    } catch (err) { toast(err.message); }  // sonst sieht ein Fehler aus, als waere nichts passiert
  };
}
$('#preview-close').onclick = () => ($('#preview').hidden = true);

// --- Optionen: optionale Komponenten waehlen (wie im Epic Launcher) ----------
const COMPONENT_NAMES = {
  textures: 'Hochauflösende Texturen', TheCenter: 'The Center', LostColony: 'Lost Colony',
  ScorchedEarth: 'Scorched Earth', engine_source: 'Engine-Quellcode', templates: 'Templates & Feature Packs',
  starter_content: 'Starter Content', editor_symbols: 'Editor-Symbole zum Debuggen', metahuman_content: 'MetaHuman-Inhalte',
};
function compName(tag) {
  if (COMPONENT_NAMES[tag]) return t(COMPONENT_NAMES[tag]);
  if (tag.startsWith('platform_')) return t('Zielplattform {p}', { p: tag.slice(9) });
  return tag;
}
// Ohne diese Komponente laeuft das Spiel nicht (backend/components.needed) - nicht abwaehlbar
const neededMark = (c) => (c.required ? ` <span class="tag-needed">${esc(t('wird benötigt'))}</span>` : '');
const bytes = (b) => mb(b / 1048576);
const optDlg = { app: null, data: null };

// gleiche Regel wie backend/components.summarize - nur fuer die Anzeige
function optSummary(selected) {
  const d = optDlg.data;
  const sel = new Set(selected);
  const inst = new Set(d.components.filter((c) => c.installed).map((c) => c.tag));
  const removed = [...inst].filter((x) => !sel.has(x));
  const added = selected.filter((x) => !inst.has(x));
  const touches = (g, set) => g.tags.some((x) => set.has(x));
  const gone = d.groups.filter((g) => touches(g, new Set(removed)) && !touches(g, sel));
  // bleiben stehen, weil eine weiterhin gewaehlte Komponente sie mitbenutzt
  const shared = d.groups.filter((g) => touches(g, new Set(removed)) && touches(g, sel));
  const download = added.length ? d.baseMissing + d.groups.filter((g) => touches(g, sel)).reduce((s, g) => s + g.missingSize, 0) : 0;
  const required = d.baseSize + d.groups.filter((g) => touches(g, sel)).reduce((s, g) => s + g.presentSize + g.missingSize, 0);
  return { added, removed, download, required,
    freed: gone.reduce((s, g) => s + g.presentSize, 0), files: gone.reduce((s, g) => s + g.present, 0),
    sharedFiles: shared.reduce((s, g) => s + g.present, 0), sharedSize: shared.reduce((s, g) => s + g.presentSize, 0) };
}

function selectedComponents() {
  return [...document.querySelectorAll('#opt-body input[data-tag]:checked')].map((el) => el.dataset.tag);
}

function renderOptSummary() {
  const s = optSummary(selectedComponents());
  document.querySelectorAll('#opt-body .opt-row').forEach((row) => {
    const tag = row.querySelector('input').dataset.tag;
    row.classList.toggle('changed', s.added.includes(tag) || s.removed.includes(tag));
  });
  const item = state.library?.items.find((i) => i.appName === optDlg.app);
  $('#opt-summary').innerHTML = `
    <span>${esc(t('Download (unkomprimiert, höchstens)'))}</span><strong>${bytes(s.download)}</strong>
    <span>${esc(t('Wird frei'))}</span><strong>${bytes(s.freed)}${s.files ? ` · ${esc(t('{n} Dateien', { n: s.files }))}` : ''}</strong>
    <span>${esc(t('Benötigter Speicher'))}</span><strong>${bytes(s.required)}</strong>
    <span>${esc(t('Frei auf dem Laufwerk'))}</span><strong>${bytes(optDlg.data.freeSpace)}</strong>`;
  $('#opt-note').innerHTML = (s.added.length && item?.inEgl
    ? `<p class="note bad">${esc(t('Dieses Element ist auch im Epic Launcher eingetragen. Er übernimmt neu hinzugefügte Komponenten evtl. nicht – aktualisiere es danach nur noch über den Siccora Launcher, sonst könnte der Epic Launcher die neuen Komponenten wieder entfernen.'))}</p>` : '') +
    (s.added.length && item?.updateAvailable
    ? `<p class="note">${esc(t('Für dieses Element steht ein Update aus – es wird beim Hinzufügen mit installiert.'))}</p>` : '') +
    (s.sharedFiles ? `<p class="note">${esc(t('{n} Dateien ({size}) bleiben stehen, weil weiterhin gewählte Komponenten sie mitbenutzen – der Ordner der abgewählten Komponente verschwindet deshalb evtl. nicht ganz.',
      { n: s.sharedFiles, size: bytes(s.sharedSize) }))}</p>` : '');
  $('#opt-apply').hidden = !s.added.length && !s.removed.length;
}

async function openOptions(appName, refresh = false) {
  Object.assign(optDlg, { app: appName, data: null });
  const item = state.library?.items.find((i) => i.appName === appName);
  $('#opt-heading').textContent = t('{title} – Optionen', { title: item ? item.title : appName });
  $('#optdlg').hidden = false;
  $('#opt-apply').hidden = true;
  $('#opt-body').innerHTML = `<p class="loading">${esc(t('Prüfe installierte Dateien … bei DevKits bis zu 2 Minuten.'))}</p>`;
  try { optDlg.data = await call('components', appName, refresh); } catch (err) {
    $('#opt-body').innerHTML = `<p class="note bad">${esc(err.message)}</p>`;
    return;
  }
  const comps = optDlg.data.components;
  if (!comps.length) {
    $('#opt-body').innerHTML = `<p class="note">${esc(t('Keine optionalen Komponenten.'))}</p>`;
    return;
  }
  $('#opt-body').innerHTML = `
    <div class="opt-list">${comps.map((c) => `
      <label class="opt-row"><span class="name">${esc(compName(c.tag))}${neededMark(c)}</span>
        <span class="size">${bytes(c.size)}</span>
        <input type="checkbox" data-tag="${esc(c.tag)}" ${c.installed || c.required ? 'checked' : ''} ${c.required ? 'disabled' : ''}></label>`).join('')}</div>
    <div class="opt-sum" id="opt-summary"></div>
    <div id="opt-note"></div>
    <p class="hint">${esc(t('Stand: {ago}', { ago: ago(optDlg.data.checked) }))} ·
      <button class="link" id="opt-refresh">${esc(t('Neu prüfen'))}</button></p>`;
  $('#opt-refresh').onclick = () => openOptions(appName, true);
  renderOptSummary();
}

$('#opt-body').addEventListener('change', renderOptSummary);
$('#opt-close').onclick = () => ($('#optdlg').hidden = true);
$('#opt-apply').onclick = async () => {
  const selected = selectedComponents();
  const s = optSummary(selected);
  if (s.removed.length && !(await askConfirm(t('Wirklich entfernen?\n\n{n} Dateien ({size}) der Komponenten {list} werden gelöscht.\nDeine eigenen Dateien und alle übrigen Komponenten sind nicht betroffen.',
    { n: s.files, size: bytes(s.freed), list: s.removed.map(compName).join(', ') }), { ok: 'Entfernen', danger: true }))) return;
  try {
    await call('modify_components', optDlg.app, selected);
    $('#optdlg').hidden = true;
    toast(t('Zur Warteschlange hinzugefügt – Fortschritt unter „Downloads“.'));
    await pollDownloads.once();
  } catch (err) { toast(err.message); }
};

// --- Fab-Asset installieren: Ziel waehlen -> Vorschau -> installieren ---------
const fabDlg = { opts: null, target: null, engine: null, plan: null };

function engineLabel(e) { return (e || '').replace('UE_', 'UE '); }

async function openFab(assetId) {
  Object.assign(fabDlg, { opts: null, target: null, engine: null, engineApp: null, plan: null, projects: null, ver: null, override: false });
  $('#fabdlg').hidden = false;
  $('#fab-go').hidden = true;
  $('#fab-body').innerHTML = `<p class="loading">${esc(t('Lade …'))}</p>`;
  try { fabDlg.opts = await call('fab_options', assetId); } catch (err) {
    $('#fab-body').innerHTML = `<p class="note bad">${esc(err.message)}</p>`;
    return;
  }
  $('#fab-heading').textContent = fabDlg.opts.action || t('Fab-Asset');
  if (fabDlg.opts.item.kind === 'ASSET_PACK') {
    fabDlg.projects = fabDlg.opts.projects || [];
    const pre = state.fabProject;
    if (pre) Object.assign(fabDlg, { target: pre.dir, engine: pre.engine });
  }
  renderFab();
  if (fabDlg.target) loadPlan();
}

function fabVersions() {
  return fabDlg.opts.item.versions.filter(versionUsable);
}

const engineNum = (e) => (e.match(/\d+/g) || []).map(Number);
const newerFirst = (a, b) => b.localeCompare(a, undefined, { numeric: true });

// Jede Engine-Version einzeln waehlbar: UE_5.7 -> die Asset-Version, die dafuer gebaut ist
function fabEngines() {
  const list = [...new Set(fabVersions().flatMap((v) => v.engines))];
  return list.sort(newerFirst);
}

const versionFor = (engine) => fabVersions().find((v) => v.engines.includes(engine)) || fabVersions().slice(-1)[0];

// Vorauswahl: genau die Ziel-Engine, sonst die naechstaeltere (aelter klappt eher als neuer), sonst die neueste
function autoEngine() {
  const list = fabEngines();
  const target = fabDlg.engine;
  if (!target) return list[0];
  if (list.includes(target)) return target;
  const num = engineNum(target);
  const older = list.find((e) => { const n = engineNum(e); return n[0] < num[0] || (n[0] === num[0] && n[1] < num[1]); });
  return older || list[0];
}

const chosenEngine = () => fabDlg.ver || autoEngine();

function fabResetChoice() {
  Object.assign(fabDlg, { plan: null, ver: null, override: false });
}

function renderFab() {
  const { opts, target, engine, plan } = fabDlg;
  const kind = opts.item.kind;
  const chosen = chosenEngine();
  let targetField = '';
  if (kind === 'ASSET_PACK') {
    const list = fabDlg.projects || [];
    const known = list.some((p) => p.dir === target);
    targetField = `<div class="field"><span>${esc(t('Projekt'))}</span><div class="pick">
      <select id="fab-project"><option value="">${esc(t('– wählen –'))}</option>
        ${list.map((p) => `<option value="${esc(p.uproject)}" ${p.dir === target ? 'selected' : ''}>${esc(p.displayName)} · ${esc(p.engineLabel || p.association)}${p.ueVersion ? ` (UE ${esc(p.ueVersion)})` : ''} · ${esc(p.dir)}</option>`).join('')}
        ${target && !known ? `<option value="" selected>${esc(target)}</option>` : ''}</select>
      <button class="btn ghost small" data-fab-pick="project">${esc(t('Anderes …'))}</button></div></div>`;
  } else if (kind === 'CODE_PLUGIN') {
    targetField = `<div class="field"><span>${esc(t('Ziel-Engine'))}</span>${opts.engines.length
      ? `<select id="fab-engine"><option value="">${esc(t('– wählen –'))}</option>${opts.engines.map((e) => `<option value="${esc(e.appName)}" ${e.appName === fabDlg.engineApp ? 'selected' : ''}>${esc(e.title)} (UE ${esc(e.ue)})</option>`).join('')}</select>`
      : `<p class="note bad">${esc(t('Keine Engine installiert.'))}</p>`}</div>`;
  } else {
    targetField = `<div class="field"><span>${esc(t('Zielordner (dort entsteht ein neuer Projektordner)'))}</span><div class="pick">
      <code>${esc(target || t('noch keiner gewählt'))}</code>
      <button class="btn ghost small" data-fab-pick="folder">${esc(t('Ordner wählen …'))}</button></div></div>`;
  }
  const versions = fabEngines().map((e) =>
    `<option value="${esc(e)}" ${e === chosen ? 'selected' : ''}>${esc(engineLabel(e))}${e === engine ? ` – ${esc(t('passt zum Ziel'))}` : ''}</option>`).join('');
  $('#fab-body').innerHTML = `
    <p><strong>${esc(opts.item.title)}</strong> <span class="sub">${esc(opts.item.seller || '')}</span></p>
    ${targetField}
    <div class="field"><span>${esc(t('Engine-Version des Assets'))}</span><select id="fab-version">${versions}</select></div>
    <div id="fab-plan">${plan ? planHtml(plan) : (target ? `<p class="loading">${esc(t('Prüfe …'))}</p>` : '')}</div>`;
  $('#fab-version').onchange = () => { Object.assign(fabDlg, { ver: $('#fab-version').value, plan: null, override: false }); loadPlan(); };
  const projSel = $('#fab-project');
  if (projSel) projSel.onchange = () => {
    const p = (fabDlg.projects || []).find((x) => x.uproject === projSel.value);
    Object.assign(fabDlg, { target: p ? p.dir : null, engine: p ? p.engine : null });
    fabResetChoice();
    renderFab();
    loadPlan();
  };
  const engSel = $('#fab-engine');
  if (engSel) engSel.onchange = () => {
    const e = opts.engines.find((x) => x.appName === engSel.value);
    Object.assign(fabDlg, { engineApp: e?.appName || null, engine: e ? `UE_${e.ue}` : null, target: e?.path || null });
    fabResetChoice();
    renderFab();
    loadPlan();
  };
  fabSyncGo();
}

// Installieren nur, wenn die Version passt - oder der Override bestaetigt wurde
function fabSyncGo() {
  const { plan, override } = fabDlg;
  $('#fab-go').hidden = !plan || !plan.files;
  $('#fab-go').disabled = !plan || plan.linux === 'none' || (plan.compat?.state !== 'ok' && !override);
}

function compatWarning(c) {
  const vars = { a: engineLabel(chosenEngine()).replace('UE ', ''), t: c.target };
  const text = {
    newer: 'Dieses Asset ist für eine neuere Engine (UE {a}) gebaut als das Ziel (UE {t}). Unreal kann Inhalte neuerer Versionen in der Regel gar nicht öffnen.',
    older: 'Dieses Asset ist für eine ältere Engine (UE {a}) gebaut, das Ziel nutzt UE {t}. Das klappt oft, kann aber zu Fehlern oder fehlenden Inhalten führen.',
    unknown: 'Die Engine-Version des Ziels ist nicht bekannt, die Kompatibilität lässt sich nicht prüfen (Asset: UE {a}).',
  }[c.state];
  const plugin = fabDlg.opts.item.kind === 'CODE_PLUGIN' ? ` ${t('Code-Plugins laden in einer anderen Engine-Version meist gar nicht.')}` : '';
  return t(text, vars) + plugin;
}

function compatHtml(c) {
  if (!c) return '';
  if (c.state === 'ok') {
    return c.target ? `<p class="compat ok">${esc(t('Version passt: Asset und Ziel nutzen UE {t}.', { t: c.target }))}</p>` : '';
  }
  return `<div class="note compat-warn"><strong>${esc(t('Version passt nicht zum Ziel'))}</strong> ${esc(compatWarning(c))}
    <label class="check"><input type="checkbox" id="fab-override" ${fabDlg.override ? 'checked' : ''}> ${esc(t('Trotzdem installieren (Override)'))}</label></div>`;
}

function planHtml(p) {
  if (p.error) return `<p class="note bad">${esc(p.error)}</p>`;
  const linux = {
    none: `<p class="note bad">${esc(t('Dieses Asset enthält nur Windows-Dateien und lässt sich unter Linux nicht verwenden.'))}</p>`,
    compile: `<p class="note">${esc(t('Keine fertige Linux-Version dabei: Der Unreal Editor kompiliert den Code beim ersten Öffnen. Das kann einige Minuten dauern.'))}</p>`,
  }[p.linux] || '';
  return linux + compatHtml(p.compat) + planFacts(p);
}

function planFacts(p) {
  const source = {
    epic: t('Epics Vault-Cache – kein Download nötig'),
    kept: t('Behaltenes Asset – kein Download nötig'),
    download: t('Download ({size})', { size: mb(p.downloadMb || 0) }),
  }[p.source] || '';
  return `<dl class="facts">
      <dt>${esc(t('Quelle'))}</dt><dd>${esc(source)}</dd>
      <dt>${esc(t('Ziel'))}</dt><dd>${esc(p.destination)}</dd>
      <dt>${esc(t('Dateien'))}</dt><dd>${p.files} · ${mb(p.sizeMb)}</dd>
      <dt>${esc(t('Platz frei'))}</dt><dd>${mb(p.freeMb)}</dd></dl>
    ${p.existing ? `<div class="note"><strong>${esc(t('{n} Dateien gibt es dort schon.', { n: p.existing }))}</strong> ${esc(t('Standardmäßig bleiben sie unverändert.'))}
        <ul>${p.existingSample.map((f) => `<li>${esc(f)}</li>`).join('')}${p.existing > p.existingSample.length ? '<li>…</li>' : ''}</ul>
        <label class="check"><input type="checkbox" id="fab-overwrite"> ${esc(t('Vorhandene Dateien überschreiben'))}</label></div>` : ''}
    ${p.ignored ? `<p class="note">${esc(t('{n} Dateien gehören nicht in dieses Ziel und werden ausgelassen.', { n: p.ignored }))}</p>` : ''}
    ${p.versionVerified === false ? `<p class="note">${esc(t('Epic liefert diese Version nicht direkt aus – verwendet wird die vollständige Kopie aus Epics Vault-Cache (Version {v}). Ob sie die neueste ist, lässt sich nicht prüfen.', { v: p.version }))}</p>` : ''}`;
}

async function loadPlan() {
  if (!fabDlg.target) return;
  const artifact = versionFor(chosenEngine())?.artifactId;
  $('#fab-plan').innerHTML = `<p class="loading">${esc(t('Prüfe …'))}</p>`;
  $('#fab-go').hidden = true;
  try { fabDlg.plan = await call('fab_plan', fabDlg.opts.item.id, artifact, fabDlg.target); } catch (err) {
    fabDlg.plan = { error: err.message };
  }
  fabDlg.plan.artifactId = artifact;
  $('#fab-plan').innerHTML = planHtml(fabDlg.plan);
  fabSyncGo();
}

$('#fab-close').onclick = () => ($('#fabdlg').hidden = true);
// Override: erst nach der Warnung aktiv
$('#fab-body').addEventListener('change', async (e) => {
  if (e.target.id !== 'fab-override') return;
  const box = e.target;
  if (box.checked && !(await askConfirm(t('Asset trotzdem installieren?\n\n{warn}\n\nDas Asset funktioniert dann eventuell nicht ordnungsgemäß.', { warn: compatWarning(fabDlg.plan.compat) }),
    { ok: 'Trotzdem installieren', danger: true }))) {
    box.checked = false;
  }
  fabDlg.override = box.checked;
  fabSyncGo();
});
$('#fab-body').addEventListener('click', async (e) => {
  const b = e.target.closest('[data-fab-pick]');
  if (!b) return;
  try {
    if (b.dataset.fabPick === 'project') {
      const p = await call('choose_project');
      if (p.cancelled) return;
      Object.assign(fabDlg, { target: p.dir, engine: p.engine });
    } else {
      const p = await call('choose_folder');
      if (p.cancelled) return;
      fabDlg.target = p.path;
    }
    fabResetChoice();
    renderFab();
    loadPlan();
  } catch (err) { toast(err.message); }
});
$('#fab-go').onclick = async () => {
  const p = fabDlg.plan;
  const overwrite = $('#fab-overwrite')?.checked || false;
  try {
    await call('fab_install', fabDlg.opts.item.id, p.artifactId, fabDlg.target, overwrite, fabDlg.override);
    $('#fabdlg').hidden = true;
    toast(t('Zur Warteschlange hinzugefügt – Fortschritt unter „Downloads“.'));
    await pollDownloads.once();
  } catch (err) { toast(err.message); }
};

// --- Projekt loeschen: pruefen -> Uebersicht -> Namen eintippen -> loeschen (Papierkorb, falls an) ---
const delDlg = { uproject: null, name: null };

async function openDelete(uproject) {
  Object.assign(delDlg, { uproject, name: null });
  $('#deldlg').hidden = false;
  $('#del-go').hidden = true;
  $('#del-body').innerHTML = `<p class="loading">${esc(t('Prüfe Projektordner …'))}</p>`;
  let info;
  try { info = await call('delete_project_info', uproject); } catch (err) {
    $('#del-body').innerHTML = `<p class="note bad">${esc(err.message)}</p>`;
    return;
  }
  if (info.blocked) {
    $('#del-body').innerHTML = `<p class="note bad">${esc(info.blockedText)}</p>
      ${info.others ? `<ul class="plain">${info.others.map((o) => `<li><code>${esc(o)}</code></li>`).join('')}</ul>` : ''}`;
    return;
  }
  delDlg.name = info.name;
  delDlg.shown = info.displayName;
  $('#del-body').innerHTML = `
    <dl class="facts">
      <dt>${esc(t('Projekt'))}</dt><dd><strong>${esc(info.displayName)}</strong>${info.displayName !== info.name ? ` (${esc(info.name)})` : ''} · ${esc(info.engineLabel)}</dd>
      <dt>${esc(t('Ordner'))}</dt><dd><code>${esc(info.dir)}</code></dd>
      <dt>${esc(t('Inhalt'))}</dt><dd>${esc(t('{n} Dateien · {size}', { n: info.files, size: mb(info.sizeMb) }))}</dd>
      <dt></dt><dd class="sub">${info.top.map(esc).join(' · ')}${info.topMore ? ` · ${esc(t('und {n} weitere', { n: info.topMore }))}` : ''}</dd></dl>
    <p class="note">${esc(t('Der komplette Projektordner wird gelöscht – mit allem, was darin liegt, auch eigenen Dateien. Ist der Windows-Papierkorb eingeschaltet, landet er dort, sonst ist er endgültig weg.'))}</p>
    <label class="field"><span>${esc(t('Zur Bestätigung den Projektnamen eintippen:'))}</span> <code class="confirm-name">${esc(info.name)}</code>
      <input id="del-confirm" type="text" autocomplete="off" spellcheck="false"></label>`;
  $('#del-go').hidden = false;
  $('#del-go').disabled = true;
  const input = $('#del-confirm');
  input.oninput = () => { $('#del-go').disabled = input.value !== delDlg.name; };
  input.focus();
}

$('#del-close').onclick = () => ($('#deldlg').hidden = true);
$('#del-go').onclick = async () => {
  const go = $('#del-go');
  go.disabled = true;
  $('#del-body').insertAdjacentHTML('beforeend', `<p class="loading">${esc(t('Wird gelöscht …'))}</p>`);
  try {
    const res = await call('delete_project', delDlg.uproject, $('#del-confirm').value);
    if (res.blocked) {
      $('#del-body').innerHTML = `<p class="note bad">${esc(res.blockedText)}</p>`;
      go.hidden = true;
      return;
    }
    $('#deldlg').hidden = true;
    toast(t('„{name}“ wurde gelöscht ({size} frei).', { name: delDlg.shown, size: mb(res.sizeMb || 0) }));
    state.projects = await call('projects');
    render();
  } catch (err) {
    $('#del-body').innerHTML = `<p class="note bad">${esc(err.message)}</p>`;
    go.hidden = true;
  }
};

// --- Engine oder DevKit hinzufuegen: Auswahl aus allem, was noch nicht installiert ist ---
async function openAdd(kind) {
  const data = await loadLibrary();
  const items = data.items.filter((i) => i.kind === kind && !i.installed && !busy(i.appName))
    .sort((a, b) => (kind === 'engine' ? b.title.localeCompare(a.title, undefined, { numeric: true }) : a.title.localeCompare(b.title)));
  const s = await call('settings');
  const what = kind === 'engine' ? 'Engine' : 'DevKit';
  // Epic fuehrt alles als "Software" - Kits und Editoren zuerst, Spotify & Co. getrennt darunter
  const isDevkit = (i) => /kit|editor|sdk/i.test(i.title);
  const devkits = items.filter(isDevkit);
  const others = items.filter((i) => !isDevkit(i));
  const options = (list) => list.map((i) => `<option value="${esc(i.appName)}">${esc(i.title)}</option>`).join('');
  $('#add-heading').textContent = t(kind === 'engine' ? 'Neue Engine installieren' : 'Neues DevKit installieren');
  $('#add-body').innerHTML = items.length ? `
    <label class="field"><span>${esc(t(kind === 'engine' ? 'Unreal-Engine-Version' : 'DevKit oder Tool'))}</span>
      <select id="add-app">${kind === 'engine' ? options(items) : `<optgroup label="${esc(t('DevKits'))}">${options(devkits)}</optgroup>
        ${others.length ? `<optgroup label="${esc(t('Sonstige Software'))}">${options(others)}</optgroup>` : ''}`}</select></label>
    ${installTargetHtml()}`
    : `<p class="home-empty">${esc(t(`Alle verfügbaren ${what}s sind installiert.`))}</p>`;
  $('#add-go').hidden = !items.length;
  $('#add-go').textContent = t('Installieren');
  state.adopt = null;
  state.move = null;
  state.installApp = null;  // App kommt aus der Auswahlliste
  $('#adddlg').hidden = false;
  if (items.length) {
    wireInstallTarget(s);
    loadInstallOptions($('#add-app').value);
    $('#add-app').onchange = () => loadInstallOptions($('#add-app').value);
  }
}

// --- Zielordner einer Installation: Standard aus den Einstellungen, auf Wunsch nur diesmal ein anderer ---
function installTargetHtml() {
  return `<div class="field"><span>${esc(t('Installieren nach'))}</span><div class="pick">
      <code id="inst-dir"></code>
      <button class="btn ghost small" id="inst-change">${esc(t('Ändern'))}</button></div>
      <small class="inst-free" id="inst-free"></small></div>
    <label class="check"><input type="checkbox" id="inst-remember"> ${esc(t('Als Standard für künftige Installationen merken'))}</label>
    <div id="inst-comps"></div>`;
}

// Was ist beim Installieren vorausgewaehlt? Wie beim Epic Launcher: alles ausser Debug-Symbolen,
// weiteren Zielplattformen und hochaufloesenden Texturen (die sind oft riesig)
const OPTIONAL_OFF = (tag) => tag === 'editor_symbols' || tag === 'textures' || tag.startsWith('platform_');

// Optionale Komponenten vor der Installation laden und zur Auswahl anbieten
async function loadInstallOptions(appName) {
  const box = $('#inst-comps');
  if (!box || !state.install) return;
  const go = $('#add-go');
  state.install.tags = null;
  state.install.opts = null;
  state.install.optsFor = appName;
  box.innerHTML = `<p class="loading">${esc(t('Prüfe optionale Komponenten bei Epic …'))}</p>`;
  go.disabled = true;
  let o;
  try { o = await call('install_options', appName); } catch (err) {
    if (state.install?.optsFor !== appName) return;
    box.innerHTML = `<p class="note">${esc(t('Komponenten konnten nicht geladen werden – es wird alles installiert.'))}</p>`;
    go.disabled = false;
    return;
  }
  if (state.install?.optsFor !== appName) return;  // inzwischen etwas anderes gewaehlt
  go.disabled = false;
  if (!o.components.length) { box.innerHTML = ''; return; }
  state.install.opts = o;
  state.install.tags = o.components.map((c) => c.tag).filter((tag) => !OPTIONAL_OFF(tag) || o.components.some((c) => c.tag === tag && c.required));
  box.innerHTML = `<div class="field"><span>${esc(t('Optionale Komponenten'))}</span>
    <div class="opt-list">${o.components.map((c) => `
      <label class="opt-row"><span class="name">${esc(compName(c.tag))}${neededMark(c)}</span>
        <span class="size">${bytes(c.size)}</span>
        <input type="checkbox" data-inst-tag="${esc(c.tag)}" ${state.install.tags.includes(c.tag) ? 'checked' : ''} ${c.required ? 'disabled' : ''}></label>`).join('')}</div></div>
    <div class="opt-sum" id="inst-sum"></div>`;
  box.querySelectorAll('[data-inst-tag]').forEach((el) => {
    el.onchange = () => {
      state.install.tags = [...box.querySelectorAll('[data-inst-tag]:checked')].map((x) => x.dataset.instTag);
      paintInstallSum();
    };
  });
  paintInstallSum();
}

function paintInstallSum() {
  const o = state.install?.opts;
  const el = $('#inst-sum');
  if (!o || !el) return;
  const sel = new Set(state.install.tags);
  // eine Datei kommt mit, sobald eine ihrer Komponenten gewaehlt ist
  const size = o.baseSize + o.groups.filter((g) => g.tags.some((x) => sel.has(x))).reduce((a, g) => a + g.size, 0);
  el.innerHTML = `<span>${esc(t('Grundpaket'))}</span><strong>${bytes(o.baseSize)}</strong>
    <span>${esc(t('Benötigter Speicher'))}</span><strong>${bytes(size)}</strong>`;
}

function wireInstallTarget(s) {
  // noch kein Standard festgelegt: der gewaehlte Ordner wird es automatisch
  state.install = { dir: s.installDir || null, remember: !s.installDir };
  const paint = async () => {
    $('#inst-dir').textContent = state.install.dir || t('noch nicht festgelegt');
    $('#inst-remember').checked = state.install.remember;
    $('#inst-free').textContent = '';
    if (!state.install.dir) return;
    const free = (await call('disk_free', state.install.dir)).freeGb;
    if (free != null && $('#inst-free')) $('#inst-free').textContent = t('{n} GB frei auf diesem Laufwerk', { n: free });
  };
  $('#inst-change').onclick = async () => {
    const p = await call('choose_folder');
    if (!p.cancelled) { state.install.dir = p.path; paint(); }
  };
  $('#inst-remember').onchange = (e) => { state.install.remember = e.target.checked; };
  paint();
}

// Spiele: dasselbe Fenster, nur ohne Auswahlliste
async function openInstall(item) {
  const s = await call('settings');
  $('#add-heading').textContent = t('{title} installieren', { title: item.title });
  $('#add-body').innerHTML = installTargetHtml();
  $('#add-go').hidden = false;
  $('#add-go').textContent = t('Installieren');
  state.adopt = null;
  state.move = null;
  state.installApp = item.appName;
  $('#adddlg').hidden = false;
  wireInstallTarget(s);
  loadInstallOptions(item.appName);
}

$('#add-close').onclick = () => ($('#adddlg').hidden = true);
// --- Installation verschieben: anderer Ordner (auch Unterordner) oder anderes Laufwerk ---
async function openMove(appName) {
  const item = state.library?.items.find((i) => i.appName === appName);
  const info = await call('move_info', appName);
  state.adopt = null;
  state.install = null;
  state.move = { app: appName, dir: null };
  $('#add-heading').textContent = t('{title} verschieben', { title: item ? item.title : appName });
  $('#add-body').innerHTML = `
    <div class="field"><span>${esc(t('Aktueller Ort'))}</span><code>${esc(info.path)}</code>
      <small class="inst-free" id="mv-size">${esc(t('Größe wird ermittelt …'))}</small></div>
    <div class="field"><span>${esc(t('Verschieben nach'))}</span><div class="pick">
      <code id="mv-dir">${esc(t('noch nicht festgelegt'))}</code>
      <button class="btn ghost small" id="mv-change">${esc(t('Ändern'))}</button></div></div>
    <div id="mv-info"></div>
    <p class="hint">${esc(t('Der Installationsordner wandert in den gewählten Ordner, z. B. D:\\DevKit → E:\\Work\\DevKit. Erst wenn alles vollständig angekommen ist, wird das Original gelöscht.'))}</p>`;
  $('#add-go').hidden = false;
  $('#add-go').disabled = true;
  $('#add-go').textContent = t('Verschieben');
  $('#adddlg').hidden = false;
  // echte Groesse aus dem Ordner (die Eintraege von Legendary/Epic stimmen nicht immer)
  call('move_size', appName).then((r) => {
    if (state.move?.app !== appName) return;
    info.size = r.size;
    $('#mv-size').textContent = t('Größe: {size}', { size: bytes(r.size) });
    if (state.move.dir) $('#mv-change').onrefresh?.();
  }).catch(() => { if ($('#mv-size')) $('#mv-size').textContent = ''; });
  const refresh = async () => {
    const r = await call('move_info', appName, state.move.dir);
    const box = $('#mv-info');
    if (r.problem) {
      box.innerHTML = `<p class="note bad">${esc(r.problem)}</p>`;
      $('#add-go').disabled = true;
      return;
    }
    const tooSmall = !r.sameDrive && r.free < info.size;
    box.innerHTML = `<p class="note">${esc(t('Neuer Ort: {path}', { path: r.target }))}<br>${esc(r.sameDrive
      ? t('Gleiches Laufwerk – dauert nur wenige Sekunden.')
      : t('Anderes Laufwerk – {size} werden kopiert ({free} frei). Das kann eine Weile dauern.', { size: bytes(info.size), free: bytes(r.free) }))}</p>`
      + (tooSmall ? `<p class="note bad">${esc(t('Nicht genug Speicherplatz.'))}</p>` : '');
    $('#add-go').disabled = tooSmall;
  };
  $('#mv-change').onrefresh = refresh;
  $('#mv-change').onclick = async () => {
    const p = await call('choose_folder');
    if (p.cancelled) return;
    state.move.dir = p.path;
    $('#mv-dir').textContent = p.path;
    await refresh();
  };
}

$('#add-go').onclick = async () => {
  const app = $('#add-app')?.value;
  if (state.move) {
    if (!state.move.dir) { toast(t('Bitte zuerst den Ordner wählen.')); return; }
    try {
      await call('move_install', state.move.app, state.move.dir);
      $('#adddlg').hidden = true;
      state.move = null;
      toast(t('Zur Warteschlange hinzugefügt – Fortschritt unter „Downloads“.'));
      await pollDownloads.once();
    } catch (err) { toast(err.message); }
    return;
  }
  if (state.adopt) {
    if (!state.adopt.path) { toast(t('Bitte zuerst den Ordner wählen.')); return; }
    try {
      await call('adopt_install', app, state.adopt.path);
      $('#adddlg').hidden = true;
      toast(t('Zur Warteschlange hinzugefügt.'));
      await pollDownloads.once();
    } catch (err) { toast(err.message); }
    return;
  }
  if (!state.install?.dir) { toast(t('Bitte zuerst den Ordner wählen.')); return; }
  $('#adddlg').hidden = true;
  try { await startInstall(state.installApp || app, state.install); } catch (err) { toast(err.message); }
};

// Vorhandene Engine oder vorhandenes DevKit uebernehmen (z. B. aus Heroic), ohne neuen Download
async function openAdopt(kind) {
  const data = await loadLibrary();
  const { heroic } = await call('adopt_options');
  const items = data.items.filter((i) => i.kind === kind && !i.installed && !busy(i.appName)).sort((a, b) =>
    (heroic[b.appName] ? 1 : 0) - (heroic[a.appName] ? 1 : 0)
      || (kind === 'engine' ? b.title.localeCompare(a.title, undefined, { numeric: true }) : a.title.localeCompare(b.title)));
  state.adopt = { kind, heroic, path: items[0] ? heroic[items[0].appName] || null : null };
  state.install = null;  // kein Installieren-Fenster offen
  state.move = null;
  $('#add-go').disabled = false;
  const label = (i) => `${i.title}${heroic[i.appName] ? ` (${t('in Heroic gefunden')})` : ''}`;
  $('#add-heading').textContent = t({ engine: 'Vorhandene Engine hinzufügen', game: 'Vorhandenes Spiel hinzufügen' }[kind] || 'Vorhandenes DevKit hinzufügen');
  $('#add-body').innerHTML = items.length ? `
    <label class="field"><span>${esc(t({ engine: 'Unreal-Engine-Version', game: 'Spiel aus deiner Epic-Bibliothek' }[kind] || 'DevKit oder Tool'))}</span>
      <select id="add-app">${items.map((i) => `<option value="${esc(i.appName)}">${esc(label(i))}</option>`).join('')}</select></label>
    <div class="field"><span>${esc(t('Installationsordner'))}</span><div class="pick">
      <input id="adopt-path" type="text" spellcheck="false" autocomplete="off">
      <button class="btn ghost small" id="adopt-dir">${esc(t('Ändern'))}</button></div></div>
    <p class="note">${esc(t('Es wird nichts neu heruntergeladen. Der Launcher prüft, ob der Ordner zum gewählten Eintrag passt. Stammt die Installation nicht aus dem Epic Launcher, werden danach alle Dateien geprüft; das kann eine Weile dauern. Nur Fehlendes oder Veraltetes wird nachgeladen.'))}</p>`
    : `<p class="home-empty">${esc(t('Nichts gefunden.'))}</p>`;
  $('#add-go').hidden = !items.length;
  $('#add-go').textContent = t('Hinzufügen');
  $('#adddlg').hidden = false;
  if (!items.length) return;
  const input = $('#adopt-path');
  input.placeholder = t('Pfad eingeben oder „Ändern“ wählen');
  input.oninput = () => { state.adopt.path = input.value.trim() || null; };  // Pfad auch von Hand (z. B. /mnt/ARK/ARKDevkit)
  const showPath = () => (input.value = state.adopt.path || '');
  showPath();
  $('#add-app').onchange = () => { state.adopt.path = heroic[$('#add-app').value] || null; showPath(); };
  $('#adopt-dir').onclick = async () => {
    const p = await call('choose_folder');
    if (!p.cancelled) { state.adopt.path = p.path; showPath(); }
  };
}

async function startInstall(appName, target) {
  const item = state.library?.items.find((i) => i.appName === appName);
  if (!target && item && item.kind !== 'dlc') { await openInstall(item); return; }  // erst den Zielordner zeigen
  if (item?.preview && !(await askConfirm(t('{title} installieren?\n\nDas ist eine Vorabversion von Epic: Sie kann Fehler enthalten und ändert sich bis zur fertigen Version noch. Für echte Projekte besser nicht verwenden.', { title: item.title }), { ok: 'Trotzdem installieren' }))) return;
  const tags = target && target.optsFor === appName ? target.tags : null;
  let res = await call('install', appName, target?.dir || null, !!target?.remember, tags);
  if (res.partner) {  // erst jetzt erfahren, dass ein anderer Launcher zustaendig ist
    state.library = await call('library');
    render();
    await installViaPartner(appName, res.partner);
    return;
  }
  if (res.needsInstallDir) {
    toast(t('Wähle zuerst den Ordner, in den installiert werden soll.'));
    const s = await call('choose_install_dir');
    if (s.cancelled) return;
    res = await call('install', appName);
  }
  toast(t('Zur Warteschlange hinzugefügt.'));
  await pollDownloads.once();
}
pollDownloads.once = async () => { jobs = (await call('downloads_list')).jobs; render(); };

function renderPaged(items, cardFn, gridClass) {
  state.list = items;
  state.shown = 0;
  state.cardFn = cardFn;
  $('#content').innerHTML = items.length ? `<div class="grid paged ${gridClass}"></div>` : `<p class="empty">${esc(t('Nichts gefunden.'))}</p>`;
  renderMore();
}

function renderMore() {
  const grid = $('#content .grid.paged');
  if (!grid || state.shown >= state.list.length) return;
  const next = state.list.slice(state.shown, state.shown + PAGE);
  grid.insertAdjacentHTML('beforeend', next.map(state.cardFn).join(''));
  state.shown += next.length;
  if (state.view === 'projects') loadThumbs();
}

new IntersectionObserver((e) => e[0].isIntersecting && renderMore(), { root: $('main'), rootMargin: '600px' })
  .observe($('#sentinel'));

async function render() {
  const v = state.view;
  const fabFilters = v !== 'fab' || state.fabTab === 'local';
  $('#filter-engine').hidden = $('#filter-type').hidden = $('#filter-cat').hidden = $('#filter-sort').hidden = fabFilters;
  $('#filter-state').hidden = v !== 'games';
  $('#search').hidden = $('#refresh').hidden = ['home', 'store', 'account', 'downloads', 'settings', 'tools'].includes(v)
    || v.startsWith('plugin:');
  if (v === 'unreal' || v === 'cleanup') $('#search').hidden = true;
  if (v === 'crashes') $('#search').hidden = false;
  const none = `<p class="empty">${esc(t('Nichts gefunden.'))}</p>`;

  if (v.startsWith('plugin:')) { renderPlugin(v.slice(7)); return; }
  if (v === 'plugins') { $('#refresh').hidden = true; renderPluginTiles(); return; }

  if (v === 'settings') {
    // sofort aus dem gemerkten Stand zeigen - beim ersten Besuch der Startseite ist der Python-Teil kurz
    // ausgelastet und die Abfrage wuerde spuerbar warten. Den aktuellen Stand im Hintergrund nachholen.
    const s = state.settings || await call('settings');
    if (state.settings) {
      call('settings').then((fresh) => {
        const changed = JSON.stringify(fresh) !== JSON.stringify(state.settings);
        state.settings = fresh;
        if (changed && state.view === 'settings') render();
      }).catch(() => { /* gemerkter Stand bleibt */ });
    } else state.settings = s;
    $('#meta').textContent = t('Änderungen werden sofort gespeichert.');
    const setting = (label, help, control, note = '') => `<div class="setting">
        <div class="label">${esc(t(label))}</div><div class="control">${control}</div>
        <div class="help">${esc(t(help))}</div>${note ? `<div class="setting-note">${note}</div>` : ''}</div>`;
    const linux = state.platform === 'linux';
    const sw = (key, on) => `<label class="switch"><input type="checkbox" data-setting="${key}" ${on ? 'checked' : ''}><span></span></label>`;
    const tabs = [['general', 'Allgemein'], ['look', 'Aussehen'], ['downloads', 'Downloads'], ['fab', 'Fab & Speicher'], ['plugins', 'Plugins']];
    if (!tabs.some(([k]) => k === state.settingsTab)) state.settingsTab = 'general';
    const tab = state.settingsTab;
    const advanced = (inner) => `<details class="settings-advanced" ${state.settingsAdv ? 'open' : ''}>
        <summary>${esc(t('Erweitert'))}</summary>${inner}</details>`;
    let body = '';
    if (tab === 'general') {
      body = `${setting('Sprache', 'Sprache der Oberfläche.',
          `<select data-setting="language">${Object.entries(LANGUAGES).map(([k, n]) =>
            `<option value="${k}" ${k === LANG ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>`)}
        ${linux ? setting('Mit dem System starten', s.tray ? 'Beim Anmelden starten – im Fenster oder still im Infobereich.' : 'Startet den Launcher bei der Anmeldung am Desktop.',
          `<select data-setting="autostart">${[['off', 'Aus'], ['normal', 'Normal'], ...(s.tray ? [['tray', 'Im Infobereich']] : [])].map(([k, n]) =>
            `<option value="${k}" ${k === s.autostart ? 'selected' : ''}>${esc(t(n))}</option>`).join('')}</select>`)
        : setting('Mit Windows starten', 'Beim Anmelden starten – im Fenster oder still im Infobereich.',
          `<select data-setting="autostart">${[['off', 'Aus'], ['normal', 'Normal'], ['tray', 'Im Infobereich']].map(([k, n]) =>
            `<option value="${k}" ${k === s.autostart ? 'selected' : ''}>${esc(t(n))}</option>`).join('')}</select>`)}
        ${linux && !s.tray ? '' : setting('Beim Schließen im Infobereich weiterlaufen', 'Das X schließt nur das Fenster, Downloads laufen weiter. Beenden über das Symbol neben der Uhr.',
          sw('closeToTray', s.closeToTray))}
        ${setting('Bereich „Spiele“ anzeigen', 'Ausgeblendet verschwindet „Spiele“ aus dem Menü.', sw('showGames', s.showGames))}
        ${linux ? setting('Spiele starten mit (experimentell)', 'Windows-Spiele laufen unter Linux über Proton oder Wine – nicht jedes Spiel läuft.',
          `<select data-setting="gameRunner"><option value="">${esc(t('Keins gewählt'))}</option>${(s.gameRunners || []).map((r) =>
            `<option value="${esc(r.id)}" ${r.id === s.gameRunner ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}</select>`,
          (s.gameRunners || []).length
            // Anti-Cheat-Laufzeiten von Steam: keine eigene Auswahl, Proton nutzt sie beim Start - hier sieht man, ob sie gefunden wurden
            ? esc((s.antiCheat || []).length ? t('Anti-Cheat-Laufzeiten von Steam gefunden: {list} – werden beim Spielstart genutzt.', { list: s.antiCheat.join(', ') })
              : t('Keine Anti-Cheat-Laufzeiten von Steam gefunden. Für Spiele mit EasyAntiCheat oder BattlEye in Steam unter Bibliothek → Tools installieren.'))
            : esc(t('Kein Proton und kein Wine gefunden. Installiere Steam (enthält Proton) oder Proton-GE und öffne die Einstellungen dann erneut.'))) : ''}
        ${linux ? setting('DevKits starten mit (experimentell)', 'DevKits wie das ARK DevKit sind Windows-Programme und laufen unter Linux über Proton oder Wine. Proton-GE wird empfohlen.',
          `<select data-setting="toolRunner"><option value="">${esc(t('Wie bei Spielen'))}</option>${(s.gameRunners || []).map((r) =>
            `<option value="${esc(r.id)}" ${r.id === s.toolRunner ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}</select>`) : ''}
        ${linux ? setting('Proton-GE', 'Der Launcher lädt Proton-GE auf Wunsch selbst von der offiziellen GitHub-Seite, prüft die Datei und legt sie in seinen eigenen Ordner. Danach steht es oben zur Auswahl.',
          '<span id="proton-ge-ctl"></span>', '<span id="proton-ge-note"></span>') : ''}
        ${s.logDir ? setting('Fehlerprotokoll', 'Fehler und Abstürze des Launchers werden hier festgehalten. Bei einem Problem einfach launcher.log mitschicken – die Datei bleibt auf deinem PC, gesendet wird nichts.',
          `<code title="${esc(s.logDir)}">${esc(s.logDir)}</code>
           <button class="btn ghost small" data-open-log="${esc(s.logDir)}">${esc(t('Ordner öffnen'))}</button>`) : ''}`;
    } else if (tab === 'look') {
      const cur = themeInfo(s.theme);
      const panes = `<div class="tabs plugin-panes" role="tablist">
          <button class="tab${state.designPane === 'installed' ? ' active' : ''}" role="tab" aria-selected="${state.designPane === 'installed'}" data-design-pane="installed">${esc(t('Installiert'))} (${themeList().length})</button>
          <button class="tab${state.designPane === 'discover' ? ' active' : ''}" role="tab" aria-selected="${state.designPane === 'discover'}" data-design-pane="discover">${esc(t('Entdecken'))}${designUpdates() ? ` (${designUpdates()})` : ''}</button></div>`;
      body = panes + (state.designPane === 'discover' ? designCatalogHtml(cur.id) + setting('Dein Design im Katalog',
          'Jeder kann ein Design einreichen. Es wird automatisch geprüft und danach von Siccora Studio freigegeben.',
          `<button class="btn ghost small" data-guide="designs">${esc(t('Anleitung'))}</button>`) : `<div class="theme-grid">${themeList().map((x) => {
          return `<button class="theme-tile${x.id === cur.id ? ' active' : ''}" data-theme-pick="${esc(x.id)}" style="${esc(themeStyle(x))}" aria-pressed="${x.id === cur.id}">
            <span class="theme-mini" aria-hidden="true"${x.catalog ? ` data-theme-shot="${esc(x.id)}"` : ''}>${themeShot(x)}<span class="tm-side"><i></i><i></i><i></i></span>
              <span class="tm-main"><span class="tm-title"></span><span class="tm-cards"><i></i><i></i><i></i></span><span class="tm-btn"></span></span></span>
            <span class="theme-name">${esc(themeName(x))}${x.user && !x.catalog ? ` <span class="theme-tag">${esc(t('Eigenes'))}</span>` : ''}</span></button>`;
        }).join('')}</div>
        ${setting('Menü-Darstellung', 'Gilt für alle Designs. Das schmale Menü zeigt nur Symbole und klappt auf, sobald du mit der Maus darübergehst.',
          `<select data-setting="menuStyle">${[['', 'Wie im Design'], ['both', 'Symbole und Text'], ['text', 'Nur Text'], ['slim', 'Schmal (nur Symbole)']].map(([k, n]) =>
            `<option value="${k}" ${k === (s.menuStyle || (s.menuExpanded && (cur.extras || []).includes('menu') ? 'both' : '')) ? 'selected' : ''}>${esc(t(n))}</option>`).join('')}</select>`)}
        ${setting('Eigenes Design erstellen', 'Im Browser per Mausklick Farben und Formen ändern, ganz ohne zu programmieren. Heraus kommt eine Design-Datei (.scdesign) für den Launcher.',
          `<button class="btn ghost small" data-url="${SITE}/designer/">${esc(t('Design online erstellen'))}</button>
           <button class="btn ghost small" data-guide="designs">${esc(t('Anleitung'))}</button>`)}
        ${setting('Eigene Designs', 'Eine Design-Datei (.scdesign oder .css) installieren. F5 lädt geänderte Dateien neu.',
          `<button class="btn ghost small" data-theme-install>${esc(t('Design installieren …'))}</button>
           <button class="btn ghost small" data-theme-folder>${esc(t('Ordner öffnen'))}</button>
           ${cur.user ? `<button class="btn ghost small danger" data-theme-remove="${esc(cur.id)}">${esc(t('Dieses Design entfernen'))}</button>` : ''}`)}`);
    } else if (tab === 'downloads') {
      body = `${setting('Installationsordner', 'Für neue Spiele, Engines und DevKits. Updates bleiben im vorhandenen Ordner.',
          `<code title="${esc(s.installDir || '')}">${esc(s.installDir || t('noch nicht festgelegt'))}</code>
           <button class="btn ghost small" data-pick-setting="installDir">${esc(t('Ändern'))}</button>`)}
        ${setting('Download-Tempo', 'Lässt Leitung für anderes übrig. Gilt sofort, auch für laufende Downloads.',
          `<select data-setting="speedLimit">${s.speedChoices.map((n) =>
            `<option value="${n}" ${n === s.speedLimit ? 'selected' : ''}>${n ? `${n} MB/s` : esc(t('Maximal'))}</option>`).join('')}</select>`)}
        ${setting('Nachkontrolle nach Installation und Update', 'Vergleicht die Dateien mit Epics Prüfsummen und lädt Fehlerhaftes neu. Große DevKits brauchen dadurch länger.',
          sw('verifyAfter', s.verifyAfter))}
        ${advanced((s.core ? setting('Schnelle Prüfung', 'Prüft mehrere Dateien gleichzeitig mit Siccora Core, dem neuen eigenen Motor. Bei Problemen ausschalten, dann prüft wieder Legendary.',
          sw('fastVerify', s.fastVerify))
        + (linux ? '' : setting('Download mit Siccora Core (Test)', 'Lädt und aktualisiert mit dem neuen eigenen Motor. Noch in Erprobung: Bei Problemen ausschalten, dann lädt wieder Legendary.',
          sw('coreDownload', s.coreDownload))) : '')
        + setting('Parallele Verbindungen', 'Mehr Verbindungen laden schneller, brauchen aber je ca. 40 MB Arbeitsspeicher. Gilt ab dem nächsten Download-Start.',
          `<select data-setting="maxWorkers">${s.workerChoices.map((n) =>
            `<option value="${n}" ${n === s.maxWorkers ? 'selected' : ''}>${n}${n === 16 ? ` (${esc(t('Standard'))})` : ''}</option>`).join('')}</select>`,
          s.ramGb && s.maxWorkers > s.ramGb ? `<span class="bad-text">${esc(t('Mehr Verbindungen als GB Arbeitsspeicher ({ram} GB): Bei sehr großen Downloads kann der Speicher knapp werden.', { ram: s.ramGb }))}</span>` : ''))}`;
    } else if (tab === 'fab') {
      body = `${setting('Zwischenordner für Fab-Assets', 'Hier landen Fab-Assets kurz, bevor sie ins Projekt kopiert werden.',
          `<code title="${esc(s.vaultDir)}">${esc(s.vaultDir)}</code>
           <button class="btn ghost small" data-pick-setting="vaultDir">${esc(t('Ändern'))}</button>
           <button class="btn ghost small" data-reset-setting="vaultDir">${esc(t('Standard'))}</button>`)}
        ${setting('Assets behalten', 'Spart neue Downloads für weitere Projekte, braucht aber Platz.', sw('keepAssets', s.keepAssets))}
        ${linux ? '' : setting('Epics Vault-Cache mitnutzen', 'Liegt ein Asset aktuell in Epics Cache, wird es von dort kopiert. Dort gelöscht wird nur, was du unter „Lokal gespeichert“ entfernst.',
          sw('useEpicVault', s.useEpicVault))}
        ${linux ? '' : advanced(`<p class="help vault-dirs">${esc(t('Gefundene Vault-Ordner des Epic Launchers:'))} ${s.epicVaultDirs.length
          ? s.epicVaultDirs.map((d) => `<code>${esc(d)}</code>`).join(' ') : esc(t('keine'))}</p>`)}`;
    } else body = pluginSettingsHtml(s, setting);
    $('#content').innerHTML = `<div class="tabs settings-tabs" role="tablist">${tabs.map(([k, label]) =>
        `<button class="tab${k === tab ? ' active' : ''}" role="tab" aria-selected="${k === tab}" data-settings-tab="${k}">${esc(t(label))}</button>`).join('')}</div>
      <div class="settings settings-${tab}">${body}</div>`;
    if (linux && tab === 'general') renderProtonGe();
    if (tab === 'look') { loadDesignShots(); loadTileColors(); }
    // Updates anzeigen - die Liste nur holen, wenn ueberhaupt ein Design aus dem Katalog da ist
    else if (tab === 'look' && !state.designs && !state.designsBusy && themeList().some((x) => x.catalog)) loadDesigns();
    return;
  }

  if (v === 'downloads') {
    const s = await call('settings');
    for (const id of state.openLogs) {
      try { state.logs[id] = (await call('download_log', id)).lines; } catch { /* weiter */ }
      try { state.activity[id] = (await call('download_activity', id)).samples; } catch { /* weiter */ }
    }
    // Dateiliste nach dem Pruefen: Scrollstand beim sekuendlichen Neuzeichnen behalten
    const keepScroll = {};
    document.querySelectorAll('.repairlist[data-job]').forEach((el) => { keepScroll[el.dataset.job] = el.scrollTop; });
    $('#meta').textContent = jobs.length ? t('{n} aktiv', { n: jobs.filter((j) => j.status === 'queued' || j.status === 'running').length }) : '';
    $('#content').innerHTML = `
      <div class="settings-line">${esc(t('Neue Installationen landen in'))}
        <code>${esc(s.installDir || t('noch nicht festgelegt'))}</code>
        <button class="btn ghost small" data-choose-dir="1">${esc(t('Ändern'))}</button>
        ${jobs.some((j) => !OPEN.includes(j.status)) ? `<button class="btn ghost small" data-clear="1">${esc(t('Erledigte ausblenden'))}</button>` : ''}
      </div>
      <div class="rows">${jobs.length ? jobOrder(jobs).map(jobRow).join('') : `<p class="empty">${esc(t('Keine Downloads.'))}</p>`}</div>`;
    document.querySelectorAll('.joblog').forEach((el) => { el.scrollTop = el.scrollHeight; }); // neueste Zeile sichtbar
    document.querySelectorAll('.repairlist[data-job]').forEach((el) => { el.scrollTop = keepScroll[el.dataset.job] || 0; });
    drawGraphs();
    return;
  }

  if (v === 'tools') return renderTools();
  if (v === 'cleanup') return renderCleanup();
  if (v === 'crashes') return renderCrashes();

  if (v === 'account') {
    $('#meta').textContent = '';
    pageBar(`<div class="store-nav">
        <button class="btn ghost small" data-store-go="back" title="${esc(t('Zurück'))}">←</button>
        <button class="btn ghost small" data-store-go="reload" title="${esc(t('Neu laden'))}">⟳</button></div>`);
    $('#content').innerHTML = `<div id="store-frame" class="store-frame"><p class="loading">${esc(t('Lade …'))}</p></div>`;
    await call('store_show', (await call('account_url')).url, storeRect(), 'account');
    return;
  }

  if (v === 'store') {
    $('#meta').textContent = '';
    const tab = (k, label) => `<button class="tab ${state.storeTab === k ? 'active' : ''}" data-store-tab="${k}">${esc(label)}</button>`;
    pageBar(`
        <div class="tabs">${tab('fab', 'Fab')}${tab('epic', 'Epic Games Store')}</div>
        <div class="store-nav">
          <button class="btn ghost small" data-store-go="back" title="${esc(t('Zurück'))}">←</button>
          <button class="btn ghost small" data-store-go="forward" title="${esc(t('Vor'))}">→</button>
          <button class="btn ghost small" data-store-go="reload" title="${esc(t('Neu laden'))}">⟳</button>
          <button class="btn ghost small" data-store-window="1">${esc(t('Im eigenen Fenster'))}</button>
        </div>`);
    $('#content').innerHTML = `<div id="store-frame" class="store-frame"><p class="loading">${esc(t('Lade …'))}</p></div>`;
    await showStorePanel(state.storeUrl);
    state.storeUrl = null;
    return;
  }

  if (v === 'home') {
    // Sofort aus dem letzten Stand zeigen (der Abruf liest Bibliothek, Projekte und Engine-Verlauf und
    // braucht spuerbar Zeit) - den frischen Stand im Hintergrund holen und nur bei Aenderung neu zeichnen.
    let h = state.home;
    if (!h) state.home = h = await call('home');
    else if (Date.now() - (state.homeAt || 0) > 1500) {
      state.homeAt = Date.now();
      call('home').then((fresh) => {
        const changed = JSON.stringify(fresh) !== JSON.stringify(state.home);
        state.home = fresh;
        if (changed && state.view === 'home') render();
      }).catch(() => { /* letzter Stand bleibt */ });
    }
    if (!state.homeAt) state.homeAt = Date.now();
    $('#meta').textContent = '';
    state.list = [];
    const head = (title, extra = '') => `<div class="home-head"><h2>${esc(t(title))}</h2>${extra}</div>`;
    const tiles = (items, card, empty) => (items.length
      ? `<div class="tiles">${items.map(card).join('')}</div>` : `<p class="home-empty">${esc(t(empty))}</p>`);
    const hero = themeHas('hero') && h.recent.length ? heroTile(h.recent[0]) : '';
    parkWidgets(); // laufende Plugin-Widgets nicht neu laden, nur umhaengen
    $('#content').innerHTML = `<div class="home"><div class="home-main">${hero}
      <section>${head('Gratis auf Fab', `<button class="link" data-url="https://www.fab.com/limited-time-free">${esc(t('Alle auf Fab ansehen'))}</button>`)}
        <div id="home-free">${state.free ? freeTiles(state.free) : `<p class="home-empty">${esc(t('Lade …'))}</p>`}</div></section>
      <section>${head('Zuletzt gestartet')}${tiles(h.recent, launchTile, 'Noch nichts gestartet.')}</section>
      <section>${head('Letzte Projekte', `<button class="link" data-view-go="projects">${esc(t('Alle Projekte'))}</button>`)}${tiles(h.projects, projectTile, 'Keine Projekte gefunden.')}</section>
    </div>
    <aside class="home-status">
      ${statusUpdates(h)}
      <div class="home-widgets" id="home-widgets"></div>
    </aside></div>`;
    renderWidgets();
    liftHomeStatus();
    loadThumbs();
    loadFree();
    return;
  }

  if (v === 'projects') {
    const data = await loadProjects();
    const items = data.items.filter((p) => matches(`${p.displayName} ${p.name} ${p.engineLabel} ${p.dir}`));
    $('#meta').textContent = t('{n} von {total} Projekten', { n: items.length, total: data.items.length });
    renderPaged(items, projectCard, 'wide');
    $('#content').insertAdjacentHTML('afterbegin', `<div class="settings-line">
      <button class="btn ghost small" data-add-project="1">${esc(t('Projekt hinzufügen …'))}</button>
      <button class="btn ghost small" data-add-project-folder="1">${esc(t('Projektordner hinzufügen …'))}</button>
      <span class="help">${esc(t('Gefunden werden zuletzt geöffnete Projekte, Projekte in den Projektordnern von Unreal und dem Epic Launcher sowie in installierten DevKits.'))}</span></div>`);
    return;
  }

  if (v === 'fab' && state.fabTab === 'local') {
    await renderLocal();
    return;
  }

  if (v === 'fab') {
    const data = await loadFab();
    const eng = $('#filter-engine').value;
    const type = $('#filter-type').value;
    const cat = $('#filter-cat').value;
    const sort = FAB_SORT[$('#filter-sort').value];
    const items = data.items.filter((a) => matches(`${a.title} ${a.seller} ${a.type || ''} ${a.categories.join(' ')}`) &&
      (!eng || a.engines.includes(eng)) && (!type || a.type === type) && (!cat || fabCategoryOf(a) === cat));
    if (sort) items.sort(sort);
    $('#meta').textContent = t('{n} von {total} Assets · Stand {ago}', { n: items.length, total: data.items.length, ago: ago(data.updated) });
    renderPaged(items, fabCard, 'wide');
    if (state.fabProject) {
      $('#content').insertAdjacentHTML('afterbegin', `<div class="settings-line">
        ${esc(t('Ziel für „Zum Projekt“:'))} <code>${esc(state.fabProject.displayName)}</code> <span class="help">${esc(state.fabProject.engineLabel || '')}</span>
        <button class="btn ghost small" data-fab-project-clear="1">${esc(t('Ziel aufheben'))}</button></div>`);
    }
    $('#content').insertAdjacentHTML('afterbegin', fabTabs());
    return;
  }

  const data = await loadLibrary();
  if (v === 'games') {
    const all = data.items.filter((i) => i.kind === 'game');
    const items = all.filter((i) => matches(i.title) && stateFilter(i));
    const installed = items.filter((i) => i.installed || busy(i.appName));
    const others = items.filter((i) => !installed.includes(i));
    $('#meta').textContent = t('{n} von {total} Spielen · {inst} installiert · Stand {ago}',
      { n: items.length, total: all.length, inst: all.filter((i) => i.installed).length, ago: ago(data.updated) });
    // Eigener Bereich fuer Installiertes, darunter der Rest seitenweise
    renderPaged(others, gameCard, '');
    {  // Kopf immer zeigen: dort sitzt "Vorhandenes hinzufuegen"
      $('#content').insertAdjacentHTML('afterbegin', `<section class="items-block">
        <div class="home-head"><h2>${esc(t('Installierte Spiele'))}</h2><div class="home-actions"><button class="btn ghost small" data-adopt-kind="game">${esc(t('Vorhandene hinzufügen'))}</button></div></div>
        ${installed.length ? `<div class="grid">${installed.map(gameCard).join('')}</div>` : `<p class="home-empty">${esc(t('Noch kein Spiel installiert.'))}</p>`}</section>
        <div class="home-head games-rest"><h2>${esc(t('Nicht installiert'))}</h2></div>`);
    }
    return;
  }

  // Unreal-Bereich: nur Installiertes (und was gerade installiert wird)
  if (state.platform === 'linux') return renderLinuxEngines();
  const engines = shownKind(data, 'engine').sort((a, b) => b.title.localeCompare(a.title, undefined, { numeric: true }));
  const tools = shownKind(data, 'tool').sort((a, b) => a.title.localeCompare(b.title));
  state.list = [];
  $('#meta').textContent = t('{e} Engines und {t} Tools installiert · Stand {ago}',
    { e: engines.filter((x) => x.installed).length, t: tools.filter((x) => x.installed).length, ago: ago(data.updated) });
  $('#content').innerHTML = kindBlock('Engine-Versionen', 'engine', 'Neue Engine installieren', engines, 'Noch keine Engine installiert.') +
    kindBlock('DevKits & Tools', 'tool', 'Neues DevKit installieren', tools, 'Noch kein DevKit installiert.');
}

// Bereich der Unreal-Seite (Engines bzw. DevKits & Tools) - unter Windows und Linux derselbe
const shownKind = (data, kind) => data.items.filter((i) => i.kind === kind && (i.installed || busy(i.appName)));
const kindBlock = (title, kind, label, items, empty, note = '') => `<section class="items-block">
    <div class="home-head"><h2>${esc(t(title))}</h2><div class="home-actions"><button class="btn ghost small" data-adopt-kind="${kind}">${esc(t('Vorhandene hinzufügen'))}</button><button class="btn ghost small" data-add-kind="${kind}">${esc(t(label))}</button></div></div>
    ${note}${items.length ? `<div class="items">${items.map(itemTile).join('')}</div>` : `<p class="home-empty">${esc(t(empty))}</p>`}</section>`;

// --- Proton-GE selbst laden (Einstellungen, nur Linux) ---
let protonGeTimer = null;
async function renderProtonGe(wasRunning = false) {
  clearTimeout(protonGeTimer);
  if (!$('#proton-ge-ctl')) return;
  let r;
  try { r = await call('proton_ge_info'); } catch { return; }
  const ctl = $('#proton-ge-ctl');
  const note = $('#proton-ge-note');
  if (!ctl || !note) return;
  const j = r.job || {};
  const running = ['downloading', 'verifying', 'extracting'].includes(j.state);
  if (running) {
    ctl.innerHTML = `<button class="btn ghost small" data-proton-ge-cancel="1">${esc(t('Abbrechen'))}</button>`;
    note.textContent = j.state === 'downloading'
      ? t('{v} wird geladen: {a} von {b}', { v: j.version, a: mb((j.done || 0) / 1048576), b: mb((j.total || 0) / 1048576) })
      : t(j.state === 'verifying' ? 'Prüfe die Datei …' : 'Packe aus …');
    protonGeTimer = setTimeout(() => renderProtonGe(true), 1000);
    return;
  }
  if (wasRunning && j.state === 'done') {  // neue Version in die Auswahlfelder uebernehmen
    state.settings = null;
    if (state.view === 'settings') render();
    toast(t('Proton-GE {v} ist installiert.', { v: j.version }));
    return;
  }
  ctl.innerHTML = r.updateAvailable
    ? `<button class="btn small" data-proton-ge-install="1">${esc(t(r.installed.length ? 'Auf {v} aktualisieren' : 'Proton-GE herunterladen', { v: r.latest }))}</button>` : '';
  const parts = [];
  if (r.installed.length) parts.push(t('Installiert: {list}', { list: r.installed.join(', ') }));
  if (r.updateAvailable) parts.push(t('Neueste Version: {v} ({size})', { v: r.latest, size: mb(r.sizeMb || 0) }));
  else if (r.latest) parts.push(t('Aktuell.'));
  if (!r.latest && r.fetchError) parts.push(t('GitHub ist gerade nicht erreichbar.'));
  if (j.state === 'failed') parts.push(j.errorText || j.error);
  note.textContent = parts.join(' · ');
}

// --- Unreal Engine unter Linux (ZIP von Epics Seite einrichten, erkennen, starten) ---
// Meldungen aus dem Store-Bereich, wenn Epics Linux-Seite einen Download startet
window.onLinuxEngineDownload = (code) => {
  const text = {
    started: 'Download gestartet – den Fortschritt siehst du unter „Downloads“.',
    notengine: 'Hier lädt der Launcher nur die Unreal Engine für Linux (Linux_Unreal_Engine_….zip).',
    failed: 'Der Download bei Epic ist fehlgeschlagen – bitte noch einmal versuchen.',
    busy: 'Es wird schon eine Engine geladen oder eingerichtet.',
    exists: 'Diese Version liegt schon im Zielordner.',
    space: 'Zu wenig Speicherplatz im Zielordner für Download und Entpacken.',
    notwritable: 'In den Engine-Ordner darf der Launcher nicht schreiben – bitte auf der Unreal-Seite einen anderen wählen.',
  }[code];
  if (text) toast(t(text));
  // zu den Downloads wechseln: dort laeuft der Fortschritt, und der Store-Bereich ist aus dem Weg
  if (code === 'started') pollDownloads.once().then(() => show('downloads'));
};

async function renderLinuxEngines() {
  const [data, lib] = await Promise.all([call('linux_engines_list'), loadLibrary()]);
  if (state.view !== 'unreal') return;
  state.list = [];
  const engines = data.engines || [];
  // DevKits sind Windows-Programme: Installieren, Optionen, Prüfen usw. wie unter Windows, Start über Proton/Wine
  const tools = shownKind(lib, 'tool').sort((a, b) => a.title.localeCompare(b.title));
  $('#meta').textContent = t('{e} Engines und {t} Tools installiert · Stand {ago}',
    { e: engines.length, t: tools.filter((x) => x.installed).length, ago: ago(lib.updated) });
  const imp = data.import || {};
  const busyJob = ['running', 'downloading', 'removing', 'moving'].includes(imp.state);
  // Fortschritt steht unter „Downloads“ - hier nur ein Hinweis mit Sprung dorthin
  const job = busyJob ? `<p class="note">${esc(t({ downloading: 'Eine Engine wird gerade heruntergeladen.', running: 'Eine Engine wird gerade eingerichtet.', removing: 'Eine Engine wird gerade entfernt.', moving: 'Eine Engine wird gerade verschoben.' }[imp.state]))}
      <button class="link-btn" data-goto="downloads">${esc(t('Zu den Downloads'))}</button></p>` : '';
  const newer = data.latest && !engines.some((e) => e.short === data.latest)
    ? `<p class="note">${esc(t('Bei Epic gibt es Unreal Engine {v}. Mit „Engine von Epic installieren“ lädst und richtest du sie direkt hier ein.', { v: data.latest }))}</p>` : '';
  // Deinstallieren wie unter Windows: X oben rechts im Bild (ausgeblendet, solange ein Engine-Auftrag laeuft)
  const remove = (e) => busyJob ? '' : `<button class="tile-x" data-linux-uninstall="${esc(e.path)}" data-title="${esc(e.title)}"
    title="${esc(t('Entfernen'))}" aria-label="${esc(t('{title} entfernen', { title: e.title }))}">✕</button>`;
  const tile = (e) => `<article class="tile"><div class="img"><span class="engine-art"><small>Unreal Engine</small>${esc(e.short)}</span>${remove(e)}</div>
    <div class="tile-body"><div class="tile-name"><div class="tile-title">${esc(e.title)}</div></div>
      <div class="tile-sub" title="${esc(e.path)}">${esc(e.version)} · ${esc(e.path)}</div>
      <div class="actions"><button class="btn small" data-linux-start="${esc(e.path)}">${esc(t('Starten'))}</button>
        <span class="more"><button class="btn ghost small more-btn" data-more="1" aria-haspopup="menu" aria-expanded="false" title="${esc(t('Weitere Aktionen'))}">⋯</button>
        <span class="more-menu" role="menu" hidden>
          <button class="more-item" data-folder="${esc(e.path)}">${esc(t('Ordner öffnen'))}</button>
          <button class="more-item" data-linux-move="${esc(e.path)}" ${busyJob ? 'disabled' : ''}>${esc(t('Verschieben'))}</button>
          <button class="more-item" data-linux-desktop="${esc(e.path)}" data-on="${e.desktop ? '' : '1'}">${esc(t(e.desktop ? 'Startmenü-Eintrag entfernen' : 'Startmenü-Eintrag anlegen'))}</button>
          <button class="more-item" data-linux-forget="${esc(e.path)}">${esc(t('Aus der Liste nehmen'))}</button>
        </span></span></div></div></article>`;
  $('#content').innerHTML = `<section class="items-block">
    <div class="home-head"><h2>${esc(t('Engine-Versionen'))}</h2><div class="home-actions">
      <button class="btn ghost small" data-linux-add="1">${esc(t('Ordner hinzufügen'))}</button>
      <button class="btn ghost small" data-linux-import="1" ${busyJob ? 'disabled' : ''}>${esc(t('Aus ZIP einrichten'))}</button>
      <button class="btn small" data-linux-epic="1" data-target-set="${data.targetSet ? '1' : ''}" ${busyJob ? 'disabled' : ''}>${esc(t('Engine von Epic installieren'))}</button></div></div>
    <div class="settings-line">${esc(t('Neue Engines landen in'))}
      <code title="${esc(data.target || '')}">${esc(data.target || '')}</code>
      <button class="btn ghost small" data-linux-dir="1" ${busyJob ? 'disabled' : ''}>${esc(t('Ändern'))}</button></div>
    ${job}${newer}
    ${engines.length ? `<div class="items">${engines.map(tile).join('')}</div>` : `<p class="home-empty">${esc(t('Noch keine Engine eingerichtet. Mit „Engine von Epic installieren“ öffnet sich Epics Linux-Seite hier im Launcher: Version wählen, auf Download klicken – den Rest erledigt der Launcher.'))}</p>`}
    <p class="status-note">${esc(t('Die Unreal Engine für Linux kommt von Epics Webseite – der Launcher lädt sie dort und richtet sie für dich ein.'))}</p></section>` +
    kindBlock('DevKits & Tools', 'tool', 'Neues DevKit installieren', tools, 'Noch kein DevKit installiert.',
      `<p class="status-note">${esc(t('DevKits sind Windows-Programme und starten unter Linux über Proton oder Wine (experimentell). Die Version wählst du in den Einstellungen unter „DevKits starten mit“.'))}</p>`);
}

// Engine-Ordner waehlen (Linux) - true, wenn einer gesetzt wurde
async function chooseLinuxEngineDir() {
  const r = await call('linux_engine_choose_dir');
  if (r.cancelled) return false;
  toast(t('Neue Engines landen jetzt in {path}', { path: r.target }));
  return true;
}

// --- Store rechts im Hauptfenster (eigenes Browser-Element ueber #store-frame) ---
state.storeTab = 'fab';
state.storeOpened = {}; // je Reiter: schon einmal geladen? (dann aktuelle Seite behalten)

// Knoepfe von Store und Konto sitzen in der Titelzeile, damit die Webseite mehr Hoehe bekommt
function pageBar(html = '') {
  $('#page-bar').hidden = !html;
  $('#page-bar').innerHTML = html;
}

function storeRect() {
  const frame = $('#store-frame');
  if (!frame) return null;
  // bis zum unteren Fensterrand ausdehnen
  frame.style.height = `${Math.max(200, window.innerHeight - dockHeight() - frame.getBoundingClientRect().top - 16)}px`;
  const r = frame.getBoundingClientRect();
  const left = Math.max(r.left, menuEdge());
  const dpr = window.devicePixelRatio || 1;
  return { x: left * dpr, y: r.top * dpr, w: (r.right - left) * dpr, h: r.height * dpr };
}

// Rechte Kante des aufgeklappten schmalen Menues (0 = nichts verdeckt). Store, Konto und Plugin-Bereiche liegen als
// eigene Fensterelemente UEBER der Oberflaeche und wuerden das Menue sonst verdecken - sie ruecken so lange zur Seite
const menuOpen = () => { const s = $('.side'); return s.matches(':hover') || !!s.querySelector(':focus-visible'); };
function menuEdge() {
  const side = $('.side');
  if (!document.body.classList.contains('nav-left') || side.offsetWidth <= side.parentElement.querySelector('main').getBoundingClientRect().left + 1 && !menuOpen()) return 0;
  const full = parseFloat(getComputedStyle(side).getPropertyValue('--nav-full')) || 0;
  return Math.max(side.getBoundingClientRect().right, menuOpen() ? full : 0);
}
// Hinweis-Schildchen nur, wo der Name nicht sowieso im Menue steht (links klappt das schmale Menue beim Zeigen auf)
$('.side').addEventListener('mouseover', (e) => {
  const nav = e.target.closest('.nav[data-i18n-title]');
  if (nav) nav.title = document.body.classList.contains('nav-left') || nav.querySelector('.nav-label').getClientRects().length ? '' : t(nav.dataset.i18nTitle);
});
let menuEdgeSent = 0, menuEdgeTimer = 0;
function syncMenuEdge() {
  const edge = Math.round(menuEdge());
  if (edge === menuEdgeSent) return;
  menuEdgeSent = edge;
  syncPluginArea();
  if (state.view === 'store' || state.view === 'account') { const r = storeRect(); if (r) call('store_resize', r, state.view).catch(() => {}); }
}

async function showStorePanel(url) {
  const rect = storeRect();
  if (!rect) return;
  if (!url && !state.storeOpened[state.storeTab]) url = (await call('store_home', state.storeTab)).url;
  state.storeOpened[state.storeTab] = true;
  await call('store_show', url || null, rect);
}

function openInStore(tab, url) {
  state.storeTab = tab;
  state.storeUrl = url;
  state.storeOpened[tab] = true;
  show('store');
}

window.addEventListener('resize', () => {
  if (state.view !== 'store' && state.view !== 'account') return;
  clearTimeout(window.__storeResize);
  window.__storeResize = setTimeout(() => { const r = storeRect(); if (r) call('store_resize', r, state.view); }, 80);
});

// --- Abstuerze: Berichte von Unreal in normaler Sprache (alles lokal) ------------
const CRASH_CATEGORIES = {
  vram: ['Grafikspeicher voll', 'Die Grafikkarte hatte keinen freien Speicher mehr für Texturen oder Meshes.', [
    'Andere Programme mit Grafiklast schließen (Browser, Spiele, Videos, ein zweiter Editor).',
    'Die Qualität im Viewport senken: Settings → Engine Scalability Settings → Medium oder Low.',
    'Bei großen Maps weniger Regionen gleichzeitig laden (World Partition: nur die benötigten Bereiche).',
    'Sehr große Texturen (4K/8K) prüfen und wo möglich verkleinern, zum Beispiel über „Maximum Texture Size“.',
  ]],
  gpu: ['Grafikkarte hat nicht mehr reagiert', 'Der Grafiktreiber hat die Verbindung zur Grafikkarte verloren, etwa durch einen Treiberabsturz oder eine Zeitüberschreitung.', [
    'Den Grafiktreiber auf die neueste Version aktualisieren (Studio-Treiber laufen oft stabiler).',
    'Übertaktung von Grafikkarte und Arbeitsspeicher abschalten, auch eine Werksübertaktung.',
    'Die Qualität im Viewport senken: Settings → Engine Scalability Settings → Medium oder Low.',
    'Passiert es immer an derselben Stelle, dort zuerst schwere Effekte, Lumen oder sehr detaillierte Meshes prüfen.',
  ]],
  memory: ['Arbeitsspeicher voll', 'Windows konnte dem Editor keinen weiteren Arbeitsspeicher geben.', [
    'Andere Programme schließen, besonders Browser mit vielen Tabs.',
    'Die Auslagerungsdatei von Windows verwalten lassen und auf dem Systemlaufwerk mindestens 32 GB frei halten.',
    'Bei großen Maps weniger Regionen gleichzeitig laden (World Partition: nur die benötigten Bereiche).',
    'Beim Cooken oder Erzeugen von HLODs keinen zweiten Editor offen haben.',
  ]],
  shader: ['Problem mit einem Shader', 'Beim Übersetzen oder Laden eines Shaders ist etwas schiefgegangen.', [
    'Das zuletzt bearbeitete Material öffnen und auf Fehler prüfen (rote Knoten, fehlende Texturen).',
    'Den Editor neu starten – manchmal war nur ein einzelner Durchlauf fehlerhaft.',
    'Hilft das nicht: unter Werkzeuge → Speicher aufräumen den Shader- und Textur-Zwischenspeicher löschen. Das nächste Öffnen dauert dann länger.',
  ]],
  worldpartition: ['Problem mit World Partition, HLOD oder Landscape', 'Der Fehler trat beim Laden, Bearbeiten oder Aufbauen einer großen Map auf.', [
    'Wurden gerade HLODs erzeugt? Dann diesen Schritt mit einer kleineren Region oder einzelnen HLOD-Layern wiederholen.',
    'Beim Bearbeiten der Landscape: den zuletzt bearbeiteten Bereich und dessen Layer prüfen.',
    'Die Protokolle unter Saved/WorldPartition nennen oft das betroffene Objekt.',
  ]],
  save: ['Fehler beim Speichern eines Assets', 'Ein Asset ließ sich nicht speichern, meist wegen eines ungültigen Verweises.', [
    'Das oben genannte Asset öffnen und auf fehlende oder ungültige Verweise prüfen.',
    'Im Content Browser per Rechtsklick auf den Ordner „Fix Up Redirectors“ ausführen.',
    'Verweist das Asset auf etwas aus einer anderen Map oder einem anderen Mod, diesen Verweis entfernen.',
  ]],
  asset: ['Asset fehlt oder ist beschädigt', 'Ein Asset konnte nicht geladen werden – es fehlt, ist beschädigt oder stammt aus einer anderen Version.', [
    'Prüfen, ob das oben genannte Asset noch existiert.',
    'Beschädigte Assets aus einem Backup holen oder neu importieren.',
    'Fehlen Dateien des DevKits oder der Engine selbst: die Installation im Launcher prüfen lassen (Verify).',
  ]],
  blueprint: ['Problem in einem Blueprint', 'Ein Blueprint hat beim Ausführen oder Kompilieren einen Fehler ausgelöst.', [
    'Den genannten Blueprint öffnen und „Compile“ klicken – Fehler stehen danach im Compiler-Fenster.',
    'Zuletzt geänderte Knoten prüfen, besonders Casts und Zugriffe auf leere Variablen (None).',
  ]],
  assert: ['Interne Prüfung der Engine fehlgeschlagen', 'Unreal hat einen Zustand erkannt, der nie vorkommen sollte, und sich sicherheitshalber beendet.', [
    'Unter „Beteiligt“ und „Gerade offen“ steht, wo es passiert ist – dort zuerst suchen.',
    'Prüfen, ob es bei demselben Schritt wieder passiert. Wenn ja, liegt es meist an diesem Inhalt.',
    'Ohne erkennbaren Auslöser ist es oft ein Fehler der Engine, den erst ein Update behebt. Dann hilft eine Meldung an den Hersteller mit der Originalmeldung.',
  ]],
  ensure: ['Warnung der Engine', 'Unreal hat etwas Unerwartetes bemerkt, aber weitergearbeitet.', [
    'Meist nichts zu tun, solange der Editor normal weiterläuft.',
    'Häufen sich diese Warnungen bei einem Asset, dieses genauer prüfen.',
  ]],
  access: ['Zugriffsfehler im Programm', 'Der Editor hat auf ungültige Daten zugegriffen (Access Violation).', [
    'Ist unter „Beteiligt“ ein Plugin genannt: dieses aktualisieren oder testweise deaktivieren.',
    'Prüfen, ob es bei demselben Schritt wieder passiert. Wenn ja, liegt es meist an diesem Inhalt.',
    'Bei Blueprint-Warnungen in den letzten Log-Zeilen zuerst diese Blueprints prüfen.',
    'Den Grafiktreiber auf die neueste Version aktualisieren (Studio-Treiber laufen oft stabiler).',
  ]],
  hang: ['Editor reagierte nicht mehr', 'Der Editor hing zu lange an einer Aufgabe fest und wurde beendet.', [
    'Bei großen Maps oder vielen Shadern mehr Zeit geben – nach einem Neustart ist der Zwischenspeicher oft schon gefüllt.',
    'Prüfen, ob das Laufwerk fast voll oder sehr langsam ist. DevKits gehören auf eine SSD.',
    'Passiert es immer beim selben Schritt, diesen in kleineren Teilen ausführen.',
  ]],
  unknown: ['Nicht erkannt', 'Für diesen Fehler gibt es noch keine Erklärung.', [
    'Die letzten Warnungen und Fehler vor dem Absturz zeigen oft, was kurz vorher schiefging.',
    'Mit der Originalmeldung im Internet oder in der Community suchen.',
  ]],
  unreadable: ['Nicht auswertbar', 'Dieser Bericht ließ sich nicht lesen. Eventuell ist er unvollständig oder hat ein anderes Format.', [
  ]],
};

const CRASH_AREAS = {
  directx: 'Grafik (DirectX)',
  vulkan: 'Grafik (Vulkan)',
  render: 'Darstellung (Renderer)',
  landscape: 'Landscape',
  foliage: 'Foliage',
  worldpartition: 'World Partition',
  ddc: 'Zwischenspeicher (DDC)',
  audio: 'Audio',
  shader: 'Shader',
  material: 'Material-Editor',
  niagara: 'Niagara (Effekte)',
  browser: 'Eingebetteter Browser',
  physics: 'Physik (Chaos)',
};

function crashActivity(a) {
  if (!a) return '';
  if (a.kind === 'exit') return t('Beim Beenden des Editors');
  if (a.kind === 'viewport') return t('Im Viewport');
  const label = { mode: 'Modus „{name}“', editor: 'Editor für „{name}“', tool: 'Werkzeug „{name}“' }[a.kind] || 'Fenster „{name}“';
  return t(label, { name: a.name });
}

function crashCulprit(c) {
  if (!c) return '';
  if (c.kind === 'plugin') return t('Plugin „{name}“', c);
  if (c.kind === 'project') return t('Code des Projekts ({name})', c);
  if (c.kind === 'game') return t('Spielcode des DevKits ({name})', c);
  return CRASH_AREAS[c.name] ? t(CRASH_AREAS[c.name]) : '';
}

// --- "KI fragen": Frage vorbereiten, im Backend bereinigen, Nutzer sieht und kann aendern ---
function crashPrompt(i) {
  const lines = [t('Mein Unreal Editor ist abgestürzt. Bitte erkläre mir die wahrscheinliche Ursache und wie ich das Problem Schritt für Schritt behebe.'), ''];
  const add = (label, value) => { if (value) lines.push(`${t(label)}: ${value}`); };
  add('Umgebung', [i.version && `Unreal Engine ${i.version}`, i.project].filter(Boolean).join(' – '));
  add('Art des Absturzes', t(CRASH_CATEGORIES[i.category][0]));
  add('Gerade offen', crashActivity(i.activity));
  add('Beteiligt', crashCulprit(i.culprit));
  add(i.assetSource === 'log' ? 'Zuletzt im Log genannt' : 'Betroffenes Asset', i.asset);
  add('Speicher', crashMemory(i));
  add('Wie oft', t('{n}×', { n: i.count }));
  if (i.message) lines.push('', `${t('Fehlermeldung')}:`, i.message.trim());
  if (i.log && i.log.length) {
    lines.push('', `${t('Letzte Warnungen und Fehler vor dem Absturz')}:`, ...i.log.map((l) => `${l.count > 1 ? `${l.count}× ` : ''}${l.text}`));
  }
  return lines.join('\n');
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return; } catch { /* Ersatzweg unten */ }
  const area = document.createElement('textarea');
  area.value = text;
  document.body.appendChild(area);
  area.select();
  try { document.execCommand('copy'); } catch { /* dann eben nur im Browser */ }
  area.remove();
}

async function openAskAi(item) {
  if (!item) return;
  const dlg = $('#aidlg');
  const area = $('#ai-text');
  area.value = (await call('ai_prompt', crashPrompt(item))).text;
  const close = () => { dlg.hidden = true; dlg.onclick = dlg.onkeydown = null; };
  dlg.hidden = false;
  area.scrollTop = 0;
  dlg.querySelectorAll('[data-ai-provider]').forEach((b) => {
    b.onclick = async () => {
      await copyText(area.value);
      try {
        await call('ask_ai', b.dataset.aiProvider, area.value);
        toast(t('Browser wird geöffnet – der Text liegt auch in der Zwischenablage.'));
      } catch (err) {
        toast(err.message);
      }
      close();
    };
  });
  $('#ai-close').onclick = close;
  dlg.onclick = (e) => { if (e.target === dlg) close(); };
  dlg.onkeydown = (e) => { if (e.key === 'Escape') close(); };
  dlg.querySelector('[data-ai-provider]').focus();
}

function crashMemory(i) {
  const f = i.facts || {};
  if (i.category === 'vram' && f.vramBudget) return t('Grafikspeicher: {used} von {total} belegt', { used: mb(f.vramUsed || 0), total: mb(f.vramBudget) });
  if (i.category === 'memory' && f.ramTotal) return t('Arbeitsspeicher: {used} von {total} belegt', { used: mb(f.ramUsed || 0), total: mb(f.ramTotal) });
  return '';
}

async function renderCrashes() {
  $('#meta').textContent = '';
  if (!state.crashes) {
    $('#content').innerHTML = `${toolTabs()}<p class="loading">${esc(t('Lese Absturzberichte …'))}</p>`;
    state.crashes = await call('crash_reports');
    if (state.view !== 'crashes') return;
  }
  const { items, total, projects } = state.crashes;
  $('#meta').textContent = t('{n} Berichte in {p} Projekten', { n: total, p: projects });
  const names = [...new Set(items.map((i) => i.project))].sort((a, b) => a.localeCompare(b));
  if (state.crashProject && !names.includes(state.crashProject)) state.crashProject = '';
  const shown = state.crashShown = items.filter((i) => (!state.crashProject || i.project === state.crashProject)
    && matches(`${t(CRASH_CATEGORIES[i.category][0])} ${i.message} ${i.project} ${i.asset || ''} ${crashCulprit(i.culprit)}`));
  const card = (i, n) => {
    const [title, what, steps] = CRASH_CATEGORIES[i.category];
    const facts = [
      ['Gerade offen', crashActivity(i.activity)],
      ['Beteiligt', crashCulprit(i.culprit)],
      [i.assetSource === 'log' ? 'Zuletzt im Log genannt' : 'Betroffenes Asset', i.asset],
      ['Speicher', crashMemory(i)],
    ].filter(([, v]) => v);
    const log = (i.log || []).map((l) => `${l.count > 1 ? `${l.count}× ` : ''}${l.text}`).join('\n');
    return `<article class="crash">
      <div class="crash-head"><h3>${esc(t(title))}</h3><span class="crash-count">${esc(t('{n}×', { n: i.count }))}</span></div>
      <p class="crash-tip">${esc(t(what))}</p>
      ${facts.length ? `<dl class="crash-facts">${facts.map(([k, v]) => `<div><dt>${esc(t(k))}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>` : ''}
      ${steps.length ? `<div class="crash-steps"><span>${esc(t('Das kannst du tun'))}</span><ol>${steps.map((x) => `<li>${esc(t(x))}</li>`).join('')}</ol></div>` : ''}
      <p class="crash-meta">${esc([i.project, i.version && `UE ${i.version}`, t('Zuletzt {ago}', { ago: ago(i.last) })].filter(Boolean).join(' · '))}</p>
      <div class="crash-foot"><div class="crash-more">
        ${log ? `<details><summary>${esc(t('Letzte Warnungen und Fehler vor dem Absturz'))}</summary><pre>${esc(log)}</pre></details>` : ''}
        ${i.message ? `<details><summary>${esc(t('Originalmeldung anzeigen'))}</summary><pre>${esc(i.message)}</pre></details>` : ''}
      </div><div class="crash-buttons">${i.category !== 'unreadable' ? `<button class="btn ghost small" data-ask-ai="${n}">${esc(t('KI fragen'))}</button>` : ''}
        <button class="btn ghost small" data-folder="${esc(i.folder)}">${esc(t('Ordner'))}</button></div></div></article>`;
  };
  $('#content').innerHTML = `${toolTabs()}<div class="crashes">
    <p class="note">${esc(t('Die Einordnung ist ein Anhaltspunkt und nennt nicht immer die genaue Ursache. Die Berichte werden nur hier auf deinem PC gelesen.'))}</p>
    ${names.length > 1 ? `<label class="field crash-filter"><span>${esc(t('Projekt'))}</span><select id="crash-project"><option value="">${esc(t('Alle Projekte'))}</option>${names.map((n) => `<option value="${esc(n)}" ${n === state.crashProject ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></label>` : ''}
    ${shown.length ? shown.map((i, n) => card(i, n)).join('') : `<p class="empty">${esc(t(total ? 'Nichts gefunden.' : 'Keine Absturzberichte gefunden.'))}</p>`}
  </div>`;
  const filter = $('#crash-project');
  if (filter) filter.onchange = () => { state.crashProject = filter.value; renderCrashes(); };
}

// --- Speicher aufraeumen: nur unkritische Ordner, nichts vorausgewaehlt ----------
const CLEAN_CATEGORIES = {
  logs: ['Protokolle', 'Protokolle des Editors. Werden bei jedem Start neu angelegt.'],
  crashes: ['Absturzberichte', 'Berichte zu früheren Abstürzen. Nur nötig, wenn du diese noch untersuchen möchtest.'],
  worldpartition: ['World-Partition-Protokolle', 'Protokolle vom Aufbau großer Maps. Werden bei Bedarf neu angelegt.'],
  shaderdebug: ['Shader-Debug-Daten', 'Daten für die Fehlersuche bei Shadern. Für die normale Arbeit nicht nötig.'],
  materialstats: ['Material-Statistiken', 'Auswertungen zu Materialien. Werden bei Bedarf neu angelegt.'],
  localcook: ['Lokale Cooks', 'Ergebnisse lokaler Cooks des DevKits (ModTools/Output). Werden beim nächsten Cook neu erzeugt.'],
  ddc: ['Shader- und Textur-Zwischenspeicher', 'Berechnete Shader und Texturen. Unreal erzeugt sie neu, das nächste Öffnen dauert dann aber deutlich länger.'],
};

// --- Werkzeuge: Aufraeumen und Abstuerze unter einem Menuepunkt, spaeter erweiterbar ---
const TOOL_VIEWS = ['cleanup', 'crashes'];

const TOOLS = [
  { view: 'cleanup', name: 'Speicher aufräumen', start: 'Suche starten',
    text: 'Findet Protokolle, Absturzberichte, Zwischenspeicher und lokale Cooks in deinen Projekten und DevKits, die Unreal bei Bedarf neu erzeugt. Du wählst selbst aus, was gelöscht wird.',
    hint: 'Die Suche löscht nichts.',
    icon: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/>' },
  { view: 'crashes', name: 'Abstürze', start: 'Berichte einlesen',
    text: 'Liest die Absturzberichte deiner Projekte und DevKits, fasst gleiche Fehler zusammen und erklärt in einfachen Schritten, was du tun kannst.',
    hint: 'Alles bleibt auf deinem PC.',
    icon: '<path d="M12 3l9 16H3z"/><path d="M12 10v4M12 17v.5"/>' },
];

function toolTabs() {  // Kopf der einzelnen Werkzeuge: zurueck zur Uebersicht
  return `<div class="tool-back"><button class="btn ghost small" data-view-go="tools">← ${esc(t('Alle Werkzeuge'))}</button></div>`;
}

function renderTools() {
  $('#meta').textContent = '';
  $('#content').innerHTML = `<div class="tools-grid">${TOOLS.map((x) => `<article class="tool-card">
      <svg class="tool-icon" viewBox="0 0 24 24" aria-hidden="true">${x.icon}</svg>
      <h2>${esc(t(x.name))}</h2>
      <p>${esc(t(x.text))}</p>
      <div class="tool-foot"><span>${esc(t(x.hint))}</span><button class="btn" data-tool-start="${x.view}">${esc(t(x.start))}</button></div>
    </article>`).join('')}</div>`;
}

function progressBox(title) {
  return `${toolTabs()}<div class="clean-progress"><h2>${esc(t(title))}</h2>
    <div class="track"><div class="fill js-clean-fill"></div></div>
    <p class="clean-step js-clean-step">${esc(t('Wird vorbereitet …'))}</p></div>`;
}

// Fragt den Stand ab, solange Suche oder Loeschen laufen (die Aufrufe laufen parallel)
async function watchCleanup(work) {
  let running = true;
  (async () => {
    while (running) {
      try { paintCleanProgress(await call('cleanup_progress')); } catch { /* naechster Versuch */ }
      await new Promise((r) => setTimeout(r, 300));
    }
  })();
  try { return await work; } finally { running = false; }
}

function paintCleanProgress(p) {
  if (!p.phase) return;
  // die Suche steht auf der Seite, das Loeschen im Popup
  const box = p.phase === 'clean' ? $('#cleandlg') : $('#content');
  const fill = box.querySelector('.js-clean-fill');
  const step = box.querySelector('.js-clean-step');
  if (!fill || !step) return;
  fill.style.width = `${p.total ? Math.min(100, (p.done / p.total) * 100) : 0}%`;
  const cat = CLEAN_CATEGORIES[p.category] ? t(CLEAN_CATEGORIES[p.category][0]) : '';
  if (p.phase === 'scan') {
    step.textContent = p.step === 'manifest'
      ? t('{project}: lese Epics Dateiliste, damit nichts von Epic gelöscht wird …', { project: p.project })
      : t('Durchsuche {project} ({n} von {m})', { project: p.project, n: Math.min(p.done + 1, p.total), m: p.total }) + (cat ? ` · ${cat}` : '');
  } else {
    step.textContent = t('{done} von {total} gelöscht · {files} Dateien', { done: mb(p.done / 1048576), total: mb(p.total / 1048576), files: n0(p.files) })
      + (p.project ? ` · ${cat} – ${p.project}` : '');
  }
}

async function renderCleanup() {
  $('#meta').textContent = '';
  if (!state.cleanup) {
    $('#content').innerHTML = progressBox('Suche nach aufräumbaren Ordnern …');
    // laeuft schon eine Suche (Tab gewechselt und zurueck), wird auf dieselbe gewartet
    state.cleanScan ||= watchCleanup(call('cleanup_scan')).finally(() => { state.cleanScan = null; });
    state.cleanup = await state.cleanScan;
    if (state.view !== 'cleanup' || state.cleanRun) return;
  }
  const groups = new Map();
  for (const i of state.cleanup.items) {
    if (!groups.has(i.dir)) groups.set(i.dir, { name: i.project, dir: i.dir, items: [] });
    groups.get(i.dir).items.push(i);
  }
  const sum = (g) => g.items.reduce((n, i) => n + i.mb, 0); // groesste Einsparung zuerst
  const row = (i) => {
    const [name, help] = CLEAN_CATEGORIES[i.category];
    return `<label class="clean-row"><input type="checkbox" data-clean="${esc(i.id)}" data-mb="${Number(i.mb)}">
      <span class="clean-text"><span class="clean-name">${esc(t(name))}</span><span class="clean-help">${esc(t(help))}</span></span>
      <span class="clean-size">${esc(mb(i.mb))}</span></label>`;
  };
  $('#content').innerHTML = `${toolTabs()}<div class="cleanup">
    <p class="note">${esc(t('Hier stehen nur Ordner, die Unreal neu erzeugt oder die reine Protokolle sind. Deine Arbeit, Autosaves und Einstellungen sind nicht dabei, und Dateien von Epic werden nie gelöscht. Das Löschen ist endgültig und geschieht auf eigene Gefahr.'))}</p>
    ${state.cleanup.editorRunning ? `<p class="note bad">${esc(t('Bitte zuerst den Unreal Editor schließen.'))}</p>` : ''}
    ${groups.size ? [...groups.values()].sort((a, b) => sum(b) - sum(a)).map((g) => `<section class="clean-group"><div class="home-head"><h2 title="${esc(g.dir)}">${esc(g.name)}</h2><span class="clean-dir">${esc(g.dir)}</span></div>${g.items.map(row).join('')}</section>`).join('')
    : `<p class="empty">${esc(t('Nichts zum Aufräumen gefunden.'))}</p>`}
    ${groups.size ? `<div class="clean-bar"><span id="clean-total"></span><button class="btn danger" id="clean-go" data-clean-go="1" disabled>${esc(t('Auswahl löschen'))}</button></div>` : ''}
  </div>`;
  updateCleanBar();
}

function updateCleanBar() {
  const picked = [...document.querySelectorAll('[data-clean]:checked')];
  const total = picked.reduce((sum, c) => sum + Number(c.dataset.mb), 0);
  const label = $('#clean-total');
  if (!label) return;
  label.textContent = t('Ausgewählt: {size}', { size: mb(total) });
  $('#clean-go').disabled = !picked.length || !!state.cleanup?.editorRunning;
}

async function runCleanup() {
  const picked = [...document.querySelectorAll('[data-clean]:checked')];
  const total = picked.reduce((sum, c) => sum + Number(c.dataset.mb), 0);
  if (!(await askConfirm(t('{size} endgültig löschen?\n\nDie Dateien kommen nicht in den Papierkorb. Das Löschen geschieht auf eigene Gefahr.', { size: mb(total) }), { ok: 'Endgültig löschen', danger: true }))) return;
  // Loeschen im Popup: laesst sich nicht wegklicken, solange es laeuft
  const dlg = $('#cleandlg');
  const ok = $('#cleandlg-ok');
  const fill = dlg.querySelector('.js-clean-fill');
  const step = dlg.querySelector('.js-clean-step');
  $('#cleandlg-title').textContent = t('Wird gelöscht …');
  fill.style.width = '0%';
  step.textContent = t('Wird vorbereitet …');
  ok.hidden = true;
  dlg.hidden = false;
  state.cleanRun = true;
  try {
    const res = await watchCleanup(call('cleanup_run', picked.map((c) => c.dataset.clean)));
    $('#cleandlg-title').textContent = t('Aufräumen fertig');
    fill.style.width = '100%';
    step.textContent = t(res.skipped ? '{size} freigegeben, {n} Dateien waren in Benutzung.' : '{size} freigegeben.', { size: mb(res.freedMb), n: res.skipped });
  } catch (err) {
    $('#cleandlg-title').textContent = t('Löschen nicht möglich');
    step.textContent = err.message;
  } finally {
    state.cleanRun = false;
  }
  ok.hidden = false;
  ok.focus();
  ok.onclick = () => { dlg.hidden = true; };
  state.cleanup = null; // Uebersicht hinter dem Popup gleich neu einlesen
  if (state.view === 'cleanup') render();
}

async function show(view, refresh = false) {
  const panel = (x) => x === 'store' || x === 'account'; // eigenes Browser-Element ueber dem Inhalt
  setTimeout(syncPluginArea); // Fensterelement eines Plugins verschwindet mit seiner Seite
  setTimeout(syncDock);
  if (view !== 'home') stopWidgets(); // Widgets laufen nur auf der Startseite
  if (panel(state.view) && state.view !== view) call('store_hide', state.view);
  state.view = view;
  $('#nav-plugins').classList.remove('open'); // die neue Seite zeigt sich selbst, nichts wieder einblenden
  $('.nav-plugins-btn')?.setAttribute('aria-expanded', 'false');
  document.body.classList.toggle('store-mode', panel(view));
  if (!panel(view)) pageBar();
  document.body.classList.toggle('home-mode', view === 'home');
  document.querySelectorAll('.nav').forEach((b) => b.classList.toggle('active', b.dataset.view === view
    || (b.dataset.view === 'tools' && TOOL_VIEWS.includes(view))));
  syncPluginMenu();
  $('#acc-open').classList.toggle('active', view === 'account');
  $('#view-title').textContent = view.startsWith('plugin:') ? (pluginById(view.slice(7))?.name || '') : t(TITLES[view]);
  dlBar(...dlBarJobs);
  try {
    if (refresh) {
      $('#content').innerHTML = `<p class="loading">${esc(t(view === 'crashes' ? 'Lese Absturzberichte …' : view === 'cleanup' ? 'Suche nach aufräumbaren Ordnern …' : view === 'projects' ? 'Suche Projekte …' : view === 'fab' && state.fabTab === 'local' ? 'Lese lokale Assets …' : 'Lade von Epic … das kann beim ersten Mal eine Minute dauern.'))}</p>`;
      if (view === 'fab' && state.fabTab === 'local') state.local = null; // nur neu nachmessen, kein Epic-Abruf
      else if (view === 'cleanup') state.cleanup = null;
      else if (view === 'crashes') state.crashes = null;
      else if (view === 'fab') await loadFab(true);
      else if (view === 'projects') await loadProjects(true);
      else await loadLibrary(true);
    } else if ((view === 'fab' && !state.fab) || (['games', 'unreal', 'home'].includes(view) && !state.library)) {
      $('#content').innerHTML = `<p class="loading">${esc(t('Lade Bibliothek …'))}</p>`;
    }
    await render();
    $('main').scrollTop = 0;
  } catch (err) {
    $('#content').innerHTML = `<p class="empty">${esc(t('Fehler beim Laden: {msg}', { msg: err.message }))}</p>`;
  }
}

// --- Plugins (experimentell) ---------------------------------------------
// Ein Plugin laeuft in einem <iframe sandbox="allow-scripts"> vom eigenen Plugin-Server
// (anderer Ursprung). Es spricht nur per postMessage mit dieser Seite; hier wird jede
// Anfrage dem Rahmen zugeordnet, aus dem sie kam - nie dem, was die Nachricht behauptet.
const PLUGIN_THEME = ['bg', 'surface', 'raised', 'line', 'line-soft', 'ink', 'muted', 'faint', 'brand', 'amber', 'on-brand', 'ok', 'warn'];
// Plugins sehen aus wie das gewaehlte Design - auch wie selbst gebaute: Wir messen an echten (unsichtbaren)
// Knoepfen, Karten und Feldern, wie sie gerade aussehen, und geben das als --sc-btn-bg, --sc-card-clip ... weiter.
const PLUGIN_PROBE = { btn: ['button', 'btn'], ghost: ['button', 'btn ghost'], danger: ['button', 'btn danger'], card: ['div', 'card'], input: ['input', ''] };
function pluginTheme() {
  const root = getComputedStyle(document.documentElement);
  const theme = Object.fromEntries(PLUGIN_THEME.map((k) => [k, root.getPropertyValue(`--${k}`).trim()]));
  theme.bad = root.getPropertyValue('--danger').trim() || '#F07A5A';
  theme.scheme = document.documentElement.dataset.themeLight !== undefined ? 'light' : 'dark';
  for (const k of ['font-display', 'font-body']) theme[k] = root.getPropertyValue(`--${k}`).trim();
  const box = document.createElement('div');
  box.style.cssText = 'position:absolute;visibility:hidden;pointer-events:none;left:0;top:0';
  document.querySelector('main').append(box);
  for (const [name, [tag, cls]] of Object.entries(PLUGIN_PROBE)) {
    const el = document.createElement(tag);
    el.className = cls;
    if (tag === 'input') el.type = 'search';
    box.append(el);
    const c = getComputedStyle(el);
    const look = {
      bg: c.backgroundImage === 'none' ? c.backgroundColor : `${c.backgroundImage} ${c.backgroundColor}`,
      border: `${c.borderTopWidth} ${c.borderTopStyle} ${c.borderTopColor}`, radius: c.borderTopLeftRadius, clip: c.clipPath, shadow: c.boxShadow, color: c.color,
    };
    // Umgerechnete Formen (shapes.js, Linux) passen nicht auf Plugins: Aussparungen ohne ihr Zeichen, Raender fehlen.
    // Dort gilt wie unter Windows die normale Ecke des Designs.
    const plain = c.getPropertyValue('--shape-radius').trim();
    if (plain && /^shape\(/.test(c.clipPath)) Object.assign(look, { radius: plain, clip: 'none' });
    if (name === 'btn') Object.assign(look, { weight: c.fontWeight, case: c.textTransform, spacing: c.letterSpacing });
    for (const [k, v] of Object.entries(look)) if (!/url\(/i.test(v)) theme[`${name}-${k}`] = v;
  }
  box.remove();
  return theme;
}
// Der Rahmen fuellt genau den Platz unter der Ueberschrift - so scrollt nur das Plugin, nicht zusaetzlich die Seite
function fitPlugin() {
  const el = pluginFrame.el;
  const main = document.querySelector('main');
  if (!el?.isConnected) return;
  const top = el.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop;
  el.style.height = `${Math.max(420, Math.floor(main.clientHeight - top - parseFloat(getComputedStyle(main).paddingBottom) / 2))}px`;
}
window.addEventListener('resize', fitPlugin);
const PLUGIN_ALLOW = ['camera', 'microphone', 'geolocation', 'display-capture', 'clipboard-read', 'clipboard-write', 'usb',
  'serial', 'hid', 'bluetooth', 'payment', 'midi', 'fullscreen', 'publickey-credentials-get', 'screen-wake-lock']
  .map((f) => `${f} 'none'`).join('; ');
const pluginFrame = { id: null, el: null, lastNotify: 0, asking: false };
const pluginById = (id) => state.plugins?.items?.find((p) => p.id === id);

async function loadPlugins() {
  try { state.plugins = await call('plugins_state'); } catch { state.plugins = { enabled: false, items: [] }; }
  renderPluginNav();
  const d = pluginById(pluginDock.id);
  if (pluginDock.id && (!d?.active || d.version !== pluginDock.version)) removeDock();
  if (state.view === 'home') renderWidgets(); // Plugins kamen erst nach der Startseite an
  else stopWidgets();
  return state.plugins;
}

// Welche Plugins stehen im Menue? Angeheftete zuerst, herausgenommene (on: false) nur in der Uebersicht "Alle Plugins"
const PLUGINS_PLAIN = 3; // bis hierhin braucht das Menue keinen Eintrag "Alle Plugins" (ausser es ist etwas herausgenommen)
function pluginMenuItems() {
  const items = state.plugins?.enabled ? state.plugins.items.filter((p) => p.active) : [];
  const { pinned = [], hidden = [] } = state.pluginMenu || {};
  const rank = (p) => (pinned.includes(p.id) ? pinned.indexOf(p.id) : pinned.length);
  return items.map((p) => ({ p, on: !hidden.includes(p.id) })).sort((a, b) => rank(a.p) - rank(b.p));
}

function renderPluginNav() {
  const box = $('#nav-plugins');
  const all = pluginMenuItems(), items = all.filter((i) => i.on).map((i) => i.p);
  box.hidden = !all.length;
  box.dataset.more = all.length > PLUGINS_PLAIN || items.length < all.length ? '1' : '';
  // Knopf + Liste: Designs mit Menue am oberen Rand (Lumen) zeigen die Liste als Dropdown, alle anderen offen
  box.classList.toggle('single', items.length + (box.dataset.more ? 1 : 0) === 1);
  box.innerHTML = `<button class="nav nav-plugins-btn" aria-haspopup="true" aria-expanded="false" aria-controls="nav-plugins-list"><svg class="ico" aria-hidden="true"><use href="#i-plugin"/></svg><span class="nav-label"></span><svg class="chev" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 4.5 6 8l3.5-3.5"/></svg></button><div class="nav-plugins-list" id="nav-plugins-list">${items.map((p) => `<button class="nav nav-plugin" data-view="plugin:${esc(p.id)}" title="${esc(p.description || p.name)}"><svg class="ico" aria-hidden="true"><use href="#i-plugin"/></svg><span class="nav-label">${esc(p.shortName || p.name)}${p.source === 'dev' ? ' <span class="plugin-tag">DEV</span>' : ''}</span></button>`).join('')}<button class="nav nav-plugin nav-plugins-all" data-view="plugins" title="${esc(t('Alle Plugins öffnen, anheften oder aus dem Menü nehmen'))}"${box.dataset.more ? '' : ' hidden'}><svg class="ico" aria-hidden="true"><use href="#i-plugins"/></svg><span class="nav-label">${esc(t('Alle Plugins'))} <span class="nav-total">${all.length}</span></span></button></div>`;
  box.querySelector('.nav-plugins-btn').onclick = () => openPluginMenu(!box.classList.contains('open'));
  openPluginMenu(false);
  box.querySelectorAll('.nav-plugin').forEach((b) => {
    b.onclick = () => show(b.dataset.view);
    b.classList.toggle('active', b.dataset.view === state.view);
  });
  fitNav();
  if (state.view === 'plugins') { if (all.length) render(); else show('settings'); }
  if (state.view.startsWith('plugin:') && !all.some((i) => `plugin:${i.p.id}` === state.view)) show('settings');
}

// Menue links: Werkzeuge, Einstellungen und Konto bleiben immer im Fenster. Reicht die Hoehe nicht, ruecken die
// Eintraege zusammen, dann wandern die hinteren Plugins in die Uebersicht "Alle Plugins", zuletzt laesst sich das Menue rollen
function fitNav() {
  const cls = document.body.classList, box = $('#nav-plugins'), side = $('.side'), acc = $('.account');
  const all = box.querySelector('.nav-plugins-all'), items = [...box.querySelectorAll('.nav-plugin:not(.nav-plugins-all)')];
  cls.remove('nav-tight', 'nav-scroll');
  items.forEach((b) => { b.hidden = false; });
  if (all) all.hidden = !box.dataset.more;
  if (cls.contains('nav-left')) {
    const over = () => acc.getBoundingClientRect().bottom > side.getBoundingClientRect().bottom - parseFloat(getComputedStyle(side).paddingBottom) + 1;
    if (over()) cls.add('nav-tight');
    for (let i = items.length - 1; i >= 0 && over(); i--) { all.hidden = false; items[i].hidden = true; }
    if (over()) cls.add('nav-scroll');
  }
  syncPluginMenu();
  syncPluginTiles();
}
{
  // Fenster, Konto und Schriften aendern die Hoehe. Das Aufklappen der schmalen Leiste aendert nur die Breite und zaehlt nicht
  const parts = ['.side', '.brand', '.account'].map((x) => $(x));
  let last = '', wait = false;
  const watch = new ResizeObserver(() => {
    if (wait) return;
    wait = true;
    requestAnimationFrame(() => {
      wait = false;
      const now = [innerHeight, ...parts.map((x) => x.offsetHeight)].join();
      if (now === last) return;
      placeNav();
      last = [innerHeight, ...parts.map((x) => x.offsetHeight)].join();
    });
  });
  parts.forEach((x) => watch.observe(x));
}

// Der Knopf des Dropdowns zeigt das gerade offene Plugin, "Alle Plugins" leuchtet auch fuer eines, das nicht im Menue steht
function syncPluginMenu() {
  const btn = $('.nav-plugins-btn');
  if (!btn) return;
  const p = state.view.startsWith('plugin:') ? pluginById(state.view.slice(7)) : null;
  btn.classList.toggle('active', !!p || state.view === 'plugins');
  btn.querySelector('.nav-label').textContent = p ? (p.shortName || p.name) : t('Plugins');
  const shown = p && [...document.querySelectorAll('.nav-plugin')].some((b) => !b.hidden && b.dataset.view === state.view);
  $('.nav-plugins-all').classList.toggle('active', state.view === 'plugins' || (!!p && !shown));
}

// --- Uebersicht "Alle Plugins": oeffnen, anheften, aus dem Menue nehmen
function renderPluginTiles() {
  const all = pluginMenuItems();
  if (!all.length) { show('settings'); return; }
  const q = $('#search').value.trim().toLowerCase();
  const hits = all.filter(({ p }) => !q || `${p.name} ${p.shortName || ''} ${p.author} ${p.description || ''}`.toLowerCase().includes(q)); // Reihenfolge wie im Menue
  const icon = (p) => (p.icon && state.plugins.origin ? `<img src="${esc(`${state.plugins.origin}/p/${encodeURIComponent(p.id)}/${p.icon.split('/').map(encodeURIComponent).join('/')}`)}" alt="">` : '')
    + '<svg class="ico" aria-hidden="true"><use href="#i-plugin"/></svg>';
  const card = ({ p, on }) => `<div class="card plug-tile" data-plug="${esc(p.id)}">
      <div class="plug-cover"><span class="plug-ghost" aria-hidden="true">${icon(p)}</span><span class="plug-icon">${icon(p)}</span>
        ${p.source === 'dev' ? '<span class="plugin-tag">DEV</span>' : p.tier === 'official' ? `<span class="plugin-tag official">${esc(t('Offiziell'))}</span>` : ''}</div>
      <div class="body"><div class="plug-name">${esc(p.name)}</div>
        <div class="sub">${esc(t('von {author}', { author: p.author }))} · v${esc(p.version)}</div>
        <p class="plug-desc" title="${esc(p.description || '')}">${esc(p.description || '')}</p>
        <p class="plug-note" hidden>${esc(t('Im Menü ist gerade kein Platz dafür.'))}</p>
        <div class="plug-actions"><button class="btn small plug-open" data-plugin-open="${esc(p.id)}" aria-label="${esc(`${t('Öffnen')}: ${p.name}`)}">${esc(t('Öffnen'))}</button>
          <button class="btn ghost small plug-pin" data-plugin-pin="${esc(p.id)}" data-on="${on ? '1' : ''}" title="${esc(t(on ? 'Aus dem Menü nehmen' : 'Im Menü anheften'))}" aria-label="${esc(`${t(on ? 'Aus dem Menü nehmen' : 'Im Menü anheften')}: ${p.name}`)}"><svg class="ico" aria-hidden="true"><use href="#i-pin"/></svg>${esc(t(on ? 'Abheften' : 'Anheften'))}</button></div></div></div>`;
  const groups = [['Im Menü', hits.filter((i) => i.on)], ['Nicht im Menü', hits.filter((i) => !i.on)]].filter(([, list]) => list.length);
  const more = `<div class="home-actions"><button class="btn ghost small" data-plugin-manage="discover">${esc(t('Weitere entdecken'))}</button><button class="btn ghost small" data-plugin-manage="installed">${esc(t('Plugins verwalten'))}</button></div>`;
  $('#content').innerHTML = groups.map(([title, list], n) => `<section class="plug-group"><div class="home-head"><h2>${esc(t(title))}</h2>${n ? '' : more}</div>
      <div class="plug-grid">${list.map(card).join('')}</div></section>`).join('') || `<p class="empty">${esc(t('Nichts gefunden.'))}</p>`;
  // Die ganze Karte oeffnet das Plugin (Maus), fuer die Tastatur gibt es die beiden Knoepfe
  $('#content').querySelectorAll('.plug-tile').forEach((el) => { el.onclick = (e) => { if (!e.target.closest('button')) show(`plugin:${el.dataset.plug}`); }; });
  // Symbol fehlt oder laesst sich nicht laden: das allgemeine Plugin-Symbol bleibt stehen
  $('#content').querySelectorAll('.plug-cover img').forEach((img) => { img.onerror = () => img.remove(); });
  syncPluginTiles();
}

function syncPluginTiles() {
  if (state.view !== 'plugins') return;
  const all = pluginMenuItems();
  const placed = (id) => [...document.querySelectorAll('.nav-plugin')].some((b) => !b.hidden && b.dataset.view === `plugin:${id}`);
  for (const { p, on } of all) {
    const tile = document.querySelector(`.plug-tile[data-plug="${CSS.escape(p.id)}"]`);
    if (!tile) continue;
    tile.querySelector('.plug-note').hidden = !on || placed(p.id);
  }
  $('#meta').textContent = t('{n} von {m} angeheftet', { n: all.filter((i) => i.on).length, m: all.length });
}

// Neu Angeheftetes kommt nach vorn - so ist sicher Platz dafuer
async function pinPlugin(id) {
  const on = pluginMenuItems().find((i) => i.p.id === id)?.on;
  const { pinned = [], hidden = [] } = state.pluginMenu || {};
  const without = (list) => list.filter((x) => x !== id);
  state.pluginMenu = on ? { pinned: without(pinned), hidden: [...without(hidden), id] } : { pinned: [id, ...without(pinned)], hidden: without(hidden) };
  const y = $('main').scrollTop;
  renderPluginNav(); // zeichnet auch die Uebersicht neu
  $('main').scrollTop = y;
  document.querySelector(`[data-plugin-pin="${CSS.escape(id)}"]`)?.focus();
  try {
    const r = await call('save_settings', { pluginMenu: state.pluginMenu });
    if (r?.error) toast(r.error);
  } catch (err) { toast(err.message); }
}

// Store und Plugin-Bereiche liegen als Fensterelemente UEBER der Oberflaeche - solange das Dropdown offen ist, weg damit
function openPluginMenu(on) {
  const box = $('#nav-plugins');
  if (box.classList.contains('open') === on) return;
  box.classList.toggle('open', on);
  box.querySelector('.nav-plugins-btn')?.setAttribute('aria-expanded', String(on));
  syncPluginArea();
  if (state.view === 'store' || state.view === 'account') {
    if (on) call('store_hide', state.view).catch(() => {});
    else { const r = storeRect(); if (r) call('store_show', null, r, state.view).catch(() => {}); }
  }
}
document.addEventListener('pointerdown', (e) => { if (!e.target.closest('#nav-plugins')) openPluginMenu(false); });
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape' || !$('#nav-plugins').classList.contains('open')) return;
  openPluginMenu(false);
  $('.nav-plugins-btn')?.focus();
});
window.addEventListener('blur', () => openPluginMenu(false)); // Klick in einen Plugin-Rahmen

function renderPlugin(id) {
  const p = pluginById(id);
  pluginFrame.id = null;
  pluginFrame.el = null;
  pluginFrame.area = null;
  syncPluginArea();
  if (!p || !p.active || !state.plugins.origin) {
    $('#meta').textContent = '';
    $('#content').innerHTML = `<p class="empty">${esc(t('Dieses Plugin ist nicht aktiv.'))}</p>`;
    return;
  }
  $('#meta').textContent = p.source === 'dev' ? t('Entwicklung – von niemandem geprüft')
    : `${t(p.tier === 'official' ? 'Offizielles Plugin' : 'Community-Plugin')} · ${p.author} · v${p.version}`;
  const path = p.entry.split('/').map(encodeURIComponent).join('/');
  const src = `${state.plugins.origin}/p/${encodeURIComponent(p.id)}/${path}`;
  $('#content').innerHTML = `<iframe class="plugin-frame" sandbox="allow-scripts" referrerpolicy="no-referrer"
    allow="${PLUGIN_ALLOW}" src="${esc(src)}" title="${esc(p.name)}"></iframe>`;
  const el = $('#content .plugin-frame');
  pluginFrame.id = p.id;
  pluginFrame.el = el;
  fitPlugin();
  if (isOfficialNative(p) && p.permissions.native.dock) ensureDock(p);
  const hint = state.pluginHint?.id === p.id ? state.pluginHint.text : '';
  state.pluginHint = null;
  el.addEventListener('load', () => {
    pluginInit(el, p, 'page', hint);
    requestAnimationFrame(() => el.classList.add('ready'));
  });
}

// kind: 'page' | 'dock' | 'widget' - so weiss ein Plugin, in welcher Rolle seine Seite laeuft.
// hint: kurzer Text, den das eigene Widget beim Oeffnen der Seite mitgegeben hat (z. B. "cook")
function pluginInit(el, p, kind = 'page', hint = '') {
  el.contentWindow?.postMessage({ siccora: 1, type: 'init', theme: pluginTheme(),
    info: { lang: LANG, kind, hint, plugin: { id: p.id, name: p.name, version: p.version } } }, '*');
}

// --- Offizielle Plugins: Leiste am unteren Rand und eigener Fensterbereich (z. B. Musik) ---
const isOfficialNative = (p) => p?.tier === 'official' && !!p.permissions.native;
const pluginDock = { id: null, el: null, version: null, height: 0 };
// alles, was unten am Fensterrand liegt: Plugin-Leiste und Downloadleiste
const dockHeight = () => (document.body.classList.contains('has-dock') ? pluginDock.height : 0)
  + (document.body.classList.contains('has-dlbar') ? $('#dl-bar').offsetHeight : 0);

function ensureDock(p) {
  if (pluginDock.id === p.id && pluginDock.el?.isConnected) return;
  removeDock();
  const box = document.createElement('div');
  box.id = 'plugin-dock';
  const el = document.createElement('iframe');
  el.className = 'plugin-frame';
  el.setAttribute('sandbox', 'allow-scripts');
  el.referrerPolicy = 'no-referrer';
  el.allow = PLUGIN_ALLOW;
  el.title = p.name;
  el.addEventListener('load', () => { pluginInit(el, p, 'dock'); el.classList.add('ready'); });
  el.src = `${state.plugins.origin}/p/${encodeURIComponent(p.id)}/${p.permissions.native.dock.split('/').map(encodeURIComponent).join('/')}`;
  box.append(el);
  document.body.append(box);
  Object.assign(pluginDock, { id: p.id, el, version: p.version, height: 0 });
}

function removeDock() {
  $('#plugin-dock')?.remove();
  Object.assign(pluginDock, { id: null, el: null, version: null, height: 0 });
  syncDock();
}

// auf der eigenen Seite des Plugins ist die Leiste ueberfluessig
function syncDock() {
  const on = !!pluginDock.id && pluginDock.height > 0 && state.view !== `plugin:${pluginDock.id}`;
  const box = $('#plugin-dock');
  const main = document.querySelector('main');
  if (box) {
    const r = main.getBoundingClientRect();
    box.style.cssText = `left:${r.left}px;width:${r.width}px;height:${pluginDock.height}px`;
  }
  document.documentElement.style.setProperty('--dock-h', `${on ? pluginDock.height : 0}px`);
  if (document.body.classList.contains('has-dock') === on) return;
  document.body.classList.toggle('has-dock', on);
  window.dispatchEvent(new Event('resize')); // Store-Bereich und Plugin-Seite passen sich an
}
window.addEventListener('resize', syncDock);
window.addEventListener('resize', placeBar);
new ResizeObserver(() => { syncDock(); placeBar(); }).observe(document.querySelector('main'));

// Der Bereich liegt als echtes Fensterelement UEBER der Oberflaeche - deshalb weg damit, sobald die Seite
// verlassen wird oder ein Dialog aufgeht. Meldungen nacheinander, damit die letzte auch zuletzt ankommt.
const areaSync = { sent: '', id: null, queue: Promise.resolve() };
function syncPluginArea() {
  const { el, id, area } = pluginFrame;
  let rect = null;
  if (area && el?.isConnected && state.view === `plugin:${id}` && !document.querySelector('.overlay:not([hidden]), #nav-plugins.open')) {
    const f = el.getBoundingClientRect();
    const m = document.querySelector('main').getBoundingClientRect();
    const left = Math.max(f.left, f.left + area.x, m.left, menuEdge());
    const top = Math.max(f.top, f.top + area.y, m.top);
    const right = Math.min(f.right, f.left + area.x + area.w, m.right);
    const bottom = Math.min(f.bottom, f.top + area.y + area.h, m.bottom);
    const k = window.devicePixelRatio || 1;
    if (right - left > 40 && bottom - top > 40) rect = { x: Math.round(left * k), y: Math.round(top * k), w: Math.round((right - left) * k), h: Math.round((bottom - top) * k) };
  }
  const send = (pid, r) => { areaSync.queue = areaSync.queue.then(() => call('plugin_area', pid, r)).catch(() => {}); };
  const now = rect ? JSON.stringify([id, rect]) : '';
  if (now === areaSync.sent) return;
  if (areaSync.id && areaSync.id !== id) send(areaSync.id, null);
  if (rect) send(id, rect); else if (areaSync.id === id) send(id, null);
  areaSync.sent = now;
  areaSync.id = rect ? id : null;
}
window.addEventListener('resize', () => requestAnimationFrame(syncPluginArea));
// erst wenn das Menue zur Ruhe kommt: kurz darueberfahren laesst die Webseite in Ruhe
new ResizeObserver(() => { clearTimeout(menuEdgeTimer); menuEdgeTimer = setTimeout(syncMenuEdge, 60); }).observe($('.side'));
document.querySelector('main').addEventListener('scroll', syncPluginArea, { passive: true });
new MutationObserver(syncPluginArea).observe(document.body, { subtree: true, attributes: true, attributeFilter: ['hidden'] });
// anderes Design oder andere Sprache: die Leiste wird nicht neu geladen, also Farben nachreichen
new MutationObserver(() => setTimeout(() => {
  const p = pluginById(pluginDock.id);
  if (p) pluginInit(pluginDock.el, p, 'dock');
  for (const f of widgetFrames.values()) { const w = pluginById(f.id); if (w) pluginInit(f.el, w, 'widget'); }
  syncDock();
}, 400)).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'lang'] });

// ruft der Launcher (plugin_native) auf: Nachricht aus dem Python-Teil an die eigenen Rahmen
function pluginEvent(id, data) {
  for (const f of [pluginFrame, pluginDock, ...widgetFrames.values()]) if (f.id === id && f.el?.isConnected) f.el.contentWindow?.postMessage({ siccora: 1, type: 'event', data }, '*');
}

window.addEventListener('message', async (e) => {
  const from = [pluginFrame, pluginDock, ...widgetFrames.values()].find((f) => f.el?.isConnected && f.el.contentWindow === e.source);
  if (!from || e.origin !== 'null') return;
  const m = e.data;
  if (!m || m.siccora !== 1 || !Number.isInteger(m.id) || typeof m.method !== 'string') return;
  const p = pluginById(from.id);
  const target = e.source;
  const reply = (ok, val) => target.postMessage({ siccora: 1, id: m.id, ok, [ok ? 'result' : 'error']: val }, '*');
  try { reply(true, await pluginRequest(p, m.method, Array.isArray(m.args) ? m.args.slice(0, 5) : [], from)); }
  catch (err) { reply(false, err.message || t('Fehler')); }
});

// Ein Widget zeigt nur an: keine Dialoge (Token, Ordner, Dateien), keine Hinweise - das bleibt der Plugin-Seite
const WIDGET_METHODS = new Set(['fetch', 'storage.get', 'storage.set', 'storage.remove', 'storage.keys', 'secret.isSet', 'native.call', 'open', 'page.show', 'widget.height']);
async function pluginRequest(p, method, args, from) {
  if (!p || !p.active) throw new Error(t('Plugin ist nicht aktiv.'));
  const unknown = () => new Error(t('Unbekannte Anfrage: {name}', { name: String(method).slice(0, 40) }));
  if (from.kind === 'widget') {
    if (!WIDGET_METHODS.has(method)) throw unknown();
    if (method === 'widget.height') {
      const h = Math.min(360, Math.max(40, Math.round(Number(args[0]) || 0)));
      if (h !== from.height) { from.height = h; from.el.style.height = `${h}px`; }
      return true;
    }
    if (method === 'page.show') {
      const hint = typeof args[0] === 'string' && /^[a-z0-9:_-]{1,40}$/i.test(args[0]) ? args[0] : '';
      state.pluginHint = { id: p.id, text: hint };
      await show(`plugin:${p.id}`);
      return true;
    }
  } else if (method === 'widget.height') throw unknown();
  if (method === 'area' || method === 'dock' || method === 'page.show') {
    if (!isOfficialNative(p) || from !== (method === 'area' ? pluginFrame : pluginDock)) throw unknown();
    if (method === 'area') {
      const r = args[0];
      pluginFrame.area = r && ['x', 'y', 'w', 'h'].every((k) => Number.isFinite(r[k])) ? { x: r.x, y: r.y, w: r.w, h: r.h } : null;
      syncPluginArea();
    } else if (method === 'dock') {
      pluginDock.height = args[0] > 0 ? Math.min(96, Math.max(48, Math.round(args[0]))) : 0;
      syncDock();
    } else await show(`plugin:${p.id}`);
    return true;
  }
  if (method === 'notify') {
    if (!p.permissions.notify) throw new Error(t('Dieses Plugin darf keine Hinweise anzeigen.'));
    if (Date.now() - pluginFrame.lastNotify < 3000) return false; // kein Dauerfeuer
    pluginFrame.lastNotify = Date.now();
    toast(`${p.name}: ${String(args[0] ?? '').slice(0, 200)}`);
    return true;
  }
  // Webseite im Browser oeffnen: nie von selbst - der Nutzer sieht jedes Mal die ganze Adresse und bestaetigt
  if (method === 'open') {
    let u = null;
    try { u = new URL(String(args[0])); } catch { /* ungueltig */ }
    if (!u || u.protocol !== 'https:' || u.username || u.password || u.href.length > 300) throw new Error(t('Plugins dürfen nur https-Seiten öffnen.'));
    if (pluginFrame.asking || !$('#askdlg').hidden) throw new Error(t('Es ist schon eine Abfrage offen.'));
    if (Date.now() - (pluginFrame.lastOpen || 0) < 3000) return false; // kein Dauerfeuer
    pluginFrame.asking = true;
    try {
      const answer = askConfirm(t('„{plugin}“ möchte eine Webseite öffnen\n\n{url}\n\nSie öffnet sich in deinem Browser.', { plugin: p.name, url: u.href }), { ok: 'Öffnen' });
      $('#ask-cancel').focus(); // ein Enter, das fuer das Plugin gedacht war, oeffnet nichts
      if (!await answer) return false;
      await call('open_url', u.href);
      return true;
    } finally { pluginFrame.asking = false; pluginFrame.lastOpen = Date.now(); }
  }
  if (method === 'secret.request') {
    const spec = p.permissions.secrets.find((s) => s.name === args[0]);
    if (!spec) throw new Error(t('Dieses Plugin hat kein Recht auf „{name}“.', { name: String(args[0]).slice(0, 40) }));
    if (pluginFrame.asking || !$('#askdlg').hidden) throw new Error(t('Es ist schon eine Abfrage offen.'));
    pluginFrame.asking = true;
    try {
      const value = await askConfirm(t('„{plugin}“ braucht: {label}\n\nDer Wert wird verschlüsselt in Windows gespeichert. Das Plugin bekommt ihn nie zu sehen – der Launcher sendet ihn nur an: {domains}',
        { plugin: p.name, label: spec.label, domains: spec.domains.join(', ') }), { ok: 'Speichern', input: { value: '', maxLength: 4096, secret: true } });
      if (value === null || !value.trim()) return false;
      await call('plugin_secret_set', p.id, spec.name, value);
      return true;
    } finally { pluginFrame.asking = false; }
  }
  if (method === 'folder.pick') {
    const f = p.permissions.folder;
    if (!f) throw new Error(t('Dieses Plugin hat kein Recht auf Ordnerzugriff.'));
    if (pluginFrame.asking || !$('#askdlg').hidden) throw new Error(t('Es ist schon eine Abfrage offen.'));
    pluginFrame.asking = true;
    try {
      const net = p.permissions.network.length ? `\n\n⚠ ${t('Dieses Plugin darf auch ins Internet ({hosts}). Es könnte Dateien aus dem Ordner dorthin senden.', { hosts: p.permissions.network.join(', ') })}` : '';
      const ok = await askConfirm(t('„{plugin}“ möchte auf einen Ordner zugreifen\n\nDu wählst gleich selbst den Ordner. Das Plugin darf darin {what} – nur Dateien vom Typ: {types}. Alles außerhalb bleibt unerreichbar. Die Freigabe gilt, bis du den Launcher schließt.',
        { plugin: p.name, what: t(f.access === 'readwrite' ? 'lesen und schreiben (Überschriebenes landet im Papierkorb)' : 'nur lesen'), types: f.types.join(', ') }) + net,
      { ok: 'Ordner wählen' });
      if (!ok) return null;
      const r = await call('plugin_folder_pick', p.id);
      return r.cancelled ? null : r;
    } finally { pluginFrame.asking = false; }
  }
  if (method === 'files.pick') {
    const f = p.permissions.folder;
    if (!f) throw new Error(t('Dieses Plugin hat kein Recht auf Ordnerzugriff.'));
    if (pluginFrame.asking || !$('#askdlg').hidden) throw new Error(t('Es ist schon eine Abfrage offen.'));
    const outSub = typeof args[0] === 'string' && /^_[A-Za-z0-9_-]{1,30}$/.test(args[0]) && f.access === 'readwrite' ? args[0] : null;
    pluginFrame.asking = true;
    try {
      const net = p.permissions.network.length ? `\n\n⚠ ${t('Dieses Plugin darf auch ins Internet ({hosts}). Es könnte Dateien aus dem Ordner dorthin senden.', { hosts: p.permissions.network.join(', ') })}` : '';
      const out = outSub ? `\n\n${t('Ergebnisse speichert es im Unterordner „{sub}“ neben den Dateien.', { sub: outSub })}` : '';
      const ok = await askConfirm(t('„{plugin}“ möchte Dateien öffnen\n\nDu wählst gleich selbst eine oder mehrere Dateien (Typ: {types}). Das Plugin darf nur diese lesen. Die Freigabe gilt, bis du den Launcher schließt.',
        { plugin: p.name, types: f.types.join(', ') }) + out + net, { ok: 'Dateien wählen' });
      if (!ok) return null;
      const r = await call('plugin_files_pick', p.id, outSub);
      return r.cancelled ? null : r;
    } finally { pluginFrame.asking = false; }
  }
  return (await call('plugin_call', p.id, method, args)).result;
}

function pluginRights(perm) {
  const out = [];
  for (const h of perm.network) out.push(t('mit {host} kommunizieren', { host: h }));
  for (const s of perm.secrets) out.push(t('dich nach „{label}“ fragen – wird verschlüsselt gespeichert und nur an {domains} gesendet', { label: s.label, domains: s.domains.join(', ') }));
  if (perm.storage) out.push(t('eigene Einstellungen speichern (höchstens 1 MB)'));
  if (perm.notify) out.push(t('kurze Hinweise im Launcher anzeigen'));
  if (perm.native) out.push(`⚠ ${t('Programme auf deinem PC ausführen – mit vollen Rechten: {does}', { does: perm.native.does })}`);
  if (perm.folder) {
    out.push(t(perm.folder.access === 'readwrite'
      ? 'in einem Ordner, den du jeweils selbst auswählst, Dateien lesen und schreiben (nur {types}; Überschriebenes landet im Papierkorb)'
      : 'in einem Ordner, den du jeweils selbst auswählst, Dateien lesen (nur {types})', { types: perm.folder.types.join(', ') }));
    if (perm.network.length) out.push(`⚠ ${t('Achtung: Ordner- und Internetzugriff zusammen – Dateien könnten an {hosts} gesendet werden', { hosts: perm.network.join(', ') })}`);
  }
  return out.length ? out : [t('nichts außer sich selbst anzeigen')];
}

const PLUGIN_STATUS = {
  tampered: 'Wurde außerhalb des Launchers verändert und ist deshalb gesperrt. Bitte neu installieren.',
  invalid: 'Fehlerhaft: {problem}',
  devoff: 'Entwicklermodus ist aus – dieses Plugin wird nicht geladen.',
  blocked: 'Von Siccora Studio gesperrt: {problem}',
};

function pluginSettingsHtml(s, setting) {
  if (state.plugins?.unsupported) {
    return `<div><p class="help">${esc(t('Plugins sind hier ausgeschaltet: Der Schutz, der Plugins vom Launcher trennt, ließ sich in dieser Umgebung nicht einrichten.'))}</p></div>`;
  }
  const st = state.plugins || { enabled: false, items: [] };
  const rows = st.items.map((p) => `<div class="plugin-row${p.active ? '' : ' off'}">
      <div class="plugin-main">
        <div class="plugin-name">${esc(p.name)} <span class="plugin-ver">v${esc(p.version)}</span>
          ${p.source !== 'dev' && p.tier !== 'official' && p.review ? reviewTag(p.review).trim()
    : `<span class="plugin-tag${p.tier === 'official' ? ' official' : ''}">${esc(p.source === 'dev' ? 'DEV' : t(p.tier === 'official' ? 'Offiziell' : 'Community'))}</span>`}</div>
        <div class="help">${esc(t('von {author}', { author: p.author }))}${p.description ? ` · ${esc(p.description)}` : ''}</div>
        <div class="help">${esc(t('Darf:'))} ${pluginRights(p.permissions).map(esc).join(' · ')}</div>
        ${PLUGIN_STATUS[p.status] ? `<div class="bad-text">${esc(t(PLUGIN_STATUS[p.status], { problem: p.problem || '' }))}</div>` : ''}
      </div>
      <div class="plugin-actions">
        ${p.status === 'ok' ? `<button class="btn ghost small" data-plugin-toggle="${esc(p.id)}" data-on="${p.enabled ? '' : '1'}">${esc(t(p.enabled ? 'Ausschalten' : 'Einschalten'))}</button>` : ''}
        <button class="btn danger small" data-plugin-remove="${esc(p.id)}" data-name="${esc(p.name)}" data-dev="${p.source === 'dev' ? '1' : ''}">${esc(t('Entfernen'))}</button>
      </div></div>`).join('');
  return `<div>
    ${setting('Plugins verwenden (experimentell)', 'Funktionen anderer Entwickler. Plugins laufen abgeschottet und dürfen nur, was du erlaubst.',
      `<label class="switch"><input type="checkbox" data-setting="pluginsEnabled" ${s.pluginsEnabled ? 'checked' : ''}><span></span></label>`)}
    ${s.pluginsEnabled ? `${setting('Entwicklermodus', 'Ungepackte Plugins direkt aus einem Ordner laden – für Plugin-Entwickler.',
      `<label class="switch"><input type="checkbox" data-setting="pluginDevMode" ${s.pluginDevMode ? 'checked' : ''}><span></span></label>`)}
    <div class="tabs plugin-panes" role="tablist">
      <button class="tab${state.pluginPane === 'installed' ? ' active' : ''}" role="tab" data-plugin-pane="installed">${esc(t('Installiert'))} (${st.items.length})</button>
      <button class="tab${state.pluginPane === 'discover' ? ' active' : ''}" role="tab" data-plugin-pane="discover">${esc(t('Entdecken'))}${catalogUpdates() ? ` (${catalogUpdates()})` : ''}</button>
    </div>
    ${state.pluginPane === 'discover' ? catalogHtml() : `<div class="plugin-buttons">
      <button class="btn small" data-plugin-install="1">${esc(t('Plugin-Datei installieren …'))}</button>
      ${st.items.some((p) => p.active) ? `<button class="btn ghost small" data-plugin-all="1">${esc(t('Alle Plugins'))}</button>` : ''}
      ${s.pluginDevMode ? `<button class="btn ghost small" data-plugin-dev="1">${esc(t('Ordner laden …'))}</button>
        <button class="btn ghost small" data-plugin-pack="1">${esc(t('Plugin-Datei erstellen …'))}</button>` : ''}
    </div>
    ${rows || `<p class="help">${esc(t('Noch keine Plugins installiert. Im Reiter „Entdecken“ findest du geprüfte Plugins – oder du installierst eine .scplugin-Datei.'))}</p>`}`}` : ''}
    ${setting('Eigene Plugins schreiben', 'Schritt für Schritt: das erste Plugin, alle Möglichkeiten und Grenzen, testen und veröffentlichen.',
      `<button class="btn ghost small" data-guide="plugins">${esc(t('Anleitung'))}</button>`)}
  </div>`;
}

// --- Anleitungen (Designs, Plugins): HTML aus ui/guides, gebaut aus docs/ - dieselben Texte wie auf der Webseite ---
const SITE = 'https://launcher.siccora.com';
let guideName = null;
async function openGuide(name) {
  const r = await call('guide', name, LANG);
  if (r.error) return toast(r.error);
  const dlg = $('#guidedlg'), body = $('#guide-body');
  if (dlg.hidden) dlg.returnFocus = document.activeElement;
  guideName = name;
  body.innerHTML = r.html;  // aus dem Programmordner, vom Bauskript maskiert
  $('#guide-title').textContent = body.querySelector('h1').textContent;
  body.querySelector('h1').remove();
  body.lang = LANG === 'de' ? 'de' : 'en';
  $('#guide-toc').innerHTML = [...body.querySelectorAll('h2')].map((h) => `<a href="#${esc(h.id)}">${esc(h.textContent)}</a>`).join('');
  dlg.hidden = false;
  body.scrollTop = 0;
  body.focus({ preventScroll: true });
}
function closeGuide() {
  const dlg = $('#guidedlg');
  if (dlg.hidden) return;
  dlg.hidden = true;
  $('#guide-body').innerHTML = '';
  dlg.returnFocus?.focus?.();
}
$('#guide-close').onclick = closeGuide;
$('#guide-web').onclick = () => call('open_url', `${SITE}/guides/${guideName}/`);
$('#guidedlg').addEventListener('keydown', (e) => { if (e.key === 'Escape') closeGuide(); });
// Links nie im Launcher-Fenster selbst oeffnen: Sprungmarken scrollen, die andere Anleitung geht hier auf, alles andere im Browser
$('#guidedlg').addEventListener('click', (e) => {
  const a = e.target.closest('a');
  if (!a) return;
  e.preventDefault();
  const href = a.getAttribute('href');
  const other = href.match(/^https:\/\/launcher\.siccora\.com\/guides\/(designs|plugins)\/$/);
  if (href.startsWith('#')) $('#guide-body').querySelector(`[id="${CSS.escape(href.slice(1))}"]`)?.scrollIntoView({ block: 'start' });
  else if (other) openGuide(other[1]);
  else call('open_url', href);
});

async function installPlugin() {
  const r = await call('plugin_choose_package');
  if (r.cancelled) return;
  await confirmPluginInstall(r);
}

// Pruefstufe aus dem Katalog als kleines Abzeichen
function reviewTag(review) {
  if (review === 'siccora') return ` <span class="plugin-tag official" title="${esc(t('Hat alle automatischen Prüfungen bestanden und wurde zusätzlich von Siccora Studio angesehen.'))}">${esc(t('Von Siccora geprüft'))}</span>`;
  if (review === 'official') return ` <span class="plugin-tag official" title="${esc(t('Von Siccora Studio selbst entwickelt und signiert.'))}">${esc(t('Offiziell'))}</span>`;
  if (review === 'auto') return ` <span class="plugin-tag" title="${esc(t('Hat alle automatischen Prüfungen des Katalogs bestanden.'))}">${esc(t('Automatisch geprüft'))}</span>`;
  return '';
}

const catalogUpdates = () => (state.catalog?.items || []).filter((i) => i.state === 'update').length;

async function loadCatalog(force = false) {
  state.catalogBusy = true;
  try { state.catalog = await call('plugin_catalog', force); }
  catch (err) { state.catalog = { status: 'error', error: err.message, items: [] }; }
  state.catalogBusy = false;
  if (state.view === 'settings' && state.settingsTab === 'plugins') render();
}

const CATALOG_EMPTY = {
  unavailable: 'Der Plugin-Katalog ist noch nicht verfügbar. Bis dahin kannst du Plugin-Dateien (.scplugin) direkt installieren.',
  revoked: 'Der Plugin-Katalog ist aus Sicherheitsgründen abgeschaltet. Deine installierten Plugins bleiben erhalten.',
  missing: 'Im Katalog sind noch keine Plugins.',
  offline: 'Der Katalog konnte nicht geladen werden. Besteht eine Internetverbindung?',
};

function catalogHtml() {
  const c = state.catalog;
  if (!c) { if (!state.catalogBusy) loadCatalog(); return `<p class="loading">${esc(t('Lade …'))}</p>`; }
  const bar = `<div class="plugin-buttons catalog-bar">
      <input type="search" class="catalog-search" data-catalog-search placeholder="${esc(t('Plugins durchsuchen …'))}" value="${esc(state.catalogQuery || '')}">
      <button class="btn ghost small" data-catalog-refresh="1" ${state.catalogBusy ? 'disabled' : ''}>${esc(t(state.catalogBusy ? 'Lade …' : 'Aktualisieren'))}</button>
    </div>
    <p class="help catalog-note">${esc(t('Alle Plugins hier sind geprüft und dürfen nur, was du beim Installieren bestätigst. Plugins anderer Entwickler laufen abgeschottet.'))}${c.status === 'stale' ? ` ${esc(t('(Offline – zuletzt geladener Stand.)'))}` : ''}</p>`;
  if (c.status === 'error') return `${bar}<p class="bad-text">${esc(c.error)}</p>`;
  if (!c.items.length) return `${['unavailable', 'revoked'].includes(c.status) ? '' : bar}<p class="help">${esc(t(CATALOG_EMPTY[c.status] || CATALOG_EMPTY.missing))}</p>`;
  const rows = c.items.map((p) => {
    let action;
    if (p.state === 'blocked') action = `<span class="bad-text">${esc(t('Gesperrt'))}</span>`;
    else if (!p.compatible) action = `<span class="help">${esc(t('Braucht Launcher {v}', { v: p.minLauncher }))}</span>`;
    else if (p.state === 'installed') action = `<span class="help">${esc(t('Installiert'))}</span>`;
    else if (p.state === 'dev') action = `<span class="help">${esc(t('Als Entwicklungs-Plugin geladen'))}</span>`;
    else action = `<button class="btn small" data-catalog-install="${esc(p.id)}">${esc(p.state === 'update' ? t('Auf {v} aktualisieren', { v: p.version }) : t('Installieren'))}</button>`;
    const size = p.size < 1048576 ? `${Math.max(1, Math.round(p.size / 1024))} KB` : `${(p.size / 1048576).toFixed(1)} MB`;
    const hay = `${p.name} ${p.author} ${p.description}`.toLowerCase();
    const hit = (state.catalogQuery || '').toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w));
    return `<div class="plugin-row" data-search="${esc(hay)}"${hit ? '' : ' hidden'}>
      <div class="plugin-main">
        <div class="plugin-name">${esc(p.name)} <span class="plugin-ver">v${esc(p.version)}</span>${reviewTag(p.review)}</div>
        <div class="help">${esc(t('von {author}', { author: p.author }))} · ${size}${p.description ? ` · ${esc(p.description)}` : ''}</div>
        <div class="help">${esc(t('Darf:'))} ${pluginRights(p.permissions).map(esc).join(' · ')}</div>
        ${p.state === 'update' ? `<div class="help">${esc(t('Installiert ist {v}.', { v: p.installedVersion }))}</div>` : ''}
      </div>
      <div class="plugin-actions">${action}</div></div>`;
  }).join('');
  return `${bar}<div class="catalog-list">${rows}</div><p class="help catalog-none" hidden>${esc(t('Nichts gefunden.'))}</p>`;
}

function filterCatalog(q) {
  state[state.settingsTab === 'look' ? 'designQuery' : 'catalogQuery'] = q;
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  let shown = 0;
  document.querySelectorAll('.catalog-list [data-search]').forEach((row) => {
    const hit = words.every((w) => row.dataset.search.includes(w));
    row.hidden = !hit;
    shown += hit;
  });
  const none = document.querySelector('.catalog-none');
  if (none) none.hidden = shown > 0;
}

async function installFromCatalog(b) {
  b.disabled = true;
  b.textContent = t(state.view === 'home' ? 'Lade …' : 'Wird geladen und geprüft …');
  try {
    const r = await call('plugin_catalog_prepare', b.dataset.catalogInstall);
    if (await confirmPluginInstall(r)) await loadCatalog();
  } catch (err) {
    if (err.message) await askConfirm(`${t('Plugin nicht installiert.')}\n\n${err.message}`, { cancel: '' });
  } finally {
    if (b.isConnected || state.view === 'home') render();
  }
}

async function confirmPluginInstall(r) {
  const m = r.manifest;
  const head = r.update ? t('„{name}“ von {old} auf {new} aktualisieren?', { name: m.name, old: r.oldVersion, new: m.version })
    : t('Plugin „{name}“ installieren?', { name: m.name });
  const scan = r.scan === 'clean' ? t('Windows Defender hat nichts gefunden.')
    : t(r.tier === 'official' ? 'Windows Defender war nicht verfügbar.' : 'Windows Defender war nicht verfügbar. Die Abschottung schützt trotzdem.');
  const newer = r.update && r.oldVersion !== m.version;
  const news = newer && r.changes?.length ? r.changes : null;
  // Beim Update zaehlt, was sich aendert - die allgemeine Beschreibung kennt man schon
  const about = news ? '' : newer ? `\n${t('Für diese Version gibt es keine Beschreibung.')}` : m.description ? `\n${m.description}` : '';
  const more = r.newRights?.length ? `\n\n${t('Achtung: Diese Version möchte mehr Rechte als die bisherige.')}` : '';
  const warn = m.warnings?.length ? `\n\n${t('Die Prüfung hat Auffälligkeiten gefunden:')}\n${m.warnings.map((w) => `• ${w}`).join('\n')}` : '';
  const ok = await askConfirm(`${head}\n\n${t('Von {author} · Version {version}', { author: m.author, version: m.version })}${about}`
    + `\n\n${t(r.tier === 'official' ? 'Offizielles Plugin – von Siccora Studio signiert und unverändert. Es darf:'
      : r.review === 'siccora' ? 'Aus dem Plugin-Katalog – automatisch und von Siccora Studio geprüft. Es läuft abgeschottet und darf nur:'
        : r.review === 'auto' ? 'Aus dem Plugin-Katalog – automatisch geprüft. Es läuft abgeschottet und darf nur:'
          : 'Community-Plugin – nicht vom Siccora Launcher geprüft. Es läuft abgeschottet und darf nur:')}\n${pluginRights(m.permissions).map((x) => `• ${x}`).join('\n')}${more}${warn}\n\n${scan}`,
  { ok: r.update ? 'Jetzt aktualisieren' : 'Installieren', news });
  if (!ok) return false;
  await call('plugin_install', r.token);
  await loadPlugins();
  toast(t('Plugin installiert.'));
  if (state.view === 'settings') show('settings');
  return true;
}

// Entwicklermodus: Plugin-Ordner pruefen und als .scplugin-Datei speichern
async function packPlugin() {
  let r;
  try { r = await call('plugin_pack_prepare'); }
  catch (err) { if (err.message) await askConfirm(`${t('Plugin-Datei nicht erstellt.')}\n\n${err.message}`, { cancel: '' }); return; }
  if (r.cancelled) return;
  const m = r.manifest;
  const skipped = r.skippedCount ? `\n\n${t('Weggelassen, weil nur fürs Entwickeln gedacht:')} ${r.skipped.join(', ')}${r.skippedCount > r.skipped.length ? ' …' : ''}` : '';
  const check = r.warnings.length
    ? `${t('Die Prüfung hat Auffälligkeiten gefunden:')}\n${r.warnings.map((w) => `• ${w}`).join('\n')}\n${t('Wer das Plugin installiert, sieht diese Hinweise ebenfalls.')}`
    : t('Prüfung bestanden: keine Auffälligkeiten gefunden.');
  const notes = r.changes === 'ok' ? '' : `\n\n${t(r.changes === 'invalid' ? 'Die Datei changes.json enthält Fehler. Nutzer sehen nur die fehlerfreien Hinweise.'
    : 'In changes.json steht nichts zu Version {v}. Bei einem Update sehen Nutzer dann nicht, was neu ist.', { v: m.version })}`;
  if (!(await askConfirm(`${t('Plugin-Datei für „{name}“ erstellen?', { name: m.name })}\n\n${t('Version {version} · Rechte:', { version: m.version })}\n${pluginRights(m.permissions).map((x) => `• ${x}`).join('\n')}`
    + `\n\n${check}${notes}${skipped}\n\n${t('Gespeichert wird: {path}', { path: r.target })}`,
  { ok: r.warnings.length ? 'Trotzdem erstellen' : 'Erstellen' }))) return;
  let w;
  try { w = await call('plugin_pack_write', r.token); }
  catch (err) { await askConfirm(`${t('Plugin-Datei nicht erstellt.')}\n\n${err.message}`, { cancel: '' }); return; }
  if (await askConfirm(`${t('Plugin-Datei erstellt.')}\n\n${w.path}\n${w.size < 1048576 ? `${Math.max(1, Math.round(w.size / 1024))} KB` : `${(w.size / 1048576).toFixed(1)} MB`}`, { ok: 'Ordner öffnen', cancel: 'Schließen' })) {
    await call('open_folder', w.path.replace(/[\\/][^\\/]*$/, ''));
  }
}

// --- Design-Katalog (Aussehen -> Entdecken) ----------------------------------
const designUpdates = () => (state.designs?.items || []).filter((i) => i.state === 'update').length;

async function loadDesigns(force = false) {
  state.designsBusy = true;
  try { state.designs = await call('design_catalog', force); }
  catch (err) { state.designs = { status: 'error', error: err.message, items: [] }; }
  state.designsBusy = false;
  if (state.view === 'settings' && state.settingsTab === 'look') render();
}

const DESIGNS_EMPTY = {
  unavailable: 'Der Design-Katalog ist noch nicht verfügbar. Bis dahin kannst du Design-Dateien (.scdesign) direkt installieren.',
  revoked: 'Der Design-Katalog ist aus Sicherheitsgründen abgeschaltet. Deine installierten Designs bleiben erhalten.',
  missing: 'Im Katalog sind noch keine Designs.',
  offline: CATALOG_EMPTY.offline,
};

function designCatalogHtml(active) {
  const c = state.designs;
  if (!c) { if (!state.designsBusy) loadDesigns(); return `<p class="loading">${esc(t('Lade …'))}</p>`; }
  const bar = `<div class="plugin-buttons catalog-bar">
      <input type="search" class="catalog-search" data-catalog-search placeholder="${esc(t('Designs durchsuchen …'))}" aria-label="${esc(t('Designs durchsuchen …'))}" value="${esc(state.designQuery || '')}">
      <button class="btn ghost small" data-designs-refresh="1" ${state.designsBusy ? 'disabled' : ''}>${esc(t(state.designsBusy ? 'Lade …' : 'Aktualisieren'))}</button>
    </div>
    <p class="help catalog-note">${esc(t('Alle Designs hier sind geprüft. Ein Design ändert nur das Aussehen und kann nichts aus dem Internet laden.'))}${c.status === 'stale' ? ` ${esc(t('(Offline – zuletzt geladener Stand.)'))}` : ''}</p>`;
  if (c.status === 'error') return `${bar}<p class="bad-text">${esc(c.error)}</p>`;
  if (!c.items.length) return `${['unavailable', 'revoked'].includes(c.status) ? '' : bar}<p class="help">${esc(t(DESIGNS_EMPTY[c.status] || DESIGNS_EMPTY.missing))}</p>`;
  const words = (state.designQuery || '').toLowerCase().split(/\s+/).filter(Boolean);
  let shown = 0;
  const cards = c.items.map((d) => {
    let action;
    if (d.state === 'blocked') action = `<span class="bad-text">${esc(t('Gesperrt'))}</span>`;
    else if (d.state === 'installed') action = d.id === active ? `<span class="help">${esc(t('Aktiv'))}</span>`
      : `<button class="btn ghost small" data-theme-pick="${esc(d.id)}">${esc(t('Verwenden'))}</button>`;
    else if (!d.compatible) action = `<span class="help">${esc(t('Braucht Launcher {v}', { v: d.minLauncher }))}</span>`;
    else action = `<button class="btn small" data-design-install="${esc(d.id)}">${esc(d.state === 'update' ? t('Auf {v} aktualisieren', { v: d.version }) : t('Installieren'))}</button>`;
    const hay = `${d.name} ${d.author} ${d.description}`.toLowerCase();
    const hit = words.every((w) => hay.includes(w));
    shown += hit;
    return `<div class="design-card" data-search="${esc(hay)}"${hit ? '' : ' hidden'}>
      <button class="design-shot" data-design-zoom="${esc(d.id)}" aria-label="${esc(t('Vorschau von „{name}“ vergrößern', { name: d.name }))}">${designShot(d.id)}</button>
      <div class="design-info">
        <div class="plugin-name">${esc(d.name)} <span class="plugin-ver">v${esc(d.version)}</span>${reviewTag(d.review)}</div>
        <div class="help">${esc(t('von {author}', { author: d.author }))} · ${Math.max(1, Math.round(d.size / 1024))} KB</div>
        ${d.description ? `<div class="help">${esc(d.description)}</div>` : ''}
        <div class="design-action">${action}</div>
      </div></div>`;
  }).join('');
  return `${bar}<div class="design-grid catalog-list">${cards}</div><p class="help catalog-none" ${shown ? 'hidden' : ''}>${esc(t('Nichts gefunden.'))}</p>`;
}

// Vorschaubilder: erst laden, wenn die Karte zu sehen ist. Das Backend prueft die Datei und liefert data:-Bilder.
const designShot = (id) => {
  const s = state.designShots[id];
  return s?.image ? `<img src="${s.image}" alt="">` : `<span class="help">${esc(t(s?.failed ? 'Vorschau nicht verfügbar' : 'Lade …'))}</span>`;
};
// Kachel eines installierten Designs: mitgelieferte haben ein fertiges Bild, die aus dem Katalog bekommen das von dort.
// Eigene Designs (und alles ohne Bild) behalten die gezeichnete Mini-Ansicht, die darunter liegt.
const themeShot = (x) => {
  const src = x.shot ? `previews/${encodeURIComponent(x.id)}.webp` : x.catalog ? state.designShots[x.id]?.image : '';
  return src ? `<img src="${src}" alt="">` : '';
};
let shotObserver;
function loadDesignShots() {
  shotObserver?.disconnect();
  shotObserver = new IntersectionObserver((seen) => {
    for (const x of seen) {
      const id = x.target.dataset.designZoom || x.target.dataset.themeShot;
      if (!x.isIntersecting || state.designShots[id]) continue;
      state.designShots[id] = {};
      call('design_preview', id).then((r) => ({ image: r.image }), () => ({ failed: true })).then((r) => {
        state.designShots[id] = r;
        const el = document.querySelector(`[data-design-zoom="${CSS.escape(id)}"]`);
        if (el) el.innerHTML = designShot(id);
        const mini = document.querySelector(`[data-theme-shot="${CSS.escape(id)}"]`);
        if (mini && r.image) mini.insertAdjacentHTML('afterbegin', `<img src="${r.image}" alt="">`);
      });
    }
  }, { rootMargin: '200px' });
  document.querySelectorAll('[data-design-zoom], [data-theme-shot]').forEach((el) => shotObserver.observe(el));
}

function zoomDesign(id) {
  const d = state.designs.items.find((x) => x.id === id), shot = state.designShots[id];
  if (!d || !shot?.image) return;
  const dlg = $('#shotdlg');
  dlg.returnFocus = id;
  $('#shot-title').textContent = d.name;
  $('#shot-img').src = shot.image;
  dlg.hidden = false;
  $('#shot-close').focus();
}
function closeShot() {
  const dlg = $('#shotdlg');
  if (dlg.hidden) return;
  dlg.hidden = true;
  $('#shot-img').removeAttribute('src');
  document.querySelector(`[data-design-zoom="${CSS.escape(dlg.returnFocus)}"]`)?.focus();
}
$('#shot-close').onclick = closeShot;
$('#shotdlg').addEventListener('click', (e) => { if (e.target.id === 'shotdlg') closeShot(); });
$('#shotdlg').addEventListener('keydown', (e) => { if (e.key === 'Escape') closeShot(); });

async function installDesign(b) {
  const id = b.dataset.designInstall, update = state.designs.items.find((x) => x.id === id)?.state === 'update';
  b.disabled = true;
  b.textContent = t(state.view === 'home' ? 'Lade …' : 'Wird geladen und geprüft …');
  try {
    let res = await call('design_install', id);
    if (res.exists) {
      if (!(await askConfirm(t('Du hast ein eigenes Design mit der Kennung „{id}“.\n\nDurch das Design aus dem Katalog ersetzen? Deine Datei geht dabei verloren.', { id }), { ok: 'Ersetzen', danger: true }))) return;
      res = await call('design_install', id, true);
    }
    state.themes = res.themes;
    delete userCss[id];
    // gleich verwenden, wie bei einer Datei - ein Update schaltet aber nicht auf ein anderes Design um
    if (!update || id === document.documentElement.dataset.theme) await saveSetting({ theme: id });
    toast(t('Design installiert.'));
    await loadDesigns();
  } catch (err) {
    if (err.message) await askConfirm(`${t('Design nicht installiert.')}\n\n${err.message}`, { cancel: '' });
  } finally {
    if (b.isConnected || state.view === 'home') render();
  }
}

// --- Eigene Designs installieren / entfernen --------------------------------
async function themeAction(b) {
  if (b.dataset.themeFolder !== undefined) { await call('open_themes_folder'); return; }
  if (b.dataset.themeRemove) {
    const id = b.dataset.themeRemove;
    if (!(await askConfirm(t('Design „{name}“ entfernen?\n\nDie Datei wird aus deinem Designs-Ordner gelöscht. Danach ist wieder das Standard-Design aktiv.',
      { name: themeName(themeInfo(id)) }), { ok: 'Entfernen', danger: true }))) return;
    const res = await call('remove_theme', id);
    state.themes = res.themes;
    state.designs = null;
    delete userCss[id];
    state.settings = null;
    applyTheme(res.theme, false);
    toast(t('Design entfernt.'));
    show('settings');
    return;
  }
  let res = await call('install_theme');
  if (res.cancelled) return;
  if (res.exists) {
    if (!(await askConfirm(t('Das Design „{name}“ ist schon installiert.\n\nDurch die neue Datei ersetzen?', { name: res.name }), { ok: 'Ersetzen' }))) return;
    res = await call('install_theme', true);
  }
  state.themes = res.themes;
  state.designs = null;
  delete userCss[res.id];
  await saveSetting({ theme: res.id });  // gleich verwenden - ohne Neustart
  toast(t('Design installiert.'));
}

// --- Einstellungen speichern ---------------------------------------------
async function saveSetting(changes) {
  const s = await call('save_settings', changes);
  state.settings = null; // beim Neuzeichnen frisch holen (save_settings liefert nicht alle Felder)
  if ('language' in changes) {
    LANG = s.language;
    applyStatic();
    rebuildEngineFilter();
    await refreshAccount();
  }
  if ('showGames' in changes) applyGamesVisibility(s.showGames);
  if ('theme' in changes || 'menuStyle' in changes) applyTheme(s.theme, s);
  if ('useEpicVault' in changes) state.fab = null; // Fab-Liste mit/ohne Epic-Cache neu laden
  if ('pluginsEnabled' in changes || 'pluginDevMode' in changes) await loadPlugins();
  toast(t('Gespeichert.'));
  if (state.view === 'settings') show('settings');
}

$('#content').addEventListener('change', (e) => { if (e.target.closest('[data-clean]')) updateCleanBar(); });
// „Erweitert“ bleibt nach dem Speichern (Neuzeichnen) so offen, wie man es gelassen hat
$('#content').addEventListener('toggle', (e) => { if (e.target.matches?.('.settings-advanced')) state.settingsAdv = e.target.open; }, true);
$('#content').addEventListener('change', async (e) => {
  const el = e.target.closest('[data-setting]');
  if (!el) return;
  const value = el.type === 'checkbox' ? el.checked : el.value;
  if (el.dataset.setting === 'pluginDevMode' && value && !(await askConfirm(t('Entwicklermodus für Plugins einschalten?\n\nDamit lassen sich ungepackte Plugins direkt aus einem Ordner laden. Das ist nur für Plugin-Entwickler gedacht. Solche Plugins laufen genauso abgeschottet, sind aber als „DEV“ markiert und von niemandem geprüft. Lade nur Ordner, deren Inhalt du kennst.'),
    { ok: 'Einschalten' }))) { el.checked = false; return; }
  const key = el.dataset.setting;
  try { await saveSetting({ [key]: ['maxWorkers', 'speedLimit'].includes(key) ? Number(value) : (['gameRunner', 'toolRunner'].includes(key) && !value ? null : value) }); }
  catch (err) { toast(err.message); show('settings'); }
});

// --- Ereignisse ----------------------------------------------------------
document.querySelectorAll('.nav').forEach((b) => (b.onclick = () => show(b.dataset.view)));
$('#acc-open').onclick = () => show('account');
$('#app-version').onclick = () => show('home'); // dort steht ein Launcher-Update ganz oben
$('#refresh').onclick = () => show(state.view, true);
let searchTimer;
$('#search').oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(render, 150); };
$('#filter-engine').onchange = render;
$('#filter-type').onchange = () => { $('#filter-cat').value = ''; rebuildFabFilters(); render(); };
$('#filter-cat').onchange = render;
$('#filter-sort').onchange = render;
$('#filter-state').onchange = render;

async function onContentClick(e) {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.more) { toggleMore(b); return; }
  if (b.classList.contains('more-item')) closeMoreMenus();
  try {
    if (b.dataset.themeInstall !== undefined || b.dataset.themeRemove || b.dataset.themeFolder !== undefined) {
      await themeAction(b);
      return;
    }
    if (b.dataset.folder) await call('open_folder', b.dataset.folder);
    else if (b.dataset.url?.startsWith('https://www.fab.com/')) openInStore('fab', b.dataset.url);
    else if (b.dataset.guide) await openGuide(b.dataset.guide);
    else if (b.dataset.url) await call('open_url', b.dataset.url);
    else if (b.dataset.storeTab) {
      if (b.dataset.storeTab === state.storeTab) return;
      state.storeTab = b.dataset.storeTab;
      const home = (await call('store_home', state.storeTab)).url;
      state.storeOpened[state.storeTab] = true;
      document.querySelectorAll('[data-store-tab]').forEach((x) => x.classList.toggle('active', x.dataset.storeTab === state.storeTab));
      await call('store_show', home, storeRect());
    }
    else if (b.dataset.storeGo) await call('store_go', b.dataset.storeGo, state.view);
    else if (b.dataset.storeWindow) await call('open_store', state.storeTab);
    else if (b.dataset.linuxEpic) {
      // beim ersten Mal fragen, wohin Engines sollen
      if (!b.dataset.targetSet) {
        toast(t('Wähle zuerst den Ordner, in den Engines installiert werden sollen.'));
        if (!(await chooseLinuxEngineDir())) return;
      }
      const page = await call('linux_engine_page');  // mit der Anmeldung des Launchers
      openInStore('epic', page.url);
      toast(t('Wähle die Version und klicke auf Download – der Launcher übernimmt den Rest.'));
    }
    else if (b.dataset.linuxDir) { if (await chooseLinuxEngineDir()) renderLinuxEngines(); }
    else if (b.dataset.linuxMove) {
      toast(t('Wähle den Ordner, in den die Engine verschoben werden soll.'));
      const r = await call('linux_engine_move', b.dataset.linuxMove);
      if (r.cancelled) return;
      await pollDownloads.once();
      show('downloads');
    }
    else if (b.dataset.linuxUninstall) {
      if (!(await askConfirm(t('{title} deinstallieren?\n\nDer Engine-Ordner wird von der Festplatte gelöscht:\n{path}\n\nDas lässt sich nicht rückgängig machen.', { title: b.dataset.title, path: b.dataset.linuxUninstall }), { ok: 'Deinstallieren', danger: true }))) return;
      await call('linux_engine_uninstall', b.dataset.linuxUninstall);
      await pollDownloads.once();
      show('downloads');
    }
    else if (b.dataset.goto) show(b.dataset.goto);
    else if (b.dataset.linuxAdd) { await call('linux_engine_add'); renderLinuxEngines(); }
    else if (b.dataset.linuxImport) { const r = await call('linux_engine_import'); if (!r.cancelled) renderLinuxEngines(); }
    else if (b.dataset.linuxImportCancel) { await call('linux_engine_import_cancel'); renderLinuxEngines(); }
    else if (b.dataset.protonGeInstall) {
      await call('proton_ge_install');
      renderProtonGe(true);
    }
    else if (b.dataset.protonGeCancel) { await call('proton_ge_cancel'); renderProtonGe(); }
    else if (b.dataset.linuxStart) { toast(t('Unreal Editor wird gestartet …')); await call('linux_engine_start', b.dataset.linuxStart); }
    else if (b.dataset.linuxDesktop) { await call('linux_engine_desktop', b.dataset.linuxDesktop, !!b.dataset.on); renderLinuxEngines(); }
    else if (b.dataset.linuxForget) {
      if (!(await askConfirm(t('Engine aus der Liste nehmen? Die Dateien bleiben auf der Festplatte.'), { ok: 'Aus der Liste nehmen' }))) return;
      await call('linux_engine_forget', b.dataset.linuxForget); renderLinuxEngines();
    }
    else if (b.dataset.start) {
      toast(t('{title} wird gestartet …', { title: b.dataset.title || '' }));
      await openPartner(await call('launch_app', b.dataset.start));
      if (state.view === 'home') setTimeout(render, 800);
    }
    else if (b.dataset.checkUpdates) {
      state.checking = true;
      render();
      try { await Promise.all([checkSelfUpdate(true), checkCatalogs(true)]); state.library = await call('check_updates', true); } finally { state.checking = false; render(); }
    }
    else if (b.dataset.selfUpdate) openSelfUpdate();
    else if (b.dataset.goAsset) await goToAsset(b.dataset.goAsset);
    else if (b.dataset.goLocal) { state.fabTab = 'local'; await show('fab'); }
    else if (b.dataset.install) await startInstall(b.dataset.install);
    else if (b.dataset.update) await openPreview(b.dataset.update);
    else if (b.dataset.partner) await installViaPartner(b.dataset.partner, b.dataset.store);
    else if (b.dataset.partnerRemove) await uninstallViaPartner(b.dataset.partnerRemove, b.dataset.title, b.dataset.store);
    else if (b.dataset.epicUpdate) await updateInEpic(b.dataset.epicUpdate, b.dataset.title, b.dataset.shared);
    else if (b.dataset.fabPlugin) await installFabPlugin(b.dataset.fabPlugin);
    else if (b.dataset.fab) await openFab(b.dataset.fab);
    else if (b.dataset.options) await openOptions(b.dataset.options);
    else if (b.dataset.move) await openMove(b.dataset.move);
    else if (b.dataset.repair) { await call('repair', b.dataset.repair); toast(t('Prüfung in der Warteschlange.')); await pollDownloads.once(); }
    else if (b.dataset.uninstall) {
      if (!(await askConfirm(t('„{title}“ wirklich entfernen?\n\nAlle Dateien im Installationsordner werden gelöscht.', { title: b.dataset.title }), { ok: 'Entfernen', danger: true }))) return;
      await call('uninstall', b.dataset.uninstall);
      await pollDownloads.once();
    }
    else if (b.dataset.pause) { await call('pause_download', Number(b.dataset.pause)); await pollDownloads.once(); }
    else if (b.dataset.resume) { await call('resume_download', Number(b.dataset.resume)); await pollDownloads.once(); }
    else if (b.dataset.cancel && ['linuxengine', 'linuxmove'].includes(b.dataset.action)) {
      const msg = b.dataset.action === 'linuxmove'
        ? 'Verschieben abbrechen? Die Engine bleibt am alten Ort, die angefangene Kopie wird gelöscht.'
        : 'Engine-Download abbrechen? Der bisher geladene bzw. entpackte Teil wird gelöscht.';
      if (!(await askConfirm(t(msg), { ok: 'Ja, abbrechen', cancel: 'Weitermachen', danger: true }))) return;
      await call('cancel_download', Number(b.dataset.cancel));
      await pollDownloads.once();
    }
    else if (b.dataset.cancel) {
      const what = {
        install: 'Die halb fertige Installation wird gelöscht.',
        fab: 'Die Zwischendateien werden gelöscht.',
        update: 'Die Installation ist danach evtl. unvollständig – später „Update“ oder „Prüfen“ ausführen.',
        modify: 'Die Installation ist danach evtl. unvollständig – später „Update“ oder „Prüfen“ ausführen.',
        repair: 'Die Installation ist danach evtl. unvollständig – später erneut „Prüfen“.',
      }[b.dataset.action];
      if (!(await askConfirm(t('Wirklich abbrechen?\n\n{what}\n\nZum späteren Weitermachen stattdessen „Pause“ nutzen.', { what: what ? t(what) : '' }), { ok: 'Ja, abbrechen', cancel: 'Weitermachen', danger: true }))) return;
      await call('cancel_download', Number(b.dataset.cancel));
      await pollDownloads.once();
    }
    else if (b.dataset.repairToggle) {
      const id = Number(b.dataset.repairToggle);
      if (state.openRepair.has(id)) state.openRepair.delete(id);
      else {
        state.openRepair.add(id);
        render();
        try { state.repair[id] = await call('download_repair_files', id); } catch (err) { state.openRepair.delete(id); toast(err.message); }
      }
      render();
    }
    else if (b.dataset.logToggle) {
      const id = Number(b.dataset.logToggle);
      if (state.openLogs.has(id)) state.openLogs.delete(id); else state.openLogs.add(id);
      render();
    }
    else if (b.dataset.clear) { await call('clear_downloads'); await pollDownloads.once(); }
    else if (b.dataset.leftover) {
      const l = jobs.find((j) => j.id === Number(b.dataset.leftover))?.leftover;
      if (l && await askConfirm(t('Reste in den Papierkorb legen?\n\n{n} Dateien ({size}) in {path}', { n: n0(l.files), size: mb(l.mb), path: l.path }),
        { ok: 'Reste löschen', danger: true })) {
        await call('remove_leftover', Number(b.dataset.leftover));
        await pollDownloads.once();
      }
    }
    else if (b.dataset.chooseDir) { await call('choose_install_dir'); render(); }
    else if (b.dataset.viewGo) show(b.dataset.viewGo);
    else if (b.dataset.addKind) await openAdd(b.dataset.addKind);
    else if (b.dataset.adoptKind) await openAdopt(b.dataset.adoptKind);
    else if (b.dataset.cleanGo) await runCleanup();
    else if (b.dataset.openProject) { await call('open_project', b.dataset.openProject); toast(t('Unreal Editor wird gestartet …')); }
    else if (b.dataset.projectAssets) {
      state.fabProject = state.projects.items.find((p) => p.uproject === b.dataset.projectAssets) || null;
      show('fab');
    }
    else if (b.dataset.deleteProject) await openDelete(b.dataset.deleteProject);
    else if (b.dataset.dlcs) openDlcs(b.dataset.dlcs);
    else if (b.dataset.askAi) openAskAi(state.crashShown?.[Number(b.dataset.askAi)]);
    else if (b.dataset.toolStart) {  // frisch starten, kein altes Ergebnis zeigen
      if (b.dataset.toolStart === 'cleanup' && !state.cleanScan) state.cleanup = null;
      if (b.dataset.toolStart === 'crashes') state.crashes = null;
      show(b.dataset.toolStart);
    }
    else if (b.dataset.fabTab) { state.fabTab = b.dataset.fabTab; await render(); $('main').scrollTop = 0; }
    else if (b.dataset.settingsTab) { state.settingsTab = b.dataset.settingsTab; await render(); $('main').scrollTop = 0; }
    else if (b.dataset.themePick) {
      if (b.dataset.themePick !== themeInfo(document.documentElement.dataset.theme).id) await saveSetting({ theme: b.dataset.themePick });
    }
    else if (b.dataset.delLocal) await deleteLocal(b.dataset.delLocal);
    else if (b.dataset.renameProject) {
      const p = state.projects.items.find((x) => x.uproject === b.dataset.renameProject);
      const name = await askConfirm(t('Anzeigename für „{name}“\n\nDer Name gilt nur im Launcher. Projektordner und Projektdatei bleiben unverändert. Leer lassen für den Originalnamen.', { name: p.name }),
        { ok: 'Speichern', input: { value: p.displayName } });
      if (name === null) return;
      state.projects = await call('rename_project', p.uproject, name);
      render();
    }
    else if (b.dataset.fabType !== undefined || b.dataset.fabCat !== undefined) {
      $('#filter-type').value = b.dataset.fabType ?? b.dataset.fabCatType ?? '';
      rebuildFabFilters();
      $('#filter-cat').value = b.dataset.fabCat || '';
      render();
      $('main').scrollTop = 0;
    }
    else if (b.dataset.fabProjectClear) { state.fabProject = null; render(); }
    else if (b.dataset.hideProject) {
      if (!(await askConfirm(t('„{name}“ aus der Liste ausblenden?\n\nDas Projekt selbst bleibt unverändert auf der Festplatte. Über „Projekt hinzufügen …“ holst du es zurück.', { name: b.dataset.name }), { ok: 'Ausblenden' }))) return;
      state.projects = await call('hide_project', b.dataset.hideProject);
      render();
    }
    else if (b.dataset.addProject || b.dataset.addProjectFolder) {
      const res = await call(b.dataset.addProject ? 'add_project' : 'add_project_folder');
      if (!res.cancelled) { state.projects = res; render(); }
    }
    else if (b.dataset.pickSetting) {
      const p = await call('choose_folder');
      if (!p.cancelled) await saveSetting({ [b.dataset.pickSetting]: p.path });
    }
    else if (b.dataset.resetSetting) await saveSetting({ [b.dataset.resetSetting]: null });
    else if (b.dataset.openLog) await call('open_folder', b.dataset.openLog);
    else if (b.dataset.pluginInstall) await installPlugin();
    else if (b.dataset.pluginOpen) await show(`plugin:${b.dataset.pluginOpen}`);
    else if (b.dataset.pluginPin) await pinPlugin(b.dataset.pluginPin);
    else if (b.dataset.pluginManage) { state.settingsTab = 'plugins'; state.pluginPane = b.dataset.pluginManage; await show('settings'); }
    else if (b.dataset.pluginAll) await show('plugins');
    else if (b.dataset.designPane) { state.designPane = b.dataset.designPane; await render(); }
    else if (b.dataset.designsRefresh) { const p = loadDesigns(true); state.designShots = Object.fromEntries(Object.entries(state.designShots).filter(([, x]) => x.image)); render(); await p; }
    else if (b.dataset.designInstall) await installDesign(b);
    else if (b.dataset.designZoom) zoomDesign(b.dataset.designZoom);
    else if (b.dataset.pluginPane) { state.pluginPane = b.dataset.pluginPane; await render(); }
    else if (b.dataset.catalogRefresh) { const p = loadCatalog(true); render(); await p; }
    else if (b.dataset.catalogInstall) await installFromCatalog(b);
    else if (b.dataset.pluginPack) await packPlugin();
    else if (b.dataset.pluginDev) {
      const r = await call('plugin_dev_add');
      if (r.cancelled) return;
      await loadPlugins();
      toast(t('Plugin geladen.'));
      show('settings');
    }
    else if (b.dataset.pluginToggle) {
      await call('plugin_enable', b.dataset.pluginToggle, !!b.dataset.on);
      await loadPlugins();
      show('settings');
    }
    else if (b.dataset.pluginRemove) {
      const note = b.dataset.dev ? t('Der Entwicklungsordner selbst bleibt unverändert.') : t('Seine gespeicherten Einstellungen und Tokens werden gelöscht.');
      if (!(await askConfirm(t('Plugin „{name}“ entfernen?\n\n{note}', { name: b.dataset.name, note }), { ok: 'Entfernen', danger: true }))) return;
      await call('plugin_remove', b.dataset.pluginRemove);
      await loadPlugins();
      show('settings');
    }
  } catch (err) { toast(err.message); }
}
$('#content').addEventListener('click', onContentClick);
$('#page-bar').addEventListener('click', onContentClick);

document.addEventListener('input', (e) => {
  if (e.target.matches?.('[data-catalog-search]')) filterCatalog(e.target.value);
});

// Beim Start (und dann stuendlich) nachsehen, ob es neue Versionen gibt
// Beim Start immer frisch bei Epic nachsehen, danach stuendlich
async function autoCheckUpdates(atStart = false) {
  state.checking = true;
  if (state.view === 'home') render();
  try {
    // Beim Start immer frisch bei GitHub nachsehen, danach hoechstens alle 6 Stunden
    await checkSelfUpdate(atStart === true);
    if (state.self?.available && state.view === 'home') render();  // nicht auf die langsamere Epic-Abfrage warten
    if (state.self?.available && atStart === true && state.view !== 'home') toast(t('Update auf {v} verfügbar', { v: state.self.latest }));
    await checkCatalogs(atStart === true);
    const fresh = [...pluginUpdateList(), ...updatable(state.designs)];
    if (fresh.length && atStart === true && state.view !== 'home') toast(t('Update verfügbar: {list}', { list: fresh.map((x) => x.name).join(', ') }));
    const data = await call('check_updates', atStart === true);
    if (data) {
      state.library = data;
      if (data.newItems?.length) toast(t('Neu verfügbar: {list}', { list: data.newItems.join(', ') }));
      const upd = data.items.filter((i) => i.updateAvailable && i.installed);
      if (upd.length && state.view !== 'home') toast(t('Update verfügbar: {list}', { list: upd.map((i) => i.title).join(', ') }));
    }
  } catch { /* still - beim naechsten Mal */ }
  state.checking = false;
  if (['games', 'unreal', 'home'].includes(state.view)) render();
  setTimeout(autoCheckUpdates, 3600 * 1000);
}

async function boot(backend) {
  api = backend;
  const settings = await call('settings');
  state.settings = settings;
  state.widgetCfg = settings.homeWidgets;
  state.pluginMenu = settings.pluginMenu;
  state.platform = settings.platform || 'windows';
  document.documentElement.dataset.platform = state.platform;
  state.themes = settings.themes;
  await loadThemeFiles(themeList());
  applyTheme(settings.theme, settings);
  await setLanguage(detectLanguage(settings.language));
  $('.nav[data-view="games"]').hidden = !settings.showGames;
  if (settings.pluginsEnabled) loadPlugins();  // ausgeschaltet: nichts davon laden
  pollDownloads();
  if (await refreshAccount()) {
    await show('home');
    autoCheckUpdates(true);
  } else {
    checkSelfUpdate(true);  // Versionsnummer unten links auch ohne Anmeldung
  }
}

// --- Eigene Titelleiste (backend/winframe.py) ---------------------------------------------------
if (window.siccoraFrame) {
  const root = document.documentElement;
  const bar = $('#winbar');
  const cmd = (what) => window.pywebview?.api?.window_cmd?.(what);
  root.dataset.frame = 'own';
  bar.hidden = false;
  bar.addEventListener('click', (e) => { const b = e.target.closest('[data-win]'); if (b) { b.blur(); cmd(b.dataset.win); } });
  bar.querySelector('.win-top').addEventListener('mousedown', (e) => { if (e.button === 0) cmd('top'); });
  // Menue links: laeuft bis ganz oben durch. Menue oben (z. B. Lumen): beginnt unter der Leiste
  let timer = 0;
  const update = async () => {
    placeNav();
    const s = await window.pywebview?.api?.window_state?.();
    if (!s?.ok) return;
    bar.classList.toggle('is-max', s.max);
    bar.querySelector('[data-win=max]').title = t(s.max ? 'Wiederherstellen' : 'Maximieren');
  };
  window.addEventListener('resize', () => { clearTimeout(timer); timer = setTimeout(update, 80); });
  window.addEventListener('pywebviewready', update);
  new MutationObserver(() => requestAnimationFrame(placeNav)).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
  placeNav();
}

window.addEventListener('pywebviewready', () => boot(window.pywebview.api));

// Entwicklungs-Vorschau im Browser (dev_server.py): gleiche Api ueber HTTP.
// Nur auf dem Vorschau-Port - das App-Fenster laeuft ebenfalls ueber 127.0.0.1,
// dort darf dieser Weg nie anspringen (sonst zwei Ladevorgaenge im Wettlauf).
if (location.port === '8765' && ['127.0.0.1', 'localhost'].includes(location.hostname)) {
  boot(new Proxy({}, {
    get: (_, name) => async (...args) =>
      (await fetch(`/api/${name}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(args) })).json(),
  }));
}
