import json
import re
from io import BytesIO
import requests
from django.conf import settings
from .services import comparison

class TelegramError(Exception): pass

def api(method,data,files=None):
    token=getattr(settings,'SHIPDISPATCH_BOT_TOKEN',''); chat=getattr(settings,'SHIPDISPATCH_CHAT_ID','')
    if not token or not chat: raise TelegramError('Configure dedicated Telegram bot token and chat ID.')
    try:
        r=requests.post(f'https://api.telegram.org/bot{token}/{method}',data={'chat_id':chat,**data},files=files,timeout=(5,40)); d=r.json()
    except (requests.RequestException,ValueError): raise TelegramError('Telegram connection failed; delivery result uncertain. Inspect group before retry.')
    if not d.get('ok'):
        if method=='editMessageText' and 'message is not modified' in d.get('description',''): return True
        raise TelegramError(f'Telegram rejected request (code {d.get("error_code","unknown")}).')
    return d['result']

def summary(b,items,expected,scans):
    # Scan PP counts physical return groups, not every order inside a return group.
    # Current shipdispatch assignment only supports normal orders; do not count
    # unmatched RTS/RET scans or removed items as assigned returns.
    normal=len(items)
    returns=0
    if b.pp_batch_id:
        pp=b.pp_batch
        if pp.return_batch_count:
            normal=pp.shipment_count
            returns=pp.return_batch_count
    state=(('ASSISTED VERIFIED – EXCEPTION' if b.assisted_reason else 'VERIFIED')
           if b.verified_at else 'PENDING CONTROL')
    lines=[f'{b.shipper.name.upper()} Total {normal+returns} pc ({normal}pc+{returns}return)',
           f'{b.get_period_display()} #{b.pk} | {b.date} | {state}']
    if not b.verified_at and expected!=scans:
        lines.append(f'Missing: {len(expected-scans)} | Extra: {len(scans-expected)}')
    if b.assisted_reason:
        lines.append(f'Assisted: {b.assisted_reason} | By: {b.opened_by.get_username()}')
    return '\n'.join(lines)


def parcel_filename(tracking, suffix):
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", str(tracking)).strip("._")[:100] or "parcel"
    return f"{safe}_{suffix}.jpg"

def send_batch(b):
    items,expected,scans=comparison(b)
    text=summary(b,items,expected,scans)
    # Send all final parcel photos first. Retain the existing durable progress
    # counter, so a failed later request does not resend successful albums.
    while b.telegram_sent_photos<len(items):
        start=b.telegram_sent_photos
        remaining=len(items)-start
        # 11 remaining becomes 9+2, avoiding a lone photo where possible.
        count=9 if remaining==11 else min(10,remaining)
        group=items[start:start+count]
        if len(group)==1:
            i=group[0]
            api('sendDocument',{'caption':f'Batch #{b.pk} | {i.order.tracking_no}'},
                {'document':(parcel_filename(i.order.tracking_no, 'assignment'),BytesIO(bytes(i.photo.jpeg)),'image/jpeg')})
        else:
            media=[]; files={}
            for n,i in enumerate(group):
                key=f'p{n}'
                files[key]=(parcel_filename(i.order.tracking_no, 'assignment'),BytesIO(bytes(i.photo.jpeg)),'image/jpeg')
                media.append({'type':'document','media':f'attach://{key}',
                              'caption':f'Batch #{b.pk} | {i.order.tracking_no}'})
            api('sendMediaGroup',{'media':json.dumps(media)},files)
        b.telegram_sent_photos+=len(group)
        b.save(update_fields=['telegram_sent_photos'])
    # One short message below the albums. Existing reports are not duplicated.
    if not b.telegram_summary_id:
        b.telegram_summary_id=api('sendMessage',{'text':text})['message_id']
        b.telegram_final_updated=bool(b.verified_at)
        b.save(update_fields=['telegram_summary_id','telegram_final_updated'])
    elif b.verified_at and not b.telegram_final_updated:
        api('editMessageText',{'message_id':b.telegram_summary_id,'text':text})
        b.telegram_final_updated=True
        b.save(update_fields=['telegram_final_updated'])
    if b.telegram_error:
        b.telegram_error=''
        b.save(update_fields=['telegram_error'])
