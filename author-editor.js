(async function () {
  const key = 'authorBlacklist';
  const el = id => document.getElementById('author-' + id);
  let policy = GalleryPolicy.config((await chrome.storage.local.get(key))[key]);
  function render() {
    el('count').textContent = 'В списке: ' + policy.entries.length;
    el('list').replaceChildren();
    const query = el('search').value.toLowerCase();
    for (const entry of policy.entries) {
      const label = entry.value + ' · ' + entry.kind + ' · ' + entry.source;
      if (!label.toLowerCase().includes(query)) continue;
      const row = document.createElement('div');
      const text = document.createElement('span');
      text.textContent = label;
      const remove = document.createElement('button');
      remove.className = 'secondary';
      remove.textContent = 'Удалить';
      remove.addEventListener('click', () => { policy.entries = policy.entries.filter(e => e !== entry); render(); });
      row.append(text, remove);
      el('list').append(row);
    }
  }
  function add(text) {
    const incoming = GalleryPolicy.parse(text);
    policy.entries = [...new Map([...policy.entries, ...incoming].map(e => [e.kind + ':' + e.value, e])).values()];
    render();
  }
  el('enabled').checked = policy.enabled;
  el('unknown').checked = policy.allow_unknown;
  el('search').addEventListener('input', render);
  el('add').addEventListener('click', () => {
    try { add(el('input').value); el('input').value = ''; }
    catch (error) { el('status').textContent = error.message; }
  });
  el('file').addEventListener('change', async () => {
    try {
      if (el('file').files[0]) {
        const text = await el('file').files[0].text();
        const raw = text.trimStart().startsWith('{') ? JSON.parse(text) : null;
        if (raw && Array.isArray(raw.entries)) {
          policy = GalleryPolicy.config(raw);
          el('enabled').checked = policy.enabled;
          el('unknown').checked = policy.allow_unknown;
          render();
        } else add(text);
      }
      el('file').value = '';
    } catch (error) { el('status').textContent = error.message; }
  });
  el('save').addEventListener('click', async () => {
    policy.enabled = el('enabled').checked;
    policy.allow_unknown = el('unknown').checked;
    await chrome.storage.local.set({ [key]: GalleryPolicy.config(policy) });
    el('status').textContent = 'Сохранено. Повторите обход галереи.';
  });
  el('export').addEventListener('click', () => {
    const data = { ...policy, enabled: el('enabled').checked, allow_unknown: el('unknown').checked };
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'civitai-author-blacklist.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  render();
})().catch(error => { document.getElementById('author-status').textContent = error.message; });
