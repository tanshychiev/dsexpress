"""Read-only stock movement explorer. No inventory transitions are performed here."""
from datetime import date, datetime, time, timedelta
from itertools import islice
from tempfile import SpooledTemporaryFile
import re

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import FileResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.http import QueryDict
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from accounts.ds_localization import translate_ui
from masterdata.models import Seller
from orders.models import Order
from .models import StockMovement as M, StockProduct, StockSnapshot
from .services import current_available_qty, reserved_qty, last_confirmed

GROUPS = {
    'receipts': ('Stock receipts', (M.STOCK_IN,)),
    'orders': ('Order activity', (M.ORDER_RESERVED, M.STOCK_LACK, M.ORDER_RELEASED, M.ORDER_DELIVERED, M.PRODUCT_CHANGED)),
    'returns': ('Returns', (M.RETURN_GOOD, M.RETURN_DAMAGED)),
    'adjustments': ('Adjustments', (M.ADJUSTMENT,)),
    'issues': ('Exceptions', (M.STOCK_LACK, M.IMPORT_UNMATCHED, M.RETURN_DAMAGED)),
    'confirmations': ('Stock confirmations', (M.CONFIRM,)),
}
TYPES = dict(M.TYPE_CHOICES)
TYPES[M.ORDER_RESERVED] = 'Prepared / Reserved'
TYPES[M.ORDER_DELIVERED] = 'Delivery confirmation'
ISSUES = GROUPS['issues'][1]
EXPLANATIONS = {
    M.STOCK_IN: 'Received into available stock.',
    M.ORDER_RESERVED: 'Order prepared; available stock deducted immediately.',
    M.ORDER_RELEASED: 'Reservation released back to available stock.',
    M.ORDER_DELIVERED: 'Delivery recorded; stock was already deducted at reservation.',
    M.RETURN_GOOD: 'Good returned stock added back to available stock.',
    M.RETURN_DAMAGED: 'Damaged return; no available stock added.',
    M.ADJUSTMENT: 'Stock correction or order change.',
    M.IMPORT_UNMATCHED: 'Order product could not be matched.',
    M.PRODUCT_CHANGED: 'Order product changed.',
    M.STOCK_LACK: 'Reservation recorded with insufficient available stock.',
    M.CONFIRM: 'Physical count confirmation; balance anchored to the saved snapshot.',
}
RECEIPT = re.compile(r'^\[BATCH:([A-Za-z0-9_-]{1,100})\]\s*')


def _number(value):
    return int(value) if value and value.isascii() and value.isdigit() and len(value)<=18 and int(value)>0 else None


def _date(value):
    try: return date.fromisoformat(value)
    except (ValueError, TypeError): return None


def _query(params, **updates):
    q=QueryDict(mutable=True)
    for key,value in {**params,**updates}.items():
        if value not in ('', None): q[key]=str(value)
    return q.urlencode()


