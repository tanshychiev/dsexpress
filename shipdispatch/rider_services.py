"""Shipper-only draft records. Official PP/COD clearing remains in deliverpp."""
from decimal import Decimal, InvalidOperation
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.db.models import Q, Prefetch
from django.utils import timezone
from deliverpp.models import PPDeliveryBatch, PPDeliveryItem, ClearPPCOD, SystemSetting
from orders.models import Order
from .models import Assignment, AssignmentItem, DeliveryUpdate, ReturnRecord, ParcelPhoto
from .services import DispatchError, unlocked, normalize_image, scan_owner_error, scan_owner
from .delivery import submit_update
from .reporting import existing_return_reason, save_item_reason, VOICE_REASON

CASH_FIELDS = ('cash_usd', 'cash_khr', 'aba_usd', 'aba_khr')

def active_deliveries():
    return DeliveryUpdate.objects.filter(kind=DeliveryUpdate.DELIVERED, voided_at__isnull=True, item__removed_at__isnull=True)

def active_returns():
    return ReturnRecord.objects.filter(voided_at__isnull=True, item__removed_at__isnull=True)

def expected_cod(order):
    # Clear PP uses the live order COD; snapshot the amount for evidence.
    return Decimal(str(order.cod or 0)).quantize(Decimal('0.01'))

def current_rate():
    rate = SystemSetting.get_solo().usd_to_khr_rate
    if not rate:
        raise DispatchError('Exchange rate is not configured. Contact staff.')
    return rate

def parse_payment(order, values):
    expected = expected_cod(order)
    if expected > 0 and not any(str(values.get(k) or '').strip() for k in CASH_FIELDS):
        raise DispatchError('Enter the actual payment collected.')
    result = {}
    for key in CASH_FIELDS:
        try:
            raw = str(values.get(key) or '0').strip()
            # Reject exponent/non-numeric inputs, negatives, and oversized values.
            if len(raw)>16 or any(c not in '0123456789.' for c in raw):
                raise ValueError
            amount = Decimal(raw)
            precision = Decimal('1') if key.endswith('khr') else Decimal('0.01')
            limit = Decimal('999999999999') if key.endswith('khr') else Decimal('9999999999.99')
            if not amount.is_finite() or amount<0 or amount>limit or amount!=amount.quantize(precision):
                raise ValueError
        except (InvalidOperation, ValueError):
            raise DispatchError('Enter valid non-negative USD and KHR amounts.')
        if expected == 0 and amount:
            raise DispatchError('This is a non-COD parcel. No payment is required.')
        result[key] = int(amount) if key.endswith('khr') else amount
    result.update(payment_rate=current_rate(), expected_cod=expected)
    return result

def _is_staff(user):
    from .views import control_allowed
    return control_allowed(user)

def _check_actor(shipper, user, staff, reason=''):
    if staff:
        if not _is_staff(user):
            raise DispatchError('Verification permission required.')
    else:
        from .views import shipper_of
        owner = shipper_of(user)
        if not owner or owner.pk != shipper.pk:
            raise DispatchError('Shipper access required.')

def find_item(shipper, code, assignment_id=None):
    qs=AssignmentItem.objects.filter(assignment__shipper=shipper, assignment__verified_at__isnull=False,
        assignment__pp_batch__status=PPDeliveryBatch.STATUS_PENDING, removed_at__isnull=True, order__tracking_no=code)
    if assignment_id is not None:
        qs=qs.filter(assignment_id=assignment_id)
    item=qs.select_related('assignment','order').order_by('-pk').first()
    if not item:
        order=Order.objects.filter(tracking_no=code).first()
        if order:
            conflict=scan_owner_error(order,shipper,include_own=False)
            if conflict: raise conflict
            owner=scan_owner(order)
            if owner and owner.pk==shipper.pk:
                raise DispatchError('This parcel is assigned to you, but not in the selected verified delivery list.',code='NOT_VERIFIED_OR_SELECTED')
        raise DispatchError('Parcel is not in your active verified delivery list.')
    return item

def _check_pending(pp_batch, order, shipper):
    pp = PPDeliveryItem.objects.filter(batch=pp_batch, order=order, source_type=PPDeliveryItem.SOURCE_NORMAL).first()
    if (not pp or pp_batch.status!=PPDeliveryBatch.STATUS_PENDING or pp.delivery_cleared_at
            or PPDeliveryItem.objects.filter(batch=pp_batch,delivery_cleared_at__isnull=False).exists()
            or ClearPPCOD.objects.filter(batch=pp_batch,finalized_at__isnull=False).exists()
            or order.is_deleted or order.is_locked or order.status!=Order.STATUS_OUT_FOR_DELIVERY
            or order.delivery_shipper_id!=shipper.pk):
        raise DispatchError('Parcel is no longer available for delivery updates.')
    return pp

