// Beispiel-Plugin fuer den Siccora Launcher. window.siccora stellt der Launcher bereit.
const $ = (s) => document.querySelector(s);

async function loadRelease() {
  $('#release').textContent = 'Lade von GitHub …';
  try {
    const hasToken = await siccora.secret.isSet('github_token');
    const r = await siccora.fetch('https://api.github.com/repos/sicco0803/siccora-launcher/releases/latest', {
      headers: { Accept: 'application/vnd.github+json' },
      auth: hasToken ? 'github_token' : undefined,
    });
    if (r.status !== 200) throw new Error(`GitHub antwortet mit ${r.status}`);
    const data = JSON.parse(r.body);
    const left = r.headers['x-ratelimit-remaining'];
    $('#release').textContent = `${data.name || data.tag_name} – veröffentlicht am ${new Date(data.published_at).toLocaleDateString()}`
      + (left ? ` (noch ${left} Anfragen diese Stunde)` : '');
  } catch (e) {
    $('#release').textContent = `Fehler: ${e.message}`;
  }
}

async function showCount() {
  $('#count').textContent = (await siccora.storage.get('clicks')) || 0;
}

async function showToken() {
  $('#tok').textContent = (await siccora.secret.isSet('github_token')) ? 'hinterlegt' : 'nicht hinterlegt';
}

$('#reload').onclick = loadRelease;
$('#click').onclick = async () => {
  const n = ((await siccora.storage.get('clicks')) || 0) + 1;
  await siccora.storage.set('clicks', n);
  await showCount();
  if (n % 5 === 0) siccora.notify(`Schon ${n} Klicks!`);
};
$('#reset').onclick = async () => { await siccora.storage.remove('clicks'); await showCount(); };
$('#tok-set').onclick = async () => { await siccora.secret.request('github_token'); await showToken(); };
$('#tok-clear').onclick = async () => { await siccora.secret.clear('github_token'); await showToken(); };

siccora.ready().then(() => { loadRelease(); showCount(); showToken(); });
