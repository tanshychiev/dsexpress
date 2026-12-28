"""Modern shipper UI endpoints; all writes stay drafts until internal clearing."""
import base64
from django.db import IntegrityError, OperationalError
from django.db.models import Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from accounts.ds_localization import translate_ui
from deliverpp.models import PPDeliveryBatch
from orders.models import Order
from masterdata.models import Shipper
from .models import Assignment
from .services import DispatchError, check_order, latest_return_photo, unlocked, scan_error_payload, collection_window_check
from .rider_services import batch_summary, lookup_outcome, record_outcome, finish_run, current_rate, expected_cod, record_return_reason, verify_returns
from .reporting import existing_return_reason
from .reasons import build_reason
from .views import shipper_of, control_allowed
from .collection_history import history_start

def _error(request,exc,status=400):
    return JsonResponse(scan_error_payload(request,exc),status=status)

def _id(value):
    if value in (None,''): return None
    try:
        out=int(value)
        if out<=0: raise ValueError
        return out
    except (ValueError,TypeError):
        raise DispatchError('Invalid collection.')

def _code(request):
    value=request.POST.get('code','').strip()
    if not value or len(value)>50:
        raise DispatchError('Invalid tracking number.')
    return value

def _actor(request,batch_id):
    rider=shipper_of(request.user)
    if rider:
        return rider,False
    if control_allowed(request.user) and batch_id:
        a=Assignment.objects.select_related('shipper').filter(pk=batch_id).first()
        if a: return a.shipper,True
    raise DispatchError('Shipper access required.')

def _parcel(order):
    return {'code':order.tracking_no,'receiver':order.receiver_name or '',
            'address':order.receiver_address or '', 'phone':order.receiver_phone or '',
            'cod':str(expected_cod(order))}

@never_cache
@require_POST
def collection_lookup(request):
    try:
        _code(request)
        rider=shipper_of(request.user)
        if not rider:
            if not control_allowed(request.user):
                return _error(request,'Shipper access required.',403)
            batch_id=_id(request.POST.get('batch_id'))
            if batch_id:
                a=Assignment.objects.select_related('shipper').filter(pk=batch_id).first()
                rider=a.shipper if a else None
            else:
                rider=Shipper.objects.filter(pk=_id(request.POST.get('shipper')),is_active=True,shipper_type='DELIVERY').first()
            if not rider: raise DispatchError('Invalid collection.')
        unlocked()
        order=Order.objects.filter(tracking_no=_code(request)).first()
        if not order: raise DispatchError('Tracking number not found.')
        # Detect duplicate/other-rider conflicts before opening the proof camera.
        check_order(order,shipper=rider)
        collection_window_check(rider,_id(request.POST.get('batch_id')),
            request.POST.get('new_collection')=='1',assisted=False if shipper_of(request.user) else None)
        data=_parcel(order)
        photo=latest_return_photo(order)
        if photo:
            data.update(return_photo_id=photo.pk,return_photo_time=timezone.localtime(photo.captured_at).strftime('%d/%m/%Y %H:%M'),
                        return_photo='data:image/jpeg;base64,'+base64.b64encode(bytes(photo.jpeg)).decode('ascii'))
        return JsonResponse({'ok':True,**data})
    except DispatchError as exc: return _error(request,exc)

@never_cache
@require_POST
def lookup(request):
    if not (shipper_of(request.user) or control_allowed(request.user)):
        return _error(request,'Shipper access required.',403)
    try:
        batch_id=_id(request.POST.get('batch_id'))
        rider,staff=_actor(request,batch_id)
        item,draft,returned=lookup_outcome(rider,request.user,_code(request),batch_id,staff)
        data=_parcel(item.order)
        data.update(batch_id=item.assignment_id,item_id=item.pk,rate=current_rate(),
                    report_url=reverse('shipdispatch:support_order',args=[item.pk]),
                    photo_url=reverse('shipdispatch:photo',args=[item.photo_id]),
                    existing='done' if draft else 'inbound' if returned else '',
                    existing_note=draft.note if draft else returned.note if returned else '',
                    return_reason=existing_return_reason(item,returned),
                    existing_photo=reverse('shipdispatch:proof',args=[draft.pk]) if draft and draft.has_photo and not draft.purged_at else reverse('shipdispatch:photo',args=[returned.photo_id]) if returned else '',
                    can_reuse_existing=bool((draft and draft.has_photo and not draft.purged_at) or returned))
        if draft:
            for key in ('cash_usd','cash_khr','aba_usd','aba_khr'):
                data[key]=str(getattr(draft,key) or 0)
        return JsonResponse({'ok':True,**data})
    except DispatchError as exc: return _error(request,exc)

def _count(value):
    try:
        n=int(value)
        if n<0: raise ValueError
        return n
    except (TypeError,ValueError):
        raise DispatchError('Invalid return count.')

