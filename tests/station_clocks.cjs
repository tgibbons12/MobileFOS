const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const context=vm.createContext({Intl,Date,Set,console});
vm.runInContext(fs.readFileSync('static/station_clocks.js','utf8'),context);
function display(value,zone){return context.stationClockDisplay(new Date(value),zone);}
assert.equal(display('2026-07-01T12:00:00Z','America/New_York').time,'08:00');
assert.equal(display('2026-01-01T12:00:00Z','America/New_York').time,'07:00');
assert.equal(display('2026-03-08T06:59:00Z','America/New_York').time,'01:59');
assert.equal(display('2026-03-08T07:00:00Z','America/New_York').time,'03:00');
assert.equal(display('2026-11-01T05:30:00Z','America/New_York').time,'01:30');
assert.equal(display('2026-11-01T06:30:00Z','America/New_York').time,'01:30');
assert.notEqual(display('2026-11-01T05:30:00Z','America/New_York').offset,display('2026-11-01T06:30:00Z','America/New_York').offset);
assert.equal(display('2026-10-18T01:00:00Z','Pacific/Honolulu').dayDifference,-1);
assert.equal(display('2026-10-18T23:00:00Z','Asia/Tokyo').dayDifference,1);
assert.equal(display('2026-10-18T00:00:00Z','UTC').time,'00:00');
assert.equal(display('2026-10-18T12:00:00Z','Asia/Kolkata').time,'17:30');
assert.equal(context.parseStationClockInstant('2026-10-18T12:15').toISOString(),'2026-10-18T12:15:00.000Z');
for(const value of ['2026-02-30T12:00','2026-10-18T25:00','not a date','','2026-10-18T12:00Z'])assert.equal(context.parseStationClockInstant(value),null);
console.log('PASS: station clocks preserve instants across DST, midnight, fractional offsets and invalid dates');

// A clock tick updates text, preserving the focused control and card nodes.
const faces=Object.fromEntries(['.station-clock-time','.station-clock-date','.station-clock-zone','.station-clock-day'].map(key=>[key,{textContent:''}]));
const card={dataset:{timezone:'America/New_York'},querySelector:key=>faces[key]};
const input={value:'pilot is editing'};
context.document={querySelectorAll:()=>[card],getElementById:()=>input,activeElement:input};
vm.runInContext("stationClockInstant=new Date('2026-07-01T12:00:00Z')",context);
context.refreshStationClockFaces();
assert.equal(faces['.station-clock-time'].textContent,'08:00');
assert.equal(input.value,'pilot is editing');
console.log('PASS: clock ticks preserve focused reference inputs and existing card nodes');
