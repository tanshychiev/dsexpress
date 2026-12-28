from html.parser import HTMLParser

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from deliverpp.models import PPDeliveryBatch, PPDeliveryItem
from masterdata.models import Seller, Shipper
from orders.models import Order


class CompactMarkup(HTMLParser):
    """Inspect the real server-rendered rows and header roles without extra dependencies."""
    def __init__(self, key):
        super().__init__()
        self.key = key
        self.active = False
        self.row = None
        self.headers = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table" and attrs.get("data-ds-compact-key") == self.key:
            self.active = True
        if not self.active:
            return
        if tag == "tr":
            self.row = []
        if tag == "th":
            self.headers.append(attrs.get("data-ds-role"))
        if tag == "td" and self.row is not None:
            self.row.append(int(attrs.get("colspan", 1)))

    def handle_endtag(self, tag):
        if self.active and tag == "tr" and self.row is not None:
            if self.row:
                self.rows.append(self.row)
            self.row = None
        if self.active and tag == "table":
            self.active = False


class CompactAlignmentTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("compact-admin", password="test-only")
        self.client.force_login(self.user)
        self.seller = Seller.objects.create(code="COMPACTV107", name="Test shop")
        self.shipper = Shipper.objects.create(code="MOBILEV107", name="Test courier", shipper_type=Shipper.TYPE_DELIVERY)
        self.batch = PPDeliveryBatch.objects.create(shipper=self.shipper, created_by=self.user,
                                                     assigned_at=timezone.now(), total_pc=1, shipment_count=1)
        order = Order.objects.create(tracking_no="COMPACT-V107-001", seller=self.seller, status="INBOUND",
                                     receiver_address="ភ្នំពេញ · Long location", receiver_phone="012345678", price=30, cod=29)
        self.item = PPDeliveryItem.objects.create(batch=self.batch, order=order, reason="Test reason")

    def markup(self, response, key):
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "mobile_compact_v107.css")
        self.assertContains(response, "mobile_compact_v107.js")
        p = CompactMarkup(key)
        p.feed(response.content.decode())
        self.assertTrue(p.headers)
        self.assertTrue(all(p.headers))
        self.assertTrue(p.rows)
        for row in p.rows:
            self.assertEqual(sum(row), len(p.headers))
        return p

    def test_batch_list_pending_and_cancelled_use_same_column_roles(self):
        PPDeliveryBatch.objects.create(shipper=self.shipper, created_by=self.user, assigned_at=timezone.now(), status="CANCELLED")
        response = self.client.get(reverse("deliverpp_list"))
        p = self.markup(response, "deliverpp-list-1")
        self.assertEqual(len(p.rows), 2)
        self.assertEqual(p.headers, ["extra", "batchid", "date", "extra", "hero", "status",
                                     "extra", "extra", "extra", "total", "action", "check"])
        self.assertContains(response, "data-ds-orders", count=2)
        self.assertContains(response, 'name="batch_ids"', count=2)
        self.assertContains(response, 'id="pp-select-all"')

    def test_detail_roles_match_in_read_only_and_edit_mode(self):
        url = reverse("deliverpp_detail", args=[self.batch.pk])
        for edit in ("", "?edit=1"):
            response = self.client.get(url+edit)
            p = self.markup(response, "deliverpp-detail-3")
            self.assertIn("hero", p.headers)
            self.assertIn("location", p.headers)
            self.assertIn("phone", p.headers)
            self.assertIn("price", p.headers)
            self.assertIn("cod", p.headers)
            self.assertIn("status", p.headers)
            self.assertContains(response, "COMPACT-V107-001")
            self.assertContains(response, "Test reason")
            if edit:
                self.assertIn("action", p.headers)
                self.assertContains(response, "data-ds-icon=\"remove\"")
        self.item.refresh_from_db()
        self.assertFalse(self.item.ticked)