def _submit_workflow(request,rider,staff,batch_id,mode):
    staff_reason=request.POST.get('staff_reason','')
    if mode=='finish':
        if not batch_id: raise DispatchError('Invalid collection.')
        a=finish_run(batch_id,rider,request.user,staff,staff_reason)
        return a.pk,'Delivery run finished.'
    if mode=='verify_returns':
        if not batch_id: raise DispatchError('Invalid collection.')
        a=verify_returns(batch_id,rider,request.user,_count(request.POST.get('expected_total')),
            _count(request.POST.get('expected_returned')),staff,staff_reason)
        return a.pk,'Return count verified.'
    if mode=='return_reason':
        if not batch_id: raise DispatchError('Invalid collection.')
        obj=record_return_reason(batch_id,rider,request.user,_code(request),build_reason(request.POST,required=True),staff,staff_reason)
        return obj.item.assignment_id,'Return reason saved.'
    note=build_reason(request.POST) if mode=='inbound' else request.POST.get('note','')
    obj=record_outcome(rider,request.user,_code(request),mode,note,request.FILES.get('photo'),request.POST,
                       batch_id,staff,staff_reason)
    return obj.item.assignment_id,'Delivery draft saved.' if mode=='done' else 'Return record saved.'

@never_cache
@require_POST
def submit(request):
    if not (shipper_of(request.user) or control_allowed(request.user)):
        return _error(request,'Shipper access required.',403)
    try:
        batch_id=_id(request.POST.get('batch_id'))
        rider,staff=_actor(request,batch_id)
        mode=request.POST.get('mode','')
        bid,message=_submit_workflow(request,rider,staff,batch_id,mode)
        return JsonResponse({'ok':True,'batch_id':bid,'message':translate_ui(request,message)})
    except DispatchError as exc: return _error(request,exc)
    except (IntegrityError,OperationalError): return _error(request,'Collection changed. Refresh and try again.',409)

def _page(request,mode,pk=None):
    staff=pk is not None
    if staff:
        if not control_allowed(request.user): return HttpResponseForbidden()
        selected=get_object_or_404(Assignment.objects.select_related('shipper','pp_batch'),pk=pk)
        shipper=selected.shipper
    else:
        shipper=shipper_of(request.user)
        if not shipper: return redirect('shipdispatch:login')
        selected=None
        if request.GET.get('batch'):
            try: bid=_id(request.GET['batch'])
            except DispatchError as exc: return _error(request,exc)
            selected=get_object_or_404(Assignment.objects.select_related('shipper','pp_batch'),pk=bid,shipper=shipper,verified_at__isnull=False,date__gte=history_start(),date__lte=timezone.localdate())
    qs=Assignment.objects.filter(shipper=shipper,verified_at__isnull=False,pp_batch__isnull=False).select_related('shipper','pp_batch').order_by('-date','-opened_at','-pk')
    batches=[selected] if selected else list(qs.filter(Q(pp_batch__status=PPDeliveryBatch.STATUS_PENDING)|Q(date=timezone.localdate())))
    if request.method=='POST':
        # Non-JavaScript fallback, identical validation and draft restrictions.
        try:
            batch_id=_id(request.POST.get('batch_id')) or (selected.pk if selected else None)
            if staff and batch_id!=selected.pk: raise DispatchError('Invalid collection.')
            action=request.POST.get('mode',mode)
            if action not in (mode,'finish','verify_returns','return_reason'):
                raise DispatchError('Invalid update type.')
            _submit_workflow(request,shipper,staff,batch_id,action)
            return redirect(request.path+('?batch='+str(selected.pk) if selected and not staff else ''))
        except DispatchError as exc: error=str(exc)
        except (IntegrityError,OperationalError): error='Collection changed. Refresh and try again.'
    else: error=''
    groups=[]
    for a in batches:
        if not a.pp_batch_id: continue
        group=batch_summary(a)
        group['batch']=a
        # Final settlement and delivery clearing lock this draft workflow.
        group['editable']=a.pp_batch.status==PPDeliveryBatch.STATUS_PENDING and not a.pp_batch.items.filter(delivery_cleared_at__isnull=False).exists() and (staff or not a.work_finished_at)
        groups.append(group)
    return render(request,'shipdispatch/rider_workflow.html',{'shipper':shipper,'staff_workflow':staff,'selected_batch':selected,'groups':groups,'mode':mode,'error':error,'rate':current_rate(),'can_update':any(g['editable'] for g in groups),'initial_code':request.GET.get('code','')[:50] if not staff else '', 'from_collection':not staff and request.GET.get('from')=='collection'})

@never_cache
def delivery_page(request):
    return _page(request,'done')

@never_cache
def inbound_page(request):
    return _page(request,'inbound')

@never_cache
def staff_page(request,pk):
    return _page(request,'inbound' if request.GET.get('mode')=='inbound' else 'done',pk=pk)
