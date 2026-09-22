let networkReady=false, networkTimer, networkRevision=0, networkPage=0, networkComposing=false;
function initNetworkSearch(){
  if(networkReady) return;
  networkReady=true;
  const root=document.getElementById('network-body');
  root.innerHTML='<section class="panel-card network-search"><div class="panel-card-hdr">Network Search</div><p>Published timetable · airport-local times · not live flight status</p><form id="network-filters"><div class="network-fields"></div><button type="submit">Search</button><button type="reset">Clear filters</button></form><p id="network-status" role="status"></p><div id="network-results"></div><div id="network-pages"></div></section>';
  const fields=root.querySelector('.network-fields');
  for(const [key,title,select] of [['origin','From airport'],['destination','To airport'],['flight','Flight number'],['operator','Operator',true],['fleet','Fleet',true]]){
    const label=document.createElement('label'); label.textContent=title;
    const input=document.createElement(select?'select':'input'); input.name=key;
    if(select){const option=document.createElement('option'); option.value=''; option.textContent='All'; input.append(option);}
    else {input.placeholder=key==='flight'?'e.g. 3300':'e.g. MIA'; input.maxLength=12; input.autocomplete='off';}
    label.append(input); fields.append(label);
    input.addEventListener('compositionstart',()=>{networkComposing=true; clearTimeout(networkTimer); networkRevision++;});
    input.addEventListener('compositionend',()=>{networkComposing=false; schedule();});
    input.addEventListener(select?'change':'input',()=>{if(!networkComposing) schedule();});
  }
  function schedule(){clearTimeout(networkTimer); networkRevision++; networkPage=0; document.getElementById('network-pages').replaceChildren(); networkTimer=setTimeout(searchNetwork,700);}
  root.querySelector('form').onsubmit=e=>{e.preventDefault(); if(networkComposing) return; clearTimeout(networkTimer); networkPage=0; searchNetwork();};
  root.querySelector('form').onreset=()=>{clearTimeout(networkTimer); networkRevision++; networkPage=0; setTimeout(searchNetwork,0);};
  searchNetwork();
}
async function searchNetwork(){
  const revision=++networkRevision, status=document.getElementById('network-status');
  const params=new URLSearchParams(new FormData(document.getElementById('network-filters'))); params.set('page',networkPage);
  status.textContent='Searching…';
  try{
    const response=await fetch('/network/search?'+params), data=await response.json();
    if(revision!==networkRevision) return;
    if(!response.ok) throw new Error(data.error||'Network search failed');
    for(const key of ['operator','fleet']){
      const input=document.querySelector('#network-filters [name="'+key+'"]');
      if(input.options.length===1) for(const value of data[key]){const option=document.createElement('option'); option.value=value; option.textContent=value; input.append(option);}
    }
    const results=document.getElementById('network-results'); results.replaceChildren();
    status.textContent=data.total?data.total+' flights · '+(data.page*100+1)+'–'+(data.page*100+data.results.length):'No flights match these filters.';
    for(const flight of data.results){
      const row=document.createElement('div'); row.className='network-result';
      const title=document.createElement('strong'); title.textContent=flight.operator+' '+flight.flight+' · '+flight.origin+' → '+flight.destination;
      const detail=document.createElement('span'); detail.textContent=flight.departure+' – '+flight.arrival+' · Fleet '+flight.fleet+' · '+flight.aircraft+' · Block '+flight.block;
      row.append(title,detail); results.append(row);
    }
    const pages=document.getElementById('network-pages'); pages.replaceChildren();
    for(const [label,delta,disabled] of [['Previous',-1,data.page===0],['Next',1,(data.page+1)*100>=data.total]]){
      const button=document.createElement('button'); button.textContent=label; button.disabled=disabled;
      button.onclick=()=>{clearTimeout(networkTimer); networkPage=data.page+delta; searchNetwork();}; pages.append(button);
    }
  }catch(error){if(revision===networkRevision){status.textContent=error.message; document.getElementById('network-results').replaceChildren(); document.getElementById('network-pages').replaceChildren();}}
}
