from django.core.management.base import BaseCommand
from django.db.models import Count, F, Q
from django.conf import settings
from shipdispatch.models import Assignment
from shipdispatch.services import close_due
from shipdispatch.telegram import send_batch,TelegramError

class Command(BaseCommand):
    help='Close expired collection batches and deliver Telegram reports. Run one instance per minute.'
    def handle(self,*args,**options):
        n=close_due(); self.stdout.write(f'Closed {n} expired assignment(s).')
        if not getattr(settings,'SHIPDISPATCH_BOT_TOKEN','') or not getattr(settings,'SHIPDISPATCH_CHAT_ID',''):
            self.stdout.write('Telegram not configured; closed batches retained.'); return
        for b in Assignment.objects.filter(closed_at__isnull=False).annotate(photo_count=Count('items',filter=Q(items__removed_at__isnull=True))).filter(Q(telegram_summary_id__isnull=True)|Q(telegram_sent_photos__lt=F('photo_count'))|Q(verified_at__isnull=False,telegram_final_updated=False)).select_related('shipper').order_by('pk'):
            if b.telegram_error and 'uncertain' in b.telegram_error: continue
            try: send_batch(b)
            except TelegramError as e: b.telegram_error=str(e)[:250]; b.save(update_fields=['telegram_error']); self.stderr.write(f'Batch {b.pk}: {e}')
