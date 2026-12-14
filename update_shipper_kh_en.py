"""DS Express shipper UI: Khmer default, English toggle. No database changes."""
from pathlib import Path
from datetime import datetime
import re, sys, shutil, json, html

TRANSLATIONS = dict(line.split('|',1) for line in '''DS EXPRESS · SHIPPER APP|DS EXPRESS · កម្មវិធីអ្នកដឹក
DS Express | Shipper|DS Express · អ្នកដឹក
DS EXPRESS · DISPATCH|DS EXPRESS · ដឹកជញ្ជូន
Welcome,|សូមស្វាគមន៍,
Scan Deliver|ស្កេនយកឥវ៉ាន់
Collect parcels|ប្រមូលឥវ៉ាន់ទៅដឹក
Scan Done|ស្កេនដឹករួច
Delivery confirmation|បញ្ជាក់ការដឹកជញ្ជូន
My Collection|បញ្ជីឥវ៉ាន់របស់ខ្ញុំ
View today's collections ·|មើលបញ្ជីឥវ៉ាន់ថ្ងៃនេះ ·
parcels|កញ្ចប់
This collection has closed. Start or open another collection.|បញ្ជីនេះបានបិទហើយ។ សូមបង្កើត ឬបើកបញ្ជីថ្មី។
Scan Deliver · Collections|ស្កេនយកឥវ៉ាន់ · បញ្ជីប្រមូល
 today| ថ្ងៃនេះ
today|ថ្ងៃនេះ
· Batch #|· បញ្ជីលេខ #
is open. Finish this collection before starting another.|កំពុងបើក។ សូមបញ្ចប់បញ្ជីនេះមុនបង្កើតបញ្ជីថ្មី។
This collection is managed by the call center.|បញ្ជីនេះគ្រប់គ្រងដោយផ្នែកសេវាអតិថិជន។
Open collection #|បើកបញ្ជីលេខ #
No open collection. Start a new batch, even in the same time period. The 20-minute timer begins on the first successful scan.|មិនមានបញ្ជីកំពុងបើកទេ។ អាចបង្កើតបញ្ជីថ្មីក្នុងវេនដដែល។ ការរាប់ថយក្រោយ ២០ នាទីចាប់ផ្តើមពេលស្កេនឥវ៉ាន់ដំបូងបានជោគជ័យ។
+ Create another collection|+ បង្កើតបញ្ជីមួយទៀត
+ Create collection|+ បង្កើតបញ្ជីថ្មី
Add parcels · Batch #|បន្ថែមឥវ៉ាន់ · បញ្ជីលេខ #
New collection|បញ្ជីថ្មី
Collections|បញ្ជីប្រមូល
Tracking number|លេខកូដឥវ៉ាន់
Open camera scanner|បើកកាមេរ៉ាស្កេន
Close camera|បិទកាមេរ៉ា
Parcel photo (choose or upload)|រូបថតឥវ៉ាន់ (ជ្រើសរើស ឬបញ្ចូល)
Choose a picture, or leave empty if a valid photo already exists.|ជ្រើសរើសរូបថត ឬទុកចោលប្រសិនបើមានរូបថតដែលនៅមានសុពលភាព។
Confirm parcel|បញ្ជាក់ឥវ៉ាន់
Recent collections|បញ្ជីថ្មីៗ
assignment|វេនដឹក
Morning|ព្រឹក
Afternoon|រសៀល
Evening|ល្ងាច
Assisted verified|ផ្ទៀងផ្ទាត់ជំនួស
Verified|បានផ្ទៀងផ្ទាត់
Closed · checking|បិទ · រង់ចាំផ្ទៀងផ្ទាត់
Collecting|កំពុងប្រមូល
Batch #|បញ្ជីលេខ #
parcels ·|កញ្ចប់ ·
checked|បានពិនិត្យ
See more|មើលបន្ថែម
See less|បង្រួម
Assisted:|ជំនួយដោយការិយាល័យ៖
Parcels|ចំនួនកញ្ចប់
Control scans|បានផ្ទៀងផ្ទាត់
Status|ស្ថានភាព
Time left|ពេលនៅសល់
OK|ត្រូវគ្នា
Closed|បានបិទ
Location|ទីតាំង
Phone number|លេខទូរស័ព្ទ
COD ($)|ប្រាក់ COD ($)
Tracking:|លេខកូដ៖
Photo:|រូបថត៖
Reused photo|រូបថតចាស់
New photo|រូបថតថ្មី
Receiver:|អ្នកទទួល៖
Seller:|អ្នកលក់៖
Product:|ទំនិញ៖
Quantity:|ចំនួន៖
Order note:|កំណត់ចំណាំ៖
Reason:|មូលហេតុ៖
Added:|បានបន្ថែម៖
View full parcel photo|មើលរូបថតឥវ៉ាន់ពេញ
Remove|ដកចេញ
No active parcels.|មិនមានឥវ៉ាន់ក្នុងបញ្ជីទេ។
Edit / Add parcels|កែ / បន្ថែមឥវ៉ាន់
Save collection|រក្សាទុកបញ្ជី
Saving closes this batch and sends it for office verification.|ការរក្សាទុកនឹងបិទបញ្ជីនេះ ហើយបញ្ជូនទៅការិយាល័យដើម្បីផ្ទៀងផ្ទាត់។
No assignments yet. Select Scan Deliver to create your first collection.|មិនទាន់មានបញ្ជីទេ។ សូមចុចស្កេនយកឥវ៉ាន់ ដើម្បីបង្កើតបញ្ជីដំបូង។
See more collections (up to 4)|មើលបញ្ជីបន្ថែម (រហូតដល់ ៤)
Show fewer collections|បង្រួមបញ្ជី
Morning before 12:00 · Afternoon 12:00–|ព្រឹក មុន 12:00 · រសៀល 12:00–
· Evening from|· ល្ងាច ចាប់ពី
Home|ទំព័រដើម
Remove parcel|ដកឥវ៉ាន់ចេញ
Why remove? / មូលហេតុ|មូលហេតុដកឥវ៉ាន់ចេញ
Choose reason|ជ្រើសរើសមូលហេតុ
Note / កំណត់ចំណាំ|កំណត់ចំណាំ
Cancel|បោះបង់
Confirm remove|បញ្ជាក់ការដកចេញ
Only verified assignments. Delivery proof is a draft until COD clearing.|បង្ហាញតែបញ្ជីដែលបានផ្ទៀងផ្ទាត់។ ការបញ្ជាក់ដឹករួចនៅជាបណ្ដោះអាសន្ន រហូតដល់ទូទាត់ប្រាក់ COD។
Scan or select order|ស្កេន ឬជ្រើសរើសឥវ៉ាន់
Update|ធ្វើបច្ចុប្បន្នភាព
Delivered — draft|ដឹករួច — បណ្ដោះអាសន្ន
Report reason to call center|ផ្ញើមូលហេតុទៅការិយាល័យ
Reason / note|មូលហេតុ / កំណត់ចំណាំ
Photo|រូបថត
Required for delivery proof; optional for reasons. Local photo retained seven days after capture, provided Telegram archiving succeeded.|ត្រូវមានរូបថតសម្រាប់បញ្ជាក់ការដឹករួច។ សម្រាប់មូលហេតុ អាចមិនភ្ជាប់រូបថត។ រូបថតរក្សាទុកក្នុងប្រព័ន្ធ ៧ ថ្ងៃ បន្ទាប់ពីផ្ញើទៅ Telegram បានជោគជ័យ។
Submit update|បញ្ជូនព័ត៌មាន
Completed|បានបញ្ចប់
Draft · pending COD|បណ្ដោះអាសន្ន · រង់ចាំទូទាត់ COD
Pending COD|រង់ចាំទូទាត់ COD
Out for delivery|កំពុងដឹកជញ្ជូន
Closed / returned|បានបិទ / បានត្រឡប់
Call|ទូរស័ព្ទ
Verified reason:|មូលហេតុដែលបានផ្ទៀងផ្ទាត់៖
Take photo & complete draft|ថតរូប និងបញ្ជាក់ដឹករួចបណ្ដោះអាសន្ន
Add reason|បន្ថែមមូលហេតុ
Draft|បណ្ដោះអាសន្ន
View photo|មើលរូបថត
No verified orders.|មិនទាន់មានឥវ៉ាន់ដែលបានផ្ទៀងផ្ទាត់។
Shipper login|ចូលគណនីអ្នកដឹក
Use your existing DS Express shipper account.|ប្រើគណនីអ្នកដឹក DS Express របស់អ្នក។
Username|ឈ្មោះអ្នកប្រើ
Password|ពាក្យសម្ងាត់
Sign in|ចូលប្រើប្រាស់
Back|ត្រឡប់ក្រោយ
Scan or type tracking number|ស្កេន ឬវាយលេខកូដឥវ៉ាន់
View order details|មើលព័ត៌មានឥវ៉ាន់
Main navigation|ម៉ឺនុយមេ
Additional details (required for Other)|ព័ត៌មានបន្ថែម (តម្រូវឱ្យបំពេញសម្រាប់មូលហេតុផ្សេងៗ)
Optional delivery note or reason|កំណត់ចំណាំ ឬមូលហេតុ
Delivery draft|ការដឹករួចបណ្ដោះអាសន្ន
Remark|មូលហេតុ
Pending|រង់ចាំពិនិត្យ
Approved|បានអនុម័ត
Rejected|បានបដិសេធ
Checking parcel…|កំពុងពិនិត្យឥវ៉ាន់…
Choose or upload a parcel photo, then confirm again.|សូមជ្រើសរើស ឬបញ្ចូលរូបថតឥវ៉ាន់ រួចបញ្ជាក់ម្តងទៀត។
Open collections|បើកបញ្ជីប្រមូល
 Open collections| បើកបញ្ជីប្រមូល
Unable to save.|មិនអាចរក្សាទុកបាន។
Choose a reason and add a note for Other.|សូមជ្រើសរើសមូលហេតុ និងបន្ថែមកំណត់ចំណាំសម្រាប់មូលហេតុផ្សេងៗ។
Reason and note must be 250 characters or less.|មូលហេតុ និងកំណត់ចំណាំមិនត្រូវលើស ២៥០ តួអក្សរ។
Save and close this collection? You cannot add or remove parcels after saving.|រក្សាទុក និងបិទបញ្ជីនេះ? មិនអាចបន្ថែម ឬដកឥវ៉ាន់ចេញក្រោយរក្សាទុកបានទេ។
This collection is closed. |បញ្ជីនេះបានបិទហើយ។ 
Scanner library unavailable. Enter barcode manually.|មុខងារស្កេនមិនអាចប្រើបាន។ សូមវាយលេខកូដដោយដៃ។
Camera unavailable. Check HTTPS and camera permissions, or enter the barcode manually.|មិនអាចបើកកាមេរ៉ាបាន។ សូមពិនិត្យ HTTPS និងសិទ្ធិកាមេរ៉ា ឬវាយលេខកូដដោយដៃ។
System is locked. Try again when unlocked.|ប្រព័ន្ធត្រូវបានចាក់សោ។ សូមព្យាយាមម្តងទៀតពេលបើកសោ។
Parcel is not available for delivery.|ឥវ៉ាន់នេះមិនអាចយកទៅដឹកបានទេ។
Parcel is already assigned to an existing delivery or return batch.|ឥវ៉ាន់នេះមានក្នុងបញ្ជីដឹក ឬបញ្ជីត្រឡប់រួចហើយ។
Parcel already reserved by a shipper.|ឥវ៉ាន់នេះមានអ្នកដឹកទទួលរួចហើយ។
Photo must be under 12 MB.|រូបថតត្រូវតែតូចជាង 12 MB។
Photo resolution is too large.|ទំហំគុណភាពរូបថតធំពេក។
Invalid image. Please take a JPEG photo.|រូបថតមិនត្រឹមត្រូវ។ សូមប្រើរូបថត JPEG។
This collection batch is closed.|បញ្ជីនេះបានបិទហើយ។
This collection batch is closed or is not the current collection batch.|បញ្ជីនេះបានបិទ ឬមិនមែនជាបញ្ជីកំពុងបើក។
An open collection already exists. Open it to add parcels.|មានបញ្ជីកំពុងបើករួចហើយ។ សូមបើកបញ្ជីនោះដើម្បីបន្ថែមឥវ៉ាន់។
This batch uses a different assignment method. Do not mix independent and assisted scans.|បញ្ជីនេះប្រើវិធីប្រមូលផ្សេង។ មិនអាចលាយការស្កេនដោយខ្លួនឯង និងការស្កេនជំនួសបានទេ។
Tracking number not found.|រកមិនឃើញលេខកូដឥវ៉ាន់។
Collection window changed. Scan again.|ពេលប្រមូលបានផ្លាស់ប្តូរ។ សូមស្កេនម្តងទៀត។
No open batch.|មិនមានបញ្ជីកំពុងបើក។
Use the correct collection method and batch.|សូមប្រើវិធីប្រមូល និងបញ្ជីដែលត្រឹមត្រូវ។
Enter a removal reason (max 250 characters).|សូមបញ្ចូលមូលហេតុដកចេញ (អតិបរមា ២៥០ តួអក្សរ)។
Parcel is not in this batch.|ឥវ៉ាន់នេះមិនមានក្នុងបញ្ជីនេះទេ។
Invalid tracking number.|លេខកូដឥវ៉ាន់មិនត្រឹមត្រូវ។
This collection is not available for shipper editing.|អ្នកដឹកមិនអាចកែប្រែបញ្ជីនេះបានទេ។
This collection is already closed.|បញ្ជីនេះបានបិទរួចហើយ។
This collection has expired. Refresh your collections.|បញ្ជីនេះផុតពេលហើយ។ សូមផ្ទុកទំព័រឡើងវិញ។
Shipper access required.|ត្រូវចូលគណនីអ្នកដឹក។
Invalid collection.|បញ្ជីមិនត្រឹមត្រូវ។
Collection changed. Refresh and try again.|បញ្ជីបានផ្លាស់ប្តូរ។ សូមផ្ទុកទំព័រឡើងវិញ រួចសាកល្បងម្តងទៀត។
Invalid collection. Refresh and try again.|បញ្ជីមិនត្រឹមត្រូវ។ សូមផ្ទុកទំព័រឡើងវិញ រួចសាកល្បងម្តងទៀត។
Parcel already reserved or batch changed. Please refresh.|ឥវ៉ាន់មានអ្នកទទួលរួច ឬបញ្ជីបានផ្លាស់ប្តូរ។ សូមផ្ទុកទំព័រឡើងវិញ។
Invalid shipper login.|ឈ្មោះអ្នកប្រើ ឬពាក្យសម្ងាត់មិនត្រឹមត្រូវ។
Invalid update type.|ប្រភេទព័ត៌មានមិនត្រឹមត្រូវ។
Maximum 500 characters.|អតិបរមា ៥០០ តួអក្សរ។
Enter a reason or remark.|សូមបញ្ចូលមូលហេតុ ឬកំណត់ចំណាំ។
Take a delivery proof photo.|សូមថតរូបបញ្ជាក់ការដឹកជញ្ជូន។
Parcel is not in your active verified delivery list.|ឥវ៉ាន់នេះមិនមានក្នុងបញ្ជីដឹកដែលបានផ្ទៀងផ្ទាត់របស់អ្នក។
Parcel is no longer available for delivery updates.|ឥវ៉ាន់នេះមិនអាចធ្វើបច្ចុប្បន្នភាពការដឹកបានទៀតទេ។
Delivery draft already submitted.|បានបញ្ជូនការដឹករួចបណ្ដោះអាសន្នរួចហើយ។
A remark is already awaiting review.|មានមូលហេតុមួយកំពុងរង់ចាំពិនិត្យ។
Update already exists. Refresh.|ព័ត៌មាននេះមានរួចហើយ។ សូមផ្ទុកទំព័រឡើងវិញ។'''.splitlines())
# The separator is also part of the document title; fix this entry explicitly.
TRANSLATIONS.pop('DS Express ',None)
TRANSLATIONS['DS Express | Shipper']='DS Express · អ្នកដឹក'
REASONS={'ភ្ញៀវប្តូរទីតាំង':('ភ្ញៀវប្តូរទីតាំង','Customer changed location'),'ដូរដាក់អ្នកដឹកផ្សេង':('ដូរដាក់អ្នកដឹកផ្សេង','Transfer to another shipper'),'ភ្ញៀវ CANCEL':('ភ្ញៀវបោះបង់','Customer cancelled'),'ផ្សេងៗ (Other)':('ផ្សេងៗ','Other')}

