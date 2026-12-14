// Minimal Siccora Launcher plugin. Every call to window.siccora returns a Promise.
// The launcher checks each call against the permissions in plugin.json.
const $ = (s) => document.querySelector(s);

async function showCount() {
  $('#count').textContent = (await siccora.storage.get('clicks')) || 0;   // needs "storage"
}

$('#click').onclick = async () => {
  const n = ((await siccora.storage.get('clicks')) || 0) + 1;
  await siccora.storage.set('clicks', n);
  showCount();
};

$('#hello').onclick = () => siccora.notify('Hello from my plugin!');     // needs "notify"

// Wait until the launcher has sent language and colours.
siccora.ready().then((info) => {
  $('#title').textContent = info.lang === 'de' ? 'Hallo!' : 'Hello!';
  $('#lang').textContent = `Launcher language: ${info.lang} · ${info.plugin.name} v${info.plugin.version}`;
  showCount();
});
