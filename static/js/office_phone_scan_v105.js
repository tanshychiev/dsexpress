/* Shared staff camera scanner. Camera reads codes; existing forms own all writes. */
(() => {
  'use strict';
  const t = s => (window.dsTranslate || window.dsUI || (v => v))(s);
  let modal, reader, status, codeLabel, countLabel, torch, next, retry, title;
  let active = null, engine = null, starting = null, stopping = null, libraryPromise;
  let generation = 0, running = false, busy = false, held = false, accepted = 0, last = '', seenAt = 0, torchBusy = false;
  function build() {
    if (modal) return;
    modal = document.createElement('dialog');
    modal.id = 'ds-office-camera'; modal.setAttribute('aria-labelledby','ds-office-camera-title');
    modal.innerHTML = '<header><div class="ds-office-camera-count">PC <b data-number>1</b></div><h2 id="ds-office-camera-title"></h2><button type="button" data-close>×</button></header><div class="ds-office-camera-view"><div id="ds-office-reader"></div><div class="ds-office-camera-frame" aria-hidden="true"><div class="ds-office-camera-result"><span class="ds-office-result-ok">✓</span><span class="ds-office-result-bad">×</span></div></div></div><div class="ds-office-camera-tools"><button type="button" data-torch aria-pressed="false" disabled>ϟ</button></div><section class="ds-office-camera-feedback"><strong data-status role="status" aria-live="polite"></strong><small data-code></small><button type="button" data-next hidden></button><button type="button" data-retry hidden></button><small data-count></small></section>';
    document.body.append(modal);
    const q = s => modal.querySelector(s);
    reader=q('#ds-office-reader'); title=q('h2'); status=q('[data-status]'); codeLabel=q('[data-code]'); countLabel=q('[data-count]'); torch=q('[data-torch]'); next=q('[data-next]'); retry=q('[data-retry]');
    q('[data-close]').setAttribute('aria-label',t('Close scanner'));
    q('[data-close]').addEventListener('click',close);
    modal.addEventListener('cancel',e=>{e.preventDefault();close();});
    modal.addEventListener('close',()=>{if(!modal.open && active)close();});
    next.textContent=t('Next scan'); retry.textContent=t('Retry camera');
    next.addEventListener('click',()=>{held=false;state('scanning','Fit the barcode inside the frame');});
    retry.addEventListener('click',()=>{if(active) start();});
    torch.addEventListener('click',toggleTorch);
  }
  function state(kind, message, code='') {
    modal.dataset.state=kind;status.textContent=t(message);codeLabel.textContent=code;
    next.hidden=kind!=='error';retry.hidden=kind!=='unavailable';
    countLabel.textContent='✓ '+accepted+' '+t('Codes accepted this session');
    modal.querySelector('[data-number]').textContent=accepted+1;
  }
  function track(){return reader?.querySelector('video')?.srcObject?.getVideoTracks?.()[0];}
  function torchReset(){torch.disabled=true;torch.setAttribute('aria-pressed','false');torch.textContent='ϟ '+t('Flash');}
  function torchReady(){torchReset();try{torch.disabled=!track()?.getCapabilities?.().torch;}catch(_){}}
  async function toggleTorch(){
    const tr=track();if(!tr||torchBusy||torch.disabled)return;
    const token=generation, desired=torch.getAttribute('aria-pressed')!=='true';
    torchBusy=true;
    try{await tr.applyConstraints({advanced:[{torch:desired}]});if(token!==generation||tr!==track())return;
      if(typeof tr.getSettings?.().torch==='boolean'&&tr.getSettings().torch!==desired)throw Error();
      torch.setAttribute('aria-pressed',String(desired));torch.textContent='ϟ '+t(desired?'Flash on':'Flash');
    }catch(_){if(token===generation){torchReset();torch.title=t('Flash unavailable on this device');}}
    finally{torchBusy=false;}
  }
  function release(){for(const tr of reader?.querySelector('video')?.srcObject?.getTracks?.()||[]){try{tr.stop();}catch(_){}}}
  async function stop(){
    if(stopping)return stopping;
    running=false;const e=engine;engine=null;if(torch)torchReset();
    if(!e)return;
    stopping=(async()=>{try{await e.stop();}catch(_){release();}try{e.clear();}catch(_){} })();
    try{await stopping;}finally{stopping=null;}
  }
  function close(){
    if(!active)return;
    const opener=active.opener;active=null;generation++;running=false;
    if(modal.open)modal.close();document.documentElement.classList.remove('ds-office-camera-open');release();
    if(!starting)stop();
    opener?.focus?.({preventScroll:true});
  }
  function library(){
    if(window.Html5Qrcode)return Promise.resolve(window.Html5Qrcode);
    if(!libraryPromise)libraryPromise=new Promise((resolve,reject)=>{
      const script=document.createElement('script');script.src='https://unpkg.com/html5-qrcode@2.3.8/html5-qrcode.min.js';script.async=true;
      let done=false;const finish=ok=>{if(done)return;done=true;clearTimeout(timer);if(ok&&window.Html5Qrcode)resolve(window.Html5Qrcode);else{script.remove();reject(Error('Scanner library unavailable'));}};
      const timer=setTimeout(()=>finish(false),12000);script.onload=()=>finish(true);script.onerror=()=>finish(false);document.head.append(script);
    }).catch(e=>{libraryPromise=null;throw e;});
    return libraryPromise;
  }
  async function decoded(value,token){
    if(!active||!running||token!==generation)return;
    const code=String(value||'').trim();if(!code)return;
    const now=Date.now();if(code===last&&now-seenAt<1300){seenAt=now;return;}
    if(busy||held)return;
    last=code;seenAt=now;busy=true;state('checking','Checking parcel…',code);
    try{
      const result=code.length>(active.maxLength||160) || /[\r\n]/.test(code) ? {accepted:false,message:'Invalid tracking number.'} : await active.onCode(code);
      if(token!==generation||!active)return;
      if(!result?.accepted){held=true;state('error',result?.message||'Scan could not be saved.',code);window.DSScanFeedback?.play?.("error");return;}
      accepted++;state('success',result.message||'Added to scan list:',code);
      window.DSScanFeedback?.play?.("success");
      await new Promise(resolve=>setTimeout(resolve,650));
      if(token===generation&&active){if(active.single){close();return;}state('scanning','Fit the barcode inside the frame');}
    }catch(e){if(token===generation&&active){held=true;state('error',e.message||'Scan could not be saved.',code);window.DSScanFeedback?.play?.('error');}}
    finally{if(token===generation)busy=false;}
  }
  async function start(){
    if(!active||starting||running)return;
    const token=generation;state('starting','Opening camera…');torchReset();
    starting=(async()=>{
      try{
        if(stopping)await stopping;
        if(!active||token!==generation)return;
        if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia)throw Error('Camera requires HTTPS');
        const Scanner=await library();if(!active||token!==generation)return;
        engine=new Scanner(reader.id,{verbose:false});
        await engine.start({facingMode:'environment'},{fps:15,disableFlip:true},value=>decoded(value,token),()=>{});
        if(!active||token!==generation){await stop();return;}
        running=true;torchReady();state('scanning','Fit the barcode inside the frame');
      }catch(e){await stop();if(active&&token===generation)state('unavailable',e.message==='Camera requires HTTPS'?e.message:'Camera unavailable. Allow camera access, or close and use PC / manual scan.');}
    })();
    try{await starting;}finally{starting=null;if(active&&token!==generation)start();}
  }
  function open(options){
    if(active)return;
    build();window.DSScanFeedback?.unlock?.();active=options;generation++;accepted=0;held=false;busy=false;last='';seenAt=0;
    title.textContent=t(options.title||'Phone camera');modal.showModal();document.documentElement.classList.add('ds-office-camera-open');start();
  }
  window.DSOfficeScan={open,close,isOpen:()=>!!active,labelCards};
  window.addEventListener('pagehide',close);
  function staged(field,code,mode){
    if(field.disabled||field.readOnly)return {accepted:false,message:'Scan field is unavailable.'};
    if(mode==='batch'){
      const lines=field.value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
      if(lines.includes(code))return {accepted:false,message:'Already in scan list:'};
      const value=field.value.trimEnd()+(field.value.trim()?'\n':'')+code+'\n';
      if(field.maxLength>0&&value.length>field.maxLength)return {accepted:false,message:'Scan list is full. Review before scanning more.'};
      field.value=value;
    }else field.value=code;
    field.dispatchEvent(new Event('input',{bubbles:true}));field.dispatchEvent(new Event('change',{bubbles:true}));
    return {accepted:true,message:mode==='batch'?'Captured for review. Add codes to continue.':'Code captured'};
  }
  function init(){
    document.querySelectorAll('[data-ds-phone-field]').forEach(field=>{
      const mode=field.dataset.dsPhoneField;
      const button=document.createElement('button');button.type='button';button.className='ds-office-camera-button';button.textContent='▣ '+t('Phone camera');
      field.insertAdjacentElement('afterend',button);
      button.addEventListener('click',()=>open({opener:button,title:field.dataset.dsPhoneTitle||'Scan parcel',single:mode==='single',maxLength:mode==='single'&&field.maxLength>0?field.maxLength:160,
        onCode:code=>mode==='inbound'?window.DSInboundPhoneScan?.(code)||{accepted:false,message:'Inbound preview unavailable.'}:staged(field,code,mode)}));
    });
    document.querySelectorAll('[data-ds-mobile-cards]').forEach(labelCards);
  }
  function labelCards(table){
      const headers=table.tHead?.rows;if(!headers||headers.length!==1)return;
      const labels=[...headers[0].cells].map(cell=>cell.textContent.trim()||(cell.querySelector('input[type=checkbox]')?t('Select'):''));
      const controls=[...headers[0].cells].filter(cell=>cell.querySelector('input,button,a,select'));
      table.classList.toggle('ds-office-header-controls',controls.length>0);
      controls.forEach(cell=>{cell.classList.add('ds-office-header-control');cell.dataset.dsLabel=cell.querySelector('input')?.getAttribute('aria-label')||t('Select all');});
      if([...headers[0].cells].some(c=>c.colSpan!==1||c.rowSpan!==1))return;
      const rows=[...table.tBodies].flatMap(body=>[...body.rows]);
      if(rows.some(r=>[...r.cells].some(c=>c.rowSpan!==1)|| (r.cells.length!==labels.length && !(r.cells.length===1&&r.cells[0].colSpan>=labels.length)) || (r.cells.length===labels.length&&[...r.cells].some(c=>c.colSpan!==1))))return;
      rows.forEach(r=>[...r.cells].forEach((cell,i)=>{if(cell.colSpan===1)cell.dataset.dsLabel=labels[i]||'';else cell.classList.add('ds-office-span');}));
      table.classList.add('ds-office-card-table');
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
