const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('server.py', 'utf8');
assert(!source.includes('pdf-zoom-toolbar'));
assert(!source.includes('id="pdf-zoom-level"'));
assert(source.includes('#pdf-view{touch-action:pan-x pan-y;}'));
assert(source.includes("bindPdfPinch(document.getElementById('pdf-view'))"));
const handlers = {};
const container = {dataset:{}, addEventListener:(type,fn,options)=>{handlers[type]={fn,options};}};
const calls = [];
const context = vm.createContext({Math});
vm.runInContext('let _pdfApplyZoom = null;'+source.slice(source.indexOf('function bindPdfPinch('),source.indexOf('function _teardownPdfObserver')),context);
context.container = container;
context.apply = (scale, focal, preview)=>{calls.push({scale,focal,preview});context.apply.scale=scale;};
context.apply.scale = 1;
vm.runInContext('_pdfApplyZoom=apply;bindPdfPinch(container);',context);
let prevented=0;
const event = touches=>({touches,preventDefault:()=>prevented++});
const pair = (left,right)=>[{clientX:left,clientY:100},{clientX:right,clientY:100}];
handlers.touchstart.fn(event(pair(100,200)));
handlers.touchmove.fn(event(pair(50,250)));
assert.equal(calls[0].scale,2);
assert.equal(calls[0].preview,true);
assert.equal(calls[0].focal.x,150);
assert.equal(prevented,2);
handlers.touchend.fn(event([]));
assert.equal(calls[1].scale,2);
assert.equal(calls[1].preview,undefined); // finish requests sharp render
const previous=calls.length;
handlers.touchstart.fn(event([{clientX:10,clientY:10}]));
handlers.touchmove.fn(event([{clientX:15,clientY:10}]));
assert.equal(calls.length,previous); // ordinary single-finger scrolling is untouched
handlers.gesturechange.fn(event([]));assert.equal(prevented,3);
handlers.wheel.fn({ctrlKey:false});assert.equal(calls.length,previous);
handlers.wheel.fn({ctrlKey:true,deltaY:-10,clientX:80,clientY:90,preventDefault:()=>prevented++});
assert(calls.at(-1).scale>2);assert.equal(prevented,4);
assert.equal(handlers.touchmove.options.passive,false);
assert.equal(handlers.touchmove.options.capture,true);
assert.equal(handlers.touchstart.options.capture,true);
assert.equal(handlers.gestureend.options.capture,true);
const bannerEvent=event(pair(100,200));bannerEvent.target={id:'pdf-ffd-banner'};
handlers.touchstart.fn(bannerEvent);
handlers.touchmove.fn(event(pair(50,250)));
assert.equal(calls.at(-1).preview,true);
handlers.touchend.fn(event([]));
const afterBanner=calls.length;
handlers.touchstart.fn(event(pair(100,200)));
vm.runInContext('_pdfApplyZoom=null;',context);
handlers.touchmove.fn(event(pair(50,250))); // switching/closing a document cancels gesture
assert.equal(calls.length,afterBanner);
const beforeMissing=prevented;
handlers.touchstart.fn(event(pair(100,200)));
handlers.touchmove.fn(event(pair(50,250)));
assert.equal(prevented,beforeMissing+2); // block page zoom even while PDF is loading
console.log('PASS: PDF-only pinch routing, focal point, release render, native zoom prevention, single-finger scroll, trackpad pinch and teardown');
(async()=>{
  let paints=0;
  const slots=[];
  const container={clientWidth:424,scrollLeft:0,innerHTML:'',appendChild:s=>slots.push(s)};
  const page={getViewport:({scale})=>({width:600*scale,height:800*scale}),render:()=>{paints++;return {promise:Promise.resolve()};}};
  const ctx=vm.createContext({
    document:{getElementById:()=>container,createElement:tag=>tag==='canvas'?{style:{},getContext:()=>({})}:{
      style:{},dataset:{},innerHTML:'',appendChild(c){this.canvas=c;},querySelector(){return this.canvas;},
      getBoundingClientRect(){const width=parseFloat(this.style.width);return {top:0,bottom:width*4/3,left:12,width,height:width*4/3};},
    }},
    window:{devicePixelRatio:1,innerHeight:800,scrollBy:()=>{}},
    pdfjsLib:{getDocument:()=>({promise:Promise.resolve({numPages:1,getPage:async()=>page})})},
    IntersectionObserver:class{observe(){} disconnect(){}},
    bindPdfPinch:()=>{},
  });
  vm.runInContext('let _pdfRenderToken=0,_pdfObserver=null,_pdfApplyZoom=null,_pdfZoom="fit";function _teardownPdfObserver(){}\n'+source.slice(source.indexOf('async function renderPdfInline('),source.indexOf('// ---------------------------------------------------------------------\n// Tabbed PDF viewer')),ctx);
  await ctx.renderPdfInline(new Uint8Array());
  assert.equal(slots[0].style.width,'400px');assert.equal(paints,1);
  vm.runInContext('_pdfApplyZoom(2, null, true)',ctx);
  assert.equal(slots[0].style.width,'1200px');assert.equal(paints,1);
  vm.runInContext('_pdfApplyZoom(2)',ctx);
  await new Promise(resolve=>setImmediate(resolve));assert.equal(paints,2);
  vm.runInContext('_pdfApplyZoom(100, null, true)',ctx);assert.equal(slots[0].style.width,'1600px');
  vm.runInContext('_pdfApplyZoom(0.01, null, true)',ctx);assert.equal(slots[0].style.width,'400px');
  console.log('PASS: document widths, preview without rerender, sharp render after pinch and fit-width/4x bounds');
})().catch(e=>{console.error(e);process.exitCode=1;});
