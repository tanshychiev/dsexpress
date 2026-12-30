"""DS Express staff order worksheet: preview first, atomic import second."""
import hashlib
import json
import logging
import re
import uuid
from decimal import Decimal, InvalidOperation
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db import transaction, OperationalError, IntegrityError
from django.db.models import F, Value
from django.db.models.functions import Replace
from django.core.paginator import Paginator
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.http import JsonResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from masterdata.models import Seller
from .import_service import _inventory_check_and_prepare_items, create_import_batch
from .models import ImportBatch, OrderWorksheet, OrderWorksheetPresence, Order, AuditLog
from .sheet_drafts import blank_state, clean_state, merge_state, counts, SheetConflict, shop_title, worksheet_shop_names, ID_RE
from .views import _make_tracking_no
from .sheet_values import money as sheet_money, quantity as sheet_quantity, text_value, ascii_digits

logger = logging.getLogger(__name__)
MAX_ROWS = 1000
SHEET_VERSION = 9
SALT = "orders.ds-sheet-preview.v3"
FIELDS = (
    "seller_order_code", "product_desc", "quantity", "cod", "receiver_name",
    "receiver_phone", "receiver_address", "delivery_fee", "additional_fee", "price", "remark",
)
SHEET_FIELDS = ("seller_code", "seller_order_code", "seller_name", *FIELDS[1:])
LENGTHS = {"seller_name": 255, "seller_order_code": 100, "product_desc": 255, "receiver_name": 200,
           "receiver_phone": 50, "receiver_address": 2000, "remark": 2000}
LABELS = {
    "seller_code": "Shop code", "seller_name": "Seller name", "seller_order_code": "Order code", "product_desc": "Description",
    "quantity": "Quantity", "cod": "COD", "receiver_name": "Receiver name",
    "receiver_phone": "Phone", "receiver_address": "Address",
    "delivery_fee": "Delivery fee", "additional_fee": "Additional fee",
    "price": "Price", "remark": "Remark",
}


def _error(message, status=400, errors=None):
    return JsonResponse({"ok": False, "message": message, "errors": errors or []}, status=status)


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), default=str).encode()).hexdigest()


def _load_payload(request):
    if len(request.body) > 5_000_000:
        raise ValueError("The worksheet is too large. Import smaller batches.")
    try:
        body = json.loads(request.body)
    except (ValueError, UnicodeError):
        raise ValueError("Invalid worksheet data.") from None
    if not isinstance(body, dict):
        raise ValueError("Invalid worksheet data.")
    rows = body.get("rows")
    if not isinstance(rows, list) or not 0 < len(rows) <= MAX_ROWS:
        raise ValueError(f"Enter between 1 and {MAX_ROWS} rows.")
    # Accept the old one-seller V1 payload as well, so stale clients fail safely.
    legacy_seller = None
    legacy_id = body.get("seller")
    if legacy_id is not None:
        if type(legacy_id) is not int or not (0 < legacy_id <= 2**63-1):
            raise ValueError("Choose an active seller.")
        legacy_seller = Seller.objects.filter(pk=legacy_id, is_active=True).first()
        if legacy_seller is None:
            raise ValueError("Seller is missing or inactive.")
    clean = []
    for row in rows:
        size = len(FIELDS) if legacy_seller else len(SHEET_FIELDS)
        if not isinstance(row, list) or len(row) != size:
            raise ValueError("Invalid worksheet columns. Refresh the page and try again.")
        if any(not isinstance(cell, str) or len(cell) > 2000 for cell in row):
            raise ValueError("Each cell must contain text of at most 2,000 characters.")
        row = [cell.strip() for cell in row]
        if legacy_seller:
            row = [legacy_seller.code, row[0], "", *row[1:]] if any(row) else [""]*len(SHEET_FIELDS)
        clean.append(row)
    return clean, body.get("token")


def _has_order(values):
    # Pre-fill shop codes and optional seller names without creating empty orders.
    return any(value for i, value in enumerate(values) if i not in (0, 2))


def _seller_map(rows, *, lock=False):
    codes = {row[0] for row in rows if _has_order(row) and row[0]}
    qs = Seller.objects.filter(code__in=codes).order_by("pk")
    if lock:
        qs = qs.select_for_update()
    return {seller.code: seller for seller in qs}


