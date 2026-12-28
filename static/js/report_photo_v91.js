(() => {
  const root=document.getElementById('report-photo-step');if(!root)return;
  const input=document.getElementById('rp-file'),preview=document.getElementById('rp-preview'),status=document.getElementById('rp-status'),form=input.form;
  let url=null;const required=status.textContent;
  function display(){
    if(url)URL.revokeObjectURL(url);const file=input.files[0];url=file?URL.createObjectURL(file):null;
    preview.hidden=!file;if(file)preview.src=url;else preview.removeAttribute('src');
    root.dataset.readyState=file?'1':'0';status.textContent=file?root.dataset.ready+' ✓':required;
  }
  const camera=window.DSFastPhoto.mount({input,form,meta:()=>root.dataset,
    canSubmit:()=>form.checkValidity()&&!!(form.querySelector('[name=reason_choice]:checked')||form.querySelector('[name=note]')?.value.trim()||form.querySelector('[name=voice]')?.files.length||!form.querySelector('[name=note]')),
    submitLabel:'Submit report photo',continueLabel:'Continue',onContinue:()=>form.querySelector('[data-quick-reasons]')?.scrollIntoView({block:'start'})});
  input.addEventListener('change',display);
  document.getElementById('rp-open').addEventListener('click',()=>camera.open());
  window.DSFastPhoto.nativeForm(form);
  if(root.dataset.autoCamera==='1'&&!input.files.length)camera.open();
  window.addEventListener('pagehide',()=>{if(url)URL.revokeObjectURL(url);});
})();
