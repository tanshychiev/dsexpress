from datetime import datetime, timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from masterdata.models import Shipper
from deliverpp.models import PPDeliveryBatch, ClearPPCOD
from .cod_alert_parser import LOCAL,parse_alerts
from .cod_reconciliation import claims,auto_match,allocate,release,snapshot,allocation_map,import_notifications,today,state
from .models import CODBankAlert,CODAllocation,CODPayerAlias
from .management.commands.cod_transfer_bot import process_updates

class CODReconciliationTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_superuser("recon-admin","a@example.invalid","test-password")
        self.shipper=Shipper.objects.create(code="R001",name="Rider One")
        self.other=Shipper.objects.create(code="R002",name="Rider Two")
        self.now=timezone.now()
        self.assigned=self.now-timedelta(hours=4)
        self.final=self.now-timedelta(hours=2)
        self.next_id=100000
        if self._testMethodName != "test_telegram_source_allowlist_and_offset":
            cfg=state();cfg.first_connected_at=self.now-timedelta(days=5);cfg.save()
    def clear(self,shipper=None,usd="30",khr=0,assigned=None,final=None):
        b=PPDeliveryBatch.objects.create(created_by=self.admin,shipper=shipper or self.shipper,assigned_at=assigned or self.assigned)
        return ClearPPCOD.objects.create(batch=b,aba_usd=Decimal(usd),aba_khr=khr,finalized_at=final or self.final,finalized_by=self.admin)
    def alert(self,amount="30",currency="USD",payer="Family Member",source="telegram",paid=None):
        self.next_id+=1
        return CODBankAlert.objects.create(transaction_id=str(self.next_id),currency=currency,amount=Decimal(amount),payer_name=payer,account_suffix="234",route="ABA KHQR (Wing Bank)",merchant="DailyShip by S.TAN",source=source,paid_at=paid or self.now-timedelta(hours=1))
    def group(self,shipper=None,currency="USD"):
        return next(c for c in claims(today()-timedelta(days=3),today()) if c.shipper_id==(shipper or self.shipper).pk and c.currency==currency)
    def test_parser_and_dedup(self):
        observed=datetime(2026,12,25,10,0,tzinfo=LOCAL)
        text="$172.00 paid by Example Person ( *538 ) on Dec 25, 08:20 AM via ABA PAY at DailyShip by S.TAN. Trx. ID: 17981600000001, APV: 372483.\n៛46,000 paid by Another Sender ( *234 ) on Dec 25, 08:18 AM via ABA KHQR (Wing Bank (Cambodia) Plc) at DailyShip by S.TAN. Trx. ID: 17981600000002, APV: 389083."
        parsed,r=parse_alerts(text,observed,"DailyShip by S.TAN")
        self.assertEqual(r,0);self.assertEqual([x["currency"] for x in parsed],["USD","KHR"]);self.assertEqual(parsed[1]["amount"],Decimal(46000))
        self.assertIn("Wing Bank",parsed[1]["route"])
        self.assertEqual(import_notifications(text,observed,"DailyShip by S.TAN"),(2,0,0))
        self.assertEqual(import_notifications(text,observed,"DailyShip by S.TAN"),(0,2,0))
        self.assertEqual(import_notifications(text,observed,"Other Merchant"),(0,0,2))
        y,r=parse_alerts(text.replace("Dec 25","Dec 31"),datetime(2027,1,1,10,tzinfo=LOCAL),"DailyShip by S.TAN")
        self.assertEqual(y[0]["paid_at"].year,2026)
    def test_unknown_payer_unique_amount_auto_does_not_change_cod(self):
        clear=self.clear()
        alert=self.alert()
        self.assertEqual(auto_match(),1)
        a=CODAllocation.objects.get(alert=alert);self.assertEqual(a.method,"amount")
        self.assertEqual(a.shipper,self.shipper)
        clear.refresh_from_db();self.assertEqual(clear.aba_usd,Decimal("30"));self.assertEqual(auto_match(),0)
        c=self.group();self.assertEqual(snapshot(c,allocation_map()[c.key])[3],Decimal("0"))
    def test_ambiguous_and_currency(self):
        self.clear(self.shipper,usd="30",khr=30000);self.clear(self.other,usd="30")
        self.alert("30")
        self.alert("30000","KHR")
        self.assertEqual(auto_match(),1)
        self.assertEqual(CODAllocation.objects.get().currency,"KHR")
        self.assertEqual(CODAllocation.objects.get().shipper,self.shipper)
    def test_two_exact_incoming_payments_leave_review(self):
        self.clear();self.alert();self.alert(payer="Other Family")
        self.assertEqual(auto_match(),0)
    def test_late_and_manual_source(self):
        self.clear(assigned=self.now-timedelta(hours=20),final=self.now-timedelta(hours=15))
        self.alert(paid=self.now-timedelta(hours=1))
        self.assertEqual(auto_match(),0)
        self.alert(payer=self.shipper.name,paid=self.now-timedelta(hours=1),source="manual")
        self.assertEqual(auto_match(),0)
        c=self.group();self.assertEqual(c.deadline,c.finalized_at+timedelta(hours=12))
    def test_partial_review_alias_release_and_changed_clear(self):
        clear=self.clear(usd="50")
        a=self.alert("30");b=self.alert("20")
        c=self.group()
        allocate(c.key,[a.pk],user=self.admin,reason="Spoke with rider and matched bank transaction",remember=True)
        self.assertEqual(CODPayerAlias.objects.count(),1)
        self.assertEqual(snapshot(c,allocation_map()[c.key])[3],Decimal("20"))
        allocate(c.key,[b.pk],user=self.admin,reason="Second transfer")
        with self.assertRaises(ValueError):allocate(c.key,[b.pk],user=self.admin,reason="Duplicate")
        clear.aba_usd=Decimal("60");clear.save(update_fields=["aba_usd"])
        revised=self.group();self.assertEqual(len(snapshot(revised,allocation_map()[revised.key])[1]),2)
        with self.assertRaises(ValueError):allocate(revised.key,[self.alert("10").pk],user=self.admin,reason="Changed")
        release(CODAllocation.objects.get(alert=a).pk,self.admin,"Record reopened")
        self.assertFalse(CODAllocation.objects.get(alert=a).active)
    def test_direct_name_recognized_and_conflict(self):
        self.clear()
        self.alert(payer=self.other.name)
        self.assertEqual(auto_match(),0)
        self.alert(payer=self.shipper.name)
        self.assertEqual(auto_match(),1);self.assertEqual(CODAllocation.objects.get().method,"auto")
    def test_dashboard_permissions_and_render(self):
        self.clear();self.alert()
        url=reverse("cod_transfer_reconciliation")
        self.client.force_login(self.admin)
        result=self.client.get(url)
        self.assertEqual(result.status_code,200);self.assertContains(result,"Rider One");self.assertContains(result,"Family Member")
        staff=get_user_model().objects.create_user("staff-no-finance",is_staff=True)
        self.client.force_login(staff);self.assertEqual(self.client.get(url).status_code,403)
    def test_telegram_source_allowlist_and_offset(self):
        obs=datetime(2026,12,25,9,0,tzinfo=LOCAL)
        text="$30.00 paid by Someone Else (*234) on Dec 25, 08:30 AM via ABA PAY at DailyShip by S.TAN. Trx. ID: 17981600000001, APV: 389083."
        def update(uid,chat=-1001,sender=123,is_bot=True):
            return {"update_id":uid,"message":{"chat":{"id":chat},"from":{"id":sender,"is_bot":is_bot},"message_id":uid,"date":int(obs.timestamp()),"text":text}}
        self.assertEqual(process_updates([update(1,chat=-2000),update(2,sender=456),update(3,is_bot=False),update(4)],"-1001",{"123"},"DailyShip by S.TAN"),(1,0,0))
        self.assertEqual(CODBankAlert.objects.count(),1)
        self.assertEqual(state().offset,5)
        self.assertEqual(process_updates([update(4)],"-1001",{"123"},"DailyShip by S.TAN"),(0,0,0))
        a=CODBankAlert.objects.get();self.assertEqual(a.source,"telegram")
        self.assertTrue(state().first_connected_at)

    def test_overdue_notice_after_window_and_only_once(self):
        from unittest.mock import patch
        from .management.commands.cod_transfer_bot import Command
        self.clear(assigned=self.now-timedelta(hours=20),final=self.now-timedelta(hours=13))
        cfg=state();cfg.first_connected_at=self.now-timedelta(days=3);cfg.last_received_at=self.now;cfg.save()
        command=Command()
        with patch.object(command,"api") as api, patch("reports.management.commands.cod_transfer_bot.time.sleep"):
            command.notices("-12345")
            command.notices("-12345")
            self.assertEqual(api.call_count,1)
            self.assertIn("Unmatched 30.00",api.call_args.kwargs["text"])
        self.clear(self.other,assigned=self.now-timedelta(hours=3),final=self.now-timedelta(hours=1))
        with patch.object(command,"api") as api:
            command.notices("-12345")
            self.assertFalse(api.called)
