const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function event() { return { addListener() {} }; }
const mockStorageLocal = {};
const chrome = {
  runtime: { onMessage: event(), onStartup: event(), onInstalled: event(), getURL: value => value },
  alarms: { onAlarm: event(), create: async () => {}, clear: async () => {} },
  downloads: { onChanged: event() },
  storage: {
    local: {
      get: async keys => {
        if (keys === null) return { ...mockStorageLocal };
        const arr = Array.isArray(keys) ? keys : [keys];
        const out = {};
        for (const k of arr) if (Object.hasOwn(mockStorageLocal, k)) out[k] = mockStorageLocal[k];
        return out;
      },
      set: async obj => { Object.assign(mockStorageLocal, obj); },
      remove: async k => { delete mockStorageLocal[k]; },
    },
    session: { get: async () => ({}), set: async () => {} },
  },
};
const context = { chrome, console, URL, AbortController, setTimeout, clearTimeout, fetch: async () => ({ ok: true, json: async () => [] }) };
vm.createContext(context);
vm.runInContext(fs.readFileSync('gallery-policy.js', 'utf8'), context);
context.importScripts = () => {};
const source = fs.readFileSync('background.js', 'utf8') +
  '\nglobalThis.testPromptFilterResult = promptFilterResult;' +
  '\nglobalThis.testAuthorFilterResult = (item, list, cfg) => CivitaiGalleryPolicy.authorFilterResult(item, list, cfg);' +
  '\nglobalThis.testGetAuthorConfig = getAuthorConfig;' +
  '\nglobalThis.testRetryAfterMs = retryAfterMs;';
vm.runInContext(source, context, { filename: 'background.js' });

const terms = JSON.parse(fs.readFileSync('CivitAI_Image_grabber_upstream/prompt_blocklist.json', 'utf8'));
const check = prompt => context.testPromptFilterResult(prompt, terms);

assert.equal(check('female portrait'), 'no_match');
assert.equal(check('1girl, portrait'), 'no_match');
assert.equal(check('1boy, solo'), 'match');
assert.equal(check('need_buzz, anime'), 'match');
assert.equal(check('1girl\nNegative prompt: futanari'), 'no_match');
assert.equal(check('male gaze, 1girl'), 'no_match');
assert.equal(check(''), 'not_evaluable');

const fixtures = JSON.parse(fs.readFileSync('tests/fixtures/gallery-policy.json', 'utf8'));
for (const c of fixtures.author_cases) {
  const actual = context.testAuthorFilterResult(c.item, c.blocked, {
    enabled: true,
    unknownAuthorPolicy: c.unknown_author_policy || 'skip',
  });
  assert.equal(actual, c.expected, `author_case failed: ${c.name}`);
}

for (const c of fixtures.scope_cases) {
  const actual = context.CivitaiGalleryPolicy.itemMatchesGalleryScope(c.item, c.target);
  assert.equal(actual.ok, c.expected_ok, `scope_case failed: ${c.name} (${actual.reason})`);
}

// Retry-After parsing (seconds + HTTP-date)
assert.equal(context.testRetryAfterMs('45'), 45000);
const futureDate = new Date(Date.now() + 10000).toUTCString();
assert.ok(context.testRetryAfterMs(futureDate) >= 8000);

// Corrupt author config must throw instead of silently returning empty
(async () => {
  mockStorageLocal.authorBlacklist = { authors: 'not-an-array' };
  await assert.rejects(() => context.testGetAuthorConfig(), /Invalid/i);
  delete mockStorageLocal.authorBlacklist;
  console.log('Extension prompt, author, scope, and Retry-After policy checks passed.');
})().catch(err => {
  console.error(err);
  process.exit(1);
});
