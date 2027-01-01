importScripts('gallery-policy.js');
const TOKEN_KEY = 'civitaiApiKey';
const activeScans = new Set();
const activeDownloadQueues = new Set();
const terminalDownloadUpdates = new Set();
const downloadGenerations = new Map();
const scanGenerations = new Map();
const API_HOSTS = new Set(['civitai.com', 'www.civitai.com', 'civitai.red', 'www.civitai.red']);
const KNOWN_RATING_LEVELS = new Set([1, 2, 4, 8, 16]);
let promptBlacklistPromise;
let authorBlacklistPromise;

function scopeFor(target) { return `${target.modelId}:${target.modelVersionId || 'all'}`; }
function stateKey(scope) { return `scan-state:${scope}`; }
function alarmName(scope) { return `gallery-scan:${scope}`; }
function downloadAlarmName(scope) { return `gallery-download:${scope}`; }
function downloadStateKey(scope) { return `download-queue:${scope}`; }
function downloadOwnerKey(id) { return `download-owner:${id}`; }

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
      const record = {
        id: image.id,
        source: image.source, modelVersionIds: image.modelVersionIds, modelVersionId: image.modelVersionId,
        url: image.url,
        type: image.type,
        width: image.width,
        height: image.height,
        browsingLevel: image.browsingLevel,
        postId: image.postId,
        username: image.username ?? image.user?.username,
        userId: image.userId ?? image.user?.id,
        prompt: typeof image.prompt === 'string' ? image.prompt : typeof image.meta?.prompt === 'string' ? image.meta.prompt : undefined,
        modelVersionIds: Array.isArray(image.modelVersionIds) ? image.modelVersionIds : undefined,
        source: typeof image.source === 'string' ? image.source : undefined,
      };
      const key = `${scope}:${image.id}`;
      const get = store.get(key);
      get.onsuccess = () => {
        const existing = get.result || {};
        store.put({
          ...existing,
          ...record,
          url: record.url || existing.url || '',
          width: record.width ?? existing.width,
          height: record.height ?? existing.height,
          browsingLevel: record.browsingLevel ?? existing.browsingLevel,
          postId: record.postId ?? existing.postId,
          username: record.username ?? existing.username,
          userId: record.userId ?? existing.userId,
          prompt: record.prompt ?? existing.prompt,
          modelVersionIds: record.modelVersionIds ?? existing.modelVersionIds,
          source: record.source ?? existing.source,
          scope,
          key,
        });
      };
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
    let total = 0;
    const tx = db.transaction('images', 'readonly');
    const req = tx.objectStore('images').index('scope').openCursor(scope);
    req.onsuccess = () => {
      const cursor = req.result;
      if (!cursor) return;
      const item = cursor.value;
      if (item.url && KNOWN_RATING_LEVELS.has(item.browsingLevel)) total++;
      cursor.continue();
    };
    tx.oncomplete = () => resolve(total);
    tx.onerror = () => reject(tx.error);
  });
  db.close();
  return count;
}

