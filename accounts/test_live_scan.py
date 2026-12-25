from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import LiveScanDraft
from deliverpp.models import PPDeliveryBatch
from masterdata.models import Seller, Shipper
from orders.models import Order
from provinceops.models import ProvinceBatch
from provincecod.models import ProvinceCODBatch
from returnshop.models import ReturnShopBatch, ReturnShopBatchItem, ReturnShopLabel, ReturnShopLabelItem


class LiveScanTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.staff = User.objects.create_user("scanner-user", is_staff=True)
        cls.other = User.objects.create_user("other-user", is_staff=True)
        cls.seller = Seller.objects.create(code="TESTSHOP", name="Test shop")
        cls.pp = Shipper.objects.create(code="TESTPP", name="PP courier", shipper_type=Shipper.TYPE_DELIVERY)
        cls.province = Shipper.objects.create(code="TESTPV", name="Province courier", shipper_type=Shipper.TYPE_PROVINCE)

    def setUp(self):
        self.pc = Client()
        self.phone = Client()
        self.other_client = Client()
        self.pc.force_login(self.staff)
        self.phone.force_login(self.staff)
        self.other_client.force_login(self.other)

    def scan(self, url, code, client=None):
        return (client or self.pc).post(url, {"action": "scan_add", "scan_codes": code},
                                          HTTP_X_DS_LIVE_SCAN="1", HTTP_ACCEPT="application/json")

    def revision(self, url, client=None):
        return (client or self.phone).get(url + "?live_scan_state=1").json()["revision"]

    def order(self, code):
        return Order.objects.create(tracking_no=code, seller=self.seller, cod=15, price=15, status="INBOUND")

    def test_sync_account_and_workflow_isolation(self):
        names = ["deliverpp_new", "province_new", "provincecod:batch_create"]
        for i, name in enumerate(names):
            url = reverse(name)
            code = f"SYNC-{i}"
            result = self.scan(url, code)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["added"], 1)
            self.assertContains(self.phone.get(url), code)
            self.assertNotContains(self.other_client.get(url), code)
            self.assertEqual(self.revision(url, self.other_client), 0)
            self.assertEqual(self.revision(url), 1)
            for other_name in names:
                if other_name != name:
                    self.assertNotContains(self.phone.get(reverse(other_name)), code)
            self.assertEqual(self.scan(url, code).json()["added"], 0)
            # Duplicate scans never create a second code.
            draft = LiveScanDraft.objects.get(user=self.staff, workflow=["pp","province","cod"][i])
            self.assertEqual(sum(len(v) for v in draft.data.values() if isinstance(v,list)), 1)
            stale = self.revision(url)
            self.scan(url, code+"-NEW")
            response = self.phone.post(url, {"action": "scan_clear", "live_scan_revision": stale})
            self.assertEqual(response.status_code, 302)
            self.assertContains(self.phone.get(url), code+"-NEW")
            self.phone.post(url, {"action": "remove_scan","code":code+"-NEW","live_scan_revision":self.revision(url)})
            self.assertNotContains(self.pc.get(url), code+"-NEW")
            self.phone.post(url, {"action":"scan_clear","live_scan_revision": self.revision(url)})
            self.assertNotContains(self.pc.get(url), code)

    def test_pp_confirm_and_stale_review(self):
        url = reverse("deliverpp_new")
        self.order("TEST-PP-1"); self.order("TEST-PP-2")
        self.scan(url,"TEST-PP-1")
        rev = self.revision(url)
        self.scan(url,"TEST-PP-2")
        self.phone.post(url, {"action":"confirm_create","shipper_id":self.pp.pk,"live_scan_revision":rev})
        self.assertEqual(PPDeliveryBatch.objects.count(), 0)
        self.phone.post(url, {"action":"confirm_create","shipper_id":self.pp.pk,"live_scan_revision":self.revision(url)})
        self.assertEqual(PPDeliveryBatch.objects.count(), 1)
        self.assertNotContains(self.pc.get(url), "TEST-PP-1")

    def test_province_and_cod_confirm_selected_and_keep_remaining(self):
        for name, action, model in [
            ("province_new","confirm_create",ProvinceBatch),
            ("provincecod:batch_create","confirm_sent",ProvinceCODBatch),
        ]:
            url=reverse(name)
            one=self.order(f"{model.__name__}-1")
            two=self.order(f"{model.__name__}-2")
            self.scan(url, one.tracking_no)
            self.scan(url, two.tracking_no)
            result=self.phone.post(url, {"action":action, "shipper_id":self.province.pk,
                                        "checked_ids":[one.pk],"live_scan_revision":self.revision(url)})
            self.assertEqual(result.status_code,302)
            self.assertEqual(model.objects.count(),1)
            self.assertNotContains(self.pc.get(url),one.tracking_no)
            self.assertContains(self.pc.get(url),two.tracking_no)

    def test_handover_counts_physical_return_bags_not_contained_orders(self):
        url = reverse("deliverpp_new")
        normal = [self.order(f"SHIP-{i}") for i in range(17)]
        master = ReturnShopBatch.objects.create(created_by=self.staff)
        bags = []
        for i in range(2):
            bag = ReturnShopLabel.objects.create(batch=master, code=f"TEST-LABEL-{i}")
            bags.append(bag)
            for j in range(4):
                order = self.order(f"RETURN-{i}-{j}")
                item = ReturnShopBatchItem.objects.create(batch=master, order=order)
                ReturnShopLabelItem.objects.create(label=bag, batch_item=item)
        for order in normal:
            self.scan(url, order.tracking_no)
        # Two labels from one master still mean two separate physical bags.
        for bag in bags:
            self.scan(url, f"RTS-{master.pk}-{bag.pk}")
        self.scan(url, f"RET-{master.pk}-{bags[0].pk}")  # alias, not another bag
        self.scan(url, "UNKNOWN-TRACKING")
        self.scan(url, "RTS-9999999")
        result = self.phone.get(url)
        self.assertEqual(result.context["handover_shipments"], 17)
        self.assertEqual(result.context["handover_returns"], 2)
        self.assertEqual(result.context["handover_total"], 19)
        self.assertEqual(result.context["handover_return_items"], 8)
        self.assertEqual(result.context["review_issues"], 2)
        self.assertEqual(len(result.context["rows_return_found"]), 2)
        self.assertContains(result, "RTS-9999999")
        self.assertContains(result, 'data-review-key="shipments"')
        self.assertContains(result, 'data-review-key="returns"')
        self.assertContains(result, 'data-review-controls="shipments"')
        self.assertContains(result, 'id="dsInlineBarcodeInput"')
        # The legacy stored/report count is still by return master; review
        # totals deliberately describe actual physical bag handover.
        self.assertEqual(result.context["return_batch_count"], 2)  # includes missing master
        # Scanning a master expands it into its two real labels without adding
        # extra physical handover bags when one label was also scanned directly.
        self.scan(url, f"RTS-{master.pk}")
        result = self.phone.get(url)
        self.assertEqual(result.context["handover_total"], 19)
        self.assertEqual(len(result.context["rows_return_found"]), 2)

    def test_csrf_auth_and_invalid_scan(self):
        url=reverse("deliverpp_new")
        protected=Client(enforce_csrf_checks=True)
        protected.force_login(self.staff)
        self.assertEqual(self.scan(url,"TEST",protected).status_code,403)
        self.assertEqual(self.scan(url,"TEST",Client()).status_code,302)
        self.assertEqual(self.scan(url,"x"*161).status_code,400)
        self.assertEqual(self.revision(url),0)
