from datetime import timedelta
from io import BytesIO
from django.db import transaction
from django.utils import timezone
from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError
from masterdata.models import Shipper
from orders.models import Order, SystemLock
from deliverpp.models import PPDeliveryBatch, PPDeliveryItem
from deliverpp.views import _set_order_status_after_pp_assign, _safe_recalc_batch_totals, _order_is_in_any_return_batch
from .models import Assignment, AssignmentItem, Reservation, ParcelPhoto, ControlScan, ReturnRecord

class DispatchError(Exception):
    def __init__(self, message, *, code=None, shipper_name=None):
        super().__init__(message)
        self.code=code
        self.shipper_name=shipper_name

    def __str__(self):
        message=super().__str__()
        return f'{message} {self.shipper_name}' if self.shipper_name else message

def scan_error_payload(request, exc):
    """Only include an active assignment owner's display name, never order details."""
    from accounts.ds_localization import translate_ui
    if isinstance(exc, DispatchError):
        message=translate_ui(request,exc.args[0])
        payload={'ok':False,'error':message}
        if exc.code: payload['error_code']=exc.code
        if exc.shipper_name:
            payload['shipper_name']=exc.shipper_name
            payload['error']=f'{message} {exc.shipper_name}'
        return payload
    return {'ok':False,'error':translate_ui(request,str(exc))}

def scan_owner(order):
    """Return the live reservation or verified PP assignment, not stale history."""
    if order.is_deleted or order.is_locked:
        return None
    reserved=Reservation.objects.filter(order=order,item__removed_at__isnull=True).select_related('item__assignment__shipper').first()
    if reserved:
        return reserved.item.assignment.shipper
    item=PPDeliveryItem.objects.filter(order=order,batch__status=PPDeliveryBatch.STATUS_PENDING,
        delivery_cleared_at__isnull=True).select_related('batch__shipper').order_by('-pk').first()
    if item and item.batch.shipper_id:
        return item.batch.shipper
    return None

def scan_owner_error(order, shipper, *, include_own=True):
    owner=scan_owner(order)
    if not owner: return None
    if owner.pk==shipper.pk:
        if include_own:
            return DispatchError('You already scanned this parcel.',code='ALREADY_SCANNED')
        return None
    return DispatchError('Another shipper already scanned this parcel:',code='OTHER_SHIPPER',shipper_name=owner.name)

def collection_window_check(shipper, batch_id=None, new_collection=False, *, assisted=None, batch=None):
    """Same rules at lookup and commit; normal scans may continue their open batch."""
    now=timezone.now()
    if batch is None:
        batch=Assignment.objects.filter(shipper=shipper,date=timezone.localdate(now),
            closed_at__isnull=True,closes_at__gt=now).order_by('-opened_at').first()
    if new_collection and batch:
        raise DispatchError('Your previous assignment is still open. Close it before starting a new one.',code='PREVIOUS_ASSIGNMENT_OPEN')
    if batch_id is not None and (not batch or batch.pk!=batch_id):
        if batch:
            raise DispatchError('Your previous assignment is still open. Close it or open the current collection.',code='PREVIOUS_ASSIGNMENT_OPEN')
        raise DispatchError('This collection is closed or expired. Open a new collection.',code='COLLECTION_CLOSED')
    if batch and assisted is not None and bool(batch.assisted_reason)!=assisted:
        raise DispatchError('This collection is managed by a different assignment method. Close it with staff first.',code='PREVIOUS_ASSIGNMENT_OPEN')
    return batch


def unlocked():
    if SystemLock.get_lock().active: raise DispatchError('System is locked. Try again when unlocked.')

def period_now(now):
    hour = timezone.localtime(now).hour
    if hour < 12:
        return 'AM'
    if hour >= getattr(settings, 'SHIPDISPATCH_EVENING_START_HOUR', 17):
        return 'EV'
    return 'PM'

def close_due():
    now = timezone.now()
    return Assignment.objects.filter(closed_at__isnull=True, closes_at__lte=now).update(closed_at=now)

def check_order(order, own_reservation=False, *, shipper=None):
    # Keep successful lookup fast; resolve the owner's name only on a conflict.
    def reject(message):
        if shipper is not None and not own_reservation:
            conflict=scan_owner_error(order,shipper)
            if conflict: raise conflict
        raise DispatchError(message)
    if order.is_deleted or order.is_locked or order.status not in (Order.STATUS_CREATED,Order.STATUS_INBOUND):
        reject('Parcel is not available for delivery.')
    if PPDeliveryItem.objects.filter(order=order,batch__status=PPDeliveryBatch.STATUS_PENDING).exists() or _order_is_in_any_return_batch(order):
        reject('Parcel is already assigned to an existing delivery or return batch.')
    if not own_reservation and Reservation.objects.filter(order=order).exists():
        reject('Parcel already reserved by a shipper.')

