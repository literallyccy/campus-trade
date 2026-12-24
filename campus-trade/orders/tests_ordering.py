"""下单接口测试（SR-06 / SR-10 / SR-11）。

单独成文件的原因：这些用例依赖 C 交付的 catalog.Product。
把依赖隔离在这里，A 的基础测试（orders/tests.py）在没有 catalog 的分支上仍能单独跑绿。

两组用例的区别：
    CreateOrderTests          顺序调用，验证业务规则与错误码
    ConcurrentCreateOrderTests 真实多线程，验证"余额不会被并发透支"
前者证明逻辑对，后者证明逻辑在并发下也对——两者不能互相替代。
"""
import json
import threading
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TestCase, TransactionTestCase

from accounts.models import Account
from catalog.models import Product
from orders.models import Order, OrderStatus
from orders.services.ordering import BalanceTooLow, create_order

User = get_user_model()


def _make_product(seller, price='60.00', status=Product.Status.ON_SALE, title='测试商品'):
    return Product.objects.create(
        seller=seller,
        title=title,
        price=Decimal(price),
        condition=Product.Condition.LIKE_NEW,
        status=status,
    )


class CreateOrderTests(TestCase):
    def setUp(self):
        self.buyer = User.objects.create_user('buyer', password='x')
        self.seller = User.objects.create_user('seller', password='x')
        self.buyer_acc = Account.objects.create(user=self.buyer)
        Account.objects.create(user=self.seller)
        self.buyer_acc.deposit(Decimal('100.00'))
        self.buyer_acc.save()

        # 挂牌价 30，但请求体里会试报别的金额
        self.product = _make_product(self.seller, price='30.00')

    def _place(self, payload=None):
        from orders.snapshots import listing_version
        body = payload if payload is not None else {'product_id': self.product.id}
        if body.get('product_id') == self.product.id:
            body['listing_version'] = listing_version(self.product)
        return self.client.post(
            '/api/orders/',
            data=json.dumps(body),
            content_type='application/json',
        )

    def test_create_order_freezes_price_and_returns_201(self):
        self.client.force_login(self.buyer)
        resp = self._place()

        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data['status'], OrderStatus.PENDING_PAYMENT)
        self.assertEqual(data['amount'], '30.00')
        # 对账表：下单后 70 / 30 / 100
        self.assertEqual(data['buyer_available'], '70.00')
        self.assertEqual(data['buyer_frozen'], '30.00')

        self.buyer_acc.refresh_from_db()
        self.assertEqual(self.buyer_acc.available, Decimal('70.00'))
        self.assertEqual(self.buyer_acc.frozen, Decimal('30.00'))
        self.assertEqual(self.buyer_acc.total, Decimal('100.00'))

        order = Order.objects.get(id=data['id'])
        self.assertEqual(order.buyer_id, self.buyer.pk)
        self.assertEqual(order.seller_id, self.seller.pk)
        self.assertEqual(order.amount_snapshot, Decimal('30.00'))

    def test_claimed_amount_is_ignored(self):
        """请求体报 0.01，服务端仍按挂牌价 30.00 冻结（SR-06）。"""
        self.client.force_login(self.buyer)
        resp = self._place({'product_id': self.product.id, 'amount': '0.01'})

        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()['amount'], '30.00')
        self.buyer_acc.refresh_from_db()
        self.assertEqual(self.buyer_acc.frozen, Decimal('30.00'))

    def test_insufficient_balance_returns_400_and_leaves_no_order(self):
        self.buyer_acc.available = Decimal('10.00')
        self.buyer_acc.frozen = Decimal('0.00')
        self.buyer_acc.total = Decimal('10.00')
        self.buyer_acc.save()

        self.client.force_login(self.buyer)
        resp = self._place()

        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json(), {'error': 'insufficient_balance', 'detail': '可用余额不足'})
        self.assertEqual(Order.objects.filter(buyer=self.buyer).count(), 0)

        self.buyer_acc.refresh_from_db()
        self.assertEqual(self.buyer_acc.available, Decimal('10.00'))
        self.assertEqual(self.buyer_acc.frozen, Decimal('0.00'))
        self.assertEqual(self.buyer_acc.total, Decimal('10.00'))

    def test_missing_product_returns_404(self):
        self.client.force_login(self.buyer)
        resp = self._place({'product_id': '00000000-0000-0000-0000-000000000000'})

        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()['error'], 'product_not_found')

    def test_delisted_product_returns_409(self):
        self.product.status = Product.Status.DELISTED
        self.product.save(update_fields=['status'])

        self.client.force_login(self.buyer)
        resp = self._place()

        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()['error'], 'product_unavailable')
        self.buyer_acc.refresh_from_db()
        self.assertEqual(self.buyer_acc.frozen, Decimal('0.00'))

    def test_anonymous_returns_401(self):
        resp = self._place()
        self.assertEqual(resp.status_code, 401)

    def test_missing_product_id_returns_400(self):
        self.client.force_login(self.buyer)
        resp = self._place({})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()['error'], 'invalid_request')

    def test_seller_cannot_buy_own_product_even_with_sufficient_balance(self):
        account = self.seller.account
        account.deposit(Decimal('100.00'))
        account.save()
        self.client.force_login(self.seller)
        response = self._place()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['error'], 'own_product')
        account.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((account.available, account.frozen, account.total), (100, 0, 100))
        self.assertEqual(self.product.status, Product.Status.ON_SALE)
        self.assertFalse(Order.objects.exists())


class ConcurrentCreateOrderTests(TransactionTestCase):
    """同一买家、同一笔余额，两个请求同时下单，只能成功一个。"""

    def test_same_buyer_cannot_overspend(self):
        buyer = User.objects.create_user('race_buyer', password='x')
        acc = Account.objects.create(user=buyer)
        acc.deposit(Decimal('100.00'))
        acc.save()

        seller = User.objects.create_user('race_seller', password='x')
        Account.objects.create(user=seller)

        # 两件不同的商品，各 60：若没有账户行锁，两单都能通过余额校验
        products = [
            _make_product(seller, price='60.00', title=f'并发商品{i}') for i in (1, 2)
        ]

        results = []
        barrier = threading.Barrier(2)

        def worker(product_id):
            try:
                barrier.wait(timeout=5)
                create_order(buyer=buyer, product_id=product_id)
                results.append('ok')
            except BalanceTooLow:
                results.append('insufficient')
            finally:
                # 线程里开的连接必须自己关掉，否则测试库会被挂住
                connections.close_all()

        threads = [
            threading.Thread(target=worker, args=(p.id,)) for p in products
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)

        self.assertEqual(sorted(results), ['insufficient', 'ok'])

        acc.refresh_from_db()
        acc.check_invariant()
        self.assertEqual(acc.frozen, Decimal('60.00'))
        self.assertEqual(acc.available, Decimal('40.00'))
        self.assertEqual(acc.total, Decimal('100.00'))
        self.assertEqual(Order.objects.filter(buyer=buyer).count(), 1)
