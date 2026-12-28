from django.db import transaction, IntegrityError, OperationalError
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponseForbidden, JsonResponse
from django.db.models import Max
from accounts.ds_localization import translate_ui
from django.contrib import messages
from deliverpp import views as pp
from orders.models import Order
from .models import Assignment
from .services import close_due, comparison, control_scan, verify, DispatchError


def return_preview(code):
    RB, _, RL, RLI = pp.get_return_models()
    parts = pp._ret_parts(code)
    prefix, master, label = parts
    # Resolve with the same return-label helpers as Scan PP; never change return orders.
    ok, why, rb = pp._return_master_exists(RB, master)
    labels = ([code] if label else pp._expand_master_to_label_codes(RL, prefix, master)) if rb else []
    rows = []
    for lc in labels:
        _, mid, lid = pp._ret_parts(lc)
        found, reason, lb = pp._return_label_exists(RL, mid, lid)
        if not found:
            rows.append(dict(code=lc, why=reason)); continue
        _, _, orders, _ = pp._get_orders_from_return_label_code(lc, RLI)
        rows.append(dict(code=lc, created_at=rb.created_at, shop=lb.shop_name,
                         address=lb.ship_to_address, phone=lb.ship_to_phone,
                         total_pc=len(orders), cod=pp._get_return_label_cod(lb),
                         why=why if not ok else 'Not assigned as a return group by this shipper'))
    if not rows:
        rows.append(dict(code=code, why=why if not ok else 'No labels in this master'))
    return dict(code=code, rows=rows)


def verification_revision(batch):
    """Revision for the *real* shared office batch, including rider changes.
    Microsecond timestamps fit within JavaScript's exact integer range.
    Rows are retained on correction (voided/removed), so revisions advance.
    """
    scans=batch.control_scans.aggregate(scanned=Max('scanned_at'), voided=Max('voided_at'))
    items=batch.items.aggregate(added=Max('added_at'), removed=Max('removed_at'))
    stamps=[batch.opened_at,batch.closed_at,batch.verified_at,*scans.values(),*items.values()]
    return max(int(t.timestamp()*1_000_000) for t in stamps if t is not None)


