from decimal import Decimal
from io import BytesIO
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client
from django.urls import reverse
from PIL import Image
from accounts.models import Account
from masterdata.models import Seller, Shipper
from orders.models import Order
from .models import Assignment, DeliveryUpdate
from .services import add_parcel, save_collection
from .pp_verification import verification_revision

class ShipperCameraTests(TestCase):
    def setUp(self):
        self.shipper=Shipper.objects.create(code='V9',name='Camera Rider')
        self.user=get_user_model().objects.create_user(username='camera_rider')
        self.staff=get_user_model().objects.create_superuser(username='camera_office')
        Account.objects.create(user=self.user,account_type='shipper',shipper=self.shipper)
        self.seller=Seller.objects.create(code='CAM',name='Camera Shop')
        self.client.force_login(self.user)
        self.client.cookies['ds_language']='en'

    def order(self, suffix):
        return Order.objects.create(tracking_no='DS900000'+suffix,seller=self.seller,status=Order.STATUS_INBOUND,cod=Decimal('0'))

    def photo(self):
        b=BytesIO();Image.new('RGB',(40,40),'green').save(b,'JPEG')
        return SimpleUploadedFile('proof.jpg',b.getvalue(),content_type='image/jpeg')

    def test_auto_camera_entry_and_manual_pages(self):
        home=reverse('shipdispatch:home')
        page=self.client.get(home)
        self.assertContains(page,home+'?mode=collect&amp;scan=1')
        for name in ['delivery','inbound','report_picker']:
            url=reverse('shipdispatch:'+name)
            self.assertContains(page,url+'?scan=1')
            self.assertContains(self.client.get(url+'?scan=1'),'id="ds-camera-dialog"')
        self.assertContains(self.client.get(home+'?mode=collect&scan=1'),'id="ds-camera-dialog"')
        self.assertEqual(Assignment.objects.count(),0)

    def test_report_auto_resume_existing_case_and_manual(self):
        order=self.order('01')
        picker=reverse('shipdispatch:report_picker')
        lookup=self.client.get(picker,{'ajax':'1','code':order.tracking_no})
        url=lookup.json()['url']
        flow=url+'?scan_flow=1'
        self.assertContains(self.client.get(flow),'scan next')
        result=self.client.post(flow,{'reason_choice':'no_answer'})
        self.assertRedirects(result,picker+'?scan=1&saved=1',fetch_redirect_response=False)
        case=DeliveryUpdate.objects.get(report_order=order)
        self.assertRedirects(self.client.get(flow),reverse('shipdispatch:support_thread',args=[case.pk])+'?scan_flow=1',fetch_redirect_response=False)
        update=self.client.post(reverse('shipdispatch:support_thread',args=[case.pk])+'?scan_flow=1',{'action':'update_reason','reason_choice':'refused'})
        self.assertRedirects(update,picker+'?scan=1&saved=1',fetch_redirect_response=False)
        new=self.order('02')
        normal=self.client.post(reverse('shipdispatch:support_unassigned',args=[new.tracking_no]),{'reason_choice':'no_answer'})
        self.assertIn('/support/case/',normal.url)
        self.assertEqual(Order.objects.filter(status=Order.STATUS_INBOUND).count(),2)

    def test_verification_live_batch_sync_and_stale_protection(self):
        order=self.order('03')
        add_parcel(self.shipper,self.user,order.tracking_no,self.photo())
        batch=Assignment.objects.get(shipper=self.shipper)
        save_collection(self.shipper,self.user,batch.pk)
        path=reverse('shipdispatch:detail',args=[batch.pk])
        self.assertEqual(self.client.get(path+'?live_scan_state=1').status_code,403)
        self.client.force_login(self.staff)
        second=Client();second.force_login(self.staff)
        old=second.get(path+'?live_scan_state=1').json()['revision']
        self.assertContains(self.client.get(path),'id="dsLivePanel"')
        self.assertContains(self.client.get(reverse('shipdispatch:control')),'Verify Shipper')
        result=self.client.post(path,{'action':'scan_add','scan_codes':order.tracking_no},HTTP_X_DS_LIVE_SCAN='1')
        self.assertEqual(result.json()['added'],1)
        fresh=second.get(path+'?live_scan_state=1').json()['revision']
        self.assertGreater(fresh,old)
        duplicate=second.post(path,{'action':'scan_add','scan_codes':order.tracking_no},HTTP_X_DS_LIVE_SCAN='1')
        self.assertEqual(duplicate.json()['added'],0)
        stale=second.post(path,{'action':'scan_clear','live_scan_revision':old,'reason':'stale'})
        self.assertContains(stale,'changed on another device')
        self.assertEqual(batch.control_scans.filter(voided_at__isnull=True).count(),1)
        result=second.post(path,{'action':'confirm_create','live_scan_revision':fresh})
        self.assertEqual(result.status_code,302)
        self.assertTrue(self.client.get(path+'?live_scan_state=1').json()['closed'])
        self.assertEqual(self.client.post(path,{'action':'scan_add','scan_codes':order.tracking_no},HTTP_X_DS_LIVE_SCAN='1').status_code,400)