# Template tag code: translate only application labels, never actual order notes or customer data.
TAG_CODE='''from django import template
from django.utils.html import json_script
register = template.Library()
TRANSLATIONS = '''+repr(TRANSLATIONS)+'''
REASONS = '''+repr(REASONS)+'''

def language(context):
    request = context.get('request')
    match = getattr(request, 'resolver_match', None)
    if match is not None and (match.namespace != 'shipdispatch' or match.url_name not in ('home','delivery','login')):
        return 'en'
    return 'en' if getattr(request, 'COOKIES', {}).get('ds_shipper_lang') == 'en' else 'km'

@register.simple_tag(takes_context=True)
def shiplang(context):
    return language(context)

@register.simple_tag(takes_context=True)
def shiptext(context, value):
    value = str(value)
    if value in REASONS:
        return REASONS[value][0 if language(context)=='km' else 1]
    return TRANSLATIONS.get(value, value) if language(context)=='km' else value

@register.simple_tag(takes_context=True)
def shipdict(context):
    return json_script(TRANSLATIONS if language(context)=='km' else {}, 'ds-shipper-dictionary')
'''
SWITCH='''{% if request.resolver_match.url_name == 'home' or request.resolver_match.url_name == 'delivery' or request.resolver_match.url_name == 'login' %}<div class="ds-language" role="group" aria-label="Language"><button type="button" data-ds-lang="km" {% if ds_language == 'km' %}aria-pressed="true"{% else %}aria-pressed="false"{% endif %}>ខ្មែរ</button><button type="button" data-ds-lang="en" {% if ds_language == 'en' %}aria-pressed="true"{% else %}aria-pressed="false"{% endif %}>EN</button></div>{% endif %}'''
STYLE='''<style>html[lang=km] body,html[lang=km] .ds-assign{font-family:'Noto Sans Khmer','Khmer OS System','Khmer OS',system-ui,sans-serif;line-height:1.65}html[lang=km] .ds-mobile-nav a{line-height:1.45;font-size:10px}html[lang=km] .ds-dashboard-grid a{line-height:1.5}html[lang=km] .ds-assign .ds-history-toggle{white-space:normal}html[lang=km] .ds-assign .ds-collection-actions button{white-space:normal}header .ds-language{display:flex;gap:3px;flex:none;margin-left:auto;order:5;padding:3px;border:1px solid #ffffff55;border-radius:10px;background:#ffffff16}header .ds-language button{font:600 11px/1.5 'Noto Sans Khmer','Khmer OS',system-ui,sans-serif;background:transparent!important;color:white;padding:5px 7px;border-radius:6px;white-space:nowrap}header .ds-language button[aria-pressed=true]{background:white!important;color:#087d47}header strong{min-width:0}html[lang=km] input,html[lang=km] button,html[lang=km] select,html[lang=km] textarea{font-family:inherit}</style>'''
RUNTIME='''{% shipdict %}<script>(function(){const node=document.getElementById('ds-shipper-dictionary');const dict=JSON.parse(node.textContent);window.dsTranslate=function(value){return Object.prototype.hasOwnProperty.call(dict,value)?dict[value]:value;};document.addEventListener('click',function(e){const button=e.target.closest('[data-ds-lang]');if(!button)return;document.cookie='ds_shipper_lang='+button.dataset.dsLang+'; path=/; max-age=31536000; SameSite=Lax'+(location.protocol==='https:'?'; Secure':'');location.reload();});})();</script>'''