def _money(raw, default=None):
    if not raw:
        if default is None:
            raise ValueError("is required (enter 0 for no COD)")
        return default
    return sheet_money(raw)


def _prepare(rows, seller_map):
    prepared, display, errors = [], [], []
    used = {}
    totals = {key: Decimal("0.00") for key in ("cod", "delivery_fee", "additional_fee", "price")}
    total_qty = 0
    by_seller = {}
    from inventory.models import InventorySellerSetting
    stock_modes = dict(InventorySellerSetting.objects.filter(
        seller_id__in=[seller.pk for seller in seller_map.values()]
    ).values_list("seller_id", "stock_mode"))
    for row_no, values in enumerate(rows, 1):
        if not _has_order(values):
            continue
        raw = dict(zip(SHEET_FIELDS, values))
        data = {key: raw[key] for key in FIELDS}
        data["seller_name"] = raw["seller_name"]
        before = len(errors)

        def err(field, message):
            errors.append({"row": row_no, "field": field, "message": f"Row {row_no}: {LABELS.get(field, field)} {message}."})

        seller = seller_map.get(raw["seller_code"])
        if not seller or not seller.is_active:
            err("seller_code", "must match an active shop")
            continue
        # Arithmetic formulas are allowed in data cells, but not in shop
        # identity or phone fields. Plain text is never interpreted as math.
        for field in ("seller_order_code", "seller_name", "product_desc", "receiver_name", "receiver_address", "remark"):
            try:
                data[field] = text_value(raw[field])
            except ValueError as exc:
                err(field, str(exc))
        data["receiver_phone"] = ascii_digits(raw["receiver_phone"])
        data["seller_order_code"] = data["seller_order_code"] or "*"
        data["product_desc"] = data["product_desc"] or "*"
        for field, limit in LENGTHS.items():
            if len(data[field]) > limit:
                err(field, f"must not exceed {limit} characters")
        for field in ("receiver_phone", "receiver_address"):
            if not raw[field]:
                err(field, "is required")
        try:
            data["quantity"] = sheet_quantity(raw["quantity"] or "1")
        except ValueError as exc:
            err("quantity", str(exc))

        for field in ("cod", "delivery_fee", "additional_fee", "price"):
            default = (data.get("cod") if field == "price" else
                       Decimal("0.00") if field in ("delivery_fee", "additional_fee") else None)
            if field == "price" and not isinstance(default, Decimal):
                default = Decimal("0.00")
            try:
                data[field] = _money(raw[field], default)
            except ValueError as exc:
                err(field, str(exc))
        if len(errors) != before:
            continue
        # Skipping is explicit; never auto-reserve a seller's only product merely
        # because the worksheet description was blank or '*'.
        skip_stock = raw["product_desc"] in ("", "*")
        mode = stock_modes.get(seller.pk, InventorySellerSetting.OPTIONAL)
        if skip_stock and mode == InventorySellerSetting.STRICT:
            err("product_desc", "is required for Strict Stock shops; choose a product")
            continue
        if skip_stock:
            ok, stock_error, stock_items, final_qty = True, "", [], data["quantity"]
        else:
            # The shared importer understands mixed product quantities and stock modes.
            ok, stock_error, stock_items, final_qty = _inventory_check_and_prepare_items(
                seller=seller, product_desc=data["product_desc"], excel_qty=data["quantity"],
                strict_stock_used=used, read_only=True,
            )
        if not ok:
            err("product_desc", "— " + stock_error)
            continue
        if final_qty > 1_000_000:
            err("quantity", "exceeds the supported limit after parsing product quantities")
            continue
        if stock_items:
            canonical = " + ".join(f"{x['name']} x{x['qty']}" for x in stock_items)
            if len(canonical) > 255:
                err("product_desc", "is too long after matching inventory")
                continue
            data["product_desc"] = canonical
        data["quantity"] = final_qty
        data["seller"] = seller
        data["seller_name"] = data["seller_name"] or None
        data["stock_items_data"] = stock_items
        data["skip_stock_selection"] = skip_stock
        prepared.append(data)
        view = {key: str(data[key]) for key in FIELDS}
        view["seller_code"] = seller.code
        view["shop_name"] = seller.name
        view["seller_name"] = data["seller_name"] or ""
        view["row"] = row_no
        view["stock_items"] = stock_items
        view["description_skipped"] = skip_stock
        view["stock_note"] = "Skipped — no stock reserved" if skip_stock else ("Inventory selected" if stock_items else "Existing stock rules")
        display.append(view)
        total_qty += final_qty
        group = by_seller.setdefault(seller.code, {"code": seller.code, "name": seller.name,
                 "orders": 0, "quantity": 0, **{field: Decimal("0.00") for field in totals}})
        group["orders"] += 1
        group["quantity"] += final_qty
        for field in totals:
            totals[field] += data[field]
            group[field] += data[field]

    if not prepared and not errors:
        errors.append({"row": 0, "field": "", "message": "Add at least one order."})
    summary = {"orders": len(prepared), "quantity": total_qty,
               **{field: str(value) for field, value in totals.items()}}
    groups = [{**group, **{field: str(group[field]) for field in totals}} for group in by_seller.values()]
    return prepared, display, summary, errors, groups


