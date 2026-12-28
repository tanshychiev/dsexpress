from django.contrib.auth import authenticate,login,logout
from django.conf import settings
from django.contrib.auth.decorators import login_required,permission_required
from django.http import JsonResponse,HttpResponse, HttpResponseForbidden
from django.shortcuts import render,redirect,get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from django.db import IntegrityError, OperationalError
from django.db.models import Count, Q
from .models import Assignment,ParcelPhoto
from masterdata.models import Shipper
from .services import add_parcel,remove_parcel,control_scan,verify,comparison,close_due,DispatchError,open_control_batch,scan_error_payload,scan_owner_error

def shipper_of(user):
    a=getattr(user,'account',None)
    if not user.is_authenticated or not user.is_active or not a or a.is_archived or a.account_type!='shipper' or not a.shipper_id: return None
    if not a.shipper.is_active or a.shipper.shipper_type!='DELIVERY': return None
    return a.shipper

def control_allowed(user):
    return user.is_authenticated and user.is_active and user.is_staff and (user.is_superuser or user.has_perm('shipdispatch.change_assignment'))

@never_cache
def shipper_login(request):
    if shipper_of(request.user): return redirect('shipdispatch:home')
    error=''
    if request.method=='POST':
        user=authenticate(request,username=request.POST.get('username',''),password=request.POST.get('password',''))
        if user and shipper_of(user): login(request,user); return redirect('shipdispatch:home')
        error='Invalid shipper login.'
    return render(request,'shipdispatch/login.html',{'error':error})

@require_POST
def shipper_logout(request):
    logout(request); return redirect('shipdispatch:login')

@never_cache
def home(request):
    # DS_HISTORY_30D_V1
    from .collection_history import history_start, collection_rows, receipt_totals
    shipper=shipper_of(request.user)
    if not shipper: return redirect('shipdispatch:login')
    close_due()
    today=timezone.localdate()
    batches=list(Assignment.objects.filter(shipper=shipper,date=today).order_by('-opened_at','-pk'))
    active=next((b for b in batches if b.closed_at is None and b.closes_at>timezone.now()),None)
    mode=request.GET.get('mode','home')
    if mode not in ('home','deliver','collect'): mode='home'
    requested_batch=request.GET.get('batch','')
    if mode=='collect' and active and active.assisted_reason and request.GET.get('scan')=='1':
        return redirect(reverse('shipdispatch:home')+'?mode=deliver')
    if mode=='collect' and requested_batch and (not active or str(active.pk)!=requested_batch):
        return redirect(reverse('shipdispatch:home')+'?mode=deliver&closed=1')
    if mode=='collect' and active and request.GET.get('new')=='1' and not requested_batch and not active.assisted_reason:
        return redirect(reverse('shipdispatch:home')+f'?mode=collect&batch={active.pk}'+('&scan=1' if request.GET.get('scan')=='1' else ''))
    is_history=mode!='home' and request.GET.get('list')=='1'
    if is_history:
        visible=list(Assignment.objects.filter(shipper=shipper,date__gte=history_start(),date__lte=today).select_related('pp_batch').order_by('-date','-opened_at','-pk'))
        open_id=request.GET.get("open","")
        if open_id:
            visible.sort(key=lambda b: str(b.pk)!=open_id)
    else:
        visible=[active] if active else []
    rows=collection_rows(visible)
    total=AssignmentItem.objects.filter(assignment__shipper=shipper,assignment__date=today,removed_at__isnull=True).count()
    return render(request,'shipdispatch/home.html',{'shipper':shipper,'evening_start':f'{getattr(settings, "SHIPDISPATCH_EVENING_START_HOUR", 17):02d}:00','total_collected':total,'batches':rows,'today_receipts':receipt_totals([r for r in rows if r[0].date==today]) if is_history else None,'active_collection':active,'collection_mode':mode,'collection_count':len(batches),'older_collection_ids':[b.pk for b in visible[2:]],'has_more_collections':is_history and len(visible)>2})

