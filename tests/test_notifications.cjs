// Exercise the real service worker handlers without sending a notification.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

async function click(url, windows) {
  const handlers = {};
  const calls = [];
  let notification;
  const self = {
    location: new URL('https://example.invalid/'),
    addEventListener(name, handler) { handlers[name] = handler; },
    registration: {
      async showNotification(title, options) { notification = options; },
    },
    clients: {
      async matchAll() { return windows; },
      async openWindow(target) { calls.push(target); },
    },
  };
  vm.runInNewContext(readFileSync(join(__dirname, '../web/sw.js'), 'utf8'), { self, URL });
  let pending;
  const waitUntil = (work) => { pending = work; };
  handlers.push({ data: { json: () => ({ url }) }, waitUntil });
  await pending;
  handlers.notificationclick({ notification: { ...notification, close() {} }, waitUntil });
  await pending;
  return calls;
}

test('daily notifications open all dates in a new window', async () => {
  assert.deepEqual(await click('/?all=1', []), ['/?all=1']);
  assert.deepEqual(await click('/', []), ['/']);
  assert.deepEqual(await click('https://example.org/', []), ['/']);
});

test('navigate an existing window before focusing it, or open one if it closed', async () => {
  const events = [];
  const client = {
    url: 'https://example.invalid/',
    async navigate(target) { events.push(target); return this; },
    async focus() { events.push('focused'); },
  };
  assert.deepEqual(await click('/?all=1', [client]), []);
  assert.deepEqual(events, ['/?all=1', 'focused']);
  client.navigate = async () => { throw new Error('closed'); };
  assert.deepEqual(await click('/?all=1', [client]), ['/?all=1']);
});
