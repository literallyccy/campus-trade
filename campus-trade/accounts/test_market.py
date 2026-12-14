from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

from django.db import connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from accounts.models import Account
from catalog.models import Product
from catalog.tests import make_product, make_seller
from orders.models import Order, OrderStatus
from orders.services.ordering import create_order, ProductUnavailable


class MyMarketTests(TestCase):
    def setUp(self):
        self.seller = make_seller("seller")
        self.buyer = make_seller("buyer")
        self.other = make_seller("other")
        self.item = make_product(self.seller)
        self.url = reverse("accounts:change-listing", args=[self.item.pk, "withdraw"])
        self.restore = reverse("accounts:change-listing", args=[self.item.pk, "restore"])
        self.client.force_login(self.seller)

    def test_records_are_private(self):
        self.assertEqual(Client().get("/me/").status_code, 302)
        order = Order.objects.create(buyer=self.buyer, seller=self.seller, product=self.item,
                                     amount_snapshot=Decimal("27.00"))
        self.assertContains(self.client.get("/me/?tab=sales"), str(order.pk))
        self.assertNotContains(self.client.get("/me/"), 'data-action="withdraw"')
        self.client.force_login(self.buyer)
        self.assertNotContains(self.client.get("/me/"), self.item.title)
        purchases = self.client.get("/me/?tab=purchases")
        self.assertContains(purchases, str(order.pk))
        self.assertContains(purchases, "27.00")
        self.assertIn("no-store", purchases.headers["Cache-Control"])
        self.client.force_login(self.other)
        for tab in ("posts", "sales", "purchases"):
            page = self.client.get("/me/", {"tab": tab, "user_id": self.seller.pk})
            self.assertNotContains(page, self.item.title)
            self.assertNotContains(page, str(order.pk))

    def test_owner_post_csrf(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.seller)
        self.assertEqual(client.post(self.url).status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.item.refresh_from_db()
        self.assertTrue(self.item.is_on_sale)

    def test_withdraw_and_restore(self):
        self.assertEqual(self.client.post(self.url).status_code, 302)
        self.assertEqual(self.client.post(self.url).status_code, 409)
        self.assertNotContains(self.client.get("/"), self.item.title)
        self.assertContains(self.client.get("/me/?state=withdrawn"), self.item.title)
        self.assertEqual(Client().get(f"/products/{self.item.pk}/").status_code, 404)
        with self.assertRaises(ProductUnavailable):
            create_order(buyer=self.buyer, product_id=self.item.pk)
        self.assertEqual(self.client.post(self.restore).status_code, 302)
        self.assertContains(self.client.get("/"), self.item.title)
        self.assertEqual(Product.objects.count(), 1)

    def test_active_orders_block_actions(self):
        order = Order.objects.create(buyer=self.buyer, seller=self.seller, product=self.item, amount_snapshot=30)
        self.assertEqual(self.client.post(self.url).status_code, 409)
        self.item.status = Product.Status.DELISTED
        self.item.save()
        self.assertEqual(self.client.post(self.restore).status_code, 409)
        self.assertEqual(Order.objects.get().pk, order.pk)

    def test_cancelled_order_kept(self):
        order = Order.objects.create(buyer=self.buyer, seller=self.seller, product=self.item,
                                     status=OrderStatus.CANCELLED, amount_snapshot=30)
        self.assertEqual(self.client.post(self.url).status_code, 302)
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get("/me/?tab=purchases&state=closed"), str(order.pk))

    def test_history_without_product(self):
        order = Order.objects.create(buyer=self.buyer, seller=self.seller, amount_snapshot=30)
        self.assertContains(self.client.get("/me/?tab=sales"), str(order.pk))

    def test_pagination(self):
        for i in range(12):
            make_product(self.seller, title=f"item-{i}")
        self.assertContains(self.client.get("/me/?page=2&state=live"), self.item.title)


class MarketRaceTest(TransactionTestCase):
    def test_at_most_one_wins(self):
        seller, buyer = make_seller("seller"), make_seller("buyer")
        item = make_product(seller)
        account = Account.objects.create(user=buyer, available=100, total=100)
        self.client.force_login(seller)
        barrier = Barrier(2)

        def run(purchase):
            try:
                barrier.wait(timeout=10)
                if purchase:
                    try:
                        create_order(buyer=buyer, product_id=item.pk)
                        return True
                    except ProductUnavailable:
                        return False
                result = self.client.post(reverse("accounts:change-listing", args=[item.pk, "withdraw"]))
                self.assertIn(result.status_code, (302, 409))
                return result.status_code == 302
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            bought, withdrawn = pool.map(run, (True, False))
        self.assertNotEqual(bought, withdrawn)
        item.refresh_from_db()
        account.refresh_from_db()
        self.assertEqual(item.status, Product.Status.DELISTED if bought else Product.Status.WITHDRAWN)
        self.assertEqual(Order.objects.count(), int(bought))
        self.assertEqual(account.frozen, 30 if bought else 0)
