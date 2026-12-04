// Native-workspace state and request tests without browser automation.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
class E{
 constructor(){this.children=[];this.value='';this.hidden=false;this.classList={toggle(){}};this.selectedOptions=[{textContent:'JetPlan'}];}
 append(...items){this.children.push(...items);}replaceChildren(...items){this.children=items;}
 setAttribute(){}removeAttribute(name){delete this[name];}querySelectorAll(){return [];}
 click(){this.clicked=true;}
}
const ids=new Map();const document={body:new E(),getElementById:id=>{if(!ids.has(id))ids.set(id,new E());return ids.get(id);},createElement:()=>new E()};
let lastPayload;const blobs=[];
const c={document,location:{protocol:'http:',hostname:'127.0.0.1'},window:{STUDIO_NATIVE_TOKEN:'test',dispatchEvent(){}},Event:class{},Blob:class{constructor(parts){this.parts=parts;blobs.push(this);}},URL:{createObjectURL:()=> 'blob:test',revokeObjectURL(){}},Uint8Array,atob,JSON,setTimeout:fn=>fn(),fetch:async(url,opts)=>{lastPayload=JSON.parse(opts.body);return {ok:true,json:async()=>({source:'ORIGINAL FLIGHT SOURCE',pdf:Buffer.from('%PDF-test').toString('base64'),pages:1,notice:'Native PDF'})};}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../release-builder/native.js'),'utf8'),c);
(async()=>{
 assert.equal(ids.get('native-generate').disabled,true);
 ids.get('native-format').value='jetplan';
 await ids.get('native-xml').onchange({target:{files:[{name:'sample.xml',size:15,text:async()=>'<OFP>TEST</OFP>'}],value:''}});
 assert.equal(ids.get('native-generate').disabled,false);
 await ids.get('native-generate').onclick();
 assert.equal(lastPayload.format,'jetplan');assert.equal(lastPayload.xml,'<OFP>TEST</OFP>');
 assert.equal(ids.get('native-source').value,'ORIGINAL FLIGHT SOURCE');assert.equal(ids.get('native-download').hidden,false);
 ids.get('native-source').value='EDITED SOURCE';await ids.get('native-update').onclick();
 assert.equal(lastPayload.source,'EDITED SOURCE');assert.equal(lastPayload.xml,undefined);
 ids.get('native-export').onclick();const exported=JSON.parse(blobs.at(-1).parts[0]);
 assert.equal(exported.engine,'original');assert.equal(exported.source,undefined);assert.equal(exported.xml,undefined);
 await ids.get('native-import').onchange({target:{files:[{size:100,text:async()=>JSON.stringify({version:1,engine:'original',format:'fos',replacements:[{find:'LABEL',replace:'NEW LABEL'}]})}],value:''}});
 assert.equal(ids.get('native-format').value,'fos');await ids.get('native-generate').onclick();
 assert.equal(lastPayload.replacements[0].replace,'NEW LABEL');
 console.log('PASS: native workspace XML load, renderer requests, source-only editing, template export excludes XML/source, reusable template import.');
})().catch(e=>{console.error(e);process.exitCode=1;});
