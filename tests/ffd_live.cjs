const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('server.py','utf8');
let poll, signed = [], activations = 0, cache = {fit_for_duty:false};
const tabs = [{kind:'release',meta:{fitForDuty:false}}];
const elements = {
  'ffd-badge':{classList:{remove:value=>assert.equal(value,'inactive')}},
  'allcommands-ffd-banner':{style:{}},
  'pdf-view':{classList:{contains:()=>true}},
  'motlog-view':{classList:{contains:()=>false}}
};
let state = {fit_for_duty:true,ffd_signed_at:'2026-10-27T10:00:00Z',ffd_signed_by:'ACARS EMP 263540'};
let requests = 0;
const ctx = vm.createContext({
 LEG_ID:123, JSON,
 document:{hidden:false,getElementById:id=>elements[id],querySelector:()=>null},
 setInterval:(callback,delay)=>{poll=callback;assert.equal(delay,10000);},
 fetch:async()=>{requests++;return {ok:true,json:async()=>state};},
 _applySignedRow:(...args)=>signed.push(args),
 _getReleaseCache:()=>cache,_setReleaseCache:data=>{cache=data;},
 _pdfTabs:tabs,_activePdfTab:'rel:rls',_pdfTabIndex:()=>0,
 activatePdfTab:async()=>{activations++;},showMotLog:async()=>{}
});
const start=source.indexOf('let _aircraftCompletionKey = null;');
vm.runInContext(source.slice(start,source.indexOf('async function showMotLog',start)),ctx);
(async()=>{
 await poll();
 assert.deepEqual(signed[0],['ffd','ACARS EMP 263540',state.ffd_signed_at]);
 assert.equal(cache.fit_for_duty,true);
 assert.equal(tabs[0].meta.fitForDuty,true);
 assert.equal(elements['allcommands-ffd-banner'].style.display,'none');
 await poll();assert.equal(signed.length,1);assert.equal(activations,1);
 ctx.document.hidden=true;await poll();assert.equal(requests,2);
 console.log('Live FFD receipt refresh checks passed');
})().catch(error=>{console.error(error);process.exit(1);});
