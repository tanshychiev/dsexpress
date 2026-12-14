from pathlib import Path
from datetime import datetime
import sys,re,shutil
root=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
if not (root/'manage.py').exists(): raise SystemExit('Run from the DS Express project folder.')
backup=root/('shipper_report_scan_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
changes={}
def read(n): return changes.get(n,(root/n).read_text(encoding='utf-8') if (root/n).exists() else '')
def put(n,s): changes[n]=s
n='shipdispatch/support.py'; s=read(n)
if 'def eligible_items(' not in s or 'def order_case(' not in s: raise SystemExit('Install previous support navigation update first.')
if 'def report_picker(' not in s:
    s+='''\n\n@never_cache\n@require_GET\ndef report_picker(request):\n    shipper=shipper_of(request.user)\n    if not shipper: return HttpResponseForbidden()\n    items=eligible_items(shipper).defer('photo__jpeg').order_by('-assignment__opened_at','-pk')\n    code=request.GET.get('code','').strip()\n    error=''\n    if code:\n        item=items.filter(order__tracking_no__iexact=code).first() if len(code)<=100 else None\n        if item: return redirect('shipdispatch:support_order',pk=item.pk)\n        error='Parcel is not in your active verified delivery list.'\n    return render(request,'shipdispatch/report_picker.html',{'selectable_orders':items,'error':error,'code':code,'staff':False})\n'''
    # photo isn't selected by eligible_items; do not use a related defer unnecessarily
    s=s.replace("eligible_items(shipper).defer('photo__jpeg').order_by", "eligible_items(shipper).order_by")
put(n,s)
n='shipdispatch/urls.py'; s=read(n)
if "name='report_picker'" not in s: s+="\nurlpatterns += [path('report/',support.report_picker,name='report_picker')]\n"
put(n,s)
n='shipdispatch/templatetags/shipper_language.py';s=read(n)
if "'report_picker'" not in s: s=s.replace("'support_order')", "'support_order','report_picker')")
if 'DS_REPORT_SCAN_LANG' not in s: s+='\n# DS_REPORT_SCAN_LANG\nTRANSLATIONS.update('+repr({'Report a problem':'រាយការណ៍បញ្ហា','Find order':'ស្វែងរកឥវ៉ាន់','Scan or choose parcel':'ស្កេន ឬជ្រើសរើសឥវ៉ាន់','Parcel is not in your active verified delivery list.':'ឥវ៉ាន់នេះមិនស្ថិតក្នុងបញ្ជីដឹកដែលបានផ្ទៀងផ្ទាត់របស់អ្នកទេ។','Search location / phone / tracking':'ស្វែងរកទីតាំង / លេខទូរស័ព្ទ / លេខកូដ','No matching orders.':'រកមិនឃើញឥវ៉ាន់។'})+')\n'
put(n,s)
PICKER='''{% extends 'shipdispatch/base.html' %}{% load shipper_language %}
{% block header %}<a class="ds-support-back" href="{% url 'shipdispatch:home' %}?mode=deliver&amp;list=1#ds-batches" aria-label="{% shiptext 'Back' %}"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m12 5-7 7 7 7M5 12h14"/></svg></a>{% endblock %}
{% block content %}<style>.ds-report-picker h1{font-size:22px}.ds-report-picker .find-row{display:flex;gap:8px;align-items:stretch}.ds-report-picker .find-row input{flex:1;min-width:0}.ds-report-picker .find-row button{width:auto;white-space:nowrap}.ds-report-picker .report-item{display:block;padding:14px 10px;margin:8px 0;border:1px solid #dce9e0;border-radius:10px;color:#087d47;text-decoration:none;background:#fff}.ds-report-picker .report-item[hidden]{display:none!important}.ds-report-picker .report-item span{display:block;font-size:14px;margin-top:4px;overflow-wrap:anywhere}.ds-report-picker .report-item b{display:block;font-size:16px}.ds-report-picker button{min-height:44px}.ds-report-picker #reader{max-width:100%;overflow:hidden}.ds-report-picker .error{color:#b42318}</style><div class="ds-report-picker"><h1>{% shiptext 'Report a problem' %}</h1><section><h2>{% shiptext 'Scan or choose parcel' %}</h2><form method="get" id="report-find" action="{% url 'shipdispatch:report_picker' %}"><label for="code">{% shiptext 'Tracking number' %}</label><div class="find-row"><input id="code" name="code" value="{{ code }}" maxlength="100" autocomplete="off" placeholder="{% shiptext 'Scan or type tracking number' %}" required><button type="submit">{% shiptext 'Find order' %}</button></div><button type="button" id="scan" class="secondary" style="margin-top:10px;width:100%">{% shiptext 'Open camera scanner' %}</button><div id="reader"></div></form>{% if error %}<p class="error" role="alert">{% shiptext error %}</p>{% endif %}</section><section><h2>{% shiptext 'Select order' %}</h2><input type="search" id="report-filter" placeholder="{% shiptext 'Search location / phone / tracking' %}">{% for item in selectable_orders %}<a class="report-item" href="{% url 'shipdispatch:support_order' item.pk %}"><b>{{ item.order.tracking_no }} <span style="float:right;margin:0">→</span></b><span>{{ item.order.seller.name }} · {{ item.order.receiver_address }}</span><span>{{ item.order.receiver_phone }} · COD ${{ item.order.cod }}</span></a>{% empty %}<p>{% shiptext 'No active verified orders.' %}</p>{% endfor %}<p id="report-no-match" hidden>{% shiptext 'No matching orders.' %}</p></section></div>{% include 'shipdispatch/support_nav.html' %}{% endblock %}
{% block scripts %}{% include 'shipdispatch/scanner.html' %}<script>(function(){const code=document.getElementById('code'), form=document.getElementById('report-find'), search=document.getElementById('report-filter'), rows=[...document.querySelectorAll('.report-item')];code.addEventListener('input',function(e){if(!e.isTrusted&&code.value.trim()){form.requestSubmit();}});search.addEventListener('input',function(){const q=search.value.trim().toLowerCase();let shown=0;rows.forEach(a=>{a.hidden=!a.textContent.toLowerCase().includes(q);if(!a.hidden)shown++;});document.getElementById('report-no-match').hidden=shown>0||!q;});})();</script>{% endblock %}'''
LINK='''<a class="ds-report-direct" href="{% url 'shipdispatch:report_picker' %}" style="display:flex;align-items:center;justify-content:center;gap:7px;margin:10px 0;padding:12px;border-radius:10px;border:1px solid #c8e5d3;background:#e4f3e9;color:#087d47!important;font-weight:700;text-decoration:none"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 5h16v12H9l-5 4zM8 9h8m-8 4h5"/></svg>{% shiptext 'Report a problem' %}</a>'''
ROW='''{% if batch.verified_at and item.order.status == 'OUT_FOR_DELIVERY' %}<a class="ds-report-row" href="{% url 'shipdispatch:support_order' item.pk %}" style="display:inline-flex;gap:5px;align-items:center;padding:7px 10px;margin:4px 0 8px;background:#e2f3e8;color:#087d47!important;border-radius:8px;font-weight:700;font-size:12px;text-decoration:none"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 5h16v12H9l-5 4zM8 9h8m-8 4h5"/></svg>{% shiptext 'Report reason' %}</a>{% endif %}'''
for prefix in ('templates/shipdispatch/','shipdispatch/templates/shipdispatch/'):
    put(prefix+'report_picker.html',PICKER)
    for name in ('base.html','home.html','delivery.html','support_inbox.html'):
        n=prefix+name;s=read(n)
        if not s: continue
        if name=='base.html' and "url_name == 'report_picker'" not in s: s=s.replace("or request.resolver_match.url_name == 'support_order' %}","or request.resolver_match.url_name == 'support_order' or request.resolver_match.url_name == 'report_picker' %}")
        if name=='home.html' and 'ds-report-row' not in s:
            # Visible per-parcel button before the expandable details, preserving existing image/details UI.
            s=re.sub(r'(<div class="ds-extra" id="ds-extra-\{\{ batch.pk \}\}-\{\{ forloop.counter \}\}" hidden>)',lambda m:ROW+m.group(1),s)
        if name=='home.html' and 'ds-report-direct' not in s:
            # New direct action after main home heading / before dashboard buttons, or after heading in collection view.
            mark='{% block content %}'
            # place after primary layout opening, not in global header
            m=re.search(r'<div class="ds-assign(?:\s[^"]*)?"[^>]*>',s)
            if m: s=s[:m.end()]+"{% if collection_mode == 'home' or request.GET.list == '1' %}"+LINK+"{% endif %}"+s[m.end():]
        if name=='delivery.html' and 'ds-report-direct' not in s:
            # If a code is already scanned, use it; otherwise open the full picker.
            link=LINK.replace('class="ds-report-direct"','class="ds-report-direct" id="ds-report-from-scan"')
            s=s.replace('{% if not selected_batch or batch_can_update %}',link+'{% if not selected_batch or batch_can_update %}',1)
            script='''<script>(function(){const a=document.getElementById('ds-report-from-scan');if(!a)return;a.addEventListener('click',function(e){const code=document.getElementById('code');if(code&&code.value.trim()){e.preventDefault();location.href=a.href+'?code='+encodeURIComponent(code.value.trim());}});})();</script>'''
            s=s.replace('{% block scripts %}','{% block scripts %}'+script,1)
        if name=='support_inbox.html' and 'ds-report-direct' not in s:
            s=s.replace('{% if not staff and not archived %}<section', '{% if not staff and not archived %}'+LINK+'{% endif %}{% if not staff and not archived %}<section',1)
        put(n,s)
# Existing Scan Done form: if a reason is submitted there, open the support thread immediately.
n='shipdispatch/views.py';s=read(n)
if 'DS_REPORT_SCAN_THREAD' not in s:
    target="            submit_update(shipper,request.user,request.POST.get('code','').strip(),request.POST.get('kind',''),request.POST.get('note',''),request.FILES.get('photo'),assignment_id=selected_batch.pk if selected_batch else None)"
    if target not in s: raise SystemExit('Delivery view differs from expected; no files changed.')
    s=s.replace(target,target.replace('            submit_update','            update=submit_update')+"\n            # DS_REPORT_SCAN_THREAD\n            if update.kind == DeliveryUpdate.REMARK: return redirect('shipdispatch:support_thread',pk=update.pk)",1)
put(n,s)
for n,s in changes.items():
    if n.endswith('.py'): compile(s,n,'exec')
for n,s in changes.items():
    p=root/n
    if p.exists() and p.read_text(encoding='utf-8')==s: continue
    if p.exists(): b=backup/n;b.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,b)
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s,encoding='utf-8');print('UPDATED:',n)
print('Backup:',backup,'\nNo migration required. Restart Django and refresh.')
