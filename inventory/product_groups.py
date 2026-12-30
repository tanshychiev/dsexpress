"""Display-only product families and seller-scoped, atomic grouping operations."""
from collections import OrderedDict
from io import BytesIO
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError
from django.core.files.base import ContentFile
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


def cover_url(parent, children=()):
    """Parent cover, then the oldest active child photo (including the original SKU)."""
    if parent.cover_photo:
        try:
            return parent.cover_photo.url
        except (ValueError, NotImplementedError):
            pass
    for child in sorted(children, key=lambda p: p.pk):
        if child.seller_id == parent.seller_id and child.parent_group_id == parent.pk and child.is_active and child.photo:
            try:
                return child.photo.url
            except (ValueError, NotImplementedError):
                continue
    return ""


def clean_cover(upload):
    # Store a bounded, decoded image, not arbitrary supplied bytes or filenames.
    if upload.size > 8 * 1024 * 1024:
        raise ValidationError("Choose a photo smaller than 8 MB.")
    try:
        with Image.open(upload) as image:
            if image.width * image.height > 20_000_000:
                raise ValidationError("Choose a photo under 20 megapixels.")
            if image.format not in {"JPEG", "PNG", "WEBP", "GIF"}:
                raise ValidationError("Choose a JPG, PNG, WEBP or GIF photo.")
            image = ImageOps.exif_transpose(image)
            image.thumbnail((1200, 1200))
            if "A" in image.getbands() or "transparency" in image.info:
                rgba = image.convert("RGBA")
                canvas = Image.new("RGB", rgba.size, "white")
                canvas.paste(rgba, mask=rgba.getchannel("A"))
                image = canvas
            else:
                image = image.convert("RGB")
            output = BytesIO()
            image.save(output, "JPEG", quality=86, optimize=True)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ValidationError("The selected file is not a valid photo.")
    return ContentFile(output.getvalue(), name=f"{uuid4().hex}.jpg")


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
            "id": parent.pk, "name": parent.name, "seller": product.seller, "parent": parent,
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
        group["photo_url"] = cover_url(group["parent"], [row["product"] for row in group["rows"]])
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
def change_membership(seller, post, files=None):
    """Only metadata changes; the same product ids, stock and aliases are preserved."""
    action = post.get("action", "assign")
    # Serialize changes per seller; also lock selected SKUs against concurrent stock editing.
    Seller.objects.select_for_update().get(pk=seller.pk)
    if action in ("rename", "edit_parent"):
        group = _selected_group(seller, post.get("group_id", ""))
        group.name = _group_name(post.get("rename_to", ""))
        if StockProductGroup.objects.filter(seller=seller, name__iexact=group.name).exclude(pk=group.pk).exists():
            raise ValidationError("A parent with that name already exists.")
        fields = ["name"]
        upload = files.get("cover_photo") if files else None
        if upload:
            group.cover_photo = clean_cover(upload)
            fields.append("cover_photo")
        elif post.get("remove_cover") == "on":
            group.cover_photo = None
            fields.append("cover_photo")
        group.save(update_fields=fields)
        return group

    if action in ("assign", "rename_variants"):
        group_id = post.get("parent_group_id", "")
        if group_id == "new":
            if action == "rename_variants":
                raise ValidationError("Choose the existing parent.")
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

    expected = post.get("expected_group_id")
    if action == "rename_variants":
        expected = str(group.pk)
    if expected and any(str(p.parent_group_id or 0) != expected for p in products):
        raise ValidationError("One or more products changed parent. Reload this page and try again.")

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
            group = change_membership(seller, request.POST, request.FILES)
        except (ValidationError, IntegrityError) as exc:
            messages.error(request, exc.messages[0] if isinstance(exc, ValidationError) else
                           "This parent name already exists or the selection changed. Nothing was saved.")
            return redirect(_url(seller.pk, group_id=selected_group.pk if selected_group else None))
        messages.success(request, "Product groups updated. Stock quantities and history are unchanged.")
        target_group_id = group.pk if group else None
        if not target_group_id and request.POST.get("expected_group_id", "").isdigit():
            target_group_id = int(request.POST["expected_group_id"])
        return redirect(_url(seller.pk, group_id=target_group_id))

    products = []
    groups = []
    group_cards = []
    ungrouped = []
    selected_card = None
    selected_product = None
    mode = request.GET.get("mode", "")
    if seller:
        groups = list(StockProductGroup.objects.filter(seller=seller).order_by("name", "pk"))
        products = list(StockProduct.objects.filter(
            seller=seller, is_active=True,
        ).select_related("parent_group").order_by("name", "pk"))
        by_group = {g.pk: [] for g in groups}
        for product in products:
            product.selected_for_group = str(product.pk) == product_id
            product.suggested_variant = product.variant_label[:120]
            if product.selected_for_group:
                selected_product = product
            if product.parent_group_id in by_group:
                by_group[product.parent_group_id].append(product)
            else:
                ungrouped.append(product)
        if selected_product and not mode:
            mode = "assign"
        for group in groups:
            children = by_group[group.pk]
            for child in children:
                child.suggested_variant = child.variant_label[:120]
            search = " ".join([group.name] + [f"{p.name} {p.sku} {p.variant_label}" for p in children])
            card = {"group": group, "children": children, "photo_url": cover_url(group, children), "search": search}
            group_cards.append(card)
            if selected_group and selected_group.pk == group.pk:
                selected_card = card
    if mode not in ("new", "add", "assign"):
        mode = "manage" if selected_card else "overview"
    if mode == "add" and not selected_card:
        mode = "overview"
    candidates = [p for p in products if not (mode == "add" and p.parent_group_id == selected_group.pk)] if mode in ("new", "add", "assign") else []
    candidate_count = len(candidates)
    return render(request, "inventory/product_groups.html", {
        "sellers": Seller.objects.filter(is_active=True).order_by("name", "pk"),
        "seller": seller, "groups": groups, "products": products, "selected_group": selected_group,
        "group_cards": group_cards, "ungrouped": ungrouped, "grouped_count": len(products)-len(ungrouped),
        "selected_card": selected_card, "selected_product": selected_product, "mode": mode,
        "candidates": candidates, "candidate_count": candidate_count,
        "selected_seller_id": seller.pk if seller else "",
    })
