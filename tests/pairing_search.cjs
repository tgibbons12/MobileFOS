const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('server.py', 'utf8');
function section(start, end) { return source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start))); }
let now = 0, id = 0;
const timers = new Map();
const changes = [];
const node = () => ({isConnected: true, children: [], setAttribute(){}, appendChild(child){this.children.push(child);}});
const body = {firstChild: {}, innerHTML: 'existing results'};
let resolveRequest;
let requestUrl;
const context = vm.createContext({
  document: {createElement: node, getElementById: () => body},
  setTimeout: (fn, delay) => { timers.set(++id, {fn, at: now + delay}); return id; },
  clearTimeout: key => timers.delete(key),
  showLoading: () => { throw Error('Search must preserve the input while loading'); },
  fetch: url => { requestUrl = url; return new Promise(resolve => { resolveRequest = resolve; }); },
  encodeURIComponent,
});
vm.runInContext("let _pairingSearchRevision = 0; let _librarySearch = ''; let _libraryDays = ''; let _libraryAq = '', _librarySplitDuty = '', _libraryAirports = [], _libraryQual = ''; let _librarySort = ''; let _librarySortCategory = ''; let _layerSearch = ''; const _libraryPath = {opr:'NAC',base:'PHX',fleet:'320'};", context);
vm.runInContext(section('function _pairingSearchControl(', '\nfunction _criterionField('), context);
vm.runInContext(section('async function libraryShowSequences(', '\nasync function libraryShowSequenceDetail('), context);
vm.runInContext(section('async function layerShowPairings(', '\n// Structurally parallel to libraryShowSequenceDetail'), context);
vm.runInContext(section('function _bidDraftEntry(', '\nfunction _bidDraftPanel('), context);
const match = {opr:'NAC', base:'MIA', fleet:'737/I', seq:'17', days:4};
const award = context._bidDraftEntry(match, '2026-11-29', []);
assert.equal(award.end, '2026-12-02');
assert.equal(context._bidDraftEntry(match, '2026-12-02', [award]), null);
assert.equal(context._bidDraftEntry(match, '2026-11-26', [award]), null);
assert.equal(context._bidDraftEntry(match, '2026-12-03', [award]).end, '2026-12-06');
assert.equal(context._bidDraftEntry(match, '2026-02-30', []), null);
const input = context._pairingSearchControl('', value => changes.push(value)).children[0];
function advance(ms) {
  now += ms;
  for (const [key, timer] of [...timers]) if (timer.at <= now) {timers.delete(key); timer.fn();}
}
input.value = 'L'; input.oninput(); advance(500);
input.value = 'LA'; input.oninput(); advance(500);
input.value = 'LAX'; input.oninput(); advance(699);
assert.deepEqual(changes, []);
advance(1); assert.deepEqual(changes, ['LAX']);
input.value = 'JFK'; input.oninput();
input.onkeydown({key:'Enter', preventDefault(){}}); advance(700);
assert.deepEqual(changes, ['LAX', 'JFK']);
input.oncompositionstart(); input.value = 'SEA'; input.oninput(); advance(1000);
assert.equal(changes.length, 2);
input.oncompositionend(); advance(700); assert.equal(changes.at(-1), 'SEA');
input.value = ''; input.oninput(); advance(700); assert.equal(changes.at(-1), '');
input.value = 'ORD'; input.oninput(); input.isConnected = false; advance(700);
assert.equal(changes.at(-1), ''); input.isConnected = true;

(async () => {
  // Actual search functions must discard results when typing resumes,
  // even before the next debounce fires. Both screens share this behavior.
  for (const search of [() => context.libraryShowSequences('', 'LAX'), () => context.layerShowPairings({id:'1'}, '', 'LAX')]) {
    const pending = search();
    assert.equal(body.innerHTML, 'existing results');
    input.value = 'LAX-J'; input.oninput();
    resolveRequest({ok:true, json:async () => ({pairings:[]})});
    await pending;
    assert.equal(body.innerHTML, 'existing results');
  }
  const pending = context.libraryShowSequences('', 'LAX');
  body.firstChild = {}; // Navigation has replaced the old pane.
  resolveRequest({ok:true, json:async () => []});
  await pending;
  assert.equal(body.innerHTML, 'existing results');
  for (const [sort, expected] of [['-block', '-block'], [undefined, '-block'], ['', '']]) {
    const pendingSort = context.libraryShowSequences(sort, 'LAX');
    assert.equal(vm.runInContext('_librarySort', context), expected);
    assert.equal(requestUrl.includes('sort=-block'), expected === '-block');
    resolveRequest({ok:true, json:async () => []}); await pendingSort;
  }
  const filtered = context.libraryShowSequences('legs', 'LAX', '4');
  assert.match(requestUrl, /sort=legs&q=LAX&days=4/);
  resolveRequest({ok:true, json:async () => []}); await filtered;
  const retained = context.libraryShowSequences(undefined, 'LAX');
  assert.match(requestUrl, /sort=legs&q=LAX&days=4/);
  resolveRequest({ok:true, json:async () => []}); await retained;
  vm.runInContext("_libraryPath.fleet = '737';", context);
  const changedCategory = context.libraryShowSequences(undefined, '');
  assert.equal(vm.runInContext('_librarySort', context), '');
  assert.equal(vm.runInContext('_libraryDays', context), '');
  resolveRequest({ok:true, json:async () => []}); await changedCategory;
  console.log('PASS: debounce, stale responses, retained category sort and category reset');
})().catch(error => { console.error(error); process.exitCode = 1; });
