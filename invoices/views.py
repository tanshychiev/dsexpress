from datetime import date
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Count, F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from .forms import InvoiceForm, InvoiceItemFormSet
from .models import Invoice, InvoiceCustomer, InvoiceSequence


def next_number(when):
    # Atomic SQL increment avoids duplicate allocation under concurrent requests.
    seq, _ = InvoiceSequence.objects.get_or_create(year=when.year)
    InvoiceSequence.objects.filter(pk=seq.pk).update(last_number=F('last_number') + 1)
    seq.refresh_from_db(fields=['last_number'])
    while True:
        number = f'CI{when.year}{seq.last_number:06d}'
        if not Invoice.objects.filter(number__iexact=number).exists():
            return number
        InvoiceSequence.objects.filter(pk=seq.pk).update(last_number=F('last_number') + 1)
        seq.refresh_from_db(fields=['last_number'])


def save_customer(invoice):
    key = invoice.customer_name.strip().casefold()
    customer, _ = InvoiceCustomer.objects.get_or_create(
        name_key=key, defaults={'name': invoice.customer_name.strip()})
    # Update only fields provided on current invoice (never wipe saved information).
    for source, dest in [('customer_phone', 'phone'), ('customer_vattin', 'vattin'), ('customer_address', 'address')]:
        value = getattr(invoice, source, '').strip()
        if value:
            setattr(customer, dest, value)
    customer.name = invoice.customer_name.strip()
    customer.save()
    invoice.customer = customer


def save_invoice(form, items, creating):
    with transaction.atomic():
        invoice = form.save(commit=False)
        number = form.cleaned_data['invoice_number']
        if creating:
            invoice.number = number or next_number(invoice.date)
        elif number:
            invoice.number = number
        save_customer(invoice)
        invoice.vat_percent = Decimal('0.00') if invoice.vat_mode == 'NONE' else Decimal('10.00')
        invoice.save()
        items.instance = invoice
        # Save old rows as well as newly entered ones; total_amount is the line total.
        items.save()
        return invoice


@login_required
def create_invoice(request):
    invoice = Invoice()
    if request.method == 'POST':
        form = InvoiceForm(request.POST, instance=invoice)
        items = InvoiceItemFormSet(request.POST, instance=invoice, prefix='items')
        if form.is_valid() and items.is_valid():
            try:
                invoice = save_invoice(form, items, creating=True)
            except (IntegrityError, OperationalError):
                form.add_error('invoice_number', 'Invoice number or customer already exists, or was saved concurrently. Please retry with another number.')
            else:
                messages.success(request, 'Tax invoice saved successfully. Customer saved for reuse.')
                return redirect('invoices:detail', pk=invoice.pk)
    else:
        form = InvoiceForm(instance=invoice, initial={'date': date.today(), 'vat_mode': 'EXCLUDED'})
        items = InvoiceItemFormSet(instance=invoice, prefix='items')
    return render(request, 'invoices/form.html', {'form': form, 'items': items, 'heading': 'Create Tax Invoice', 'customers': InvoiceCustomer.objects.order_by('name')})


@login_required
def edit_invoice(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    if invoice.status != 'DRAFT':
        raise Http404('Only draft invoices can be edited.')
    if request.method == 'POST':
        form = InvoiceForm(request.POST, instance=invoice)
        items = InvoiceItemFormSet(request.POST, instance=invoice, prefix='items')
        if form.is_valid() and items.is_valid():
            try:
                with transaction.atomic():
                    locked = Invoice.objects.select_for_update().get(pk=pk)
                    if locked.status != 'DRAFT':
                        raise Http404('Only draft invoices can be edited.')
                    invoice = save_invoice(form, items, creating=False)
            except (IntegrityError, OperationalError):
                form.add_error('invoice_number', 'That invoice number already exists. Please choose another.')
            else:
                messages.success(request, 'Draft tax invoice updated.')
                return redirect('invoices:detail', pk=invoice.pk)
    else:
        form = InvoiceForm(instance=invoice)
        items = InvoiceItemFormSet(instance=invoice, prefix='items')
    return render(request, 'invoices/form.html', {'form': form, 'items': items, 'heading': 'Edit Draft Tax Invoice', 'customers': InvoiceCustomer.objects.order_by('name')})


@login_required
def list_invoices(request):
    qs = Invoice.objects.all()
    q = request.GET.get('q', '').strip()
    start = request.GET.get('start', '').strip()
    end = request.GET.get('end', '').strip()
    status = request.GET.get('status', '').strip().upper()
    if q:
        qs = qs.filter(Q(customer_name__icontains=q) | Q(number__icontains=q))
    for name, value in (('start', start), ('end', end)):
        if value:
            try:
                date.fromisoformat(value)
            except ValueError:
                if name == 'start': start = ''
                else: end = ''
    if start: qs = qs.filter(date__gte=start)
    if end: qs = qs.filter(date__lte=end)
    if status in ('DRAFT', 'ISSUED', 'VOID'): qs = qs.filter(status=status)
    else: status = ''
    counts = qs.aggregate(total_count=Count('pk'),
                          draft_count=Count('pk', filter=Q(status='DRAFT')),
                          issued_count=Count('pk', filter=Q(status='ISSUED')),
                          void_count=Count('pk', filter=Q(status='VOID')))
    return render(request, 'invoices/list.html', {
        'invoices': qs[:200], 'q': q, 'start': start, 'end': end, 'status': status,
        'filters_active': bool(q or start or end or status), **counts,
    })


@login_required
def invoice_detail(request, pk):
    invoice = get_object_or_404(Invoice.objects.prefetch_related('items'), pk=pk)
    return render(request, 'invoices/detail.html', {'invoice': invoice})


@login_required
@require_POST
@transaction.atomic
def change_status(request, pk):
    invoice = get_object_or_404(Invoice.objects.select_for_update(), pk=pk)
    status = request.POST.get('status')
    if status == 'ISSUED' and invoice.status == 'DRAFT' and invoice.items.exists():
        invoice.status = 'ISSUED'
    elif status == 'VOID' and invoice.status in ('DRAFT', 'ISSUED'):
        invoice.status = 'VOID'
    else:
        raise Http404('Invalid invoice status transition.')
    invoice.save(update_fields=['status'])
    return redirect('invoices:detail', pk=pk)
