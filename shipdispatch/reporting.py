"""Report-only scanning and reason reuse, independent of assignment/COD writes."""
from django.db import transaction
from django.utils import timezone
from orders.models import Order
from .models import AssignmentItem, DeliveryUpdate, SupportMessage
from .services import DispatchError, check_order, unlocked, normalize_image

VOICE_REASON = '[Voice reason - written reason required]'

def unassigned_order(code, *, lock=False):
    if not code or len(code)>50:
        raise DispatchError('Tracking number not found or unavailable for reporting.')
    qs=Order.objects.select_for_update() if lock else Order.objects
    order=qs.filter(tracking_no__iexact=code).select_related('seller').first()
    if not order:
        raise DispatchError('Tracking number not found or unavailable for reporting.')
    try:
        check_order(order)
    except DispatchError:
        # Do not disclose another rider's assignment or unavailable order.
        raise DispatchError('Tracking number not found or unavailable for reporting.')
    return order

@transaction.atomic
def submit_unassigned_report(shipper, user, code, note, upload=None, *, existing_case_id=None):
    from .views import shipper_of
    actor=shipper_of(user)
    if not actor or actor.pk!=shipper.pk:
        raise DispatchError('Shipper access required.')
    unlocked()
    order=unassigned_order(code, lock=True)
    pending=DeliveryUpdate.objects.select_for_update().filter(item__isnull=True, report_order=order, report_shipper=shipper,
        kind=DeliveryUpdate.REMARK, review_status='PENDING').first()
    if existing_case_id is not None and (not pending or pending.pk!=existing_case_id):
        raise DispatchError("Case is already resolved.")
    if pending and pending.has_photo and not pending.purged_at:
        return pending
    if not upload:
        raise DispatchError('Take a parcel photo before submitting the report.')
    jpeg=normalize_image(upload)
    if pending:
        # Older open reports may predate the required-photo rule. Attach the
        # missing photo to the same case without changing its original reason.
        pending.jpeg=jpeg
        pending.has_photo=True
        pending.purged_at=None
        pending.save(update_fields=['jpeg','has_photo','purged_at'])
        SupportMessage.objects.create(case=pending,author=user,from_staff=False,system=True,text='បានបន្ថែមរូបថតឥវ៉ាន់ / Parcel photo added')
        return pending
    if not note.strip() or len(note)>500:
        raise DispatchError('Enter a reason or remark.')
    return DeliveryUpdate.objects.create(report_order=order,report_shipper=shipper,
        report_order_updated_at=order.updated_at or order.created_at, kind=DeliveryUpdate.REMARK,
        note=note,created_by=user,jpeg=jpeg,has_photo=bool(jpeg))

def update_pending_reason(case, user, note, *, from_staff=False):
    # Caller owns the transaction/locked case. Keep old reason in conversation.
    if case.review_status!='PENDING' or case.kind!=DeliveryUpdate.REMARK:
        raise DispatchError('Case is already resolved.')
    if not note or note==VOICE_REASON or len(note)>500:
        raise DispatchError('Enter a reason or remark.')
    if case.note==note and not case.support_voice_reason:
        return case
    previous=case.note
    case.note=note
    case.support_voice_reason=False
    case.save(update_fields=['note','support_voice_reason'])
    SupportMessage.objects.create(case=case,author=user,from_staff=from_staff,system=True,
        text=f'មូលហេតុចាស់ / Previous reason: {previous}\nមូលហេតុថ្មី / Updated reason: {note}')
    return case

def existing_return_reason(item, returned=None):
    # Current item reports are authoritative for this delivery attempt.
    case=item.delivery_updates.filter(kind=DeliveryUpdate.REMARK,review_status__in=['PENDING','APPROVED'],
        support_voice_reason=False).exclude(note='').order_by('-created_at','-pk').defer('jpeg').first()
    if case:
        if case.review_status=='APPROVED' and (item.order.reason or '').strip():
            return item.order.reason.strip()
        if case.note.strip()!=VOICE_REASON:
            return case.note.strip()
    if returned and returned.note.strip():
        return returned.note.strip()
    # A pre-assignment contact report by the same shipper can be reused; never
    # borrow a report from a previous attempt or a different rider.
    prior=AssignmentItem.objects.filter(order_id=item.order_id,added_at__lt=item.added_at).order_by('-added_at','-pk').first()
    reports=DeliveryUpdate.objects.filter(report_order_id=item.order_id,report_shipper_id=item.assignment.shipper_id,
        item__isnull=True,kind=DeliveryUpdate.REMARK,review_status__in=['PENDING','APPROVED'],
        support_voice_reason=False,created_at__lte=item.added_at).exclude(note='')
    if prior:
        reports=reports.filter(created_at__gt=prior.added_at)
    else:
        # Limit old uncollected contact reasons to the last week.
        from datetime import timedelta
        reports=reports.filter(created_at__gte=item.added_at-timedelta(days=7))
    direct=reports.order_by('-created_at','-pk').defer('jpeg').first()
    if direct and direct.note.strip()!=VOICE_REASON:
        return direct.note.strip()
    return (item.order.reason or '').strip()

def save_item_reason(item, user, note, *, staff=False):
    # Called only in the locked, active-delivery transaction after authorization.
    pending=item.delivery_updates.select_for_update().filter(kind=DeliveryUpdate.REMARK,review_status='PENDING').first()
    if pending:
        return update_pending_reason(pending,user,note,from_staff=staff)
    approved=item.delivery_updates.filter(kind=DeliveryUpdate.REMARK,review_status='APPROVED',note=note).exists()
    if approved:
        return None
    from .delivery import submit_update
    return submit_update(item.assignment.shipper,user,item.order.tracking_no,DeliveryUpdate.REMARK,note,assignment_id=item.assignment_id)
