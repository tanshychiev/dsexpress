"""Regression tests for the actual shared shop-search URL used by Orders."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import resolve

from masterdata import views
from masterdata.models import Seller


class ShopPickerTests(TestCase):
    url = "/api/sellers/autocomplete/"

    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_user(
            username="picker-staff", password="test", is_staff=True
        )
        cls.portal_user = get_user_model().objects.create_user(
            username="picker-portal", password="test"
        )
        cls.shop = Seller.objects.create(
            name="Hag Store", code="260038", phone="012345678"
        )
        cls.inactive = Seller.objects.create(
            name="Hag Old", code="260099", is_active=False
        )
        Seller.objects.bulk_create([
            Seller(name=f"Shop {i:03d}", code=f"D{i:03d}")
            for i in range(95)
        ])

    def setUp(self):
        self.client.force_login(self.staff)

    def request(self, **params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["items"], data["results"])
        return data

    def test_actual_url_initial_blank_and_pagination(self):
        self.assertIs(resolve(self.url).func, views.seller_autocomplete)
        pages = [self.request(page=i, q="") for i in (1, 2, 3, 4)]
        self.assertEqual([len(p["results"]) for p in pages], [40, 40, 16, 0])
        self.assertEqual([p["has_more"] for p in pages], [True, True, False, False])
        self.assertEqual(pages[0]["count"], 96)
        ids = [r["id"] for p in pages for r in p["results"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn(self.shop.id, ids)
        self.assertNotIn(self.inactive.id, ids)

    def test_name_code_phone_combined_label_and_khmer_digits(self):
        self.assertIn(self.shop.id, [r["id"] for r in self.request(page=1, q="H")["results"]])
        for q in ("hag", "260038", "012345", "260038 · Hag Store", "២៦០០៣៨"):
            with self.subTest(q=q):
                data = self.request(page=1, q=q)
                self.assertEqual([r["id"] for r in data["results"]], [self.shop.id])
                self.assertEqual(data["results"][0]["phone"], self.shop.phone)
        self.assertEqual(self.request(page=1, q="missing")["results"], [])

    def test_historical_orders_can_find_inactive_shop(self):
        data = self.request(page=1, q="Hag", include_inactive="1")
        self.assertEqual([r["id"] for r in data["results"]], [self.shop.id, self.inactive.id])
        self.assertFalse(data["results"][1]["is_active"])

    def test_legacy_search_preserves_shape_and_limit(self):
        self.assertEqual(self.request(q="")["items"], [])
        self.assertEqual(len(self.request(q="Shop")["items"]), 10)
        self.assertEqual(self.request(q="Hag")["items"][0]["id"], self.shop.id)

    def test_paginated_directory_not_exposed_to_portal_users(self):
        self.client.force_login(self.portal_user)
        response = self.client.get(self.url, {"q": "", "page": 1})
        self.assertIn(response.status_code, (302, 403))
        self.client.logout()
        response = self.client.get(self.url, {"q": "", "page": 1})
        self.assertIn(response.status_code, (302, 403))

    def test_invalid_page_and_bounded_query(self):
        self.assertEqual(self.request(page="invalid", q="Hag")["page"], 1)
        self.assertEqual(self.request(page=-1, q="Hag")["page"], 1)
        self.assertEqual(self.request(page=1, q="x" * 1000)["results"], [])