def _scope(request):
    """One query specification shared by the screen and export."""
    get=request.GET
    today=timezone.localdate()
    errors=[]
    period=get.get('period','')
    if not period:
        period='custom' if get.get('from_date') or get.get('to_date') else 'all'
    if period not in ('today','week','month','all','custom'):
        errors.append('Invalid date period.')
        period='today'
    start=end=None
    if period in ('today','week','month'):
        start=today-timedelta(days={'today':0,'week':6,'month':29}[period]); end=today
    elif period=='custom':
        start=_date(get.get('from_date')); end=_date(get.get('to_date'))
        if not start or not end or start>end:
            errors.append('Choose a valid start and end date.')
    # Use the existing local calendar-day convention, inclusive of both dates.
    start_dt=timezone.make_aware(datetime.combine(start,time.min)) if start else None
    end_dt=timezone.make_aware(datetime.combine(end,time.max)) if end else None
    qs=M.objects.all()
    if start_dt: qs=qs.filter(created_at__gte=start_dt)
    if end_dt: qs=qs.filter(created_at__lte=end_dt)
    params={'period':period,'from_date':start.isoformat() if start else '', 'to_date':end.isoformat() if end else ''}
    seller=product=order=None
    for key,model in [('seller_id',Seller),('product_id',StockProduct),('order_id',Order)]:
        raw=get.get(key,'').strip()
        if not raw: continue
        pk=_number(raw)
        obj=model.objects.filter(pk=pk).first() if pk else None
        if obj is None:
            errors.append('A selected shop, product or order no longer exists.')
            params[key]=raw[:30]
            continue
        params[key]=obj.pk
        qs=qs.filter(**{key:obj.pk})
        if key=='seller_id': seller=obj
        elif key=='product_id': product=obj
        else: order=obj

    product_search=get.get('product_search','').strip()[:255] if not product else ''
    if product_search:
        params['product_search']=product_search
    tracking=get.get('tracking','').strip()[:100]
    if tracking:
        qs=qs.filter(order__tracking_no__icontains=tracking); params['tracking']=tracking
        if len(tracking)<3: errors.append('Enter at least 3 characters of the tracking number.')
    q=get.get('q','').strip()[:255]
    if q:
        qs=qs.filter(Q(seller__name__icontains=q)|Q(seller__code__icontains=q)|Q(seller__phone__icontains=q)
                     |Q(product__name__icontains=q)|Q(product__sku__icontains=q)|Q(product__location__icontains=q)
                     |Q(order__tracking_no__icontains=q)|Q(note__icontains=q)|Q(created_by__username__icontains=q))
        params['q']=q
    actor=get.get('actor','')
    if actor:
        params['actor']=actor
        if actor=='system': qs=qs.filter(created_by__isnull=True)
        elif _number(actor): qs=qs.filter(created_by_id=_number(actor))
        else: errors.append('Invalid staff filter.')
    direction=get.get('direction','all')
    if direction not in ('all','increase','decrease','zero'):
        errors.append('Invalid quantity filter.'); direction='all'
    if direction=='increase': qs=qs.filter(qty_delta__gt=0)
    if direction=='decrease': qs=qs.filter(qty_delta__lt=0)
    if direction=='zero': qs=qs.filter(qty_delta=0)
    params['direction']=direction
    event=get.get('event','all')
    if event not in ('all',*GROUPS,*TYPES):
        errors.append('Invalid movement filter.'); event='all'
    params['event']=event
    sort=get.get('sort','new')
    sort='old' if sort=='old' else 'new'; params['sort']=sort
    if seller and product and product.seller_id!=seller.pk:
        errors.append('Choose a product belonging to the selected shop.')
    ready=bool(product or order or len(tracking)>=3) and not errors
    if not ready: qs=qs.none()
    return dict(ready=ready, base=qs, params=params, errors=errors, start=start_dt, end=end_dt,
                seller=seller, product=product, order=order, period=period, actor=actor,
                sort=sort, event=event, direction=direction, q=q, tracking=tracking, product_search=product_search)


def _filtered(scope):
    qs=scope['base']; event=scope['event']
    if event in GROUPS: qs=qs.filter(movement_type__in=GROUPS[event][1])
    elif event in TYPES: qs=qs.filter(movement_type=event)
    return qs.select_related('seller','product','order','created_by').order_by(*(
        ('created_at','pk') if scope['sort']=='old' else ('-created_at','-pk')))


def _summary(qs):
    data=qs.order_by().aggregate(
        count=Count('pk'), increase=Sum('qty_delta',filter=Q(qty_delta__gt=0)),
        decrease=Sum('qty_delta',filter=Q(qty_delta__lt=0)), net=Sum('qty_delta'),
        receipts=Sum('qty_delta',filter=Q(movement_type=M.STOCK_IN)),
        delivered=Count('pk',filter=Q(movement_type=M.ORDER_DELIVERED)),
        issues=Count('pk',filter=Q(movement_type__in=ISSUES)),
        zero=Count('pk',filter=Q(qty_delta=0)),
    )
    return {k:(-v if k=='decrease' and v else v or 0) for k,v in data.items()}


