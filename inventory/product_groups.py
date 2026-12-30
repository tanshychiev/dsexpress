"""Display-only product families and seller-scoped, atomic grouping operations."""
from collections import OrderedDict
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.shortcuts import redirect, render
from django.urls import reverse

from masterdata.models import Seller
from .models import StockProduct, StockProductGroup


def product_search_condition(q):
    return (
        Q(name__icontains=q) | Q(sku__icontains=q) | Q(product_type__icontains=q)
        | Q(location__icontains=q) | Q(seller__name__icontains=q) | Q(seller__code__icontains=q)
        | Q(parent_group__name__icontains=q) | Q(variant_name__icontains=q)
    )


def representative_products(matches):
    """One row per matching family or individual product, for stable pagination."""
    representative = (
        matches.filter(parent_group_id=OuterRef("parent_group_id"), seller_id=OuterRef("seller_id"))
        .order_by("pk").values("pk")[:1]
    )
    return matches.filter(Q(parent_group__isnull=True) | Q(pk=Subquery(representative))).annotate(
        family_sort=Coalesce("parent_group__name", "name")
    ).order_by("seller__name", "family_sort", "pk")


def full_family_products(representatives):
    """Return all active siblings of matched parents, including nonmatching variants."""
    representatives = list(representatives)
    group_ids = {p.parent_group_id for p in representatives if p.parent_group_id}
    children = {}
    if group_ids:
        for product in StockProduct.objects.filter(
            parent_group_id__in=group_ids, is_active=True,
        ).select_related("seller", "parent_group").order_by("variant_name", "product_type", "name", "pk"):
            # A group can only contain products belonging to its own seller.
            if product.parent_group.seller_id == product.seller_id:
                children.setdefault(product.parent_group_id, []).append(product)
    result = []
    for product in representatives:
        if product.parent_group_id and product.parent_group.seller_id == product.seller_id:
            result.extend(children.get(product.parent_group_id, []))
        else:
            result.append(product)
    return result


def split_stock_rows(rows):
    """Group already-computed stock rows without introducing extra stock records."""
    groups = OrderedDict()
    standalone = []
    for row in rows:
        product = row["product"]
        if product.parent_group_id is None or product.parent_group.seller_id != product.seller_id:
            standalone.append(row)
            continue
        parent = product.parent_group
        group = groups.setdefault(parent.pk, {
            "id": parent.pk, "name": parent.name, "seller": product.seller,
            "rows": [], "current_qty": 0, "reserved_qty": 0, "available_qty": 0,
            "negative_count": 0,
        })
        group["rows"].append(row)
        for key in ("current_qty", "reserved_qty", "available_qty"):
            group[key] += int(row[key])
        if row["available_qty"] < 0:
            group["negative_count"] += 1
    for group in groups.values():
        # A split retains the original SKU for historical links and returns.
        # Keep it in accounting totals, but omit zero-only original rows from
        # the customer-facing summary; they reappear as soon as stock returns.
        group["zero_original_rows"] = [
            row for row in group["rows"]
            if row["product"].variant_name.startswith("Unallocated (original SKU")
            and all(row[key] == 0 for key in ("current_qty", "reserved_qty", "available_qty"))
        ]
        group["display_rows"] = [row for row in group["rows"] if row not in group["zero_original_rows"]] or group["rows"]
    return list(groups.values()), standalone


def _url(seller_id, *, group_id=None, product_id=None):
    params = {"seller_id": seller_id}
    if group_id:
        params["group_id"] = group_id
    if product_id:
        params["product_id"] = product_id
    return reverse("inventory:product_groups") + "?" + urlencode(params)


def _group_name(value):
    value = " ".join(value.split())
    if not value or len(value) > 255:
        raise ValidationError("Enter a parent product name (1–255 characters).")
    return value


def _ids(values):
    try:
        ids = {int(value) for value in values}
    except (ValueError, TypeError, OverflowError):
        raise ValidationError("Invalid product selection.")
    if not ids or len(ids) > 500 or min(ids) < 1 or max(ids) > 9223372036854775807:
        raise ValidationError("Select 1–500 products.")
    return ids


