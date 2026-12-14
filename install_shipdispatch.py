from pathlib import Path
import shutil,sys
root=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
if not (root/'manage.py').exists(): raise SystemExit('Run with the DS Express project root (the directory containing manage.py).')
source=Path(__file__).resolve().parent/'shipdispatch'
patches={
'config/settings.py': [('    "deliverpp",','    "deliverpp",\n    "shipdispatch",'),],
'config/urls.py': [('path("deliver-pp/", include("deliverpp.urls")),','path("deliver-pp/", include("deliverpp.urls")),\npath("shipper-app/", include("shipdispatch.urls")),')],
'config/middleware.py': [('        "/accounts/login/",','        "/accounts/login/",\n        "/shipper-app/",')],
'deliverpp/views.py': [('def _order_is_in_any_pp(o: Order, exclude_batch_id: Optional[int] = None) -> bool:\n','def _order_is_in_any_pp(o: Order, exclude_batch_id: Optional[int] = None) -> bool:\n    from shipdispatch.models import Reservation\n    if Reservation.objects.filter(order=o).exists():\n        return True\n')],
}
# Only new shipper batches use the stricter completion rules.
patches['deliverpp/clearpp_views.py'] = [
    ('def _stage1_done(batch: PPDeliveryBatch) -> bool:\n', 'def _stage1_done(batch: PPDeliveryBatch) -> bool:\n    from shipdispatch.delivery import is_dispatch\n    if is_dispatch(batch):\n        return batch.items.exists() and not batch.items.filter(delivery_cleared_at__isnull=True).exists()\n'),
    ('            allow_finalize = (abs(diff_khr) <= tol) or (note != "")','            from shipdispatch.delivery import is_dispatch, draft_mismatch\n            if is_dispatch(batch):\n                if batch.status != PPDeliveryBatch.STATUS_PENDING or not request.user.is_staff:\n                    messages.error(request, "Only staff may finalize a pending shipper batch.")\n                    return redirect("clearpp_detail", batch_id=batch.id)\n                mismatch = draft_mismatch(batch)\n                if mismatch:\n                    messages.error(request, mismatch)\n                    return redirect("clearpp_detail", batch_id=batch.id)\n                if abs(diff_khr) > tol:\n                    messages.error(request, "COD must balance within the configured tolerance. A note cannot override this shipper batch.")\n                    return redirect("clearpp_detail", batch_id=batch.id)\n            allow_finalize = (abs(diff_khr) <= tol) or (note != "")'),
    ('                        note=f"Clear COD finalized: delivered from batch {batch.code}",\n                        action=OrderActivity.ACTION_DELIVERED,\n                        new_shipper="__KEEP__",\n                        set_done_today=False,','                        note=f"Clear COD finalized: delivered from batch {batch.code}",\n                        action=OrderActivity.ACTION_DELIVERED,\n                        new_shipper="__KEEP__",\n                        set_done_today=is_dispatch(batch),'),
    ('        ticked_items.update(delivery_cleared_at=now)\n','        from shipdispatch.delivery import is_dispatch, draft_mismatch\n        if is_dispatch(batch):\n            batch = PPDeliveryBatch.objects.select_for_update().get(pk=batch.pk)\n            if not request.user.is_staff or batch.status != PPDeliveryBatch.STATUS_PENDING:\n                return JsonResponse({"ok": False, "error": "Only staff may clear a pending shipper batch."}, status=403)\n            mismatch = draft_mismatch(batch)\n            if mismatch:\n                return JsonResponse({"ok": False, "error": mismatch}, status=400)\n            # Record the staff check, but do not publish delivered until COD is cleared.\n            batch.items.update(delivery_cleared_at=now)\n            return JsonResponse({"ok": True})\n        ticked_items.update(delivery_cleared_at=now)\n'),
    ('                for order in ticked_normal_orders:\n                    _save_order_and_logs(\n                        order,\n                        user=request.user,\n                        new_status=Order.STATUS_DELIVERED,\n                        note=f"Clear COD finalized: delivered from batch {batch.code}",','                for order in ticked_normal_orders:\n                    if is_dispatch(batch):\n                        order.clear_delivery = True\n                    _save_order_and_logs(\n                        order,\n                        user=request.user,\n                        new_status=Order.STATUS_DELIVERED,\n                        note=f"Clear COD finalized: delivered from batch {batch.code}",'),
]
# Show the shipper draft on the existing COD-clearing screen.
patches['deliverpp/clearpp_views.py'] += [
    ('    for it in items_qs:\n        o = it.order','    from shipdispatch.delivery import is_dispatch\n    from shipdispatch.models import DeliveryUpdate\n    shipper_dispatch = is_dispatch(batch)\n    draft_ids = set(DeliveryUpdate.objects.filter(item__assignment__pp_batch=batch, kind=DeliveryUpdate.DELIVERED).values_list("item__order_id", flat=True)) if shipper_dispatch else set()\n    for it in items_qs:\n        it.shipper_draft = it.order_id in draft_ids\n        o = it.order'),
    ('    return render(request, "deliverpp/clearpp_detail.html", {\n        "batch": batch,','    return render(request, "deliverpp/clearpp_detail.html", {\n        "shipper_dispatch": shipper_dispatch,\n        "batch": batch,'),
]
patches['templates/deliverpp/clearpp_detail.html'] = [
    ('                  {% firstof o.full_tracking o.tracking_no o.id %}\n                </a>', '                  {% firstof o.full_tracking o.tracking_no o.id %}\n                </a>\n                {% if shipper_dispatch %}<div style="font-size:12px;margin-top:4px;color:{% if it.shipper_draft %}#15803d{% else %}#9a5b00{% endif %}">{% if it.shipper_draft %}Photo draft submitted{% else %}No shipper draft{% endif %}</div>{% endif %}'),
]
changes={}
for filename,pairs in patches.items():
    path=root/filename; text=path.read_text(encoding='utf-8'); original=text
    for old,new in pairs:
        if new in text: continue
        if text.count(old)!=1: raise SystemExit(f'Cannot safely patch {filename}. No changes applied.')
        text=text.replace(old,new,1)
    if text!=original: changes[path]=text
