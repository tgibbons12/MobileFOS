const assert = require('node:assert/strict');
const sentToken = options => {
  const headers = options && options.headers;
  if (!headers) return undefined;
  return typeof headers.get === 'function' ? headers.get('X-CSRF-Token') : headers['X-CSRF-Token'];
};
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/csrf.js', 'utf8');

// --- token attachment, unchanged behaviour ---------------------------------
const calls = [];
const meta = {content: 'session-token'};
const fields = [];
const context = vm.createContext({
  URL, Headers, Request,
  location: {href: 'https://fos.example/schedule', origin: 'https://fos.example'},
  document: {querySelector: () => meta, querySelectorAll: () => fields},
  window: {fetch: (...args) => {calls.push(args); return Promise.resolve({ok: true, status: 200});}},
});
vm.runInContext(source, context);

(async () => {
  await context.window.fetch('/settings', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
  assert.equal(calls[0][1].headers.get('X-CSRF-Token'), 'session-token');
  assert.equal(calls[0][1].headers.get('Content-Type'), 'application/json');
  await context.window.fetch('https://other.example/api', {method: 'POST'});
  assert.equal(calls[1][1].headers, undefined, 'no token leaves this origin');
  await context.window.fetch('/archive');
  assert.equal(calls[2][1].headers, undefined, 'GET is untouched');
  await context.window.fetch(new Request('https://fos.example/settings', {method: 'PUT', headers: {'X-Test': 'kept'}}));
  assert.equal(calls[3][1].headers.get('X-CSRF-Token'), 'session-token');
  assert.equal(calls[3][1].headers.get('X-Test'), 'kept');

  // --- a rotated session is retried, not surfaced -------------------------
  // The session cookie lapses, remember-me re-authenticates, and the server
  // mints a new token while the page still holds the old one. That used to
  // fail every mutation until the pilot reloaded by hand.
  const stale = {content: 'old-token'};
  const forms = [{value: 'old-token'}];
  const seen = [];
  const rotated = vm.createContext({
    URL, Headers, Request,
    location: {href: 'https://fos.example/fos/1', origin: 'https://fos.example'},
    document: {querySelector: () => stale, querySelectorAll: () => forms},
    window: {
      fetch: (input, options = {}) => {
        const url = String(input instanceof Request ? input.url : input);
        seen.push([url, sentToken(options)]);
        if (url.endsWith('/csrf-token')) {
          return Promise.resolve({ok: true, status: 200, json: async () => ({token: 'fresh-token'})});
        }
        const sent = sentToken(options);
        if (sent !== 'fresh-token') {
          return Promise.resolve({
            ok: false, status: 403,
            clone: () => ({json: async () => ({error: 'Your session changed or expired. Reload the page and try again.'})}),
            json: async () => ({error: 'Your session changed or expired. Reload the page and try again.'}),
          });
        }
        return Promise.resolve({ok: true, status: 200});
      },
    },
  });
  vm.runInContext(source, rotated);
  const healed = await rotated.window.fetch('/fos/1/release', {method: 'POST', body: '{}'});
  assert.equal(healed.status, 200, 'the retry succeeds, so the pilot sees no error');
  assert.deepEqual(seen.map(entry => entry[0]), ['/fos/1/release', '/csrf-token', '/fos/1/release']);
  assert.equal(seen[0][1], 'old-token', 'first attempt used the stale token');
  assert.equal(seen[2][1], 'fresh-token', 'retry used the refreshed token');
  assert.equal(stale.content, 'fresh-token', 'the meta tag is updated for later calls');
  assert.equal(forms[0].value, 'fresh-token', 'server-rendered forms are updated too');

  // --- a real 403 is NOT retried forever ----------------------------------
  const denials = [];
  const denied = vm.createContext({
    URL, Headers, Request,
    location: {href: 'https://fos.example/fos/1', origin: 'https://fos.example'},
    document: {querySelector: () => ({content: 'tok'}), querySelectorAll: () => []},
    window: {
      fetch: (input, options = {}) => {
        const url = String(input instanceof Request ? input.url : input);
        denials.push(url);
        if (url.endsWith('/csrf-token')) {
          // Token has not changed — nothing to retry with.
          return Promise.resolve({ok: true, status: 200, json: async () => ({token: 'tok'})});
        }
        return Promise.resolve({
          ok: false, status: 403,
          clone: () => ({json: async () => ({error: 'Your session changed or expired. Reload the page and try again.'})}),
          json: async () => ({error: 'Your session changed or expired. Reload the page and try again.'}),
        });
      },
    },
  });
  vm.runInContext(source, denied);
  const refused = await denied.window.fetch('/fos/1/release', {method: 'POST'});
  assert.equal(refused.status, 403, 'an unchanged token surfaces the 403');
  assert.deepEqual(denials, ['/fos/1/release', '/csrf-token'], 'exactly one refresh attempt, no loop');

  // --- a non-CSRF 403 is passed straight through --------------------------
  const other = [];
  const forbidden = vm.createContext({
    URL, Headers, Request,
    location: {href: 'https://fos.example/fos/1', origin: 'https://fos.example'},
    document: {querySelector: () => ({content: 'tok'}), querySelectorAll: () => []},
    window: {
      fetch: (input) => {
        other.push(String(input instanceof Request ? input.url : input));
        return Promise.resolve({
          ok: false, status: 403,
          clone: () => ({json: async () => ({error: 'Admins only.'})}),
          json: async () => ({error: 'Admins only.'}),
        });
      },
    },
  });
  vm.runInContext(source, forbidden);
  const admin = await forbidden.window.fetch('/admin/wipe', {method: 'POST'});
  assert.equal(admin.status, 403);
  assert.deepEqual(other, ['/admin/wipe'], 'no token refresh for an authorization 403');

  console.log('PASS: request token, original headers, Request objects, external-origin '
              + 'isolation, rotated-session retry, no retry loop, and non-CSRF 403 passthrough');
})();