def tt(value):
    return '{% shiptext '+json.dumps(value,ensure_ascii=False)+' %}'

def load(s):
    match=re.match(r'\s*{%\s*extends\s+.*?%}',s,re.S)
    pos=match.end() if match else 0
    return s[:pos]+'{% load shipper_language %}'+s[pos:]

JS_DISPLAY=['Open camera scanner','Close camera','Scanner library unavailable. Enter barcode manually.','Camera unavailable. Check HTTPS and camera permissions, or enter the barcode manually.','Checking parcel…','Choose or upload a parcel photo, then confirm again.',' Open collections','Open collections','Unable to save.','Choose a reason and add a note for Other.','Reason and note must be 250 characters or less.','See more','See less','See more collections (up to 4)','Show fewer collections','Save and close this collection? You cannot add or remove parcels after saving.','Closed','Closed · checking','This collection is closed. ']
def translate_script(m):
    s=m.group(0)
    for key in sorted(JS_DISPLAY,key=len,reverse=True):
        s=s.replace("'"+key+"'", "(window.dsTranslate||function(v){return v;})('"+key+"')")
    s=s.replace('textContent=err.message','textContent=(window.dsTranslate||function(v){return v;})(err.message)')
    return s

def convert(s,name):
    if 'load shipper_language' in s or 'ds-shipper-dictionary' in s: return s
    # Preserve submitted removal reason values in both languages.
    for reason in REASONS:
        s=s.replace('<option>'+reason+'</option>','<option value="'+html.escape(reason,quote=True)+'">'+tt(reason)+'</option>')
    # Dynamic system labels only, not customer-provided fields.
    for expr in ['batch.get_period_display','active_collection.get_period_display','u.get_kind_display','u.get_review_status_display','error']:
        s=re.sub(r'{{\s*'+re.escape(expr)+r'\s*}}','{% shiptext '+expr+' %}',s)
    # Do not touch CSS, Django directives, or arbitrary JS/data values.
    parts=re.split(r'(<(?:style|script)\b[^>]*>.*?</(?:style|script)>|{%.*?%}|{{.*?}}|<[^>]*>)',s,flags=re.S|re.I)
    for i,part in enumerate(parts):
        if part.startswith('<script'): parts[i]=translate_script(re.match(r'.*',part,re.S));continue
        if part.startswith('<style') or part.startswith('{'):continue
        if part.startswith('<'):
            def attr(m):
                val=html.unescape(m.group(2))
                return m.group(1)+"='"+tt(val)+"'" if val in TRANSLATIONS else m.group(0)
            parts[i]=re.sub(r'(aria-label|title|placeholder)="([^"]*)"',attr,part);continue
        value=html.unescape(part.strip())
        if value in TRANSLATIONS:
            left=part[:len(part)-len(part.lstrip())];right=part[len(part.rstrip()):]
            parts[i]=left+tt(value)+right
    s=load(''.join(parts))
    if name=='base.html':
        s=s.replace('<html lang="en">','{% shiplang as ds_language %}<html lang="{{ ds_language }}">')
        s=s.replace('</head>',STYLE+'</head>',1).replace('{% block header %}{% endblock %}</header>','{% block header %}{% endblock %}'+SWITCH+'</header>',1)
        s=s.replace('{% block scripts %}',RUNTIME+'{% block scripts %}',1)
        if 'data-ds-lang' not in s or 'ds-shipper-dictionary' not in s: raise ValueError('Unsupported base layout; no changes made.')
    return s

