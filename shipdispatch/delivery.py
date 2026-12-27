from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from django.conf import settings
from orders.models import Order, OrderActivity
from orders.activity import add_order_activity
from orders.audit import add_audit_log
from orders.models import AuditLog
from deliverpp.models import PPDeliveryBatch, PPDeliveryItem, ClearPPCOD
from .models import Assignment, AssignmentItem, DeliveryUpdate
from .services import DispatchError, unlocked, normalize_image

@transaction.atomic
def submit_update(shipper, user, code, kind, note, upload=None, assignment_id=None):
    unlocked()
    if kind not in (DeliveryUpdate.DELIVERED, DeliveryUpdate.REMARK): raise DispatchError('Invalid update type.')
    note=note.strip()
    if len(note)>500: raise DispatchError('Maximum 500 characters.')
    if kind==DeliveryUpdate.REMARK and not note: raise DispatchError('Enter a reason or remark.')
    if kind==DeliveryUpdate.DELIVERED and not upload: raise DispatchError('Take a delivery proof photo.')
    # Lock batch then order; the legacy clearing integration checks the same batch lock.
    items=AssignmentItem.objects.filter(assignment__shipper=shipper,assignment__verified_at__isnull=False,assignment__pp_batch__status=PPDeliveryBatch.STATUS_PENDING,removed_at__isnull=True,order__tracking_no=code)
    if assignment_id is not None: items=items.filter(assignment_id=assignment_id)
    item=items.order_by('-pk').first()
    if not item: raise DispatchError('Parcel is not in your active verified delivery list.')
    batch=PPDeliveryBatch.objects.select_for_update().get(pk=item.assignment.pp_batch_id)
    order=Order.objects.select_for_update().get(pk=item.order_id)
    pp=PPDeliveryItem.objects.filter(batch=batch,order=order).first()
    if batch.status!=PPDeliveryBatch.STATUS_PENDING or not pp or pp.delivery_cleared_at or ClearPPCOD.objects.filter(batch=batch,finalized_at__isnull=False).exists() or PPDeliveryItem.objects.filter(batch=batch,delivery_cleared_at__isnull=False).exists() or order.is_deleted or order.is_locked or order.status!=Order.STATUS_OUT_FOR_DELIVERY or order.delivery_shipper_id!=shipper.pk:
        raise DispatchError('Parcel is no longer available for delivery updates.')
    if kind==DeliveryUpdate.DELIVERED and item.assignment.work_finished_at: raise DispatchError('This delivery run is finished. Contact staff for corrections.')
    if kind==DeliveryUpdate.DELIVERED and item.return_records.filter(voided_at__isnull=True).exists(): raise DispatchError('A return record already exists for this parcel.')
    if kind==DeliveryUpdate.DELIVERED and item.delivery_updates.filter(kind=kind,voided_at__isnull=True).exists(): raise DispatchError('Delivery draft already submitted.')
    if kind==DeliveryUpdate.REMARK and item.delivery_updates.filter(kind=kind,review_status='PENDING').exists(): raise DispatchError('A remark is already awaiting review.')
    jpeg=normalize_image(upload) if upload else None
    return DeliveryUpdate.objects.create(item=item,kind=kind,note=note,created_by=user,jpeg=jpeg,has_photo=bool(jpeg))

@transaction.atomic
def review_remark(pk,user,approve,reason='',approved_note=None):
    unlocked()
    u=DeliveryUpdate.objects.select_for_update().get(pk=pk,kind=DeliveryUpdate.REMARK)
    if u.review_status!='PENDING': raise DispatchError('Already reviewed.')
    order=Order.objects.select_for_update().get(pk=u.item.order_id if u.item_id else u.report_order_id)
    batch=None
    if approve:
        # DS_VOICE_REASON_APPROVAL_GUARD
        if u.support_voice_reason and approved_note is None:
            raise DispatchError('Listen to the voice message and enter a written reason before approving.')
        # Do not publish a delayed remark over a new delivery attempt or completed order.
        # DS_SUPPORT_PREVERIFY_GUARD
        if u.item_id:
            if not u.item.assignment.verified_at or u.item.removed_at:
                raise DispatchError('Verify the collection before publishing a reason. Removed parcels cannot be published.')
            batch=u.item.assignment.pp_batch
            if not batch or batch.status!=PPDeliveryBatch.STATUS_PENDING or order.is_deleted or order.is_locked or order.status!=Order.STATUS_OUT_FOR_DELIVERY or order.delivery_shipper_id!=u.item.assignment.shipper_id or not PPDeliveryItem.objects.filter(batch=batch,order=order).exists():
                raise DispatchError('Order is no longer on this active delivery. Reject the stale remark instead.')
        else:
            # Staff may publish a pre-assignment contact reason only while the
            # original unassigned order is still unchanged and available.
            from .services import check_order
            try:
                check_order(order)
            except DispatchError:
                raise DispatchError('Order assignment changed. Close the old report and use the current delivery report.')
            if (order.updated_at or order.created_at)!=u.report_order_updated_at:
                raise DispatchError('Order assignment changed. Close the old report and use the current delivery report.')
        final_note=u.note if approved_note is None else approved_note.strip()
        if not final_note or len(final_note)>500: raise DispatchError('Invalid approved reason.')
        old=order.reason or ''
        order.reason=final_note; order.updated_at=timezone.now(); order.updated_by=user; order.save(update_fields=['reason','updated_at','updated_by'])
        if batch:
            PPDeliveryItem.objects.filter(batch=batch,order=order).update(reason=final_note[:255])
        add_order_activity(order=order,action=OrderActivity.ACTION_EDIT,user=user,shipper=u.case_shipper,old_status=order.status,new_status=order.status,note=f'Approved shipper remark: {final_note}')
        add_audit_log(module=AuditLog.MODULE_ORDER,obj=order,action=AuditLog.ACTION_UPDATE,user=user,field_name='reason',old_value=old,new_value=final_note,note=f'Approved shipper remark #{u.pk}')
    elif not reason.strip() or len(reason)>250: raise DispatchError('Enter a rejection reason (maximum 250 characters).')
    u.review_status='APPROVED' if approve else 'REJECTED'; u.reviewed_by=user; u.reviewed_at=timezone.now(); u.review_reason=reason.strip()[:250]; u.save(update_fields=['review_status','reviewed_by','reviewed_at','review_reason'])
    return u

def is_dispatch(batch):
    return Assignment.objects.filter(pp_batch=batch).exists()

def draft_mismatch(batch):
    assignment=Assignment.objects.filter(pp_batch=batch).first()
    if not assignment or assignment.assisted_reason: return ''
    expected=set(DeliveryUpdate.objects.filter(item__assignment=assignment,kind=DeliveryUpdate.DELIVERED,voided_at__isnull=True,item__removed_at__isnull=True).values_list('item__order_id',flat=True))
    actual=set(PPDeliveryItem.objects.filter(batch=batch,ticked=True,source_type=PPDeliveryItem.SOURCE_NORMAL).values_list('order_id',flat=True))
    if expected==actual: return ''
    missing=list(Order.objects.filter(pk__in=expected-actual).values_list('tracking_no',flat=True))
    extra=list(Order.objects.filter(pk__in=actual-expected).values_list('tracking_no',flat=True))
    return 'Draft mismatch. Not ticked: '+', '.join(missing)+'; Ticked without draft: '+', '.join(extra)

def purge_photos():
    now=timezone.now()
    return DeliveryUpdate.objects.filter(jpeg__isnull=False,telegram_message_id__isnull=False,created_at__lte=now-timedelta(days=7)).update(jpeg=None,purged_at=now)
