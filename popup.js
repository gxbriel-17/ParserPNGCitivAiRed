const status = document.getElementById('status');
const tokenInput = document.getElementById('token');
const TOKEN_KEY = 'civitaiApiKey';
let currentTarget = null;
const modelVersionsCache = new Map();

function scopeFor(target) { return `${target.modelId}:${target.modelVersionId || 'all'}`; }
function stateKey(target) { return `scan-state:${scopeFor(target)}`; }
function downloadStateKey(target) { return `download-queue:${scopeFor(target)}`; }

async function activeTarget() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.url) throw new Error('Откройте страницу модели Civitai.');
  const url = new URL(tab.url);
  if (!['civitai.com', 'www.civitai.com', 'civitai.red', 'www.civitai.red'].includes(url.hostname) || url.protocol !== 'https:') {
    throw new Error('Откройте страницу модели на civitai.com или civitai.red.');
  }
  const match = url.pathname.match(/^\/models\/(\d+)/i);
  if (match) {
    const rawVersion = url.searchParams.get('modelVersionId');
    return { modelId: Number(match[1]), modelVersionId: /^\d+$/.test(rawVersion || '') ? Number(rawVersion) : null };
  }

  throw new Error('Откройте страницу модели, из которой хотите скачать галерею.');
}

async function getToken() {
  const token = tokenInput.value.trim() || (await chrome.storage.local.get(TOKEN_KEY))[TOKEN_KEY];
  if (!token) throw new Error('Введите и сохраните Civitai API key.');
  return token;
}

function showState(state) {
  if (!state) { status.textContent = 'Прогресс сбора сохраняется, даже если закрыть это окно.'; return; }
  if (state.error) status.textContent = `Собрано ${state.count || 0}; ошибка: ${state.error}. Нажмите «Посчитать…», чтобы продолжить.`;
  else if (state.done) {
    status.textContent = `Список готов: разрешено ${state.count} из ${state.apiItemsCount || 0}. Автор ЧС: ${state.authorMatchCount || 0}, без автора: ${state.authorMissingCount || 0}, рейтинг: ${state.ratingUnknownCount || 0}, prompt MATCH: ${state.promptMatchCount || 0}. Страниц API: ${state.page}.`;
  } else {
    status.textContent = `Собрано ${state.count || 0}, обработано страниц API: ${state.page || 0}. Сбор идёт в фоне.`;
  }
}

function showDownloadState(state) {
  if (!state) return;
  const filterInfo = `автор ЧС: ${state.excludedAuthor || 0}, без автора: ${state.excludedMissingAuthor || 0}, scope: ${state.excludedScope || 0}, рейтинг: ${state.excludedUnknownRating || 0}, prompt: ${state.excludedPrompt || 0}`;
  if (state.status === 'finished') {
    status.textContent = `Загрузки завершились: успешно ${state.completed}, ошибок ${state.failed}; пропущено (${filterInfo}).${state.lastError ? ` Последняя ошибка: ${state.lastError}` : ''}`;
  } else if (state.status === 'cancelled') {
    status.textContent = `Очередь отменена. Успешно начато: ${state.started}.`;
  } else if (state.status === 'submitted') {
    status.textContent = `Передано Chrome: завершено ${state.completed || 0}/${state.total}, ошибок ${state.failed || 0}; пропущено (${filterInfo}). Загрузка продолжается в фоне.`;
  } else {
    status.textContent = `Подготовка очереди: отправлено ${state.started}/${state.total || state.items?.length || 0}, завершено ${state.completed || 0}, ошибок ${state.failed || 0}. Можно закрыть это окно.`;
  }
}

async function refreshState() {
  try {
    currentTarget = await activeTarget();
    const [scan, download] = await Promise.all([
      chrome.runtime.sendMessage({ type: 'scan-state', target: currentTarget }),
      chrome.runtime.sendMessage({ type: 'download-queue-state', target: currentTarget }),
    ]);
    if (!scan?.ok) throw new Error(scan?.error || 'Не удалось прочитать статус.');
    if (download?.state && ['queued', 'running'].includes(download.state.status)) showDownloadState(download.state);
    else showState(scan.state);
  } catch (error) { status.textContent = error.message; }
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local' || !currentTarget) return;
  const downloadChange = changes[downloadStateKey(currentTarget)];
  const scanChange = changes[stateKey(currentTarget)];
  if (downloadChange?.newValue) showDownloadState(downloadChange.newValue);
  else if (scanChange) showState(scanChange.newValue);
});