def item_status(item):
    d=active_deliveries().filter(item=item).defer('jpeg').first()
    r=active_returns().filter(item=item).select_related('photo').defer('photo__jpeg').first()
    return d,r

def lookup_outcome(shipper,user,code,assignment_id=None,staff=False):
    _check_actor(shipper,user,staff)
    item=find_item(shipper,code,assignment_id)
    _check_pending(item.assignment.pp_batch,item.order,shipper)
    if item.assignment.work_finished_at and not staff:
        raise DispatchError('This delivery run is finished. Contact staff for corrections.')
    d,r=item_status(item)
    if (d or r) and not staff:
        raise DispatchError('You already scanned this parcel.',code='ALREADY_SCANNED')
    return item,d,r

@transaction.atomic
def record_outcome(shipper,user,code,kind,note,upload,values,assignment_id=None,staff=False,staff_reason=''):
    _check_actor(shipper,user,staff)
    unlocked()
    if kind not in ('done','inbound'):
        raise DispatchError('Invalid update type.')
    note=str(note or '').strip()
    staff_reason=str(staff_reason or '').strip()
    if len(note)>500:
        raise DispatchError('Maximum 500 characters.')
    if staff and (not staff_reason or len(staff_reason)>250):
        raise DispatchError('Enter a staff correction or assistance reason (max 250 characters).')
    item=find_item(shipper,code,assignment_id)
    pp_batch=PPDeliveryBatch.objects.select_for_update().get(pk=item.assignment.pp_batch_id)
    order=Order.objects.select_for_update().get(pk=item.order_id)
    assignment=Assignment.objects.select_for_update().get(pk=item.assignment_id)
    _check_pending(pp_batch,order,shipper)
    if assignment.work_finished_at and not staff:
        raise DispatchError('This delivery run is finished. Contact staff for corrections.')
    d=active_deliveries().select_for_update().filter(item=item).first()
    r=active_returns().select_for_update().filter(item=item).select_related('photo').first()
    if (d or r) and not staff:
        raise DispatchError('You already scanned this parcel.',code='ALREADY_SCANNED')
    # A staff correction may retain the original evidence of the SAME disposition.
    # Changing the disposition requires fresh proof; old evidence remains immutable.
    if not upload and staff:
        if kind=='done' and d and d.jpeg:
            upload=SimpleUploadedFile('existing-proof.jpg',bytes(d.jpeg),content_type='image/jpeg')
        elif kind=='inbound' and r:
            upload=SimpleUploadedFile('existing-return.jpg',bytes(r.photo.jpeg),content_type='image/jpeg')
    if not upload:
        raise DispatchError('Take a delivery proof photo.' if kind=='done' else 'Take a new return photo.')
    payment=parse_payment(order,values) if kind=='done' else {}
    now=timezone.now()
    # Void original records, never delete or edit their original evidence/amounts.
    for old in (d,r):
        if old:
            old.voided_at=now; old.voided_by=user; old.void_reason=staff_reason
            old.save(update_fields=['voided_at','voided_by','void_reason'])
    if assignment.return_verified_at and (kind=='inbound' or r):
        assignment.return_verified_at=None;assignment.return_verified_by=None
        assignment.return_verified_count=None;assignment.return_verified_total=None
        assignment.save(update_fields=['return_verified_at','return_verified_by','return_verified_count','return_verified_total'])
    if assignment.work_finished_at:
        assignment.work_finished_at=None; assignment.work_finished_by=None
        assignment.save(update_fields=['work_finished_at','work_finished_by'])
    if kind=='done':
        update=submit_update(shipper,user,code,DeliveryUpdate.DELIVERED,note,upload,assignment_id=assignment.pk)
        for key,value in payment.items(): setattr(update,key,value)
        update.staff_reason=staff_reason if staff else ''
        update.save(update_fields=[*payment.keys(),'staff_reason'])
        return update
    # The rider need not repeat a reason already recorded for this parcel.
    existing=existing_return_reason(item,r)
    reason=note or existing
    if reason==VOICE_REASON: reason=''
    photo=ParcelPhoto.objects.create(order=order,captured_by=user,captured_at=now,jpeg=normalize_image(upload))
    record=ReturnRecord.objects.create(item=item,photo=photo,note=reason[:500],created_by=user,created_at=now,staff_reason=staff_reason if staff else '')
    if note and note!=existing:
        save_item_reason(item,user,note,staff=staff)
    return record

