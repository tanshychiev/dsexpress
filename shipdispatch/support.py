from django.db import transaction
from django.db.models import Max, Q, F, Exists, OuterRef
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from .models import DeliveryUpdate, SupportMessage
from .delivery import review_remark
from .reasons import build_reason
from .reporting import unassigned_order, submit_unassigned_report, update_pending_reason
from .services import DispatchError, unlocked, normalize_image, scan_owner_error, scan_error_payload
from .views import shipper_of, control_allowed


def scope(request):
    qs=DeliveryUpdate.objects.filter(kind=DeliveryUpdate.REMARK)
    if control_allowed(request.user): return qs, True
    shipper=shipper_of(request.user)
    return (qs.filter(Q(item__assignment__shipper=shipper)|Q(report_shipper=shipper)) if shipper else qs.none()), False

def context(request):
    qs,staff=scope(request)
    return qs,staff,bool(staff or shipper_of(request.user))

@never_cache
@require_GET
def inbox(request):
    qs,staff,allowed=context(request)
    if not allowed: return HttpResponseForbidden()
    archived=request.GET.get('history')=='1'
    if staff: return staff_queue_inbox(request,qs,archived)
    rows=qs.exclude(review_status='PENDING') if archived else qs.filter(review_status='PENDING')
    rows=rows.select_related('item__order__seller','item__assignment__shipper','report_order__seller','report_shipper').defer('jpeg').annotate(last_reply=Max('support_messages__created_at')).order_by('-created_at')[:100]
    return render(request,'shipdispatch/staff_support_inbox.html' if staff else 'shipdispatch/support_inbox.html',{'cases':rows,'staff':staff,'archived':archived,'selectable_orders':eligible_items(shipper_of(request.user)).order_by('-assignment__opened_at','pk') if not staff and not archived else [],'support_base':'base.html' if staff else 'shipdispatch/base.html'})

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
    payload={'open':active.count(),'revision':str(active.aggregate(last=Max('pk'))['last'])+':'+str(SupportMessage.objects.filter(case__in=qs).aggregate(last=Max('pk'))['last'])}
    if staff:
        latest=active.select_related('item__order','item__assignment__shipper','report_order','report_shipper').defer('jpeg').order_by('-created_at','-pk').first()
        if latest:
            payload['latest_report']={'shipper':latest.case_shipper.name,'tracking':latest.case_order.tracking_no,
                'reason':latest.note[:500],'url':reverse('shipdispatch:support_thread',args=[latest.pk])}
    if not staff:
        unread=SupportMessage.objects.filter(case__in=qs,from_staff=True,pk__gt=F('case__shipper_seen_message_id'))
        cases=list(unread.values('case_id','case__item_id').annotate(latest=Max('pk')).order_by('-latest'))
        payload.update(unread=len(cases),unread_cases=[{'case':c['case_id'],'item':c['case__item_id'],'url':reverse('shipdispatch:support_thread',args=[c['case_id']])} for c in cases])
        from .models import PickupTask
        tasks=PickupTask.objects.filter(shipper=shipper_of(request.user))
        payload.update(pickup_open=tasks.filter(status__in=[PickupTask.ASSIGNED,PickupTask.ACCEPTED]).count(),
                       pickup_new=tasks.filter(status=PickupTask.ASSIGNED).count())
    return JsonResponse(payload)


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
    u=get_object_or_404(qs.select_related('item__order__seller','item__assignment__shipper','report_order__seller','report_shipper'),pk=pk)
    # DS_LIVE_CHAT_V1
    live=request.headers.get('X-DS-Live')=='1'
    if request.method=='GET' and request.GET.get('live')=='1':
        from django.utils import timezone
        rows=list(u.support_messages.select_related('author').defer('audio','image').order_by('created_at','pk'))
        latest_staff=max((m.pk for m in rows if m.from_staff),default=0)
        return JsonResponse({'open':u.review_status=='PENDING','seen':u.shipper_seen_message_id,'latest_staff_id':latest_staff,'messages':[{'id':m.pk,'author':m.author.username,'time':timezone.localtime(m.created_at).strftime('%d/%m %H:%M'),'text':m.text,'from_staff':m.from_staff,'audio_url':reverse('shipdispatch:support_voice',args=[m.pk]) if m.audio_type else '', 'image_url':reverse('shipdispatch:support_image',args=[m.pk]) if m.has_image else ''} for m in rows]})
    error=''
    if request.method=='POST':
        try:
            with transaction.atomic():
                u=qs.select_for_update().get(pk=pk)
                action=request.POST.get('action','reply'); text=request.POST.get('text','').strip()
                # Opening or polling a thread is not acknowledgment. Confirm
                # only up to the last staff message actually displayed.
                if action=='ack' and not staff:
                    try: through=int(request.POST.get('seen_through',''))
                    except (ValueError,TypeError): raise DispatchError('Invalid message.')
                    if not u.support_messages.filter(pk=through,from_staff=True).exists():
                        raise DispatchError('Invalid message.')
                    if through>u.shipper_seen_message_id:
                        u.shipper_seen_message_id=through;u.save(update_fields=['shipper_seen_message_id'])
                    if live:return JsonResponse({'ok':True})
                    return redirect(reverse('shipdispatch:support_thread',args=[u.pk])+('?scan_flow=1' if request.GET.get('scan_flow')=='1' else ''))
                if u.review_status!='PENDING': raise DispatchError('Case is already resolved.')
                if action=='reply':
                    voice,mime=audio_upload(request.FILES.get('voice'))
                    upload=request.FILES.get('picture')
                    image=normalize_image(upload) if upload else None
                    if len(text)>1000 or not (text or voice or image): raise DispatchError('Enter a message, photo or voice recording (max 1000 characters).')
                    SupportMessage.objects.create(case=u,author=request.user,from_staff=staff,text=text,audio=voice,audio_type=mime,image=image,has_image=bool(image))
                elif action=='update_reason' and not staff:
                    note=build_reason(request.POST,required=True)
                    update_pending_reason(u,request.user,note)
                elif action in ('approve','override','reject') and staff:
                    if action=='override' and (not text or len(text)>500): raise DispatchError('Enter the corrected reason (max 500 characters).')
                    review_remark(u.pk,request.user,action!='reject',text if action=='reject' else '',approved_note=text if action=='override' else None)
                    SupportMessage.objects.create(case=u,author=request.user,from_staff=True,text=('Approved: '+(text if action=='override' else u.note)) if action!='reject' else 'Rejected: '+text,system=True)
                else: return HttpResponseForbidden()
            if live: return JsonResponse({'ok':True})
            if not staff and request.GET.get('scan_flow')=='1' and action=='update_reason':
                return redirect(reverse('shipdispatch:report_picker')+'?scan=1&saved=1')
            return redirect(reverse('shipdispatch:support_thread',args=[pk])+('?scan_flow=1' if not staff and request.GET.get('scan_flow')=='1' else ''))
        except DispatchError as e:
            if live: return JsonResponse({'ok':False,'error':str(e)},status=400)
            error=str(e)
    u.refresh_from_db()
    msgs=list(u.support_messages.select_related('author').defer('audio','image').order_by('created_at','pk'))
    latest_staff=max((m.pk for m in msgs if m.from_staff),default=0)
    return render(request,'shipdispatch/support_thread.html',{'case':u,'staff':staff,'messages_list':msgs,'latest_staff_id':latest_staff,'office_unread':latest_staff>u.shipper_seen_message_id,'error':error,'support_base':'base.html' if staff else 'shipdispatch/base.html'})

