from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, RequestFactory
from django.template import Context, Template
from django.urls import reverse
from django import forms
from accounts.ds_localization import translate_ui

class LanguageTagTest(SimpleTestCase):
    def test_language_preference_and_choice_values(self):
        factory = RequestFactory()
        km = factory.get("/", HTTP_COOKIE="ds_language=km")
        en = factory.get("/", HTTP_COOKIE="ds_language=en")
        self.assertEqual(translate_ui(km, "Save"), "រក្សាទុក")
        self.assertEqual(translate_ui(en, "Save"), "Save")
        self.assertEqual(translate_ui(km, "DS123456"), "DS123456")
        class ChoiceForm(forms.Form):
            status = forms.ChoiceField(choices=[("PENDING", "Pending"), ("DONE", "Done")])
        form = ChoiceForm(initial={"status": "DONE"})
        rendered = Template("{% load ds_language %}{% ds_widget form.status %}").render(Context({"form": form,"request": km}))
        self.assertIn('value="PENDING"', rendered)
        self.assertIn('value="DONE" selected', rendered)
        self.assertIn("រង់ចាំ", rendered)
        self.assertIn("បានបញ្ចប់", rendered)

class LanguagePageTest(TestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_user(username="khmer-test", is_staff=True)
        self.pc = Client()
        self.pc.force_login(self.staff)
        self.phone = Client()
        self.phone.force_login(self.staff)
        self.phone.cookies["ds_language"] = "km"

    def test_language_switch_on_login_and_internal_pages(self):
        client=Client()
        client.cookies["ds_language"]="km"
        self.assertContains(client.get(reverse("login")), 'lang="km"')
        self.assertContains(client.get(reverse("login")), "ចូលប្រព័ន្ធ")
        for url in ("/orders/", "/deliver-pp/new/", "/province/new/", "/province-cod/new/"):
            result=self.phone.get(url)
            self.assertEqual(result.status_code,200)
            self.assertContains(result, 'lang="km"')
            self.assertContains(result, 'data-ds-ui-lang="en"')
            self.assertContains(result, "ស្វែងរក")
            if url!="/orders/":
                self.assertContains(result,"ម៉ាស៊ីនស្កេនកុំព្យូទ័រ")
            self.assertContains(self.pc.get(url), 'lang="en"')
        self.phone.cookies["ds_language"]="invalid"
        self.assertContains(self.phone.get("/orders/"), 'lang="en"')

    def test_cross_language_live_scan(self):
        for url in ("/deliver-pp/new/", "/province/new/", "/province-cod/new/"):
            code="DS-TEST-LANGUAGE"
            reply=self.pc.post(url,{"action":"scan_add","scan_codes":code},HTTP_X_DS_LIVE_SCAN="1")
            self.assertEqual(reply.status_code,200)
            self.assertContains(self.phone.get(url),code)
            self.assertContains(self.phone.get(url),"ស្កេន")
            rev=self.phone.get(url+"?live_scan_state=1").json()["revision"]
            removed=self.phone.post(url,{"action":"scan_clear","live_scan_revision":rev})
            self.assertEqual(removed.status_code,302)
            self.assertNotContains(self.pc.get(url),code)

    def test_public_portal_uses_preference(self):
        client=Client()
        client.cookies["ds_language"]="km"
        response=client.get("/portal/")
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'lang="km"')
        self.assertContains(response,"ទំព័រដើម")
