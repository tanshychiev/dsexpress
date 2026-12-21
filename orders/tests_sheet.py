"""Tests for DS Sheets. Run: python manage.py test orders.tests_sheet"""
import io
import json
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from inventory.models import InventorySellerSetting, OrderStockLink, OrderStockItem, StockProduct, StockMovement
from masterdata.models import Seller
from .models import AuditLog, ImportBatch, Order, OrderActivity, SystemLock, OrderWorksheet, OrderWorksheetPresence
from .sheet_drafts import blank_state


class OrderSheetTests(TestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_user("sheet_staff", password="testing123", is_staff=True)
        self.client.force_login(self.staff)
        self.seller = Seller.objects.create(code="260038", name="Sample Shop")
        self.other = Seller.objects.create(code="22000010", name="Other Shop")
        self.row = ["S-1","Product A","2","$38.00","Test Buyer","012345678","Phnom Penh","0","1.50","",""]

    def post(self, name, payload):
        return self.client.post(reverse(name), json.dumps(payload), content_type="application/json", HTTP_ACCEPT="application/json")

    def request_data(self, rows=None):
        return {"seller": self.seller.pk, "rows": rows if rows is not None else [self.row]}

    def review(self, payload):
        response = self.post("order_sheet_preview", payload)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def confirm(self, payload, result):
        return self.post("order_sheet_confirm", {**payload, "token":result["token"]})

    def test_page_and_preview_no_order_or_stock_writes(self):
        page = self.client.get(reverse("order_sheet"))
        self.assertEqual(page.status_code,200)
        self.assertContains(page,"DS Sheets")
        payload = self.request_data([self.row, [""]*11])
        result = self.review(payload)
        self.assertEqual(result["summary"], {"orders":1,"quantity":2,"cod":"38.00","delivery_fee":"0.00","additional_fee":"1.50","price":"38.00"})
        self.assertEqual(result["rows"][0]["receiver_phone"],"012345678")
        self.assertFalse(Order.objects.exists())
        self.assertFalse(ImportBatch.objects.exists())
        self.assertFalse(InventorySellerSetting.objects.filter(seller=self.seller).exists())

    def test_confirm_creates_existing_order_batch_audit_and_retries(self):
        data = self.request_data([self.row, ["","*","","0","","098765432","PP","","","0","Return"]])
        result = self.review(data)
        response = self.confirm(data,result)
        self.assertEqual(response.status_code,200,response.content)
        batch = ImportBatch.objects.get()
        self.assertEqual(response.json()["redirect"],reverse("import_batch_detail",args=[batch.pk]))
        self.assertEqual(Order.objects.count(),2)
        order = Order.objects.get(seller_order_code="S-1")
        self.assertEqual(order.seller,self.seller)
        self.assertIsNone(order.seller_name)
        self.assertEqual(order.receiver_phone,"012345678")
        self.assertEqual(order.price,Decimal("38"))
        self.assertEqual(order.status,Order.STATUS_CREATED)
        self.assertTrue(order.tracking_no.startswith("DS"))
        self.assertEqual(OrderActivity.objects.filter(order=order).count(),1)
        self.assertEqual(AuditLog.objects.filter(module=AuditLog.MODULE_IMPORT).count(),1)
        repeat = self.confirm(data,result)
        self.assertEqual(repeat.status_code,200)
        self.assertTrue(repeat.json()["already_imported"])
        self.assertEqual(Order.objects.count(),2)
        self.assertEqual(ImportBatch.objects.count(),1)

    def test_invalid_rows_and_tampered_preview(self):
        wrong=self.row.copy();wrong[2]="1.2";wrong[3]="hello";wrong[5]=""
        response=self.post("order_sheet_preview",self.request_data([wrong]))
        self.assertEqual(response.status_code,400)
        self.assertEqual({e["field"] for e in response.json()["errors"]},{"quantity","cod","receiver_phone"})
        self.assertEqual(Order.objects.count(),0)
        data=self.request_data();result=self.review(data)
        altered=self.row.copy();altered[3]="50"
        self.assertEqual(self.confirm(self.request_data([altered]),result).status_code,409)
        self.assertEqual(self.confirm({**data,"seller":self.other.pk},result).status_code,409)
        self.assertEqual(self.post("order_sheet_confirm",data).status_code,400)
        self.assertEqual(Order.objects.count(),0)

    def test_strict_stock_review_and_commit(self):
        InventorySellerSetting.objects.create(seller=self.seller,stock_mode=InventorySellerSetting.STRICT)
        product=StockProduct.objects.create(seller=self.seller,name="Product A",sku="PROD-A")
        StockMovement.objects.create(seller=self.seller,product=product,movement_type=StockMovement.STOCK_IN,qty_delta=3)
        too_many=self.request_data([self.row,self.row])
        response=self.post("order_sheet_preview",too_many)
        self.assertEqual(response.status_code,400,response.content)
        self.assertEqual(Order.objects.count(),0)
        data=self.request_data();result=self.review(data)
        self.assertEqual(result["rows"][0]["stock_items"][0]["qty"],2)
        self.assertEqual(StockMovement.objects.count(),1)
        response=self.confirm(data,result)
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(OrderStockLink.objects.get(order=Order.objects.get()).reserved_qty,2)

    def test_changed_stock_requires_new_review(self):
        InventorySellerSetting.objects.create(seller=self.seller,stock_mode=InventorySellerSetting.STRICT)
        product=StockProduct.objects.create(seller=self.seller,name="Product A",sku="PROD-A")
        StockMovement.objects.create(seller=self.seller,product=product,movement_type=StockMovement.STOCK_IN,qty_delta=3)
        data=self.request_data()
        result=self.review(data)
        StockMovement.objects.create(seller=self.seller,product=product,movement_type=StockMovement.STOCK_IN,qty_delta=-2)
        response=self.confirm(data,result)
        self.assertEqual(response.status_code,409,response.content)
        self.assertFalse(Order.objects.exists())
        self.assertFalse(ImportBatch.objects.exists())

    def test_inactive_seller_and_empty_sheet_blocked(self):
        self.assertEqual(self.post("order_sheet_preview",self.request_data([[""]*11])).status_code,400)
        self.seller.is_active=False; self.seller.save()
        self.assertEqual(self.post("order_sheet_preview",self.request_data()).status_code,400)

    def test_stock_failure_rolls_back_whole_batch(self):
        data=self.request_data(); result=self.review(data)
        with patch("inventory.services.auto_link_order_stock",side_effect=RuntimeError("test rollback")):
            response=self.confirm(data,result)
        self.assertEqual(response.status_code,500)
        self.assertFalse(Order.objects.exists())
        self.assertFalse(ImportBatch.objects.exists())

    def test_excel_legacy_import_still_works(self):
        wb=Workbook();ws=wb.active
        ws.append(["Customer CODE","Order Coder","Seller Name","Description","quantity","COD","Receiver name","Phone","Address","Deliver Fee","Additional","Price","Remark"])
        ws.append([self.seller.code,"XLS-1",self.seller.name,"Example",1,10,"Receiver","012345678","PP",0,0,10,""])
        stream=io.BytesIO();wb.save(stream)
        response=self.client.post(reverse("import_orders"),{"file":SimpleUploadedFile("orders.xlsx",stream.getvalue())})
        self.assertEqual(response.status_code,302)
        self.assertEqual(Order.objects.get().seller_order_code,"XLS-1")

    def test_mixed_seller_rows_and_prefilled_blank_rows(self):
        first=[self.seller.code,self.row[0],"Agent Lina",*self.row[1:]]
        second=[self.other.code,"OTHER-1","","Other product","1","0","Buyer","098765432","PP","0","0","0",""]
        prefilled=[self.seller.code,"",self.seller.name]+[""]*10
        payload={"rows":[first,second,prefilled]}
        result=self.review(payload)
        self.assertEqual(result["summary"]["orders"],2)
        self.assertEqual(len(result["sellers"]),2)
        self.assertEqual(result["rows"][0]["seller_name"],"Agent Lina")
        self.assertEqual(result["rows"][0]["shop_name"],self.seller.name)
        self.assertEqual(result["rows"][1]["seller_name"],"")
        self.assertEqual(result["rows"][1]["shop_name"],self.other.name)
        response=self.confirm(payload,result)
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(Order.objects.count(),2)
        self.assertEqual(ImportBatch.objects.count(),1)
        self.assertEqual(Order.objects.get(seller_order_code="OTHER-1").seller,self.other)
        self.assertIsNone(Order.objects.get(seller_order_code="OTHER-1").seller_name)
        self.assertEqual(Order.objects.get(seller_order_code="S-1").seller_name,"Agent Lina")
        self.assertTrue(self.confirm(payload,result).json()["already_imported"])

    def test_seller_code_required_in_each_populated_row(self):
        row=["",self.row[0],"Invalid seller name",*self.row[1:]]
        response=self.post("order_sheet_preview",{"rows":[row]})
        self.assertEqual(response.status_code,400,response.content)
        self.assertEqual(response.json()["errors"][0]["field"],"seller_code")

    def test_inventory_picker_isolates_products_by_seller(self):
        p1=StockProduct.objects.create(seller=self.seller,name="First product",sku="FIRST-1")
        StockProduct.objects.create(seller=self.other,name="Other product",sku="OTHER-1")
        StockProduct.objects.create(seller=self.seller,name="Inactive",sku="INACTIVE",is_active=False)
        StockMovement.objects.create(seller=self.seller,product=p1,movement_type=StockMovement.STOCK_IN,qty_delta=5)
        response=self.client.get(reverse("order_sheet_products"),{"code":self.seller.code})
        self.assertEqual(response.status_code,200)
        self.assertEqual([p["sku"] for p in response.json()["products"]],["FIRST-1"])
        self.assertEqual(response.json()["products"][0]["available"],5)
        self.assertEqual(self.client.get(reverse("order_sheet_products"),{"code":"missing"}).status_code,400)

    def test_skip_description_does_not_reserve_only_inventory_product(self):
        product=StockProduct.objects.create(seller=self.seller,name="Only product",sku="ONLY-1")
        StockMovement.objects.create(seller=self.seller,product=product,movement_type=StockMovement.STOCK_IN,qty_delta=5)
        row=[self.seller.code,"SKIP-1",self.seller.name,"","2","10","Buyer","012345678","PP","0","0","10",""]
        payload={"rows":[row]}
        result=self.review(payload)
        self.assertTrue(result["rows"][0]["description_skipped"])
        self.assertEqual(result["rows"][0]["stock_items"],[])
        response=self.confirm(payload,result)
        self.assertEqual(response.status_code,200,response.content)
        order=Order.objects.get(seller_order_code="SKIP-1")
        link=OrderStockLink.objects.get(order=order)
        self.assertEqual(link.reserved_qty,0)
        self.assertEqual(order.product_desc,"*")
        from inventory.services import current_available_qty
        self.assertEqual(current_available_qty(product),5)

    def test_strict_stock_requires_description(self):
        InventorySellerSetting.objects.create(seller=self.seller,stock_mode=InventorySellerSetting.STRICT)
        product=StockProduct.objects.create(seller=self.seller,name="Only product",sku="ONLY-1")
        StockMovement.objects.create(seller=self.seller,product=product,movement_type=StockMovement.STOCK_IN,qty_delta=5)
        row=[self.seller.code,"SKIP-STRICT",self.seller.name,"","1","10","Buyer","012345678","PP","0","0","10",""]
        response=self.post("order_sheet_preview",{"rows":[row]})
        self.assertEqual(response.status_code,400,response.content)
        self.assertEqual(response.json()["errors"][0]["field"],"product_desc")
        picker=self.client.get(reverse("order_sheet_products"),{"code":self.seller.code})
        self.assertFalse(picker.json()["can_skip"])

    def test_product_photo_url_and_inline_assets(self):
        product=StockProduct.objects.create(seller=self.seller,name="Photo product",sku="PHOTO-1",photo="stock_products/test-photo.jpg")
        result=self.client.get(reverse("order_sheet_products"),{"code":self.seller.code})
        self.assertTrue(result.json()["can_skip"])
        self.assertIn("stock_products/test-photo.jpg",result.json()["products"][0]["photo_url"])
        sheet=OrderWorksheet.objects.create(name="Photo test",state=blank_state(),created_by=self.staff)
        response=self.client.get(reverse("order_sheet_detail",args=[sheet.pk]))
        self.assertContains(response,"DS Sheets V11")
        self.assertContains(response,'id="dss-context-menu"')
        self.assertContains(response,'grid.addEventListener("contextmenu"')
        self.assertContains(response,"function skipDescription")
        self.assertContains(response,"dss-product-thumb")

    def test_locked_and_non_staff(self):
        lock=SystemLock.get_lock()
        lock.active=True;lock.locked_by=self.staff;lock.save()
        response=self.post("order_sheet_preview",self.request_data())
        self.assertEqual(response.status_code,423)
        lock.active=False;lock.save()
        self.staff.is_staff=False;self.staff.save()
        self.assertNotEqual(self.client.get(reverse("order_sheet")).status_code,200)

    def test_saved_draft_list_and_permissions(self):
        response=self.client.post(reverse("order_sheet"),{"name":"Morning orders"})
        sheet=OrderWorksheet.objects.get(name="Morning orders")
        self.assertRedirects(response,reverse("order_sheet_detail",args=[sheet.pk]))
        self.assertEqual(list(sheet.editors.all()),[self.staff])
        self.assertContains(self.client.get(reverse("order_sheet"),{"q":"Morning"}),"Morning orders")
        self.assertNotContains(self.client.get(reverse("order_sheet"),{"q":"afternoon"}),"Morning orders")
        self.client.force_login(get_user_model().objects.create_user("sheet_nonstaff",password="testing123"))
        self.assertIn(self.client.get(reverse("order_sheet_state",args=[sheet.pk])).status_code,(302,403))
        self.assertIn(self.client.get(reverse("order_sheet_customer"),{"phone":"012345678"}).status_code,(302,403))

    def test_collaboration_merge_conflict_and_contributors(self):
        import copy
        sheet=OrderWorksheet.objects.create(name="Shared",state=blank_state(),created_by=self.staff)
        sheet.editors.add(self.staff)
        url=reverse("order_sheet_state",args=[sheet.pk])
        base=copy.deepcopy(sheet.state)
        mine=copy.deepcopy(base);mine["rows"][0][5]="50";mine["rows"][0][2]="Agent A"
        other=copy.deepcopy(base);other["rows"][0][8]="Phnom Penh"
        def save(state):
            return self.client.post(url,json.dumps({"sheet_version":9,"revision":0,"base":base,"state":state}),content_type="application/json")
        self.assertEqual(save(mine).status_code,200)
        staff2=get_user_model().objects.create_user("sheet_staff_two",password="testing123",is_staff=True)
        self.client.force_login(staff2)
        response=save(other);self.assertEqual(response.status_code,200,response.content)
        sheet.refresh_from_db()
        self.assertEqual(sheet.state["rows"][0][5],"50")
        self.assertEqual(sheet.state["rows"][0][2],"Agent A")
        self.assertEqual(sheet.state["rows"][0][8],"Phnom Penh")
        self.assertEqual(set(sheet.editors.all()),{self.staff,staff2})
        other["rows"][0][5]="99"
        self.assertEqual(save(other).status_code,409)
        sheet.refresh_from_db();self.assertEqual(sheet.state["rows"][0][5],"50")
        self.assertTrue(self.client.get(url,{"revision":sheet.revision}).json()["unchanged"])

    def test_saved_import_once_and_stale_preview(self):
        import copy
        sheet=OrderWorksheet.objects.create(name="Import once",state=blank_state(),created_by=self.staff)
        sheet.state["rows"][0]=[self.seller.code,self.row[0],"",*self.row[1:]]
        sheet.save()
        payload={"sheet_version":9,"rows":sheet.state["rows"],"worksheet_id":sheet.pk,"revision":sheet.revision}
        proof=self.review(payload)
        # Independent price override (COD unchanged).
        new=copy.deepcopy(sheet.state);new["rows"][0][11]="100";new["rows"][0][2]="Local agent"
        url=reverse("order_sheet_state",args=[sheet.pk])
        res=self.client.post(url,json.dumps({"sheet_version":9,"revision":0,"base":sheet.state,"state":new}),content_type="application/json")
        self.assertEqual(res.status_code,200,res.content)
        self.assertEqual(self.confirm(payload,proof).status_code,409)
        sheet.refresh_from_db()
        payload={"sheet_version":9,"rows":sheet.state["rows"],"worksheet_id":sheet.pk,"revision":sheet.revision}
        proof1=self.review(payload);proof2=self.review(payload)
        self.assertEqual(proof1["summary"]["price"],"100.00")
        self.assertEqual(proof1["summary"]["cod"],"38.00")
        self.assertEqual(self.confirm(payload,proof1).status_code,200)
        repeat=self.confirm(payload,proof2)
        self.assertEqual(repeat.status_code,200,repeat.content)
        self.assertTrue(repeat.json()["already_imported"])
        self.assertEqual(Order.objects.count(),1)
        sheet.refresh_from_db();self.assertIsNotNone(sheet.imported_at)
        self.assertEqual(sheet.name,"Sample Shop")
        self.assertIn("Sample Shop",sheet.imported_batch.filename)
        download=self.client.get(reverse("download_import_batch_excel",args=[sheet.imported_batch_id]))
        self.assertEqual(download.status_code,200)
        self.assertIn("Sample Shop - Sheet",download["Content-Disposition"])
        self.assertEqual(Order.objects.get().seller_name,"Local agent")
        exported=list(load_workbook(io.BytesIO(download.content)).active.values)
        self.assertEqual(exported[1][3:6],("Sample Shop",self.seller.code,"Local agent"))
        self.assertEqual(self.client.post(url,json.dumps({"sheet_version":9,"revision":payload["revision"],"base":new,"state":new}),content_type="application/json").status_code,409)

    def test_customer_recognition_exact_normalized_phone(self):
        Order.objects.create(tracking_no="TEST-HISTORY",seller=self.seller,receiver_phone="+855 12-345-678",
                             receiver_name="Prior customer",receiver_address="Previous address")
        url=reverse("order_sheet_customer")
        self.assertEqual(self.client.get(url,{"phone":"012345678"}).json()["match"],
                         {"receiver_name":"Prior customer","receiver_address":"Previous address"})
        self.assertIsNone(self.client.get(url,{"phone":"01234567"}).json()["match"])
        self.assertIsNone(self.client.get(url,{"phone":"0123"}).json()["match"])

    def test_multi_item_stock_quantity_and_price(self):
        InventorySellerSetting.objects.create(seller=self.seller,stock_mode=InventorySellerSetting.STRICT)
        first=StockProduct.objects.create(seller=self.seller,name="Item One",sku="ITEM-ONE")
        second=StockProduct.objects.create(seller=self.seller,name="Item Two",sku="ITEM-TWO")
        for product in [first,second]:
            StockMovement.objects.create(seller=self.seller,product=product,movement_type=StockMovement.STOCK_IN,qty_delta=20)
        row=[self.seller.code,"MULTI","","Item One x5 + Item Two x10","15","50","Buyer","012345678","PP","0","0","100",""]
        payload={"rows":[row]}
        result=self.review(payload)
        self.assertEqual(result["summary"]["quantity"],15)
        self.assertEqual(result["summary"]["cod"],"50.00")
        self.assertEqual(result["summary"]["price"],"100.00")
        self.assertEqual({item["product_id"]:item["qty"] for item in result["rows"][0]["stock_items"]},{first.pk:5,second.pk:10})
        self.assertEqual(self.confirm(payload,result).status_code,200)
        order=Order.objects.get()
        self.assertEqual((order.quantity,order.cod,order.price),(15,Decimal("50"),Decimal("100")))
        self.assertEqual(dict(OrderStockItem.objects.filter(order=order).values_list("product_id","reserved_qty")),{first.pk:5,second.pk:10})

    def test_automatic_shop_title_distinct_first_five(self):
        import copy
        from .sheet_drafts import shop_title
        shops=[Seller.objects.create(code=f"V6-{i}",name=f"Shop {i}") for i in range(1,11)]
        sheet=OrderWorksheet.objects.create(name="Morning",name_seed="Morning",state=blank_state(),created_by=self.staff)
        base=copy.deepcopy(sheet.state);new=copy.deepcopy(base)
        for i,seller in enumerate(shops):
            new["rows"][i][0]=seller.code
            new["rows"][i][2]=f"Agent {i+1}"
        new["rows"][10][0]=shops[0].code  # duplicate code does not repeat name
        url=reverse("order_sheet_state",args=[sheet.pk])
        res=self.client.post(url,json.dumps({"sheet_version":9,"revision":0,"base":base,"state":new}),content_type="application/json")
        self.assertEqual(res.status_code,200,res.content)
        expected="Shop 1, Shop 2, Shop 3, Shop 4, Shop 5 + 5 other shops"
        self.assertEqual(res.json()["worksheet"]["name"],expected)
        self.assertContains(self.client.get(reverse("order_sheet"),{"q":"Shop 1"}),expected)
        sheet.refresh_from_db();self.assertEqual(sheet.name,expected)
        blank=copy.deepcopy(new)
        for row in blank["rows"]:row[0]=""
        res=self.client.post(url,json.dumps({"sheet_version":9,"revision":sheet.revision,"base":new,"state":blank}),content_type="application/json")
        self.assertEqual(res.json()["worksheet"]["name"],"Morning")
        long=shop_title(["A"*200,"B"*200,"C"*200,"D"*200,"E"*200,"F"],"Default")
        self.assertLessEqual(len(long),160)
        self.assertTrue(long.endswith("+ 1 other shop"))
        self.assertIn("E",long)

    def test_presence_is_ephemeral_and_isolated_from_revision(self):
        from datetime import timedelta
        from django.utils import timezone
        sheet=OrderWorksheet.objects.create(name="Presence",state=blank_state(),created_by=self.staff)
        other_sheet=OrderWorksheet.objects.create(name="Other",state=blank_state(),created_by=self.staff)
        sheet.editors.add(self.staff)
        staff2=get_user_model().objects.create_user("presence_two",password="testing123",is_staff=True)
        url=reverse("order_sheet_presence",args=[sheet.pk])
        def send(client,row,col,leave=False,target=url):
            payload={"client":client,"active_row":row,"anchor_row":row,"active_col":col,"anchor_col":col,"leave":leave}
            return self.client.post(target,json.dumps(payload),content_type="application/json")
        a,b="a"*32,"b"*32
        r1,r2=sheet.state["ids"][:2]
        self.assertEqual(send(a,r1,5).json()["peers"],[])
        self.client.force_login(staff2)
        peers=send(b,r2,7).json()["peers"]
        self.assertEqual(len(peers),1);self.assertEqual(peers[0]["username"],self.staff.username)
        self.assertEqual((peers[0]["active_row"],peers[0]["active_col"]),(r1,5))
        self.assertEqual(send(b,r2,9,target=reverse("order_sheet_presence",args=[other_sheet.pk])).json()["peers"],[])
        self.client.force_login(self.staff)
        peers=send(a,r1,6).json()["peers"]
        self.assertEqual((peers[0]["active_row"],peers[0]["active_col"]),(r2,7))
        OrderWorksheetPresence.objects.filter(worksheet=sheet,user=staff2).update(last_seen=timezone.now()-timedelta(seconds=21))
        self.assertEqual(send(a,r1,6).json()["peers"],[])
        sheet.refresh_from_db();self.assertEqual(sheet.revision,0)
        self.assertEqual(list(sheet.editors.all()),[self.staff])
        self.assertEqual(send(a,r1,6,leave=True).status_code,200)
        self.assertFalse(OrderWorksheetPresence.objects.filter(worksheet=sheet,user=self.staff).exists())
        self.assertEqual(send(a,r1,99).status_code,400)

    def test_optional_seller_name_saved_cleared_and_not_counted_as_order(self):
        import copy
        sheet=OrderWorksheet.objects.create(name="Morning",state=blank_state(),created_by=self.staff)
        url=reverse("order_sheet_state",args=[sheet.pk])
        base=copy.deepcopy(sheet.state); draft=copy.deepcopy(base)
        draft["rows"][0]=[self.seller.code,self.row[0],"Agent A",*self.row[1:]]
        draft["rows"][1][0]=self.seller.code
        draft["rows"][1][2]="Prefilled agent"
        def save(old,new,revision,version=True):
            data={"revision":revision,"base":old,"state":new}
            if version:data["sheet_version"]=9
            return self.client.post(url,json.dumps(data),content_type="application/json")
        res=save(base,draft,0)
        self.assertEqual(res.status_code,200,res.content)
        sheet.refresh_from_db()
        self.assertEqual(sheet.state["rows"][0][2],"Agent A")
        self.assertEqual(sheet.name,self.seller.name)
        self.assertEqual(self.client.get(url).json()["worksheet"]["state"]["rows"][0][2],"Agent A")
        cleared=copy.deepcopy(draft);cleared["rows"][0][2]=""
        # Old V6 tabs must not silently erase editable names.
        self.assertEqual(save(draft,cleared,sheet.revision,False).status_code,409)
        sheet.refresh_from_db();self.assertEqual(sheet.state["rows"][0][2],"Agent A")
        self.assertEqual(save(draft,cleared,sheet.revision).status_code,200)
        sheet.refresh_from_db()
        self.assertEqual(sheet.state["rows"][0][2],"")
        payload={"sheet_version":9,"rows":sheet.state["rows"],"worksheet_id":sheet.pk,"revision":sheet.revision}
        result=self.review(payload)
        self.assertEqual(result["summary"]["orders"],1)
        self.assertEqual(result["rows"][0]["seller_name"],"")
        changed=copy.deepcopy(payload);changed["rows"][0][2]="Unreviewed"
        self.assertEqual(self.post("order_sheet_preview",changed).status_code,409)
        self.assertEqual(self.confirm(payload,result).status_code,200)
        self.assertIsNone(Order.objects.get().seller_name)
        sheet.refresh_from_db()
        download=self.client.get(reverse("download_import_batch_excel",args=[sheet.imported_batch_id]))
        exported=list(load_workbook(io.BytesIO(download.content)).active.values)
        self.assertEqual(exported[1][3:6],("Sample Shop",self.seller.code,None))

    def test_seller_name_overlong_is_validated_independently(self):
        payload={"rows":[[self.seller.code,self.row[0],"A"*256,*self.row[1:]]]}
        response=self.post("order_sheet_preview",payload)
        self.assertEqual(response.status_code,400)
        self.assertIn("seller_name",[e["field"] for e in response.json()["errors"]])
        self.assertFalse(Order.objects.exists())

    def test_shop_search_data_includes_phone_and_excludes_inactive(self):
        self.seller.phone="+855 12 345 678"
        self.seller.save(update_fields=["phone"])
        inactive=Seller.objects.create(code="INACTIVE",name="Inactive Shop",phone="012000000",is_active=False)
        sheet=OrderWorksheet.objects.create(name="Search",state=blank_state(),created_by=self.staff)
        response=self.client.get(reverse("order_sheet_detail",args=[sheet.pk]))
        self.assertEqual(response.status_code,200)
        shops=response.context["sheet_sellers"]
        self.assertIn({"id":self.seller.pk,"code":self.seller.code,"name":self.seller.name,"phone":self.seller.phone},shops)
        self.assertNotIn(inactive.pk,[shop["id"] for shop in shops])
        self.assertContains(response,"Search by name, phone or code")

    def test_accounting_numbers_and_formulas_preview_and_import(self):
        from orders.sheet_values import money, quantity, text_value
        for source, expected in [("1,000","1000.00"),("1,00","1.00"),("1,02","1.02"),("៥០២,២","502.20"),("៥០២.២","502.20"),("1000","1000.00"),("=12/2","6.00"),("=12+2","14.00"),("=2/3","0.67"),("=1.005","1.01"),("1,234.56","1234.56")]:
            self.assertEqual(str(money(source)),expected,source)
        self.assertEqual(quantity("=៥*២"),10)
        self.assertEqual(quantity("១,០០០"),1000)
        self.assertEqual(text_value("12+2"),"12+2")
        self.assertEqual(text_value("+2+1"),"+2+1")
        self.assertEqual(text_value("=12+2"),"14")
        row=[self.seller.code,"FORMULA","=12+2","*","=៥*២","៥០២,២","12+2","០១២៣៤៥៦៧៨","PP","1,02","=12/2","","+2+1"]
        payload={"rows":[row]}
        result=self.review(payload)
        display=result["rows"][0]
        self.assertEqual(display["cod"],"502.20")
        self.assertEqual(display["price"],"502.20")
        self.assertEqual(display["quantity"],"10")
        self.assertEqual(display["delivery_fee"],"1.02")
        self.assertEqual(display["additional_fee"],"6.00")
        self.assertEqual(display["seller_name"],"14")
        self.assertEqual(display["receiver_name"],"12+2")
        self.assertEqual(display["remark"],"+2+1")
        self.assertEqual(display["receiver_phone"],"012345678")
        self.assertEqual(self.confirm(payload,result).status_code,200)
        order=Order.objects.get(seller_order_code="FORMULA")
        self.assertEqual(order.cod,Decimal("502.20"))
        self.assertEqual(order.price,Decimal("502.20"))
        self.assertEqual(order.delivery_fee,Decimal("1.02"))
        self.assertEqual(order.quantity,10)
        self.assertEqual(order.seller_name,"14")

    def test_malformed_formulas_and_text_in_amounts_rejected(self):
        from orders.sheet_values import money
        for source in ("=1/0","=2**3","=SUM(1,2)","=open('x')","=1+", "12+2","+2+1", "1.234", "-1", "=1-2"):
            with self.subTest(source=source):
                with self.assertRaises(ValueError): money(source)
        row=[self.seller.code,self.row[0],"",*self.row[1:]]
        row[5]="=1/0"
        response=self.post("order_sheet_preview",{"rows":[row]})
        self.assertEqual(response.status_code,400)
        self.assertIn("cod",[e["field"] for e in response.json()["errors"]])
        self.assertFalse(Order.objects.exists())


    def test_list_defaults_to_today_and_yesterday_cambodia_time(self):
        from datetime import datetime, timedelta, timezone as utc_timezone
        from django.utils import timezone
        # Local midnight: Dec 19 17:00 UTC = Dec 20 00:00 in Phnom Penh.
        with timezone.override("Asia/Phnom_Penh"):
            now = datetime(2026, 12, 19, 18, tzinfo=utc_timezone.utc)
            with patch("django.utils.timezone.now", return_value=now):
                days = {}
                for name, dt in (
                    ("today", now),
                    ("yesterday", datetime(2026, 12, 18, 17, tzinfo=utc_timezone.utc)),
                    ("older", datetime(2026, 12, 18, 16, 59, 59, tzinfo=utc_timezone.utc)),
                    ("future", datetime(2026, 12, 20, 17, tzinfo=utc_timezone.utc)),
                ):
                    sheet = OrderWorksheet.objects.create(name="Sheet "+name, state=blank_state(), created_by=self.staff)
                    OrderWorksheet.objects.filter(pk=sheet.pk).update(created_at=dt, updated_at=now)
                    days[name] = sheet.pk
                def page(params=None):
                    response=self.client.get(reverse("order_sheet"), params or {})
                    self.assertEqual(response.status_code, 200)
                    return response, {sheet.pk for sheet in response.context["page"]}
                response, ids=page()
                self.assertEqual(ids, {days["today"], days["yesterday"]})
                self.assertEqual((response.context["start"], response.context["end"]), ("2026-12-19", "2026-12-20"))
                _, ids=page({"from":"2026-12-18","to":"2026-12-18"})
                self.assertEqual(ids, {days["older"]})
                _, ids=page({"from":"","to":""})
                self.assertEqual(ids, set(days.values()))
                _, ids=page({"from":"","to":"","q":"older"})
                self.assertEqual(ids, {days["older"]})
                _, ids=page({"q":"older"})
                self.assertEqual(ids, set())
                response, ids=page({"from":"2026-02-30"})
                self.assertEqual(ids,set())
                self.assertContains(response,"Enter valid dates.")
                response,ids=page({"from":"2026-12-20","to":"2026-12-19"})
                self.assertEqual(ids,set())
                self.assertContains(response,"From date must be on or before To date.")

    def test_draft_delete_permissions_and_post_only(self):
        from django.contrib.auth.models import Permission
        sheet=OrderWorksheet.objects.create(name="Delete target",state=blank_state(),created_by=self.staff)
        other=get_user_model().objects.create_user("delete_other",password="testing123",is_staff=True)
        nonstaff=get_user_model().objects.create_user("delete_nonstaff",password="testing123")
        url=reverse("order_sheet_delete",args=[sheet.pk])
        self.assertContains(self.client.get(reverse("order_sheet")), f'data-delete-url="{url}"')
        self.assertEqual(self.client.get(url).status_code,405)
        self.assertEqual(self.client.post(url,{}).status_code,400)
        self.client.force_login(other)
        self.assertNotContains(self.client.get(reverse("order_sheet")),f'data-delete-url="{url}"')
        self.assertEqual(self.client.post(url,{"revision":0}).status_code,403)
        self.client.force_login(nonstaff)
        self.assertIn(self.client.post(url,{"revision":0}).status_code,(302,403))
        self.assertTrue(OrderWorksheet.objects.filter(pk=sheet.pk).exists())
        self.client.force_login(other)
        other.user_permissions.add(Permission.objects.get(codename="delete_orderworksheet"))
        self.assertContains(self.client.get(reverse("order_sheet")),f'data-delete-url="{url}"')
        self.assertEqual(self.client.post(url,{"revision":0}).status_code,200)
        self.assertFalse(OrderWorksheet.objects.filter(pk=sheet.pk).exists())
        self.assertEqual(AuditLog.objects.get(field_name="worksheet",object_id=sheet.pk).created_by,other)

    def test_delete_checks_revision_presence_and_preserves_imported_orders(self):
        from datetime import timedelta
        from django.utils import timezone
        sheet=OrderWorksheet.objects.create(name="Draft",state=blank_state(),created_by=self.staff,revision=2)
        sheet.state["rows"][0]=[self.seller.code,self.row[0],"",*self.row[1:]]
        sheet.save()
        sheet.editors.add(self.staff)
        url=reverse("order_sheet_delete",args=[sheet.pk])
        presence=OrderWorksheetPresence.objects.create(
            worksheet=sheet,user=self.staff,client_id="a"*32,active_row=sheet.state["ids"][0],
            anchor_row=sheet.state["ids"][0],active_col=0,anchor_col=0,last_seen=timezone.now())
        self.assertEqual(self.client.post(url,{"revision":1}).status_code,409)
        self.assertEqual(self.client.post(url,{"revision":2}).status_code,409)
        OrderWorksheetPresence.objects.filter(pk=presence.pk).update(last_seen=timezone.now()-timedelta(seconds=25))
        self.assertEqual(self.client.post(url,{"revision":2}).status_code,200)
        self.assertFalse(OrderWorksheet.objects.filter(pk=sheet.pk).exists())
        self.assertFalse(OrderWorksheetPresence.objects.filter(pk=presence.pk).exists())
        self.assertFalse(Order.objects.exists())
        self.assertFalse(ImportBatch.objects.exists())
        state_url=reverse("order_sheet_state",args=[sheet.pk])
        self.assertEqual(self.client.get(state_url).status_code,409)
        self.assertEqual(self.client.post(state_url,json.dumps({"sheet_version":9,"revision":2,"base":sheet.state,"state":sheet.state}),content_type="application/json").status_code,409)
        self.assertEqual(self.client.post(url,{"revision":2}).status_code,409)
        imported=OrderWorksheet.objects.create(name="Real import",state=sheet.state,created_by=self.staff)
        payload={"sheet_version":9,"rows":imported.state["rows"],"worksheet_id":imported.pk,"revision":imported.revision}
        result=self.review(payload)
        self.assertEqual(self.confirm(payload,result).status_code,200)
        imported.refresh_from_db()
        imported_url=reverse("order_sheet_delete",args=[imported.pk])
        admin=get_user_model().objects.create_superuser("sheet_delete_admin",password="testing123")
        self.client.force_login(admin)
        self.assertNotContains(self.client.get(reverse("order_sheet")),f'data-delete-url="{imported_url}"')
        self.assertEqual(self.client.post(imported_url,{"revision":imported.revision}).status_code,409)
        self.assertTrue(OrderWorksheet.objects.filter(pk=imported.pk).exists())
        self.assertEqual(Order.objects.count(),1)
        self.assertEqual(ImportBatch.objects.count(),1)

    def test_draft_delete_csrf_and_admin_override(self):
        from django.test import Client
        admin=get_user_model().objects.create_superuser("delete_admin",password="testing123")
        draft=OrderWorksheet.objects.create(name="Other staff draft",state=blank_state(),created_by=self.staff)
        client=Client(enforce_csrf_checks=True)
        client.force_login(admin)
        url=reverse("order_sheet_delete",args=[draft.pk])
        response=client.get(reverse("order_sheet"))
        self.assertContains(response,f'data-delete-url="{url}"')
        self.assertEqual(client.post(url,{"revision":0}).status_code,403)
        token=client.cookies["csrftoken"].value
        self.assertEqual(client.post(url,{"revision":0},HTTP_X_CSRFTOKEN=token).status_code,200)
        self.assertFalse(OrderWorksheet.objects.filter(pk=draft.pk).exists())