@never_cache
@require_GET
def voice(request,pk):
    qs,staff,allowed=context(request)
    if not allowed: return HttpResponseForbidden()
    m=get_object_or_404(SupportMessage.objects.filter(case__in=qs),pk=pk)
    if not m.audio: return HttpResponse(status=404)
    return HttpResponse(bytes(m.audio),content_type=m.audio_type,headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})


# DS_SUPPORT_ORDER_UI_V2
from .models import AssignmentItem, Assignment, Reservation
from .delivery import submit_update
from deliverpp.models import PPDeliveryBatch, PPDeliveryItem
from orders.models import Order
from django.db.models import F, Exists, OuterRef
from django.urls import reverse

# DS_REASON_ALERT_V1

def eligible_items(shipper):
    # A reserved parcel may need internal help before office verification.
    # Publication still goes through the existing verified-delivery approval gate.
    pp=PPDeliveryItem.objects.filter(batch_id=OuterRef('assignment__pp_batch_id'),order_id=OuterRef('order_id'),delivery_cleared_at__isnull=True)
    reserved=Reservation.objects.filter(item_id=OuterRef('pk'))
    base=AssignmentItem.objects.filter(assignment__shipper=shipper,removed_at__isnull=True,order__is_deleted=False,order__is_locked=False).annotate(support_active=Exists(pp),support_reserved=Exists(reserved))
    return base.filter(Q(assignment__verified_at__isnull=True,support_reserved=True,order__status__in=[Order.STATUS_CREATED,Order.STATUS_INBOUND]) | Q(assignment__verified_at__isnull=False,assignment__pp_batch__status=PPDeliveryBatch.STATUS_PENDING,order__status=Order.STATUS_OUT_FOR_DELIVERY,order__delivery_shipper_id=shipper.pk,support_active=True)).select_related('order','order__seller','assignment')

