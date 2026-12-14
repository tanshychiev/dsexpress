"""Enable gallery/file uploads for DS Express shipper photo fields (V4)."""
from pathlib import Path
import re
import shutil
import sys
from datetime import datetime

root = Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve()
if not (root / 'manage.py').is_file():
    sys.exit('Run this from the DS Express project directory containing manage.py.')
folder = root / 'shipdispatch' / 'templates' / 'shipdispatch'
if not folder.is_dir():
    sys.exit('shipdispatch template directory not found. No changes made.')
backup = root / ('shipdispatch_photo_upload_backup_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
changed = 0
for path in sorted(folder.glob('*.html')):
    old = path.read_text(encoding='utf-8')
    # Only file inputs: leave barcode camera and other controls unchanged.
    new = re.sub(r'<input\b[^>]*>', lambda m: re.sub(r'\s+capture(?:\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+))?', '', m.group(0), flags=re.I) if re.search(r'\btype\s*=\s*["\']?file\b', m.group(0), re.I) else m.group(0), old, flags=re.I)
    new = new.replace('Take parcel photo</label>', 'Take or upload parcel photo</label>')
    new = new.replace('A new photo is required. Capture then confirm.', 'Choose a photo from your device, or take a new photo. Leave empty if a valid photo already exists.')
    new = new.replace('Please take a parcel photo.', 'Please choose or take a parcel photo.')
    new = new.replace('Take a new photo, then confirm.', 'Choose or take a new photo, then confirm.')
    new = new.replace('Take photo &amp; complete draft', 'Photo &amp; complete draft')
    new = new.replace('<label>Photo</label><input type="file"', '<label>Take or upload photo</label><input type="file"')
    # V4: expose optional upload before submitting; server still requires it for new parcels.
    if path.name == 'home.html':
        new = new.replace('id="photoBox" class="hidden"', 'id="photoBox"')
        new = new.replace("photoBox.classList.add('hidden');photo.value='';photo.required=false;", "photoBox.classList.toggle('hidden',mode.value==='remove');photo.value='';photo.required=false;")
    if path.name == 'assisted_form.html':
        new = new.replace('id="assistPhoto" class="hidden"', 'id="assistPhoto"')
    if path.name == 'assisted_script.html':
        new = new.replace("photo.classList.add('hidden');file.value='';file.required=false;", "photo.classList.toggle('hidden',!!mode&&mode.value==='remove');file.value='';file.required=false;")
    if new != old:
        backup.mkdir(exist_ok=True)
        shutil.copy2(path, backup / path.name)
        path.write_text(new, encoding='utf-8')
        print('Updated:', path.relative_to(root))
        changed += 1
if changed:
    print(f'Updated {changed} file(s). Backups: {backup}')
else:
    print('No matching changes needed or templates differ from V4. Check current photo fields.')
print('Restart Django and refresh the browser. No database migration needed.')
