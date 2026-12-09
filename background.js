const TOKEN_KEY = 'civitaiApiKey';
const activeScans = new Set();
const API_HOSTS = new Set(['civitai.com', 'www.civitai.com', 'civitai.red', 'www.civitai.red']);

function scopeFor(target) { return `${target.modelId}:${target.modelVersionId || 'all'}`; }
function stateKey(scope) { return `scan-state:${scope}`; }
function alarmName(scope) { return `gallery-scan:${scope}`; }

function openDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open('civitai-gallery', 1);
    req.onupgradeneeded = () => {
      const store = req.result.createObjectStore('images', { keyPath: 'key' });
      store.createIndex('scope', 'scope', { unique: false });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function storeImages(scope, images) {
  const db = await openDb();
  await new Promise((resolve, reject) => {
    const tx = db.transaction('images', 'readwrite');
    const store = tx.objectStore('images');
    for (const image of images) {
      const record = { id: image.id, url: image.url, type: image.type, width: image.width, height: image.height };
      store.put({ ...record, scope, key: `${scope}:${image.id}` });
    }
    tx.oncomplete = resolve; tx.onerror = () => reject(tx.error); tx.onabort = () => reject(tx.error);
  });
  db.close();
}

async function readImages(scope) {
  const db = await openDb();
  const rows = await new Promise((resolve, reject) => {
    const tx = db.transaction('images', 'readonly');
    const req = tx.objectStore('images').index('scope').getAll(scope);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  db.close();
  return rows.map(({ key, scope: _scope, ...image }) => image);
}

async function countImages(scope) {
  const db = await openDb();
  const count = await new Promise((resolve, reject) => {
    const req = db.transaction('images', 'readonly').objectStore('images').index('scope').count(scope);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  db.close();
  return count;
}

async function clearImages(scope) {
  const db = await openDb();
  await new Promise((resolve, reject) => {
    const tx = db.transaction('images', 'readwrite');
    const req = tx.objectStore('images').openCursor();
    req.onsuccess = () => {
      const cursor = req.result;
      if (!cursor) return;
      if (cursor.value.scope === scope) cursor.delete();
      cursor.continue();
    };
    tx.oncomplete = resolve; tx.onerror = () => reject(tx.error);
  });
  db.close();
}

async function getState(scope) {
  return (await chrome.storage.local.get(stateKey(scope)))[stateKey(scope)] || null;
}

async function setState(scope, value) {
  await chrome.storage.local.set({ [stateKey(scope)]: { ...value, updatedAt: Date.now() } });
}

function wait(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }

async function fetchApiPage(url, token) {
  let lastError;
  for (let attempt = 0; attempt < 8; attempt++) {
    try {
      const response = await fetch(url, { headers: { Authorization: `Bearer ${token}` } });
      if (response.ok) return response;
      const error = new Error(`Civitai API HTTP ${response.status}`);
      error.status = response.status;
      if (response.status !== 429 && response.status < 500) throw error;
      lastError = error;
      const retryAfter = Number(response.headers.get('Retry-After'));
      await wait(Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter * 1000 : Math.min(10000, 600 * (2 ** attempt)));
    } catch (error) {
      if (error.status && error.status !== 429 && error.status < 500) throw error;
      lastError = error;
      if (attempt < 7) await wait(Math.min(10000, 600 * (2 ** attempt)));
    }
  }
  throw lastError || new Error('Civitai API request failed after retries.');
}

async function runScan(scope) {
  if (activeScans.has(scope)) return;
  activeScans.add(scope);
  try {
    let state = await getState(scope);
    if (!state || state.done) return;
    const token = (await chrome.storage.local.get(TOKEN_KEY))[TOKEN_KEY];
    if (!token) {
      await setState(scope, { ...state, running: false, error: 'Сначала сохраните Civitai API key.' });
      await chrome.alarms.clear(alarmName(scope));
      return;
    }
    await setState(scope, { ...state, running: true, error: null });
    await chrome.alarms.create(alarmName(scope), { periodInMinutes: 0.5 });
    for (let i = 0; i < 25; i++) {
      state = await getState(scope);
      if (!state?.nextPage) {
        await setState(scope, { ...state, running: false, done: true, nextPage: null });
        await chrome.alarms.clear(alarmName(scope));
        return;
      }
      const pageUrl = new URL(state.nextPage);
      if (pageUrl.protocol !== 'https:' || !API_HOSTS.has(pageUrl.hostname) || !pageUrl.pathname.startsWith('/api/')) throw new Error('API вернул неожиданный URL; ключ не отправлен.');
      if (state.lastPageUrl === pageUrl.href) throw new Error('API повторил один и тот же cursor; остановил цикл, прогресс сохранён.');
      const response = await fetchApiPage(pageUrl, token);
      const data = await response.json();
      const items = (data.items || []).filter(item => item.type === 'image' && item.id && item.url);
      await storeImages(scope, items);
      const nextPage = data.metadata?.nextPage || null;
      const count = await countImages(scope);
      const page = (state.page || 0) + 1;
      await setState(scope, { ...state, page, count, nextPage, lastPageUrl: pageUrl.href, running: Boolean(nextPage), done: !nextPage, error: null });
      if (!nextPage) {
        await chrome.alarms.clear(alarmName(scope));
        return;
      }
    }
    await chrome.alarms.create(alarmName(scope), { periodInMinutes: 0.5 });
  } catch (error) {
    const state = await getState(scope);
    await setState(scope, { ...state, running: false, error: error.message || String(error) });
    await chrome.alarms.clear(alarmName(scope));
  } finally {
    activeScans.delete(scope);
  }
}

function firstPage(target) {
  const url = new URL('https://civitai.com/api/v1/images');
  url.searchParams.set('modelId', String(target.modelId));
  if (target.modelVersionId) url.searchParams.set('modelVersionId', String(target.modelVersionId));
  url.searchParams.set('limit', '200');
  url.searchParams.set('sort', 'Newest');
  url.searchParams.set('nsfw', 'X');
  return url.href;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  (async () => {
    const target = message.target;
    if (!target?.modelId) throw new Error('Не задан ID модели.');
    const scope = scopeFor(target);
    if (message.type === 'start-scan') {
      let state = await getState(scope);
      if (!state) state = { target, nextPage: firstPage(target), lastPageUrl: null, page: 0, count: 0, done: false, running: false, error: null };
      if (state.done && message.force) {
        await clearImages(scope);
        state = { target, nextPage: firstPage(target), lastPageUrl: null, page: 0, count: 0, done: false, running: false, error: null };
      }
      if (!state.done) {
        await setState(scope, { ...state, running: true, error: null });
        void runScan(scope);
      }
      sendResponse({ ok: true, state: await getState(scope) });
      return;
    }
    if (message.type === 'scan-state') {
      sendResponse({ ok: true, state: await getState(scope) });
      return;
    }
    if (message.type === 'get-images') {
      sendResponse({ ok: true, images: await readImages(scope) });
      return;
    }
    if (message.type === 'clear-scan') {
      await chrome.alarms.clear(alarmName(scope));
      await clearImages(scope);
      await chrome.storage.local.remove(stateKey(scope));
      sendResponse({ ok: true });
      return;
    }
    throw new Error('Неизвестная команда.');
  })().catch(error => sendResponse({ ok: false, error: error.message || String(error) }));
  return true;
});

chrome.alarms.onAlarm.addListener(alarm => {
  if (!alarm.name.startsWith('gallery-scan:')) return;
  void runScan(alarm.name.slice('gallery-scan:'.length));
});

async function resumeScans() {
  const all = await chrome.storage.local.get(null);
  for (const [key, state] of Object.entries(all)) {
    if (key.startsWith('scan-state:') && state?.nextPage && !state.done) void runScan(key.slice('scan-state:'.length));
  }
}

chrome.runtime.onStartup.addListener(resumeScans);
chrome.runtime.onInstalled.addListener(resumeScans);