@require_POST
def action(request):
    shipper=shipper_of(request.user)
    if not shipper: return JsonResponse({'error':'Shipper access required.'},status=403)
    if request.POST.get('action')=='save_collection':
        from .services import save_collection
        try:
            batch=save_collection(shipper,request.user,int(request.POST.get('batch_id','')))
            return JsonResponse({'ok':True,'batch_id':batch.pk,'closed':True})
        except (ValueError,TypeError): return JsonResponse({'error':'Invalid collection.'},status=400)
        except DispatchError as e: return JsonResponse(scan_error_payload(request,e),status=400)
        except (IntegrityError,OperationalError): return JsonResponse({'error':'Collection changed. Refresh and try again.'},status=409)
    code=request.POST.get('code','').strip()
    if not code or len(code)>50: return JsonResponse({'error':'Invalid tracking number.'},status=400)
    try:
        batch_id=int(request.POST['batch_id']) if request.POST.get('batch_id') else None
        if request.POST.get('action')=='remove':
            remove_parcel(shipper,request.user,code,request.POST.get('reason','').strip(),batch_id=batch_id); data={}
        else: data=add_parcel(shipper,request.user,code,request.FILES.get('photo'),batch_id=batch_id,new_collection=request.POST.get('new_collection')=='1',reuse_photo_id=request.POST.get('reuse_photo_id'))
        return JsonResponse({'ok':True,**data})
    except (ValueError,TypeError): return JsonResponse({'error':'Invalid collection. Refresh and try again.'},status=400)
    except DispatchError as e: return JsonResponse(scan_error_payload(request,e),status=400)
    except (IntegrityError,OperationalError):
        # If a competing scan committed during upload, return the real owner.
        try:
            from orders.models import Order
            order=Order.objects.filter(tracking_no=code).first()
            conflict=scan_owner_error(order,shipper) if order else None
            if conflict: return JsonResponse(scan_error_payload(request,conflict),status=409)
        except OperationalError:
            pass
        return JsonResponse({'error':'Parcel already reserved or batch changed. Please refresh.'},status=409)

@never_cache
def control_home(request):
    if not control_allowed(request.user): return HttpResponseForbidden('Verification permission required.')
    if request.method == 'POST':
        try:
            batch = open_control_batch(int(request.POST.get('shipper','')), request.user)
            return redirect('shipdispatch:detail', pk=batch.pk)
        except (ValueError, Shipper.DoesNotExist, DispatchError) as e:
            return HttpResponse(str(e), status=400)
    close_due(); return render(request,'shipdispatch/control.html',{'pending_remarks':DeliveryUpdate.objects.filter(kind='REMARK',review_status='PENDING').count(), 'batches':Assignment.objects.select_related('shipper').annotate(active_total=Count('items', filter=Q(items__removed_at__isnull=True))).order_by('-date','-opened_at')[:100], 'shippers':Shipper.objects.filter(is_active=True,shipper_type='DELIVERY').order_by('name')})

