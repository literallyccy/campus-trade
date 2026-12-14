from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from accounts.models import Account
from catalog.models import Product
from orders.models import Order, OrderStatus, PaymentCallback


@override_settings(DEBUG=True, IS_PRODUCTION=False, PAYMENT_GATEWAY_SECRET='test-only')
class MarketDemoTests(TestCase):
    def test_seed_new_demo_once(self):
        call_command('seed_market100', with_orders=True, stdout=StringIO())
        self.assertEqual(Product.objects.filter(status=Product.Status.ON_SALE).count(), 98)
        rows = Order.objects.filter(seller__username='seller', buyer__username='buyer')
        self.assertCountEqual(rows.values_list('status', flat=True),
                              [OrderStatus.COMPLETED, OrderStatus.SHIPPED])
        self.assertEqual(PaymentCallback.objects.count(), 2)
        buyer = Account.objects.get(user__username='buyer')
        self.assertEqual((buyer.available, buyer.frozen, buyer.total), (4858, 120, 4978))
        self.assertEqual(Account.objects.get(user__username='seller').available, 22)
        self.assertFalse(Account.objects.get(user__username='other').user.has_usable_password())
        with self.assertRaises(CommandError):
            call_command('seed_market100', with_orders=True)
        self.assertEqual(Order.objects.count(), 2)

    @override_settings(IS_PRODUCTION=True)
    def test_no_production_seed(self):
        with self.assertRaises(CommandError):
            call_command('seed_market100', with_orders=True)
        self.assertFalse(Product.objects.exists())
