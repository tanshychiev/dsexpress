from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from masterdata.models import Seller, Shipper
from orders.models import Order
from shipdispatch.models import Assignment, AssignmentItem, ParcelPhoto


class MobileCompactTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("mobile-admin", password="test-only")
        self.client.force_login(self.user)
        self.seller = Seller.objects.create(code="COMPACT", name="Compact shop")
        self.shipper = Shipper.objects.create(code="COMPACTPP", name="Compact courier", shipper_type=Shipper.TYPE_DELIVERY)

    def test_control_count_excludes_removed(self):
        now = timezone.now()
        batch = Assignment.objects.create(shipper=self.shipper, date=timezone.localdate(), period="AM",
                                           opened_by=self.user, opened_at=now, closes_at=now, closed_at=now)
        for i in range(2):
            order = Order.objects.create(tracking_no=f"COMPACT-{i}", seller=self.seller, status="INBOUND")
            photo = ParcelPhoto.objects.create(order=order, captured_by=self.user, jpeg=b"test")
            AssignmentItem.objects.create(assignment=batch, order=order, photo=photo, added_by=self.user,
                                          removed_at=now if i else None)
        response = self.client.get(reverse("shipdispatch:control"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["batches"][0].active_total, 1)
        self.assertContains(response, 'data-ds-compact="batch"')
        self.assertContains(response, "Total assigned")
        self.assertEqual(AssignmentItem.objects.count(), 2)

    def test_cod_preview_correct_separate_price_and_cod(self):
        Order.objects.create(tracking_no="COMPACT-COD", seller=self.seller, status="INBOUND", price=19, cod=15)
        url = reverse("provincecod:batch_create")
        scan = self.client.post(url, {"action":"scan_add","scan_codes":"COMPACT-COD"},
                                HTTP_X_DS_LIVE_SCAN="1", HTTP_ACCEPT="application/json")
        self.assertEqual(scan.status_code, 200)
        preview = self.client.get(url)
        self.assertContains(preview, 'data-ds-role="price"')
        self.assertContains(preview, "19.00")
        self.assertContains(preview, "15.00")
        self.assertContains(preview, 'data-ds-compact="parcel"')
        self.assertEqual(Order.objects.get(tracking_no="COMPACT-COD").status,"INBOUND")
