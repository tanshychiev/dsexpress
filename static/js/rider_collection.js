(() => {
  'use strict';
  const $=id=>document.getElementById(id),form=$('parcelForm');
  if(!form||form.closest('[hidden]'))return;
  const code=$('code'),photo=$('photo'),msg=$('message'),btn=$('submit'),details=$('collect-details'),reuse=$('collect-reuse-id'),photoField=$('collect-photo-field'),old=$('collect-old-photo');
  const tr=v=>(window.dsTranslate||window.dsUI||(x=>x))(v);
  let data=null,busy=false,seq=0,previewUrl=null;
  function message(text,state){msg.hidden=false;msg.dataset.state=state;msg.textContent=text;if((state==='success'||state==='error')&&!window.DSScanner?.awaiting())window.DSScanFeedback?.play(state);}
  function reset(){data=null;seq++;details.hidden=true;msg.hidden=true;btn.disabled=true;photo.required=false;photo.value='';reuse.value='';old.hidden=true;photoField.hidden=false;$('collect-preview').hidden=true;if(previewUrl)URL.revokeObjectURL(previewUrl);}
  async function post(url,fields){const res=await fetch(url,{method:'POST',body:fields,credentials:'same-origin',headers:{'X-Requested-With':'XMLHttpRequest'}});let out;try{out=await res.json()}catch(_){throw Error(tr('Session expired or server unavailable. Refresh and try again.'))}if(!res.ok||out.ok===false)throw Error(out.error||tr('Unable to save.'));return out;}
  function useLatest(){if(!data?.return_photo_id)return;reuse.value=data.return_photo_id;photo.value='';photo.required=false;photoField.hidden=true;$('collect-reuse').setAttribute('aria-pressed','true');}
  function takeNew(){reuse.value='';photo.required=true;photoField.hidden=false;$('collect-reuse').setAttribute('aria-pressed','false');photo.focus();}
  async function lookup(){
    if(busy||!code.value.trim())return;
    const value=code.value.trim();reset();const token=seq;
    busy=true;if($('scan'))$('scan').disabled=true;message(tr('Checking parcel…'),'busy');
    const fields=new FormData();fields.set('code',value);fields.set('csrfmiddlewaretoken',form.elements.csrfmiddlewaretoken.value);
    try{
      const x=await post(form.dataset.lookup,fields);if(token!==seq||code.value.trim()!==value)return;
      data=x;$('collect-track').textContent=x.code;$('collect-receiver').textContent=x.receiver;$('collect-address').textContent=x.address;$('collect-cod').textContent='$'+Number(x.cod).toFixed(2);
      if(x.return_photo){old.hidden=false;$('collect-old-image').src=x.return_photo;$('collect-photo-time').textContent=x.return_photo_time;useLatest()}
      else takeNew();
      details.hidden=false;btn.disabled=false;message(tr('Parcel found'),'success');await window.DSScanner?.accept();
    }catch(e){if(token===seq){message(e.message,'error');window.DSScanner?.reject(e.message);}}
    finally{busy=false;if($('scan'))$('scan').disabled=false;}
  }
  code.addEventListener('input',e=>{reset();if(!e.isTrusted&&code.value.trim())lookup();});
  code.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();lookup();}});
  $('rider-collect-find').addEventListener('click',lookup);
  $('collect-reuse').addEventListener('click',useLatest);$('collect-replace').addEventListener('click',takeNew);
  photo.addEventListener('change',()=>{if(previewUrl)URL.revokeObjectURL(previewUrl);const f=photo.files[0],img=$('collect-preview');img.hidden=!f;if(f){reuse.value='';previewUrl=URL.createObjectURL(f);img.src=previewUrl;}});
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(busy)return;if(!data||code.value.trim()!==data.code){lookup();return;}
    if(!form.reportValidity())return;
    busy=true;btn.disabled=true;if($('scan'))$('scan').disabled=true;message(tr('Saving…'),'busy');
    try{
      const out=await post(form.getAttribute('action'),new FormData(form));
      if(out.photo_required){takeNew();message(tr('Take a new parcel photo for the collection.'),'error');btn.disabled=false;busy=false;if($('scan'))$('scan').disabled=false;return;}
      message(tr('Parcel saved.'),'success');window.DSScanner?.recordSaved(data.code);
      setTimeout(()=>{const url=form.dataset.collectUrl+'?mode=collect&batch='+encodeURIComponent(out.batch_id)+'#ds-scan';location.assign(window.DSScanner?.resumeURL(url)||url);},550);
    }catch(err){message(err.message,'error');btn.disabled=false;busy=false;if($('scan'))$('scan').disabled=false;}
  });
})();