@transaction.atomic
def submit_support_reason(shipper,user,item,note,upload):
    unlocked()
    batch=Assignment.objects.select_for_update().get(pk=item.assignment_id,shipper=shipper)
    if batch.verified_at:
        return submit_update(shipper,user,item.order.tracking_no,DeliveryUpdate.REMARK,note,upload,assignment_id=batch.pk)
    item=AssignmentItem.objects.select_for_update().get(pk=item.pk,assignment=batch)
    order=Order.objects.select_for_update().get(pk=item.order_id)
    if item.removed_at or order.is_deleted or order.is_locked or order.status not in (Order.STATUS_CREATED,Order.STATUS_INBOUND) or not Reservation.objects.filter(item=item,order=order).exists():
        raise DispatchError('Parcel is no longer available for delivery updates.')
    existing=item.delivery_updates.filter(kind=DeliveryUpdate.REMARK,review_status='PENDING').first()
    if existing: return existing
    note=note.strip()
    if not note: raise DispatchError('Enter a reason or remark.')
    if len(note)>500: raise DispatchError('Maximum 500 characters.')
    jpeg=normalize_image(upload) if upload else None
    return DeliveryUpdate.objects.create(item=item,kind=DeliveryUpdate.REMARK,note=note,created_by=user,jpeg=jpeg,has_photo=bool(jpeg))

@never_cache
def order_case(request,pk):
    shipper=shipper_of(request.user)
    if not shipper: return HttpResponseForbidden()
    item=get_object_or_404(AssignmentItem.objects.select_related('order','order__seller','assignment'),pk=pk,assignment__shipper=shipper,removed_at__isnull=True)
    pending=item.delivery_updates.filter(kind=DeliveryUpdate.REMARK,review_status='PENDING').first()
    if pending: return redirect(reverse('shipdispatch:support_thread',args=[pending.pk])+('?scan_flow=1' if request.GET.get('scan_flow')=='1' else ''))
    available=eligible_items(shipper).filter(pk=pk).exists()
    error=''
    if request.method=='POST':
        if not available: return HttpResponseForbidden('Parcel is no longer available for delivery updates.')
        try:
            with transaction.atomic():
                note=build_reason(request.POST)
                voice_data,mime=audio_upload(request.FILES.get('voice'))
                if note==VOICE_REASON_INTERNAL: raise DispatchError('Enter a written reason or record voice.')
                if voice_data and not note:
                    u=submit_support_reason(shipper,request.user,item,VOICE_REASON_INTERNAL,request.FILES.get('photo'))
                    # A concurrent request can return an existing pending case; do not replace its reason.
                    if u.note==VOICE_REASON_INTERNAL and not u.support_voice_reason:
                        u.support_voice_reason=True
                        u.save(update_fields=['support_voice_reason'])
                        SupportMessage.objects.create(case=u,author=request.user,from_staff=False,audio=voice_data,audio_type=mime)
                else:
                    u=submit_support_reason(shipper,request.user,item,note,request.FILES.get('photo'))
                    if voice_data:
                        SupportMessage.objects.create(case=u,author=request.user,from_staff=False,audio=voice_data,audio_type=mime)
            if request.GET.get('scan_flow')=='1': return redirect(reverse('shipdispatch:report_picker')+'?scan=1&saved=1')
            return redirect('shipdispatch:support_thread',pk=u.pk)
        except DispatchError as e: error=str(e)
    return render(request,'shipdispatch/support_order.html',{'item':item,'order':item.order,'available':available,'error':error,'staff':False})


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
        if item:
            if request.GET.get('ajax')=='1':
                return JsonResponse({'ok':True,'url':reverse('shipdispatch:support_order',args=[item.pk])})
            return redirect('shipdispatch:support_order',pk=item.pk)
        try:
            order=unassigned_order(code)
            url=reverse('shipdispatch:support_unassigned',args=[order.tracking_no])
            if request.GET.get('ajax')=='1':
                return JsonResponse({'ok':True,'url':url})
            return redirect(url)
        except DispatchError as exc:
            # Only authenticated scan errors may disclose the current rider display name.
            # Other rider's order, phone, address, photo and report remain private.
            from orders.models import Order
            order=Order.objects.filter(tracking_no__iexact=code).first() if len(code)<=50 else None
            conflict=scan_owner_error(order,shipper,include_own=False) if order else None
            failure=conflict or exc
            error=scan_error_payload(request,failure)['error']
        if request.GET.get('ajax')=='1':
            return JsonResponse(scan_error_payload(request,failure),status=400)
    return render(request,'shipdispatch/report_picker.html',{'selectable_orders':items,'error':error,'code':code,'staff':False})

