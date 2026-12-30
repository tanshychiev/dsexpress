from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from masterdata.models import Seller
from orders.models import Order
from inventory.models import StockProduct, StockProductGroup, StockMovement
from inventory.services import auto_link_order_stock, current_available_qty, reserved_qty, get_seller_current_stock
from inventory.product_groups import split_stock_rows


class ProductGroupTests(TestCase):
    def setUp(self):
        self.shop = Seller.objects.create(name="Jee Neth", code="260038")
        self.other = Seller.objects.create(name="Another shop", code="260039")
        self.user = get_user_model().objects.create_superuser(username="owner", password="test", email="test@example.invalid")
        self.client.force_login(self.user)
        self.children = []
        for size, qty in (("S", 10), ("M", 5), ("XL", 5)):
            p = StockProduct.objects.create(seller=self.shop, name="Original " + size, product_type=size, sku="PROM-" + size)
            StockMovement.objects.create(seller=self.shop, product=p, movement_type=StockMovement.STOCK_IN, qty_delta=qty)
            self.children.append(p)
        self.url = reverse("inventory:product_groups")
        self.list_url = reverse("inventory:list")

    def assign(self, **changes):
        data = dict(action="assign", seller_id=self.shop.pk, parent_group_id="new",
                    new_parent_name="Prom", product_ids=[p.pk for p in self.children])
        data.update(changes)
        return self.client.post(self.url, data)

    def test_existing_stock_and_order_link_preserved(self):
        p = self.children[0]
        order = Order.objects.create(seller=self.shop, tracking_no="PROM-TEST", product_desc=p.name+" x2", quantity=2)
        auto_link_order_stock(order)
        before = list(StockMovement.objects.order_by("pk").values())
        self.assertEqual(reserved_qty(p), 2)
        self.assertEqual(self.assign().status_code, 302)
        self.assertEqual(list(StockMovement.objects.order_by("pk").values()), before)
        for p in self.children:
            p.refresh_from_db()
            self.assertEqual(p.variant_label, p.product_type)
            self.assertEqual(p.parent_group.name, "Prom")
        result = self.client.get(self.list_url, {"seller_id":self.shop.pk})
        self.assertEqual(result.status_code, 200)
        group = result.context["groups"][0]
        self.assertEqual((group["current_qty"],group["reserved_qty"],group["available_qty"]),(20,2,18))
        self.assertEqual(result.context["page_obj"].paginator.count,1)
        self.assertContains(result,"Manage variants")
        order.status = Order.STATUS_DELIVERED
        order.save()
        groups, _ = split_stock_rows(get_seller_current_stock(self.shop))
        self.assertEqual((groups[0]["current_qty"],groups[0]["reserved_qty"],groups[0]["available_qty"]),(18,0,18))
        self.assertEqual(current_available_qty(self.children[0]), 8)

    def test_search_full_family_but_picker_only_real_matches(self):
        self.assign()
        response=self.client.get(self.list_url,{"seller_id":self.shop.pk,"q":"PROM-XL"})
        self.assertEqual(len(response.context["rows"]),3)
        self.assertEqual(response.context["groups"][0]["current_qty"],20)
        api=self.client.get(reverse("inventory:stock_products_api"),{"seller_id":self.shop.pk,"q":"Prom"}).json()
        results = api["results"] if isinstance(api,dict) else api
        self.assertEqual({r["id"] for r in results},{p.pk for p in self.children})
        self.assertEqual({r["display_name"] for r in results},{"Prom / S","Prom / M","Prom / XL"})
        self.assertEqual({r["name"] for r in results},{p.name for p in self.children})
        response=self.client.get(self.url,{"seller_id":self.shop.pk,"group_id":StockProductGroup.objects.get().pk})
        self.assertContains(response,"Original XL")
        self.assertContains(response,"Save selected variants")

    def test_cross_shop_validation_and_no_partial_change(self):
        other=StockProduct.objects.create(seller=self.other,name="Other")
        self.assign(product_ids=[self.children[0].pk,other.pk])
        self.assertFalse(StockProductGroup.objects.exists())
        self.assertFalse(StockProduct.objects.filter(parent_group__isnull=False).exists())
        group=StockProductGroup.objects.create(seller=self.other,name="Foreign")
        self.assign(parent_group_id=group.pk)
        self.assertFalse(StockProduct.objects.filter(parent_group__isnull=False).exists())
        self.children[0].parent_group=group
        with self.assertRaises(ValidationError):
            self.children[0].save()

    def test_move_rename_detach_and_duplicate_name(self):
        self.assign()
        group=StockProductGroup.objects.get()
        before=StockMovement.objects.count()
        self.assign(new_parent_name="pRoM")
        self.assertEqual(StockProductGroup.objects.count(),1)
        self.assign(action="rename",group_id=group.pk,rename_to="Prom Gel")
        group.refresh_from_db();self.assertEqual(group.name,"Prom Gel")
        self.assign(parent_group_id="new",new_parent_name="Other parent",product_ids=[self.children[0].pk])
        self.children[0].refresh_from_db()
        self.assertEqual(self.children[0].parent_group.name,"Other parent")
        self.assign(action="detach",product_ids=[self.children[0].pk])
        self.children[0].refresh_from_db()
        self.assertIsNone(self.children[0].parent_group_id)
        self.assertEqual(self.children[0].product_type,"S")
        self.assertEqual(StockMovement.objects.count(),before)

    def test_staff_only_and_negative_child_is_not_clamped(self):
        self.assign()
        StockMovement.objects.create(seller=self.shop,product=self.children[1],movement_type=StockMovement.STOCK_IN,qty_delta=-7)
        group=self.client.get(self.list_url,{"seller_id":self.shop.pk}).context["groups"][0]
        self.assertEqual(group["available_qty"],13)
        self.assertEqual(group["negative_count"],1)
        user=get_user_model().objects.create_user(username="seller",password="test")
        self.client.force_login(user)
        self.assertEqual(self.assign(action="detach").status_code,302)
        self.assertEqual(StockProduct.objects.filter(parent_group__isnull=False).count(),3)

    def test_portal_mobile_desktop_group_totals_and_seller_isolation(self):
        from unittest.mock import patch
        from customerportal import views, views_computer
        self.assign()
        outside=StockProduct.objects.create(seller=self.other,name="Outside stock",sku="OUTSIDE")
        StockMovement.objects.create(seller=self.other,product=outside,movement_type=StockMovement.STOCK_IN,qty_delta=999)
        with patch.object(views,"_get_logged_in_seller",return_value=self.shop):
            response=self.client.get(reverse("portal:stock"))
            self.assertEqual(response.status_code,200)
            self.assertContains(response,"portal-stock-group")
            self.assertContains(response,"Prom / S")
            self.assertNotContains(response,"Outside stock")
            self.assertEqual(response.context["stock_groups"][0]["current_qty"],20)
        with patch.object(views_computer,"_get_logged_in_seller",return_value=self.shop):
            response=self.client.get(reverse("portal:computer_inventory"),{"q":"PROM-XL"})
            self.assertEqual(response.status_code,200)
            self.assertContains(response,"Prom / XL")
            self.assertEqual(response.context["total_current"],20)
            self.assertEqual(response.context["total_products"],3)
            self.assertEqual(response.context["stock_groups"][0]["current_qty"],20)

    def test_sheet_picker_preserves_import_name(self):
        from orders.views_sheet import order_sheet_products
        from django.test import RequestFactory
        import json
        self.assign()
        request=RequestFactory().get("/products/",{"code":self.shop.code})
        request.user=self.user
        result=json.loads(order_sheet_products(request).content)
        self.assertEqual({p["display_name"] for p in result["products"]},{"Prom / S","Prom / M","Prom / XL"})
        self.assertEqual({p["value"] for p in result["products"]},{p.name for p in self.children})

    def test_grouped_sku_history_and_new_stock(self):
        self.assign()
        p=self.children[0]
        StockMovement.objects.create(seller=self.shop,product=p,movement_type=StockMovement.STOCK_IN,qty_delta=3)
        response=self.client.get(self.list_url,{"seller_id":self.shop.pk})
        self.assertEqual(response.context["groups"][0]["current_qty"],23)
        response=self.client.get(reverse("inventory:history_products"),{"seller_id":self.shop.pk,"q":"Prom"})
        self.assertEqual(len(response.json()["results"]),3)
        self.assertEqual(self.client.get(reverse("inventory:stock_ledger"),{"seller_id":self.shop.pk,"product_id":p.pk}).status_code,200)

    def test_customer_inventory_workbook_keeps_parents_separate(self):
        from unittest.mock import patch
        from io import BytesIO
        from openpyxl import load_workbook
        from customerportal import views_computer
        from inventory.models import InventorySellerSetting
        self.assign()
        with patch.object(views_computer,"_get_logged_in_seller",return_value=self.shop):
            response=self.client.get(reverse("portal:computer_inventory"),{"q":"Prom XL","format":"xlsx"})
            self.assertEqual(response.status_code,200)
            workbook=load_workbook(BytesIO(response.content))
            self.assertEqual(workbook["Stock by SKU"].max_row,5)
            self.assertEqual(workbook["Stock by SKU"]["E5"].value,20)
            self.assertEqual(workbook["Parent summaries"]["C2"].value,20)
            InventorySellerSetting.objects.filter(seller=self.shop).update(show_stock_in_portal=False)
            self.assertEqual(self.client.get(reverse("portal:computer_inventory"),{"format":"xlsx"}).status_code,403)
