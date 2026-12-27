from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import combinations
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
COMBINED_GAP = timedelta(hours=1)
MAX_COMBINED_COMPONENTS = 1500
MAX_COMBINED_OPTIONS = 100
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
    # Include inactive riders: an old known payer must not be treated as anonymous.
    for sid,name in Shipper.objects.values_list("pk","name"):
        index[normal(name)].add(sid)
    return index


def payer_owners(alert,index,names):
    linked=index.get(payer_key(alert.payer_name,alert.account_suffix,alert.route),set())
    direct=names.get(normal(alert.payer_name),set())
    # Conflicting or duplicate identities must never become amount-only guesses.
    return set(linked)|set(direct)


def eligible_source(alert,include_history=False):
    # A staff-imported archive is not authenticated Telegram evidence. It is only
    # eligible after an explicit owner setting; keep its source and importer.
    return not alert.needs_review and (alert.source=="telegram" or (
        include_history and alert.source=="manual" and alert.imported_by_id is not None))


def auto_allowed(claim,alert,index,names,include_history=False):
    if not eligible_source(alert,include_history) or not eligible(claim,alert):
        return False
    owners=payer_owners(alert,index,names)
    return owners=={claim.shipper_id} if owners else alert.paid_at<=claim.deadline

def free_alerts(start,end,currency=None,amount=None):
    # Only unallocated incoming alerts; never reuse another shipper's receipt.
    qs=CODBankAlert.objects.filter(paid_at__gte=start,paid_at__lte=end,needs_review=False).exclude(allocations__active=True)
    if currency is not None:qs=qs.filter(currency=currency)
    if amount is not None:qs=qs.filter(amount=amount)
    return list(qs.order_by("paid_at","pk"))

def combined_pairs(claim,remaining,alerts,owners):
    """Two distinct same-currency receipts, exact sum, on-time, close together.

    Also return every potentially involved receipt ID, to block cross-report
    conflicts. On a very large/ambiguous input fail closed instead of choosing.
    """
    options=[];components=set();by_amount=defaultdict(list)
    if remaining<=0:return options,components,False
    for a in alerts:
        who=owners.get(a.pk,set())
        if (0<a.amount<remaining and eligible(claim,a) and a.paid_at<=claim.deadline and
            (not who or who=={claim.shipper_id})):
            by_amount[a.amount].append(a)
    eligible_alerts=[a for group in by_amount.values() for a in group]
    if len(eligible_alerts)>MAX_COMBINED_COMPONENTS:
        return [],{a.pk for a in eligible_alerts},True
    for a in eligible_alerts:
        for b in by_amount.get(remaining-a.amount,[]):
            if a.pk>=b.pk or abs(a.paid_at-b.paid_at)>COMBINED_GAP or normal(a.merchant)!=normal(b.merchant):continue
            components.update((a.pk,b.pk));options.append((a,b))
            if len(options)>=MAX_COMBINED_OPTIONS:
                return options,{x.pk for x in eligible_alerts},True
    return options,components,False


def suggestions(claim,remaining,alerts,index,names=None,combined_ids=None):
    names=shipper_names() if names is None else names
    combined_ids=combined_ids or set()
    candidates=[]
    for alert in alerts:
        if not eligible(claim,alert):continue
        owners=payer_owners(alert,index,names)
        if owners and owners!={claim.shipper_id}:continue
        known=owners=={claim.shipper_id}
        exact=alert.amount==remaining
        if not exact and not known and alert.pk not in combined_ids:continue
        candidates.append((alert,known,exact))
    candidates.sort(key=lambda x:(not x[1],not x[2],x[0].pk not in combined_ids,abs((x[0].paid_at-claim.finalized_at).total_seconds()),x[0].pk))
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
            if source=="telegram" or obj.source=="manual":
                CODBankAlert.objects.filter(pk=obj.pk).update(needs_review=True,conflict_reason="Conflicting notification with same transaction ID")
            rejected+=1;continue
        duplicate+=1
        if source=="telegram" and obj.source=="manual":
            # Official source corroborates the previously pasted notification.
            CODBankAlert.objects.filter(pk=obj.pk,source="manual").update(source="telegram",telegram_chat=chat,telegram_sender=sender,telegram_message=message)
    return new,duplicate,rejected