async function clearImages(scope) {
  const db = await openDb();
  await new Promise((resolve, reject) => {
    const tx = db.transaction('images', 'readwrite');
    const req = tx.objectStore('images').index('scope').openCursor(scope);
    req.onsuccess = () => {
      const cursor = req.result;
      if (!cursor) return;
      cursor.delete();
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

async function getPromptBlacklist() {
  if (!promptBlacklistPromise) {
    promptBlacklistPromise = fetch(chrome.runtime.getURL('CivitAI_Image_grabber_upstream/prompt_blocklist.json'))
      .then(response => {
        if (!response.ok) throw new Error('Не удалось загрузить список prompt-фильтра.');
        return response.json();
      })
      .then(terms => {
        if (!Array.isArray(terms) || !terms.every(term => typeof term === 'string')) throw new Error('Файл prompt-фильтра повреждён.');
        return terms;
      });
  }
  return promptBlacklistPromise;
}

async function getAuthorConfig() {
  const stored = await chrome.storage.local.get('authorBlacklist');
  if (Object.hasOwn(stored, 'authorBlacklist')) {
    const config = stored.authorBlacklist;
    if (!config || !Array.isArray(config.authors) || !config.authors.every(x => typeof x === 'string'))
      throw new Error('Invalid author blacklist configuration');
    return { authors: CivitaiGalleryPolicy.parseAuthorEntries(config.authors.join(' ')),
      enabled: config.enabled !== false, unknownAuthorPolicy: config.unknownAuthorPolicy === 'allow' ? 'allow' : 'skip' };
  }
  const response = await fetch(chrome.runtime.getURL('CivitAI_Image_grabber_upstream/author_blocklist.json'));
  if (!response.ok) throw new Error('Unable to load author blacklist');
  const data = await response.json();
  const list = Array.isArray(data) ? data : data?.authors;
  if (!Array.isArray(list) || !list.every(x => typeof x === 'string')) throw new Error('Invalid author blacklist');
  return { authors: CivitaiGalleryPolicy.parseAuthorEntries(list.join(' ')), enabled: true, unknownAuthorPolicy: 'skip' };
}

async function getAuthorBlacklist() {
  const config = await getAuthorConfig();
  return config.enabled ? config.authors : [];
}

function authorFilterResult(item, blockedAuthors) {
  return CivitaiGalleryPolicy.authorFilterResult(item, blockedAuthors);
}

function promptFilterResult(prompt, terms) {
  if (typeof prompt !== 'string' || !prompt.trim()) return 'not_evaluable';
  const normalized = prompt.normalize('NFKC').toLowerCase().replace(/[_-]+/g, ' ')
    .replace(/(?<![\p{L}\p{N}_])male[\W_]+gaze(?![\p{L}\p{N}_])/gu, ' ')
    .split(/\bnegative\s+prompt\s*:/i, 1)[0];
  for (const rawTerm of terms) {
    const words = rawTerm.normalize('NFKC').toLowerCase().replace(/[_-]+/g, ' ').trim().split(/\s+/).filter(Boolean);
    if (!words.length) continue;
    const phrase = words.map(word => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('[\\W_]+');
    const boundary = '[\\p{L}\\p{N}_]';
    const pattern = new RegExp(`(?<!${boundary})${phrase}(?!${boundary})|(?<=\\d)${phrase}(?!${boundary})`, 'u');
    if (pattern.test(normalized)) return 'match';
  }
  return 'no_match';
}

function retryAfterMs(value) {
  if (value === null || value === undefined || value === '' || typeof value === 'boolean') return null;
  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds * 1000;
  const date = Date.parse(value);
  return Number.isFinite(date) ? Math.max(0, date - Date.now()) : null;
}

let apiChain = Promise.resolve();

function fetchApiPage(url, token) {
  const operation = apiChain.then(async () => {
    const parsed = new URL(url);
    if (parsed.protocol !== 'https:' || !API_HOSTS.has(parsed.hostname) || parsed.username ||
        parsed.password || (parsed.port && parsed.port !== '443') || !parsed.pathname.startsWith('/api/'))
      throw new Error('Untrusted API URL');
    for (let attempt = 0; attempt < 8; attempt++) {
      const pause = (await chrome.storage.local.get('apiPauseUntil')).apiPauseUntil || 0;
      const remaining = pause - Date.now();
      if (remaining > 90000) throw new Error('API pause is active; resume after ' + new Date(pause).toISOString());
      if (remaining > 0) await wait(remaining);
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 20000);
      let response;
      try {
        response = await fetch(parsed, { headers: { Authorization: 'Bearer ' + token },
          signal: controller.signal, redirect: 'error' });
      } finally { clearTimeout(timeout); }
      if (response.ok) return response;
      if (response.status !== 429 && response.status < 500)
        throw new Error('Civitai API HTTP ' + response.status);
      let body = null;
      try { body = await response.clone().json(); } catch (_) {}
      const delay = retryAfterMs(response.headers.get('Retry-After')) ??
        retryAfterMs(response.headers.get('X-Retry-After')) ??
        retryAfterMs(body?.retry_after) ??
        Math.min(10000, 600 * (2 ** attempt)) * (0.8 + Math.random() * 0.4);
      if (response.status === 429) {
        await chrome.storage.local.set({ apiPauseUntil: Math.max(pause, Date.now() + delay) });
      } else {
        await wait(delay);
      }
    }
    throw new Error('Civitai API retry budget exhausted; resume later.');
  });
  apiChain = operation.catch(() => {});
  return operation;
}

async function runScan(scope) {
  if (activeScans.has(scope)) return;
  activeScans.add(scope);
  const generation = scanGenerations.get(scope) || 0;
  try {
    let state = await getState(scope);
    if (!state || state.done) return;
    const token = (await chrome.storage.local.get(TOKEN_KEY))[TOKEN_KEY];
    if (!token) {
      await setState(scope, { ...state, running: false, error: 'Сначала сохраните Civitai API key.' });
      await chrome.alarms.clear(alarmName(scope));
      return;
    }
    if (!state.knownVersionIds) {
      const modelUrl = new URL('https://civitai.com/api/v1/models/' + encodeURIComponent(state.target.modelId));
      const model = await (await fetchApiPage(modelUrl, token)).json();
      if (String(model.id) !== String(state.target.modelId) || !Array.isArray(model.modelVersions))
        throw new Error('Cannot verify model versions');
      state.knownVersionIds = model.modelVersions.map(v => v.id).filter(id => /^\d+$/.test(String(id)));
      if (!state.knownVersionIds.length) throw new Error('No model versions available');
    }
    await setState(scope, { ...state, running: true, error: null });
    await chrome.alarms.create(alarmName(scope), { periodInMinutes: 0.5 });
    for (let i = 0; i < 25; i++) {
      if ((scanGenerations.get(scope) || 0) !== generation) return;
      state = await getState(scope);
      if (!state?.nextPage) {
        await setState(scope, { ...state, running: false, done: true, nextPage: null });
        await chrome.alarms.clear(alarmName(scope));
        return;
      }
      const pageUrl = new URL(state.nextPage);
      if (pageUrl.protocol !== 'https:' || !API_HOSTS.has(pageUrl.hostname) || !pageUrl.pathname.startsWith('/api/') || pageUrl.username || pageUrl.password || (pageUrl.port && pageUrl.port !== '443')) throw new Error('API вернул неожиданный URL; ключ не отправлен.');
      const pageKey = pageUrl.href;
      if ((state.pagesSeen || []).includes(pageKey)) throw new Error('API повторил cursor; остановил цикл, прогресс сохранён.');
      const response = await fetchApiPage(pageUrl, token);
      const data = await response.json();
      if (!data || !Array.isArray(data.items) || !data.metadata || typeof data.metadata !== 'object' || Array.isArray(data.metadata) || !Object.hasOwn(data.metadata, 'nextPage')) throw new Error('Неожиданный формат страницы Civitai API; позиция сохранена.');
      const candidates = data.items.filter(item => item && item.type === 'image' && item.id && item.url);
      const [blocklist, authorBlocklist, authorConfig] = await Promise.all([getPromptBlacklist(), getAuthorBlacklist(), getAuthorConfig()]);
      const items = [];
      let ratingUnknownCount = 0;
      let authorMatchCount = 0;
      let authorMissingCount = 0;
      let promptMatchCount = 0;
      let promptNotEvaluableCount = 0;
      let promptNoMatchCount = 0;
      for (const item of candidates) {
        const scopeCheck = CivitaiGalleryPolicy.itemMatchesGalleryScope(item, { ...state.target, knownVersionIds: state.knownVersionIds });
        if (!scopeCheck.ok) continue;
        item.source = 'gallery_api_v2';
        const authorResult = CivitaiGalleryPolicy.authorFilterResult(item, authorBlocklist, authorConfig);
        if (authorResult === 'match') {
          authorMatchCount++;
          continue;
        }
        if (authorResult === 'missing_author') {
          authorMissingCount++;
          continue;
        }
        if (!KNOWN_RATING_LEVELS.has(item.browsingLevel)) {
          ratingUnknownCount++;
          continue;
        }
        const promptResult = promptFilterResult(item.meta?.prompt, blocklist);
        if (promptResult === 'match') {
          promptMatchCount++;
          continue;
        }
        if (promptResult === 'not_evaluable') promptNotEvaluableCount++;
        else promptNoMatchCount++;
        items.push(item);
      }
      if ((scanGenerations.get(scope) || 0) !== generation) return;
      await storeImages(scope, items);
      const nextPage = data.metadata?.nextPage || null;
      const pagesSeen = [...(state.pagesSeen || []), pageKey];
      if (nextPage) {
        const nextUrl = new URL(nextPage);
        if (nextUrl.protocol !== 'https:' || !API_HOSTS.has(nextUrl.hostname) || !nextUrl.pathname.startsWith('/api/') || nextUrl.username || nextUrl.password || (nextUrl.port && nextUrl.port !== '443')) throw new Error('API вернул некорректный cursor; ключ не отправлен.');
        if (pagesSeen.includes(nextUrl.href)) throw new Error('Обнаружен цикл cursor; полученные изображения сохранены.');
      }
      const count = await countImages(scope);
      const page = (state.page || 0) + 1;
      if ((scanGenerations.get(scope) || 0) !== generation) return;
      await setState(scope, {
        ...state,
        page,
        count,
        apiItemsCount: (state.apiItemsCount || 0) + candidates.length,
        ratingUnknownCount: (state.ratingUnknownCount || 0) + ratingUnknownCount,
        authorMatchCount: (state.authorMatchCount || 0) + authorMatchCount,
        authorMissingCount: (state.authorMissingCount || 0) + authorMissingCount,
        promptMatchCount: (state.promptMatchCount || 0) + promptMatchCount,
        promptNotEvaluableCount: (state.promptNotEvaluableCount || 0) + promptNotEvaluableCount,
        promptNoMatchCount: (state.promptNoMatchCount || 0) + promptNoMatchCount,
        nextPage,
        pagesSeen,
        lastPageUrl: pageKey,
        running: Boolean(nextPage),
        done: !nextPage,
        error: null,
      });
      if (!nextPage) {
        await chrome.alarms.clear(alarmName(scope));
        return;
      }
    }
    await chrome.alarms.create(alarmName(scope), { periodInMinutes: 0.5 });
  } catch (error) {
    if ((scanGenerations.get(scope) || 0) !== generation) return;
    const state = await getState(scope);
    await setState(scope, { ...state, running: false, error: error.message || String(error) });
    await chrome.alarms.clear(alarmName(scope));
    const pause = (await chrome.storage.local.get('apiPauseUntil')).apiPauseUntil || 0;
    if (pause > Date.now()) {
      await chrome.alarms.create(alarmName(scope), { when: pause });
    }
  } finally {
    activeScans.delete(scope);
  }
}

function validCdnUrl(raw) {
  try {
    const url = new URL(raw);
    return url.protocol === 'https:' && url.hostname === 'image.civitai.com' && !url.username && !url.password && (!url.port || url.port === '443');
  } catch (_) {
    return false;
  }
}

async function recordDownloadTerminal(id, terminalState) {
  if (terminalDownloadUpdates.has(id)) return;
  terminalDownloadUpdates.add(id);
  try {
    const ownerKey = downloadOwnerKey(id);
    const values = await chrome.storage.local.get(ownerKey);
    const scope = values[ownerKey];
    if (!scope) return;
    const key = downloadStateKey(scope);
    const queueValues = await chrome.storage.local.get(key);
    const state = queueValues[key];
    if (!state) return;
    state.downloadIds = (state.downloadIds || []).filter(downloadId => downloadId !== id);
    if (terminalState === 'complete') state.completed = (state.completed || 0) + 1;
    else {
      state.failed = (state.failed || 0) + 1;
      state.lastError = `Chrome download ${id} interrupted`;
    }
    if (state.status === 'submitted' && state.completed + state.failed >= (state.total || state.started)) state.status = 'finished';
    state.updatedAt = Date.now();
    await chrome.storage.local.set({ [key]: state });
    await chrome.storage.local.remove(ownerKey);
  } finally {
    terminalDownloadUpdates.delete(id);
  }
}

async function runDownloadQueue(scope) {
  if (activeDownloadQueues.has(scope)) return;
  activeDownloadQueues.add(scope);
  const generation = downloadGenerations.get(scope) || 0;
  try {
    const key = downloadStateKey(scope);
    let state = (await chrome.storage.local.get(key))[key];
    if (!state || ['cancelled', 'finished', 'submitted'].includes(state.status)) return;
    state = { ...state, status: 'running' };
    await chrome.storage.local.set({ [key]: state });
    const stopAt = Math.min(state.items.length, state.nextIndex + 50);
    while (state.nextIndex < stopAt) {
      if ((downloadGenerations.get(scope) || 0) !== generation) return;
      const item = state.items[state.nextIndex];
      if (!validCdnUrl(item.url)) {
        state.failed++;
        state.lastError = `Недопустимый CDN URL у image ID ${item.id}`;
      } else {
        try {
          // A restarted worker checks download history before retrying an entry,
          // so a crash after Chrome accepted it cannot silently duplicate it.
          const previous = await chrome.downloads.search({ filename: item.filename });
          const pathSuffix = item.filename.replaceAll('/', '\\').toLowerCase();
          const existing = previous.find(download => download.filename?.toLowerCase().endsWith(pathSuffix) && ['complete', 'in_progress'].includes(download.state));
          if ((downloadGenerations.get(scope) || 0) !== generation) {
            if (existing?.state === 'in_progress') {
              try { await chrome.downloads.cancel(existing.id); } catch (_) { /* It may already be complete. */ }
            }
            return;
          }
          if (existing) {
            state.started++;
            if (existing.state === 'complete') state.completed++;
            else state.downloadIds.push(existing.id);
          } else {
            const id = await chrome.downloads.download({
              url: item.url,
              filename: item.filename,
              conflictAction: 'uniquify',
              saveAs: false,
            });
            if ((downloadGenerations.get(scope) || 0) !== generation) {
              try { await chrome.downloads.cancel(id); } catch (_) { /* It may already be complete. */ }
              return;
            }
            state.downloadIds.push(id);
            state.started++;
          }
        } catch (error) {
          state.failed++;
          state.lastError = `image ${item.id}: ${error.message || String(error)}`;
        }
      }
      state.nextIndex++;
      state.updatedAt = Date.now();
    }
    if (state.nextIndex >= state.items.length) {
      state.status = 'submitted';
      state.total = state.items.length;
      state.items = [];
      if (state.completed + state.failed >= state.total) state.status = 'finished';
      await chrome.alarms.clear(downloadAlarmName(scope));
    } else {
      state.status = 'queued';
      await chrome.alarms.create(downloadAlarmName(scope), { delayInMinutes: 0.1 });
    }
    if ((downloadGenerations.get(scope) || 0) !== generation) return;
    state.updatedAt = Date.now();
    await chrome.storage.local.set({ [key]: state });
    const ownerValues = Object.fromEntries(state.downloadIds.map(id => [downloadOwnerKey(id), scope]));
    if (Object.keys(ownerValues).length) await chrome.storage.local.set(ownerValues);
    for (const id of [...state.downloadIds]) {
      const current = (await chrome.downloads.search({ id }))[0];
      if (current && ['complete', 'interrupted'].includes(current.state)) await recordDownloadTerminal(id, current.state);
    }
  } finally {
    activeDownloadQueues.delete(scope);
  }
}

function firstPage(target) {
  const url = new URL('https://civitai.com/api/v1/images');
  url.searchParams.set('modelId', String(target.modelId));
  if (target.modelVersionId) url.searchParams.set('modelVersionId', String(target.modelVersionId));
  url.searchParams.set('limit', '200');
  url.searchParams.set('sort', 'Newest');
  url.searchParams.set('browsingLevel', '31');
  url.searchParams.set('withMeta', 'true');
  return url.href;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  (async () => {
    if (message.type === 'get-author-blacklist') {
      sendResponse({ ok: true, config: await getAuthorConfig() }); return;
    }
    if (message.type === 'set-author-blacklist') {
      const input = message.config;
      if (!input || !Array.isArray(input.authors) || !input.authors.every(x => typeof x === 'string'))
        throw new Error('Invalid author blacklist');
      const config = { authors: CivitaiGalleryPolicy.parseAuthorEntries(input.authors.join(' ')),
        enabled: input.enabled !== false, unknownAuthorPolicy: input.unknownAuthorPolicy === 'allow' ? 'allow' : 'skip' };
      await chrome.storage.local.set({ authorBlacklist: config });
      sendResponse({ ok: true, config }); return;
    }
    const senderTabId = _sender.tab?.id;
    if (message.type === 'remember-tab-target') {
      if (!Number.isInteger(senderTabId) || !message.target?.modelId) throw new Error('Не удалось определить вкладку модели.');
      await chrome.storage.session.set({ [`tab-target:${senderTabId}`]: message.target });
      sendResponse({ ok: true });
      return;
    }
    if (message.type === 'collect-image-id') {
      let target = message.target;
      if (!target && !message.fromImagePage && Number.isInteger(senderTabId)) {
        target = (await chrome.storage.session.get(`tab-target:${senderTabId}`))[`tab-target:${senderTabId}`];
      }
      if (!target?.modelId || !/^\d+$/.test(String(message.id))) throw new Error('Не удалось связать ID изображения с открытой моделью.');
      await storeImages(scopeFor(target), [{ id: String(message.id), url: '', type: 'image' }]);
      sendResponse({ ok: true });
      return;
    }
    if (message.type === 'get-tab-target') {
      const key = `tab-target:${message.tabId}`;
      sendResponse({ ok: true, target: (await chrome.storage.session.get(key))[key] || null });
      return;
    }
    const target = message.target;
    if (!target?.modelId) throw new Error('Не задан ID модели.');
    const scope = scopeFor(target);
    if (message.type === 'start-scan') {
      let state = await getState(scope);
      if (state && state.verificationVersion !== 2) {
        scanGenerations.set(scope, (scanGenerations.get(scope) || 0) + 1);
        await clearImages(scope);
        state = null;
      }
      if (!state) state = { verificationVersion: 2, target, nextPage: firstPage(target), lastPageUrl: null, pagesSeen: [], page: 0, count: 0, done: false, running: false, error: null };
      if (state.done && message.force) {
        scanGenerations.set(scope, (scanGenerations.get(scope) || 0) + 1);
        await clearImages(scope);
        state = { verificationVersion: 2, target, nextPage: firstPage(target), lastPageUrl: null, pagesSeen: [], page: 0, count: 0, done: false, running: false, error: null };
      }
      if (!state.done) {
        await setState(scope, { ...state, running: true, error: null });
        await chrome.alarms.create(alarmName(scope), { periodInMinutes: 0.5 });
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
    if (message.type === 'get-collected-ids') {
      const images = await readImages(scope);
      sendResponse({ ok: true, ids: images.map(image => String(image.id)) });
      return;
    }
    if (message.type === 'enqueue-downloads') {
      const verified = new Map((await readImages(scope)).filter(x => x.source === 'gallery_api_v2').map(x => [String(x.id), x]));

      if (!Array.isArray(message.items) || message.items.length === 0 || message.items.length > 10000) throw new Error('Список загрузки пуст или превышает предел 10 000 файлов.');
      const candidates = message.items.map(item => {
        if (!item || !/^\d+$/.test(String(item.id)) || typeof item.url !== 'string' || item.url.length > 4096 || !validCdnUrl(item.url) || typeof item.filename !== 'string' || !/^CivitaiGallery\/model-\d+(?:-v\d+)?\/(?:\d{6,}_image-|image-)\d+\.(?:png|jpe?g|webp|avif|gif|img)$/i.test(item.filename)) throw new Error('В manifest загрузки есть некорректная запись.');
        const trusted = verified.get(String(item.id));
        if (!trusted) throw new Error('Image is not verified in this Gallery');
        return { ...trusted, id: String(item.id), url: item.url, filename: item.filename };
      });
      if (JSON.stringify(candidates).length > 4_000_000) throw new Error('Очередь слишком велика для безопасного хранения браузером. Разделите загрузку на меньшие части.');
      const [blocklist, authorBlocklist] = await Promise.all([getPromptBlacklist(), getAuthorBlacklist()]);
      const items = [];
      let excludedUnknownRating = 0;
      let excludedAuthor = 0;
      let excludedMissingAuthor = 0;
      let excludedPrompt = 0;
      let promptNotEvaluable = 0;
      let promptNoMatch = 0;
      for (const item of candidates) {
        const authorResult = CivitaiGalleryPolicy.authorFilterResult(item, authorBlocklist, await getAuthorConfig());
        if (authorResult === 'match') {
          excludedAuthor++;
          continue;
        }
        if (authorResult === 'missing_author') {
          excludedMissingAuthor++;
          continue;
        }
        if (!KNOWN_RATING_LEVELS.has(item.browsingLevel)) {
          excludedUnknownRating++;
          continue;
        }
        const promptResult = promptFilterResult(item.prompt, blocklist);
        if (promptResult === 'match') {
          excludedPrompt++;
          continue;
        }
        if (promptResult === 'not_evaluable') promptNotEvaluable++;
        else promptNoMatch++;
        items.push({ id: item.id, url: item.url, filename: item.filename });
      }
      if (items.length === 0) throw new Error(`После фильтрации не осталось файлов. Автор: ${excludedAuthor}, без автора: ${excludedMissingAuthor}, неизвестный рейтинг: ${excludedUnknownRating}, prompt blacklist: ${excludedPrompt}.`);
      const key = downloadStateKey(scope);
      const current = (await chrome.storage.local.get(key))[key];
      if (current && (['queued', 'running'].includes(current.status) || (current.status === 'submitted' && current.downloadIds?.length))) throw new Error('Для этой модели уже есть активная очередь загрузки.');
      downloadGenerations.set(scope, (downloadGenerations.get(scope) || 0) + 1);
      const state = {
        target, items, total: items.length, requested: candidates.length,
        excludedUnknownRating, excludedAuthor, excludedMissingAuthor, excludedPrompt, promptNotEvaluable, promptNoMatch,
        nextIndex: 0, started: 0, completed: 0, failed: 0, downloadIds: [],
        status: 'queued', lastError: null, updatedAt: Date.now(),
      };
      await chrome.storage.local.set({ [key]: state });
      await chrome.alarms.create(downloadAlarmName(scope), { delayInMinutes: 0.1 });
      void runDownloadQueue(scope);
      sendResponse({ ok: true, state });
      return;
    }
    if (message.type === 'download-queue-state') {
      const key = downloadStateKey(scope);
      sendResponse({ ok: true, state: (await chrome.storage.local.get(key))[key] || null });
      return;
    }
    if (message.type === 'cancel-downloads') {
      const key = downloadStateKey(scope);
      downloadGenerations.set(scope, (downloadGenerations.get(scope) || 0) + 1);
      const state = (await chrome.storage.local.get(key))[key];
      await chrome.alarms.clear(downloadAlarmName(scope));
      if (state) {
        for (const id of state.downloadIds || []) {
          try { await chrome.downloads.cancel(id); } catch (_) { /* A completed download cannot be cancelled. */ }
          await chrome.storage.local.remove(downloadOwnerKey(id));
        }
        state.status = 'cancelled';
        state.items = [];
        state.updatedAt = Date.now();
        await chrome.storage.local.set({ [key]: state });
      }
      sendResponse({ ok: true });
      return;
    }
    if (message.type === 'clear-scan') {
      scanGenerations.set(scope, (scanGenerations.get(scope) || 0) + 1);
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
  if (alarm.name.startsWith('gallery-scan:')) void runScan(alarm.name.slice('gallery-scan:'.length));
  else if (alarm.name.startsWith('gallery-download:')) void runDownloadQueue(alarm.name.slice('gallery-download:'.length));
});

chrome.downloads.onChanged.addListener(delta => {
  if (!delta.state || !['complete', 'interrupted'].includes(delta.state.current)) return;
  void recordDownloadTerminal(delta.id, delta.state.current).catch(error => console.warn('Could not update Civitai download progress:', error));
});

async function resumeScans() {
  const all = await chrome.storage.local.get(null);
  for (const [key, state] of Object.entries(all)) {
    if (key.startsWith('scan-state:') && state?.nextPage && !state.done) void runScan(key.slice('scan-state:'.length));
    if (key.startsWith('download-queue:') && ['queued', 'running'].includes(state?.status)) void runDownloadQueue(key.slice('download-queue:'.length));
  }
}

chrome.runtime.onStartup.addListener(resumeScans);
chrome.runtime.onInstalled.addListener(resumeScans);
