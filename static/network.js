let networkReady=false, networkTimer, networkRevision=0, networkPage=0, networkComposing=false;
const NETWORK_KEYS=['origin','destination','flight','operator','eqp','division','departure_from','departure_to','sort'];
const NETWORK_STORAGE='cci-network-search-v2';
let networkRecent=[], networkSaved={};
function networkClock(value){
  const text=String(value||'').replace(':','');
  return /^(?:[01]\d|2[0-3])[0-5]\d$/.test(text)?text.slice(0,2)+':'+text.slice(2):'—';
}
function networkDuration(value){
  const text=String(value||'').replace(':','');
  return /^\d{4}$/.test(text)&&Number(text.slice(2))<60?Number(text.slice(0,2))+'h '+text.slice(2)+'m':'—';
}
function networkValues(){
  const form=document.getElementById('network-filters');
  return Object.fromEntries(NETWORK_KEYS.map(key=>[key,form.elements.namedItem(key).value.trim()]));
}
function rememberNetworkSearch(values){
  networkSaved={...values};
  if(values.origin||values.destination||values.flight){
    const identity=JSON.stringify(values);
    networkRecent=[{...values},...networkRecent.filter(item=>JSON.stringify(item)!==identity)].slice(0,5);
  }
  try{sessionStorage.setItem(NETWORK_STORAGE,JSON.stringify({filters:networkSaved,recent:networkRecent}));}catch(_error){}
  paintNetworkRecent();
}
function paintNetworkRecent(){
  const root=document.getElementById('network-recent'); root.replaceChildren();
  if(!networkRecent.length) return;
  const caption=document.createElement('span'); caption.textContent='Recent searches'; root.append(caption);
  for(const values of networkRecent){
    const button=document.createElement('button'); button.type='button';
    const route=(values.origin||'Anywhere')+' → '+(values.destination||'Anywhere');
    const windowLabel=values.departure_from||values.departure_to?' · '+(values.departure_from||'00:00')+'–'+(values.departure_to||'23:59'):'';
    const sortLabel=values.sort==='block'?' · shortest':values.sort==='departure'?' · earliest':'';
    button.textContent=route+(values.flight?' · '+values.flight:'')+(values.operator?' · '+values.operator:'')+(values.eqp?' · '+values.eqp:'')+(values.division?' · /'+values.division:'')+windowLabel+sortLabel;
    button.title=[route,values.departure_from||'00:00',values.departure_to||'23:59',values.sort||'route'].join(' · ');
    button.onclick=()=>{applyNetworkValues(values); runNetworkSearch();}; root.append(button);
  }
  const clear=document.createElement('button'); clear.type='button'; clear.textContent='Clear recent';
  clear.onclick=()=>{networkRecent=[];try{sessionStorage.setItem(NETWORK_STORAGE,JSON.stringify({filters:networkSaved,recent:[]}));}catch(_error){}paintNetworkRecent();};
  root.append(clear);
}
function applyNetworkValues(values){
  const form=document.getElementById('network-filters');
  for(const key of NETWORK_KEYS){
    const input=form.elements.namedItem(key), value=typeof values[key]==='string'?values[key]:'';
    // Restore select values before their timetable options have arrived.
    if(input.tagName==='SELECT'&&value&&!Array.from(input.options).some(option=>option.value===value)){
      const option=document.createElement('option'); option.value=value; option.textContent=key==='division'?'/'+value:value; input.append(option);
    }
    input.value=value;
  }
}
let networkRoundTrip = null;

function openNetworkRoute(origin, destination){
  clearTimeout(networkTimer);
  networkPage = 0;
  networkRoundTrip = [origin, destination];
  applyNetworkValues({origin, destination});
  searchNetwork();
  document.getElementById('network-status').scrollIntoView({block:'start'});
}

