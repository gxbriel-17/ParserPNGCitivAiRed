(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.CivitaiGalleryPolicy = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  const ALLOWED_PROFILE_HOSTS = new Set(['civitai.com', 'www.civitai.com', 'civitai.red', 'www.civitai.red']);

  function normalizeAuthorEntry(raw) {
    const text = String(raw || '').trim();
    if (!text) return null;
    if (text.includes('://') || /^(?:civitai\.com|civitai\.red)\//i.test(text)) {
      const candidate = text.includes('://') ? text : `https://${text}`;
      try {
        const parsed = new URL(candidate);
        if (!ALLOWED_PROFILE_HOSTS.has(parsed.hostname.toLowerCase())) return null;
        const match = parsed.pathname.match(/^\/user\/([^/?#]+)/i);
        if (match && match[1]) return match[1].trim().toLowerCase();
      } catch (_) {
        return null;
      }
      return null;
    }
    const clean = text.replace(/^@+/, '').trim();
    if (!clean || /\s/.test(clean)) return null;
    return clean.toLowerCase();
  }

  function parseAuthorEntries(rawText) {
    const tokens = String(rawText || '').trim().split(/[\s,;]+/).filter(Boolean);
    const seen = new Set();
    const out = [];
    for (const token of tokens) {
      const norm = normalizeAuthorEntry(token);
      if (norm && !seen.has(norm)) {
        seen.add(norm);
        out.push(norm);
      }
    }
    return out;
  }

  function extractItemAuthor(item) {
    const rawUser = item?.username ?? item?.user?.username;
    const username = typeof rawUser === 'string' && rawUser.trim() ? rawUser.trim().toLowerCase() : null;
    const rawId = item?.userId ?? item?.user?.id;
    const userId = (rawId !== null && rawId !== undefined && typeof rawId !== 'boolean' && /^\d+$/.test(String(rawId).trim()))
      ? String(rawId).trim()
      : null;
    return { username, userId };
  }

  function authorFilterResult(item, blockedAuthors, options = {}) {
    const enabled = options.enabled !== false;
    const unknownPolicy = options.unknownAuthorPolicy || 'skip';
    if (!enabled) return 'no_match';
    const blocked = new Set((Array.isArray(blockedAuthors) ? blockedAuthors : []).map(normalizeAuthorEntry).filter(Boolean));
    if (blocked.size === 0) return 'no_match';
    const { username, userId } = extractItemAuthor(item);
    if (!username && !userId) {
      return unknownPolicy === 'skip' ? 'missing_author' : 'no_match';
    }
    if ((username && blocked.has(username)) || (userId && blocked.has(userId))) {
      return 'match';
    }
    return 'no_match';
  }

  function itemMatchesGalleryScope(item, target = {}) {
    if (target.expectedPostId !== undefined && target.expectedPostId !== null) {
      const itemPost = item?.postId;
      if (itemPost === undefined || itemPost === null || String(itemPost) !== String(target.expectedPostId)) {
        return { ok: false, reason: 'Invalid carousel postId' };
      }
    }
    const rawMvids = item?.modelVersionIds;
    const itemMvids = new Set();
    if (Array.isArray(rawMvids)) {
      for (const v of rawMvids) {
        if (v !== null && v !== undefined && /^\d+$/.test(String(v))) itemMvids.add(String(v));
      }
    } else if (item?.modelVersionId !== null && item?.modelVersionId !== undefined && /^\d+$/.test(String(item.modelVersionId))) {
      itemMvids.add(String(item.modelVersionId));
    }

    if (target.modelVersionId !== undefined && target.modelVersionId !== null) {
      const vid = String(target.modelVersionId);
      if (itemMvids.size === 0) return { ok: false, reason: 'Missing modelVersionIds' };
      if (!itemMvids.has(vid)) return { ok: false, reason: 'Wrong modelVersionId' };
      return { ok: true, reason: 'ok' };
    }

    if (target.modelId !== undefined && target.modelId !== null && Array.isArray(target.knownVersionIds) && target.knownVersionIds.length > 0) {
      const allowed = new Set(target.knownVersionIds.map(v => String(v)).filter(v => /^\d+$/.test(v)));
      if (allowed.size > 0) {
        if (itemMvids.size === 0) return { ok: false, reason: 'Missing modelVersionIds' };
        let overlap = false;
        for (const v of itemMvids) {
          if (allowed.has(v)) { overlap = true; break; }
        }
        if (!overlap) return { ok: false, reason: 'Wrong modelId' };
      }
    }
    return { ok: true, reason: 'ok' };
  }

  return {
    normalizeAuthorEntry,
    parseAuthorEntries,
    extractItemAuthor,
    authorFilterResult,
    itemMatchesGalleryScope,
  };
});
