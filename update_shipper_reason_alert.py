"""Install direct per-order support reports and persistent unread feedback alerts.
Run from the DS Express project root; back up the database before migration.
"""
from pathlib import Path
from datetime import datetime
import re, sys, shutil

root=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
app=root/'shipdispatch'
if not (root/'manage.py').is_file() or not (app/'support.py').is_file():
    raise SystemExit('Run in the existing DS Express folder after the previous Shipper Support update.')
changes={}
def read(p): return changes.get(p,p.read_text(encoding='utf-8'))
def put(p,s): changes[p]=s
def replace(s,a,b):
    if a not in s: raise SystemExit('Expected source not found; no files changed: '+a[:110])
    return s.replace(a,b,1)

p=app/'models.py';s=read(p)
if 'shipper_seen_message_id' not in s:
    s=replace(s,"    purged_at = models.DateTimeField(null=True, blank=True)\n", "    purged_at = models.DateTimeField(null=True, blank=True)\n    shipper_seen_message_id = models.PositiveBigIntegerField(default=0)\n")
    put(p,s)
m=app/'migrations/0007_support_feedback_seen.py'
if not m.exists():
    put(m,"from django.db import migrations, models\n\nclass Migration(migrations.Migration):\n    dependencies = [('shipdispatch', '0006_supportmessage')]\n    operations = [migrations.AddField(model_name='deliveryupdate', name='shipper_seen_message_id', field=models.PositiveBigIntegerField(default=0))]\n")

