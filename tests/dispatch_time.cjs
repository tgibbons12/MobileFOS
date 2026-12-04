const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../server.py'), 'utf8');
const prefill = source.slice(source.indexOf('async function prefillSimbriefGen(){'), source.indexOf('let _aeroSuggestion = null;'));

async function check(estimate, sequenceEstimate, expected, standalone = false) {
  const elements = {};
  const context = {
    document: {getElementById(id) {return elements[id] ||= {value: '', textContent: ''};}},
    localStorage: {getItem() {return '';}},
    setSbgenBusy() {}, _sbgenPoll: 0,
    LEG_EST_OUT: estimate, LEG_SCHED_OUT: '06:10',
    LEG_FLEET_TYPE_ICAO: 'A319', LEG_EQUIPMENT_TYPE: '', LEG_FLEET_TYPE: '319W',
    LEG_FLIGHT_NUMBER: '3189', LEG_TAIL_NUMBER: standalone ? 'N326PJ' : '', LEG_SEQ: standalone ? '' : '549186',
    LEG_DISPATCH_AIRLINE: standalone ? 'AAL' : '', LEG_DEP_DATE: standalone ? '11/28/26' : '',
    LEG_ROUTE: standalone ? 'DCT TEST' : '',
    mmddyyToISO(value) {assert.equal(value, '11/28/26'); return '2026-11-28';},
    localDateISO() {return '2026-10-27';},
    LEG_ORIGIN: 'MSP', LEG_DESTINATION: 'PHL', LEG_ORIGIN_ICAO: 'KMSP', LEG_DESTINATION_ICAO: 'KPHL',
    todayZuluISO() {return '2026-10-28';},
    fetch: async url => url.startsWith('/pbs/') ? {
      ok: true, json: async () => ({duty_days: [{legs: [{flight_number: '3189',
        origin_icao: 'KMSP', destination_icao: 'KPHL', dep_local: '0610', est_out: sequenceEstimate}]}]})
    } : {ok: true, json: async () => ({tz: "America/Chicago"})},
  };
  vm.createContext(context);
  vm.runInContext(prefill, context);
  await context.prefillSimbriefGen();
  assert.equal(elements['sbgen-time'].value, expected);
  assert.equal(context.LEG_SCHED_OUT, '06:10');
  assert.equal(elements['sbgen-date'].value, standalone ? '2026-11-28' : '2026-10-27');
  if(standalone){
    assert.equal(elements['sbgen-airline'].value, 'AAL');
    assert.equal(elements['sbgen-reg'].value, 'N326PJ');
    assert.equal(elements['sbgen-route'].value, 'DCT TEST');
  }
}
(async () => {
  await check('1200', '', '12:00');
  await check('', '1200', '12:00');
  await check('09:51', '12:00', '12:00');
  await check('', '', '06:10');
  await check('', '', '06:10', true);
  console.log('SimBrief dispatch-time prefill checks passed');
})().catch(error => {console.error(error); process.exitCode = 1;});
