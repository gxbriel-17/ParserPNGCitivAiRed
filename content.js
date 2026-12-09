(() => {
  if (window.__civitaiImageIdCollector) return;
  window.__civitaiImageIdCollector = true;

  const modelTarget = () => {
    const m = location.pathname.match(/\/models\/(\d+)/i);
    if (!m) return null;
    return { modelId: Number(m[1]), modelVersionId: Number(new URL(location.href).searchParams.get('modelVersionId')) || null };
  };
  const targetKey = target => `image-ids:${target.modelId}:${target.modelVersionId || 'all'}`;

  async function rememberTarget(target) {
    if (target) await chrome.storage.local.set({ activeModelTarget: target });
  }

  async function addImageId(id, target) {
    if (!/^\d+$/.test(String(id))) return;
    const saved = await chrome.storage.local.get('activeModelTarget');
    const context = target || saved.activeModelTarget;
    if (!context?.modelId) return;
    const key = targetKey(context);
    const data = await chrome.storage.local.get(key);
    const ids = new Set(data[key] || []);
    ids.add(String(id));
    await chrome.storage.local.set({ [key]: [...ids] });
  }

  function collectLinks() {
    const target = modelTarget();
    if (!target) return;
    rememberTarget(target);
    document.querySelectorAll('a[href]').forEach(anchor => {
      const match = new URL(anchor.href, location.href).pathname.match(/^\/images\/(\d+)/i);
      if (match) addImageId(match[1], target);
    });
  }

  function captureCurrentRoute() {
    const target = modelTarget();
    if (target) {
      rememberTarget(target);
      collectLinks();
      return;
    }
    const match = location.pathname.match(/^\/images\/(\d+)/i);
    if (match) addImageId(match[1]);
  }

  document.addEventListener('click', event => {
    const anchor = event.target.closest?.('a[href]');
    if (!anchor) return;
    const match = new URL(anchor.href, location.href).pathname.match(/^\/images\/(\d+)/i);
    if (match) addImageId(match[1], modelTarget());
  }, true);

  const observer = new MutationObserver(collectLinks);
  observer.observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ['href'] });
  let lastRoute = '';
  setInterval(() => {
    const route = location.pathname + location.search;
    if (route !== lastRoute) {
      lastRoute = route;
      captureCurrentRoute();
    } else if (/\/models\//.test(route)) collectLinks();
  }, 700);
  captureCurrentRoute();
})();
