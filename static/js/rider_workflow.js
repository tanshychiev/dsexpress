(() => {
  'use strict';
  const root=document.getElementById('rider-workflow');if(!root)return;
  const $=id=>document.getElementById(id);
  const tr=v=>(window.dsTranslate||window.dsUI||(x=>x))(v);
  const form=$('rider-form'),code=$('code'),details=$('rider-details'),msg=$('rider-message');
  const mode=root.dataset.mode,staff=root.dataset.staff==='1';
  const money=['cash_usd','cash_khr','aba_usd','aba_khr'];
  let data=null,busy=false,previewUrl=null,requestSeq=0,reviewURL=null;
  const btn=$('rider-submit'),next=$('rider-next');
  const hasPayment=()=>mode!=='done'||Number(data?.cod)<=0||money.some(k=>$(k)?.value.trim()!=='');
  const camera=window.DSFastPhoto?.mount({input:$('proof'),form,meta:()=>data,
    canSubmit:()=>!!data&&!busy&&hasPayment()&&form.checkValidity(),submitLabel:mode==='inbound'?'Save return record':'Confirm delivery',
    continueLabel:'Continue',onContinue:()=>{if(!hasPayment()){$('cash_usd')?.focus();status(tr('Enter the actual payment collected.'),'busy');}else{btn?.scrollIntoView({block:'center'});}}});
  $('rider-camera-open')?.addEventListener('click',()=>camera?.open());
  window.addEventListener('ds-scan-session-closed',()=>{if(reviewURL)location.assign(reviewURL);});
  function beep(kind){window.DSScanFeedback?.play(kind);}
  function status(text,state){if(!msg)return;msg.hidden=false;msg.dataset.state=state;msg.textContent=text;if(next)next.hidden=state!=='error'||!window.DSScanner?.continuing();if((state==='error'||state==='success')&&!window.DSScanner?.awaiting())beep(state);}
  function reset(){
    camera?.reset();data=null;requestSeq++;
    if(details)details.hidden=true;
    if(btn)btn.disabled=true;
    if(msg)msg.hidden=true;if(next)next.hidden=true;
    const q=$('rider-reason-fields')?.querySelector('[data-quick-reasons]');if(q)q.dispatchEvent(new Event('ds-reset-reason'));
    if($('proof')){$('proof').value='';$('proof').required=false;}
    if($('rider-preview')){$('rider-preview').hidden=true;if(previewUrl){URL.revokeObjectURL(previewUrl);previewUrl=null;}}
  }
  async function post(url,fields){
    const response=await fetch(url,{method:'POST',body:fields,credentials:'same-origin',headers:{'X-Requested-With':'XMLHttpRequest'}});
    let result;try{result=await response.json()}catch(_){throw Error(tr('Session expired or server unavailable. Refresh and try again.'))}
    if(!response.ok||!result.ok)throw Error(result.error||tr('Unable to save.'));
    return result;
  }
  function payment(){
    if(!data||!$('rider-paid'))return;
    const amount=k=>Number($(k)?.value||0),due=Number(data.cod),rate=Number(data.rate);
    const received=amount('cash_usd')+amount('aba_usd')+(amount('cash_khr')+amount('aba_khr'))/rate;
    const diff=received-due;
    $('rider-paid').textContent='$'+received.toFixed(2);
    const note=$('rider-diff');
    note.textContent=Math.abs(diff)<.005?tr('Payment matched'):tr(diff<0?'Shortage':'Excess')+': $'+Math.abs(diff).toFixed(2);
    note.style.color=Math.abs(diff)<.005?'#087847':'#a45100';
  }
  async function lookup(batch){
    if(!form||!code.value.trim()||busy)return;
    const scanned=code.value.trim();
    reset();const seq=requestSeq;
    if(batch!==undefined)$('rider-batch').value=batch;
    const fd=new FormData();fd.set('csrfmiddlewaretoken',form.elements.csrfmiddlewaretoken.value);
    fd.set('code',scanned);fd.set('batch_id',$('rider-batch').value);
    busy=true;if($('scan'))$('scan').disabled=true;status(tr('Checking parcel…'),'busy');
    try {
      const x=await post(root.dataset.lookup,fd);if(seq!==requestSeq||code.value.trim()!==scanned)return;
      data=x;$('rider-batch').value=x.batch_id;
      $('rider-track').textContent=x.code;$('rider-receiver').textContent=x.receiver;
      $('rider-address').textContent=x.address;$('rider-cod').textContent='$'+Number(x.cod).toFixed(2);
      const call=$('rider-call');call.hidden=!x.phone;call.textContent=x.phone?tr('Call')+' '+x.phone:'';
      if(x.phone)call.href='tel:'+x.phone.replace(/[^+\d]/g,'');
      $('rider-note').value=mode==='done'&&staff?x.existing_note||'':'';
      if(mode==='inbound'){
        const prior=$('rider-existing-reason'),fields=$('rider-reason-fields');
        const existing=x.return_reason||'';
        prior.hidden=!existing;fields.hidden=!!existing;
        $('rider-existing-reason-text').textContent=existing;
        fields.querySelectorAll('input,textarea').forEach(el=>el.disabled=!!existing);
      }
      const oldPhoto=$('rider-original-photo'),oldNote=$('rider-original-note');
      const reuse=staff&&x.existing===mode&&x.can_reuse_existing&&x.existing_photo;
      oldPhoto.hidden=!reuse;oldNote.hidden=!reuse;if(reuse)oldPhoto.src=x.existing_photo;
      $('proof').required=!reuse;
      if(mode==='done'){
        const isCod=Number(x.cod)>0;$('rider-payment').hidden=!isCod;$('rider-non-cod').hidden=isCod;
        money.forEach(k=>{$(k).disabled=!isCod;$(k).value=staff&&x.existing==='done'&&isCod?x[k]||'':'';});
        $('rider-rate').textContent=x.rate;payment();
      }
      details.hidden=false;btn.disabled=false;status(tr('Parcel found'),'success');
      const accepted=await window.DSScanner?.accept(true);if((accepted||(!staff&&new URL(location.href).searchParams.get("scan")==="1"))&&seq===requestSeq&&!reuse)camera?.open();
    } catch(e){if(seq===requestSeq){status(e.message,'error');if(!window.DSScanner?.reject(e.message))code.focus();}}
    finally{busy=false;if($('scan'))$('scan').disabled=false;}
  }
  if(form){
    next?.addEventListener('click',()=>{if(busy)return;code.value='';reset();$('rider-batch').value=root.dataset.fixedBatch||'';window.DSScanner?.open();});
    code.addEventListener('input',e=>{reset();if(!staff)$('rider-batch').value=root.dataset.fixedBatch||'';if(!e.isTrusted&&code.value.trim())lookup();});
    code.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();lookup();}});
    $('rider-change-reason')?.addEventListener('click',()=>{
      const fields=$('rider-reason-fields');fields.hidden=false;
      fields.querySelectorAll('input,textarea').forEach(el=>el.disabled=false);
      fields.scrollIntoView({behavior:'smooth',block:'nearest'});
    });
    $('rider-find').addEventListener('click',()=>{window.DSScanFeedback?.unlock();lookup();});
    money.forEach(k=>$(k)?.addEventListener('input',payment));
    $('proof').addEventListener('change',()=>{
      const img=$('rider-preview');if(previewUrl)URL.revokeObjectURL(previewUrl);
      const file=$('proof').files[0];img.hidden=!file;if(file){previewUrl=URL.createObjectURL(file);img.src=previewUrl;}
    });
    form.addEventListener('submit',async e=>{
      e.preventDefault();if(busy)return;
      if(!data||code.value.trim()!==data.code){lookup();return;}
      if(mode==='done'&&Number(data.cod)>0&&!money.some(k=>$(k).value.trim()!=='')){status(tr('Enter the actual payment collected.'),'error');$('cash_usd').focus();return;}
      if(!form.reportValidity())return;
      const savedCode=data.code;busy=true;code.readOnly=true;btn.disabled=true;if($('scan'))$('scan').disabled=true;status(tr('Preparing photo…'),'busy');
      try{
        const fd=await window.DSFastPhoto.formData(form);if(fd.get('code')!==savedCode)throw Error(tr('Photo changed. Please submit again.'));
        const result=await window.DSFastPhoto.uploadJSON(root.dataset.submit,fd,n=>status(n===100?tr('Saving…'):tr('Uploading photo…')+' '+n+'%','busy'));
        status(result.message,'success');
        window.DSScanner?.recordSaved(savedCode);
        try{sessionStorage.setItem('ds_rider_saved',result.message);}catch(_){}
        if(root.dataset.fromCollection&&!window.DSScanner?.continuing()){location.assign(root.dataset.fromCollection);return;}
        const url=new URL(location.href);url.searchParams.delete('code');url.searchParams.delete('from');url.searchParams.delete('scan');reviewURL=url.href;
        if(!window.DSScanner?.continuing()){location.replace(reviewURL);return;}
        const review=$('rider-review');review.href=reviewURL;review.hidden=false;
        root.querySelectorAll('[data-run],#rider-order-filter').forEach(el=>el.hidden=true);
        code.value='';reset();$('rider-batch').value=root.dataset.fixedBatch||'';busy=false;code.readOnly=false;if($('scan'))$('scan').disabled=false;status(result.message,'success');
        window.DSScanner.open();
      }catch(e){status(e.message,'error');btn.disabled=false;busy=false;code.readOnly=false;if($('scan'))$('scan').disabled=false;}
    });
    document.querySelectorAll('.rider-pick').forEach(el=>el.addEventListener('click',()=>{
      code.value=el.dataset.code;lookup(el.dataset.batch);form.scrollIntoView({behavior:'smooth',block:'start'});
    }));
    try{const saved=sessionStorage.getItem('ds_rider_saved');if(saved){sessionStorage.removeItem('ds_rider_saved');msg.hidden=false;msg.dataset.state='success';msg.textContent=saved;}}catch(_){}
    if(code.value.trim())lookup(root.dataset.fixedBatch||undefined);
    const report=$('ds-report-from-workflow');if(report)report.addEventListener('click',e=>{if(code.value.trim()){e.preventDefault();const url=new URL(report.href,location.href);url.searchParams.delete('scan');url.searchParams.set('code',code.value.trim());location.href=url.href;}});
  }
  const search=$('rider-search'),filter=$('rider-filter'),cards=[...root.querySelectorAll('[data-order-status]')];
  const apply=()=>{const q=(search?.value||'').toLowerCase().trim(),s=filter?.value||'all';let n=0;for(const card of cards){card.hidden=!!((s!=='all'&&card.dataset.orderStatus!==s)||(q&&!card.textContent.toLowerCase().includes(q)));if(!card.hidden)n++;}const empty=$('rider-no-match');if(empty)empty.hidden=n>0;};
  search?.addEventListener('input',apply);filter?.addEventListener('change',apply);
  root.querySelectorAll('.rider-verify-form,.rider-return-reason-form').forEach(f=>f.addEventListener('submit',async e=>{
    e.preventDefault();if(!f.reportValidity())return;
    if(f.classList.contains('rider-verify-form')&&!confirm(tr('Confirm this physical return count?')))return;
    const b=f.querySelector('button[type=submit]');b.disabled=true;
    try{await post(root.dataset.submit,new FormData(f));beep('success');location.reload();}catch(error){beep('error');alert(error.message);b.disabled=false;}
  }));
  root.querySelectorAll('.rider-finish-form').forEach(f=>f.addEventListener('submit',async e=>{
    e.preventDefault();if(!f.reportValidity()||!confirm(tr('Finish this delivery run? Staff can correct records if needed.')))return;
    const b=f.querySelector('button');b.disabled=true;
    try{await post(root.dataset.submit,new FormData(f));beep('success');setTimeout(()=>location.reload(),450);}catch(error){beep('error');alert(error.message);b.disabled=false;}
  }));
})();
