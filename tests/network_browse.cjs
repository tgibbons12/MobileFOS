const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
class Element{
  constructor(tag='div'){this.tagName=tag.toUpperCase();this.children=[];this.attributes={};this.value='';this.textContent='';this.disabled=false;}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=[...children];}
  setAttribute(key,value){this.attributes[key]=value;}
  get options(){return this.children;}
}
const nodes=Object.fromEntries(['network-results','network-status','network-pages','network-pages-top','network-recent'].map(id=>[id,new Element()]));
const controls=Object.fromEntries(['origin','destination','flight','operator','eqp','division','departure_from','departure_to','sort'].map(key=>[key,new Element(['operator','eqp','division','sort'].includes(key)?'select':'input')]));
for(const key of ['operator','eqp','division','sort'])controls[key].append(Object.assign(new Element('option'),{value:''}));
nodes['network-filters']={elements:{namedItem:key=>controls[key]}};
const requests=[];
const context=vm.createContext({
  console,URLSearchParams,sessionStorage:{setItem(){throw new Error('Storage denied');}},
  document:{getElementById:id=>nodes[id],createElement:tag=>new Element(tag),querySelector:selector=>controls[selector.match(/name="([^"]+)"/)[1]],querySelectorAll:()=>nodes['network-results'].children.filter(node=>node.tagName==='BUTTON')},
  fetch:url=>new Promise(resolve=>requests.push({url,resolve})),clearTimeout(){},
});
vm.runInContext(fs.readFileSync('static/network.js','utf8'),context);
assert.equal(context.networkClock('0605'),'06:05');
assert.equal(context.networkClock('24:00'),'—');
assert.equal(context.networkDuration('0539'),'5h 39m');
assert.equal(context.networkDuration('2500'),'25h 00m');
assert.equal(context.networkDuration('1265'),'—');
const flight={operator:'NAC',flight:'123',origin:'MIA',destination:'LAX',departure:'0600',arrival:'0900',fleet:'320/D',eqp:'320',division:'D',aircraft:'321E',block:'0600'};
const result=(results=[flight],total=1,page=0)=>({ok:true,json:async()=>({operator:['NAC'],fleet:['320/D'],eqp:['320'],division:['D'],total,page,results})});
(async()=>{
  controls.origin.value='mia';
  const first=context.searchNetwork();
  assert.match(requests[0].url,/origin=MIA/);
  context.invalidateNetworkResults();
  requests[0].resolve(result());await first;
  assert.equal(nodes['network-results'].children.length,0,'stale response must not render');
  const current=context.searchNetwork(); requests[1].resolve(result());await current;
  assert.equal(nodes['network-results'].children.length,1);
  assert.equal(nodes['network-results'].attributes['aria-busy'],'false');
  assert.equal(nodes['network-recent'].children.length,3,'recent search survives denied storage');
  context.invalidateNetworkResults();
  assert.equal(nodes['network-results'].children[0].disabled,true,'old rows disabled while typing');
  const error=context.searchNetwork();requests[2].resolve({ok:false,json:async()=>({error:'Timetable unavailable'})});await error;
  assert.equal(nodes['network-status'].textContent,'Timetable unavailable');
  assert.equal(nodes['network-results'].children[0].textContent,'Try again');
  assert.equal(nodes['network-results'].attributes['aria-busy'],'false');
  const empty=context.searchNetwork();requests[3].resolve(result([],0));await empty;
  assert.match(nodes['network-status'].textContent,/No flights/);
  assert.equal(nodes['network-results'].children[0].className,'network-empty');
  context.paintNetworkPages({total:250,page:0});
  assert.equal(nodes['network-pages-top'].children[0].disabled,true);
  assert.equal(nodes['network-pages-top'].children[1].disabled,false);
  context.paintNetworkPages({total:250,page:2});
  assert.equal(nodes['network-pages'].children[1].disabled,true);
  console.log('PASS: route formatting, stale responses, loading rows, storage denial, retries, empty states and pagination');
})().catch(error=>{console.error(error);process.exitCode=1;});
