from datetime import datetime
from decimal import Decimal
from io import BytesIO
from zoneinfo import ZoneInfo
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook
from masterdata.models import Seller
from orders.models import Order
from .models import StockMovement as M, StockProduct, StockSnapshot
from .services import set_order_stock, current_available_qty, mark_order_delivered


class InventoryHistoryV4Tests(TestCase):
    def setUp(self):
        self.staff=get_user_model().objects.create_user(username='history_staff',password='test',is_staff=True)
        self.customer=get_user_model().objects.create_user(username='history_customer',password='test')
        self.shop=Seller.objects.create(name='Demo stock shop',code='HST')
        self.other=Seller.objects.create(name='Other shop',code='OTHER')
        self.a=StockProduct.objects.create(seller=self.shop,name='Green Shirt',sku='GREEN')
        self.b=StockProduct.objects.create(seller=self.other,name='Hidden stock',sku='HIDDEN')
        self.client.force_login(self.staff)
        self.client.cookies['ds_language']='en'
        self.history=reverse('inventory:history')
        self.export=reverse('inventory:history_export')
        self.search=reverse('inventory:history_products')
        self.tz=ZoneInfo('Asia/Phnom_Penh')

    def dt(self,day,hour=0,minute=0):
        return datetime(2026,12,day,hour,minute,tzinfo=self.tz)

    def movement(self,product,kind,qty,when=None,**extra):
        return M.objects.create(seller=product.seller,product=product,movement_type=kind,qty_delta=qty,
                                created_at=when or self.dt(24,8),created_by=self.staff,**extra)

    def test_choose_stock_first_and_main_inventory_search(self):
        self.movement(self.a,M.STOCK_IN,11,note='visible-only-after-selection')
        self.movement(self.b,M.STOCK_IN,99,note='private-other-stock')
        response=self.client.get(self.history)
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Choose inventory to see history')
        self.assertNotContains(response,'visible-only-after-selection')
        self.assertEqual(response.context['summary']['count'],0)
        self.assertEqual(self.client.get(self.export).status_code,302)
        page=self.client.get(self.history,{'product_search':'GREEN'})
        self.assertContains(page,'Choose your inventory')
        self.assertContains(page,'Green Shirt')
        self.assertNotContains(page,'private-other-stock')
        self.assertEqual(page.context['summary']['count'],0)
        page=self.client.get(self.history,{'product_id':self.a.pk})
        self.assertContains(page,'visible-only-after-selection')
        self.assertNotContains(page,'private-other-stock')
        self.assertEqual(page.context['summary']['count'],1)
        self.assertEqual(page.context['period'],'all')
        self.assertEqual(self.client.get(reverse('inventory:list')).context['rows'],[])
        main=self.client.get(reverse('inventory:list'),{'q':'GREEN'})
        self.assertEqual([r['product_id'] for r in main.context['rows']],[self.a.pk])
        self.assertFalse(self.client.get(self.history,{'product_id':self.a.pk,'seller_id':self.other.pk}).context['ready'])

    def test_search_and_permissions(self):
        self.b.is_active=False;self.b.save()
        self.assertEqual(self.client.get(self.search).json()['results'],[])
        self.assertEqual([p['id'] for p in self.client.get(self.search,{'q':'HIDDEN'}).json()['results']],[self.b.pk])
        self.assertEqual(self.client.get(self.search,{'seller_id':self.shop.pk,'q':'HIDDEN'}).json()['results'],[])
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(self.history,{'product_id':self.a.pk}).status_code,302)
        self.assertEqual(self.client.get(self.export,{'product_id':self.a.pk}).status_code,302)
        self.assertIn(self.client.get(self.search,{'q':'GREEN'}).status_code,(302,403))

    def test_reserve_and_delivery_not_deducted_twice(self):
        self.movement(self.a,M.STOCK_IN,100)
        order=Order.objects.create(seller=self.shop,tracking_no='DS-PREPARE',product_desc='Green Shirt',quantity=4,cod=Decimal('10.00'))
        set_order_stock(order=order,product=self.a,qty=4,actor=self.staff)
        self.assertEqual(current_available_qty(self.a),96)
        mark_order_delivered(order,actor=self.staff)
        self.assertEqual(current_available_qty(self.a),96)
        page=self.client.get(self.history,{'order_id':order.pk})
        self.assertContains(page,'Prepared / Reserved')
        self.assertContains(page,'Delivery confirmation')
        self.assertEqual(page.context['summary']['net'],-4)
        self.assertEqual(page.context['summary']['delivered'],1)
        self.assertEqual(page.context['summary']['decrease'],4)

    def test_ledger_snapshot_and_hidden_movements(self):
        self.movement(self.a,M.STOCK_IN,100,self.dt(23,23,59))
        reserved=self.movement(self.a,M.ORDER_RESERVED,-5,self.dt(24,9))
        self.movement(self.a,M.ADJUSTMENT,-5,self.dt(24,9,59))
        StockSnapshot.objects.create(seller=self.shop,product=self.a,confirmed_qty=80,confirmed_at=self.dt(24,10))
        self.movement(self.a,M.CONFIRM,0,self.dt(24,10))
        returned=self.movement(self.a,M.RETURN_GOOD,10,self.dt(24,11))
        self.movement(self.a,M.STOCK_IN,3,self.dt(25,0))
        page=self.client.get(self.history,{'product_id':self.a.pk,'period':'custom','from_date':'2026-12-24','to_date':'2026-12-24','event':'returns'})
        self.assertEqual(page.status_code,200)
        self.assertEqual(page.context['summary']['count'],1)
        self.assertEqual(page.context['ledger']['opening'],100)
        self.assertEqual(page.context['ledger']['closing'],90)
        self.assertEqual(page.context['ledger']['reset_difference'],-10)
        self.assertEqual(page.context['ledger']['available'],93)
        row=page.context['page_obj'].object_list[0]
        self.assertEqual(row.pk,returned.pk)
        self.assertEqual(row.balance_after,90)
        self.assertContains(page,'Snapshot reconciliation difference')
        self.assertContains(page,'Available after')
        wrong=self.client.get(self.history,{'product_id':self.a.pk,'period':'custom','from_date':'2026-12-25','to_date':'2026-12-24'})
        self.assertFalse(wrong.context['ready'])
        self.assertContains(wrong,'Choose a valid start and end date.')

    def test_full_filtered_export_and_pagination(self):
        for i in range(56):
            self.movement(self.a,M.STOCK_IN,1,note='=2+2' if i==0 else 'note A & B')
        self.movement(self.a,M.ADJUSTMENT,-1,note='different event')
        self.movement(self.b,M.STOCK_IN,3,note='different shop')
        params={'product_id':self.a.pk,'event':'receipts','period':'all'}
        page=self.client.get(self.history,params)
        self.assertEqual(page.context['summary']['count'],56)
        self.assertEqual(len(page.context['page_obj'].object_list),50)
        self.assertIn('event=receipts',page.context['next_query'])
        self.assertIn('product_id=',page.context['next_query'])
        response=self.client.get(self.export,params)
        self.assertEqual(response.status_code,200)
        wb=load_workbook(BytesIO(b''.join(response.streaming_content)),read_only=True)
        rows=list(wb['Movements'].iter_rows())
        self.assertEqual(len(rows),57)
        self.assertEqual(rows[0][-1].value,'Available after')
        self.assertTrue(all(r[7].value==1 for r in rows[1:]))
        formula=[r[11] for r in rows[1:] if r[11].value=='=2+2']
        self.assertEqual(len(formula),1);self.assertEqual(formula[0].data_type,'s')
        wb.close()
        self.client.cookies['ds_language']='km'
        self.assertContains(self.client.get(self.history,{'product_id':self.a.pk}),'ប្រវត្តិចលនាស្តុក')

    def test_stock_results_paginated_and_product_search_by_shop(self):
        for i in range(51):
            StockProduct.objects.create(seller=self.shop,name=f'Bulk product {i:02}',sku=f'BULK{i:02}')
        result=self.client.get(reverse('inventory:list'),{'seller_id':self.shop.pk})
        self.assertEqual(len(result.context['rows']),50)
        self.assertEqual(result.context['page_obj'].paginator.count,52)
        next_page=self.client.get(reverse('inventory:list'),{'seller_id':self.shop.pk,'page':2})
        self.assertEqual(len(next_page.context['rows']),2)
        self.assertTrue(all(p['seller']==self.shop.name for p in self.client.get(self.search,{'q':'Demo stock shop'}).json()['results']))
