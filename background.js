if (typeof importScripts === 'function') importScripts('gallery-policy.js');
const TOKEN_KEY = 'civitaiApiKey';
const AUTHOR_KEY = 'authorBlacklist';
async function getAuthorPolicy() {
  return GalleryPolicy.config((await chrome.storage.local.get(AUTHOR_KEY))[AUTHOR_KEY]);
}
const activeScans = new Set();
const activeDownloadQueues = new Set();
const terminalDownloadUpdates = new Set();
const downloadGenerations = new Map();
const scanGenerations = new Map();
const API_HOSTS = new Set(['civitai.com', 'www.civitai.com', 'civitai.red', 'www.civitai.red']);
const KNOWN_RATING_LEVELS = new Set([1, 2, 4, 8, 16]);
let promptBlacklistPromise;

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
        url: image.url,
        type: image.type,
        width: image.width,
        height: image.height,
        browsingLevel: image.browsingLevel,
        postId: image.postId,
        username: GalleryPolicy.creator(image)[0],
        userId: image.userId ?? image.creatorId ?? image.user?.id ?? image.creator?.id,
        modelVersionIds: image.modelVersionIds,
        provenance: image.provenance,
        prompt: typeof image.prompt === 'string' ? image.prompt : typeof image.meta?.prompt === 'string' ? image.meta.prompt : undefined,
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
          prompt: record.prompt ?? existing.prompt,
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
  if (!value) return null;
  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds * 1000;
  const date = Date.parse(value);
  return Number.isFinite(date) ? Math.max(0, date - Date.now()) : null;
}

