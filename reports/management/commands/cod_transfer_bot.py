"""Dedicated incoming payment observer. No payment initiation, token only in env."""
from datetime import datetime, timedelta, timezone as utc
import os
import re
import time
import requests
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from reports.cod_reconciliation import (state, today, claims, allocation_map, snapshot, import_notifications, auto_match, LOOKBACK_DAYS)
from reports.models import CODBankAlert, CODReconState, CODOverdueNotice
from reports.cod_alert_parser import normal


def message_source(msg):
    # Telegram authenticated sender metadata, never a name in message text.
    origin=msg.get("forward_origin") or {}
    if origin.get("type")=="user":
        u=origin.get("sender_user") or {}
        if u.get("is_bot"):return str(u.get("id",""))
    if origin.get("type") in ("channel","chat"):
        return str((origin.get("chat") or origin.get("sender_chat") or {}).get("id",""))
    if msg.get("sender_chat"):
        return str(msg["sender_chat"].get("id",""))
    u=msg.get("from") or {}
    return str(u.get("id","")) if u.get("is_bot") else ""


def process_updates(updates, source_chat, trusted_senders, merchant):
    info=state()
    added=duplicates=rejected=0
    for upd in sorted(updates,key=lambda u:int(u["update_id"])):
        uid=int(upd["update_id"])
        with transaction.atomic():
            # Checkpoint only once each update, after the notification was handled.
            CODReconState.objects.filter(pk=1).update(revision=F("revision")+1)
            bound=CODReconState.objects.get(pk=1)
            if uid<bound.offset:continue
            msg=upd.get("message") or upd.get("channel_post") or upd.get("edited_message") or upd.get("edited_channel_post") or {}
            chat=str((msg.get("chat") or {}).get("id",""))
            sender=message_source(msg)
            if chat==source_chat and sender in trusted_senders:
                msg_id=str(msg.get("message_id",""))
                text=msg.get("text") or msg.get("caption") or ""
                edited="edited_message" in upd or "edited_channel_post" in upd
                if edited:
                    changed=CODBankAlert.objects.filter(telegram_chat=chat,telegram_message=msg_id).update(needs_review=True,conflict_reason="Official notification was edited; verify bank evidence")
                    if changed:rejected+=changed;bound.rejected_count+=changed;bound.last_rejected_at=timezone.now()
                elif re.search(r"\bpaid\s+by\b|Trx\.?\s*ID\s*:|\breceived\b|\bcredited\b|\bdeposit\b|\btransfer\b",text,re.I):
                    observed=datetime.fromtimestamp(int(msg["date"]),tz=utc.utc)
                    n,d,r=import_notifications(text,observed,merchant,source="telegram",chat=chat,sender=sender,message=msg_id)
                    added+=n;duplicates+=d;rejected+=r
                    if n or d:
                        now=timezone.now()
                        bound.last_received_at=now
                        # Coverage starts only after receiving a trusted payment.
                        if not bound.first_connected_at:bound.first_connected_at=now
                    if r:bound.rejected_count+=r;bound.last_rejected_at=timezone.now()
            bound.offset=uid+1
            bound.save(update_fields=["offset","last_received_at","first_connected_at","rejected_count","last_rejected_at"])
    CODReconState.objects.filter(pk=1).update(last_poll_at=timezone.now(),last_error="")
    return added,duplicates,rejected