def _worksheet_json(sheet):
    return {"id": sheet.pk, "name": sheet.name, "revision": sheet.revision,
            "state": sheet.state, "imported": bool(sheet.imported_at),
            "batch_url": reverse("import_batch_detail", args=[sheet.imported_batch_id]) if sheet.imported_batch_id else "",
            "creator": sheet.created_by.get_username() if sheet.created_by else "Former user",
            "editors": list(sheet.editors.order_by("username").values_list("username", flat=True)),
            "updated_at": timezone.localtime(sheet.updated_at).isoformat()}


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def order_sheet(request):
    if not request.user.is_staff:
        return _error("Staff access required.", 403)
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        if not name or len(name) > 160:
            return _error("Enter a worksheet name of up to 160 characters.")
        with transaction.atomic():
            sheet = OrderWorksheet.objects.create(name=name, name_seed=name, state=blank_state(), created_by=request.user)
            sheet.editors.add(request.user)
        return redirect("order_sheet_detail", pk=sheet.pk)
    sheets = OrderWorksheet.objects.select_related("created_by", "imported_batch").prefetch_related("editors")
    today = timezone.localdate()
    if "from" not in request.GET and "to" not in request.GET:
        start, end = (today-timedelta(days=1)).isoformat(), today.isoformat()
    else:
        # Explicit empty dates allow searching all historical worksheets.
        start, end = request.GET.get("from", ""), request.GET.get("to", "")
    query = request.GET.get("q", "").strip()
    filter_error = ""
    try:
        first, last = parse_date(start) if start else None, parse_date(end) if end else None
        if (start and first is None) or (end and last is None):
            raise ValueError
        if first and last and first > last:
            filter_error = "From date must be on or before To date."
        if first: sheets = sheets.filter(created_at__date__gte=first)
        if last: sheets = sheets.filter(created_at__date__lte=last)
    except (ValueError, OverflowError):
        filter_error = "Enter valid dates."
    if filter_error:
        sheets = sheets.none()
    if query: sheets = sheets.filter(name__icontains=query)
    page = Paginator(sheets, 40).get_page(request.GET.get("page"))
    can_delete_any = request.user.is_superuser or request.user.has_perm("orders.delete_orderworksheet")
    for sheet in page.object_list:
        sheet.total_orders, sheet.total_shops = counts(sheet.state)
        sheet.editor_names = ", ".join(u.get_username() for u in sheet.editors.all())
        sheet.can_delete = (not sheet.imported_at and not sheet.imported_batch_id
                            and (can_delete_any or sheet.created_by_id == request.user.pk))
    return render(request, "orders/order_sheet_list.html",
                  {"page": page, "start": start, "end": end, "q": query,
                   "filter_error": filter_error,
                   "default_name": "Orders " + today.isoformat()})