p=app/'support.py';s=read(p)
if '# DS_REASON_ALERT_V1' not in s:
    s=replace(s,'from django.db.models import Max','from django.db.models import Max, Q, F, Exists, OuterRef')
    s=replace(s,'from .models import AssignmentItem','from .models import AssignmentItem, Assignment, Reservation')
    s=replace(s,'from .services import DispatchError','from .services import DispatchError, unlocked, normalize_image')
    start=s.index('def eligible_items(shipper):');end=s.index('@never_cache\ndef order_case',start)
    s=s[:start]+'''# DS_REASON_ALERT_V1

def eligible_items(shipper):
    # A reserved parcel may need internal help before office verification.
    # Publication still goes through the existing verified-delivery approval gate.
    pp=PPDeliveryItem.objects.filter(batch_id=OuterRef('assignment__pp_batch_id'),order_id=OuterRef('order_id'),delivery_cleared_at__isnull=True)
    reserved=Reservation.objects.filter(item_id=OuterRef('pk'))
    base=AssignmentItem.objects.filter(assignment__shipper=shipper,removed_at__isnull=True,order__is_deleted=False,order__is_locked=False).annotate(support_active=Exists(pp),support_reserved=Exists(reserved))
    return base.filter(Q(assignment__verified_at__isnull=True,support_reserved=True,order__status__in=[Order.STATUS_CREATED,Order.STATUS_INBOUND]) | Q(assignment__verified_at__isnull=False,assignment__pp_batch__status=PPDeliveryBatch.STATUS_PENDING,order__status=Order.STATUS_OUT_FOR_DELIVERY,order__delivery_shipper_id=shipper.pk,support_active=True)).select_related('order','order__seller','assignment')

@transaction.atomic
def submit_support_reason(shipper,user,item,note,upload):
    unlocked()
    batch=Assignment.objects.select_for_update().get(pk=item.assignment_id,shipper=shipper)
    if batch.verified_at:
        return submit_update(shipper,user,item.order.tracking_no,DeliveryUpdate.REMARK,note,upload,assignment_id=batch.pk)
    item=AssignmentItem.objects.select_for_update().get(pk=item.pk,assignment=batch)
    order=Order.objects.select_for_update().get(pk=item.order_id)
    if item.removed_at or order.is_deleted or order.is_locked or order.status not in (Order.STATUS_CREATED,Order.STATUS_INBOUND) or not Reservation.objects.filter(item=item,order=order).exists():
        raise DispatchError('Parcel is no longer available for delivery updates.')
    existing=item.delivery_updates.filter(kind=DeliveryUpdate.REMARK,review_status='PENDING').first()
    if existing: return existing
    note=note.strip()
    if not note: raise DispatchError('Enter a reason or remark.')
    if len(note)>500: raise DispatchError('Maximum 500 characters.')
    jpeg=normalize_image(upload) if upload else None
    return DeliveryUpdate.objects.create(item=item,kind=DeliveryUpdate.REMARK,note=note,created_by=user,jpeg=jpeg,has_photo=bool(jpeg))

''' + s[end:]
    s=replace(s,"u=submit_update(shipper,request.user,item.order.tracking_no,DeliveryUpdate.REMARK,request.POST.get('note',''),request.FILES.get('photo'),assignment_id=item.assignment_id)","u=submit_support_reason(shipper,request.user,item,request.POST.get('note',''),request.FILES.get('photo'))")
    s=s.replace("error='Parcel is not in your active verified delivery list.'","error='Parcel is not in your active collection or delivery list.'")
    # Existing counts contract is preserved; additional data is strictly scoped to the current shipper.
    old="    return JsonResponse({'open':active.count(),'revision':str(active.aggregate(last=Max('pk'))['last'])+':'+str(SupportMessage.objects.filter(case__in=qs).aggregate(last=Max('pk'))['last'])})"
    new="""    payload={'open':active.count(),'revision':str(active.aggregate(last=Max('pk'))['last'])+':'+str(SupportMessage.objects.filter(case__in=qs).aggregate(last=Max('pk'))['last'])}
    if not staff:
        unread=SupportMessage.objects.filter(case__in=qs,from_staff=True,pk__gt=F('case__shipper_seen_message_id'))
        cases=list(unread.values('case_id','case__item_id').annotate(latest=Max('pk')).order_by('-latest'))
        payload.update(unread=len(cases),unread_cases=[{'case':c['case_id'],'item':c['case__item_id'],'url':reverse('shipdispatch:support_thread',args=[c['case_id']])} for c in cases])
    return JsonResponse(payload)"""
    s=replace(s,old,new)
    # Mark only messages present in the actual rendered conversation, not on polling.
    s=replace(s,"    msgs=u.support_messages.select_related('author').defer('audio').order_by('created_at','pk')\n", "    msgs=list(u.support_messages.select_related('author').defer('audio').order_by('created_at','pk'))\n    if not staff and request.method=='GET':\n        seen=max((m.pk for m in msgs if m.from_staff),default=0)\n        if seen: qs.filter(pk=u.pk,shipper_seen_message_id__lt=seen).update(shipper_seen_message_id=seen)\n")
    put(p,s)

# Do not let a previously removed parcel's internal report become an official reason.
p=app/'delivery.py';s=read(p)
if '# DS_SUPPORT_PREVERIFY_GUARD' not in s:
    s=replace(s,"        batch=u.item.assignment.pp_batch\n", "        # DS_SUPPORT_PREVERIFY_GUARD\n        if not u.item.assignment.verified_at or u.item.removed_at:\n            raise DispatchError('Verify the collection before publishing a reason. Removed parcels cannot be published.')\n        batch=u.item.assignment.pp_batch\n")
    put(p,s)