class Command(BaseCommand):
    help="Read a dedicated, allowlisted Telegram incoming-transfer group; reconcile and send missing-alert notices."
    def add_arguments(self,parser):
        parser.add_argument("--once",action="store_true",help="Poll once and exit")
        parser.add_argument("--discover",action="store_true",help="Print chat/sender IDs from new updates; never print payment text or token")
    def api(self,method,**data):
        try:
            result=requests.post("https://api.telegram.org/bot"+self.token+"/"+method,json=data,timeout=(8,35),allow_redirects=False)
            if result.status_code!=200:raise ValueError("Telegram API HTTP "+str(result.status_code))
            payload=result.json()
            if not payload.get("ok"):raise ValueError("Telegram API refused request")
            return payload["result"]
        except requests.RequestException:
            # requests errors can contain the token-bearing URL: never print them.
            raise ValueError("Telegram connection failed") from None
        except (KeyError,TypeError):
            raise ValueError("Unexpected Telegram API response") from None
    def notices(self,destination):
        if not destination:return
        st=state();now=timezone.now()
        if not st.first_connected_at or not st.last_received_at or now-st.last_received_at>timedelta(hours=24):return
        groups=allocation_map(today()-timedelta(days=LOOKBACK_DAYS),today());sent=0
        for c in claims(today()-timedelta(days=LOOKBACK_DAYS),today(),st.grace_hours):
            if c.assigned_at<st.first_connected_at or now<c.deadline:continue
            _,stale,matched,remaining=snapshot(c,groups.get(c.key,[]))
            if stale or remaining<=0 or CODOverdueNotice.objects.filter(claim_fingerprint=c.fingerprint).exists():continue
            body=(f"DS Express COD • no matching alert after {st.grace_hours}h\n"
                  f"{c.shipper_name}\nReport: {c.day} {c.shift}\n"
                  f"Expected {c.currency} {c.amount:.2f}\nMatched {matched:.2f}\nUnmatched {remaining:.2f}\n"
                  "Review bank records in DS Express. A missing alert is not proof of non-payment.")
            self.api("sendMessage",chat_id=destination,text=body)
            CODOverdueNotice.objects.get_or_create(claim_fingerprint=c.fingerprint)
            sent+=1
            if sent>=15:break
            time.sleep(1)
        if sent:self.stdout.write(f"Overdue notices sent: {sent}")
    def handle(self,*args,**options):
        self.token=os.environ.get("DS_COD_BOT_TOKEN","").strip()
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+",self.token):raise CommandError("Set DS_COD_BOT_TOKEN privately in the environment.")
        source=os.environ.get("DS_COD_SOURCE_CHAT","").strip()
        senders={s.strip() for s in os.environ.get("DS_COD_SOURCE_SENDERS","").split(",") if s.strip()}
        destination=os.environ.get("DS_COD_ALERT_CHAT","").strip()
        merchant=os.environ.get("DS_COD_MERCHANT","DailyShip by S.TAN").strip()
        if not options["discover"]:
            if not re.fullmatch(r"-?\d+",source) or not senders or any(not re.fullmatch(r"-?\d+",x) for x in senders):
                raise CommandError("Configure source chat and trusted bank-bot/channel sender IDs first.")
            if destination and not re.fullmatch(r"-?\d+",destination):raise CommandError("Alert chat must be a numeric ID.")
            if destination==source:raise CommandError("Use a separate management alert chat, not the bank notification feed.")
            if not merchant or len(merchant)>180:raise CommandError("Set the exact recipient merchant.")
        try:
            bot=self.api("getMe")
            webhook=self.api("getWebhookInfo")
            if webhook.get("url"):raise CommandError("Use a new dedicated bot. Existing webhook detected; it was not changed.")
        except ValueError as e:raise CommandError(str(e)) from None
        allowed=["message","channel_post","edited_message","edited_channel_post"]
        if options["discover"]:
            updates=self.api("getUpdates",timeout=15,limit=100,allowed_updates=allowed)
            for u in updates:
                m=u.get("message") or u.get("channel_post") or u.get("edited_message") or u.get("edited_channel_post") or {}
                self.stdout.write(f"Chat ID: {(m.get('chat') or {}).get('id','unknown')} | trusted sender ID: {message_source(m) or 'not a bot / official forward'}")
            if not updates:self.stdout.write("No new updates. Add the bot to the source group, enable bot-to-bot mode, wait for an incoming alert, and try again.")
            return
        cfg=state();bot_id=str(bot["id"])
        if cfg.bot_id and cfg.bot_id!=bot_id:raise CommandError("A different bot is already registered. Review existing feed coverage before changing bots.")
        if cfg.first_connected_at and normal(cfg.merchant)!=normal(merchant):raise CommandError("Recipient merchant differs from the registered feed. Review existing data first.")
        CODReconState.objects.filter(pk=1).update(bot_id=bot_id,merchant=merchant)
        self.stdout.write("COD observer started (dedicated bot; no outgoing payments).")
        while True:
            try:
                cfg=state()
                updates=self.api("getUpdates",offset=cfg.offset,timeout=3 if options["once"] else 20,limit=100,allowed_updates=allowed)
                n,d,r=process_updates(updates,source,senders,merchant)
                if updates:self.stdout.write(f"Imported: {n}; duplicates: {d}; rejected: {r}")
                # Initial rollout defaults to suggestions only. Enable automatic
                # unique exact amount matching after reviewing test imports.
                if os.environ.get("DS_COD_AUTO_MATCH","0")=="1":
                    count=auto_match(include_history=os.environ.get("DS_COD_AUTO_MATCH_HISTORY","0")=="1")
                    if count:self.stdout.write(f"Automatically matched report rows: {count}")
                self.notices(destination)
            except KeyboardInterrupt:return
            except Exception as exc:
                # Do not expose Telegram tokens, notification content, or DB data.
                CODReconState.objects.filter(pk=1).update(last_error="Feed or reconciliation error; check bot configuration and worker log")
                self.stderr.write("Feed or reconciliation failed ("+type(exc).__name__+"). Check configuration and try again.")
                if options["once"]:raise CommandError("COD observer failed; no receipt was automatically invented.") from None
                time.sleep(15)
            if options["once"]:return
