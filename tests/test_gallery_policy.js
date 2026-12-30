const assert = require('node:assert/strict');
const fixture = require('./fixtures/gallery-policy.json');
const policy = require('../gallery-policy.js');
const entries = policy.parse(fixture.input);
assert.deepEqual(entries.map(({ kind, value }) => ({ kind, value })), fixture.entries);
const config = policy.config({ entries });
for (const { item, reason } of fixture.cases) {
  assert.equal(policy.galleryReason(item, [42], 7) || policy.authorReason(item, config), reason);
}
assert.equal(policy.authorReason({}, policy.config({ enabled: false })), null);
console.log('Gallery and author policy parity checks passed.');

async function testQueue() {
  const vm = require('node:vm');
  const fs = require('node:fs');
  let listener;
  const store = { authorBlacklist: config };
  const records = fixture.cases.map(c => ({ ...c.item, provenance: { membershipConfirmed: true } }));
  const chrome = {
    runtime: { onMessage: { addListener: fn => { listener = fn; } }, onStartup: { addListener() {} }, onInstalled: { addListener() {} } },
    alarms: { onAlarm: { addListener() {} }, create: async () => {} },
    downloads: { onChanged: { addListener() {} } },
    storage: { local: {
      get: async key => ({ [key]: store[key] }),
      set: async values => Object.assign(store, values),
    } },
  };
  const context = { chrome, GalleryPolicy: policy, URL, AbortController, console, setTimeout, clearTimeout, records, policyKey: JSON.stringify(config) };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync('background.js', 'utf8') + `
    getState = async () => ({ scopeVersionIds: ['42'], authorPolicyKey: policyKey });
    readImages = async () => records;
    getPromptBlacklist = async () => [];
    runDownloadQueue = async () => {};
  `, context);
  const items = records.map((r, i) => ({
    id: String(r.id), url: r.url, filename: `CivitaiGallery/model-1/00000${i + 1}_image-${r.id}.png`,
  }));
  const response = await new Promise(resolve => listener({ type: 'enqueue-downloads', target: { modelId: 1 }, items }, {}, resolve));
  assert.equal(response.ok, true, response.error);
  assert.deepEqual(Array.from(response.state.items, x => x.id), ['3', '7']);
  console.log('Extension enqueue integrity checks passed.');
}
testQueue().catch(error => { console.error(error); process.exitCode = 1; });
