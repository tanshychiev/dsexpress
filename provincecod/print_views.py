"""Read-only print view of the province COD batch dispatch list."""
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import ProvinceCODBatch


@login_required
@never_cache
@require_safe
def batch_print(request, pk):
    if not request.user.is_staff:
        raise PermissionDenied
    batch = get_object_or_404(
        ProvinceCODBatch.objects.select_related("shipper"), pk=pk
    )
    # Use the same rows and sort as the batch-detail table. Do not use
    # the live order COD or carrier settlement amount in place of original COD.
    items = list(
        batch.items.select_related("order", "order__seller")
        .order_by("order__seller__name", "id")
    )
    return render(request, "provincecod/batch_print.html", {
        "batch": batch,
        "items": items,
        "total_orders": len(items),
        "total_original_cod": sum(
            (item.original_cod for item in items), Decimal("0.00")
        ),
    })