async function fetchApiPage(url, token) {
  let lastError;
  let waited = 0;
  for (let attempt = 0; attempt < 8 && waited < 90000; attempt++) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch(url, {
        headers: { Authorization: `Bearer ${token}` },
        signal: controller.signal,
        redirect: 'error',
      });
      if (response.ok) return response;
      const error = new Error(`Civitai API HTTP ${response.status}`);
      error.status = response.status;
      if (response.status !== 429 && response.status < 500) throw error;
      lastError = error;
      const retryAfter = retryAfterMs(response.headers.get('Retry-After'));
      const delay = Math.min(30000, retryAfter ?? Math.min(10000, 600 * (2 ** attempt))) * (retryAfter === null ? 0.8 + Math.random() * 0.4 : 1);
      if (waited + delay > 90000) break;
      waited += delay;
      await wait(delay);
    } catch (error) {
      if (error.status && error.status !== 429 && error.status < 500) throw error;
      lastError = error;
      if (attempt < 7) {
        const delay = Math.min(10000, 600 * (2 ** attempt)) * (0.8 + Math.random() * 0.4);
        if (waited + delay > 90000) break;
        waited += delay;
        await wait(delay);
      }
    } finally {
      clearTimeout(timeout);
    }
  }
  if (lastError?.status === 429) lastError.message += ' (исчерпан бюджет повторов/ожидания)';
  throw lastError || new Error('Civitai API request failed after retries.');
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
    const authors = await getAuthorPolicy();
    const policyKey = JSON.stringify(authors);
    if (state.authorPolicyKey && state.authorPolicyKey !== policyKey) throw new Error('Список авторов изменился. Начните новый обход галереи.');
    if (!state.scopeVersionIds) {
      const modelResponse = await fetchApiPage('https://civitai.com/api/v1/models/' + encodeURIComponent(state.target.modelId), token);
      const model = await modelResponse.json();
      if (String(model.id) !== String(state.target.modelId) || !Array.isArray(model.modelVersions)) throw new Error('Не удалось подтвердить модель.');
      let ids = model.modelVersions.map(v => String(v.id));
      if (state.target.modelVersionId) ids = ids.filter(id => id === String(state.target.modelVersionId));
      if (!ids.length) throw new Error('Версия не принадлежит выбранной модели.');
      state = { ...state, scopeVersionIds: ids, authorPolicyKey: policyKey };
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
      const candidates = data.items;
      const blocklist = await getPromptBlacklist();
      const items = [];
      let ratingUnknownCount = 0;
      let promptMatchCount = 0;
      let promptNotEvaluableCount = 0;
      let promptNoMatchCount = 0;
      const integrityCounts = { ...(state.integrityCounts || {}) };
      const acceptedIds = new Set((await readImages(scope)).map(image => String(image.id)));
      for (const item of candidates) {
        const reason = GalleryPolicy.galleryReason(item, state.scopeVersionIds) || GalleryPolicy.authorReason(item, authors) ||
          (acceptedIds.has(String(item.id)) ? 'Duplicate gallery image' : null);
        const key = reason || 'Confirmed frames';
        integrityCounts[key] = (integrityCounts[key] || 0) + 1;
        if (reason === 'Unknown rating') ratingUnknownCount++;
        if (reason) continue;
        acceptedIds.add(String(item.id));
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
        items.push({ ...item, provenance: { modelId: state.target.modelId, modelVersionIds: item.modelVersionIds,
          postId: item.postId ?? null, source: '/api/v1/images', membershipConfirmed: true } });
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
        promptMatchCount: (state.promptMatchCount || 0) + promptMatchCount,
        promptNotEvaluableCount: (state.promptNotEvaluableCount || 0) + promptNotEvaluableCount,
        promptNoMatchCount: (state.promptNoMatchCount || 0) + promptNoMatchCount,
        integrityCounts,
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

function originalImageUrl(raw) {
  if (!validCdnUrl(raw)) throw new Error('Недопустимый CDN URL');
  const url = new URL(raw);
  url.pathname = url.pathname.replace(/\/(?:width|height)=\d+(?:,[^/]+)*(?=\/)/i, '/original=true')
    .replace(/\/width=\d+$/i, '/original=true');
  for (const key of ['width', 'height', 'quality', 'blur', 'format']) url.searchParams.delete(key);
  if (!/original=true/i.test(url.pathname)) url.searchParams.set('original', 'true');
  return url.href;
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
      const authors = await getAuthorPolicy();
      const rejection = GalleryPolicy.galleryReason(item, state.scopeVersionIds || []) || GalleryPolicy.authorReason(item, authors);
      if (rejection || !item.provenance?.membershipConfirmed) {
        state.failed++;
        state.lastError = `image ${item.id}: ${rejection || 'Unconfirmed gallery image'}`;
      } else if (!validCdnUrl(item.url)) {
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
  if (target.modelVersionId) url.searchParams.set('modelVersionId', String(target.modelVersionId));
  else url.searchParams.set('modelId', String(target.modelId));
  url.searchParams.set('limit', '200');
  url.searchParams.set('sort', 'Newest');
  url.searchParams.set('browsingLevel', '31');
  url.searchParams.set('withMeta', 'true');
  return url.href;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  (async () => {
    const senderTabId = _sender.tab?.id;
    if (message.type === 'remember-tab-target') {
      if (!Number.isInteger(senderTabId) || !message.target?.modelId) throw new Error('Не удалось определить вкладку модели.');
      await chrome.storage.session.set({ [`tab-target:${senderTabId}`]: message.target });
      sendResponse({ ok: true });
      return;
    }
    if (message.type === 'collect-image-id') {
      let target = message.target;
      if (!target && Number.isInteger(senderTabId)) {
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
      const authorPolicyKey = JSON.stringify(await getAuthorPolicy());
      if (state && state.authorPolicyKey !== authorPolicyKey) {
        scanGenerations.set(scope, (scanGenerations.get(scope) || 0) + 1);
        await clearImages(scope);
        state = null;
      }
      if (!state) state = { target, nextPage: firstPage(target), lastPageUrl: null, pagesSeen: [], page: 0, count: 0, done: false, running: false, error: null };
      if (state.done && message.force) {
        scanGenerations.set(scope, (scanGenerations.get(scope) || 0) + 1);
        await clearImages(scope);
        state = { target, nextPage: firstPage(target), lastPageUrl: null, pagesSeen: [], page: 0, count: 0, done: false, running: false, error: null };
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
      if (!Array.isArray(message.items) || message.items.length === 0 || message.items.length > 10000) throw new Error('Список загрузки пуст или превышает предел 10 000 файлов.');
      const candidates = message.items.map(item => {
        if (!item || !/^\d+$/.test(String(item.id)) || typeof item.url !== 'string' || item.url.length > 4096 || !validCdnUrl(item.url) || typeof item.filename !== 'string' || !/^CivitaiGallery\/model-\d+(?:-v\d+)?\/\d{6,}_image-\d+\.(?:png|jpe?g|webp|avif|gif|img)$/i.test(item.filename)) throw new Error('В manifest загрузки есть некорректная запись.');
        return { id: String(item.id), url: item.url, filename: item.filename, browsingLevel: item.browsingLevel, prompt: item.prompt };
      });
      if (JSON.stringify(candidates).length > 4_000_000) throw new Error('Очередь слишком велика для безопасного хранения браузером. Разделите загрузку на меньшие части.');
      const scan = await getState(scope);
      const authors = await getAuthorPolicy();
      if (!scan?.scopeVersionIds?.length || scan.authorPolicyKey !== JSON.stringify(authors)) {
        throw new Error('Политика авторов изменилась. Повторите обход галереи.');
      }
      const verified = new Map((await readImages(scope)).map(image => [String(image.id), image]));
      const blocklist = await getPromptBlacklist();
      const items = [];
      let excludedUnknownRating = 0;
      let excludedPrompt = 0;
      let promptNotEvaluable = 0;
      let promptNoMatch = 0;
      let excludedAuthor = 0;
      let excludedIntegrity = 0;
      const queuedIds = new Set();
      for (const item of candidates) {
        const record = verified.get(item.id);
        if (!record?.provenance?.membershipConfirmed || GalleryPolicy.galleryReason(record, scan.scopeVersionIds) || queuedIds.has(item.id)) {
          excludedIntegrity++;
          continue;
        }
        if (GalleryPolicy.authorReason(record, authors)) {
          excludedAuthor++;
          continue;
        }
        queuedIds.add(item.id);
        if (!KNOWN_RATING_LEVELS.has(record.browsingLevel)) {
          excludedUnknownRating++;
          continue;
        }
        const promptResult = promptFilterResult(record.prompt, blocklist);
        if (promptResult === 'match') {
          excludedPrompt++;
          continue;
        }
        if (promptResult === 'not_evaluable') promptNotEvaluable++;
        else promptNoMatch++;
        items.push({ ...record, id: item.id, url: originalImageUrl(record.url), filename: item.filename });
      }
      if (items.length === 0) throw new Error(`После фильтрации не осталось файлов. Неизвестный рейтинг: ${excludedUnknownRating}, prompt blacklist: ${excludedPrompt}.`);
      const key = downloadStateKey(scope);
      const current = (await chrome.storage.local.get(key))[key];
      if (current && (['queued', 'running'].includes(current.status) || (current.status === 'submitted' && current.downloadIds?.length))) throw new Error('Для этой модели уже есть активная очередь загрузки.');
      downloadGenerations.set(scope, (downloadGenerations.get(scope) || 0) + 1);
      const state = {
        target, items, total: items.length, requested: candidates.length,
        excludedUnknownRating, excludedPrompt, excludedAuthor, excludedIntegrity, promptNotEvaluable, promptNoMatch,
        scopeVersionIds: scan.scopeVersionIds,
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