def _available_at(product_id, boundary=None, inclusive=True):
    """As-of balance uses the same latest-snapshot reset rule as current_available_qty."""
    snaps=StockSnapshot.objects.filter(product_id=product_id)
    moves=M.objects.filter(product_id=product_id)
    if boundary is not None:
        lookup='lte' if inclusive else 'lt'
        snaps=snaps.filter(**{'confirmed_at__'+lookup:boundary})
        moves=moves.filter(**{'created_at__'+lookup:boundary})
    snap=snaps.order_by('-confirmed_at','-pk').first()
    if snap: moves=moves.filter(created_at__gt=snap.confirmed_at)
    return (snap.confirmed_qty if snap else 0)+(moves.aggregate(total=Sum('qty_delta'))['total'] or 0)


def _product_ledger(scope):
    p=scope['product']
    if not p or scope['errors']: return None
    start,end=scope['start'],scope['end']
    opening=_available_at(p.pk,start,False) if start else 0
    closing=_available_at(p.pk,end)
    all_moves=M.objects.filter(product=p)
    if start: all_moves=all_moves.filter(created_at__gte=start)
    if end: all_moves=all_moves.filter(created_at__lte=end)
    move_net=all_moves.aggregate(total=Sum('qty_delta'))['total'] or 0
    snapshot=last_confirmed(p)
    return {'opening':opening,'closing':closing,'net':move_net,'reset_difference':closing-opening-move_net,
            'available':current_available_qty(p),'reserved':reserved_qty(p),'snapshot':snapshot}


def _balances(product, rows):
    """Reconstruct balances for displayed rows, including movements hidden by event filters."""
    if not product or not rows: return {}
    start=min(m.created_at for m in rows); end=max(m.created_at for m in rows)
    qty=_available_at(product.pk,start,False)
    snapshots=iter(StockSnapshot.objects.filter(product=product,confirmed_at__gte=start,confirmed_at__lte=end)
                   .order_by('confirmed_at','pk').values_list('confirmed_at','confirmed_qty').iterator())
    snap=next(snapshots,None); reset_at=None
    wanted={m.pk for m in rows}; result={}
    timeline=M.objects.filter(product=product,created_at__gte=start,created_at__lte=end).order_by('created_at','pk').values_list('pk','created_at','qty_delta')
    for pk,created,delta in timeline.iterator(chunk_size=2000):
        while snap and snap[0]<=created:
            reset_at,qty=snap
            snap=next(snapshots,None)
        if reset_at!=created: qty+=delta
        if pk in wanted: result[pk]=qty
    return result


def _decorate(rows, product):
    balances=_balances(product,rows)
    for m in rows:
        marker=RECEIPT.match(m.note or '') if m.movement_type==M.STOCK_IN else None
        m.receipt_ref=marker.group(1) if marker else ''
        m.clean_note=(m.note or '')[marker.end():] if marker else m.note
        m.event_label=TYPES.get(m.movement_type,m.get_movement_type_display())
        m.explanation=EXPLANATIONS.get(m.movement_type,'')
        m.is_exception=m.movement_type in ISSUES
        m.balance_after=balances.get(m.pk)
    return rows


