from io import BytesIO
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase
from django.urls import reverse
from openpyxl import Workbook
from masterdata.models import Seller
from inventory.models import StockProduct, StockMovement, OrderStockItem, OrderStockLink
from inventory.services import current_available_qty, set_order_stock, set_order_stock_items
from orders.models import Order, BulkUpdateBatch, BulkUpdateRow
from orders.views import bulk_update, bulk_update_batch_detail, order_trash
from django.template.loader import render_to_string

class BulkChangesTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username='patchtest',password='test',email='test@example.invalid')
        self.old = Seller.objects.create(name='Old Shop',code='OLD')
        self.new = Seller.objects.create(name='New Shop',code='NEW')
        self.products = {}
        for shop in (self.old,self.new):
            for name in ('Prom','Tent'):
                product=StockProduct.objects.create(seller=shop,name=name,sku=name.upper())
                StockMovement.objects.create(seller=shop,product=product,movement_type=StockMovement.STOCK_IN,qty_delta=100)
                self.products[shop.pk,name] = product
        self.order=Order.objects.create(seller=self.old,seller_code='OLD',tracking_no='TEST-SHIP-1',product_desc='Prom',quantity=2,receiver_name='Receiver A',receiver_phone='012345678',receiver_address='Location A',reason='Reason A',price=25)
        set_order_stock(order=self.order,product=self.products[self.old.pk,'Prom'],qty=2)
        self.rf=RequestFactory()

    def upload(self, data):
        wb=Workbook(); wb.active.append(['ID','Tracking',*data.keys()]);wb.active.append([self.order.pk,self.order.tracking_no,*data.values()]);out=BytesIO();wb.save(out)
        req=self.rf.post('/orders/update/',{'file':SimpleUploadedFile('test.xlsx',out.getvalue())});req.user=self.user;req.session={};req._messages=FallbackStorage(req)
        response=bulk_update(req);self.assertEqual(response.status_code,302);self.order.refresh_from_db();return BulkUpdateRow.objects.latest('pk')

    def test_shop_transfer_and_reupload(self):
        data={'Shop':'New Shop','Shop Code':'NEW','Receiver Phone':'098765432'}
        r=self.upload(data);self.assertEqual(r.status,'UPDATED');self.assertEqual(self.order.seller_id,self.new.pk);self.assertEqual(self.order.seller_code,'NEW');self.assertEqual(r.tracking_no,self.order.tracking_no)
        self.assertEqual(r.before()['shop_name'],'Old Shop');self.assertEqual(r.after()['shop_name'],'New Shop')
        self.assertEqual(current_available_qty(self.products[self.old.pk,'Prom']),100);self.assertEqual(current_available_qty(self.products[self.new.pk,'Prom']),98)
        movements=StockMovement.objects.count();self.assertEqual(self.upload(data).status,'SKIPPED');self.assertEqual(StockMovement.objects.count(),movements)

    def test_conflict_unknown_and_locked_rollback(self):
        for data in ({'Shop':'Old Shop','Shop Code':'NEW'},{'Shop Code':'UNKNOWN'}):
            self.assertEqual(self.upload(data).status,'ERROR');self.assertEqual(self.order.seller_id,self.old.pk)
        self.order.is_locked=True;self.order.save(update_fields=['is_locked']);self.assertEqual(self.upload({'Shop Code':'NEW'}).status,'ERROR');self.assertEqual(current_available_qty(self.products[self.old.pk,'Prom']),98)

    def test_mixed_transfer(self):
        set_order_stock_items(self.order,[{'product_id':self.products[self.old.pk,'Prom'].pk,'qty':2},{'product_id':self.products[self.old.pk,'Tent'].pk,'qty':3}]);self.order.refresh_from_db()
        self.assertEqual(self.upload({'Shop Code':'NEW'}).status,'UPDATED');self.assertEqual(set(OrderStockItem.objects.filter(order=self.order).values_list('seller_id',flat=True)),{self.new.pk});self.assertEqual(current_available_qty(self.products[self.old.pk,'Prom']),100);self.assertEqual(current_available_qty(self.products[self.old.pk,'Tent']),100);self.assertEqual(current_available_qty(self.products[self.new.pk,'Prom']),98);self.assertEqual(current_available_qty(self.products[self.new.pk,'Tent']),97)

    def test_history_old_and_new(self):
        r=self.upload({'Receiver Name':'Receiver B'});batch=r.batch
        BulkUpdateRow.objects.create(batch=batch,order=self.order,status='UPDATED',before_json=str({'qty':2,'price':'25.0'}),after_json=str({'qty':3,'price':'25.00'}))
        BulkUpdateRow.objects.create(batch=batch,order=self.order,status='SKIPPED',before_json='{}',after_json='{}')
        req=self.rf.get('/');req.user=self.user;req.session={}
        res=bulk_update_batch_detail(req,batch.pk);self.assertContains(res,'Receiver A');self.assertContains(res,'Receiver B');self.assertContains(res,'2 changed rows');self.assertNotContains(res,'Location A');self.assertNotContains(res,'Reason A');self.assertNotContains(res,'25.00');self.assertContains(res,'TEST-SHIP-1')

    def test_trash_and_report_links(self):
        html=render_to_string('reports/delivery_report.html',{'seller_summaries':[{'rows':[self.order],'seller_key':'Old Shop'}],'show_results':True,'mode':'PENDING'})
        self.assertIn(reverse('order_detail',args=[self.order.pk]),html)
        self.order.is_deleted=True;self.order.save(update_fields=['is_deleted']);req=self.rf.get('/?search=1');req.user=self.user;req.session={};res=order_trash(req)
        for val in ('Location A','012345678','Receiver A','Prom','Reason A','25.00'):
            self.assertContains(res,val)

    def test_invoice_customer_schema(self):
        from invoices.models import InvoiceCustomer
        self.assertEqual(InvoiceCustomer.objects.count(),0)