def valid_photo(order, now):
    return ParcelPhoto.objects.filter(order=order,captured_at__gt=now-timedelta(hours=getattr(settings,'SHIPDISPATCH_PHOTO_HOURS',48))).order_by('-captured_at','-pk').first()

def latest_return_photo(order):
    record = ReturnRecord.objects.filter(item__order=order, item__removed_at__isnull=True, voided_at__isnull=True).select_related('photo').order_by('-created_at','-pk').first()
    return record.photo if record else None

def normalize_image(upload):
    if upload.size > 12*1024*1024: raise DispatchError('Photo must be under 12 MB.')
    try:
        with Image.open(upload) as im:
            if im.width*im.height > 40_000_000: raise DispatchError('Photo resolution is too large.')
            # JPEG draft decoding reduces memory and CPU for large native-camera photos.
            if im.format == 'JPEG': im.draft('RGB', (1600,1600))
            im = ImageOps.exif_transpose(im).convert('RGB'); im.thumbnail((1600,1600))
            out=BytesIO(); im.save(out,format='JPEG',quality=82); return out.getvalue()
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError):
        raise DispatchError('Invalid image. Please take a JPEG photo.')

@transaction.atomic
def add_parcel(shipper, user, code, upload=None, *, assisted_reason=None, batch_id=None, new_collection=False, reuse_photo_id=None):
    unlocked()
    if assisted_reason is not None:
        assisted_reason=assisted_reason.strip()
        if not assisted_reason or len(assisted_reason)>250: raise DispatchError("Enter the reason the shipper cannot scan (max 250 characters).")
    Shipper.objects.select_for_update().get(pk=shipper.pk)
    now=timezone.now(); date=timezone.localdate(now); period=period_now(now)
    # DS_MULTIPLE_COLLECTIONS_V1: close expired windows; reuse only a currently open collection.
    Assignment.objects.filter(shipper=shipper,closed_at__isnull=True,closes_at__lte=now).update(closed_at=now)
    batch=Assignment.objects.select_for_update().filter(shipper=shipper,date=date,closed_at__isnull=True,closes_at__gt=now).order_by('-opened_at').first()
    if batch and (batch.closed_at or now >= batch.closes_at): raise DispatchError('This collection batch is closed.')
    collection_window_check(shipper,batch_id,new_collection,assisted=assisted_reason is not None,batch=batch)
    if batch and assisted_reason is not None and batch.assisted_reason!=assisted_reason: raise DispatchError('Use the existing assisted batch and its recorded reason.')
    try: order=Order.objects.select_for_update().get(tracking_no=code)
    except Order.DoesNotExist: raise DispatchError('Tracking number not found.')
    check_order(order,shipper=shipper)
    photo=None; reused=False
    if not upload and reuse_photo_id:
        photo=latest_return_photo(order)
        if not photo or str(photo.pk)!=str(reuse_photo_id):
            raise DispatchError('Return photo changed. Scan again.')
        reused=True
    if not photo:
        if not upload: return {'photo_required': True}
        jpeg=normalize_image(upload)
        now=timezone.now()
        if timezone.localdate(now)!=date or (batch and now>=batch.closes_at) or (not batch and period_now(now)!=period):
            raise DispatchError('Collection window changed. Scan again.')
        photo=ParcelPhoto.objects.create(order=order,captured_by=user,captured_at=now,jpeg=jpeg)
    if not batch:
        batch=Assignment.objects.create(shipper=shipper,date=date,period=period,opened_by=user,assisted_reason=assisted_reason or "",opened_at=now,closes_at=now+timedelta(minutes=getattr(settings,'SHIPDISPATCH_COLLECTION_MINUTES',20)))
    item=AssignmentItem.objects.create(assignment=batch,order=order,photo=photo,reused_photo=reused,added_by=user)
    Reservation.objects.create(order=order,item=item)
    if assisted_reason is not None:
        ControlScan.objects.create(assignment=batch,code=code,scanned_by=user)
    return {'photo_required':False,'reused_photo':reused,'batch_id':batch.pk}

