/* Run: node shipdispatch/js_tests/scan_v104.test.js
 * Simulated DOM, QR reader and MediaStream: checks state logic, not physical hardware.
 */
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const root=path.resolve(__dirname,'../..');
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
class El extends EventTarget{
  constructor(){super();this.dataset={};this.hidden=false;this.disabled=false;this.value='';this.textContent='';this.attrs={};this.open=false;this.videoWidth=640;this.videoHeight=480;this.span={textContent:''};}
  setAttribute(k,v){this.attrs[k]=String(v)}
  getAttribute(k){return this.attrs[k]}
  removeAttribute(k){delete this.attrs[k]}
  querySelector(s){return s==='span'?this.span:s==='video'?this.video:this.nodes?.[s.slice(1)]}
  closest(){return null}
  showModal(){this.open=true}
  close(){this.open=false}
  focus(){}
  async play(){}
  click(){this.dispatchEvent(new Event('click'))}
}
function fixture(){
  const els={};const get=id=>els[id]??=(new El());
  const session=new Map();
  const storage={getItem:k=>session.get(k)??null,setItem:(k,v)=>session.set(k,v),removeItem:k=>session.delete(k)};
  const w=new EventTarget(),loc={href:'https://example.test/scan'},doc=new EventTarget();
  doc.getElementById=get;doc.documentElement={classList:{add(){},remove(){}}};
  const context=vm.createContext({window:w,document:doc,location:loc,history:{state:null,replaceState(_,__,url){loc.href=String(url)}},
    sessionStorage:storage,navigator:{mediaDevices:{}},URL,Event,setTimeout,clearTimeout,Date,console,Promise});
  w.isSecureContext=true;w.dsTranslate=x=>x;w.DSScanFeedback={play(){},unlock(){}};
  return{get,storage,loc,w,doc,context};
}
function run(f,name){vm.runInContext(fs.readFileSync(path.join(root,'static/js',name),'utf8'),f.context,{filename:name});}
function trackFixture(){
  let lit=false,stopped=false;
  const track={getCapabilities:()=>({torch:true}),getSettings:()=>({torch:lit}),applyConstraints:async c=>{lit=c.advanced[0].torch},stop(){stopped=true}};
  const stream={getVideoTracks:()=>[track],getTracks:()=>[track]};
  return{track,stream,lit:()=>lit,stopped:()=>stopped};
}
async function scanner(){
  const f=fixture();const {get,w,context,storage}=f;
  // No workflow root/report form so scanner uses collection mode.
  f.doc.getElementById=id=>['rider-workflow','report-find'].includes(id)?null:get(id);
  const media=trackFixture();get('ds-camera-reader').video={srcObject:media.stream};get('code').maxLength=50;
  context.navigator.mediaDevices.getUserMedia=async()=>media.stream;
  let decode;
  w.Html5Qrcode=class{async start(_,__,cb){decode=cb}async stop(){}clear(){}};
  run(f,'shipper_scanner_v9.js');
  await w.DSScanner.open();
  assert.equal(get('ds-camera-number').textContent,'1');
  decode('DS-A');
  assert.equal(w.DSScanner.awaiting(),true);
  w.DSScanner.reject('Another shipper already scanned this parcel: Rider Two');
  assert.equal(get('ds-camera-next').hidden,false);
  assert.equal(get('ds-camera-dialog').dataset.state,'error');
  await wait(1450);
  assert.equal(get('ds-camera-dialog').dataset.state,'error');
  decode('DS-B');assert.equal(get('code').value,'DS-A'); // no new scans before Next
  get('ds-camera-next').click();
  assert.equal(get('ds-camera-dialog').dataset.state,'scanning');
  assert.equal(get('ds-camera-number').textContent,'1');
  decode('DS-B');
  assert.equal(await w.DSScanner.accept(true),true);
  w.DSScanner.recordSaved('DS-B');
  assert.equal(w.DSScanner.nextNumber(),2);
  w.DSScanner.recordSaved('DS-B');assert.equal(w.DSScanner.nextNumber(),2);
  assert.equal(JSON.parse(storage.getItem('ds_camera_count')).count,1);
  await w.DSScanner.open();assert.equal(get('ds-camera-number').textContent,'2');
  get('ds-camera-torch').click();await wait(10);assert.equal(media.lit(),true);
  assert.equal(get('ds-camera-torch').getAttribute('aria-pressed'),'true');
}
async function photo(){
  const f=fixture();const {get,w,context}=f;const dialog=get('ds-proof-camera');
  dialog.nodes=new Proxy({},{get:(_,k)=>get(k)});
  const media=trackFixture();let illuminatedAtCapture=false;
  context.navigator.mediaDevices.getUserMedia=async()=>media.stream;
  context.File=class{constructor(parts,name,opts){this.name=name;this.type=opts.type;this.size=parts[0].size}};
  context.DataTransfer=class{constructor(){this.files=[];this.items={add:file=>this.files.push(file)}}};
  context.URL={createObjectURL:()=> 'blob:test',revokeObjectURL(){}};
  f.doc.createElement=()=>({width:0,height:0,getContext:()=>({fillRect(){},drawImage(){illuminatedAtCapture=media.lit()}}),toBlob(cb){cb({size:123})}});
  w.DSScanner={nextNumber:()=>2};let submitted=false;
  const input=new El();input.files=[];
  const form={requestSubmit(){submitted=true}};
  run(f,'shipper_fast_photo_v103.js');
  const camera=w.DSFastPhoto.mount({input,form,meta:()=>({code:'DS-B',address:'PP',phone:'012345678',cod:2}),canSubmit:()=>true});
  await camera.open();
  assert.equal(get('ds-proof-number').textContent,'2');
  assert.equal(get('ds-proof-fallback').hidden,true);
  assert.equal(get('ds-proof-torch').hidden,false);
  get('ds-proof-torch').click();await wait(155);
  assert.equal(media.lit(),true);assert.equal(get('ds-proof-torch').getAttribute('aria-pressed'),'true');
  get('ds-proof-shutter').click();await wait(20);
  assert.equal(illuminatedAtCapture,true);assert.equal(media.stopped(),true);
  assert.equal(input.files.length,1);assert.equal(submitted,false);
  get('ds-proof-confirm').click();assert.equal(submitted,true);
}
(async()=>{await scanner();await photo();console.log('PASS: PC numbering, persistent error + Next, duplicate count, real torch constraint and lit-frame capture (simulated hardware).')})().catch(e=>{console.error(e);process.exit(1)});