def main():
    root=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
    if not (root/'manage.py').is_file() or not (root/'shipdispatch').is_dir():raise SystemExit('Run in DS Express project folder.')
    changes={}
    paths=[root/'templates/shipdispatch',root/'shipdispatch/templates/shipdispatch']
    for name in ('home.html','delivery.html','login.html','base.html','scanner.html'):
        found=[p/name for p in paths if (p/name).is_file()]
        if not found:raise SystemExit('Missing '+name+'; no changes made.')
        for p in found:
            changes[p]=convert(p.read_text(encoding='utf-8-sig'),name)
    tagpath=root/'shipdispatch/templatetags/shipper_language.py'
    compile(TAG_CODE,str(tagpath),'exec');changes[tagpath]=TAG_CODE
    init=tagpath.parent/'__init__.py'
    if not init.exists():changes[init]=''
    backup=root/('shipper_language_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    for p,content in changes.items():
        if p.exists() and p.read_text(encoding='utf-8-sig')==content:continue
        if p.exists():
            target=backup/p.relative_to(root);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
        p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content,encoding='utf-8');print('UPDATED:',p.relative_to(root))
    print('Khmer default / English switch installed. Backups:',backup)
    print('Restart Django, then Ctrl+F5. No migration needed.')

if __name__=='__main__':main()
