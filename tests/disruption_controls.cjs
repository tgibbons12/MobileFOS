const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
class Element {
  constructor(tag){this.tagName=tag;this.children=[];this.style={};this.attrs={};}
  appendChild(child){this.children.push(child);return child;}
  setAttribute(key,value){this.attrs[key]=value;}
  replaceChildren(...children){this.children=children;}
  set innerHTML(value){this.children=[];}
  querySelectorAll(selector){return this.children.flatMap(child=>[...(selector==='button.doc-row'&&child.tagName==='button'&&child.className==='doc-row'||selector==='.rh-detail'&&child.className==='rh-detail'?[child]:[]),...child.querySelectorAll(selector)]);}
}
const root=new Element('div');
const all=()=>{const walk=node=>[node,...node.children.flatMap(walk)];return walk(root);};
const byId=id=>id==='recovery-body'?root:all().find(node=>node.id===id);
const source=fs.readFileSync('server.py','utf8');
const requests=[],pending=[];let deferred=false,reply,toast='';
const timers=new Map();let timerId=0;
const context=vm.createContext({
  document:{createElement:tag=>new Element(tag),getElementById:byId,createTextNode:text=>Object.assign(new Element('text'),{textContent:text})},
  showView(){},showToast(message){toast=message;},showLoading(node){node.innerHTML='';},encodeURIComponent,
  setTimeout(fn){timers.set(++timerId,fn);return timerId;},clearTimeout(id){timers.delete(id);},
  fetch(url,options){requests.push(JSON.parse(options.body));return deferred?new Promise(resolve=>pending.push(resolve)):Promise.resolve(reply);},
});
vm.runInContext(source.slice(source.indexOf('let _recSeq ='),source.indexOf('const _DDMMMYY_MONTHS')),context);
const response=data=>({ok:true,status:200,text:async()=>JSON.stringify(data)});
const option=number=>({index:0,flight_number:number,origin:'PHX',destination:'MIA',dep_local:'1100',arr_local:'1400',legs_today:1,fdp_used:4,fdp_cap:13,after_rest:true,rest_hours:33.5});
const sample={seq:'1234',station:'PHX',avail_local:'1230',day_number:1,legs_today:1,block_today:2,domicile:'SFO',trail:[],at_home:false,include:['SAN'],include_missing:['SAN'],options:{planned:null,same_day:[],after_rest:[]},route_home:null};
(async()=>{
  vm.runInContext(`openRecovery({seq:'1234',duty_days:[{duty_day:1,legs:[{flight_number:'100',origin:'SFO',destination:'PHX'}]}]},{duty_day:1},0,null,'1230');`,context);
  const include=byId('rec-include');assert.ok(include);
  include.value='SAN, MIA';include.oninput();
  assert.equal(context.recoveryPayload().include,'SAN, MIA');
  reply=response(sample);await context.submitRecovery();
  assert.equal(requests[0].include,'SAN, MIA');
  const search=byId('rec-flight-search'),sort=byId('rec-flight-sort');assert.ok(search);assert.ok(sort);
  deferred=true;search.value='old';search.oninput();
  const oldRequest=context.loadRecoveryFlights();assert.equal(requests.at(-1).options_only,true);
  search.value='new';search.oninput(); // Invalidates the old result before the debounce fires.
  pending.shift()(response({...sample,options:{planned:null,same_day:[],after_rest:[option('OLD')]}}));
  await oldRequest;
  assert.equal(all().some(node=>(node.textContent||'').includes('OLD')),false);
  const freshRequest=context.loadRecoveryFlights();
  pending.shift()(response({...sample,options:{planned:null,same_day:[],after_rest:[option('NEW')]}}));
  await freshRequest;
  assert.equal(byId('rec-flight-search'),search,'Search input must survive result updates');
  assert.equal(search.value,'new');assert.equal(requests.at(-1).flight_search,'new');
  assert.equal(requests.at(-1).include,'SAN, MIA');
  assert.ok(all().some(node=>(node.textContent||'').startsWith('Start a new duty day')));
  deferred=false;reply=response(sample);sort.value='flight';sort.onchange();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests.at(-1).flight_sort,'flight');
  const held={...option('HELD'),after_rest:false,legal:false,cci_delay_minutes:150,
    recovery_warnings:['Connection hold exceeds planning limit']};
  reply=response({...sample,options:{planned:null,same_day:[held],after_rest:[]}});
  await context.loadRecoveryStep();
  assert.ok(all().some(node=>(node.textContent||'').includes('Warning: Connection hold')));
  const heldButton=all().find(node=>node.tagName==='button'&&node.className==='doc-row'
    &&node.children[0]?.children[0]?.textContent?.includes('HELD'));
  assert.ok(heldButton,'A warned flight must remain selectable');
  reply=response(sample);heldButton.onclick();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests.at(-1).picks[0].cci_delay_minutes,150);
  const longHold={...held,flight_number:'LONG',cci_delay_minutes:181};
  reply=response({...sample,options:{planned:null,same_day:[held,longHold],after_rest:[]}});
  await context.loadRecoveryStep();
  const disclosure=all().find(node=>node.tagName==='details'&&node.children[0]?.textContent==='Holds over 3 hours · 1 flight');
  assert.ok(disclosure);
  assert.ok(!disclosure.open);
  const longButton=disclosure.children.find(node=>node.tagName==='button');
  assert.ok(longButton,'Long holds remain selectable after expanding');
  reply=response(sample);longButton.onclick();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests.at(-1).picks.at(-1).cci_delay_minutes,181);
  for(const [id,extra] of [['rec-reviewed',{checked:true}],['rec-accept-btn',{}],['rec-accept-note',{}]]){
    root.appendChild(Object.assign(new Element('div'),{id},extra));
  }
  vm.runInContext('_recStep.at_home=true; _recPicks=[{index:0,after_rest:true}];',context);
  reply={ok:false,status:409,text:async()=>JSON.stringify({error:'test-only rejection'})};
  await context.acceptRecoverySteps();
  assert.equal(requests.at(-1).include,'SAN, MIA');
  assert.equal(toast,'');
  console.log('PASS: Include payload, first-day flight controls, full-pool search request, preserved input, stale-result isolation, sort and acceptance payload');
})().catch(error=>{console.error(error);process.exitCode=1;});
