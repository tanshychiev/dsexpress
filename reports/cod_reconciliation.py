from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import hashlib
import json
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from deliverpp.models import ClearPPCOD
from masterdata.models import Shipper
from .cod_alert_parser import LOCAL, normal, payer_key, parse_alerts
from .models import CODBankAlert, CODAllocation, CODPayerAlias, CODReconState

ZERO = Decimal("0")
LOOKBACK_DAYS = 30
LATE_DAYS = 7
def state():
    return CODReconState.objects.get_or_create(pk=1)[0]

def lock():
    # First write serializes allocation on both SQLite and PostgreSQL.
    CODReconState.objects.filter(pk=1).update(revision=F("revision")+1)

def today():
    return timezone.now().astimezone(LOCAL).date()

def local_bounds(day):
    return datetime.combine(day,time.min,tzinfo=LOCAL), datetime.combine(day+timedelta(days=1),time.min,tzinfo=LOCAL)

@dataclass
class Claim:
    shipper_id:int
    shipper_name:str
    day:date
    shift:str
    currency:str
    amount:Decimal
    assigned_at:datetime
    finalized_at:datetime
    deadline:datetime
    fingerprint:str
    batch_codes:list
    @property
    def key(self): return (self.shipper_id,self.day,self.shift,self.currency)

def claims(start,end,grace_hours=12):
    left=local_bounds(start)[0]; right=local_bounds(end)[1]
    groups=defaultdict(list)
    qs=(ClearPPCOD.objects.filter(finalized_at__isnull=False,batch__assigned_at__gte=left,batch__assigned_at__lt=right,
                                 batch__shipper__isnull=False).filter(Q(aba_usd__gt=0)|Q(aba_khr__gt=0))
        .select_related("batch","batch__shipper").order_by("pk"))
    for c in qs:
        assigned=c.batch.assigned_at.astimezone(LOCAL)
        shift="morning" if assigned.hour<12 else "afternoon"
        for currency,amount in [("USD",Decimal(c.aba_usd)),("KHR",Decimal(c.aba_khr))]:
            if amount>0:
                groups[c.batch.shipper_id,assigned.date(),shift,currency].append((c,amount))
    out=[]
    for (sid,day,shift,cur),parts in groups.items():
        first=min(c.batch.assigned_at for c,_ in parts)
        final=max(c.finalized_at for c,_ in parts)
        fingerprint=hashlib.sha256(json.dumps([sid,day.isoformat(),shift,cur,[(c.pk,str(a),c.finalized_at.isoformat(),c.batch.assigned_at.isoformat()) for c,a in parts]]).encode()).hexdigest()
        out.append(Claim(sid,parts[0][0].batch.shipper.name,day,shift,cur,sum((a for _,a in parts),ZERO),
                         first,final,final+timedelta(hours=grace_hours),fingerprint,[c.batch.code for c,_ in parts]))
    return sorted(out,key=lambda c:(c.day,c.shift,c.shipper_name.casefold(),c.currency),reverse=True)

def allocation_map(start=None,end=None):
    grouped=defaultdict(list)
    qs=CODAllocation.objects.filter(active=True)
    if start is not None:qs=qs.filter(report_date__gte=start)
    if end is not None:qs=qs.filter(report_date__lte=end)
    for a in qs.select_related("alert","shipper"):
        grouped[a.shipper_id,a.report_date,a.shift,a.currency].append(a)
    return grouped

def snapshot(claim, group):
    active=[a for a in group if a.fingerprint==claim.fingerprint and not a.alert.needs_review]
    stale=[a for a in group if a.fingerprint!=claim.fingerprint or a.alert.needs_review]
    matched=sum((a.alert.amount for a in active),ZERO)
    return active,stale,matched,max(ZERO,claim.amount-matched)

def eligible(claim,alert):
    # Date/shift follows original assignment; transfer may be made later.
    return (alert.currency==claim.currency and claim.assigned_at<=alert.paid_at<=claim.deadline+timedelta(days=LATE_DAYS))

def aliases():
    index=defaultdict(set)
    for a in CODPayerAlias.objects.filter(active=True):
        index[a.payer_key].add(a.shipper_id)
    return index

