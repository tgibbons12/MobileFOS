'use strict';
(() => {
const $ = id => document.getElementById(id);
const catalog = window.RELEASE_CATALOG;
const nodes = new Map(catalog.nodes.map(n => [n.path,n]));
const templates = window.RELEASE_TEMPLATES || [];
const KEY = 'release-studio-draft-v1';
let state = {version:1,name:'Untitled release',sections:[]}, past=[], future=[], xml=null, target=null;
function el(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function notify(text,error=false){$('status').textContent=text;$('status').classList.toggle('error',error);}
function button(text,fn,title){const b=el('button',text,'icon');b.type='button';b.onclick=fn;if(title)b.setAttribute('aria-label',title);return b;}
function edit(fn){past.push(JSON.stringify(state));if(past.length>60)past.shift();future=[];fn();render();notify('Unsaved changes');}
function move(list,i,offset){const j=i+offset;if(j<0||j>=list.length)return;[list[i],list[j]]=[list[j],list[i]];}
function validate(value){
 if(!value||value.version!==1||typeof value.name!=='string'||value.name.length>120||!Array.isArray(value.sections)||value.sections.length>60)throw Error('Unsupported layout. Use a Release Studio layout file (up to 60 sections).');
 const fontSize=value.presentation?.fontSize ?? 11;
 if(![10,11,12,13].includes(fontSize))throw Error('Invalid text size.');
 return {version:1,name:value.name,presentation:{fontSize},sections:value.sections.map(s=>{
  if(!s||!nodes.has(s.path)||nodes.get(s.path).kind!=='container'||typeof s.label!=='string'||s.label.length>160||!Array.isArray(s.fields)||s.fields.length>200)throw Error('Invalid section in layout.');
  const display=s.display ?? 'fields';
  const width=s.width ?? 'full';if(!['full','half','third'].includes(width))throw Error('Invalid section width.');
  if(!['fields','grid2','grid3','inline','table'].includes(display)||display==='table'&&s.fields.some(f=>typeof f?.path!=='string'||f.path.slice(s.path.length+1).includes('/')))throw Error('Tables require fields directly within their section record.');
  return {path:s.path,label:s.label,breakBefore:!!s.breakBefore,display,width,fields:s.fields.map(f=>{
   const n=nodes.get(f?.path);
   if(!n||n.kind==='container'||!f.path.startsWith(s.path+'/')||typeof f.label!=='string'||f.label.length>160||!n.display_formats.includes(f.format))throw Error('Invalid field or display format in layout.');
   return {path:f.path,label:f.label,format:f.format};
  })};
 })};
}
function addSection(path){edit(()=>{const n=nodes.get(path);state.sections.push({path,label:n.label,fields:[],breakBefore:false});target=state.sections.length-1;});}
function addField(path){
 if(target===null||!state.sections[target]){notify('Choose a section using “Add fields here” first.',true);return;}
 const s=state.sections[target];
 if(!path.startsWith(s.path+'/')){notify('This field belongs to another section. Add its parent section first.',true);return;}
 if(s.fields.some(f=>f.path===path)){notify('That field is already in this section.');return;}
 edit(()=>{const n=nodes.get(path);s.fields.push({path,label:n.label,format:'raw'});if(s.display==='table'&&path.slice(s.path.length+1).includes('/'))s.display='fields';});
}
function descendants(path){return catalog.nodes.filter(n=>n.path.startsWith(path+'/')&&n.kind!=='container');}
function renderLibrary(){
 const out=$('library');out.replaceChildren();const q=$('search').value.toLowerCase().trim();
 const tab=catalog.editor_tabs.find(t=>t.id===$('tab').value);
 for(const section of tab.sections){
  const root='/OFP/'+section;const n=nodes.get(root);
  const list=descendants(root).filter(f=>!q||(f.path+' '+f.label+' '+f.meaning).toLowerCase().includes(q));
  if(q&&!list.length)continue;
  const group=el('div',undefined,'library-group');group.append(el('strong',n.label));
  if(n.kind==='container')group.append(button('+ Section',()=>addSection(root),'Add '+n.label+' section'));
  else group.append(el('p','Empty or unstructured in the sample.'));
  // Offer natural table/record sections as well as the root section.
  for(const child of n.child_paths||[]){const cn=nodes.get(child);if(cn.kind==='container'&&cn.repeats_within_parent)group.append(button('+ '+cn.label,()=>addSection(child)));}
  const shown=list.slice(0,80);
  for(const field of shown){const row=el('div',undefined,'library-field');row.append(button('+ '+field.label,()=>addField(field.path)));row.append(el('span',field.path,'path'));group.append(row);}
  if(list.length>80)group.append(el('p','Showing 80 fields. Search to narrow the list.'));
  out.append(group);
 }
 if(!out.children.length)out.append(el('p','No matching fields in this category.'));
}
function render(){
 $('font-size').value=String(state.presentation?.fontSize ?? 11);
 $('name').value=state.name;$('undo').disabled=!past.length;$('redo').disabled=!future.length;
 const out=$('sections');out.replaceChildren();
 if(!state.sections.length)out.append(el('div','Start with the starter sections, or choose a section from the field library.','empty'));
 state.sections.forEach((s,i)=>{
  const card=el('div',undefined,'card');const top=el('div',undefined,'card-top');
  const name=el('input');name.value=s.label;name.maxLength=160;name.setAttribute('aria-label','Section label');name.onchange=()=>edit(()=>s.label=name.value);
  const up=button('↑',()=>edit(()=>{move(state.sections,i,-1);target=null;}),'Move section up');up.disabled=i===0;
  const down=button('↓',()=>edit(()=>{move(state.sections,i,1);target=null;}),'Move section down');down.disabled=i===state.sections.length-1;
  top.append(name,up,down,button('×',()=>edit(()=>{state.sections.splice(i,1);target=null;}),'Remove section'));card.append(top,el('span',s.path,'path'));
  const focus=button(target===i?'Adding fields here':'Add fields here',()=>{target=i;render();notify('Choose fields from the library for '+s.label);});card.append(focus);
  const settings=el('div',undefined,'section-settings');
  const display=el('select');display.setAttribute('aria-label','Section presentation');
  for(const [v,label] of [['fields','Label and value'],['grid2','Two field columns'],['grid3','Three field columns'],['inline','Compact inline rows'],['table','Table columns']]){
   if(v==='table'&&s.fields.some(f=>f.path.slice(s.path.length+1).includes('/')))continue;
   const o=el('option',label);o.value=v;display.append(o);
  }
  display.value=s.display||'fields';display.onchange=()=>edit(()=>s.display=display.value);settings.append(display);
  const width=el('select');width.setAttribute('aria-label','Section page width');for(const [v,label] of [['full','Full page width'],['half','Half page width'],['third','Third page width']]){const o=el('option',label);o.value=v;width.append(o);}width.value=s.width||'full';width.onchange=()=>edit(()=>s.width=width.value);settings.append(width);card.append(settings);
  const check=el('label',undefined,'check'), box=el('input');box.type='checkbox';box.checked=s.breakBefore;box.onchange=()=>edit(()=>s.breakBefore=box.checked);check.append(box,document.createTextNode('Start on a new page'));card.append(check);
  const details=el('details');details.open=target===i;details.append(el('summary',s.fields.length+' fields · edit fields'));
  s.fields.forEach((f,j)=>{
   const n=nodes.get(f.path), row=el('div',undefined,'field-row'),line=el('div',undefined,'row'),name=el('input');name.value=f.label;name.maxLength=160;name.setAttribute('aria-label','Field label');name.onchange=()=>edit(()=>f.label=name.value);
   const up=button('↑',()=>edit(()=>move(s.fields,j,-1)),'Move field up');up.disabled=j===0;
   const down=button('↓',()=>edit(()=>move(s.fields,j,1)),'Move field down');down.disabled=j===s.fields.length-1;
   line.append(name,up,down,button('×',()=>edit(()=>s.fields.splice(j,1)),'Remove field'));row.append(line);
   const fmt=el('select');fmt.setAttribute('aria-label','Display format for '+f.label);for(const v of n.display_formats){const o=el('option',v.replaceAll('_',' '));o.value=v;fmt.append(o);}fmt.value=f.format;fmt.onchange=()=>edit(()=>f.format=fmt.value);row.append(fmt,el('span',f.path,'path'));
   if(n.semantic_status==='needs_confirmation'||n.semantic_status==='proposed')row.append(el('small',n.semantic_status==='proposed'?'Proposed meaning / units — confirm before use':'Meaning or units need confirmation'));
   details.append(row);
  });card.append(details);out.append(card);
 });
 renderPreview();renderLibrary();
}
function direct(parent,tag){return Array.from(parent.children).filter(c=>c.tagName===tag);}
function resolve(path){let items=[xml.documentElement];for(const tag of path.split('/').slice(2))items=items.flatMap(p=>direct(p,tag));return items;}
function format(raw,kind){
 if(!raw.trim())return '—';if(kind==='raw'||kind==='plain_text'||kind==='escaped_text')return raw;
 const n=Number(raw);if(!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(raw.trim())||!Number.isFinite(n))return raw+' [invalid number]';
 if(kind==='integer')return String(Math.round(n));if(kind==='grouped_integer')return new Intl.NumberFormat('en-US',{maximumFractionDigits:0}).format(n);
 if(kind.startsWith('duration_')){const sign=n<0?'-':'';let s=Math.round(Math.abs(n));return sign+String(Math.floor(s/3600)).padStart(2,'0')+':'+String(Math.floor(s%3600/60)).padStart(2,'0')+(kind==='duration_hhmmss'?':'+String(s%60).padStart(2,'0'):'');}
 if(kind==='decimal_3')return n.toFixed(3);if(kind==='decimal_degrees')return n.toFixed(6);if(kind==='degrees_3digit')return String(Math.round(n)).padStart(3,'0');if(kind==='flight_level')return 'FL'+String(Math.floor(n/100)).padStart(3,'0');if(kind==='yes_no')return raw==='1'?'Yes':raw==='0'?'No':raw+' [unknown flag]';
 return raw;
}
function value(raw,f){
 const n=nodes.get(f.path);
 if(!raw.trim())return '—';
 if(n.unit==='release_mass'&&f.format!=='raw'){
  const units=xml?resolve('/OFP/params/units')[0]?.textContent.trim():'';
  if(!['lbs','kgs','kg','lb'].includes(units.toLowerCase()))return raw+' [confirm mass units]';
  return format(raw,f.format)+' '+units;
 }
 if(f.format==='date_time_utc'||f.format==='time_utc'){
  const date=n.unit==='unix_seconds'?new Date(Number(raw)*1000):new Date(raw);
  return Number.isNaN(date.getTime())?raw+' [invalid timestamp]':f.format==='time_utc'?date.toISOString().slice(11,16)+'Z':date.toISOString().replace('T',' ').replace('.000Z','Z');
 }
 if(f.format==='integer_with_unit')return format(raw,'integer')+' '+(n.unit||'');
 if(f.format==='degrees_minutes'){
  const num=Number(raw);if(!Number.isFinite(num))return raw+' [invalid coordinate]';
  const lon=n.tag.includes('long'),hem=lon?(num<0?'W':'E'):(num<0?'S':'N');
  const total=Math.round(Math.abs(num)*6000),deg=Math.floor(total/6000),minutes=(total%6000/100).toFixed(2);
  return hem+String(deg).padStart(lon?3:2,'0')+'° '+minutes.padStart(5,'0')+'′';
 }
 return format(raw,f.format);
}
function renderRecord(parent,base,fields,out){
 // Field order controls sibling groups; keep each repeated record intact.
 const groups=new Map();
 for(const f of fields){const tag=f.path.slice(base.length+1).split('/')[0];if(!groups.has(tag))groups.set(tag,[]);groups.get(tag).push(f);}
 for(const [tag,group] of groups){const path=base+'/'+tag,exact=group.find(f=>f.path===path),nested=group.filter(f=>f.path.startsWith(path+'/')),records=direct(parent,tag);
  if(!records.length){const row=el('div',undefined,'preview-field');row.append(el('strong',exact?.label||nodes.get(path)?.label||tag),el('span','—'));out.append(row);continue;}
  for(const child of records.slice(0,200)){
   if(exact){const row=el('div',undefined,'preview-field');row.append(el('strong',exact.label),el('span',value(child.textContent,exact)));out.append(row);}
   if(nested.length){const block=el('div',undefined,'preview-record');if(records.length>1)block.append(el('small',nodes.get(path)?.label||tag));renderRecord(child,path,nested,block);out.append(block);}
  }
  if(records.length>200)out.append(el('p','Preview limited to 200 records in this group.','preview-note'));
 }
}

function renderPreview(){
 const pages=el('div',undefined,'pages');let paper,grid,pageNumber=0;
 const newPage=()=>{paper=el('div',undefined,'paper');paper.style.fontSize=(state.presentation?.fontSize ?? 11)+'px';paper.append(el('h2',state.name||'Untitled release'));paper.append(el('div','PAGE '+(++pageNumber)+' · LAYOUT DRAFT','page-number'));grid=el('div',undefined,'page-grid');paper.append(grid);pages.append(paper);};
 newPage();
 for(const s of state.sections){if(s.breakBefore&&grid.children.length)newPage();const block=el('section',undefined,'release-section width-'+(s.width||'full'));block.append(el('h3',s.label));const body=el('div',undefined,'section-body mode-'+(s.display||'fields'));block.append(body);
 const scalar = !s.fields.some(f=>f.path.slice(s.path.length+1).includes('/'));
 if(scalar&&(s.display==='grid2'||s.display==='grid3'||s.display==='inline'))body.className+=' scalar-grid';
  if(!s.fields.length)body.append(el('p','Add fields to this section.','preview-note'));
  else if(s.display==='table'){
   const table=el('table'),head=el('thead'),tr=el('tr');for(const f of s.fields)tr.append(el('th',f.label));head.append(tr);table.append(head);const tbody=el('tbody');
   const records=xml?resolve(s.path):[null];
   for(const record of records.slice(0,200)){const row=el('tr');for(const f of s.fields){const tag=f.path.slice(s.path.length+1);row.append(el('td',record?value(direct(record,tag)[0]?.textContent||'',f):'['+nodes.get(f.path).label+']'));}tbody.append(row);}
   table.append(tbody);body.append(table);if(!records.length)body.append(el('p','Section not present in this flight XML.','preview-note'));if(records.length>200)body.append(el('p','Preview limited to 200 section records.','preview-note'));
  }
  else if((s.display==='grid2'||s.display==='grid3'||s.display==='inline')&&s.path==='/OFP'){for(const f of s.fields){const values=xml?resolve(f.path):[];const row=el('div',undefined,'preview-field');row.append(el('strong',f.label),el('span',xml?(values.length?values.map(v=>value(v.textContent,f)).join(' / '):'—'):'['+nodes.get(f.path).label+']'));body.append(row);}}
  else if(!xml){for(const f of s.fields){const row=el('div',undefined,'preview-field');row.append(el('strong',f.label),el('span','['+nodes.get(f.path).label+']'));body.append(row);}}
  else{const records=resolve(s.path);if(!records.length)body.append(el('p','Section not present in this flight XML.','preview-note'));for(const record of records.slice(0,200))renderRecord(record,s.path,s.fields,body);if(records.length>200)body.append(el('p','Preview limited to 200 section records.','preview-note'));}
  grid.append(block);
 }
 $('preview').replaceChildren(pages);
 resizePages();
}
function resizePages(){
 const pane=$('preview'),width=pane.clientWidth||816,choice=$('zoom').value||'fit';
 const factor=choice==='fit'?Math.min(1,Math.max(.2,width/816)):Number(choice);
 for(const paper of pane.children[0]?.children||[])paper.style.zoom=String(factor);
}
$('zoom').onchange=resizePages;
$('focus-preview').onclick=()=>{const active=document.body.classList.toggle('preview-focused');$('focus-preview').textContent=active?'Show editor':'Focus preview';resizePages();};
if(typeof ResizeObserver!=='undefined')new ResizeObserver(resizePages).observe($('preview'));
function download(){const blob=new Blob([JSON.stringify(state,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=el('a');a.href=url;a.download=(state.name.replace(/[^a-z0-9-]/gi,'_')||'release')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);notify('Layout exported. XML values are not included.');}
$('font-size').onchange=()=>edit(()=>{state.presentation={fontSize:Number($('font-size').value)};});
function describeTemplate(){const t=templates.find(t=>t.id===$('template').value);$('template-description').textContent=t?t.description+' '+t.limitations.join(' '):'';}
for(const t of templates){const option=el('option',t.label);option.value=t.id;$('template').append(option);}
$('template').onchange=describeTemplate;describeTemplate();
$('apply-template').onclick=()=>{const template=templates.find(t=>t.id===$('template').value);if(!template)return;try{const layout=validate(JSON.parse(JSON.stringify(template.layout)));edit(()=>{state=layout;target=0;});notify(template.label+' template loaded. Undo restores your previous layout.');}catch(err){notify(err.message,true);}};
$('name').onchange=()=>edit(()=>state.name=$('name').value);
$('undo').onclick=()=>{if(!past.length)return;future.push(JSON.stringify(state));state=JSON.parse(past.pop());target=null;render();notify('Undone');};
$('redo').onclick=()=>{if(!future.length)return;past.push(JSON.stringify(state));state=JSON.parse(future.pop());target=null;render();notify('Redone');};
$('save').onclick=()=>{try{localStorage.setItem(KEY,JSON.stringify(state));notify('Draft saved in this browser.');}catch{notify('Browser storage unavailable. Export the layout to keep it.',true);}};
$('export').onclick=download;$('print').onclick=()=>window.print();
$('xml').onchange=async e=>{const file=e.target.files[0];if(!file)return;try{if(file.size>15*1024*1024)throw Error('Choose an XML file smaller than 15 MB.');const text=await file.text();if(/<!DOCTYPE|<!ENTITY/i.test(text))throw Error('XML declarations with DTDs or entities are unsupported.');const doc=new DOMParser().parseFromString(text,'application/xml');if(doc.querySelector('parsererror')||doc.documentElement.tagName!=='OFP')throw Error('Choose a valid SimBrief OFP XML.');xml=doc;$('flight-status').textContent=file.name+' · local preview';renderPreview();notify('Flight loaded locally. No XML data was saved.');}catch(err){notify(err.message,true);}e.target.value='';};
$('import').onchange=async e=>{const file=e.target.files[0];if(!file)return;try{if(file.size>1024*1024)throw Error('Layout file is too large.');const layout=validate(JSON.parse(await file.text()));edit(()=>{state=layout;target=null;});notify('Layout imported. Save draft to keep it.');}catch(err){notify(err.message,true);}e.target.value='';};
$('starter').onclick=()=>{if(state.sections.length){notify('Starter sections are available on an empty layout. Remove sections or use Undo first.');return;}edit(()=>{
 for(const [path,tags] of [['/OFP/general',['icao_airline','flight_number','route']],['/OFP/fuel',['taxi','enroute_burn','contingency','alternate_burn','reserve','plan_ramp']],['/OFP/navlog/fix',['ident','via_airway','altitude_feet','time_leg','fuel_plan_onboard']],['/OFP/etops/entry',['icao_code','elapsed_time','est_fob','critical_fuel']],['/OFP/etops/equal_time_point',['elapsed_time','est_fob','div_time','critical_fuel']],['/OFP/etops/exit',['icao_code','elapsed_time','est_fob']],['/OFP/etops/suitable_airport',['icao_code','suitability_start','suitability_end','metar','taf']]]){
  const n=nodes.get(path);if(!n)continue;state.sections.push({path,label:n.label,breakBefore:false,fields:tags.map(tag=>nodes.get(path+'/'+tag)).filter(Boolean).map(f=>({path:f.path,label:f.label,format:'raw'}))});
 }target=0;});};
for(const t of catalog.editor_tabs){const o=el('option',t.label);o.value=t.id;$('tab').append(o);}
$('tab').onchange=renderLibrary;$('search').oninput=renderLibrary;
try{const saved=localStorage.getItem(KEY);if(saved)state=validate(JSON.parse(saved));notify(saved?'Saved draft restored. Load an XML for flight values.':'Ready. Add starter sections or build your own.');}catch{notify('Saved draft could not be restored. Import an exported layout instead.',true);}
render();
})();
