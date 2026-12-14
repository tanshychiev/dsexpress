from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from io import BytesIO
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from accounts.models import Account
from masterdata.models import Seller, Shipper
from orders.models import Order
from deliverpp.models import PPDeliveryBatch
from shipdispatch.models import Assignment, ParcelPhoto, Reservation
from shipdispatch.services import add_parcel, remove_parcel, control_scan, verify, close_due, DispatchError
from shipdispatch.telegram import send_batch

class DispatchTests(TestCase):
    def setUp(self):
        self.s=Seller.objects.create(code='S1',name='Test seller')
        self.shipper=Shipper.objects.create(code='SH1',name='Test shipper')
        self.user=get_user_model().objects.create_user(username='rider',password='rider123')
        Account.objects.create(user=self.user,account_type='shipper',shipper=self.shipper)
        self.staff=get_user_model().objects.create_superuser(username='control',password='control123')
        self.o=Order.objects.create(tracking_no='DS001',seller=self.s,status=Order.STATUS_INBOUND)
        self.o2=Order.objects.create(tracking_no='DS002',seller=self.s,status=Order.STATUS_INBOUND)
        self.am=datetime(2026,12,10,8,0,tzinfo=ZoneInfo('Asia/Phnom_Penh'))
    def upload(self):
        f=BytesIO(); Image.new('RGB',(32,32),'white').save(f,'JPEG'); return SimpleUploadedFile('parcel.jpg',f.getvalue(),content_type='image/jpeg')
    def test_batch_removal_and_matching(self):
        with patch('shipdispatch.services.timezone.now',return_value=self.am):
            self.assertTrue(add_parcel(self.shipper,self.user,'DS001')['photo_required'])
            self.assertFalse(Assignment.objects.exists())
            self.assertFalse(add_parcel(self.shipper,self.user,'DS001',self.upload())['reused_photo'])
            b=Assignment.objects.get(); self.assertEqual(b.closes_at,self.am+timedelta(minutes=20))
            self.assertRaises(DispatchError,add_parcel,self.shipper,self.user,'DS001')
            add_parcel(self.shipper,self.user,'DS002',self.upload())
            self.assertRaises(DispatchError,remove_parcel,self.shipper,self.user,'DS002','')
            remove_parcel(self.shipper,self.user,'DS002','Rescheduled')
            self.assertFalse(Reservation.objects.filter(order=self.o2).exists())
            self.assertRaises(DispatchError,verify,b.pk,self.staff)
            control_scan(b.pk,self.staff,'DS002')
        with patch('shipdispatch.services.timezone.now',return_value=self.am+timedelta(minutes=20)):
            close_due(); self.assertRaises(DispatchError,add_parcel,self.shipper,self.user,'DS002')
            self.assertRaises(DispatchError,verify,b.pk,self.staff)
            control_scan(b.pk,self.staff,'DS002','Correction'); control_scan(b.pk,self.staff,'DS001')
            b=verify(b.pk,self.staff); self.assertIsNotNone(b.pp_batch_id); self.assertEqual(b.pp_batch.items.count(),1)
            self.o.refresh_from_db(); self.assertEqual(self.o.status,Order.STATUS_OUT_FOR_DELIVERY)
            self.assertEqual(verify(b.pk,self.staff).pp_batch_id,b.pp_batch_id)
            self.assertFalse(Reservation.objects.filter(order=self.o).exists())
            b.pp_batch.status=PPDeliveryBatch.STATUS_DONE; b.pp_batch.save(); self.o.status=Order.STATUS_INBOUND; self.o.save()
        with patch('shipdispatch.services.timezone.now',return_value=self.am+timedelta(hours=6)):
            self.assertTrue(add_parcel(self.shipper,self.user,'DS001')['reused_photo']); self.assertEqual(ParcelPhoto.objects.filter(order=self.o).count(),1)
        with patch('shipdispatch.services.timezone.now',return_value=self.am+timedelta(hours=48)):
            from shipdispatch.services import valid_photo
            self.assertIsNone(valid_photo(self.o,timezone.now()))
    def test_account_and_pages(self):
        self.assertEqual(self.client.get('/shipper-app/').status_code,302)
        self.assertEqual(self.client.post('/shipper-app/login/',{'username':'rider','password':'rider123'}).status_code,302)
        self.assertEqual(self.client.get('/shipper-app/').status_code,200)
        self.assertEqual(self.client.get('/shipper-app/control/').status_code,403)
        self.assertEqual(self.client.get('/orders/').status_code,302)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get('/shipper-app/control/').status_code,200)
    def test_report_grouping(self):
        with patch('shipdispatch.services.timezone.now',return_value=self.am):
            add_parcel(self.shipper,self.user,'DS001',self.upload()); add_parcel(self.shipper,self.user,'DS002',self.upload())
        b=Assignment.objects.get(); b.closed_at=self.am+timedelta(minutes=20); b.save()
        with patch('shipdispatch.telegram.api',side_effect=[{'message_id':42},[]]) as api:
            send_batch(b); self.assertEqual([c.args[0] for c in api.call_args_list],['sendMessage','sendMediaGroup'])
        with patch('shipdispatch.telegram.api') as api:
            send_batch(b); api.assert_not_called()
        b.verified_at=self.am+timedelta(minutes=21); b.save()
        with patch('shipdispatch.telegram.api',return_value=True) as api:
            send_batch(b); self.assertEqual(api.call_args.args[0],'editMessageText')

    @override_settings(SHIPDISPATCH_EVENING_START_HOUR=17)
    def test_optional_evening_single_parcel(self):
        from shipdispatch.services import period_now
        self.assertEqual(period_now(self.am.replace(hour=16,minute=59)), 'PM')
        evening=self.am.replace(hour=17)
        self.assertEqual(period_now(evening), 'EV')
        with patch('shipdispatch.services.timezone.now',return_value=self.am):
            add_parcel(self.shipper,self.user,'DS001',self.upload())
            remove_parcel(self.shipper,self.user,'DS001','Rescheduled')
        with patch('shipdispatch.services.timezone.now',return_value=evening-timedelta(minutes=5)):
            close_due()
            add_parcel(self.shipper,self.user,'DS002',self.upload())
            self.assertFalse(Assignment.objects.filter(period='EV').exists())
        with patch('shipdispatch.services.timezone.now',return_value=evening):
            # An existing collection remains open across the time boundary.
            result=add_parcel(self.shipper,self.user,'DS001')
            self.assertEqual(Assignment.objects.get(pk=result['batch_id']).period,'PM')
            remove_parcel(self.shipper,self.user,'DS001','Deliver in evening')
        with patch('shipdispatch.services.timezone.now',return_value=evening+timedelta(minutes=15)):
            close_due()
            result=add_parcel(self.shipper,self.user,'DS001')
            self.assertTrue(result['reused_photo'])
            b=Assignment.objects.get(pk=result['batch_id'])
            self.assertEqual(b.period,'EV')
            self.assertEqual(b.get_period_display(),'Evening')
            self.assertEqual(b.closes_at,evening+timedelta(minutes=35))
            control_scan(b.pk,self.staff,'DS001')
        with patch('shipdispatch.services.timezone.now',return_value=evening+timedelta(minutes=35)):
            close_due()
            b=verify(b.pk,self.staff)
            self.assertEqual(b.pp_batch.items.count(),1)
            with patch('shipdispatch.telegram.api',side_effect=[{'message_id':43},{}]) as api:
                send_batch(b)
                self.assertEqual([c.args[0] for c in api.call_args_list],['sendMessage','sendPhoto'])
                self.assertIn('EVENING ASSIGNMENT',api.call_args_list[0].args[1]['text'])

    def test_assisted_exception(self):
        from shipdispatch.services import comparison
        with patch('shipdispatch.services.timezone.now',return_value=self.am):
            self.assertRaises(DispatchError,add_parcel,self.shipper,self.staff,'DS001',assisted_reason=' ')
            self.assertTrue(add_parcel(self.shipper,self.staff,'DS001',assisted_reason='No phone')['photo_required'])
            self.assertFalse(Assignment.objects.exists())
            add_parcel(self.shipper,self.staff,'DS001',self.upload(),assisted_reason='No phone')
            b=Assignment.objects.get(); self.assertEqual(b.assisted_reason,'No phone'); self.assertEqual(b.opened_by,self.staff)
            self.assertRaises(DispatchError,add_parcel,self.shipper,self.user,'DS002',self.upload())
            self.assertRaises(DispatchError,control_scan,b.pk,self.staff,'DS002')
            add_parcel(self.shipper,self.staff,'DS002',self.upload(),assisted_reason='No phone',batch_id=b.pk)
            self.assertEqual(comparison(b)[1:],({'DS001','DS002'},{'DS001','DS002'}))
            self.assertRaises(DispatchError,remove_parcel,self.shipper,self.user,'DS002','test')
            self.assertRaises(DispatchError,remove_parcel,self.shipper,self.staff,'DS002','',assisted=True,batch_id=b.pk)
            remove_parcel(self.shipper,self.staff,'DS002','Rescheduled',assisted=True,batch_id=b.pk)
            self.assertEqual(comparison(b)[1:],({'DS001'},{'DS001'}))
            self.assertEqual(b.control_scans.get(code='DS002').void_reason,'Rescheduled')
        with patch('shipdispatch.services.timezone.now',return_value=self.am+timedelta(minutes=20)):
            b=verify(b.pk,self.staff); self.assertEqual(b.pp_batch.items.count(),1)
            with patch('shipdispatch.telegram.api',side_effect=[{'message_id':44},{}]) as api:
                send_batch(b); text=api.call_args_list[0].args[1]['text']; self.assertIn('No phone',text); self.assertIn('ASSISTED VERIFIED',text)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post('/shipper-app/control/assisted/',{'shipper':self.shipper.pk,'code':'DS002','reason':'No phone'}).status_code,403)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(f'/shipper-app/control/{b.pk}/'),'no independent shipper scan')

    def test_assisted_web_flow(self):
        self.client.force_login(self.staff)
        with patch('shipdispatch.services.timezone.now',return_value=self.am):
            self.assertContains(self.client.get('/shipper-app/control/'),'Start assisted assignment')
            url='/shipper-app/control/assisted/'
            d={'shipper':self.shipper.pk,'code':'DS001','reason':'Phone battery dead'}
            self.assertTrue(self.client.post(url,d).json()['photo_required'])
            d['photo']=self.upload(); r=self.client.post(url,d); self.assertEqual(r.status_code,200,r.content)
            b=Assignment.objects.get(); self.assertContains(self.client.get(f'/shipper-app/control/{b.pk}/'),'Assisted parcel collection')
            r=self.client.post(url,{'batch_id':b.pk,'code':'DS002','photo':self.upload()}); self.assertEqual(r.status_code,200,r.content)
            self.assertEqual(b.items.count(),2)

    @override_settings(SHIPDISPATCH_PROOF_CHAT_ID='-100123',SHIPDISPATCH_BOT_TOKEN='test')
    def test_delivery_draft_remark_review_cod_and_retention(self):
        from shipdispatch.delivery import submit_update, review_remark, purge_photos
        from shipdispatch.delivery_telegram import send_update
        from shipdispatch.models import DeliveryUpdate
        from deliverpp.models import ClearPPCOD
        from django.urls import reverse
        from decimal import Decimal
        with patch('shipdispatch.services.timezone.now',return_value=self.am):
            add_parcel(self.shipper,self.user,'DS001',self.upload())
            add_parcel(self.shipper,self.user,'DS002',self.upload())
            b=Assignment.objects.get(); control_scan(b.pk,self.staff,'DS001');control_scan(b.pk,self.staff,'DS002')
        with patch('shipdispatch.services.timezone.now',return_value=self.am+timedelta(minutes=20)):
            b=verify(b.pk,self.staff)
        self.o.cod=Decimal('10.00');self.o.save(update_fields=['cod']); pp=b.pp_batch.items.get(order=self.o);pp.cod_snapshot=Decimal('10.00');pp.save(update_fields=['cod_snapshot'])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('shipdispatch:delivery')).status_code,200)
        self.assertEqual(self.client.get(reverse('shipdispatch:remarks')).status_code,403)
        self.assertRaises(DispatchError,submit_update,self.shipper,self.user,'DS001','DELIVERED','',None)
        u=submit_update(self.shipper,self.user,'DS001','DELIVERED','Received',self.upload())
        self.o.refresh_from_db();self.assertEqual(self.o.status,Order.STATUS_OUT_FOR_DELIVERY)
        self.assertRaises(DispatchError,submit_update,self.shipper,self.user,'DS001','DELIVERED','',self.upload())
        remark=submit_update(self.shipper,self.user,'DS002','REMARK','No answer')
        self.o2.refresh_from_db();self.assertFalse(self.o2.reason)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse('shipdispatch:remarks')).status_code,200)
        review_remark(remark.pk,self.staff,True)
        self.o2.refresh_from_db();self.assertEqual(self.o2.reason,'No answer')
        clear_url=reverse('clearpp_clear_delivery',args=[b.pp_batch_id]); detail_url=reverse('clearpp_detail',args=[b.pp_batch_id])
        self.assertEqual(self.client.post(clear_url).status_code,400)
        pp.ticked=True;pp.save(update_fields=['ticked'])
        self.assertEqual(self.client.post(clear_url).status_code,200)
        self.o.refresh_from_db(); self.assertEqual(self.o.status,Order.STATUS_OUT_FOR_DELIVERY)
        self.client.post(detail_url,{'action':'finalize_cod','cash_usd':'1','note':'try bypass'})
        self.o.refresh_from_db();self.assertEqual(self.o.status,Order.STATUS_OUT_FOR_DELIVERY)
        self.assertFalse(ClearPPCOD.objects.filter(batch=b.pp_batch,finalized_at__isnull=False).exists())
        self.client.post(detail_url,{'action':'finalize_cod','cash_usd':'10'})
        self.o.refresh_from_db(); self.o2.refresh_from_db();self.assertEqual(self.o.status,Order.STATUS_DELIVERED);self.assertEqual(self.o2.status,Order.STATUS_INBOUND)
        self.assertTrue(self.o.done_at);self.assertTrue(self.o.clear_delivery)
        u.created_at=timezone.now()-timedelta(days=8);u.save(update_fields=['created_at']);self.assertEqual(purge_photos(),0)
        with patch('shipdispatch.delivery_telegram.requests.post') as post:
            post.return_value.json.return_value={'ok':True,'result':{'message_id':123,'chat':{'id':-100123}}}
            send_update(u);self.assertIn('/sendPhoto',post.call_args.args[0]);self.assertEqual(post.call_args.kwargs['data']['chat_id'],'-100123')
        self.assertEqual(purge_photos(),1);u.refresh_from_db();self.assertIsNone(u.jpeg);self.assertEqual(u.telegram_message_id,123)
