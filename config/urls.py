from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from accounts import views as account_views
from accounts.personal_tools import qr_login
from orders import views as order_views

urlpatterns = [
path("admin/", admin.site.urls),
path("accounts/login/qr/", qr_login, name="qr_login"),

path(
    "accounts/login/",
    account_views.staff_login,
    name="login",
),
path(
    "accounts/logout/",
    account_views.staff_logout,
    name="logout",
),
path(
    "accounts/",
    include("django.contrib.auth.urls"),
),

path(
    "",
    RedirectView.as_view(
        url="/orders/",
        permanent=False,
    ),
),

# Operations
path("", include("provinceops.urls")),
path("", include("returnshop.urls")),
path("deliver-pp/", include("deliverpp.urls")),
path("shipper-app/", include("shipdispatch.urls")),
path("pickup-booking/", include("pickupbooking.urls")),

# Province COD
path(
    "province-cod/",
    include("provincecod.urls"),
),

# Orders and master data
path("orders/", include("orders.urls")),
path("", include("masterdata.urls")),
path("users/", include("accounts.urls")),

path(
    "api/sellers/autocomplete/",
    order_views.seller_autocomplete,
    name="seller_autocomplete",
),

# Other modules
path("reports/", include("reports.urls")),
path("inventory/", include("inventory.urls")),
path("portal/", include("customerportal.urls")),
path("finance/", include("financeops.urls")),
path("invoices/", include("invoices.urls")),

]

urlpatterns += static(
settings.MEDIA_URL,
document_root=settings.MEDIA_ROOT,
)