@require_POST
def assisted_action(request):
    if not control_allowed(request.user): return JsonResponse({'error':'Verification permission required.'},status=403)
    code=request.POST.get('code','').strip()
    if not code or len(code)>50: return JsonResponse({'error':'Invalid tracking number.'},status=400)
    try:
        batch_id=request.POST.get('batch_id')
        if batch_id:
            batch=Assignment.objects.select_related('shipper').get(pk=int(batch_id))
            if not batch.assisted_reason: raise DispatchError('Not an assisted batch.')
            shipper=batch.shipper; reason=batch.assisted_reason
        else:
            shipper=Shipper.objects.get(pk=int(request.POST.get('shipper','')),is_active=True,shipper_type='DELIVERY')
            reason=request.POST.get('reason','').strip()
        if not shipper.is_active or shipper.shipper_type!='DELIVERY': raise DispatchError('Shipper is unavailable.')
        if request.POST.get('action')=='remove':
            if not batch_id: raise DispatchError('Select an assisted batch.')
            remove_parcel(shipper,request.user,code,request.POST.get('removal_reason','').strip(),assisted=True,batch_id=int(batch_id)); data={'batch_id':int(batch_id)}
        else: data=add_parcel(shipper,request.user,code,request.FILES.get('photo'),assisted_reason=reason,batch_id=int(batch_id) if batch_id else None,reuse_photo_id=request.POST.get('reuse_photo_id'))
        if data.get('batch_id'): data['redirect']=reverse('shipdispatch:detail',args=[data['batch_id']])
        return JsonResponse({'ok':True,**data})
    except (ValueError,TypeError,Shipper.DoesNotExist,Assignment.DoesNotExist): return JsonResponse({'error':'Invalid shipper or batch.'},status=400)
    except DispatchError as e: return JsonResponse({'error':str(e)},status=400)
    except (IntegrityError,OperationalError): return JsonResponse({'error':'Parcel already reserved or batch changed. Please refresh.'},status=409)

@never_cache
def control_detail(request,pk):
    # DS_PP_BULK_VERIFICATION_V1
    from .pp_verification import independent_detail
    result = independent_detail(request, pk)
    if result is not None:
        return result
    if not control_allowed(request.user): return HttpResponseForbidden('Verification permission required.')
    close_due(); b=get_object_or_404(Assignment,pk=pk); error=''
    if request.method=='POST':
        try:
            a=request.POST.get('action'); code=request.POST.get('code','').strip()
            if a=='verify': verify(pk,request.user)
            elif a=='void': control_scan(pk,request.user,code,request.POST.get('reason','').strip())
            else: control_scan(pk,request.user,code)
            return redirect('shipdispatch:detail',pk=pk)
        except DispatchError as e: error=str(e)
    b.refresh_from_db(); items,expected,scans=comparison(b)
    return render(request,'shipdispatch/detail.html',{'batch':b,'items':[(i,i.order.tracking_no in scans) for i in items],'extra':sorted(scans-expected),'missing':sorted(expected-scans),'scanned':len(scans),'removed':b.items.filter(removed_at__isnull=False).select_related('order','removed_by'),'history':b.control_scans.filter(voided_at__isnull=False),'error':error})