function runNetworkSearch(){
  networkRoundTrip = null;
  clearTimeout(networkTimer); networkPage=0; searchNetwork();
}
function initNetworkSearch(){
  if(networkReady) return;
  networkReady=true;
  try{
    const saved=JSON.parse(sessionStorage.getItem(NETWORK_STORAGE)||'{}');
    networkSaved=saved.filters&&typeof saved.filters==='object'?saved.filters:{};
    networkRecent=Array.isArray(saved.recent)?saved.recent.filter(item=>item&&typeof item==='object').slice(0,5):[];
  }catch(_error){}
  const root=document.getElementById('network-body');
  root.innerHTML='<section class="panel-card network-search"><div class="panel-card-hdr">Network Search</div><p>Published timetable · airport-local times · not live flight status</p><button type="button" id="network-map-toggle" aria-expanded="false" aria-controls="network-map-view">Show route map</button><div id="network-map-view" hidden></div><form id="network-filters"><div class="network-fields"></div><div class="network-actions"><button type="submit">Search flights</button><button type="button" id="network-swap">⇄ Swap airports</button><button type="reset">Clear filters</button></div></form><div id="network-recent" class="network-recent" aria-label="Recent searches"></div><div class="network-results-header"><p id="network-status" role="status" aria-live="polite"></p><nav id="network-pages-top" aria-label="Flight result pages"></nav></div><div id="network-results" aria-label="Flight results"></div><nav id="network-pages" aria-label="Flight result pages bottom"></nav></section>';
  const mapToggle=root.querySelector('#network-map-toggle');
  const mapView=root.querySelector('#network-map-view');
  mapToggle.onclick=()=>{
    mapView.hidden=!mapView.hidden;
    mapToggle.setAttribute('aria-expanded',String(!mapView.hidden));
    mapToggle.textContent=mapView.hidden?'Show route map':'Hide route map';
    if(!mapView.hidden) openNetworkMap(mapView);
  };
  const fields=root.querySelector('.network-fields');
  const definitions=[['origin','From airport'],['destination','To airport'],['flight','Flight number'],['operator','Operator','select'],['eqp','EQP','select'],['division','Division','select'],['departure_from','Departs from','time'],['departure_to','Departs until','time'],['sort','Sort flights','sort']];
  for(const [key,title,type] of definitions){
    const label=document.createElement('label'); label.textContent=title;
    const input=document.createElement(type==='select'||type==='sort'?'select':'input'); input.name=key;
    if(type==='select'||type==='sort'){
      const options=type==='sort'?[['','Route'],['departure','Earliest departure'],['block','Shortest block time']]:[['','All']];
      for(const [value,text] of options){const option=document.createElement('option'); option.value=value; option.textContent=text; input.append(option);}
    }else if(type==='time'){input.type='time';}
    else {input.placeholder=key==='flight'?'e.g. 3300':key==='origin'?'e.g. MIA':'e.g. SAN'; input.maxLength=12; input.autocomplete='off'; input.spellcheck=false; input.autocapitalize='characters';}
    label.append(input); fields.append(label);
    input.addEventListener('compositionstart',()=>{networkComposing=true; clearTimeout(networkTimer); invalidateNetworkResults();});
    input.addEventListener('compositionend',()=>{networkComposing=false; schedule();});
    input.addEventListener(type?'change':'input',()=>{if(!networkComposing) schedule();});
  }
  const hint=document.createElement('p'); hint.className='network-window-hint'; hint.textContent='Departure window uses the origin’s local time. An end before the start searches overnight.'; fields.append(hint);
  function schedule(){networkRoundTrip=null; clearTimeout(networkTimer); invalidateNetworkResults(); networkPage=0; networkTimer=setTimeout(searchNetwork,700);}
  root.querySelector('form').onsubmit=e=>{e.preventDefault(); if(!networkComposing) runNetworkSearch();};
  root.querySelector('form').onreset=()=>{networkRoundTrip=null;clearTimeout(networkTimer); invalidateNetworkResults(); networkPage=0; setTimeout(searchNetwork,0);};
  document.getElementById('network-swap').onclick=()=>{
    const form=document.getElementById('network-filters'), from=form.elements.namedItem('origin'), to=form.elements.namedItem('destination');
    [from.value,to.value]=[to.value,from.value]; runNetworkSearch();
  };
  applyNetworkValues(networkSaved); paintNetworkRecent(); searchNetwork();
}
function invalidateNetworkResults(){
  networkRevision++;
  for(const id of ['network-pages','network-pages-top']) document.getElementById(id).replaceChildren();
  // Keep rows visible while typing, but never let an old row open as a new result.
  for(const row of document.querySelectorAll('#network-results button')) row.disabled=true;
}
function paintNetworkPages(data){
  for(const id of ['network-pages','network-pages-top']){
    const pages=document.getElementById(id); pages.replaceChildren();
    if(data.total<=100) continue;
    for(const [label,delta,disabled] of [['Previous',-1,data.page===0],['Next',1,(data.page+1)*100>=data.total]]){
      const button=document.createElement('button'); button.type='button'; button.textContent=label; button.disabled=disabled;
      button.onclick=()=>{clearTimeout(networkTimer); networkPage=data.page+delta; searchNetwork(); if(id==='network-pages')document.getElementById('network-status').scrollIntoView({block:'center'});}; pages.append(button);
    }
  }
}
async function searchNetwork(){
  invalidateNetworkResults();
  const revision=networkRevision, status=document.getElementById('network-status'), results=document.getElementById('network-results');
  const values=networkValues();
  for(const key of ['origin','destination','flight']) values[key]=values[key].toUpperCase();
  const params=new URLSearchParams(values); params.set('page',networkPage);
  const roundTrip = networkRoundTrip && networkRoundTrip[0] === values.origin && networkRoundTrip[1] === values.destination;
  if(roundTrip) params.set('both_directions','1');
  status.textContent='Searching…'; results.setAttribute('aria-busy','true');
  try{
    const response=await fetch('/network/search?'+params), data=await response.json();
    if(revision!==networkRevision) return;
    if(!response.ok) throw new Error(data.error||'Network search failed');
    for(const key of ['operator','eqp','division']){
      const input=document.querySelector('#network-filters [name="'+key+'"]');
      for(const value of data[key]) if(!Array.from(input.options).some(option=>option.value===value)){
        const option=document.createElement('option'); option.value=value; option.textContent=key==='division'?'/'+value:value; input.append(option);
      }
    }
    results.replaceChildren();
    status.textContent=data.total?data.total.toLocaleString()+' flights · '+(data.page*100+1)+'–'+(data.page*100+data.results.length):'No flights match these filters.';
    if(roundTrip && data.total) status.textContent += ' · Both directions';
    if(!data.total){
      const empty=document.createElement('div'); empty.className='network-empty';
      const title=document.createElement('strong'); title.textContent='Try a wider search';
      const note=document.createElement('p'); note.textContent='Use three-letter airport codes, widen the departure window, or clear the airline, EQP and division filters.';
      empty.append(title,note); results.append(empty);
    }
    for(const flight of data.results){
      const row=document.createElement('button'); row.type='button'; row.className='network-result';
      row.setAttribute('aria-haspopup','dialog'); row.onclick=()=>openNetworkFlight(flight);
      const title=document.createElement('strong'); title.textContent=flight.operator+' '+flight.flight+' · '+flight.origin+' → '+flight.destination;
      const times=document.createElement('span'); times.className='network-result-times'; times.textContent=networkClock(flight.departure)+' → '+networkClock(flight.arrival)+' local';
      const detail=document.createElement('span'); detail.textContent='EQP '+flight.eqp+(flight.division?' · /'+flight.division:'')+' · '+flight.aircraft+' · '+networkDuration(flight.block)+' block';
      row.append(title,times,detail); results.append(row);
    }
    paintNetworkPages(data); rememberNetworkSearch(values);
  }catch(error){
    if(revision===networkRevision){
      status.textContent=error.message; results.replaceChildren();
      const retry=document.createElement('button'); retry.type='button'; retry.textContent='Try again'; retry.onclick=()=>searchNetwork(); results.append(retry);
    }
  }finally{if(revision===networkRevision)results.setAttribute('aria-busy','false');}
}
function openNetworkFlight(flight){
  let dialog=document.getElementById('network-flight-detail');
  if(!dialog){
    dialog=document.createElement('dialog'); dialog.id='network-flight-detail'; dialog.className='network-flight-detail';
    document.body.append(dialog);
    dialog.addEventListener('click',event=>{if(event.target===dialog){const rect=dialog.getBoundingClientRect(); if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom) dialog.close();}});
  }
  dialog.replaceChildren();
  const heading=document.createElement('h2'); heading.id='network-flight-heading'; heading.textContent=flight.operator+' '+flight.flight;
  dialog.setAttribute('aria-labelledby',heading.id);
  const route=document.createElement('p'); route.className='network-detail-route'; route.textContent=flight.origin+' → '+flight.destination;
  const fields=document.createElement('dl');
  for(const [label,value] of [
    ['From',flight.origin_name+(flight.origin_city?' · '+flight.origin_city:'')],
    ['Departure · local',networkClock(flight.departure)],['Departure timezone',flight.origin_timezone],
    ['To',flight.destination_name+(flight.destination_city?' · '+flight.destination_city:'')],
    ['Arrival · local',networkClock(flight.arrival)],['Arrival timezone',flight.destination_timezone],
    ['Block time',networkDuration(flight.block)],['EQP',flight.eqp],['Division',flight.division?'/'+flight.division:'—'],['Aircraft',flight.aircraft],['Operator',flight.operator],
  ]){const term=document.createElement('dt'); term.textContent=label; const detail=document.createElement('dd'); detail.textContent=value||'—'; fields.append(term,detail);}
  const note=document.createElement('p'); note.textContent='Published timetable. Operating dates, seats and live flight status are not provided. Arrival may be on a different calendar day.';
  const reverse=document.createElement('button'); reverse.type='button'; reverse.className='network-reverse'; reverse.textContent='Find return flights';
  reverse.onclick=()=>{dialog.close(); const values=networkValues(); applyNetworkValues({...values,origin:flight.destination,destination:flight.origin,flight:'',departure_from:'',departure_to:''}); runNetworkSearch();};
  const clocks=document.createElement('button'); clocks.type='button'; clocks.className='network-reverse'; clocks.textContent='Compare station clocks';
  clocks.onclick=()=>{
    const path=typeof LEG_ID!=='undefined'&&LEG_ID?'/fos/'+encodeURIComponent(LEG_ID):'/schedule';
    window.location.href=path+'?view=station-clocks&stations='+encodeURIComponent(flight.origin+','+flight.destination);
  };
  const close=document.createElement('button'); close.type='button'; close.textContent='Done'; close.onclick=()=>dialog.close();
  const pairingButton=document.createElement('button');
  pairingButton.type='button'; pairingButton.className='network-reverse';
  pairingButton.textContent='Find pairings for this flight';
  const pairings=document.createElement('div');
  pairings.setAttribute('aria-live','polite');
  pairingButton.onclick=async()=>{
    pairingButton.disabled=true;
    pairings.textContent='Searching published pairings…';
    try{
      const {operator, flight:number, origin, destination}=flight;
      const response=await fetch('/network/pairings?'+new URLSearchParams({operator,flight:number,origin,destination}));
      const data=await response.json();
      if(!response.ok) throw new Error(data.error||'Pairing lookup failed');
      pairings.replaceChildren();
      if(!data.length) pairings.textContent='No matching flights in the available pairing packs.';
      for(const pack of data){
        const option=document.createElement('button');
        option.type='button'; option.className='network-reverse';
        option.textContent='SEQ '+pack.seq+' · '+oprName(pack.opr)+' '+pack.base+'/'+pack.fleet+' · Duty day '+pack.days.join(', ');
        option.onclick=async()=>{
          dialog.close();
          showScheduleTab('library');
          await _libraryLoading;
          libraryShowSequenceDetail(pack.seq,pack,()=>showScheduleTab('network'));
        };
        pairings.append(option);
      }
    }catch(error){pairings.textContent=error.message;}
    finally{pairingButton.disabled=false;}
  };
  dialog.append(heading,route,fields,note,pairingButton,pairings,reverse,clocks,close); dialog.showModal();
}
