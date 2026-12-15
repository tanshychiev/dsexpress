from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, RequestFactory
from django.utils import timezone
from django.contrib.auth import get_user_model
from masterdata.models import Seller
from orders.models import Order
from provincecod.models import ProvinceCODBatch, ProvinceCODItem
from customerportal import views, views_computer


class DashboardCODTests(TestCase):
    def setUp(self):
        self.seller = Seller.objects.create(name='COD Test Shop', code='TESTCOD')
        self.user = get_user_model().objects.create_user(username='cod-test')
        self.factory = RequestFactory()
        self.order = Order.objects.create(
            seller=self.seller, tracking_no='COD-TEST-1',
            price=Decimal('100'), cod=Decimal('100'),
            status=Order.STATUS_DELIVERED,
        )

    def context(self, module, view, path):
        request = self.factory.get(path)
        request.user = self.user
        with patch.object(module, '_get_logged_in_seller', return_value=self.seller), \
             patch.object(module, 'render', side_effect=lambda request, template, context: context):
            return view(request)

    def mobile(self):
        return self.context(views, views.dashboard, '/portal/dashboard/')

    def desktop(self):
        return self.context(views_computer, views_computer.computer_dashboard, '/portal/computer/?period=today')

    def test_updated_cod_on_both_dashboards(self):
        self.assertEqual(self.mobile()['today_cod'], Decimal('100'))
        self.assertEqual(self.desktop()['total_cod'], Decimal('100'))
        Order.objects.filter(pk=self.order.pk).update(cod=Decimal('70'))
        mobile = self.mobile()
        desktop = self.desktop()
        self.assertEqual(mobile['today_cod'], Decimal('70'))
        self.assertEqual(mobile['month_balance'], Decimal('70'))
        self.assertEqual(desktop['total_cod'], Decimal('70'))
        self.assertEqual(desktop['daily_rows'][0]['cod'], Decimal('70'))
        self.assertEqual(desktop['daily_average_row']['cod'], Decimal('70'))
        self.assertEqual(desktop['net_balance'], Decimal('70'))
        self.order.refresh_from_db()
        self.assertEqual(self.order.price, Decimal('100'))
        self.assertEqual(views_computer._order_cod(self.order), Decimal('70'))

    def test_zero_is_not_replaced_by_price(self):
        Order.objects.filter(pk=self.order.pk).update(cod=Decimal('0'))
        self.assertEqual(self.mobile()['today_cod'], Decimal('0'))
        self.assertEqual(self.desktop()['total_cod'], Decimal('0'))

    def test_province_cod_remains_separate(self):
        Order.objects.filter(pk=self.order.pk).update(cod=Decimal('0'), status='SENT')
        batch = ProvinceCODBatch.objects.create(status=ProvinceCODBatch.STATUS_SENT)
        ProvinceCODItem.objects.create(batch=batch, order=self.order, original_cod=Decimal('70'))
        desktop = self.desktop()
        self.assertEqual(desktop['total_cod'], Decimal('0'))
        self.assertEqual(desktop['total_province_cod'], Decimal('70'))
        self.assertEqual(desktop['daily_rows'][0]['province_cod'], Decimal('70'))
        self.assertEqual(desktop['total_province'], 1)

    def test_other_shops_excluded(self):
        other = Seller.objects.create(name='Other Shop', code='OTHER')
        Order.objects.create(seller=other, tracking_no='OTHER-1', price=200, cod=200, status=Order.STATUS_DELIVERED)
        self.assertEqual(self.mobile()['today_cod'], Decimal('100'))
        self.assertEqual(self.desktop()['total_cod'], Decimal('100'))
