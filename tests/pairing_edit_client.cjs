const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('server.py','utf8');
function section(start,end){return source.slice(source.indexOf(start),source.indexOf(end,source.indexOf(start)));}
let removed=false, refreshed=false, toast='', response;
const message={textContent:''};
const context=vm.createContext({
  fetch:async()=>response,
  showToast:value=>{toast=value;},
  myTripShowDetail:async()=>{refreshed=true;},
  encodeURIComponent,
  form:{querySelector:()=>message,remove:()=>{removed=true;}},
});
vm.runInContext('let _legEditFormOpen = form;',context);
vm.runInContext(section('async function readJson(', '\n// The pilot builds'),context);
vm.runInContext(section('async function resolveLegEdit(', '\n// ---------------------------------------------------------------------'),context);
(async()=>{
  response={ok:false,status:500,statusText:'Internal Server Error',text:async()=>'<h1>Internal Server Error</h1>'};
  assert.equal(await context.resolveLegEdit('123*','confirm'),false);
  assert.match(message.textContent,/Server returned 500/);
  assert.equal(removed,false); assert.equal(refreshed,false); assert.equal(toast,'');
  response={ok:false,status:409,text:async()=>JSON.stringify({error:'Edit is no longer available'})};
  assert.equal(await context.resolveLegEdit('123*','confirm'),false);
  assert.equal(message.textContent,'Edit is no longer available');
  response={ok:true,status:200,text:async()=>'{}'};
  assert.equal(await context.resolveLegEdit('123*','confirm'),true);
  assert.equal(removed,true); assert.equal(refreshed,true); assert.equal(toast,'Pairing updated · recorded flights retained');
  console.log('PASS: failed edits remain open, HTML errors are readable, success alone refreshes');
})().catch(error=>{console.error(error);process.exitCode=1;});
