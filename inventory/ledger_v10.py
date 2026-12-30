"""Read-only date ledger and guarded, explicit repair of unreconciled stock orders."""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo
import hashlib
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q, Sum, Min
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from masterdata.models import Seller
from orders.models import Order
from .models import InventorySellerSetting, StockProduct, StockMovement, StockSnapshot, OrderStockLink, OrderStockItem
from .services import (match_product, split_stock_description, CLOSED_STOCK_STATUSES,
                       DONE_STOCK_STATUSES, current_available_qty, reserved_qty, create_movement)

TZ = ZoneInfo("Asia/Phnom_Penh")


def stock_date(dt):
    return timezone.localtime(dt, TZ).date()


def day_start(day):
    return datetime.combine(day, time.min, tzinfo=TZ)


def get_range(request):
    today = timezone.now().astimezone(TZ).date()
    start = date.fromisoformat(request.GET.get("from_date") or (today - timedelta(days=14)).isoformat())
    end = date.fromisoformat(request.GET.get("to_date") or today.isoformat())
    if not start <= end <= today or (end - start).days > 365:
        raise ValueError("Choose dates in order, ending no later than today (maximum 366 days).")
    return start, end


def build_ledger(products, start, end):
    """Replay exactly the available-balance rule: latest confirmed quantity + subsequent delta."""
    daily, detail, totals = [], [], []
    first, stop = day_start(start), day_start(end + timedelta(days=1))
    for product in products:
        snapshots = list(StockSnapshot.objects.filter(product=product, confirmed_at__lt=stop).order_by("confirmed_at", "pk"))
        opening_snapshot = next((x for x in reversed(snapshots) if x.confirmed_at < first), None)
        previous = StockMovement.objects.filter(product=product, created_at__lt=first)
        if opening_snapshot:
            previous = previous.filter(created_at__gt=opening_snapshot.confirmed_at)
        balance = (opening_snapshot.confirmed_qty if opening_snapshot else 0) + (previous.aggregate(qty=Sum("qty_delta"))["qty"] or 0)
        period_open = balance
        movements = StockMovement.objects.filter(product=product, created_at__gte=first, created_at__lt=stop).select_related("order", "created_by")
        events = [(x.created_at, 0, x.pk, x) for x in movements]
        events += [(x.confirmed_at, 1, x.pk, x) for x in snapshots if x.confirmed_at >= first]
        by_day = defaultdict(list)
        for evt in sorted(events, key=lambda x: x[:3]):
            by_day[stock_date(evt[0])].append(evt)
        sums = Counter()
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            row = {"date": day, "product": product, "opening": balance, "stock_in": 0,
                   "stock_out": 0, "credit": 0, "adjustment": 0, "snapshot": 0}
            for stamp, kind, pk, item in by_day[day]:
                before = balance
                if kind:
                    delta = item.confirmed_qty - balance
                    row["snapshot"] += delta
                    label, note, tracking, order_id = "Confirmed balance reset", item.note, "", None
                    actor = item.confirmed_by
                else:
                    delta = item.qty_delta
                    label, note, tracking, order_id = item.get_movement_type_display(), item.note, item.order.tracking_no if item.order_id else "", item.order_id
                    actor = item.created_by
                    if item.movement_type == StockMovement.STOCK_IN and delta >= 0:
                        row["stock_in"] += delta
                    elif item.movement_type == StockMovement.ADJUSTMENT and not item.order_id:
                        row["adjustment"] += delta
                    elif delta < 0:
                        row["stock_out"] -= delta
                    elif delta > 0:
                        row["credit"] += delta
                balance += delta
                detail.append(dict(product=product, stamp=timezone.localtime(stamp, TZ), kind=label, ref=("S" if kind else "M")+str(pk),
                                   before=before, delta=delta, after=balance, tracking=tracking, order_id=order_id,
                                   actor=str(actor or ""), note=note))
            row["closing"] = balance
            daily.append(row)
            for k in ("stock_in", "stock_out", "credit", "adjustment", "snapshot"):
                sums[k] += row[k]
        totals.append(dict(product=product, opening=period_open, closing=balance, **{k:sums[k] for k in ("stock_in","stock_out","credit","adjustment","snapshot")},
                           available_now=current_available_qty(product), reserved_now=reserved_qty(product),
                           opening_source=f"Confirmed {stock_date(opening_snapshot.confirmed_at):%d-%m-%Y} + subsequent movements" if opening_snapshot else "Recorded movements only; no earlier confirmation"))
    detail.sort(key=lambda x: (x["stamp"], x["product"].pk, x["ref"]))
    return daily, detail, totals