@login_required
@never_cache
@require_POST
def order_sheet_delete(request, pk):
    """Permanently delete only unimported drafts, never imported orders."""
    if not request.user.is_staff:
        return _error("Staff access required.", 403)
    try:
        revision = int(request.POST.get("revision", ""))
        if not 0 <= revision <= 2**63-1:
            raise ValueError
    except (ValueError, TypeError):
        return _error("Refresh the worksheet list and confirm deletion again.")
    try:
        with transaction.atomic():
            sheet = OrderWorksheet.objects.select_for_update().filter(pk=pk).first()
            if not sheet:
                return _error("This draft no longer exists. Refresh the list.", 409)
            if not (request.user.is_superuser or sheet.created_by_id == request.user.pk
                    or request.user.has_perm("orders.delete_orderworksheet")):
                return _error("Only its creator or a user with worksheet-delete permission can delete this draft.", 403)
            if sheet.imported_at or sheet.imported_batch_id:
                return _error("Imported worksheets cannot be deleted here.", 409)
            if sheet.revision != revision:
                return _error("This draft changed. Refresh the list and review before deleting.", 409)
            if OrderWorksheetPresence.objects.filter(worksheet=sheet, last_seen__gte=timezone.now()-timedelta(seconds=20)).exists():
                return _error("This draft is open in another tab or device. Close the worksheet, wait a few seconds, then retry.", 409)
            order_count, shop_count = counts(sheet.state)
            AuditLog.objects.create(
                module=AuditLog.MODULE_IMPORT, action=AuditLog.ACTION_DELETE,
                object_id=sheet.pk, object_repr=f"DS Sheet #{sheet.pk}: {sheet.name}",
                field_name="worksheet",
                note=f"Deleted unimported draft with {order_count} entered order(s) and {shop_count} shop(s). No orders or import batches deleted.",
                created_by=request.user)
            sheet.delete()
        return JsonResponse({"ok": True, "message": "Draft deleted."})
    except OperationalError:
        return _error("Another save is in progress. Refresh and try again.", 503)


@login_required
@never_cache
@require_GET
def order_sheet_detail(request, pk):
    if not request.user.is_staff:
        return _error("Staff access required.", 403)
    sheet = get_object_or_404(OrderWorksheet.objects.select_related("created_by"), pk=pk)
    sellers = list(Seller.objects.filter(is_active=True).exclude(code="").order_by("code", "name")
                   .values("id", "code", "name", "phone"))
    return render(request, "orders/order_sheet.html",
                  {"sheet_sellers": sellers, "max_rows": MAX_ROWS, "worksheet": sheet,
                   "worksheet_data": _worksheet_json(sheet)})


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def order_sheet_state(request, pk):
    if not request.user.is_staff:
        return _error("Staff access required.", 403)
    if request.method == "GET":
        sheet = OrderWorksheet.objects.filter(pk=pk).first()
        if sheet is None:
            return _error("This worksheet was deleted.", 409)
        if str(sheet.revision) == request.GET.get("revision"):
            return JsonResponse({"ok": True, "unchanged": True})
        return JsonResponse({"ok": True, "worksheet": _worksheet_json(sheet)})
    try:
        if len(request.body) > 12_000_000:
            raise ValueError("Worksheet is too large.")
        body = json.loads(request.body)
        if not isinstance(body, dict) or type(body.get("revision")) is not int or body["revision"] < 0:
            raise ValueError("Invalid worksheet version.")
        if body.get("sheet_version") != SHEET_VERSION:
            return _error("DS Sheets was updated. Download any unsaved draft and refresh before editing.", 409)
        base, proposed = clean_state(body.get("base")), clean_state(body.get("state"))
    except (ValueError, UnicodeError) as exc:
        return _error(str(exc))
    try:
        with transaction.atomic():
            sheet = OrderWorksheet.objects.select_for_update().filter(pk=pk).first()
            if sheet is None:
                return _error("This worksheet was deleted.", 409)
            if sheet.imported_at:
                return JsonResponse({"ok": False, "message": "This worksheet has already been imported.",
                                     "worksheet": _worksheet_json(sheet)}, status=409)
            if body["revision"] > sheet.revision or (body["revision"] == sheet.revision and base != sheet.state):
                raise SheetConflict("The saved worksheet version changed.")
            merged = merge_state(base, proposed, sheet.state)
            if merged != sheet.state:
                # Compare-and-swap also protects installations using SQLite.
                seed = sheet.name_seed or sheet.name
                name = shop_title(worksheet_shop_names(merged, Seller.objects), seed)
                updated = OrderWorksheet.objects.filter(pk=pk, revision=sheet.revision, imported_at__isnull=True).update(
                    state=merged, name=name, name_seed=seed, revision=F("revision")+1, updated_at=timezone.now())
                if not updated:
                    raise SheetConflict("The worksheet was updated by another user. Synchronize again.")
                sheet.refresh_from_db()
                sheet.editors.add(request.user)
            return JsonResponse({"ok": True, "worksheet": _worksheet_json(sheet)})
    except SheetConflict as exc:
        sheet = OrderWorksheet.objects.filter(pk=pk).first()
        if sheet is None:
            return _error("This worksheet was deleted.", 409)
        return JsonResponse({"ok": False, "message": str(exc), "worksheet": _worksheet_json(sheet)}, status=409)
    except OperationalError:
        return _error("Another save is in progress. Retrying shortly.", 503)


