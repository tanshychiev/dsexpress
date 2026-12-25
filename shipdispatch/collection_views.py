"""Per-collection route preferences; no official shipment or COD status is changed."""
import json
from django.db import transaction, IntegrityError, OperationalError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from accounts.ds_localization import translate_ui
from .views import shipper_of
from .models import Assignment, AssignmentItem
from .collection_history import history_start


@never_cache
@require_POST
def reorder(request):
    def error(message,status=400):
        return JsonResponse({'ok':False,'error':translate_ui(request,message)},status=status)
    shipper=shipper_of(request.user)
    if not shipper: return error('Shipper access required.',403)
    try:
        values=json.loads(request.body)
        batch=values['batch_id']; ids=values['item_ids']
        if type(batch) is not int or not isinstance(ids,list) or any(type(i) is not int or i<=0 for i in ids) or len(set(ids))!=len(ids):
            raise ValueError
    except (ValueError,TypeError,KeyError,UnicodeDecodeError):
        return error('Invalid delivery order.')
    try:
        with transaction.atomic():
            a=Assignment.objects.select_for_update().filter(pk=batch,shipper=shipper,date__gte=history_start(),date__lte=timezone.localdate()).first()
            if not a: return error('Invalid collection.',404)
            items={i.pk:i for i in AssignmentItem.objects.select_for_update().filter(assignment=a,removed_at__isnull=True)}
            if set(ids)!=set(items): return error('Collection changed. Refresh and try again.',409)
            for pos,pk in enumerate(ids,1): items[pk].route_position=pos
            AssignmentItem.objects.bulk_update(list(items.values()),['route_position'])
        return JsonResponse({'ok':True,'message':translate_ui(request,'Delivery order saved.')})
    except (IntegrityError,OperationalError):
        return error('Collection changed. Refresh and try again.',409)