@login_required
@never_cache
@require_GET
def history(request):
    if not request.user.is_staff: return redirect('portal:dashboard')
    scope=_scope(request); qs=_filtered(scope); counts=scope['base'].order_by().aggregate(
        all=Count('pk'), **{k:Count('pk',filter=Q(movement_type__in=v[1])) for k,v in GROUPS.items()})
    counts={k:v or 0 for k,v in counts.items()}
    page=Paginator(qs,50).get_page(request.GET.get('page'))
    page.object_list=_decorate(list(page.object_list),scope['product'])
    p=scope['params']
    tabs=[{'key':k,'label':v,'count':counts[k],'query':_query(p,event=k)} for k,v in [('all','All movements'),*((k,v[0]) for k,v in GROUPS.items())]]
    date_tabs=[{'key':k,'label':v,'query':_query(p,period=k,from_date='',to_date='')} for k,v in [('today','Today'),('week','Last 7 days'),('month','Last 30 days'),('all','All dates')]]
    sellers=Seller.objects.order_by('name','pk').only('pk','name','code','is_active')
    candidates=[]
    if not scope['ready'] and not scope['errors'] and (scope['product_search'] or scope['seller']):
        lookup=StockProduct.objects.select_related('seller')
        if scope['seller']: lookup=lookup.filter(seller=scope['seller'])
        term=scope['product_search']
        if term: lookup=lookup.filter(Q(name__icontains=term)|Q(sku__icontains=term)|Q(location__icontains=term)|Q(product_type__icontains=term)|Q(seller__name__icontains=term)|Q(seller__code__icontains=term))
        for item in lookup.order_by('-is_active','seller__name','name','pk')[:31]:
            candidates.append({'item':item,'query':_query(p,product_id=item.pk,product_search='',order_id='',tracking='')})
    actors=get_user_model().objects.filter(pk__in=M.objects.exclude(created_by=None).order_by().values('created_by_id')).order_by('username').only('pk','username')
    return render(request,'inventory/history.html',{
        **scope,'page_obj':page,'summary':_summary(qs),'ledger':_product_ledger(scope),'sellers':sellers,'actors':actors,
        'event_groups':[(k,v[0]) for k,v in GROUPS.items()],'movement_types':list(TYPES.items()),'candidates':candidates[:30],'more_candidates':len(candidates)>30,
        'tabs':tabs,'date_tabs':date_tabs,'filter_query':_query(p),'selected_seller_id':p.get('seller_id',''),
        'selected_product_id':p.get('product_id',''),'selected_order_id':p.get('order_id',''),
        'from_date':p['from_date'],'to_date':p['to_date'],
        'product_display':(f"{scope['product'].name} · {scope['product'].sku}" if scope['product'] else scope['product_search']),
        'previous_query':_query(p,page=page.previous_page_number()) if page.has_previous() else '',
        'next_query':_query(p,page=page.next_page_number()) if page.has_next() else '',
        'clear_product_query':_query(p,product_id='',product_search=''),
        'clear_order_query':_query(p,order_id='',tracking=''),
    })


@login_required
@never_cache
@require_GET
def product_search(request):
    if not request.user.is_staff: return JsonResponse({'results':[]},status=403)
    q=request.GET.get('q','').strip()[:150]
    sid=request.GET.get('seller_id','').strip()
    if not q and not sid: return JsonResponse({'results':[]})
    qs=StockProduct.objects.select_related('seller')
    if q: qs=qs.filter(Q(name__icontains=q)|Q(sku__icontains=q)|Q(location__icontains=q)|Q(product_type__icontains=q)|Q(seller__name__icontains=q)|Q(seller__code__icontains=q))
    if sid:
        pk=_number(sid)
        if not pk: return JsonResponse({'results':[]})
        qs=qs.filter(seller_id=pk)
    return JsonResponse({'results':[{'id':p.pk,'name':p.name,'sku':p.sku,'seller':p.seller.name,'active':p.is_active}
        for p in qs.order_by('-is_active','name','pk')[:30]]})


