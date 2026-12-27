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
        result=self.client.get(url,{"status":""})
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

    def test_recognized_payer_first_resolves_identical_two_rider_amounts(self):
        self.clear(self.shipper,usd="57");self.clear(self.other,usd="57")
        first=self.alert("57",payer=self.shipper.name)
        second=self.alert("57",payer="Partner account")
        self.assertEqual(auto_match(),2)
        self.assertEqual(CODAllocation.objects.get(alert=first).shipper,self.shipper)
        self.assertEqual(CODAllocation.objects.get(alert=second).shipper,self.other)
        self.assertEqual(CODAllocation.objects.get(alert=second).method,"amount")

    def test_positive_official_receipt_before_live_coverage(self):
        self.clear();a=self.alert(payer=self.shipper.name)
        cfg=state();cfg.first_connected_at=self.now;cfg.save()
        self.assertEqual(auto_match(),1)
        self.assertEqual(CODAllocation.objects.get(alert=a).method,"auto")

    def test_attributed_history_opt_in_keeps_source(self):
        self.clear();a=self.alert(source="manual",payer="Family Member")
        a.imported_by=self.admin;a.save(update_fields=["imported_by"])
        self.assertEqual(auto_match(),0)
        self.assertEqual(auto_match(include_history=True),1)
        a.refresh_from_db();self.assertEqual(a.source,"manual")
        match=CODAllocation.objects.get(alert=a)
        self.assertEqual(match.method,"amount");self.assertIn("historical",match.reason)

    def test_unattributed_manual_not_eligible(self):
        self.clear();self.alert(source="manual",payer=self.shipper.name)
        self.assertEqual(auto_match(include_history=True),0)

    def test_duplicate_known_name_or_two_known_receipts_needs_review(self):
        self.clear();self.alert(payer=self.shipper.name);self.alert(payer=self.shipper.name);self.alert(payer="Unknown")
        self.assertEqual(auto_match(),0)

    def test_unique_split_receipts(self):
        self.clear(usd="80");a=self.alert("50",payer=self.shipper.name);b=self.alert("30",payer=self.shipper.name)
        self.assertEqual(auto_match(),1)
        self.assertEqual(set(CODAllocation.objects.values_list("alert_id",flat=True)),{a.pk,b.pk})
        self.assertTrue(all(x.method=="auto" and "split" in x.reason for x in CODAllocation.objects.all()))

    def test_multiple_split_combinations_not_guessed(self):
        self.clear(usd="80")
        for amount in ("50","30","60","20"):self.alert(amount,payer=self.shipper.name)
        self.assertEqual(auto_match(),0)

    def test_released_auto_match_is_not_recreated(self):
        self.clear();a=self.alert(payer=self.shipper.name)
        self.assertEqual(auto_match(),1)
        release(CODAllocation.objects.get(alert=a).pk,self.admin,"Not this payment")
        self.alert(payer="Other Family")
        self.assertEqual(auto_match(),0);self.assertFalse(CODAllocation.objects.filter(active=True).exists())

    def test_conflicting_staff_import_is_blocked_for_smart_history(self):
        self.clear();obs=self.now.astimezone(LOCAL)
        paid=(obs-timedelta(hours=1)).strftime("%b %d %Y, %I:%M %p")
        text=f"$30.00 paid by Rider One (*234) on {paid} via ABA PAY at DailyShip by S.TAN. Trx. ID: 123456789, APV: 123456."
        self.assertEqual(import_notifications(text,self.now,"DailyShip by S.TAN",user=self.admin),(1,0,0))
        self.assertEqual(import_notifications(text.replace("$30.00","$31.00"),self.now,"DailyShip by S.TAN",user=self.admin),(0,0,1))
        self.assertTrue(CODBankAlert.objects.get().needs_review)
        self.assertEqual(auto_match(include_history=True),0)

    def test_missing_default_filters_and_totals_are_not_hidden(self):
        self.clear(usd="50",assigned=self.now-timedelta(hours=25),final=self.now-timedelta(hours=14))
        self.clear(self.other,usd="30")
        self.alert("30",payer=self.other.name)
        self.assertEqual(auto_match(),1)
        self.client.force_login(self.admin)
        r=self.client.get(reverse("cod_transfer_reconciliation"))
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.context["status"],"Exceptions")
        self.assertEqual([x["claim"].shipper_id for x in r.context["rows"]],[self.shipper.pk])
        self.assertEqual(r.context["counts"]["matched"],1)
        self.assertEqual(r.context["counts"]["overdue"],1)
        self.assertFalse(r.context["details_open"])
        self.assertContains(r,'id="payment-details">')
        self.assertEqual([x["claim"].shipper_id for x in r.context["detail_rows"]],[self.other.pk])
        self.assertEqual(r.context["missing_totals"]["USD"],Decimal("50"))
        usd=next(t for t in r.context["totals"] if t["currency"]=="USD")
        self.assertEqual(usd["matched"],Decimal("30"));self.assertEqual(usd["expected"],Decimal("80"))
        all_rows=self.client.get(reverse("cod_transfer_reconciliation"),{"status":""})
        self.assertEqual(len(all_rows.context["rows"]),2)

    def test_exception_queue_includes_ambiguity_before_deadline_not_plain_waiting(self):
        self.clear(self.shipper,usd="30")
        self.clear(self.other,usd="45")
        self.alert("30",payer="Sender A");self.alert("30",payer="Sender B")
        self.assertEqual(auto_match(),0)
        self.client.force_login(self.admin)
        r=self.client.get(reverse("cod_transfer_reconciliation"))
        self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.context["missing_rows"]),0)
        self.assertEqual([x["claim"].shipper_id for x in r.context["error_rows"]],[self.shipper.pk])
        self.assertEqual([x["claim"].shipper_id for x in r.context["detail_rows"]],[self.other.pk])
        self.assertFalse(r.context["details_open"])
        r2=self.client.get(reverse("cod_transfer_reconciliation"),{"status":"Pending"})
        self.assertTrue(r2.context["details_open"])
        self.assertContains(r2,'id="payment-details" open>')

    def test_released_before_deadline_remains_in_errors(self):
        self.clear(usd="30");a=self.alert("30",payer=self.shipper.name)
        self.assertEqual(auto_match(),1)
        release(CODAllocation.objects.get(alert=a).pk,self.admin,"Staff correction")
        self.client.force_login(self.admin)
        r=self.client.get(reverse("cod_transfer_reconciliation"))
        self.assertTrue(r.context["error_rows"][0]["released"])
        self.assertEqual(r.context["counts"]["error_items"],1)

    def test_ratha_example_two_different_unknown_accounts_exact_total(self):
        clear=self.clear(usd="174.63")
        a=self.alert("108.63",payer="First Family Account",paid=self.now-timedelta(minutes=50))
        b=self.alert("66.00",payer="Second Bank Account",paid=self.now-timedelta(minutes=29))
        self.assertEqual(auto_match(),1)
        self.assertEqual(set(CODAllocation.objects.values_list("alert_id",flat=True)),{a.pk,b.pk})
        self.assertTrue(all(x.method=="amount" and "combined" in x.reason for x in CODAllocation.objects.all()))
        self.assertEqual(auto_match(),0)
        clear.refresh_from_db();self.assertEqual(clear.aba_usd,Decimal("174.63"))
        self.client.force_login(self.admin);r=self.client.get(reverse("cod_transfer_reconciliation"))
        self.assertEqual(r.context["counts"]["matched"],1);self.assertEqual(r.context["rows"],[])

    def test_combined_competing_equal_component_remains_review(self):
        self.clear(usd="174.63")
        self.alert("108.63",payer="Unknown A");self.alert("66",payer="Unknown B");self.alert("66",payer="Unknown C")
        self.assertEqual(auto_match(),0)
        self.client.force_login(self.admin);r=self.client.get(reverse("cod_transfer_reconciliation"))
        self.assertEqual(len(r.context["error_rows"][0]["combined_options"]),2)
        self.assertContains(r,"Possible combined transfers")

    def test_combined_component_shared_across_two_reports_not_guessed(self):
        self.clear(usd="174.63");self.clear(self.other,usd="188.63")
        self.alert("108.63",payer="Unknown A");self.alert("66",payer="Unknown B");self.alert("80",payer="Unknown C")
        self.assertEqual(auto_match(),0)

    def test_mixed_known_and_unknown_combined(self):
        self.clear(usd="174.63")
        a=self.alert("108.63",payer=self.shipper.name);b=self.alert("66",payer="Relative Account")
        self.assertEqual(auto_match(),1)
        self.assertEqual(set(CODAllocation.objects.values_list("alert_id",flat=True)),{a.pk,b.pk})

    def test_cross_currency_and_distant_transfers_not_combined(self):
        self.clear(usd="174.63")
        self.alert("108.63",payer="Unknown A",paid=self.now-timedelta(hours=3))
        self.alert("66",payer="Unknown B",paid=self.now-timedelta(minutes=20))
        self.alert("66","KHR",payer="Unknown C",paid=self.now-timedelta(hours=3))
        self.assertEqual(auto_match(),0)

    def test_combined_does_not_take_component_with_different_known_owner(self):
        self.clear(usd="174.63")
        self.alert("108.63",payer="Unknown A");self.alert("66",payer=self.other.name)
        self.assertEqual(auto_match(),0)

    def test_direct_exact_amount_has_priority_over_unknown_combination(self):
        self.clear(usd="174.63");self.clear(self.other,usd="66")
        a=self.alert("108.63",payer="Unknown A");b=self.alert("66",payer="Unknown B")
        self.assertEqual(auto_match(),1)
        self.assertEqual(CODAllocation.objects.get(alert=b).shipper,self.other)
        self.assertFalse(CODAllocation.objects.filter(alert=a).exists())

    def test_identified_overpayment_records_actual_and_only_excess_in_errors(self):
        clear=self.clear(usd="100");a=self.alert("110",payer=self.shipper.name)
        self.assertEqual(auto_match(),1);self.assertEqual(auto_match(),0)
        c=self.group();_,_,matched,remaining=snapshot(c,allocation_map()[c.key]);self.assertEqual(matched,Decimal("110"));self.assertEqual(remaining,Decimal("0"))
        clear.refresh_from_db();self.assertEqual(clear.aba_usd,Decimal("100"))
        self.client.force_login(self.admin);r=self.client.get(reverse("cod_transfer_reconciliation"))
        self.assertEqual(r.context["error_rows"][0]["status"],"Overpaid");self.assertEqual(r.context["error_rows"][0]["excess"],Decimal("10"))
        self.assertEqual(r.context["overpayment_totals"]["USD"],Decimal("10"));self.assertFalse(r.context["missing_rows"])
        self.assertContains(r,"Overpaid amount")

    def test_known_split_overpayment(self):
        self.clear(usd="100");self.alert("60",payer=self.shipper.name);self.alert("50",payer=self.shipper.name)
        self.assertEqual(auto_match(),1);self.assertEqual(CODAllocation.objects.count(),2)
        self.assertTrue(all("overpayment" in x.reason for x in CODAllocation.objects.all()))

    def test_unknown_overpayment_not_guessed_and_staff_can_confirm(self):
        self.clear(usd="100");a=self.alert("110",payer="Unknown A")
        self.assertEqual(auto_match(),0);c=self.group()
        with self.assertRaises(ValueError):allocate(c.key,[a.pk],user=self.admin,reason="Bank record checked")
        allocate(c.key,[a.pk],user=self.admin,reason="Bank record checked",allow_overpayment=True)
        self.assertEqual(snapshot(c,allocation_map()[c.key])[2],Decimal("110"))

    def test_known_overpayment_does_not_override_competing_exact_unknown(self):
        self.clear(usd="100");self.alert("110",payer=self.shipper.name);self.alert("100",payer="Unknown A")
        self.assertEqual(auto_match(),0)

    def test_v73_history_before_clear_and_before_bot_is_accepted(self):
        # This is the old-alert example: the actual transfer occurs BEFORE
        # Clear COD finalization, but AFTER the assigned time.
        assigned=self.now-timedelta(days=6,hours=4)
        final=assigned+timedelta(hours=4)
        self.clear(usd="54",assigned=assigned,final=final)
        paid=final-timedelta(minutes=2)
        text=(f"$54.00 paid by Rider One (*811) on {paid.astimezone(LOCAL):%b %d %Y, %I:%M %p} "
              "via ABA PAY at DailyShip by S.TAN. Trx. ID: 179783550158088, APV: 885839.")
        self.assertEqual(import_notifications(text,self.now,"DailyShip by S.TAN",user=self.admin),(1,0,0))
        self.assertEqual(auto_match(include_history=True),1)
        match=CODAllocation.objects.get()
        self.assertEqual(match.alert.amount,Decimal("54"))
        self.assertLess(match.alert.paid_at,final)
        self.assertGreaterEqual(match.alert.paid_at,assigned)
        self.assertEqual(match.alert.source,"manual")
        self.assertFalse(match.alert.paid_at>=state().first_connected_at)
        self.client.force_login(self.admin)
        r=self.client.get(reverse("cod_transfer_reconciliation"),{"date_from":(today()-timedelta(days=7)).isoformat()})
        self.assertEqual(r.context["counts"]["matched"],1)
        self.assertFalse(r.context["history_rows"])
        self.assertFalse(r.context["missing_rows"])

    def test_v73_receipt_before_assignment_is_ineligible_even_manual(self):
        self.clear(usd="54")
        alert=self.alert("54",payer=self.shipper.name,paid=self.assigned-timedelta(seconds=1))
        self.assertEqual(auto_match(include_history=True),0)
        with self.assertRaisesMessage(ValueError,"outside this report"):
            allocate(self.group().key,[alert.pk],user=self.admin,reason="Verify")
        self.assertFalse(CODAllocation.objects.exists())

    def test_v73_history_gap_and_wrong_late_overpayment_not_a_candidate(self):
        assigned=self.now-timedelta(days=6,hours=4)
        final=assigned+timedelta(hours=4)
        self.clear(usd="54",assigned=assigned,final=final)
        self.alert("137.60",payer=self.shipper.name,paid=final+timedelta(days=5))
        self.assertEqual(auto_match(),0)
        self.client.force_login(self.admin)
        r=self.client.get(reverse("cod_transfer_reconciliation"),{"date_from":(today()-timedelta(days=7)).isoformat()})
        self.assertFalse(r.context["error_rows"])
        self.assertFalse(r.context["missing_rows"])
        self.assertEqual(r.context["counts"]["history"],1)
        row=r.context["history_rows"][0]
        self.assertEqual(row["status"],"History unavailable")
        self.assertEqual(row["candidate_count"],0)
        self.assertEqual(r.context["history_totals"]["USD"],Decimal("54"))
        self.assertContains(r,"History unavailable")
        self.assertContains(r,'id="import-history"')

    def test_v73_new_on_time_equal_amount_wins_over_old_late_match(self):
        self.clear(usd="54",assigned=self.now-timedelta(days=3,hours=5),final=self.now-timedelta(days=3))
        self.clear(usd="54")
        receipt=self.alert("54",payer=self.shipper.name,paid=self.final-timedelta(minutes=1))
        self.assertEqual(auto_match(),1)
        new=self.group()
        self.assertEqual(CODAllocation.objects.get(alert=receipt).report_date,new.day)
        self.assertEqual(CODAllocation.objects.get(alert=receipt).shift,new.shift)
        self.assertEqual(auto_match(),0)

    def test_v73_late_exact_recognized_is_still_accepted_if_unique(self):
        assigned=self.now-timedelta(hours=30)
        final=self.now-timedelta(hours=27)
        self.clear(usd="54",assigned=assigned,final=final)
        self.alert("54",payer=self.shipper.name,paid=self.now-timedelta(hours=1))
        self.assertEqual(auto_match(),1)
        self.assertIn("late payment",CODAllocation.objects.get().reason)
        self.client.force_login(self.admin)
        r=self.client.get(reverse("cod_transfer_reconciliation"))
        self.assertTrue(r.context["detail_rows"][0]["late"])
        self.assertFalse(r.context["missing_rows"])

    def test_v73_late_exact_cannot_steal_from_new_unfinalized_assignment(self):
        self.clear(usd="54",assigned=self.now-timedelta(days=3,hours=4),final=self.now-timedelta(days=3))
        PPDeliveryBatch.objects.create(created_by=self.admin,shipper=self.shipper,assigned_at=self.now-timedelta(hours=3))
        self.alert("54",payer=self.shipper.name,paid=self.now-timedelta(hours=1))
        self.assertEqual(auto_match(),0)

    def test_v73_late_exact_cannot_steal_component_of_new_split(self):
        old=self.clear(usd="54",assigned=self.now-timedelta(days=3,hours=4),final=self.now-timedelta(days=3))
        new=self.clear(usd="174.63")
        a=self.alert("54",payer=self.shipper.name,paid=self.now-timedelta(minutes=50))
        b=self.alert("120.63",payer=self.shipper.name,paid=self.now-timedelta(minutes=30))
        self.assertEqual(auto_match(),1)
        self.assertEqual(set(CODAllocation.objects.values_list("alert_id",flat=True)),{a.pk,b.pk})
        self.assertEqual(set(CODAllocation.objects.values_list("report_date",flat=True)),{new.batch.assigned_at.astimezone(LOCAL).date()})

    def test_v73_different_currency_cannot_match_before_or_after_finalization(self):
        self.clear(usd="54",khr=0)
        self.alert("54","KHR",payer=self.shipper.name,paid=self.final-timedelta(minutes=1))
        self.assertEqual(auto_match(),0)