def describe(plan, products):
    return " + ".join(f"{products[pk].name if pk in products else 'Product #'+str(pk)} x{qty}" for pk, qty in sorted(plan.items()) if qty) or "None"


def expected_plan(order):
    text = (order.product_desc or "").strip()
    product = match_product(order.seller, text, allow_single_fallback=False)
    if product:
        return {product.pk: order.quantity}, "" if order.quantity > 0 else "Invalid quantity"
    parsed = split_stock_description(text)
    if not parsed:
        return {}, "Product description not recognized"
    if sum(qty for _, qty in parsed) != order.quantity:
        return {}, "Description and Qty disagree"
    plan = Counter()
    for name, qty in parsed:
        product = match_product(order.seller, name, allow_single_fallback=False)
        if not product:
            return {}, f"Unknown or ambiguous product: {name}"
        plan[product.pk] += qty
    return dict(plan), ""


def inspect_order(order):
    """Compare current description, linked qty and lifetime ledger. Never invent historical stock."""
    mode = InventorySellerSetting.objects.filter(seller_id=order.seller_id).values_list("stock_mode", flat=True).first()
    if mode == InventorySellerSetting.NO_STOCK:
        return None
    link = OrderStockLink.objects.filter(order=order).first()
    items = list(OrderStockItem.objects.filter(order=order))
    linked = Counter()
    linked_reserved = Counter()
    for item in items:
        linked[item.product_id] += item.quantity
        linked_reserved[item.product_id] += item.reserved_qty
    if not items and link and link.product_id:
        linked[link.product_id] += link.quantity
        linked_reserved[link.product_id] += link.reserved_qty
    movements = StockMovement.objects.filter(order=order, product__isnull=False)
    actual = {r["product_id"]: -r["net"] for r in movements.values("product_id").annotate(net=Sum("qty_delta")) if r["net"]}
    plan, error = expected_plan(order)
    active = not order.is_deleted and order.status not in CLOSED_STOCK_STATUSES
    allocated = not order.is_deleted and (active or order.status in DONE_STOCK_STATUSES)
    expected_net = plan if allocated else {}
    reasons = []
    if error:
        reasons.append(error)
    if dict(linked) != plan and plan:
        reasons.append("Stock link differs from description")
    if actual != expected_net and not error:
        reasons.append("Net stock deduction differs from expected allocation")
    wanted_reserved = plan if active else {}
    if not error and {k:v for k,v in linked_reserved.items() if v} != wanted_reserved:
        reasons.append("Reserved quantity mismatch")
    if order.status == "RETURNED" and movements.filter(movement_type=StockMovement.RETURN_DAMAGED).exists():
        reasons.append("Damaged return — review physically")
    if not reasons:
        return None
    ids = set(plan) | set(linked) | set(actual)
    products = StockProduct.objects.in_bulk(ids)
    first_movement = movements.aggregate(dt=Min("created_at"))["dt"]
    cutoff = min(order.created_at, first_movement) if first_movement else order.created_at
    # A physical confirmation can already account for an old discrepancy.
    # Never replay an old order across a confirmed count.
    after_confirmation = StockSnapshot.objects.filter(product_id__in=ids, confirmed_at__gte=cutoff).exists()
    safe = bool(allocated and plan and not error and not after_confirmation and not order.is_deleted
                and all(p in products and products[p].seller_id == order.seller_id for p in ids))
    signature = hashlib.sha256(json.dumps([order.pk, order.product_desc, order.quantity, order.status, sorted(linked.items()), sorted(actual.items()), sorted(linked_reserved.items()), sorted(plan.items())], ensure_ascii=False).encode()).hexdigest()
    difference = {pk: actual.get(pk, 0) - expected_net.get(pk, 0) for pk in ids}
    return dict(order=order, expected=describe(plan, products), linked=describe(linked, products),
                actual=describe(actual, products), correction=describe(difference, products),
                reasons="; ".join(reasons), safe=safe, signature=signature,
                manual_reason="A stock confirmation may already include this discrepancy." if after_confirmation else "Review the order or physical stock before making an adjustment.",
                plan=plan, actual_plan=actual, difference=difference, active=active)


