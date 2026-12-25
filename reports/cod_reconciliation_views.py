from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlencode
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, OperationalError
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from .cod_reconciliation import (state,today,claims,allocation_map,snapshot,aliases,free_alerts,suggestions,
                                 local_bounds,import_notifications,allocate,release,ZERO)
from .models import CODBankAlert,CODAllocation,CODPayerAlias

def can(user,permission):
    return user.is_authenticated and user.is_staff and (user.is_superuser or user.has_perm("reports."+permission))

def filters(data):
    end=today()
    start=end-timedelta(days=6)
    try:
        start=date.fromisoformat(data.get("date_from","")) if data.get("date_from") else start
        end=date.fromisoformat(data.get("date_to","")) if data.get("date_to") else end
    except ValueError:
        start,end=today()-timedelta(days=6),today()
    end=min(end,today())
    start=min(start,end)
    start=max(start,end-timedelta(days=30))
    query=str(data.get("q","")).strip()[:100]
    status=str(data.get("status","")).strip()
    if status not in ("","Matched","Amount match","Review","Pending","Overdue","Partial","Changed"):status=""
    return start,end,query,status

def back(start,end,q="",status=""):
    return redirect(reverse("cod_transfer_reconciliation")+"?"+urlencode(dict(date_from=start,date_to=end,q=q,status=status)))

@login_required
def cod_transfer_reconciliation(request):
    if not can(request.user,"view_codbankalert"):return HttpResponseForbidden()
    config=state()
    start,end,q,status=filters(request.POST if request.method=="POST" else request.GET)
    can_review=can(request.user,"add_codallocation")
    can_release=can(request.user,"change_codallocation")
    can_import=can(request.user,"add_codbankalert")
    if request.method=="POST":
        action=request.POST.get("action")
        try:
            if action=="import":
                if not can_import:return HttpResponseForbidden()
                raw=request.POST.get("alerts","")
                if not raw.strip() or len(raw)>200000:raise ValueError("Paste bank alert messages (maximum 200,000 characters).")
                ref=date.fromisoformat(request.POST.get("reference_date",""))
                if ref>today():raise ValueError("Reference date cannot be in the future.")
                # Date is used only to resolve missing year in the notification.
                observed=min(local_bounds(ref)[1]-timedelta(seconds=1),timezone.now())
                new,duplicate,rejected=import_notifications(raw,observed,config.merchant,user=request.user)
                messages.success(request,f"Imported {new}; duplicates {duplicate}; rejected or unsupported {rejected}. Manual imports require staff review.")
            elif action=="approve":
                if not can_review:return HttpResponseForbidden()
                key=(int(request.POST["shipper_id"]),date.fromisoformat(request.POST["report_date"]),request.POST["shift"],request.POST["currency"])
                if key[2] not in ("morning","afternoon") or key[3] not in ("USD","KHR"):raise ValueError("Invalid report row.")
                ids=[int(x) for x in request.POST.getlist("alert_ids")]
                txn=request.POST.get("transaction_id","").strip()
                if txn:
                    candidate=CODBankAlert.objects.filter(transaction_id=txn).first()
                    if not candidate:raise ValueError("Transaction ID was not found.")
                    if candidate.pk not in ids:ids.append(candidate.pk)
                allocate(key,ids,user=request.user,reason=request.POST.get("reason",""),remember=request.POST.get("remember")=="1")
                messages.success(request,"Transfer matched. Original Clear COD record was not changed.")
            elif action=="release":
                if not can_release:return HttpResponseForbidden()
                release(int(request.POST["allocation_id"]),request.user,request.POST.get("reason",""))
                messages.success(request,"Match released for review.")
            elif action=="revoke_alias":
                if not can(request.user,"change_codpayeralias"):return HttpResponseForbidden()
                CODPayerAlias.objects.filter(pk=int(request.POST["alias_id"]),active=True).update(active=False)
                messages.success(request,"Payer alias disabled for future automatic matches.")
            else:raise ValueError("Unknown action.")
        except (ValueError,KeyError,IntegrityError,OperationalError) as exc:
            # Do not return raw database errors or confidential values.
            msg=str(exc) if isinstance(exc,ValueError) else "Another review changed the record. Refresh and try again."
            messages.error(request,msg)
        return back(start,end,q,status)
    grouped=allocation_map(start,end)
    rows=[]; config=state(); now=timezone.now(); index=aliases()
    report_claims=claims(start,end,config.grace_hours)
    visible_alerts=free_alerts(local_bounds(start)[0],min(now,local_bounds(end+timedelta(days=9))[1]))
    totals={c:dict(currency=c,expected=ZERO,matched=ZERO,remaining=ZERO) for c in ("USD","KHR")}
    for c in report_claims:
        if q and q.casefold() not in c.shipper_name.casefold():continue
        current,stale,matched,remaining=snapshot(c,grouped.get(c.key,[]))
        candidates=suggestions(c,remaining,visible_alerts,index) if remaining and not stale else []
        overdue=remaining>0 and now>c.deadline
        amount_only=any(a.method=="amount" for a in current)
        status_text=("Changed" if stale else ("Amount match" if amount_only else "Matched") if remaining==0 else "Overdue" if overdue else
                     "Review" if candidates else "Partial" if matched else "Pending")
        if status and status!=status_text:continue
        late=any(a.alert.paid_at>c.deadline for a in current)
        t=totals[c.currency];t["expected"]+=c.amount;t["matched"]+=matched;t["remaining"]+=remaining
        rows.append(dict(claim=c,matches=current,stale=stale,matched=matched,remaining=remaining,status=status_text,
                         overdue=overdue,late=late,candidates=[dict(alert=a,known=known,exact=exact) for a,known,exact in candidates[:12]],
                         candidate_count=len(candidates),coverage=bool(config.first_connected_at and c.assigned_at>=config.first_connected_at)))
    # Active matches whose Clear COD was reopened/deleted or moved out of the
    # original day/shift remain locked; they require an explicit release.
    current_keys={c.key for c in report_claims}
    orphaned=[a for k,items in grouped.items() if start<=k[1]<=end and k not in current_keys for a in items]
    connected=bool(config.last_poll_at and now-config.last_poll_at<timedelta(minutes=5) and config.last_received_at and now-config.last_received_at<timedelta(hours=24) and not config.last_error)
    return render(request,"reports/cod_transfer_reconciliation.html",dict(
        rows=rows,totals=totals.values(),date_from=start.isoformat(),date_to=end.isoformat(),q=q,status=status,
        statuses=["Matched","Amount match","Review","Pending","Overdue","Partial","Changed"],config=config,connected=connected,
        can_review=can_review,can_release=can_release,can_import=can_import,
        can_alias=can(request.user,"change_codpayeralias"),orphaned=orphaned,
        unallocated=visible_alerts[:100],unallocated_count=len(visible_alerts),
        flagged_alerts=CODBankAlert.objects.filter(needs_review=True,paid_at__gte=local_bounds(start)[0],paid_at__lte=local_bounds(end+timedelta(days=9))[1])[:100],
        active_aliases=CODPayerAlias.objects.filter(active=True).select_related("shipper").order_by("shipper__name")[:100],
        reference_date=today().isoformat()))
