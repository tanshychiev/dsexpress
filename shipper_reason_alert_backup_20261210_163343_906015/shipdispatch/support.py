from django.db import transaction
from django.db.models import Max
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from .models import DeliveryUpdate, SupportMessage
from .delivery import review_remark
from .services import DispatchError
from .views import shipper_of, control_allowed


def scope(request):
    qs=DeliveryUpdate.objects.filter(kind=DeliveryUpdate.REMARK)
    if control_allowed(request.user): return qs, True
    shipper=shipper_of(request.user)
    return (qs.filter(item__assignment__shipper=shipper) if shipper else qs.none()), False

def context(request):
    qs,staff=scope(request)
    return qs,staff,bool(staff or shipper_of(request.user))

@never_cache
@require_GET
def inbox(request):
    qs,staff,allowed=context(request)
    if not allowed: return HttpResponseForbidden()
    archived=request.GET.get('history')=='1'
    rows=qs.exclude(review_status='PENDING') if archived else qs.filter(review_status='PENDING')
    rows=rows.select_related('item__order__seller','item__assignment__shipper').defer('jpeg').annotate(last_reply=Max('support_messages__created_at')).order_by('-created_at')[:100]
    return render(request,'shipdispatch/support_inbox.html',{'cases':rows,'staff':staff,'archived':archived,'selectable_orders':eligible_items(shipper_of(request.user)).order_by('-assignment__opened_at','pk') if not staff and not archived else [],'support_base':'base.html' if staff else 'shipdispatch/base.html'})

@never_cache
@require_GET
def staff_inbox(request):
    if not control_allowed(request.user): return HttpResponseForbidden()
    return inbox(request)

@never_cache
@require_GET
def counts(request):
    qs,staff,allowed=context(request)
    if not allowed: return HttpResponseForbidden()
    active=qs.filter(review_status='PENDING')
    # Revision includes the latest case and reply, and changes when a case is resolved.
    return JsonResponse({'open':active.count(),'revision':str(active.aggregate(last=Max('pk'))['last'])+':'+str(SupportMessage.objects.filter(case__in=qs).aggregate(last=Max('pk'))['last'])})


def audio_upload(f):
    if not f: return None,''
    if f.size>2*1024*1024: raise DispatchError('Voice file must be 2 MB or less.')
    data=f.read(); mime=(f.content_type or '').split(';')[0].lower()
    valid=(mime in ('audio/webm','video/webm') and data.startswith(bytes.fromhex('1a45dfa3')) or mime in ('audio/mp4','audio/x-m4a','video/mp4') and data[4:8]==b'ftyp' or mime in ('audio/ogg','application/ogg') and data.startswith(b'OggS') or mime in ('audio/wav','audio/x-wav') and data[:4]==b'RIFF' and data[8:12]==b'WAVE' or mime=='audio/mpeg' and (data.startswith(b'ID3') or len(data)>1 and data[0]==255 and data[1]&224==224))
    if not valid: raise DispatchError('Unsupported voice file.')
    return data, {'video/webm':'audio/webm','video/mp4':'audio/mp4','audio/x-m4a':'audio/mp4','application/ogg':'audio/ogg','audio/x-wav':'audio/wav'}.get(mime,mime)

