// Renders the takeoff scenario preview the way the Release view does, so the
// departure point, its taxiways and the row it lands on are checked without a
// browser. The field that regressed was the departure point: an intersection
// result used to render as the bare runway and then take the full-length row.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert/strict');

const source = fs.readFileSync('server.py', 'utf8');
const script = source.slice(source.indexOf('  function tkoGroup(title, rows){'),
                            source.indexOf('  async function refresh(request, value){'));

const element = () => ({
  textContent: '', className: '', style: {}, children: [], hidden: true,
  replaceChildren() { this.children = []; },
  append(...items) { this.children.push(...items); },
});
const preview = element();
const sandbox = { preview, document: { createElement: element } };
vm.createContext(sandbox);
vm.runInContext(script, sandbox);

// Flatten the rendered tree to the text it shows, so assertions read like the
// card rather than like the DOM.
const text = (node, out = []) => {
  if (typeof node === 'string') { out.push(node); return out; }
  if (node && node.textContent) out.push(node.textContent);
  for (const child of (node && node.children) || []) text(child, out);
  return out;
};
const find = (node, cls, out = []) => {
  if (node && node.className === cls) out.push(node);
  for (const child of (node && node.children) || []) find(child, cls, out);
  return out;
};

const base = {
  airport: 'KMIA', runway: '08R', registration: 'N804YK', tora_ft: 9190,
  weight_lb: 147900, limit_lb: 160100, limit_code: 'CLIMB',
  v1: 148, vr: 148, v2: 154, vref40: 143, flaps: '1', thrust: 'D-TO2',
  assumed_temp_c: 38, bleeds: 'ON', anti_ice: 'OFF', wind: '110/09',
  oat_c: 27, qnh: '30.08', condition: 'DRY', stop_margin_ft: 1042,
};
const intersections = [
  { runway: '08R', taxiway: 'L2', tora_ft: 9190 },
  { runway: '08R', taxiway: 'M2', tora_ft: 9190 },
  { runway: '08R', taxiway: 'L3', tora_ft: 8422 },
];

// --- an intersection result -------------------------------------------------
preview.replaceChildren();
sandbox.renderScenario({
  scenario: { ...base, intersection_identifier: '08RX', taxiway: 'L2' },
  intersections, full_lengths: { '08R': 10486 },
});
let shown = text(preview);
assert(shown.includes('KMIA 08RX'), 'names the intersection, not the bare runway');
assert(shown.includes('via L2 · M2'), 'lists every taxiway reaching that point');
assert(shown.includes('9,190 ft'), 'shows the length used');
assert(shown.includes('of 10,486 ft available'), 'shows it against the full runway');
assert(shown.some(line => line.includes('keeps the plan')),
       'states that the full-length row is left alone');
assert(shown.includes('12,200 lb'), 'computes the weight margin');
assert(shown.includes('1,042 ft'), 'carries the stop margin');
assert(shown.includes('38 °C'), 'shows the assumed temperature');
assert.equal(preview.hidden, false, 'reveals the card');
// The bar should be proportional, not decorative.
const fill = find(preview, 'tko-bar')[0].children[0];
assert.equal(fill.style.width, (9190 / 10486 * 100) + '%');

// --- a full-length result ---------------------------------------------------
preview.replaceChildren();
sandbox.renderScenario({
  scenario: { ...base, tora_ft: 10486, intersection_identifier: null, taxiway: null },
  intersections, full_lengths: { '08R': 10486 },
});
shown = text(preview);
assert(shown.includes('KMIA 08R'), 'names the runway');
assert(!shown.some(line => line.startsWith('via ')), 'no taxiway line at full length');
assert(shown.some(line => line.includes('This is the full-length runway.')),
       'says plainly that this is the full length');
assert(!shown.some(line => line.includes('of 10,486 ft available')),
       'does not compare the full runway against itself');

// --- absent optional fields are omitted, not shown blank --------------------
preview.replaceChildren();
sandbox.renderScenario({
  scenario: { ...base, intersection_identifier: '08RX', taxiway: 'L2',
              vref40: null, stop_margin_ft: null, assumed_temp_c: null },
  intersections, full_lengths: {},
});
shown = text(preview);
assert(!shown.includes('VREF40'), 'drops VREF40 when the paste has none');
assert(!shown.includes('Stop margin'), 'drops the stop margin when absent');
assert(shown.includes('None'), 'full thrust reads None rather than blank');
assert.equal(find(preview, 'tko-bar').length, 0, 'no bar without a known full length');

// --- a weight at the limit is flagged --------------------------------------
preview.replaceChildren();
sandbox.renderScenario({
  scenario: { ...base, intersection_identifier: '08RX', taxiway: 'L2', weight_lb: 160100 },
  intersections, full_lengths: { '08R': 10486 },
});
assert.equal(find(preview, 'tko-tight').length, 1, 'zero margin is marked');

console.log('PASS: scenario preview names the intersection, measures it against the '
            + 'full runway, states the row it lands on, and omits absent fields');
