from datetime import date, datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import TestCase, RequestFactory
from django.utils import timezone
from django.urls import reverse
from openpyxl import load_workbook

from masterdata.models import Seller
from orders.models import Order
from inventory.models import StockProduct, StockMovement, StockSnapshot, OrderStockItem, OrderStockLink
from inventory.services import update_order_status_fields, auto_link_order_stock, current_available_qty, reserved_qty, set_order_stock_items, confirm_stock
from inventory.ledger_v10 import build_ledger, inspect_order, workbook_response, TZ


class LedgerV10Tests(TestCase):
    def setUp(self):
        self.shop=Seller.objects.create(code="260038",name="Jee Neth",phone="012345678")
        self.prom=StockProduct.objects.create(seller=self.shop,name="Prom",sku="PROM")
        self.vip=StockProduct.objects.create(seller=self.shop,name="VIP Prom",sku="VIP")
        for p in (self.prom,self.vip):
            StockMovement.objects.create(seller=self.shop,product=p,movement_type=StockMovement.STOCK_IN,qty_delta=120)
        self.user=get_user_model().objects.create_superuser(username="owner",password="test",email="local@example.invalid")
    def order(self,desc,qty,**kwargs):
        return Order.objects.create(seller=self.shop,tracking_no=f"TEST{Order.objects.count()+1}",product_desc=desc,quantity=qty,**kwargs)
    def test_plain_and_mixed_auto_match_exact_products(self):
        o=self.order("Prom x4 + VIP PROM x2",6)
        auto_link_order_stock(o)
        self.assertEqual(current_available_qty(self.prom),116)
        self.assertEqual(current_available_qty(self.vip),118)
        self.assertEqual(reserved_qty(self.prom),4)
        self.assertEqual(reserved_qty(self.vip),2)
        o.status=Order.STATUS_DELIVERED;o.save()
        self.assertEqual(current_available_qty(self.prom),116)
        self.assertEqual(reserved_qty(self.prom),0)
        self.assertIsNone(inspect_order(o))
    def test_quantity_only_single_edit_delta_and_description(self):
        o=self.order("Prom x4",4);auto_link_order_stock(o)
        before=StockMovement.objects.filter(order=o).count()
        o.refresh_from_db();o.quantity=6;o.save()
        self.assertEqual(current_available_qty(self.prom),114)
        self.assertEqual(StockMovement.objects.filter(order=o).count(),before+1)
        self.assertEqual(StockMovement.objects.filter(order=o).latest("id").qty_delta,-2)
        o.refresh_from_db();self.assertEqual(o.product_desc,"Prom x6")
        self.assertIsNone(inspect_order(o))
    def test_delivered_description_edit_and_return_once(self):
        o=self.order("Prom x4",4);auto_link_order_stock(o)
        o.status=Order.STATUS_DELIVERED;o.save()
        o.refresh_from_db();o.product_desc="VIP Prom x3";o.quantity=3;o.save()
        self.assertEqual(current_available_qty(self.prom),120)
        self.assertEqual(current_available_qty(self.vip),117)
        o.status=Order.STATUS_RETURNED;o.save()
        self.assertEqual(current_available_qty(self.vip),120)
        o.save()
        self.assertEqual(current_available_qty(self.vip),120)
    def test_status_reopen_and_mixed_return_not_double(self):
        o=self.order("Prom x4 + VIP Prom x2",6);auto_link_order_stock(o)
        o.status=Order.STATUS_DELIVERED;o.save()
        o.status=Order.STATUS_CREATED;o.save()
        self.assertEqual(current_available_qty(self.prom),116);self.assertEqual(reserved_qty(self.prom),4)
        o.status=Order.STATUS_RETURNED;o.save()
        self.assertEqual(current_available_qty(self.prom),120)
        o.status=Order.STATUS_VOID;o.save()
        self.assertEqual(current_available_qty(self.prom),120)
        o.status=Order.STATUS_CREATED;o.save()
        self.assertEqual(current_available_qty(self.prom),116)
    def test_unknown_edit_rolls_back_order_and_stock(self):
        o=self.order("Prom x4",4);auto_link_order_stock(o)
        o.refresh_from_db();o.product_desc="unknown x7";o.quantity=7
        with self.assertRaises(ValueError):o.save()
        o.refresh_from_db()
        self.assertEqual(o.quantity,4);self.assertEqual(o.product_desc,"Prom x4")
        self.assertEqual(current_available_qty(self.prom),116)
    def test_invalid_picker_never_partially_reserves(self):
        o=self.order("Prom",4);auto_link_order_stock(o)
        with self.assertRaises(ValueError):
            set_order_stock_items(o,[{"product_id":self.vip.pk,"qty":1},{"product_id":999999,"qty":3}])
        self.assertEqual(current_available_qty(self.prom),116)
        self.assertEqual(current_available_qty(self.vip),120)
    def test_ledger_date_opening_and_confirmation(self):
        StockMovement.objects.filter(product=self.prom).delete()
        first=datetime(2026,12,1,0,tzinfo=TZ)
        StockMovement.objects.create(seller=self.shop,product=self.prom,movement_type=StockMovement.STOCK_IN,qty_delta=120,created_at=first-timedelta(seconds=1))
        for delta,kind,stamp in [(120,StockMovement.STOCK_IN,first+timedelta(days=1)),(-200,StockMovement.ORDER_RESERVED,first+timedelta(days=1,hours=1))]:
            StockMovement.objects.create(seller=self.shop,product=self.prom,movement_type=kind,qty_delta=delta,created_at=stamp)
        StockSnapshot.objects.create(seller=self.shop,product=self.prom,confirmed_qty=50,confirmed_at=first+timedelta(days=1,hours=2))
        daily,details,totals=build_ledger([self.prom],date(2026,12,1),date(2026,12,2))
        self.assertEqual(daily[0]["opening"],120);self.assertEqual(daily[0]["closing"],120)
        self.assertEqual(daily[1]["stock_in"],120);self.assertEqual(daily[1]["stock_out"],200)
        self.assertEqual(daily[1]["snapshot"],10);self.assertEqual(daily[1]["closing"],50)
        self.assertEqual(totals[0]["closing"],current_available_qty(self.prom))
        book=load_workbook(BytesIO(workbook_response(daily,details,totals,[],date(2026,12,1),date(2026,12,2)).content))
        self.assertEqual(book["Daily balances"]["K3"].value,50)
        self.assertEqual(book["Daily balances"]["A3"].value.date(),date(2026,12,2))
    def test_audit_safe_only_before_count_and_repair(self):
        o=self.order("Prom x4",4) # intentionally absent stock link
        issue=inspect_order(o);self.assertTrue(issue["safe"]);self.assertEqual(issue["difference"][self.prom.pk],-4)
        self.client.force_login(self.user)
        url=reverse("inventory:repair_stock_order",args=[o.pk])
        response=self.client.post(url,{"signature":issue["signature"]},secure=True)
        self.assertEqual(response.status_code,302)
        self.assertEqual(current_available_qty(self.prom),116)
        self.assertIsNone(inspect_order(o))
        self.client.post(url,{"signature":issue["signature"]},secure=True)
        self.assertEqual(current_available_qty(self.prom),116)
        another=self.order("Prom x2",2)
        confirm_stock(product=self.prom,real_qty=111)
        self.assertFalse(inspect_order(another)["safe"])
    def test_direct_province_status_updates_sync(self):
        o=self.order("Prom x4",4)
        auto_link_order_stock(o)
        update_order_status_fields(o.pk,status="SENT",updated_by=self.user)
        self.assertEqual(current_available_qty(self.prom),116)
        update_order_status_fields(o.pk,status="DELIVERED",updated_by=self.user)
        self.assertEqual(reserved_qty(self.prom),0)
        update_order_status_fields(o.pk,status="RETURNED",updated_by=self.user)
        self.assertEqual(current_available_qty(self.prom),120)
        update_order_status_fields(o.pk,status="RETURNED",updated_by=self.user)
        self.assertEqual(current_available_qty(self.prom),120)