@never_cache
def thread(request,pk):
    qs,staff,allowed=context(request)
    if not allowed: return HttpResponseForbidden()
    u=get_object_or_404(qs.select_related('item__order__seller','item__assignment__shipper'),pk=pk)
    error=''
    if request.method=='POST':
        try:
            with transaction.atomic():
                u=qs.select_for_update().get(pk=pk)
                if u.review_status!='PENDING': raise DispatchError('Case is already resolved.')
                action=request.POST.get('action','reply'); text=request.POST.get('text','').strip()
                if action=='reply':
                    voice,mime=audio_upload(request.FILES.get('voice'))
                    if len(text)>1000 or not (text or voice): raise DispatchError('Enter a message or voice recording (max 1000 characters).')
                    SupportMessage.objects.create(case=u,author=request.user,from_staff=staff,text=text,audio=voice,audio_type=mime)
                elif action in ('approve','override','reject') and staff:
                    if action=='override' and (not text or len(text)>500): raise DispatchError('Enter the corrected reason (max 500 characters).')
                    review_remark(u.pk,request.user,action!='reject',text if action=='reject' else '',approved_note=text if action=='override' else None)
                    SupportMessage.objects.create(case=u,author=request.user,from_staff=True,text=('Approved: '+(text if action=='override' else u.note)) if action!='reject' else 'Rejected: '+text,system=True)
                else: return HttpResponseForbidden()
            return redirect('shipdispatch:support_thread',pk=pk)
        except DispatchError as e: error=str(e)
    u.refresh_from_db()
    msgs=u.support_messages.select_related('author').defer('audio').order_by('created_at','pk')
    return render(request,'shipdispatch/support_thread.html',{'case':u,'staff':staff,'messages_list':msgs,'error':error,'support_base':'base.html' if staff else 'shipdispatch/base.html'})

@never_cache
@require_GET
def voice(request,pk):
    qs,staff,allowed=context(request)
    if not allowed: return HttpResponseForbidden()
    m=get_object_or_404(SupportMessage.objects.filter(case__in=qs),pk=pk)
    if not m.audio: return HttpResponse(status=404)
    return HttpResponse(bytes(m.audio),content_type=m.audio_type,headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})


# DS_SUPPORT_ORDER_UI_V2
from .models import AssignmentItem
from .delivery import submit_update
from deliverpp.models import PPDeliveryBatch, PPDeliveryItem
from orders.models import Order
from django.db.models import F, Exists, OuterRef
from django.urls import reverse

def eligible_items(shipper):
    pp=PPDeliveryItem.objects.filter(batch_id=OuterRef('assignment__pp_batch_id'),order_id=OuterRef('order_id'),delivery_cleared_at__isnull=True)
    return AssignmentItem.objects.filter(assignment__shipper=shipper,assignment__verified_at__isnull=False,assignment__pp_batch__status=PPDeliveryBatch.STATUS_PENDING,removed_at__isnull=True,order__status=Order.STATUS_OUT_FOR_DELIVERY,order__delivery_shipper_id=shipper.pk,order__is_deleted=False,order__is_locked=False).annotate(support_active=Exists(pp)).filter(support_active=True).select_related('order','order__seller','assignment')

@never_cache
def order_case(request,pk):
    shipper=shipper_of(request.user)
    if not shipper: return HttpResponseForbidden()
    item=get_object_or_404(AssignmentItem.objects.select_related('order','order__seller','assignment'),pk=pk,assignment__shipper=shipper,removed_at__isnull=True)
    pending=item.delivery_updates.filter(kind=DeliveryUpdate.REMARK,review_status='PENDING').first()
    if pending: return redirect('shipdispatch:support_thread',pk=pending.pk)
    available=eligible_items(shipper).filter(pk=pk).exists()
    error=''
    if request.method=='POST':
        if not available: return HttpResponseForbidden('Parcel is no longer available for delivery updates.')
        try:
            u=submit_update(shipper,request.user,item.order.tracking_no,DeliveryUpdate.REMARK,request.POST.get('note',''),request.FILES.get('photo'),assignment_id=item.assignment_id)
            return redirect('shipdispatch:support_thread',pk=u.pk)
        except DispatchError as e: error=str(e)
    return render(request,'shipdispatch/support_order.html',{'item':item,'available':available,'error':error,'staff':False})


@never_cache
@require_GET
def report_picker(request):
    shipper=shipper_of(request.user)
    if not shipper: return HttpResponseForbidden()
    items=eligible_items(shipper).order_by('-assignment__opened_at','-pk')
    code=request.GET.get('code','').strip()
    error=''
    if code:
        item=items.filter(order__tracking_no__iexact=code).first() if len(code)<=100 else None
        if item: return redirect('shipdispatch:support_order',pk=item.pk)
        error='Parcel is not in your active verified delivery list.'
    return render(request,'shipdispatch/report_picker.html',{'selectable_orders':items,'error':error,'code':code,'staff':False})
