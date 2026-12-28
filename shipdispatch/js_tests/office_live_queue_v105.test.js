const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const wait=ms=>new Promise(r=>setTimeout(r,ms));
class El extends EventTarget{
 constructor(){super();this.dataset={revision:'0'};this.classList={toggle(){}};this.hidden=false;this.open=false;this.value='';this.textContent='';}
 getAttribute(){return null} hasAttribute(){return false}
 closest(){return null} querySelectorAll(){return []}
 focus(){} showModal(){this.open=true} close(){this.open=false}
 click(){this.dispatchEvent(new Event('click'))}
}
const els={},get=id=>els[id]??=new El(),doc=new EventTarget(),w=new EventTarget();
doc.getElementById=get;doc.querySelectorAll=()=>[];doc.body=new El();doc.activeElement=doc.body;doc.hidden=false;
const form=new El();form.querySelector=()=>({value:'CSRF'});
doc.querySelector=s=>s.includes('scan_add')?{closest:()=>form}:null;
let handler;w.DSOfficeScan={open(o){handler=o.onCode},isOpen(){return false}};w.dsUI=x=>x;
let fail=false,posts=[];
const fetch=async(url,opt)=>{
 if(opt?.method==='POST'){
  const code=opt.body.get('scan_codes');posts.push(code);
  assert.equal(opt.headers['X-DS-Live-Scan'],'1');
  if(fail){fail=false;return {ok:false,headers:{get:()=> 'application/json'},json:async()=>({ok:false,message:'Offline'})};}
  return {ok:true,headers:{get:()=> 'application/json'},json:async()=>({ok:true,added:code==='DUP'?0:1,review_error:code==='BAD'?'Order not found':''})};
 }
 return {ok:true,headers:{get:()=> 'application/json'},json:async()=>({revision:0})};
};
const ctx=vm.createContext({window:w,document:doc,location:{pathname:'/scan'},fetch,URLSearchParams,AbortController,Event,performance,Date,setTimeout,clearTimeout,setInterval:()=>1,matchMedia:()=>({matches:false}),console});
vm.runInContext(fs.readFileSync(path.resolve(__dirname,'../../static/js/live_scan.js'),'utf8'),ctx);
(async()=>{
 get('dsLivePhoneOpen').click();assert.equal(typeof handler,'function');
 assert.equal((await handler('GOOD')).accepted,true);
 assert.equal((await handler('DUP')).accepted,false);
 assert.match((await handler('BAD')).message,/Order not found/);
 fail=true;assert.match((await handler('RETRY')).message,/Pending codes/);
 await wait(5);assert.equal(get('dsInlineScanRetry').hidden,false);
 assert.equal((await handler('BLOCKED')).accepted,false);
 get('dsInlineScanRetry').click();await wait(5);
 assert.equal(get('dsInlineScanRetry').hidden,true);
 assert.deepEqual(posts,['GOOD','DUP','BAD','RETRY','RETRY']);
 // Existing keyboard scanner still reaches the same queue.
 get('dsInlineBarcodeInput').value='PC-123';
 form.dispatchEvent(new Event('submit',{cancelable:true}));await wait(5);
 assert.equal(posts.at(-1),'PC-123');
 console.log('PASS: live phone acknowledgement, review errors, duplicates, retained retry, PC scanner continuity.');
})().catch(e=>{console.error(e);process.exit(1)});