def independent_detail(request, pk):
    from .views import control_allowed
    if not control_allowed(request.user):
        return HttpResponseForbidden('Verification permission required.')
    close_due()
    batch = get_object_or_404(Assignment.objects.select_related('shipper'), pk=pk)
    if batch.assisted_reason:
        if request.GET.get('live_scan_state')=='1' or request.headers.get('X-DS-Live-Scan')=='1':
            return JsonResponse({'ok':False,'message':translate_ui(request,'Independent verification is not available for this batch.')},status=400)
        return None
    ajax=request.headers.get('X-DS-Live-Scan')=='1'
    request.live_scan_revision=verification_revision(batch)
    if request.method=='GET' and request.GET.get('live_scan_state')=='1':
        return JsonResponse({'ok':True,'revision':request.live_scan_revision,'closed':bool(batch.verified_at)})
    error = ''
    scan_value = ''
    if request.method == 'POST':
        action = request.POST.get('action', '')
        try:
            if ajax and action!='scan_add':
                raise DispatchError('Only scan additions are accepted from the scanner.')
            with transaction.atomic():
                locked=Assignment.objects.select_for_update().get(pk=pk)
                if locked.verified_at:
                    raise DispatchError('Already verified.')
                if action in ('scan_add', 'scan'):
                    scan_value = request.POST.get('scan_codes', request.POST.get('code', ''))
                    if len(scan_value) > 55000:
                        raise DispatchError('Too many codes. Scan up to 500 at a time.')
                    codes = list(dict.fromkeys(pp._normalize_ret_code(c) or c for c in pp._parse_lines(scan_value)))
                    if not codes or len(codes) > 500 or any(len(c) > 50 for c in codes):
                        raise DispatchError('Enter 1–500 valid codes (max 50 characters each).')
                    before=locked.control_scans.filter(voided_at__isnull=True).count()
                    for code in codes:
                        control_scan(pk, request.user, code)
                    after=locked.control_scans.filter(voided_at__isnull=True).count()
                    if ajax:
                        feedback = ''
                        if request.headers.get('X-DS-Phone-Scan') == '1' and len(codes) == 1:
                            if not locked.items.filter(removed_at__isnull=True, order__tracking_no=codes[0]).exists():
                                feedback = translate_ui(request, 'Extra scan')
                        return JsonResponse({'ok':True,'revision':verification_revision(locked),'added':max(0,after-before),'review_error':feedback})
                    messages.success(request, f'{len(codes)} unique scan code(s) processed. Repeated scans are counted once.')
                elif action in ('remove_scan', 'void', 'scan_clear','verify','confirm_create'):
                    try:
                        expected_revision=int(request.POST.get('live_scan_revision',''))
                    except (TypeError,ValueError):
                        raise DispatchError('Refresh the page and review scans before continuing.')
                    if expected_revision!=verification_revision(locked):
                        raise DispatchError('The scan list changed on another device. Review the latest list and try again.')
                    if action in ('verify','confirm_create'):
                        verify(pk, request.user)
                        messages.success(request, 'Verification completed.')
                    else:
                        reason = request.POST.get('reason', '').strip()
                        if not reason or len(reason) > 250:
                            raise DispatchError('A correction reason is required (max 250 characters).')
                        codes = list(locked.control_scans.filter(voided_at__isnull=True).values_list('code', flat=True)) if action == 'scan_clear' else [request.POST.get('code', '').strip()]
                        for code in codes:
                            control_scan(pk, request.user, code, reason)
                        messages.success(request, 'Control scan correction saved to audit history.')
                else:
                    raise DispatchError('Unknown verification action.')
            return redirect('shipdispatch:detail', pk=pk)
        except DispatchError as exc:
            error = str(exc)
            if ajax:return JsonResponse({'ok':False,'message':translate_ui(request,error)},status=400)
        except (IntegrityError, OperationalError):
            error = 'Scan conflict. Refresh and try again.'
            if ajax:return JsonResponse({'ok':False,'message':translate_ui(request,error)},status=409)
    batch.refresh_from_db()
    # Capture revision before building the preview: a concurrent later change
    # forces the next poll to refresh and stale finalization is rejected.
    request.live_scan_revision=verification_revision(batch)
    items, expected, scans = comparison(batch)
    missing = expected - scans
    extra = scans - expected
    normal_extra = {code for code in extra if not pp._normalize_ret_code(code)}
    lookup = {o.tracking_no: o for o in Order.objects.filter(tracking_no__in=normal_extra).select_related('seller')}
    rows = [dict(code=i.order.tracking_no, order=i.order, photo_id=i.photo_id,
                 scanned=i.order.tracking_no in scans, status='Matched' if i.order.tracking_no in scans else 'Missing',
                 ok=i.order.tracking_no in scans) for i in items]
    rows += [dict(code=c, order=lookup.get(c), scanned=True, status='Extra scan' if c in lookup else 'Not found', ok=False) for c in sorted(normal_extra)]
    returns = [return_preview(c) for c in sorted(extra) if pp._normalize_ret_code(c)]
    return render(request, 'shipdispatch/pp_verify.html', dict(
        batch=batch, rows=rows, returns=returns, expected_count=len(expected), scan_count=len(scans),
        matched_count=len(expected & scans), missing_count=len(missing), extra_count=len(extra),
        can_verify=bool(batch.closed_at and not missing and not extra and not batch.verified_at),
        error=error, scan_value=scan_value, history=batch.control_scans.filter(voided_at__isnull=False).select_related('voided_by'),
        removed=batch.items.filter(removed_at__isnull=False).select_related('order','removed_by')))