@never_cache
def unassigned_case(request,code):
    shipper=shipper_of(request.user)
    if not shipper: return HttpResponseForbidden()
    try:
        order=unassigned_order(code)
    except DispatchError:
        return HttpResponseForbidden('Tracking number not found or unavailable for reporting.')
    pending=DeliveryUpdate.objects.filter(item__isnull=True,report_order=order,report_shipper=shipper,
        kind=DeliveryUpdate.REMARK,review_status='PENDING').first()
    if pending and pending.has_photo and not pending.purged_at:
        return redirect(reverse('shipdispatch:support_thread',args=[pending.pk])+('?scan_flow=1' if request.GET.get('scan_flow')=='1' else ''))
    error=''
    if request.method=='POST':
        try:
            with transaction.atomic():
                note=pending.note if pending else build_reason(request.POST)
                voice,mime=(None,'') if pending else audio_upload(request.FILES.get('voice'))
                if not pending and note==VOICE_REASON_INTERNAL: raise DispatchError('Enter a written reason or record voice.')
                if voice and not note:
                    note=VOICE_REASON_INTERNAL
                case=submit_unassigned_report(shipper,request.user,code,note,request.FILES.get('photo'),existing_case_id=pending.pk if pending else None)
                if voice:
                    if case.note==VOICE_REASON_INTERNAL and not case.support_voice_reason:
                        case.support_voice_reason=True;case.save(update_fields=['support_voice_reason'])
                    SupportMessage.objects.create(case=case,author=request.user,from_staff=False,audio=voice,audio_type=mime)
            if request.GET.get('scan_flow')=='1': return redirect(reverse('shipdispatch:report_picker')+'?scan=1&saved=1')
            return redirect('shipdispatch:support_thread',pk=case.pk)
        except (DispatchError,OperationalError,IntegrityError) as exc:
            error=str(exc) if isinstance(exc,DispatchError) else 'Collection changed. Refresh and try again.'
    return render(request,'shipdispatch/support_order.html',{'item':None,'order':order,'preassignment':True,'existing_report':pending,'available':True,'error':error,'staff':False})

