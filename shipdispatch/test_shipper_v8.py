from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image
from accounts.models import Account
from masterdata.models import Seller, Shipper
from orders.models import Order
from deliverpp.models import PPDeliveryItem
from .models import Assignment, AssignmentItem, DeliveryUpdate, PickupTask, SupportMessage
from .services import add_parcel, save_collection, control_scan, verify, DispatchError
from .rider_services import batch_summary
from .reasons import build_reason

class ShipperV8Tests(TestCase):
    def setUp(self):
        self.rider=Shipper.objects.create(code='R1',name='First Rider')
        self.other=Shipper.objects.create(code='R2',name='Second Rider')
        User=get_user_model()
        self.user=User.objects.create_user(username='first')
        self.other_user=User.objects.create_user(username='second')
        self.staff=User.objects.create_superuser(username='office')
        Account.objects.create(user=self.user,account_type='shipper',shipper=self.rider)
        Account.objects.create(user=self.other_user,account_type='shipper',shipper=self.other)
        self.seller=Seller.objects.create(code='S1',name='Shop One')
        self.client.force_login(self.user)
        self.client.cookies['ds_language']='km'

    def photo(self):
        buf=BytesIO();Image.new('RGB',(40,40),'green').save(buf,'JPEG')
        return SimpleUploadedFile('proof.jpg',buf.getvalue(),content_type='image/jpeg')

    def order(self,n):
        return Order.objects.create(tracking_no=f'DSV8{n}',seller=self.seller,status=Order.STATUS_INBOUND,cod=Decimal('5.00'))

    def direct_case(self):
        order=self.order(1)
        lookup=self.client.get(reverse('shipdispatch:report_picker'),{'code':order.tracking_no,'ajax':'1'})
        self.assertEqual(lookup.status_code,200,lookup.content)
        self.assertContains(self.client.get(lookup.json()['url']),'មុនចាត់តាំង')
        with patch('shipdispatch.reasons.local_today',return_value=date(2026,12,27)):
            resp=self.client.post(lookup.json()['url'],{'reason_choice':'tomorrow','photo':self.photo()})
        self.assertEqual(resp.status_code,302,resp.content[:500])
        return order,DeliveryUpdate.objects.get(report_order=order,report_shipper=self.rider)

    def test_unassigned_report_and_ack(self):
        order,case=self.direct_case()
        self.assertIsNone(case.item_id);self.assertEqual(case.note,'យក២៨ខែ១២')
        self.assertTrue(case.has_photo)
        order.refresh_from_db();self.assertEqual(order.status,Order.STATUS_INBOUND)
        self.assertEqual(Assignment.objects.count(),0)
        url=reverse('shipdispatch:support_thread',args=[case.pk])
        self.assertEqual(self.client.get(url).status_code,200)
        proof=reverse('shipdispatch:proof',args=[case.pk]);self.assertEqual(self.client.get(proof).status_code,200)
        self.client.force_login(self.other_user);self.assertEqual(self.client.get(url).status_code,404)
        self.assertIn(self.client.get(proof).status_code,(403,404))
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse('shipdispatch:remarks')).status_code,200)
        self.assertEqual(self.client.post(url,{'text':'First office message'}).status_code,302)
        first=SupportMessage.objects.filter(case=case,from_staff=True).latest('pk')
        self.assertEqual(self.client.post(url,{'text':'Second message'}).status_code,302)
        last=SupportMessage.objects.filter(case=case,from_staff=True).latest('pk')
        self.client.force_login(self.user)
        self.assertContains(self.client.get(url),'បានឃើញ')
        self.client.get(url,{'live':'1'})
        case.refresh_from_db();self.assertEqual(case.shipper_seen_message_id,0)
        count_url=reverse('shipdispatch:support_counts')
        self.assertEqual(self.client.get(count_url).json()['unread'],1)
        self.client.post(url,{'action':'ack','seen_through':first.pk})
        self.assertEqual(self.client.get(count_url).json()['unread'],1)
        self.client.post(url,{'action':'ack','seen_through':last.pk})
        self.assertEqual(self.client.get(count_url).json()['unread'],0)
        self.client.post(url,{'action':'update_reason','reason_choice':'refused','note':'ប្តូរចិត្ត'})
        case.refresh_from_db();self.assertEqual(case.note,'ឈប់យកហើយ ព្រោះ ប្តូរចិត្ត')
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(url,{'action':'approve'}).status_code,302)
        order.refresh_from_db();self.assertEqual(order.status,Order.STATUS_INBOUND)
        self.assertEqual(order.reason,case.note);self.assertEqual(Assignment.objects.count(),0)

    def test_reason_rollover(self):
        with patch('shipdispatch.reasons.local_today',return_value=date(2026,12,31)):
            self.assertEqual(build_reason({'reason_choice':'tomorrow'}),'យក១ខែ១')
            self.assertEqual(build_reason({'reason_choice':'refused'}),'ឈប់យកហើយ')
            self.assertEqual(build_reason({'reason_choice':'no_answer'}),'ភ្ញៀវខលមិនលើក')
            self.assertEqual(build_reason({'reason_choice':'tomorrow','note':'test'}),'យក១ខែ១ ព្រោះ test')
            with self.assertRaises(DispatchError):build_reason({'reason_choice':'date','reason_date':'2026-12-30'})

    def test_verify_ten_two_returns(self):
        orders=[self.order(n) for n in range(10)]
        for order in orders:add_parcel(self.rider,self.user,order.tracking_no,self.photo())
        a=Assignment.objects.get(shipper=self.rider)
        save_collection(self.rider,self.user,a.pk)
        for order in orders:control_scan(a.pk,self.staff,order.tracking_no)
        a=verify(a.pk,self.staff);item=AssignmentItem.objects.get(assignment=a,order=orders[0])
        self.client.post(reverse('shipdispatch:support_order',args=[item.pk]),{'reason_choice':'no_answer'})
        url=reverse('shipdispatch:workflow_submit')
        def send(mode,code='',**extra):
            return self.client.post(url,{'mode':mode,'code':code,'batch_id':a.pk,**extra})
        self.assertEqual(send('inbound',orders[0].tracking_no,photo=self.photo()).status_code,200)
        self.assertEqual(send('inbound',orders[1].tracking_no,photo=self.photo()).status_code,200)
        summary=batch_summary(a)
        self.assertEqual((summary['total'],summary['returned'],summary['not_returned'],summary['done'],len(summary['missing_return_reasons'])),(10,2,8,0,1))
        self.assertEqual(send('verify_returns',expected_total=10,expected_returned=2).status_code,400)
        self.assertEqual(send('return_reason',orders[1].tracking_no,reason_choice='wrong_number').status_code,200)
        response=send('verify_returns',expected_total=10,expected_returned=2)
        self.assertEqual(response.status_code,200,response.content)
        a.refresh_from_db();self.assertIsNotNone(a.return_verified_at)
        self.assertEqual(PPDeliveryItem.objects.filter(batch=a.pp_batch,ticked=True).count(),0)
        self.assertEqual(Order.objects.filter(status=Order.STATUS_OUT_FOR_DELIVERY).count(),10)
        self.assertEqual(DeliveryUpdate.objects.filter(kind='DELIVERED').count(),0)
        self.assertEqual(send('inbound',orders[2].tracking_no,photo=self.photo(),reason_choice='refused').status_code,200)
        a.refresh_from_db();self.assertIsNone(a.return_verified_at)

    def test_pickup_accept_and_photo(self):
        control=reverse('shipdispatch:pickup_control');tasks=reverse('shipdispatch:pickup_tasks')
        self.client.force_login(self.staff);self.assertEqual(self.client.get(control).status_code,200)
        resp=self.client.post(control,{'action':'assign','shipper':self.rider.pk,'shop_name':'Pickup shop','pickup_address':'Phnom Penh','expected_count':3})
        self.assertEqual(resp.status_code,302,resp.content[:500])
        p=PickupTask.objects.get()
        photo=reverse('shipdispatch:pickup_photo',args=[p.pk])
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.post(tasks,{'action':'accept','task_id':p.pk}).status_code,404)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(tasks),'Pickup shop')
        self.assertEqual(self.client.get(reverse('shipdispatch:support_counts')).json()['pickup_new'],1)
        self.client.post(tasks,{'action':'pickup','task_id':p.pk,'photo':self.photo()})
        p.refresh_from_db();self.assertEqual(p.status,PickupTask.ASSIGNED)
        self.assertEqual(self.client.post(tasks,{'action':'accept','task_id':p.pk}).status_code,302)
        self.client.post(tasks,{'action':'pickup','task_id':p.pk})
        p.refresh_from_db();self.assertEqual(p.status,PickupTask.ACCEPTED)
        self.assertEqual(self.client.post(tasks,{'action':'pickup','task_id':p.pk,'photo':self.photo(),'actual_count':3}).status_code,302)
        p.refresh_from_db();self.assertEqual(p.status,PickupTask.PICKED_UP);self.assertEqual(p.actual_count,3)
        self.assertEqual(self.client.get(photo).status_code,200)
        self.assertContains(self.client.get(tasks+'?history=1'),'Pickup shop')
        self.client.force_login(self.other_user);self.assertEqual(self.client.get(photo).status_code,404)
        self.client.force_login(self.staff);self.assertContains(self.client.get(control+'?history=1'),'Pickup shop')
        self.assertEqual(self.client.get(photo).status_code,200)
        self.assertEqual(Assignment.objects.count(),0);self.assertEqual(Order.objects.count(),0)
