const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function event() { return { addListener() {} }; }
const chrome = {
  runtime: { onMessage: event(), onStartup: event(), onInstalled: event(), getURL: value => value },
  alarms: { onAlarm: event() },
  downloads: { onChanged: event() },
};
const context = { chrome, console, URL, AbortController, setTimeout, clearTimeout, fetch: async () => ({ ok: true, json: async () => [] }) };
vm.createContext(context);
const source = fs.readFileSync('background.js', 'utf8') +
  '\nglobalThis.testPromptFilterResult = promptFilterResult;\nglobalThis.testAuthorFilterResult = authorFilterResult;';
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

const checkAuthor = (item, list) => context.testAuthorFilterResult(item, list);
assert.equal(checkAuthor({ username: 'GoodArtist' }, ['badartist', '12345']), 'missing_author');
assert.equal(checkAuthor({ username: 'GoodArtist', userId: 777 }, ['badartist', '12345']), 'no_match');
assert.equal(checkAuthor({ userId: 777 }, ['badartist']), 'missing_author');
assert.equal(checkAuthor({ username: 'BadArtist' }, ['badartist', '12345']), 'match');
assert.equal(checkAuthor({ userId: 12345 }, ['badartist', '12345']), 'match');
assert.equal(checkAuthor({ id: 99 }, ['badartist']), 'missing_author');
assert.equal(checkAuthor({ id: 99 }, []), 'no_match');
console.log('Extension prompt and author policy checks passed.');