@login_required
@never_cache
@require_POST
def order_sheet_presence(request, pk):
    """Report foreground selection and receive the other active tabs."""
    if not request.user.is_staff:
        return _error("Staff access required.", 403)
    if len(request.body) > 4096:
        return _error("Invalid selection.")
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError
        client = data.get("client")
        if not isinstance(client, str) or not ID_RE.fullmatch(client):
            raise ValueError
        leaving = data.get("leave") is True
        if not leaving:
            active_row, anchor_row = data.get("active_row"), data.get("anchor_row")
            active_col, anchor_col = data.get("active_col"), data.get("anchor_col")
            if any(not isinstance(r, str) or not ID_RE.fullmatch(r) for r in (active_row, anchor_row)):
                raise ValueError
            if any(type(c) is not int or not 0 <= c < len(SHEET_FIELDS) for c in (active_col, anchor_col)):
                raise ValueError
    except (ValueError, UnicodeError):
        return _error("Invalid selection.")
    sheet = OrderWorksheet.objects.only("id", "imported_at").filter(pk=pk).first()
    if sheet is None:
        return _error("This worksheet was deleted.", 409)
    key = {"worksheet_id": pk, "user_id": request.user.pk, "client_id": client}
    now = timezone.now()
    try:
        if leaving or sheet.imported_at:
            OrderWorksheetPresence.objects.filter(**key).delete()
            return JsonResponse({"ok": True, "peers": []})
        current = OrderWorksheetPresence.objects.filter(**key).first()
        coords = {"active_row": active_row, "active_col": active_col, "anchor_row": anchor_row, "anchor_col": anchor_col}
        # Write only on selection changes or a six-second heartbeat, leaving
        # ordinary polling read-only on the shared SQLite database.
        if not current or current.last_seen < now-timedelta(seconds=6) or any(getattr(current,k)!=v for k,v in coords.items()):
            if not current:
                OrderWorksheetPresence.objects.filter(last_seen__lt=now-timedelta(minutes=10)).delete()
            OrderWorksheetPresence.objects.update_or_create(**key, defaults={**coords, "last_seen": now})
        peers = list(OrderWorksheetPresence.objects.filter(
            worksheet_id=pk, last_seen__gte=now-timedelta(seconds=20), user__is_staff=True
        ).exclude(user_id=request.user.pk, client_id=client).select_related("user")
          .order_by("user_id", "client_id")[:60])
        return JsonResponse({"ok": True, "peers": [
            {"client": peer.client_id, "user_id": peer.user_id, "username": peer.user.get_username(),
             "active_row": peer.active_row, "active_col": peer.active_col,
             "anchor_row": peer.anchor_row, "anchor_col": peer.anchor_col} for peer in peers
        ]})
    except IntegrityError:
        if not OrderWorksheet.objects.filter(pk=pk).exists():
            return _error("This worksheet was deleted.", 409)
        return _error("Selection changed. Retrying shortly.", 503)
    except OperationalError:
        return _error("Another save is in progress. Retrying shortly.", 503)


def _phone_digits(value):
    s = re.sub(r"[\s()+.\-]", "", value or "")
    if not re.fullmatch(r"[0-9]{8,15}", s):
        return ""
    return "0"+s[3:] if s.startswith("855") and len(s) in (11, 12) else s


