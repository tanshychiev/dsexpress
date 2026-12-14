from django.urls import path
from . import views

app_name = 'invoices'
urlpatterns = [
    path('', views.list_invoices, name='list'),
    path('new/', views.create_invoice, name='create'),
    path('<int:pk>/', views.invoice_detail, name='detail'),
    path('<int:pk>/edit/', views.edit_invoice, name='edit'),
    path('<int:pk>/status/', views.change_status, name='status'),
]
