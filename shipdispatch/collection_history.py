from datetime import timedelta
from decimal import Decimal
from django.db.models import F
from django.utils import timezone
from .models import AssignmentItem, DeliveryUpdate, ReturnRecord
from .rider_services import CASH_FIELDS, payment_total, expected_cod
from deliverpp.models import PPDeliveryItem, PPDeliveryBatch, ClearPPCOD, SystemSetting
from orders.models import Order


def history_start():
    return timezone.localdate()-timedelta(days=29)


def route_order(qs):
    # Unarranged/new parcels follow the saved positions in original collection order.
    return qs.order_by(F('route_position').asc(nulls_last=True), 'pk')


def collection_rows(batches):
    ids=[b.pk for b in batches]
    items=route_order(AssignmentItem.objects.filter(assignment_id__in=ids, removed_at__isnull=True).select_related('order','order__seller'))
    groups={b.pk:[] for b in batches}
    for item in items: groups[item.assignment_id].append(item)
    drafts={d.item_id:d for d in DeliveryUpdate.objects.filter(item__assignment_id__in=ids,kind=DeliveryUpdate.DELIVERED,voided_at__isnull=True,item__removed_at__isnull=True).defer('jpeg')}
    remarks={}
    for d in DeliveryUpdate.objects.filter(item__assignment_id__in=ids,kind=DeliveryUpdate.REMARK,voided_at__isnull=True,review_status='PENDING').defer('jpeg').order_by('-created_at','-pk'):
        remarks.setdefault(d.item_id,d)
    returned=set(ReturnRecord.objects.filter(item__assignment_id__in=ids,voided_at__isnull=True,item__removed_at__isnull=True).values_list('item_id',flat=True))
    pp_ids=[b.pp_batch_id for b in batches if b.pp_batch_id]
    pp_rows=list(PPDeliveryItem.objects.filter(batch_id__in=pp_ids).values('batch_id','order_id','source_type','ticked','cod_cleared_at','delivery_cleared_at'))
    final_pairs={(p['batch_id'],p['order_id']) for p in pp_rows if p['ticked'] and p['cod_cleared_at'] and p['source_type']==PPDeliveryItem.SOURCE_NORMAL}
    normal_pairs={(p['batch_id'],p['order_id']) for p in pp_rows if p['source_type']==PPDeliveryItem.SOURCE_NORMAL}
    locked_batches={p['batch_id'] for p in pp_rows if p['delivery_cleared_at']}
    locked_batches.update(ClearPPCOD.objects.filter(batch_id__in=pp_ids,finalized_at__isnull=False).values_list('batch_id',flat=True))
    rate=SystemSetting.get_solo().usd_to_khr_rate if batches else None
    rows=[]
    for b in batches:
        group=groups[b.pk]
        pp_done=bool(b.pp_batch_id and b.pp_batch.status==PPDeliveryBatch.STATUS_DONE)
        editable=bool(b.verified_at and b.pp_batch_id and b.pp_batch.status==PPDeliveryBatch.STATUS_PENDING and b.pp_batch_id not in locked_batches and not b.work_finished_at)
        totals={k:Decimal(0) if k.endswith('usd') else 0 for k in CASH_FIELDS}
        assigned=due=Decimal(0); done=ret=final=missing=0
        for i in group:
            d=drafts.get(i.pk); pair=(b.pp_batch_id,i.order_id)
            settled=pp_done and pair in final_pairs
            assigned+=expected_cod(i.order)
            i.collection_remark=remarks.get(i.pk)
            i.can_mark_done=False
            i.payment_recorded=False
            if settled or d:
                i.collection_status='final' if settled else 'draft'
                done+=1; final+=int(settled)
                due+=d.expected_cod if d and d.expected_cod is not None and pp_done else expected_cod(i.order)
                if d and d.payment_rate is not None:
                    i.payment_recorded=True
                    for k in CASH_FIELDS: totals[k]+=getattr(d,k) or 0
                    i.received=payment_total({k:getattr(d,k) for k in CASH_FIELDS},rate).quantize(Decimal('0.01')) if rate else None
                elif expected_cod(i.order)>0: missing+=1
            elif i.pk in returned:
                i.collection_status='inbound'; ret+=1
            else:
                i.collection_status='closed' if b.pp_batch_id and b.pp_batch.status!=PPDeliveryBatch.STATUS_PENDING else 'pending' if b.verified_at else 'checking' if b.closed_at else 'collecting'
                i.can_mark_done=bool(editable and pair in normal_pairs and not i.order.is_deleted and not i.order.is_locked and i.order.status==Order.STATUS_OUT_FOR_DELIVERY and i.order.delivery_shipper_id==b.shipper_id)
        received=payment_total(totals,rate).quantize(Decimal('0.01')) if rate else None
        progress={'total':len(group),'done':done,'pending':len(group)-done-ret,'returned':ret,'final':final,
                  'assigned':assigned,'expected':due,'received':received,'difference':(received-due).quantize(Decimal('0.01')) if received is not None else None,'missing_payment':missing,'rate':rate,**totals}
        rows.append((b,group,b.control_scans.filter(voided_at__isnull=True).count(),progress))
    return rows


def receipt_totals(rows):
    totals={k:sum((r[3][k] for r in rows),Decimal(0) if k.endswith('usd') else 0) for k in CASH_FIELDS}
    rate=next((r[3]['rate'] for r in rows),None)
    return {**totals,'received':payment_total(totals,rate).quantize(Decimal('0.01')) if rate else None,'rate':rate,
            'missing_payment':sum(r[3]['missing_payment'] for r in rows)}