# DS_CHAT_IMAGE_V1
@never_cache
@require_GET
def chat_image(request,pk):
    qs,staff,allowed=context(request)
    if not allowed: return HttpResponseForbidden()
    m=get_object_or_404(SupportMessage.objects.filter(case__in=qs,has_image=True).only('image','has_image'),pk=pk)
    if not m.image: return HttpResponse(status=404)
    return HttpResponse(bytes(m.image),content_type='image/jpeg',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

# DS_STAFF_INBOX_RESOLUTION_V1
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_protect

@never_cache
@require_POST
@csrf_protect
def quick_resolve(request, pk):
    # Use the same staff permissions and the existing official-reason approval guard.
    if not control_allowed(request.user):
        return JsonResponse({'ok':False,'error':'Permission denied.'},status=403)
    decision=request.POST.get('decision','')
    note=request.POST.get('note','').strip()
    if decision not in ('approve','reject','override'):
        return JsonResponse({'ok':False,'error':'Select a resolution action.'},status=400)
    if decision=='override' and (not note or len(note)>500):
        return JsonResponse({'ok':False,'error':'Enter a corrected reason (maximum 500 characters).'},status=400)
    if decision=='reject' and len(note)>250:
        return JsonResponse({'ok':False,'error':'Closing note must be 250 characters or less.'},status=400)
    try:
        with transaction.atomic():
            case=DeliveryUpdate.objects.select_for_update().get(pk=pk,kind=DeliveryUpdate.REMARK)
            if case.review_status!='PENDING':
                return JsonResponse({'ok':False,'error':'This case has already been resolved. Refresh the inbox.'},status=409)
            if decision=='approve' and case.support_voice_reason:
                return JsonResponse({'ok':False,'error':'Listen to the voice message and enter a written reason.'},status=400)
            if decision=='reject':
                closing_note=note or 'Closed without changing the order reason.'
                review_remark(pk,request.user,False,closing_note)
                message='Closed without changing the order reason.'+(' '+note if note else '')
            else:
                final_note=note if decision=='override' else case.note
                review_remark(pk,request.user,True,approved_note=final_note if decision=='override' else None)
                message=('Corrected reason approved: ' if decision=='override' else 'Approved: ')+final_note
            SupportMessage.objects.create(case=case,author=request.user,from_staff=True,text=message,system=True)
        return JsonResponse({'ok':True})
    except DeliveryUpdate.DoesNotExist:
        return JsonResponse({'ok':False,'error':'Case not found.'},status=404)
    except DispatchError as e:
        return JsonResponse({'ok':False,'error':str(e)},status=400)

# DS_SUPPORT_TWO_QUEUES_V1
from django.db.models import Subquery, OuterRef
from django.db import OperationalError, IntegrityError
import json

VOICE_REASON_INTERNAL = '[Voice reason - written reason required]'

def allocate_support_queues():
    """Keep existing assignments stable; assign new cases to the shorter queue."""
    with transaction.atomic():
        pending=DeliveryUpdate.objects.filter(kind=DeliveryUpdate.REMARK,review_status='PENDING')
        rows=list(pending.select_for_update().order_by('created_at','pk').values_list('pk','support_queue'))
        counts={1:0,2:0}
        for pk,lane in rows:
            if lane in counts: counts[lane]+=1
        for pk,lane in rows:
            if lane in counts: continue
            side=1 if counts[1]<=counts[2] else 2
            if pending.filter(pk=pk,support_queue=0).update(support_queue=side): counts[side]+=1


def staff_queue_inbox(request,qs,archived):
    if not archived:
        try:
            allocate_support_queues()
        except OperationalError:
            # Concurrent SQLite writers may hold a lock. The next refresh retries.
            return HttpResponse('Inbox is busy. Please refresh.',status=503)
    first_voice=SupportMessage.objects.filter(case_id=OuterRef('pk'),from_staff=False,system=False).exclude(audio_type='').order_by('created_at','pk').values('pk')[:1]
    rows=qs.exclude(review_status='PENDING') if archived else qs.filter(review_status='PENDING')
    rows=rows.select_related('item__order__seller','item__assignment__shipper','report_order__seller','report_shipper').defer('jpeg')
    rows=rows.annotate(first_voice_id=Subquery(first_voice))
    rows=list(rows.order_by('-created_at','-pk')[:100]) if archived else list(rows.order_by('created_at','pk'))
    queues=[{'number':i,'side':side,'cases':[r for r in rows if r.support_queue==i]} for i,side in ((1,'Left'),(2,'Right'))]
    # In the unlikely event a new case arrived after allocation, display it on the shorter side until the next refresh.
    if not archived:
        for r in rows:
            if r.support_queue not in (1,2): min(queues,key=lambda q:len(q['cases']))['cases'].append(r)
    active=qs.filter(review_status='PENDING')
    revision=str(active.count())+':'+str(active.aggregate(last=Max('pk'))['last'])+':'+str(SupportMessage.objects.filter(case__in=qs).aggregate(last=Max('pk'))['last'])
    return render(request,'shipdispatch/staff_support_inbox.html',{'cases':rows,'queues':queues,'staff':True,'archived':archived,'inbox_revision_json':json.dumps(revision),'support_base':'base.html'})