# Update actual templates in both possible Django search paths; no reliance on an old full replacement.
svg='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M4 5h16v12H9l-5 4zM8 9h8m-8 4h5"/></svg>'
row='''<!-- DS_REASON_ALERT_ROW -->{% if item.collection_status == 'collecting' or item.collection_status == 'checking' or item.collection_status == 'pending' or item.collection_status == 'draft' or item.collection_remark.review_status == 'PENDING' %}<a class="ds-report-row ds-reason-action" data-support-item="{{ item.pk }}" href="{% url 'shipdispatch:support_order' item.pk %}">'''+svg+'''<span>{% shiptext 'Add reason' %}</span><span class="ds-unread-dot" hidden></span></a>{% else %}<a class="ds-reason-action ds-feedback-only" data-support-item="{{ item.pk }}" href="{% url 'shipdispatch:support_order' item.pk %}" hidden>'''+svg+'''<span>{% shiptext 'New reply' %}</span><span class="ds-unread-dot" hidden></span></a>{% endif %}'''
style='''<style>/* DS_REASON_ALERT_STYLE */.ds-assign .ds-reason-action{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:700;line-height:1.4;color:#087d47!important;background:#e2f3e8;border:1px solid #cce7d5;border-radius:8px;min-height:34px;padding:5px 10px;margin:5px 0;text-decoration:none}.ds-assign .ds-reason-action[hidden],.ds-unread-dot[hidden]{display:none!important}.ds-assign .ds-reason-action.has-feedback{background:#fee2e2;color:#b91c1c!important;border-color:#fecaca}.ds-unread-dot{width:8px;height:8px;border-radius:50%;background:#dc2626;flex:none}.ds-assign .ds-order-meta{display:flex!important}</style>'''
# Global polling on all shipper pages (not internal staff layout); reads do not clear feedback.
alert='''<!-- DS_REASON_ALERT_GLOBAL -->{% if request.user.is_authenticated and request.resolver_match.url_name != 'login' %}<style>#ds-feedback-banner{display:flex;align-items:center;gap:8px;max-width:650px;margin:8px auto 12px;padding:12px 14px;background:#b91c1c;color:white!important;border-radius:10px;font-weight:700;text-decoration:none;box-shadow:0 3px 9px #b91c1c25}#ds-feedback-banner[hidden]{display:none!important}#ds-feedback-banner .ds-feedback-number{background:white;color:#b91c1c;border-radius:20px;padding:2px 9px;margin-left:auto}#ds-support-entry.ds-feedback-red{background:#b91c1c!important}</style><a id="ds-feedback-banner" href="{% url 'shipdispatch:support' %}" role="status" aria-live="polite" hidden>'''+svg+'''<span>{% shiptext 'New call center feedback' %}</span><span class="ds-feedback-number"></span></a><script>(function(){const banner=document.getElementById('ds-feedback-banner');if(!banner)return;const main=document.querySelector('body>main');if(main)main.prepend(banner);const normal='{% url "shipdispatch:support" %}';const newReply="{% shiptext 'New reply' %}";const addReason="{% shiptext 'Add reason' %}";let busy=false;async function poll(){if(busy)return;busy=true;try{const response=await fetch('{% url "shipdispatch:support_counts" %}',{cache:'no-store',credentials:'same-origin'});if(!response.ok)return;const d=await response.json();const cases=d.unread_cases||[];banner.hidden=!cases.length;banner.href=cases.length?cases[0].url:normal;banner.querySelector('.ds-feedback-number').textContent=cases.length||'';const floating=document.getElementById('ds-support-entry');if(floating){floating.classList.toggle('ds-feedback-red',!!cases.length);floating.href=cases.length?cases[0].url:normal;}const byItem=new Map();for(const c of cases){if(!byItem.has(String(c.item)))byItem.set(String(c.item),c);}document.querySelectorAll('[data-support-item]').forEach(a=>{if(!a.dataset.originalHref)a.dataset.originalHref=a.getAttribute('href');const c=byItem.get(a.dataset.supportItem),feedbackOnly=a.classList.contains('ds-feedback-only');a.classList.toggle('has-feedback',!!c);a.hidden=feedbackOnly&&!c;a.href=c?c.url:a.dataset.originalHref;const text=a.querySelector('span');if(text)text.textContent=c?newReply:addReason;const dot=a.querySelector('.ds-unread-dot');if(dot)dot.hidden=!c;});}catch(e){}finally{busy=false;}}poll();setInterval(poll,5000);document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();});})();</script>{% endif %}'''
# This banner may appear after block content in source, but script moves it into main above content.
for folder in (root/'templates/shipdispatch',app/'templates/shipdispatch'):
    p=folder/'home.html'
    if p.exists():
        s=read(p)
        if 'DS_REASON_ALERT_ROW' not in s:
            # Remove the two older conditional report links; preserve all order details.
            s=re.sub(r"{% if batch\.verified_at and item\.order\.status == 'OUT_FOR_DELIVERY' %}<a class=\"ds-report-row\".*?</a>{% endif %}", '',s,flags=re.S)
            s=re.sub(r"{% if batch\.verified_at and item\.order\.status == 'OUT_FOR_DELIVERY' %}<a class=\"ds-support-order-link\".*?</a>{% endif %}", '',s,flags=re.S)
            anchor='<div class="ds-extra" id="ds-extra-{{ batch.pk }}-{{ forloop.counter }}" hidden>'
            s=replace(s,anchor,row+anchor)
            s=replace(s,'</style>','</style>'+style)
            put(p,s)
    p=folder/'base.html'
    if p.exists():
        s=read(p)
        if 'DS_REASON_ALERT_GLOBAL' not in s: put(p,replace(s,'</main>','</main>'+alert))
    p=folder/'support_order.html'
    if p.exists():
        s=read(p)
        if 'DS_PREVERIFY_HELP' not in s:
            s=replace(s,'{% if available %}<form','{% if available %}<!-- DS_PREVERIFY_HELP -->{% if not item.assignment.verified_at %}<p class="pending">{% shiptext "Internal report only until collection is verified." %}</p>{% endif %}<form')
            s=s.replace('Only active verified parcels can be reported.','Only active collected parcels can be reported.')
            s=s.replace("href=\"{% url 'shipdispatch:support' %}\" aria-label=", "href=\"{% url 'shipdispatch:home' %}?mode=deliver&amp;list=1#ds-batches\" aria-label=",1)
            put(p,s)
    for name in ('report_picker.html','support_inbox.html'):
        p=folder/name
        if p.exists():
            s=read(p);new=s.replace('No active verified orders.','No active collected orders.')
            if s!=new: put(p,new)