def issue_rows(seller, product_id, start, end):
    orders = (Order.objects.filter(seller=seller)
              .filter(Q(created_at__gte=day_start(start), created_at__lt=day_start(end+timedelta(days=1))) |
                      Q(done_at__range=(start,end)) |
                      Q(stock_movements__created_at__gte=day_start(start), stock_movements__created_at__lt=day_start(end+timedelta(days=1))))
              .distinct().select_related("seller").order_by("pk"))
    for order in orders.iterator(chunk_size=150):
        result = inspect_order(order)
        if result and (not product_id or product_id in (set(result["plan"]) | set(result["actual_plan"])) or not result["plan"]):
            yield result


@login_required
@require_POST
@transaction.atomic
def repair_order(request, order_id):
    if not request.user.is_superuser:
        return HttpResponse("Administrator permission required.", status=403)
    order = get_object_or_404(Order.objects.select_for_update(), pk=order_id)
    list(StockProduct.objects.select_for_update().filter(seller=order.seller).order_by("pk"))
    issue = inspect_order(order)
    url = reverse("inventory:stock_ledger") + f"?seller_id={order.seller_id}"
    if not issue or not issue["safe"] or request.POST.get("signature") != issue["signature"]:
        messages.error(request, "Repair stopped: record has changed, is ambiguous or crosses a confirmation. Recheck stock.")
        return redirect(url)
    # Correct only the difference; do not release/re-reserve the entire order.
    plan = issue["plan"]
    products = StockProduct.objects.in_bulk(plan.keys() | issue["difference"].keys())
    for pk, delta in issue["difference"].items():
        if delta:
            create_movement(seller=order.seller, product=products[pk], order=order,
                            movement_type=StockMovement.ADJUSTMENT, qty_delta=delta,
                            actor=request.user, note="V10 verified order-stock reconciliation (net delta)")
    link, _ = OrderStockLink.objects.select_for_update().get_or_create(order=order, defaults={"seller": order.seller})
    link.seller = order.seller
    link.product = None
    link.raw_product_text = order.product_desc or ""
    link.quantity = order.quantity
    link.reserved_qty = order.quantity if issue["active"] else 0
    link.shortage_qty = sum(max(0,-current_available_qty(products[pk])) for pk in plan)
    link.status = OrderStockLink.STOCK_LACK if link.shortage_qty else OrderStockLink.LINKED
    link.returned_at = link.released_at = None
    link.delivered_at = None if issue["active"] else timezone.now()
    link.updated_by = request.user
    link.save()
    OrderStockItem.objects.filter(order=order).delete()
    for pk, qty in plan.items():
        shortage = min(qty,max(0,-current_available_qty(products[pk]))) if issue["active"] else 0
        OrderStockItem.objects.create(order=order, link=link, seller=order.seller, product=products[pk], quantity=qty,
                                      reserved_qty=qty if issue["active"] else 0, shortage_qty=shortage,
                                      status=OrderStockItem.STOCK_LACK if shortage else OrderStockItem.LINKED,
                                      raw_product_text=products[pk].name)
    messages.success(request, f"{order.tracking_no}: corrected reviewed stock difference. Original movements preserved.")
    return redirect(url)


