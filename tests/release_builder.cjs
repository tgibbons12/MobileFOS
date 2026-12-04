// Isolated logic/DOM-model tests. These do not replace browser visual QA.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
class Element{
 constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.value='';this.style={};this.textContent='';this.classList={toggle(){}};}
 append(...items){for(const item of items){assert.notEqual(item,this,'DOM node cannot contain itself');assert.ok(!contains(item,this),'DOM cycle');}this.children.push(...items);if(this.tagName==='SELECT'&&!this.value&&items[0])this.value=items[0].value;}
 replaceChildren(...items){this.children=items;}
 setAttribute(){}
}
function contains(node,target){return (node.children||[]).some(c=>c===target||contains(c,target));}
function findAll(node,test){return [node,...(node.children||[]).flatMap(c=>findAll(c,test))].filter(test);}
const controls=new Map();const document={getElementById(id){if(!controls.has(id))controls.set(id,new Element(['tab','template','font-size'].includes(id)?'select':'div'));return controls.get(id);},createElement(tag){return new Element(tag);},createTextNode(text){return {textContent:text};}};
const root=path.resolve(__dirname,'..');
const catalog=JSON.parse(fs.readFileSync(path.join(root,'docs/release_xml_catalog.json')));
const storage=new Map();const context={document,window:{RELEASE_CATALOG:catalog},localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},console,Intl,Date,Map,Number,JSON,setTimeout};
vm.runInNewContext(fs.readFileSync(path.join(root,'release-builder/templates.js'),'utf8'),context);
let code=fs.readFileSync(path.join(root,'release-builder/studio.js'),'utf8');
code=code.replace('render();\n})();','render();\nwindow.test={format,validate,renderRecord,getState:()=>state,renderPreview,resizePages,setXML:doc=>{xml=doc;}};\n})();');
vm.runInNewContext(code,context);
const t=context.window.test;
assert.equal(t.format('90061','duration_hhmmss'),'25:01:01');
assert.equal(t.format('-3661','duration_hhmmss'),'-01:01:01');
assert.equal(t.format('','integer'),'—');
assert.equal(t.format('001','raw'),'001');
assert.match(t.format('0x20','integer'),/invalid number/);
controls.get('starter').onclick();assert.equal(t.getState().sections.length,7);
const layout=JSON.parse(JSON.stringify(t.getState()));assert.doesNotThrow(()=>t.validate(layout));
const bad=JSON.parse(JSON.stringify(layout));bad.sections[0].fields[0].path='/OFP/crew/cpt';assert.throws(()=>t.validate(bad));
controls.get('save').onclick();assert.equal(storage.size,1);assert.ok(![...storage.values()][0].includes('KLAX'));
controls.get('undo').onclick();assert.equal(t.getState().sections.length,0);
controls.get('redo').onclick();assert.equal(t.getState().sections.length,7);
function xml(tag,text,children=[]){const n=new Element(tag);n.tagName=tag;n.textContent=text;n.children=children;return n;}
const out=new Element('div');
const fields=[{path:'/OFP/general/flight_number',label:'Flight',format:'raw'},{path:'/OFP/general/icao_airline',label:'Airline',format:'raw'}];
t.renderRecord(xml('general','',[xml('icao_airline','NAC'),xml('flight_number','001')]),'/OFP/general',fields,out);
assert.equal(out.children[0].children[0].textContent,'Flight');assert.equal(out.children[0].children[1].textContent,'001');
const rec=new Element('div');t.renderRecord(xml('equal_time_point','',[xml('div_airport','',[xml('icao_code','KSFO')]),xml('div_airport','',[xml('icao_code','PHTO')])]),'/OFP/etops/equal_time_point',[{path:'/OFP/etops/equal_time_point/div_airport/icao_code',label:'Airport',format:'raw'}],rec);
assert.equal(rec.children.length,2);assert.equal(rec.children[0].children[1].children[1].textContent,'KSFO');assert.equal(rec.children[1].children[1].children[1].textContent,'PHTO');
const embedded=fs.readFileSync(path.join(root,'release-builder/catalog.js'),'utf8');const c={window:{}};vm.runInNewContext(embedded,c);assert.equal(JSON.stringify(c.window.RELEASE_CATALOG),JSON.stringify(catalog));
const templates=context.window.RELEASE_TEMPLATES;
assert.equal(templates.length,4);
const baseline=JSON.stringify(t.getState());
for(const template of templates){
 const original=JSON.stringify(template);
 assert.ok(template.layout.sections.some(s=>s.width==='half'));
 assert.ok(template.layout.sections.some(s=>s.display==='grid3'));
 assert.doesNotThrow(()=>t.validate(template.layout));
 const file=JSON.parse(fs.readFileSync(path.join(root,'release-builder/templates',template.id+'.json'),'utf8'));
 assert.equal(JSON.stringify(file),JSON.stringify(template.layout));
 controls.get('template').value=template.id;controls.get('apply-template').onclick();
 assert.equal(t.getState().name,template.layout.name);
 assert.ok(t.getState().sections.length>=19);
 assert.equal(JSON.stringify(template),original);
 assert.ok(t.getState().sections.some(s=>s.display==='table'));
 const pages=controls.get('preview').children[0];assert.ok(pages.children.length>1);
 assert.ok(findAll(pages,n=>n.className==='page-grid').length>1);
 assert.ok(findAll(pages,n=>n.className==='release-section width-half').length>1);
 assert.ok(findAll(pages,n=>n.tagName==='TBODY'&&n.children.length>0).length>0);
 const roundtrip=t.validate(t.getState());assert.equal(roundtrip.sections[0].display,'grid3');assert.equal(roundtrip.sections[1].width,t.getState().sections[1].width);
 controls.get('save').onclick();assert.doesNotThrow(()=>t.validate(JSON.parse([...storage.values()][0])));
 controls.get('undo').onclick();assert.equal(JSON.stringify(t.getState()),baseline);
}
const badTable=JSON.parse(JSON.stringify(templates[0].layout));badTable.sections[0].display='table';assert.throws(()=>t.validate(badTable));
const legacy={version:1,name:'Old draft',sections:[]};assert.equal(t.validate(legacy).presentation.fontSize,11);
const badWidth=JSON.parse(JSON.stringify(templates[0].layout));badWidth.sections[0].width='huge';assert.throws(()=>t.validate(badWidth));
controls.get('template').value='masterlog';controls.get('apply-template').onclick();
controls.get('preview').clientWidth=408;controls.get('zoom').value='fit';t.resizePages();
assert.equal(controls.get('preview').children[0].children[0].style.zoom,'0.5');
t.setXML({documentElement:xml('OFP','',[xml('general','',[xml('flight_number','001'),xml('icao_airline','NAC')]),xml('navlog','',[xml('fix','',[xml('ident','ONE')]),xml('fix','',[xml('ident','TWO')])])])});t.renderPreview();
const preview=controls.get('preview');assert.ok(findAll(preview,n=>n.tagName==='TD'&&n.textContent==='ONE').length);assert.ok(findAll(preview,n=>n.tagName==='TD'&&n.textContent==='TWO').length);
assert.ok(findAll(preview,n=>n.tagName==='SPAN'&&n.textContent==='001').length);
console.log('PASS: editor logic plus all four templates, schema/path/format validation, source immutability, table previews, undo restoration, saved template round-trip, old draft compatibility and JSON/bundle parity. Column layouts, explicit page groups, table DOM, loaded record rendering, invalid width rejection and fit scaling also passed. Browser visual QA not performed.');