# Add configuration using environment variables, never credentials in the zip.
p=root/'config/settings.py'; s=changes.get(p,p.read_text(encoding='utf-8'))
if 'SHIPDISPATCH_COLLECTION_MINUTES =' not in s:
    s+='\n# DS shipper web app\nimport os as _shipdispatch_os\nSHIPDISPATCH_COLLECTION_MINUTES = 20\nSHIPDISPATCH_PHOTO_HOURS = 48\nSHIPDISPATCH_BOT_TOKEN = _shipdispatch_os.environ.get("SHIPDISPATCH_BOT_TOKEN", "")\nSHIPDISPATCH_CHAT_ID = _shipdispatch_os.environ.get("SHIPDISPATCH_CHAT_ID", "")\n'; changes[p]=s
if 'SHIPDISPATCH_EVENING_START_HOUR =' not in s:
    s+='\nSHIPDISPATCH_EVENING_START_HOUR = 17  # Local time, 24-hour integer (13–23)\n'; changes[p]=s
if 'SHIPDISPATCH_PROOF_CHAT_ID =' not in s:
    s+='\nSHIPDISPATCH_PROOF_CHAT_ID = _shipdispatch_os.environ.get("SHIPDISPATCH_PROOF_CHAT_ID", "")\n'; changes[p]=s
p=root/'templates/base.html'; s=p.read_text(encoding='utf-8'); anchor='          <a class="menu-item {% if request.resolver_match and request.resolver_match.url_name == \'clearpp_list\''
if '/shipper-app/control/' not in s:
    idx=s.find(anchor)
    if idx<0: raise SystemExit('Cannot find Delivery PP menu. No changes applied.')
    s=s[:idx]+'''          {% if request.user.is_superuser or perms.shipdispatch.change_assignment %}
          <a class="menu-item" href="/shipper-app/control/">
            <span class="menu-icon-wrap">&#9745;</span><span class="menu-label">Shipper Assignment</span>
          </a>
          {% endif %}
\n'''+s[idx:]; changes[p]=s
for path,text in changes.items():
    backup=path.with_name(path.name+'.pre-shipdispatch');
    if not backup.exists(): shutil.copy2(path,backup)
    path.write_text(text,encoding='utf-8')
if source.resolve()!=(root/'shipdispatch').resolve(): shutil.copytree(source,root/'shipdispatch',dirs_exist_ok=True)
print('Patched DS Express. Run python manage.py migrate and follow README. Backups created.')
