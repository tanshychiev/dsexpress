from django.contrib import admin
from .models import Invoice, InvoiceItem, InvoiceSequence

class ItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 0

@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ('number', 'date', 'customer_name', 'currency', 'status')
    search_fields = ('number', 'customer_name')
    list_filter = ('date', 'status')
    inlines = [ItemInline]

admin.site.register(InvoiceSequence)
