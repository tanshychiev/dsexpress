from pathlib import Path
import sys, shutil, re
from datetime import datetime
root=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
if not (root/'manage.py').is_file() or not (root/'shipdispatch/support.py').is_file(): raise SystemExit('Install Shipper Support first.')
changes={}
def get(n): return changes.get(n) if n in changes else (root/n).read_text(encoding='utf-8-sig')
def put(n,s): changes[n]=s
def once(n,a,b):
    s=get(n)
    if b in s:return
    if a not in s:raise SystemExit('Unexpected source in '+n+'; no files changed.')
    put(n,s.replace(a,b,1))
PAYLOAD={'support_nav.html': '{% load shipper_language %}{% if not staff %}<style>body{background:#edf5f0!important}body>header{background:linear-gradient(115deg,#08603e,#119454)!important;position:sticky;top:0;z-index:20;justify-content:flex-start;gap:10px;padding:12px 14px}body>header strong{order:1;font-size:14px}body>header .ds-support-back{order:0;display:grid;place-items:center;width:38px;height:38px;flex:none;background:#ffffff25;border-radius:10px;color:white}body>main{max-width:650px;padding:14px 12px calc(100px + env(safe-area-inset-bottom,0px))} .ds-support-nav{position:fixed;bottom:0;left:50%;transform:translateX(-50%);width:min(100%,650px);display:grid;grid-template-columns:repeat(4,1fr);background:white;border-top:1px solid #dce9e0;padding:7px 5px calc(7px + env(safe-area-inset-bottom,0px));z-index:30}.ds-support-nav a{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;text-align:center;color:#456257;font-size:11px;min-height:50px}.ds-support-nav svg,.ds-support-back svg{width:21px;height:21px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}</style><nav class="ds-support-nav" aria-label="{% shiptext \'Main navigation\' %}"><a href="{% url \'shipdispatch:home\' %}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 10l9-7 9 7v11h-6v-7H9v7H3z"/></svg><span>{% shiptext "Home" %}</span></a><a href="{% url \'shipdispatch:home\' %}?mode=deliver"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8V4h4m8 0h4v4m0 8v4h-4m-8 0H4v-4M8 8v8m4-8v8m4-8v8"/></svg><span>{% shiptext "Scan Deliver" %}</span></a><a href="{% url \'shipdispatch:delivery\' %}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5M12 12v5m3 0 2 2 4-4"/></svg><span>{% shiptext "Scan Done" %}</span></a><a href="{% url \'shipdispatch:home\' %}?mode=deliver&amp;list=1#ds-batches"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4h14v17H5zM9 4V2h6v2M9 9h6m-6 4h6m-6 4h6"/></svg><span>{% shiptext "My Collection" %}</span></a></nav>{% endif %}', 'support_order.html': '{% extends \'shipdispatch/base.html\' %}{% load shipper_language %}{% block header %}<a class="ds-support-back" href="{% url \'shipdispatch:support\' %}" aria-label="{% shiptext \'Back\' %}"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m12 5-7 7 7 7M5 12h14"/></svg></a>{% endblock %}{% block content %}<style>.ds-report h2{font-size:20px}.ds-report textarea,.ds-report select{width:100%;font:inherit;padding:12px;border:1px solid #dce9e0;border-radius:10px}.ds-report button{width:100%;background:#087d47;margin-top:12px}.ds-report a{color:#087d47}.ds-report img{width:76px;height:90px;object-fit:cover;border-radius:8px;float:right}</style><section class="ds-report"><h2>{% shiptext \'Report reason\' %}</h2>{% if item.photo_id %}<img src="{% url \'shipdispatch:photo\' item.photo_id %}" alt="Parcel">{% endif %}<b>{{ item.order.tracking_no }}</b><p>{{ item.order.seller.name }} · {{ item.order.receiver_address }}</p><p><a href="tel:{{ item.order.receiver_phone }}">{{ item.order.receiver_phone }}</a> · COD ${{ item.order.cod }}</p>{% if available %}<form method="post" enctype="multipart/form-data">{% csrf_token %}<label for="preset">{% shiptext \'Choose reason\' %}</label><select id="preset"><option value="">{% shiptext \'Choose reason\' %}</option><option value="{% shiptext \'Customer not answering\' %}">{% shiptext \'Customer not answering\' %}</option><option value="{% shiptext \'Customer changed location\' %}">{% shiptext \'Customer changed location\' %}</option><option value="{% shiptext \'Customer requests another date\' %}">{% shiptext \'Customer requests another date\' %}</option><option value="{% shiptext \'Customer refused parcel\' %}">{% shiptext \'Customer refused parcel\' %}</option><option value="">{% shiptext \'Other\' %}</option></select><label for="note">{% shiptext \'Reason / note\' %}</label><textarea id="note" name="note" rows="3" required maxlength="500" placeholder="{% shiptext \'Write a reason\' %}"></textarea><label>{% shiptext \'Photo (optional)\' %}</label><input type="file" name="photo" accept="image/*"><button>{% shiptext \'Send reason & open chat\' %}</button></form><script>document.getElementById(\'preset\').onchange=function(){document.getElementById(\'note\').value=this.value;document.getElementById(\'note\').focus();};</script>{% else %}<p>{% shiptext \'Only active verified parcels can be reported.\' %}</p>{% endif %}{% if error %}<p class="error" role="alert">{% shiptext error %}</p>{% endif %}</section>{% include \'shipdispatch/support_nav.html\' %}{% endblock %}'}
NEW_VIEW="\n\n# DS_SUPPORT_ORDER_UI_V2\nfrom .models import AssignmentItem\nfrom .delivery import submit_update\nfrom deliverpp.models import PPDeliveryBatch, PPDeliveryItem\nfrom orders.models import Order\nfrom django.db.models import F, Exists, OuterRef\nfrom django.urls import reverse\n\ndef eligible_items(shipper):\n    pp=PPDeliveryItem.objects.filter(batch_id=OuterRef('assignment__pp_batch_id'),order_id=OuterRef('order_id'),delivery_cleared_at__isnull=True)\n    return AssignmentItem.objects.filter(assignment__shipper=shipper,assignment__verified_at__isnull=False,assignment__pp_batch__status=PPDeliveryBatch.STATUS_PENDING,removed_at__isnull=True,order__status=Order.STATUS_OUT_FOR_DELIVERY,order__delivery_shipper_id=shipper.pk,order__is_deleted=False,order__is_locked=False).annotate(support_active=Exists(pp)).filter(support_active=True).select_related('order','order__seller','assignment')\n\n@never_cache\ndef order_case(request,pk):\n    shipper=shipper_of(request.user)\n    if not shipper: return HttpResponseForbidden()\n    item=get_object_or_404(AssignmentItem.objects.select_related('order','order__seller','assignment'),pk=pk,assignment__shipper=shipper,removed_at__isnull=True)\n    pending=item.delivery_updates.filter(kind=DeliveryUpdate.REMARK,review_status='PENDING').first()\n    if pending: return redirect('shipdispatch:support_thread',pk=pending.pk)\n    available=eligible_items(shipper).filter(pk=pk).exists()\n    error=''\n    if request.method=='POST':\n        if not available: return HttpResponseForbidden('Parcel is no longer available for delivery updates.')\n        try:\n            u=submit_update(shipper,request.user,item.order.tracking_no,DeliveryUpdate.REMARK,request.POST.get('note',''),request.FILES.get('photo'),assignment_id=item.assignment_id)\n            return redirect('shipdispatch:support_thread',pk=u.pk)\n        except DispatchError as e: error=str(e)\n    return render(request,'shipdispatch/support_order.html',{'item':item,'available':available,'error':error,'staff':False})\n"
BACK='<a class="ds-support-back" href="{BACK}" aria-label="{% shiptext \'Back\' %}"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m12 5-7 7 7 7M5 12h14"/></svg></a>'
TRANSLATIONS={'Report reason': 'រាយការណ៍មូលហេតុ', 'Choose reason': 'ជ្រើសរើសមូលហេតុ', 'Customer not answering': 'ភ្ញៀវមិនលើកទូរស័ព្ទ', 'Customer changed location': 'ភ្ញៀវប្តូរទីតាំង', 'Customer requests another date': 'ភ្ញៀវស្នើដឹកថ្ងៃផ្សេង', 'Customer refused parcel': 'ភ្ញៀវមិនទទួលឥវ៉ាន់', 'Write a reason': 'សរសេរមូលហេតុ', 'Photo (optional)': 'រូបថត (មិនចាំបាច់)', 'Send reason & open chat': 'ផ្ញើមូលហេតុ និងបើកការសន្ទនា', 'Only active verified parcels can be reported.': 'អាចរាយការណ៍បានតែឥវ៉ាន់ដែលបានផ្ទៀងផ្ទាត់ និងកំពុងដឹក។', 'Select order': 'ជ្រើសរើសឥវ៉ាន់', 'Search tracking / phone': 'ស្វែងរកលេខកូដ / លេខទូរស័ព្ទ', 'No active verified orders.': 'មិនមានឥវ៉ាន់កំពុងដឹកដែលបានផ្ទៀងផ្ទាត់។', 'Back': 'ត្រឡប់ក្រោយ', 'Send voice or text': 'ផ្ញើសំឡេង ឬសារ', 'Choose an order to report a reason.': 'ជ្រើសរើសឥវ៉ាន់ដើម្បីរាយការណ៍មូលហេតុ។'}
n='shipdispatch/support.py'
if 'DS_SUPPORT_ORDER_UI_V2' not in get(n):
    once(n,"'archived':archived,'support_base':", "'archived':archived,'selectable_orders':eligible_items(shipper_of(request.user)).order_by('-assignment__opened_at','pk') if not staff and not archived else [],'support_base':")
    put(n,get(n)+NEW_VIEW)