def allocate(key,ids,user=None,reason="",remember=False,allow_overpayment=False):
    if not ids or len(ids)>20 or len(set(ids))!=len(ids):
        raise ValueError("Choose one or more distinct transfers (max 20).")
    if not user or not reason.strip():raise ValueError("Enter a review reason.")
    st=state()
    sid,day,shift,cur=key
    with transaction.atomic():
        lock()
        current=next((c for c in claims(day,day,st.grace_hours) if c.key==key),None)
        if not current:raise ValueError("Clear COD is no longer finalized or the amount changed.")
        groups=allocation_map(day,day)
        _,stale,matched,remaining=snapshot(current,groups.get(key,[]))
        if stale:raise ValueError("Clear COD changed. Release the old matching evidence and review again.")
        selected=list(CODBankAlert.objects.filter(pk__in=ids,needs_review=False).exclude(allocations__active=True))
        if len(selected)!=len(ids):raise ValueError("A transfer was already matched. Refresh and review.")
        if any(not eligible(current,a) for a in selected):raise ValueError("Transfer currency or date is outside this report's matching window.")
        total=sum((a.amount for a in selected),ZERO)
        if total<=0 or (total>remaining and not allow_overpayment):raise ValueError("Selected transfers exceed the remaining amount. Confirm the overpayment explicitly if correct.")
        for a in selected:
            CODAllocation.objects.create(alert=a,shipper_id=sid,report_date=day,shift=shift,currency=cur,
                                         fingerprint=current.fingerprint,expected_amount=current.amount,
                                         method="manual",approved_by=user,reason=(("Staff-confirmed overpayment; " if total>remaining else "")+reason.strip())[:240])
            if remember and a.source=="telegram" and a.account_suffix:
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

