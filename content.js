(() => {
  if (window.__civitaiImageIdCollectorV2) return;
  window.__civitaiImageIdCollectorV2 = true;

  const seen = new Set();
  const roots = new Set();
  let scanTimer = 0;
  let lastRoute = '';

  const EXCLUDED_SELECTOR = 'aside, nav, header, footer, [data-testid*="recommend" i], [data-testid*="related" i], [aria-label*="related" i], [class*="Related" i], [class*="Similar" i]';
  const GALLERY_SELECTORS = [
    '[data-testid*="gallery" i]',
    '[data-testid*="model-images" i]',
    '[aria-label*="Gallery" i]',
    'section[id*="gallery" i]',
  ];

  function modelTarget() {
    const match = location.pathname.match(/^\/models\/(\d+)/i);
    if (!match) return null;
    const version = new URL(location.href).searchParams.get('modelVersionId');
    return { modelId: Number(match[1]), modelVersionId: /^\d+$/.test(version || '') ? Number(version) : null };
  }

  function send(message) {
    chrome.runtime.sendMessage(message).catch(error => console.warn('Civitai collector:', error));
  }

  function rememberTarget(target) {
    if (target) send({ type: 'remember-tab-target', target });
  }

  function isInsideGallery(node) {
    if (!(node instanceof Element)) return false;
    if (node.closest(EXCLUDED_SELECTOR)) return false;
    for (const selector of GALLERY_SELECTORS) {
      if (node.closest(selector)) return true;
    }
    const main = node.closest('main');
    if (main && node.closest('a[href^="/images/"]')) {
      // Only accept links inside main if a gallery section exists or the main grid holds image cards.
      for (const selector of GALLERY_SELECTORS) {
        if (main.querySelector(selector)) return false;
      }
      return Boolean(node.closest('[class*="grid" i], [class*="masonry" i], [role="list"]'));
    }
    return false;
  }

  function recordImageId(id, target, extra = {}) {
    const normalized = String(id);
    if (!/^\d+$/.test(normalized)) return;
    const key = `${target?.modelId || 'image-page'}:${target?.modelVersionId || 'all'}:${normalized}`;
    if (seen.has(key)) return;
    seen.add(key);
    send({ type: 'collect-image-id', id: normalized, target, ...extra });
  }

  function inspectAnchor(anchor, target) {
    if (!(anchor instanceof HTMLAnchorElement)) return;
    if (!isInsideGallery(anchor)) return;
    try {
      const url = new URL(anchor.getAttribute('href'), location.href);
      if (url.origin !== location.origin) return;
      const match = url.pathname.match(/^\/images\/(\d+)/i);
      if (match) recordImageId(match[1], target);
    } catch (_) {
      // Ignore malformed page links.
    }
  }

  function inspectRoot(root, target) {
    if (!target) return;
    if (root instanceof HTMLAnchorElement) inspectAnchor(root, target);
    if (root.querySelectorAll) {
      for (const anchor of root.querySelectorAll('a[href*="/images/"]')) inspectAnchor(anchor, target);
    }
  }

  function scheduleRoots() {
    if (scanTimer) return;
    scanTimer = window.setTimeout(() => {
      scanTimer = 0;
      const target = modelTarget();
      if (!target) { roots.clear(); return; }
      for (const root of roots) inspectRoot(root, target);
      roots.clear();
    }, 120);
  }

  const observer = new MutationObserver(mutations => {
    for (const mutation of mutations) {
      if (mutation.type === 'attributes') roots.add(mutation.target);
      for (const node of mutation.addedNodes || []) roots.add(node);
    }
    if (roots.size) scheduleRoots();
  });
  observer.observe(document.documentElement, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ['href'],
  });

  function captureRoute() {
    const route = location.pathname + location.search;
    if (route === lastRoute) return;
    lastRoute = route;
    const target = modelTarget();
    if (target) {
      rememberTarget(target);
      inspectRoot(document, target);
      return;
    }
    // On /images/<id> do not bind blindly to a stale tab target; let background/popup verify scope via API.
    const imageMatch = location.pathname.match(/^\/images\/(\d+)/i);
    if (imageMatch) recordImageId(imageMatch[1], null, { fromImagePage: true });
  }

  document.addEventListener('click', event => {
    const anchor = event.target.closest?.('a[href]');
    const target = modelTarget();
    if (anchor && target) inspectAnchor(anchor, target);
  }, true);

  let lastSearch = location.pathname + location.search;
  window.setInterval(() => {
    const route = location.pathname + location.search;
    if (route !== lastSearch) {
      lastSearch = route;
      captureRoute();
    }
  }, 500);
  captureRoute();
})();
