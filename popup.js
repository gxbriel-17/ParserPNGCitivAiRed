const status = document.getElementById('status');
const tokenInput = document.getElementById('token');
const TOKEN_KEY = 'civitaiApiKey';
let currentTarget = null;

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
  if (/^\/images\/\d+/.test(url.pathname)) {
    const response = await chrome.runtime.sendMessage({ type: 'get-tab-target', tabId: tab.id });
    if (response?.target?.modelId) return response.target;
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
  else if (state.done) status.textContent = `Список готов: разрешено ${state.count} изображений из ${state.apiItemsCount || 0}. Неизвестный рейтинг: ${state.ratingUnknownCount || 0}; prompt MATCH: ${state.promptMatchCount || 0}; NO_MATCH: ${state.promptNoMatchCount || 0}; NOT_EVALUABLE: ${state.promptNotEvaluableCount || 0}. Страниц API: ${state.page}.`;
  else status.textContent = `Собрано ${state.count || 0}, обработано страниц API: ${state.page || 0}. Сбор идёт в фоне.`;
}

function showDownloadState(state) {
  if (!state) return;
  if (state.status === 'finished') {
    status.textContent = `Загрузки завершились: успешно ${state.completed}, ошибок ${state.failed}; фильтр исключил рейтингом ${state.excludedUnknownRating || 0}, prompt MATCH ${state.excludedPrompt || 0}; prompt NO_MATCH ${state.promptNoMatch || 0}, NOT_EVALUABLE ${state.promptNotEvaluable || 0}.${state.lastError ? ` Последняя ошибка: ${state.lastError}` : ''}`;
  } else if (state.status === 'cancelled') {
    status.textContent = `Очередь отменена. Уже запущенные загрузки отменены, насколько это позволил Chrome. Успешно начато: ${state.started}.`;
  } else if (state.status === 'submitted') {
    status.textContent = `Все разрешённые файлы переданы Chrome: завершено ${state.completed || 0}/${state.total}, ошибок ${state.failed || 0}; фильтр исключил рейтингом ${state.excludedUnknownRating || 0}, prompt MATCH ${state.excludedPrompt || 0}; prompt NO_MATCH ${state.promptNoMatch || 0}, NOT_EVALUABLE ${state.promptNotEvaluable || 0}. Загрузка продолжается в фоне.`;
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
      const rawRetry = response.headers.get('Retry-After');
      const seconds = Number(rawRetry);
      const dateWait = Date.parse(rawRetry || '') - Date.now();
      const delay = rawRetry && Number.isFinite(seconds) ? seconds * 1000 : rawRetry && Number.isFinite(dateWait) ? Math.max(0, dateWait) : Math.min(8000, 500 * (2 ** attempt)) * (0.8 + Math.random() * 0.4);
      if (attempt < 4) await new Promise(resolve => setTimeout(resolve, Math.min(30000, delay)));
    } catch (error) {
      if (error.status && error.status !== 429 && error.status < 500) throw error;
      lastError = error;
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
    if (!result.state?.done) {
      result = await chrome.runtime.sendMessage({ type: 'start-scan', target: currentTarget });
      if (!result?.ok) throw new Error(result?.error || 'Не удалось продолжить сбор.');
      status.textContent = `Список собирается в фоне: ${result.state?.count || 0} изображений. Вернитесь после завершения.`;
      return;
    }

    const apiResult = await chrome.runtime.sendMessage({ type: 'get-images', target: currentTarget });
    if (!apiResult?.ok) throw new Error(apiResult?.error || 'Не удалось прочитать список изображений.');
    const records = new Map((apiResult.images || []).filter(image => image.url).map(image => [String(image.id), image]));
    const collected = await chrome.runtime.sendMessage({ type: 'get-collected-ids', target: currentTarget });
    if (!collected?.ok) throw new Error(collected?.error || 'Не удалось прочитать ID просмотренных каруселей.');
    const extraIds = (collected.ids || []).filter(id => !records.has(String(id)));
    const errors = [];
    for (let i = 0; i < extraIds.length; i++) {
      status.textContent = `Уточняю ID просмотренных каруселей: ${i + 1}/${extraIds.length}…`;
      try { records.set(String(extraIds[i]), await imageById(extraIds[i], token)); }
      catch (error) { errors.push(`${extraIds[i]}: ${error.message}`); }
    }
    const images = [...records.values()];
    if (!images.length) throw new Error('API не вернул ни одного изображения. Очередь не создана.');
    const modelFolder = `CivitaiGallery/model-${currentTarget.modelId}${currentTarget.modelVersionId ? `-v${currentTarget.modelVersionId}` : ''}`;
    const items = images.map((image, index) => {
      const src = originalUrl(image.url);
      return {
        id: String(image.id),
        url: src,
        filename: `${modelFolder}/${String(index + 1).padStart(6, '0')}_image-${image.id}.${extFromUrl(image.url)}`,
        browsingLevel: image.browsingLevel,
        prompt: image.prompt ?? image.meta?.prompt,
      };
    });
    const queued = await chrome.runtime.sendMessage({ type: 'enqueue-downloads', target: currentTarget, items });
    if (!queued?.ok) throw new Error(queued?.error || 'Не удалось создать очередь загрузки.');
    showDownloadState(queued.state);
    if (errors.length) status.textContent += ` Не удалось разрешить ${errors.length} ID; первый: ${errors[0]}`;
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
    await chrome.runtime.sendMessage({ type: 'cancel-downloads', target: currentTarget });
    await chrome.runtime.sendMessage({ type: 'clear-scan', target: currentTarget });
    status.textContent = 'Очередь отменена, список и прогресс этой модели очищены.';
  } catch (error) { status.textContent = error.message; }
});

refreshState();
