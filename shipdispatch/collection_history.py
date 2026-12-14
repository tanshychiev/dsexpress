from datetime import timedelta
from django.db.models import Prefetch
from django.utils import timezone
from .models import AssignmentItem, DeliveryUpdate
from deliverpp.models import PPDeliveryItem, PPDeliveryBatch

def history_start():
    return timezone.localdate()-timedelta(days=29)

def collection_rows(batches):
    ids=[b.pk for b in batches]
    items=AssignmentItem.objects.filter(assignment_id__in=ids, removed_at__isnull=True).select_related('order','order__seller').order_by('pk')
    groups={b.pk:[] for b in batches}
    for item in items: groups[item.assignment_id].append(item)
    drafts=set(DeliveryUpdate.objects.filter(item__assignment_id__in=ids,kind=DeliveryUpdate.DELIVERED,item__removed_at__isnull=True).values_list('item_id',flat=True))
    pp_ids=[b.pp_batch_id for b in batches if b.pp_batch_id]
    final_pairs=set(PPDeliveryItem.objects.filter(batch_id__in=pp_ids,batch__status=PPDeliveryBatch.STATUS_DONE,ticked=True,cod_cleared_at__isnull=False,source_type=PPDeliveryItem.SOURCE_NORMAL).values_list('batch_id','order_id'))
    rows=[]
    for b in batches:
        group=groups[b.pk]
        final=sum((b.pp_batch_id,i.order_id) in final_pairs for i in group)
        done=sum(i.pk in drafts or (b.pp_batch_id,i.order_id) in final_pairs for i in group)
        rows.append((b,group,b.control_scans.filter(voided_at__isnull=True).count(),{'total':len(group),'done':done,'pending':len(group)-done,'final':final}))
    return rows
