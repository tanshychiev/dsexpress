from django.urls import path

from . import views, history_views, ledger_v10, product_groups, variant_split

app_name = "inventory"

urlpatterns = [
    path("ledger/", ledger_v10.stock_ledger, name="stock_ledger"),
    path("ledger/repair/<int:order_id>/", ledger_v10.repair_order, name="repair_stock_order"),
    # Inventory main pages
    path("", views.inventory_list, name="list"),
    path("groups/", product_groups.product_groups, name="product_groups"),
    path("products/<int:product_id>/split-variants/", variant_split.split_variants, name="split_variants"),
    path("daily-summary/", views.daily_shop_summary, name="daily_summary"),
    path("daily-detail/", views.daily_shop_detail, name="daily_detail"),
    path("daily-summary/download/", views.daily_shop_summary_download, name="daily_summary_download"),
    path("daily-detail/download/", views.daily_shop_detail_download, name="daily_detail_download"),
    path("stock-in/", views.stock_in, name="stock_in"),
    path("stock-in/list/", views.stock_in_list, name="stock_in_list"),
    path("stock-in/receipt/<str:batch_ref>/", views.stock_in_receipt, name="stock_in_receipt"),
    path("adjust/", views.adjust_stock_view, name="adjust"),
    path("confirm/", views.confirm_stock_view, name="confirm"),
    path("history/", views.history, name="history"),
    path("history/export/", history_views.export, name="history_export"),
    path("history/products/", history_views.product_search, name="history_products"),

    # Product edit
    path(
        "products/<int:product_id>/edit/",
        views.product_edit,
        name="product_edit",
    ),

    # Seller stock setting
    path(
        "settings/<int:seller_id>/",
        views.seller_inventory_setting,
        name="seller_setting",
    ),

    # Fix stock for one order
    path(
        "orders/<int:order_id>/choose-stock/",
        views.choose_order_stock,
        name="choose_order_stock",
    ),

    # API
    path(
        "api/products/",
        views.stock_products_api,
        name="stock_products_api",
    ),

    path("customer-stock-png/", views.customer_stock_png, name="customer_stock_png"),
]
