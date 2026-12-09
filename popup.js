const status = document.getElementById('status');
const tokenInput = document.getElementById('token');
const TOKEN_KEY = 'civitaiApiKey';
let currentTarget = null;

function scopeFor(target) { return `${target.modelId}:${target.modelVersionId || 'all'}`; }
function stateKey(target) { return `scan-state:${scopeFor(target)}`; }
function listKey(target) { return `image-ids:${scopeFor(target)}`; }

async function activeTarget() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.url) throw new Error('Откройте страницу модели Civitai.');
  const url = new URL(tab.url);
  const match = url.pathname.match(/\/models\/(\d+)/i);
  if (match) {
    const target = { modelId: Number(match[1]), modelVersionId: Number(url.searchParams.get('modelVersionId')) || null };
    await chrome.storage.local.set({ activeModelTarget: target });
    return target;
  }
  if (/\/images\/\d+/.test(url.pathname)) {
    const target = (await chrome.storage.local.get('activeModelTarget')).activeModelTarget;
    if (target?.modelId) return target;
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
  else if (state.done) status.textContent = `Сбор завершён: ${state.count} изображений, ${state.page} страниц API.`;
  else status.textContent = `Собрано ${state.count || 0}, обработано страниц API: ${state.page || 0}. Сбор продолжается в фоне.`;
}

async function refreshState() {
  try {
    currentTarget = await activeTarget();
    const response = await chrome.runtime.sendMessage({ type: 'scan-state', target: currentTarget });
    if (!response?.ok) throw new Error(response?.error || 'Не удалось прочитать статус.');
    showState(response.state);
  } catch (error) { status.textContent = error.message; }
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local' || !currentTarget || !changes[stateKey(currentTarget)]) return;
  showState(changes[stateKey(currentTarget)].newValue);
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
  const previousPath = url.pathname;
  url.pathname = url.pathname.replace(/\/(?:width|height)=\d+(?:,[^/]+)*(?=\/)/i, '/original=true');
  url.pathname = url.pathname.replace(/\/width=\d+$/i, '/original=true');
  for (const param of ['width', 'height', 'quality', 'blur', 'format']) url.searchParams.delete(param);
  if (url.pathname === previousPath && !/original=true/i.test(url.pathname)) url.searchParams.set('original', 'true');
  return url.href;
}

function extFrom(type, url) {
  const mime = type?.split(';')[0]?.trim().toLowerCase();
  const byMime = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp', 'image/avif': 'avif', 'image/gif': 'gif' };
  return byMime[mime] || new URL(url).pathname.match(/\.(png|jpe?g|webp|avif)(?:$|\/)/i)?.[1]?.toLowerCase().replace('jpeg', 'jpg') || 'img';
}

async function imageById(id, token) {
  const url = new URL('https://civitai.com/api/v1/images');
  url.searchParams.set('imageId', String(id));
  url.searchParams.set('limit', '1');
  const response = await fetch(url, { headers: { Authorization: `Bearer ${token}` } });
  if (!response.ok) throw new Error(`API HTTP ${response.status}`);
  const data = await response.json();
  const image = data.items?.find(item => String(item.id) === String(id) && item.type === 'image');
  if (!image?.url) throw new Error('API не вернул URL изображения');
  return image;
}

async function fetchImageWithRetry(url) {
  let lastError;
  for (let attempt = 0; attempt < 4; attempt++) {
    try {
      const response = await fetch(url);
      if (response.ok) return response;
      const error = new Error(`CDN HTTP ${response.status}`);
      if (response.status !== 429 && response.status < 500) throw error;
      lastError = error;
    } catch (error) {
      if (/CDN HTTP 4\d\d/.test(error.message) && !/429/.test(error.message)) throw error;
      lastError = error;
    }
    await new Promise(resolve => setTimeout(resolve, Math.min(5000, 500 * (2 ** attempt))));
  }
  throw lastError || new Error('CDN failed after retries');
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
      status.textContent = `Сбор продолжается в фоне: ${result.state?.count || 0} изображений. Закройте это окно и вернитесь позже; ZIP станет доступен после завершения.`;
      return;
    }

    const apiResult = await chrome.runtime.sendMessage({ type: 'get-images', target: currentTarget });
    if (!apiResult?.ok) throw new Error(apiResult?.error || 'Не удалось прочитать список изображений.');
    const records = new Map((apiResult.images || []).map(image => [String(image.id), image]));
    const stored = await chrome.storage.local.get(listKey(currentTarget));
    const extraIds = (stored[listKey(currentTarget)] || []).filter(id => !records.has(String(id)));
    for (let i = 0; i < extraIds.length; i++) {
      status.textContent = `Добавляю ${i + 1}/${extraIds.length} просмотренных ID карусели…`;
      try { records.set(String(extraIds[i]), await imageById(extraIds[i], token)); } catch (_) {}
    }
    const images = [...records.values()];
    if (!images.length) throw new Error('API не вернул изображений. ZIP не создан.');

    const files = new Array(images.length);
    const errors = [];
    let nextIndex = 0;
    let completed = 0;
    async function worker() {
      while (true) {
        const index = nextIndex++;
        if (index >= images.length) return;
        const image = images[index];
        try {
          const src = originalUrl(image.url);
          const response = await fetchImageWithRetry(src);
          const blob = await response.blob();
          if (!blob.type.startsWith('image/') || blob.size < 2048) throw new Error('Ответ не похож на полноразмерное изображение');
          files[index] = { name: `${String(index + 1).padStart(4, '0')}_image-${image.id}.${extFrom(blob.type, src)}`, blob };
        } catch (error) { errors.push(`${image.id}: ${error.message}`); }
        completed++;
        status.textContent = `Загружаю оригиналы параллельно: ${completed}/${images.length}…`;
      }
    }
    await Promise.all(Array.from({ length: Math.min(5, images.length) }, worker));
    const validFiles = files.filter(Boolean);
    if (!validFiles.length) throw new Error(`Не удалось получить оригиналы. ${errors[0] || ''}`);
    status.textContent = `Упаковываю ${validFiles.length} файлов в ZIP…`;
    const zip = await ZipStore.make(validFiles);
    const objectUrl = URL.createObjectURL(zip);
    await chrome.downloads.download({ url: objectUrl, filename: `civitai-model-${currentTarget.modelId}${currentTarget.modelVersionId ? `-v${currentTarget.modelVersionId}` : ''}.zip`, conflictAction: 'uniquify', saveAs: false });
    setTimeout(() => URL.revokeObjectURL(objectUrl), 60000);
    status.textContent = `ZIP скачан: ${validFiles.length}/${images.length}.${errors.length ? ` Ошибок ${errors.length}; первая: ${errors[0]}` : ''}`;
  } catch (error) { status.textContent = error.message; }
});

document.getElementById('clear').addEventListener('click', async () => {
  try {
    currentTarget = await activeTarget();
    await chrome.runtime.sendMessage({ type: 'clear-scan', target: currentTarget });
    await chrome.storage.local.remove(listKey(currentTarget));
    status.textContent = 'Список и прогресс этой модели очищены.';
  } catch (error) { status.textContent = error.message; }
});

refreshState();