def _selected_group(seller, value):
    if not value or not value.isdigit() or len(value) > 18:
        raise ValidationError("Choose an existing parent from this shop.")
    group = StockProductGroup.objects.select_for_update().filter(seller=seller, pk=int(value)).first()
    if not group:
        raise ValidationError("Choose an existing parent from this shop.")
    return group


@transaction.atomic
def change_membership(seller, post):
    """Only metadata changes; the same product ids, stock and aliases are preserved."""
    action = post.get("action", "assign")
    # Serialize changes per seller; also lock selected SKUs against concurrent stock editing.
    Seller.objects.select_for_update().get(pk=seller.pk)
    if action == "rename":
        group = _selected_group(seller, post.get("group_id", ""))
        group.name = _group_name(post.get("rename_to", ""))
        group.save(update_fields=["name"])
        return group

    if action == "assign":
        group_id = post.get("parent_group_id", "")
        if group_id == "new":
            name = _group_name(post.get("new_parent_name", ""))
            if StockProductGroup.objects.filter(seller=seller, name__iexact=name).exists():
                raise ValidationError("A parent with that name already exists. Choose it from the list.")
            group = StockProductGroup.objects.create(seller=seller, name=name)
        else:
            group = _selected_group(seller, group_id)
    elif action == "detach":
        group = None
    else:
        raise ValidationError("Invalid group action.")

    ids = _ids(post.getlist("product_ids"))
    products = list(StockProduct.objects.select_for_update().filter(
        seller=seller, is_active=True, pk__in=ids,
    ).order_by("pk"))
    if len(products) != len(ids):
        raise ValidationError("One or more products are unavailable or belong to another shop. Nothing was changed.")

    for product in products:
        if group is None:
            variant = ""
        else:
            variant = " ".join((post.get(f"variant_{product.pk}", "") or "").split())
            if not variant:
                # Retain existing label, otherwise use existing type or name.
                variant = (product.variant_name or product.product_type or product.name)[:120]
            if len(variant) > 120:
                raise ValidationError("Variant names must be 120 characters or fewer.")
        product.parent_group = group
        product.variant_name = variant
    # Bulk metadata update avoids stale whole-object saves and creates no stock transactions.
    StockProduct.objects.bulk_update(products, ("parent_group", "variant_name"))
    return group


@login_required
def product_groups(request):
    if not request.user.is_staff:
        return redirect("portal:dashboard")

    seller_id = (request.POST.get("seller_id") if request.method == "POST" else request.GET.get("seller_id")) or ""
    seller = Seller.objects.filter(pk=int(seller_id), is_active=True).first() if seller_id.isdigit() and len(seller_id) <= 18 else None
    group_id = request.GET.get("group_id", "")
    product_id = request.GET.get("product_id", "")
    selected_group = None
    if seller and group_id.isdigit() and len(group_id) <= 18:
        selected_group = StockProductGroup.objects.filter(seller=seller, pk=int(group_id)).first()

    if request.method == "POST":
        if not seller:
            messages.error(request, "Choose an active shop first.")
            return redirect("inventory:product_groups")
        try:
            group = change_membership(seller, request.POST)
        except (ValidationError, IntegrityError) as exc:
            messages.error(request, exc.messages[0] if isinstance(exc, ValidationError) else
                           "This parent name already exists or the selection changed. Nothing was saved.")
            return redirect(_url(seller.pk, group_id=selected_group.pk if selected_group else None))
        messages.success(request, "Product groups updated. Stock quantities and history are unchanged.")
        query = {"seller_id": seller.pk}
        if group:
            query["q"] = group.name
        return redirect(reverse("inventory:list") + "?" + urlencode(query))

    products = []
    groups = []
    if seller:
        groups = list(StockProductGroup.objects.filter(seller=seller).order_by("name", "pk"))
        products = list(StockProduct.objects.filter(
            seller=seller, is_active=True,
        ).select_related("parent_group").order_by("name", "pk"))
        for product in products:
            product.selected_for_group = str(product.pk) == product_id
            product.suggested_variant = product.variant_label[:120]
            if product.selected_for_group and not selected_group and product.parent_group_id:
                selected_group = product.parent_group

    return render(request, "inventory/product_groups.html", {
        "sellers": Seller.objects.filter(is_active=True).order_by("name", "pk"),
        "seller": seller, "groups": groups, "products": products, "selected_group": selected_group,
    })