@transaction.atomic
def remove_parcel(shipper,user,code,reason,*,assisted=False,batch_id=None):
    unlocked(); now=timezone.now(); Shipper.objects.select_for_update().get(pk=shipper.pk)
    batch=Assignment.objects.select_for_update().filter(shipper=shipper,date=timezone.localdate(now),closed_at__isnull=True,closes_at__gt=now).order_by('-opened_at').first()
    if not batch or batch.closed_at or now>=batch.closes_at: raise DispatchError('No open batch.')
    if bool(batch.assisted_reason)!=assisted or (batch_id is not None and batch.pk!=batch_id): raise DispatchError('Use the correct collection method and batch.')
    if not reason or len(reason)>250: raise DispatchError('Enter a removal reason (max 250 characters).')
    item=batch.items.filter(order__tracking_no=code,removed_at__isnull=True).first()
    if not item: raise DispatchError('Parcel is not in this batch.')
    item.removed_at=now; item.removed_by=user; item.removal_reason=reason; item.save(update_fields=['removed_at','removed_by','removal_reason'])
    Reservation.objects.filter(item=item).delete()
    if assisted:
        batch.control_scans.filter(code=code,voided_at__isnull=True).update(voided_at=now,voided_by=user,void_reason=reason)

def comparison(batch):
    items=list(batch.items.filter(removed_at__isnull=True).select_related('order','order__seller','photo','added_by').defer('photo__jpeg').order_by('pk'))
    scans=set(batch.control_scans.filter(voided_at__isnull=True).values_list('code',flat=True))
    expected={i.order.tracking_no for i in items}
    return items,expected,scans

@transaction.atomic
def control_scan(batch_id,user,code,void_reason=None):
    unlocked(); batch=Assignment.objects.select_for_update().get(pk=batch_id)
    if batch.verified_at: raise DispatchError('Already verified.')
    if batch.assisted_reason: raise DispatchError('Use assisted add or removal; independent control scans are not available for this exception.')
    if not code or len(code)>50: raise DispatchError('Invalid tracking number.')
    existing=batch.control_scans.filter(code=code,voided_at__isnull=True).first()
    if void_reason is not None:
        if not existing or not void_reason or len(void_reason)>250: raise DispatchError('Select an existing scan and provide correction reason.')
        existing.voided_at=timezone.now(); existing.voided_by=user; existing.void_reason=void_reason; existing.save()
    elif not existing: ControlScan.objects.create(assignment=batch,code=code,scanned_by=user)

@transaction.atomic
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

@transaction.atomic
def verify(batch_id,user):
    unlocked(); batch=Assignment.objects.select_for_update().select_related('shipper').get(pk=batch_id)
    if batch.verified_at: return batch
    now=timezone.now()
    if not batch.closed_at and now<batch.closes_at: raise DispatchError('Wait until the collection is saved or the 20-minute window closes.')
    items,expected,scans=comparison(batch)
    if expected!=scans: raise DispatchError('Tracking numbers do not match.')
    if items:
        ids=[i.order_id for i in items]
        orders=list(Order.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
        for o in orders:
            check_order(o,own_reservation=True)
            if not Reservation.objects.filter(order=o,item__assignment=batch).exists(): raise DispatchError('Parcel reservation changed.')
        pp=PPDeliveryBatch.objects.create(shipper=batch.shipper,created_by=user,assigned_at=now,remark=f'{"Assisted assignment" if batch.assisted_reason else "Self-assignment"} #{batch.pk} {batch.period}')
        for o in orders: PPDeliveryItem.objects.create(batch=pp,order=o)
        _set_order_status_after_pp_assign(orders,is_return=False,user=user,shipper=batch.shipper)
        _safe_recalc_batch_totals(pp,save=True)
        Reservation.objects.filter(item__assignment=batch).delete()
        batch.pp_batch=pp
    batch.closed_at=batch.closed_at or now; batch.verified_at=now; batch.verified_by=user; batch.save()
    return batch

@transaction.atomic
def open_control_batch(shipper_id, user):
    unlocked()
    shipper=Shipper.objects.select_for_update().get(pk=shipper_id,is_active=True,shipper_type='DELIVERY')
    now=timezone.now(); date=timezone.localdate(now); period=period_now(now)
    existing=Assignment.objects.filter(shipper=shipper,date=date,closed_at__isnull=True,closes_at__gt=now).first()
    if existing: return existing
    batch,created=Assignment.objects.get_or_create(shipper=shipper,date=date,period=period,defaults={'opened_by':user,'opened_at':now,'closes_at':now+timedelta(minutes=getattr(settings,'SHIPDISPATCH_COLLECTION_MINUTES',20))})
    return batch
