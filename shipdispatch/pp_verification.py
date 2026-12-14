from django.db import transaction, IntegrityError, OperationalError
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponseForbidden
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


def independent_detail(request, pk):
    from .views import control_allowed
    if not control_allowed(request.user):
        return HttpResponseForbidden('Verification permission required.')
    close_due()
    batch = get_object_or_404(Assignment.objects.select_related('shipper'), pk=pk)
    if batch.assisted_reason:
        return None  # Preserve existing assisted flow, including mandatory photo and reason.
    error = ''
    scan_value = ''
    if request.method == 'POST':
        action = request.POST.get('action', '')
        try:
            if action in ('scan_add', 'scan'):
                scan_value = request.POST.get('scan_codes', request.POST.get('code', ''))
                if len(scan_value) > 55000:
                    raise DispatchError('Too many codes. Scan up to 500 at a time.')
                codes = list(dict.fromkeys(pp._normalize_ret_code(c) or c for c in pp._parse_lines(scan_value)))
                if not codes or len(codes) > 500 or any(len(c) > 50 for c in codes):
                    raise DispatchError('Enter 1–500 valid codes (max 50 characters each).')
                with transaction.atomic():
                    for code in codes:
                        control_scan(pk, request.user, code)
                messages.success(request, f'{len(codes)} unique scan code(s) processed. Repeated scans are counted once.')
            elif action in ('remove_scan', 'void', 'scan_clear'):
                reason = request.POST.get('reason', '').strip()
                if not reason or len(reason) > 250:
                    raise DispatchError('A correction reason is required (max 250 characters).')
                with transaction.atomic():
                    locked = Assignment.objects.select_for_update().get(pk=pk)
                    codes = list(locked.control_scans.filter(voided_at__isnull=True).values_list('code', flat=True)) if action == 'scan_clear' else [request.POST.get('code', '').strip()]
                    for code in codes:
                        control_scan(pk, request.user, code, reason)
                messages.success(request, 'Control scan correction saved to audit history.')
            elif action in ('verify', 'confirm_create'):
                verify(pk, request.user)
                messages.success(request, 'Verification completed.')
            else:
                raise DispatchError('Unknown verification action.')
            return redirect('shipdispatch:detail', pk=pk)
        except DispatchError as exc:
            error = str(exc)
        except (IntegrityError, OperationalError):
            error = 'Scan conflict. Refresh and try again.'
    batch.refresh_from_db()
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