def recognized(claim,alert,index):
    key=payer_key(alert.payer_name,alert.account_suffix,alert.route)
    linked=index.get(key,set())
    if linked:
        return linked=={claim.shipper_id}
    return normal(claim.shipper_name)==normal(alert.payer_name)

def shipper_names():
    index=defaultdict(set)
    for sid,name in Shipper.objects.filter(is_active=True).values_list("pk","name"):
        index[normal(name)].add(sid)
    return index

def auto_allowed(claim,alert,index,names):
    if alert.source!="telegram" or alert.needs_review or not eligible(claim,alert):
        return False
    known_alias=index.get(payer_key(alert.payer_name,alert.account_suffix,alert.route),set())
    if known_alias:
        # A payer account already approved for a different shipper is a
        # conflict, not an anonymous amount-only candidate.
        return known_alias=={claim.shipper_id}
    direct=names.get(normal(alert.payer_name),set())
    if direct:
        return direct=={claim.shipper_id}
    # Owner approved unique exact-amount suggestions. Late, unknown-payer
    # deposits remain manual: the chance of unrelated deposits rises over time.
    return alert.paid_at<=claim.deadline

def free_alerts(start,end,currency=None,amount=None):
    # Only unallocated incoming alerts; never reuse another shipper's receipt.
    qs=CODBankAlert.objects.filter(paid_at__gte=start,paid_at__lte=end,needs_review=False).exclude(allocations__active=True)
    if currency is not None:qs=qs.filter(currency=currency)
    if amount is not None:qs=qs.filter(amount=amount)
    return list(qs.order_by("paid_at","pk"))

def suggestions(claim,remaining,alerts,index):
    candidates=[]
    for alert in alerts:
        if not eligible(claim,alert) or alert.amount>remaining: continue
        known=recognized(claim,alert,index)
        exact=alert.amount==remaining
        if not exact and not known:continue
        candidates.append((alert,known,exact))
    candidates.sort(key=lambda x:(not x[2],not x[1],abs((x[0].paid_at-claim.finalized_at).total_seconds()),x[0].pk))
    return candidates

def import_notifications(text,observed_at,merchant,source="manual",user=None,chat="",sender="",message=""):
    parsed,rejected=parse_alerts(text,observed_at,merchant)
    new=duplicate=0
    for fields in parsed:
        defaults={**fields,"source":source,"imported_by":user,"telegram_chat":chat,"telegram_sender":sender,"telegram_message":message}
        defaults.pop("transaction_id")
        obj,created=CODBankAlert.objects.get_or_create(transaction_id=fields["transaction_id"],defaults=defaults)
        if created:new+=1;continue
        immutable=("currency","amount","paid_at","account_suffix")
        if any(getattr(obj,k)!=fields[k] for k in immutable) or any(normal(getattr(obj,k))!=normal(fields[k]) for k in ("payer_name","route","merchant")):
            if source=="telegram":
                CODBankAlert.objects.filter(pk=obj.pk).update(needs_review=True,conflict_reason="Conflicting notification with same transaction ID")
            rejected+=1;continue
        duplicate+=1
        if source=="telegram" and obj.source=="manual":
            # Official source corroborates the previously pasted notification.
            CODBankAlert.objects.filter(pk=obj.pk,source="manual").update(source="telegram",telegram_chat=chat,telegram_sender=sender,telegram_message=message)
    return new,duplicate,rejected

