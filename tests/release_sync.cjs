const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('server.py', 'utf8');
function section(start, end) {
  const i = source.indexOf(start);
  assert(i >= 0, start);
  return source.slice(i, source.indexOf(end, i));
}
let responses = [], requests = [], rendered = [], toast = '';
let poll;
const elements = {'ov-release-state': {textContent:''},
  'pdf-view': {classList:{contains:()=>true}}};
const context = vm.createContext({
  LEG_ID:123, Date, Uint8Array, String, JSON, Error,
  setInterval:callback=>{poll=callback;},
  atob:s=>Buffer.from(s,'base64').toString('binary'),
  fetch:async(url, options)=>{requests.push(JSON.parse(options.body)); return responses.shift();},
  document:{visibilityState:'visible',getElementById:id=>elements[id] || null, addEventListener:()=>{}},
  window:{addEventListener:()=>{}},
  showToast:s=>{toast=s;}, _savePdfTabs:()=>{}, renderPdfTabs:()=>{},
  _pdfTabIndex:key=>vm.runInContext(`_pdfTabs.findIndex(t=>t.key===${JSON.stringify(key)})`,context),
  activatePdfTab:async key=>{rendered.push(key);}, closePdfView:()=>{},
  _applyCommandAvailability:()=>{},
});
vm.runInContext('let _ofpRefreshBusy=false;let _pdfTabs=[];let _activePdfTab=null;',context);
vm.runInContext(section('let _releaseCache = null;', 'if(window.pdfjsLib)'),context);
const b64 = s=>Buffer.from(s).toString('base64');
const original={generated_at:'2026-10-15T16:00:00Z',generation:1,fit_for_duty:true,
  filename:'flight-RLS.pdf',rls_pdf_b64:b64('old'),wb_pdf_b64:b64('old wb')};
const updated={...original,generated_at:'2026-10-15T17:00:00Z',generation:2,
  rls_pdf_b64:b64('new'),wb_pdf_b64:b64('new wb')};
const response=data=>({ok:true,status:200,json:async()=>data});
function seed(){
  context.original=original;
  vm.runInContext(`_setReleaseCache(original);_releaseLastCheck=0;
    _pdfTabs=[{key:'rel:rls',kind:'release',label:'Release',bytes:b64ToBytes(original.rls_pdf_b64)},
      {key:'rel:wb',kind:'release',label:'W&B',bytes:b64ToBytes(original.wb_pdf_b64)},
      {key:'company:1',kind:'company',label:'Manual',bytes:new Uint8Array([42])}];
    _activePdfTab='rel:wb';`,context);
  requests=[]; rendered=[];
}
(async()=>{
  seed(); responses=[response(updated),response(updated)];
  poll();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(vm.runInContext('_getReleaseCache().generation',context),2);
  assert.equal(vm.runInContext('_pdfTabs.length',context),3);
  assert.equal(vm.runInContext('String.fromCharCode(..._pdfTabs[1].bytes)',context),'new wb');
  assert.deepEqual(rendered,['rel:wb']);
  assert(requests.every(r=>r.cached_only && !r.force));
  assert.equal(requests[0].metadata_only,true);
  seed(); responses=[response(updated),response(updated)];
  await context.syncReleaseDocs(true);
  assert.equal(vm.runInContext('_getReleaseCache().generation',context),2);
  assert.deepEqual(requests,[{cached_only:true, metadata_only:true}, {cached_only:true}]);
  assert.equal(toast, 'Documents synced');
  seed();responses=[{ok:false,status:503}];
  await context.syncReleaseDocs();
  assert.equal(vm.runInContext('_getReleaseCache().generation',context),1);
  assert.equal(vm.runInContext('_pdfTabs.length',context),3);
  seed();responses=[{ok:false,status:404}];
  await context.syncReleaseDocs();
  assert.equal(vm.runInContext('_getReleaseCache()',context),null);
  assert.equal(vm.runInContext('_pdfTabs.length',context),1); // company manual survives
  seed();
  let unblock;
  const delayed = new Promise(resolve=>{unblock=resolve;});
  responses=[{ok:true,status:200,json:()=>delayed},response(original)];
  const syncing = context.syncReleaseDocs();
  await Promise.resolve();
  await context._replaceReleaseDocs(updated);
  unblock(original);
  await syncing;
  assert.equal(vm.runInContext('_getReleaseCache().generation',context),2);
  assert(!source.includes('>Regenerate OFP docs</button>'));
  assert(source.includes("window.addEventListener('pageshow', () => syncReleaseDocs())"));
  console.log('PASS: manual and background sync open the saved release and refresh PDF tabs');
})().catch(e=>{console.error(e);process.exit(1);});
