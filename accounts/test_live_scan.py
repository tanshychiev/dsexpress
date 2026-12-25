from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import LiveScanDraft
from deliverpp.models import PPDeliveryBatch
from masterdata.models import Seller, Shipper
from orders.models import Order
from provinceops.models import ProvinceBatch
from provincecod.models import ProvinceCODBatch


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
            self.assertEqual(self.scan(url, code).status_code, 200)
            self.assertContains(self.phone.get(url), code)
            self.assertNotContains(self.other_client.get(url), code)
            self.assertEqual(self.revision(url, self.other_client), 0)
            self.assertEqual(self.revision(url), 1)
            for other_name in names:
                if other_name != name:
                    self.assertNotContains(self.phone.get(reverse(other_name)), code)
            self.scan(url, code)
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

    def test_csrf_auth_and_invalid_scan(self):
        url=reverse("deliverpp_new")
        protected=Client(enforce_csrf_checks=True)
        protected.force_login(self.staff)
        self.assertEqual(self.scan(url,"TEST",protected).status_code,403)
        self.assertEqual(self.scan(url,"TEST",Client()).status_code,302)
        self.assertEqual(self.scan(url,"x"*161).status_code,400)
        self.assertEqual(self.revision(url),0)