@login_required
@never_cache
@require_GET
def order_sheet_customer(request):
    if not request.user.is_staff:
        return _error("Staff access required.", 403)
    phone = _phone_digits(request.GET.get("phone", ""))
    if not phone: return JsonResponse({"ok": True, "match": None})
    variants = {phone}
    if phone.startswith("0"): variants.add("855"+phone[1:])
    qs = Order.objects.filter(is_deleted=False).exclude(status=Order.STATUS_VOID)
    expr = F("receiver_phone")
    for ch in (" ", "+", "-", "(", ")", ".", "\t"):
        expr = Replace(expr, Value(ch), Value(""))
    matches = qs.annotate(phone_clean=expr).filter(phone_clean__in=variants).order_by("-created_at", "-pk")
    # Use a single recent order, never combine names/addresses from different recipients.
    match = matches.exclude(receiver_name__isnull=True).exclude(receiver_name="").exclude(receiver_address__isnull=True).exclude(receiver_address="").values("receiver_name","receiver_address").first()
    if not match:
        match = matches.values("receiver_name","receiver_address").first()
    return JsonResponse({"ok": True, "match": match})


@login_required
@require_GET
def order_sheet_products(request):
    if not request.user.is_staff:
        return _error("Staff access required.", 403)
    code = (request.GET.get("code") or "").strip()
    seller = Seller.objects.filter(code=code, is_active=True).exclude(code="").first()
    if seller is None:
        return _error("Choose a valid seller first.", 400)
    from inventory.models import StockProduct, InventorySellerSetting
    from inventory.services import current_available_qty
    products = list(StockProduct.objects.filter(seller=seller, is_active=True).select_related("parent_group").order_by(F("parent_group__name").asc(nulls_last=True), "parent_group_id", "variant_name", "name", "pk"))
    names = {}
    for product in products:
        key = product.name.strip().casefold()
        names[key] = names.get(key, 0) + 1
    result = []
    for product in products:
        # Prefer a readable name in Description, but choose a SKU if the import
        # parser would split it or multiple inventory products share its name.
        name = product.name
        ambiguous = names[name.strip().casefold()] > 1 or bool(re.search(r"[+,;＋，；\n]|(?:[xX×*]\s*\d+)$|^\d+\s*[xX×*]", name))
        value = product.sku if ambiguous and product.sku else name
        try:
            photo_url = product.photo.url if product.photo else ""
        except (ValueError, NotImplementedError):
            photo_url = ""
        result.append({"id": product.pk, "name": name, "display_name": product.display_name, "sku": product.sku,
                       "available": current_available_qty(product), "value": value,
                       "photo_url": photo_url, "parent_group_id": product.parent_group_id,
                       "parent_group": product.parent_group.name if product.parent_group_id else "",
                       "variant_name": product.variant_label if product.parent_group_id else "",
                       "parent_photo_url": product.parent_group.cover_photo.url if product.parent_group_id and product.parent_group.cover_photo else ""})
    setting = InventorySellerSetting.objects.filter(seller=seller).first()
    mode = setting.stock_mode if setting else InventorySellerSetting.OPTIONAL
    return JsonResponse({"ok": True, "seller": seller.name, "stock_mode": mode,
                         "can_skip": mode != InventorySellerSetting.STRICT, "products": result})


def _bound_worksheet(request, rows, *, lock=False):
    body = json.loads(request.body)
    pk, revision = body.get("worksheet_id"), body.get("revision")
    if pk is None:
        return None  # Retain the V3 API for existing clients.
    if body.get("sheet_version") != SHEET_VERSION:
        raise ValueError("DS Sheets was updated. Refresh the page and review again.")
    if type(pk) is not int or type(revision) is not int:
        raise ValueError("Invalid worksheet reference.")
    qs = OrderWorksheet.objects
    if lock: qs = qs.select_for_update()
    sheet = qs.filter(pk=pk).first()
    if not sheet: raise ValueError("Worksheet no longer exists.")
    if sheet.imported_at:
        if lock: return sheet
        raise ValueError("This worksheet is already imported.")
    if sheet.revision != revision:
        raise ValueError("Another user edited this sheet. Sync and review again.")
    normalized = [[v.strip() for v in r] for r in rows]
    actual = [[v.strip() for v in r] for r in sheet.state["rows"]]
    if normalized != actual:
        raise ValueError("Save your worksheet before review.")
    return sheet


