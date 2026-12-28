/* Full-screen rider scanner. The camera never confirms an order by itself. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const tr = text => (window.dsTranslate || window.dsUI || (v => v))(text);
  const dialog=$('ds-camera-dialog'), readerEl=$('ds-camera-reader'), input=$('code'), button=$('scan');
  if(!dialog || !input || !button || button.closest('[hidden]')) return;
  const title=$('ds-camera-title'),status=$('ds-camera-status'), hint=$('ds-camera-hint'),
    codeLabel=$('ds-camera-code'), torch=$('ds-camera-torch'), retry=$('ds-camera-retry'), count=$('ds-camera-count'), number=$('ds-camera-number'), next=$('ds-camera-next');
  const params=new URL(location.href).searchParams;
  const mode=document.getElementById('rider-workflow')?.dataset.mode || (document.getElementById('report-find')?'report':'collect');
  const names={done:'Scan Done',inbound:'Scan to Inbound',report:'Scan & Report Problem',collect:'Scan Deliver'};
  title.textContent=tr(names[mode]||'Scan parcel');
  let engine=null, opening=null, stopping=null, generation=0, running=false, pending=false,
      continuing=false, requested=false, torchOn=false, torchBusy=false, recovery=0, last='', lastSeen=0;
  let savedCount=0,savedCodes=new Set();
  try{
    const initial=JSON.parse(sessionStorage.getItem('ds_camera_last_saved')||'null');
    if(initial && initial.mode===mode && Date.now()-initial.at<10000){last=initial.code;lastSeen=Date.now();}
    const c=JSON.parse(sessionStorage.getItem('ds_camera_count')||'null');
    if(params.get('scan')==='1' && c?.mode===mode && Date.now()-c.at<3600000){savedCount=Math.max(0,Number(c.count)||0);savedCodes=new Set(Array.isArray(c.codes)?c.codes:[]);}
  }catch(_){}
  function updateNumber(){count.textContent=String(savedCount);number.textContent=String(savedCount+1);}
  updateNumber();
  function state(kind,text,code=''){
    dialog.dataset.state=kind;status.textContent=tr(text);codeLabel.textContent=code;
    hint.textContent=kind==='scanning'?tr('Fit the barcode inside the frame'):kind==='checking'?tr('Checking parcel…'):'';
    retry.hidden=kind!=='unavailable';next.hidden=kind!=='error';
  }
  function setScanParam(enabled){
    continuing=enabled;
    try{const url=new URL(location.href);if(enabled)url.searchParams.set('scan','1');else url.searchParams.delete('scan');history.replaceState(history.state,'',url);}
    catch(_){}
  }
  function updateTorch(){
    torchOn=false;torch.setAttribute('aria-pressed','false');
    torch.querySelector('span').textContent=tr('Flash');
    const track=getTrack();
    let available=false;
    try{available=!!track?.getCapabilities?.().torch && typeof track.applyConstraints==='function';}catch(_){}
    torch.disabled=!available;torch.title=tr(available?'Flash':'Flash unavailable on this device');
    torch.setAttribute('aria-label',torch.title);
  }
  function getTrack(){
    const video=readerEl.querySelector('video');
    return video?.srcObject?.getVideoTracks?.()[0]||null;
  }
  async function toggleTorch(){
    const track=getTrack();if(!track||torch.disabled||torchBusy||!running)return;
    torchBusy=true;const desired=!torchOn;
    try{
      await track.applyConstraints({advanced:[{torch:desired}]});
      if(!running||track!==getTrack())return;
      const actual=track.getSettings?.().torch;
      if(typeof actual==='boolean'&&actual!==desired)throw Error('Torch unavailable');
      torchOn=desired;
      torch.setAttribute('aria-pressed',String(torchOn));
      torch.querySelector('span').textContent=tr(torchOn?'Flash on':'Flash');
    }catch(_){if(running){torch.disabled=true;torchOn=false;torch.setAttribute('aria-pressed','false');hint.textContent=tr('Flash unavailable on this device');}}
    finally{torchBusy=false;}
  }
  function releaseTracks(){
    const video=readerEl.querySelector('video');
    for(const t of video?.srcObject?.getTracks?.()||[]){try{t.stop();}catch(_){}}
  }
  async function stop(){
    if(stopping)return stopping;
    const current=engine;
    running=false;pending=false;recovery++;updateTorch();torch.disabled=true;
    if(!current)return;
    stopping=(async()=>{
      try{await current.stop();}catch(_){releaseTracks();}
      try{current.clear();}catch(_){}
      if(engine===current)engine=null;
    })();
    try{await stopping;}finally{stopping=null;}
  }
  function hide(){
    if(dialog.open)dialog.close();
    document.documentElement.classList.remove('ds-camera-open');
  }
  async function close(user=true){
    if(user){setScanParam(false);savedCount=0;savedCodes.clear();updateNumber();try{sessionStorage.removeItem('ds_camera_count');}catch(_){}}
    requested=false;generation++;pending=false;recovery++;hide();
    // If a permission request is still pending, its own generation guard
    // releases the track the instant it eventually resolves.
    if(!opening)await stop();
    if(user){button.focus({preventScroll:true});window.dispatchEvent(new Event('ds-scan-session-closed'));}
  }
  let libraryPromise=null;
  function library(){
    if(window.Html5Qrcode)return Promise.resolve(window.Html5Qrcode);
    if(libraryPromise)return libraryPromise;
    libraryPromise=new Promise((resolve,reject)=>{
      const script=document.createElement('script');
      script.src=dialog.dataset.library;script.async=true;
      let done=false;
      const finish=ok=>{if(done)return;done=true;clearTimeout(timer);if(ok&&window.Html5Qrcode)resolve(window.Html5Qrcode);else{script.remove();reject(Error('Scanner library unavailable'));}};
      const timer=setTimeout(()=>finish(false),12000);
      script.onload=()=>finish(true);script.onerror=()=>finish(false);
      document.head.appendChild(script);
    }).catch(err=>{libraryPromise=null;throw err;});
    return libraryPromise;
  }
  async function open(){
    if(requested && (opening||running))return;
    if(opening){requested=true;setScanParam(true);await opening;if(requested&&continuing)return open();return;}
    if(stopping)await stopping;
    requested=true;setScanParam(true);
    const token=++generation;
    if(!dialog.open){dialog.showModal();document.documentElement.classList.add('ds-camera-open');}
    state('starting','Opening camera…');torch.disabled=true;window.DSScanFeedback?.unlock();
    opening=(async()=>{
      try{
        if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia)throw Error('Camera requires HTTPS');
        const Html5Qrcode=await library();
        if(token!==generation||!requested)return;
        engine=new Html5Qrcode(readerEl.id,{verbose:false});
        await engine.start({facingMode:'environment'},{fps:15,disableFlip:true},value=>{
          if(!running||!requested||token!==generation||pending)return;
          const code=String(value||'').trim();
          if(!code)return;
          const now=Date.now();
          if(code===last && now-lastSeen<1200){lastSeen=now;return;}
          if(code.length>Number(input.maxLength>0?input.maxLength:100)){
            last=code;lastSeen=now;pending=true;rejectScan('Invalid tracking number.');return;
          }
          last=code;lastSeen=now;pending=true;
          // A report was already saved this session: don't count it twice.
          if(mode==='report'&&savedCodes.has(code)){rejectScan('You already scanned this parcel.');return;}
          state('checking','Checking parcel…',code);
          input.value=code;
          input.dispatchEvent(new Event('input',{bubbles:true}));
        },()=>{});
        if(token!==generation||!requested){await stop();return;}
        running=true;pending=false;if(last)lastSeen=Date.now();state('scanning','Ready to scan');updateTorch();window.DSScanFeedback?.unlock();
      }catch(_){
        await stop();
        if(token===generation&&requested){state('unavailable','Camera unavailable. Check HTTPS and camera permissions, or enter the barcode manually.');}
      }
    })();
    try{await opening;}finally{opening=null;}
  }
  function rejectScan(text){
    if(!requested||!pending)return false;
    recovery++;
    state('error',text,last);window.DSScanFeedback?.play('error');
    // Keep the actual cause and red cross visible until the rider chooses Next.
    return true;
  }
  function nextScan(){
    if(!requested||!pending||dialog.dataset.state!=='error')return;
    recovery++;lastSeen=Date.now();input.value='';
    input.dispatchEvent(new Event('input',{bubbles:true}));
    pending=false;
    if(running)state('scanning','Ready to scan');
    else{requested=false;open();}
  }
  function acceptScan(fast=false){
    if(!requested||!pending)return Promise.resolve(false);
    const current=++recovery;
    state('success','Parcel found',last);window.DSScanFeedback?.play('success');
    return new Promise(resolve=>setTimeout(async()=>{
      if(current===recovery&&requested){await close(false);resolve(true);}
      else resolve(false);
    },fast?520:650));
  }
  function recordSaved(code){
    if(!continuing)return;
    if(savedCodes.has(code))return;
    savedCodes.add(code);savedCount++;updateNumber();
    try{
      sessionStorage.setItem('ds_camera_last_saved',JSON.stringify({mode,code,at:Date.now()}));
      sessionStorage.setItem('ds_camera_count',JSON.stringify({mode,count:savedCount,codes:[...savedCodes],at:Date.now()}));
    }catch(_){}
  }
  function resumeURL(value){
    const url=new URL(value,location.href);
    if(continuing)url.searchParams.set('scan','1');else url.searchParams.delete('scan');
    return url.href;
  }
  window.DSScanner={open,accept:acceptScan,reject:rejectScan,awaiting:()=>pending&&requested,continuing:()=>continuing,recordSaved,resumeURL,nextNumber:()=>savedCount+1};
  button.addEventListener('click',()=>{if(!continuing){savedCount=0;savedCodes.clear();updateNumber();}open();});
  $('ds-camera-close').addEventListener('click',()=>close(true));
  next.addEventListener('click',nextScan);
  retry.addEventListener('click',()=>{if(!opening&&!running){requested=false;open();}});
  torch.addEventListener('click',toggleTorch);
  dialog.addEventListener('cancel',e=>{e.preventDefault();close(true);});
  window.addEventListener('pagehide',()=>{requested=false;generation++;releaseTracks();if(!opening)stop();hide();});
  // Stop live camera while the document is backgrounded. On return, resume
  // only if the scanner was open, never interrupt a proof/confirmation form.
  let suspended=false;
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden&&requested&&running&&!pending){suspended=true;requested=false;generation++;stop();}
    else if(!document.hidden&&suspended){suspended=false;if(continuing)open();}
  });
  window.addEventListener('pageshow',e=>{if(e.persisted&&continuing&&params.get('scan')==='1'&&!input.value.trim())open();});
  if(mode==='report'&&params.get('scan')==='1'&&params.get('saved')==='1'){
    continuing=true;
    try{const saved=sessionStorage.getItem('ds_camera_pending_report');if(saved){recordSaved(saved);last=saved;lastSeen=Date.now();sessionStorage.removeItem('ds_camera_pending_report');}
      const url=new URL(location.href);url.searchParams.delete('saved');history.replaceState(history.state,'',url);
    }catch(_){}
  }
  // Auto-open when entering from a scan action or after a successful save.
  // Explicit code URLs stay on the normal confirmation form.
  if(params.get('scan')==='1'&&!input.value.trim())setTimeout(open,0);
})();
