"""Regression coverage for the fast photo workflow, independent of real cameras."""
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
from .models import Assignment, AssignmentItem, ParcelPhoto, DeliveryUpdate
from .services import normalize_image

class FastPhotoTests(TestCase):
    def setUp(self):
        rider=Shipper.objects.create(code='FAST',name='Fast rider')
        self.user=get_user_model().objects.create_user(username='fast_photo')
        Account.objects.create(user=self.user,account_type='shipper',shipper=rider)
        self.seller=Seller.objects.create(code='FAST',name='Fast shop')
        self.client.force_login(self.user)
        self.client.cookies['ds_shipper_lang']='en'
    def order(self, suffix):
        return Order.objects.create(tracking_no='DSFAST'+suffix,seller=self.seller,status=Order.STATUS_INBOUND,
            receiver_name='Receiver',receiver_phone='012345678',receiver_address='Phnom Penh',cod=Decimal('54'))
    def photo(self, dims=(2400,1800)):
        b=BytesIO();Image.new('RGB',dims,'green').save(b,'JPEG',quality=95)
        return SimpleUploadedFile('parcel.jpg',b.getvalue(),content_type='image/jpeg')
    def test_camera_and_details_in_all_scan_modes(self):
        for url in (reverse('shipdispatch:home')+'?mode=collect&scan=1',
                    reverse('shipdispatch:delivery')+'?scan=1', reverse('shipdispatch:inbound')+'?scan=1'):
            page=self.client.get(url)
            for id in ['ds-proof-camera','ds-proof-address','ds-proof-phone','ds-proof-cod','ds-proof-shutter','ds-proof-confirm']:
                self.assertContains(page,'id="'+id+'"')
        o=self.order('01')
        result=self.client.post(reverse('shipdispatch:collection_lookup'),{'code':o.tracking_no}).json()
        self.assertEqual((result['phone'],result['address'],Decimal(result['cod'])),('012345678','Phnom Penh',Decimal('54')))
    def test_first_and_next_collection_parcels_and_duplicate(self):
        a,b=self.order('02'),self.order('03')
        url=reverse('shipdispatch:action')
        self.assertTrue(self.client.post(url,{'code':a.tracking_no,'new_collection':'1'}).json()['photo_required'])
        self.assertFalse(Assignment.objects.exists())
        first=self.client.post(url,{'code':a.tracking_no,'new_collection':'1','photo':self.photo()}).json()
        self.assertTrue(first['ok'])
        second=self.client.post(url,{'code':b.tracking_no,'batch_id':first['batch_id'],'photo':self.photo()}).json()
        self.assertEqual(first['batch_id'],second['batch_id'])
        self.assertEqual(Assignment.objects.count(),1)
        self.assertEqual(AssignmentItem.objects.count(),2)
        self.assertEqual(self.client.post(url,{'code':b.tracking_no,'batch_id':first['batch_id'],'photo':self.photo()}).status_code,400)
        self.assertEqual(ParcelPhoto.objects.count(),2)
        for p in ParcelPhoto.objects.all():
            with Image.open(BytesIO(p.jpeg)) as img:
                self.assertLessEqual(max(img.size),1600)
    def test_report_assigned_skips_camera_and_unassigned_requires_it(self):
        o=self.order('04')
        path=reverse('shipdispatch:support_unassigned',args=[o.tracking_no])+'?scan_flow=1'
        page=self.client.get(path)
        self.assertContains(page,'id="ds-proof-camera"')
        self.assertContains(page,'data-auto-camera="1"')
        self.assertContains(page,'data-phone="012345678"')
        self.assertContains(self.client.post(path,{'reason_choice':'no_answer'}),'Take a parcel photo before submitting the report.')
        self.assertFalse(DeliveryUpdate.objects.exists())
        assigned=self.order('05')
        result=self.client.post(reverse('shipdispatch:action'),{'code':assigned.tracking_no,'new_collection':'1','photo':self.photo()})
        self.assertEqual(result.status_code,200)
        item=AssignmentItem.objects.get(order=assigned)
        path=reverse('shipdispatch:support_order',args=[item.pk])+'?scan_flow=1'
        page=self.client.get(path)
        self.assertNotContains(page,'id="ds-proof-camera"')
        self.assertNotContains(page,'id="rp-file"')
        self.assertEqual(self.client.post(path,{'reason_choice':'no_answer'}).status_code,302)
        self.assertFalse(DeliveryUpdate.objects.get(item=item).has_photo)
        self.assertEqual(ParcelPhoto.objects.count(),1)
    def test_large_jpeg_normalizes_and_bad_photo_is_rejected(self):
        with Image.open(BytesIO(normalize_image(self.photo((4000,3000))))) as img:
            self.assertEqual(img.size,(1600,1200))
        from .services import DispatchError
        with self.assertRaises(DispatchError):
            normalize_image(SimpleUploadedFile('bad.jpg',b'bad',content_type='image/jpeg'))