n='shipdispatch/urls.py'
if "name='support_order'" not in get(n):put(n,get(n)+"\nurlpatterns += [path('support/order/<int:pk>/',support.order_case,name='support_order')]\n")
n='shipdispatch/templatetags/shipper_language.py'
if "'support_order'" not in get(n):put(n,get(n).replace("'support_thread')","'support_thread','support_order')")+'\nTRANSLATIONS.update('+repr(TRANSLATIONS)+')\n')
for prefix in ('templates/shipdispatch/','shipdispatch/templates/shipdispatch/'):
    for name,content in PAYLOAD.items(): put(prefix+name,content)
    n=prefix+'base.html'
    if (root/n).is_file():
        s=get(n);put(n,s.replace("or request.resolver_match.url_name == 'support_thread' %}","or request.resolver_match.url_name == 'support_thread' or request.resolver_match.url_name == 'support_order' %}"))
    for name,back_url in [('support_inbox.html',"{% url 'shipdispatch:home' %}"),('support_thread.html',"{% url 'shipdispatch:support' %}")]:
        n=prefix+name
        if not (root/n).is_file():continue
        s=get(n)
        if 'support_nav.html' in s:continue
        s=re.sub(r'{% block header %}.*?{% endblock %}', '{% block header %}'+BACK.replace('{BACK}',back_url)+'{% endblock %}',s,count=1,flags=re.S)
        s=s.replace('{% block content %}',"{% block content %}{% if staff %}<p><a href=\"{% if request.resolver_match.url_name == 'support_thread' %}{% url 'shipdispatch:remarks' %}{% else %}{% url 'shipdispatch:control' %}{% endif %}\">← Back</a></p>{% endif %}",1)
        if name=='support_inbox.html':
            picker='''{% if not staff and not archived %}<section class="ds-support-picker"><h2>{% shiptext "Select order" %}</h2><p>{% shiptext "Choose an order to report a reason." %}</p><input id="ds-case-search" placeholder="{% shiptext 'Search tracking / phone' %}" type="search"><div style="max-height:300px;overflow:auto;margin-top:10px">{% for item in selectable_orders %}<a class="ds-case-option" style="display:block;padding:12px 4px;border-bottom:1px solid #e1eae5;color:#087d47" href="{% url 'shipdispatch:support_order' item.pk %}"><b>{{ item.order.tracking_no }}</b> · {{ item.order.seller.name }}<br>{{ item.order.receiver_address }} · {{ item.order.receiver_phone }} · ${{ item.order.cod }} <span style="float:right">→</span></a>{% empty %}<p>{% shiptext "No active verified orders." %}</p>{% endfor %}</div></section><script>document.getElementById('ds-case-search').addEventListener('input',function(){const q=this.value.toLowerCase().trim();document.querySelectorAll('.ds-case-option').forEach(a=>a.hidden=!a.textContent.toLowerCase().includes(q));});</script><style>.ds-case-option[hidden]{display:none!important}</style>{% endif %}'''
            s=s.replace('{% for c in cases %}',picker+'{% for c in cases %}',1)
        else:
            s=s.replace('<form method="post" enctype="multipart/form-data" id="support-reply">','<h2>{% shiptext "Send voice or text" %}</h2><form method="post" enctype="multipart/form-data" id="support-reply">',1)
        idx=s.rfind('{% endblock %}');s=s[:idx]+"{% include 'shipdispatch/support_nav.html' %}"+s[idx:];put(n,s)
    n=prefix+'home.html'
    if (root/n).is_file():
        s=get(n)
        if 'DS_SUPPORT_ORDER_LINK' not in s:
            # Insert at the start of the existing order-detail panel, independent of its inner layout.
            pattern=r'(<div\s+class="ds-extra"[^>]*>)'
            link='''<!-- DS_SUPPORT_ORDER_LINK -->{% if batch.verified_at and item.order.status == 'OUT_FOR_DELIVERY' %}<a class="ds-support-order-link" style="display:flex;gap:7px;align-items:center;justify-content:center;padding:10px;margin:8px 0;border-radius:8px;background:#e2f3e8;color:#087d47;font-weight:700" href="{% url 'shipdispatch:support_order' item.pk %}"><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 5h16v12H9l-5 4zM8 9h8m-8 4h5"/></svg>{% shiptext "Report reason" %} / {% shiptext "Open chat" %}</a>{% endif %}'''
            s,count=re.subn(pattern,lambda m:m[0]+link,s,count=1)
            if not count:raise SystemExit('Order detail panel not found in '+n+'; no files changed.')
            put(n,s)
    n=prefix+'delivery.html'
    if (root/n).is_file():
        s=get(n)
        if 'DS_SUPPORT_ORDER_LINK' not in s:
            pattern=r'<button type="button" class="secondary select-order" data-code="{{ item.order.tracking_no }}" data-kind="REMARK">.*?</button>'
            link='''<!-- DS_SUPPORT_ORDER_LINK --><a class="ds-support-order-link" style="display:block;text-align:center;background:#e2f3e8;color:#087d47;padding:12px;border-radius:8px;font-weight:700" href="{% url 'shipdispatch:support_order' item.pk %}">{% shiptext "Report reason" %} / {% shiptext "Open chat" %}</a>'''
            s,count=re.subn(pattern,lambda m:link,s,count=1)
            if not count:raise SystemExit('Add reason button not found in '+n+'; no files changed.')
            put(n,s)
for n,s in changes.items():
    if n.endswith('.py'):compile(s,n,'exec')
backup=root/('shipper_support_ui_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
for n,s in changes.items():
    f=root/n
    if f.is_file():
        b=backup/n;b.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(f,b)
    f.parent.mkdir(parents=True,exist_ok=True);f.write_text(s,encoding='utf-8');print('UPDATED:',n)
print('Backup:',backup)
print('No database migration required. Restart Django and refresh.')
