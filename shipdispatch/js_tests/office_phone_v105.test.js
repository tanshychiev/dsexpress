/* Simulated DOM/decoder and HTTP; physical camera compatibility needs device testing. */
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const root=path.resolve(__dirname,'../..'),wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
class El extends EventTarget {
  constructor(){super();this.dataset={};this.attrs={};this.hidden=false;this.disabled=false;this.textContent='';this.value='';this.open=false;this.classList={add(){},remove(){},toggle(){}};}
  setAttribute(k,v){this.attrs[k]=String(v)} getAttribute(k){return this.attrs[k]}
  querySelector(s){return s==='video'?this.video:this.nodes?.[s]}
  querySelectorAll(){return []}
  showModal(){this.open=true} close(){this.open=false;this.dispatchEvent(new Event('close'))}
  focus(){} click(){this.dispatchEvent(new Event('click'))}
}
const doc=new EventTarget(),w=new EventTarget(),modal=new El(),reader=new El();
modal.nodes={'#ds-office-reader':reader,h2:new El(),'[data-number]':new El(),'[data-close]':new El(),'[data-status]':new El(),'[data-code]':new El(),'[data-count]':new El(),'[data-torch]':new El(),'[data-next]':new El(),'[data-retry]':new El()};
doc.createElement=()=>modal;doc.body={append(){}};doc.documentElement=new El();doc.readyState='complete';doc.querySelectorAll=()=>[];
let lit=false,stopped=false,decode,starts=0;
const track={getCapabilities:()=>({torch:true}),getSettings:()=>({torch:lit}),applyConstraints:async x=>{lit=x.advanced[0].torch},stop(){stopped=true}};
reader.video={srcObject:{getVideoTracks:()=>[track],getTracks:()=>[track]}};
w.isSecureContext=true;w.dsUI=x=>x;w.Html5Qrcode=class{async start(_,__,cb){starts++;decode=cb;}async stop(){stopped=true;}clear(){}};
const ctx=vm.createContext({window:w,document:doc,navigator:{mediaDevices:{getUserMedia(){}}},Event,setTimeout,clearTimeout,Date,console,Promise});
vm.runInContext(fs.readFileSync(path.join(root,'static/js/office_phone_scan_v105.js'),'utf8'),ctx);
const el=s=>modal.nodes[s];
(async()=>{
 const codes=[];w.DSOfficeScan.open({onCode:async c=>{codes.push(c);return {accepted:c!=='BAD',message:c==='BAD'?'Wrong batch':'Added'};}});
 await wait(5);assert.equal(modal.open,true);assert.equal(el('[data-number]').textContent,1);
 el('[data-torch]').click();await wait(5);assert.equal(lit,true);
 decode('BAD');await wait(5);assert.equal(modal.dataset.state,'error');assert.equal(el('[data-number]').textContent,1);
 decode('GOOD');await wait(5);assert.deepEqual(codes,['BAD']);
 el('[data-next]').click();decode('GOOD');await wait(5);assert.equal(el('[data-number]').textContent,2);
 await wait(680);decode('GOOD');await wait(5);assert.deepEqual(codes,['BAD','GOOD']);
 decode('GOOD2');await wait(5);assert.equal(el('[data-number]').textContent,3);
 el('[data-close]').click();await wait(5);assert.equal(stopped,true);assert.equal(modal.open,false);
 w.DSOfficeScan.open({single:true,onCode:async c=>({accepted:true})});await wait(5);decode('LOOKUP');await wait(5);assert.equal(modal.dataset.state,'success');assert.equal(modal.open,true);await wait(680);assert.equal(modal.open,false);
 // Late result from old session must not affect newly opened session.
 let resolveLate;w.DSOfficeScan.open({onCode:()=>new Promise(r=>resolveLate=r)});await wait(5);decode('LATE');await wait(5);w.DSOfficeScan.close();await wait(5);
 w.DSOfficeScan.open({onCode:()=>({accepted:true})});await wait(5);resolveLate({accepted:true});await wait(5);assert.equal(el('[data-number]').textContent,1);w.DSOfficeScan.close();
 assert.ok(starts>=4);console.log('PASS: PC count, persistent error, Next, repeated frame suppression, actual torch constraint, camera release, single and stale response.');
})().catch(e=>{console.error(e);process.exit(1)});
