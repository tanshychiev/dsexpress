from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from masterdata.models import Shipper, Seller
from .models import Account, NavigationPin, OneTimeLoginCode

@override_settings(ALLOWED_HOSTS=['testserver','localhost'])
class PersonalToolsTests(TestCase):
    def setUp(self):
        User=get_user_model()
        self.admin=User.objects.create_superuser(username='qr_admin',password='test-admin-password')
        self.staff=User.objects.create_user(username='qr_staff',password='test-staff-password',is_staff=True)
        self.other_admin=User.objects.create_superuser(username='qr_admin2',password='test-admin-password2')
        self.rider=User.objects.create_user(username='qr_rider',password='test-rider-password')
        s=Shipper.objects.create(code='QR',name='QR Rider')
        Account.objects.create(user=self.rider,account_type='shipper',shipper=s)
        self.seller=User.objects.create_user(username='qr_seller',password='test-seller-password')
        shop=Seller.objects.create(code='QRS',name='QR seller')
        Account.objects.create(user=self.seller,account_type='seller',seller=shop)
        self.client.force_login(self.admin)
        self.client.cookies['ds_language']='en'

    def issue(self,target,raw='a'*43):
        route=reverse('qr_login_generate',args=[target.pk])
        with patch('accounts.personal_tools.secrets.token_urlsafe',return_value=raw):
            r=self.client.post(route,{'password':'test-admin-password'},secure=True)
        self.assertContains(r,'id="ds-login-qr"')
        self.assertContains(r,'data:image/png;base64,')
        self.assertIn('no-store',r.headers['Cache-Control'])
        self.assertNotContains(r,raw)
        return OneTimeLoginCode.objects.filter(target=target).latest('pk'),raw

    def redeem(self,raw,c=None):
        return (c or Client()).post(reverse('qr_login'),{'token':raw},secure=True)

    def test_issue_get_no_code_and_single_use_rider(self):
        page=self.client.get(reverse('qr_login_generate',args=[self.rider.pk]),secure=True)
        self.assertContains(page,'Generate QR')
        self.assertEqual(OneTimeLoginCode.objects.count(),0)
        code,raw=self.issue(self.rider)
        self.assertNotEqual(code.digest,raw)
        fresh=Client()
        self.assertEqual(fresh.get(reverse('qr_login'),secure=True).status_code,200)
        code.refresh_from_db();self.assertIsNone(code.used_at)
        response=self.redeem(raw,fresh)
        self.assertRedirects(response,reverse('shipdispatch:home'),fetch_redirect_response=False)
        self.assertEqual(int(fresh.session['_auth_user_id']),self.rider.pk)
        code.refresh_from_db();self.assertIsNotNone(code.used_at)
        other=Client();self.assertEqual(self.redeem(raw,other).status_code,400)
        self.assertNotIn('_auth_user_id',other.session)

    def test_staff_own_and_seller_routes(self):
        _,raw=self.issue(self.staff)
        staff=Client()
        self.assertRedirects(self.redeem(raw,staff),'/orders/',fetch_redirect_response=False)
        self.assertEqual(int(staff.session['_auth_user_id']),self.staff.pk)
        _,raw=self.issue(self.seller,'b'*43)
        seller=Client()
        self.assertRedirects(self.redeem(raw,seller),reverse('portal:dashboard'),fetch_redirect_response=False)
        from customerportal.models import SellerPortalSession
        self.assertTrue(SellerPortalSession.objects.filter(user=self.seller).exists())

    def test_expiry_password_change_and_reissue(self):
        code,raw=self.issue(self.rider)
        code.expires_at=timezone.now()-timedelta(seconds=1);code.save(update_fields=['expires_at'])
        self.assertEqual(self.redeem(raw).status_code,400)
        code,raw=self.issue(self.rider,'c'*43)
        self.rider.set_password('changed-password');self.rider.save()
        self.assertEqual(self.redeem(raw).status_code,400)
        old,raw=self.issue(self.rider,'d'*43)
        new,newraw=self.issue(self.rider,'e'*43)
        old.refresh_from_db();self.assertIsNotNone(old.revoked_at)
        self.assertEqual(self.redeem(raw).status_code,400)
        self.assertEqual(self.redeem(newraw).status_code,302)

    def test_authorization_and_csrf_and_existing_account(self):
        route=reverse('qr_login_generate',args=[self.rider.pk])
        self.assertEqual(self.client.post(route,{'password':'wrong'},secure=True).status_code,400)
        self.assertEqual(OneTimeLoginCode.objects.count(),0)
        self.assertEqual(self.client.get(reverse('qr_login_generate',args=[self.other_admin.pk])).status_code,403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(route).status_code,403)
        self.client.force_login(self.admin);code,raw=self.issue(self.rider)
        locked=Client();locked.force_login(self.staff)
        self.assertEqual(self.redeem(raw,locked).status_code,409)
        code.refresh_from_db();self.assertIsNone(code.used_at)
        csrf=Client(enforce_csrf_checks=True)
        self.assertEqual(self.redeem(raw,csrf).status_code,403)
        self.assertEqual(csrf.get(reverse('qr_login'),secure=True).status_code,200)
        response=csrf.post(reverse('qr_login'),{'token':raw,'csrfmiddlewaretoken':csrf.cookies['csrftoken'].value},
                           secure=True,HTTP_REFERER='https://testserver/accounts/login/qr/')
        self.assertEqual(response.status_code,302)
        self.assertEqual(int(csrf.session['_auth_user_id']),self.rider.pk)
        self.assertEqual(self.redeem(raw).status_code,400)

    def test_navigation_pins_are_individual_and_local(self):
        url=reverse('navigation_pins')
        def setpin(client,path,pinned=True):
            return client.post(url,{'path':path,'pinned':pinned},content_type='application/json')
        r=setpin(self.client,'/orders/')
        self.assertEqual(r.json()['pins'],['/orders/'])
        other=Client();other.force_login(self.staff)
        self.assertEqual(other.get(url).json()['pins'],[])
        self.assertEqual(setpin(other,'/deliver-pp/').status_code,200)
        self.assertEqual(self.client.get(url).json()['pins'],['/orders/'])
        self.assertEqual(setpin(self.client,'https://example.com').status_code,400)
        self.assertEqual(setpin(self.client,'//example.com').status_code,400)
        self.assertEqual(setpin(self.client,'/orders/',False).json()['pins'],[])
        self.assertEqual(NavigationPin.objects.filter(user=self.staff).count(),1)
