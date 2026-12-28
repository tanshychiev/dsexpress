/* Fast camera proof: compressed on device before upload; never auto-confirms an order. */
(() => {
  'use strict';
  if(window.DSFastPhoto)return;
  const tr=s=>(window.dsTranslate||window.dsUI||(v=>v))(s);
  const MAX=1600, TARGET=400*1024;
  const jobs=new WeakMap();
  const blobFrom=(canvas,quality)=>new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('Photo conversion failed')),'image/jpeg',quality));
  async function encode(source,w,h){
    const scale=Math.min(1,MAX/Math.max(w,h));
    if(!w||!h)throw Error('Empty photo');
    const c=document.createElement('canvas');
    c.width=Math.max(1,Math.round(w*scale));c.height=Math.max(1,Math.round(h*scale));
    const ctx=c.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(source,0,0,c.width,c.height);
    let b=await blobFrom(c,.78);
    if(b.size>TARGET)b=await blobFrom(c,.67);
    if(b.size>TARGET)b=await blobFrom(c,.56);
    c.width=c.height=1;
    return new File([b],'parcel-proof.jpg',{type:'image/jpeg'});
  }
  async function compress(file){
    if(!file||!file.size)return file;
    if(file.type==='image/jpeg'&&file.size<=TARGET)return file;
    let bitmap,url;
    try{
      if(window.createImageBitmap){try{bitmap=await createImageBitmap(file,{imageOrientation:'from-image'});}catch(_){}}
      if(bitmap)return (await encode(bitmap,bitmap.width,bitmap.height));
      url=URL.createObjectURL(file);
      const im=new Image();await new Promise((resolve,reject)=>{im.onload=resolve;im.onerror=reject;im.src=url;});
      const out=await encode(im,im.naturalWidth,im.naturalHeight);
      return out.size<file.size?out:file;
    }catch(_){return file;}finally{bitmap?.close?.();if(url)URL.revokeObjectURL(url);}
  }
  function prepare(input){
    const original=input?.files?.[0];if(!original)return Promise.resolve(null);
    let job=jobs.get(input);
    if(job?.original===original)return job.promise;
    job={original,prepared:null};
    job.promise=compress(original).then(file=>{job.prepared=file;return file;});
    jobs.set(input,job);return job.promise;
  }
  async function formData(form){
    const input=form.querySelector('input[type=file][name=photo]');
    const original=input?.files?.[0],file=await prepare(input);
    if(original!==input?.files?.[0])throw Error(tr('Photo changed. Please submit again.'));
    const fd=new FormData(form);
    if(file)fd.set('photo',file,file.name);
    return fd;
  }
  function uploadJSON(url,fields,onProgress){
    return new Promise((resolve,reject)=>{
      const xhr=new XMLHttpRequest();
      xhr.open('POST',url);xhr.setRequestHeader('X-Requested-With','XMLHttpRequest');xhr.timeout=90000;
      xhr.upload.onprogress=e=>{if(e.lengthComputable)onProgress?.(Math.min(100,Math.round(100*e.loaded/e.total)));};
      xhr.upload.onload=()=>onProgress?.(100);
      xhr.onload=()=>{
        let result;try{result=JSON.parse(xhr.responseText);}catch(_){reject(Error(tr('Session expired or server unavailable. Refresh and try again.')));return;}
        if(xhr.status<200||xhr.status>=300||!result.ok){reject(Error(result.error||tr('Unable to save.')));return;}
        resolve(result);
      };
      xhr.onerror=xhr.ontimeout=xhr.onabort=()=>reject(Error(tr('Connection interrupted. Check the saved order before retrying.')));
      xhr.send(fields);
    });
  }
  // For traditional POSTs (reports and pickup), compress once before native navigation.
  function nativeForm(form){
    const input=form.querySelector('input[type=file][name=photo]');if(!input)return;
    let ready=false,waiting=false,navigating=false;
    input.addEventListener('change',()=>{ready=false;prepare(input);});
    form.addEventListener('formdata',e=>{
      const job=jobs.get(input);
      if(job&&job.original===input.files[0]&&job.prepared)e.formData.set('photo',job.prepared,job.prepared.name);
    });
    form.addEventListener('submit',e=>{
      if(e.defaultPrevented)return;
      if(navigating||waiting){e.preventDefault();return;}
      if(!input.files[0])return;
      if(ready){navigating=true;form.setAttribute('aria-busy','true');return;}
      e.preventDefault();waiting=true;const submitter=e.submitter,original=input.files[0];form.setAttribute('aria-busy','true');
      const status=form.querySelector('#rp-status');if(status)status.textContent=tr('Preparing photo…');
      prepare(input).then(()=>{
        waiting=false;form.removeAttribute('aria-busy');if(input.files[0]!==original)return;
        if(status)status.textContent=tr('Uploading photo…');ready=true;
        if(form.requestSubmit)form.requestSubmit(submitter||undefined);
        else if(submitter)submitter.click();
      });
    });
    window.addEventListener('pageshow',()=>{navigating=false;waiting=false;form.removeAttribute('aria-busy');});
  }
  function nextParcelNumber(){
    if(window.DSScanner?.nextNumber)return window.DSScanner.nextNumber();
    try{
      if(new URL(location.href).searchParams.get('scan_flow')==='1'){
        const count=JSON.parse(sessionStorage.getItem('ds_camera_count')||'null');
        if(count?.mode==='report'&&Date.now()-count.at<3600000)return Math.max(0,Number(count.count)||0)+1;
      }
    }catch(_){}
    return 1;
  }
  function mount({input,form,meta,canSubmit=()=>false,submitLabel='Submit',continueLabel='Continue',onContinue=()=>{}}){
    const d=document.getElementById('ds-proof-camera');
    if(!d||!input||!form)return {open:()=>{},reset:()=>{}};
    const q=id=>d.querySelector('#'+id);
    const video=q('ds-proof-video'),image=q('ds-proof-preview'),status=q('ds-proof-status'),shutter=q('ds-proof-shutter'),take=q('ds-proof-retake'),confirm=q('ds-proof-confirm'),fallback=q('ds-proof-fallback'),retry=q('ds-proof-retry'),torch=q('ds-proof-torch');
    let stream=null,token=0,url=null,opening=false,torchOn=false,torchBusy=false,flashWanted=false;
    function getTrack(){return stream?.getVideoTracks?.()[0];}
    function canFlash(track){
      try{const caps=track?.getCapabilities?.();return !!(caps?.torch===true||Array.isArray(caps?.torch)&&caps.torch.includes(true))&&typeof track.applyConstraints==='function';}catch(_){return false;}
    }
    function renderFlash(){
      const available=canFlash(getTrack());
      torch.disabled=!available||torchBusy;torch.setAttribute('aria-pressed',String(torchOn));
      torch.querySelector('span').textContent=tr(!available?'Flash unavailable on this device':torchOn?'Flash on':'Flash');
      torch.title=tr(!available?'Flash unavailable on this device':torchOn?'Flash on':'Flash');
      if(d.dataset.stage==='live')shutter.disabled=!video.videoWidth||torchBusy;
    }
    async function setFlash(desired){
      const track=getTrack();if(!canFlash(track)||torchBusy)return;
      const current=token;torchBusy=true;renderFlash();
      try{
        // Real continuous rear-camera illumination. The captured frame is read while lit.
        await track.applyConstraints({advanced:[{torch:desired}]});
        if(current!==token||track!==getTrack())return;
        const actual=track.getSettings?.().torch;
        if(typeof actual==='boolean'&&actual!==desired)throw Error('Torch unavailable');
        torchOn=desired;flashWanted=desired;
        if(desired)await new Promise(resolve=>setTimeout(resolve,120));
      }catch(_){
        if(current===token){torchOn=false;flashWanted=false;status.textContent=tr('Flash unavailable on this device');}
      }finally{if(current===token){torchBusy=false;renderFlash();}}
    }
    function stop(){
      for(const t of stream?.getTracks()||[])t.stop();stream=null;video.srcObject=null;
      torchOn=false;torchBusy=false;renderFlash();
    }
    function clear(){if(url)URL.revokeObjectURL(url);url=null;image.removeAttribute('src');}
    function close(){token++;opening=false;flashWanted=false;stop();clear();if(d.open)d.close();}
    function setStage(stage,text){
      d.dataset.stage=stage;video.hidden=stage!=='live';image.hidden=stage!=='photo';
      shutter.hidden=stage!=='live';shutter.disabled=stage!=='live'||!video.videoWidth;
      take.hidden=stage!=='photo';confirm.hidden=stage!=='photo';
      fallback.hidden=stage!=='error';retry.hidden=stage!=='error';torch.hidden=stage!=='live';status.textContent=tr(text);renderFlash();
    }
    async function open(){
      if(opening)return;
      const values=meta()||{};
      q('ds-proof-number').textContent=String(nextParcelNumber());
      q('ds-proof-code').textContent=values.code||'';
      q('ds-proof-address').textContent=values.address||'—';
      q('ds-proof-phone').textContent=values.phone||'—';
      q('ds-proof-cod').textContent=values.cod==null?'—':'$'+Number(values.cod).toFixed(2);
      if(!d.open){try{d.showModal();}catch(_){return;}}
      const current=++token;opening=true;stop();clear();setStage('opening','Opening camera…');
      try{
        if(!navigator.mediaDevices?.getUserMedia)throw Error('Camera unavailable');
        const next=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:1600},height:{ideal:1200}}});
        if(token!==current){next.getTracks().forEach(t=>t.stop());return;}
        stream=next;video.hidden=false;video.srcObject=stream;await video.play();
        if(token!==current)return;
        setStage('live','Take a parcel photo');if(flashWanted&&canFlash(getTrack()))await setFlash(true);
      }catch(_){if(token===current){stop();setStage('error','Camera unavailable. Try again or use the device camera.');}}
      finally{if(token===current)opening=false;}
    }
    video.addEventListener('loadeddata',()=>{if(stream&&d.dataset.stage==='live')shutter.disabled=!video.videoWidth||torchBusy;});
    shutter.addEventListener('click',async()=>{
      if(!stream||!video.videoWidth||shutter.disabled||torchBusy)return;
      shutter.disabled=true;const current=token;
      try{
        const promise=encode(video,video.videoWidth,video.videoHeight);
        stop();setStage('opening','Preparing photo…');
        const file=await promise;if(current!==token)return;
        const dt=new DataTransfer();dt.items.add(file);input.files=dt.files;
        if(!input.files.length)throw Error('Unable to assign photo');
        input.dispatchEvent(new Event('change',{bubbles:true}));
        url=URL.createObjectURL(file);image.src=url;
        setStage('photo','Photo ready');
        confirm.textContent=tr(canSubmit()?submitLabel:continueLabel);
      }catch(_){if(current===token)setStage('error','Could not capture photo. Try again or use the device camera.');}
    });
    torch.addEventListener('click',()=>setFlash(!torchOn));
    retry.addEventListener('click',open);
    take.addEventListener('click',open);
    confirm.addEventListener('click',()=>{const send=canSubmit();close();if(send){form.requestSubmit();}else onContinue();});
    fallback.addEventListener('click',()=>{close();input.click();});
    q('ds-proof-close').addEventListener('click',close);
    d.addEventListener('cancel',e=>{e.preventDefault();close();});
    window.addEventListener('pagehide',close);
    document.addEventListener('visibilitychange',()=>{if(document.hidden&&d.open)close();});
    input.addEventListener('change',()=>prepare(input));
    return {open,reset:close};
  }
  window.DSFastPhoto={prepare,formData,uploadJSON,mount,nativeForm,compress};
})();