def payment_total(fields,rate):
    if not rate: return Decimal('0')
    return (Decimal(fields['cash_usd'] or 0)+Decimal(fields['aba_usd'] or 0)
        +(Decimal(fields['cash_khr'] or 0)+Decimal(fields['aba_khr'] or 0))/Decimal(rate))

def batch_summary(assignment):
    from .collection_history import route_order
    items=list(route_order(assignment.items.filter(removed_at__isnull=True).select_related('order','order__seller')))
    ds={d.item_id:d for d in active_deliveries().filter(item__assignment=assignment).defer('jpeg')}
    rs={r.item_id:r for r in active_returns().filter(item__assignment=assignment).select_related('photo').defer('photo__jpeg')}
    # Existing already-settled historic rows remain read-only and visible.
    settled=set(PPDeliveryItem.objects.filter(batch_id=assignment.pp_batch_id,ticked=True,cod_cleared_at__isnull=False).values_list('order_id',flat=True)) if assignment.pp_batch_id else set()
    past_deliveries={}
    past_returns={}
    for d in DeliveryUpdate.objects.filter(item__assignment=assignment,kind=DeliveryUpdate.DELIVERED,voided_at__isnull=False).defer('jpeg').order_by('-created_at'):
        past_deliveries.setdefault(d.item_id,[]).append(d)
    for r in ReturnRecord.objects.filter(item__assignment=assignment,voided_at__isnull=False).select_related('photo').defer('photo__jpeg').order_by('-created_at'):
        past_returns.setdefault(r.item_id,[]).append(r)
    rows=[]
    totals={'cash_usd':Decimal(0),'cash_khr':0,'aba_usd':Decimal(0),'aba_khr':0}
    rates=set()
    due=Decimal(0); missing=0
    for item in items:
        d=ds.get(item.pk); r=rs.get(item.pk)
        status='done' if d or item.order_id in settled else ('inbound' if r else ('closed' if assignment.pp_batch_id and assignment.pp_batch.status!=PPDeliveryBatch.STATUS_PENDING else 'pending'))
        reason=existing_return_reason(item,r) if r else ''
        rows.append({'item':item,'draft':d,'returned':r,'status':status,'return_reason':reason,
                     'past_deliveries':past_deliveries.get(item.pk,[]),'past_returns':past_returns.get(item.pk,[])})
        if status=='done':
            due+=(d.expected_cod if d and d.expected_cod is not None and assignment.pp_batch_id and assignment.pp_batch.status!=PPDeliveryBatch.STATUS_PENDING else expected_cod(item.order))
            if d and d.payment_rate is not None:
                rates.add(d.payment_rate)
                for field in CASH_FIELDS: totals[field]+=getattr(d,field) or 0
            elif expected_cod(item.order)>0:
                missing+=1
    rate=current_rate()
    received=payment_total(totals,rate)
    return_count=sum(x['status']=='inbound' for x in rows)
    missing_reasons=[x for x in rows if x['status']=='inbound' and not x['return_reason']]
    return {'rows':rows,'total':len(rows),'done':sum(x['status']=='done' for x in rows),
        'not_returned':len(rows)-return_count,'missing_return_reasons':missing_reasons,
        'return_verified':bool(assignment.return_verified_at and assignment.return_verified_total==len(rows)
                              and assignment.return_verified_count==return_count and not missing_reasons),
        'returned':sum(x['status']=='inbound' for x in rows),'closed':sum(x['status']=='closed' for x in rows),'pending':sum(x['status']=='pending' for x in rows),
        'expected':due,'received':received.quantize(Decimal('0.01')),'difference':(received-due).quantize(Decimal('0.01')),
        'missing_payment':missing,'rate':rate,'rate_changed':bool(rates and rates!={rate}),**totals}

