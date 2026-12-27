(() => {
  const root=document.getElementById('report-photo-step');
  if(!root)return;
  const input=document.getElementById('rp-file'), view=document.getElementById('rp-camera-view'),
    video=document.getElementById('rp-video'), shutter=document.getElementById('rp-shutter'),
    cancel=document.getElementById('rp-cancel'), open=document.getElementById('rp-open'),
    preview=document.getElementById('rp-preview'), status=document.getElementById('rp-status');
  const form=input.form;
  let stream=null, generation=0, pending=false, previewURL=null;
  function stop(){
    generation++;
    pending=false;
    if(stream){stream.getTracks().forEach(t=>t.stop());stream=null;}
    video.srcObject=null;
    shutter.disabled=true;
    view.hidden=true;
  }
  function displayPhoto(){
    if(previewURL){URL.revokeObjectURL(previewURL);previewURL=null;}
    const file=input.files?.[0];
    root.dataset.readyState=file?'1':'0';
    preview.hidden=!file;
    if(file){
      previewURL=URL.createObjectURL(file);preview.src=previewURL;
      status.textContent=root.dataset.ready+' ✓';
    }else{
      preview.removeAttribute('src');status.textContent=root.dataset.required;
    }
  }
  root.dataset.required=status.textContent;
  async function start(){
    if(pending || stream || !navigator.mediaDevices?.getUserMedia)return;
    const token=++generation;
    pending=true;view.hidden=false;shutter.disabled=true;status.textContent=root.dataset.opening;
    let next;
    try{
      next=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:1600},height:{ideal:1200}}});
      if(token!==generation){next.getTracks().forEach(t=>t.stop());return;}
      stream=next;video.srcObject=stream;await video.play();
      if(token!==generation)return;
      status.textContent=root.dataset.required;
      shutter.disabled=!(video.videoWidth&&video.videoHeight);
    }catch(_){
      if(token!==generation){next?.getTracks().forEach(t=>t.stop());return;}
      stop();status.textContent=root.dataset.unavailable;
    }finally{if(token===generation)pending=false;}
  }
  video.addEventListener('loadeddata',()=>{if(stream)shutter.disabled=!(video.videoWidth&&video.videoHeight);});
  shutter.addEventListener('click',()=>{
    if(!stream||!video.videoWidth||!video.videoHeight)return;
    const token=generation;
    shutter.disabled=true;
    try{
      const canvas=document.createElement('canvas'),scale=Math.min(1,1600/Math.max(video.videoWidth,video.videoHeight));
      canvas.width=Math.round(video.videoWidth*scale);canvas.height=Math.round(video.videoHeight*scale);
      canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
      canvas.toBlob(blob=>{
        if(token!==generation)return;
        try{
          if(!blob)throw Error();
          const transfer=new DataTransfer();transfer.items.add(new File([blob],'parcel-report.jpg',{type:'image/jpeg'}));
          input.files=transfer.files;
          if(!input.files.length)throw Error();
          stop();displayPhoto();input.dispatchEvent(new Event('change',{bubbles:true}));
        }catch(_){stop();status.textContent=root.dataset.captureError;}
      },'image/jpeg',0.85);
    }catch(_){stop();status.textContent=root.dataset.captureError;}
  });
  cancel.addEventListener('click',()=>{stop();displayPhoto();});
  input.addEventListener('change',()=>{stop();displayPhoto();});
  // Stop the preview before opening the device's native photo picker.
  input.addEventListener('click',()=>stop());
  form.addEventListener('submit',()=>stop());
  window.addEventListener('pagehide',()=>{stop();if(previewURL)URL.revokeObjectURL(previewURL);});
  window.addEventListener('pageshow',event=>{if(event.persisted)displayPhoto();});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();});
  if(navigator.mediaDevices?.getUserMedia){
    open.hidden=false;open.addEventListener('click',start);
    if(root.dataset.autoCamera==='1'&&!input.files.length)start();
  }
})();
