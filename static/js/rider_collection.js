(() => {
  'use strict';
  const $=id=>document.getElementById(id),form=$('parcelForm');
  if(!form||form.closest('[hidden]'))return;
  const code=$('code'),photo=$('photo'),msg=$('message'),btn=$('submit'),details=$('collect-details'),reuse=$('collect-reuse-id'),photoField=$('collect-photo-field'),old=$('collect-old-photo');
  const tr=v=>(window.dsTranslate||window.dsUI||(x=>x))(v);
  let data=null,busy=false,seq=0,previewUrl=null,reviewURL=null;
  const camera=window.DSFastPhoto.mount({input:photo,form,meta:()=>data,canSubmit:()=>!!data&&!busy,submitLabel:"Confirm parcel"});
  const review=$("collect-review"),next=$("collect-next");
  window.addEventListener("ds-scan-session-closed",()=>{if(reviewURL)location.assign(reviewURL);});
  function message(text,state){msg.hidden=false;msg.dataset.state=state;msg.textContent=text;if(next)next.hidden=state!=='error'||!window.DSScanner?.continuing();if((state==='success'||state==='error')&&!window.DSScanner?.awaiting())window.DSScanFeedback?.play(state);}
  function reset(){camera.reset();data=null;seq++;details.hidden=true;msg.hidden=true;if(next)next.hidden=true;btn.disabled=true;photo.required=false;photo.value='';reuse.value='';old.hidden=true;photoField.hidden=false;$('collect-preview').hidden=true;if(previewUrl)URL.revokeObjectURL(previewUrl);}
  async function post(url,fields){const res=await fetch(url,{method:'POST',body:fields,credentials:'same-origin',headers:{'X-Requested-With':'XMLHttpRequest'}});let out;try{out=await res.json()}catch(_){throw Error(tr('Session expired or server unavailable. Refresh and try again.'))}if(!res.ok||out.ok===false)throw Error(out.error||tr('Unable to save.'));return out;}
  function useLatest(){if(!data?.return_photo_id)return;reuse.value=data.return_photo_id;photo.value='';photo.required=false;photoField.hidden=true;$('collect-reuse').setAttribute('aria-pressed','true');}
  function takeNew(){reuse.value='';photo.required=true;photoField.hidden=false;$('collect-reuse').setAttribute('aria-pressed','false');}
  async function lookup(){
    if(busy||!code.value.trim())return;
    const value=code.value.trim();reset();const token=seq;
    busy=true;if($('scan'))$('scan').disabled=true;message(tr('Checking parcel…'),'busy');
    const fields=new FormData();fields.set('code',value);fields.set('csrfmiddlewaretoken',form.elements.csrfmiddlewaretoken.value);
    const batch=form.elements.namedItem('batch_id'),fresh=form.elements.namedItem('new_collection');
    if(batch)fields.set('batch_id',batch.value);if(fresh)fields.set('new_collection',fresh.value);
    try{
      const x=await post(form.dataset.lookup,fields);if(token!==seq||code.value.trim()!==value)return;
      data=x;$('collect-track').textContent=x.code;$('collect-receiver').textContent=x.receiver;$('collect-address').textContent=x.address;$('collect-phone').textContent=x.phone||'';$('collect-cod').textContent='$'+Number(x.cod).toFixed(2);
      if(x.return_photo){old.hidden=false;$('collect-old-image').src=x.return_photo;$('collect-photo-time').textContent=x.return_photo_time;takeNew()}
      else takeNew();
      details.hidden=false;btn.disabled=false;message(tr('Parcel found'),'success');const accepted=await window.DSScanner?.accept(true);if(accepted&&token===seq)camera.open();
    }catch(e){if(token===seq){message(e.message,'error');window.DSScanner?.reject(e.message);}}
    finally{busy=false;if($('scan'))$('scan').disabled=false;}
  }
  next?.addEventListener('click',()=>{if(busy)return;code.value='';reset();window.DSScanner?.open();});
  code.addEventListener('input',e=>{reset();if(!e.isTrusted&&code.value.trim())lookup();});
  code.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();lookup();}});
  $('rider-collect-find').addEventListener('click',lookup);
  $('collect-reuse').addEventListener('click',useLatest);$('collect-replace').addEventListener('click',()=>{takeNew();camera.open();});$('collect-camera-open').addEventListener('click',()=>{takeNew();camera.open();});
  photo.addEventListener('change',()=>{if(previewUrl)URL.revokeObjectURL(previewUrl);const f=photo.files[0],img=$('collect-preview');img.hidden=!f;if(f){reuse.value='';previewUrl=URL.createObjectURL(f);img.src=previewUrl;}});
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(busy)return;if(!data||code.value.trim()!==data.code){lookup();return;}
    if(!form.reportValidity())return;
    const savedCode=data.code;busy=true;code.readOnly=true;btn.disabled=true;if($('scan'))$('scan').disabled=true;message(tr('Preparing photo…'),'busy');
    try{
      const fd=await window.DSFastPhoto.formData(form);if(fd.get('code')!==savedCode)throw Error(tr('Photo changed. Please submit again.'));
      const out=await window.DSFastPhoto.uploadJSON(form.getAttribute('action'),fd,n=>message(n===100?tr('Saving…'):tr('Uploading photo…')+' '+n+'%','busy'));
      if(out.photo_required){takeNew();message(tr('Take a new parcel photo for the collection.'),'error');btn.disabled=false;busy=false;code.readOnly=false;if($('scan'))$('scan').disabled=false;return;}
      message(tr('Parcel saved.'),'success');window.DSScanner?.recordSaved(savedCode);
      reviewURL=form.dataset.collectUrl+'?mode=collect&batch='+encodeURIComponent(out.batch_id)+'#ds-scan';
      if(!window.DSScanner?.continuing()){location.assign(reviewURL);return;}
      // The first successful parcel creates a batch; subsequent scans must use that ID.
      let field=form.elements.namedItem('batch_id');
      if(!field){field=document.createElement('input');field.type='hidden';field.name='batch_id';form.appendChild(field);}
      field.value=out.batch_id;form.elements.namedItem('new_collection')?.remove();
      review.href=reviewURL;review.hidden=false;$('ds-batches').hidden=true;
      try{history.replaceState(history.state,'',window.DSScanner.resumeURL(reviewURL));}catch(_){}
      code.value='';reset();message(tr('Parcel saved.'),'success');busy=false;code.readOnly=false;if($('scan'))$('scan').disabled=false;
      window.DSScanner.open();
    }catch(err){message(err.message,'error');btn.disabled=false;busy=false;code.readOnly=false;if($('scan'))$('scan').disabled=false;}
  });
})();