document.getElementById('save-token').addEventListener('click', async () => {
  const token = tokenInput.value.trim();
  if (!token) { status.textContent = 'Введите ключ в поле выше.'; return; }
  await chrome.storage.local.set({ [TOKEN_KEY]: token });
  tokenInput.value = '';
  status.textContent = 'Ключ сохранён локально в профиле браузера.';
});

document.getElementById('scan').addEventListener('click', async () => {
  try {
    currentTarget = await activeTarget();
    await getToken();
    const result = await chrome.runtime.sendMessage({ type: 'start-scan', target: currentTarget });
    if (!result?.ok) throw new Error(result?.error || 'Не удалось начать сбор.');
    showState(result.state);
  } catch (error) { status.textContent = error.message; }
});

function originalUrl(raw) {
  const url = new URL(raw);
  if (url.protocol !== 'https:' || url.hostname !== 'image.civitai.com' || url.username || url.password) {
    throw new Error('API вернул недопустимый адрес CDN.');
  }
  url.pathname = url.pathname.replace(/\/(?:width|height)=\d+(?:,[^/]+)*(?=\/)/i, '/original=true');
  url.pathname = url.pathname.replace(/\/width=\d+$/i, '/original=true');
  for (const param of ['width', 'height', 'quality', 'blur', 'format']) url.searchParams.delete(param);
  if (!/original=true/i.test(url.pathname)) url.searchParams.set('original', 'true');
  return url.href;
}

function extFromUrl(raw) {
  return new URL(raw).pathname.match(/\.(png|jpe?g|webp|avif|gif)(?:$|\/)/i)?.[1]?.toLowerCase().replace('jpeg', 'jpg') || 'img';
}

function parseRetryAfterMs(rawRetry) {
  if (!rawRetry) return null;
  const seconds = Number(rawRetry);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds * 1000;
  const dateMs = Date.parse(rawRetry);
  return Number.isFinite(dateMs) ? Math.max(0, dateMs - Date.now()) : null;
}

async function fetchModelVersionIds(modelId, token) {
  const key = String(modelId);
  if (modelVersionsCache.has(key)) return modelVersionsCache.get(key);
  const response = await fetch(`https://civitai.com/api/v1/models/${encodeURIComponent(key)}`, {
    headers: { Authorization: `Bearer ${token}` },
    redirect: 'error',
  });
  if (!response.ok) throw new Error(`Не удалось проверить версии модели ${key}: HTTP ${response.status}`);
  const data = await response.json();
  const ids = (data.modelVersions || []).map(v => v?.id).filter(id => Number.isInteger(id));
  modelVersionsCache.set(key, ids);
  return ids;
}

async function imageById(id, token) {
  const url = new URL('https://civitai.com/api/v1/images');
  url.searchParams.set('imageId', String(id));
  url.searchParams.set('limit', '1');
  url.searchParams.set('browsingLevel', '31');
  url.searchParams.set('withMeta', 'true');
  let lastError;
  for (let attempt = 0; attempt < 5; attempt++) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch(url, { headers: { Authorization: `Bearer ${token}` }, signal: controller.signal, redirect: 'error' });
      if (response.ok) {
        const data = await response.json();
        const image = data.items?.find(item => String(item.id) === String(id) && item.type === 'image');
        if (!image?.url) throw new Error('API не вернул URL изображения');
        return image;
      }
      const error = new Error(`API HTTP ${response.status}`);
      error.status = response.status;
      if (response.status !== 429 && response.status < 500) throw error;
      lastError = error;
      await response.body?.cancel();
      const retryMs = parseRetryAfterMs(response.headers.get('Retry-After'));
      if (retryMs !== null && retryMs > 120000) {
        throw new Error(`API ограничил запросы (Retry-After: ${Math.ceil(retryMs / 1000)} с). Повторите позже.`);
      }
      const delay = retryMs !== null ? retryMs : Math.min(8000, 500 * (2 ** attempt)) * (0.8 + Math.random() * 0.4);
      if (attempt < 4) await new Promise(resolve => setTimeout(resolve, delay));
    } catch (error) {
      if (error.status && error.status !== 429 && error.status < 500) throw error;
      lastError = error;
      if (String(error.message || '').includes('Retry-After:')) throw error;
      if (attempt < 4) await new Promise(resolve => setTimeout(resolve, Math.min(8000, 500 * (2 ** attempt)) * (0.8 + Math.random() * 0.4)));
    } finally { clearTimeout(timeout); }
  }
  throw lastError || new Error('API не ответил после повторов.');
}

