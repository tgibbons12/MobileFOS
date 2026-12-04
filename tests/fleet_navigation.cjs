const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('server.py','utf8');
const start=source.indexOf('let _fleetOperator =');
const end=source.indexOf("document.addEventListener('keydown', event => {",start);
const requests=[], rendered=[], aircraft=[];
let restoredFocus=0;
const closer={focus(){}};
const nodes={
  'fleet-results':{innerHTML:''},'fleet-search':{value:''},
  'aircraft-modal':{hidden:true,querySelector(){return closer;}},
  'aircraft-modal-detail':{innerHTML:''},
  'fleet-lightbox':{hidden:true,querySelector(){return closer;}},
  'fleet-lightbox-image':{removeAttribute(){}},
};
const context=vm.createContext({
  LEG_FLEET_OPERATOR:'NAC',URLSearchParams,console,
  clearTimeout(){},setTimeout(){return 1;},
  document:{activeElement:{isConnected:true,focus(){restoredFocus++;}},body:{classList:{add(){},remove(){}}},getElementById:id=>nodes[id],querySelectorAll:()=>[]},
  fetch:url=>new Promise(resolve=>requests.push({url,resolve})),
});
vm.runInContext(source.slice(start,end),context);
context.renderFleetResults=(items,mode,fleet)=>rendered.push({items,mode,fleet});
context.renderAircraftDetail=data=>aircraft.push(data);
const response=data=>({ok:true,json:async()=>data});
(async()=>{
  const older=context.loadFleetDirectory();
  context.queueFleetSearch();
  requests[0].resolve(response({items:['old NAC']}));await older;
  assert.equal(rendered.length,0,'typing invalidates a previous request before debounce');
  const first=context.loadFleetDirectory();
  const second=context.loadFleetDirectory();
  requests[2].resolve(response({items:['latest EMY']}));await second;
  requests[1].resolve(response({items:['stale NAC']}));await first;
  assert.deepEqual(rendered.map(row=>row.items),[['latest EMY']]);
  nodes['fleet-search'].value='N9001B';
  vm.runInContext('_fleetDirectoryReady=true;_fleetTypeCode="319S";',context);
  context.initFleetDirectory();
  assert.match(requests[3].url,/fleet_code=319S/);
  assert.match(requests[3].url,/q=N9001B/);
  requests[3].resolve(response({items:[]}));
  const detail=context.openAircraftDetails({operator:'NAC',fin:'001'});
  assert.equal(nodes['aircraft-modal'].hidden,false);
  context.closeAircraftModal();
  requests[4].resolve(response({tail:'001'}));await detail;
  assert.equal(aircraft.length,0,'closed modal ignores an outstanding detail response');
  assert.equal(restoredFocus,1);
  const detail1=context.openAircraftDetails({operator:'NAC',fin:'001'});
  const detail2=context.openAircraftDetails({operator:'NAC',fin:'002'});
  requests[6].resolve(response({tail:'002'}));await detail2;
  requests[5].resolve(response({tail:'001'}));await detail1;
  assert.deepEqual(aircraft.map(row=>row.tail),['002']);
  console.log('PASS: fleet search and aircraft detail races, preserved directory state and modal focus return');
})().catch(error=>{console.error(error);process.exitCode=1;});