p=app/'templatetags/shipper_language.py';s=read(p)
if '# DS_REASON_ALERT_LANG' not in s:
    d={'Add reason':'បន្ថែមមូលហេតុ','New reply':'មានចម្លើយថ្មី','New call center feedback':'មានសារថ្មីពីការិយាល័យ','Internal report only until collection is verified.':'មូលហេតុនេះសម្រាប់ការិយាល័យ រហូតដល់បញ្ជីបានផ្ទៀងផ្ទាត់។','Only active collected parcels can be reported.':'អាចរាយការណ៍បានតែឥវ៉ាន់ដែលកំពុងប្រមូល ឬកំពុងដឹក។','No active collected orders.':'មិនមានឥវ៉ាន់កំពុងប្រមូល ឬកំពុងដឹក។','Parcel is not in your active collection or delivery list.':'ឥវ៉ាន់នេះមិនស្ថិតក្នុងបញ្ជីប្រមូល ឬបញ្ជីដឹករបស់អ្នកទេ។'}
    put(p,s+'\n# DS_REASON_ALERT_LANG\nTRANSLATIONS.update('+repr(d)+')\n')

# Validate Python before touching anything.
for p,s in changes.items():
    if p.suffix=='.py': compile(s,str(p),'exec')
backup=root/('shipper_reason_alert_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
for p,s in changes.items():
    if p.exists():
        b=backup/p.relative_to(root);b.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,b)
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s,encoding='utf-8')
    print('UPDATED:',p.relative_to(root))
print('Backup:',backup)
print('Run: py manage.py migrate shipdispatch ; py manage.py check ; restart server and refresh.')
