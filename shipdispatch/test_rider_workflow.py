from decimal import Decimal
from io import BytesIO
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from accounts.models import Account
from masterdata.models import Seller, Shipper
from orders.models import Order
from deliverpp.models import SystemSetting, PPDeliveryBatch, PPDeliveryItem, ClearPPCOD
from .models import Assignment, AssignmentItem, ParcelPhoto, DeliveryUpdate, ReturnRecord
from .services import add_parcel, save_collection, control_scan, verify, DispatchError
from .rider_services import batch_summary

class RiderWorkflowTests(TestCase):
    def setup_account(self,name):
        s=Shipper.objects.create(code=name,name=name)
        u=get_user_model().objects.create_user(username=name,password='test-password')
        Account.objects.create(user=u,account_type='shipper',shipper=s)
        return s,u

    def setUp(self):
        self.s,self.rider=self.setup_account('rider_a')
        self.other,self.other_user=self.setup_account('rider_b')
        self.staff=get_user_model().objects.create_superuser(username='staff',password='test-password')
        self.seller=Seller.objects.create(code='S1',name='Demo seller')
        self.rate=SystemSetting.get_solo();self.rate.usd_to_khr_rate=4000;self.rate.save()
        self.o=Order.objects.create(tracking_no='DS001',seller=self.seller,status=Order.STATUS_INBOUND,cod=Decimal('16.00'))
        self.zero=Order.objects.create(tracking_no='DS002',seller=self.seller,status=Order.STATUS_INBOUND,cod=Decimal('0.00'))
        self.ret=Order.objects.create(tracking_no='DS003',seller=self.seller,status=Order.STATUS_INBOUND,cod=Decimal('7.00'))
        for order in (self.o,self.zero,self.ret): add_parcel(self.s,self.rider,order.tracking_no,self.photo('white'))
        self.a=Assignment.objects.get(shipper=self.s)
        save_collection(self.s,self.rider,self.a.pk)
        for order in (self.o,self.zero,self.ret): control_scan(self.a.pk,self.staff,order.tracking_no)
        self.a=verify(self.a.pk,self.staff)
        self.client.force_login(self.rider)
    def photo(self,color):
        f=BytesIO();Image.new('RGB',(40,40),color).save(f,'JPEG')
        return SimpleUploadedFile('parcel.jpg',f.getvalue(),content_type='image/jpeg')
    def post(self,code,mode,**extra):
        return self.client.post(reverse('shipdispatch:workflow_submit'),{'code':code,'mode':mode,'batch_id':self.a.pk,**extra})
    def test_pages_and_permissions(self):
        for endpoint in ('home','delivery','inbound','report_picker','support'):
            response=self.client.get(reverse('shipdispatch:'+endpoint))
            self.assertEqual(response.status_code,200,endpoint)
        self.client.cookies['ds_language']='km'
        self.assertContains(self.client.get(reverse('shipdispatch:inbound')),'ស្កេនឥវ៉ាន់ត្រឡប់')
        self.client.cookies['ds_language']='en'
        self.assertContains(self.client.get(reverse('shipdispatch:delivery')),'Scan Done')
        data=self.client.post(reverse('shipdispatch:workflow_lookup'),{'code':'DS001','batch_id':self.a.pk})
        self.assertEqual(data.status_code,200,data.content)
        self.assertEqual(data.json()['cod'],'16.00')
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.post(reverse('shipdispatch:workflow_lookup'),{'code':'DS001','batch_id':self.a.pk}).status_code,400)
        self.assertEqual(self.post('DS001','done',photo=self.photo('white'),cash_usd='16').status_code,400)
        self.assertEqual(self.client.get(reverse('shipdispatch:staff_rider',args=[self.a.pk])).status_code,403)

    def test_workflow_finish_and_reassignment(self):
        self.assertEqual(self.post('DS001','done',cash_usd='15',cash_khr='4000').status_code,400)
        self.assertEqual(self.post('DS001','done',photo=self.photo('white')).status_code,400)
        result=self.post('DS001','done',photo=self.photo('blue'),cash_usd='15',cash_khr='4000')
        self.assertEqual(result.status_code,200,result.content)
        d=DeliveryUpdate.objects.get(item__order=self.o,kind='DELIVERED')
        self.assertEqual(d.cash_usd,Decimal('15.00'));self.assertEqual(d.cash_khr,4000)
        self.assertEqual(self.post('DS001','done',photo=self.photo('white'),cash_usd='16').status_code,400)
        self.assertEqual(self.post('DS002','done').status_code,400)
        self.assertEqual(self.post('DS002','done',photo=self.photo('white'),cash_usd='1').status_code,400)
        self.assertEqual(self.post('DS002','done',photo=self.photo('white')).status_code,200)
        self.assertEqual(self.post('DS003','inbound').status_code,400)
        self.assertEqual(self.post('DS003','inbound',photo=self.photo('red'),note='Customer unavailable').status_code,200)
        r=ReturnRecord.objects.get(item__order=self.ret)
        self.ret.refresh_from_db();self.assertEqual(self.ret.status,Order.STATUS_OUT_FOR_DELIVERY)
        pp=PPDeliveryItem.objects.get(batch=self.a.pp_batch,order=self.ret)
        self.assertFalse(pp.inbound_scanned);self.assertFalse(pp.ticked)
        self.assertEqual(self.post('DS003','done',photo=self.photo('white'),cash_usd='7').status_code,400)
        summary=batch_summary(self.a);self.assertEqual((summary['done'],summary['returned'],summary['pending']),(2,1,0))
        self.assertEqual(summary['received'],Decimal('16.00'))
        self.assertEqual(self.post('','finish').status_code,200)
        self.a.refresh_from_db();self.assertIsNotNone(self.a.work_finished_at)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse('shipdispatch:staff_rider',args=[self.a.pk])),'Internal staff assistance')
        detail=reverse('clearpp_detail',args=[self.a.pp_batch_id])
        self.assertContains(self.client.get(detail),'Shipper collection records')
        self.assertEqual(self.client.post(detail,{'action':'apply_shipper_drafts'}).status_code,302)
        self.assertEqual(PPDeliveryItem.objects.filter(batch=self.a.pp_batch,ticked=True).count(),2)
        pp.refresh_from_db();self.assertFalse(pp.ticked)
        self.assertEqual(self.client.post(reverse('clearpp_clear_delivery',args=[self.a.pp_batch_id])).status_code,200)
        self.assertEqual(self.client.post(detail,{'action':'finalize_cod','cash_usd':'15','cash_khr':'4000'}).status_code,302)
        self.o.refresh_from_db();self.zero.refresh_from_db();self.ret.refresh_from_db()
        self.assertEqual(self.o.status,Order.STATUS_DELIVERED)
        self.assertEqual(self.zero.status,Order.STATUS_DELIVERED)
        self.assertEqual(self.ret.status,Order.STATUS_INBOUND)
        self.client.force_login(self.rider)
        look=self.client.post(reverse('shipdispatch:collection_lookup'),{'code':'DS003'})
        self.assertEqual(look.status_code,200,look.content)
        self.assertEqual(look.json()['return_photo_id'],r.photo_id)
        add=self.client.post(reverse('shipdispatch:action'),{'code':'DS003','reuse_photo_id':r.photo_id,'new_collection':'1'})
        self.assertEqual(add.status_code,200,add.content);self.assertTrue(add.json()['reused_photo'])
        latest=AssignmentItem.objects.filter(order=self.ret).latest('pk')
        self.assertEqual(latest.photo_id,r.photo_id)
        self.assertEqual(ParcelPhoto.objects.filter(order=self.ret).count(),2)

    def test_staff_override_preserves_evidence(self):
        self.assertEqual(self.post('DS003','inbound',photo=self.photo('red')).status_code,200)
        ret=ReturnRecord.objects.get(item__order=self.ret);photo_id=ret.photo_id
        self.client.force_login(self.staff)
        self.assertEqual(self.post('DS003','done',photo=self.photo('blue'),cash_usd='7').status_code,400)
        self.assertEqual(self.post('DS003','done',photo=self.photo('blue'),cash_usd='7',staff_reason='Confirmed physically delivered').status_code,200)
        ret.refresh_from_db();self.assertIsNotNone(ret.voided_at);self.assertEqual(ret.photo_id,photo_id)
        d=DeliveryUpdate.objects.get(item__order=self.ret,kind='DELIVERED')
        self.assertEqual(d.created_by,self.staff)
        self.assertEqual(self.post('DS003','done',cash_usd='6.50',staff_reason='Correct received amount').status_code,200)
        d.refresh_from_db();self.assertIsNotNone(d.voided_at);self.assertEqual(d.cash_usd,Decimal('7.00'))
        live=DeliveryUpdate.objects.get(item__order=self.ret,kind='DELIVERED',voided_at__isnull=True)
        self.assertEqual(live.cash_usd,Decimal('6.50'));self.assertTrue(live.has_photo)
        self.assertContains(self.client.get(reverse('shipdispatch:staff_rider',args=[self.a.pk])),'Correction history')
        self.ret.refresh_from_db();self.assertEqual(self.ret.status,Order.STATUS_OUT_FOR_DELIVERY)
    def test_report_uses_existing_internal_inbox(self):
        lookup=self.client.get(reverse('shipdispatch:report_picker'),{'code':'DS003','ajax':'1'})
        self.assertEqual(lookup.status_code,200,lookup.content)
        item=AssignmentItem.objects.get(assignment=self.a,order=self.ret)
        response=self.client.post(reverse('shipdispatch:support_order',args=[item.pk]),{'note':'Customer unavailable'})
        self.assertEqual(response.status_code,302,response.content)
        self.assertTrue(DeliveryUpdate.objects.filter(item=item,kind='REMARK',review_status='PENDING').exists())
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse('shipdispatch:remarks')).status_code,200)

    def test_collection_gallery_and_route(self):
        import json
        from .collection_history import collection_rows
        url=reverse('shipdispatch:home')+'?mode=deliver&list=1'
        ordered=list(self.a.items.order_by('pk'))
        ids=[i.pk for i in ordered]
        self.client.cookies['ds_language']='en'
        page=self.client.get(url)
        self.assertEqual(page.status_code,200,page.content[:500])
        self.assertContains(page,'Parcel photos')
        self.assertContains(page,'Demo seller')
        self.assertContains(page,'Mark done',count=4)  # one gallery action plus three order actions
        self.assertContains(page,reverse('shipdispatch:photo',args=[ordered[0].photo_id]))
        endpoint=reverse('shipdispatch:collection_reorder')
        def reorder(order):
            return self.client.post(endpoint,json.dumps({'batch_id':self.a.pk,'item_ids':order}),content_type='application/json')
        self.assertEqual(reorder(ids[::-1]).status_code,200)
        self.assertEqual([r['item'].pk for r in batch_summary(self.a)['rows']],ids[::-1])
        self.assertEqual(reorder([ids[0],ids[0],ids[1]]).status_code,400)
        self.assertEqual(reorder(ids[:-1]).status_code,409)
        page=self.client.get(url)
        self.assertLess(page.content.index(f'data-item-id="{ids[2]}"'.encode()),page.content.index(f'data-item-id="{ids[0]}"'.encode()))
        done_url=reverse('shipdispatch:delivery')+f'?batch={self.a.pk}&code=DS001&from=collection'
        self.assertContains(self.client.get(done_url),'value="DS001"')
        self.assertEqual(self.post('DS001','done',photo=self.photo('white'),cash_usd='12',cash_khr='4000',aba_usd='3').status_code,200)
        progress=collection_rows([self.a])[0][3]
        self.assertEqual(progress['received'],Decimal('16.00'))
        self.assertEqual(progress['cash_khr'],4000)
        page=self.client.get(url)
        self.assertContains(page,'data-state="draft"')
        self.assertContains(page,'$16.00')
        self.assertContains(page,'Mark done',count=3)
        self.client.cookies['ds_language']='km'
        self.assertContains(self.client.get(url),'ជារូបភាព')
        self.client.force_login(self.other_user)
        self.assertEqual(reorder(ids).status_code,404)
        self.assertEqual(self.client.get(reverse('shipdispatch:photo',args=[ordered[0].photo_id])).status_code,403)
        self.assertEqual([r['item'].pk for r in batch_summary(self.a)['rows']],ids[::-1])

    def test_collection_unverified_and_returned(self):
        from .collection_history import collection_rows
        other_order=Order.objects.create(tracking_no='DSNEW',seller=self.seller,status=Order.STATUS_INBOUND,cod=Decimal('5.00'))
        add_parcel(self.other,self.other_user,other_order.tracking_no,self.photo('white'))
        other_batch=Assignment.objects.get(shipper=self.other)
        self.client.force_login(self.other_user)
        self.client.cookies['ds_language']='en'
        page=self.client.get(reverse('shipdispatch:home')+'?mode=deliver&list=1')
        self.assertContains(page,'DSNEW')
        self.assertContains(page,'Parcel photos')
        self.assertNotContains(page,'data-done-url=')
        self.assertEqual(collection_rows([other_batch])[0][3]['received'],Decimal('0.00'))
        self.client.force_login(self.rider)
        self.assertEqual(self.post('DS003','inbound',photo=self.photo('red')).status_code,200)
        page=self.client.get(reverse('shipdispatch:home')+'?mode=deliver&list=1')
        self.assertContains(page,'data-state="inbound"')
        self.assertContains(page,'Return recorded')
