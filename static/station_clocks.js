let stationClocksReady=false, stationClockTimer=null, stationClockInstant=null;
let stationClockStations=[], stationClockPending=new Set();
const STATION_CLOCK_STORAGE='cci-station-clocks-v1';
function stationClockParts(instant,zone){
  const parts=new Intl.DateTimeFormat('en-GB',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(instant);
  return Object.fromEntries(parts.map(part=>[part.type,part.value]));
}
function stationClockDisplay(instant,zone){
  const parts=stationClockParts(instant,zone), utc=stationClockParts(instant,'UTC');
  const date=parts.year+'-'+parts.month+'-'+parts.day;
  const utcDate=utc.year+'-'+utc.month+'-'+utc.day;
  const dayDifference=Math.round((Date.parse(date+'T00:00:00Z')-Date.parse(utcDate+'T00:00:00Z'))/86400000);
  const offset=new Intl.DateTimeFormat('en-GB',{timeZone:zone,timeZoneName:'shortOffset'}).formatToParts(instant).find(part=>part.type==='timeZoneName').value;
  return {time:parts.hour+':'+parts.minute,date:new Intl.DateTimeFormat('en-GB',{timeZone:zone,weekday:'short',day:'2-digit',month:'short',year:'numeric'}).format(instant),offset,dayDifference};
}
function parseStationClockInstant(value){
  // The field is explicitly Zulu; never let the browser treat it as device-local.
  if(!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return null;
  const date=new Date(value+':00Z');
  return Number.isFinite(date.getTime())&&date.toISOString().slice(0,16)===value?date:null;
}
function saveStationClocks(){
  try{sessionStorage.setItem(STATION_CLOCK_STORAGE,JSON.stringify(stationClockStations.map(station=>station.icao)));}catch(_error){}
}
function refreshStationClockFaces(){
  const instant=stationClockInstant||new Date();
  for(const card of document.querySelectorAll('.station-clock-card')){
    const display=stationClockDisplay(instant,card.dataset.timezone);
    card.querySelector('.station-clock-time').textContent=display.time+(card.dataset.timezone==='UTC'?' Z':'');
    card.querySelector('.station-clock-date').textContent=display.date;
    card.querySelector('.station-clock-zone').textContent=card.dataset.timezone+' · '+display.offset;
    card.querySelector('.station-clock-day').textContent=display.dayDifference===0?'Same date as Zulu':display.dayDifference>0?'Next day from Zulu':'Previous day from Zulu';
  }
  const input=document.getElementById('station-clock-reference');
  if(!stationClockInstant&&input&&document.activeElement!==input)input.value=instant.toISOString().slice(0,16);
}
function renderStationClocks(){
  const root=document.getElementById('station-clock-grid'); if(!root) return;
  const instant=stationClockInstant||new Date();
  root.replaceChildren();
  const stations=[{icao:'UTC',iata:'ZULU',name:'Coordinated Universal Time',tz:'UTC'},...stationClockStations];
  for(const station of stations){
    const display=stationClockDisplay(instant,station.tz);
    const card=document.createElement('article'); card.className='station-clock-card'+(station.icao==='UTC'?' station-clock-zulu':''); card.dataset.timezone=station.tz;
    const head=document.createElement('div'); head.className='station-clock-heading';
    const code=document.createElement('h2'); code.textContent=station.iata||station.icao;
    head.append(code);
    if(station.icao!=='UTC'){
      const remove=document.createElement('button'); remove.type='button'; remove.className='station-clock-remove'; remove.textContent='×'; remove.setAttribute('aria-label','Remove '+(station.iata||station.icao));
      remove.onclick=()=>{stationClockStations=stationClockStations.filter(item=>item.icao!==station.icao);saveStationClocks();renderStationClocks();}; head.append(remove);
    }
    const time=document.createElement('div'); time.className='station-clock-time'; time.textContent=display.time+(station.icao==='UTC'?' Z':'');
    const date=document.createElement('div'); date.className='station-clock-date'; date.textContent=display.date;
    const name=document.createElement('p'); name.textContent=station.name;
    const zone=document.createElement('p'); zone.className='station-clock-zone'; zone.textContent=station.tz+' · '+display.offset;
    const day=document.createElement('span'); day.className='station-clock-day';
    day.textContent=display.dayDifference===0?'Same date as Zulu':display.dayDifference>0?'Next day from Zulu':'Previous day from Zulu';
    card.append(head,time,date,name,zone,day); root.append(card);
  }
  const state=document.getElementById('station-clock-state');
  state.textContent=stationClockInstant?'Previewing a fixed instant · all clocks show the same moment':'Live · using this device’s clock';
  const input=document.getElementById('station-clock-reference');
  if(!stationClockInstant&&document.activeElement!==input)input.value=instant.toISOString().slice(0,16);
}
async function addStationClock(raw,quiet=false){
  const code=String(raw||'').trim().toUpperCase(), status=document.getElementById('station-clock-status');
  if(!/^[A-Z0-9]{3,4}$/.test(code)){if(!quiet)status.textContent='Enter a three-letter IATA or four-letter ICAO airport code.';return;}
  if(stationClockPending.has(code))return;
  if(stationClockStations.length+stationClockPending.size>=4){if(!quiet)status.textContent='You can compare four airports. Remove one to add another.';return;}
  stationClockPending.add(code);
  if(!quiet)status.textContent='Looking up '+code+'…';
  try{
    const response=await fetch('/airport-timezone/'+encodeURIComponent(code)), data=await response.json();
    if(!response.ok)throw new Error(data.error||'Airport lookup failed.');
    // Validate a server timezone before it can enter the rendering loop.
    stationClockDisplay(new Date(),data.tz);
    if(stationClockStations.some(item=>item.icao===data.icao)){
      if(!quiet)status.textContent=code+' is already on your clocks.';return;
    }
    stationClockStations.push(data);saveStationClocks();renderStationClocks();
    if(!quiet){status.textContent=(data.iata||data.icao)+' added.';document.getElementById('station-clock-airport').value='';}
  }catch(error){if(!quiet)status.textContent=error.message||'Could not load that airport. Try again.';}
  finally{stationClockPending.delete(code);}
}
function initStationClocks(){
  if(stationClocksReady){renderStationClocks();return;}
  stationClocksReady=true;
  const root=document.getElementById('station-clocks-body');
  root.innerHTML='<section class="panel-card station-clock-controls"><h2>Airports</h2><p>Add up to four airports to compare local time with Zulu.</p><form id="station-clock-add"><label for="station-clock-airport">Add airport</label><div class="station-clock-input-row"><input id="station-clock-airport" type="text" maxlength="4" placeholder="e.g. MIA or EGLL" autocomplete="off" autocapitalize="characters" spellcheck="false"><button type="submit">Add station</button></div></form><div id="station-clock-status" role="status" aria-live="polite"></div><details class="station-clock-preview-options"><summary>Preview another time</summary><form id="station-clock-preview"><label for="station-clock-reference">Reference date and time · Zulu (UTC)</label><input id="station-clock-reference" type="datetime-local" step="60"><p>Enter Zulu time. Local clocks adjust for daylight saving time.</p><div class="station-clock-actions"><button type="submit">Preview time</button></div></form></details><div class="station-clock-live-row"><p id="station-clock-state"></p><button id="station-clock-now" type="button">Back to now</button></div></section><div id="station-clock-grid" class="station-clock-grid"></div>';
  document.getElementById('station-clock-add').onsubmit=event=>{event.preventDefault();addStationClock(document.getElementById('station-clock-airport').value);};
  document.getElementById('station-clock-preview').onsubmit=event=>{
    event.preventDefault(); const instant=parseStationClockInstant(document.getElementById('station-clock-reference').value);
    if(!instant){document.getElementById('station-clock-status').textContent='Choose a valid Zulu date and time.';return;}
    stationClockInstant=instant;document.getElementById('station-clock-status').textContent='Time preview updated.';document.querySelector('.station-clock-preview-options').open=false;renderStationClocks();
  };
  document.getElementById('station-clock-now').onclick=()=>{stationClockInstant=null;document.getElementById('station-clock-status').textContent='Live clocks resumed.';renderStationClocks();};
  renderStationClocks();
  let initial=[], restored=false;
  try{const stored=JSON.parse(sessionStorage.getItem(STATION_CLOCK_STORAGE)||'null');if(Array.isArray(stored)){restored=true;initial=stored.filter(code=>typeof code==='string').slice(0,4);}}catch(_error){}
  if(!restored) initial=[typeof LEG_ORIGIN!=='undefined'?LEG_ORIGIN:'',typeof LEG_DESTINATION!=='undefined'?LEG_DESTINATION:''].filter(Boolean);
  const requested=new URLSearchParams(window.location.search).get('stations');
  if(requested) initial=requested.split(',').map(code=>code.trim().toUpperCase()).filter(code=>/^[A-Z0-9]{3,4}$/.test(code)).slice(0,4);
  // Sequential lookups keep restored stations in the order the pilot chose.
  (async()=>{for(const code of initial)await addStationClock(code,true);})();
  stationClockTimer=setInterval(()=>{
    const view=document.getElementById('station-clocks-view');
    if(!document.hidden&&view&&view.classList.contains('active')&&!stationClockInstant)refreshStationClockFaces();
  },15000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshStationClockFaces();});
}