document.getElementById('download').addEventListener('click', async () => {
  try {
    currentTarget = await activeTarget();
    const token = await getToken();
    let result = await chrome.runtime.sendMessage({ type: 'scan-state', target: currentTarget });
    if (!result?.ok) throw new Error(result?.error || 'Не удалось прочитать прогресс.');
    if (!result.state?.done || result.state.verificationVersion !== 2) {
      result = await chrome.runtime.sendMessage({ type: 'start-scan', target: currentTarget });
      if (!result?.ok) throw new Error(result?.error || 'Не удалось продолжить сбор.');
      status.textContent = `Список собирается в фоне: ${result.state?.count || 0} изображений. Вернитесь после завершения.`;
      return;
    }

    const apiResult = await chrome.runtime.sendMessage({ type: 'get-images', target: currentTarget });
    if (!apiResult?.ok) throw new Error(apiResult?.error || 'Не удалось прочитать список изображений.');
    const images = (apiResult.images || []).filter(image => image.url && image.source === 'gallery_api_v2');
    if (!images.length) throw new Error('API не вернул ни одного подтверждённого изображения. Очередь не создана.');
    const modelFolder = `CivitaiGallery/model-${currentTarget.modelId}${currentTarget.modelVersionId ? `-v${currentTarget.modelVersionId}` : ''}`;
    const items = images.map(image => {
      const src = originalUrl(image.url);
      return {
        id: String(image.id),
        url: src,
        filename: `${modelFolder}/image-${image.id}.${extFromUrl(image.url)}`,
        browsingLevel: image.browsingLevel,
        prompt: image.prompt ?? image.meta?.prompt,
        username: image.username ?? image.user?.username,
        userId: image.userId ?? image.user?.id,
        postId: image.postId,
        modelVersionIds: image.modelVersionIds,
        source: image.source || 'api',
      };
    });
    const queued = await chrome.runtime.sendMessage({ type: 'enqueue-downloads', target: currentTarget, items });
    if (!queued?.ok) throw new Error(queued?.error || 'Не удалось создать очередь загрузки.');
    showDownloadState(queued.state);
  } catch (error) { status.textContent = error.message; }
});

document.getElementById('cancel-downloads').addEventListener('click', async () => {
  try {
    currentTarget = await activeTarget();
    const result = await chrome.runtime.sendMessage({ type: 'cancel-downloads', target: currentTarget });
    if (!result?.ok) throw new Error(result?.error || 'Не удалось отменить очередь.');
    status.textContent = 'Очередь отменена.';
  } catch (error) { status.textContent = error.message; }
});

document.getElementById('clear').addEventListener('click', async () => {
  try {
    currentTarget = await activeTarget();
    const cancelRes = await chrome.runtime.sendMessage({ type: 'cancel-downloads', target: currentTarget });
    if (!cancelRes?.ok) throw new Error(cancelRes?.error || 'Не удалось отменить очередь загрузки.');
    const clearRes = await chrome.runtime.sendMessage({ type: 'clear-scan', target: currentTarget });
    if (!clearRes?.ok) throw new Error(clearRes?.error || 'Не удалось очистить список.');
    status.textContent = 'Очередь отменена, список и прогресс этой модели очищены.';
  } catch (error) { status.textContent = error.message; }
});

