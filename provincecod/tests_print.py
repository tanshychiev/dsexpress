"""Province COD batch print: read-only, staff-only, same columns and rows."""
import re
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from masterdata.models import Seller, Shipper
from orders.models import Order
from .models import ProvinceCODBatch, ProvinceCODItem


class ProvinceCODPrintTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_user("print_staff", is_staff=True)
        cls.customer = get_user_model().objects.create_user("print_customer")
        cls.seller_b = Seller.objects.create(code="PRINT-B", name="Shop B")
        cls.seller_a = Seller.objects.create(code="PRINT-A", name="Shop A")
        cls.carrier = Shipper.objects.create(code="PRINT", name="Test Carrier", shipper_type=Shipper.TYPE_PROVINCE)
        cls.batch = ProvinceCODBatch.objects.create(shipper=cls.carrier, created_by=cls.staff)
        cls.other = ProvinceCODBatch.objects.create(shipper=cls.carrier)
        for i, (batch, seller, cod) in enumerate([
            (cls.batch, cls.seller_b, "30.00"),
            (cls.batch, cls.seller_a, "24.00"),
            (cls.batch, cls.seller_a, "14.50"),
            (cls.other, cls.seller_a, "99.00"),
        ]):
            order = Order.objects.create(
                tracking_no=f"PRINT-TEST-{i}", seller=seller,
                receiver_name="Test Recipient", receiver_phone="0971234567",
                receiver_address="ភ្នំពេញ <Test address>", cod=Decimal("999.00"),
            )
            ProvinceCODItem.objects.create(
                order=order, batch=batch, original_cod=Decimal(cod),
                carrier_fee=Decimal("2.00"), cod_status=ProvinceCODItem.STATUS_PAID,
            )
        cls.url = reverse("provincecod:batch_print", args=[cls.batch.pk])

    def setUp(self):
        self.client.force_login(self.staff)

    def test_exact_columns_rows_sorted_and_original_amount(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "provincecod/batch_print.html")
        html = response.content.decode()
        headers = re.findall(r"<th>(.*?)</th>", html)
        self.assertEqual(headers, ["N", "TRACKING", "SELLER", "LOCATION", "RECEIVER", "PHONE", "ORIGINAL COD"])
        self.assertEqual([i.order.tracking_no for i in response.context["items"]],
                         ["PRINT-TEST-1", "PRINT-TEST-2", "PRINT-TEST-0"])
        self.assertEqual(response.context["total_orders"], 3)
        self.assertEqual(response.context["total_original_cod"], Decimal("68.50"))
        for value in ("$30.00", "$24.00", "$14.50", "$68.50", "0971234567",
                      "ភ្នំពេញ &lt;Test address&gt;", "Test Carrier"):
            self.assertContains(response, value)
        for value in ("PRINT-TEST-3", "$999.00", "$99.00", "$28.00"):
            self.assertNotContains(response, value)
        self.assertIn("no-store", response["Cache-Control"])

    def test_existing_pages_link_to_print(self):
        self.assertContains(self.client.get(reverse("provincecod:batch_detail", args=[self.batch.pk])), self.url)
        self.assertContains(self.client.get(reverse("provincecod:batch_list")), self.url)

    def test_read_only(self):
        before = list(ProvinceCODItem.objects.values())
        orders = list(Order.objects.values())
        batches = list(ProvinceCODBatch.objects.values())
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.head(self.url).status_code, 200)
        self.assertEqual(self.client.post(self.url, {"action": "cancel"}).status_code, 405)
        self.assertEqual(list(ProvinceCODItem.objects.values()), before)
        self.assertEqual(list(Order.objects.values()), orders)
        self.assertEqual(list(ProvinceCODBatch.objects.values()), batches)

    def test_access_control(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.customer)
        response = self.client.get(self.url)
        self.assertIn(response.status_code, (302, 403))
        self.assertNotContains(response, "PRINT-TEST-0", status_code=response.status_code)

    def test_empty_cancelled_and_not_found(self):
        batch = ProvinceCODBatch.objects.create(status=ProvinceCODBatch.STATUS_CANCELLED)
        response = self.client.get(reverse("provincecod:batch_print", args=[batch.pk]))
        self.assertContains(response, "No orders in this batch.")
        self.assertContains(response, "Cancelled")
        self.assertContains(response, "$0.00")
        self.assertEqual(self.client.get(reverse("provincecod:batch_print", args=[999999])).status_code, 404)