@login_required
@require_POST
def order_sheet_preview(request):
    if not request.user.is_staff:
        return _error("Staff access required.", 403)
    try:
        rows, _ = _load_payload(request)
    except ValueError as exc:
        return _error(str(exc))
    try:
        sheet = _bound_worksheet(request, rows)
    except ValueError as exc:
        return _error(str(exc), 409)
    _, display, summary, errors, groups = _prepare(rows, _seller_map(rows))
    if errors:
        return _error("Fix the highlighted cells before confirming.", errors=errors)
    token = signing.dumps({
        "user": request.user.pk, "input": _digest(rows), "preview": _digest(display),
        "nonce": uuid.uuid4().hex,
        "worksheet": sheet.pk if sheet else None,
        "revision": sheet.revision if sheet else None,
    }, salt=SALT)
    response = {"ok": True, "sellers": groups, "rows": display, "summary": summary, "token": token}
    if len(groups) == 1:
        response["seller"] = {"name": groups[0]["name"], "code": groups[0]["code"]}
    return JsonResponse(response)


@login_required
@require_POST
def order_sheet_confirm(request):
    if not request.user.is_staff:
        return _error("Staff access required.", 403)
    try:
        rows, token = _load_payload(request)
        if not isinstance(token, str) or len(token) > 2048:
            raise ValueError("Review the worksheet before importing.")
        proof = signing.loads(token, salt=SALT, max_age=30 * 60)
    except ValueError as exc:
        return _error(str(exc))
    except signing.BadSignature:
        return _error("The preview expired or is invalid. Review the worksheet again.", 409)
    if proof.get("user") != request.user.pk or proof.get("input") != _digest(rows):
        return _error("The data changed. Review the worksheet again.", 409)
    body = json.loads(request.body)
    if proof.get("worksheet") != body.get("worksheet_id") or proof.get("revision") != body.get("revision"):
        return _error("The worksheet changed. Review again.", 409)
    filename = f"DS Sheets - {proof['nonce']}"
    try:
        with transaction.atomic():
            try:
                sheet = _bound_worksheet(request, rows, lock=True)
            except ValueError as exc:
                return _error(str(exc), 409)
            if sheet and sheet.imported_at:
                if sheet.imported_batch_id:
                    return JsonResponse({"ok": True, "redirect": reverse("import_batch_detail", args=[sheet.imported_batch_id]), "already_imported": True})
                return _error("This worksheet has already been imported.", 409)
            seller_map = _seller_map(rows, lock=True)
            if not sheet:
                batch = ImportBatch.objects.filter(filename=filename).first()
                if batch:
                    return JsonResponse({"ok": True, "redirect": reverse("import_batch_detail", args=[batch.pk]), "already_imported": True})
            prepared, display, summary, errors, groups = _prepare(rows, seller_map)
            if errors:
                return _error("Validation changed; no orders were imported. Fix the highlighted cells.", 409, errors)
            if _digest(display) != proof.get("preview"):
                return _error("Order, seller or stock details changed. Review the worksheet again.", 409)
            if sheet:
                seed = sheet.name_seed or sheet.name
                final_name = shop_title([group["name"] or group["code"] for group in groups], seed)
                filename = f"{final_name} - DS Sheet #{sheet.pk}"
                # Claim this saved revision atomically before creating any orders.
                claim = OrderWorksheet.objects.filter(pk=sheet.pk, revision=sheet.revision, imported_at__isnull=True).update(
                    name=final_name, name_seed=seed, imported_at=timezone.now(), revision=F("revision")+1, updated_at=timezone.now())
                if not claim:
                    return _error("Worksheet changed. Sync and review again.", 409)
            batch, count = create_import_batch(
                prepared_rows=prepared, filename=filename, user=request.user,
                make_tracking_no=_make_tracking_no, source="DS Sheets", fail_on_stock_error=True,
            )
            if sheet:
                OrderWorksheet.objects.filter(pk=sheet.pk).update(imported_batch=batch)
                sheet.editors.add(request.user)
        return JsonResponse({"ok": True, "redirect": reverse("import_batch_detail", args=[batch.pk]), "count": count})
    except Exception:
        logger.exception("DS Sheets import failed")
        return _error("Import could not be completed. No partial orders were saved. Retry the same confirmation.", 500)
