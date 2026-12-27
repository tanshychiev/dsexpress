from django import forms
from django.db import transaction, OperationalError
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from django.contrib import messages
from masterdata.models import Shipper
from .models import PickupTask
from .views import shipper_of, control_allowed
from .services import DispatchError, normalize_image, unlocked
from accounts.ds_localization import translate_ui

class PickupForm(forms.ModelForm):
    shipper=forms.ModelChoiceField(queryset=Shipper.objects.none())
    class Meta:
        model=PickupTask
        fields=['shipper','shop_name','pickup_address','contact_phone','reference','expected_count','instructions']
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['shipper'].queryset=Shipper.objects.filter(is_active=True,shipper_type='DELIVERY').order_by('name')
        self.fields['expected_count'].min_value=1
    def clean_expected_count(self):
        value=self.cleaned_data.get('expected_count')
        if value is not None and not 1<=value<=100000:
            raise forms.ValidationError('Enter a valid parcel count.')
        return value

def _task_count(value):
    if not value: return None
    try:
        n=int(value)
        if not 1<=n<=100000: raise ValueError
        return n
    except (ValueError,TypeError):
        raise DispatchError('Enter a valid parcel count.')

@never_cache
def control(request):
    if not control_allowed(request.user): return HttpResponseForbidden()
    form=PickupForm(request.POST if request.method=='POST' and request.POST.get('action')=='assign' else None)
    error=''
    if request.method=='POST':
        try:
            unlocked()
            if request.POST.get('action')=='assign':
                if form.is_valid():
                    with transaction.atomic():
                        task=form.save(commit=False);task.assigned_by=request.user;task.save()
                    messages.success(request,translate_ui(request,'Pickup assigned.'))
                    return redirect('shipdispatch:pickup_control')
            elif request.POST.get('action')=='cancel':
                with transaction.atomic():
                    task=get_object_or_404(PickupTask.objects.select_for_update(),pk=request.POST.get('task_id'))
                    note=request.POST.get('cancel_reason','').strip()
                    if not note or len(note)>250: raise DispatchError('Enter a cancellation reason.')
                    if task.status not in (PickupTask.ASSIGNED,PickupTask.ACCEPTED):
                        raise DispatchError('Pickup is already closed.')
                    task.status=PickupTask.CANCELLED;task.cancelled_by=request.user
                    task.cancelled_at=timezone.now();task.cancel_reason=note
                    task.save(update_fields=['status','cancelled_by','cancelled_at','cancel_reason'])
                return redirect('shipdispatch:pickup_control')
            else:
                raise DispatchError('Invalid update type.')
        except (DispatchError,OperationalError,ValueError) as exc:
            error=str(exc) if isinstance(exc,DispatchError) else 'Collection changed. Refresh and try again.'
    history=request.GET.get('history')=='1'
    rows=PickupTask.objects.select_related('shipper','assigned_by','accepted_by','picked_up_by').defer('pickup_photo')
    rows=rows.filter(status__in=[PickupTask.PICKED_UP,PickupTask.CANCELLED])[:200] if history else rows.filter(status__in=[PickupTask.ASSIGNED,PickupTask.ACCEPTED])
    return render(request,'shipdispatch/pickup_control.html',{'form':form,'tasks':rows,'history':history,'error':error})

@never_cache
def rider_tasks(request):
    rider=shipper_of(request.user)
    if not rider: return HttpResponseForbidden()
    error=''
    if request.method=='POST':
        try:
            unlocked()
            with transaction.atomic():
                task=get_object_or_404(PickupTask.objects.select_for_update(),pk=request.POST.get('task_id'),shipper=rider)
                action=request.POST.get('action','')
                if action=='accept':
                    if task.status==PickupTask.ACCEPTED: return redirect('shipdispatch:pickup_tasks')
                    if task.status!=PickupTask.ASSIGNED: raise DispatchError('Pickup is already closed.')
                    task.status=PickupTask.ACCEPTED;task.accepted_at=timezone.now();task.accepted_by=request.user
                    task.save(update_fields=['status','accepted_at','accepted_by'])
                elif action=='pickup':
                    if task.status!=PickupTask.ACCEPTED: raise DispatchError('Confirm the pickup assignment first.')
                    photo=request.FILES.get('photo')
                    if not photo: raise DispatchError('Take a pickup photo.')
                    note=request.POST.get('pickup_note','').strip()
                    if len(note)>500: raise DispatchError('Maximum 500 characters.')
                    task.actual_count=_task_count(request.POST.get('actual_count',''))
                    task.pickup_photo=normalize_image(photo);task.pickup_note=note
                    task.status=PickupTask.PICKED_UP;task.picked_up_at=timezone.now();task.picked_up_by=request.user
                    task.save(update_fields=['actual_count','pickup_photo','pickup_note','status','picked_up_at','picked_up_by'])
                else: raise DispatchError('Invalid update type.')
            if action=='pickup':
                return redirect(reverse('shipdispatch:pickup_tasks')+'?history=1')
            return redirect('shipdispatch:pickup_tasks')
        except (DispatchError,OperationalError,ValueError) as exc:
            error=str(exc) if isinstance(exc,DispatchError) else 'Collection changed. Refresh and try again.'
    history=request.GET.get('history')=='1'
    rows=PickupTask.objects.filter(shipper=rider).defer('pickup_photo')
    rows=rows.filter(status__in=[PickupTask.PICKED_UP,PickupTask.CANCELLED])[:100] if history else rows.filter(status__in=[PickupTask.ASSIGNED,PickupTask.ACCEPTED])
    return render(request,'shipdispatch/pickup_tasks.html',{'tasks':rows,'history':history,'error':error})

@never_cache
@require_GET
def photo(request,pk):
    rider=shipper_of(request.user)
    if not rider and not control_allowed(request.user):return HttpResponseForbidden()
    rows=PickupTask.objects.all()
    if not control_allowed(request.user): rows=rows.filter(shipper=rider)
    task=get_object_or_404(rows,pk=pk,status=PickupTask.PICKED_UP)
    if not task.pickup_photo: return HttpResponse(status=404)
    return HttpResponse(bytes(task.pickup_photo),content_type='image/jpeg',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
