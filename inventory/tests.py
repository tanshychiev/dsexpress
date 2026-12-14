from datetime import datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase
from openpyxl import Workbook

from masterdata.models import Seller
from orders.models import Order, BulkUpdateRow
from orders.views import bulk_update
from .models import StockProduct, StockMovement, OrderStockLink
from .services import current_available_qty, set_order_stock, set_order_stock_items
from .views import daily_shop_summary


class InventoryExcelSummaryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="inventory-test", password="test", is_staff=True)
        self.seller = Seller.objects.create(name="Demo shop", code="DEMO")
        self.a = StockProduct.objects.create(seller=self.seller, name="prom", sku="PROM")
        self.b = StockProduct.objects.create(seller=self.seller, name="តង់", sku="TENT")
        for product in (self.a, self.b):
            StockMovement.objects.create(seller=self.seller, product=product, movement_type=StockMovement.STOCK_IN, qty_delta=100)
        self.order = Order.objects.create(seller=self.seller, tracking_no="DS001", product_desc="prom", quantity=2)
        set_order_stock(order=self.order, product=self.a, qty=2)
        self.factory = RequestFactory()

    def upload(self, desc, qty):
        wb = Workbook()
        wb.active.append(["ID", "Tracking", "Product Desc", "Qty"])
        wb.active.append([self.order.pk, self.order.tracking_no, desc, qty])
        out = BytesIO(); wb.save(out)
        request = self.factory.post("/orders/update/", {"file": SimpleUploadedFile("update.xlsx", out.getvalue())})
        request.user = self.user; request.session = {}; request._messages = FallbackStorage(request)
        response = bulk_update(request)
        self.assertEqual(response.status_code, 302)
        self.order.refresh_from_db()
        return BulkUpdateRow.objects.latest("pk").status

    def test_single_change_and_repeat_no_double_deduction(self):
        self.assertEqual(self.upload("តង់", 3), "UPDATED")
        self.assertEqual(current_available_qty(self.a), 100)
        self.assertEqual(current_available_qty(self.b), 97)
        movements = StockMovement.objects.count()
        self.assertEqual(self.upload("តង់", 3), "SKIPPED")
        self.assertEqual(StockMovement.objects.count(), movements)

    def test_mixed_change_and_rollback_on_unknown(self):
        self.assertEqual(self.upload("prom x2 + តង់ x3", 5), "UPDATED")
        self.assertEqual(current_available_qty(self.a), 98)
        self.assertEqual(current_available_qty(self.b), 97)
        self.assertEqual(self.upload("prom x4 + តង់ x1", 5), "UPDATED")
        self.assertEqual(current_available_qty(self.a), 96)
        self.assertEqual(current_available_qty(self.b), 99)
        self.assertEqual(self.upload("prom x4 + missing x2", 6), "ERROR")
        self.assertEqual(self.order.product_desc, "prom x4 + តង់ x1")
        self.assertEqual(current_available_qty(self.a), 96)
        self.assertEqual(current_available_qty(self.b), 99)
        self.assertEqual(self.upload("prom x4 + តង់ x1", 10), "ERROR")
        self.assertEqual(self.order.quantity, 5)

    def test_delivered_order_change(self):
        self.order.status = Order.STATUS_DELIVERED; self.order.save()
        self.assertEqual(self.upload("តង់", 3), "UPDATED")
        self.assertEqual(current_available_qty(self.a), 100)
        self.assertEqual(current_available_qty(self.b), 97)
        self.assertEqual(OrderStockLink.objects.get(order=self.order).reserved_qty, 0)

    def test_daily_summary_window_and_stock_in(self):
        tz = ZoneInfo("Asia/Phnom_Penh")
        start = datetime(2026,12,13,21,tzinfo=tz)
        end = start + timedelta(days=1)
        StockMovement.objects.filter(movement_type=StockMovement.STOCK_IN).update(created_at=start-timedelta(days=1))
        self.order.created_at = start; self.order.save(update_fields=["created_at"])
        set_order_stock_items(self.order, [{"product_id": self.a.pk, "qty": 2}, {"product_id": self.b.pk, "qty": 3}])
        for i, created_at in enumerate((start-timedelta(seconds=1), end, end-timedelta(seconds=1))):
            Order.objects.create(seller=self.seller, tracking_no=f"EDGE{i}", created_at=created_at, product_desc="prom", quantity=1)
        StockMovement.objects.create(seller=self.seller, product=self.a, movement_type=StockMovement.STOCK_IN, qty_delta=7, created_at=start)
        StockMovement.objects.create(seller=self.seller, product=self.a, movement_type=StockMovement.STOCK_IN, qty_delta=99, created_at=end)
        request = self.factory.get("/inventory/daily-summary/", {"seller_id":self.seller.pk,"date":"2026-12-14"})
        request.user = self.user
        # Verify the view's exact context and render its template as well.
        from unittest.mock import patch
        from django.shortcuts import render
        with patch("inventory.views.render", wraps=render) as rendered:
            response = daily_shop_summary(request)
        self.assertEqual(response.status_code, 200)
        data = rendered.call_args.args[2]
        self.assertEqual(data["total_orders"], 2)
        self.assertEqual(data["total_prepare"], 6)
        self.assertEqual(data["total_in"], 7)
        self.assertEqual(data["unlinked_count"], 1)

    def test_merged_view_and_full_downloads(self):
        from django.urls import reverse
        from openpyxl import load_workbook
        tz = ZoneInfo('Asia/Phnom_Penh')
        start = datetime(2026,12,13,21,tzinfo=tz)
        self.order.created_at = start
        self.order.receiver_phone = '012345678'
        self.order.receiver_name = 'Receiver Demo'
        self.order.receiver_address = '=literal text'
        self.order.save(update_fields=['created_at','receiver_phone','receiver_address','receiver_name'])
        for i in range(30):
            Order.objects.create(seller=self.seller, tracking_no=f'FULL{i:02}', created_at=start+timedelta(minutes=i+1), product_desc='prom x2', quantity=2)
        other = Seller.objects.create(name='Other',code='OTHER')
        Order.objects.create(seller=other,tracking_no='OTHERORDER',created_at=start,product_desc='prom',quantity=1)
        StockMovement.objects.filter(movement_type=StockMovement.STOCK_IN).update(created_at=start)
        self.client.force_login(self.user)
        params = {'seller_id':self.seller.pk,'date':'2026-12-14'}
        detail = self.client.get(reverse('inventory:daily_detail'),params)
        self.assertContains(detail,'FULL29')
        self.assertContains(detail,'Receiver Demo')
        self.assertContains(detail,'Download Detail (PDF)')
        self.assertNotContains(detail,'OTHERORDER')
        self.assertContains(detail,'Total prepare —')
        summary = self.client.get(reverse('inventory:daily_summary'),params)
        self.assertContains(summary,'Download Summary (PDF)')
        self.assertContains(summary,'Total prepare — 62 pieces')
        self.assertContains(summary,'Stock in — 200 pieces')
        self.assertContains(summary,'FULL29')
        self.assertContains(summary,'Download Detail (PDF)')
        self.assertContains(summary,'daily-shop-search')
        for mode in ('detail','summary'):
            response = self.client.get(reverse('inventory:daily_'+mode+'_download'),params)
            self.assertEqual(response.status_code,200)
            ws = load_workbook(BytesIO(response.content)).active
            self.assertEqual(ws['B5'].value,31)
            self.assertEqual(ws['B3'].value,'2026-12-14')
            if mode == 'detail':
                self.assertEqual(ws.max_row,37)
                self.assertEqual(ws['E7'].value,'012345678')
                self.assertEqual(ws['D7'].data_type,'s')
                self.assertEqual(ws['C7'].value,'Receiver Demo')
                self.assertEqual(ws['B37'].value,'FULL29')
            else:
                self.assertEqual(ws['B6'].value,62)
                self.assertEqual(ws['B7'].value,200)
                self.assertNotIn('FULL29',str(list(ws.values)))
        self.assertEqual(self.client.get(reverse('inventory:daily_summary_download')).status_code,400)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('inventory:daily_detail_download'),params).status_code,302)

    def test_custom_period_preserved_in_pages_and_exports(self):
        from django.urls import reverse
        from openpyxl import load_workbook
        tz = ZoneInfo('Asia/Phnom_Penh')
        start = datetime(2026,12,14,8,30,tzinfo=tz)
        end = datetime(2026,12,14,11,45,tzinfo=tz)
        self.order.created_at = start
        self.order.receiver_name = 'Custom Receiver'
        self.order.save(update_fields=['created_at','receiver_name'])
        for i, moment in enumerate([start-timedelta(seconds=1), end, end-timedelta(seconds=1)]):
            Order.objects.create(seller=self.seller,tracking_no=f'CUSTOM{i}',created_at=moment,product_desc='prom',quantity=1)
        StockMovement.objects.filter(movement_type=StockMovement.STOCK_IN).update(created_at=start-timedelta(days=1))
        StockMovement.objects.create(seller=self.seller, product=self.a, movement_type=StockMovement.STOCK_IN, qty_delta=9, created_at=start)
        StockMovement.objects.create(seller=self.seller, product=self.a, movement_type=StockMovement.STOCK_IN, qty_delta=40, created_at=end)
        self.client.force_login(self.user)
        params={'seller_id':self.seller.pk,'start':'2026-12-14T08:30','end':'2026-12-14T11:45'}
        for mode in ('detail','summary'):
            response=self.client.get(reverse('inventory:daily_'+mode),params)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.context['total_orders'],2)
            self.assertEqual(response.context['total_in'],9)
            self.assertContains(response,'start=2026-12-14T08%3A30')
            self.assertContains(response,'end=2026-12-14T11%3A45')
            exported=self.client.get(reverse('inventory:daily_'+mode+'_download'),params)
            ws=load_workbook(BytesIO(exported.content)).active
            self.assertEqual(ws['B4'].value,'2026-12-14 08:30')
            self.assertEqual(ws['C4'].value,'2026-12-14 11:45 (exclusive)')
            self.assertEqual(ws['B5'].value,2)
            if mode=='detail': self.assertEqual(ws['C7'].value,'Custom Receiver')
            else: self.assertEqual(ws['B7'].value,9)
        invalid=dict(params,end=params['start'])
        self.assertEqual(self.client.get(reverse('inventory:daily_summary'),invalid).status_code,400)
        self.assertEqual(self.client.get(reverse('inventory:daily_detail_download'),invalid).status_code,400)

    def test_pdf_downloads_render_correct_sections(self):
        from django.urls import reverse
        from unittest.mock import patch
        from django.template.loader import render_to_string
        self.client.force_login(self.user)
        tz = ZoneInfo('Asia/Phnom_Penh')
        start = datetime(2026,12,13,21,tzinfo=tz)
        self.order.created_at = start
        self.order.receiver_name = 'PDF Receiver'
        self.order.save(update_fields=['created_at','receiver_name'])
        StockMovement.objects.filter(movement_type=StockMovement.STOCK_IN).update(created_at=start)
        params = {'seller_id':self.seller.pk,'date':'2026-12-14','format':'pdf'}
        # Check the HTML sent to PDF rendering without requiring Chromium for the unit suite.
        from django.http import HttpResponse
        def fake_pdf(data):
            html = render_to_string('inventory/daily_shop_summary.html', {**data, 'report_base':'inventory/daily_shop_pdf_base.html', 'pdf_mode':data['mode']})
            if data['mode']=='summary':
                self.assertIn('Total prepare',html)
                self.assertNotIn('PDF Receiver',html)
            else:
                self.assertIn('PDF Receiver',html)
                self.assertNotIn('Total prepare —',html)
            self.assertNotIn('id="daily-shop-search"',html)
            return HttpResponse(b'%PDF-test',content_type='application/pdf')
        with patch('inventory.views._daily_shop_pdf',side_effect=fake_pdf):
            for mode in ('summary','detail'):
                response=self.client.get(reverse('inventory:daily_'+mode+'_download'),params)
                self.assertEqual(response.status_code,200)
                self.assertEqual(response['Content-Type'],'application/pdf')
            invalid=dict(params,start='2026-12-14T12:00',end='2026-12-14T11:00')
            self.assertEqual(self.client.get(reverse('inventory:daily_detail_download'),invalid).status_code,400)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('inventory:daily_summary_download'),params).status_code,302)
