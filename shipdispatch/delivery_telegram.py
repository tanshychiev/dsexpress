from io import BytesIO
import requests
from django.conf import settings
from django.utils import timezone
from zoneinfo import ZoneInfo
from .telegram import TelegramError
import re

def parcel_filename(tracking, suffix):
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", str(tracking)).strip("._")[:100] or "parcel"
    return f"{safe}_{suffix}.jpg"

def send_update(u):
    token=getattr(settings,'SHIPDISPATCH_BOT_TOKEN',''); chat=getattr(settings,'SHIPDISPATCH_PROOF_CHAT_ID','')
    if not token or not chat: raise TelegramError('Configure proof Telegram group and bot token.')
    if u.telegram_message_id: return
    captured_at = u.created_at
    cambodia_tz = ZoneInfo('Asia/Phnom_Penh')
    if timezone.is_naive(captured_at):
        captured_at = timezone.make_aware(captured_at, timezone.get_default_timezone())
    recorded_time = timezone.localtime(captured_at, cambodia_tz).strftime('%d/%m/%Y %I:%M %p')
    text = (f'Tracking: {u.case_order.tracking_no}\n'
            f'Time: {recorded_time}\n'
            f'Shipper: {u.case_shipper.name}\n'
            f'Note: {u.note or "-"}')
    if u.voided_at:
        text = 'SUPERSEDED DELIVERY RECORD (NOT CURRENT)\n' + text
    elif u.kind != 'DELIVERED':
        text = ('PRE-ASSIGNMENT REPORT – CALL CENTER REVIEW\n' if u.preassignment else 'REMARK – PENDING CALL CENTER REVIEW\n') + text
    method='sendDocument' if u.has_photo else 'sendMessage'
    if u.has_photo and not u.jpeg: raise TelegramError('Local proof missing; cannot send.')
    files={'document':(parcel_filename(u.case_order.tracking_no, 'proof'),BytesIO(bytes(u.jpeg)),'image/jpeg')} if u.has_photo else None
    try:
        r=requests.post(f'https://api.telegram.org/bot{token}/{method}',data={'chat_id':chat,('caption' if files else 'text'):text},files=files,timeout=(5,40)); d=r.json()
    except (requests.RequestException,ValueError): raise TelegramError('Telegram connection failed; delivery result uncertain. Inspect group before retry.')
    if not d.get('ok'): raise TelegramError(f'Telegram rejected request (code {d.get("error_code","unknown")}).')
    u.telegram_message_id=d['result']['message_id']; u.telegram_chat_id=str(d['result']['chat']['id']); u.telegram_error=''; u.save(update_fields=['telegram_message_id','telegram_chat_id','telegram_error'])
