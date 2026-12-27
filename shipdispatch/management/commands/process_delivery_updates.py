from django.core.management.base import BaseCommand
from shipdispatch.models import DeliveryUpdate
from shipdispatch.delivery import purge_photos
from shipdispatch.delivery_telegram import send_update,TelegramError

class Command(BaseCommand):
    help='Send delivery proofs/remarks to separate Telegram group; purge confirmed photos after seven days. Run one instance per minute.'
    def handle(self,*args,**kwargs):
        for u in DeliveryUpdate.objects.filter(telegram_message_id__isnull=True).exclude(telegram_error__contains='uncertain').select_related('item__order','item__assignment__shipper','report_order','report_shipper').order_by('pk')[:100]:
            try: send_update(u)
            except TelegramError as e:
                u.telegram_error=str(e)[:250]; u.save(update_fields=['telegram_error']); self.stderr.write(f'Update {u.pk}: {e}')
        self.stdout.write(f'Purged {purge_photos()} archived local photos.')
