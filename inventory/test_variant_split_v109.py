from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta
from masterdata.models import Seller
from orders.models import Order
from inventory.models import StockProduct, StockProductGroup, StockMovement, StockSnapshot, StockAlias
from inventory.services import current_available_qty, reserved_qty, auto_link_order_stock, get_seller_current_stock, match_product
from inventory.product_groups import split_stock_rows


class VariantSplitTests(TestCase):
    def setUp(self):
        self.shop = Seller.objects.create(name="Jee Neth", code="260038")
        self.source = StockProduct.objects.create(seller=self.shop, name="Prom", sku="PROM-ORIGINAL")
        StockMovement.objects.create(seller=self.shop, product=self.source, movement_type=StockMovement.STOCK_IN, qty_delta=20)
        self.user = get_user_model().objects.create_superuser(username="owner", password="test", email="test@example.invalid")
        self.client.force_login(self.user)
        self.url = reverse("inventory:split_variants", args=[self.source.pk])

    def split(self, **changes):
        data = {"expected_available": "20", "expected_reserved": "0", "expected_group": "0",
                "parent_group_id": "new", "parent_name": "Prom", "variant_name": ["S", "X"], "variant_qty": ["10", "10"]}
        data.update(changes)
        return self.client.post(self.url, data)

    def group(self):
        groups, rows = split_stock_rows(get_seller_current_stock(self.shop))
        self.assertEqual(len(groups), 1)
        return groups[0]

    def test_create_children_and_transfer_without_stock_in_or_out(self):
        response = self.client.get(self.url)
        self.assertContains(response,"Available to split")
        self.assertContains(response,"Confirm split")
        response = self.split()
        self.assertEqual(response.status_code,302)
        self.source.refresh_from_db()
        self.assertEqual(self.source.name,"Prom")
        self.assertEqual(self.source.sku,"PROM-ORIGINAL")
        self.assertEqual(current_available_qty(self.source),0)
        self.assertEqual(self.source.variant_name,"Unallocated (original SKU)")
        group = self.group()
        self.assertEqual(group["current_qty"],20)
        self.assertEqual(group["available_qty"],20)
        self.assertEqual({r["product"].variant_label:r["available_qty"] for r in group["display_rows"]},{"S":10,"X":10})
        self.assertEqual(len(group["zero_original_rows"]),1)
        self.assertEqual(StockMovement.objects.filter(movement_type=StockMovement.STOCK_IN).count(),1)
        movements=StockMovement.objects.filter(movement_type=StockMovement.ADJUSTMENT)
        self.assertEqual(sorted(movements.values_list("qty_delta",flat=True)),[-10,-10,10,10])
        self.assertEqual(len(set(movements.values_list("created_at",flat=True))),1)
        self.assertEqual(len(set(movements.values_list("created_by_id",flat=True))),1)
        self.assertEqual(match_product(self.shop,"Prom S").variant_name,"S")
        self.assertEqual(match_product(self.shop,"Prom X").variant_name,"X")
        self.assertEqual(match_product(self.shop,"PROM-ORIGINAL").pk,self.source.pk)
        response=self.client.get(reverse("inventory:list"),{"seller_id":self.shop.pk})
        self.assertContains(response,"Original SKU · 0 stock")
        self.assertContains(response,"Split / transfer")
        # A repeated submission with the old preview cannot deduct again.
        duplicate=self.split()
        self.assertEqual(duplicate.status_code,200)
        self.assertEqual(StockMovement.objects.count(),5)

    def test_partial_split_and_existing_child_top_up(self):
        self.assertEqual(self.split(variant_qty=["5","5"]).status_code,302)
        self.source.refresh_from_db()
        self.assertEqual(current_available_qty(self.source),10)
        self.assertEqual(self.split(expected_available="10",expected_group=str(self.source.parent_group_id),
                                    variant_name=["S","X"],variant_qty=["5","3"]).status_code,302)
        group=self.group()
        self.assertEqual(group["current_qty"],20)
        self.assertEqual({r["product"].variant_label:r["available_qty"] for r in group["display_rows"]},
                         {"S":10,"X":8,"Unallocated (original SKU)":2})
        self.assertEqual(StockProduct.objects.filter(seller=self.shop).count(),3)

    def test_reserved_stock_stays_with_original_pending_order_and_later_return(self):
        order=Order.objects.create(seller=self.shop,tracking_no="SPLIT-PENDING",product_desc="Prom x4",quantity=4)
        auto_link_order_stock(order)
        self.assertEqual(current_available_qty(self.source),16)
        self.assertEqual(reserved_qty(self.source),4)
        response=self.split(expected_available="16",expected_reserved="4",variant_qty=["10","10"])
        self.assertEqual(response.status_code,200)
        self.assertEqual(StockProductGroup.objects.count(),0)
        self.assertEqual(self.split(expected_available="16",expected_reserved="4",variant_qty=["8","8"]).status_code,302)
        group=self.group()
        self.assertEqual((group["current_qty"],group["reserved_qty"],group["available_qty"]),(20,4,16))
        order.status=Order.STATUS_DELIVERED
        order.save()
        self.assertEqual(self.group()["current_qty"],16)
        order.refresh_from_db()
        order.status=Order.STATUS_RETURNED
        order.save()
        group=self.group()
        self.assertEqual(group["current_qty"],20)
        self.assertEqual(current_available_qty(self.source),4)
        self.assertEqual(reserved_qty(self.source),0)

    def test_invalid_quantities_labels_and_future_confirmation_roll_back(self):
        for kwargs in ({"variant_qty":["21","1"]},{"variant_qty":["-1","1"]},{"variant_qty":["1.5","1"]},
                       {"variant_name":["S"," s "],"variant_qty":["5","5"]},{"expected_available":"19"}):
            self.assertEqual(self.split(**kwargs).status_code,200)
            self.assertFalse(StockProductGroup.objects.exists())
            self.assertEqual(StockProduct.objects.count(),1)
            self.assertEqual(StockMovement.objects.count(),1)
        StockSnapshot.objects.create(seller=self.shop,product=self.source,confirmed_qty=20,confirmed_at=timezone.now()+timedelta(days=1))
        self.assertEqual(self.split().status_code,200)
        self.assertFalse(StockProductGroup.objects.exists())
        self.assertEqual(current_available_qty(self.source),20)

    def test_duplicate_product_or_alias_and_cross_seller_parent_blocked(self):
        other=Seller.objects.create(name="Other",code="OTHER")
        group=StockProductGroup.objects.create(seller=other,name="Prom")
        self.assertEqual(self.split(parent_group_id=str(group.pk)).status_code,200)
        self.assertFalse(StockProductGroup.objects.filter(seller=self.shop).exists())
        collision=StockProduct.objects.create(seller=self.shop,name="Prom X")
        self.assertEqual(self.split().status_code,200)
        self.assertEqual(StockProduct.objects.filter(seller=self.shop).count(),2)
        self.assertFalse(StockProductGroup.objects.filter(seller=self.shop).exists())
        self.assertEqual(current_available_qty(self.source),20)
        collision.name="Other product";collision.save()
        StockAlias.objects.create(seller=self.shop,product=collision,alias_text="Prom S")
        self.assertEqual(self.split().status_code,200)
        self.assertEqual(StockMovement.objects.count(),1)

    def test_customer_summary_hides_only_zero_original_and_returns_it_if_stock_arrives(self):
        from customerportal import views,views_computer
        self.split()
        with patch.object(views,"_get_logged_in_seller",return_value=self.shop):
            result=self.client.get(reverse("portal:stock"))
            self.assertContains(result,"Prom")
            self.assertContains(result,"2 Variants")
            self.assertNotContains(result,"PROM-ORIGINAL")
            StockMovement.objects.create(seller=self.shop,product=self.source,movement_type=StockMovement.RETURN_GOOD,qty_delta=4)
            result=self.client.get(reverse("portal:stock"))
            self.assertContains(result,"PROM-ORIGINAL")
            self.assertEqual(result.context["total_current"],24)

    def test_nonstaff_cannot_split(self):
        user=get_user_model().objects.create_user(username="customer",password="test")
        self.client.force_login(user)
        self.assertEqual(self.split().status_code,302)
        self.assertFalse(StockProductGroup.objects.exists())