def allocate(key,ids,user=None,reason="",remember=False,automatic=False):
    if not ids or len(ids)>20 or len(set(ids))!=len(ids):
        raise ValueError("Choose one or more distinct transfers (max 20).")
    st=state()
    sid,day,shift,cur=key
    with transaction.atomic():
        lock()
        current=next((c for c in claims(day,day,st.grace_hours) if c.key==key),None)
        if not current:raise ValueError("Clear COD is no longer finalized or the amount changed.")
        groups=allocation_map(today()-timedelta(days=LOOKBACK_DAYS),today()) if automatic else allocation_map(day,day)
        _,stale,matched,remaining=snapshot(current,groups.get(key,[]))
        if stale:raise ValueError("Clear COD changed. Release the old matching evidence and review again.")
        selected=list(CODBankAlert.objects.filter(pk__in=ids,needs_review=False).exclude(allocations__active=True))
        if len(selected)!=len(ids):raise ValueError("A transfer was already matched. Refresh and review.")
        if any(not eligible(current,a) for a in selected):raise ValueError("Transfer currency or date is outside this report's matching window.")
        total=sum((a.amount for a in selected),ZERO)
        if total>remaining or total<=0:raise ValueError("Selected transfers exceed the remaining amount or are invalid.")
        index=aliases()
        if automatic:
            names=shipper_names()
            if not st.first_connected_at or current.assigned_at<st.first_connected_at:
                raise ValueError("Report predates live feed coverage; staff review is required.")
            if user is not None or len(selected)!=1 or total!=remaining or not all(auto_allowed(current,a,index,names) for a in selected):
                raise ValueError("Automatic matching requires one exact eligible official alert.")
            a=selected[0]
            # Recheck uniqueness inside the serialized write transaction.
            all_claims=claims(today()-timedelta(days=LOOKBACK_DAYS),today(),st.grace_hours)
            competitors=[]
            for c in all_claims:
                _,stale_c,_,rem=snapshot(c,groups.get(c.key,[]))
                if not stale_c and rem==a.amount and auto_allowed(c,a,index,names):
                    competitors.append(c.key)
            exact=[x for x in free_alerts(current.assigned_at,timezone.now(),current.currency,remaining) if x.amount==remaining and auto_allowed(current,x,index,names)]
            if competitors!=[key] or len(exact)!=1 or exact[0].pk!=a.pk:
                raise ValueError("Automatic match is ambiguous.")
        elif not user or not reason.strip():
            raise ValueError("Enter a review reason.")
        for a in selected:
            CODAllocation.objects.create(alert=a,shipper_id=sid,report_date=day,shift=shift,currency=cur,
                                         fingerprint=current.fingerprint,expected_amount=current.amount,
                                         method=("auto" if recognized(current,a,index) else "amount") if automatic else "manual",
                                         approved_by=user,reason=("Exact unique amount, currency, time window; payer identity not verified" if automatic and not recognized(current,a,index) else reason.strip())[:240])
            if remember and not automatic and a.source=="telegram" and a.account_suffix:
                key_hash=payer_key(a.payer_name,a.account_suffix,a.route)
                existing=set(CODPayerAlias.objects.filter(payer_key=key_hash,active=True).values_list("shipper_id",flat=True))
                if not existing or existing=={sid}:
                    CODPayerAlias.objects.update_or_create(shipper_id=sid,payer_key=key_hash,defaults=dict(payer_name=a.payer_name,account_suffix=a.account_suffix,route=a.route,approved_by=user,active=True))
        return total

def release(allocation_id,user,reason):
    if not reason.strip():raise ValueError("Enter a release reason.")
    state()
    with transaction.atomic():
        lock()
        n=CODAllocation.objects.filter(pk=allocation_id,active=True).update(active=False,released_at=timezone.now(),released_by=user,release_reason=reason.strip()[:240])
        if not n:raise ValueError("Match already released.")

def auto_match():
    """Unique one-to-one exact pairs, even if a previously unknown payer sends the funds."""
    st=state()
    active_claims=claims(today()-timedelta(days=LOOKBACK_DAYS),today(),st.grace_hours)
    if not active_claims or not st.first_connected_at:return 0
    groups=allocation_map(today()-timedelta(days=LOOKBACK_DAYS),today()); index=aliases(); names=shipper_names()
    available=free_alerts(min(c.assigned_at for c in active_claims),timezone.now())
    amount_index=defaultdict(list)
    for alert in available:amount_index[(alert.currency,alert.amount)].append(alert)
    by_claim=defaultdict(list);by_alert=defaultdict(list)
    for c in active_claims:
        _,stale,_,remaining=snapshot(c,groups.get(c.key,[]))
        if stale or remaining<=0:continue
        for a in amount_index[(c.currency,remaining)]:
            if auto_allowed(c,a,index,names):
                by_claim[c.key].append(a.pk);by_alert[a.pk].append(c.key)
    count=0
    for k,ids in by_claim.items():
        if len(ids)==1 and len(by_alert[ids[0]])==1:
            try:
                allocate(k,ids,automatic=True,reason="Exact unique amount, currency, window and recognized payer")
                count+=1
            except ValueError:pass
    return count