@never_cache
def photo(request,pk):
    p=get_object_or_404(ParcelPhoto,pk=pk); shipper=shipper_of(request.user)
    if not control_allowed(request.user) and not (shipper and (p.assignmentitem_set.filter(assignment__shipper=shipper).exists() or p.return_records.filter(item__assignment__shipper=shipper).exists())): return HttpResponseForbidden()
    return HttpResponse(bytes(p.jpeg),content_type='image/jpeg',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

def manifest(request):
    return JsonResponse({'name':'DS Express Shipper','short_name':'DS Shipper','start_url':'/shipper-app/','scope':'/shipper-app/','display':'standalone','background_color':'#f5f7fb','theme_color':'#08783e','icons':[{'src':f'/static/img/ds-app-icon-{n}.png','sizes':f'{n}x{n}','type':'image/png'} for n in (180,192,512)]},content_type='application/manifest+json')

from .models import DeliveryUpdate, AssignmentItem
from .delivery import submit_update, review_remark
from deliverpp.models import PPDeliveryBatch
from django.db.models import Q, Prefetch

@never_cache
def delivery_list(request):
    # DS_HISTORY_30D_V1
    from .collection_history import history_start
    shipper=shipper_of(request.user)
    if not shipper: return redirect('shipdispatch:login')
    selected_batch=None
    batch_arg=request.GET.get('batch','')
    if batch_arg:
        try: bid=int(batch_arg)
        except (TypeError,ValueError): return HttpResponse('Invalid collection.',status=400)
        selected_batch=get_object_or_404(Assignment,pk=bid,shipper=shipper,verified_at__isnull=False,date__gte=history_start(),date__lte=timezone.localdate())
    items=AssignmentItem.objects.filter(assignment__shipper=shipper,assignment__verified_at__isnull=False,removed_at__isnull=True)
    if selected_batch: items=items.filter(assignment=selected_batch)
    else: items=items.filter(Q(assignment__pp_batch__status='PENDING')|Q(assignment__date=timezone.localdate()))
    items=items.select_related('order','assignment__pp_batch').prefetch_related(Prefetch('delivery_updates',queryset=DeliveryUpdate.objects.defer('jpeg').order_by('-pk'))).order_by('-assignment__opened_at','pk')
    rows=[]
    for item in items:
        pp=item.assignment.pp_batch.items.filter(order_id=item.order_id).first() if item.assignment.pp_batch_id else None
        if not pp: continue
        updates=list(item.delivery_updates.all()); draft=next((u for u in updates if u.kind=='DELIVERED' and not u.voided_at),None)
        final=bool(pp.ticked and pp.cod_cleared_at and item.assignment.pp_batch.status=='DONE' and pp.source_type=='NORMAL')
        active=bool(item.assignment.pp_batch.status=='PENDING' and not pp.delivery_cleared_at and item.order.status=='OUT_FOR_DELIVERY' and item.order.delivery_shipper_id==shipper.pk)
        rows.append((item,draft,updates,final,active))
    error=''
    if request.method=='POST':
        try:
            update=submit_update(shipper,request.user,request.POST.get('code','').strip(),request.POST.get('kind',''),request.POST.get('note',''),request.FILES.get('photo'),assignment_id=selected_batch.pk if selected_batch else None)
            # DS_REPORT_SCAN_THREAD
            if update.kind == DeliveryUpdate.REMARK: return redirect('shipdispatch:support_thread',pk=update.pk)
            if selected_batch: return redirect(reverse('shipdispatch:delivery')+f'?batch={selected_batch.pk}')
            return redirect('shipdispatch:delivery')
        except (DispatchError,IntegrityError) as e: error=str(e) if isinstance(e,DispatchError) else 'Update already exists. Refresh.'
    return render(request,'shipdispatch/delivery.html',{'rows':rows,'error':error,'selected_batch':selected_batch,'batch_can_update':any(row[4] for row in rows)})

@never_cache
def remark_queue(request):
    if not control_allowed(request.user): return HttpResponseForbidden('Verification permission required.')
    error=''
    if request.method=='POST':
        try:
            action=request.POST.get('action')
            if action not in ('approve','reject'): raise DispatchError('Invalid action.')
            review_remark(int(request.POST.get('pk','')),request.user,action=='approve',request.POST.get('reason',''))
            return redirect('shipdispatch:remarks')
        except (ValueError,DeliveryUpdate.DoesNotExist): error='Update not found.'
        except DispatchError as e: error=str(e)
    updates=DeliveryUpdate.objects.select_related('item__order','item__assignment__shipper','report_order','report_shipper','created_by','reviewed_by').defer('jpeg')
    return render(request,'shipdispatch/remarks.html',{'pending':updates.filter(kind='REMARK',review_status='PENDING').order_by('created_at'),'recent':updates.exclude(kind='REMARK',review_status='PENDING').order_by('-created_at')[:100],'error':error})

@never_cache
def delivery_photo(request,pk):
    u=get_object_or_404(DeliveryUpdate.objects.select_related('item__assignment','report_shipper'),pk=pk)
    shipper=shipper_of(request.user)
    if not control_allowed(request.user) and not (shipper and shipper.pk==u.case_shipper.pk): return HttpResponseForbidden()
    if not u.jpeg: return HttpResponse('Local photo expired or unavailable. Authorized staff can find archived proof in the Telegram group.',status=410)
    return HttpResponse(bytes(u.jpeg),content_type='image/jpeg',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
