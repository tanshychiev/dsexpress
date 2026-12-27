from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlencode
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, OperationalError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from .cod_reconciliation import (state,today,claims,allocation_map,snapshot,aliases,free_alerts,suggestions,
                                 local_bounds,import_notifications,allocate,release,shipper_names,payer_owners,combined_pairs,lock,pending_assignments,LATE_DAYS,ZERO)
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
    status=str(data.get("status","Exceptions")).strip()
    if status not in ("","Exceptions","Needs attention","Matched","Amount match","Review","Pending","Overdue","Partial","Changed","Overpaid","History unavailable"):status="Exceptions"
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
                with transaction.atomic():
                    lock()
                    new,duplicate,rejected=import_notifications(raw,observed,config.merchant,user=request.user)
                messages.success(request,f"Imported {new}; duplicates {duplicate}; rejected or unsupported {rejected}. Historical source retained for audit; eligible alerts can be matched automatically when enabled.")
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
                allocate(key,ids,user=request.user,reason=request.POST.get("reason",""),remember=request.POST.get("remember")=="1",allow_overpayment=request.POST.get("allow_overpayment")=="1")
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
    rows=[]; config=state(); now=timezone.now(); index=aliases(); names=shipper_names()
    report_claims=claims(start,end,config.grace_hours)
    visible_alerts=free_alerts(local_bounds(start)[0],min(now,local_bounds(end+timedelta(days=9))[1]))
    owner_map={a.pk:payer_owners(a,index,names) for a in visible_alerts}
    # Include other assignments outside the selected dates when deciding whether
    # a late receipt is genuinely a candidate for this report.
    competing=claims(start-timedelta(days=LATE_DAYS),min(today(),end+timedelta(days=LATE_DAYS)),config.grace_hours)
    open_assignments=pending_assignments(local_bounds(start)[0],now)
    totals={c:dict(currency=c,expected=ZERO,matched=ZERO,remaining=ZERO,overpaid=ZERO) for c in ("USD","KHR")}
    counts=dict(all=0,attention=0,overdue=0,missing=0,review=0,pending=0,matched=0,overpaid=0,history=0)
    missing_rows=[];error_rows=[];history_rows=[];detail_rows=[]
    missing_totals={"USD":ZERO,"KHR":ZERO};overpayment_totals={"USD":ZERO,"KHR":ZERO};history_totals={"USD":ZERO,"KHR":ZERO}
    # An intentional manual release is an exception even during the grace window.
    paused=set(CODAllocation.objects.filter(active=False,released_at__isnull=False,report_date__range=(start,end))
               .values_list("shipper_id","report_date","shift","currency"))
    for c in report_claims:
        if q and q.casefold() not in c.shipper_name.casefold():continue
        current,stale,matched,remaining=snapshot(c,grouped.get(c.key,[]))
        pairs,combined_ids,overflow=combined_pairs(c,remaining,visible_alerts,owner_map) if remaining and not stale else ([],set(),False)
        candidates=suggestions(c,remaining,visible_alerts,index,names,combined_ids,competing,open_assignments) if remaining and not stale else []
        excess=max(ZERO,matched-c.amount)
        overdue=remaining>0 and now>c.deadline
        amount_only=any(a.method=="amount" for a in current)
        done=remaining==0 and not stale and not excess
        attention=not done
        released=bool(remaining and c.key in paused)
        needs_review=bool(stale or candidates or released or excess or overflow)
        coverage=bool(config.first_connected_at and c.assigned_at>=config.first_connected_at)
        history_gap=overdue and not needs_review and not coverage
        missing=overdue and not needs_review and coverage
        exception=missing or needs_review or history_gap
        waiting=attention and not overdue and not needs_review
        status_text=("Changed" if stale else "Overpaid" if excess else ("Amount match" if amount_only else "Matched") if done else
                     "Review" if needs_review else "History unavailable" if history_gap else "Overdue" if overdue else "Partial" if matched else "Pending")
        counts["all"]+=1;counts["attention"]+=attention;counts["overdue"]+=overdue and (coverage or needs_review);counts["missing"]+=missing;counts["history"]+=history_gap
        counts["review"]+=needs_review;counts["pending"]+=waiting;counts["matched"]+=done;counts["overpaid"]+=bool(excess)
        overpayment_totals[c.currency]+=excess
        t=totals[c.currency];t["expected"]+=c.amount;t["matched"]+=matched;t["remaining"]+=remaining;t["overpaid"]+=excess
        late=any(a.alert.paid_at>c.deadline for a in current)
        row=dict(claim=c,matches=current,stale=stale,matched=matched,remaining=remaining,excess=excess,status=status_text,
                 overdue=overdue and (coverage or needs_review),late=late,released=released,history_gap=history_gap,combined_options=pairs[:4],combined_overflow=overflow,
                 candidates=[dict(alert=a,known=known,exact=exact,combined=a.pk in combined_ids,over=a.amount>remaining) for a,known,exact in candidates[:12]],
                 candidate_count=len(candidates),coverage=coverage)
        if missing:
            missing_rows.append(row);missing_totals[c.currency]+=remaining
        if history_gap:
            history_rows.append(row);history_totals[c.currency]+=remaining
        if needs_review:error_rows.append(row)
        include=(status=="" or (status=="Exceptions" and exception) or (status=="Needs attention" and attention) or
                 (status=="Overdue" and row["overdue"]) or (status=="Review" and needs_review) or
                 (status=="Pending" and waiting) or (status=="Matched" and done) or
                 (status in ("Amount match","Partial","Changed","Overpaid","History unavailable") and status==status_text))
        if include:rows.append(row)
        # The normal screen has no completed/pending rows outside the disclosure.
        if (status=="Exceptions" and not exception) or (status!="Exceptions" and include):detail_rows.append(row)
    missing_rows.sort(key=lambda row:row["claim"].deadline)
    history_rows.sort(key=lambda row:row["claim"].deadline)
    error_rows.sort(key=lambda row:(not row["overdue"],row["claim"].deadline))
    tabs=[]
    for value,label,key in (("Matched","Matched","matched"),("Pending","Waiting","pending"),("","All payments","all")):
        tabs.append(dict(value=value,label=label,count=counts[key],active=status==value,
                         url="?"+urlencode(dict(date_from=start,date_to=end,q=q,status=value))+"#payment-details"))
    # Active matches whose Clear COD was reopened/deleted or moved out of the
    # original day/shift remain locked; they require an explicit release.
    current_keys={c.key for c in report_claims}
    orphaned=[a for k,items in grouped.items() if start<=k[1]<=end and k not in current_keys for a in items if not q or q.casefold() in a.shipper.name.casefold()]
    flagged=CODBankAlert.objects.filter(needs_review=True,paid_at__gte=local_bounds(start)[0],paid_at__lte=local_bounds(end+timedelta(days=9))[1])
    counts["error_items"]=counts["review"]+len(orphaned)+flagged.count()
    polling=bool(config.last_poll_at and now-config.last_poll_at<timedelta(minutes=5) and not config.last_error)
    connected=bool(polling and config.last_received_at and now-config.last_received_at<timedelta(hours=24))
    return render(request,"reports/cod_transfer_reconciliation.html",dict(
        rows=rows,missing_rows=missing_rows,error_rows=error_rows,history_rows=history_rows,history_totals=history_totals,detail_rows=detail_rows,missing_totals=missing_totals,overpayment_totals=overpayment_totals,details_open=status!="Exceptions",totals=totals.values(),date_from=start.isoformat(),date_to=end.isoformat(),q=q,status=status,
        statuses=["Needs attention","Matched","Amount match","Review","Pending","Overdue","Partial","Changed"],config=config,connected=connected,polling=polling,tabs=tabs,counts=counts,
        can_review=can_review,can_release=can_release,can_import=can_import,
        can_alias=can(request.user,"change_codpayeralias"),orphaned=orphaned,
        unallocated=visible_alerts[:100],unallocated_count=len(visible_alerts),
        flagged_alerts=flagged[:100],
        active_aliases=CODPayerAlias.objects.filter(active=True).select_related("shipper").order_by("shipper__name")[:100],
        reference_date=today().isoformat()))
