"""V10.4 scanner UI and real lookup/commit rejection regression tests."""
from decimal import Decimal
from io import BytesIO
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image
from accounts.models import Account
from masterdata.models import Seller, Shipper
from orders.models import Order
from .models import Assignment, AssignmentItem, ParcelPhoto
from .services import add_parcel, save_collection, control_scan, verify

class ScanFeedbackTests(TestCase):
    def setUp(self):
        self.rider=Shipper.objects.create(code='SCN1',name='Rider One')
        self.other=Shipper.objects.create(code='SCN2',name='Rider Two')
        self.user=get_user_model().objects.create_user(username='scan_one')
        self.other_user=get_user_model().objects.create_user(username='scan_two')
        self.staff=get_user_model().objects.create_superuser(username='scan_staff')
        Account.objects.create(user=self.user,account_type='shipper',shipper=self.rider)
        Account.objects.create(user=self.other_user,account_type='shipper',shipper=self.other)
        self.seller=Seller.objects.create(code='SCNS',name='Scan Store')
        self.client.force_login(self.user)
        self.client.cookies['ds_language']='en'
    def order(self, suffix):
        return Order.objects.create(tracking_no='DSV104'+suffix,seller=self.seller,status=Order.STATUS_INBOUND,
                                    receiver_name='Private recipient',receiver_phone='012999888',cod=Decimal('2'))
    def photo(self):
        b=BytesIO();Image.new('RGB',(60,60),'green').save(b,'JPEG')
        return SimpleUploadedFile('proof.jpg',b.getvalue(),content_type='image/jpeg')
    def lookup(self,o,**fields):
        return self.client.post(reverse('shipdispatch:collection_lookup'),{'code':o.tracking_no,**fields})
    def add(self,o,**fields):
        return self.client.post(reverse('shipdispatch:action'),{'action':'add','code':o.tracking_no,'photo':self.photo(),**fields})
    def assert_error(self,result,kind):
        self.assertEqual(result.status_code,400,result.content)
        data=result.json();self.assertFalse(data['ok'])
        self.assertEqual(data['error_code'],kind)
        return data
    def test_duplicate_detected_before_camera_and_at_submit(self):
        o=self.order('01')
        result=self.add(o,new_collection='1').json()
        batch=result['batch_id']
        data=self.assert_error(self.lookup(o,batch_id=batch),'ALREADY_SCANNED')
        self.assertIn('already scanned',data['error'])
        self.assert_error(self.add(o,batch_id=batch),'ALREADY_SCANNED')
        self.assertEqual(AssignmentItem.objects.count(),1)
        self.assertEqual(ParcelPhoto.objects.count(),1)
    def test_other_rider_name_only_no_parcel_details(self):
        o=self.order('02');add_parcel(self.other,self.other_user,o.tracking_no,self.photo())
        for result in (self.lookup(o,new_collection='1'),self.add(o,new_collection='1'),
                       self.client.post(reverse('shipdispatch:workflow_lookup'),{'code':o.tracking_no}),
                       self.client.get(reverse('shipdispatch:report_picker'),{'code':o.tracking_no,'ajax':'1'})):
            data=self.assert_error(result,'OTHER_SHIPPER')
            self.assertEqual(data['shipper_name'],'Rider Two')
            self.assertIn('Rider Two',data['error'])
            self.assertNotIn('receiver',data);self.assertNotIn('phone',data)
            self.assertNotIn('012999888',result.content.decode())
        self.client.cookies['ds_language']='km'
        self.assertIn('អ្នកដឹកផ្សេង',self.lookup(o).json()['error'])
    def test_another_rider_verified_assignment_still_identified(self):
        o=self.order('03');batch_id=add_parcel(self.other,self.other_user,o.tracking_no,self.photo())['batch_id']
        save_collection(self.other,self.other_user,batch_id)
        control_scan(batch_id,self.staff,o.tracking_no);verify(batch_id,self.staff)
        self.assert_error(self.lookup(o,new_collection='1'),'OTHER_SHIPPER')
        self.assert_error(self.client.post(reverse('shipdispatch:workflow_lookup'),{'code':o.tracking_no}),'OTHER_SHIPPER')
    def test_previous_assignment_open_error_and_valid_continuation(self):
        a,b=self.order('04'),self.order('05')
        batch=self.add(a,new_collection='1').json()['batch_id']
        self.assert_error(self.lookup(b,new_collection='1'),'PREVIOUS_ASSIGNMENT_OPEN')
        self.assert_error(self.add(b,new_collection='1'),'PREVIOUS_ASSIGNMENT_OPEN')
        self.assertEqual(self.lookup(b,batch_id=batch).status_code,200)
        self.assertEqual(self.add(b,batch_id=batch).status_code,200)
        save_collection(self.rider,self.user,batch)
        c=self.order('06')
        self.assert_error(self.lookup(c,batch_id=batch),'COLLECTION_CLOSED')
        self.assertEqual(self.lookup(c,new_collection='1').status_code,200)
    def test_number_next_flash_and_no_normal_photo_picker(self):
        page=self.client.get(reverse('shipdispatch:home')+'?mode=collect&scan=1')
        for id in ('ds-camera-number','ds-camera-next','ds-camera-torch','ds-proof-number','ds-proof-torch','ds-proof-shutter'):
            self.assertContains(page,'id="'+id+'"')
        self.assertContains(page,'id="ds-camera-next" class="ds-cam-next" hidden')
        self.assertContains(page,'id="ds-proof-fallback" hidden')
        self.assertContains(page,'Use device camera')
    def test_assigned_report_preserves_no_proof_requirement(self):
        o=self.order('07');self.add(o,new_collection='1')
        result=self.client.get(reverse('shipdispatch:report_picker'),{'code':o.tracking_no,'ajax':'1'}).json()
        self.assertTrue(result['ok'])
        page=self.client.get(result['url']+'?scan_flow=1')
        self.assertNotContains(page,'id="ds-proof-camera"')
        self.assertEqual(self.client.post(result['url']+'?scan_flow=1',{'reason_choice':'no_answer'}).status_code,302)
    def test_unknown_and_unauthenticated_dont_disclose_data(self):
        o=self.order('08');add_parcel(self.other,self.other_user,o.tracking_no,self.photo())
        self.client.logout()
        result=self.lookup(o)
        self.assertEqual(result.status_code,403)
        self.assertNotIn('Rider Two',result.content.decode())
        self.client.force_login(self.user)
        data=self.client.post(reverse('shipdispatch:collection_lookup'),{'code':'UNKNOWN'}).json()
        self.assertNotIn('shipper_name',data)
