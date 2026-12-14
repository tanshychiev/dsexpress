"""DS Express: repair dispatch form URL and expose test photo upload.
Run from project: py fix_shipper_scan_upload_v2.py .
"""
from pathlib import Path
from datetime import datetime
import re, shutil, sys

root = Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
if not (root/'manage.py').is_file() or not (root/'shipdispatch').is_dir():
    sys.exit('ERROR: Run inside the folder containing manage.py and shipdispatch.')
backup = root / ('shipper_scan_v2_backup_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
marker = 'ds-shipper-scan-v2'
script = r'''<script id="ds-shipper-scan-v2">
(function(){
  if(window.__dsShipperScanV2) return;
  window.__dsShipperScanV2=true;
  const endpoint="{% url 'shipdispatch:action' %}";
  const assisted="{% url 'shipdispatch:assisted' %}";
  // Preserve the POST field named action, but never use form.action as the URL.
  const oldFetch=window.fetch.bind(window);
  window.fetch=function(input,options){
    const url=String(input);
    if(/\[object HTMLSelectElement\]|%5Bobject(?:%20|\+)HTMLSelectElement%5D/i.test(url) && options && options.body instanceof FormData && options.body.has('action') && options.body.has('code')){
      input=options.body.has('shipper')||options.body.has('batch_id') ? assisted : endpoint;
    }
    return oldFetch(input,options);
  };
  function init(){
    for(const form of document.querySelectorAll('form')){
      const mode=form.querySelector('select[name="action"]');
      const code=form.querySelector('[name="code"]');
      if(!mode||!code) continue;
      const isAssisted=form.id==='assistedForm'||(form.getAttribute('action')||'').includes('/control/assisted/')||!!form.querySelector('[name="shipper"],[name="batch_id"]');
      const url=isAssisted?assisted:endpoint;
      form.setAttribute('action',url);form.enctype='multipart/form-data';
      let photo=form.querySelector('input[type="file"][name="photo"]');
      let wrapper=photo&&photo.closest('#photoBox,#assistPhoto,#photoField,#photoWrap,#photoSection,#photoArea,#parcelPhotoBox');
      if(!photo){
        wrapper=document.createElement('div');wrapper.id='ds-test-photo-box';
        wrapper.innerHTML='<label for="ds-test-photo">Parcel photo (choose or upload)</label><input type="file" id="ds-test-photo" name="photo" accept="image/*"><p class="muted">Choose a picture from your computer or phone.</p>';
        const submit=form.querySelector('button[type="submit"],input[type="submit"],#submit,#assistSubmit');
        if(submit && submit.parentElement===form) form.insertBefore(wrapper,submit);else form.appendChild(wrapper);
        photo=wrapper.querySelector('input');
      }
      if(!wrapper)wrapper=photo.parentElement===form?photo:photo.parentElement;
      photo.removeAttribute('capture');
      const label=wrapper.querySelector('label');if(label)label.textContent='Parcel photo (choose or upload)';
      const hint=wrapper.querySelector('.muted');if(hint)hint.textContent='Choose a picture from your computer or phone. Leave empty if a valid photo already exists.';
      let message=form.querySelector('#message,#assistMessage,[role="status"],.scan-message');
      if(!message){message=document.createElement('p');message.setAttribute('role','status');form.appendChild(message);}
      function show(){
        const remove=mode.value==='remove';
        if(remove){if(wrapper!==form)wrapper.style.setProperty('display','none','important');photo.required=false;return;}
        for(let el=photo;el&&el!==form;el=el.parentElement){
          el.hidden=false;el.removeAttribute('hidden');el.classList.remove('hidden','d-none','is-hidden');
          if(getComputedStyle(el).display==='none'||el===wrapper||el===photo)el.style.setProperty('display','block','important');
          if(el===wrapper)break;
        }
      }
      form.addEventListener('input',()=>queueMicrotask(show));form.addEventListener('change',()=>queueMicrotask(show));show();
      // Capture the submit before legacy handlers can send to the wrong URL.
      let busy=false;
      form.addEventListener('submit',async function(event){
        event.preventDefault();event.stopImmediatePropagation();
        if(busy)return;busy=true;
        const btn=event.submitter||form.querySelector('button[type="submit"],#submit,#assistSubmit');if(btn)btn.disabled=true;
        message.className='muted';message.textContent='Checking parcel…';
        try{
          const data=new FormData(form);
          if(mode.value==='remove')data.delete('photo');
          const response=await oldFetch(url,{method:'POST',body:data,credentials:'same-origin',headers:{'X-Requested-With':'XMLHttpRequest'}});
          let result;try{result=await response.json();}catch(e){throw Error('Server returned HTTP '+response.status+' at '+url+'.');}
          if(!response.ok||result.ok===false)throw Error(result.error||'Unable to save parcel.');
          if(result.photo_required){show();photo.required=true;message.textContent='Choose or upload a parcel photo, then confirm again.';photo.focus();}
          else if(isAssisted&&result.redirect){location.href=result.redirect;}
          else location.reload();
        }catch(error){message.className='error';message.textContent=error.message;}
        finally{busy=false;if(btn)btn.disabled=false;}
      },true);
    }
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
</script>'''
# Match both app templates and higher-priority project templates. Only edit
# dispatch-specific files, never the entire site's shared base or static assets.
files=set()
for folder in (root/'shipdispatch'/'templates',root/'templates'):
    if folder.exists():
        for p in folder.rglob('*.html'):
            if 'shipdispatch' in p.relative_to(root).parts or 'shipper-app' in p.relative_to(root).parts:
                files.add(p)
changed=0; installed=0
for p in sorted(files):
    old=p.read_text(encoding='utf-8-sig'); new=old
    # Clear camera-only restriction on all dispatch photo forms.
    new=re.sub(r'<input\b[^>]*>',lambda m:re.sub(r'\s+capture(?:\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+))?', '',m[0],flags=re.I) if re.search(r'\btype\s*=\s*["\']?file\b',m[0],re.I) else m[0],new,flags=re.I)
    # Correct direct fetch usages without altering POST action field.
    new=re.sub(r'(\bfetch\s*\(\s*)([\w$.]+)\.action\b(?!\s*[.\[=(])',r'\1\2.getAttribute("action")',new)
    if marker not in new:
        if p.name=='base.html' and re.search(r'</head\s*>',new,re.I):
            new=re.sub(r'</head\s*>',lambda m:script+'\n'+m[0],new,count=1,flags=re.I);installed+=1
        elif p.name in ('home.html','assisted_form.html','control.html','detail.html'):
            block=re.search(r'{%\s*block\s+content\s*%}',new)
            if block:
                new=new[:block.end()]+'\n'+script+'\n'+new[block.end():];installed+=1
            elif re.search(r'</body\s*>',new,re.I):
                new=re.sub(r'</body\s*>',lambda m:script+'\n'+m[0],new,count=1,flags=re.I);installed+=1
    if new!=old:
        dest=backup/p.relative_to(root);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest);p.write_text(new,encoding='utf-8');changed+=1;print('UPDATED:',p.relative_to(root))
    elif marker in new: print('ALREADY PATCHED:',p.relative_to(root))
if not installed and not any(marker in p.read_text(encoding='utf-8-sig') for p in files):
    sys.exit('ERROR: No matching dispatch templates found. Please send your shipdispatch and templates/shipdispatch folders.')
print('SUCCESS:',changed,'files updated;',installed,'new script locations.')
if changed:print('BACKUP:',backup)
print('Restart Django and press Ctrl+F5. No migration needed.')
