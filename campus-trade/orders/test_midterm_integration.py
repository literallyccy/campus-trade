from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connections
from django.test import TransactionTestCase

from accounts.models import Account
from catalog.models import Product
from demo_callback import callback
from orders.models import OrderStatus
from orders.services.order_flow import transition
from orders.services.ordering import ProductUnavailable, create_order
from orders.services.settlement import IllegalTransition, settle


class MidtermIntegrationTests(TransactionTestCase):
    def setUp(self):
        call_command('create_sample_product', seller='sample_seller', create_seller=True)
        self.product = Product.objects.get()
        self.buyer = get_user_model().objects.create_user('sample_buyer')
        Account.objects.create(user=self.buyer, available=100, total=100)

    def race(self, count, operation):
        start = Barrier(count)

        def worker(index):
            try:
                start.wait(timeout=30)
                return operation(index)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=count) as pool:
            return list(pool.map(worker, range(count)))

    def test_two_buyers_one_listing(self):
        other = get_user_model().objects.create_user('second_buyer')
        Account.objects.create(user=other, available=100, total=100)
        buyers = [self.buyer, other]

        def purchase(index):
            try:
                create_order(buyer=buyers[index], product_id=self.product.pk)
                return 'ordered'
            except ProductUnavailable:
                return 'unavailable'

        self.assertCountEqual(self.race(2, purchase), ['ordered', 'unavailable'])
        self.product.refresh_from_db()
        self.assertEqual(self.product.status, Product.Status.DELISTED)
        self.assertCountEqual(Account.objects.values_list('frozen', flat=True), [0, 30])

    def test_sample_seller_receives_one_payment_under_concurrent_confirmation(self):
        self.assertFalse(Account.objects.filter(user=self.product.seller).exists())
        order = create_order(buyer=self.buyer, product_id=self.product.pk)
        status, body = callback(self.client, order, nonce='first-payment')
        self.assertEqual((status, body['status']), (200, 'processed'))
        transition(order.pk, OrderStatus.SHIPPED)

        def confirm(index):
            try:
                settle(order.pk, self.buyer)
                return 'completed'
            except IllegalTransition:
                return 'already_completed'

        results = self.race(50, confirm)
        self.assertEqual(results.count('completed'), 1)
        self.assertEqual(results.count('already_completed'), 49)
        order.refresh_from_db()
        self.assertEqual(order.status, OrderStatus.COMPLETED)
        self.assertEqual(order.product_id, self.product.pk)
        buyer = Account.objects.get(user=self.buyer)
        seller = Account.objects.get(user=self.product.seller)
        self.assertEqual((buyer.available, buyer.frozen, buyer.total), (70, 0, 70))
        self.assertEqual((seller.available, seller.frozen, seller.total), (30, 0, 30))
