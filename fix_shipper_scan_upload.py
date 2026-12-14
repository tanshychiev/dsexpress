"""DS Express V4: fix form.action name collision and enable test photo uploads."""
from pathlib import Path
from datetime import datetime
import re, shutil, sys

root = Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
app = root / 'shipdispatch'
if not (root/'manage.py').is_file() or not app.is_dir():
    sys.exit('ERROR: provide the DS Express folder containing manage.py and shipdispatch.')
backup = root / ('shipdispatch_scan_backup_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
# Do not rename the submitted action field: the Django view uses it.
# HTML form named controls shadow the native action property.
fetch_action = re.compile(r'(\bfetch\s*\(\s*)([\w$]+(?:\.[\w$]+)*)\.action\b(?!\s*[.\[=(])')
form_action = re.compile(r'\b(f|form|parcelForm|scanForm|assistedForm|e\.currentTarget|event\.currentTarget|this)\.action\b(?!\s*[.\[=(])')
file_input = re.compile(r'<input\b[^>]*>', re.I)
capture = re.compile(r'\s+capture(?:\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+))?', re.I)
photo_ids = re.compile(r'(<[^>]+\bid\s*=\s*["\'](?:photoBox|assistPhoto|photoField|photoWrap|photoSection|photoArea|parcelPhotoBox)["\'][^>]*>)', re.I)

def show_tag(tag):
    tag = re.sub(r'\s+hidden(?=\s|=|>) (?:="hidden")?', '', tag, flags=re.I|re.X)
    tag = re.sub(r'\s+hidden(?:\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+))?(?=\s|>)', '', tag, flags=re.I)
    tag = re.sub(r'(class\s*=\s*["\'])([^"\']*)(["\'])', lambda m:m[1]+' '.join(c for c in m[2].split() if c not in ('hidden','d-none'))+m[3],tag,flags=re.I)
    return re.sub(r'display\s*:\s*none\s*;?', '', tag,flags=re.I)

# Supplement the existing upload UI in the two collection forms; the backend
# still enforces fresh photo requirements. Use the actual form action attribute.
extra = '''<script id="ds-test-photo-upload-fix">
(function(){
  function init(){
    for(const form of document.querySelectorAll('form')){
      const mode=form.querySelector('select[name="action"]');
      const file=form.querySelector('input[type="file"][name="photo"]');
      if(!file || !form.querySelector('[name="code"]')) continue;
      const action=form.getAttribute('action') || '';
      if(!mode && !/\\/control\\/assisted\\/?$/.test(action) && form.id!=='assistedForm') continue;
      let box=file.closest('#photoBox,#assistPhoto,#photoField,#photoWrap,#photoSection,#photoArea,#parcelPhotoBox');
      if(!box){box=file.parentElement;if(box===form)box=file;}
      function reveal(){
        const remove=mode && mode.value==='remove';
        if(!remove){box.hidden=false;box.removeAttribute('hidden');box.classList.remove('hidden','d-none');if(box.style.display==='none')box.style.display='';file.hidden=false;file.removeAttribute('hidden');file.classList.remove('hidden','d-none');if(file.style.display==='none')file.style.display='';}
      }
      file.removeAttribute('capture');
      form.addEventListener('input',reveal);form.addEventListener('change',reveal);reveal();
    }
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
</script>'''
changes=[]; count=0
for p in sorted(app.rglob('*')):
    if not p.is_file() or p.suffix.lower() not in ('.html','.js') or '__pycache__' in p.parts: continue
    old=p.read_text(encoding='utf-8-sig'); new,n=fetch_action.subn(lambda m:m[1]+m[2]+'.getAttribute("action")',old); count+=n
    new,n=form_action.subn(lambda m:m[1]+'.getAttribute("action")',new);count+=n
    if p.suffix.lower()=='.html':
        new=file_input.sub(lambda m:capture.sub('',m[0]) if re.search(r'\btype\s*=\s*["\']?file\b',m[0],re.I) else m[0],new)
        new=photo_ids.sub(lambda m:show_tag(m[0]),new)
        new=new.replace('Take parcel photo</label>','Take or upload parcel photo</label>').replace('<label>Photo</label><input type="file"','<label>Take or upload photo</label><input type="file"').replace('A new photo is required. Capture then confirm.','Choose a photo from your device or take a new photo. Leave empty if a valid photo exists.').replace('Please take a parcel photo.','Please choose or take a parcel photo.').replace('Take a new photo, then confirm.','Choose or take a new photo, then confirm.')
        # Known V4 resets: keep upload visible while entering a new code.
        new=new.replace("photoBox.classList.add('hidden');photo.value='';photo.required=false;", "photoBox.classList.toggle('hidden',mode.value==='remove');photo.value='';photo.required=false;")
        new=new.replace("photo.classList.add('hidden');file.value='';file.required=false;", "photo.classList.toggle('hidden',!!mode&&mode.value==='remove');file.value='';file.required=false;")
        if p.name=='base.html' and 'ds-test-photo-upload-fix' not in new and '</body>' in new:
            new=new.replace('</body>',extra+'\n</body>')
    if old!=new: changes.append((p,new))
if not changes:
    print('No changes needed or the installed files do not match expected patterns.')
else:
    for p,new in changes:
        dest=backup/p.relative_to(root);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest);p.write_text(new,encoding='utf-8');print('Updated:',p.relative_to(root))
    print('Backup:',backup)
print('Scan URL references corrected:',count)
if not count: print('NOTE: No affected JavaScript URL references found; if the 404 continues, send the current shipdispatch folder.')
print('Restart the server and press Ctrl+F5 in your browser. No database migration required.')
