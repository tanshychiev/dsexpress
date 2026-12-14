"""DS Express: active collection editing, early save/close, and compact recent history.
Requires the multiple-collections + collection navigation update. No schema change.
"""
from pathlib import Path
from datetime import datetime
import shutil, sys

root=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
if not (root/'manage.py').is_file(): raise SystemExit('Run inside the DS Express project folder.')
changes={}
def read(rel):
    p=root/rel
    if not p.is_file(): raise SystemExit('Missing '+str(p)+'; no changes made.')
    return p.read_text(encoding='utf-8-sig')
def swap(s, old, new, label):
    if new in s: return s
    if s.count(old)!=1: raise SystemExit('Unexpected source: '+label+'; no changes made.')
    return s.replace(old,new,1)

rel='shipdispatch/services.py'; s=read(rel)
if 'new_collection=False' not in s: raise SystemExit('Install the multiple-collections navigation fix first.')
service='''@transaction.atomic
def save_collection(shipper, user, batch_id):
    # DS_COLLECTION_SAVE_V1: close the collection, not the delivery/COD record.
    unlocked()
    Shipper.objects.select_for_update().get(pk=shipper.pk)
    batch=Assignment.objects.select_for_update().filter(pk=batch_id,shipper=shipper).first()
    if not batch or batch.assisted_reason:
        raise DispatchError('This collection is not available for shipper editing.')
    if batch.closed_at or batch.verified_at:
        raise DispatchError('This collection is already closed.')
    now=timezone.now()
    if now>=batch.closes_at or batch.date!=timezone.localdate(now):
        raise DispatchError('This collection has expired. Refresh your collections.')
    batch.closed_at=now
    batch.save(update_fields=['closed_at'])
    return batch

'''
s=swap(s,'@transaction.atomic\ndef verify(batch_id,user):',service+'@transaction.atomic\ndef verify(batch_id,user):','save service')
s=swap(s,"    if now<batch.closes_at: raise DispatchError('Wait until the 20-minute collection window closes.')","    if not batch.closed_at and now<batch.closes_at: raise DispatchError('Wait until the collection is saved or the 20-minute window closes.')",'verify early save')
changes[rel]=s
rel='shipdispatch/views.py'; s=read(rel)
old="    rows=[(b,b.items.filter(removed_at__isnull=True).select_related('order','photo').defer('photo__jpeg'),b.control_scans.filter(voided_at__isnull=True).count()) for b in batches]\n    return render(request,'shipdispatch/home.html',{'shipper':shipper,'evening_start':f'{getattr(settings, \"SHIPDISPATCH_EVENING_START_HOUR\", 17):02d}:00','total_collected':sum(len(r[1]) for r in rows),'batches':rows,'active_collection':active,'collection_mode':mode})"
new="""    # DS_COLLECTION_HISTORY_V1: current collection plus up to four closed batches today.
    closed=[b for b in batches if b.closed_at][:4]
    visible=([active] if active else [])+closed
    rows=[(b,b.items.filter(removed_at__isnull=True).select_related('order','photo').defer('photo__jpeg'),b.control_scans.filter(voided_at__isnull=True).count()) for b in visible]
    total=AssignmentItem.objects.filter(assignment__shipper=shipper,assignment__date=timezone.localdate(),removed_at__isnull=True).count()
    return render(request,'shipdispatch/home.html',{'shipper':shipper,'evening_start':f'{getattr(settings, "SHIPDISPATCH_EVENING_START_HOUR", 17):02d}:00','total_collected':total,'batches':rows,'active_collection':active,'collection_mode':mode,'collection_count':len(batches),'older_collection_ids':[b.pk for b in closed[2:]],'has_more_collections':len(closed)>2})"""
s=swap(s,old,new,'home collection context')
old="    code=request.POST.get('code','').strip()\n    if not code or len(code)>50: return JsonResponse({'error':'Invalid tracking number.'},status=400)\n    try:\n        batch_id=int(request.POST['batch_id']) if request.POST.get('batch_id') else None"
new="""    if request.POST.get('action')=='save_collection':
        from .services import save_collection
        try:
            batch=save_collection(shipper,request.user,int(request.POST.get('batch_id','')))
            return JsonResponse({'ok':True,'batch_id':batch.pk,'closed':True})
        except (ValueError,TypeError): return JsonResponse({'error':'Invalid collection.'},status=400)
        except DispatchError as e: return JsonResponse({'error':str(e)},status=400)
        except (IntegrityError,OperationalError): return JsonResponse({'error':'Collection changed. Refresh and try again.'},status=409)
    code=request.POST.get('code','').strip()
    if not code or len(code)>50: return JsonResponse({'error':'Invalid tracking number.'},status=400)
    try:
        batch_id=int(request.POST['batch_id']) if request.POST.get('batch_id') else None"""
s=swap(s,old,new,'save endpoint'); changes[rel]=s

