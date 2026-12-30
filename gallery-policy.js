/* Portable author policy and gallery membership rules. */
(function (root) {
  const hosts = new Set(['civitai.com', 'www.civitai.com', 'civitai.red', 'www.civitai.red']);
  function entry(raw) {
    const source = String(raw).trim();
    let value = source;
    if (value.includes('://')) {
      const url = new URL(value);
      const match = url.pathname.match(/^\/user\/([A-Za-z0-9_-]+)\/?$/i);
      if (url.protocol !== 'https:' || !hosts.has(url.host.toLowerCase()) || !match) throw new Error('Некорректная ссылка автора');
      value = match[1];
    }
    if (!/^[A-Za-z0-9_-]+$/.test(value)) throw new Error('Некорректный автор');
    return { kind: /^\d+$/.test(value) ? 'id' : 'username', value: value.toLowerCase(), source };
  }
  function parse(text) {
    text = String(text).trim();
    if (!text) return [];
    let values;
    if (/^[{[]/.test(text)) {
      const data = JSON.parse(text);
      values = Array.isArray(data) ? data : data.entries;
      if (!Array.isArray(values)) throw new Error('Некорректный список авторов');
      values = values.map(v => {
        if (typeof v !== 'object' || v === null) return entry(v);
        const parsed = entry(v.value);
        if (v.kind !== parsed.kind) throw new Error('Некорректный тип автора');
        return { ...parsed, source: String(v.source || parsed.source) };
      });
    } else values = text.split(/[,;\n\r]+/).filter(v => v.trim()).map(entry);
    return [...new Map(values.map(v => [v.kind + ':' + v.value, v])).values()];
  }
  function config(raw = {}) {
    if (!raw || typeof raw !== 'object' || (raw.version ?? 1) !== 1 ||
        typeof (raw.enabled ?? true) !== 'boolean' || typeof (raw.allow_unknown ?? false) !== 'boolean') throw new Error('Некорректная политика авторов');
    return { version: 1, enabled: raw.enabled ?? true, allow_unknown: raw.allow_unknown ?? false,
      entries: parse(JSON.stringify({ entries: raw.entries ?? [] })) };
  }
  function creator(item) {
    const name = item.username || item.user?.username || item.creator?.username;
    const id = item.userId || item.creatorId || item.user?.id || item.creator?.id;
    return [name ? String(name).trim() : null, id != null && /^\d+$/.test(String(id)) ? String(id) : null];
  }
  function authorReason(item, cfg) {
    if (!cfg.enabled) return null;
    const [name, id] = creator(item);
    const names = cfg.entries.filter(e => e.kind === 'username').map(e => e.value);
    const ids = cfg.entries.filter(e => e.kind === 'id').map(e => e.value);
    if ((name && names.includes(name.toLowerCase())) || (id && ids.includes(id))) return 'Author blocked';
    if (!cfg.allow_unknown && ((!name && !id) || (names.length && !name) || (ids.length && !id))) return 'Unknown author';
    return null;
  }
  function galleryReason(item, versions, postId = null) {
    if (!item || !/^\d+$/.test(String(item.id ?? '')) || !item.url || item.type !== 'image') return 'Incomplete gallery metadata';
    if (postId !== null && String(item.postId ?? '') !== String(postId)) return 'Invalid postId';
    if (!/^\d+$/.test(String(item.postId ?? ''))) return 'Incomplete gallery metadata';
    if (!['1', '2', '4', '8', '16'].includes(String(item.browsingLevel ?? item.nsfwLevel))) return 'Unknown rating';
    if (!Array.isArray(item.modelVersionIds) || !item.modelVersionIds.length) return 'Incomplete gallery metadata';
    if (!item.modelVersionIds.some(id => versions.map(String).includes(String(id)))) return 'Gallery scope mismatch';
    return null;
  }
  const api = { entry, parse, config, creator, authorReason, galleryReason };
  root.GalleryPolicy = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(globalThis);
