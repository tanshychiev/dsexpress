from decimal import Decimal
from django import forms
from django.forms import inlineformset_factory
from .models import Invoice, InvoiceItem, InvoiceCustomer


class InvoiceForm(forms.ModelForm):
    invoice_number = forms.CharField(required=False, max_length=24, label='Invoice Number', help_text='Leave blank to generate automatically. Must be unique.')
    saved_customer = forms.ModelChoiceField(queryset=InvoiceCustomer.objects.order_by('name'), required=False, label='Select saved customer')

    class Meta:
        model = Invoice
        fields = ['date', 'due_date', 'customer_name', 'customer_phone', 'customer_address',
                  'customer_vattin', 'currency', 'vat_mode', 'notes']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'due_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'customer_address': forms.Textarea(attrs={'rows': 2}),
            'notes': forms.Textarea(attrs={'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields['invoice_number'].initial = self.instance.number
            self.fields['saved_customer'].initial = self.instance.customer_id
        self.fields['customer_name'].required = False  # required after saved-customer resolution

    def clean_invoice_number(self):
        number = self.cleaned_data.get('invoice_number', '').strip().upper()
        if number and Invoice.objects.filter(number__iexact=number).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('This invoice number already exists. Choose another number.')
        return number

    def clean(self):
        cleaned = super().clean()
        saved = cleaned.get('saved_customer')
        name = (cleaned.get('customer_name') or '').strip()
        if not name and saved:
            cleaned['customer_name'] = saved.name
            for attr, target in [('phone', 'customer_phone'), ('vattin', 'customer_vattin'), ('address', 'customer_address')]:
                if not cleaned.get(target):
                    cleaned[target] = getattr(saved, attr)
        elif not name:
            self.add_error('customer_name', 'Customer name is required, or select a saved customer.')
        else:
            cleaned['customer_name'] = name
        return cleaned


class ItemForm(forms.ModelForm):
    class Meta:
        model = InvoiceItem
        fields = ['description', 'quantity', 'total_amount']
        widgets = {
            'description': forms.TextInput(attrs={'placeholder': 'Service / Delivery fee'}),
            'quantity': forms.NumberInput(attrs={'min': '1', 'step': '1'}),
            'total_amount': forms.NumberInput(attrs={'step': '0.01', 'min': '0', 'placeholder': '0.00'}),
        }

    def clean_total_amount(self):
        amount = self.cleaned_data.get('total_amount')
        if amount is not None and amount < Decimal('0'):
            raise forms.ValidationError('Amount must not be negative.')
        return amount


InvoiceItemFormSet = inlineformset_factory(
    Invoice, InvoiceItem, form=ItemForm, extra=2, can_delete=True, min_num=1,
    validate_min=True,
)