@login_required
@never_cache
@require_GET
def export(request):
    if not request.user.is_staff: return redirect('portal:dashboard')
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    scope=_scope(request)
    if not scope['ready']: return redirect(reverse('inventory:history')+'?'+_query(scope['params']))
    qs=_filtered(scope); summary=_summary(qs); ledger=_product_ledger(scope)
    tr=lambda x:translate_ui(request,x)
    wb=Workbook(write_only=True)
    def sheet(name, headers, widths):
        ws=wb.create_sheet(name); ws.freeze_panes='A2'
        for i,w in enumerate(widths,1): ws.column_dimensions[get_column_letter(i)].width=w
        line=[]
        for value in headers:
            cell=WriteOnlyCell(ws,value=tr(value)); cell.font=Font(bold=True,color='FFFFFF'); cell.fill=PatternFill('solid',fgColor='0F7A45')
            line.append(cell)
        ws.append(line); return ws
    def append(ws,values):
        cells=[]
        for value in values:
            if isinstance(value,str):
                # Store user-entered text as literal text, never spreadsheet formulas.
                cell=WriteOnlyCell(ws,value=value[:32767]); cell.data_type='s'; cells.append(cell)
            else: cells.append(value)
        ws.append(cells)
    meta=sheet('Summary',['Field','Value'],[40,68])
    for label,value in [('From Date',scope['params']['from_date'] or tr('All dates')),('To Date',scope['params']['to_date'] or tr('All dates')),
        ('Shop / Seller',scope['seller'].name if scope['seller'] else tr('All sellers')),
        ('Product',scope['product'].name if scope['product'] else scope['product_search'] or tr('All products')),
        ('Tracking No',scope['tracking'] or (scope['order'].tracking_no if scope['order'] else '')),
        ('Search',scope['q']),('Movement',tr(GROUPS.get(scope['event'],(TYPES.get(scope['event'],'All movements'),))[0])),
        ('Staff',scope['actor'] or tr('All staff')),('Quantity effect',tr(scope['direction'])),('Movement records',summary['count']),
        ('Available increases',summary['increase']),('Available decreases',summary['decrease']),('Net available movement',summary['net']),
        ('Stock receipts',summary['receipts']),('Delivery confirmations',summary['delivered']),('Exceptions',summary['issues'])]:
        append(meta,[tr(label),value])
    if ledger:
        for label,key in [('Opening available','opening'),('Closing available','closing'),('All product movements','net'),('Snapshot reconciliation difference','reset_difference')]:
            append(meta,[tr(label),ledger[key]])
    append(meta,[tr('Note'),tr('Available-stock movements, not physical shipments. Delivery is not deducted twice.')])
    headers=['Movement ID','Time','Shop / Seller','Shop code','Product','SKU','Movement','Qty change','Tracking No','Staff','Receipt reference','Note']
    widths=[15,23,30,16,33,20,27,15,24,23,30,64]
    if scope['product']: headers+=['Available after']; widths+=[19]
    ws=sheet('Movements',headers,widths); count=0; part=1; sheet_count=0
    iterator=qs.iterator(chunk_size=1000)
    while True:
        batch=list(islice(iterator,500))
        if not batch: break
        for m in _decorate(batch,scope['product']):
            if count and count%100000==0:
                ws.auto_filter.ref=f'A1:{get_column_letter(len(headers))}{sheet_count+1}'
                part+=1;ws=sheet(f'Movements {part}',headers,widths);sheet_count=0
            line=[m.pk,timezone.localtime(m.created_at).strftime('%Y-%m-%d %H:%M:%S'),m.seller.name,m.seller.code,
                 m.product.name if m.product else '',m.product.sku if m.product else '',tr(m.event_label),m.qty_delta,
                 m.order.tracking_no if m.order else '',m.created_by.username if m.created_by else '',m.receipt_ref,m.note]
            if scope['product']: line.append(m.balance_after)
            append(ws,line);count+=1;sheet_count+=1
    ws.auto_filter.ref=f'A1:{get_column_letter(len(headers))}{sheet_count+1}'
    output=SpooledTemporaryFile(max_size=8*1024*1024,mode='w+b')
    try: wb.save(output);output.seek(0)
    except Exception: output.close();raise
    return FileResponse(output,as_attachment=True,filename=f'DS_Express_Inventory_History_{timezone.localdate():%Y%m%d}.xlsx',content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
