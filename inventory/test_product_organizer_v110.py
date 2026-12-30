from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from masterdata.models import Seller
from inventory.models import StockProduct, StockProductGroup, StockMovement
from inventory.services import current_available_qty


class ProductOrganizerTests(TestCase):
    def setUp(self):
        self.shop = Seller.objects.create(name="Clothing", code="260035")
        self.other = Seller.objects.create(name="Other", code="260036")
        self.user = get_user_model().objects.create_superuser(username="organizer", password="test", email="test@example.invalid")
        self.client.force_login(self.user)
        self.parent = StockProductGroup.objects.create(seller=self.shop, name="Black dress")
        self.other_parent = StockProductGroup.objects.create(seller=self.shop, name="Red dress")
        self.s = StockProduct.objects.create(seller=self.shop, parent_group=self.parent, name="Black dress S", variant_name="S", sku="BLACK-S", photo="stock/black.jpg")
        self.m = StockProduct.objects.create(seller=self.shop, parent_group=self.parent, name="Black dress M", variant_name="M", sku="BLACK-M")
        self.free = StockProduct.objects.create(seller=self.shop, name="A standalone item", sku="FREE")
        self.foreign = StockProduct.objects.create(seller=self.other, name="Foreign item", sku="OTHER")
        for p, qty in [(self.s,10),(self.m,5),(self.free,6)]:
            StockMovement.objects.create(seller=self.shop, product=p, movement_type=StockMovement.STOCK_IN, qty_delta=qty)
        self.url = reverse("inventory:product_groups")

    def test_organizer_lists_membership_and_ungrouped(self):
        response = self.client.get(self.url, {"seller_id":self.shop.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["ungrouped"], [self.free])
        cards = response.context["group_cards"]
        self.assertEqual(set(cards[0]["children"]), {self.s,self.m})
        self.assertTrue(cards[0]["photo_url"].endswith("stock/black.jpg"))
        self.assertContains(response,"No parent")
        self.assertNotContains(response,"Foreign item")
        manage = self.client.get(self.url,{"seller_id":self.shop.pk,"group_id":self.parent.pk})
        self.assertEqual(manage.context["mode"],"manage")
        self.assertContains(manage,"BLACK-S")
        self.assertNotContains(manage,"FREE")
        add = self.client.get(self.url,{"seller_id":self.shop.pk,"group_id":self.parent.pk,"mode":"add"})
        self.assertEqual(add.context["candidates"],[self.free])

    def test_move_and_stale_detach_do_not_touch_inventory(self):
        before = list(StockMovement.objects.order_by("pk").values())
        self.client.post(self.url,{"seller_id":self.shop.pk,"action":"assign","parent_group_id":self.other_parent.pk,"product_ids":[self.s.pk],"variant_"+str(self.s.pk):"Small"})
        self.s.refresh_from_db()
        self.assertEqual(self.s.parent_group,self.other_parent)
        self.assertEqual(self.s.variant_name,"Small")
        self.client.post(self.url,{"seller_id":self.shop.pk,"action":"detach","expected_group_id":self.parent.pk,"product_ids":[self.s.pk]})
        self.s.refresh_from_db()
        self.assertEqual(self.s.parent_group,self.other_parent)
        self.assertEqual(current_available_qty(self.s),10)
        self.assertEqual(list(StockMovement.objects.order_by("pk").values()),before)

    def test_cover_upload_and_fallback(self):
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            raw=BytesIO()
            Image.new("RGB",(160,100),"green").save(raw,"PNG")
            data={"seller_id":self.shop.pk,"action":"edit_parent","group_id":self.parent.pk,"rename_to":"Black dress"}
            self.client.post(self.url,{**data,"cover_photo":SimpleUploadedFile("cover.png",raw.getvalue(),content_type="image/png")})
            self.parent.refresh_from_db()
            self.assertTrue(self.parent.cover_photo.name.startswith("stock_group_covers/"))
            cover=self.parent.cover_photo.name
            self.client.post(self.url,{**data,"cover_photo":SimpleUploadedFile("fake.png",b"not image",content_type="image/png")})
            self.parent.refresh_from_db()
            self.assertEqual(self.parent.cover_photo.name,cover)
            with patch("customerportal.views._get_logged_in_seller",return_value=self.shop):
                response=self.client.get(reverse("portal:stock"))
                self.assertContains(response,self.parent.cover_photo.url)
                self.assertContains(response,"See more")
                self.assertEqual(response.context["stock_groups"][0]["available_qty"],15)
                # Summary has available stock, expanded breakdown supplies current and reserved.
                import re
                summary=re.search(r'<summary class="portal-stock-summary-simple">(.*?)</summary>',response.content.decode(),re.S).group(1)
                self.assertIn("Available",summary)
                self.assertNotIn("Reserved",summary)
                self.assertNotIn("Current",summary)
            self.client.post(self.url,{**data,"remove_cover":"on"})
            self.parent.refresh_from_db()
            self.assertFalse(self.parent.cover_photo)
            self.s.refresh_from_db()
            self.assertEqual(self.s.photo.name,"stock/black.jpg")

    def test_both_picker_apis_group_first_and_keep_sku_identity(self):
        api = self.client.get(reverse("inventory:stock_products_api"),{"seller_id":self.shop.pk}).json()["results"]
        self.assertEqual([p["id"] for p in api],[self.m.pk,self.s.pk,self.free.pk])
        self.assertEqual(api[0]["parent_group_id"],self.parent.pk)
        self.assertEqual(api[0]["variant_name"],"M")
        sheet = self.client.get(reverse("order_sheet_products"),{"code":self.shop.code}).json()["products"]
        self.assertEqual([p["id"] for p in sheet],[self.m.pk,self.s.pk,self.free.pk])
        self.assertEqual(sheet[0]["value"],self.m.name)
        self.assertEqual(sheet[0]["parent_group"],self.parent.name)
        self.assertIsNone(sheet[-1]["parent_group_id"])