def _lock_active_run(assignment_id,shipper,user,staff=False,staff_reason=''):
    _check_actor(shipper,user,staff)
    unlocked()
    if staff and (not staff_reason.strip() or len(staff_reason.strip())>250):
        raise DispatchError('Enter a staff correction or assistance reason (max 250 characters).')
    a=Assignment.objects.filter(pk=assignment_id,shipper=shipper,verified_at__isnull=False,pp_batch__isnull=False).first()
    if not a:
        raise DispatchError('Invalid collection.')
    batch=PPDeliveryBatch.objects.select_for_update().get(pk=a.pp_batch_id)
    a=Assignment.objects.select_for_update().get(pk=a.pk)
    if (batch.status!=PPDeliveryBatch.STATUS_PENDING or
        PPDeliveryItem.objects.filter(batch=batch,delivery_cleared_at__isnull=False).exists() or
        ClearPPCOD.objects.filter(batch=batch,finalized_at__isnull=False).exists() or
        (a.work_finished_at and not staff)):
        raise DispatchError('Parcel is no longer available for delivery updates.')
    return a,batch

@transaction.atomic
def record_return_reason(assignment_id,shipper,user,code,note,staff=False,staff_reason=''):
    a,batch=_lock_active_run(assignment_id,shipper,user,staff,staff_reason)
    item=find_item(shipper,code,a.pk)
    order=Order.objects.select_for_update().get(pk=item.order_id)
    _check_pending(batch,order,shipper)
    returned=active_returns().select_for_update().filter(item=item).first()
    if not returned:
        raise DispatchError('Scan the returned parcel first.')
    if not note or note==VOICE_REASON or len(note)>500:
        raise DispatchError('Enter a reason or remark.')
    previous=existing_return_reason(item,returned)
    if previous and not staff:
        raise DispatchError('Reason already recorded. Open the report to update it.')
    returned.note=note;returned.save(update_fields=['note'])
    save_item_reason(item,user,note,staff=staff)
    return returned

@transaction.atomic
def verify_returns(assignment_id,shipper,user,total,returned,staff=False,staff_reason=''):
    a,_=_lock_active_run(assignment_id,shipper,user,staff,staff_reason)
    summary=batch_summary(a)
    if summary['total']!=total or summary['returned']!=returned:
        raise DispatchError('Return count changed. Refresh and verify again.')
    if summary['missing_return_reasons']:
        raise DispatchError('Add reasons for returned parcels before verifying.')
    if summary['return_verified']:
        return a
    a.return_verified_at=timezone.now();a.return_verified_by=user
    a.return_verified_total=total;a.return_verified_count=returned
    a.save(update_fields=['return_verified_at','return_verified_by','return_verified_total','return_verified_count'])
    from orders.audit import add_audit_log
    from orders.models import AuditLog
    add_audit_log(module=AuditLog.MODULE_CLEAR_PP,obj=a,action=AuditLog.ACTION_UPDATE,user=user,
        field_name='shipper_return_verification',new_value=f'{returned}/{total}',note=staff_reason if staff else 'Physical returns verified; delivery confirmation and COD unchanged.')
    return a

@transaction.atomic
def finish_run(assignment_id,shipper,user,staff=False,staff_reason=''):
    _check_actor(shipper,user,staff)
    unlocked()
    staff_reason=str(staff_reason or '').strip()
    if staff and (not staff_reason or len(staff_reason)>250):
        raise DispatchError('Enter a staff correction or assistance reason (max 250 characters).')
    a=Assignment.objects.filter(pk=assignment_id,shipper=shipper,verified_at__isnull=False).first()
    if not a or not a.pp_batch_id:
        raise DispatchError('Invalid collection.')
    PPDeliveryBatch.objects.select_for_update().get(pk=a.pp_batch_id)
    a=Assignment.objects.select_for_update().get(pk=a.pk)
    if a.pp_batch.status!=PPDeliveryBatch.STATUS_PENDING:
        raise DispatchError('Parcel is no longer available for delivery updates.')
    if a.work_finished_at:
        return a
    summary=batch_summary(a)
    if summary['missing_return_reasons']:
        raise DispatchError('Add reasons for returned parcels before verifying.')
    if summary['pending'] or summary['missing_payment']:
        raise DispatchError('Record all parcels and COD payments before finishing the delivery run.')
    a.work_finished_at=timezone.now(); a.work_finished_by=user
    a.save(update_fields=['work_finished_at','work_finished_by'])
    from orders.audit import add_audit_log
    from orders.models import AuditLog
    add_audit_log(module=AuditLog.MODULE_CLEAR_PP,obj=a,action=AuditLog.ACTION_UPDATE,user=user,field_name='shipper_work_finished',new_value=str(a.work_finished_at),note=staff_reason if staff else 'Shipper finished delivery run (draft only).')
    return a
