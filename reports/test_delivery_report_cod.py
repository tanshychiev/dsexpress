from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from django.template.loader import get_template
from openpyxl import load_workbook

from .services import report_money, calc_totals, classify_row, display_status
from .excel import export_delivery_report_xlsx


class DeliveryReportCODTests(SimpleTestCase):
    def order(self, **overrides):
        fields = dict(status='SENT', price=25, cod=0, delivery_fee=0,
                      additional_fee=0, province_fee=Decimal('2.50'),
                      tracking_no='DS-TEST', seller_name='Test shop', seller=None)
        fields.update(overrides)
        return SimpleNamespace(**fields)

    def item(self, status, settled=False):
        return SimpleNamespace(cod_status=status, original_cod=Decimal('25.00'),
                               seller_settled=settled)

    def test_province_cod_never_reenters_delivery_report(self):
        for status in ('SENT', 'AT_STATION', 'OUT_FOR_DELIVERY', 'DELIVERY_ISSUE',
                       'RECEIVED', 'PAID', 'RETURNING', 'RETURN_RECEIVED', 'RETURNED'):
            for settled in (False, True):
                with self.subTest(status=status, settled=settled), patch(
                    'reports.services._latest_active_province_cod_item',
                    return_value=self.item(status, settled)):
                    order = self.order(cod=25)
                    money = report_money(order)
                    self.assertEqual(money['cod'], 0)
                    self.assertEqual(money['total_fee'], Decimal('2.50'))
                    self.assertEqual(order.cod, 25)  # read-only report

    def test_normal_delivery_and_non_cod_province_unchanged(self):
        with patch('reports.services._latest_active_province_cod_item', return_value=None):
            for status in ('DELIVERED', 'PROVINCE_ASSIGNED', 'SENT'):
                with self.subTest(status=status):
                    order = self.order(status=status, cod=25, delivery_fee=1,
                                       additional_fee=Decimal('.25'), province_fee=2)
                    self.assertEqual(calc_totals([order]), (Decimal('25'), Decimal('3.25'), Decimal('21.75')))
            for status in ('PENDING', 'RETURNED'):
                self.assertEqual(calc_totals([self.order(status=status)]), (0, 0, 0))

    def test_original_display_status_rules_preserved(self):
        for status, settled, expected in [('SENT', False, 'SENT COD'), ('RECEIVED', False, 'RECEIVED'),
                                          ('PAID', False, 'RECEIVED'), ('PAID', True, 'DONE'),
                                          ('RETURNED', False, 'RETURNED')]:
            with self.subTest(status=status, settled=settled), patch(
                'reports.services._latest_active_province_cod_item', return_value=self.item(status, settled)):
                self.assertEqual(display_status(self.order()), expected)

    def test_excel_cod_zero_for_sent_paid_and_settled(self):
        rows = [self.order(tracking_no='DS-SENT', cod=25),
                self.order(tracking_no='DS-PAID', status='DELIVERED', cod=25),
                self.order(tracking_no='DS-SETTLED', status='DELIVERED', cod=25),
                self.order(tracking_no='DS-PP', status='DELIVERED', cod=10,
                           delivery_fee=1, province_fee=0)]
        records = {'DS-SENT': self.item('SENT'), 'DS-PAID': self.item('PAID'),
                   'DS-SETTLED': self.item('PAID', True)}
        with patch('reports.services._latest_active_province_cod_item', side_effect=lambda o: records.get(o.tracking_no)):
            for filename_prefix in (None, 'Selected_1_Shops'):
                response = export_delivery_report_xlsx({'Shop': rows}, 'Delivery Report', classify_row,
                                                       calc_totals, filename_prefix=filename_prefix)
                ws = load_workbook(BytesIO(response.content)).active
                self.assertEqual([ws.cell(r, 16).value for r in range(5, 9)], [0, 0, 0, 10])
                self.assertEqual([ws.cell(r, 12).value for r in range(5, 9)], [25]*4)
                self.assertEqual(ws.cell(9, 19).value, 10)
                self.assertEqual(calc_totals(rows), (Decimal('10'), Decimal('8.50'), Decimal('1.50')))

    def test_report_templates_use_shared_cod_field(self):
        for name in ('reports/delivery_report.html', 'reports/delivery_report_png.html'):
            template = get_template(name)
            self.assertIn('o.report_cod|floatformat:2', template.template.source)
            self.assertNotIn('COD PAID', template.template.source)