def workbook_response(daily, details, totals, issues, start, end):
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    summary.append(["Shop","Product","SKU","Beginning","Stock In","Stock Out","Returns / releases","Manual adjustment","Confirmation correction","Ending","Available now","Reserved now","Beginning source"])
    for t in totals:
        p=t["product"]
        summary.append([p.seller.name,p.name,p.sku,*[t[k] for k in ("opening","stock_in","stock_out","credit","adjustment","snapshot","closing","available_now","reserved_now","opening_source")]])
    days=wb.create_sheet("Daily balances")
    days.append(["Date","Shop","Product","SKU","Beginning","Stock In","Stock Out","Returns / releases","Manual adjustment","Confirmation correction","Ending"])
    for r in daily:
        p=r["product"]
        days.append([r["date"],p.seller.name,p.name,p.sku,*[r[k] for k in ("opening","stock_in","stock_out","credit","adjustment","snapshot","closing")]])
        days.cell(days.max_row,1).number_format="dd-mm-yyyy"
    movements=wb.create_sheet("Movement detail")
    movements.append(["Date / time (Cambodia)","Shop","Product","SKU","Event ID","Type","Tracking No","Beginning","Change","Ending","Staff","Note"])
    for r in details:
        p=r["product"]
        movements.append([r["stamp"].replace(tzinfo=None),p.seller.name,p.name,p.sku,r["ref"],r["kind"],r["tracking"],r["before"],r["delta"],r["after"],r["actor"],r["note"]])
        movements.cell(movements.max_row,1).number_format="dd-mm-yyyy hh:mm:ss"
    audit=wb.create_sheet("Order audit (current)")
    audit.append(["Tracking","Status","Description","Order Qty","Expected items","Linked items","Net deducted","Suggested delta","Issue","Eligible for review"])
    for r in issues:
        o=r["order"]
        audit.append([o.tracking_no,o.status,o.product_desc,o.quantity,r["expected"],r["linked"],r["actual"],r["correction"],r["reasons"],"Yes" if r["safe"] else r["manual_reason"]])
    info=wb.create_sheet("Read me")
    for row in [
        ["Period",f"{start:%d-%m-%Y} to {end:%d-%m-%Y} (Cambodia midnight to midnight)"],
        ["Balance basis","Available stock; deduction date, not delivery date. Negative is shortage."],
        ["Equation","Beginning + Stock In - Stock Out + Returns/releases + Manual adjustment + Confirmation correction = Ending"],
        ["Stock out","Negative order ledger changes, including reservations and order-edit deductions. Delivery is normally zero."],
        ["Returns/releases","Positive order-linked changes, including edits and reconciliation credits."],
        ["Confirmation","Resets the ledger to the saved count; any residual correction is shown separately."],
        ["Audit","Current order state compared with all linked movement history, not a historical snapshot. Confirmed counts can mask older discrepancies."],
    ]: info.append(row)
    for ws in wb:
        ws.freeze_panes="A2"; ws.auto_filter.ref=ws.dimensions
        for cell in ws[1]:
            cell.fill=PatternFill("solid",fgColor="126548"); cell.font=Font(name="Arial",bold=True,color="FFFFFF"); cell.alignment=Alignment(wrap_text=True)
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                # Untrusted seller names and notes are literal text, never executable formulas.
                if isinstance(cell.value,str):
                    cell.data_type="s"
                cell.font=Font(name="Noto Sans Khmer",size=11)
        for col in ws.columns:
            ws.column_dimensions[get_column_letter(col[0].column)].width=min(55,max(13,max(len(str(c.value or "")) for c in col)+2))
        ws.row_dimensions[1].height=32
    buf=BytesIO(); wb.save(buf)
    response=HttpResponse(buf.getvalue(),content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"]=f'attachment; filename="DS_Stock_Ledger_{start}_{end}.xlsx"'
    return response


@login_required
def stock_ledger(request):
    if not request.user.is_staff:
        return HttpResponse("Staff only",status=403)
    try:
        start,end=get_range(request)
    except (ValueError,OverflowError) as exc:
        return HttpResponseBadRequest(str(exc))
    sellers=Seller.objects.order_by("name","code")
    sid=request.GET.get("seller_id",""); pid=request.GET.get("product_id","")
    seller=sellers.filter(pk=int(sid)).first() if sid.isdigit() else None
    products=StockProduct.objects.filter(seller=seller).select_related("seller","parent_group").order_by("name","pk") if seller else StockProduct.objects.none()
    product_id=int(pid) if pid.isdigit() else None
    if product_id and not products.filter(pk=product_id).exists():
        return HttpResponseBadRequest("Product does not belong to selected shop.")
    selected=products.filter(pk=product_id) if product_id else products
    daily,details,totals=build_ledger(selected,start,end)
    issues=list(issue_rows(seller,product_id,start,end)) if seller else []
    if request.GET.get("format")=="xlsx":
        if not seller:
            return HttpResponseBadRequest("Choose a shop first.")
        return workbook_response(daily,details,totals,issues,start,end)
    from urllib.parse import urlencode
    return render(request,"inventory/stock_ledger_v10.html",dict(sellers=sellers,seller=seller,products=products,product_id=product_id,
                  start=start,end=end,daily=daily,details=details,totals=totals,issues=issues,query=urlencode({"seller_id":sid,"product_id":pid,"from_date":start,"to_date":end})))
