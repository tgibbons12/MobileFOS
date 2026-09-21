const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const calls = [];
const context = vm.createContext({
  URL, Headers, Request,
  location: {href: 'https://fos.example/schedule', origin: 'https://fos.example'},
  document: {querySelector: () => ({content:'session-token'})},
  window: {fetch: (...args) => {calls.push(args); return Promise.resolve({ok:true});}},
});
vm.runInContext(fs.readFileSync('static/csrf.js', 'utf8'), context);
context.window.fetch('/settings', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
assert.equal(calls[0][1].headers.get('X-CSRF-Token'), 'session-token');
assert.equal(calls[0][1].headers.get('Content-Type'), 'application/json');
context.window.fetch('https://other.example/api', {method:'POST'});
assert.equal(calls[1][1].headers, undefined);
context.window.fetch('/archive');
assert.equal(calls[2][1].headers, undefined);
context.window.fetch(new Request('https://fos.example/settings', {method:'PUT', headers:{'X-Test':'kept'}}));
assert.equal(calls[3][1].headers.get('X-CSRF-Token'), 'session-token');
assert.equal(calls[3][1].headers.get('X-Test'), 'kept');
console.log('PASS: request token, original headers, Request objects and external-origin isolation');