// --- Author Blacklist Editor ---
const authorSummary = document.getElementById('author-bl-summary');
const authorEnabled = document.getElementById('author-bl-enabled');
const authorUnknownPolicy = document.getElementById('author-unknown-policy');
const authorBulk = document.getElementById('author-bulk');
const authorSearch = document.getElementById('author-search');
const authorListEl = document.getElementById('author-list');
const authorFileInput = document.getElementById('author-import-file');
let authorState = { authors: [], enabled: true, unknownAuthorPolicy: 'skip' };

function renderAuthorBlacklist() {
  authorSummary.textContent = `Чёрный список авторов (${authorState.authors.length})`;
  authorEnabled.checked = authorState.enabled !== false;
  authorUnknownPolicy.value = authorState.unknownAuthorPolicy || 'skip';
  const query = authorSearch.value.trim().toLowerCase();
  const visible = query ? authorState.authors.filter(a => a.includes(query)) : authorState.authors;
  authorListEl.innerHTML = '';
  for (const entry of visible) {
    const row = document.createElement('div');
    row.className = 'author-item';
    const span = document.createElement('span');
    span.textContent = entry;
    const btn = document.createElement('button');
    btn.textContent = '✕';
    btn.addEventListener('click', async () => {
      const next = authorState.authors.filter(a => a !== entry);
      await saveAuthorBlacklist({ ...authorState, authors: next });
    });
    row.append(span, btn);
    authorListEl.append(row);
  }
}

async function loadAuthorBlacklist() {
  try {
    const res = await chrome.runtime.sendMessage({ type: 'get-author-blacklist' });
    if (!res?.ok) throw new Error(res?.error || 'Не удалось загрузить чёрный список авторов.');
    authorState = res.config;
    renderAuthorBlacklist();
  } catch (error) { status.textContent = error.message; }
}

async function saveAuthorBlacklist(nextConfig) {
  try {
    const res = await chrome.runtime.sendMessage({ type: 'set-author-blacklist', config: nextConfig });
    if (!res?.ok) throw new Error(res?.error || 'Не удалось сохранить чёрный список авторов.');
    authorState = res.config;
    renderAuthorBlacklist();
  } catch (error) { status.textContent = error.message; }
}

document.getElementById('author-add').addEventListener('click', async () => {
  const entries = window.CivitaiGalleryPolicy.parseAuthorEntries(authorBulk.value);
  if (!entries.length) { status.textContent = 'Не найдено корректных имён, ссылок или ID авторов.'; return; }
  const merged = [...new Set([...authorState.authors, ...entries])];
  authorBulk.value = '';
  await saveAuthorBlacklist({ ...authorState, authors: merged });
  status.textContent = `Список авторов обновлён: ${merged.length} записей.`;
});

authorEnabled.addEventListener('change', () => saveAuthorBlacklist({ ...authorState, enabled: authorEnabled.checked }));
authorUnknownPolicy.addEventListener('change', () => saveAuthorBlacklist({ ...authorState, unknownAuthorPolicy: authorUnknownPolicy.value }));
authorSearch.addEventListener('input', renderAuthorBlacklist);

document.getElementById('author-import').addEventListener('click', () => authorFileInput.click());
authorFileInput.addEventListener('change', async () => {
  const file = authorFileInput.files?.[0];
  authorFileInput.value = '';
  if (!file) return;
  try {
    const text = await file.text();
    let entries = [];
    try {
      const parsed = JSON.parse(text);
      const list = Array.isArray(parsed) ? parsed : Array.isArray(parsed?.authors) ? parsed.authors : [];
      entries = window.CivitaiGalleryPolicy.parseAuthorEntries(list.join(' '));
    } catch (_) {
      entries = window.CivitaiGalleryPolicy.parseAuthorEntries(text);
    }
    const merged = [...new Set([...authorState.authors, ...entries])];
    await saveAuthorBlacklist({ ...authorState, authors: merged });
    status.textContent = `Импортировано авторов: ${entries.length} (всего ${merged.length}).`;
  } catch (error) { status.textContent = `Ошибка импорта: ${error.message}`; }
});

document.getElementById('author-export').addEventListener('click', () => {
  const payload = JSON.stringify({ authors: authorState.authors }, null, 2);
  const blob = new Blob([payload], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'author_blocklist.json';
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

refreshState();
loadAuthorBlacklist();