def auto_match(include_history=False, reviewer=None):
    """Name/approved account first, then unique exact amount. Never clear COD.

    A received receipt is positive evidence even when assignment predates live
    coverage. Coverage remains mandatory for automatic *missing* alerts.
    A single serialized transaction computes and applies the plan so two workers
    cannot consume the same receipt. Previously released matches stay for staff.
    """
    state()
    with transaction.atomic():
        lock()
        st=state();end=today();start=end-timedelta(days=LOOKBACK_DAYS)
        report=claims(start,end,st.grace_hours)
        if not report:return 0
        groups=allocation_map(start,end);index=aliases();names=shipper_names()
        released=CODAllocation.objects.filter(active=False,released_at__isnull=False)
        paused=set(released.filter(report_date__range=(start,end)).values_list("shipper_id","report_date","shift","currency"))
        released_ids=set(released.values_list("alert_id",flat=True))
        outstanding={};writable=set()
        for c in report:
            _,stale,_,rem=snapshot(c,groups.get(c.key,[]))
            if rem>0:
                outstanding[c.key]=(c,rem)
                if not stale and c.key not in paused:writable.add(c.key)
        if not outstanding:return 0
        # Include all current candidates when checking uniqueness, including rows
        # requiring review; only the separately writable rows may be allocated.
        free={a.pk:a for a in free_alerts(min(c.assigned_at for c,_ in outstanding.values()),timezone.now())
              if eligible_source(a,include_history) and a.pk not in released_ids}
        owners={pk:payer_owners(a,index,names) for pk,a in free.items()}
        known=defaultdict(list);amounts=defaultdict(list)
        for pk,a in free.items():
            who=owners[pk]
            if len(who)==1:known[next(iter(who)),a.currency].append(pk)
            if not who:amounts[a.currency,a.amount].append(pk)
        count=0

        def commit(key,ids,method,kind,allow_over=False):
            nonlocal count
            if key not in writable or key not in outstanding or any(pk not in free for pk in ids):return
            c,rem=outstanding[key]
            selected=[free[pk] for pk in ids]
            total=sum((a.amount for a in selected),ZERO)
            if total!=rem and not (allow_over and total>rem):return
            for alert in selected:
                provenance="Official Telegram alert" if alert.source=="telegram" else "Staff-imported historical alert (not a live-verified source)"
                CODAllocation.objects.create(alert=alert,shipper_id=c.shipper_id,report_date=c.day,shift=c.shift,currency=c.currency,
                    fingerprint=c.fingerprint,expected_amount=c.amount,method=method,approved_by=reviewer,
                    reason=(provenance+"; "+kind)[:240])
                free.pop(alert.pk)
            outstanding.pop(key);writable.discard(key);count+=1

        # PHASE 1: exact, identified payer. Unknown payments of the same amount
        # do not block an otherwise unique known-payer match.
        by_claim=defaultdict(list);by_alert=defaultdict(list)
        for key,(c,rem) in outstanding.items():
            for pk in known[c.shipper_id,c.currency]:
                a=free.get(pk)
                if a and a.amount==rem and eligible(c,a):
                    by_claim[key].append(pk);by_alert[pk].append(key)
        for key,ids in list(by_claim.items()):
            if len(ids)==1 and len(by_alert[ids[0]])==1:
                commit(key,ids,"auto","Exact amount and uniquely recognized payer")

        # PHASE 2: split payments from that same known payer, where exactly one
        # bounded combination equals the balance and no other outstanding report
        # could use any component. Never guess a sum of unrelated family accounts.
        partial=defaultdict(list);uses=defaultdict(set);exact_known=set()
        for key,(c,rem) in outstanding.items():
            for pk in known[c.shipper_id,c.currency]:
                a=free.get(pk)
                if not a or a.amount>rem or not eligible(c,a):continue
                uses[pk].add(key)
                if a.amount==rem:exact_known.add(key)
                elif a.paid_at<=c.deadline:partial[key].append(pk)
        for key,ids in list(partial.items()):
            if key not in writable or key not in outstanding or key in exact_known or not 2<=len(ids)<=12:continue
            c,rem=outstanding[key]
            # A use by another report (even a row on hold) makes the sum unsafe.
            if any(uses[pk]!={key} for pk in ids):continue
            found=None;ambiguous=False
            for n in range(2,len(ids)+1):
                for combo in combinations(ids,n):
                    if sum((free[pk].amount for pk in combo),ZERO)==rem:
                        if found is not None:ambiguous=True;break
                        found=combo
                if ambiguous:break
            if found and not ambiguous:commit(key,found,"auto","Unique exact split total from recognized payer")

        # PHASE 3: anonymous/family account, only one exact same-currency
        # receipt and one outstanding eligible report inside the 12h window.
        # An unresolved known payer candidate prevents guessing an amount-only
        # receipt for that report, and competing reports still count.
        by_claim=defaultdict(list);by_alert=defaultdict(list);known_pending=set()
        for key,(c,rem) in outstanding.items():
            if any(pk in free and eligible(c,free[pk]) for pk in known[c.shipper_id,c.currency]):
                known_pending.add(key)
            for pk in amounts[c.currency,rem]:
                a=free.get(pk)
                if a and eligible(c,a) and a.paid_at<=c.deadline:
                    by_claim[key].append(pk);by_alert[pk].append(key)
        for key,ids in list(by_claim.items()):
            if key not in known_pending and len(ids)==1 and len(by_alert[ids[0]])==1:
                commit(key,ids,"amount","Unique exact amount, currency and payment window; payer identity not verified")
        # PHASE 4: exact two-transfer combination, possibly from different
        # family/bank accounts. Exact single and recognized split payments
        # already had priority. Check ALL outstanding rows (including holds).
        direct_uses=defaultdict(set);known_uses=defaultdict(set);exact_rows=set();known_remaining=defaultdict(set)
        for key,(c,rem) in outstanding.items():
            for pk,a in free.items():
                who=owners[pk]
                if not eligible(c,a) or (who and who!={c.shipper_id}):continue
                if who=={c.shipper_id}:
                    known_remaining[key].add(pk);known_uses[pk].add(key)
                if a.amount==rem and (who or a.paid_at<=c.deadline):
                    direct_uses[pk].add(key);exact_rows.add(key)
        plans={};pair_uses=defaultdict(set)
        for key,(c,rem) in outstanding.items():
            options,components,overflow=combined_pairs(c,rem,free.values(),owners)
            plans[key]=(options,overflow)
            for pk in components:pair_uses[pk].add(key)
        for key,(options,overflow) in plans.items():
            if key not in writable or key in exact_rows or overflow or len(options)!=1:continue
            pair=options[0];ids=tuple(a.pk for a in pair)
            # Do not supersede unresolved known-payer evidence or any direct
            # exact candidate, and do not steal a receipt another pair can use.
            if all(owners[pk] for pk in ids):continue
            if known_remaining[key]-set(ids):continue
            if any(direct_uses[pk] or (known_uses[pk]-{key}) or pair_uses[pk]!={key} for pk in ids):continue
            commit(key,ids,"amount","Unique combined exact amount from two close transfers; one or more payer identities not verified")

        # PHASE 5: a clearly identified overpayment. Only one eligible
        # settlement (even a completed one would compete), no exact or mixed
        # pair already unresolved, and one or two uniquely attributable alerts.
        # Unknown payers with a different amount cannot be assigned safely.
        for key,(c,rem) in list(outstanding.items()):
            if key not in writable or key in exact_rows:continue
            if plans.get(key,([],False))[0] or plans.get(key,([],False))[1]:continue
            identified=[free[pk] for pk in known[c.shipper_id,c.currency] if pk in free and eligible(c,free[pk])]
            if not 1<=len(identified)<=2 or any(a.paid_at>c.deadline for a in identified):continue
            if sum((a.amount for a in identified),ZERO)<=rem:continue
            if len(identified)==2 and (any(a.amount>=rem for a in identified) or abs(identified[0].paid_at-identified[1].paid_at)>COMBINED_GAP):continue
            if any(any(other.key!=key and other.shipper_id==c.shipper_id and eligible(other,a) for other in report) for a in identified):continue
            if any(direct_uses[a.pk] or (pair_uses[a.pk]-{key}) for a in identified):continue
            commit(key,[a.pk for a in identified],"auto","Recognized payer, uniquely attributable overpayment; excess requires review",allow_over=True)
        return count