# Use the currently effective project-level template, then keep both copies identical.
rel='templates/shipdispatch/home.html'; s=read(rel)
if 'data-batch-id' not in s or 'collection_mode' not in s: raise SystemExit('Install the previous collection navigation fix first.')
s=swap(s,'</style>','''/* DS_COLLECTION_HISTORY_V1 */
.ds-assign .ds-history-row[hidden],.ds-assign .ds-history-details[hidden]{display:none!important}
.ds-assign .ds-history-row{padding:12px 13px;margin-bottom:8px}
.ds-assign .ds-history-title{font-size:14px;line-height:1.3}
.ds-assign .ds-history-meta{display:flex;align-items:center;justify-content:space-between;gap:7px;margin-top:8px;font-size:12px;color:#536e60}
.ds-assign .ds-history-toggle{padding:6px 10px;font-size:11px;white-space:nowrap}
.ds-assign .ds-history-details{margin-top:10px;border-top:1px solid var(--line)}
.ds-assign .ds-collection-actions{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:14px;align-items:start}
.ds-assign .ds-collection-actions button,.ds-assign .ds-collection-actions a{width:100%;margin:0}
.ds-assign .ds-history-heading{font-size:14px;margin:16px 4px 9px;color:#3f5b4d}
.ds-assign .ds-more-history{width:100%;margin:8px 0 14px}
</style>''','history styling')
s=swap(s,'{{ batches|length }} today','{{ collection_count }} today','collection count')
s=swap(s,'<section data-batch-id="{{ batch.pk }}">','''{% if batch.closed_at and forloop.first or batch.closed_at and forloop.counter == 2 and active_collection %}<h2 class="ds-history-heading">Recent collections</h2>{% endif %}<section data-batch-id="{{ batch.pk }}" {% if batch.closed_at %}class="ds-history-row"{% if batch.pk in older_collection_ids %} data-older-collection hidden{% endif %}{% endif %}>''','history cards')
s=swap(s,'<h2>{{ batch.get_period_display }} assignment</h2>','<h2 {% if batch.closed_at %}class="ds-history-title"{% endif %}>{{ batch.get_period_display }} assignment</h2>','history title')
s=swap(s,'{{ batch.opened_at|date:\'H:i\' }}–{{ batch.closes_at|date:\'H:i\' }}</p>','''{{ batch.opened_at|date:'H:i' }}–{% if batch.closed_at %}{{ batch.closed_at|date:'H:i' }}{% else %}{{ batch.closes_at|date:'H:i' }}{% endif %}</p>{% if batch.closed_at %}<div class="ds-history-meta"><span><b>{{ items|length }}</b> parcels · {{ entry.2 }} checked</span><button type="button" class="ds-light ds-history-toggle" aria-expanded="false" aria-controls="ds-history-{{ batch.pk }}">See more</button></div><div class="ds-history-details" id="ds-history-{{ batch.pk }}" hidden>{% endif %}''','collapse details')
s=swap(s,'{% empty %}<p class="sub">No active parcels.</p>{% endfor %}</section>','''{% empty %}<p class="sub">No active parcels.</p>{% endfor %}{% if batch.closed_at %}</div>{% elif not batch.assisted_reason and not batch.verified_at %}<div class="ds-collection-actions"><a class="ds-link ds-light" href="{% url 'shipdispatch:home' %}?mode=collect&amp;batch={{ batch.pk }}#ds-scan">Edit / Add parcels</a><form class="ds-save-form" action="{% url 'shipdispatch:action' %}" method="post">{% csrf_token %}<input type="hidden" name="action" value="save_collection"><input type="hidden" name="batch_id" value="{{ batch.pk }}"><button type="submit">Save collection</button><p class="ds-error ds-save-error" role="status"></p></form></div><p class="sub" style="margin-top:7px">Saving closes this batch and sends it for office verification.</p>{% endif %}</section>''','edit and save buttons')
s=swap(s,'{% endfor %}</div>\n<p class="sub" style="text-align:center">Morning','''{% endfor %}{% if collection_mode != 'collect' and has_more_collections %}<button type="button" class="ds-light ds-more-history" id="ds-more-history" aria-expanded="false">See more collections (up to 4)</button>{% endif %}</div>
<p class="sub" style="text-align:center">Morning''','see older collections')
js='''document.querySelectorAll('.ds-history-toggle').forEach(button=>button.addEventListener('click',()=>{const detail=$(button.getAttribute('aria-controls'));const open=button.getAttribute('aria-expanded')==='true';button.setAttribute('aria-expanded',String(!open));detail.hidden=open;button.textContent=open?'See more':'See less'}));
const more=$('ds-more-history');if(more)more.addEventListener('click',()=>{const open=more.getAttribute('aria-expanded')==='true';document.querySelectorAll('[data-older-collection]').forEach(el=>el.hidden=open);more.setAttribute('aria-expanded',String(!open));more.textContent=open?'See more collections (up to 4)':'Show fewer collections'});
document.querySelectorAll('.ds-save-form').forEach(f=>f.addEventListener('submit',async e=>{e.preventDefault();const button=f.querySelector('button[type=submit]'),error=f.querySelector('.ds-save-error');if(button.disabled)return;if(!window.confirm('Save and close this collection? You cannot add or remove parcels after saving.'))return;button.disabled=true;error.textContent='';try{await send(f,new FormData(f));location.assign("{% url 'shipdispatch:home' %}?mode=deliver")}catch(err){error.textContent=err.message;button.disabled=false}}));
'''
s=swap(s,'function tick(){',js+'function tick(){','history and save JS')
s=swap(s,"section.querySelectorAll('.ds-remove').forEach(b=>b.disabled=true);","section.querySelectorAll('.ds-remove,.ds-save-form button').forEach(b=>b.disabled=true);",'expired save button')
s=swap(s,"if(batchField&&section.dataset.batchId===batchField.value){","if(batchField&&section.dataset.batchId===batchField.value&&!submit.disabled){",'expired scan message guard')
for rel in ('templates/shipdispatch/home.html','shipdispatch/templates/shipdispatch/home.html'): changes[rel]=s
for rel,content in changes.items():
    if rel.endswith('.py'): compile(content,rel,'exec')
backup=root/('shipper_save_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
for rel,content in changes.items():
    p=root/rel
    if p.exists() and p.read_text(encoding='utf-8-sig')==content: continue
    if p.exists():
        dest=backup/rel; dest.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(p,dest)
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content,encoding='utf-8');print('UPDATED:',rel)
print('Done. Backups:',backup,'\nNo migration required. Restart server and refresh.')
